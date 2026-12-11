"""Kept calibration set and individual standing posture (host/posture_set.py, server.App._posture_set_update).

Criteria set before the code (2026-12-11):
  P1 posture maths: for random sensor worlds (headings), a random common jig orientation J, a random body heading and
     random per-IMU standing postures P_n, the pair angles equal intrinsic X-Y-Z of P_up * conj(P_lo) in the body frame
     within the 3-decimal rounding of the file (the mounting J and the IMU worlds cancel); pure sagittal postures give flexion = a_up - a_lo,
     kyphosis = a_T1 - a_T12, lordosis = a_S2 - a_T12.
  P2 parity: kyphosis / lordosis equal spine_export.compute's kyphosis_deg / lordosis_deg for a frame in the still-hold
     posture (the per-trial export) within the 3-decimal rounding.
  P3 server flow: jig -> still hold -> forward bend from saved recordings with no restart: posture_set.json "current"
     valid, static/ holds copies of both trial folders, the jig capture, calibration_set.json and static_posture.csv.
     A later still hold with an IMU restarted between the jig and it and its bend: not kept, current unchanged,
     candidate names the IMU. A new jig + still + bend that passes: NOT kept either (user 2026-12-12: the first
     complete set stays), noted in "later_valid"; static/ unchanged and no second static folder.
  P4 an IMU restart during the forward-bend recording (events.csv row): not kept.
  P5 a jig capture that failed its check (ok false): not kept.
  P6 a re-zero after the still hold (align changes, q0 same) does not change the judged still hold, the kept set or
     the spine_cal.json copy in static/.
  P7 imu.csv of the recordings is not changed.
  P8 (2026-12-12, user: pods taken as placed well) the jig check is "did not move" only: tilt vs ref does not fail it.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

import numpy as np

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import posture_set as ps  # noqa: E402
import recorder  # noqa: E402
import server  # noqa: E402
import spine_export as se  # noqa: E402
import spinecal as sc  # noqa: E402
import csv  # noqa: E402

NAMES = ["T1", "T7", "T12", "L3", "L5", "S2"]


def ax(axis, deg):
    h = np.radians(deg) / 2
    v = np.zeros(4); v[0] = np.cos(h); v["xyz".index(axis) + 1] = np.sin(h)
    return v


def chain(*qs):
    out = np.array([1.0, 0, 0, 0])
    for q in qs:
        out = sc.qmul(out, q)
    return out


def write_trial(folder, rows_q, t_start):            # as tests/test_rezero.py
    os.makedirs(folder, exist_ok=True)
    head = ["frame", "t_us", "pc_time_s"] + [f"{n}_{c}" for n in NAMES for c in ("ok", "fresh", "w", "x", "y", "z")]
    with open(os.path.join(folder, "imu.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        for i, q in enumerate(rows_q):
            w.writerow([i, i * 10000, f"{t_start + i * 0.01:.4f}"] + [v for n in NAMES for v in [1, 1, *[f"{x:.7f}" for x in q[n]]]])

rng = np.random.default_rng(11)


def rand_q():
    q = rng.normal(size=4)
    return q / np.linalg.norm(q)


def small(deg):
    v = rng.normal(size=3)
    v = v / np.linalg.norm(v) * np.radians(deg * rng.uniform(0.2, 1))
    return np.r_[np.cos(np.linalg.norm(v) / 2), np.sin(np.linalg.norm(v) / 2) * v / np.linalg.norm(v)]


class Body:
    """q_true[n] = Rz(yaw) * extra * P_n * J (world); IMU n reports W_n * q_true; jig: every IMU at J."""

    def __init__(self, sag=None, yaw=0.0, rand=False):
        self.J = rand_q()
        self.W = {n: ax("z", rng.uniform(-180, 180)) for n in NAMES}
        self.yaw = yaw
        sag = sag or dict(zip(NAMES, [30.0, 18.0, 2.0, -10.0, -22.0, -35.0]))
        self.P = {n: small(12) if rand else ax("x", sag[n]) for n in NAMES}
        self.off = {n: chain(self.W[n], sc.qconj(self.W["T1"])) for n in NAMES}

    def raw(self, extra=None, restart=None):
        extra, restart = extra or {}, restart or {}
        return {n: chain(ax("z", restart.get(n, 0.0)), self.W[n], ax("z", self.yaw), extra.get(n, [1, 0, 0, 0]), self.P[n], self.J)
                for n in NAMES}

    def jig(self, when, ok=True):
        return {"when": when, "ok": ok, "reference": "T1", "seconds": 5,
                "imus": {n: {"q_world_offset": [round(float(v), 6) for v in self.off[n]], "q_mean": list(self.W[n])} for n in NAMES}}


def euler_body(q):
    return se.euler_xyz(np.asarray(q, float))


class TestPostureMaths(unittest.TestCase):
    def test_p1_random(self):
        worst = 0.0
        for _ in range(20):
            b = Body(rand=True, yaw=rng.uniform(-180, 180))
            q0 = {n: sc.qmul(sc.qconj(b.off[n]), b.raw()[n]) for n in NAMES}
            B = chain(b.W["T1"], ax("z", b.yaw))       # body axes in the aligned (reference IMU's) world
            po = ps.posture({n: list(q0[n]) for n in NAMES}, list(B))
            for r in po["pairs"]:
                want = euler_body(sc.qmul(b.P[r["up"]], sc.qconj(b.P[r["lo"]])))
                worst = max(worst, np.abs(np.array([r["flex_deg"], r["lat_deg"], r["axial_deg"]]) - want).max())
        self.assertLess(worst, 2e-3)          # values are rounded to 3 decimals in the file
        print(f"P1 random postures: largest difference {worst:.1e} deg (3-decimal rounding)")

    def test_p1_sagittal(self):
        b = Body(yaw=40.0)
        q0 = {n: list(sc.qmul(sc.qconj(b.off[n]), b.raw()[n])) for n in NAMES}
        po = ps.posture(q0, list(chain(b.W["T1"], ax("z", 40.0))))
        flex = {r["up"] + "-" + r["lo"]: r["flex_deg"] for r in po["pairs"]}
        self.assertAlmostEqual(flex["T1-T7"], 12.0, places=2)
        self.assertAlmostEqual(flex["L5-S2"], 13.0, places=2)
        self.assertAlmostEqual(po["kyphosis_deg"], 28.0, places=2)
        self.assertAlmostEqual(po["lordosis_deg"], -37.0 + 0.0, places=2)  # a_S2 - a_T12 = -35 - 2
        print(f"P1 sagittal: pairs {flex}, kyphosis {po['kyphosis_deg']}, lordosis {po['lordosis_deg']}")

    def test_p2_parity_with_export(self):
        b = Body(rand=True, yaw=-70.0)
        raw = b.raw()
        q0 = {n: list(sc.qmul(sc.qconj(b.off[n]), raw[n])) for n in NAMES}
        B = list(chain(b.W["T1"], ax("z", -70.0)))
        po = ps.posture(q0, B)
        cal = {"q0": q0, "B": B, "align": {n: list(b.off[n]) for n in NAMES}, "map": {n: n for n in NAMES}}
        Q = {n: np.array([raw[n]]) for n in NAMES}
        _, cols, _ = se.compute(np.array([0]), np.array([0.0]), NAMES, Q, cal)
        d1 = abs(cols["kyphosis_deg"][0] - po["kyphosis_deg"])
        d2 = abs(cols["lordosis_deg"][0] - po["lordosis_deg"])
        self.assertLess(max(d1, d2), 1e-3 / 2 + 1e-9)
        print(f"P2 parity with spine_export: kyphosis {d1:.1e}, lordosis {d2:.1e} deg (3-decimal rounding)")


def md5(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


class TestJigOk(unittest.TestCase):
    def test_p8_tilt_not_checked(self):
        """P8 (2026-12-12): a capture with tilt vs ref 6.9 deg and no movement passes, also one saved with ok=false by the
        old rule; a capture where an IMU moved 1.6 deg fails; an old file without per-IMU values keeps its ok."""
        still = {"T1": {"still_max_deg": 0.4, "tilt_to_ref_deg": 0}, "S2": {"still_max_deg": 0.9, "tilt_to_ref_deg": 6.9}}
        self.assertTrue(ps.jig_ok({"when": "x", "ok": False, "imus": still}))
        self.assertFalse(ps.jig_ok({"when": "x", "ok": True, "imus": dict(still, T7={"still_max_deg": 1.6})}))
        self.assertFalse(ps.jig_ok({"when": "x", "ok": False, "imus": {"T1": {}}}))
        self.assertFalse(ps.jig_ok({}))


class TestPostureServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = server.App(os.path.join(self.tmp, "data"))
        self.app.names = list(NAMES)
        self.app.select_cal({"date": "261211", "subject": "P01"})
        self.d = recorder.subject_dir(self.app.data_dir, "261211", "P01")
        os.makedirs(self.d, exist_ok=True)
        self.n = 0

    def tearDown(self):
        self.app.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def jig(self, b, t, ok=True):
        j = b.jig(sc.iso_utc(t), ok)
        j["capture_file"] = f"jig_captures/jig_{int(t)}.json"
        os.makedirs(os.path.join(self.d, "jig_captures"), exist_ok=True)
        recorder.write_json(os.path.join(self.d, j["capture_file"]), dict(j, samples={n: [list(b.off[n])] for n in NAMES}))
        recorder.write_json(os.path.join(self.d, "jig_alignment.json"), j)

    def rec(self, task, rows, t, restart_ev=None):
        self.n += 1
        f = os.path.join(self.d, f"P01_{task}_trial{self.n:02d}")
        write_trial(f, rows, t)
        recorder.write_json(os.path.join(f, "summary.json"), {"frames": len(rows)})
        recorder.write_json(os.path.join(f, "spine_cal.json"), self.app.spine_cal or {})   # copied in at the start
        os.utime(os.path.join(f, "summary.json"), (t + len(rows) * 0.01, t + len(rows) * 0.01))
        with open(os.path.join(f, "events.csv"), "w", encoding="utf-8") as e:
            e.write("pc_time_s,frame,t_us,kind,text\n")
            if restart_ev:
                e.write(f"{t + 1:.4f},100,1000000,imu_restart,\"{restart_ev} restarted, new heading (boot; reset: none; 30 ms)\"\n")
        return os.path.relpath(f, self.app.data_dir).replace(os.sep, "/")   # as the GUI sends it

    def still_bend(self, b, t, restart=None, bend_ev=None):
        rs = self.rec("calstill", [b.raw(restart=restart)] * 500, t)
        self.app.cal_from_recording("still", rs)
        rows = [b.raw({n: ax("x", 50 * np.sin(np.pi * i / 300)) for n in NAMES}, restart) for i in range(300)]
        rb = self.rec("calbend", rows, t + 30, bend_ev)
        self.app.cal_from_recording("bend", rb)
        return rs, rb

    def doc(self):
        return recorder.read_json(os.path.join(self.d, "posture_set.json"))

    def test_p3_to_p7(self):
        app, now = self.app, time.time()
        b = Body(yaw=25.0)
        self.jig(b, now - 3000)
        rs, rb = self.still_bend(b, now - 2900)
        doc = self.doc()
        cur = doc["current"]
        self.assertTrue(cur and cur["valid"], doc["candidate"]["checks"])
        self.assertEqual((cur["still"]["rel"], cur["bend"]["rel"]), (rs.replace(os.sep, "/"), rb.replace(os.sep, "/")))
        self.assertAlmostEqual(cur["posture"]["kyphosis_deg"], 28.0, places=1)
        st = os.path.join(self.d, "static")
        self.assertEqual(cur["static_dir"], "static")
        for f in ("static_posture.csv", "calibration_set.json", "jig_alignment.json", "jig_capture.json",
                  os.path.basename(rs) + "/imu.csv", os.path.basename(rb) + "/imu.csv", os.path.basename(rb) + "/spine_cal.json"):
            self.assertTrue(os.path.isfile(os.path.join(st, f)), f)
        self.assertEqual(md5(os.path.join(st, os.path.basename(rs), "imu.csv")), md5(os.path.join(self.app.data_dir, rs, "imu.csv")))
        static_md5 = {f: md5(os.path.join(r, f)) for r, _, fs in os.walk(st) for f in fs}
        imu_md5 = md5(os.path.join(app.data_dir, rs, "imu.csv"))
        kept = cur["kept"]
        print(f"P3 valid set kept: kyphosis {cur['posture']['kyphosis_deg']}, lordosis {cur['posture']['lordosis_deg']}")

        # P6 a re-zero after the still hold changes align, not the kept set
        cal = dict(app.spine_cal)
        cal["align"] = dict(cal["align"], T7=list(sc.qmul(ax("z", 3), np.asarray(cal["align"]["T7"]))))
        cal["align_when_imu"] = {"T7": sc.iso_utc(now - 2860)}
        old_align = dict(app.spine_cal["align"])
        app.set_spine_cal(cal)
        app.imu_started["T7"] = now - 2880                      # restarted after the still hold, before the bend recording
        fixed = app._rezero_trials(cal, old_align, ["T7"])
        self.assertIn(rb, fixed)                                # the original bend trial gets the new offset ...
        self.assertFalse([f for f in fixed if "/static" in f.replace(os.sep, "/")], fixed)   # ... its static/ copy not
        self.assertEqual({f: md5(os.path.join(r, f)) for r, _, fs in os.walk(st) for f in fs}, static_md5)
        self.assertEqual(self.doc()["current"]["kept"], kept)
        self.assertEqual(self.doc()["candidate"]["still"]["heading_from"]["T7"], "jig")

        # P3b: T7 restarted between the jig and a new still hold -> heading from the standing posture -> not kept
        time.sleep(1.1)
        app.imu_started["T7"] = now - 2000
        self.still_bend(b, now - 1900, restart={"T7": 70.0})
        doc = self.doc()
        self.assertEqual(doc["current"]["kept"], kept)
        self.assertFalse(doc["candidate"]["valid"])
        bad = [c for c in doc["candidate"]["checks"] if not c["ok"]]
        self.assertEqual([c["key"] for c in bad], ["heading_jig"])
        self.assertIn("T7", bad[0]["text"])
        print("P3b restart between jig and still hold: not kept:", bad[0]["text"])

        # P3c new jig + still + bend that passes: noted, NOT kept (the first complete set stays)
        time.sleep(1.1)
        b2 = Body(yaw=-60.0)
        self.jig(b2, now - 1500)
        self.still_bend(b2, now - 1400)
        doc = self.doc()
        self.assertEqual(doc["current"]["kept"], kept)
        self.assertTrue(doc["candidate"]["valid"])
        self.assertFalse(doc["candidate"]["is_kept"])
        self.assertEqual(len(doc["later_valid"]), 1)
        self.assertEqual([x for x in os.listdir(self.d) if x.startswith("static")], ["static"])
        self.assertEqual({f: md5(os.path.join(r, f)) for r, _, fs in os.walk(st) for f in fs}, static_md5)
        print("P3c later valid set noted, not kept; static/ unchanged")
        kept2 = kept

        # P4 restart during the bend recording
        time.sleep(1.1)
        self.still_bend(b2, now - 1000, bend_ev="L3")
        doc = self.doc()
        self.assertEqual(doc["current"]["kept"], kept2)
        self.assertEqual([c["key"] for c in doc["candidate"]["checks"] if not c["ok"]], ["bend_no_restart"])

        # P5 failed jig check
        time.sleep(1.1)
        b3 = Body()
        self.jig(b3, now - 800, ok=False)
        self.still_bend(b3, now - 700)
        doc = self.doc()
        self.assertEqual(doc["current"]["kept"], kept2)
        self.assertEqual([c["key"] for c in doc["candidate"]["checks"] if not c["ok"]], ["jig_ok"])

        # P7 recordings untouched; GUI summary carries the kept set
        self.assertEqual(md5(os.path.join(app.data_dir, rs, "imu.csv")), imu_md5)
        info = app.cal_info()["posture_set"]
        self.assertEqual(info["current"]["kept"], kept2)
        self.assertEqual(info["later_valid"], 1)
        self.assertEqual(info["current"]["static_dir"], "static")
        print("P4 / P5 not kept; P7 imu.csv unchanged; GUI summary", {k: info["current"][k] for k in ("still", "bend")})


if __name__ == "__main__":
    unittest.main()
