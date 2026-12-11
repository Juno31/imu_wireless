"""Pose all: Video pose for every trial of a session (pose_batch.py, 2026-12-12).

Pass criteria, set before the code:
  B1  todo per trial: no pose.json -> pose; pose.json older than aligned.json -> pose; up to date -> done; a camera
      video missing / aligned videos stale / a camera calibration recording -> skip with the reason; with a camera
      calibration that applies and no 3D made with it -> pose3d; after that -> done
  B2  a run processes the pose / pose3d trials one after the other (each through Poser, as the Review button),
      writes pose_report.json, and a second press runs nothing
  B3  a trial whose worker fails is noted with the worker's error and the next trial still runs
  B4  Cancel kills the running worker: that trial is left as before (no pose.json, state "none", no .part file),
      later trials are not started, the report says cancelled
  B5  refused while recording or while the session sync runs; snapshot gives the running trial's index and percentage
Workers are stand-ins (the model is not run here); review_data's video status / load are replaced by what each test
trial declares (they are tested in test_review_data / test_session_sync).
"""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import threading
import time
import types
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import pose_batch  # noqa: E402
import video_aligned  # noqa: E402
import video_pose  # noqa: E402

FPS = 120000 / 1001
FRAMES = 40

WORKER = textwrap.dedent("""
    import json, os, sys, time
    sys.path.insert(0, {host!r})
    import pose_worker
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    if "FAIL" in a["--video"]:
        sys.stderr.write("RuntimeError: model exploded\\n"); sys.exit(3)
    slow = float(os.environ.get("POSE_STANDIN_SLOW", "0"))
    n = {frames}
    def frames():
        for k in range(n):
            if slow:
                time.sleep(slow)
            yield k
    def est(k):
        return ([[[300.0 + j, 200.0 + 20 * j] for j in range(26)]], [[0.8] * 26])
    def rep(i, t): print(json.dumps({{"progress": i, "frames": t}}), flush=True)
    r = pose_worker.process(frames(), est, a["--out"], float(a["--t0"]), float(a["--fps"]), n, rep)
    r.update(device="CPU", width=1920, height=1080, seconds=0.1, frames_per_s=n / 0.1)
    print(json.dumps({{"done": r}}), flush=True)
""")

P3 = textwrap.dedent("""
    import json, sys
    a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    kp = json.loads(a["--kp"])
    open(a["--out-points"], "w").write("frame,t_imu_s\\n0,0.0\\n")
    open(a["--out-angles"], "w").write("frame,t_imu_s,thorax_flex_deg\\n0,0.0,1.5\\n")
    print(json.dumps({"done": {"frames": 1, "cameras": [c for c, _ in kp], "trunk_frames_3d_pct": 100.0}}), flush=True)
""")


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class FakeApp:
    def __init__(self, root, poser):
        self.data_dir = root
        self.state = "idle"
        self.rec = None
        self.mvc = types.SimpleNamespace(active=False)
        self.sync = types.SimpleNamespace(running=False)
        self.poser = poser
        self.logs = []

    def _folder(self, rel):
        return os.path.join(self.data_dir, *rel.split("/"))

    def log(self, level, text, src="host"):
        self.logs.append((level, text))


class PoseAll(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.base = os.path.join(self.d, "2026-12-12", "S900")
        self.status = {}                     # folder -> video_status stand-in
        self.saved = (pose_batch.review_data.video_status, pose_batch.review_data.load)
        pose_batch.review_data.video_status = lambda f: self.status.get(os.path.normpath(f))
        pose_batch.review_data.load = lambda f, root: {"video": {"cams": [{"name": "cam1"}, {"name": "cam2"}]},
                                                       "imu": {"t": [FRAMES / FPS]}}
        w = os.path.join(self.d, "w.py")
        with open(w, "w") as f:
            f.write(WORKER.format(host=HOST, frames=FRAMES))
        p3 = os.path.join(self.d, "p3.py")
        with open(p3, "w") as f:
            f.write(P3)
        os.environ["IMU_POSE_PYTHON"] = sys.executable
        poser = video_pose.Poser(video_aligned.Aligner())
        poser.worker, poser.pose3d_worker, poser.ready = w, p3, (lambda exe: True)
        self.app = FakeApp(self.d, poser)
        self.pb = pose_batch.PoseBatch(self.app)

    def tearDown(self):
        os.environ.pop("IMU_POSE_PYTHON", None)
        os.environ.pop("POSE_STANDIN_SLOW", None)
        pose_batch.review_data.video_status, pose_batch.review_data.load = self.saved
        self.app.poser.shutdown()
        shutil.rmtree(self.d, ignore_errors=True)

    def trial(self, name, aligned="done", missing=(), fail=False):
        t = os.path.join(self.base, name)
        a = os.path.join(t, "video", "aligned")
        os.makedirs(a)
        cams = {}
        for c in ("cam1", "cam2"):
            fn = f"{name}_{c}{'_FAIL' if fail else ''}_aligned.mp4"
            open(os.path.join(a, fn), "wb").close()
            cams[c] = {"first_frame": 0, "offset_s": -0.5, "offset_src": "camera timecode + camera clock, ±30 ms",
                       "residual_ms": 0.0, "file": fn}
        with open(os.path.join(a, "aligned.json"), "w") as f:
            json.dump({"t0_imu_s": 0.0, "t1_imu_s": (FRAMES - 1) / FPS, "fps": FPS, "frames": FRAMES, "cams": cams}, f)
        self.status[os.path.normpath(t)] = {"cams": ["cam1", "cam2"], "have": [c for c in ("cam1", "cam2") if c not in missing],
                                            "missing": list(missing), "aligned": aligned}
        return t

    def calibration(self):
        c = os.path.join(self.base, "S900_camcal_trial01", "video", "camcal")
        os.makedirs(c)
        eye = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        with open(os.path.join(c, "camera_calibration.json"), "w") as f:
            json.dump({"created": "2026-12-12 09:00:00", "recorded_unix": 1.0, "checks": {"ok": True},
                       "intrinsics": {k: {"K": [[1000, 0, 960], [0, 1000, 540], [0, 0, 1]], "dist": [0] * 5, "rms_px": 0.3}
                                      for k in ("cam1", "cam2")},
                       "extrinsics": {"cam1": {"R": eye, "t": [0, 0, 3]}, "cam2": {"R": eye, "t": [1, 0, 3]}}}, f)
        self.status[os.path.normpath(os.path.dirname(os.path.dirname(c)))] = {"cams": ["cam1", "cam2"], "have": ["cam1", "cam2"],
                                                                              "missing": [], "aligned": "done"}

    def wait(self, timeout=60):
        t0 = time.time()
        while self.pb.running and time.time() - t0 < timeout:
            time.sleep(0.1)
        self.assertFalse(self.pb.running)

    def todos(self):
        return {t["name"]: (t["todo"], t["reason"]) for t in self.pb.trials("2026-12-12", "S900")}

    def test_b1_b2_todo_and_run(self):
        a = self.trial("S900_flexion_trial01")
        b = self.trial("S900_flexion_trial02")
        self.trial("S900_flexion_trial03", missing=("cam2",))
        self.trial("S900_flexion_trial04", aligned="stale")
        td = self.todos()
        self.assertEqual(td["S900_flexion_trial01"][0], "pose")
        self.assertEqual(td["S900_flexion_trial03"][0], "skip")
        self.assertIn("cam2", td["S900_flexion_trial03"][1])
        self.assertEqual(td["S900_flexion_trial04"][0], "skip")
        self.assertIn("out of date", td["S900_flexion_trial04"][1])
        r = self.pb.start("2026-12-12", "S900")
        self.assertEqual(r["todo"], 2)
        self.wait()
        for t in (a, b):
            self.assertTrue(os.path.isfile(os.path.join(t, "video", "pose", "pose.json")))
        rep = rj(os.path.join(self.base, "pose_report.json"))
        res = {t["name"]: t["result"] for t in rep["trials"]}
        self.assertEqual(res["S900_flexion_trial01"], "done")
        self.assertEqual(res["S900_flexion_trial02"], "done")
        self.assertIsNone(res["S900_flexion_trial03"])
        self.assertEqual(self.todos()["S900_flexion_trial01"][0], "done")
        # pose.json older than the aligned videos -> pose again
        os.utime(os.path.join(a, "video", "aligned", "aligned.json"), (time.time() + 5, time.time() + 5))
        self.assertEqual(self.todos()["S900_flexion_trial01"][0], "pose")
        os.utime(os.path.join(a, "video", "aligned", "aligned.json"), (time.time() - 50, time.time() - 50))
        # a calibration recorded: 3D only; the calibration recording itself is skipped
        self.calibration()
        td = self.todos()
        self.assertEqual(td["S900_flexion_trial01"][0], "pose3d")
        self.assertEqual(td["S900_camcal_trial01"][0], "skip")
        self.pb.start("2026-12-12", "S900")
        self.wait()
        pj = rj(os.path.join(a, "video", "pose", "pose.json"))
        self.assertEqual(pj["pose3d"]["cams"], ["cam1", "cam2"])
        self.assertEqual(self.todos()["S900_flexion_trial01"][0], "done")
        r = self.pb.start("2026-12-12", "S900")          # nothing left
        self.assertEqual(r["todo"], 0)
        self.wait()

    def test_b3_failure_does_not_stop(self):
        self.trial("S900_flexion_trial01", fail=True)
        b = self.trial("S900_flexion_trial02")
        self.pb.start("2026-12-12", "S900")
        self.wait()
        tr = {t["name"]: t for t in self.pb.snapshot()["trials"]}
        self.assertEqual(tr["S900_flexion_trial01"]["result"], "failed")
        self.assertIn("model exploded", tr["S900_flexion_trial01"]["error"])
        self.assertEqual(tr["S900_flexion_trial02"]["result"], "done")
        self.assertTrue(os.path.isfile(os.path.join(b, "video", "pose", "pose.json")))

    def test_b4_cancel(self):
        os.environ["POSE_STANDIN_SLOW"] = "0.05"          # 40 frames x 2 cameras = 4 s per trial
        a = self.trial("S900_flexion_trial01")
        b = self.trial("S900_flexion_trial02")
        self.pb.start("2026-12-12", "S900")
        t0 = time.time()
        while time.time() - t0 < 20:
            s = self.pb.snapshot()
            if s["index"] == 1 and (s["pct"] or 0) > 5:
                break
            time.sleep(0.1)
        s = self.pb.snapshot()
        self.assertEqual(s["index"], 1)                    # B5: the running trial and its percentage
        self.assertGreater(s["pct"], 5)
        self.pb.cancel()
        self.wait(20)
        tr = {t["name"]: t for t in self.pb.snapshot()["trials"]}
        self.assertEqual(tr["S900_flexion_trial01"]["result"], "cancelled")
        self.assertIsNone(tr["S900_flexion_trial02"]["result"])
        for t in (a, b):
            self.assertFalse(os.path.isfile(os.path.join(t, "video", "pose", "pose.json")))
        self.assertEqual(self.app.poser.state(a)["state"], "none")
        left = [f for f in os.listdir(os.path.join(a, "video", "pose")) if ".part" in f]
        self.assertEqual(left, [])
        self.assertTrue(rj(os.path.join(self.base, "pose_report.json"))["cancelled"])

    def test_b5_refused(self):
        self.trial("S900_flexion_trial01")
        self.app.state = "recording"
        with self.assertRaises(RuntimeError):
            self.pb.start("2026-12-12", "S900")
        self.app.state = "idle"
        self.app.sync.running = True
        with self.assertRaises(RuntimeError):
            self.pb.start("2026-12-12", "S900")
        self.app.sync.running = False
        with self.assertRaises(FileNotFoundError):
            self.pb.start("2026-12-12", "../x")


if __name__ == "__main__":
    unittest.main()
