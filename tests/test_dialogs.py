"""Tests for dorico_bridge.dialogs (`discover dialogs` inspect + probe + --share)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dorico_bridge import dialogs as DLG  # noqa: E402
from dorico_bridge import experiments as X  # noqa: E402
from dorico_bridge.discover import Agent  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_sweep import SweepDorico  # noqa: E402


class DialogFakeDorico(SweepDorico):
    def inspect_dialog(self, menu, title):
        return {
            "ok": True, "title": title, "menu": menu,
            "controls": [
                {"id": "PrimaryButton", "role": "AXRadioButton", "title": "Primary", "value": 1, "enabled": True},
                {"id": "ValueSpin", "role": "AXTextField", "title": "", "value": "10", "enabled": True},
                {"id": "TitleLabel", "role": "AXStaticText", "value": "Insert Bar Number Change"},
            ],
        }

    def inspect_open_dialog(self, wait_seconds=5, close="Cancel"):
        return {
            "ok": True, "title": "Add Bar Number Change",
            "controls": [
                {"id": "PrimaryButton", "role": "AXRadioButton", "title": "Primary", "value": 1, "enabled": True},
                {"id": "ValueSpin", "role": "AXTextField", "title": "", "value": "10", "enabled": True},
            ],
        }

    def dialog(self, menu, title, settings, confirm="OK", wait_command=None, timeout=150):
        self.command("Edit.CrossStaffBelow")
        return {"ok": True, "title": title, "commands": ["Edit.CrossStaffBelow"]}

    def drive_open_dialog(self, settings, confirm="OK", wait_command=None, timeout=150):
        self.command("Edit.CrossStaffBelow")
        return {"ok": True, "title": "Add Bar Number Change", "commands": ["Edit.CrossStaffBelow"]}


class FakeDialogAgent(Agent):
    def __init__(self):
        self.kind, self.made_with, self.calls, self.local = "test", "FakeDialogAgent", 0, False

    def ask(self, messages):
        self.calls += 1
        p = messages[-1]["content"]
        if "Propose up to 2" in p:
            return '[{"label": "set bar 10", "settings": [["ValueSpin", "10"]]}]'
        return "The dialog probe changed stem flip properties in score.dtn."

    def unload(self):
        pass


@unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures")),
                     "needs dorico-file-format fixtures")
class DialogSweeps(unittest.TestCase):
    CAT = {
        "version": 1, "fixture": "F09",
        "dialogs": [
            {"id": "Edit.AddBarNumberChange", "title": "Add Bar Number Change",
             "command": "Edit.AddBarNumberChange", "context": "all", "mode": "probe"},
            {"id": "Library.LayoutOptions", "title": "Layout Options",
             "menu": ["Library", "Layout Options…"], "context": "none", "mode": "inspect"},
        ],
    }

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dorico-dialogs-")
        self._orig_discover_dir = DLG.D.DISCOVER_DIR
        DLG.D.DISCOVER_DIR = os.path.join(self.tmp, "discover")

    def tearDown(self):
        DLG.D.DISCOVER_DIR = self._orig_discover_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_inspect_and_probe_with_share_and_torn_lines(self):
        fx = os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures")
        lab = X.Lab(DialogFakeDorico(), fx, os.path.join(self.tmp, "work"))
        share = os.path.join(self.tmp, "share")
        other = os.path.join(share, "other.local")
        os.makedirs(other, exist_ok=True)
        # Pre-seed other computer's done Library.LayoutOptions + a torn NUL line
        with open(os.path.join(other, "dialogs.jsonl"), "w", encoding="utf-8") as f:
            f.write('{"id": "Library.LayoutOptions", "title": "Layout Options", "result": "inspected", "controls": []}\n')
            f.write('{"id": "Edit.Partial"\x00\x00\n')

        kdir = os.path.join(self.tmp, "knowledge")
        status_file = os.path.join(self.tmp, "current.json")
        sw = DLG.DialogSweep(FakeDialogAgent(), lab, self.CAT, os.path.join(self.tmp, "out"),
                             share=share, status=status_file, knowledge_dir=kdir)
        st = sw.run()
        self.assertEqual(st["dialogs"], 1)   # skipped Library.LayoutOptions from other.local
        self.assertEqual(st["probed"], 1)
        self.assertEqual(st["changed"], 1)
        self.assertIn("Edit_AddBarNumberChange", sw.knowledge.dialogs())
        own_share = os.path.join(share, DLG.S.this_host() or "host", "dialogs.jsonl")
        self.assertTrue(os.path.isfile(own_share))
        with open(os.path.join(self.tmp, "out", "report.md"), encoding="utf-8") as f:
            report = f.read()
        self.assertIn("Add Bar Number Change", report)
        self.assertIn("set bar 10", report)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "out", "report.html")))
        with open(status_file, encoding="utf-8") as f:
            cur = json.load(f)
        self.assertEqual(cur["mode"], "dialogs")
        self.assertEqual(cur["recent"][0]["what"], "Edit.AddBarNumberChange")

        # Shared questions.txt pickup check
        qfile = os.path.join(share, "questions.txt")
        with open(qfile, "w", encoding="utf-8") as f:
            f.write("# comment\nEdit.AddBarNumberChange: test question?\n")
        qs = X.user_questions([qfile], ())
        self.assertEqual(len(qs), 1)
        self.assertIn("AddBarNumberChange", qs[0]["question"])

    def test_inspect_only_skips_probes(self):
        fx = os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures")
        lab = X.Lab(DialogFakeDorico(), fx, os.path.join(self.tmp, "work2"))
        agent = FakeDialogAgent()
        sw = DLG.DialogSweep(agent, lab, self.CAT, os.path.join(self.tmp, "out2"),
                             only="Library.LayoutOptions", inspect_only=True, keep_awake=True,
                             knowledge_dir=os.path.join(self.tmp, "k2"))
        st = sw.run()
        self.assertEqual(st["dialogs"], 1)
        self.assertEqual(st["inspected"], 1)
        self.assertEqual(st["probed"], 0)
        self.assertEqual(agent.calls, 0)


if __name__ == "__main__":
    unittest.main()
