"""Step 2 participants list: rows sorted by Subject ID, lowest number first (asked by the user 2026-12-11).

Pass criteria, set before the change:
  O1  subject_order: S2 < S015 < S016 < S100 < S998 < S999 < S1000 (by number, not by text), case ignored in the
      letters, IDs without a digit (MAGTEST, abc) after all numbered IDs, alphabetically.
  O2  list_participants returns the rows of participants.xlsx and the recorded-but-unregistered subjects in that
      order, whatever their last session date (the old order was newest session first).
"""
import os
import shutil
import sys
import tempfile
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import participants  # noqa: E402


class SubjectOrder(unittest.TestCase):
    def test_o1_key(self):
        ids = ["MAGTEST", "S999", "s100", "abc", "S015", "S1000", "S2", "S998", "S016"]
        self.assertEqual(sorted(ids, key=participants.subject_order),
                         ["S2", "S015", "S016", "s100", "S998", "S999", "S1000", "abc", "MAGTEST"])

    def test_o2_list(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        # saved in step 2 on different days: the newest session (S999) used to come first
        for subj, date in (("S016", "2026-12-01"), ("S999", "2026-12-11"), ("MAGTEST", "2026-12-10"), ("S015", "2026-11-30")):
            self.assertIsNone(participants.upsert(root, subj, {"name": ""}, date))
        # recorded but never saved in step 2
        os.makedirs(os.path.join(root, "261209", "S998", "S998_static_trial01"))
        with open(os.path.join(root, "261209", "S998", "S998_static_trial01", "summary.json"), "w") as f:
            f.write("{}")
        order = [d["subject"] for d in participants.list_participants(root)["items"]]
        self.assertEqual(order, ["S015", "S016", "S998", "S999", "MAGTEST"])


if __name__ == "__main__":
    unittest.main()
