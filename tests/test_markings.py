"""Tests for musical markings, articulations, voices, multi-flow, open-meter guard, CLI and MCP."""
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from fractions import Fraction

from dorico_bridge.cli import main as cli_main
from dorico_bridge.dtn import Doc
from dorico_bridge.model import Project

F10 = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures", "F10-ensemble.dorico"))


def _add_markings_to_copy(dst):
    """Build a synthetic multi-flow project with keys, tempos, dynamics, slurs, clefs, and note articulations."""
    d = Doc(F10)
    f0 = d.find("flow")[0]
    tb = next(b for b in d.find("block", f0) if d.get(b, "parentEventStreamType") == "kGlobalTimebaseStream")
    tb_ev = d.list_of(tb, "events")
    # 1. Key signature (G major)
    td_arr = d.list_of(d.find("TonalityDivisionElementTableDefinition", f0)[0], "array")
    td_el = d.clone(td_arr[0])
    d.set(td_el, "elementID", "1")
    d.set(td_el, "referencingEventIDs", "9001")
    rn = d.child(d.child(d.child(td_el, "tonalityDivisionData"), "keySignature"), "root")
    d.set(rn, "tonalityType", "kKeySigMajor")
    d.set(d.child(rn, "root"), "noteName", "G")
    td_arr.append(td_el)
    tb_ev.append(d.Node("TonalityDivisionEventDefinition", [
        d.A("eventID", "9001"), d.A("position", "4"), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.A("tonalityDivisionElementID", "1"),
    ]))

    # 2. Immediate + gradual tempo
    tb_ev.append(d.Node("ImmediateTempoChangeEventDefinition", [
        d.A("eventID", "9002"), d.A("position", "0"), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.Node("data", [
            d.A("type", "kAbsolute"), d.A("presetID", "tempopreset.allegro"), d.A("text", "Allegro"),
            d.Node("absoluteTempo", [
                d.A("tempoValue", "500000"),
                d.A("beatUnits", "steamVariantList:list: {list: {int: 8}, {int: 0}}"),
            ]),
        ]),
    ]))
    tb_ev.append(d.Node("GradualTempoChangeEventDefinition", [
        d.A("eventID", "9003"), d.A("position", "8"), d.A("secondaryPosition", "0"),
        d.A("duration", "4"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.Node("data", [d.A("presetID", "tempopreset.ritardando"), d.A("text", "rit."), d.A("finalTempoPercent", "70.000000")]),
    ]))

    # 3. Dynamic group (immediate mf + gradual cresc., plus combined ffp and force sfz, linked + unlinked)
    fp0 = d.find("flowPlayer", f0)[0]
    ss0 = d.find("staveStreamInfo", fp0)[0]
    ssid = d.get(ss0, "staveStreamID")
    ss_bid = next(d.get(bi, "blockID") for bi in d.find("blockInstance", f0) if d.get(bi, "streamID") == ssid)
    ss_block = next(b for b in d.find("block", f0) if d.get(b, "blockID") == ss_bid)
    fp1 = d.find("flowPlayer", f0)[1]
    ss1 = d.find("staveStreamInfo", fp1)[0]
    ssid1 = d.get(ss1, "staveStreamID")
    ss1_bid = next(d.get(bi, "blockID") for bi in d.find("blockInstance", f0) if d.get(bi, "streamID") == ssid1)
    ss1_block = next(b for b in d.find("block", f0) if d.get(b, "blockID") == ss1_bid)

    dyn_arr = d.list_of(d.find("DynamicGroupElementTableDefinition", f0)[0], "array")
    dyn_arr.append(d.Node("DynamicGroupElementDefinition", [
        d.A("elementID", "0"), d.A("referencingEventIDs", "9004,9007"), d.E("propertyTable"),
        d.Node("subElements", [
            d.Node("ImmediateChangeDynamicDefinition", [
                d.A("scoreSubElementID", "0"), d.A("position", "0"),
                d.Node("propertyTable", [d.Node("entries", [
                    d.Node("entry", [d.A("propertyType", "kDynamicCustomTextAfter"), d.A("value", 'string: "dolce"')])
                ], as_list=True)]),
                d.A("intensity", "steamVariantList:list: {int: 0}, {}, {bool: true}, {}"),
                d.Node("commonDef", [d.A("subito", "true")]),
            ]),
            d.Node("GradualChangeDynamicDefinition", [
                d.A("scoreSubElementID", "1"), d.A("position", "1"), d.E("propertyTable"),
                d.A("type", "kCrescOrDim"), d.A("direction", "kGradualDynamicUp"),
                d.A("duration", "3"), d.A("hasNiente", "false"),
                d.Node("commonDef", [d.A("subito", "false")]),
            ]),
        ], as_list=True),
    ]))
    dyn_arr.append(d.Node("DynamicGroupElementDefinition", [
        d.A("elementID", "1"), d.A("referencingEventIDs", "9008"), d.E("propertyTable"),
        d.Node("subElements", [
            d.Node("CombinedDynamicDefinition", [
                d.A("scoreSubElementID", "0"), d.A("position", "0"), d.E("propertyTable"),
                d.A("direction", "kDown"), d.A("startIntensity", "2"), d.A("endIntensity", "1"),
                d.Node("commonDef", [d.A("subito", "false")]),
            ]),
            d.Node("ForceDynamicDefinition", [
                d.A("scoreSubElementID", "1"), d.A("position", "2"), d.E("propertyTable"),
                d.A("type", "kForceDynamicSfz"), d.A("intensityLevel", "1"),
                d.Node("commonDef", [d.A("subito", "false")]),
            ]),
        ], as_list=True),
    ]))
    d.list_of(ss_block, "events").append(d.Node("DynamicGroupEventDefinition", [
        d.A("eventID", "9004"), d.A("position", "0"), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.A("dynamicGroupID", "0"),
    ]))
    d.list_of(ss1_block, "events").append(d.Node("DynamicGroupEventDefinition", [
        d.A("eventID", "9007"), d.A("position", "0"), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.A("dynamicGroupID", "0"),
    ]))
    d.list_of(ss_block, "events").append(d.Node("DynamicGroupEventDefinition", [
        d.A("eventID", "9008"), d.A("position", "4"), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.A("dynamicGroupID", "1"),
    ]))

    # 3b. Repeats, pauses, ottavas, pedal lines, tuplets, playing techniques
    bd_arr = d.list_of(d.find("BarDivisionElementTableDefinition", f0)[0], "array")
    bd_el = d.clone(bd_arr[0])
    d.set(bd_el, "elementID", "9")
    d.set(bd_el, "referencingEventIDs", "9010")
    bd_data = d.child(bd_el, "barDivisionData")
    for ch in list(d.children(bd_data)):
        if d.name(ch) == "barlineChangeIfAny":
            d.set(ch, "type", "kEndRepeat")
            break
    else:
        bd_data[3].append(d.Node("barlineChangeIfAny", [d.A("type", "kEndRepeat")]))
    bd_arr.append(bd_el)
    tb_ev.extend([
        d.Node("BarDivisionEventDefinition", [
            d.A("eventID", "9010"), d.A("position", "8"), d.A("secondaryPosition", "0"),
            d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("barDivisionElementID", "9"),
        ]),
        d.Node("RepeatMarkerEventDefinition", [
            d.A("eventID", "9011"), d.A("position", "4"), d.A("secondaryPosition", "0"),
            d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("sectionType", "kSegno"),
        ]),
        d.Node("RepeatMarkerEventDefinition", [
            d.A("eventID", "9012"), d.A("position", "8"), d.A("secondaryPosition", "0"),
            d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.Node("jumpTypeAndQualification", [d.A("jumpType", "kDalSegno"), d.A("jumpQualification", "kEndOfFlow")]),
        ]),
        d.Node("RepeatEndingLineEventDefinition", [
            d.A("eventID", "9013"), d.A("position", "4"), d.A("secondaryPosition", "0"),
            d.A("duration", "4"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        ]),
        d.Node("PauseEventDefinition", [
            d.A("eventID", "9014"), d.A("position", "8"), d.A("secondaryPosition", "0"),
            d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.Node("pauseData", [d.A("pauseType", "kFermata"), d.A("fermataDuration", "kLong")]),
        ]),
    ])
    d.list_of(ss_block, "events").extend([
        d.Node("OttavaLineEventDefinition", [
            d.A("eventID", "9015"), d.A("position", "0"), d.A("secondaryPosition", "0"),
            d.A("duration", "4"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("entityID", "line.ottava.up.8"), d.A("logicalStaveIDOverride", "-1"),
        ]),
        d.Node("PedalLineEventDefinition", [
            d.A("eventID", "9016"), d.A("position", "0"), d.A("secondaryPosition", "0"),
            d.A("duration", "4"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("pedalLineType", "kSustainPedal"),
        ]),
    ])

    # 4. Clef event on stave stream
    d.list_of(ss_block, "events").append(d.Node("ClefEventDefinition", [
        d.A("eventID", "9005"), d.A("position", "4"), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
        d.Node("entityIDs", [d.A("idForTransposingLayouts", "clef.bass"), d.A("idForNonTransposingLayouts", "clef.treble")]),
    ]))

    # 5. Slur + Note articulation on first voice stream
    vs0 = d.find("voiceStreamInfo", fp0)[0]
    vsid = d.get(vs0, "voiceStreamID")
    vs_bid = next(d.get(bi, "blockID") for bi in d.find("blockInstance", f0) if d.get(bi, "streamID") == vsid)
    vs_block = next(b for b in d.find("block", f0) if d.get(b, "blockID") == vs_bid)
    slur_arr = d.list_of(d.find("SlurElementTableDefinition", f0)[0], "array")
    slur_arr.append(d.Node("SlurElementDefinition", [
        d.A("elementID", "0"), d.A("referencingEventIDs", "9006"),
        d.Node("propertyTable", [d.Node("entries", [
            d.Node("entry", [d.A("propertyType", "kSlurCurvatureStyle"), d.A("value", 'string: "kFlatSlur"')]),
            d.Node("entry", [d.A("propertyType", "kSlurLineType"), d.A("value", 'string: "kDotted"')]),
        ], as_list=True)]),
        d.E("subElements"),
    ]))
    vs_evs = d.list_of(vs_block, "events")
    vs_evs.extend([
        d.Node("SlurEventDefinition", [
            d.A("eventID", "9006"), d.A("position", "0"), d.A("secondaryPosition", "0"),
            d.A("duration", "2"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("slurElementID", "0"),
        ]),
        d.Node("TupletEventDefinition", [
            d.A("eventID", "9017"), d.A("position", "0"), d.A("secondaryPosition", "0"),
            d.A("duration", "1"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("tupletDefinition", "steamVariantList:list: {int: 3}, {int: 2}, {list: {int: 7}, {int: 0}}, {bool: true}"),
        ]),
        d.Node("PlayingTechniqueEventDefinition", [
            d.A("eventID", "9018"), d.A("position", "0"), d.A("secondaryPosition", "0"),
            d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.E("propertyTable"),
            d.A("appearanceEntityID", "pta.pizzText"), d.A("appearanceType", "kGlyph"), d.A("data", ""),
        ]),
    ])
    first_note = next(e for e in vs_evs if d.name(e) == "NoteEventDefinition")
    d.list_of(d.child(first_note, "propertyTable"), "entries").append(
        d.Node("entry", [d.A("propertyType", "kArticulationDuration"), d.A("value", 'string: "kStaccato"')])
    )
    # Microtonal rational pitch edge case (e.g. quarter-tone 161/2)
    notes_evs = [e for e in vs_evs if d.name(e) == "NoteEventDefinition"]
    if len(notes_evs) > 1:
        d.set(notes_evs[1], "pitch", "161/2")

    # 6. Second flow with 0/4 open-meter edge case + different flowName
    flows_arr = d.list_of(d.child(d.root, "flows"), "array")
    f1 = d.clone(f0)
    d.set(f1, "flowID", "1")
    d.set(f1, "flowName", "Second Movement")
    # Put numerator=0 on its BarDivisionElementDefinition to verify zero-meter guard
    for bd in d.find("BarDivisionElementDefinition", f1):
        for a in d.walk(bd):
            if a[0] == "a" and d.name(a) == "numerator":
                a[2] = d.value("0")
    flows_arr.append(f1)
    d.save(dst)


@unittest.skipUnless(os.path.isfile(F10), "needs dorico-file-format fixtures")
class Intensity(unittest.TestCase):
    def test_values_written_by_dorico(self):
        from dorico_bridge.model import _parse_intensity
        # written by Dorico 6.2.40: CreateDynamic mf, then DynamicIntensityIncrease (f)
        self.assertEqual(_parse_intensity("steamVariantList:list: {int: 0}, {}, {bool: true}, {}"), "mf")
        self.assertEqual(_parse_intensity("steamVariantList:list: {int: 0}, {}, {bool: false}, {int: 1}"), "f")
        self.assertEqual(_parse_intensity("steamVariantList:list: {int: 0}, {}, {bool: false}, {int: 2}"), "ff")
        self.assertEqual(_parse_intensity("steamVariantList:list: {int: 1}, {}, {bool: true}, {}"), "mp")
        self.assertEqual(_parse_intensity("steamVariantList:list: {int: 1}, {}, {bool: false}, {int: 2}"), "pp")

    def test_combined_and_force_dynamic_helpers(self):
        from dorico_bridge.model import _parse_combined_dynamic, _parse_force_dynamic
        self.assertEqual(_parse_combined_dynamic("kDown", "1", "1"), "fp")
        self.assertEqual(_parse_combined_dynamic("kDown", "2", "1"), "ffp")
        self.assertEqual(_parse_force_dynamic("kForceDynamicSfz", "1"), "sfz")
        self.assertEqual(_parse_force_dynamic("kForceDynamicSfz", "2"), "sffz")
        self.assertEqual(_parse_force_dynamic("kForceDynamicRfz", "1"), "rfz")
        self.assertEqual(_parse_force_dynamic("kForceDynamicFz", "1"), "fz")


class MarkingsAndFlows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dorico-markings-")
        self.proj = os.path.join(self.tmp, "markings.dorico")
        _add_markings_to_copy(self.proj)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_markings_and_articulations(self):
        p = Project(self.proj)
        self.assertEqual(len(p.flows), 2)
        self.assertEqual(p.flow_name, "Flow 1")

        keys = p.key_signatures()
        self.assertEqual(len(keys), 2)
        self.assertEqual((keys[1].root, keys[1].mode), ("G", "kKeySigMajor"))

        tempos = p.tempos()
        self.assertEqual(len(tempos), 2)
        self.assertEqual((tempos[0].bpm, tempos[0].beat_unit, tempos[0].text), (120.0, "1/4", "Allegro"))
        self.assertEqual((tempos[1].kind, tempos[1].duration, tempos[1].final_percent), ("kGradual", Fraction(4), 70.0))

        dyns = p.dynamics()
        self.assertEqual(len(dyns), 6)
        self.assertEqual((dyns[0].kind, dyns[0].marking, dyns[0].subito, dyns[0].linked), ("immediate", "mf dolce", True, True))
        self.assertEqual((dyns[1].kind, dyns[1].marking, dyns[1].position, dyns[1].duration), ("gradual", "cresc.", Fraction(1), Fraction(3)))
        self.assertEqual((dyns[2].kind, dyns[2].marking, dyns[2].linked), ("combined", "ffp", False))
        self.assertEqual((dyns[3].kind, dyns[3].marking, dyns[3].position, dyns[3].linked), ("force", "sfz", Fraction(6), False))

        rep = p.repeats()
        self.assertEqual(len(rep["barlines"]), 1)
        self.assertEqual(rep["barlines"][0].barline_type, "kEndRepeat")
        self.assertEqual([(m.kind, m.is_jump) for m in rep["markers"]], [("kSegno", False), ("kDalSegno", True)])
        self.assertEqual(len(rep["endings"]), 1)

        pauses = p.pauses()
        self.assertEqual([(x.pause_type, x.style) for x in pauses], [("kFermata", "kLong")])

        ottavas = p.ottavas()
        self.assertEqual([(o.shift, o.duration) for o in ottavas], [("8va", Fraction(4))])

        pedals = p.pedal_lines()
        self.assertEqual([(pl.pedal_type, pl.duration) for pl in pedals], [("kSustainPedal", Fraction(4))])

        tups = p.tuplets()
        self.assertEqual([(t.num, t.den, t.duration) for t in tups], [(3, 2, Fraction(1))])

        pts = p.playing_techniques()
        self.assertEqual(len(pts), 1)
        self.assertEqual(pts[0].entity_id, "pta.pizzText")

        slurs = p.slurs()
        self.assertEqual(len(slurs), 1)
        self.assertEqual((slurs[0].slur_type, slurs[0].line_type, slurs[0].duration), ("kFlatSlur", "kDotted", Fraction(2)))

        clefs = p.clefs()
        self.assertEqual(len(clefs), 1)
        self.assertEqual((clefs[0].clef_id, clefs[0].non_transposing_clef_id), ("clef.bass", "clef.treble"))

        notes = p.notes()
        self.assertIn("kStaccato", notes[0].articulations)
        self.assertEqual(notes[0].voice_direction, "kPreferStemsUp")
        self.assertTrue(any(n.pitch_exact == Fraction(161, 2) for n in notes))

        mk = p.markings()
        self.assertEqual(set(mk.keys()), {
            "key_signatures", "tempos", "dynamics", "slurs", "clefs",
            "repeats", "pauses", "ottavas", "techniques", "pedals", "tuplets",
        })
        self.assertEqual(len(mk["repeats"]), 4)
        self.assertEqual(mk["tuplets"][0]["ratio"], "3:2")
        self.assertEqual(mk["ottavas"][0]["shift"], "8va")

    def test_zero_flow_template_graceful(self):
        d = Doc(F10)
        fl = d.child(d.root, "flows")
        fl[0], fl[2] = "e", 0
        del fl[3:]
        tpl = os.path.join(self.tmp, "template.dorico")
        d.save(tpl)
        p = Project(tpl)
        self.assertEqual(p.flows, [])
        self.assertEqual(p.notes(), [])
        self.assertEqual(p.markings()["dynamics"], [])

    def test_second_flow_and_open_meter_guard(self):
        p2 = Project(self.proj, flow_index=1)
        self.assertEqual(p2.flow_name, "Second Movement")
        self.assertGreater(len(p2.bars), 0)
        with self.assertRaises(IndexError):
            Project(self.proj, flow_index=5)

    def test_cli_and_mcp_markings(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli_main(["markings", self.proj, "--json"])
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data["dynamics"]), 6)
        self.assertEqual(len(data["slurs"]), 1)
        self.assertEqual(len(data["repeats"]), 4)
        for kind_name in ("repeats", "pauses", "ottavas", "techniques", "pedals", "tuplets"):
            b2 = io.StringIO()
            with redirect_stdout(b2):
                cli_main(["markings", self.proj, "--kind", kind_name, "--json"])
            self.assertIn(kind_name, json.loads(b2.getvalue()))

        for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
            sys.modules.setdefault(name, types.ModuleType(name))
        class _Dummy:
            def __init__(self, *a, **k): pass
            def tool(self, *a, **k): return lambda f: f
        sys.modules["mcp.server.fastmcp"].FastMCP = _Dummy
        sys.modules.pop("dorico_bridge.mcp_server", None)
        import dorico_bridge.mcp_server as ms
        res = json.loads(ms.list_markings(self.proj, kind="tempos", flow=1))
        self.assertEqual(len(res["tempos"]), 2)


if __name__ == "__main__":
    unittest.main()
