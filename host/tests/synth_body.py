"""Synthetic multi-camera keypoint data with a known answer, for the camera self-calibration tests (test_selfcal.py)
and tools/selfcal_validate.py. Scene of the validation plan (2026-12-12, criteria S1 to S10):

  three 1920 x 1080 cameras, focal 1000 px, 3.5 to 4.5 m from the middle of the capture area, about 110 deg apart,
  heights 1.1 to 1.7 m, aimed at a point 1 m above the floor; 119.88 fps. A Halpe26 skeleton with fixed segment
  lengths stands still for 1 s, walks a circle of 0.8 m radius for 5 s, bends forward to 60 deg and back over 3 s,
  then turns the trunk +-30 deg and bends it sideways +-20 deg over 3 s. World: X, Y on the floor, Z up, metres.

Every number here is a test setting, not a measurement of the lab.
"""
import numpy as np

FPS = 119.88
W, H = 1920, 1080
NK = 26


def rot(ax, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    if ax == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if ax == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def look_at(C, target, f=1000.0, k1=0.0):
    """Camera dict at centre C looking at target, image y down, world Z up."""
    z = target - C
    z = z / np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1.0])
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.stack([x, y, z])
    return dict(K=np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]]), dist=np.array([k1, 0, 0, 0, 0.0]),
                R=R, t=-R @ C, size=[W, H])


def cameras(f=1000.0, k1=0.0, layout="ring", n=3):
    tgt = np.array([0, 0, 1.0])
    if layout == "line":                        # degenerate: all centres on one line through the person
        Cs = [np.array([0, -4.0, 1.4]), np.array([0, -5.5, 1.4]), np.array([0, -7.0, 1.4])]
    else:
        az = [-55.0, 55.0, 180.0]
        rad = [4.0, 3.5, 4.5]
        hgt = [1.1, 1.7, 1.4]
        Cs = [np.array([r * np.sin(np.radians(a)), -r * np.cos(np.radians(a)), h]) for a, r, h in zip(az, rad, hgt)]
    return [look_at(C, tgt, f, k1) for C in Cs[:n]]


# body model, local frames: X = left, Y = posterior, Z = up; lengths in metres (test values)
PELVIS_H = 0.92
THIGH, SHANK = 0.46, 0.45
ANKLE_H = 0.08                  # ankle keypoint above the floor
HEEL = np.array([0, 0.06, -0.06])   # heel keypoint from the ankle: 2 cm above the floor (a keypoint is not the sole)
BIG_TOE = np.array([0, -0.17, -0.08])
SMALL_TOE = np.array([0.04, -0.14, -0.08])     # x mirrored for the right foot
WALK = (1.0, 6.0)               # s
STEP_T = 0.55                   # s per step


def _path(u):
    """Point on the walking circle (radius 0.8 m, through the origin) at arc fraction u, and the heading (deg)."""
    ph = 2 * np.pi * u
    return np.array([0.8 * np.sin(ph), 0.8 * (1 - np.cos(ph))]), np.degrees(ph)


def _feet(t):
    """Ankle positions (x, y, z) and foot headings of the left and right foot at time t during the walk: each foot is
    planted for one step time while the other swings (no double support; a test motion, not a gait model)."""
    out = []
    for side in (0, 1):
        # foot `side` is planted during steps of parity side; plants at the path point of the middle of its stance
        k = np.floor((t - WALK[0]) / STEP_T)
        if (k % 2) == side:                              # planted
            tc = WALK[0] + (k + 0.5) * STEP_T
            p, h = _path(np.clip((tc - WALK[0]) / (WALK[1] - WALK[0]), 0, 1))
            z = 0.0
        else:                                            # swinging from the last plant to the next
            t0 = WALK[0] + (k - 0.5) * STEP_T
            t1 = WALK[0] + (k + 1.5) * STEP_T
            f = (t - (WALK[0] + k * STEP_T)) / STEP_T
            pa, ha = _path(np.clip((t0 - WALK[0]) / (WALK[1] - WALK[0]), 0, 1))
            pb, hb = _path(np.clip((t1 - WALK[0]) / (WALK[1] - WALK[0]), 0, 1))
            p, h = pa + (pb - pa) * f, ha + (hb - ha) * f
            z = 0.06 * np.sin(np.pi * f)
        lat = (0.10 if side == 0 else -0.10)
        off = rot("z", h) @ np.array([lat, 0, 0])
        out.append((np.array([p[0] + off[0], p[1] + off[1], ANKLE_H + z]), h))
    return out


def _knee(hip, ankle, fwd):
    """Knee from a two-link leg: bends forward (towards fwd)."""
    d = ankle - hip
    L = np.linalg.norm(d)
    L = min(L, THIGH + SHANK - 1e-6)
    a = (THIGH ** 2 - SHANK ** 2 + L ** 2) / (2 * L)
    h = np.sqrt(max(THIGH ** 2 - a ** 2, 0))
    u = d / np.linalg.norm(d)
    f = fwd - np.dot(fwd, u) * u
    f = f / np.linalg.norm(f)
    return hip + a * u + h * f


def skeleton(t, motion="full"):
    """Joint positions [26, 3] at time t (s), plus the true thorax / pelvis rotations (for angle checks)."""
    heading, pos = 0.0, np.array([0.0, 0.0])
    flex = lat = axial = 0.0
    walking = motion != "static" and WALK[0] <= t < WALK[1]
    if motion != "static":
        if walking:
            pos, heading = _path((t - WALK[0]) / (WALK[1] - WALK[0]))
        elif 6.0 <= t < 9.0:                    # forward bend to 60 deg and back
            flex = 30 * (1 - np.cos(2 * np.pi * (t - 6.0) / 3.0))
        elif 9.0 <= t < 12.0:                   # axial turn and lateral bend
            u = (t - 9.0) / 3.0
            axial = 30 * np.sin(2 * np.pi * u)
            lat = 20 * np.sin(4 * np.pi * u)
    Rh = rot("z", heading)
    pel = np.array([pos[0], pos[1], PELVIS_H])
    Rp = Rh                                     # pelvis follows the heading
    Rt = Rh @ rot("z", axial) @ rot("y", -lat) @ rot("x", -flex)   # thorax: flex +forward (towards -Y), lat +left
    P = np.zeros((NK, 3))
    loc_p = lambda v: pel + Rp @ np.asarray(v, float)                       # noqa: E731
    loc_t = lambda v: pel + Rt @ np.asarray(v, float)                       # noqa: E731
    P[11], P[12] = loc_p([0.10, 0, 0]), loc_p([-0.10, 0, 0])                # hips
    P[19] = loc_p([0, 0, 0])                                                # hip (Halpe "hip" = pelvis centre)
    P[5], P[6] = loc_t([0.19, 0.02, 0.48]), loc_t([-0.19, 0.02, 0.48])      # shoulders
    P[18] = loc_t([0, 0.02, 0.52])                                          # neck
    P[17] = loc_t([0, 0.0, 0.78])                                           # head (top)
    P[0] = loc_t([0, -0.10, 0.66])                                          # nose
    P[1], P[2] = loc_t([0.035, -0.08, 0.69]), loc_t([-0.035, -0.08, 0.69])  # eyes
    P[3], P[4] = loc_t([0.075, 0.0, 0.67]), loc_t([-0.075, 0.0, 0.67])      # ears
    swing = 20 * np.sin(2 * np.pi * (t - WALK[0]) / (2 * STEP_T)) if walking else 0.0
    for side, s in ((0, 1), (1, -1)):                                       # arms hang, swing with the walk
        sh = P[5 + side]
        sw = rot("x", s * swing)
        el = sh + Rt @ sw @ np.array([0.02 * s, 0.0, -0.29])
        P[7 + side] = el
        P[9 + side] = el + Rt @ sw @ rot("x", -20) @ np.array([0, 0.0, -0.26])
    if walking:
        feet = _feet(t)
    else:
        feet = []
        for s_ in (1, -1):
            q = pel + Rp @ np.array([s_ * 0.10, 0, 0])
            feet.append((np.array([q[0], q[1], ANKLE_H]), heading))
    fwd = Rp @ np.array([0, -1.0, 0])
    for side, s in ((0, 1), (1, -1)):
        an, h = feet[side]
        hp = P[11 + side]
        kn = _knee(hp, an, fwd)
        an = kn + SHANK * (an - kn) / np.linalg.norm(an - kn)             # keep the shank length exact
        P[13 + side], P[15 + side] = kn, an
        Rf = rot("z", h)
        P[24 + side] = an + Rf @ HEEL
        P[20 + side] = an + Rf @ BIG_TOE
        P[22 + side] = an + Rf @ (SMALL_TOE * np.array([s, 1, 1]))
    return P, Rt, Rp


def sequence(duration=12.0, fps=FPS, motion="full"):
    n = int(round(duration * fps))
    t = np.arange(n) / fps
    X = np.zeros((n, NK, 3))
    Rt = np.zeros((n, 3, 3))
    Rp = np.zeros((n, 3, 3))
    for i, ti in enumerate(t):
        X[i], Rt[i], Rp[i] = skeleton(ti, motion)
    return t, X, Rt, Rp


def observe(cams, t, motion="full", offsets_s=None, noise_px=2.0, missing=0.0, outliers=0.0, rng=None):
    """2D observations [n, 26, c, 3] (x, y, score) of the skeleton; camera c sees the body at t + offsets_s[c]
    (a camera that started late). Scores: 0.85 +- 0.05 for good points; outliers get 0.4 to 0.9."""
    rng = np.random.default_rng(1) if rng is None else rng
    import mvgeom
    c = len(cams)
    offsets_s = [0.0] * c if offsets_s is None else offsets_s
    n = len(t)
    obs = np.full((n, NK, c, 3), np.nan)
    out_mask = np.zeros((n, NK, c), bool)
    for j, cam in enumerate(cams):
        Xj = np.stack([skeleton(ti + offsets_s[j], motion)[0] for ti in t])
        p = mvgeom.project(Xj, cam) + rng.normal(0, noise_px, (n, NK, 2))
        sc = np.clip(rng.normal(0.85, 0.05, (n, NK)), 0.31, 1.0)
        inside = (p[..., 0] >= 0) & (p[..., 0] < W) & (p[..., 1] >= 0) & (p[..., 1] < H)
        if outliers > 0:
            o = rng.random((n, NK)) < outliers
            mag = rng.uniform(50, 200, (n, NK))
            ang = rng.uniform(0, 2 * np.pi, (n, NK))
            p[o, 0] += mag[o] * np.cos(ang[o])
            p[o, 1] += mag[o] * np.sin(ang[o])
            sc[o] = rng.uniform(0.4, 0.9, o.sum())
            out_mask[:, :, j] = o
        if missing > 0:
            inside &= rng.random((n, NK)) >= missing
        obs[:, :, j, :2] = np.where(inside[..., None], p, np.nan)
        obs[:, :, j, 2] = np.where(inside, sc, np.nan)
    return obs, out_mask
