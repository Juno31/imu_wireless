"""Heading from the forward bend for IMUs whose jig alignment was lost (spinecal.bend_headings, server bend step).

User, 2026-12-11: do not assume that every housing faces the same way on the back. An IMU that restarted between the
jig alignment and the still hold gets its heading from the standing posture first (same yaw as the others); the forward
bend then sets it so its bend axis matches the other IMUs' bend axis, which does not depend on how the housing sits.

Criteria set before the code (synthetic housings on the back, x across the body, twisted about the vertical):
  B1 one IMU lost, its housing twisted 12 deg: standing-posture heading off by ~12 deg (before); after the bend the
     relative orientations to every other IMU are right within 0.01 deg (after).
  B2 the participant turned 20 deg between the still hold and the bend: still within 0.01 deg.
  B3 every IMU lost (Teensy power-up before the still hold), housings twisted -10..+15 deg: relative orientations
     within 0.01 deg after the bend (global heading free).
  B4 a bend that is not a pure flexion (lateral bend of the lost segment, 10 % of its flexion): the error is
     reported, as the documented limit (expected about atan(0.1) = 5.7 deg).
  B5 the lost IMU bends under 15 deg: not changed (failed, reason given), standing heading kept.
  B6 server: still hold with a lost IMU -> heading_standing; forward bend -> heading_bend with the old offset and q0
     kept, heading_standing empty, later error < 0.01 deg; a trial recorded between still hold and bend gets the new
     values (old ones in before_bend_heading); a redone still hold keeps the bend heading.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import recorder  # noqa: E402
import server  # noqa: E402
import spinecal as sc  # noqa: E402
from test_rezero import NAMES, Scene, ang, ax, write_trial  # noqa: E402

FRAC = dict(zip(NAMES, [1.0, 0.9, 0.75, 0.6, 0.5, 0.4]))      # share of the trunk flexion at each segment (T1 most)


def back_scene(twist):
    """Housings as on the back (x across the body), each twisted about the vertical by twist[n] deg."""
    S = Scene()
    S.mount = {n: sc.qmul(ax("z", twist.get(n, 0.0)), ax("x", 90)) for n in NAMES}
    return S


def bend_poses(S, body, peak=70, extra=None, hz=100):
    """A forward bend: 1 s standing, 3 s down to `peak` deg at T1, 1 s held, 3 s up. extra(n, th) -> extra rotation."""
    th = np.concatenate([np.zeros(hz), np.linspace(0, 1, 3 * hz), np.ones(hz), np.linspace(1, 0, 3 * hz)]) * peak
    out = []
    for v in th:
        ex = {n: ax("x", -FRAC[n] * v) for n in NAMES}
        if extra:
            ex = {n: sc.qmul(extra(n, FRAC[n] * v), q) for n, q in ex.items()}
        out.append(S.true(body, ex))
    return out


def rel_err(S, align, restart, pose):
    """Largest error of the relative orientation of any IMU pair, with these offsets, vs the truth."""
    got = {n: sc.qmul(sc.qconj(np.asarray(align[n], float)), q) for n, q in S.raw(pose, restart).items()}
    want = S.aligned(S.raw(pose))
    worst = 0.0
    for i in NAMES:
        for j in NAMES:
            if i < j:
                worst = max(worst, ang(sc.qmul(sc.qconj(want[i]), want[j]), sc.qmul(sc.qconj(got[i]), got[j])))
    return worst


LATER = lambda S: S.true(-25, {"T1": ax("x", -40), "T7": ax("z", 15), "L3": ax("y", 10)})


def run_math(S, restart, lost, body_still=30, body_bend=30, extra=None, peak=70):
    q0 = S.aligned(S.raw(S.true(body_still), restart))               # still hold with the stale (jig) offsets
    st = sc.standing_headings(q0, S.off, lost)
    before = rel_err(S, st["align"], restart, LATER(S))
    poses = bend_poses(S, body_bend, peak=peak, extra=extra)
    t = np.arange(len(poses)) * 0.01
    Q = {n: np.array([sc.qmul(sc.qconj(np.asarray(st["align"][n], float)), S.raw(p, restart)[n]) for p in poses]) for n in NAMES}
    res = sc.bend_headings(t, Q, st["q0"], st["align"], lost)
    after = rel_err(S, res["align"], restart, LATER(S))
    return res, before, after


class TestBendHeadingMaths(unittest.TestCase):
    def test_b1_twisted_housing(self):
        S = back_scene({"T7": 12.0, "L3": -6.0})
        res, before, after = run_math(S, {"T7": 77.0}, ["T7"])
        self.assertGreater(before, 10.0)
        self.assertLess(after, 0.01)
        self.assertTrue(res["ok"], res)
        print(f"B1 T7 lost, housing twisted 12 deg (L3 -6): error before {before:.2f} deg (standing), after the bend {after:.2e} deg; "
              f"T7 heading {res['imus']['T7']['heading_deg']} deg, reference spread {res['reference_spread_deg']} deg")

    def test_b2_turned_between(self):
        S = back_scene({"T7": 12.0})
        res, before, after = run_math(S, {"T7": 77.0}, ["T7"], body_still=30, body_bend=50)
        self.assertLess(after, 0.01)
        print(f"B2 turned 20 deg between still hold and bend: after {after:.2e} deg")

    def test_b3_all_lost(self):
        tw = dict(zip(NAMES, [-10.0, 4.0, 15.0, -3.0, 8.0, 0.0]))
        S = back_scene(tw)
        restart = {n: 40.0 * k - 100 for k, n in enumerate(NAMES)}
        res, before, after = run_math(S, restart, list(NAMES))
        self.assertGreater(before, 10.0)
        self.assertLess(after, 0.01)
        self.assertIsNone(res["reference_spread_deg"])
        print(f"B3 every IMU lost, housings twisted -10..+15 deg: error before {before:.2f} deg, after {after:.2e} deg")

    def test_b4_not_pure_flexion(self):
        S = back_scene({"T7": 12.0})
        side = lambda n, th: ax("y", 0.1 * th) if n == "T7" else np.array([1.0, 0, 0, 0])
        res, before, after = run_math(S, {"T7": 77.0}, ["T7"], extra=side)
        self.assertLess(after, 8.0)
        print(f"B4 lateral bend of T7 = 10 % of its flexion: error after {after:.2f} deg (before {before:.2f}); the limit of the method")

    def test_b5_too_little_bend(self):
        S = back_scene({"S2": 12.0})
        res, before, after = run_math(S, {"S2": 77.0}, ["S2"], peak=30)     # S2 bends 0.4 * 30 = 12 deg
        self.assertIn("S2", res["failed"])
        self.assertEqual(res["imus"], {})
        self.assertFalse(res["ok"])
        self.assertAlmostEqual(after, before, places=6)
        print(f"B5 S2 bent 12 deg: not changed ({res['failed']['S2']})")


class TestBendHeadingServer(unittest.TestCase):
    def setUp(self):
        server.App.AUTO_REZERO_THREAD = False
        self.tmp = tempfile.mkdtemp()
        self.app = server.App(os.path.join(self.tmp, "data"))
        self.app.names = list(NAMES)
        self.app.select_cal({"date": "261211", "subject": "P03"})
        self.d = recorder.subject_dir(self.app.data_dir, "261211", "P03")

    def tearDown(self):
        server.App.AUTO_REZERO_THREAD = True
        self.app.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _trial(self, name, rows, t0, task):
        f = os.path.join(self.d, name)
        write_trial(f, rows, t0)
        recorder.write_json(os.path.join(f, "summary.json"), {})
        recorder.write_json(os.path.join(f, "session.json"), {"task": task})
        os.utime(os.path.join(f, "summary.json"), (t0 + 10, t0 + 10))
        return os.path.relpath(f, self.app.data_dir).replace(os.sep, "/")

    def test_b6_server_flow(self):
        app, S = self.app, back_scene({"T7": 12.0})
        now = time.time()
        os.makedirs(self.d, exist_ok=True)
        recorder.write_json(os.path.join(self.d, "jig_alignment.json"),
                            {"when": sc.iso_utc(now - 900), "imus": {n: {"q_world_offset": [float(v) for v in S.off[n]]} for n in NAMES}})
        app.imu_started.update({n: now - 2000 for n in NAMES})
        app.imu_started["T7"] = now - 800
        restart = {"T7": 77.0}
        out = app.cal_from_recording("still", self._trial("P03_calstill_trial01", [S.raw(S.true(30), restart)] * 500, now - 700, "calstill"))
        self.assertEqual(list(out["result"]["standing"]), ["T7"])
        before = rel_err(S, app.spine_cal["align"], restart, LATER(S))
        mid = os.path.join(self.d, "P03_lifting_trial01")              # recorded between still hold and bend
        write_trial(mid, [S.raw(S.true(10), restart)] * 50, now - 600)
        recorder.write_json(os.path.join(mid, "spine_cal.json"), app.spine_cal)
        old_t7 = list(app.spine_cal["align"]["T7"])
        rel = self._trial("P03_calbend_trial01", [S.raw(p, restart) for p in bend_poses(S, 45)], now - 500, "calbend")
        out = app.cal_from_recording("bend", rel)
        r, cal = out["result"], app.spine_cal
        self.assertEqual(list(r["heading_bend"]), ["T7"])
        self.assertEqual(cal["heading_standing"], [])
        self.assertEqual(cal["heading_bend"]["T7"]["align_before"], old_t7)
        self.assertIsNotNone(cal["B"])
        after = rel_err(S, cal["align"], restart, LATER(S))
        self.assertGreater(before, 10.0)
        self.assertLess(after, 0.01)
        self.assertIn("261211/P03/P03_lifting_trial01", r["trials_fixed"])
        tr = recorder.read_json(os.path.join(mid, "spine_cal.json"))
        self.assertEqual(tr["before_bend_heading"]["T7"]["align"], old_t7)
        self.assertEqual(tr["align"]["T7"], cal["align"]["T7"])
        self.assertEqual(tr["q0"]["T7"], cal["q0"]["T7"])
        # a redone still hold keeps the heading from the bend (T7 counts as re-headed since its restart)
        out = app.cal_from_recording("still", self._trial("P03_calstill_trial02", [S.raw(S.true(40), restart)] * 500, now - 300, "calstill"))
        self.assertEqual(out["result"]["heading_kept"], ["T7"])
        self.assertIn("T7", app.spine_cal["heading_bend"])
        self.assertEqual(app.spine_cal["heading_standing"], [])
        self.assertLess(rel_err(S, app.spine_cal["align"], restart, LATER(S)), 0.01)
        print(f"B6 server: standing error {before:.2f} deg -> after the bend {after:.2e} deg; trials fixed {r['trials_fixed']}; "
              f"kept by the next still hold")


if __name__ == "__main__":
    unittest.main()
