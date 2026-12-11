"""Aligned copies of a trial's videos (video_aligned.py, 2026-12-11).

Pass criteria, set before the code:
  A1  plan: the span is the overlap of the IMU recording and every camera; each camera's first frame is the one nearest
      the common start (residual at most half a frame); every camera gets the same number of frames
  A2  plan refuses cameras with different frame rates and videos that do not overlap the recording
  A3  end to end (needs ffmpeg): two synthetic 119.88 fps videos whose frames carry a global frame number in their
      brightness, started 30 frames apart: the aligned files have the same number of frames and frame k shows the same
      global frame in both; the camera files are unchanged; aligned.json written
  A4  (2026-12-12, [WinError 5] on the lab PC) the old aligned file is held open by another reader: the new copy
      takes its place as soon as the reader lets go; when it never does, the error names the file and says it is in
      use, the old file stays as it was and no .part file is left
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import video_aligned  # noqa: E402
import video_h264  # noqa: E402

FPS = 120000 / 1001


def read(path):
    with open(path, "rb") as f:
        return f.read()


class Plan(unittest.TestCase):
    def test_a1_span_and_first_frames(self):
        cams = [{"name": "cam1", "offset_s": -1.237}, {"name": "cam2", "offset_s": -1.300},
                {"name": "cam3", "offset_s": -1.205}]
        info = {"cam1": (FPS, 9.7), "cam2": (FPS, 9.5), "cam3": (FPS, 9.4)}
        p = video_aligned.plan(cams, 7.5, info)
        self.assertEqual(p["t0_imu_s"], 0.0)
        self.assertEqual(p["frames"], int(7.5 * FPS) + 1)
        for c in cams:
            pl = p["cams"][c["name"]]
            self.assertEqual(pl["first_frame"], round(-c["offset_s"] * FPS))
            self.assertLessEqual(abs(pl["residual_ms"]), 500 / FPS + 1e-6)
        # a camera ending before the IMU recording shortens the span for all
        p2 = video_aligned.plan(cams, 20.0, info)
        self.assertLessEqual(p2["t1_imu_s"], -1.205 + 9.4)
        # a camera that started after the IMU recording moves the common start
        p3 = video_aligned.plan(cams + [{"name": "cam4", "offset_s": 0.25}], 7.5, dict(info, cam4=(FPS, 9.0)))
        self.assertEqual(p3["t0_imu_s"], 0.25)
        self.assertEqual(p3["cams"]["cam4"]["first_frame"], 0)

    def test_a2_refusals(self):
        with self.assertRaises(ValueError):
            video_aligned.plan([{"name": "a", "offset_s": 0}, {"name": "b", "offset_s": 0}], 5, {"a": (FPS, 5), "b": (59.94, 5)})
        with self.assertRaises(ValueError):
            video_aligned.plan([{"name": "a", "offset_s": 10}], 5, {"a": (FPS, 5)})


class Replace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aligned_replace_")
        self.src, self.dst = os.path.join(self.tmp, "a.mp4.part.mp4"), os.path.join(self.tmp, "a.mp4")
        for p, b in ((self.src, b"new"), (self.dst, b"old")):
            with open(p, "wb") as f:
                f.write(b)
        self.real = os.replace

    def tearDown(self):
        video_aligned.os.replace = self.real
        shutil.rmtree(self.tmp, ignore_errors=True)

    def held(self, until):
        """os.replace as Windows does it while another program has dst open (until = time it lets go)."""
        import time

        def rep(a, b):
            if b == self.dst and time.time() < until:
                raise PermissionError(13, "Access is denied", b)
            return self.real(a, b)
        video_aligned.os.replace = rep

    def test_a4_reader_lets_go(self):
        import time
        self.held(time.time() + 1.2)
        video_aligned._replace(self.src, self.dst, wait_s=5)
        self.assertEqual(read(self.dst), b"new")
        self.assertFalse(os.path.exists(self.src))

    def test_a4_reader_keeps_it(self):
        import time
        self.held(time.time() + 60)
        with self.assertRaises(RuntimeError) as e:
            video_aligned._replace(self.src, self.dst, wait_s=1)
        self.assertIn("a.mp4 is open in another program", str(e.exception))
        self.assertEqual(read(self.dst), b"old")
        self.assertFalse(os.path.exists(self.src))


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.exe = video_h264.find_ffmpeg()
        if not self.exe:
            self.skipTest("ffmpeg not found")
        self.tmp = tempfile.mkdtemp(prefix="aligned_test_")
        self.vdir = os.path.join(self.tmp, "T01_flexion_trial01", "video")
        os.makedirs(self.vdir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name, start, secs, audio):
        """Video whose frame n has brightness 16 + (start + n) mod 200 (start = its first global frame)."""
        path = os.path.join(self.vdir, name)
        cmd = [self.exe, "-v", "error", "-f", "lavfi", "-i",
               f"color=c=gray:size=64x48:rate=120000/1001:duration={secs},format=gray,"
               f"geq=lum='16+mod(N+{start},200)',format=yuv420p"]
        if audio:
            cmd += ["-f", "lavfi", "-i", f"sine=frequency=1000:sample_rate=48000:duration={secs}", "-c:a", "aac"]
        cmd += ["-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-y", path]
        subprocess.run(cmd, check=True)
        return path

    def levels(self, path):
        raw = subprocess.run([self.exe, "-v", "error", "-i", path, "-vf", "scale=8:6,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        n = len(raw) // 48
        return [sum(raw[i * 48:(i + 1) * 48]) / 48 for i in range(n)]

    def test_a3_same_frames_in_both(self):
        a = self.make("T01_flexion_trial01_cam1.mp4", 0, 4.0, True)
        b = self.make("T01_flexion_trial01_cam2.mp4", 30, 3.5, False)
        before = {p: read(p) for p in (a, b)}
        cams = [{"name": "cam1", "offset_s": -0.5, "offset_src": "test", "files": [{"file": os.path.basename(a)}]},
                {"name": "cam2", "offset_s": -0.5 + 30 / FPS, "offset_src": "test", "files": [{"file": os.path.basename(b)}]}]
        p = video_aligned.Aligner().run(os.path.dirname(self.vdir), cams, 2.0)
        self.assertEqual(p["frames"], int(2.0 * FPS) + 1)
        self.assertEqual(p["cams"]["cam1"]["first_frame"], 60)
        self.assertEqual(p["cams"]["cam2"]["first_frame"], 30)
        adir = os.path.join(self.vdir, "aligned")
        la = self.levels(os.path.join(adir, p["cams"]["cam1"]["file"]))
        lb = self.levels(os.path.join(adir, p["cams"]["cam2"]["file"]))
        self.assertEqual(len(la), p["frames"])
        self.assertEqual(len(lb), p["frames"])
        for k in range(p["frames"]):
            want = 16 + (60 + k) % 200
            self.assertLessEqual(abs(la[k] - want), 2.5, f"cam1 frame {k}: {la[k]} != {want}")
            self.assertLessEqual(abs(lb[k] - want), 2.5, f"cam2 frame {k}: {lb[k]} != {want}")
        for path, data in before.items():
            self.assertEqual(read(path), data, "the camera's file was changed")
        with open(os.path.join(adir, "aligned.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["frames"], p["frames"])


if __name__ == "__main__":
    unittest.main()
