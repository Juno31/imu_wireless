"""Heading of a restarted IMU bridged with the magnetometer (user, 2026-12-11).

The recorded orientation is the BNO085 game rotation vector: a restart gives it a new, arbitrary heading. With the
magnetometer comparison on (Settings, firmware 2.5), each BNO085 also streams its rotation vector, which takes its
heading from the magnetic field. delta = heading of (q_rv * conj(q_game)) is the turn between the two world frames
(mag_compare.heading_diff). The rotation vector keeps pointing at magnetic north through a restart, so a restart that
turns the game frame by j changes delta by -j: j = delta(before) - delta(after). The IMU's jig offset is then
corrected as off' = Rz(j) * off, the same form as the still-stand re-zero (spinecal.rezero_headings).

Why only across the restart, not as the heading itself: on juno's recordings (S018, S019) delta of IMUs that did
not restart moved 2-6 deg from trial to trial and 28-43 deg over a 28 min session, so the magnetometer is only trusted
over the few seconds around a restart. Replay of 16 restarts inside recorded trials (2026-12-11, tools/mag_bridge_report.py):
jump from delta against the change of the relative heading to the adjacent IMU, median 3.8 deg, worst 8 deg (an upper
bound: the proxy also holds the segments' movement during the gap). After a restart delta was still settling by 2-4 deg
between 1-2.5 s and 2.5-4 s, so the window after the restart starts SETTLE_S after the IMU is back.

All windows and gates are lab thresholds from that analysis, not from a literature source.
"""
import math

BEFORE_S = 1.5      # window before the IMU was lost
GUARD_S = 0.1       # left out just before the loss (I2C errors may already be under way)
SETTLE_S = 2.0      # after the IMU is back: the rotation vector re-converges (2-4 deg still moving at 1-2.5 s)
AFTER_S = 2.0       # window after the settle time
MIN_N = 5           # samples per window (10 Hz: 15 before, 20 after)
MAX_SD_DEG = 3.0    # circular SD of delta in a window; the short-term floor of IMUs without restart was 1.1 deg median, 3.9 max
MIN_ACC = 2         # median magnetometer accuracy (SH-2 status 0..3) in both windows
MAX_DOWN_S = 2.0       # from the loss to the IMU's (last) return. Replay 2026-12-11: 24 of the 28 comparisons with
                       # the neighbour proxy had gaps up to 1.7 s (median |diff| 3.5 deg); only 4 were longer (4-26 s),
                       # too few to say the bridge holds there, and the field the IMU sits in changes as the person moves.
MAX_RV_ERR_DEG = 20.0  # median BNO085 heading-accuracy estimate of the rotation vector in both windows. Replay
                       # 2026-12-11: every bridge off by 34-55 deg (S018 T1) had an estimate of 52-59 deg; the bridges
                       # with an estimate up to 9 deg were within 16 deg of the proxy, most within 7.


def circ_mean(a):
    if not a:
        return None
    s = sum(math.sin(math.radians(v)) for v in a)
    c = sum(math.cos(math.radians(v)) for v in a)
    return math.degrees(math.atan2(s, c))


def wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def circ_sd(a):
    m = circ_mean(a)
    if m is None:
        return None
    return math.degrees(math.sqrt(sum(math.radians(wrap(v - m)) ** 2 for v in a) / len(a)))


def median(v):
    s = sorted(v)
    n = len(s)
    return (s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])) if n else None


def back_time(hist, t_lost):
    """First sample after the loss = when the IMU's new heading started (None while it is still away)."""
    for pc, *_ in hist:
        if pc > t_lost + 0.05:
            return pc
    return None


def estimate_jump(hist, t_lost, t_back=None):
    """hist: (pc_time_s, delta_deg, mag_acc) of the IMU's new rotation vector samples, oldest first.
    t_lost: PC time the IMU was lost (its old heading ended); t_back: when it reported again (default: first sample
    after t_lost). -> {"ok", "jump_deg", "why", numbers per window}; "wait" True while the after window is not complete."""
    hist = list(hist)
    if t_back is None:
        t_back = back_time(hist, t_lost)
    hist = [h if len(h) > 3 else (*h, None) for h in hist]
    b = [(d, a, e) for pc, d, a, e in hist if t_lost - BEFORE_S <= pc <= t_lost - GUARD_S]
    out = {"ok": False, "jump_deg": None, "before_n": len(b), "t_lost": t_lost, "t_back": t_back}
    if t_back is None:
        return dict(out, wait=True, why="the IMU is not back yet")
    t0, t1 = t_back + SETTLE_S, t_back + SETTLE_S + AFTER_S
    a = [(d, ac, e) for pc, d, ac, e in hist if t0 <= pc <= t1]
    out.update(after_n=len(a))
    if not hist or hist[-1][0] < t1:
        return dict(out, wait=True, why="collecting")
    if t_back - t_lost > MAX_DOWN_S:
        return dict(out, why=f"the IMU was away {t_back - t_lost:.1f} s (limit {MAX_DOWN_S:g} s)")
    if len(b) < MIN_N or len(a) < MIN_N:
        return dict(out, why=f"too few magnetometer samples ({len(b)} before, {len(a)} after, need {MIN_N})")
    db, da = [x[0] for x in b], [x[0] for x in a]
    sb, sa = circ_sd(db), circ_sd(da)
    accb, acca = median([x[1] for x in b]), median([x[1] for x in a])
    eb, ea = median([x[2] for x in b if x[2] is not None]), median([x[2] for x in a if x[2] is not None])
    out.update(before_sd_deg=round(sb, 2), after_sd_deg=round(sa, 2), before_acc=accb, after_acc=acca,
               delta_before_deg=round(circ_mean(db), 2), delta_after_deg=round(circ_mean(da), 2),
               rv_err_before_deg=eb, rv_err_after_deg=ea)
    if accb < MIN_ACC or acca < MIN_ACC:
        return dict(out, why=f"magnetometer accuracy {accb:g} before / {acca:g} after (needs {MIN_ACC} of 3)")
    if sb > MAX_SD_DEG or sa > MAX_SD_DEG:
        return dict(out, why=f"magnetometer heading not steady ({sb:.1f} deg before, {sa:.1f} deg after, needs under {MAX_SD_DEG:g})")
    if (eb is not None and eb > MAX_RV_ERR_DEG) or (ea is not None and ea > MAX_RV_ERR_DEG):
        return dict(out, why=f"magnetometer heading error estimate {eb if eb is not None else 0:.0f} deg before / "
                             f"{ea if ea is not None else 0:.0f} deg after (needs under {MAX_RV_ERR_DEG:g})")
    j = wrap(circ_mean(db) - circ_mean(da))
    return dict(out, ok=True, jump_deg=round(j, 2), why="")
