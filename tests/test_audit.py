"""Tests for dorico_bridge.audit (score consistency audit CLI and MCP tool)."""
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout

from dorico_bridge.audit import audit_score, format_audit
from dorico_bridge.cli import main as cli_main
from dorico_bridge.dtn import Doc
from dorico_bridge.model import Project

F10 = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures", "F10-ensemble.dorico"))


def _stave_block(d, f0, fp_idx):
    fp = d.find("flowPlayer", f0)[fp_idx]
    ssid = d.get(d.find("staveStreamInfo", fp)[0], "staveStreamID")
    bid = next(d.get(bi, "blockID") for bi in d.find("blockInstance", f0) if d.get(bi, "streamID") == ssid)
    return next(b for b in d.find("block", f0) if d.get(b, "blockID") == bid)


def _add_imm_dyn(d, f0, block, el_id, ev_id, ref_ids, pos="0"):
    dyn_arr = d.list_of(d.find("DynamicGroupElementTableDefinition", f0)[0], "array")
    if not any(d.get(x, "elementID") == el_id for x in dyn_arr):
        dyn_arr.append(d.Node("DynamicGroupElementDefinition", [
            d.A("elementID", el_id), d.A("referencingEventIDs", ref_ids), d.E("propertyTable"),
            d.Node("subElements", [
                d.Node("ImmediateChangeDynamicDefinition", [
                    d.A("scoreSubElementID", "0"), d.A("position", "0"),
                    d.Node("propertyTable", [d.E("entries")]),
                    d.A("intensity", "steamVariantList:list: {int: 0}, {}, {bool: false}, {int: 1}"),
                    d.Node("commonDef", [d.A("subito", "false")]),
                ])
            ], as_list=True),
        ]))
    d.list_of(block, "events").append(d.Node("DynamicGroupEventDefinition", [
        d.A("eventID", ev_id), d.A("position", pos), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"),
        d.Node("propertyTable", [d.E("entries")]),
        d.A("dynamicGroupID", el_id),
    ]))


@unittest.skipUnless(os.path.isfile(F10), "needs dorico-file-format fixtures")
class ScoreAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dorico-audit-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_broken_repeats_unlinked_and_tutti_dynamics(self):
        dst = os.path.join(self.tmp, "issues.dorico")
        d = Doc(F10)
        f0 = d.find("flow")[0]
        tb = next(b for b in d.find("block", f0) if d.get(b, "parentEventStreamType") == "kGlobalTimebaseStream")
        d.list_of(tb, "events").extend([
            d.Node("RepeatMarkerEventDefinition", [
                d.A("eventID", "9101"), d.A("position", "8"), d.A("secondaryPosition", "0"),
                d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
                d.Node("jumpTypeAndQualification", [d.A("jumpType", "kDalSegno"), d.A("jumpQualification", "kAlFine")]),
            ]),
            d.Node("RepeatMarkerEventDefinition", [
                d.A("eventID", "9102"), d.A("position", "4"), d.A("secondaryPosition", "0"),
                d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
                d.Node("jumpTypeAndQualification", [d.A("jumpType", "kToCoda"), d.A("jumpQualification", "kEndOfFlow")]),
            ]),
        ])
        # Give 3 of 4 pitched players unlinked 'f' at beat 0; leave 4th pitched player out of dynamics
        for i in range(3):
            _add_imm_dyn(d, f0, _stave_block(d, f0, i), str(10 + i), str(9200 + i), str(9200 + i), pos="0")
        d.save(dst)

        rep = audit_score(Project(dst), include_ranges=False, include_lyrics=False)
        msgs = [it["message"] for it in rep["issues"]]
        cats = {it["category"] for it in rep["issues"]}
        self.assertIn("repeat_structure", cats)
        self.assertIn("dynamics_coverage", cats)
        self.assertTrue(any("Dal Segno" in m for m in msgs))
        self.assertTrue(any("al Fine" in m for m in msgs))
        self.assertTrue(any("To Coda" in m for m in msgs))
        self.assertTrue(any("Unlinked simultaneous" in m for m in msgs))
        self.assertTrue(any("no dynamic markings" in m for m in msgs))
        self.assertGreaterEqual(rep["summary"]["errors"], 3)
        self.assertIn("Score audit", format_audit(rep))

    def test_clean_repeat_and_linked_dynamics(self):
        dst = os.path.join(self.tmp, "clean.dorico")
        d = Doc(F10)
        f0 = d.find("flow")[0]
        tb = next(b for b in d.find("block", f0) if d.get(b, "parentEventStreamType") == "kGlobalTimebaseStream")
        d.list_of(tb, "events").extend([
            d.Node("RepeatMarkerEventDefinition", [
                d.A("eventID", "9301"), d.A("position", "0"), d.A("secondaryPosition", "0"),
                d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
                d.A("sectionType", "kSegno"),
            ]),
            d.Node("RepeatMarkerEventDefinition", [
                d.A("eventID", "9302"), d.A("position", "8"), d.A("secondaryPosition", "0"),
                d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
                d.Node("jumpTypeAndQualification", [d.A("jumpType", "kDalSegno"), d.A("jumpQualification", "kEndOfFlow")]),
            ]),
        ])
        fps = d.find("flowPlayer", f0)
        ref_ids = ",".join(str(9400 + i) for i in range(len(fps)))
        for i in range(len(fps)):
            _add_imm_dyn(d, f0, _stave_block(d, f0, i), "50", str(9400 + i), ref_ids, pos="0")
        d.save(dst)

        rep = audit_score(Project(dst), include_ranges=False, include_lyrics=False)
        non_lib = [i for i in rep["issues"] if i["category"] != "library_references"]
        self.assertEqual(rep["summary"]["errors"], 0)
        self.assertEqual(non_lib, [])

    def test_zero_flow_template_and_cli_mcp(self):
        tpl = os.path.join(self.tmp, "tpl.dorico")
        d = Doc(F10)
        fl = d.child(d.root, "flows")
        fl[0], fl[2] = "e", 0
        del fl[3:]
        d.save(tpl)
        rep = audit_score(Project(tpl))
        self.assertEqual(rep["summary"]["errors"], 0)

        buf = io.StringIO()
        with redirect_stdout(buf):
            cli_main(["audit", F10, "--json"])
        cli_data = json.loads(buf.getvalue())
        self.assertIn("summary", cli_data)

        for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
            sys.modules.setdefault(name, types.ModuleType(name))
        class _Dummy:
            def __init__(self, *a, **k): pass
            def tool(self, *a, **k): return lambda f: f
        sys.modules["mcp.server.fastmcp"].FastMCP = _Dummy
        sys.modules.pop("dorico_bridge.mcp_server", None)
        import dorico_bridge.mcp_server as ms
        mcp_data = json.loads(ms.audit_score(F10))
        self.assertEqual(mcp_data["summary"], cli_data["summary"])


    def test_library_references_direct_use_warns_definitions_inform(self):
        rep = audit_score(Project(F10), include_ranges=False, include_lyrics=False)
        lib = [i for i in rep["issues"] if i["category"] == "library_references"]
        warn = [i for i in lib if i["severity"] == "warning"]
        info = [i for i in lib if i["severity"] == "info"]
        # the layouts' page set is used directly; user instruments named in score orders are not
        self.assertEqual(len(warn), 1, warn)
        self.assertIn("pageset.user.", warn[0]["message"])
        self.assertTrue(info and all("instrumentscoreorder" in i["message"] for i in info), info)

    def test_one_line_label_and_one_warning_per_name(self):
        from types import SimpleNamespace as NS
        from dorico_bridge import audit as AU
        kit = NS(player_name="Percussion\nTriangle\nBass Drum", name="", unpitched=False, player_id="p1")
        self.assertEqual(AU._inst_label(NS(instruments={"1": kit}), "1"), "Percussion / Triangle / Bass Drum")


if __name__ == "__main__":
    unittest.main()
