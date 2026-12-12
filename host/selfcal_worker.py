"""Camera self-calibration from the participant's 2D keypoints (no board): the "calibration-free" path of markerless
pose. Runs in the pose environment (conda env imu_pose / .pose_env), not in the GUI's Python.

    python selfcal_worker.py --kp '[["<trial>", [["cam1", "<keypoints.csv>"], ...]], ...]' --out <camera_calibration.json>
        [--intrinsics <camera_calibration.json of a board calibration>] [--scale '{"kind": "camera_distance",
        "cams": ["cam1", "cam2"], "m": 4.12}' | '{"kind": "height", "m": 1.74}'] [--refine-focal] [--refine-k1]
        [--max-frames 400] [--max-offset-frames 6]

Asked for 2026-12-12. The keypoints of one or more trials recorded with the cameras in place are pooled; steps:
  1. frames where the body is seen by at least two cameras, spread over the trials (up to --max-frames);
  2. intrinsics: the lens values of a board calibration of the same camera serial when given (fixed), otherwise a
     pinhole with the principal point at the image centre (the Linear lens is rectified in the camera; measured
     setting in video.json) and a focal length found by a range search, refined in the bundle adjustment;
  3. start: essential matrix of the best pair, PnP for the others (mvgeom.initial_cameras);
  4. bundle adjustment of cameras and 3D joints (mvgeom.bundle_adjust);
  5. time offsets per trial from the epipolar error (mvgeom.estimate_offsets); when a camera is off by more than
     OFFSET_REDO_FRAMES, its keypoints are shifted and steps 4-5 repeat once;
  6. world frame from the floor under the feet (mvgeom.world_from_feet) and the metric scale from a measured length,
     when one is given; otherwise the file says "metric": false and lengths are in units of the start baseline.
Output: the board calibration's format (intrinsics, extrinsics: x_cam = R @ X + t) plus "method": "self", "scale",
"sync", "world", "quality", "checks". stdout: JSON lines {"progress", "pct"} and a last {"done": ...}.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mvgeom as mg  # noqa: E402

MIN_SCORE = 0.3            # lab: as pose3d_worker.MIN_SCORE
MIN_JOINTS = 8             # lab: a frame takes part when at least this many joints are seen by >= 2 cameras
TRI_MAX_PX = 20.0          # lab: start triangulation, a camera off by more than this is left out of that point
OFFSET_REDO_FRAMES = 0.1   # lab: a refined offset above this (frames) is applied and the adjustment repeated
MAX_ROUNDS = 5             # lab: adjustment / offset rounds at most
FOCAL_GRID = np.geomspace(500, 3000, 31)   # lab: focal search range (px) for 1920 x 1080 when no lens values exist
STAND_S = 0.5              # lab: length of the quietest stretch taken as standing (world origin and X axis)
# checks (lab thresholds, plan 2026-12-12; R1 from Lee 2022's real-data 2.1 to 3.6 px with margin)
MAX_MEDIAN_REPROJ_PX = 5.0
MIN_FRAMES = 100
MIN_PAIR_ANGLE_DEG = 5.0
MAX_FOCAL_SE_PCT = 3.0
MAX_BONE_CV_PCT = 5.0
MIN_MOTION = 0.10          # lab: keypoint spread over the frames (std of the image position / torso length, mean over
                           # joints and cameras) below which the participant counts as not moving (synthetic 2026-12-12: static 0.02
                           # with 2 px noise, bend and turn in place 0.17, walk + bend 1.0)


def progress(msg, pct):
    print(json.dumps({"progress": msg, "pct": int(pct)}), flush=True)


def read_kp(path):
    import csv
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        head = next(r)
        names = [h[:-2] for h in head[3::3]]
        rows = list(r)
    t = np.array([float(x[1]) for x in rows])
    a = np.full((len(rows), len(names), 3), np.nan)
    for i, x in enumerate(rows):
        if x[3]:
            a[i] = np.array([v if v != "" else "nan" for v in x[3:]], float).reshape(-1, 3)
    return names, t, a


def select_frames(trials, max_frames):
    """[(trial index, frame index)] spread evenly over the usable frames of all trials."""
    cand = []
    for ti, tr in enumerate(trials):
        obs = tr["obs"]
        seen = np.isfinite(obs[..., 2]) & (obs[..., 2] >= MIN_SCORE)
        ok = (seen.sum(axis=2) >= 2).sum(axis=1) >= MIN_JOINTS
        cand += [(ti, int(i)) for i in np.where(ok)[0]]
    if len(cand) > max_frames:
        idx = np.round(np.linspace(0, len(cand) - 1, max_frames)).astype(int)
        cand = [cand[i] for i in idx]
    return cand


def motion_spread(obs):
    """Mean over joints and cameras of the std of the image position, in torso lengths (shoulder midpoint to hip
    midpoint, median over frames, per camera)."""
    vals = []
    for j in range(obs.shape[2]):
        o = obs[:, :, j, :2]
        torso = np.linalg.norm((o[:, mg.L_SH] + o[:, mg.R_SH]) / 2 - (o[:, mg.L_HIP] + o[:, mg.R_HIP]) / 2, axis=1)
        tl = np.nanmedian(torso) if np.isfinite(torso).any() else np.nan
        if not np.isfinite(tl) or tl <= 0:
            continue
        sd = np.nanstd(o, axis=0)                  # [k, 2]
        vals.append(np.nanmean(np.linalg.norm(sd, axis=1)) / tl)
    return float(np.mean(vals)) if vals else 0.0


def stack(trials, sel):
    return np.stack([trials[ti]["obs"][i] for ti, i in sel]) if sel else np.zeros((0, 26, 1, 3))


def start_cameras(obs, intr, size, refine_focal):
    """Cameras from keypoints; with unknown focal, the focal (same for all cameras) with the smallest median
    reprojection error after the linear start."""
    if not refine_focal:
        cams, info = mg.initial_cameras(obs, intr, MIN_SCORE)
        return cams, info, None
    best = None
    grid = []
    for f in FOCAL_GRID:
        ii = [dict(K=np.array([[f, 0, s[0] / 2], [0, f, s[1] / 2], [0, 0, 1.0]]), dist=np.zeros(5)) for s in size]
        try:
            cams, info = mg.initial_cameras(obs, ii, MIN_SCORE)
        except (ValueError, Exception):  # noqa: BLE001  (OpenCV raises cv2.error on a degenerate start)
            grid.append([float(f), None])
            continue
        n, k, c, _ = obs.shape
        w = np.where(obs[..., 2] >= MIN_SCORE, obs[..., 2], 0).reshape(-1, c)
        X, used, err = mg.triangulate(cams, obs[..., :2].reshape(-1, c, 2), w, max_px=TRI_MAX_PX)
        good = np.isfinite(err)
        med = float(np.median(err[good])) if good.sum() > 50 else np.inf
        # a focal that drops many points is worse even if the kept ones fit
        score = med / max(good.mean(), 1e-3)
        grid.append([float(f), round(score, 3)])
        if best is None or score < best[0]:
            best = (score, f, cams, info)
    if best is None:
        raise ValueError("no focal length in the search range gave a camera start")
    return best[2], dict(best[3], focal_search=grid, focal_start=float(best[1])), float(best[1])


def reconstruct(cams, obs, max_px=TRI_MAX_PX):
    n, k, c, _ = obs.shape
    w = np.where(obs[..., 2] >= MIN_SCORE, obs[..., 2], 0).reshape(-1, c)
    X, used, err = mg.triangulate(cams, obs[..., :2].reshape(-1, c, 2), w, max_px=max_px)
    return X.reshape(n, k, 3), used.reshape(n, k, c), err.reshape(n, k)


UPRIGHT = 0.95             # lab: a standing stretch has a heel-to-head distance >= this x its 95th percentile


def quietest(X, fps, seconds=STAND_S):
    """Boolean mask of the stretch of `seconds` with the least keypoint movement among the stretches where the body
    is upright (heel-to-head distance >= UPRIGHT x its 95th percentile over the trial), taken as quiet standing.
    Without the upright condition a held forward bend can be the quietest stretch (synthetic 2026-12-12: the height
    scale was then 29 % off)."""
    n = X.shape[0]
    m = max(2, int(round(seconds * fps)))
    if n <= m:
        return np.ones(n, bool)
    v = np.nanmean(np.linalg.norm(np.diff(X, axis=0), axis=2), axis=1)
    v = np.where(np.isfinite(v), v, np.nanmax(v) if np.isfinite(v).any() else 1.0)
    cs = np.r_[0, np.cumsum(v)]
    s = cs[m - 1:] - cs[:len(cs) - m + 1]                       # movement of the stretch starting at frame i
    with np.errstate(invalid="ignore"):
        h = np.linalg.norm(X[:, mg.HEAD] - np.nanmean(X[:, [mg.L_HE, mg.R_HE]], axis=1), axis=1)
    if np.isfinite(h).sum() > m:
        up = np.where(np.isfinite(h), h >= UPRIGHT * np.nanpercentile(h, 95), False).astype(float)
        cu = np.r_[0, np.cumsum(up)]
        frac = (cu[m:] - cu[:len(cu) - m]) / m                   # upright share of the stretch starting at frame i
        frac = frac[:len(s)]
        if (frac >= 0.9).any():
            s = np.where(frac >= 0.9, s, np.inf)
    i = int(np.argmin(s))
    out = np.zeros(n, bool)
    out[i:i + m] = True
    return out


def self_calibrate(trials, names, size, fps, intr=None, refine_focal=None, refine_k1=False, scale=None,
                   max_frames=400, max_offset_frames=6.0, cfg_kw=None, log=progress):
    """trials: [{"name", "obs" [n, 26, c, 3]}] on one time base per trial; names: camera names; size: [(w, h)];
    intr: list of {"K", "dist"} (measured lens values, fixed) or None. -> (calibration dict, per-trial 3D)."""
    t0 = time.time()
    c = len(names)
    if scale:                               # checked first: a wrong entry should not cost a whole calibration
        try:
            ok = float(scale.get("m")) > 0
        except (TypeError, ValueError):
            ok = False
        if scale.get("kind") not in ("camera_distance", "height") or not ok:
            raise ValueError(f"scale: need kind camera_distance or height and a length m > 0 in metres, got {scale!r}")
        if scale["kind"] == "camera_distance" and not (isinstance(scale.get("cams"), list) and len(scale["cams"]) == 2
                                                      and all(x in names for x in scale["cams"])):
            raise ValueError(f"scale: cams must name two of {names}, got {scale.get('cams')!r}")
    if refine_focal is None:
        refine_focal = intr is None
    intr_source = "measured (board lens calibration, fixed)" if intr is not None else \
        "assumed (pinhole, principal point at the image centre, focal 1000 px, not refined)"
    if intr is None:
        intr = [dict(K=np.array([[1000.0, 0, s[0] / 2], [0, 1000.0, s[1] / 2], [0, 0, 1]]), dist=np.zeros(5))
                for s in size]
    jumps = {}
    trials = [dict(tr) for tr in trials]
    for tr in trials:                       # detector jumps out first (mvgeom.jump_mask), for the start and the BA
        tr["obs"], jumps[tr["name"]] = mg.drop_jumps(tr["obs"])
    sel = select_frames(trials, max_frames)
    if len(sel) < MIN_FRAMES:
        raise ValueError(f"insufficient observations: {len(sel)} frames with {MIN_JOINTS} or more joints seen by two "
                         f"cameras (need {MIN_FRAMES}); record the participant walking through the capture area")
    mot = motion_spread(stack(trials, sel))
    if mot < MIN_MOTION:
        raise ValueError(f"insufficient observations: the participant hardly moves in these trials (keypoint spread "
                         f"{mot:.3f} torso lengths, need {MIN_MOTION}); record a walk through the capture area")
    log(f"{len(sel)} frames selected", 10)
    offsets = {tr["name"]: {nm: 0.0 for nm in names} for tr in trials}
    work = [dict(tr, obs=tr["obs"].copy()) for tr in trials]
    obs = stack(work, sel)
    cams, info, f_start = start_cameras(obs, intr, size, refine_focal)
    log("camera start from the essential matrix done", 30)
    cfg = mg.BAConfig(refine_focal=refine_focal, refine_k1=refine_k1, **(cfg_kw or {}))
    ref = info["start_pair"][0]
    rounds = []
    for rnd in range(MAX_ROUNDS):
        X0, _, _ = reconstruct(cams, obs)
        # stage 1 extrinsics only, then the requested intrinsics (Kineo's order: extrinsics, focal, distortion)
        cams, X, L, rep1 = mg.bundle_adjust(cams, obs, X0, mg.BAConfig(**dict(cfg.__dict__, refine_focal=False,
                                                                               refine_k1=False)), ref=ref)
        rep = rep1
        if refine_focal or refine_k1:
            cams, X, L, rep = mg.bundle_adjust(cams, obs, X, cfg, ref=ref)
        log(f"bundle adjustment round {rnd + 1} done", 40 + 8 * rnd)
        # time offsets per trial, on the frames of that trial with movement
        redo = False
        sync = {}
        for tr in work:
            est = mg.estimate_offsets(tr["obs"], cams, ref=ref, max_frames=max_offset_frames, min_score=MIN_SCORE)
            sync[tr["name"]] = est
            for j, e in est.items():
                if e is None:
                    continue
                d = e["offset_frames"]
                if abs(d) > OFFSET_REDO_FRAMES and rnd < MAX_ROUNDS - 1:
                    tr["obs"][:, :, j] = mg.shift_track(tr["obs"][:, :, j], d)
                    offsets[tr["name"]][names[j]] += -d / fps
                    redo = True
        final_rep = rep
        rounds.append({"reprojection": rep["reprojection"], "sync": {t: {names[j]: (None if e is None else
                                                                                   round(e["offset_frames"], 3))
                                                                         for j, e in s.items()} for t, s in sync.items()}})
        if not redo:
            break
        obs = stack(work, sel)
    log("world frame and scale", 80)
    # 3D of every frame of every trial with the final cameras (calibration units)
    per_trial = []
    for tr in work:
        Xt, used, err = reconstruct(cams, tr["obs"])
        per_trial.append(dict(name=tr["name"], X=Xt, used=used, err=err))
    Xall = np.concatenate([p["X"] for p in per_trial])
    # standing stretch: the quietest STAND_S of the first trial
    stand = quietest(per_trial[0]["X"], fps)
    stand_all = np.r_[stand, np.zeros(len(Xall) - len(stand), bool)]
    Rw, o, winfo = mg.world_from_feet(Xall, stand_all)
    # scale
    s, sinfo = 1.0, {"metric": False, "units": "arbitrary (start baseline = 1)",
                     "note": "no measured length given: positions and lengths are not in metres; angles are unaffected"}
    if scale:
        if scale.get("kind") == "camera_distance":
            a, b = names.index(scale["cams"][0]), names.index(scale["cams"][1])
            d = float(np.linalg.norm(mg.center(cams[a]) - mg.center(cams[b])))
            s = float(scale["m"]) / d
            sinfo = {"metric": True, "units": "m", "reference": scale, "label": "measured (camera-to-camera distance)"}
        elif scale.get("kind") == "height":
            Xs = per_trial[0]["X"][stand]
            top = np.nanmedian(Xs[:, mg.HEAD], axis=0)
            heels = np.nanmedian(np.nanmean(Xs[:, [mg.L_HE, mg.R_HE]], axis=1), axis=0)
            nrm = Rw[2]
            hk = float(np.dot(top - heels, nrm))
            ratio = float(scale.get("keypoint_ratio", 1.0))
            s = float(scale["m"]) * ratio / hk
            sinfo = {"metric": True, "units": "m", "reference": scale,
                     "label": "approximate (participant height; the ratio of the heel-to-head keypoint height to "
                              f"stature is ASSUMED {ratio}, no source)"}
        else:
            raise ValueError(f"unknown scale kind {scale.get('kind')!r}")
    wcams = mg.transform_cameras(cams, Rw, o, s)
    for p in per_trial:
        p["Xw"] = mg.transform_points(p["X"], Rw, o, s)
    Xw_all = np.concatenate([p["Xw"] for p in per_trial])
    # quality
    cv = mg.segment_cv(Xw_all)
    trunk_ok = np.mean(np.all(np.isfinite(Xw_all[:, mg.TRUNK, 0]), axis=1)) * 100
    angles = mg.pair_angles(wcams, Xw_all[:, mg.TRUNK].reshape(-1, 3))
    rep = final_rep["reprojection"]
    q = {"frames_used": len(sel), "jumps_removed": jumps, "reprojection": {names[j]: {kk: round(v, 2) if isinstance(v, float) else v
                                                              for kk, v in r.items()} for j, r in rep.items()},
         "pair_angle_deg": {f"{names[int(k.split('-')[0])]}-{names[int(k.split('-')[1])]}": v for k, v in angles.items()},
         "segment_cv_pct": {f"{a}-{b}": round(v, 2) for (a, b), v in cv.items()},
         "trunk_3d_pct": round(float(trunk_ok), 1), "seconds": round(time.time() - t0, 1), "start": info}
    checks = {}
    med = [r["median_px"] for r in rep.values()]
    checks["reprojection_median_px"] = {"value": round(max(med), 2), "limit": MAX_MEDIAN_REPROJ_PX,
                                        "ok": max(med) <= MAX_MEDIAN_REPROJ_PX}
    checks["frames"] = {"value": len(sel), "limit": MIN_FRAMES, "ok": len(sel) >= MIN_FRAMES}
    a_vals = [v for v in angles.values() if v is not None]
    checks["max_pair_angle_deg"] = {"value": max(a_vals) if a_vals else None, "limit": MIN_PAIR_ANGLE_DEG,
                                    "ok": bool(a_vals) and max(a_vals) >= MIN_PAIR_ANGLE_DEG}
    main_cv = [v for (a, b), v in cv.items() if (a, b) in ((mg.L_SH, mg.R_SH), (mg.L_HIP, mg.L_KN), (mg.R_HIP, mg.R_KN))]
    checks["bone_cv_pct"] = {"value": round(max(main_cv), 2) if main_cv else None, "limit": MAX_BONE_CV_PCT,
                             "ok": bool(main_cv) and max(main_cv) <= MAX_BONE_CV_PCT}
    intr_out, extr_out = {}, {}
    fse = final_rep.get("intrinsic_se")
    for j, nm in enumerate(names):
        K = np.asarray(wcams[j]["K"], float)
        e = {"K": K.tolist(), "dist": np.asarray(wcams[j]["dist"], float).tolist(), "size": list(size[j]),
             "rms_px": round(rep[j]["rmse_px"], 3) if j in rep else None,
             "source": "estimated (self-calibration)" if (refine_focal or refine_k1) else intr_source}
        if refine_focal and f_start:
            e["focal_start_px"] = round(f_start, 1)
        intr_out[nm] = e
        extr_out[nm] = {"R": np.asarray(wcams[j]["R"], float).tolist(), "t": np.asarray(wcams[j]["t"], float).tolist(),
                        "rms_px": round(rep[j]["rmse_px"], 3) if j in rep else None,
                        "center": mg.center(wcams[j]).tolist(), "source": "estimated (self-calibration)"}
    if fse:
        q["intrinsic_se"] = {names[j]: v for j, v in fse.items()}
        f_pct = [100 * v["focal_se_px"] / wcams[j]["K"][0][0] for j, v in fse.items() if v.get("focal_se_px") is not None]
        if f_pct:
            checks["focal_se_pct"] = {"value": round(max(f_pct), 2), "limit": MAX_FOCAL_SE_PCT,
                                      "ok": max(f_pct) <= MAX_FOCAL_SE_PCT}
    sync_out = {}
    for tr in work:
        sync_out[tr["name"]] = {nm: {"offset_s": round(offsets[tr["name"]][nm], 5),
                                     "offset_frames": round(offsets[tr["name"]][nm] * fps, 3)} for nm in names}
    res = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"), "method": "self",
        "method_note": "camera self-calibration from the participant's 2D keypoints (mvgeom: essential matrix + PnP "
                       "start, bundle adjustment with bone-length terms; Lee et al. 2022 IEEE RA-L, Takahashi et al. 2018)",
        "trials": [tr["name"] for tr in trials], "intrinsics": intr_out, "extrinsics": extr_out,
        "scale": dict(sinfo, factor=s), "world": dict(winfo, note="Z up (floor normal), origin = heels in the quietest "
                                                                  "0.5 s, X = right hip -> left hip there; x_cam = R @ X + t"),
        "sync": {"note": "estimated residual offset of each camera after the aligned videos' own offsets: the camera "
                         "showed the body at t + offset_s; applied to the keypoints before 3D",
                 "trials": sync_out, "rounds": [r["sync"] for r in rounds]},
        "quality": q, "checks": checks, "ok": all(v["ok"] for v in checks.values()),
        "config": {k: v for k, v in cfg.__dict__.items()}, "fps": fps, "scale_check": None, "still": None,
    }
    return res, per_trial


def py(o):
    """numpy scalars / arrays -> plain Python for json."""
    if isinstance(o, dict):
        return {str(k): py(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [py(v) for v in o]
    if isinstance(o, np.ndarray):
        return py(o.tolist())
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, float) and not np.isfinite(o):
        return None
    return o


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--kp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--intrinsics")
    ap.add_argument("--scale")
    ap.add_argument("--refine-focal", action="store_true")
    ap.add_argument("--refine-k1", action="store_true")
    ap.add_argument("--max-frames", type=int, default=400)
    ap.add_argument("--max-offset-frames", type=float, default=6.0)
    ap.add_argument("--fps", type=float, default=119.88)
    ap.add_argument("--size", default="1920x1080")
    a = ap.parse_args(argv)
    spec = json.loads(a.kp)
    names = [cam for cam, _ in spec[0][1]]
    trials = []
    for tname, pairs in spec:
        if [cam for cam, _ in pairs] != names:
            raise SystemExit(f"{tname}: cameras {[c for c, _ in pairs]} differ from {names}")
        arrs, t_ref = [], None
        for cam, path in pairs:
            _, t, arr = read_kp(path)
            if t_ref is None:
                t_ref = t
            elif len(t) != len(t_ref) or np.max(np.abs(t - t_ref)) > 1e-6:
                raise SystemExit(f"{tname} {cam}: keypoints not on the same time base as {names[0]}")
            arrs.append(arr)
        trials.append({"name": tname, "obs": np.stack(arrs, axis=2)})
    w, h = (int(v) for v in a.size.lower().split("x"))
    intr = None
    if a.intrinsics:
        with open(a.intrinsics, encoding="utf-8") as f:
            board = json.load(f)
        intr = [dict(K=np.array(board["intrinsics"][n]["K"]), dist=np.array(board["intrinsics"][n]["dist"])) for n in names]
    scale = json.loads(a.scale) if a.scale else None
    res, _ = self_calibrate(trials, names, [(w, h)] * len(names), a.fps, intr=intr,
                            refine_focal=a.refine_focal or intr is None, refine_k1=a.refine_k1, scale=scale,
                            max_frames=a.max_frames, max_offset_frames=a.max_offset_frames)
    if a.intrinsics:
        res["intrinsics_from"] = a.intrinsics
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(py(res), f, indent=2)
    print(json.dumps(py({"done": {"ok": res["ok"], "checks": res["checks"], "scale": res["scale"].get("metric")}})), flush=True)


if __name__ == "__main__":
    sys.exit(main())
