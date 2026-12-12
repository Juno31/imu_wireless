"""Camera calibration from a ChArUco board seen by the GoPros, for video_pose3d.py. Runs in the pose environment
(.pose_env: OpenCV from rtmlib's dependencies), not in the GUI's Python.

    python camcal_worker.py --trial-videos <video/aligned folder> --out <camera_calibration.json>
                            [--squares 7x5 --square-mm 115 --marker-mm 86 --dict DICT_5X5_100 --stride 6]

Two ways (2026-12-13, user: "divide each camera board recording and all camera board recording step"):
  --lens-only: a recording of ONE camera with the board moved in front of it -> that camera's lens (part 1 only).
  --intrinsics FILE: the placement recording (board flat on the floor, all cameras) uses these lens values for the
      cameras listed (from their own lens recordings) and computes the lens only for the others (part 1 as below).
Without either, one recording does both parts (markerless pose phase 2, 2026-12-11):
  1. lens (intrinsics, per camera): the board is moved slowly in front of each camera, tilted and in the corners of
     the picture. Up to MAX_INTRINSIC_VIEWS views per camera, spread over the recording, go to cv2.calibrateCamera
     (pinhole + k1 k2 p1 p2 k3, OpenCV's model).
  2. placement (extrinsics): at the end the board lies flat on the floor in view of all cameras and stays still for
     2 s or more. The longest stretch in which every camera sees it and its corners move less than STILL_PX between
     samples gives each camera's pose by cv2.solvePnP (median over that stretch).

World frame = the board on the floor: origin at the board's first inner corner, X along the board's long side
(OpenCV board x), Y along its short side, Z up (out of the board's printed face). OpenCV's board z points into the
board, so world = board frame turned 180 degrees about x.

Checks written into the file (validation V6, V7 of the plan): intrinsic RMS reprojection error per camera, the
extrinsic reprojection error, and the scale: inner corners triangulated from all cameras over the still stretch,
distance between neighbouring corners against the printed square size (error in %).
"""
import argparse
import json
import os
import sys
import time

import numpy as np

MIN_CORNERS = 8                 # lab: fewer inner corners give poorly conditioned views
MAX_INTRINSIC_VIEWS = 60        # lab: cv2.calibrateCamera time grows with the views; 60 spread views are plenty
STILL_PX = 1.0                  # lab: mean corner movement between samples that counts as "board still"
MIN_STILL_S = 1.0               # lab: shortest still stretch accepted for the placement
DISTINCT_PX = 20.0              # lab: a view counts for the lens only when its corners moved this much from the others


def board_of(cv2, squares, square_m, marker_m, dict_name):
    d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dict_name))
    return cv2.aruco.CharucoBoard(tuple(squares), square_m, marker_m, d)


def detect(cv2, board, img):
    """-> (ids [n], image points [n, 2]) of the inner corners found, or (None, None)."""
    det = cv2.aruco.CharucoDetector(board)
    cc, ci, _, _ = det.detectBoard(img)
    if ci is None or len(ci) < MIN_CORNERS:
        return None, None
    return ci.reshape(-1).astype(int), cc.reshape(-1, 2).astype(np.float64)


def read_views(cv2, board, path, stride, progress=None):
    """Every stride-th frame of a video -> {frame: (ids, pts)}, image size (w, h)."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError(f"cannot open {path}")
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    views, k = {}, 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if k % stride == 0:
            ok, img = cap.retrieve()
            if ok:
                ids, pts = detect(cv2, board, img)
                if ids is not None:
                    views[k] = (ids, pts)
            if progress and k % (stride * 20) == 0:
                progress(k, n)
        k += 1
    cap.release()
    return views, (w, h)


def spread(keys, m):
    keys = sorted(keys)
    if len(keys) <= m:
        return keys
    return [keys[int(round(i))] for i in np.linspace(0, len(keys) - 1, m)]


def distinct(views, keys):
    """Views whose board corners moved >= DISTINCT_PX (mean over the common corners) from every view kept before.
    2026-12-13 (synthetic test C5): 15 copies of one still view gave a lens with RMS 0.11 px but a meaningless K, so
    repeated views must not count as views."""
    kept = []
    for f in keys:
        ids, pts = views[f]
        same = False
        for g in kept:
            gi, gp = views[g]
            common, ia, ib = np.intersect1d(ids, gi, return_indices=True)
            if len(common) and float(np.mean(np.linalg.norm(pts[ia] - gp[ib], axis=1))) < DISTINCT_PX:
                same = True
                break
        if not same:
            kept.append(f)
    return kept


def intrinsics(cv2, board, views, size):
    obj = board.getChessboardCorners()
    use = spread(distinct(views, sorted(f for f, v in views.items() if len(v[0]) >= 12)), MAX_INTRINSIC_VIEWS)
    if len(use) < 5:
        raise RuntimeError(f"the board was seen in only {len(use)} different positions (need 5 or more with 12 "
                           "corners: move and tilt the board in front of the camera)")
    op = [obj[views[f][0]].astype(np.float32) for f in use]
    ip = [views[f][1].astype(np.float32).reshape(-1, 1, 2) for f in use]
    rms, K, dist, _, _ = cv2.calibrateCamera(op, ip, size, None, None)
    return {"K": K.tolist(), "dist": dist.reshape(-1).tolist(), "rms_px": round(float(rms), 3), "views": len(use)}


def still_stretch(per_cam, stride, fps):
    """Frames where every camera sees the board and its common corners move < STILL_PX: longest run -> frames."""
    common = sorted(set.intersection(*[set(v) for v in per_cam.values()]))
    runs, run = [], []
    for f in common:
        if run and f - run[-1] == stride:
            moved = []
            for v in per_cam.values():
                a, b = v[run[-1]], v[f]
                ids = np.intersect1d(a[0], b[0])
                if len(ids):
                    pa = a[1][np.searchsorted(a[0], ids) if np.all(np.diff(a[0]) > 0) else [list(a[0]).index(i) for i in ids]]
                    pb = b[1][np.searchsorted(b[0], ids) if np.all(np.diff(b[0]) > 0) else [list(b[0]).index(i) for i in ids]]
                    moved.append(float(np.mean(np.linalg.norm(pa - pb, axis=1))))
            if moved and max(moved) < STILL_PX:
                run.append(f)
                continue
        if len(run) > 1:
            runs.append(run)
        run = [f]
    if len(run) > 1:
        runs.append(run)
    if not runs:
        return []
    best = max(runs, key=len)
    return best if (best[-1] - best[0]) / fps >= MIN_STILL_S else []


FLIP = np.diag([1.0, -1.0, -1.0])      # board frame -> world (Z up): 180 degrees about x


def extrinsics(cv2, board, per_cam, intr, frames):
    obj = board.getChessboardCorners().astype(np.float64)
    out = {}
    for cam, views in per_cam.items():
        K, dist = np.array(intr[cam]["K"]), np.array(intr[cam]["dist"])
        rv, tv, err = [], [], []
        for f in frames:
            ids, pts = views[f]
            ok, r, t = cv2.solvePnP(obj[ids], pts, K, dist, flags=cv2.SOLVEPNP_ITERATIVE)
            if not ok:
                continue
            proj, _ = cv2.projectPoints(obj[ids], r, t, K, dist)
            err.append(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - pts) ** 2, axis=1))))
            rv.append(r.reshape(3))
            tv.append(t.reshape(3))
        if not rv:
            raise RuntimeError(f"{cam}: the board's pose could not be solved in the still stretch")
        R_cb, _ = cv2.Rodrigues(np.median(np.array(rv), axis=0))         # board -> camera
        t = np.median(np.array(tv), axis=0)
        R = R_cb @ FLIP.T                                                # world -> camera (world = FLIP @ board)
        out[cam] = {"R": R.tolist(), "t": t.tolist(), "rms_px": round(float(np.median(err)), 3), "frames": len(rv)}
    return out


def triangulate(cams, pts2d):
    """DLT, equal weights. cams = [(K, dist, R, t)], pts2d = [(x, y)] in pixels; undistortion by OpenCV."""
    import cv2
    rows = []
    for (K, dist, R, t), p in zip(cams, pts2d):
        u = cv2.undistortPoints(np.array([[p]], np.float64), np.array(K), np.array(dist)).reshape(2)
        P = np.hstack([np.array(R), np.array(t).reshape(3, 1)])
        rows += [u[0] * P[2] - P[0], u[1] * P[2] - P[1]]
    _, _, vt = np.linalg.svd(np.array(rows))
    X = vt[-1]
    return X[:3] / X[3]


def scale_check(board, per_cam, intr, extr, frames, square_m):
    obj = board.getChessboardCorners()
    cols = board.getChessboardSize()[0] - 1                    # inner corners per row
    errs = []
    for f in frames:
        common = set.intersection(*[set(per_cam[c][f][0].tolist()) for c in per_cam])
        X = {}
        for i in common:
            cams, pts = [], []
            for c in per_cam:
                ids, p = per_cam[c][f]
                cams.append((intr[c]["K"], intr[c]["dist"], extr[c]["R"], extr[c]["t"]))
                pts.append(p[list(ids).index(i)])
            X[i] = triangulate(cams, pts)
        for i in X:
            for j in (i + 1, i + cols):                          # right and lower neighbour
                if j in X and (j != i + 1 or (i + 1) % cols):
                    errs.append(100.0 * (np.linalg.norm(X[i] - X[j]) - square_m) / square_m)
    if not errs:
        return None
    e = np.abs(np.array(errs))
    _ = obj
    return {"pairs": len(errs), "mean_abs_err_pct": round(float(e.mean()), 3), "max_abs_err_pct": round(float(e.max()), 3)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", required=True, help="json list of [cam, path]")
    ap.add_argument("--fps", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--squares", default="7x5")
    ap.add_argument("--square-mm", type=float, default=115.0)
    ap.add_argument("--marker-mm", type=float, default=86.0)
    ap.add_argument("--dict", default="DICT_5X5_100")
    ap.add_argument("--stride", type=int, default=6)
    ap.add_argument("--lens-only", action="store_true", help="lens of each video only, no placement")
    ap.add_argument("--intrinsics", default="", help='json file {"cam": {"K", "dist", "size", "source"}}: lens values '
                                                      "to use instead of computing them from this recording")
    a = ap.parse_args(argv)
    import cv2
    sq = [int(x) for x in a.squares.lower().split("x")]
    board = board_of(cv2, sq, a.square_mm / 1000.0, a.marker_mm / 1000.0, a.dict)
    vids = json.loads(a.videos)
    per_cam, sizes = {}, {}
    for k, (cam, path) in enumerate(vids):
        def rep(i, n, k=k, cam=cam):
            print(json.dumps({"progress": f"{cam}: frame {i} of {n}", "pct": int(80 * (k + i / max(1, n)) / len(vids))}),
                  flush=True)
        per_cam[cam], sizes[cam] = read_views(cv2, board, path, a.stride, rep)
    given = {}
    if a.intrinsics:
        with open(a.intrinsics, encoding="utf-8") as f:
            given = json.load(f)
    intr = {}
    for cam in per_cam:
        g = given.get(cam)
        if g and list(g.get("size") or []) == list(sizes[cam]):     # a lens value is only valid at its image size
            intr[cam] = {"K": g["K"], "dist": g["dist"], "rms_px": g.get("rms_px"), "views": g.get("views"),
                         "size": list(sizes[cam]), "board_views": len(per_cam[cam]),
                         "source": g.get("source") or "given"}
            continue
        try:
            intr[cam] = dict(intrinsics(cv2, board, per_cam[cam], sizes[cam]), size=list(sizes[cam]),
                             board_views=len(per_cam[cam]), source="this recording")
        except RuntimeError as e:
            if a.lens_only:
                raise
            intr[cam] = {"error": str(e), "size": list(sizes[cam]), "board_views": len(per_cam[cam]), "rms_px": None}
        if g:
            intr[cam]["note"] = f"given lens values not used: image size {g.get('size')} != {list(sizes[cam])}"
    if a.lens_only:
        res = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "opencv": cv2.__version__, "kind": "lens",
               "board": {"squares": sq, "square_mm": a.square_mm, "marker_mm": a.marker_mm, "dict": a.dict},
               "intrinsics": intr}
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2)
        print(json.dumps({"done": {"rms_px": {c: v["rms_px"] for c, v in intr.items()}}}), flush=True)
        return 0
    bad = [c for c, v in intr.items() if "K" not in v]
    if bad:                                     # no lens for a camera: no placement for it either
        for c in bad:
            per_cam.pop(c)
    print(json.dumps({"progress": "placement: looking for the board still on the floor", "pct": 85}), flush=True)
    frames = still_stretch(per_cam, a.stride, a.fps) if per_cam else []
    res = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "opencv": cv2.__version__,
           "board": {"squares": sq, "square_mm": a.square_mm, "marker_mm": a.marker_mm, "dict": a.dict},
           "intrinsics": intr, "extrinsics": None, "scale_check": None, "still": None,
           "world": "origin = first inner corner of the board on the floor; X = board's long side, Y = short side, "
                    "Z up; metres. R, t map world to camera: x_cam = R @ X + t"}
    if frames:
        extr = extrinsics(cv2, board, per_cam, intr, frames)
        res["extrinsics"] = extr
        res["still"] = {"from_frame": frames[0], "to_frame": frames[-1], "samples": len(frames),
                        "seconds": round((frames[-1] - frames[0]) / a.fps, 2)}
        res["scale_check"] = scale_check(board, per_cam, intr, extr, frames, a.square_mm / 1000.0)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2)
    print(json.dumps({"done": {k: res[k] for k in ("still", "scale_check")}
                      | {"rms_px": {c: v.get("rms_px") for c, v in intr.items()}}}), flush=True)


if __name__ == "__main__":
    sys.exit(main())
