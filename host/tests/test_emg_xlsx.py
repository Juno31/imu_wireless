"""Excel copy of the EMG file with the "Raw EMG Signals" chart (emg_xlsx.py). Validation criteria, set before the code
(2026-12-11):

  X1  workbook: <emg>.xlsx next to <emg>.csv; one worksheet named like the file (emg_raw_resampled); a name longer
      than Excel's 31 characters is cut to 31
  X2  data: header and every row of the CSV, value for value (numbers as numbers); the CSV is not changed
  X3  chart: exactly one chart, on that worksheet; scatterChart with scatterStyle lineMarker; every series has marker
      symbol none and smooth 0 (Excel's "Scatter with Straight Lines"); title "Raw EMG Signals"; one series per
      <name>_emg column, named from the header cell, x = t_s, y = that column, over all rows; openpyxl reads it back
  X4  t_s empty (no sample rate known): x = the sample column
  X5  more rows than a worksheet holds: no .xlsx (and no half-written file), a reason instead
  X6  end to end: a recording with the simulated Trigno writes <emg>.xlsx next to <emg>.csv after Stop, without
      holding Stop up; the log names it
  X7  command line: a data folder gets an .xlsx for each recording's EMG file (from emg.json), existing ones are kept

    python -m unittest tests.test_emg_xlsx          (from host/)
"""
import csv
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stdout

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import emg_xlsx  # noqa: E402

try:
    import openpyxl  # noqa: F401  (only for the read-back check; the writer does not need it)
except ImportError:
    openpyxl = None


def make_csv(path, n=3000, names=("LES_R", "LES_L", "MF_R", "MF_L", "OB_R", "OB_L"), fs=2000.0, seed=1):
    rnd = random.Random(seed)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sample", "t_s"] + [f"{x}_emg" for x in names])
        for k in range(n):
            w.writerow([k, f"{k / fs:.6f}" if fs else ""] + [repr(rnd.gauss(0, 1e-4)) for _ in names])


class Writer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="emg_xlsx_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def chart_xml(self, x):
        with zipfile.ZipFile(x) as z:
            charts = [n for n in z.namelist() if n.startswith("xl/charts/")]
            self.assertEqual(charts, ["xl/charts/chart1.xml"])
            return z.read(charts[0]).decode()

    def test_workbook_data_and_chart(self):
        """X1 X2 X3"""
        c = os.path.join(self.tmp, "emg_raw_resampled.csv")
        make_csv(c)
        before = open(c, "rb").read()
        r = emg_xlsx.write(c)
        x = os.path.join(self.tmp, "emg_raw_resampled.xlsx")
        self.assertTrue(r["ok"], r)
        self.assertTrue(os.path.isfile(x))
        self.assertEqual(open(c, "rb").read(), before, "the CSV is not changed")
        self.assertEqual((r["rows"], r["series"]), (3000, 6))
        cx = self.chart_xml(x)
        self.assertIn('<c:scatterStyle val="lineMarker"/>', cx)
        self.assertEqual(cx.count("<c:ser>"), 6)
        self.assertEqual(cx.count('<c:marker><c:symbol val="none"/></c:marker>'), 6)
        self.assertEqual(cx.count('<c:smooth val="0"/>'), 6)
        self.assertIn("<a:t>Raw EMG Signals</a:t>", cx)
        self.assertEqual(re.findall(r"<c:xVal><c:numRef><c:f>([^<]+)</c:f>", cx),
                         ["'emg_raw_resampled'!$B$2:$B$3001"] * 6)
        self.assertEqual(re.findall(r"<c:yVal><c:numRef><c:f>([^<]+)</c:f>", cx),
                         [f"'emg_raw_resampled'!${L}$2:${L}$3001" for L in "CDEFGH"])
        if openpyxl is None:
            self.skipTest("openpyxl not installed: read-back not checked")
        wb = openpyxl.load_workbook(x)
        self.assertEqual(wb.sheetnames, ["emg_raw_resampled"])
        ws = wb["emg_raw_resampled"]
        self.assertEqual(len(ws._charts), 1)
        ch = ws._charts[0]
        self.assertEqual(type(ch).__name__, "ScatterChart")
        self.assertEqual(ch.scatterStyle, "lineMarker")
        self.assertEqual("".join(r.t for p in ch.title.tx.rich.p for r in (p.r or [])), "Raw EMG Signals")
        self.assertEqual([s.tx.strRef.f for s in ch.series], [f"'emg_raw_resampled'!${L}$1" for L in "CDEFGH"])
        self.assertTrue(all(s.marker.symbol in (None, "none") and not s.smooth for s in ch.series))
        with open(c, newline="") as f:
            rows = list(csv.reader(f))
        got = list(ws.iter_rows(values_only=True))
        self.assertEqual(len(got), len(rows))
        self.assertEqual(list(got[0]), rows[0])
        for a, b in zip(rows[1:], got[1:]):
            self.assertEqual([float(v) for v in a], list(b))

    def test_long_name_cut_to_31(self):
        """X1"""
        c = os.path.join(self.tmp, "S001_flexion_trial01_emg_raw_resampled.csv")
        make_csv(c, n=10)
        r = emg_xlsx.write(c)
        self.assertEqual(r["sheet"], "S001_flexion_trial01_emg_raw_re")
        self.assertEqual(len(r["sheet"]), 31)
        self.assertIn("'S001_flexion_trial01_emg_raw_re'!$B$2:$B$11",
                      self.chart_xml(os.path.join(self.tmp, "S001_flexion_trial01_emg_raw_resampled.xlsx")))

    def test_no_time_column_uses_sample(self):
        """X4"""
        c = os.path.join(self.tmp, "emg.csv")
        make_csv(c, n=20, names=("ESL", "ESR"), fs=None)
        self.assertTrue(emg_xlsx.write(c)["ok"])
        cx = self.chart_xml(os.path.join(self.tmp, "emg.xlsx"))
        self.assertEqual(re.findall(r"<c:xVal><c:numRef><c:f>([^<]+)</c:f>", cx), ["'emg'!$A$2:$A$21"] * 2)

    def test_too_many_rows(self):
        """X5"""
        c = os.path.join(self.tmp, "emg.csv")
        make_csv(c, n=50, names=("ESL",))
        old = emg_xlsx.MAX_ROWS
        emg_xlsx.MAX_ROWS = 50                          # 51 lines with the header: one too many
        try:
            r = emg_xlsx.write(c)
        finally:
            emg_xlsx.MAX_ROWS = old
        self.assertFalse(r["ok"])
        self.assertIn("more than an Excel worksheet holds", r["skipped"])
        self.assertEqual(sorted(os.listdir(self.tmp)), ["emg.csv"])

    def test_command_line(self):
        """X7"""
        for t in ("a_trial01", "a_trial02"):
            d = os.path.join(self.tmp, "261211", "A", t)
            os.makedirs(d)
            make_csv(os.path.join(d, "emg_raw_resampled.csv"), n=30)
            json.dump({"files": {"emg": "emg_raw_resampled.csv"}}, open(os.path.join(d, "emg.json"), "w"))
        x1 = os.path.join(self.tmp, "261211", "A", "a_trial01", "emg_raw_resampled.xlsx")
        open(x1, "w").write("keep")
        out = io.StringIO()
        with redirect_stdout(out):
            emg_xlsx.main([self.tmp])
        self.assertEqual(open(x1).read(), "keep", "an existing .xlsx is kept without --force")
        self.assertTrue(os.path.isfile(x1.replace("trial01", "trial02")))
        with redirect_stdout(out):
            emg_xlsx.main([self.tmp, "--force"])
        self.assertTrue(zipfile.is_zipfile(x1))


class EndToEnd(unittest.TestCase):
    """X6, with the simulated Trigno SDK and the fake board of test_delsys."""

    def test_recording_writes_xlsx(self):
        import test_delsys
        t = test_delsys.EmgWithRecordings("test_order_events_data_sync")
        t.setUp()
        try:
            t.use_sim()
            t.app.emg.set_cfg({"file_name": "emg_raw_resampled"})
            t0 = time.time()
            d, _ = t.record(secs=0.4)
            self.assertLess(time.time() - t0, 10)
            x = os.path.join(d, "emg_raw_resampled.xlsx")
            end = time.time() + 10
            while not os.path.isfile(x) and time.time() < end:
                time.sleep(0.05)
            self.assertTrue(os.path.isfile(x), os.listdir(d))
            with open(os.path.join(d, "emg_raw_resampled.csv"), newline="") as f:
                rows = list(csv.reader(f))
            n = len(rows) - 1
            with zipfile.ZipFile(x) as z:
                cx = z.read("xl/charts/chart1.xml").decode()
            self.assertEqual(cx.count("<c:ser>"), sum(h.endswith("_emg") for h in rows[0]))
            self.assertGreater(n, 100)
            self.assertIn(f"'emg_raw_resampled'!$B$2:$B${n + 1}", cx)
            time.sleep(0.2)                                  # the log line follows the rename
            self.assertTrue(any("emg_raw_resampled.xlsx" in e["text"] for _s, e in t.app.logbuf))
        finally:
            t.tearDown()


if __name__ == "__main__":
    unittest.main()
