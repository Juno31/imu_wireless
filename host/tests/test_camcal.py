"""Camera calibration from a ChArUco board (camcal_worker.py, markerless pose phase 2, 2026-12-11).

Pass criteria, set before the code (plan validation V5-V7, here on synthetic images with a known answer):
  C1  three synthetic cameras (pinhole, no lens distortion) see a rendered A1 board (7 x 5 squares of 115 mm) in 20
      tilted poses 1.0 to 1.8 m away (it must fill a good part of the picture: at 1.8 to 2.8 m one camera's fx came back 1.7 % off): the intrinsics
      come back with fx, fy, cx, cy within 1 % and an RMS reprojection error below 1 px (V6)
  C2  the board then lies still in view of all cameras for 2 s: still_stretch finds that stretch and not the moving
      part; each camera's position in the world (board) frame comes back within 1 % of its distance to the board,
      world Z points up. (First set at 5 mm; the first run gave 17 mm at 2.4 m for cam3. A focal length known to
      within 1 % (C1) moves a single-plane pose by up to that fraction along the viewing ray, so the 5 mm bound
      could not hold; revised 2026-12-11 after that run.)
  C3  the scale check (corners triangulated from the three cameras) is within 1 % of the square size (V7)
  C4  triangulate() returns a known 3D point from its exact projections to 1e-6 m (V5)
  C5  two steps (2026-12-13, user: "divide each camera board recording and all camera board recording step"):
      main() --lens-only on one camera's video gives that camera's K within 1 % and RMS < 1 px, and no placement;
      main() on a placement-only video set (board still on the floor, no hand-held views) with --intrinsics from
      the lens step places every camera within 1 % of its distance, the scale check within 1 %, and each camera's
      lens is marked as coming from the given file; a lens value at another image size is not used (noted); a board
      that never moved gives no lens (added after the first run: 15 copies of one view gave RMS 0.11 px).
Skipped without OpenCV (it lives in the pose environment, not in the GUI's Python).
"""
import os
import sys
import unittest

import numpy as np

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

try:
    import cv2
    cv2.aruco.CharucoBoard  # noqa: B018
except Exception:  # noqa: BLE001
    cv2 = None

import camcal_worker as cw  # noqa: E402

W, H = 1920, 1080
SQ, MK = 0.115, 0.086        # A1 board (841 x 594 mm): an A3 board (50 mm squares) on the floor was not detected at 2.5 m
K_TRUE = np.array([[1100.0, 0, 955.0], [0, 1100.0, 545.0], [0, 0, 1]])


def rot(ax, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    if ax == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if ax == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def look_at(C, target):
    """World -> camera rotation for a camera at C looking at target, image y roughly down (world -Z)."""
    z = target - C
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1.0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.vstack([x, y, z])


@unittest.skipIf(cv2 is None, "OpenCV with aruco not installed")
class Camcal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = cw.board_of(cv2, (7, 5), SQ, MK, "DICT_5X5_100")
        bw, bh = 7 * 200, 5 * 200
        cls.bimg = cls.board.generateImage((bw, bh), marginSize=0)
        cls.s = 7 * SQ / bw                                   # metres per board-image pixel
        # world = FLIP @ board; board centre on the floor near (0.15, 0.1, 0)
        centre = np.array([3.5 * SQ, -2.5 * SQ, 0.0])         # board centre, Y flipped
        cls.cams = {}
        for name, C in (("cam1", [2.2, -1.0, 1.2]), ("cam2", [0.0, -2.4, 1.3]), ("cam3", [-2.0, -0.9, 1.1])):
            C = np.array(C)
            R = look_at(C, centre)
            cls.cams[name] = (R, -R @ C, C)

    def render(self, R_cb, t_cb):
        """Image of the board with board->camera pose (R_cb, t_cb)."""
        Hm = K_TRUE @ np.column_stack([R_cb[:, 0], R_cb[:, 1], t_cb]) @ np.diag([self.s, self.s, 1.0])
        img = cv2.warpPerspective(self.bimg, Hm, (W, H), borderValue=128)
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

    def views(self, stride=6):
        """Per camera: 20 moving hand-held views (each camera alone), then 15 samples of the board still on the floor."""
        per = {c: {} for c in self.cams}
        f = 0
        rng = np.random.default_rng(3)
        for c in self.cams:
            for i in range(20):
                R_cb = rot("x", rng.uniform(-35, 35)) @ rot("y", rng.uniform(-35, 35)) @ rot("z", rng.uniform(-20, 20))
                ctr = np.array([3.5 * SQ, 2.5 * SQ, 0])
                t_cb = np.array([rng.uniform(-0.6, 0.6), rng.uniform(-0.35, 0.35), rng.uniform(1.0, 1.8)]) - R_cb @ ctr
                ids, pts = cw.detect(cv2, self.board, self.render(R_cb, t_cb))
                if ids is not None:
                    per[c][f] = (ids, pts)
                f += stride
        self.still0 = f
        for i in range(15):
            for c, (R, t, _) in self.cams.items():
                R_cb, t_cb = R @ cw.FLIP, t                    # board -> camera = world->camera after board->world
                ids, pts = cw.detect(cv2, self.board, self.render(R_cb, t_cb))
                self.assertIsNotNone(ids, f"{c} does not see the board on the floor")
                per[c][f] = (ids, pts)
            f += stride
        return per

    def test_c1_to_c3(self):
        per = self.views()
        intr = {c: cw.intrinsics(cv2, self.board, per[c], (W, H)) for c in per}
        for c, v in intr.items():
            K = np.array(v["K"])
            for (i, j) in ((0, 0), (1, 1), (0, 2), (1, 2)):
                self.assertLess(abs(K[i, j] - K_TRUE[i, j]) / K_TRUE[i, j], 0.01, f"{c} K[{i},{j}] = {K[i, j]:.1f}")
            self.assertLess(v["rms_px"], 1.0)
        frames = cw.still_stretch(per, 6, 30.0)            # 30 fps here: 15 samples x 6 = 2.8 s
        self.assertEqual(frames[0], self.still0)
        self.assertEqual(len(frames), 15)
        extr = cw.extrinsics(cv2, self.board, per, intr, frames)
        for c, (R, t, C) in self.cams.items():
            Re, te = np.array(extr[c]["R"]), np.array(extr[c]["t"])
            Ce = -Re.T @ te
            dist = np.linalg.norm(C - np.array([3.5 * SQ, -2.5 * SQ, 0.0]))
            self.assertLess(np.linalg.norm(Ce - C) / dist, 0.01, f"{c} centre {Ce} vs {C}")
            self.assertGreater((Re.T @ [0, 0, -1.0])[2], 0)          # camera's up (-y) has +Z: world Z up
        sc = cw.scale_check(self.board, per, intr, extr, frames, SQ)
        self.assertLess(sc["max_abs_err_pct"], 1.0)

    def write(self, path, frames):
        vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (W, H))
        for img in frames:
            vw.write(img)
        vw.release()

    def test_c5_two_steps(self):
        import json
        import tempfile
        rng = np.random.default_rng(5)
        with tempfile.TemporaryDirectory() as d:
            lens = {}
            for c in self.cams:                              # A: each camera alone, board moved in front of it
                imgs = []
                for i in range(20):
                    R_cb = rot("x", rng.uniform(-35, 35)) @ rot("y", rng.uniform(-35, 35)) @ rot("z", rng.uniform(-20, 20))
                    ctr = np.array([3.5 * SQ, 2.5 * SQ, 0])
                    t_cb = np.array([rng.uniform(-0.6, 0.6), rng.uniform(-0.35, 0.35), rng.uniform(1.0, 1.8)]) - R_cb @ ctr
                    imgs.append(self.render(R_cb, t_cb))
                v = os.path.join(d, f"{c}_lens.avi")
                self.write(v, imgs)
                out = os.path.join(d, f"{c}_lens.json")
                cw.main(["--videos", json.dumps([[c, v]]), "--fps", "30", "--out", out, "--stride", "1", "--lens-only"])
                with open(out) as f:
                    r = json.load(f)
                self.assertEqual(r["kind"], "lens")
                self.assertNotIn("extrinsics", r)
                K = np.array(r["intrinsics"][c]["K"])
                for (i, j) in ((0, 0), (1, 1), (0, 2), (1, 2)):
                    self.assertLess(abs(K[i, j] - K_TRUE[i, j]) / K_TRUE[i, j], 0.01, f"{c} K[{i},{j}] = {K[i, j]:.1f}")
                self.assertLess(r["intrinsics"][c]["rms_px"], 1.0)
                lens[c] = dict(r["intrinsics"][c], source=f"lens recording of {c}")
            vids = []
            for c, (R, t, _) in self.cams.items():           # B: board still on the floor, 3 s, all cameras
                v = os.path.join(d, f"{c}_place.avi")
                self.write(v, [self.render(R @ cw.FLIP, t)] * 90)
                vids.append([c, v])
            ip = os.path.join(d, "lens.json")
            with open(ip, "w") as f:
                json.dump(lens, f)
            out = os.path.join(d, "place.json")
            cw.main(["--videos", json.dumps(vids), "--fps", "30", "--out", out, "--intrinsics", ip])
            with open(out) as f:
                r = json.load(f)
            for c, (R, t, C) in self.cams.items():
                self.assertEqual(r["intrinsics"][c]["source"], f"lens recording of {c}")
                Re, te = np.array(r["extrinsics"][c]["R"]), np.array(r["extrinsics"][c]["t"])
                dist = np.linalg.norm(C - np.array([3.5 * SQ, -2.5 * SQ, 0.0]))
                self.assertLess(np.linalg.norm(-Re.T @ te - C) / dist, 0.01, f"{c}")
            self.assertLess(r["scale_check"]["max_abs_err_pct"], 1.0)
            # a lens value at another image size is not used (computed from the video instead, with a note)
            lens["cam1"]["size"] = [1280, 720]
            with open(ip, "w") as f:
                json.dump(lens, f)
            lv = [["cam1", os.path.join(d, "cam1_lens.avi")]]
            cw.main(["--videos", json.dumps(lv), "--fps", "30", "--out", out, "--intrinsics", ip, "--lens-only", "--stride", "1"])
            with open(out) as f:
                r = json.load(f)
            self.assertEqual(r["intrinsics"]["cam1"]["source"], "this recording")
            self.assertIn("not used", r["intrinsics"]["cam1"]["note"])
            # a board that never moved gives no lens (one position repeated is not 5 views)
            with self.assertRaises(RuntimeError):
                cw.main(["--videos", json.dumps(vids[:1]), "--fps", "30", "--out", out, "--lens-only"])

    def test_c4_triangulate(self):
        X = np.array([0.3, -0.2, 0.9])
        cams, pts = [], []
        for R, t, _ in self.cams.values():
            x = K_TRUE @ (R @ X + t)
            cams.append((K_TRUE, [0, 0, 0, 0, 0], R, t))
            pts.append(x[:2] / x[2])
        self.assertLess(np.linalg.norm(cw.triangulate(cams, pts) - X), 1e-6)


if __name__ == "__main__":
    unittest.main()
