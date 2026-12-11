"""Spine calibration from saved recordings (same maths as the GUI's live still hold / forward bend).

still_from_recording(folder, names, align) -> {"q0": {imu: [w,x,y,z]}, "moved_deg", "window_s"}
    Static (quiet standing) trial: the stillest 3 s of it is the neutral posture.
bend_from_recording(folder, q0, align) -> {"B": [w,x,y,z], "peak_deg", "twist_deg"}
    Flexion trial: the forward bend sets the body's left-right axis.
rezero_from_recording(folder, cal, restarted) -> {"align": {imu: new offset}, "imus": {...}, ...}
    Short still stand after an IMU restart: new heading offsets for the restarted IMUs, q0 / B / mounting kept.

align {imu: q_world_offset} from the participant's jig alignment: q_aligned = conj(offset) * q puts every IMU in
the reference IMU's world frame (the game rotation vector's heading differs per IMU).
Quaternions are [w, x, y, z] (imu.csv columns <imu>_w .. <imu>_z).
"""
import datetime
import os

import numpy as np

STILL_WIN_S = 3.0
STILL_MAX_DEG = 3.0


def iso_utc(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def qmul(a, b):                    # (..., 4) x (..., 4)
    aw, ax, ay, az = np.moveaxis(a, -1, 0)
    bw, bx, by, bz = np.moveaxis(b, -1, 0)
    return np.stack([aw * bw - ax * bx - ay * by - az * bz,
                     aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw], axis=-1)


def qconj(q):
    return q * np.array([1, -1, -1, -1])


def rotvec(q):                     # (..., 4) -> (..., 3) axis * angle [rad]
    q = np.where(q[..., :1] < 0, -q, q)
    s = np.linalg.norm(q[..., 1:], axis=-1, keepdims=True)
    th = 2 * np.arctan2(s, q[..., :1])
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(s > 1e-9, q[..., 1:] / s * th, 0.0)


def qmean(qs):
    ref = qs[0]
    s = np.where((qs @ ref) < 0, -1.0, 1.0)[:, None]
    m = (qs * s).sum(axis=0)
    return m / np.linalg.norm(m)


def q_from_axes(X, Y, Z):
    M = np.column_stack([X, Y, Z])
    tr = np.trace(M)
    if tr > 0:
        s = np.sqrt(tr + 1) * 2
        q = [s / 4, (M[2, 1] - M[1, 2]) / s, (M[0, 2] - M[2, 0]) / s, (M[1, 0] - M[0, 1]) / s]
    elif M[0, 0] > M[1, 1] and M[0, 0] > M[2, 2]:
        s = np.sqrt(1 + M[0, 0] - M[1, 1] - M[2, 2]) * 2
        q = [(M[2, 1] - M[1, 2]) / s, s / 4, (M[0, 1] + M[1, 0]) / s, (M[0, 2] + M[2, 0]) / s]
    elif M[1, 1] > M[2, 2]:
        s = np.sqrt(1 + M[1, 1] - M[0, 0] - M[2, 2]) * 2
        q = [(M[0, 2] - M[2, 0]) / s, (M[0, 1] + M[1, 0]) / s, s / 4, (M[1, 2] + M[2, 1]) / s]
    else:
        s = np.sqrt(1 + M[2, 2] - M[0, 0] - M[1, 1]) * 2
        q = [(M[1, 0] - M[0, 1]) / s, (M[0, 2] + M[2, 0]) / s, (M[1, 2] + M[2, 1]) / s, s / 4]
    q = np.array(q)
    return q / np.linalg.norm(q)


def load(folder, names, align):
    """t [s] and {imu: (n, 4) aligned quaternions, NaN where the IMU was not ok}."""
    import pandas as pd
    p = os.path.join(folder, "imu_filled.csv")
    df = pd.read_csv(p if os.path.isfile(p) else os.path.join(folder, "imu.csv"))
    t = df["t_us"].to_numpy(dtype=np.float64) / 1e6
    out = {}
    for n in names:
        cols = [f"{n}_{c}" for c in "wxyz"]
        if not all(c in df for c in cols):
            raise RuntimeError(f"{os.path.basename(folder)} has no data for {n}")
        q = df[cols].to_numpy(dtype=np.float64, copy=True)
        q[df[f"{n}_ok"].to_numpy() <= 0] = np.nan
        if align and n in align:
            q = qmul(qconj(np.array(align[n], float)), q)
        out[n] = q
    return t, out


def still_from_recording(folder, names, align):
    t, Q = load(folder, names, align)
    return still_window(t, Q)


def still_window(t, Q):
    """Stillest STILL_WIN_S of {imu: (n, 4)}: {"q0", "moved_deg", "window_s"}; raises if nobody stood still."""
    dt = np.median(np.diff(t)) if len(t) > 1 else 0.01
    w = max(20, int(round(STILL_WIN_S / dt)))
    step = max(1, w // 12)
    best = None
    for i in range(0, max(1, len(t) - w + 1), step):
        worst, means = 0.0, {}
        for n, q in Q.items():
            seg = q[i:i + w]
            seg = seg[np.isfinite(seg).all(axis=1)]
            if len(seg) < w * 0.6:
                worst = np.inf
                break
            m = qmean(seg)
            dev = np.degrees(np.linalg.norm(rotvec(qmul(seg, qconj(m))), axis=1)).max()
            worst = max(worst, dev)
            means[n] = m
        if best is None or worst < best[0]:
            best = (worst, i, means)
    if best is None or not np.isfinite(best[0]):
        raise RuntimeError("no stretch of 3 s with every IMU running in this recording")
    worst, i, means = best
    if worst > STILL_MAX_DEG:
        raise RuntimeError(f"the participant never stood still for 3 s (least movement {worst:.1f} deg): record the still hold again")
    return {"q0": {n: [round(float(v), 7) for v in m] for n, m in means.items()},
            "moved_deg": round(float(worst), 2), "window_s": [round(float(t[i] - t[0]), 2), round(float(t[min(len(t) - 1, i + w)] - t[0]), 2)]}


def bend_from_recording(folder, q0, align):
    names = list(q0)
    t, Q = load(folder, names, align)
    ax, peak = np.zeros(3), 0.0
    for n in names:
        q = Q[n][np.isfinite(Q[n]).all(axis=1)]
        if not len(q):
            continue
        r = rotvec(qmul(q, qconj(np.array(q0[n], float))))
        deg = np.degrees(np.linalg.norm(r, axis=1))
        peak = max(peak, float(deg.max()))
        ax += r[deg >= 10].sum(axis=0)               # samples under 10 deg: noise and standing phases
    h = float(np.hypot(ax[0], ax[1]))
    if peak < 15 or h < 1e-6:
        raise RuntimeError(f"only {peak:.0f} deg of bending in this recording: it needs a forward bend of 40 deg or more")
    X = np.array([ax[0] / h, ax[1] / h, 0.0])
    Z = np.array([0.0, 0.0, 1.0])
    B = q_from_axes(X, np.cross(Z, X), Z)
    return {"B": [round(float(v), 7) for v in B], "peak_deg": round(peak, 1),
            "twist_deg": round(float(np.degrees(np.arctan2(abs(ax[2]), h))), 1)}


# ---------------- heading re-zero after an IMU restart ----------------
# The game rotation vector has no magnetometer: a restarted IMU keeps its tilt (gravity) but gets a new, arbitrary
# heading, so its jig offset is off by a rotation about the vertical. Its mounting on the body did not change, so the
# still hold (q0) and the forward-bend axes (B) stay valid. In a short still stand in the still-hold posture, each IMU's
# D = q_aligned * conj(q0) is the body's turn since the still hold (same for every IMU); for a restarted IMU it also
# holds its heading error E. E = twist of D about vertical, minus the IMUs that did not restart (that cancels the
# participant facing another way). What is left after removing the heading (tilt_mismatch_deg) shows how well the
# posture matched the still hold. Assumption: the twist between the restarted IMU and the others is the same as in the
# still hold; a difference goes into the heading degree for degree.
#
# Posture gate (2026-12-07). The heading comes from the swing-twist split about the vertical, so a tilt difference from
# the still hold about ONE horizontal axis (leaning forward, or sideways) leaves the heading exact, whatever its size.
# Only a tilt about two axes one after the other reads as a twist: worst case 0.4 deg of heading at 10 deg of tilt,
# 1.0 deg at 15 deg, 1.8 deg at 20 deg (tests/test_rezero.py H1). The gate was 3 deg, which real stands did not meet
# (S015 2026-12-07: 9.6 deg), so the automatic re-zero never ran. 15 deg keeps the tilt part under 1 deg and still
# rejects a participant who sits or bends (S015: 21.7 deg at S2). Lab threshold from that bound, no literature source.
# The IMUs that did not restart should agree with each other in heading (reference_spread_deg): they show a twist
# between segments that differs from the still hold, or gyro drift. Lab threshold 3 deg, no source.
REZERO_TILT_WARN_DEG = 15.0
REZERO_SPREAD_WARN_DEG = 3.0


def yaw_tilt(q):
    """Swing-twist about world Z: (twist angle [rad], swing angle [deg]) of a [w,x,y,z] quaternion."""
    q = np.asarray(q, float)
    th = 2 * np.arctan2(q[3], q[0])
    tw = np.array([np.cos(th / 2), 0.0, 0.0, np.sin(th / 2)])
    sw = qmul(q, qconj(tw))
    return float(th), float(np.degrees(2 * np.arccos(min(1.0, abs(sw[0])))))


def zq(th):
    return np.array([np.cos(th / 2), 0.0, 0.0, np.sin(th / 2)])


def wrap_deg(a):
    return (a + 180.0) % 360.0 - 180.0


def rezero_headings(means, q0, align, restarted):
    """means {imu: mean aligned quaternion in the new still stand (with the current, stale offsets)};
    q0 {imu: still-hold quaternion}; align {imu: jig offset}; restarted [imu]. Returns the new offsets and per-IMU
    numbers.
    mode "partial": the IMUs that did not restart are the reference (phi = their mean heading change = the body turn).
    mode "all" (every IMU restarted): no IMU kept its heading, so phi = 0: each IMU's heading is set so the stand matches
    its own still hold, i.e. the participant is taken as facing the way they faced in the still hold. Any real turn
    becomes one heading shared by every IMU, which cancels in the joint angles and kyphosis / lordosis (relative
    rotations) and in B (q * q0^-1 picks it up on the left, as when the participant turns). A twist between two
    sensors that differs from the still hold goes into their relative heading 1:1, now for every pair."""
    ref = [n for n in means if n in q0 and n not in restarted]
    todo = [n for n in restarted if n in means and n in q0]
    if not todo:
        raise RuntimeError("none of the restarted IMUs ran during this recording")
    mode = "partial" if ref else "all"
    D = {n: qmul(np.asarray(means[n], float), qconj(np.asarray(q0[n], float))) for n in list(ref) + todo}
    yt = {n: yaw_tilt(D[n]) for n in D}
    phi = 0.0 if mode == "all" else float(np.arctan2(np.mean([np.sin(yt[n][0]) for n in ref]), np.mean([np.cos(yt[n][0]) for n in ref])))
    out, imus = dict(align or {}), {}
    for n in ref:
        imus[n] = {"role": "reference", "heading_deg": round(wrap_deg(np.degrees(yt[n][0] - phi)), 2),
                   "tilt_mismatch_deg": round(yt[n][1], 2)}
    for n in todo:
        # the restart turned this IMU's own world frame about vertical: q_raw = Rz(psi) * q_raw_before. Taken back to
        # that frame (off * ... * conj(off)), D * Rz(-phi) is Rz(psi) when the posture matches; new offset Rz(psi) * off.
        off = np.asarray((align or {}).get(n, [1, 0, 0, 0]), float)
        G = qmul(qmul(off, qmul(D[n], qconj(zq(phi)))), qconj(off))
        psi = yaw_tilt(G)[0]
        new = qmul(zq(psi), off)
        new = new / np.linalg.norm(new)
        if new[0] < 0:
            new = -new
        out[n] = [round(float(v), 7) for v in new]
        # tilt mismatch from G (heading removed in the IMU's own world frame): in D, a jig offset that is not purely
        # about the vertical turns the heading error itself into a false tilt (up to twice the offset's tilt)
        imus[n] = {"role": "re-zeroed", "heading_deg": round(wrap_deg(np.degrees(psi)), 2), "tilt_mismatch_deg": round(yaw_tilt(G)[1], 2)}
    worst_imu = max(imus, key=lambda n: imus[n]["tilt_mismatch_deg"])
    worst = imus[worst_imu]["tilt_mismatch_deg"]
    spread = max((abs(v["heading_deg"]) for v in imus.values() if v["role"] == "reference"), default=0.0)
    return {"align": out, "imus": imus, "mode": mode, "body_turn_deg": round(wrap_deg(np.degrees(phi)), 2) if mode == "partial" else None,
            "tilt_mismatch_deg": round(worst, 2), "tilt_mismatch_imu": worst_imu, "reference_spread_deg": round(spread, 2),
            "ok": bool(worst < REZERO_TILT_WARN_DEG and spread < REZERO_SPREAD_WARN_DEG)}


# ---------------- heading from the standing posture (fallback when the jig alignment is lost) ----------------
# User, 2026-12-07: "jig calibration > standing posture (yaw offset measurement) > bending". An IMU that restarted
# between the jig alignment and the still hold has no posture with a known heading, so no re-zero can restore it. Its
# heading is then taken from the still hold itself: its yaw (ZYX, the heading of the sensor x axis, the number on the
# IMU card) is set equal to the other IMUs' yaw (circular mean of those whose jig offset is still valid; when none
# is, the first IMU's own yaw: every yaw equal). On the back the housings stand upright with x across the body
# (card: pitch near 0, roll near 90 deg), and the spine's curvature tilts them about that x axis, which leaves the
# yaw unchanged. Assumption: the housing is not twisted about the vertical relative to the others; such a twist
# goes into the heading 1:1 (the jig alignment does not have this error). Refused for an IMU whose x axis is more
# than STANDING_MAX_ELEV_DEG from horizontal: its yaw is then poorly defined.
STANDING_MAX_ELEV_DEG = 45.0


def x_heading(q):
    """(yaw [rad], elevation [deg]) of the sensor x axis for a [w,x,y,z] quaternion (ZYX yaw, as on the IMU cards)."""
    w, x, y, z = (float(v) for v in q)
    ax = np.array([1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)])
    return float(np.arctan2(ax[1], ax[0])), float(np.degrees(np.arcsin(max(-1.0, min(1.0, ax[2])))))


def standing_headings(q0, align, lost):
    """q0 {imu: aligned still-hold quaternion (lost IMUs with their stale offset)}, align {imu: offset}, lost [imu].
    -> {"align", "q0", "imus": {imu: {"yaw_offset_deg", "x_elev_deg"}}, "failed": [imu], "reference": [imu]}"""
    ref = [n for n in q0 if n not in lost]
    todo = [n for n in q0 if n in lost]
    yaw = {n: x_heading(q0[n]) for n in q0}
    src = ref or todo[:1]
    target = float(np.arctan2(np.mean([np.sin(yaw[n][0]) for n in src]), np.mean([np.cos(yaw[n][0]) for n in src])))
    out_al, out_q0, imus, failed = dict(align or {}), dict(q0), {}, []
    for n in todo:
        if abs(yaw[n][1]) > STANDING_MAX_ELEV_DEG:
            failed.append(n)
            continue
        d = yaw[n][0] - target
        new = qmul(np.asarray((align or {}).get(n, [1, 0, 0, 0]), float), zq(d))      # aligned' = Rz(-d) * aligned
        new = new / np.linalg.norm(new)
        if new[0] < 0:
            new = -new
        out_al[n] = [round(float(v), 7) for v in new]
        out_q0[n] = [round(float(v), 7) for v in qmul(zq(-d), np.asarray(q0[n], float))]
        imus[n] = {"yaw_offset_deg": round(wrap_deg(np.degrees(d)), 2), "x_elev_deg": round(yaw[n][1], 1)}
    return {"align": out_al, "q0": out_q0, "imus": imus, "failed": failed, "reference": [n for n in src if n not in failed]}


# ---------------- heading from the forward bend (replaces the standing-posture heading) ----------------
# User, 2026-12-11: instead of assuming that every housing faces the same way on the back, use the forward bend (the
# third heading source of 2026-12-07). In a forward bend every segment, pelvis included, turns about the body's
# left-right axis, which is one direction in the world whatever way each housing sits on the back. A heading error e
# in an IMU's frame turns that IMU's bend axis by e about the vertical, so e = (horizontal bend axis of that IMU) -
# (that of the IMUs whose heading is right). Housing orientation does not enter; what does is a bend that is not a
# pure flexion: lateral bending or axial rotation of a segment during the bend tilts its axis (tests/test_bend_heading.py
# B4 gives the size). Measured on juno (S019, 2026-12-10, valid jig, nobody lost): see the docs/gui.md paragraph.
# The bend is measured from the participant's posture at the start of this recording (not from the still hold), so a
# turn of the whole body between the still hold and the bend does not tilt the axes (a composite of a turn and a bend
# has an axis that depends on the bend angle, which differs per segment).
BEND_HEADING_MIN_DEG = 15.0        # same lower limit as bend_from_recording (lab threshold, no source)
BEND_HEADING_MAX_ELEV_DEG = 45.0   # an IMU's bend axis more than this from horizontal gives no heading (lab threshold)
BEND_HEADING_SPREAD_WARN_DEG = 5.0  # reference IMUs' axes further apart than this: warn (lab threshold, no source)


def bend_axes(t, Q):
    """{imu: (n, 4) aligned} of a forward-bend recording -> {imu: {"axis": unit 3-vector or None, "peak_deg"}}.
    Rotation of each IMU since the start posture (the frames where the participant stood most upright, i.e. least
    rotated from the first frames, in the first part of the recording), world frame, summed over frames bent >= 10 deg."""
    names = list(Q)
    good = np.all([np.isfinite(Q[n]).all(axis=1) for n in names], axis=0)
    idx = np.flatnonzero(good)
    if len(idx) < 20:
        raise RuntimeError("too few frames with every IMU running in this recording")
    dt = np.median(np.diff(t)) if len(t) > 1 else 0.01
    w = max(5, int(round(0.5 / dt)))
    # start posture: first 0.5 s of frames where all IMUs run, then the frame least rotated from it before the bend
    ref0 = {n: qmean(Q[n][idx[:w]]) for n in names}
    ang = np.max([np.degrees(np.linalg.norm(rotvec(qmul(Q[n][idx], qconj(ref0[n]))), axis=1)) for n in names], axis=0)
    ipk = int(np.argmax(ang))
    i0 = int(np.argmin(ang[:max(1, ipk)]))
    sel = idx[max(0, i0 - w // 2):i0 + w // 2 + 1]
    qs = {n: qmean(Q[n][sel]) for n in names}
    out = {}
    for n in names:
        q = Q[n][idx]
        r = rotvec(qmul(q, qconj(qs[n])))
        deg = np.degrees(np.linalg.norm(r, axis=1))
        s = r[deg >= 10].sum(axis=0)
        nrm = float(np.linalg.norm(s))
        out[n] = {"axis": (s / nrm) if nrm > 1e-9 else None, "peak_deg": round(float(deg.max()), 1)}
    return out


def bend_headings(t, Q, q0, align, todo):
    """Headings of the IMUs `todo` (standing-posture or lost headings) from a forward-bend recording.
    t, Q: the recording with the current offsets (load(folder, names, align)); q0, align: the calibration.
    The other IMUs of Q are the reference (when every IMU is in todo, their mean axis is: relative headings only).
    -> {"align", "q0", "imus": {imu: {"heading_deg", "axis_elev_deg", "peak_deg"}}, "failed": {imu: why},
        "reference": [imu], "reference_spread_deg", "ok"}"""
    ax = bend_axes(t, Q)
    yaw = {}
    for n, v in ax.items():
        a = v["axis"]
        if a is not None:
            yaw[n] = (float(np.arctan2(a[1], a[0])), float(np.degrees(np.arcsin(max(-1.0, min(1.0, a[2]))))))
    usable = lambda n: n in yaw and ax[n]["peak_deg"] >= BEND_HEADING_MIN_DEG and abs(yaw[n][1]) <= BEND_HEADING_MAX_ELEV_DEG
    ref = [n for n in Q if n not in todo and usable(n)]
    src = ref or [n for n in todo if usable(n)]
    if not src:
        raise RuntimeError("no IMU bent far enough in this recording to give a bend axis: bend forward 40 deg or more")
    target = float(np.arctan2(np.mean([np.sin(yaw[n][0]) for n in src]), np.mean([np.cos(yaw[n][0]) for n in src])))
    spread = max(abs(wrap_deg(np.degrees(yaw[n][0] - target))) for n in src)
    out_al, out_q0, imus, failed = dict(align or {}), dict(q0), {}, {}
    for n in todo:
        if n not in Q:
            continue
        if not usable(n):
            failed[n] = (f"bent only {ax[n]['peak_deg']:.0f} deg" if n not in yaw or ax[n]["peak_deg"] < BEND_HEADING_MIN_DEG
                         else f"bend axis {yaw[n][1]:.0f} deg from horizontal")
            continue
        e = yaw[n][0] - target
        new = qmul(np.asarray((align or {}).get(n, [1, 0, 0, 0]), float), zq(e))       # aligned' = Rz(-e) * aligned
        new = new / np.linalg.norm(new)
        if new[0] < 0:
            new = -new
        out_al[n] = [round(float(v), 7) for v in new]
        out_q0[n] = [round(float(v), 7) for v in qmul(zq(-e), np.asarray(q0[n], float))]
        imus[n] = {"heading_deg": round(wrap_deg(np.degrees(e)), 2), "axis_elev_deg": round(yaw[n][1], 1), "peak_deg": ax[n]["peak_deg"]}
    return {"align": out_al, "q0": out_q0, "imus": imus, "failed": failed, "reference": ref,
            "reference_spread_deg": round(float(spread), 2) if ref else None,
            "ok": bool(not failed and (not ref or spread < BEND_HEADING_SPREAD_WARN_DEG))}


def bend_headings_from_recording(folder, cal, todo, skip=()):
    """skip: IMUs left out (restarted since the calibration, excluded): neither reference nor corrected."""
    names = [n for n in cal["q0"] if n not in skip]
    t, Q = load(folder, names, cal.get("align") or {})
    return bend_headings(t, Q, cal["q0"], cal.get("align") or {}, todo)


def rezero_from_recording(folder, cal, restarted):
    if not cal.get("q0"):
        raise RuntimeError("no still hold to re-zero against")
    if not cal.get("align"):
        raise RuntimeError("this calibration has no jig alignment, so there is no heading to restore: redo the jig alignment, still hold and forward bend")
    names = [n for n in cal["q0"]]
    t, Q = load(folder, names, cal["align"])
    try:
        st = still_window(t, Q)
    except RuntimeError as e:
        raise RuntimeError(str(e).replace("record the still hold again", "stand still and re-zero again")) from None
    res = rezero_headings(st["q0"], cal["q0"], cal["align"], restarted)
    res.update(moved_deg=st["moved_deg"], window_s=st["window_s"])
    return res
