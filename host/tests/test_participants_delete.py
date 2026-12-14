"""Step 2: delete a participant, Subject IDs S + 3 digits, next ID given automatically (asked by the user 2026-12-14).

Pass criteria, set before the change:
  D1  valid_subject_id: S021 yes; S21, s021, S0210, sub01, MAGTEST no. normalize_subject_id: "s21", "21", " S0021 " ->
      S021; text that is not a number (MAGTEST) is returned unchanged.
  D2  next_subject_id: highest S### below S900 + 1 (S015, S021, S999, MAGTEST, sub01 -> S022); nothing -> S001; only test
      IDs (S999) -> S001; S899 taken -> None (no free ID).
  D3  participant_data counts recordings by kind over every session day (task trials, sensor calibration, camera / jig
      calibration, MVC / RVC repetitions), files and bytes, and whether the row is in participants.xlsx.
  D4  delete_participant moves every data/<date>/<subject>/ to data/_deleted/<time>_<subject>/<date>/<subject>/ with the
      files unchanged, removes the row from participants.xlsx, writes deleted.json with the row and the counts, leaves
      other participants untouched; list_participants no longer has the subject.
  D5  keep_shared=True leaves the camera / jig calibration recordings in place and moves the rest; the subject is then
      no longer in the participants list (a folder of camera / jig calibrations only is not a participant).
  D6  All or nothing: when the sheet cannot be written (open in Excel), every folder is moved back and the row stays.
  D7  An unsafe Subject ID (path parts) is refused.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import participants  # noqa: E402


def _trial(root, day, subj, task, n, size=10):
    d = os.path.join(root, day, subj, f"{subj}_{task}_trial{n:02d}")
    os.makedirs(d)
    with open(os.path.join(d, "summary.json"), "w") as f:
        f.write("{}")
    with open(os.path.join(d, "imu.csv"), "w") as f:
        f.write("x" * size)
    return d


def _tree(root):
    for subj in ("S999", "S998"):
        assert participants.upsert(root, subj, {"name": ""}, "2026-12-13") is None
    _trial(root, "261213", "S999", "frt", 1)
    _trial(root, "261213", "S999", "frt", 2)
    _trial(root, "261213", "S999", "calstill", 1)
    _trial(root, "261213", "S999", "camcal", 1)
    _trial(root, "261214", "S999", "lift", 1)
    for rep in ("es_rep01", "es_rep02"):
        os.makedirs(os.path.join(root, "261213", "S999", "mvc_rvc", rep))
        with open(os.path.join(root, "261213", "S999", "mvc_rvc", rep, "mvc.json"), "w") as f:
            f.write("{}")
    _trial(root, "261213", "S998", "frt", 1)


class SubjectIds(unittest.TestCase):
    def test_d1_format(self):
        self.assertTrue(participants.valid_subject_id("S021"))
        for bad in ("S21", "s021", "S0210", "sub01", "MAGTEST", "", None):
            self.assertFalse(participants.valid_subject_id(bad), bad)
        for t in ("s21", "21", " S0021 ", "S021"):
            self.assertEqual(participants.normalize_subject_id(t), "S021", t)
        self.assertEqual(participants.normalize_subject_id("MAGTEST"), "MAGTEST")

    def test_d2_next(self):
        it = lambda *ids: [{"subject": i} for i in ids]  # noqa: E731
        self.assertEqual(participants.next_subject_id(it("S015", "S021", "S999", "MAGTEST", "sub01")), "S022")
        self.assertEqual(participants.next_subject_id([]), "S001")
        self.assertEqual(participants.next_subject_id(it("S999", "S998")), "S001")
        self.assertIsNone(participants.next_subject_id(it("S899")))


class Delete(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        _tree(self.root)

    def test_d3_counts(self):
        j = participants.participant_data(self.root, "S999")
        self.assertEqual((j["recordings"], j["tasks"], j["calibration"], j["shared"], j["mvc"]), (5, 3, 1, 1, 2))
        self.assertEqual([d["date"] for d in j["days"]], ["2026-12-13", "2026-12-14"])
        self.assertEqual(j["files"], 5 * 2 + 2)
        self.assertEqual(j["bytes"], 5 * (2 + 10) + 2 * 2)
        self.assertTrue(j["in_sheet"])

    def test_d4_delete_all(self):
        out = participants.delete_participant(self.root, "S999", keep_shared=False)
        trash = os.path.join(self.root, out["trash"])
        self.assertTrue(out["trash"].startswith("_deleted/") and out["trash"].endswith("_S999"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "261213", "S999")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "261214", "S999")))
        with open(os.path.join(trash, "261213", "S999", "S999_frt_trial01", "imu.csv")) as f:
            self.assertEqual(f.read(), "x" * 10)
        self.assertTrue(os.path.isfile(os.path.join(trash, "261214", "S999", "S999_lift_trial01", "summary.json")))
        with open(os.path.join(trash, "deleted.json")) as f:
            rec = json.load(f)
        self.assertEqual(rec["participants_xlsx_row"]["Subject ID"], "S999")
        self.assertEqual(rec["counts"]["recordings"], 5)
        ids = [d["subject"] for d in participants.list_participants(self.root)["items"]]
        self.assertEqual(ids, ["S998"])
        self.assertTrue(os.path.isfile(os.path.join(self.root, "261213", "S998", "S998_frt_trial01", "summary.json")))

    def test_d5_keep_shared(self):
        out = participants.delete_participant(self.root, "S999", keep_shared=True)
        self.assertEqual(out["kept"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root, "261213", "S999", "S999_camcal_trial01", "summary.json")))
        self.assertEqual(os.listdir(os.path.join(self.root, "261213", "S999")), ["S999_camcal_trial01"])
        trash = os.path.join(self.root, out["trash"], "261213", "S999")
        self.assertEqual(sorted(os.listdir(trash)), ["S999_calstill_trial01", "S999_frt_trial01", "S999_frt_trial02", "mvc_rvc"])
        self.assertEqual([d["subject"] for d in participants.list_participants(self.root)["items"]], ["S998"])

    def test_d6_rollback(self):
        before = sorted(os.path.relpath(os.path.join(b, f), self.root) for b, _d, fs in os.walk(self.root) for f in fs)
        with mock.patch.object(participants, "write_xlsx", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                participants.delete_participant(self.root, "S999", keep_shared=False)
        after = sorted(os.path.relpath(os.path.join(b, f), self.root) for b, _d, fs in os.walk(self.root) for f in fs)
        self.assertEqual(after, before)
        self.assertFalse(os.listdir(os.path.join(self.root, "_deleted")) if os.path.isdir(os.path.join(self.root, "_deleted")) else [])
        self.assertIn("S999", [d["subject"] for d in participants.list_participants(self.root)["items"]])

    def test_d7_unsafe(self):
        for bad in ("../S999", "S999/..", "", "a b"):
            with self.assertRaises(ValueError):
                participants.participant_data(self.root, bad)
            with self.assertRaises(ValueError):
                participants.delete_participant(self.root, bad)


if __name__ == "__main__":
    unittest.main()
