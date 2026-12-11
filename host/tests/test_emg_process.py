"""EMG post-processing after the experiment (emg_process.py). Validation criteria, set before the code (plan
"EMG post-processing pipeline plan", 2026-12-11, numbers V1-V13; the ones that need no real data are tested here):

  E1 (V1)  high-pass: zero-lag gain of the 4th-order 30 Hz Butterworth at 5 / 10 / 30 / 60 / 200 / 450 Hz within
           0.1 dB of the design (|H|^2 of the bilinear Butterworth); a 60 Hz sine comes out with no lag (cross
           correlation peak at 0 samples)
  E2 (V2)  the numpy filter equals scipy.signal.butter + sosfiltfilt within 1e-9 x the signal's RMS (skipped
           without SciPy; SciPy is not a dependency of the GUI)
  E3 (V4)  quality marks: a burst of >= 3 mV is marked from 20 ms before to 150 ms after, labelled "saturation" at
           >= 0.95 x 11 mV and "artefact" below; a zero run of >= 100 ms is marked, one of 50 ms is not; marked samples
           are left out of the envelope
  E4 (V5, V6)  references: each sensor only from its own target tests (an oblique test's larger erector spinae value
           is ignored; an all-zero OB channel in the erector spinae test is not used); MVC = largest 0.5 s RMS of the
           hold; RVC = mean of the trimmed-hold RMS; an RVC not below the MVC is flagged
  E5 (V8)  flexion: two synthetic forward bends are found with phase times within 0.15 s of the design; FRR and ERR
           within 10 % of the values of the noise-free design envelope (amplitude ratios 10 and 15 before the 100 ms
           smoothing at the phase edges)
  E6       shift_s moves EMG sample 0 on the IMU time axis by exactly that time (the V9 check on the real data uses
           it: FRR change < 5 % for 100 ms). The synthetic bends are the worst case for V9 (the EMG steps down
           exactly at the full-flexion edge): there 100 ms changed FRR by about 15 % (measured 2026-12-12), so V9 is
           judged on the real recordings only
  E7 (V10) nothing in a recording changes (SHA-256 of every file before = after); only the three result files are
           new
  E8 (V11) two runs write byte-identical outcome CSVs
  E9       a participant without EMG gives a reason and writes nothing

    python -m unittest tests.test_emg_process          (from host/)
"""
import csv
import glob
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import emg_process as ep  # noqa: E402

try:
    from scipy import signal as sps
except ImportError:
    sps = None

FS = 2000.0


def _write_rec(folder, names, X_mV, t0_pc=1000.0, extra=None):
    """A recording folder as the GUI writes it: EMG.csv (V), emg.json; X_mV [n x c]."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "EMG.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sample", "t_s"] + [n + "_emg" for n in names])
        for i, row in enumerate(X_mV):
            w.writerow([i, f"{i / FS:.4f}"] + [f"{v / 1000.0:.9g}" for v in row])
    ej = {"rates": {"emg_hz": FS}, "files": {"emg": "EMG.csv"},
          "sync": {"emg_t0_window": [t0_pc - 2.0, t0_pc]}}
    with open(os.path.join(folder, "emg.json"), "w") as f:
        json.dump(ej, f)
    for name, obj in (extra or {}).items():
        with open(os.path.join(folder, name), "w") as f:
            json.dump(obj, f)


def _noise(rng, amp, n):
    return rng.standard_normal(n) * amp


def _flexion_trial(folder, rng, n_rep=2):
    """Synthetic forward bends: trunk (T7) inclination 0 -> 80 deg (2 s) -> hold 2 s -> back (2 s), 2 s standing between.
    EMG RMS (mV) by phase, with the module's own phase thresholds (10 % / 90 % of the range): standing 0.02, flexion
    0.2, full flexion 0.02, extension 0.3 -> FRR 10, ERR 15."""
    seg = [("stand", 2.0), ("down", 2.0), ("hold", 2.0), ("up", 2.0)] * n_rep + [("stand", 2.0)]
    t_end = sum(d for _, d in seg)
    t = np.arange(0, t_end, 0.01)                                # IMU at 100 Hz
    ang, design, t_acc = np.zeros_like(t), [], 0.0
    for kind, d in seg:
        m = (t >= t_acc) & (t < t_acc + d)
        u = (t[m] - t_acc) / d
        ang[m] = {"stand": 0 * u, "down": 80 * u, "hold": 80 + 0 * u, "up": 80 * (1 - u)}[kind]
        if kind == "down":
            design.append({"flex0": t_acc + 0.1 * d, "full0": t_acc + 0.9 * d})
        if kind == "up":
            design[-1].update({"full1": t_acc + 0.1 * d, "ext1": t_acc + 0.9 * d})
        t_acc += d
    te = np.arange(int(t_end * FS)) / FS
    ae = np.interp(te, t, ang)
    rising = np.interp(te, t, np.gradient(ang)) > 0
    amp = np.where(ae >= 72, 0.02, np.where(ae >= 8, np.where(rising, 0.2, 0.3), 0.02))
    X = np.stack([_noise(rng, 1.0, len(te)) * amp, _noise(rng, 1.0, len(te)) * amp * 0.5], axis=1)
    _write_rec(folder, ["LES_R", "OB_R"], X, extra={"session.json": {"task": "flexion"}})
    # noise-free envelope of the design (100 ms RMS of the amplitude, np.convolve): the expected FRR / ERR include the
    # smoothing at the phase edges (about -15 % for the 2.4 s full-flexion phase here)
    k = int(0.1 * FS)
    env = np.sqrt(np.convolve(amp ** 2, np.ones(k) / k, mode="same"))
    with open(os.path.join(folder, "imu.csv"), "w", newline="") as f:     # T7 tilts forward about its x axis
        w = csv.writer(f)
        w.writerow(["frame", "t_us", "pc_time_s", "T7_ok", "T7_w", "T7_x", "T7_y", "T7_z", "T12_ok", "T12_w", "T12_x",
                    "T12_y", "T12_z"])
        for i, (tt, a) in enumerate(zip(t, ang)):
            h = math.radians(a) / 2
            w.writerow([i, int(round(tt * 1e6)), f"{1000.0 + tt + 0.005:.6f}", 1, f"{math.cos(h):.6f}",
                        f"{math.sin(h):.6f}", 0, 0, 0, 0, 0, 0, 0])
    ix = lambda tt: int(round(tt * FS))   # noqa: E731
    w1 = int(FS)
    for d in design:
        full = env[ix(d["full0"]):ix(d["full1"])].mean()
        best = lambda a, b: np.convolve(env[ix(a):ix(b)], np.ones(w1) / w1, mode="valid").max()   # noqa: E731
        d["frr"] = best(d["flex0"], d["full0"]) / full
        d["err"] = best(d["full1"], d["ext1"]) / full
    return design


def _rep(subject_dir, name, kind, test, sig_by_ch, hold=(3.0, 8.0), dur=10.0, rng=None):
    """An MVC / RVC rep: EMG starts at PC time 1000, go / relax cues at 1000 + hold."""
    n = int(dur * FS)
    te = np.arange(n) / FS
    on = (te >= hold[0]) & (te < hold[1])
    X = np.stack([np.zeros(n) if a == 0 else rng.standard_normal(n) * np.where(on, a, 0.01)
                  for a in sig_by_ch.values()], axis=1)
    folder = os.path.join(subject_dir, "mvc_rvc", name)
    _write_rec(folder, list(sig_by_ch), X, extra={"mvc.json": {
        "kind": kind, "test": test, "rep": int(name[-2:]),
        "cues": {"go": 1000.0 + hold[0], "relax": 1000.0 + hold[1], "end": 1000.0 + dur}}})
    return folder


def _hashes(root):
    out = {}
    for p in sorted(glob.glob(os.path.join(root, "**", "*"), recursive=True)):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


class Filter(unittest.TestCase):
    def test_e1_gain_and_zero_lag(self):
        sos = ep.butter_hp_sos(4, 30.0, FS)
        for f in (5, 10, 30, 60, 200, 450):
            w = 2 * math.pi * f / FS
            z = complex(math.cos(w), math.sin(w))
            h = 1.0
            for b0, b1, b2, _, a1, a2 in sos:
                h *= (b0 + b1 / z + b2 / z ** 2) / (1 + a1 / z + a2 / z ** 2)
            design = 1.0 / (1.0 + (math.tan(math.pi * 30 / FS) / math.tan(math.pi * f / FS)) ** 8)   # |H|^2
            # forward-backward: amplitude gain = |H|^2
            self.assertAlmostEqual(20 * math.log10(abs(h) ** 2), 20 * math.log10(design), delta=0.1, msg=f"{f} Hz")
        t = np.arange(int(4 * FS)) / FS
        x = np.sin(2 * math.pi * 60 * t)
        y = ep.sosfiltfilt(sos, x)
        mid = slice(int(FS), int(3 * FS))
        lags = range(-10, 11)
        cc = [float(np.dot(x[mid], np.roll(y, -k)[mid])) for k in lags]
        self.assertEqual(list(lags)[int(np.argmax(cc))], 0)

    @unittest.skipIf(sps is None, "SciPy not installed")
    def test_e2_equals_scipy(self):
        rng = np.random.default_rng(1)
        x = np.cumsum(rng.standard_normal(20000)) * 0.01 + rng.standard_normal(20000)
        mine = ep.sosfiltfilt(ep.butter_hp_sos(4, 30.0, FS), x)
        ref = sps.sosfiltfilt(sps.butter(4, 30.0, "high", fs=FS, output="sos"), x)
        self.assertLess(float(np.max(np.abs(mine - ref))), 1e-9 * float(np.sqrt(np.mean(x ** 2))))


class Quality(unittest.TestCase):
    def test_e3_marks(self):
        rng = np.random.default_rng(2)
        n = int(3 * FS)
        x = rng.standard_normal((n, 3)) * 0.05
        x[2000:2200, 0] = 10.6                      # saturation burst, 100 ms
        x[5000:5010, 0] = 4.0                       # artefact, 5 ms
        x[1000:1200, 1] = 0.0                       # 100 ms zeros: marked
        x[4000:4100, 1] = 0.0                       # 50 ms zeros: not marked
        mask, marks = ep.quality(x, FS)
        pre, post = int(0.02 * FS), int(0.15 * FS)
        self.assertEqual([m[:3] for m in marks[0]], [(2000 - pre, 2200 + post, "saturation"),
                                                     (5000 - pre, 5010 + post, "artefact")])
        self.assertAlmostEqual(marks[0][0][3], 10.6, delta=0.05)
        self.assertTrue(mask[2000 - pre:2200 + post, 0].all())
        self.assertFalse(mask[:2000 - pre, 0].any() or mask[2200 + post:5000 - pre, 0].any()
                         or mask[5010 + post:, 0].any())
        self.assertEqual([m[:3] for m in marks[1]], [(1000, 1200, "zeros")])
        self.assertFalse(mask[4000:4100, 1].any())
        self.assertEqual(marks[2], [])
        Y = ep.highpass(x, mask, FS)
        env = ep.moving_rms(Y, mask, FS, 0.1)
        self.assertTrue(np.isnan(env[2100, 0]))                       # all of the window marked
        self.assertLess(float(np.nanmax(env[:, 0])), 0.2)             # the burst does not reach the envelope


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="emgproc_")
        self.subj = os.path.join(self.root, "261207", "S900")
        rng = np.random.default_rng(3)
        self.design = _flexion_trial(os.path.join(self.subj, "S900_flexion_trial01"), rng)
        # erector spinae MVC: LES 0.5 mV, OB channel all zero (E4)
        _rep(self.subj, "S900_mvc-esmf_rep01", "MVC", "esmf", {"LES_R": 0.5, "OB_R": 0}, rng=rng)
        # oblique MVC: OB 0.4 mV, LES 0.8 mV (not a target test for LES: must be ignored)
        _rep(self.subj, "S900_mvc-oblr_rep01", "MVC", "oblr", {"LES_R": 0.8, "OB_R": 0.4}, rng=rng)
        _rep(self.subj, "S900_rvc-esmfrvc_rep01", "RVC", "esmfrvc", {"LES_R": 0.1, "OB_R": 0.05}, rng=rng)
        _rep(self.subj, "S900_rvc-esmfrvc_rep02", "RVC", "esmfrvc", {"LES_R": 0.12, "OB_R": 0.05}, rng=rng)
        _rep(self.subj, "S900_rvc-oblrvc_rep01", "RVC", "oblrvc", {"LES_R": 0.05, "OB_R": 0.5}, rng=rng)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_e4_references(self):
        r = ep.references(self.subj)
        les, ob = r["sensors"]["LES_R"], r["sensors"]["OB_R"]
        self.assertEqual(les["mvc_from"]["test"], "esmf")
        self.assertAlmostEqual(les["mvc_mV"], 0.5, delta=0.5 * 0.08)       # 0.5 s RMS max of noise: a few % high
        self.assertEqual(ob["mvc_from"]["test"], "oblr")
        self.assertAlmostEqual(ob["mvc_mV"], 0.4, delta=0.4 * 0.08)
        self.assertEqual(les["rvc_test"], "esmfrvc")
        self.assertAlmostEqual(les["rvc_mV"], 0.11, delta=0.11 * 0.05)
        self.assertEqual(ob["rvc_test"], "oblrvc")
        self.assertEqual([f["sensor"] for f in r["flags"] if f["flag"] == "rvc_not_below_mvc"], ["OB_R"])
        self.assertTrue(any(x["all_zero"] and x["test"] == "esmf" for x in ob["reps"]))

    def test_e5_e6_flexion(self):
        refs = ep.references(self.subj)
        res = ep.trial_outcomes(os.path.join(self.subj, "S900_flexion_trial01"), refs)
        self.assertEqual(len(res["reps"]), 2)
        self.assertIn("T7", res["phase_signal"])                    # T12 never ran (zero quaternion): not used
        self.assertAlmostEqual(res["t0"], 0.0, delta=0.01)
        for r, d in zip(res["reps"], self.design):
            self.assertAlmostEqual(r["flexion"][0], d["flex0"], delta=0.15)
            self.assertAlmostEqual(r["full"][0], d["full0"], delta=0.15)
            self.assertAlmostEqual(r["full"][1], d["full1"], delta=0.15)
            self.assertAlmostEqual(r["extension"][1], d["ext1"], delta=0.15)
        les = next(c for c in res["channels"] if c["name"] == "LES_R")
        for x, d in zip(les["frr"], self.design):
            self.assertAlmostEqual(x["frr"], d["frr"], delta=0.1 * d["frr"])
            self.assertAlmostEqual(x["err"], d["err"], delta=0.1 * d["err"])
            self.assertGreater(d["frr"], 8.0)
        shifted = ep.trial_outcomes(os.path.join(self.subj, "S900_flexion_trial01"), refs, shift_s=0.1)
        les2 = next(c for c in shifted["channels"] if c["name"] == "LES_R")
        self.assertAlmostEqual(shifted["t0"] - res["t0"], 0.1, places=6)
        self.assertNotEqual(les2["frr_mean"], les["frr_mean"])

    def test_e7_e8_files(self):
        before = _hashes(self.root)
        s = ep.process_subject(self.subj)
        self.assertTrue(s["ok"], s)
        after = _hashes(self.root)
        new = sorted(set(after) - set(before))
        self.assertEqual(new, sorted([os.path.join("261207", "S900", "S900" + ep.OUT_SUFFIX),
                                      os.path.join("261207", "S900", "mvc_rvc", ep.REF_NAME),
                                      os.path.join("261207", "S900", "S900_flexion_trial01", ep.JSON_NAME)]))
        self.assertEqual({k: after[k] for k in before}, before)
        csv_path = os.path.join(self.subj, "S900" + ep.OUT_SUFFIX)
        with open(csv_path, "rb") as f:
            first = f.read()
        ep.process_subject(self.subj)
        with open(csv_path, "rb") as f:
            self.assertEqual(f.read(), first)
        with open(csv_path, newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(list(rows[0].keys()), ep.CSV_COLS)
        self.assertEqual(sum(1 for r in rows if r["phase"] == "full" and r["channel"] == "LES_R"), 2)
        rp = ep.review_payload(os.path.join(self.subj, "S900_flexion_trial01"), 0.005, 100000)
        self.assertEqual(rp["channels"]["LES_R"]["unit"], "% MVC")
        self.assertEqual(len(rp["reps"]), 2)

    def test_e9_no_emg(self):
        d = os.path.join(self.root, "261210", "S901")
        os.makedirs(os.path.join(d, "S901_flexion_trial01"))
        s = ep.process_subject(d)
        self.assertFalse(s["ok"])
        self.assertEqual(os.listdir(d), ["S901_flexion_trial01"])


if __name__ == "__main__":
    unittest.main()
