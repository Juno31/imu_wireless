"""3D keypoints and trunk angles from the 2D keypoints of several calibrated cameras (markerless pose phase 2).
Runs in the pose environment (.pose_env: numpy, OpenCV, SciPy), not in the GUI's Python.

    python pose3d_worker.py --cal <camera_calibration.json> --kp '[["cam1", "<keypoints.csv>"], ...]'
                            --out-points <pose3d.csv> --out-angles <trunk_angles.csv>

Triangulation: for each frame and keypoint, every camera whose confidence is at least MIN_SCORE takes part; image
points are undistorted with the camera's lens model (cv2.undistortPoints) and the 3D point is the confidence-weighted
linear (DLT) solution. At least 2 cameras are needed. The reprojection error (px, mean over the cameras used) is
written next to each point. Gaps up to MAX_GAP frames are filled linearly, then every coordinate is low-pass filtered
(Butterworth, order 4, CUTOFF_HZ, forward and backward = zero lag). These three numbers are lab choices without a
source.

Segment frames (world: X, Y along the floor board, Z up; body axes as the Review page: X left, Y posterior, Z up):
  thorax  X = right shoulder -> left shoulder; Z = hip midpoint -> shoulder midpoint, made orthogonal to X
  pelvis  X = right hip -> left hip; Z = world vertical, made orthogonal to X. The hip keypoints lie on one line,
          so rotation about the hip axis (pelvic tilt) is not observable and is 0 by construction.
Robust triangulation (2026-12-12, camera self-calibration work): mvgeom.triangulate leaves out a camera that
disagrees by more than ROBUST_PX when three see the point; a point seen by two that still disagree is dropped. The
cameras' time offsets can be refined from the keypoints first (--sync refine; mvgeom.estimate_offsets): the default
for a self-calibration (which also stores the offsets it found for the trials it was made from), report-only for a
board calibration. Outputs besides the CSVs: <points>.json (units, scale status, cameras, offsets, quality:
reprojection per camera, segment-length variability, reconstruction success) and, when the calibration is metric,
an OpenSim marker file (.trc, millimetres, OpenSim axes X forward, Y up, Z right).

Angles = rotation since the reference (the mean keypoint positions over the first REF_S of the trial), expressed in
the body frame at the reference (X = left from the hips, Z = up), intrinsic X-Y-Z: flexion (+ forward), lateral bend
(+ left), axial rotation (+ left), as the IMU angles in Review (static/spinemath.js eulerXYZ).
"""
import argparse
import csv
import json
import os
import sys
import warnings

import numpy as np

MIN_SCORE = 0.3          # lab: keypoints below this confidence do not take part in the triangulation
MAX_GAP = 10             # lab: frames (83 ms at 119.88 fps) filled linearly; longer gaps stay empty
CUTOFF_HZ = 6.0          # lab: low-pass cut-off for the 3D coordinates
REF_S = 0.5              # lab: reference = first 0.5 s of the trial (the participant stands still at the start)
ROBUST_PX = 15.0         # lab (2026-12-12): with 3 cameras, a camera whose reprojection error at a point is above this
                         # is left out of that point (mvgeom.triangulate); 2-camera points above it are dropped
L_SH, R_SH, L_HIP, R_HIP = 5, 6, 11, 12


def read_kp(path):
    """keypoints.csv -> names, t [n], frames [n], array [n, k, 3] (x, y, s; NaN when empty)."""
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        head = next(r)
        names = [h[:-2] for h in head[3::3]]
        rows = list(r)
    t = np.array([float(x[1]) for x in rows])
    fr = np.array([int(x[0]) for x in rows])
    a = np.full((len(rows), len(names), 3), np.nan)
    for i, x in enumerate(rows):
        if x[3]:
            a[i] = np.array([float(v) if v else np.nan for v in x[3:]]).reshape(-1, 3)   # a cell may be empty
    return names, t, fr, a


def undistort(K, dist, pts):
    """[m, 2] pixels -> [m, 2] normalised image coordinates."""
    import cv2
    out = np.full(pts.shape, np.nan)
    ok = np.all(np.isfinite(pts), axis=1)
    if ok.any():
        out[ok] = cv2.undistortPoints(pts[ok].reshape(-1, 1, 2), np.asarray(K, float), np.asarray(dist, float)).reshape(-1, 2)
    return out


def triangulate(P, uv, w):
    """P [c, 3, 4] (normalised cameras), uv [m, c, 2], w [m, c] (0 = camera not used) -> X [m, 3] (NaN if < 2)."""
    m, c = w.shape
    A = np.zeros((m, 2 * c, 4))
    for j in range(c):
        ww = np.nan_to_num(w[:, j])[:, None]
        u = np.nan_to_num(uv[:, j, 0])[:, None]
        v = np.nan_to_num(uv[:, j, 1])[:, None]
        A[:, 2 * j] = ww * (u * P[j, 2] - P[j, 0])
        A[:, 2 * j + 1] = ww * (v * P[j, 2] - P[j, 1])
    _, _, vt = np.linalg.svd(A)
    X = vt[:, -1, :]
    X = X[:, :3] / X[:, 3:4]
    X[(w > 0).sum(axis=1) < 2] = np.nan
    return X


def reproj_px(cal_cams, X, pix, w):
    """Mean reprojection error (px) over the cameras used, per point."""
    import cv2
    err = np.zeros(len(X))
    n = np.zeros(len(X))
    ok = np.all(np.isfinite(X), axis=1)
    for j, (K, dist, R, t) in enumerate(cal_cams):
        use = ok & (w[:, j] > 0)
        if not use.any():
            continue
        rv, _ = cv2.Rodrigues(np.asarray(R, float))
        p, _ = cv2.projectPoints(X[use].reshape(-1, 1, 3), rv, np.asarray(t, float), np.asarray(K, float),
                                 np.asarray(dist, float))
        err[use] += np.linalg.norm(p.reshape(-1, 2) - pix[use, j], axis=1)
        n[use] += 1
    with np.errstate(invalid="ignore"):
        return np.where(n > 0, err / np.maximum(n, 1), np.nan)


def fill_and_filter(x, fps):
    """x [n] with NaN: gaps <= MAX_GAP filled linearly, then zero-lag Butterworth on each finite run."""
    from scipy.signal import butter, filtfilt
    x = x.copy()
    n = len(x)
    ok = np.isfinite(x)
    i = 0
    while i < n:                                    # fill short inner gaps
        if not ok[i]:
            j = i
            while j < n and not ok[j]:
                j += 1
            if 0 < i and j < n and j - i <= MAX_GAP:
                x[i:j] = np.interp(np.arange(i, j), [i - 1, j], [x[i - 1], x[j]])
            i = j
        else:
            i += 1
    b, a = butter(4, CUTOFF_HZ / (fps / 2.0))
    ok = np.isfinite(x)
    i = 0
    while i < n:
        if ok[i]:
            j = i
            while j < n and ok[j]:
                j += 1
            if j - i > 3 * max(len(a), len(b)):      # filtfilt's default padding needs this many samples
                x[i:j] = filtfilt(b, a, x[i:j])
            i = j
        else:
            i += 1
    return x


def _unit(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return v / n


def frames_from(P):
    """P [n, k, 3] keypoints -> thorax R [n, 3, 3], pelvis R [n, 3, 3] (columns = segment X, Y, Z in world)."""
    up = np.array([0.0, 0.0, 1.0])
    mid_sh = (P[:, L_SH] + P[:, R_SH]) / 2
    mid_hip = (P[:, L_HIP] + P[:, R_HIP]) / 2
    xt = _unit(P[:, L_SH] - P[:, R_SH])
    zt = mid_sh - mid_hip
    zt = _unit(zt - np.sum(zt * xt, axis=1, keepdims=True) * xt)
    yt = np.cross(zt, xt)
    xp = _unit(P[:, L_HIP] - P[:, R_HIP])
    zp = up - np.sum(up * xp, axis=1, keepdims=True) * xp
    zp = _unit(zp)
    yp = np.cross(zp, xp)
    return np.stack([xt, yt, zt], axis=2), np.stack([xp, yp, zp], axis=2)


def euler_xyz(R):
    """Rotation matrices [n, 3, 3] -> intrinsic X-Y-Z angles [n, 3] deg (same formulas as spinemath.js eulerXYZ)."""
    D = 180.0 / np.pi
    return np.stack([np.arctan2(-R[:, 1, 2], R[:, 2, 2]) * D, np.arcsin(np.clip(R[:, 0, 2], -1, 1)) * D,
                     np.arctan2(-R[:, 0, 1], R[:, 0, 0]) * D], axis=1)


def angles(P, fps):
    """3D keypoints [n, k, 3] -> dict of angle columns [n] (deg)."""
    Rt, Rp = frames_from(P)
    nref = max(1, int(round(REF_S * fps)))
    with warnings.catch_warnings():                  # keypoints other than the trunk may be empty throughout
        warnings.simplefilter("ignore", RuntimeWarning)
        Pref = np.nanmean(P[:nref], axis=0)[None]
    Rt0, Rp0 = frames_from(Pref)
    # body frame at the reference: X = left from the hips, Z = up, Y = Z x X (posterior)
    B = Rp0[0].copy()
    B[:, 0] = _unit(np.array([B[0, 0], B[1, 0], 0.0]))
    B[:, 2] = [0.0, 0.0, 1.0]
    B[:, 1] = np.cross(B[:, 2], B[:, 0])

    def seg(R, R0):                                  # B^T (R R0^T) B: rotation since the reference, in body axes
        return np.einsum("ji,njk,lk,lm->nim", B, R, R0[0], B)
    st, sp = seg(Rt, Rt0), seg(Rp, Rp0)
    rel = np.einsum("nji,njk->nik", sp, st)          # thorax relative to pelvis: sp^T st
    out = {}
    for name, R in (("thorax", st), ("pelvis", sp), ("thorax_pelvis", rel)):
        e = euler_xyz(R)
        for k, lab in enumerate(("flex", "lat", "axial")):
            out[f"{name}_{lab}_deg"] = e[:, k]
    del out["pelvis_flex_deg"]                        # pelvic tilt is not observable from the hip keypoints
    return out


def offsets_for(cal, trial, names):
    """Offsets (s) a self-calibration found for this trial, or None."""
    tr = ((cal.get("sync") or {}).get("trials") or {}).get(trial)
    if not tr:
        return None
    return [float((tr.get(nm) or {}).get("offset_s") or 0.0) for nm in names]


def write_trc(path, t, names, X, fps):
    """OpenSim marker file: tab separated, millimetres; world (X left, Y posterior, Z up) -> OpenSim (X forward,
    Y up, Z right) = (-Y, Z, -X). Format as in the OpenSim documentation "Marker (.trc) Files"."""
    n = len(t)
    Xo = np.stack([-X[..., 1], X[..., 2], -X[..., 0]], axis=-1) * 1000.0
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write(f"PathFileType\t4\t(X/Y/Z)\t{os.path.basename(path)}\n")
        f.write("DataRate\tCameraRate\tNumFrames\tNumMarkers\tUnits\tOrigDataRate\tOrigDataStartFrame\tOrigNumFrames\n")
        f.write(f"{fps:.5f}\t{fps:.5f}\t{n}\t{len(names)}\tmm\t{fps:.5f}\t1\t{n}\n")
        f.write("Frame#\tTime\t" + "\t\t\t".join(names) + "\t\t\n")
        f.write("\t\t" + "\t".join(f"X{i + 1}\tY{i + 1}\tZ{i + 1}" for i in range(len(names))) + "\n\n")
        for r in range(n):
            vals = []
            for i in range(len(names)):
                vals += ["" if not np.isfinite(Xo[r, i, 0]) else f"{v:.3f}" for v in Xo[r, i]]
            f.write(f"{r + 1}\t{t[r] - t[0]:.6f}\t" + "\t".join(vals) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--cal", required=True)
    ap.add_argument("--kp", required=True, help='json [["cam1", "path.csv"], ...]')
    ap.add_argument("--out-points", required=True)
    ap.add_argument("--out-angles", required=True)
    ap.add_argument("--trial", default="", help="trial name (offsets stored by a self-calibration)")
    ap.add_argument("--sync", choices=["auto", "refine", "keep"], default="auto",
                    help="auto: refine for a self-calibration, keep (report only) for a board calibration")
    ap.add_argument("--trc", help="OpenSim .trc path (written only with a metric calibration)")
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mvgeom as mg
    with open(a.cal, encoding="utf-8") as f:
        cal = json.load(f)
    pairs = json.loads(a.kp)
    names, t, fr, arrs, cams, cnames = None, None, None, [], [], []
    for cam, path in pairs:
        nm, tt, ff, arr = read_kp(path)
        if names is None:
            names, t, fr = nm, tt, ff
        elif len(tt) != len(t) or np.max(np.abs(tt - t)) > 1e-6:
            raise SystemExit(f"{cam}: its keypoints are not on the same time base as {pairs[0][0]}")
        I, E = cal["intrinsics"][cam], cal["extrinsics"][cam]
        cams.append(dict(K=np.asarray(I["K"], float), dist=np.asarray(I["dist"], float), R=np.asarray(E["R"], float),
                         t=np.asarray(E["t"], float)))
        cnames.append(cam)
        arrs.append(arr)
    n, k, c = len(t), len(names), len(cams)
    fps = 1.0 / np.median(np.diff(t)) if n > 1 else 1.0
    obs = np.stack(arrs, axis=2)                                   # [n, k, c, 3]
    obs, jumps = mg.drop_jumps(obs)                                # detector jumps (mvgeom.jump_mask) out first
    is_self = cal.get("method") == "self"
    metric = bool((cal.get("scale") or {"metric": True}).get("metric", True))
    # time offsets
    sync = {"mode": a.sync, "applied_s": None, "estimated_s": None}
    stored = offsets_for(cal, a.trial, cnames) if is_self else None
    if c >= 2 and n > 50:
        try:
            est = mg.estimate_offsets(obs, cams, ref=0, max_frames=6.0, min_score=MIN_SCORE)
            sync["estimated_s"] = {cnames[j]: (None if e is None else round(-e["offset_frames"] / fps, 5))
                                   for j, e in est.items()}
            sync["estimated_at_search_edge"] = [cnames[j] for j, e in est.items() if e and e["at_edge"]]
        except Exception as e:  # noqa: BLE001  (too little data in the trial)
            sync["estimate_error"] = str(e)
            est = {}
    else:
        est = {}
    apply = a.sync == "refine" or (a.sync == "auto" and is_self)
    if apply:
        if stored is not None:
            offs = stored
            sync["source"] = "stored by the self-calibration for this trial"
        else:
            offs = [0.0] * c
            for j, e in est.items():
                if e is not None and not e["at_edge"]:
                    offs[j] = -e["offset_frames"] / fps
            sync["source"] = "estimated now from the keypoints (epipolar error)"
        for j in range(c):
            if offs[j]:
                obs[:, :, j] = mg.shift_track(obs[:, :, j], -offs[j] * fps)
        sync["applied_s"] = {cnames[j]: round(offs[j], 5) for j in range(c)}
    score = obs[..., 2]
    w = np.where(np.isfinite(score) & (score >= MIN_SCORE), np.nan_to_num(score), 0.0)
    X, used_m, err = mg.triangulate(cams, obs[..., :2].reshape(n * k, c, 2), w.reshape(n * k, c), max_px=ROBUST_PX)
    err = err.reshape(n, k)
    used_m = used_m.reshape(n, k, c)
    used = used_m.sum(axis=2)
    with np.errstate(invalid="ignore"):
        conf = np.where(used > 0, np.sum(np.where(used_m, np.nan_to_num(score), 0), axis=2) / np.maximum(used, 1), np.nan)
    X = X.reshape(n, k, 3)
    raw_ok = np.isfinite(X[:, :, 0])
    Xf = np.empty_like(X)
    for i in range(k):
        for d in range(3):
            Xf[:, i, d] = fill_and_filter(X[:, i, d], fps)
    with open(a.out_points, "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["frame", "t_imu_s"] + [f"{nm}_{s}" for nm in names for s in ("X", "Y", "Z", "cams", "err_px", "conf")])
        for r in range(n):
            row = [int(fr[r]), f"{t[r]:.6f}"]
            for i in range(k):
                ce = "" if not np.isfinite(err[r, i]) else f"{err[r, i]:.2f}"
                cf = "" if not np.isfinite(conf[r, i]) else f"{conf[r, i]:.3f}"
                if np.isfinite(Xf[r, i, 0]):
                    row += [f"{Xf[r, i, 0]:.5f}", f"{Xf[r, i, 1]:.5f}", f"{Xf[r, i, 2]:.5f}", int(used[r, i]), ce, cf]
                else:
                    row += ["", "", "", int(used[r, i]), ce, cf]
            wr.writerow(row)
    ang = angles(Xf, fps)
    cols = list(ang)
    with open(a.out_angles, "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["frame", "t_imu_s"] + cols)
        for r in range(n):
            wr.writerow([int(fr[r]), f"{t[r]:.6f}"] + ["" if not np.isfinite(ang[c_][r]) else f"{ang[c_][r]:.3f}" for c_ in cols])
    trunk = [L_SH, R_SH, L_HIP, R_HIP]
    e = err[:, trunk]
    rep = {}
    for j in range(c):
        p = mg.project(X.reshape(-1, 3), cams[j]).reshape(n, k, 2)
        d = np.linalg.norm(p - obs[:, :, j, :2], axis=2)[used_m[:, :, j]]
        d = d[np.isfinite(d)]                       # a point seen by this camera alone has no 3D (cams column = 1)
        rep[cnames[j]] = None if not len(d) else {"rmse_px": round(float(np.sqrt(np.mean(d ** 2))), 2),
                                                  "median_px": round(float(np.median(d)), 2), "points": int(len(d))}
    cv = mg.segment_cv(X)
    units = "m" if metric else "arbitrary (no measured length in the self-calibration)"
    trc = None
    if a.trc:
        if metric:
            write_trc(a.trc, t, names, Xf, fps)
            trc = os.path.basename(a.trc)
        else:
            trc = "not written: the calibration has no metric scale (enter a measured length and calibrate again)"
    done = {
        "frames": n, "cameras": [p[0] for p in pairs],
        "trunk_frames_3d_pct": round(100.0 * float(np.mean(np.all(raw_ok[:, trunk], axis=1))), 1),
        "trunk_reproj_px_median": None if not np.isfinite(e).any() else round(float(np.nanmedian(e)), 2),
        "min_score": MIN_SCORE, "max_gap_frames": MAX_GAP, "cutoff_hz": CUTOFF_HZ, "ref_s": REF_S,
        "robust_px": ROBUST_PX, "jumps_removed": jumps, "jump_px": mg.JUMP_PX, "calibration_method": cal.get("method", "board"), "units": units, "metric": metric,
        "sync": sync, "trc": trc}
    meta = dict(done, reprojection=rep, segment_cv_pct={f"{names[a_]}-{names[b_]}": round(v, 2) for (a_, b_), v in cv.items()},
                keypoints_3d_pct={nm: round(100.0 * float(np.mean(raw_ok[:, i])), 1) for i, nm in enumerate(names)},
                columns="<kp>_X/_Y/_Z world (X left at the reference... see calibration 'world'), _cams = cameras "
                        "used, _err_px = mean reprojection error of those cameras, _conf = their mean 2D confidence",
                world=cal.get("world") or cal.get("world_note") or "board on the floor (camcal_worker)")
    root, _ = os.path.splitext(a.out_points)
    if root.endswith(".csv"):
        root = root[:-4]
    with open(root + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    print(json.dumps({"done": done}), flush=True)


if __name__ == "__main__":
    sys.exit(main())
