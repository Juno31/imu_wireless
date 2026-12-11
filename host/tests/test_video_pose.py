"""Markerless pose, phase 1: 2D keypoints of the aligned videos (pose_worker.py, video_pose.py, 2026-12-11).

Pass criteria, set before the code (plan doc "Markerless pose estimation from the GoPro videos", validation table):
  P1 (V2)  pose_worker.process writes one row per frame; row k has t_imu_s = t0 + k / fps (6 decimals) and frame = k;
           empty keypoint cells when nobody is detected; of several people the one with the highest mean confidence
           is written; frames_trunk_ok counts frames whose shoulders and hips all reach TRUNK_MIN_SCORE
  P2 (V1)  Poser.run on a trial with aligned videos (pose worker replaced by a stand-in that uses pose_worker.process):
           one CSV per camera with as many rows as the aligned videos have frames, pose.json with the aligned time
           base and per-camera counts; imu.csv, the camera files and the aligned files keep their SHA-256
  P3       read_keypoints gives the overlay what the CSV holds (None for empty rows, 26 x 3 values otherwise)
  P4       a failing worker leaves no CSV / pose.json behind and reports its last stderr line
Phase 2 (2026-12-12, set before the code):
  P5       Camera calibration on a board trial (calibration worker replaced by a stand-in): the trial's
           video/camcal/camera_calibration.json holds the checks (V6 lens RMS <= 1 px, V7 scale error <= 1 %, a
           placement for every camera) and the cameras' serials; when every check passes it is copied to
           data/<date>/camera_calibration.json; a second calibration keeps the first under its creation time in both
           places (README rule 4); a calibration that fails a check is saved for the trial but does not replace the day's
  P6       Video pose with a day calibration: 3D runs on the cameras that qualify and pose.json "pose3d" names them;
           a camera on timestamp-only sync (V8) or with another serial than the calibrated one is left out with the
           reason; with fewer than 2 qualifying cameras 3D is skipped with the reason and 2D is still saved;
           "3D only" (rerun_3d) uses the saved 2D keypoints and the calibration recorded later; read_angles gives
           the angle columns
The model itself (RTMPose via rtmlib + OpenVINO) is not run here: it needs its weights from the internet; it was run
on juno (see docs/gui.md, Video pose).
"""
import csv
import hashlib
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import pose_worker  # noqa: E402
import video_pose  # noqa: E402

FPS = 120000 / 1001


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def person(score, x0=100.0):
    return [[x0 + j, 200.0 + j] for j in range(26)], [score] * 26


def fake_estimate(k):
    """frame k: nobody every 5th frame, else one or two people (the second one less sure)."""
    if k % 5 == 0:
        return [], []
    a, sa = person(0.9 if k % 2 else 0.4)
    if k % 3 == 0:
        b, sb = person(0.2, 900.0)
        return [b, a], [sb, sa]
    return [a], [sa]


class Worker(unittest.TestCase):
    def test_p1_rows_times_choice(self):
        d = tempfile.mkdtemp()
        try:
            out = os.path.join(d, "k.csv")
            n, t0 = 47, -0.8711
            it = iter(range(n))
            res = pose_worker.process(iter(range(n)), lambda k: fake_estimate(k), out, t0, FPS)
            self.assertEqual(res["frames"], n)
            with open(out, newline="", encoding="utf-8") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0], pose_worker.header())
            self.assertEqual(len(rows) - 1, n)
            trunk = 0
            for k, r in enumerate(rows[1:]):
                self.assertEqual(int(r[0]), k)
                self.assertEqual(r[1], f"{t0 + k / FPS:.6f}")
                if k % 5 == 0:
                    self.assertEqual(r[2], "0")
                    self.assertTrue(all(c == "" for c in r[3:]))
                    continue
                self.assertEqual(float(r[3]), 100.0)            # the surer person (x0 = 100), not the one at 900
                s = 0.9 if k % 2 else 0.4
                self.assertAlmostEqual(float(r[5]), s)
                trunk += s >= pose_worker.TRUNK_MIN_SCORE
            self.assertEqual(res["frames_trunk_ok"], trunk)
            self.assertEqual(res["frames_with_person"], n - len(range(0, n, 5)))
            del it
        finally:
            shutil.rmtree(d)


STANDIN = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, {host!r})
    import pose_worker
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    if "FAIL" in a["--video"]:
        sys.stderr.write("RuntimeError: model exploded\\n"); sys.exit(3)
    n = {frames}
    def est(k):
        return ([[[10.0 + k, 20.0]] * 26], [[0.8] * 26]) if k % 4 else ([], [])
    def rep(i, t): print(json.dumps({{"progress": i, "frames": t}}), flush=True)
    r = pose_worker.process(iter(range(n)), est, a["--out"], float(a["--t0"]), float(a["--fps"]), n, rep)
    r.update(device="CPU", width=1920, height=1080, seconds=0.1, frames_per_s=n / 0.1)
    print(json.dumps({{"done": r}}), flush=True)
""")

# writes a calibration; scale error / created time come from the environment so one test can vary them
STANDIN_CAL = textwrap.dedent("""
    import json, os, sys
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    cams = [c for c, _ in json.loads(a["--videos"])]
    eye = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    print(json.dumps({"progress": "cam1: frame 6 of 95", "pct": 10}), flush=True)
    res = {"created": os.environ.get("CAL_CREATED", "2026-12-11 10:00:00"),
           "intrinsics": {c: {"K": eye, "dist": [0] * 5, "rms_px": 0.4} for c in cams},
           "extrinsics": {c: {"R": eye, "t": [0, 0, 3]} for c in cams},
           "scale_check": {"max_abs_err_pct": float(os.environ.get("CAL_SCALE", "0.3"))}}
    json.dump(res, open(a["--out"], "w"))
    print(json.dumps({"done": {}}), flush=True)
""")

STANDIN_P3 = textwrap.dedent("""
    import json, sys
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    kp = json.loads(a["--kp"])
    open(a["--out-points"], "w").write("frame,t_imu_s\\n0,0.0\\n")
    open(a["--out-angles"], "w").write("frame,t_imu_s,thorax_flex_deg\\n0,0.012300,1.5\\n1,0.020642,\\n")
    print(json.dumps({"done": {"frames": 2, "cameras": [c for c, _ in kp], "trunk_frames_3d_pct": 50.0}}), flush=True)
""")


class Poser(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.trial = os.path.join(self.d, "2026-12-11", "S900", "S900_flexion_trial01")
        v = os.path.join(self.trial, "video")
        a = os.path.join(v, "aligned")
        os.makedirs(a)
        self.frames = 95
        with open(os.path.join(self.trial, "imu.csv"), "w") as f:
            f.write("t_us,T1_qw\n0,1\n")
        self.files = [os.path.join(self.trial, "imu.csv")]
        cams = {}
        for c, off in (("cam1", -0.71), ("cam2", -0.87)):
            for p, body in ((os.path.join(v, f"S900_flexion_trial01_{c}.mp4"), b"camera" + c.encode()),
                            (os.path.join(a, f"S900_flexion_trial01_{c}_aligned.mp4"), b"aligned" + c.encode())):
                with open(p, "wb") as f:
                    f.write(body)
                self.files.append(p)
            cams[c] = {"first_frame": 3, "offset_s": off, "offset_src": "camera timecode + camera clock, ±30 ms",
                       "residual_ms": 1.0, "file": f"S900_flexion_trial01_{c}_aligned.mp4"}
        self.al = {"t0_imu_s": 0.0123, "t1_imu_s": 0.0123 + (self.frames - 1) / FPS, "fps": round(FPS, 5),
                   "frames": self.frames, "cams": cams}
        with open(os.path.join(a, "aligned.json"), "w") as f:
            json.dump(self.al, f)
        self.files.append(os.path.join(a, "aligned.json"))
        self.worker = os.path.join(self.d, "standin_worker.py")
        with open(self.worker, "w") as f:
            f.write(STANDIN.format(host=HOST, frames=self.frames))
        self.cal_worker = os.path.join(self.d, "standin_cal.py")
        with open(self.cal_worker, "w") as f:
            f.write(STANDIN_CAL)
        self.p3_worker = os.path.join(self.d, "standin_p3.py")
        with open(self.p3_worker, "w") as f:
            f.write(STANDIN_P3)
        os.environ["IMU_POSE_PYTHON"] = sys.executable

    def tearDown(self):
        os.environ.pop("IMU_POSE_PYTHON", None)
        shutil.rmtree(self.d)

    def poser(self):
        p = video_pose.Poser(aligner=None)
        p.worker = self.worker
        p.cal_worker = self.cal_worker
        p.pose3d_worker = self.p3_worker
        p.ready = lambda exe: True
        return p

    def test_p2_run_writes_csv_and_json_keeps_recordings(self):
        before = {p: sha(p) for p in self.files}
        pj = self.poser().run(self.trial, {"cams": []})
        self.assertEqual({p: sha(p) for p in self.files}, before)
        odir = os.path.join(self.trial, "video", "pose")
        self.assertEqual(pj["aligned"]["t0_imu_s"], self.al["t0_imu_s"])
        self.assertEqual(pj["aligned"]["cams"]["cam2"]["offset_s"], -0.87)
        for c in ("cam1", "cam2"):
            path = os.path.join(odir, video_pose.csv_name("S900_flexion_trial01", c))
            with open(path, newline="", encoding="utf-8") as f:
                rows = list(csv.reader(f))[1:]
            self.assertEqual(len(rows), self.frames)
            self.assertEqual(rows[-1][1], f"{self.al['t0_imu_s'] + (self.frames - 1) / self.al['fps']:.6f}")
            n_ok = sum(1 for k in range(self.frames) if k % 4)
            self.assertEqual(pj["cams"][c]["frames_trunk_ok"], n_ok)
            self.assertEqual(pj["cams"][c]["trunk_ok_pct"], round(100 * n_ok / self.frames, 1))
            self.assertNotIn("warning", pj["cams"][c])
        with open(os.path.join(odir, "pose.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["cams"]["cam1"]["file"], "S900_flexion_trial01_cam1_keypoints.csv")
        st = self.poser().state(self.trial)
        self.assertEqual(st["state"], "done")
        self.assertEqual(set(st["cams"]), {"cam1", "cam2"})

    def test_p3_read_keypoints(self):
        self.poser().run(self.trial, {"cams": []})
        kp = video_pose.read_keypoints(os.path.join(self.trial, "video", "pose",
                                                    video_pose.csv_name("S900_flexion_trial01", "cam1")))
        self.assertEqual(kp["names"], pose_worker.KEYPOINTS)
        self.assertEqual(kp["frames"], self.frames)
        self.assertIsNone(kp["kp"][0])
        self.assertEqual(len(kp["kp"][1]), 78)
        self.assertEqual(kp["kp"][5][:3], [15.0, 20.0, 0.8])

    def test_p4_failure_leaves_nothing(self):
        self.al["cams"]["cam1"]["file"] = "FAIL_cam1_aligned.mp4"
        with open(os.path.join(self.trial, "video", "aligned", "aligned.json"), "w") as f:
            json.dump(self.al, f)
        with self.assertRaises(RuntimeError) as e:
            self.poser().run(self.trial, {"cams": []})
        self.assertIn("model exploded", str(e.exception))
        odir = os.path.join(self.trial, "video", "pose")
        self.assertEqual([f for f in os.listdir(odir)], [])

    VIDEO = {"cams": [{"name": "cam1", "serial": "C3501324499132"}, {"name": "cam2", "serial": "C3501324488587"}]}

    def day_cal(self):
        return os.path.join(self.d, "2026-12-11", "camera_calibration.json")

    def test_p5_calibration_checks_day_copy_keeps_old(self):
        before = {p: sha(p) for p in self.files}
        res = self.poser().run_calibration(self.trial, self.VIDEO)
        self.assertEqual({p: sha(p) for p in self.files}, before)
        self.assertTrue(res["checks"]["ok"])
        own = os.path.join(self.trial, "video", "camcal", "camera_calibration.json")
        with open(own, encoding="utf-8") as f:
            cal = json.load(f)
        self.assertEqual(cal["serials"]["cam2"], "C3501324488587")
        self.assertEqual(cal["trial"], "S900_flexion_trial01")
        self.assertTrue(cal["checks"]["lens_rms_ok"] and cal["checks"]["scale_ok"] and cal["checks"]["placement_ok"])
        self.assertEqual(sha(self.day_cal()), sha(own))
        os.environ["CAL_CREATED"] = "2026-12-11 11:00:00"
        try:
            self.poser().run_calibration(self.trial, self.VIDEO)
        finally:
            os.environ.pop("CAL_CREATED")
        for d in (os.path.dirname(own), os.path.dirname(self.day_cal())):
            self.assertTrue(os.path.isfile(os.path.join(d, "camera_calibration_20261211100000.json")), d)
        with open(self.day_cal(), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["created"], "2026-12-11 11:00:00")
        os.environ["CAL_SCALE"] = "2.0"
        os.environ["CAL_CREATED"] = "2026-12-11 12:00:00"
        try:
            res = self.poser().run_calibration(self.trial, self.VIDEO)
        finally:
            os.environ.pop("CAL_SCALE")
            os.environ.pop("CAL_CREATED")
        self.assertFalse(res["checks"]["ok"])
        self.assertFalse(res["checks"]["scale_ok"])
        with open(self.day_cal(), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["created"], "2026-12-11 11:00:00")     # the day's stays the passing one
        with open(own, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["created"], "2026-12-11 12:00:00")
        self.assertEqual(self.poser().state(self.trial)["calibration"]["created"], "2026-12-11 12:00:00")

    def write_day_cal(self, serials=None):
        eye = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        cal = {"created": "2026-12-11 09:00:00", "intrinsics": {c: {"K": eye, "dist": [0] * 5, "rms_px": 0.4}
                                                                for c in ("cam1", "cam2")},
               "extrinsics": {c: {"R": eye, "t": [0, 0, 3]} for c in ("cam1", "cam2")}, "serials": serials or {}}
        with open(self.day_cal(), "w", encoding="utf-8") as f:
            json.dump(cal, f)

    def test_p6_3d_cameras_and_reasons(self):
        pj = self.poser().run(self.trial, self.VIDEO)                    # no calibration yet
        self.assertIn("no camera calibration", pj["pose3d"]["skipped"])
        self.write_day_cal()
        pj = self.poser().rerun_3d(self.trial, self.VIDEO)               # calibration recorded later: 3D only
        self.assertEqual(pj["pose3d"]["cams"], ["cam1", "cam2"])
        self.assertEqual(pj["pose3d"]["calibration"], "../../camera_calibration.json")
        odir = os.path.join(self.trial, "video", "pose")
        self.assertTrue(os.path.isfile(os.path.join(odir, "S900_flexion_trial01_trunk_angles.csv")))
        a = video_pose.read_angles(os.path.join(odir, "S900_flexion_trial01_trunk_angles.csv"))
        self.assertEqual(a["cols"]["thorax_flex_deg"], [1.5, None])
        self.assertEqual(a["t"], [0.0123, 0.020642])
        self.assertEqual(self.poser().state(self.trial)["pose3d"]["cams"], ["cam1", "cam2"])
        # cam2 on timestamp-only sync (V8): fewer than 2 cameras -> skipped, 2D kept
        self.al["cams"]["cam2"]["offset_src"] = "timestamps: start request .. encoding seen, ±770 ms"
        with open(os.path.join(self.trial, "video", "aligned", "aligned.json"), "w") as f:
            json.dump(self.al, f)
        pj = self.poser().run(self.trial, self.VIDEO)
        self.assertIn("fewer than 2 cameras", pj["pose3d"]["skipped"])
        self.assertIn("timestamps", pj["pose3d"]["excluded"]["cam2"])
        self.assertEqual(set(pj["cams"]), {"cam1", "cam2"})
        # another physical camera under the name cam1
        self.al["cams"]["cam2"]["offset_src"] = "camera timecode + camera clock, ±30 ms"
        with open(os.path.join(self.trial, "video", "aligned", "aligned.json"), "w") as f:
            json.dump(self.al, f)
        self.write_day_cal({"cam1": "C3501324409926", "cam2": "C3501324488587"})
        pj = self.poser().run(self.trial, self.VIDEO)
        self.assertIn("another camera", pj["pose3d"]["excluded"]["cam1"])


if __name__ == "__main__":
    unittest.main()
