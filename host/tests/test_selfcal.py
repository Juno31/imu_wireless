"""Camera self-calibration from the participant's 2D keypoints (mvgeom.py, selfcal_worker.py, pose3d_worker.py;
2026-12-12, "calibration-free multi-view 3D markerless capture").

Pass criteria, set in the plan before the code was written (plan document, section "Validation criteria"; all lab
thresholds without a source). Synthetic scene of tests/synth_body.py: three 1920 x 1080 cameras, focal 1000 px,
3.5 to 4.5 m away, about 110 deg apart; a Halpe26 body that stands, walks a circle, bends forward to 60 deg, turns and
bends sideways; 2D noise sigma = 2 px per axis. Errors after a similarity alignment to the truth when not metric.

  S1  known intrinsics, exact sync: rotation error <= 0.5 deg per camera; position error <= 2 % of the camera
      distance; MPJPE <= 15 mm; reprojection RMSE (2D distance) <= 1.1 x sqrt(2) x sigma
  S2  focal length unknown (range search, then refined): focal error <= 3 %; MPJPE <= 25 mm; standard error reported
  S3  radial distortion k1 = -0.05 present and estimated: MPJPE <= 20 mm; reprojection RMSE as S1
  S4  cameras off by +14.2 and -29.1 ms against the first: refined offsets within 2 ms of the truth
  S5  joint angles (pose3d_worker.angles) from the reconstruction vs from the true joints: thorax / pelvis RMSE
      <= 1.5 deg; peak forward flexion with and without the bone-length / symmetry terms differs <= 1 deg
  S6  20 % keypoints missing per camera, 5 % gross outliers (50 to 200 px): trunk in 3D in >= 95 % of the frames
      after the gap filling of pose3d_worker (gaps <= 10 frames); MPJPE <= 20 mm; >= 90 % of the outlier
      observations of points seen by 3 cameras left out of the 3D points.
      Changed after the first run (2026-12-12): as first written the trunk was counted before gap filling and all
      outliers were counted. With 20 % missing per camera a keypoint is seen by >= 2 of 3 cameras in 0.896 of the
      frames, so all 4 trunk points in at most 0.896^4 = 64 % (measured with the true cameras: 55 %): the criterion
      could not be met by any method. An outlier seen with only one other camera can lie along that camera's
      epipolar line and then cannot be detected (measured with the true cameras: 86 % of all outliers left out).
  S7  only two cameras: calibration completes; MPJPE <= 30 mm
  S8  participant standing still: refused ("insufficient observations"); cameras on one line through the person:
      refused or a failed check; no measured length: "metric": false and pose3d_worker writes no TRC file
  S9  metric scale from a known camera distance and from the exact heel-to-head height: segment lengths within 1 %
  S10 world frame from the feet: vertical (Z) within 1 deg of the true vertical
Skipped without OpenCV or SciPy (they live in the pose environment).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import cv2  # noqa: F401
    import scipy.optimize  # noqa: F401
except Exception:  # noqa: BLE001
    cv2 = None

if cv2 is not None:
    import mvgeom as mg
    import selfcal_worker as sw
    import synth_body as sb
    import pose3d_worker as pw

NAMES = ["cam1", "cam2", "cam3"]
SIGMA = 2.0
_SEQ = {}


def seq():
    if "s" not in _SEQ:
        _SEQ["s"] = sb.sequence()
    return _SEQ["s"]


def run(cams, obs, intr=True, names=NAMES, **kw):
    if intr is True:
        intr = [dict(K=c["K"], dist=c["dist"]) for c in cams]
    kw.setdefault("max_frames", 300)
    return sw.self_calibrate([{"name": "tr", "obs": obs}], names, [(sb.W, sb.H)] * len(names), sb.FPS, intr=intr,
                             log=lambda m, p: None, **kw)


def aligned(Xe, X):
    s, R, t = mg.umeyama(Xe.reshape(-1, 3), X.reshape(-1, 3))
    return (s * Xe.reshape(-1, 3) @ R.T + t).reshape(Xe.shape), s, R, t


@unittest.skipIf(cv2 is None, "OpenCV / SciPy not installed (pose environment)")
class SelfCal(unittest.TestCase):
    def test_s1_known_intrinsics(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        res, pt = run(cams, obs)
        Xa, s, R, tt = aligned(pt[0]["Xw"], X)
        mpjpe = 1000 * mg.mpjpe(Xa, X)
        for j, n in enumerate(NAMES):
            Re = np.array(res["extrinsics"][n]["R"]) @ R.T
            rot = mg.rot_angle_deg(Re, cams[j]["R"])
            C = s * R @ np.array(res["extrinsics"][n]["center"]) + tt
            pos = 100 * np.linalg.norm(C - mg.center(cams[j])) / np.linalg.norm(mg.center(cams[j]) - [0, 0, 1.0])
            print(f"\nS1 {n}: rotation {rot:.3f} deg, position {pos:.2f} %, reprojection RMSE "
                  f"{res['quality']['reprojection'][n]['rmse_px']} px")
            self.assertLessEqual(rot, 0.5)
            self.assertLessEqual(pos, 2.0)
            self.assertLessEqual(res["quality"]["reprojection"][n]["rmse_px"], 1.1 * np.sqrt(2) * SIGMA)
        print(f"S1 MPJPE {mpjpe:.1f} mm")
        self.assertLessEqual(mpjpe, 15.0)
        self.assertTrue(res["ok"], res["checks"])
        self.assertFalse(res["scale"]["metric"])

    def test_s2_unknown_focal(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        res, pt = run(cams, obs, intr=None)
        Xa, *_ = aligned(pt[0]["Xw"], X)
        mpjpe = 1000 * mg.mpjpe(Xa, X)
        for n in NAMES:
            f = res["intrinsics"][n]["K"][0][0]
            se = res["quality"]["intrinsic_se"][n]["focal_se_px"]
            print(f"\nS2 {n}: focal {f:.1f} px (true 1000) +- {se:.1f}")
            self.assertLessEqual(abs(f - 1000) / 1000 * 100, 3.0)
            self.assertGreater(se, 0)
        print(f"S2 MPJPE {mpjpe:.1f} mm")
        self.assertLessEqual(mpjpe, 25.0)

    def test_s3_distortion(self):
        cams = sb.cameras(k1=-0.05)
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        res, pt = run(cams, obs, intr=None, refine_k1=True)
        Xa, *_ = aligned(pt[0]["Xw"], X)
        mpjpe = 1000 * mg.mpjpe(Xa, X)
        print("\nS3 k1:", {n: round(res["intrinsics"][n]["dist"][0], 4) for n in NAMES}, f"MPJPE {mpjpe:.1f} mm")
        self.assertLessEqual(mpjpe, 20.0)
        for n in NAMES:
            self.assertLessEqual(res["quality"]["reprojection"][n]["rmse_px"], 1.1 * np.sqrt(2) * SIGMA)

    def test_s4_time_offsets(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        true = [0.0, 0.0142, -0.0291]
        obs, _ = sb.observe(cams, t, offsets_s=true, noise_px=SIGMA)
        res, _ = run(cams, obs)
        got = res["sync"]["trials"]["tr"]
        ref = got["cam1"]["offset_s"]
        for j, n in enumerate(NAMES):
            err = 1000 * abs((got[n]["offset_s"] - ref) - (true[j] - true[0]))
            print(f"\nS4 {n}: found {1000 * (got[n]['offset_s'] - ref):.2f} ms, true {1000 * true[j]:.1f} ms, error {err:.2f} ms")
            self.assertLessEqual(err, 2.0)

    def test_s5_angles_and_regularisation(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        res, pt = run(cams, obs)
        Xa, *_ = aligned(pt[0]["Xw"], X)
        Xf = np.stack([np.stack([pw.fill_and_filter(Xa[:, i, d], sb.FPS) for d in range(3)], axis=1)
                       for i in range(Xa.shape[1])], axis=1)
        a_est, a_true = pw.angles(Xf, sb.FPS), pw.angles(X, sb.FPS)
        for k in a_true:
            r = mg.angle_rmse(a_est[k], a_true[k])
            print(f"\nS5 {k}: RMSE {r:.2f} deg")
            self.assertLessEqual(r, 1.5, k)
        res2, pt2 = run(cams, obs, cfg_kw={"bone_rel": 1e6, "sym_rel": 0})
        Xb, *_ = aligned(pt2[0]["Xw"], X)
        Xbf = np.stack([np.stack([pw.fill_and_filter(Xb[:, i, d], sb.FPS) for d in range(3)], axis=1)
                        for i in range(Xb.shape[1])], axis=1)
        # peak forward flexion (negative in pose3d_worker's sign: the largest magnitude is taken)
        pk1 = np.nanmax(np.abs(pw.angles(Xf, sb.FPS)["thorax_flex_deg"]))
        pk2 = np.nanmax(np.abs(pw.angles(Xbf, sb.FPS)["thorax_flex_deg"]))
        print(f"S5 peak flexion with terms {pk1:.2f}, without {pk2:.2f}, "
              f"true {np.nanmax(np.abs(a_true['thorax_flex_deg'])):.2f}")
        self.assertLessEqual(abs(pk1 - pk2), 1.0)

    def test_s6_missing_and_outliers(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        obs, out = sb.observe(cams, t, noise_px=SIGMA, missing=0.2, outliers=0.05)
        res, pt = run(cams, obs)
        Xe, used = pt[0]["Xw"], pt[0]["used"]
        Xa, *_ = aligned(Xe, X)
        raw = np.mean(np.all(np.isfinite(Xa[:, mg.TRUNK, 0]), axis=1)) * 100
        Xf = np.stack([np.stack([pw.fill_and_filter(Xa[:, i, d], sb.FPS) for d in range(3)], axis=1)
                       for i in mg.TRUNK], axis=1)
        trunk = np.mean(np.all(np.isfinite(Xf[..., 0]), axis=1)) * 100
        mpjpe = 1000 * mg.mpjpe(Xa, X)
        seen = np.isfinite(obs[..., 0])
        o = out & seen
        o3 = o & (seen.sum(axis=2) == 3)[..., None]
        rej_all, rejected = 100 * np.mean(~used[o]), 100 * np.mean(~used[o3])
        print(f"\nS6 trunk in 3D {raw:.1f} % before, {trunk:.1f} % after gap filling; MPJPE {mpjpe:.1f} mm; "
              f"outliers left out {rejected:.1f} % (3 cameras), {rej_all:.1f} % (all)")
        self.assertGreaterEqual(trunk, 95.0)
        self.assertLessEqual(mpjpe, 20.0)
        self.assertGreaterEqual(rejected, 90.0)

    def test_s7_two_cameras(self):
        cams = sb.cameras(n=2)
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        res, pt = run(cams, obs, names=NAMES[:2])
        Xa, *_ = aligned(pt[0]["Xw"], X)
        mpjpe = 1000 * mg.mpjpe(Xa, X)
        print(f"\nS7 two cameras: MPJPE {mpjpe:.1f} mm, checks ok {res['ok']}")
        self.assertLessEqual(mpjpe, 30.0)

    def test_s8_degenerate(self):
        cams = sb.cameras()
        t = np.arange(int(4 * sb.FPS)) / sb.FPS
        obs, _ = sb.observe(cams, t, motion="static", noise_px=SIGMA)
        with self.assertRaisesRegex(ValueError, "insufficient observations"):
            run(cams, obs)
        line = sb.cameras(layout="line")
        tt, X, _, _ = seq()
        obs, _ = sb.observe(line, tt, noise_px=SIGMA)
        try:
            res, _ = run(line, obs)
            print("\nS8 cameras on a line: checks", {k: v["ok"] for k, v in res["checks"].items()})
            self.assertFalse(res["ok"])
        except ValueError as e:
            print("\nS8 cameras on a line: refused:", e)
        # no measured length -> no TRC
        obs, _ = sb.observe(cams, tt, noise_px=SIGMA)
        res, _ = run(cams, obs)
        self.assertFalse(res["scale"]["metric"])
        d = tempfile.mkdtemp()
        try:
            cal = os.path.join(d, "cal.json")
            with open(cal, "w") as f:
                json.dump(sw.py(res), f)
            kp = []
            for j, n in enumerate(NAMES):
                p = os.path.join(d, f"{n}.csv")
                write_kp(p, tt[:400], obs[:400, :, j])
                kp.append([n, p])
            pw.main(["--cal", cal, "--kp", json.dumps(kp), "--out-points", os.path.join(d, "p.csv"),
                     "--out-angles", os.path.join(d, "a.csv"), "--trc", os.path.join(d, "p.trc")])
            self.assertFalse(os.path.exists(os.path.join(d, "p.trc")))
            with open(os.path.join(d, "p.json")) as f:
                meta = json.load(f)
            self.assertFalse(meta["metric"])
            self.assertIn("not written", meta["trc"])
        finally:
            shutil.rmtree(d)

    def test_s9_metric_scale(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        d01 = float(np.linalg.norm(mg.center(cams[0]) - mg.center(cams[1])))
        h = float(X[0, mg.HEAD, 2] - X[0, mg.L_HE, 2])            # heel-to-head keypoint height, standing
        for scale in ({"kind": "camera_distance", "cams": ["cam1", "cam2"], "m": d01}, {"kind": "height", "m": h}):
            res, pt = run(cams, obs, scale=scale)
            Xe = pt[0]["Xw"]
            self.assertTrue(res["scale"]["metric"])
            for a, b in ((mg.L_HIP, mg.L_KN), (mg.L_KN, mg.L_AN), (mg.L_SH, mg.R_SH), (mg.L_SH, mg.L_EL)):
                Le = np.nanmedian(np.linalg.norm(Xe[:, a] - Xe[:, b], axis=1))
                Lt = np.linalg.norm(X[0, a] - X[0, b])
                err = 100 * abs(Le - Lt) / Lt
                print(f"\nS9 {scale['kind']} segment {a}-{b}: {1000 * Le:.1f} mm vs {1000 * Lt:.1f} mm ({err:.2f} %)")
                self.assertLessEqual(err, 1.0)

    def test_s10_vertical(self):
        cams = sb.cameras()
        t, X, _, _ = seq()
        obs, _ = sb.observe(cams, t, noise_px=SIGMA)
        res, pt = run(cams, obs, scale={"kind": "camera_distance", "cams": ["cam1", "cam2"],
                                        "m": float(np.linalg.norm(mg.center(cams[0]) - mg.center(cams[1])))})
        # rotation only (metric): true = R @ est + t
        s, R, _ = mg.umeyama(pt[0]["Xw"].reshape(-1, 3), X.reshape(-1, 3))
        ang = np.degrees(np.arccos(np.clip(R[:, 2] @ np.array([0, 0, 1.0]), -1, 1)))
        print(f"\nS10 vertical error {ang:.2f} deg ({res['world']['source']})")
        self.assertLessEqual(ang, 1.0)
        self.assertNotIn("ASSUMED", res["world"]["source"])


def write_kp(path, t, o):
    import csv
    import pose_worker
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(pose_worker.header())
        for i in range(len(t)):
            row = [i, f"{t[i]:.6f}", 1]
            for k in range(o.shape[1]):
                row += ["" if not np.isfinite(v) else f"{v:.3f}" for v in o[i, k]]
            w.writerow(row)


if __name__ == "__main__":
    unittest.main()
