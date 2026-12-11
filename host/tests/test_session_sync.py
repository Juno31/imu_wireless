"""Session sync after the experiment (session_sync.py): SD copies, camera videos, aligned videos of one session in one go.
End to end against the board simulator (sim_board.py, real TCP link) and simulated GoPros (sim_gopro.py) that serve a
real MP4, so the aligned copies are made by ffmpeg as in the GUI.

    python -m unittest discover -s host/tests -v        (from the top folder)

Validation criteria (set before the change, 2026-12-11):
  S1  one run on a session with SD copies missing, camera videos still on the cards and no aligned copies: every SD copy
      fetched and filled, every camera video copied byte for byte, an aligned.json per video trial; every recording
      "complete"; data/<date>/<subject>/sync_report.json says the same
  S2  a second run on the complete session sends nothing to the board, downloads nothing, encodes nothing (aligned
      files unchanged) and ends within 5 s
  S3  no board connected: the SD step is noted as not run, the video and align steps still run; the recordings without
      SD copy are reported as not complete
  S4  one camera not connected: its videos are reported missing, those trials are not aligned ("waiting for the video
      of ..."), the other camera's videos are still copied
  S5  refused while recording; a recording (and an MVC / RVC rep, a GoPro disconnect) cannot start while a sync runs
  S6  cancel while a video downloads: the download stops, no half file is left, the run ends as cancelled with a
      report; a later run completes the session
  S7  a download that breaks off once (as measured on the lab PC, 2026-12-11) is tried again and succeeds; the
      camera's file is byte-identical
  S8  aligned copies older than a hand-set offset (video/sync.json) are "stale" and made again by the next run
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import review_data  # noqa: E402
import sim_gopro  # noqa: E402
import video_h264  # noqa: E402
from test_sd_fetch import SdFetch, wait_for  # noqa: E402

DATE, SUBJ = "261211", "Y01"
_MP4 = {}


def real_mp4(secs=3.0):
    """A small real video (119.88 fps, no audio) the simulated cameras serve for every recording."""
    if secs not in _MP4:
        exe = video_h264.find_ffmpeg()
        out = os.path.join(tempfile.mkdtemp(prefix="sync_mp4_"), "cam.mp4")
        subprocess.run([exe, "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=96x64:rate=120000/1001",
                        "-t", str(secs), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", out], check=True)
        _MP4[secs] = out
    return _MP4[secs]


class Sync(SdFetch):
    def setUp(self):
        if not video_h264.find_ffmpeg():
            self.skipTest("ffmpeg not found (imageio-ffmpeg)")
        super().setUp()
        self.cams, self.srvs = [], []
        for _ in range(2):
            c, a, s = sim_gopro.start_background()
            c.mp4 = real_mp4()
            self.cams.append(c)
            self.srvs.append((a, s))
        self.app.gopro.set_cfg({"enabled": True, "download": False, "manual_ips": [a for a, _ in self.srvs]})
        self.app.gopro.request("connect")
        self.assertTrue(wait_for(lambda: len(self.app.gopro.online()) == 2, 15), "cameras did not connect")

    def tearDown(self):
        self.app.gopro.shutdown()
        for _, s in self.srvs:
            try:
                s.shutdown()
            except Exception:
                pass
        super().tearDown()

    def rec(self, trial, video=True, secs=0.8):
        r = self.app.start({"date": DATE, "subject": SUBJ, "task": "flexion", "trial": trial, "video": video, "emg": False})
        time.sleep(secs)
        self.app.stop()
        folder = os.path.join(self.app.data_dir, r["rel"])
        if video:                                   # Stop notes the SD paths in the background
            self.assertTrue(wait_for(lambda: all(
                isinstance(((self._vj(folder).get("files") or {}).get(n)), list) for n in ("cam1", "cam2")), 20),
                "the cameras' files were not noted")
        return r["rel"]

    def _vj(self, folder):
        try:
            with open(os.path.join(folder, "video", "video.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def run_sync(self, timeout=90):
        self.sent.clear()
        n0 = {i: len(c.calls) for i, c in enumerate(self.cams)}
        t0 = time.time()
        self.app.sync.start(DATE, SUBJ)
        self.assertTrue(wait_for(lambda: not self.app.sync.running, timeout), "sync did not finish")
        dt = time.time() - t0
        dls = sum(1 for i, c in enumerate(self.cams) for _, p in c.calls[n0[i]:] if p.startswith("/videos/DCIM/"))
        return self.app.sync.snapshot(), dt, dls

    def report(self):
        with open(os.path.join(self.app.data_dir, DATE, SUBJ, "sync_report.json")) as f:
            return json.load(f)

    def aligned_mtimes(self, rels):
        out = {}
        for rel in rels:
            d = os.path.join(self.app.data_dir, rel, "video", "aligned")
            for f in sorted(os.listdir(d)):
                out[f"{rel}/{f}"] = os.path.getmtime(os.path.join(d, f))
        return out

    # ---------------- S1 S2 ----------------
    def test_s1_s2_everything_then_nothing(self):
        rels = [self.rec(1), self.rec(2), self.rec(3, video=False)]
        j, dt, dls = self.run_sync()
        self.assertFalse(j["cancel"] or j["stopped"], j)
        self.assertEqual(j["notes"], {}, j)
        by = {t["rel"]: t for t in j["trials"]}
        for rel in rels:
            self.assertTrue(by[rel]["complete"], by[rel])
            self.assertIn(by[rel]["sd"], ("fetched", "filled"), by[rel])
            name = by[rel]["sd_file"]
            self.assertEqual(self.sd_copy(rel, name), bytes(self.sim.files[name]))
        for rel in rels[:2]:
            folder = os.path.join(self.app.data_dir, rel)
            self.assertEqual(by[rel]["video"], {"cam1": "fetched", "cam2": "fetched"})
            for c in ("cam1", "cam2"):
                with open(os.path.join(folder, "video", f"{os.path.basename(rel)}_{c}.mp4"), "rb") as f:
                    self.assertEqual(f.read(), open(real_mp4(), "rb").read())
            a = json.load(open(os.path.join(folder, "video", "aligned", "aligned.json")))
            self.assertEqual(sorted(a["cams"]), ["cam1", "cam2"])
            self.assertEqual(review_data.video_status(folder)["aligned"], "done")
        self.assertEqual(by[rels[2]]["aligned"], "none_video")
        self.assertEqual(dls, 4)
        rep = self.report()
        self.assertTrue(all(t["complete"] for t in rep["trials"]))
        self.assertEqual(len(rep["trials"]), 3)
        self.assertGreater(rep["speed"]["mb"], 0)
        # S2
        before = self.aligned_mtimes(rels[:2])
        j, dt, dls = self.run_sync()
        self.assertTrue(all(t["complete"] for t in j["trials"]), j)
        self.assertEqual([c for c in self.sent if c.startswith("#F") or c == "D"], [])
        self.assertEqual(dls, 0)
        self.assertEqual(self.aligned_mtimes(rels[:2]), before)
        self.assertLess(dt, 5.0)

    # ---------------- S3 ----------------
    def test_s3_no_board(self):
        rel = self.rec(1)
        self.app.disconnect()
        self.assertTrue(wait_for(lambda: not self.app.link.connected))
        j, _, dls = self.run_sync()
        self.assertIn("no board", j["notes"].get("sd", ""))
        t = j["trials"][0]
        self.assertEqual(t["sd"], "todo")
        self.assertFalse(t["complete"])
        self.assertEqual(t["video"], {"cam1": "fetched", "cam2": "fetched"})
        self.assertEqual(t["aligned"], "done")
        self.assertEqual(dls, 2)
        self.assertFalse(self.report()["trials"][0]["complete"])
        self.assertEqual(rel, t["rel"])

    # ---------------- S4 ----------------
    def test_s4_one_camera_missing(self):
        rel = self.rec(1)
        rig = self.app.gopro                        # cam2 switched off (names follow the address order)
        ip2 = next(c.ip for c in rig.online() if rig.name_of(c) == "cam2")
        srv = next(s for a, s in self.srvs if a == ip2)
        srv.shutdown()
        srv.server_close()
        self.assertTrue(wait_for(lambda: len(self.app.gopro.online()) == 1, 30), "cam2 still online")
        j, _, _ = self.run_sync()
        t = j["trials"][0]
        self.assertEqual(t["video"]["cam1"], "fetched")
        self.assertTrue(t["video"]["cam2"].startswith("error"), t)
        self.assertEqual(t["missing"], ["cam2"])
        self.assertIn("waiting for the video of cam2", t["align_error"] or "")
        self.assertFalse(t["complete"])
        self.assertIn("video", j["notes"])
        self.assertTrue(os.path.isfile(os.path.join(self.app.data_dir, rel, "video", f"{os.path.basename(rel)}_cam1.mp4")))

    # ---------------- S5 ----------------
    def test_s5_not_while_recording_and_no_recording_while_syncing(self):
        self.rec(1, video=False)
        self.app.start({"date": DATE, "subject": SUBJ, "task": "flexion", "trial": 2, "video": False, "emg": False})
        with self.assertRaises(RuntimeError):
            self.app.sync.start(DATE, SUBJ)
        self.app.stop()
        for c in self.cams:
            c.dl_bps = 2_000_000                    # slow enough to catch the sync in the video step
        self.rec(3)
        self.app.sync.start(DATE, SUBJ)
        self.assertTrue(wait_for(lambda: (self.app.sync.job or {}).get("step") == "video", 30))
        with self.assertRaises(RuntimeError) as e:
            self.app.start({"date": DATE, "subject": SUBJ, "task": "flexion", "trial": 4, "video": False, "emg": False})
        self.assertIn("sync", str(e.exception))
        self.app.sync.cancel()
        self.assertTrue(wait_for(lambda: not self.app.sync.running, 30))

    # ---------------- S6 ----------------
    def test_s6_cancel_then_resume(self):
        rel = self.rec(1)
        for c in self.cams:
            c.dl_bps = 30_000                        # the 3 s file takes several seconds
        self.app.sync.start(DATE, SUBJ)
        folder = os.path.join(self.app.data_dir, rel)
        self.assertTrue(wait_for(lambda: any((d.get("done") or 0) > 0 for d in self.app.gopro.downloads.values()
                                             if d.get("dir") == folder), 30), "no download started")
        self.app.sync.cancel()
        self.assertTrue(wait_for(lambda: not self.app.sync.running, 30))
        j = self.app.sync.snapshot()
        self.assertTrue(j["cancel"])
        self.assertTrue(self.report()["cancelled"])
        vd = os.path.join(folder, "video")
        self.assertEqual([f for f in os.listdir(vd) if f.endswith(".part")], [])
        self.assertFalse(j["trials"][0]["complete"])
        for c in self.cams:
            c.dl_bps = 0
        j, _, _ = self.run_sync()
        self.assertTrue(j["trials"][0]["complete"], j)

    # ---------------- S7 ----------------
    def test_s7_broken_download_retried(self):
        rel = self.rec(1)
        self.cams[0].fault = "cut_download_once"
        j, _, dls = self.run_sync()
        t = j["trials"][0]
        self.assertTrue(t["complete"], t)
        self.assertEqual(dls, 3)
        with open(os.path.join(self.app.data_dir, rel, "video", f"{os.path.basename(rel)}_cam1.mp4"), "rb") as f:
            self.assertEqual(f.read(), open(real_mp4(), "rb").read())

    # ---------------- S8 ----------------
    def test_s8_stale_aligned_made_again(self):
        rel = self.rec(1)
        self.run_sync()
        folder = os.path.join(self.app.data_dir, rel)
        time.sleep(1.1)                               # mtime resolution
        with open(os.path.join(folder, "video", "sync.json"), "w") as f:
            json.dump({"cam1": {"offset_s": -0.05, "source": "set in Review"}}, f)
        self.assertEqual(review_data.video_status(folder)["aligned"], "stale")
        j, _, dls = self.run_sync()
        self.assertEqual(dls, 0)
        self.assertTrue(j["trials"][0]["complete"])
        self.assertEqual(review_data.video_status(folder)["aligned"], "done")
        a = json.load(open(os.path.join(folder, "video", "aligned", "aligned.json")))
        self.assertEqual(a["cams"]["cam1"]["offset_s"], -0.05)


if __name__ == "__main__":
    unittest.main()
