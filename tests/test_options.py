"""Tests for dorico_bridge.options (all 5 option domains, .qm parser, CLI, MCP)."""
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout

from dorico_bridge import options as OPT
from dorico_bridge.cli import main as cli_main
from dorico_bridge.dtn import Doc

F10 = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures", "F10-ensemble.dorico"))


def _build_qm(entries):
    """Build a valid synthetic Qt .qm binary containing context/source/translation messages."""
    magic = bytes([0x3C, 0xB8, 0x64, 0x18, 0xCA, 0xEF, 0x9C, 0x95, 0xCD, 0x21, 0x1C, 0xBF, 0x60, 0xA1, 0xBD, 0xDD])
    msgs = bytearray()
    for ctx, src, tr in entries:
        if tr is not None:
            b = tr.encode("utf-16-be")
            msgs.extend([3])
            msgs.extend(struct.pack(">I", len(b)))
            msgs.extend(b)
        else:
            msgs.extend([3])
            msgs.extend(struct.pack(">I", 0xFFFFFFFF))
        if src is not None:
            b = src.encode("utf-8")
            msgs.extend([6])
            msgs.extend(struct.pack(">I", len(b)))
            msgs.extend(b)
        if ctx is not None:
            b = ctx.encode("utf-8")
            msgs.extend([7])
            msgs.extend(struct.pack(">I", len(b)))
            msgs.extend(b)
        msgs.append(1)
    return magic + bytes([0x69]) + struct.pack(">I", len(msgs)) + bytes(msgs)


@unittest.skipUnless(os.path.isfile(F10), "needs dorico-file-format fixtures")
class OptionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dorico-options-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_domains_get_set_search_and_roundtrip(self):
        d = Doc(F10)
        for kind in OPT.OPTION_KINDS:
            grps = OPT.list_groups(d, kind)
            self.assertGreater(len(grps), 0, kind)

        hits = OPT.search_options(d, "barNumber", kind="all")
        self.assertGreater(len(hits), 0)
        self.assertTrue(any(h["kind"] in ("engraving", "layout") for h in hits))

        out = os.path.join(self.tmp, "edited.dorico")
        res_lay = OPT.set_option(d, "layout", "barNumberLayoutOptions/barNumberFrequency", "kEveryBar", target="Full score")
        self.assertEqual(res_lay[0][0], "Full score")
        self.assertEqual(res_lay[0][2], "kEveryBar")

        res_eng = OPT.set_option(d, "engraving", "barNumberEngravingOptions/countRepeatStructures", "true")
        self.assertEqual(len(res_eng), 1)
        d.save(out)

        d2 = Doc(out)
        self.assertEqual(OPT.get_option(d2, "layout", "barNumberLayoutOptions/barNumberFrequency", target="Full score"), "kEveryBar")
        self.assertEqual(OPT.get_option(d2, "engraving", "barNumberEngravingOptions/countRepeatStructures"), "true")

        with self.assertRaises(ValueError):
            OPT.set_option(d, "engraving", "barNumberEngravingOptions/countRepeatStructures", "maybe")

    def test_qm_parser_and_help_connections(self):
        app = os.path.join(self.tmp, "DoricoTest.app")
        l10n = os.path.join(app, "Contents", "Resources", "l10n")
        os.makedirs(l10n, exist_ok=True)
        qm_path = os.path.join(l10n, "strings_en.qm")
        with open(qm_path, "wb") as f:
            f.write(_build_qm([
                ("BarNumberChangeDialog", "Primary:", "Primary:"),
                ("BarNumberChangeDialog", None, None),
                ("BarNumberOptionsWidget", "Every bar", "Every bar"),
            ]))
        with open(os.path.join(app, "Contents", "Resources", "helpconnections.json"), "w", encoding="utf-8") as f:
            json.dump([{"helpID": "layoutoptions/barnumbers", "connection": "/topics/bar_numbers.html"}], f)

        parsed = OPT.parse_qm_strings(qm_path)
        self.assertIn("BarNumberChangeDialog", parsed)
        self.assertIn("Primary:", parsed["BarNumberChangeDialog"])

        ui = OPT.search_dorico_ui("barnumber", app_path=app)
        self.assertEqual(ui["app"], app)
        self.assertGreaterEqual(len(ui["contexts"]), 2)
        self.assertTrue(ui["help_links"][0]["url"].startswith("https://"))

    def test_cli_and_mcp_options(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli_main(["options", F10, "search", "barNumber", "--json"])
        found = json.loads(buf.getvalue())
        self.assertGreater(len(found), 0)

        out = os.path.join(self.tmp, "cli_out.dorico")
        for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
            sys.modules.setdefault(name, types.ModuleType(name))
        class _Dummy:
            def __init__(self, *a, **k): pass
            def tool(self, *a, **k): return lambda f: f
        sys.modules["mcp.server.fastmcp"].FastMCP = _Dummy
        sys.modules.pop("dorico_bridge.mcp_server", None)
        import dorico_bridge.mcp_server as ms
        sres = json.loads(ms.search_options(F10, "barNumber", kind="engraving"))
        self.assertGreater(len(sres), 0)
        ms.set_project_option(F10, out, "notation", "omitBarRestsFromSecondaryVoices", "false", target="1")
        self.assertEqual(json.loads(ms.get_options(out, "notation", "omitBarRestsFromSecondaryVoices", target="1")), "false")


if __name__ == "__main__":
    unittest.main()
