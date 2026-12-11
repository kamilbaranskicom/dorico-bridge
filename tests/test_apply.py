"""apply: a plan is applied to a copy, read back, and a second run changes nothing."""
import json
import os
import shutil
import tempfile
import unittest

from dorico_bridge import apply as AP

F10 = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures",
                                    "F10-ensemble.dorico"))

PLAN = {
    "breaks": {"Flute": [2], "Violin": {"frame": [3]}},
    "layout_options": {"Flute": {"barNumberLayoutOptions/barNumberFrequency": "kEverySystem"}},
    "page_size": {"Violin": "A4 landscape"},
    "project_info": {"composer": "Test Composer"},
    "marks": {"2": "VERSE 1"},
    "steps": [{"verb": "export.pdf", "note": "check the layout"}],
}


@unittest.skipUnless(os.path.isfile(F10), "needs dorico-file-format fixtures")
class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "Song_k07.dorico")
        shutil.copy(F10, self.src)
        self.prob = os.path.join(self.tmp, "problems")
        os.environ["DORICO_BRIDGE_TEST_PROBLEMS"] = self.prob

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_apply_read_back_and_idempotent(self):
        res = AP.apply(PLAN, self.src, report_problems=False)
        self.assertEqual(res["out"], os.path.join(self.tmp, "Song_k08.dorico"))
        kinds = sorted({i["kind"] for i in res["changed"]})
        self.assertEqual(kinds, ["break", "layout_option", "page_size", "project_info"])
        # no rehearsal mark at bar 2 in the fixture: reported, not invented
        self.assertEqual([i["kind"] for i in res["failed"]], ["mark"])
        self.assertEqual(res["manual"][0]["verb"], "export.pdf")
        again = AP.apply(PLAN, res["out"], report_problems=False)
        self.assertIsNone(again["out"])
        self.assertEqual(again["changed"], [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "Song_k09.dorico")))

    def test_dry_run_and_plan_file(self):
        path = os.path.join(self.tmp, "plan.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"breaks": {"Flute": [2]}}, f)
        res = AP.apply(path, self.src, dry_run=True)
        self.assertEqual(len(res["changed"]), 1)
        self.assertIsNone(res["out"])

    def test_next_version(self):
        self.assertEqual(AP.next_version("/a/X_k09.dorico"), "/a/X_k10.dorico")
        self.assertEqual(AP.next_version("/a/X.dorico"), "/a/X_k01.dorico")
