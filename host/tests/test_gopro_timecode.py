"""Video start from the camera's timecode and the measured camera clock (gopro.py, added 2026-12-11).

Pass criteria, set before the code:
  T1  clock_from_reads: on simulated reads (camera clock = PC + offset, read times 40 to 60 ms as over WiFi), the true
      offset lies inside the returned interval every time, and 6 s of reads give a bound under 60 ms
  T2  parse_timecode: a HERO13 banner (timecode 120 frames per timecode second, 119.88 fps) gives frames / 119.88 s;
      drop-frame and missing timecode are errors, not numbers
  T3  timecode_start: the day is chosen around the start request (also across midnight)
  T4  GoPro.clock_offset against the simulated camera: within its bound of the simulated offset
  T5  end to end (needs ffmpeg): a recording with a simulated camera that writes a timecode gives video.json
      "timecode" ok, with the first frame within 10 ms of the simulated first frame (PC clock)
  T5b a camera clock that moves between the measurement before the start and the one after the stop is not used
  T6  Review: timecode comes after a hand-set offset and a sync tap, before the start timestamps
"""
import json
import os
import random
import sys
import time
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gopro  # noqa: E402
import sim_gopro  # noqa: E402
import video_h264  # noqa: E402
import test_gopro as tg  # noqa: E402
from test_gopro import wait_for  # noqa: E402

BANNER = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'GX010042.MP4':
  Metadata:
    timecode        : 20:15:03:45
  Duration: 00:00:03.07, start: 0.000000, bitrate: 60123 kb/s
  Stream #0:0[0x1](eng): Video: hevc (Main) (hvc1 / 0x31637668), yuvj420p(pc, bt709), 1920x1080 [SAR 1:1 DAR 16:9], 59968 kb/s, 119.88 fps, 119.88 tbr, 90k tbn (default)
  Stream #0:2[0x3](eng): Data: none (tmcd / 0x64636D74), 0 kb/s (default)
      timecode        : 20:15:03:45
"""


def vjson(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def simulated_reads(offset, secs=6.0, rtt=(0.040, 0.060), t0=1765450000.3):
    """Back-to-back reads of a camera clock (whole seconds of local time of day) = PC + offset."""
    t, out = t0, []
    while t < t0 + secs:
        a = t
        d = random.uniform(*rtt)
        served = a + random.uniform(0.2, 0.8) * d              # the camera reads its clock somewhere in between
        out.append((a, a + d, int(gopro.pc_tod(served) + offset) % 86400))
        t = a + d
    return out


class ClockAndTimecode(unittest.TestCase):
    def test_t1_offset_inside_bound(self):
        random.seed(1)
        for _ in range(200):
            off = random.uniform(-2.0, 2.0)
            c = gopro.clock_from_reads(simulated_reads(off))
            self.assertIsNotNone(c)
            self.assertLessEqual(abs(c["offset_s"] - off), c["bound_s"] + 1e-4, c)
            self.assertLess(c["bound_s"], 0.060, c)
        self.assertIsNone(gopro.clock_from_reads(simulated_reads(0.3, secs=0.5, t0=1765450000.1)[:2]))

    def test_t2_parse_timecode(self):
        t = gopro.parse_timecode(BANNER)
        self.assertEqual(t["tc"], "20:15:03:45")
        self.assertAlmostEqual(t["tod_s"], ((20 * 3600 + 15 * 60 + 3) * 120 + 45) / (120000 / 1001), places=3)
        self.assertIn("error", gopro.parse_timecode(BANNER.replace("03:45", "03;45")))
        self.assertIn("error", gopro.parse_timecode("Duration: 00:00:03.07"))
        t25 = gopro.parse_timecode(BANNER.replace("119.88 fps", "25 fps"))
        self.assertAlmostEqual(t25["tod_s"], 20 * 3600 + 15 * 60 + 3 + 45 / 25, places=3)

    def test_t3_day_choice(self):
        ref = time.mktime((2026, 12, 11, 23, 59, 59, 0, 0, -1)) + 0.9
        t = gopro.timecode_start(0.2, 0.0, ref)                    # first frame just after midnight
        self.assertAlmostEqual(t - ref, 0.3, places=3)
        ref2 = time.mktime((2026, 12, 12, 0, 0, 0, 0, 0, -1)) + 0.1
        t2 = gopro.timecode_start(86399.9, 0.0, ref2)               # camera still before midnight
        self.assertAlmostEqual(t2 - ref2, -0.2, places=3)


class ClockOnSimulatedCamera(unittest.TestCase):
    def test_t4_clock_offset(self):
        cam, addr, srv = sim_gopro.start_background()
        try:
            cam.clock_s = 0.437
            c = gopro.GoPro(addr).clock_offset(2.5)
            self.assertIsNotNone(c)
            self.assertLessEqual(abs(c["offset_s"] - 0.437), c["bound_s"] + 0.002, c)
        finally:
            srv.shutdown()

    def test_t4_clock_offset_https(self):
        cam, addr, srv = sim_gopro.start_background(cohn=True)
        try:
            cam.clock_s = -0.611
            g = gopro.CohnGoPro(addr, dict(cam.cohn, cert=sim_gopro.sim_root_cert()))
            c = g.clock_offset(2.5)
            self.assertLessEqual(abs(c["offset_s"] + 0.611), c["bound_s"] + 0.002, c)
        finally:
            srv.shutdown()


class TimecodeWithRecordings(unittest.TestCase):
    setUp = tg.GoProWithRecordings.setUp
    tearDown = tg.GoProWithRecordings.tearDown
    connect = tg.GoProWithRecordings.connect
    record = tg.GoProWithRecordings.record

    def setUpClass():
        TimecodeWithRecordings._secs = gopro.CLOCK_SECS
        gopro.CLOCK_SECS = 2.5

    def tearDownClass():
        gopro.CLOCK_SECS = TimecodeWithRecordings._secs

    def test_t5_end_to_end(self):
        if not video_h264.find_ffmpeg():
            self.skipTest("ffmpeg not found")
        import review_data
        self.connect(1, tc_fps=120000 / 1001)
        cam = self.cams[0]
        g = self.app.gopro.online()[0]
        self.assertTrue(wait_for(lambda: g.clock is not None, 10), "the camera clock was not measured")
        self.assertLessEqual(abs(g.clock["offset_s"] - cam.clock_s), g.clock["bound_s"] + 0.002)
        d, r = self.record()
        p = os.path.join(d, "video", "video.json")
        self.assertTrue(wait_for(lambda: "cam1" in (vjson(p).get("timecode") or {}), 30), "no timecode result")
        tc = vjson(p)["timecode"]["cam1"]
        self.assertTrue(tc.get("ok") and not tc.get("error"), tc)
        self.assertLess(abs(tc["t0_unix"] - cam.first_frame_pc), 0.010, (tc, cam.first_frame_pc))
        self.assertIn("cam1", vjson(p).get("clock_after", {}))
        v = review_data.load(d, self.app.data_dir)["video"]["cams"][0]
        self.assertTrue(v["offset_src"].startswith("camera timecode"), v)
        # T6: a sync tap and a hand-set offset still come first
        with open(os.path.join(d, "video", "sync_tap.json"), "w") as f:
            json.dump({"cam": "cam1", "offset_s": 1.25}, f)
        self.assertEqual(review_data.load(d, self.app.data_dir)["video"]["cams"][0]["offset_s"], 1.25)
        with open(os.path.join(d, "video", "sync.json"), "w") as f:
            json.dump({"cam1": {"offset_s": -0.5}}, f)
        self.assertEqual(review_data.load(d, self.app.data_dir)["video"]["cams"][0]["offset_s"], -0.5)
        # the timecode's place on the IMU time axis: page time = PC time - a (fastest frame)
        a, _n = review_data._pc_to_imu(d)
        os.remove(os.path.join(d, "video", "sync.json"))
        os.remove(os.path.join(d, "video", "sync_tap.json"))
        self.assertAlmostEqual(review_data.load(d, self.app.data_dir)["video"]["cams"][0]["offset_s"],
                               tc["t0_unix"] - a, places=3)

    def test_t5_clock_moved_during_trial_is_not_used(self):
        if not video_h264.find_ffmpeg():
            self.skipTest("ffmpeg not found")
        self.connect(1, tc_fps=120000 / 1001)
        cam = self.cams[0]
        g = self.app.gopro.online()[0]
        self.assertTrue(wait_for(lambda: g.clock is not None, 10))
        d, r = self.record(before_stop=lambda: setattr(cam, "clock_s", cam.clock_s + 0.3))
        p = os.path.join(d, "video", "video.json")
        self.assertTrue(wait_for(lambda: "cam1" in (vjson(p).get("timecode") or {}), 30))
        tc = vjson(p)["timecode"]["cam1"]
        self.assertFalse(tc.get("ok"), tc)
        self.assertIn("moved", tc.get("error", ""))
        self.assertAlmostEqual(tc["clock_change_ms"], 300, delta=60)

    def test_t6_bad_timecode_falls_back_to_timestamps(self):
        import review_data
        self.connect(1)                                  # random bytes: no timecode in the "video"
        d, r = self.record()
        p = os.path.join(d, "video", "video.json")
        self.assertTrue(wait_for(lambda: "cam1" in (vjson(p).get("timecode") or {}), 30))
        self.assertIn("error", vjson(p)["timecode"]["cam1"])
        v = review_data.load(d, self.app.data_dir)["video"]["cams"][0]
        self.assertTrue(v["offset_src"].startswith("timestamps"), v)


if __name__ == "__main__":
    unittest.main()
