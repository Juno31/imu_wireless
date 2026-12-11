"""3D keypoints and trunk angles from calibrated cameras (pose3d_worker.py, markerless pose phase 2, 2026-12-12).

Pass criteria, set before the test was run (plan validation V5, here on synthetic keypoints with a known answer):
  T1  exact projections of a known body into three calibrated cameras: every trunk keypoint is triangulated to within
      1e-6 m before filtering (pose3d csv after filtering: within 1 mm while the body is still) and the reprojection
      error is below 0.01 px
  T2  thorax flexes forward over a still pelvis (0 -> 30 deg, 0.5 Hz half cosine): thorax_flex and thorax_pelvis_flex
      follow the true angle within 1 deg, positive; lateral and axial stay within 1 deg of 0
  T3  the whole body bends 20 deg to the left: thorax_lat, pelvis_lat within 1 deg of +20; thorax_pelvis_* within 1 deg
      of 0
  T4  the whole body turns 25 deg to the left: thorax_axial, pelvis_axial within 1 deg of +25; thorax_pelvis_* within
      1 deg of 0
  T5  a keypoint seen by only one camera (the others' confidence below MIN_SCORE) is not triangulated (empty cells)
  T6  T2 with Gaussian noise of 2 px on every keypoint: RMS error of thorax_flex below 2 deg (lab bound, not from a
      source; it says how much 2 px of detector noise costs after the 6 Hz filter with these camera positions)
  T7  T2 with the participant facing 60 deg away from the cameras' axis (body heading not along the board): the same
      result within 1 deg (the body frame comes from the hips, not from the board)
Signs as the IMU angles in Review: flexion + forward, lateral bend + left, axial rotation + left.
Skipped without OpenCV or SciPy (they live in the pose environment, not in the GUI's Python).
"""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

try:
    import cv2  # noqa: F401
    import scipy.signal  # noqa: F401
except Exception:  # noqa: BLE001
    cv2 = None

import pose3d_worker as pw  # noqa: E402
import pose_worker  # noqa: E402

FPS = 119.88
K = np.array([[1100.0, 0, 955.0], [0, 1100.0, 545.0], [0, 0, 1]])
# body at the reference: left = world +X, posterior = world +Y (facing -Y, towards the cameras), up = +Z
HIP = {pw.L_HIP: [0.15, 0, 1.0], pw.R_HIP: [-0.15, 0, 1.0]}
SH = {pw.L_SH: [0.2, 0.0, 1.5], pw.R_SH: [-0.2, 0.0, 1.5]}
MID_HIP = np.array([0, 0, 1.0])


def rot(ax, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    if ax == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if ax == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def look_at(C, target):
    z = target - C
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1.0])
    x /= np.linalg.norm(x)
    return np.vstack([x, np.cross(z, x), z])


CAMS = {}
for _n, _C in (("cam1", [2.2, -2.5, 1.3]), ("cam2", [0.0, -3.0, 1.4]), ("cam3", [-2.1, -2.4, 1.2])):
    _C = np.array(_C)
    _R = look_at(_C, MID_HIP + [0, 0, 0.2])
    CAMS[_n] = (_R, -_R @ _C)


def profile(n, amp):
    """0 for the first second (reference), then a 0.5 Hz half cosine to amp, held."""
    t = np.arange(n) / FPS
    x = np.clip((t - 1.0) / 1.0, 0, 1)
    return amp * (1 - np.cos(np.pi * x)) / 2


def body(n, thorax_rel, pelvis):
    """thorax_rel, pelvis: functions frame -> rotation matrix (thorax relative to pelvis, pelvis in world).
    Returns [n, 26, 3] world keypoints (only the four trunk keypoints are meaningful)."""
    P = np.zeros((n, len(pose_worker.KEYPOINTS), 3))
    for i in range(n):
        Rp = pelvis(i)
        Rt = Rp @ thorax_rel(i)
        P[i, :] = MID_HIP
        for k, v in HIP.items():
            P[i, k] = MID_HIP + Rp @ (np.array(v) - MID_HIP)
        for k, v in SH.items():
            P[i, k] = MID_HIP + Rt @ (np.array(v) - MID_HIP)
    return P


class Pose3d(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_worker(self, P, noise_px=0.0, score=None, seed=1):
        """Project P into the cameras, write keypoints CSVs + calibration, run pose3d_worker.main."""
        rng = np.random.default_rng(seed)
        n, k = P.shape[:2]
        cal = {"intrinsics": {}, "extrinsics": {}}
        pairs = []
        for c, (R, t) in CAMS.items():
            cal["intrinsics"][c] = {"K": K.tolist(), "dist": [0, 0, 0, 0, 0]}
            cal["extrinsics"][c] = {"R": R.tolist(), "t": t.tolist()}
            x = np.einsum("ij,nkj->nki", K, np.einsum("ij,nkj->nki", R, P) + t)
            uv = x[..., :2] / x[..., 2:3] + rng.normal(0, noise_px, (n, k, 2)) if noise_px else x[..., :2] / x[..., 2:3]
            s = np.zeros((n, k))
            s[:, [pw.L_SH, pw.R_SH, pw.L_HIP, pw.R_HIP]] = 0.9
            if score is not None:
                s = score(c, s)
            path = os.path.join(self.dir, f"{c}.csv")
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(pose_worker.header())
                for i in range(n):
                    row = [i, f"{10.0 + i / FPS:.6f}", 1]
                    for j in range(k):
                        row += [f"{uv[i, j, 0]:.4f}", f"{uv[i, j, 1]:.4f}", f"{s[i, j]:.3f}"]
                    w.writerow(row)
            pairs.append([c, path])
        cp = os.path.join(self.dir, "cal.json")
        with open(cp, "w", encoding="utf-8") as f:
            json.dump(cal, f)
        op, oa = os.path.join(self.dir, "p.csv"), os.path.join(self.dir, "a.csv")
        pw.main(["--cal", cp, "--kp", json.dumps(pairs), "--out-points", op, "--out-angles", oa])
        with open(op, newline="", encoding="utf-8") as f:
            pts = list(csv.DictReader(f))
        with open(oa, newline="", encoding="utf-8") as f:
            ang = list(csv.DictReader(f))
        return pts, ang

    @staticmethod
    def col(rows, name):
        return np.array([float(r[name]) if r[name] != "" else np.nan for r in rows])

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t1_exact(self):
        P = body(240, lambda i: np.eye(3), lambda i: np.eye(3))
        n, k = P.shape[:2]
        Pm = []
        for R, t in CAMS.values():
            Pm.append(np.hstack([R, t.reshape(3, 1)]))
        Pm = np.array(Pm)
        uv = np.stack([(np.einsum("ij,nj->ni", R, P[0]) + t) for R, t in CAMS.values()], axis=1)
        uv = uv[..., :2] / uv[..., 2:3]
        X = pw.triangulate(Pm, uv, np.ones((k, 3)))
        self.assertLess(np.max(np.abs(X - P[0])), 1e-6)
        pts, _ = self.run_worker(P)
        for kp in (pw.L_SH, pw.R_SH, pw.L_HIP, pw.R_HIP):
            nm = pose_worker.KEYPOINTS[kp]
            got = np.stack([self.col(pts, f"{nm}_{a}") for a in "XYZ"], axis=1)
            self.assertLess(np.max(np.abs(got - P[:, kp])), 1e-3, nm)
            self.assertLess(np.nanmax(self.col(pts, f"{nm}_err_px")), 0.01, nm)

    def check(self, ang, expect, tol=1.0, skip=0):
        for name, truth in expect.items():
            got = self.col(ang, name)[skip:]
            err = np.max(np.abs(got - truth[skip:]))
            self.assertLess(err, tol, f"{name}: max error {err:.2f} deg")

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t2_flexion(self):
        n = 480
        a = profile(n, 30.0)
        _, ang = self.run_worker(body(n, lambda i: rot("x", a[i]), lambda i: np.eye(3)))
        z = np.zeros(n)
        self.check(ang, {"thorax_flex_deg": a, "thorax_pelvis_flex_deg": a, "thorax_lat_deg": z, "thorax_axial_deg": z,
                         "thorax_pelvis_lat_deg": z, "thorax_pelvis_axial_deg": z, "pelvis_lat_deg": z,
                         "pelvis_axial_deg": z})
        self.assertNotIn("pelvis_flex_deg", ang[0])

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t3_lateral(self):
        n = 480
        a = profile(n, 20.0)
        _, ang = self.run_worker(body(n, lambda i: np.eye(3), lambda i: rot("y", a[i])))
        z = np.zeros(n)
        self.check(ang, {"thorax_lat_deg": a, "pelvis_lat_deg": a, "thorax_pelvis_flex_deg": z,
                         "thorax_pelvis_lat_deg": z, "thorax_pelvis_axial_deg": z})

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t4_axial(self):
        n = 480
        a = profile(n, 25.0)
        _, ang = self.run_worker(body(n, lambda i: np.eye(3), lambda i: rot("z", a[i])))
        z = np.zeros(n)
        self.check(ang, {"thorax_axial_deg": a, "pelvis_axial_deg": a, "thorax_pelvis_flex_deg": z,
                         "thorax_pelvis_lat_deg": z, "thorax_pelvis_axial_deg": z})

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t5_one_camera(self):
        P = body(120, lambda i: np.eye(3), lambda i: np.eye(3))

        def score(c, s):
            if c != "cam1":
                s[:, pw.L_SH] = 0.1
            return s
        pts, _ = self.run_worker(P, score=score)
        self.assertTrue(all(r["left_shoulder_X"] == "" for r in pts))
        self.assertTrue(all(r["left_shoulder_cams"] == "1" for r in pts))
        self.assertTrue(all(r["right_shoulder_X"] != "" for r in pts))

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t6_noise(self):
        n = 480
        a = profile(n, 30.0)
        _, ang = self.run_worker(body(n, lambda i: rot("x", a[i]), lambda i: np.eye(3)), noise_px=2.0)
        err = self.col(ang, "thorax_flex_deg") - a
        rms = float(np.sqrt(np.nanmean(err ** 2)))
        print(f"\nT6: 2 px noise -> thorax_flex RMS error {rms:.2f} deg, max {np.nanmax(np.abs(err)):.2f} deg")
        self.assertLess(rms, 2.0)

    @unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed")
    def test_t7_heading(self):
        n = 480
        a = profile(n, 30.0)
        H = rot("z", 60.0)
        _, ang = self.run_worker(body(n, lambda i: rot("x", a[i]), lambda i: H))
        z = np.zeros(n)
        self.check(ang, {"thorax_flex_deg": a, "thorax_pelvis_flex_deg": a, "thorax_lat_deg": z, "thorax_axial_deg": z,
                         "pelvis_axial_deg": z})


if __name__ == "__main__":
    unittest.main()
