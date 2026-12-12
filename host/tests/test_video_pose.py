"""Markerless pose, phase 1: 2D keypoints of the aligned videos (pose_worker.py, video_pose.py, 2026-12-11).

Pass criteria, set before the code (plan doc "Markerless pose estimation from the GoPro videos", validation table):
  P1 (V2)  pose_worker.process writes one row per frame; row k has t_imu_s = t0 + k / fps (6 decimals) and frame = k;
           empty keypoint cells when nobody is detected; of several people the one with the highest mean confidence
           (P1 as first set; since P9 a person below confidence 0.3 everywhere is not a candidate at all)
           is written; frames_trunk_ok counts frames whose shoulders and hips all reach TRUNK_MIN_SCORE
  P2 (V1)  Poser.run on a trial with aligned videos (pose worker replaced by a stand-in that uses pose_worker.process):
           one CSV per camera with as many rows as the aligned videos have frames, pose.json with the aligned time
           base and per-camera counts; imu.csv, the camera files and the aligned files keep their SHA-256
  P3       read_keypoints gives the overlay what the CSV holds (None for empty rows, 26 x 3 values otherwise)
  P4       a failing worker leaves no CSV / pose.json behind and reports its last stderr line
Phase 2 (2026-12-12, set before the code; P5 / P6 revised the same day after the user's rule below):
  P5       Camera calibration on a board trial (calibration worker replaced by a stand-in): the trial's
           video/camcal/camera_calibration.json holds the checks (V6 lens RMS <= 1 px, V7 scale error <= 1 %, a
           placement for every camera), the cameras' serials and the recording's start time (events.csv); a second
           calibration of the same trial keeps the first under its creation time (README rule 4)
  P6       (user, 2026-12-12: "We don't have to do this for each participant. Make 3D reconstruction use the
           calibration result recorded latest before the recording.") A recording uses the last calibration that
           passed its checks and was recorded before it, from any date or participant; a newer one is not used for an
           older recording, a failed one never; with none before it 3D is skipped with the reason and 2D is still
           saved. Cameras on timestamp-only sync (V8) or with another serial than the calibrated one are left out
           with the reason; fewer than 2 cameras -> skipped. "3D only" (rerun_3d) uses the saved 2D keypoints;
           read_angles gives the angle columns
  P7       (user, 2026-12-12: "overlay the points into video and save separately within pose folder") the worker's
           overlay video has one frame per input frame, is H.264, and the skeleton is drawn where the keypoints are
           (pixel at a trunk keypoint is orange, a frame without a person is unchanged apart from the time label);
           Poser saves it as video/pose/<trial>_<cam>_pose.mp4 next to the CSV, and leaves none after a failure
  P9       (2026-12-12, NVIDIA thread: on S016 flexion cam2 the highest-mean-score person switched in up to 23 of
           300 frames) pose_worker.Picker follows one person: with a second person whose score is higher every other
           frame, in shuffled order, every row is the followed person; a person moving 5 px / frame is kept; while
           the followed person is not seen the rows stay empty (not the other person) for up to LOST_FRAMES, then the
           largest person is taken and person_reacquired counts it; at the start the largest person is taken
  P8       (conda thread, 2026-12-12) the workers' Python: IMU_POSE_PYTHON, then the conda env imu_pose (user-folder
           miniconda3 / anaconda3, then `conda run`), then .pose_env; the pip pins are read from
           environment-pose.yml's pip section (PACKAGES when the file is missing)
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
    if a.get("--overlay"):
        open(a["--overlay"], "wb").write(b"overlay")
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

    def started(self, folder, t):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "events.csv"), "w", encoding="utf-8") as f:
            f.write(f"pc_time_s,frame,t_us,kind,text\n{t:.4f},,,start,\n")

    def cal_at(self, date, name, t, ok=True, serials=None):
        """A board recording at unix time t with a calibration (checks ok or not)."""
        folder = os.path.join(self.d, date, "S900", name)
        self.started(folder, t)
        cdir = os.path.join(folder, "video", "camcal")
        os.makedirs(cdir, exist_ok=True)
        eye = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        cal = {"created": f"cal {name}", "trial": name, "checks": {"ok": ok},
               "intrinsics": {c: {"K": eye, "dist": [0] * 5, "rms_px": 0.4} for c in ("cam1", "cam2")},
               "extrinsics": {c: {"R": eye, "t": [0, 0, 3]} for c in ("cam1", "cam2")}, "serials": serials or {}}
        with open(os.path.join(cdir, "camera_calibration.json"), "w", encoding="utf-8") as f:
            json.dump(cal, f)
        return folder

    def test_p5_calibration_checks_keeps_old(self):
        self.started(self.trial, 1765400000.0)
        before = {p: sha(p) for p in self.files}
        res = self.poser().run_calibration(self.trial, self.VIDEO)
        self.assertEqual({p: sha(p) for p in self.files}, before)
        self.assertTrue(res["checks"]["ok"])
        own = os.path.join(self.trial, "video", "camcal", "camera_calibration.json")
        with open(own, encoding="utf-8") as f:
            cal = json.load(f)
        self.assertEqual(cal["serials"]["cam2"], "C3501324488587")
        self.assertEqual(cal["trial"], "S900_flexion_trial01")
        self.assertEqual(cal["recorded_unix"], 1765400000.0)
        self.assertTrue(cal["checks"]["lens_rms_ok"] and cal["checks"]["scale_ok"] and cal["checks"]["placement_ok"])
        os.environ["CAL_CREATED"] = "2026-12-11 11:00:00"
        try:
            self.poser().run_calibration(self.trial, self.VIDEO)
        finally:
            os.environ.pop("CAL_CREATED")
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(own), "camera_calibration_20261211100000.json")))
        os.environ["CAL_SCALE"] = "2.0"
        try:
            res = self.poser().run_calibration(self.trial, self.VIDEO)
        finally:
            os.environ.pop("CAL_SCALE")
        self.assertFalse(res["checks"]["ok"] or res["checks"]["scale_ok"])
        self.assertEqual(video_pose.calibrations(self.d), [])            # a failed one is never used

    def test_p6_latest_before_any_date(self):
        self.started(self.trial, 2000.0)                                  # the participant's trial, 2026-12-11
        pj = self.poser().run(self.trial, self.VIDEO)                    # no calibration yet
        self.assertIn("no camera calibration recorded before", pj["pose3d"]["skipped"])
        self.assertEqual(set(pj["cams"]), {"cam1", "cam2"})
        self.cal_at("2026-12-01", "S900_camcal_trial01", 500.0)            # an older one, another day
        self.cal_at("2026-12-10", "S900_camcal_trial02", 1500.0)           # the last before the trial
        self.cal_at("2026-12-10", "S900_camcal_trial03", 1600.0, ok=False)  # later but failed
        self.cal_at("2026-12-12", "S900_camcal_trial04", 3000.0)           # after the trial
        pj = self.poser().rerun_3d(self.trial, self.VIDEO)               # calibration recorded later: 3D only
        self.assertEqual(pj["pose3d"]["cams"], ["cam1", "cam2"])
        self.assertIn("S900_camcal_trial02", pj["pose3d"]["calibration"])
        self.assertEqual(self.poser().state(self.trial)["calibration"]["from_trial"], "S900_camcal_trial02")
        self.assertEqual(video_pose.latest_calibration(self.d)[1]["trial"], "S900_camcal_trial04")
        odir = os.path.join(self.trial, "video", "pose")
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
        # another physical camera under the name cam1 in the calibration that applies
        self.al["cams"]["cam2"]["offset_src"] = "camera timecode + camera clock, ±30 ms"
        with open(os.path.join(self.trial, "video", "aligned", "aligned.json"), "w") as f:
            json.dump(self.al, f)
        self.cal_at("2026-12-11", "S900_camcal_trial05", 1900.0, serials={"cam1": "C3501324409926", "cam2": "C3501324488587"})
        pj = self.poser().run(self.trial, self.VIDEO)
        self.assertIn("another camera", pj["pose3d"]["excluded"]["cam1"])

    def test_p10_choose_calibration(self):
        """User, 2026-12-13: show which calibration each recording uses and let the operator choose among the
        calibrations of the recordings of the same session & participant. Pass: options = passing calibrations of
        data/<date>/<subject> only; a choice overrides the time rule (even a later one); a choice outside the options
        is refused; recorded files unchanged; clearing returns to the time rule; a choice that stops passing falls
        back to the time rule and is flagged; 3D made again uses the choice."""
        self.started(self.trial, 2000.0)
        before = {p: sha(p) for p in self.files}
        self.cal_at("2026-12-11", "S900_camcal_trial01", 1500.0)            # same session, before the trial
        self.cal_at("2026-12-11", "S900_camcal_trial02", 2500.0)            # same session, after the trial (camera moved)
        self.cal_at("2026-12-11", "S900_camcal_trial03", 2600.0, ok=False)  # same session, failed
        self.cal_at("2026-12-10", "S900_camcal_trial04", 1900.0)            # another date: not an option
        opts = [o["file"] for o in video_pose.calibration_options(self.trial)]
        self.assertEqual(opts, ["2026-12-11/S900/S900_camcal_trial01/video/camcal/camera_calibration.json",
                                "2026-12-11/S900/S900_camcal_trial02/video/camcal/camera_calibration.json"])
        st = video_pose.calibration_state(self.trial)                     # automatic: last passing before (any date)
        self.assertEqual((st["from_trial"], st["chosen_by"], st["choice_invalid"]), ("S900_camcal_trial04", "auto", False))
        video_pose.set_calibration_choice(self.trial, opts[1])
        st = video_pose.calibration_state(self.trial)
        self.assertEqual((st["from_trial"], st["chosen_by"]), ("S900_camcal_trial02", "choice"))
        self.assertEqual(st["rel"], "../S900_camcal_trial02/video/camcal/camera_calibration.json")
        with self.assertRaises(ValueError):
            video_pose.set_calibration_choice(self.trial, "2026-12-10/S900/S900_camcal_trial04/video/camcal/camera_calibration.json")
        self.assertEqual(video_pose.calibration_choice(self.trial), opts[1])   # refused choice left the old one
        pj = self.poser().run(self.trial, self.VIDEO)
        self.assertIn("S900_camcal_trial02", pj["pose3d"]["calibration"])
        self.assertEqual(self.poser().state(self.trial)["calibration"]["chosen_by"], "choice")
        self.assertEqual({p: sha(p) for p in self.files}, before)
        cp = os.path.join(self.d, opts[1])                                  # the chosen one stops passing
        with open(cp, encoding="utf-8") as f:
            c = json.load(f)
        c["checks"]["ok"] = False
        with open(cp, "w", encoding="utf-8") as f:
            json.dump(c, f)
        st = video_pose.calibration_state(self.trial)
        self.assertEqual((st["from_trial"], st["chosen_by"], st["choice_invalid"]), ("S900_camcal_trial04", "auto", True))
        video_pose.set_calibration_choice(self.trial, None)
        self.assertIsNone(video_pose.calibration_choice(self.trial))
        self.assertFalse(video_pose.calibration_state(self.trial)["choice_invalid"])

    def test_p7_overlay_saved_next_to_csv(self):
        import video_h264
        if not video_h264.find_ffmpeg():
            self.skipTest("no ffmpeg")
        self.poser().run(self.trial, {"cams": []})
        odir = os.path.join(self.trial, "video", "pose")
        names = sorted(os.listdir(odir))
        self.assertIn("S900_flexion_trial01_cam1_pose.mp4", names)
        self.assertFalse([n for n in names if ".part" in n])


class Overlay(unittest.TestCase):
    def test_p7_draw_and_encode(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("no OpenCV")
        import video_h264
        ff = video_h264.find_ffmpeg()
        if not ff:
            self.skipTest("no ffmpeg")
        d = tempfile.mkdtemp()
        try:
            w, h, n = 320, 240, 12
            path = os.path.join(d, "o.mp4")
            enc = pose_worker.overlay_writer(ff, path, w, h, 30.0)
            kp = [[160.0 + (j % 3) * 10, 60.0 + j * 6] for j in range(26)]
            kp[5], kp[6], kp[11], kp[12] = [120.0, 80.0], [200.0, 80.0], [130.0, 170.0], [190.0, 170.0]
            drawn = []
            for k in range(n):
                img = np.full((h, w, 3), 60, np.uint8)
                kps, scs = ([kp], [[0.9] * 26]) if k % 2 else ([], [])
                r, _ = pose_worker.row(k, 0.0, 30.0, kps, scs)
                pose_worker.draw(cv2, img, k, r, k / 30.0)
                drawn.append(img.copy())
                enc.stdin.write(img.tobytes())
            enc.stdin.close()
            self.assertEqual(enc.wait(), 0)
            b, g, rr = drawn[1][80, 120]
            self.assertTrue(rr > 200 and b < 80, f"left shoulder pixel {drawn[1][80, 120]}")   # orange (BGR 0,102,255)
            self.assertTrue((drawn[0][150:, :] == 60).all())                                # no person: nothing drawn
            cap = cv2.VideoCapture(path)
            cnt = 0
            while cap.read()[0]:
                cnt += 1
            self.assertEqual(cnt, n)
            self.assertEqual(video_h264.codec(path), "h264")
        finally:
            shutil.rmtree(d)


class Follow(unittest.TestCase):
    """P9: one person followed through the video."""

    @staticmethod
    def body(cx, cy, h, score):
        # 26 points spread over a box of height h around (cx, cy); trunk points (5, 6, 11, 12) around the centre
        kp = [[cx + (j % 5 - 2) * h / 8, cy + (j / 25 - 0.5) * h] for j in range(26)]
        for j, (dx, dy) in zip(pose_worker.TRUNK, ((-0.1, -0.15), (0.1, -0.15), (-0.08, 0.15), (0.08, 0.15))):
            kp[j] = [cx + dx * h, cy + dy * h]
        return kp, [score] * 26

    def run_frames(self, frames):
        d = tempfile.mkdtemp()
        try:
            out = os.path.join(d, "k.csv")
            res = pose_worker.process(iter(frames), lambda f: f, out, 0.0, FPS)
            with open(out, newline="", encoding="utf-8") as f:
                rows = list(csv.reader(f))[1:]
            return res, rows
        finally:
            shutil.rmtree(d)

    @staticmethod
    def cx(r):                       # trunk centre x written in a row, or None
        if r[3] == "":
            return None
        xs = [float(r[3 + 3 * j]) for j in pose_worker.TRUNK]
        return sum(xs) / 4

    def test_p9_follow(self):
        frames = []
        for k in range(200):
            a = self.body(600 + 5 * k, 500, 700, 0.6)                  # participant: large, moving 5 px / frame
            b = self.body(1500, 450, 400, 0.9 if k % 2 else 0.3)       # someone else, often surer
            people = [a, b] if k % 3 else [b, a]
            frames.append(([p[0] for p in people], [p[1] for p in people]))
        res, rows = self.run_frames(frames)
        for k, r in enumerate(rows):
            self.assertAlmostEqual(self.cx(r), 600 + 5 * k, places=1, msg=f"frame {k}")
        self.assertEqual(res["frames_written"], 200)
        self.assertEqual(res["person_reacquired"], 0)

    def test_p9_lost_then_reacquired(self):
        L = pose_worker.Picker.LOST_FRAMES
        frames = []
        for k in range(10 + L + 20):
            b = self.body(1500, 450, 400, 0.9)
            if k < 10:
                a = self.body(600, 500, 700, 0.6)
                frames.append(([a[0], b[0]], [a[1], b[1]]))
            else:                                                       # participant out of view
                frames.append(([b[0]], [b[1]]))
        res, rows = self.run_frames(frames)
        self.assertTrue(all(abs(self.cx(r) - 600) < 0.1 for r in rows[:10]))
        lost = rows[10:10 + L]
        self.assertTrue(all(r[3] == "" for r in lost))                  # never the other person
        self.assertTrue(all(r[2] == "1" for r in lost))                 # the detection count is still written
        self.assertTrue(all(abs(self.cx(r) - 1500) < 0.1 for r in rows[10 + L:]))
        self.assertEqual(res["person_reacquired"], 1)
        self.assertEqual(res["frames_written"], 10 + 20)

    def test_p9_start_largest(self):
        a = self.body(600, 500, 700, 0.5)
        b = self.body(1500, 450, 300, 0.95)
        self.assertEqual(pose_worker.pick([b[0], a[0]], [b[1], a[1]]), 1)
        self.assertIsNone(pose_worker.pick([], []))


class EnvLookup(unittest.TestCase):
    """P8 (2026-12-12, conda thread): IMU_POSE_PYTHON, then conda env imu_pose, then .pose_env; pins from
    environment-pose.yml's pip section."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {k: os.environ.get(k) for k in ("HOME", "IMU_POSE_PYTHON", "USERPROFILE")}
        os.environ["HOME"] = os.environ["USERPROFILE"] = self.tmp
        os.environ.pop("IMU_POSE_PYTHON", None)
        video_pose._conda_py.clear()
        self.which = video_pose.shutil.which
        video_pose.shutil.which = lambda name: None       # no conda on the PATH in this test

    def tearDown(self):
        video_pose.shutil.which = self.which
        video_pose._conda_py.clear()
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_order(self):
        self.assertEqual(video_pose.env_python(), video_pose.venv_python())
        video_pose._conda_py.clear()
        sub = ("python.exe",) if os.name == "nt" else ("bin", "python")
        exe = os.path.join(self.tmp, "miniconda3", "envs", "imu_pose", *sub)
        os.makedirs(os.path.dirname(exe))
        open(exe, "w").close()
        self.assertEqual(video_pose.env_python(), exe)
        os.environ["IMU_POSE_PYTHON"] = "/x/python"
        self.assertEqual(video_pose.env_python(), "/x/python")

    def test_pins(self):
        yml = os.path.join(self.tmp, "environment-pose.yml")
        with open(yml, "w") as f:
            f.write("name: imu_pose\ndependencies:\n  - python=3.11.18\n  - pip\n  - pip:\n"
                    "      - rtmlib==0.0.16   # pose model\n      - 'scipy==1.17.1'\n\n      - numpy==2.4.6\n"
                    "prefix: none\n")
        old = video_pose.ENV_YML
        try:
            video_pose.ENV_YML = yml
            self.assertEqual(video_pose.pinned_packages(), ["rtmlib==0.0.16", "scipy==1.17.1", "numpy==2.4.6"])
            video_pose.ENV_YML = yml + ".missing"
            self.assertEqual(video_pose.pinned_packages(), video_pose.PACKAGES)
        finally:
            video_pose.ENV_YML = old


if __name__ == "__main__":
    unittest.main()
