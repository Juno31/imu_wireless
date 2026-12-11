"""Data-quality alarm (server._quality_at_start / _quality_alarm), 2026-12-12, with the board simulator.

User: "to collect research grade data, if you think the recorded data doesn't meet research grade precision, give me
an alarm at the GUI (goes down after 3 s)". Criteria set before the code:
  Q1 clean task trial (calibration valid, no restart, no IMU dropout): summary.json quality.research_grade True,
     no issues, no alarm
  Q2 a trial started while an IMU's heading is not restored (restarted after the calibration): alarm at the start,
     issue named, research_grade False
  Q3 an IMU restarts during the trial: alarm during the trial ("re-record"), restarted [imu], research_grade False
  Q4 an IMU drops out for 300 ms with its heading kept: missing frames counted for that IMU, research_grade False
  Q5 a calibration recording (calstill) has no quality check and no alarm
  Q7 a reset of an IMU from the GUI (reset command, the path found on juno 2026-12-12) during the trial: flagged as a
     restart, alarm during the trial
  Q8 a new jig alignment + still hold (or a later stand) clears the magnetometer-bridge flag
  Q6 heading from the standing posture, the forward bend or the magnetometer bridge: named at the start
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import recorder  # noqa: E402
import server  # noqa: E402
import sim_board  # noqa: E402
import spinecal as sc  # noqa: E402
from tests.test_restart_log import free_port, wait_for  # noqa: E402

WHO = {"date": "261212", "subject": "Q01", "task": "flexion", "trial": 1}


class Quality(unittest.TestCase):
    def setUp(self):
        server.App.AUTO_REZERO_THREAD = False
        self.tmp = tempfile.mkdtemp(prefix="imu_quality_test_")
        self._settings = server.SETTINGS_FILE
        server.SETTINGS_FILE = os.path.join(self.tmp, "settings.json")
        port = free_port()
        self.sim = sim_board.Sim(port=port)
        threading.Thread(target=self.sim.run, daemon=True, name="sim").start()
        time.sleep(0.2)
        self.app = server.App(os.path.join(self.tmp, "data"))
        self.app.settings.update(record_extras=False, auto_fill=False, beep=False)
        self.app.connect("wifi", f"127.0.0.1:{port}", remember=False)
        self.assertTrue(wait_for(lambda: self.app.link.connected and self.app.info.get("pods") and self.app.stat.get("up_s")),
                        "no link to the simulator")
        app = self.app
        app.select_cal({"date": WHO["date"], "subject": WHO["subject"]})
        time.sleep(2.5)                                        # after the start-up marks
        with app.lock:
            q = {n: list(app.last_q.get(n) or [1, 0, 0, 0]) for n in app.used}
        now = sc.iso_utc(time.time())
        app.set_spine_cal({"q0": q, "B": [1, 0, 0, 0], "map": {n: n for n in app.used}, "align": {n: [1, 0, 0, 0] for n in app.used},
                           "when": now, "align_when": now})
        time.sleep(2.2)

    def tearDown(self):
        server.App.AUTO_REZERO_THREAD = True
        if self.app.rec is not None and not self.app.rec.closed:
            try:
                self.app.stop()
            except Exception:  # noqa: BLE001
                pass
        self.app.shutdown()
        self.sim.conn = None
        server.SETTINGS_FILE = self._settings
        shutil.rmtree(self.tmp, ignore_errors=True)

    def trial(self, during=None, secs=2.0, **who):
        app = self.app
        n0 = app.quality_alarm["n"]
        app.start(dict(WHO, **who))
        self.assertTrue(wait_for(lambda: app.rec is not None and app.rec.started, 4.0))
        texts = []
        if during:
            during()
        t_end = time.time() + secs
        seen = n0
        while time.time() < t_end:
            if app.quality_alarm["n"] != seen:             # as the GUI does: every alarm newer than the last seen
                texts += [t for k, t in app.quality_alarm.get("recent", []) if k > seen]
                seen = app.quality_alarm["n"]
            time.sleep(0.05)
        rec = app.rec
        app.stop()
        summ = recorder.read_json(os.path.join(rec.dir, "summary.json")) or {}
        return summ, texts, app.quality_alarm["n"] - n0

    def test_q1_clean(self):
        summ, texts, n = self.trial()
        self.assertTrue(summ["quality"]["research_grade"], summ["quality"])
        self.assertEqual((summ["quality"]["issues"], n), ([], 0))

    def test_q2_stale_at_start(self):
        self.app.imu_started["T7"] = time.time()
        summ, texts, n = self.trial()
        self.assertFalse(summ["quality"]["research_grade"])
        self.assertIn("T7 restarted and the heading is not restored", summ["quality"]["issues"][0])
        self.assertGreaterEqual(n, 1)

    def test_q3_restart_during(self):
        summ, texts, n = self.trial(lambda: (time.sleep(0.4), self.sim.lose(2, why="i2c", kept=False, reset_by="host", down_ms=200)), secs=2.5)
        q = summ["quality"]
        self.assertFalse(q["research_grade"])
        self.assertEqual(q["restarted"], ["T12"])
        self.assertTrue(any("T12 restarted during this trial" in t for t in texts), texts)
        print("Q3 alarms:", texts)

    def test_q4_dropout_kept(self):
        summ, texts, n = self.trial(lambda: (time.sleep(0.4), self.sim.lose(4, why="i2c", kept=True, down_ms=300)), secs=2.5)
        q = summ["quality"]
        self.assertFalse(q["research_grade"])
        self.assertEqual(q["restarted"], [])
        self.assertGreater(q["missing_frames"].get("L5", 0), 10)
        self.assertEqual(set(q["missing_frames"]), {"L5"})
        print(f"Q4 L5 300 ms dropout: {q['missing_frames']['L5']} frames flagged")

    def test_q5_calibration_not_checked(self):
        self.app.imu_started["T7"] = time.time()
        summ, texts, n = self.trial(task="calstill")
        self.assertNotIn("quality", summ)
        self.assertEqual(n, 0)

    def test_q7_reset_command_during(self):
        summ, texts, n = self.trial(lambda: (time.sleep(0.4), self.app.reset({"what": "imu", "target": "T7", "force": True})), secs=3.0)
        q = summ["quality"]
        self.assertEqual(q["restarted"], ["T7"], q)
        self.assertTrue(any("T7 restarted during this trial" in t for t in texts), texts)

    def test_q8_new_jig_clears_bridge_flag(self):
        """2026-12-12 on juno: after a fresh jig + still hold the bridge flag stayed (re-zero log carried over)."""
        app = self.app
        c = dict(app.spine_cal)
        t_b = time.time() - 300
        app.imu_started.update({n: t_b - 1200 for n in app.used})   # every IMU started before both calibrations
        c.update(rezero=[{"when": sc.iso_utc(t_b), "rel": "magnetometer", "imus": {"T7": {"role": "re-zeroed"}}}],
                 align_when_imu={"T7": sc.iso_utc(t_b)}, align_when=sc.iso_utc(t_b - 600))
        app.set_spine_cal(c)
        self.assertEqual(app._quality_at_start(app.used), ["T7 heading from the magnetometer bridge (not validated)"])
        c = dict(app.spine_cal, align_when=sc.iso_utc(time.time() - 60), when=sc.iso_utc(time.time() - 50))   # new jig + still
        app.set_spine_cal(c)
        self.assertEqual(app._quality_at_start(app.used), [])
        c = dict(app.spine_cal)                                    # a stand after the bridge (same jig) also clears it
        c.update(align_when=sc.iso_utc(t_b - 600), rezero=c["rezero"] + [{"when": sc.iso_utc(t_b + 60), "rel": "live",
                                                                            "imus": {"T7": {"role": "re-zeroed"}}}])
        app.set_spine_cal(c)
        self.assertEqual(app._quality_at_start(app.used), [])

    def test_q6_heading_sources(self):
        app = self.app
        c = dict(app.spine_cal)
        when = sc.iso_utc(time.time())
        c.update(heading_standing=["T1"], heading_bend={"T7": {}},
                 rezero=[{"when": when, "rel": "magnetometer", "imus": {"L3": {"role": "re-zeroed"}}}],
                 align_when_imu={"L3": when})
        app.set_spine_cal(c)
        issues = app._quality_at_start(app.used)
        self.assertEqual(len(issues), 3, issues)
        self.assertIn("T1 heading from the standing posture", issues[0])
        self.assertIn("T7 heading from the forward bend", issues[1])
        self.assertIn("L3 heading from the magnetometer bridge", issues[2])


if __name__ == "__main__":
    unittest.main()
