"""Tests for Blocks 7, 8, and 9 (parameterized commands, Setup workflows, catalog, recipes, and exam)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge import atlas_catalog as AC  # noqa: E402
from dorico_bridge import dashboard as DB  # noqa: E402
from dorico_bridge import exam as EX  # noqa: E402
from dorico_bridge import param_commands as PC  # noqa: E402
from dorico_bridge import recipes as REC  # noqa: E402
from dorico_bridge import setup_ops as SU  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_blocks_4_5_6 import BlockDorico, FX  # noqa: E402

ATLAS_FX = "/Volumes/kb/dorico/atlas/fixtures"


class SetupFakeDorico(BlockDorico):
    def __init__(self):
        super().__init__()
        self.flows = [{"flowID": 0, "flowName": "Flow 1"}]
        self.layouts = [{"layoutID": 0, "layoutName": "Full score", "layoutType": "kFullScoreLayout"}]

    def remote(self, reqs, timeout=30):
        out = []
        for r in reqs:
            msg = r.get("message")
            if msg == "getflows":
                out.append({"message": "flowlist", "flows": list(self.flows)})
            elif msg == "getlayouts":
                out.append({"message": "layoutlist", "layouts": list(self.layouts)})
            elif msg == "getlibrarycollections":
                out.append({"message": "librarycollections", "collections": ["kFontStyle", "kNoteheadSet"]})
            elif msg == "getoptions":
                out.append({"message": "optionslist", "options": [
                    {"path": "chordSymbolEngravingOptions.openFifthAppearance", "valueType": "kEnum", "currentValue": "k5"},
                ]})
            else:
                cmd = r.get("command") or ""
                if cmd.startswith("Project.Flow.New"):
                    self.flows.append({"flowID": len(self.flows), "flowName": "Flow 2"})
                elif cmd.startswith("Project.Layout.New") or cmd.startswith("Project.Layouts.Duplicate"):
                    self.layouts.append({"layoutID": len(self.layouts), "layoutName": "Custom"})
                out.extend(super().remote([r], timeout=timeout))
        return out


class TestBlocks789(unittest.TestCase):
    def test_build_param_queue_filters_unsafe_and_binds_params(self):
        doc = {"commands": [
            {"name": "File.Save", "requiredParameters": ["File"]},
            {"name": "Project.Players.Delete", "requiredParameters": ["PlayerIDArray"]},
            {"name": "Edit.PropertiesSetLocal", "requiredParameters": []},
            {"name": "Project.Flow.Rename", "requiredParameters": ["FlowID", "Name"]},
            {"name": "Edit.GoToFlow", "requiredParameters": ["FlowID"]},
            {"name": "Unknown.Custom", "requiredParameters": ["MysteryParam"]},
        ]}
        q = PC.build_param_queue(doc)
        names = [x["command"] for x in q]
        self.assertEqual(names, ["Project.Flow.Rename", "Edit.GoToFlow"])
        self.assertIn("FlowID=0", q[0]["url"])
        self.assertIn("Name=Atlas", q[0]["url"])

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_param_commands_and_setup_verify(self):
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            work = os.path.join(td, "work")
            www = os.path.join(td, "www")
            os.makedirs(os.path.join(atlas, "api"))
            DB.install_www(www)
            with open(os.path.join(atlas, "api", "commands.json"), "w", encoding="utf-8") as f:
                json.dump({"commands": [{"name": "Edit.GoToFlow", "requiredParameters": ["FlowID"]}]}, f)
            d = SetupFakeDorico()
            p_sum = PC.run_param_commands_atlas(d, atlas, FX, work, www=www, keep_awake=False, log=lambda s: None)
            self.assertEqual(p_sum["total"], 1)
            self.assertIn("Edit.GoToFlow", p_sum["commands"])

            s_sum = SU.verify_setup_ops(d, atlas, FX, work, www=www, log=lambda s: None)
            self.assertTrue(s_sum["all_ok"])
            self.assertTrue(os.path.isfile(os.path.join(atlas, "setup", "verification.json")))

    def test_atlas_catalog_search_and_set_live(self):
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            os.makedirs(os.path.join(atlas, "api"))
            with open(os.path.join(atlas, "api", "engraving.json"), "w", encoding="utf-8") as f:
                json.dump({"options": [
                    {"path": "chordSymbolEngravingOptions.openFifthAppearance", "valueType": "kEnum",
                     "currentValue": "kOmit3", "enumValues": ["kOmit3", "k5"]},
                ]}, f)
            with open(os.path.join(atlas, "labels.json"), "w", encoding="utf-8") as f:
                json.dump({"labels": {"chordSymbolEngravingOptions.openFifthAppearance": {
                    "label": "Open fifth chord symbol appearance",
                    "manual_url": "https://help.steinberg.net/en/chord.html",
                }}}, f)
            hits = AC.find_option("openFifth", atlas_dir=atlas)
            self.assertEqual(hits[0]["path"], "chordSymbolEngravingOptions.openFifthAppearance")
            d = SetupFakeDorico()
            res = AC.set_option_live(d, "engraving", "chordSymbolEngravingOptions.openFifthAppearance", "k5")
            self.assertTrue(res["ok"])
            self.assertEqual(res["currentValue"], "k5")

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_recipes_and_offline_exam(self):
        self.assertGreaterEqual(len(REC.list_recipes()), 25)
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            work = os.path.join(td, "work")
            www = os.path.join(td, "www")
            os.makedirs(os.path.join(atlas, "api"))
            os.makedirs(os.path.join(atlas, "fixtures"))
            DB.install_www(www)
            with open(os.path.join(atlas, "api", "engraving.json"), "w", encoding="utf-8") as f:
                json.dump({"options": [{"path": "chordSymbolEngravingOptions.openFifthAppearance", "valueType": "kEnum"}]}, f)
            with open(os.path.join(atlas, "api", "layout.json"), "w", encoding="utf-8") as f:
                json.dump({"options": [{"path": "barNumberLayoutOptions.barNumberFrequency", "valueType": "kEnum"}]}, f)

            has_a1 = os.path.isfile(os.path.join(ATLAS_FX, "A1-lyrics-percussion.dorico"))
            if has_a1:
                os.symlink(os.path.join(ATLAS_FX, "A1-lyrics-percussion.dorico"),
                           os.path.join(atlas, "fixtures", "A1-lyrics-percussion.dorico"))

            rep = EX.run_exam(atlas, FX, work, www=www, offline_only=True, log=lambda s: None)
            self.assertTrue(os.path.isfile(os.path.join(atlas, "exam", "report.html")))
            if has_a1:
                self.assertEqual(rep["passed"], rep["total"], rep["results"])
            else:
                ran_fx = [r for r in rep["results"] if not r.get("skipped")]
                self.assertTrue(ran_fx and all(r["ok"] for r in ran_fx), ran_fx)


if __name__ == "__main__":
    unittest.main()
