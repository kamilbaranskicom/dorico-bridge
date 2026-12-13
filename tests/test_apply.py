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
    "barlines": {"2": "double", "3": "thick"},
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
        self.assertEqual(kinds, ["barline", "break", "layout_option", "mark", "page_size", "project_info"])
        self.assertEqual(res["failed"], [])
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


@unittest.skipUnless(os.path.isfile(F10), "needs dorico-file-format fixtures")
class MarksAndBarlines(unittest.TestCase):
    def test_add_mark_and_barlines_then_change(self):
        from dorico_bridge import edit as ED
        from dorico_bridge.model import Project
        tmp = tempfile.mkdtemp()
        try:
            out = os.path.join(tmp, "a.dorico")
            p = Project(F10)
            self.assertTrue(ED.add_rehearsal_mark(p, "2", "INTRO"))
            self.assertFalse(ED.add_rehearsal_mark(p, "2", "INTRO"))
            self.assertEqual(ED.set_barline(p, "2", "double"), "added")
            self.assertEqual(ED.set_barline(p, "2", "thick"), "changed")
            p.doc.save(out)
            q = Project(out)
            self.assertEqual(ED.rehearsal_marks(q), {"2": "INTRO"})
            self.assertEqual(ED.barlines(q), {"2": "kThick"})
            self.assertEqual([b.time_signature for b in q.bars], [b.time_signature for b in Project(F10).bars])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class _FakeDorico:
    """Opens and saves without changing anything: the round trip must report every edit as kept."""
    def __init__(self):
        self.opened = []

    def projects(self):
        return []

    def open(self, path):
        self.opened.append(path)
        return True, "done"

    def save(self):
        return True, "done"

    def close_all(self, discard=None):
        return True, "done"


@unittest.skipUnless(os.path.isfile(F10), "needs dorico-file-format fixtures")
class Roundtrip(unittest.TestCase):
    def test_roundtrip_reports_kept(self):
        from dorico_bridge.workflows import roundtrip
        tmp = tempfile.mkdtemp()
        try:
            hs = _FakeDorico()
            r = roundtrip(hs, {"marks": {"2": "A"}, "barlines": {"3": "double"}}, F10, tmp, report_problems=False)
            self.assertTrue(r["ok"], r)
            self.assertEqual(len(r["kept"]), 2)
            self.assertEqual(hs.opened, [r["out"]])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
