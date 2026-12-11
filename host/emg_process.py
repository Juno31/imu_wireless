"""EMG post-processing after the experiment (Data review · Process EMG): filtered, quality-checked EMG envelopes,
MVC / RVC references recomputed with the same chain, IMU phases and per-phase outcomes.

Run by hand after the experiment, never during or after a recording (user, 2026-12-12): Data review · EMG analysis ·
Process EMG, or  python host/emg_process.py <participant folder>. Nothing in a recording is
changed (project rule 4): results go to new files next to the data.

  <trial>/emg_processed.json                    chain, parameters, quality marks, phases, outcomes per channel
  <subject>/mvc_rvc/normalization_processed.json  references from the MVC / RVC / rest reps with this chain (the old
                                                normalization.json of step 5, raw signal, stays as it is)
  <subject>/<subject>_emg_outcomes.csv          one row per trial x channel x phase (the analysis table)

Chain (plan: "EMG post-processing pipeline plan", 2026-12-11; each value with its source):
  1. EMG.csv (V -> mV), 2000 Hz as written by the Trigno Control Utility (emg.json rates).
  2. Quality marks, before any filter so an artefact cannot spread through it (contaminant types: McCool et al. 2014,
     IEEE TNSRE 22:774-783, doi 10.1109/TNSRE.2014.2299573):
       artefact:   |x - median| >= ART_MV (3 mV), marked from PRE_S (20 ms) before to POST_S (150 ms) after.
                   Measured on the 1074 channel recordings of 2026-12-07 (S015-S018, 2026-12-12): every run above
                   3 mV had the same shape (rise in <= 6 ms, smooth decay to 10 x the channel's noise level within
                   <= 104 ms), 15 channel recordings, none of them an MVC rep; the largest MVC peak was 2.44 mV, all
                   others <= 1.32 mV. Peaks of 9.2-10.9 mV reach the sensor's input range (11 mV, Delsys MAN-031-1-7
                   p. 10 / p. 35) and are labelled "saturation" (>= SAT_FRAC x range); the others "artefact". The
                   3 mV, 20 ms and 150 ms are lab values set from that measurement. The user asked for these bursts to
                   be left out of the analysis range (2026-12-12).
       zero run:   >= ZERO_RUN_S of exact zeros (sensor not delivering); lab value.
     Marked samples are set to 0 before filtering and left out of every value (not interpolated).
  3. Mean removed, high-pass Butterworth, 4th order, 30 Hz, zero lag (forward-backward, the result's gain is the
     square of the 4th-order response): removes ECG and movement artefact in one step. Drake & Callaghan 2006,
     J Electromyogr Kinesiol 16:175-187, doi 10.1016/j.jelekin.2005.07.003 (30 Hz 4th-order Butterworth = best balance
     of ECG removal and EMG distortion). Chosen by the user on 2026-12-11 over 20 Hz + template subtraction.
     No notch filter: no 60 Hz peak in any channel (measured on all 181 recordings, 2026-12-11).
  4. Envelope = centred moving RMS over the unmarked samples of the window: ENV_S (100 ms, lab value, the window of
     the Review EMG card); a window with less than MIN_VALID unmarked samples gives no value.
  5. References (per sensor, only from its own target tests, user 2026-12-12: LES and MF from the erector spinae +
     multifidus tests, OB from the oblique tests; Vera-Garcia et al. 2010 take the maximum over several tests):
       MVC = largest MVC_WIN_S (0.5 s) moving RMS in the hold of any included rep (Vera-Garcia, Moreside & McGill
             2010, J Electromyogr Kinesiol 20:10-16, doi 10.1016/j.jelekin.2009.03.010)
       RVC = mean over the included reps of the RMS over the hold without RVC_TRIM_S at both ends (as mvc.py)
       rest = RMS over the resting-baseline hold (reported; not subtracted, lab choice)
     Normalisation approaches 2 (standardised isometric MVC) and 3 (standardised submaximal task) of the CEDE matrix
     (Besomi et al. 2020, J Electromyogr Kinesiol 53:102438, doi 10.1016/j.jelekin.2020.102438).
  6. Phases from the IMU file (same time axis as the Review page): Upper Body Flexion only for now, from the trunk
     inclination = angle between the gravity direction in the sensor frame now and in the first second (standing),
     of the first IMU of INCL_SENSORS that ran in >= 80 % of the frames. Gravity-referenced, so a lost heading
     (IMU restart, game rotation vector) does not affect it, and it needs no spine calibration. The joint angles of
     spine_kinematics.csv were not used: on 2026-12-12 their lumbar flexion (T12-L5) reached 107-122 deg in S015,
     -111 / +52 deg in S016 trial 1 and was empty in S016 trials 2-3. Thresholds are lab values, to be checked
     against the video (V7).
  7. Outcomes per channel and phase: mean and 95th percentile of the envelope in % MVC, mean in % RVC, marked share.
     Flexion: flexion-relaxation ratio FRR = largest FRR_WIN_S (1 s) mean envelope during flexion / mean envelope in
     full flexion, ERR likewise for extension (Watson et al. 1997, Clin Biomech 12:165-171,
     doi 10.1016/s0268-0033(97)00065-x; FRR and ERR: Gouteron et al. 2022, Eur Spine J 31:136-151,
     doi 10.1007/s00586-021-06992-0).

EMG -> IMU time: sample 0 at emg.json emg_t0_window[1] (latest time the data arrival allows) mapped through imu.csv
pc_time_s, as review_data does; a sync tap (emg_sync_tap.json) wins. The constant Trigno pipeline delay is not known:
the outcomes are checked for a 100 ms shift (shift_s) in the validation.

numpy only (the filter is written here; tests compare it with scipy.signal where SciPy is installed).
"""
import csv
import glob
import json
import math
import os
import time
import warnings

import numpy as np

VERSION = 1
P = {
    "hp_hz": 30.0, "hp_order": 4,
    "art_mv": 3.0, "pre_s": 0.02, "post_s": 0.15, "range_mv": 11.0, "sat_frac": 0.95, "zero_run_s": 0.1,
    "env_s": 0.1, "min_valid": 0.5,
    "mvc_win_s": 0.5, "rvc_trim_s": 0.5, "frr_win_s": 1.0,
    # flexion phases (lab values): fractions of each repetition's range above the standing angle
    "rep_frac": 0.5, "move_frac": 0.1, "full_frac": 0.9, "min_range_deg": 10.0,
}
SOURCES = {
    "highpass": "Drake & Callaghan 2006, J Electromyogr Kinesiol 16:175-187, doi 10.1016/j.jelekin.2005.07.003",
    "contaminants": "McCool et al. 2014, IEEE Trans Neural Syst Rehabil Eng 22:774-783, doi 10.1109/TNSRE.2014.2299573",
    "input_range": "Delsys Trigno User's Guide MAN-031-1-7, p. 10 and p. 35 (11 mV / 22 mV)",
    "mvc": "Vera-Garcia, Moreside & McGill 2010, J Electromyogr Kinesiol 20:10-16, doi 10.1016/j.jelekin.2009.03.010",
    "normalisation": "Besomi et al. 2020 (CEDE), J Electromyogr Kinesiol 53:102438, doi 10.1016/j.jelekin.2020.102438",
    "frr": "Watson et al. 1997, Clin Biomech 12:165-171, doi 10.1016/s0268-0033(97)00065-x",
    "frr_err": "Gouteron et al. 2022, Eur Spine J 31:136-151, doi 10.1007/s00586-021-06992-0",
    "lab_values": "art_mv, pre_s, post_s (set from the recordings of 2026-12-07), sat_frac, zero_run_s, env_s, min_valid, rep_frac, move_frac, full_frac, min_range_deg, the flags' 'low signal' (P95 below 2 x rest): lab values without a source",
}
INCL_SENSORS = ("T7", "T12", "T1", "L3")     # thorax first: the trunk inclination of the forward bend (lab choice)
JSON_NAME = "emg_processed.json"
REF_NAME = "normalization_processed.json"
OUT_SUFFIX = "_emg_outcomes.csv"
# sensor name prefix -> its MVC / RVC target group (lab protocol, user 2026-12-12)
GROUP_OF_SENSOR = {"LES": "esmf", "MF": "esmf", "OB": "obl"}


# ---------------------------------------------------------------- filter
def butter_hp_sos(order, fc, fs):
    """Digital Butterworth high-pass as second-order sections [b0 b1 b2 1 a1 a2] (bilinear transform with
    pre-warping, unit gain at the Nyquist frequency); the same filter as scipy.signal.butter(order, fc, 'high', fs=fs)."""
    if order % 2:
        raise ValueError("even order only")
    wc = 2 * fs * math.tan(math.pi * fc / fs)
    secs = []
    for k in range(order // 2):
        th = math.pi * (2 * k + 1 + order) / (2 * order)       # low-pass prototype pole, left half plane
        ph = wc / complex(math.cos(th), math.sin(th))          # low-pass -> high-pass
        pz = (2 * fs + ph) / (2 * fs - ph)                     # bilinear
        a1, a2 = -2 * pz.real, abs(pz) ** 2
        g = (1 - a1 + a2) / 4.0                                # zeros (1, -2, 1): |H(-1)| = 1
        secs.append([g, -2 * g, g, 1.0, a1, a2])
    return np.array(secs)


def _sos_zi(sos):
    zi, scale = np.empty((len(sos), 2)), 1.0
    for i, s in enumerate(sos):
        b, a = s[:3], s[3:]
        zi[i] = scale * np.linalg.solve(np.array([[1 + a[1], -1.0], [a[2], 1.0]]), b[1:] - a[1:] * b[0])
        scale *= b.sum() / a.sum()
    return zi


def _sosfilt(sos, x, zi):
    y = x
    for (b0, b1, b2, _, a1, a2), z in zip(sos, zi):
        z0, z1, out = float(z[0]), float(z[1]), [0.0] * len(y)
        for i, xi in enumerate(y.tolist()):                    # transposed direct form II
            yi = b0 * xi + z0
            z0 = b1 * xi - a1 * yi + z1
            z1 = b2 * xi - a2 * yi
            out[i] = yi
        y = np.array(out)
    return y


def sosfiltfilt(sos, x):
    """Zero-lag filtering, as scipy.signal.sosfiltfilt (odd extension of 3 x (2 n_sections + 1) samples, steady-state
    initial conditions)."""
    x = np.asarray(x, dtype=float)
    edge = 3 * (2 * len(sos) + 1)
    if len(x) <= edge:
        raise ValueError("signal too short for the filter")
    ext = np.concatenate([2 * x[0] - x[edge:0:-1], x, 2 * x[-1] - x[-2:-(edge + 2):-1]])
    zi = _sos_zi(sos)
    y = _sosfilt(sos, ext, zi * ext[0])
    y = _sosfilt(sos, y[::-1], zi * y[-1])[::-1]
    return y[edge:-edge]


# ---------------------------------------------------------------- one recording
def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_emg(folder):
    """(fs, names, X in mV [n x c], emg.json) of a recording's EMG file; None without EMG."""
    ej = _json(os.path.join(folder, "emg.json"))
    if not ej:
        return None
    fs = float((ej.get("rates") or {}).get("emg_hz") or 0)
    path = os.path.join(folder, (ej.get("files") or {}).get("emg") or "emg.csv")
    if not fs or not os.path.isfile(path):
        return None
    with open(path, newline="") as f:
        rd = csv.reader(f)
        head = next(rd, [])
        cols = [i for i, h in enumerate(head) if h.endswith("_emg")]
        rows = [[r[i] for i in cols] for r in rd if len(r) >= len(head)]
    if not cols or not rows:
        return None
    return fs, [head[i][:-4] for i in cols], np.array(rows, dtype=float) * 1000.0, ej


def _runs(m):
    """[(start, end)] of the True runs of a boolean vector (end exclusive)."""
    d = np.diff(np.concatenate([[0], m.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


def quality(X, fs, p=P):
    """(mask [n x c] True = left out, marks {channel index: [(i0, i1, kind, peak_mV)]})."""
    n, c = X.shape
    mask = np.zeros((n, c), bool)
    marks = {}
    pre, post = int(round(p["pre_s"] * fs)), int(round(p["post_s"] * fs))
    for j in range(c):
        x, out = X[:, j], []
        dev = np.abs(x - np.median(x))
        spans = []
        for i0, i1 in _runs(dev >= p["art_mv"]):
            a, b = max(0, i0 - pre), min(n, i1 + post)
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([a, b])
        for a, b in spans:
            mask[a:b, j] = True
            pk = float(dev[a:b].max())
            out.append((a, b, "saturation" if np.abs(x[a:b]).max() >= p["sat_frac"] * p["range_mv"] else "artefact",
                        round(pk, 3)))
        for i0, i1 in _runs(x == 0):
            if i1 - i0 >= p["zero_run_s"] * fs:
                mask[i0:i1, j] = True
                out.append((i0, i1, "zeros", 0.0))
        marks[j] = sorted(out)
    return mask, marks


def highpass(X, mask, fs, p=P):
    """Mean of the unmarked samples removed, marked samples set to 0, then the zero-lag high-pass, per channel."""
    sos = butter_hp_sos(p["hp_order"], p["hp_hz"], fs)
    Y = np.zeros_like(X)
    for j in range(X.shape[1]):
        good = ~mask[:, j]
        if good.sum() <= 3 * (2 * len(sos) + 1):
            continue
        x = X[:, j] - X[good, j].mean()
        x[~good] = 0.0
        Y[:, j] = sosfiltfilt(sos, x)
    return Y


def moving_rms(Y, mask, fs, win_s, min_valid=P["min_valid"]):
    """Centred moving RMS over the unmarked samples (NaN where fewer than min_valid of the window are unmarked)."""
    n = Y.shape[0]
    k = max(1, int(round(win_s * fs)))
    good = (~mask).astype(float)
    cs = np.vstack([np.zeros((1, Y.shape[1])), np.cumsum(Y * Y * good, axis=0)])
    cn = np.vstack([np.zeros((1, Y.shape[1])), np.cumsum(good, axis=0)])
    lo = np.clip(np.arange(n) - k // 2, 0, n)
    hi = np.clip(np.arange(n) + (k - k // 2), 0, n)
    num, cnt = cs[hi] - cs[lo], cn[hi] - cn[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.sqrt(num / cnt)
    r[cnt < min_valid * (hi - lo)[:, None]] = np.nan
    return r


def process_recording(folder, p=P):
    """Filtered EMG of one recording: dict fs, names, X (mV), mask, marks, Y (filtered, mV), env (ENV_S RMS, mV), ej."""
    got = load_emg(folder)
    if got is None:
        return None
    fs, names, X, ej = got
    mask, marks = quality(X, fs, p)
    Y = highpass(X, mask, fs, p)
    return {"fs": fs, "names": names, "X": X, "mask": mask, "marks": marks, "Y": Y,
            "env": moving_rms(Y, mask, fs, p["env_s"], p["min_valid"]), "ej": ej}


def _rms_over(Y, mask, j, i0, i1):
    i0, i1 = max(0, i0), min(len(Y), i1)
    g = ~mask[i0:i1, j]
    if i1 <= i0 or not g.any():
        return None
    return float(np.sqrt(np.mean(Y[i0:i1, j][g] ** 2)))


# ---------------------------------------------------------------- references (mvc_rvc/)
def _test_group(test):
    t = (test or "").lower()
    return "obl" if t.startswith("obl") else "esmf" if "esmf" in t else None


def _sensor_group(name):
    return GROUP_OF_SENSOR.get(name.split("_")[0].upper())


def is_target(sensor, test, kind):
    """A sensor's value from a test counts only when the test targets its muscle group; REST counts for all; a
    sensor or test outside the table counts everywhere."""
    if kind == "REST":
        return True
    sg, tg = _sensor_group(sensor), _test_group(test)
    return sg is None or tg is None or sg == tg


def rep_values(folder, meta, p=P):
    """Values of one MVC / RVC / REST rep with the chain: {sensor: {value_mV, masked_pct}}, None without EMG."""
    pr = process_recording(folder, p)
    if pr is None:
        return None
    fs, Y, mask = pr["fs"], pr["Y"], pr["mask"]
    win = ((pr["ej"].get("sync") or {}).get("emg_t0_window") or [None, None])
    t0 = win[1] if win[1] is not None else win[0]
    cues = meta.get("cues") or {}
    n = len(Y)
    if t0 is None or cues.get("go") is None or cues.get("relax") is None:
        g0, g1 = 0, n
    else:
        g0 = max(0, min(n, int(round((cues["go"] - t0) * fs))))
        g1 = max(0, min(n, int(round((cues["relax"] - t0) * fs))))
    kind, out = meta.get("kind", "MVC"), {}
    tr = int(round(p["rvc_trim_s"] * fs))
    env_mvc = moving_rms(Y, mask, fs, p["mvc_win_s"], 0.9) if kind == "MVC" else None
    for j, nm in enumerate(pr["names"]):
        if kind == "MVC":
            seg = env_mvc[g0:g1, j]
            v = float(np.nanmax(seg)) if seg.size and np.isfinite(seg).any() else None
        else:
            a, b = (g0 + tr, g1 - tr) if g1 - g0 > 2 * tr else (g0, g1)
            v = _rms_over(Y, mask, j, a, b)
        out[nm] = {"value_mV": None if v is None else round(v, 6),
                   "masked_pct": round(100.0 * float(mask[g0:g1, j].mean()), 2) if g1 > g0 else None,
                   "all_zero": bool(np.all(pr["X"][:, j] == 0))}
    return out


def references(subject_dir, p=P):
    """normalization_processed.json content of a participant (None without mvc_rvc/)."""
    d = os.path.join(subject_dir, "mvc_rvc")
    reps = []
    for mj in sorted(glob.glob(os.path.join(d, "*", "mvc.json"))):
        m = _json(mj) or {}
        if m.get("excluded") or m.get("aborted"):
            continue
        vals = rep_values(os.path.dirname(mj), m, p)
        if vals:
            reps.append((os.path.basename(os.path.dirname(mj)), m, vals))
    if not reps:
        return None
    sensors = {}
    for name, m, vals in reps:
        kind, test = m.get("kind"), m.get("test")
        for s, v in vals.items():
            e = sensors.setdefault(s, {"mvc_mV": None, "mvc_from": None, "rvc": {}, "rest": [], "reps": []})
            tgt = is_target(s, test, kind)
            e["reps"].append({"rep": name, "kind": kind, "test": test, "target": tgt, **v})
            if not tgt or v["value_mV"] is None or v["all_zero"]:
                continue
            if kind == "MVC" and (e["mvc_mV"] is None or v["value_mV"] > e["mvc_mV"]):
                e["mvc_mV"], e["mvc_from"] = v["value_mV"], {"test": test, "rep": m.get("rep"), "folder": name}
            elif kind == "RVC":
                e["rvc"].setdefault(test, []).append(v["value_mV"])
            elif kind == "REST":
                e["rest"].append(v["value_mV"])
    flags = []
    for s, e in sensors.items():
        e["rvc"] = {k: {"mean_mV": round(sum(v) / len(v), 6), "n": len(v)} for k, v in sorted(e["rvc"].items())}
        r = e.pop("rest")
        e["rest_mV"] = round(sum(r) / len(r), 6) if r else None
        e["rvc_mV"], e["rvc_test"] = None, None
        if e["rvc"]:                                  # the sensor's own target RVC test (only one per group in the protocol)
            k = sorted(e["rvc"])[0]
            e["rvc_mV"], e["rvc_test"] = e["rvc"][k]["mean_mV"], k
        if e["mvc_mV"] is not None and e["rvc_mV"] is not None and e["rvc_mV"] >= e["mvc_mV"]:
            flags.append({"sensor": s, "flag": "rvc_not_below_mvc", "mvc_mV": e["mvc_mV"], "rvc_mV": e["rvc_mV"]})
        if e["mvc_mV"] is None:
            flags.append({"sensor": s, "flag": "no_mvc"})
    return {"version": VERSION, "written": time.strftime("%Y-%m-%d %H:%M:%S"), "params": dict(p), "sources": SOURCES,
            "method": "values with the processing chain of emg_process.py; each sensor only from its target tests "
                      "(LES, MF: erector spinae + multifidus tests; OB: oblique tests; user 2026-12-12)",
            "sensors": sensors, "flags": flags, "n_reps": len(reps)}


# ---------------------------------------------------------------- time axis and phases
def _pc_to_imu(folder):
    """a in IMU time = PC time - a (smallest pc_time_s - board time over the IMU rows); the same rule and file as
    review_data._pc_to_imu / _imu_path, repeated here so that this module does not import the Review module."""
    path = os.path.join(folder, "imu_filled.csv")
    path = path if os.path.isfile(path) else os.path.join(folder, "imu.csv")
    try:
        with open(path, newline="") as f:
            rd = csv.reader(f)
            head = next(rd)
            it, ip = head.index("t_us"), head.index("pc_time_s")
            t0, best = None, None
            for r in rd:
                try:
                    tu, pc = int(r[it]), float(r[ip])
                except (ValueError, IndexError):
                    continue
                t0 = tu if t0 is None else t0
                d = pc - (tu - t0) / 1e6
                best = d if best is None or d < best else best
            return best
    except (OSError, StopIteration, ValueError):
        return None


def emg_t0(folder, ej):
    """(IMU time of EMG sample 0, source text); as review_data._emg."""
    tap = _json(os.path.join(folder, "emg_sync_tap.json"))
    if tap and tap.get("offset_s") is not None:
        return float(tap["offset_s"]), "sync tap (emg_sync_tap.json)"
    win = (ej.get("sync") or {}).get("emg_t0_window") or [None, None]
    pc0 = win[1] if win[1] is not None else win[0]
    a = _pc_to_imu(folder)
    if pc0 is None or a is None:
        return None, "unknown (no PC times)"
    return pc0 - a, "PC clock, emg_t0_window[1] (late by the unknown Trigno pipeline delay)"


def _inclination(folder):
    """(t, angle deg, sensor) of the trunk inclination change (see the module text), None without a usable IMU."""
    path = os.path.join(folder, "imu_filled.csv")
    path = path if os.path.isfile(path) else os.path.join(folder, "imu.csv")
    try:
        with open(path, newline="") as f:
            rd = csv.reader(f)
            head = next(rd)
            rows = [r for r in rd if len(r) == len(head)]
    except (OSError, StopIteration):
        return None
    if not rows or "t_us" not in head:
        return None
    col = {h: i for i, h in enumerate(head)}

    def num(r, i):
        try:
            return float(r[i])
        except ValueError:
            return np.nan
    t_us = np.array([num(r, col["t_us"]) for r in rows])
    t = (t_us - t_us[0]) / 1e6
    for s in INCL_SENSORS:
        if not all(f"{s}_{c}" in col for c in "wxyz"):
            continue
        w, x, y, z = (np.array([num(r, col[f"{s}_{c}"]) for r in rows]) for c in "wxyz")
        ok = np.isfinite(w) & ((w * w + x * x + y * y + z * z) > 0.5)
        if f"{s}_ok" in col:
            ok &= np.array([num(r, col[f"{s}_ok"]) == 1 for r in rows])
        if ok.mean() < 0.8:
            continue
        # world up (0, 0, 1) in the sensor frame: third row of the rotation matrix of q (sensor -> world)
        g = np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], axis=1)
        g[~ok] = np.nan
        first = ok & (t <= t[0] + 1.0)
        if not first.any():
            continue
        g0 = np.nanmedian(g[first], axis=0)
        g0 /= np.linalg.norm(g0)
        with np.errstate(invalid="ignore"):
            a = np.degrees(np.arccos(np.clip(g @ g0 / np.linalg.norm(g, axis=1), -1, 1)))
        return t, a, s
    return None


def flexion_phases(t, a, p=P):
    """Repetitions of a forward bend from the trunk inclination a(t): list of {rep, standing deg, peak deg,
    flexion [t0, t1], full [t0, t1], extension [t0, t1]}. Lab thresholds (P): a repetition = angle above standing +
    rep_frac x range; movement starts / ends at move_frac of that repetition's own range, full flexion = full_frac."""
    ok = np.isfinite(a)
    if ok.mean() < 0.8 or len(a) < 10:
        return []
    a = np.interp(np.arange(len(a)), np.flatnonzero(ok), a[ok])
    dt = np.median(np.diff(t))
    base = float(np.median(a[t <= t[0] + 1.0]))
    top = float(np.percentile(a, 95))
    if top - base < p["min_range_deg"]:
        return []
    reps = []
    for i0, i1 in _runs(a > base + p["rep_frac"] * (top - base)):
        if (i1 - i0) * dt < 0.3:
            continue
        pk = i0 + int(np.argmax(a[i0:i1]))
        rng = a[pk] - base
        lvl_m, lvl_f = base + p["move_frac"] * rng, base + p["full_frac"] * rng
        s = pk
        while s > 0 and a[s - 1] > lvl_m:
            s -= 1
        e = pk
        while e < len(a) - 1 and a[e + 1] > lvl_m:
            e += 1
        f0 = pk
        while f0 > s and a[f0 - 1] >= lvl_f:
            f0 -= 1
        f1 = pk
        while f1 < e and a[f1 + 1] >= lvl_f:
            f1 += 1
        if reps and s <= reps[-1]["_e"]:
            continue
        reps.append({"rep": len(reps) + 1, "standing_deg": round(base, 2), "peak_deg": round(float(a[pk]), 2),
                     "flexion": [float(t[s]), float(t[f0])], "full": [float(t[f0]), float(t[f1])],
                     "extension": [float(t[f1]), float(t[e])], "_e": e})
    for r in reps:
        r.pop("_e")
    return reps


# ---------------------------------------------------------------- outcomes of one trial
def _idx(t, t0, fs, n):
    return max(0, min(n, int(round((t - t0) * fs))))


def _stats(env, j, i0, i1, ref):
    seg = env[i0:i1, j]
    fin = seg[np.isfinite(seg)]
    if not fin.size or not ref:
        return None, None
    return round(100.0 * float(fin.mean()) / ref, 3), round(100.0 * float(np.percentile(fin, 95)) / ref, 3)


def _frr(env, j, fs, a, b, c, d, win_s):
    """(largest win_s moving mean of env in [a, b)) / (mean of env in [c, d)); None when a part has no value."""
    k = max(1, int(round(win_s * fs)))
    seg, full = env[a:b, j], env[c:d, j]
    if not np.isfinite(full).any() or not np.isfinite(seg).any():
        return None, False
    den = float(np.nanmean(full))
    short = b - a < k
    if short:
        num = float(np.nanmean(seg))
    else:
        v = np.where(np.isfinite(seg), seg, 0.0)
        g = np.isfinite(seg).astype(float)
        cs, cn = np.concatenate([[0], np.cumsum(v)]), np.concatenate([[0], np.cumsum(g)])
        s, m = cs[k:] - cs[:-k], cn[k:] - cn[:-k]
        with np.errstate(invalid="ignore", divide="ignore"):
            mm = np.where(m >= 0.5 * k, s / m, np.nan)
        num = float(np.nanmax(mm)) if np.isfinite(mm).any() else None
    if num is None or den <= 0:
        return None, short
    return round(num / den, 3), short


def trial_outcomes(folder, refs, p=P, shift_s=0.0):
    """emg_processed.json content of one task trial (None without EMG). shift_s moves the EMG on the IMU time axis
    (validation V9)."""
    pr = process_recording(folder, p)
    if pr is None:
        return None
    fs, env, mask, names = pr["fs"], pr["env"], pr["mask"], pr["names"]
    n = len(env)
    meta = _json(os.path.join(folder, "session.json")) or {}
    task = meta.get("task", "")
    t0, t0_src = emg_t0(folder, pr["ej"])
    if t0 is not None:
        t0 += shift_s
    incl_sensor = None
    phases = [{"phase": "trial", "rep": None, "t": [t0 if t0 is not None else 0.0, (t0 or 0.0) + n / fs]}]
    reps = []
    if task == "flexion" and t0 is not None:
        k = _inclination(folder)
        if k:
            incl_sensor = k[2]
            reps = flexion_phases(k[0], k[1], p)
            for r in reps:
                for ph in ("flexion", "full", "extension"):
                    phases.append({"phase": ph, "rep": r["rep"], "t": r[ph]})
    sens = (refs or {}).get("sensors") or {}
    chans = []
    for j, nm in enumerate(names):
        rf = sens.get(nm) or {}
        mvc, rvc, rest = rf.get("mvc_mV"), rf.get("rvc_mV"), rf.get("rest_mV")
        rows = []
        for ph in phases:
            i0, i1 = _idx(ph["t"][0], t0 or 0.0, fs, n), _idx(ph["t"][1], t0 or 0.0, fs, n)
            if i1 <= i0:
                continue
            mean_mvc, p95_mvc = _stats(env, j, i0, i1, mvc)
            mean_rvc, _ = _stats(env, j, i0, i1, rvc)
            seg = env[i0:i1, j]
            rows.append({"phase": ph["phase"], "rep": ph["rep"], "t": [round(ph["t"][0], 3), round(ph["t"][1], 3)],
                         "mean_mV": round(float(np.nanmean(seg)), 6) if np.isfinite(seg).any() else None,
                         "mean_pct_mvc": mean_mvc, "p95_pct_mvc": p95_mvc, "mean_pct_rvc": mean_rvc,
                         "masked_pct": round(100.0 * float(mask[i0:i1, j].mean()), 2)})
        frr = []
        for r in reps:
            ix = lambda tt: _idx(tt, t0, fs, n)   # noqa: E731
            f, fs_short = _frr(env, j, fs, ix(r["flexion"][0]), ix(r["flexion"][1]), ix(r["full"][0]), ix(r["full"][1]), p["frr_win_s"])
            e, es_short = _frr(env, j, fs, ix(r["extension"][0]), ix(r["extension"][1]), ix(r["full"][0]), ix(r["full"][1]), p["frr_win_s"])
            frr.append({"rep": r["rep"], "frr": f, "err": e, "flexion_shorter_than_window": fs_short,
                        "extension_shorter_than_window": es_short, "full_s": round(r["full"][1] - r["full"][0], 3)})
        flags = []
        if mvc is None:
            flags.append("no MVC reference")
        if mvc and np.isfinite(env[:, j]).any() and 100.0 * float(np.nanmax(env[:, j])) / mvc > 100.0:
            flags.append("above 100 % MVC: check the MVC reference")
        if rest and np.isfinite(env[:, j]).any() and np.nanpercentile(env[:, j], 95) < 2 * rest:
            flags.append("low signal: 95th percentile below 2 x rest")
        if mask[:, j].all():
            flags.append("no usable samples")
        chans.append({"name": nm, "ref": {"mvc_mV": mvc, "rvc_mV": rvc, "rvc_test": rf.get("rvc_test"), "rest_mV": rest,
                                          "mvc_from": rf.get("mvc_from")},
                      "masked_pct": round(100.0 * float(mask[:, j].mean()), 3),
                      "marks": [{"t": [round((t0 or 0.0) + a / fs, 3), round((t0 or 0.0) + b / fs, 3)], "kind": kd,
                                 "peak_mV": round(pk, 3)} for a, b, kd, pk in pr["marks"].get(j, [])],
                      "phases": rows, "frr": frr,
                      "frr_mean": _mean([x["frr"] for x in frr]), "err_mean": _mean([x["err"] for x in frr]),
                      "flags": flags})
    return {"version": VERSION, "written": time.strftime("%Y-%m-%d %H:%M:%S"), "trial": os.path.basename(folder),
            "task": task, "fs": fs, "n_samples": n, "t0": None if t0 is None else round(t0, 4), "t0_src": t0_src,
            "shift_s": shift_s, "params": dict(p), "sources": SOURCES,
            "chain": f"marks (artefact |x| >= {p['art_mv']:g} mV, -{p['pre_s'] * 1000:.0f} / +{p['post_s'] * 1000:.0f} ms; "
                     f"zero runs >= {p['zero_run_s'] * 1000:.0f} ms) -> "
                     f"mean removed -> high-pass Butterworth {p['hp_order']}th order {p['hp_hz']:g} Hz zero lag -> "
                     f"{p['env_s'] * 1000:.0f} ms RMS of unmarked samples -> % of the MVC / RVC references in "
                     f"mvc_rvc/{REF_NAME}",
            "phase_signal": None if incl_sensor is None else f"trunk inclination of {incl_sensor} (gravity direction "
                                                             f"against the first second)",
            "reps": reps, "channels": chans}


def _mean(v):
    v = [x for x in v if x is not None]
    return round(sum(v) / len(v), 3) if v else None


# ---------------------------------------------------------------- a participant
CSV_COLS = ["date", "subject", "trial", "task", "channel", "phase", "rep", "t_start_s", "t_end_s", "mean_mV",
            "mean_pct_mvc", "p95_pct_mvc", "mean_pct_rvc", "masked_pct", "frr", "err", "flags"]


def subject_dir_of(folder):
    """The participant folder of a trial or of an MVC / RVC rep."""
    d = os.path.dirname(os.path.abspath(folder))
    return os.path.dirname(d) if os.path.basename(d) == "mvc_rvc" else d


def task_trials(subject_dir):
    return sorted(d for d in glob.glob(os.path.join(subject_dir, "*"))
                  if os.path.isfile(os.path.join(d, "emg.json")) and os.path.isfile(os.path.join(d, "session.json")))


def process_subject(subject_dir, p=P, log=None):
    """Process every EMG trial of a participant; writes the three result files. Returns a summary dict."""
    t_start = time.time()
    trials = task_trials(subject_dir)
    if not trials:
        return {"ok": False, "error": "no trial with EMG for this participant (participants without EMG are not analysed)"}
    refs = references(subject_dir, p)
    if refs:
        _write_json(os.path.join(subject_dir, "mvc_rvc", REF_NAME), refs)
    rows, done, flags = [], 0, []
    date = os.path.basename(os.path.dirname(subject_dir))
    subject = os.path.basename(subject_dir)
    for d in trials:
        res = trial_outcomes(d, refs, p)
        if res is None:
            continue
        _write_json(os.path.join(d, JSON_NAME), res)
        done += 1
        if log:
            log(f"EMG processed: {os.path.basename(d)}")
        for ch in res["channels"]:
            if ch["flags"]:
                flags.append({"trial": res["trial"], "channel": ch["name"], "flags": ch["flags"]})
            frr = {x["rep"]: x for x in ch["frr"]}
            for r in ch["phases"]:
                fr = frr.get(r["rep"]) if r["phase"] == "full" else None
                rows.append([date, subject, res["trial"], res["task"], ch["name"], r["phase"],
                             "" if r["rep"] is None else r["rep"], r["t"][0], r["t"][1], _cell(r["mean_mV"]),
                             _cell(r["mean_pct_mvc"]), _cell(r["p95_pct_mvc"]), _cell(r["mean_pct_rvc"]), r["masked_pct"],
                             _cell(fr["frr"]) if fr else "", _cell(fr["err"]) if fr else "",
                             "; ".join(ch["flags"]) if r["phase"] == "trial" else ""])
    out = os.path.join(subject_dir, subject + OUT_SUFFIX)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLS)
        w.writerows(rows)
    return {"ok": True, "trials": done, "references": bool(refs), "csv": os.path.basename(out),
            "ref_flags": (refs or {}).get("flags", []), "flags": flags, "seconds": round(time.time() - t_start, 1)}


def _cell(v):
    return "" if v is None else v


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- Review page
def review_payload(folder, bin_s, nb):
    """For review_data._emg: the processed envelope binned like the page's EMG rows (bin_s, nb bins) plus marks,
    phases and outcomes from emg_processed.json; None when the trial was not processed."""
    res = _json(os.path.join(folder, JSON_NAME))
    if not res:
        return None
    p = dict(P)
    p.update({k: v for k, v in (res.get("params") or {}).items() if k in P})
    pr = process_recording(folder, p)
    if pr is None:
        return None
    fs, env = pr["fs"], pr["env"]
    per = max(1, int(round(bin_s * fs)))
    m = min(nb, len(env) // per)
    with warnings.catch_warnings():                 # a bin inside a marked span is all NaN: no value there, on purpose
        warnings.simplefilter("ignore", RuntimeWarning)
        eb = np.nanmean(env[:m * per].reshape(m, per, -1), axis=1) if m else np.zeros((0, env.shape[1]))
    chans = {}
    for j, c in enumerate(res["channels"]):
        mvc = (c.get("ref") or {}).get("mvc_mV")
        v = eb[:, j] / mvc * 100.0 if mvc else eb[:, j]
        chans[c["name"]] = {"env": [None if not np.isfinite(x) else round(float(x), 3) for x in v],
                            "unit": "% MVC" if mvc else "mV", "marks": c["marks"], "flags": c["flags"],
                            "frr_mean": c.get("frr_mean"), "err_mean": c.get("err_mean"), "ref": c.get("ref"),
                            "masked_pct": c.get("masked_pct"),
                            "trial": next((r for r in c["phases"] if r["phase"] == "trial"), None)}
    return {"written": res.get("written"), "chain": res.get("chain"), "reps": res.get("reps") or [],
            "phase_signal": res.get("phase_signal"),
            "t0": res.get("t0"), "channels": chans}


if __name__ == "__main__":                          # by hand, the same as Data review · Process EMG
    import sys
    if len(sys.argv) < 2:
        sys.exit("usage: python host/emg_process.py <participant folder, e.g. data/261207/S015> ...")
    for arg in sys.argv[1:]:
        print(json.dumps(process_subject(os.path.abspath(arg), log=print), indent=1))
