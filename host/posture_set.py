"""One valid calibration set per participant session, and the participant's standing posture computed from it.

The user (2026-12-11): "keep one recording of successful jig, static, bending recording to calculate individual posture".
The tilt of the IMUs in the still hold is the participant's own standing posture. The joint angles of a trial are zero in
the still hold, so they do not contain it; it comes only from the still hold measured in the jig-aligned frame (the jig
makes the sensor frames parallel, the still hold records how far apart they are on the body, the forward bend gives the
body's left-right axis to express it in).

Files in data/<date>/<subject>/ (none of them changes imu.csv or spine_cal.json):
  posture_set.json      "current": the kept set (jig values, still hold q0 + alignment, forward bend B, the checks, the
                        posture); "candidate": the newest still hold / bend and why it is or is not kept;
                        "later_valid": later sets that also passed (noted, not used)
  static/               the kept set, complete: the still-hold and forward-bend trial folders (copies), jig_capture.json
                        (raw jig samples), jig_alignment.json (jig values used), calibration_set.json, static_posture.csv
  jig_captures/jig_<time>.json   every jig capture with its raw quaternion samples (server.py, /api/info jig_alignment)

A set is kept ("valid") when all of these hold, else the earlier kept set stays and the candidate says what failed:
  jig_ok          the jig did not move during the capture (every IMU < 1.5 deg from its mean). Tilt to the reference is
                  not checked: the pods are taken as placed well (user, 2026-12-12) and the offset removes it
  heading_jig     every IMU's heading in the still hold comes straight from that jig capture: no IMU restarted between
                  the jig and the still hold (no standing-posture, forward-bend or magnetometer heading, no re-zero)
  still_no_restart / bend_no_restart   no IMU restarted (new heading) during the still-hold / forward-bend recording
  bend_done       a forward bend with this still hold (bend_from_recording: peak >= 15 deg)
  bend_twist      twist in the bend <= 25 deg (the GUI's existing warning limit; lab threshold, no literature source)
The FIRST set that passes is kept and copied to static/; a newer set never replaces it (user, 2026-12-12), nor does an
attempt that fails or a still hold without a bend yet.

Posture (each adjacent pair of IMUs, upper relative to lower): rel = conj(q0_lo) * q0_up of the jig-aligned still-hold
quaternions, expressed in the lower segment's body axes (M = conj(q0_lo) * B, R = conj(M) * rel * M), intrinsic X-Y-Z
angles: flexion (+ forward), lateral bend (+ left), axial rotation (+ left); 0 = the two sensors parallel as in the jig.
Kyphosis = flexion of T1 relative to T12, lordosis = - flexion of T12 relative to S2: the same definition as
spine_export.py kyphosis_deg / lordosis_deg (spinemath.js curvature), here at the still hold. Relative angles of IMUs on
the back for kyphosis / lordosis: Paloschi et al. 2021, Sensors 21(19):6610, doi 10.3390/s21196610 (T3, T12, S1; RMSE
<= 5.6 deg against motion capture); Kim et al. 2024, J Clin Med 13(9):2728, doi 10.3390/jcm13092728 (T12 and S2, relative
angle about the mediolateral axis). The segment rows (T1-T7 ... L5-S2) apply the same relative-angle method to each
adjacent pair; they are angles between the sensor housings on the skin, not between vertebrae, and assume every pod sits
on the back the same way round as in the jig (a housing turned on the skin goes into lateral / axial 1:1).
"""
import csv
import json
import os
import time

import numpy as np

import spine_export as se

FILE, CSV_FILE, STATIC_DIR = "posture_set.json", "static_posture.csv", "static"
FORMAT = 1
JIG_MOVED_MAX_DEG = 1.5          # app.js jig capture: largest deviation from the mean (lab threshold, no source)
BEND_TWIST_MAX_DEG = 25.0         # app.js shows "use a straighter trial" above this (lab threshold, no source)
ALIGN_TOL = 1e-4                  # align equal to the jig's q_world_offset (6-decimal file values)


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, p)


def _same_q(a, b, tol=ALIGN_TOL):
    if a is None or b is None:
        return False
    a, b = np.asarray(a, float), np.asarray(b, float)
    return bool(min(np.abs(a - b).max(), np.abs(a + b).max()) < tol)


def restarts_in(folder):
    """IMUs that restarted with a new heading during a recording (events.csv rows written by server._restart_event)."""
    out = []
    try:
        with open(os.path.join(folder, "events.csv"), newline="", encoding="utf-8") as f:
            for row in csv.reader(f):
                if len(row) >= 5 and row[3] == "imu_restart" and "restarted, new heading" in row[4]:
                    n = row[4].split(" ", 1)[0]
                    if n not in out:
                        out.append(n)
    except OSError:
        pass
    return out


def posture(q0, B, cal_map=None):
    """Standing posture from jig-aligned still-hold quaternions q0 {imu: [w,x,y,z]} and body axes B.
    {"layout", "pairs": [{"up", "lo", "flex_deg", "lat_deg", "axial_deg"}], "kyphosis_deg", "lordosis_deg"}."""
    names = list(q0)
    layout = se.layout_for(names)
    if layout is None or not B:
        return None
    m = se.seg_map(layout, cal_map, names)
    pod = lambda s: m.get(s) or s                                                     # noqa: E731
    Bq = np.asarray(B, float)
    Q = {s: np.asarray(q0[pod(s)], float) for s in layout["sensors"] if pod(s) in q0}

    def angles(up, lo):
        M = se.qmul(se.qconj(Q[lo]), Bq)
        R = se.qmul(se.qmul(se.qconj(M), se.qmul(se.qconj(Q[lo]), Q[up])), M)
        return [round(float(v), 3) for v in se.euler_xyz(R)]

    present = [s for s in layout["sensors"] if s in Q]
    pairs = []
    for up, lo in zip(present, present[1:]):
        f, la, ax = angles(up, lo)
        pairs.append({"up": up, "lo": lo, "imu_up": pod(up), "imu_lo": pod(lo), "flex_deg": f, "lat_deg": la, "axial_deg": ax})
    spec = layout["angles"]

    def curve(c, sign):
        if not c or c["up"] not in Q or c["lo"] not in Q:
            return None
        return round(sign * angles(c["up"], c["lo"])[0], 3) + 0.0
    return {"layout": layout["key"], "pairs": pairs,
            "kyphosis_deg": curve(spec.get("kyphosis"), 1), "lordosis_deg": curve(spec.get("lordosis"), -1),
            "kyphosis": spec.get("kyphosis"), "lordosis": spec.get("lordosis")}


def _still_part(cal, jig, folder_of):
    """What the set needs from the still hold, judged when the still hold is taken (a later re-zero changes align)."""
    src = cal.get("source") or {}
    rel = src.get("still")
    jimus = (jig or {}).get("imus") or {}
    heads = {}
    for n in cal.get("q0") or {}:
        j = jimus.get(n) or {}
        a = (cal.get("align") or {}).get(n)
        if n in (cal.get("jig_lost") or []):
            heads[n] = "lost"
        elif n in (cal.get("heading_standing") or []):
            heads[n] = "standing posture"
        elif n in (cal.get("heading_bend") or {}):
            heads[n] = "forward bend"
        elif j.get("before_mag_bridge"):
            heads[n] = "magnetometer bridge"
        elif _same_q(a, j.get("q_world_offset")) and (cal.get("align_when") == (jig or {}).get("when")):
            heads[n] = "jig"
        else:
            heads[n] = "re-zeroed"
    folder = folder_of(rel) if rel else None
    return {"rel": rel, "when": cal.get("when"), "window_s": src.get("still_window_s"), "moved_deg": src.get("still_moved_deg"),
            "q0": cal.get("q0"), "align": cal.get("align"), "align_when": cal.get("align_when"), "heading_from": heads,
            "restarts": restarts_in(folder) if folder else [],
            "jig": {"when": (jig or {}).get("when"), "ok": (jig or {}).get("ok"), "reference": (jig or {}).get("reference"),
                    "seconds": (jig or {}).get("seconds"), "capture_file": (jig or {}).get("capture_file"),
                    "imus": {n: {k: v.get(k) for k in ("q_mean", "q_world_offset", "still_max_deg", "tilt_to_ref_deg", "samples")}
                             for n, v in jimus.items() if isinstance(v, dict)}}}


def jig_ok(jig):
    """The jig capture passed: every IMU moved < JIG_MOVED_MAX_DEG during it. Tilt vs ref is not checked: the pods are
    taken as placed well (user, 2026-12-12) and the jig offset removes their tilt. Captures saved before that carry
    ok=false for tilt alone, so the stored per-IMU still_max_deg is judged again here."""
    imus = [v for v in (jig.get("imus") or {}).values() if isinstance(v, dict)]
    if not jig.get("when") or not imus:
        return False
    if all(v.get("still_max_deg") is None for v in imus):
        return bool(jig.get("ok"))
    return all(v.get("still_max_deg") is None or v["still_max_deg"] < JIG_MOVED_MAX_DEG for v in imus)


def checks(s):
    st, bd = s.get("still") or {}, s.get("bend")
    bad_head = {n: h for n, h in (st.get("heading_from") or {}).items() if h != "jig"}
    jok = jig_ok(st.get("jig") or {})
    out = [
        {"key": "jig_ok", "ok": jok, "text": "jig capture passed its check" if jok
         else "the jig moved during its capture (>= 1.5 deg)" if (st.get("jig") or {}).get("when") else "no jig alignment"},
        {"key": "heading_jig", "ok": bool(st.get("heading_from")) and not bad_head,
         "text": "every heading from the jig" if not bad_head else
         "IMU restarted between jig and still hold: " + ", ".join(f"{n} ({h})" for n, h in sorted(bad_head.items()))},
        {"key": "still_no_restart", "ok": not st.get("restarts"),
         "text": "no restart in the still hold" if not st.get("restarts") else "restart during the still hold: " + ", ".join(st["restarts"])},
        {"key": "bend_done", "ok": bool(bd), "text": "forward bend done" if bd else "forward bend not done yet"},
    ]
    if bd:
        out.append({"key": "bend_no_restart", "ok": not bd.get("restarts"),
                    "text": "no restart in the bend" if not bd.get("restarts") else "restart during the bend: " + ", ".join(bd["restarts"])})
        tw = bd.get("twist_deg")
        out.append({"key": "bend_twist", "ok": tw is not None and tw <= BEND_TWIST_MAX_DEG,
                    "text": f"twist in the bend {tw} deg (limit {BEND_TWIST_MAX_DEG:g})"})
    return out


def update(subject_dir, cal, jig, folder_of, now=None):
    """Called after every change of the participant's spine_cal.json. Returns the file's content (or None)."""
    if not subject_dir or not cal or not cal.get("q0"):
        return read(subject_dir)
    p = os.path.join(subject_dir, FILE)
    doc = _read(p) or {"format": FORMAT, "current": None, "candidate": None, "later_valid": []}
    cand = doc.get("candidate") or {}
    src = cal.get("source") or {}
    old_still = cand.get("still") or {}
    if old_still.get("rel") == src.get("still") and old_still.get("q0") and _q0_same(old_still["q0"], cal["q0"]):
        still = old_still                                     # same still hold: keep what was judged when it was taken
    else:
        still, cand = _still_part(cal, jig, folder_of), {}
    bend = None
    if cal.get("B") and src.get("bend"):
        ob = cand.get("bend") or {}
        if ob.get("rel") == src["bend"] and _same_q(ob.get("B"), cal["B"]):
            bend = ob
        else:
            f = folder_of(src["bend"])
            bend = {"rel": src["bend"], "B": cal["B"], "peak_deg": src.get("bend_peak_deg"), "twist_deg": src.get("bend_twist_deg"),
                    "restarts": restarts_in(f) if f else [], "taken": _iso(now)}
    cand = {"still": still, "bend": bend, "map": cal.get("map"), "seen": _iso(now)}
    cand["checks"] = checks(cand)
    cand["valid"] = all(c["ok"] for c in cand["checks"])
    cand["posture"] = posture(still["q0"], bend["B"], cal.get("map")) if bend else None
    cur = doc.get("current") or {}
    same_as_cur = bool(cur) and (cur.get("still") or {}).get("rel") == still.get("rel") and (cur.get("bend") or {}).get("rel") == (bend or {}).get("rel") \
        and _same_q((cur.get("bend") or {}).get("B"), (bend or {}).get("B"))
    changed = False
    if cand["valid"] and not cur:
        # the FIRST complete set is kept; a newer one never replaces it (user, 2026-12-12 00:17 KST: "newer one should
        # not replace older one. one complete set of data should be saved in 'static' folder")
        doc["current"] = dict(cand, kept=_iso(now))
        changed = True
    elif cand["valid"] and not same_as_cur:
        later = list(doc.get("later_valid") or [])
        if not any((x.get("still") or {}).get("rel") == still.get("rel") and (x.get("bend") or {}).get("rel") == bend["rel"] for x in later):
            doc["later_valid"] = later + [dict(cand, noted=_iso(now))]
    cand["is_kept"] = same_as_cur or changed
    doc["candidate"] = cand
    doc["format"] = FORMAT
    doc["note"] = ("current = the kept calibration set (the first jig + still hold + forward bend of this participant folder that "
                   "passed every check), copied complete into static/, and the participant's standing posture from it; "
                   "candidate = the newest still hold / bend and its checks; later_valid = later sets that also passed "
                   "(not used). See host/posture_set.py for the definitions.")
    os.makedirs(subject_dir, exist_ok=True)
    if changed:
        doc["current"]["static_dir"] = save_static(subject_dir, doc["current"], folder_of)
    _write(p, doc)
    return doc


def save_static(subject_dir, cur, folder_of):
    """Copy the kept set complete into <subject>/static/: the still-hold and bend recordings (whole trial folders),
    the jig capture (raw samples when the GUI saved them) and the jig values used, the set and the posture.
    Never overwrites: an existing static/ folder (from another kept set) is left as it is and the copy goes to
    static_<time>/."""
    import shutil
    dst = os.path.join(subject_dir, STATIC_DIR)
    if os.path.exists(dst):
        dst = os.path.join(subject_dir, STATIC_DIR + "_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(dst)
    st, bd = cur["still"], cur["bend"]
    for rel in (st.get("rel"), bd.get("rel")):
        f = folder_of(rel) if rel else None
        if f and os.path.isdir(f):
            shutil.copytree(f, os.path.join(dst, os.path.basename(f)))
    jig = st.get("jig") or {}
    cap = os.path.join(subject_dir, jig["capture_file"]) if jig.get("capture_file") else None
    if cap and os.path.isfile(cap):
        shutil.copy2(cap, os.path.join(dst, "jig_capture.json"))
    _write(os.path.join(dst, "jig_alignment.json"), dict(jig, note="jig values of the kept set (copied from posture_set.json)"))
    _write(os.path.join(dst, "calibration_set.json"), dict(cur, note=(
        "the kept calibration set: jig (jig_alignment.json, jig_capture.json = raw samples when saved), still hold and "
        "forward bend (the trial folders here, copies of the originals in the participant folder), checks and posture "
        "(also static_posture.csv). Definitions: host/posture_set.py")))
    write_csv(dst, cur)
    return os.path.basename(dst)


def _q0_same(a, b):
    return set(a) == set(b) and all(_same_q(a[k], b[k], 1e-6) for k in a)


def _iso(t=None):
    import datetime
    return datetime.datetime.fromtimestamp(time.time() if t is None else t, datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def write_csv(subject_dir, cur):
    po = (cur or {}).get("posture")
    if not po:
        return
    st, bd = cur["still"], cur["bend"]
    rows = [["angle", "upper", "lower", "flexion_deg", "lateral_bend_deg", "axial_rotation_deg", "value_deg"]]
    for r in po["pairs"]:
        rows.append([f"{r['up']}-{r['lo']}", r["up"], r["lo"], r["flex_deg"], r["lat_deg"], r["axial_deg"], ""])
    for k in ("kyphosis", "lordosis"):
        if po.get(k + "_deg") is not None:
            rows.append([k, po[k]["up"], po[k]["lo"], "", "", "", po[k + "_deg"]])
    rows.append([])
    rows.append(["# signs: flexion + forward, lateral bend + to the left, axial rotation + to the left (upper relative to lower, "
                 "lower segment's body axes); kyphosis + kyphotic, lordosis + lordotic; 0 = sensors parallel as in the jig"])
    rows.append([f"# jig {st['jig'].get('when')}, still hold {st.get('rel')}, forward bend {bd.get('rel')}; details in {FILE}"])
    with open(os.path.join(subject_dir, CSV_FILE), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def read(subject_dir):
    return _read(os.path.join(subject_dir, FILE)) if subject_dir else None


def summary(doc):
    """What the GUI shows (no quaternions)."""
    if not doc:
        return None

    def s(x):
        if not x:
            return None
        st, bd = x.get("still") or {}, x.get("bend") or {}
        return {"valid": x.get("valid"), "kept": x.get("kept"), "jig_when": (st.get("jig") or {}).get("when"),
                "still": st.get("rel"), "bend": bd.get("rel"), "checks": x.get("checks"), "posture": x.get("posture")}
    cand = s(doc.get("candidate"))
    if cand:
        cand["is_kept"] = bool((doc.get("candidate") or {}).get("is_kept"))
    cur = s(doc.get("current"))
    if cur:
        cur["static_dir"] = (doc.get("current") or {}).get("static_dir")
    return {"current": cur, "candidate": cand, "later_valid": len(doc.get("later_valid") or [])}
