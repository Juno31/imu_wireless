"""Magnetometer bridge after an IMU restart (magbridge.estimate_jump, server.App._mag_bridge_*), 2026-12-11.

Criteria set before the code:
  M1 estimate_jump, synthetic delta at 10 Hz with 0.5 deg noise: jump error < 0.5 deg (also across +-180 deg);
     refused for magnetometer accuracy 1, a window SD over 3 deg, too few samples, a heading error estimate over
     20 deg, an IMU away more than 2 s; "wait" while the window after the restart is not complete.
  M2 server, restart after the still hold: the jump is applied through _apply_rezero (source "magnetometer"), the
     aligned orientation after the restart equals the one before within 0.5 deg, cal_stale() is empty, the old
     offset is kept in the rezero record.
  M3 restart between the jig alignment and the still hold: jig_alignment.json q_world_offset / q_mean of that IMU
     are turned by the jump (old values kept in before_mag_bridge), cal_jig_lost() is empty, and the following still
     hold uses the jig values (no standing-posture fallback) with an orientation error < 0.5 deg.
  M4 an IMU already flagged (restarted earlier, not restored) that restarts again: nothing is applied.
  M5 magnetometer comparison off, or the last magnetometer sample more than 30 s before the restart: nothing.
  M6 a refused estimate (accuracy 1): nothing changes, the IMU stays flagged for the stand, the reason is kept.
  M7 two restarts 1 s apart (one burst): one jump = the sum, window before the first, after the last.
  M8 a restart undone (taken over after a Teensy restart): the pending bridge is dropped.
  M9 _on_mag keeps a history sample only with a fresh game quaternion (<= 0.1 s old).
  M10 end to end with the board simulator (magnetometer at 10 Hz, T12 reset by the host with a 50 deg new heading,
     participant standing and bending in the simulator's cycle): bridged within 10 s of the restart, jump within
     1.5 deg of 50 (the simulated field distortion changes up to 1 deg with the bend at T12), restart flag cleared.
"""

import math
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

import numpy as np

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import magbridge as mb  # noqa: E402
import recorder  # noqa: E402
import server  # noqa: E402
import sim_board  # noqa: E402
import spinecal as sc  # noqa: E402
from tests.test_rezero import NAMES, Scene, ang, write_trial  # noqa: E402
from tests.test_restart_log import free_port, wait_for  # noqa: E402

rng = np.random.default_rng(11)


def series(t0, t1, delta, hz=10, noise=0.0, acc=3, err=5.0):
    n = int(round((t1 - t0) * hz))
    return [(t0 + i / hz, mb.wrap(delta + rng.normal(0, noise) if noise else delta), acc, err) for i in range(n)]


class TestEstimate(unittest.TestCase):
    def test_m1_estimate(self):
        for d0, j in ((40.0, 73.5), (170.0, -20.0), (-175.0, 160.0), (0.0, 0.3)):
            h = series(90, 100, d0, noise=0.5) + series(100.3, 106, d0 - j, noise=0.5)
            r = mb.estimate_jump(h, 100.0)
            self.assertTrue(r["ok"], r)
            self.assertLess(abs(mb.wrap(r["jump_deg"] - j)), 0.5, (d0, j, r))
        good = series(90, 100, 10) + series(100.3, 106, 0)
        self.assertTrue(mb.estimate_jump(good, 100.0)["ok"])
        bad = {
            "accuracy": series(90, 100, 10, acc=1) + series(100.3, 106, 0, acc=1),
            "not steady": series(90, 100, 10, noise=6) + series(100.3, 106, 0),
            "too few": series(90, 100, 10, hz=2) + series(100.3, 106, 0, hz=2),
            "error estimate": series(90, 100, 10, err=40) + series(100.3, 106, 0, err=40),
            "was away": series(90, 100, 10) + series(102.5, 108, 0),
        }
        for k, h in bad.items():
            r = mb.estimate_jump(h, 100.0)
            self.assertFalse(r["ok"], k)
            self.assertIn(k, r["why"])
        r = mb.estimate_jump(series(90, 100, 10) + series(100.3, 103, 0), 100.0)
        self.assertTrue(r.get("wait"))
        print("M1 estimate: jump within 0.5 deg with 0.5 deg noise; gates refuse accuracy 1, SD 6, 2 Hz, error 40 deg")


class BridgeBase(unittest.TestCase):
    def setUp(self):
        server.App.AUTO_REZERO_THREAD = False
        self.tmp = tempfile.mkdtemp()
        self.app = server.App(os.path.join(self.tmp, "data"))
        self.app.link.connected = True
        self.app.settings["mag_hz"] = 10
        self.S = Scene()
        self.app.names = list(NAMES)
        self.app.select_cal({"date": "261204", "subject": "P02"})
        self.now = time.time()
        self.app.imu_started.update({n: self.now - 2000 for n in NAMES})

    def tearDown(self):
        server.App.AUTO_REZERO_THREAD = True
        self.app.link.connected = False
        self.app.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def set_cal(self):
        S, t_cal = self.S, self.now - 600
        q0 = S.aligned(S.raw(S.true(30)))
        self.app.set_spine_cal({"q0": {n: list(q0[n]) for n in NAMES}, "B": [1, 0, 0, 0], "map": {n: n for n in NAMES},
                                "align": {n: list(S.off[n]) for n in NAMES}, "when": sc.iso_utc(t_cal),
                                "align_when": sc.iso_utc(t_cal)})

    def restart(self, n, j, d0=25.0, t=None, acc=3, before_gap=0.0):
        """IMU n's rotation vector history around a restart at t that turns its game frame by j deg."""
        t = self.now if t is None else t
        h = self.app.mag_hist.setdefault(n, __import__("collections").deque())
        h.extend(series(t - 10 - before_gap, t - before_gap, d0, noise=0.3, acc=acc))
        self.app._mark_started([n], t)
        h.extend(series(t + 0.3, t + 5.0, d0 - j, noise=0.3, acc=acc))


class TestServerBridge(BridgeBase):
    def test_m2_after_still_hold(self):
        app, S = self.app, self.S
        self.set_cal()
        old = list(app.spine_cal["align"]["T12"])
        self.restart("T12", 120.0)
        self.assertEqual(app.cal_stale(), ["T12"])
        self.assertEqual(app._mag_bridge_step(), ["T12"])
        self.assertEqual(app.cal_stale(), [])
        later = S.true(-15)
        al = app.spine_cal["align"]
        got = sc.qmul(sc.qconj(np.asarray(al["T12"], float)), S.raw(later, {"T12": 120.0})["T12"])
        err = ang(S.aligned(S.raw(later))["T12"], got)
        self.assertLess(err, 0.5)
        rz = app.spine_cal["rezero"][-1]
        self.assertEqual(rz["rel"], "magnetometer")
        self.assertEqual(rz["imus"]["T12"]["align_before"], old)
        print(f"M2 T12 restart after the still hold, 120 deg jump: bridged, error {err:.3f} deg, flag cleared")

    def _jig(self, t):
        d = recorder.subject_dir(self.app.data_dir, "261204", "P02")
        os.makedirs(d, exist_ok=True)
        q_mean = {n: sc.qmul(self.S.off[n], self.S.W["T1"]) for n in NAMES}   # any jig pose: offsets are what matters
        recorder.write_json(os.path.join(d, "jig_alignment.json"),
                            {"when": sc.iso_utc(t), "imus": {n: {"q_world_offset": [float(v) for v in self.S.off[n]],
                                                                 "q_mean": [float(v) for v in q_mean[n]]} for n in NAMES}})
        return d

    def _still(self, d, name, poses, restart, t0):
        f = os.path.join(d, name)
        write_trial(f, [self.S.raw(poses, restart)] * 500, t0)
        recorder.write_json(os.path.join(f, "summary.json"), {})
        recorder.write_json(os.path.join(f, "session.json"), {})
        os.utime(os.path.join(f, "summary.json"), (t0 + 5, t0 + 5))
        return os.path.relpath(f, self.app.data_dir).replace(os.sep, "/")

    def test_m3_between_jig_and_still(self):
        app, S = self.app, self.S
        d = self._jig(self.now - 900)
        old = recorder.read_json(os.path.join(d, "jig_alignment.json"))["imus"]["T7"]
        t_r = self.now - 800
        self.restart("T7", 77.0, t=t_r)
        self.assertEqual(app.cal_jig_lost(), {"imus": ["T7"], "stage": "before_still"})
        self.assertEqual(app._mag_bridge_step(), ["T7"])
        self.assertEqual(app.cal_jig_lost()["imus"], [])
        jig = recorder.read_json(os.path.join(d, "jig_alignment.json"))
        v = jig["imus"]["T7"]
        self.assertEqual(v["before_mag_bridge"][0]["q_world_offset"], old["q_world_offset"])
        self.assertEqual(v["before_mag_bridge"][0]["q_mean"], old["q_mean"])
        rel = self._still(d, "P02_calstill_trial01", S.true(30), {"T7": 77.0}, self.now - 700)
        out = app.cal_from_recording("still", rel)
        r = out["result"]
        self.assertEqual((r["jig_lost"], r["standing"]), ([], {}))
        later = S.true(-20, {"T7": __import__("tests.test_rezero", fromlist=["ax"]).ax("x", 30)})
        al = app.spine_cal["align"]
        got = {n: sc.qmul(sc.qconj(np.asarray(al[n], float)), q) for n, q in S.raw(later, {"T7": 77.0}).items()}
        want = S.aligned(S.raw(later))
        err = max(ang(want[n], got[n]) for n in NAMES)
        self.assertLess(err, 0.5)
        # the jig-relative columns of a recording started now are valid for T7 again
        self.assertLessEqual(app.imu_started["T7"], app._jig_valid_t(jig, "T7") + 2)
        print(f"M3 T7 restart between jig and still hold: jig values carried over, still hold error {err:.3f} deg")

    def test_m4_already_flagged(self):
        app = self.app
        self.set_cal()
        app.imu_started["T12"] = self.now - 100                    # restarted earlier, not restored
        self.restart("T12", 40.0)
        self.assertEqual(app.mag_bridge, {})
        self.assertEqual(app._mag_bridge_step(), [])
        self.assertEqual(app.cal_stale(), ["T12"])

    def test_m5_off_or_gap(self):
        app = self.app
        self.set_cal()
        app.settings["mag_hz"] = 0
        self.restart("T12", 40.0)
        self.assertEqual(app.mag_bridge, {})
        app.settings["mag_hz"] = 10
        self.restart("L3", 40.0, t=self.now + 100, before_gap=40.0)
        self.assertEqual(app.mag_bridge, {})
        self.assertEqual(app._mag_bridge_step(), [])

    def test_m6_refused(self):
        app = self.app
        self.set_cal()
        old = dict(app.spine_cal["align"])
        self.restart("T12", 40.0, acc=1)
        self.assertEqual(app._mag_bridge_step(), [])
        self.assertEqual(app.spine_cal["align"], old)
        self.assertEqual(app.cal_stale(), ["T12"])
        self.assertIn("accuracy", app.mag_bridge_last["T12"]["why"])

    def test_m7_burst(self):
        app, S = self.app, self.S
        self.set_cal()
        h = app.mag_hist.setdefault("L5", __import__("collections").deque())
        t = self.now
        h.extend(series(t - 10, t, 10.0))
        app._mark_started(["L5"], t)
        h.extend(series(t + 0.2, t + 1.5, 10.0 - 30.0))       # back, then lost again 1.5 s later (window not complete)
        app._mark_started(["L5"], t + 1.6)
        h.extend(series(t + 1.8, t + 7.0, 10.0 - 30.0 - 45.0))
        self.assertEqual(app._mag_bridge_step(), ["L5"])
        j = app.spine_cal["rezero"][-1]["imus"]["L5"]["jump_deg"]
        self.assertLess(abs(j - 75.0), 0.5)
        later = S.true(5)
        got = sc.qmul(sc.qconj(np.asarray(app.spine_cal["align"]["L5"], float)), S.raw(later, {"L5": 75.0})["L5"])
        self.assertLess(ang(S.aligned(S.raw(later))["L5"], got), 0.5)

    def test_m8_undone(self):
        app = self.app
        self.set_cal()
        before = app.imu_started["T1"]
        self.restart("T1", 40.0)
        app.imu_started["T1"] = before                             # firmware 2.6: taken over after the Teensy restart
        self.assertEqual(app._mag_bridge_step(), [])
        self.assertEqual(app.mag_bridge, {})

    def test_m9_history_needs_fresh_q(self):
        app = self.app
        names = app.used
        self.assertGreaterEqual(len(names), 2)
        q = [1.0, 0.0, 0.0, 0.0]
        rv = [math.cos(math.radians(10)), 0.0, 0.0, math.sin(math.radians(10))]   # 20 deg about z
        m = {"frame": 1, "qm": [rv] * len(names), "rv_err": [0.05] * len(names), "mag": [[30.0, 0.0, 0.0]] * len(names),
             "rv_acc": [3] * len(names), "mag_acc": [3] * len(names), "rv_new": [1] * len(names), "mag_new": [1] * len(names)}
        n0 = names[0]
        app.last_q = {n: q for n in names}
        app.last_q_pc = {n: time.time() for n in names}
        app.last_q_pc[names[1]] = time.time() - 1.0                # stale game quaternion: no sample
        app._on_mag(m)
        self.assertEqual(len(app.mag_hist.get(n0, [])), 1)
        self.assertAlmostEqual(app.mag_hist[n0][0][1], 20.0, places=3)
        self.assertEqual(len(app.mag_hist.get(names[1], [])), 0)


class TestSimEndToEnd(unittest.TestCase):
    def setUp(self):
        server.App.AUTO_REZERO_THREAD = False
        self.tmp = tempfile.mkdtemp(prefix="imu_magbridge_test_")
        self._settings = server.SETTINGS_FILE
        server.SETTINGS_FILE = os.path.join(self.tmp, "settings.json")
        port = free_port()
        self.sim = sim_board.Sim(port=port)
        threading.Thread(target=self.sim.run, daemon=True, name="sim").start()
        time.sleep(0.2)
        self.app = server.App(os.path.join(self.tmp, "data"))
        self.app.settings.update(record_extras=False, auto_fill=False)
        self.app.connect("wifi", f"127.0.0.1:{port}", remember=False)
        self.assertTrue(wait_for(lambda: self.app.link.connected and self.app.info.get("pods") and self.app.stat.get("up_s")),
                        "no link to the simulator")

    def tearDown(self):
        server.App.AUTO_REZERO_THREAD = True
        self.app.shutdown()
        self.sim.conn = None
        server.SETTINGS_FILE = self._settings
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_m10_simulator(self):
        app = self.app
        app.set_mag_hz(10)
        self.assertTrue(app.apply_mag(wait=3.0), "magnetometer comparison not on")
        app.select_cal({"date": "261204", "subject": "P02"})
        time.sleep(2.5)                                            # after the start-up marks; history fills
        with app.lock:
            q = {n: list(app.last_q[n]) for n in app.used}
        app.set_spine_cal({"q0": q, "B": [1, 0, 0, 0], "map": {n: n for n in app.used}, "align": {n: [1, 0, 0, 0] for n in app.used},
                           "when": sc.iso_utc(time.time()), "align_when": sc.iso_utc(time.time())})
        time.sleep(2.5)
        self.assertEqual(app.cal_stale(), [])
        t0 = time.time()
        self.sim.lose(2, why="i2c", kept=False, reset_by="host", down_ms=300, jump_deg=50.0)
        self.assertTrue(wait_for(lambda: app.cal_stale() == ["T12"], 3.0), "restart not seen")
        done = []
        self.assertTrue(wait_for(lambda: done.extend(app._mag_bridge_step()) or "T12" in done, 12.0),
                        f"not bridged: {app.mag_bridge_last.get('T12')}")
        dt = time.time() - t0
        j = app.spine_cal["rezero"][-1]["imus"]["T12"]["jump_deg"]
        self.assertLess(abs(j - 50.0), 1.5)
        self.assertEqual(app.cal_stale(), [])
        a = app.spine_cal["align"]["T12"]
        self.assertAlmostEqual(math.degrees(2 * math.atan2(a[3], a[0])), j, delta=0.01)
        print(f"M10 simulator: T12 reset with a 50 deg new heading, bridged after {dt:.1f} s, jump {j:+.2f} deg")


if __name__ == "__main__":
    unittest.main()
