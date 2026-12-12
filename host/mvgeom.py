"""Multi-view geometry for markerless 3D pose without a calibration object (camera self-calibration from the
participant's 2D keypoints). numpy + SciPy + OpenCV only; runs in the pose environment (environment-pose.yml), not in
the GUI's Python. Used by selfcal_worker.py, pose3d_worker.py and the tests.

Asked for 2026-12-12 ("calibration-free multi-view 3D markerless motion capture"); plan, sources and the pass
criteria: docs/gui.md "Camera self-calibration" and the plan document linked there. Method:

  * start: essential matrix of the best camera pair from pooled 2D keypoint pairs (5-point RANSAC, OpenCV), the other
    cameras by PnP on the points triangulated from that pair (Takahashi et al. 2018, CVPR Workshops);
  * bundle adjustment of cameras and 3D joints with a robust (soft-L1) reprojection term weighted by the keypoint
    confidence, a bone-length term (one free length per bone, constant over time) and optional left / right length
    symmetry and temporal smoothness terms (bone length and reprojection after Lee et al. 2022, IEEE RA-L,
    doi 10.1109/LRA.2022.3192629; smoothness after Takahashi 2018). All term weights here are lab choices without a
    source; the synthetic tests check that they do not bias joint angles.
  * time offsets: 1D search of the Sampson (epipolar) error over linearly interpolated keypoints, sub-frame by a
    parabola through the minimum.
  * the result is defined only up to a similarity transform (Hartley & Zisserman, Multiple View Geometry, 2nd ed.,
    ch. 10): rotation and origin come from the floor (foot keypoints), the scale only from a measured length.

Camera dicts use OpenCV's convention: x_cam = R @ X + t, pixel = K * distort(x_cam / z), dist = k1 k2 p1 p2 k3.
"""
import numpy as np

# Halpe26 indices (pose_worker.KEYPOINTS)
NOSE, L_EYE, R_EYE, L_EAR, R_EAR, L_SH, R_SH, L_EL, R_EL, L_WR, R_WR, L_HIP, R_HIP, L_KN, R_KN, L_AN, R_AN, \
    HEAD, NECK, HIP, L_BT, R_BT, L_ST, R_ST, L_HE, R_HE = range(26)
# segments whose length is treated as constant (rigid bones and the trunk / pelvis widths)
BONES = [(L_SH, L_EL), (L_EL, L_WR), (R_SH, R_EL), (R_EL, R_WR), (L_HIP, L_KN), (L_KN, L_AN), (R_HIP, R_KN),
         (R_KN, R_AN), (L_SH, R_SH), (L_HIP, R_HIP), (L_SH, L_HIP), (R_SH, R_HIP), (L_AN, L_HE), (R_AN, R_HE),
         (L_AN, L_BT), (R_AN, R_BT), (L_EAR, R_EAR)]
SYMMETRIC = [(0, 2), (1, 3), (4, 6), (5, 7), (10, 11), (12, 13), (14, 15)]      # pairs of BONES indices
FEET = [L_BT, R_BT, L_ST, R_ST, L_HE, R_HE]
TRUNK = [L_SH, R_SH, L_HIP, R_HIP]


# ---------------------------------------------------------------- rotations and projection
def rodrigues(r):
    """rotation vector [3] -> matrix [3, 3]."""
    r = np.asarray(r, float)
    th = np.linalg.norm(r)
    if th < 1e-12:
        return np.eye(3)
    k = r / th
    Kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * Kx + (1 - np.cos(th)) * Kx @ Kx


def rvec(R):
    """matrix -> rotation vector."""
    R = np.asarray(R, float)
    c = np.clip((np.trace(R) - 1) / 2, -1, 1)
    th = np.arccos(c)
    if th < 1e-9:
        return np.zeros(3)
    if np.pi - th < 1e-6:                       # 180 deg: axis from the symmetric part
        w, v = np.linalg.eigh((R + np.eye(3)) / 2)
        return v[:, -1] * th
    return th / (2 * np.sin(th)) * np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])


def rot_angle_deg(Ra, Rb):
    """Angle of Ra Rb^T in degrees."""
    c = np.clip((np.trace(np.asarray(Ra) @ np.asarray(Rb).T) - 1) / 2, -1, 1)
    return float(np.degrees(np.arccos(c)))


def distort(x, y, d):
    k1, k2, p1, p2, k3 = (list(d) + [0.0] * 5)[:5]
    r2 = x * x + y * y
    rad = 1 + k1 * r2 + k2 * r2 * r2 + k3 * r2 ** 3
    return x * rad + 2 * p1 * x * y + p2 * (r2 + 2 * x * x), y * rad + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y


def project(X, cam):
    """X [..., 3] world -> pixels [..., 2] (NaN behind the camera)."""
    K, R, t = np.asarray(cam["K"], float), np.asarray(cam["R"], float), np.asarray(cam["t"], float)
    xc = X @ R.T + t
    z = xc[..., 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        x, y = xc[..., 0] / z, xc[..., 1] / z
    xd, yd = distort(x, y, cam.get("dist", [0] * 5))
    u = K[0, 0] * xd + K[0, 1] * yd + K[0, 2]
    v = K[1, 1] * yd + K[1, 2]
    out = np.stack([u, v], axis=-1)
    out[z <= 0] = np.nan
    return out


def undistort(pix, cam):
    """pixels [m, 2] -> normalised image coordinates [m, 2] (NaN kept)."""
    import cv2
    pix = np.asarray(pix, float)
    out = np.full(pix.shape, np.nan)
    ok = np.all(np.isfinite(pix), axis=1)
    if ok.any():
        out[ok] = cv2.undistortPoints(pix[ok].reshape(-1, 1, 2), np.asarray(cam["K"], float),
                                      np.asarray(cam.get("dist", [0] * 5), float)).reshape(-1, 2)
    return out


def center(cam):
    """Camera centre in world coordinates."""
    return -np.asarray(cam["R"], float).T @ np.asarray(cam["t"], float)


# ---------------------------------------------------------------- triangulation
def triangulate_dlt(P, uv, w):
    """P [c, 3, 4] normalised cameras, uv [m, c, 2] normalised points, w [m, c] weights (0 = unused)
    -> X [m, 3], NaN where fewer than 2 cameras."""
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
    with np.errstate(divide="ignore", invalid="ignore"):
        X = X[:, :3] / X[:, 3:4]
    X[(w > 0).sum(axis=1) < 2] = np.nan
    return X


def triangulate(cams, pix, w, max_px=None):
    """Confidence-weighted DLT with robust camera rejection.

    cams: list of camera dicts; pix [m, c, 2] pixels; w [m, c] confidences (0 / NaN = not seen).
    With max_px set and 3 or more cameras: when the worst camera's reprojection error is above max_px, the camera
    subset (of at least 2) with the smallest worst error is taken instead; a point whose best 2-camera subset is
    still above max_px is dropped. -> X [m, 3], used [m, c] bool, err [m] mean reprojection error (px) of the used
    cameras."""
    pix = np.asarray(pix, float)
    w = np.where(np.isfinite(w), w, 0.0) * np.all(np.isfinite(pix), axis=2)
    m, c = w.shape
    P = np.stack([np.hstack([np.asarray(k["R"], float), np.asarray(k["t"], float).reshape(3, 1)]) for k in cams])
    uv = np.stack([undistort(pix[:, j], cams[j]) for j in range(c)], axis=1)
    used = w > 0
    X = triangulate_dlt(P, uv, np.where(used, w, 0))
    err_c = _reproj_each(cams, X, pix, used)
    if max_px is not None:
        bad = np.nanmax(np.where(used, err_c, np.nan), axis=1) > max_px
        bad &= np.isfinite(X[:, 0])
        if bad.any():
            import itertools
            idx = np.where(bad)[0]
            best_X, best_used, best_e = np.full((len(idx), 3), np.nan), np.zeros((len(idx), c), bool), \
                np.full(len(idx), np.inf)
            for k in range(c - 1, 1, -1):
                for sub in itertools.combinations(range(c), k):
                    mk = np.zeros(c, bool)
                    mk[list(sub)] = True
                    u2 = used[idx] & mk
                    Xs = triangulate_dlt(P, uv[idx], np.where(u2, w[idx], 0))
                    es = _reproj_each(cams, Xs, pix[idx], u2)
                    worst = np.nanmax(np.where(u2, es, np.nan), axis=1)
                    worst = np.where(np.isfinite(worst) & (u2.sum(axis=1) >= 2), worst, np.inf)
                    # prefer more cameras: a smaller subset must be clearly better
                    take = worst < best_e
                    best_X[take], best_used[take], best_e[take] = Xs[take], u2[take], worst[take]
                if np.all(best_e <= max_px):
                    break
            X[idx], used[idx] = best_X, best_used
            drop = idx[best_e > max_px]
            X[drop] = np.nan
            used[drop] = False
            err_c = _reproj_each(cams, X, pix, used)
    with np.errstate(invalid="ignore"):
        n = used.sum(axis=1)
        err = np.where(n > 0, np.nansum(np.where(used, err_c, 0), axis=1) / np.maximum(n, 1), np.nan)
    err[~np.isfinite(X[:, 0])] = np.nan
    return X, used, err


def _reproj_each(cams, X, pix, used):
    e = np.full(used.shape, np.nan)
    for j, cam in enumerate(cams):
        p = project(X, cam)
        e[:, j] = np.linalg.norm(p - pix[:, j], axis=1)
    e[~used] = np.nan
    return e


# ---------------------------------------------------------------- epipolar geometry
def essential_from_cams(ca, cb):
    """Essential matrix of normalised points: x_b^T E x_a = 0."""
    Ra, ta, Rb, tb = (np.asarray(ca["R"], float), np.asarray(ca["t"], float), np.asarray(cb["R"], float),
                      np.asarray(cb["t"], float))
    R = Rb @ Ra.T
    t = tb - R @ ta
    tx = np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]])
    return tx @ R


def sampson(E, xa, xb):
    """Sampson distance (normalised units) of point pairs [m, 2] under E."""
    ha = np.hstack([xa, np.ones((len(xa), 1))])
    hb = np.hstack([xb, np.ones((len(xb), 1))])
    Ea = ha @ E.T
    Eb = hb @ E
    num = np.sum(hb * Ea, axis=1) ** 2
    den = Ea[:, 0] ** 2 + Ea[:, 1] ** 2 + Eb[:, 0] ** 2 + Eb[:, 1] ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.sqrt(num / den)


# ---------------------------------------------------------------- similarity, plane, metrics
def umeyama(A, B, scale=True):
    """Similarity (s, R, t) minimising |s R A + t - B| over rows (Umeyama 1991). NaN rows ignored."""
    ok = np.all(np.isfinite(A), axis=1) & np.all(np.isfinite(B), axis=1)
    A, B = A[ok], B[ok]
    ma, mb = A.mean(0), B.mean(0)
    a, b = A - ma, B - mb
    U, S, Vt = np.linalg.svd(b.T @ a / len(A))
    D = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        D[2, 2] = -1
    R = U @ D @ Vt
    s = np.trace(np.diag(S) @ D) / np.mean(np.sum(a * a, axis=1)) if scale else 1.0
    return s, R, mb - s * R @ ma


def fit_plane(P):
    """Least-squares plane through points [m, 3] -> (centroid, unit normal, rms distance)."""
    P = P[np.all(np.isfinite(P), axis=1)]
    c = P.mean(0)
    _, S, Vt = np.linalg.svd(P - c)
    n = Vt[2]
    return c, n, float(S[2] / np.sqrt(len(P)))


def mpjpe(X, Y):
    """Mean per joint position error over finite entries of [..., 3]."""
    d = np.linalg.norm(np.asarray(X) - np.asarray(Y), axis=-1)
    return float(np.nanmean(d))


def rmse3d(X, Y):
    d = np.linalg.norm(np.asarray(X) - np.asarray(Y), axis=-1)
    return float(np.sqrt(np.nanmean(d ** 2)))


def segment_cv(X, bones=BONES):
    """Coefficient of variation (%) of each segment length over frames, X [n, k, 3] -> {(a, b): cv}."""
    out = {}
    for a, b in bones:
        L = np.linalg.norm(X[:, a] - X[:, b], axis=1)
        L = L[np.isfinite(L)]
        if len(L) > 2 and np.mean(L) > 0:
            out[(a, b)] = float(100 * np.std(L) / np.mean(L))
    return out


def angle_rmse(a, b):
    """RMS difference of two angle series (deg), wrapped to +-180 deg (an axial angle that passes 180 deg in one
    series and -180 deg in the other is the same angle)."""
    d = np.asarray(a, float) - np.asarray(b, float)
    d = (d + 180.0) % 360.0 - 180.0
    return float(np.sqrt(np.nanmean(d ** 2)))


# ---------------------------------------------------------------- self-calibration
def _norm_obs(obs, cams):
    """obs [n, k, c, 3] (x, y, score) -> normalised [n, k, c, 2]."""
    n, k, c, _ = obs.shape
    out = np.full((n, k, c, 2), np.nan)
    for j in range(c):
        out[:, :, j] = undistort(obs[:, :, j, :2].reshape(-1, 2), cams[j]).reshape(n, k, 2)
    return out


def pair_essential(xa, xb, thr):
    """Pooled normalised pairs -> (R, t unit, inlier mask) of camera b relative to a, or None."""
    import cv2
    if len(xa) < 20:
        return None
    E, mask = cv2.findEssentialMat(xa, xb, np.eye(3), method=cv2.RANSAC, prob=0.999, threshold=thr)
    if E is None or E.shape != (3, 3):
        if E is not None and E.shape[0] > 3:
            E = E[:3]
        else:
            return None
    mask = mask.reshape(-1).astype(bool)
    n, R, t, m2 = cv2.recoverPose(E, xa, xb, np.eye(3), mask=mask.astype(np.uint8).copy())
    return R, t.reshape(3), (m2.reshape(-1) > 0) & mask


def initial_cameras(obs, intr, min_score=0.3, thr_px=4.0, max_pairs=20000, rng=None):
    """Cameras up to a similarity from 2D keypoints alone.

    obs [n, k, c, 3]; intr: list of {"K", "dist"} per camera (focal can be a guess). Picks the pair with the most
    essential-matrix inliers, sets its first camera at the origin and the baseline to 1, places the other cameras
    by PnP on points triangulated from that pair. -> (cams, info)"""
    import cv2
    rng = np.random.default_rng(0) if rng is None else rng
    n, k, c, _ = obs.shape
    cams = [dict(K=np.asarray(i["K"], float), dist=np.asarray(i.get("dist", [0] * 5), float), R=np.eye(3),
                 t=np.zeros(3)) for i in intr]
    xn = _norm_obs(obs, cams)
    seen = np.isfinite(obs[..., 2]) & (obs[..., 2] >= min_score) & np.all(np.isfinite(xn), axis=-1)
    pairs = {}
    for a in range(c):
        for b in range(a + 1, c):
            m = seen[:, :, a] & seen[:, :, b]
            ii = np.argwhere(m)
            if len(ii) > max_pairs:
                ii = ii[rng.choice(len(ii), max_pairs, replace=False)]
            xa, xb = xn[ii[:, 0], ii[:, 1], a], xn[ii[:, 0], ii[:, 1], b]
            f = 0.5 * (cams[a]["K"][0, 0] + cams[b]["K"][0, 0])
            r = pair_essential(xa, xb, thr_px / f)
            if r is None:
                continue
            R, t, inl = r
            Pa = np.hstack([np.eye(3), np.zeros((3, 1))])
            Pb = np.hstack([R, t.reshape(3, 1)])
            Xh = cv2.triangulatePoints(Pa, Pb, xa[inl].T, xb[inl].T)
            X = (Xh[:3] / Xh[3]).T
            ang = _tri_angle(X, np.zeros(3), -R.T @ t)
            pairs[(a, b)] = dict(R=R, t=t, inliers=int(inl.sum()), n=len(ii), angle_deg=float(np.median(ang)))
    if not pairs:
        raise ValueError("no camera pair sees enough common keypoints")
    (a, b), best = max(pairs.items(), key=lambda kv: kv[1]["inliers"] * min(1.0, kv[1]["angle_deg"] / 10.0))
    cams[a]["R"], cams[a]["t"] = np.eye(3), np.zeros(3)
    cams[b]["R"], cams[b]["t"] = best["R"], best["t"]
    placed = {a, b}
    info = {"start_pair": [a, b], "pairs": {f"{p[0]}-{p[1]}": {kk: (round(v, 2) if isinstance(v, float) else v)
                                                              for kk, v in d.items() if kk in ("inliers", "n", "angle_deg")}
                                            for p, d in pairs.items()}}
    while len(placed) < c:
        # triangulate from the placed cameras, then PnP for the camera with the most 2D-3D matches
        pl = sorted(placed)
        Pn = np.stack([np.hstack([cams[j]["R"], cams[j]["t"].reshape(3, 1)]) for j in pl])
        wv = seen[:, :, pl].reshape(-1, len(pl)).astype(float)
        X = triangulate_dlt(Pn, xn[:, :, pl].reshape(-1, len(pl), 2), wv)
        best_j, best_m = None, -1
        for j in range(c):
            if j in placed:
                continue
            m = np.isfinite(X[:, 0]) & seen[:, :, j].reshape(-1)
            if m.sum() > best_m:
                best_j, best_m = j, int(m.sum())
        j = best_j
        m = np.isfinite(X[:, 0]) & seen[:, :, j].reshape(-1)
        if m.sum() < 12:
            raise ValueError(f"camera {j}: too few keypoints seen together with the other cameras")
        idx = np.where(m)[0]
        if len(idx) > max_pairs:
            idx = rng.choice(idx, max_pairs, replace=False)
        f = cams[j]["K"][0, 0]
        ok, rv, tv, inl = cv2.solvePnPRansac(X[idx].astype(np.float64), xn[:, :, j].reshape(-1, 2)[idx].astype(np.float64),
                                             np.eye(3), None, reprojectionError=thr_px / f, iterationsCount=500,
                                             flags=cv2.SOLVEPNP_EPNP)
        if not ok:
            raise ValueError(f"camera {j}: PnP failed")
        cams[j]["R"], cams[j]["t"] = rodrigues(rv.reshape(3)), tv.reshape(3)
        placed.add(j)
    return cams, info


def _tri_angle(X, ca, cb):
    da, db = X - ca, X - cb
    c = np.sum(da * db, axis=1) / (np.linalg.norm(da, axis=1) * np.linalg.norm(db, axis=1))
    return np.degrees(np.arccos(np.clip(c, -1, 1)))


def pair_angles(cams, X):
    """Median triangulation angle (deg) of each camera pair over points X [m, 3]."""
    X = X[np.all(np.isfinite(X), axis=1)]
    out = {}
    for a in range(len(cams)):
        for b in range(a + 1, len(cams)):
            out[f"{a}-{b}"] = round(float(np.median(_tri_angle(X, center(cams[a]), center(cams[b])))), 1) if len(X) else None
    return out


class BAConfig:
    """Bundle adjustment options. Weights are lab choices (no source); see the module docstring."""
    def __init__(self, **kw):
        self.refine_focal = False       # one focal length per camera (fx = fy)
        self.refine_k1 = False          # first radial distortion term per camera
        self.sigma_px = 2.0             # reprojection residuals divided by this (px)
        self.f_scale = 1.5              # soft-L1 knee in units of sigma_px
        self.bone_rel = 0.03            # bone length: 3 % of its length counts as one sigma
        self.sym_rel = 0.05             # left / right bone lengths: 5 % difference = one sigma (0 = off)
        self.smooth = 0.0               # temporal smoothness weight (0 = off): sigma of the second difference as a
                                        # fraction of the mean bone length, per sampled frame step
        self.focal_prior_rel = 0.5      # focal length prior: start value +- 50 % (weak)
        self.k1_prior = 0.3             # k1 prior: 0 +- 0.3 (weak)
        self.min_score = 0.3
        self.max_nfev = 200
        self.__dict__.update(kw)


def bundle_adjust(cams, obs, X0, cfg=None, ref=0, scale_pair=None, consecutive=None):
    """Joint refinement of cameras and 3D joints.

    cams: camera dicts (start); obs [n, k, c, 3]; X0 [n, k, 3] start points (NaN = not used); ref: camera kept at
    the origin; scale_pair (a, b): distance between those camera centres kept at its start value (gauge), default
    (ref, the farthest camera). consecutive [n-1] bool: frame i and i+1 are one sampling step apart (smoothness).
    -> (cams, X [n, k, 3], bone lengths, report)"""
    from scipy.optimize import least_squares
    from scipy.sparse import lil_matrix
    cfg = cfg or BAConfig()
    n, k, c, _ = obs.shape
    sc = obs[..., 2]
    seen = np.isfinite(sc) & (sc >= cfg.min_score) & np.all(np.isfinite(obs[..., :2]), axis=-1)
    has_pt = np.isfinite(X0[..., 0]) & (seen.sum(axis=2) >= 2)
    pt_idx = -np.ones((n, k), int)
    pt_idx[has_pt] = np.arange(has_pt.sum())
    npt = int(has_pt.sum())
    if npt < 20:
        raise ValueError("too few 3D points for bundle adjustment")
    others = [j for j in range(c) if j != ref]
    if scale_pair is None:
        far = max(others, key=lambda j: np.linalg.norm(center(cams[j]) - center(cams[ref])))
        scale_pair = (ref, far)
    d0 = float(np.linalg.norm(center(cams[scale_pair[0]]) - center(cams[scale_pair[1]])))
    ncp = 6 + int(cfg.refine_focal) + int(cfg.refine_k1)
    nb = len(BONES)
    # parameter vector: [cams (others)] [points] [bone lengths]
    f0 = np.array([cam["K"][0, 0] for cam in cams])
    x0 = []
    for j in others:
        x0 += list(rvec(cams[j]["R"])) + list(cams[j]["t"])
        if cfg.refine_focal:
            x0.append(1.0)                                        # focal as a factor of its start value
        if cfg.refine_k1:
            x0.append(float(cams[j]["dist"][0]))
    ref_extra = []
    if cfg.refine_focal:
        ref_extra.append(1.0)
    if cfg.refine_k1:
        ref_extra.append(float(cams[ref]["dist"][0]))
    x0 += ref_extra
    off_pts = len(x0)
    x0 += list(X0[has_pt].reshape(-1))
    off_b = len(x0)
    L0 = []
    for a, b in BONES:
        L = np.linalg.norm(X0[:, a] - X0[:, b], axis=1)
        L0.append(float(np.nanmedian(L)) if np.isfinite(L).any() else 0.0)
    L0 = np.array(L0)
    bone_ok = L0 > 0
    x0 += list(np.where(bone_ok, L0, 1.0))
    x0 = np.array(x0, float)
    mean_bone = float(np.mean(L0[bone_ok])) if bone_ok.any() else 1.0

    # observation lists
    ob = np.argwhere(seen & has_pt[:, :, None])                     # (frame, joint, cam)
    ob_pt = pt_idx[ob[:, 0], ob[:, 1]]
    ob_cam = ob[:, 2]
    ob_uv = obs[ob[:, 0], ob[:, 1], ob[:, 2], :2]
    ob_w = np.sqrt(np.clip(sc[ob[:, 0], ob[:, 1], ob[:, 2]], 0, 1))
    # bone residual list: (frame, bone) with both ends as points
    br = [(i, bi) for bi, (a, b) in enumerate(BONES) if bone_ok[bi]
          for i in np.where(has_pt[:, a] & has_pt[:, b])[0]]
    br = np.array(br, int).reshape(-1, 2)
    br_pa = pt_idx[br[:, 0], np.array([BONES[b][0] for b in br[:, 1]], int)] if len(br) else np.zeros(0, int)
    br_pb = pt_idx[br[:, 0], np.array([BONES[b][1] for b in br[:, 1]], int)] if len(br) else np.zeros(0, int)
    sym = [(p, q) for p, q in SYMMETRIC if bone_ok[p] and bone_ok[q]] if cfg.sym_rel > 0 else []
    sm = []
    if cfg.smooth > 0 and consecutive is not None:
        for i in range(1, n - 1):
            if consecutive[i - 1] and consecutive[i]:
                for j in range(k):
                    if has_pt[i - 1, j] and has_pt[i, j] and has_pt[i + 1, j]:
                        sm.append((pt_idx[i - 1, j], pt_idx[i, j], pt_idx[i + 1, j]))
    sm = np.array(sm, int).reshape(-1, 3)

    def unpack(x):
        cs = [None] * c
        p = 0
        for j in others:
            R = rodrigues(x[p:p + 3])
            t = x[p + 3:p + 6]
            p += 6
            ff = x[p] if cfg.refine_focal else 1.0
            p += int(cfg.refine_focal)
            kk = x[p] if cfg.refine_k1 else cams[j]["dist"][0]
            p += int(cfg.refine_k1)
            cs[j] = (R, t, ff, kk)
        ff = x[p] if cfg.refine_focal else 1.0
        p += int(cfg.refine_focal)
        kk = x[p] if cfg.refine_k1 else cams[ref]["dist"][0]
        cs[ref] = (np.eye(3), np.zeros(3), ff, kk)
        return cs

    def residuals(x):
        cs = unpack(x)
        P = x[off_pts:off_b].reshape(-1, 3)
        L = x[off_b:]
        res = []
        uv = np.empty((len(ob), 2))
        for j in range(c):
            m = ob_cam == j
            if not m.any():
                continue
            R, t, ff, kk = cs[j]
            K = cams[j]["K"]
            d = np.array(cams[j]["dist"], float).copy()
            d[0] = kk
            xc = P[ob_pt[m]] @ R.T + t
            z = np.where(np.abs(xc[:, 2]) < 1e-9, 1e-9, xc[:, 2])
            xd, yd = distort(xc[:, 0] / z, xc[:, 1] / z, d)
            uv[m, 0] = K[0, 0] * ff * xd + K[0, 2]
            uv[m, 1] = K[1, 1] * ff * yd + K[1, 2]
        res.append(((uv - ob_uv) * ob_w[:, None] / cfg.sigma_px).reshape(-1))
        if len(br):
            ln = np.linalg.norm(P[br_pa] - P[br_pb], axis=1)
            Lb = L[br[:, 1]]
            res.append((ln - Lb) / (cfg.bone_rel * np.abs(Lb) + 1e-12))
        for p_, q_ in sym:
            res.append(np.array([(L[p_] - L[q_]) / (cfg.sym_rel * 0.5 * (abs(L[p_]) + abs(L[q_])) + 1e-12)]))
        if len(sm):
            res.append(((P[sm[:, 0]] - 2 * P[sm[:, 1]] + P[sm[:, 2]]) / (cfg.smooth * mean_bone)).reshape(-1))
        # gauge: distance between the scale pair's centres
        ca = -cs[scale_pair[0]][0].T @ cs[scale_pair[0]][1]
        cb = -cs[scale_pair[1]][0].T @ cs[scale_pair[1]][1]
        res.append(np.array([(np.linalg.norm(ca - cb) - d0) / (1e-4 * d0)]))
        pri = []
        for j in range(c):
            if cfg.refine_focal:
                pri.append((cs[j][2] - 1.0) / cfg.focal_prior_rel)
            if cfg.refine_k1:
                pri.append(cs[j][3] / cfg.k1_prior)
        if pri:
            res.append(np.array(pri))
        return np.concatenate(res)

    # Jacobian sparsity
    nres = 2 * len(ob) + len(br) + len(sym) + 3 * len(sm) + 1 + c * (int(cfg.refine_focal) + int(cfg.refine_k1))
    S = lil_matrix((nres, len(x0)), dtype=np.int8)
    cam_cols = {}
    p = 0
    for j in others:
        cam_cols[j] = list(range(p, p + ncp))
        p += ncp
    cam_cols[ref] = list(range(p, p + len(ref_extra)))
    r = 0
    for i in range(len(ob)):
        cols = cam_cols[ob_cam[i]] + [off_pts + 3 * ob_pt[i] + q for q in range(3)]
        for rr in (r, r + 1):
            S[rr, cols] = 1
        r += 2
    for i in range(len(br)):
        S[r, [off_pts + 3 * br_pa[i] + q for q in range(3)] + [off_pts + 3 * br_pb[i] + q for q in range(3)]
          + [off_b + br[i, 1]]] = 1
        r += 1
    for p_, q_ in sym:
        S[r, [off_b + p_, off_b + q_]] = 1
        r += 1
    for i in range(len(sm)):
        cols = [off_pts + 3 * sm[i, z] + q for z in range(3) for q in range(3)]
        for dd in range(3):
            S[r + dd, cols] = 1
        r += 3
    S[r, cam_cols[scale_pair[0]][:6] + cam_cols[scale_pair[1]][:6]] = 1
    r += 1
    for j in range(c):
        extra = cam_cols[j][6:] if j != ref else cam_cols[j]
        for q in extra:
            S[r, q] = 1
            r += 1
    assert r == nres, (r, nres)
    r0 = residuals(x0)
    sol = least_squares(residuals, x0, jac_sparsity=S.tocsr(), method="trf", loss="soft_l1", f_scale=cfg.f_scale,
                        x_scale="jac", max_nfev=cfg.max_nfev, verbose=0)
    cs = unpack(sol.x)
    out = []
    for j in range(c):
        R, t, ff, kk = cs[j]
        K = np.array(cams[j]["K"], float).copy()
        K[0, 0] *= ff
        K[1, 1] *= ff
        d = np.array(cams[j]["dist"], float).copy()
        d[0] = kk
        out.append(dict(K=K, dist=d, R=R, t=np.array(t)))
    X = np.full((n, k, 3), np.nan)
    X[has_pt] = sol.x[off_pts:off_b].reshape(-1, 3)
    L = np.where(bone_ok, sol.x[off_b:], np.nan)
    # reprojection error per camera (px, 2D distance), on the observations used
    rep = {}
    for j in range(c):
        m = ob_cam == j
        if m.any():
            e = np.linalg.norm(project(X[ob[m, 0], ob[m, 1]], out[j]) - ob_uv[m], axis=1)
            bad = ~np.isfinite(e)            # a point that ended behind this camera projects to NaN
            e = e[~bad]                      # (real S999 trial, 2026-12-12: the median was NaN and the check empty)
            rep[j] = {"rmse_px": float(np.sqrt(np.mean(e ** 2))) if len(e) else None,
                      "median_px": float(np.median(e)) if len(e) else None,
                      "observations": int(m.sum()), "not_projectable": int(bad.sum())}
    report = {"cost_start": float(0.5 * np.sum(r0 ** 2)), "cost_end": float(sol.cost), "nfev": int(sol.nfev),
              "status": int(sol.status), "points": npt, "observations": int(len(ob)), "reprojection": rep,
              "scale_pair": list(scale_pair)}
    if cfg.refine_focal or cfg.refine_k1:
        report["intrinsic_se"] = _intrinsic_se(sol, ob, ob_cam, off_pts, off_b, cam_cols, cfg, f0, ref, c, len(br))
    return out, X, L, report


def _intrinsic_se(sol, ob, ob_cam, off_pts, off_b, cam_cols, cfg, f0, ref, c, nbr):
    """Standard errors of the refined focal lengths (px) and k1 from the reprojection rows only (Schur complement
    over the 3D points; Gauss-Newton approximation, sigma from the residuals)."""
    J = sol.jac.tocsr()
    nrep = 2 * len(ob)
    # rows: reprojection + gauge + priors (bone / symmetry / smoothness rows left out)
    nrows = J.shape[0]
    gauge_and_prior = list(range(nrows - 1 - c * (int(cfg.refine_focal) + int(cfg.refine_k1)), nrows))
    rows = np.r_[np.arange(nrep), gauge_and_prior]
    J = J[rows][:, :off_b]
    ncam = off_pts
    Jc = J[:, :ncam].toarray()
    Jp = J[:, ncam:].tocsc()
    A = Jc.T @ Jc
    B = (Jp.T @ Jc)                                      # [np*3, ncam] dense
    B = np.asarray(B)
    npts = (off_b - off_pts) // 3
    Sm = A.copy()
    JpTJp = (Jp.T @ Jp).tocsr()
    for i in range(npts):
        sl = slice(3 * i, 3 * i + 3)
        Ci = JpTJp[sl, sl].toarray()
        try:
            Ci_inv = np.linalg.inv(Ci + 1e-12 * np.eye(3))
        except np.linalg.LinAlgError:
            continue
        Bi = B[sl]
        Sm -= Bi.T @ Ci_inv @ Bi
    fun = sol.fun[:nrep]
    dof = max(1, nrep - ncam - 3 * npts)
    s2 = float(np.sum(fun ** 2) / dof)
    try:
        cov = np.linalg.pinv(Sm) * s2
    except np.linalg.LinAlgError:
        return None
    out = {}
    for j in range(c):
        cols = cam_cols[j]
        q = 6 if j != ref else 0
        d = {}
        if cfg.refine_focal:
            d["focal_se_px"] = float(np.sqrt(max(cov[cols[q], cols[q]], 0)) * f0[j])
            q += 1
        if cfg.refine_k1:
            d["k1_se"] = float(np.sqrt(max(cov[cols[q], cols[q]], 0)))
        out[j] = d
    return out


# ---------------------------------------------------------------- time offsets
SMOOTH_FRAMES = 2.0     # lab: Gaussian sigma (frames, 17 ms at 119.88 fps) of the track smoothing before the search
TRUNC_PX = 10.0         # lab: Sampson errors above this (px) count as this (wrong person, detector outliers)

JUMP_WIN = 7            # lab: frames of the running median of the 2D jump check (58 ms at 119.88 fps)
JUMP_PX = 25.0          # lab: a 2D keypoint further than this from its running median is a detector jump


def drop_jumps(obs, win=JUMP_WIN, px=JUMP_PX):
    """obs with the keypoints of jump_mask removed (NaN) -> (copy, number removed)."""
    bad = jump_mask(obs, win, px) & np.isfinite(obs[..., 0])
    out = obs.copy()
    out[bad] = np.nan
    return out, int(bad.sum())


def jump_mask(obs, win=JUMP_WIN, px=JUMP_PX):
    """obs [n, k, c, 3] -> bool [n, k, c]: keypoints further than px from the running median (win frames) of their
    own track. A detector jump (wrong limb, other person, one-frame flip) is caught here whatever the camera
    geometry; with only two cameras such a jump along the epipolar line cannot be seen in 3D (synthetic 2026-12-12:
    20 % missing, 5 % jumps of 50 to 200 px, true cameras: 86 % caught by the 3D check alone). A body point moving
    smoothly stays near its running median (a constant speed gives exactly the median)."""
    from scipy.ndimage import generic_filter
    n = obs.shape[0]
    bad = np.zeros(obs.shape[:3], bool)
    if n < win:
        return bad
    for d in (0, 1):
        x = obs[..., d]
        med = generic_filter(x, np.nanmedian, size=(win, 1, 1), mode="nearest")
        with np.errstate(invalid="ignore"):
            bad |= np.abs(x - med) > px
    return bad



def smooth_tracks(obs, sigma):
    """Gaussian smoothing of x, y along time, ignoring gaps (normalised convolution); scores unchanged."""
    from scipy.ndimage import gaussian_filter1d
    out = obs.copy()
    ok = np.all(np.isfinite(obs[..., :2]), axis=-1)
    wgt = gaussian_filter1d(ok.astype(float), sigma, axis=0, mode="constant")
    for d in range(2):
        v = gaussian_filter1d(np.where(ok, obs[..., d], 0.0), sigma, axis=0, mode="constant")
        with np.errstate(invalid="ignore", divide="ignore"):
            out[..., d] = np.where(ok, v / wgt, np.nan)
    return out


def shift_track(obs_c, delta_frames):
    """obs_c [n, k, 3] of one camera; returns the observations at frame i + delta (linear interpolation of x, y;
    the score of the nearer frame). Out of range -> NaN. When one of the two frames has no keypoint, the nearer
    frame is taken alone if it has one (at most half a frame, 4.2 ms at 119.88 fps, off in time): without this every
    missing keypoint was also lost in the neighbouring frame (synthetic 2026-12-12, 20 % missing per camera: about
    36 % after a sub-frame shift)."""
    n = obs_c.shape[0]
    q = np.arange(n) + delta_frames
    i0 = np.floor(q).astype(int)
    fr = q - i0
    out = np.full(obs_c.shape, np.nan)
    ok = (i0 >= 0) & (i0 + 1 < n)
    a, b = obs_c[i0[ok]], obs_c[i0[ok] + 1]
    f = fr[ok][:, None]
    out[ok, :, 0] = a[:, :, 0] * (1 - f) + b[:, :, 0] * f
    out[ok, :, 1] = a[:, :, 1] * (1 - f) + b[:, :, 1] * f
    out[ok, :, 2] = np.where(f < 0.5, a[:, :, 2], b[:, :, 2])
    nearer = np.where((f < 0.5)[:, :, None], a, b)                  # [m, k, 3]
    hole = ~np.isfinite(out[ok, :, 0]) & np.isfinite(nearer[:, :, 0])
    tmp = out[ok]
    tmp[hole] = nearer[hole]
    out[ok] = tmp
    exact = ok & (fr == 0)
    out[exact] = obs_c[i0[exact]]
    return out


def _pair_curve(obs, cams, a, b, deltas, use, min_score):
    """Truncated-RMS Sampson error (px) of camera b shifted by each delta against camera a."""
    E = essential_from_cams(cams[a], cams[b])
    cost = []
    for dl in deltas:
        sb_ = shift_track(obs[:, :, b], dl)
        m = use[:, None] & (sb_[:, :, 2] >= min_score) & (obs[:, :, a, 2] >= min_score)
        m &= np.isfinite(sb_[:, :, 0]) & np.isfinite(obs[:, :, a, 0])
        if m.sum() < 30:
            cost.append(np.nan)
            continue
        xa = undistort(obs[:, :, a, :2][m], cams[a])
        xb = undistort(sb_[:, :, :2][m], cams[b])
        v = sampson(E, xa, xb) * cams[b]["K"][0, 0]
        cost.append(float(np.sqrt(np.mean(np.minimum(v, TRUNC_PX) ** 2))))   # truncated RMS: smooth in delta
    return np.array(cost)


def _curve_min(cost, deltas, step):
    """Minimum of a cost curve, refined by a parabola through it and its neighbours -> (delta, curvature, edge)."""
    if not np.isfinite(cost).any():
        return None
    i = int(np.nanargmin(cost))
    best, curv = float(deltas[i]), None
    if 0 < i < len(deltas) - 1 and np.all(np.isfinite(cost[i - 1:i + 2])):
        y0, y1, y2 = cost[i - 1:i + 2]
        den = y0 - 2 * y1 + y2
        if den > 0:
            best = float(deltas[i] + 0.5 * step * (y0 - y2) / den)
            curv = float(den / step ** 2)
    return best, curv, bool(i in (0, len(deltas) - 1)), float(cost[i])


def estimate_offsets(obs, cams, ref=0, max_frames=6.0, step=0.25, min_score=0.3, use=None):
    """Time offset of every camera against camera ref, in frames, from the epipolar (Sampson) error.

    obs [n, k, c, 3]. For every camera pair (a, b) camera b is shifted by delta (its frame i read at i + delta) and
    the truncated RMS Sampson error of the pair is minimised (parabola through the minimum and its neighbours): this
    gives d_ab = delta_b - delta_a. The per-camera offsets are then the weighted least-squares solution of all pairs
    with delta_ref = 0 (weight = curvature of the pair's curve). Until 2026-12-12 each camera was searched against
    all others at once; an other camera that was itself out of step pulled the minimum (synthetic, noise-free, true
    cameras: -4.23 frames found for a true -1.70), and only repeated rounds brought it back.
    Pairs with the reference are searched over +-max_frames, the others over +-2 max_frames.
    -> {cam: {"offset_frames", "curve_min_px", "curvature", "at_edge", "curve", "deltas", "pairs"}}"""
    n, k, c, _ = obs.shape
    use = np.ones(n, bool) if use is None else use
    # Every track is smoothed first (Gaussian, SMOOTH_FRAMES): a linear interpolation between two noisy samples
    # averages their noise, so without smoothing the cost is lowest at half-frame shifts whatever the true offset
    # (seen on the synthetic scene 2026-12-12: +-0.47 frames found for a true 0).
    obs = smooth_tracks(obs, SMOOTH_FRAMES)
    d1 = np.arange(-max_frames, max_frames + 1e-9, step)
    d2 = np.arange(-2 * max_frames, 2 * max_frames + 1e-9, step)
    pairs, curves = {}, {}
    for a in range(c):
        for b in range(a + 1, c):
            dl = d1 if ref in (a, b) else d2
            cost = _pair_curve(obs, cams, a, b, dl, use, min_score)
            r = _curve_min(cost, dl, step)
            curves[(a, b)] = (cost, dl)
            if r is not None:
                pairs[(a, b)] = r
    # least squares over the usable pairs (not at the edge of the search)
    free = [j for j in range(c) if j != ref]
    rows, rhs, wts = [], [], []
    for (a, b), (d, curv, edge, _) in pairs.items():
        if edge:
            continue
        row = np.zeros(len(free))
        if b != ref:
            row[free.index(b)] += 1.0
        if a != ref:
            row[free.index(a)] -= 1.0
        rows.append(row)
        rhs.append(d)
        wts.append(np.sqrt(curv) if curv else 1.0)
    sol = {}
    if rows:
        A, y, w = np.array(rows), np.array(rhs), np.array(wts)
        seen = np.abs(A).sum(axis=0) > 0
        if seen.any():
            x, *_ = np.linalg.lstsq(A[:, seen] * w[:, None], y * w, rcond=None)
            for jj, v in zip(np.flatnonzero(seen), x):
                sol[free[jj]] = float(v)
    out = {}
    for j in free:
        key = (min(ref, j), max(ref, j))
        sgn = 1.0 if ref < j else -1.0
        own = {f"{a}-{b}": {"offset_frames": round(p[0], 3), "curvature": p[1], "at_edge": p[2]}
               for (a, b), p in pairs.items() if j in (a, b)}
        if j not in sol:
            pr = pairs.get(key)
            out[j] = None if pr is None else {"offset_frames": sgn * pr[0], "curve_min_px": pr[3], "curvature": pr[1],
                                              "at_edge": True, "curve": None, "deltas": None, "pairs": own}
            continue
        pr = pairs.get(key)
        cost, dl = curves.get(key, (np.array([]), np.array([])))
        out[j] = {"offset_frames": sol[j], "curve_min_px": None if pr is None else pr[3],
                  "curvature": None if pr is None else pr[1],
                  "at_edge": False,            # solved from pairs whose minimum lies inside the search range
                  "curve": [None if not np.isfinite(v) else round(float(v), 3) for v in sgn_curve(cost, sgn)],
                  "deltas": [round(float(sgn * d), 3) for d in (dl if sgn > 0 else dl[::-1])], "pairs": own}
    return out


def sgn_curve(cost, sgn):
    """A pair curve written for camera j against the reference: reversed when the reference is the shifted one."""
    return cost if sgn > 0 else cost[::-1]


# ---------------------------------------------------------------- world frame and scale
FOOT_GROUPS = [(L_HE, R_HE), (L_BT, R_BT), (L_ST, R_ST)]   # keypoint types: heels, big toes, small toes
MIN_SPREAD = 0.15       # lab: second / first singular value of the centred stance points; below it they lie on a line


def world_from_feet(X, stand=None, speed_rel=0.02):
    """World frame from 3D keypoints X [n, k, 3] in calibration units.

    Floor: the foot keypoints (heels, big toes, small toes) of frames where that point moves less than speed_rel x hip
    width per frame (stance). The keypoints of one type are taken to lie at one height above the floor, but heels and
    toes may lie at different heights (a heel keypoint sits above the sole; synthetic check 2026-12-12: a 2 cm heel
    to toe difference tilts a single plane through both by about 7 deg): every type is centred on its own mean and
    the normal is the direction of least spread of all centred points. That needs stance points spread over the floor
    (walking); when they lie on a line (standing only), one plane through all of them is used and marked ASSUMED
    (heels and toes at equal height). Z = normal pointing to the head; origin = midpoint of the heels in the standing
    frames `stand` (bool [n]; default the first 10 % of frames) projected on the floor; X = right hip -> left hip
    there, projected on the floor. -> (Rw, o, info): world = Rw @ (p - o)."""
    n = X.shape[0]
    stand = np.arange(n) < max(1, n // 10) if stand is None else stand
    hipw = np.nanmedian(np.linalg.norm(X[:, L_HIP] - X[:, R_HIP], axis=1))
    groups = []
    for grp in FOOT_GROUPS:
        pts = []
        for j in grp:
            v = np.linalg.norm(np.diff(X[:, j], axis=0), axis=1)
            still = np.r_[False, v < speed_rel * hipw] & np.isfinite(X[:, j, 0])
            pts.append(X[still, j])
        P = np.concatenate(pts)
        if len(P) >= 4:
            groups.append(P)
    info = {"floor_points": int(sum(len(g) for g in groups))}
    head = np.nanmean(X[stand][:, [HEAD, NECK, L_SH, R_SH]].reshape(-1, 3), axis=0)
    nrm, c0 = None, None
    if groups and info["floor_points"] >= 12:
        cen = np.concatenate([g - g.mean(0) for g in groups])
        _, S, Vt = np.linalg.svd(cen, full_matrices=False)
        spread = float(S[1] / S[0]) if S[0] > 0 else 0.0
        info["stance_spread"] = round(spread, 3)
        allp = np.concatenate(groups)
        if spread >= MIN_SPREAD:
            nrm = Vt[2]
            d = np.concatenate([(g - g.mean(0)) @ nrm for g in groups])
            info.update(source="floor from the foot keypoints in stance (one height per keypoint type)",
                        plane_rms_rel_hip=round(float(np.sqrt(np.mean(d ** 2)) / hipw), 4))
            c0 = groups[0].mean(0)              # heels' level
        else:
            c0, nrm, rms = fit_plane(allp)
            info.update(source="ASSUMED: heels and toes at equal height (stance points on a line: no walking in "
                               "these trials); a 2 cm difference tilts the vertical by about 7 deg",
                        plane_rms_rel_hip=round(float(rms / hipw), 4))
    if nrm is None:
        feet = np.nanmean(X[stand][:, [L_AN, R_AN]].reshape(-1, 3), axis=0)
        nrm = head - feet
        c0 = feet
        info.update(source="ASSUMED: ankles -> head in standing taken as vertical (too few still foot keypoints)")
    nrm = nrm / np.linalg.norm(nrm)
    if np.dot(head - c0, nrm) < 0:
        nrm = -nrm
    heels = np.nanmean(X[stand][:, [L_HE, R_HE]].reshape(-1, 3), axis=0)
    if not np.all(np.isfinite(heels)):
        heels = np.nanmean(X[stand][:, [L_AN, R_AN]].reshape(-1, 3), axis=0)
    o = heels - np.dot(heels - c0, nrm) * nrm
    xh = np.nanmean(X[stand][:, L_HIP] - X[stand][:, R_HIP], axis=0)
    xh = xh - np.dot(xh, nrm) * nrm
    xh /= np.linalg.norm(xh)
    y = np.cross(nrm, xh)
    Rw = np.stack([xh, y, nrm])                 # rows: world axes in calibration coordinates
    info["origin_note"] = "origin at the heel keypoints' level (above the floor by the heel keypoint height)"
    return Rw, o, info


def transform_cameras(cams, Rw, o, s):
    """Cameras in calibration units -> world: X_world = s * Rw @ (X - o)."""
    out = []
    for cam in cams:
        R, t = np.asarray(cam["R"], float), np.asarray(cam["t"], float)
        out.append(dict(cam, R=R @ Rw.T, t=s * (R @ o + t)))
    return out


def transform_points(X, Rw, o, s):
    return s * (X - o) @ Rw.T
