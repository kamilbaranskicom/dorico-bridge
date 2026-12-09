"""Tests for Blocks 4, 5, and 6 (select primitive, Properties panel atlas, and Popovers atlas)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge import dashboard as DB  # noqa: E402
from dorico_bridge import popovers as POP  # noqa: E402
from dorico_bridge import properties_atlas as PA  # noqa: E402
from dorico_bridge import select as SEL  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_sweep import SweepDorico  # noqa: E402


SPEC = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format"))
FX = os.path.join(SPEC, "fixtures")


class BlockDorico(SweepDorico):
    def __init__(self):
        super().__init__()
        self.commands = []
        self._touch = False
        self.props = [
            {"name": "kEventColour", "displayName": "Color", "valueType": "kSteamColour"},
            {"name": "kNoteVelocity", "displayName": "Velocity", "valueType": "kInt"},
            {"name": "kUseSplitStemForNotehead", "displayName": "Split stem", "valueType": "kBool"},
        ]

    def run_each(self, cmds, wait=4):
        out = []
        for c in cmds:
            self.commands.append(c)
            out.append((c, "kOK", True))
        return out

    def remote(self, reqs, timeout=30):
        out = []
        for r in reqs:
            msg = r.get("message")
            if msg == "getstatus":
                out.append({"message": "status", "hasScore": True, "hasSelection": True, "selectedEventType": "kNoteEvent"})
            elif msg == "getproperties":
                out.append({"message": "propertieslist", "openScoreID": 0, "currentScope": "kLocal",
                            "eventTypes": ["kNoteEvent"], "properties": self.props})
            else:
                cmd = r.get("command") or ""
                self.commands.append(cmd)
                if "InvokePropertyChangeValue" in cmd or "NoteInput.Create" in cmd:
                    self._touch = True
                out.append({"code": "kOK"})
        return out

    def run(self, lua_body, timeout=None, name=None, dorico=True):
        self._touch = True
        return True, "sent"


class TestBlocks456(unittest.TestCase):
    def test_select_and_set_property(self):
        d = BlockDorico()
        res = SEL.select(d, kind="notes", mode="write", position="1/4")
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 3)
        self.assertTrue(any("Filter.NotesAndChords" in c for c in d.commands))
        self.assertTrue(any("Edit.GoToLocation?Position=1%2F4" in c for c in d.commands))

        after = PA.set_property(d, "kUseSplitStemForNotehead", value="true", enable=True, scope="local")
        self.assertEqual(len(after["properties"]), 3)
        self.assertIn("Edit.PropertiesSetLocal", d.commands)
        self.assertTrue(any("UI.InvokePropertyEnableSwitch?Type=kUseSplitStemForNotehead&Value=true" in c for c in d.commands))
        self.assertTrue(any("UI.InvokePropertyChangeValue?Type=kUseSplitStemForNotehead&Value=true" in c for c in d.commands))

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_properties_atlas_and_resumability(self):
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            work = os.path.join(td, "work")
            www = os.path.join(td, "www")
            os.makedirs(atlas)
            DB.install_www(www)
            d = BlockDorico()
            summary = PA.run_properties_atlas(
                d, atlas, FX, work, www=www, contexts=[("F08-chords.dorico", "write", "notes")],
                keep_awake=False, log=lambda s: None,
            )
            self.assertGreaterEqual(summary["properties"], 2)
            self.assertTrue(os.path.isfile(os.path.join(atlas, "properties", "summary.json")))
            # Second run should skip already recorded keys
            before_cmds = len(d.commands)
            PA.run_properties_atlas(
                d, atlas, FX, work, www=www, contexts=[("F08-chords.dorico", "write", "notes")],
                keep_awake=False, log=lambda s: None,
            )
            self.assertFalse(any("InvokeProperty" in c for c in d.commands[before_cmds:]))

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_popovers_api_and_keyboard_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            work = os.path.join(td, "work")
            www = os.path.join(td, "www")
            os.makedirs(atlas)
            DB.install_www(www)
            d = BlockDorico()
            r_api = POP.apply_popover(d, "dynamic", "sfz")
            self.assertEqual(r_api["via"], "remote")
            self.assertIn("NoteInput.CreateDynamic?Definition=sfz", d.commands)

            r_kbd = POP.apply_popover(d, "chord", "Cmaj7")
            self.assertEqual(r_kbd["via"], "keyboard")

            summary = POP.run_popovers_atlas(
                d, atlas, FX, work, www=www, corpus=[("dynamic", "mf"), ("chord", "Dm7")],
                keep_awake=False, log=lambda s: None,
            )
            self.assertEqual(summary["total"], 2)
            self.assertTrue(os.path.isfile(os.path.join(atlas, "popovers", "summary.json")))


if __name__ == "__main__":
    unittest.main()
