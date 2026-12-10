"""Block 9: Curated arranger and music-editor recipes built from verified offline DTN and live Dorico primitives."""

from .dtn import Doc
from . import atlas_catalog as AC
from . import edit as ED
from . import layout as LY
from . import lyrics as LYR
from . import model as M
from . import options as OPT
from . import popovers as POP
from . import properties_atlas as PA
from . import ranges as RNG
from . import select as SEL
from . import setup_ops as SU

RECIPES = [
    {"name": "page_size", "mode": "offline", "summary": "Set page dimensions and orientation for target layouts."},
    {"name": "bar_numbers", "mode": "offline", "summary": "Set bar number frequency and optional N-bar interval."},
    {"name": "hide_empty_staves", "mode": "offline", "summary": "Configure hideEmptyStavesPolicy on layouts."},
    {"name": "multirests", "mode": "offline", "summary": "Enable or disable bar multirests on layouts."},
    {"name": "system_breaks", "mode": "offline", "summary": "Insert system breaks at target bar numbers."},
    {"name": "frame_breaks", "mode": "offline", "summary": "Insert frame/page breaks at target bar numbers."},
    {"name": "first_system_indent", "mode": "offline", "summary": "Set first-system left/right indentation in a layout."},
    {"name": "erase_chord_backgrounds", "mode": "offline", "summary": "Enable chord symbol background erasing."},
    {"name": "simplify_chords", "mode": "offline", "summary": "Simplify chord symbols for rhythm players."},
    {"name": "chord_symbol_visibility", "mode": "offline", "summary": "Show/hide chord symbols for one player."},
    {"name": "set_engraving_option", "mode": "offline", "summary": "Set any scalar engraving option in score.dtn."},
    {"name": "set_layout_option", "mode": "offline", "summary": "Set any scalar layout option in score.dtn."},
    {"name": "set_notation_option", "mode": "offline", "summary": "Set any scalar notation option in score.dtn."},
    {"name": "shift_notes", "mode": "offline", "summary": "Transpose written/sounding notes for an instrument range."},
    {"name": "cap_velocities", "mode": "offline", "summary": "Set MIDI note velocities for an instrument cleanly."},
    {"name": "check_lyrics", "mode": "offline", "summary": "Read lyrics and return hyphenation/line audit."},
    {"name": "edit_lyric_syllable", "mode": "offline", "summary": "Update text of the first or target lyric syllable."},
    {"name": "range_audit", "mode": "offline", "summary": "Check playable instrument ranges across flows."},
    {"name": "live_select_and_property", "mode": "live", "summary": "Select element kind in Dorico and apply a Properties override."},
    {"name": "live_popover_entry", "mode": "live", "summary": "Enter a marking via Dorico popovers on active selection."},
    {"name": "live_set_option", "mode": "live", "summary": "Set an Engraving/Layout/Notation option via Remote Control API."},
    {"name": "live_new_flow", "mode": "live", "summary": "Create and optionally rename a new flow in Setup mode."},
    {"name": "live_new_layout", "mode": "live", "summary": "Create and optionally rename a new layout in Setup mode."},
    {"name": "live_duplicate_layout", "mode": "live", "summary": "Duplicate and rename a layout in Setup mode."},
    {"name": "live_rename_player", "mode": "live", "summary": "Rename a player in Setup mode."},
    {"name": "live_export_pdf", "mode": "live", "summary": "Export current layout as PDF via Remote Control API."},
]


def list_recipes():
    """Return catalog of all available offline and live arranger recipes."""
    return list(RECIPES)


def _norm_opt_path(opt_path):
    return str(opt_path or "").replace(".", "/")


def _target_layout(d, layout=None):
    if layout:
        return layout
    lays = LY.layouts(d)
    return lays[0]["name"] if lays else "Full score"


def run_recipe(name, path=None, out_path=None, params=None, hs=None):
    """Execute a named offline or live arranger recipe and return structured verification data."""
    p = dict(params or {})

    # ---- Offline DTN recipes ----
    if name in (
        "page_size", "bar_numbers", "hide_empty_staves", "multirests",
        "system_breaks", "frame_breaks", "first_system_indent",
        "erase_chord_backgrounds", "simplify_chords", "chord_symbol_visibility",
        "set_engraving_option", "set_layout_option", "set_notation_option",
        "shift_notes", "cap_velocities", "check_lyrics", "edit_lyric_syllable", "range_audit",
    ):
        if not path:
            raise ValueError("recipe %r requires input project path" % name)

        if name == "page_size":
            d = Doc(path)
            lay = _target_layout(d, p.get("layout"))
            res = LY.set_page_size(d, lay, p.get("size", "A4"), bool(p.get("landscape", False)))
            if out_path:
                d.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "bar_numbers":
            d = Doc(path)
            lay = _target_layout(d, p.get("layout"))
            res = LY.set_option(d, lay, "barNumberLayoutOptions/barNumberFrequency", p.get("frequency", "kEveryBar"))
            if p.get("interval") is not None:
                res += LY.set_option(d, lay, "barNumberLayoutOptions/barNumberInterval", str(p["interval"]))
            if out_path:
                d.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "hide_empty_staves":
            d = Doc(path)
            lay = _target_layout(d, p.get("layout"))
            res = LY.set_option(d, lay, "hideEmptyStavesPolicy", p.get("policy", "kAlways"))
            if out_path:
                d.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "multirests":
            d = Doc(path)
            lay = _target_layout(d, p.get("layout"))
            res = LY.set_option(d, lay, "showMultiRests", "true" if p.get("enabled", True) else "false")
            if out_path:
                d.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name in ("system_breaks", "frame_breaks"):
            proj = M.Project(path)
            lay = p.get("layout") or "Full score"
            kind = "kFrameBreak" if name == "frame_breaks" else "kSystemBreak"
            bars = [str(b) for b in (p.get("bars") or ["2"])]
            res = ED.add_system_breaks(proj, lay, bars, kind=kind)
            if out_path:
                proj.doc.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "first_system_indent":
            proj = M.Project(path)
            lay = p.get("layout") or "Full score"
            res = ED.set_system_indent(proj, lay, str(p.get("bar", "1")), left_indent=float(p.get("left", 18.0)))
            if out_path:
                proj.doc.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "erase_chord_backgrounds":
            proj = M.Project(path)
            res = ED.chords_erase_background(proj, p.get("layout"))
            if out_path:
                proj.doc.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "simplify_chords":
            proj = M.Project(path)
            players = p.get("players") or [pl.get("name") for pl in proj.players[:1]]
            res = ED.chords_for_instruments(proj, players, max_interval=p.get("max_interval", "k7"))
            if out_path:
                proj.doc.save(out_path)
            return {"ok": bool(res is not None), "changed": res, "out_path": out_path}

        if name == "chord_symbol_visibility":
            proj = M.Project(path)
            player = p.get("player") or proj.players[0].get("name")
            mode = p.get("mode", "show")
            mode = {"kShowAll": "show", "kShowForAllInstruments": "show", "kHide": "hide", "kDoNotShowForAnyInstruments": "hide"}.get(mode, mode)
            res = ED.set_chord_symbols(proj, player, mode)
            if out_path:
                proj.doc.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name in ("set_engraving_option", "set_layout_option", "set_notation_option"):
            kind = name.split("_")[1]
            d = Doc(path)
            res = OPT.set_option(d, kind, _norm_opt_path(p["option"]), p["value"], target=p.get("target"))
            if out_path:
                d.save(out_path)
            return {"ok": bool(res), "changed": res, "out_path": out_path}

        if name == "shift_notes":
            proj = M.Project(path)
            iid = p.get("instrument_id") or next(iter(proj.instruments))
            res = ED.shift_notes(proj, iid, str(p.get("first_bar", "1")), str(p.get("last_bar", "4")), int(p.get("semitones", 12)))
            if out_path:
                proj.doc.save(out_path)
            return {"ok": True, "changed": res, "out_path": out_path}

        if name == "cap_velocities":
            proj = M.Project(path)
            iid = p.get("instrument_id") or next(iter(proj.instruments))
            res = ED.set_velocities(proj, iid, int(p.get("velocity", 95)))
            if out_path:
                proj.doc.save(out_path)
            return {"ok": res is not None, "changed": res, "out_path": out_path}

        if name == "check_lyrics":
            proj = M.Project(path)
            syls = LYR.read_lyrics(proj)
            total_syls = sum(len(v) for v in syls.values()) if isinstance(syls, dict) else len(syls)
            return {"ok": total_syls > 0, "syllables": total_syls, "voices": len(syls)}

        if name == "edit_lyric_syllable":
            proj = M.Project(path)
            syls = LYR.read_lyrics(proj)
            eid = p.get("event_id")
            if not eid and isinstance(syls, dict):
                for lst in syls.values():
                    if lst:
                        first = lst[0]
                        eid = getattr(first, "event_id", None) or (first.get("event_id") if isinstance(first, dict) else None)
                        break
            if not eid:
                return {"ok": False, "error": "no lyric syllable found"}
            res = LYR.set_syllable(proj, eid, text=p.get("text", "la"))
            if out_path:
                proj.doc.save(out_path)
            return {"ok": bool(res), "event_id": eid, "changed": res, "out_path": out_path}

        if name == "range_audit":
            proj = M.Project(path)
            res = RNG.check_ranges(proj)
            return {"ok": isinstance(res, dict), "report": res}

    # ---- Live Dorico recipes ----
    if not hs:
        raise ValueError("live recipe %r requires Hammerspoon session" % name)

    if name == "live_select_and_property":
        sel = SEL.select(hs, kind=p.get("kind", "notes"), mode=p.get("mode", "write"))
        res = PA.set_property(hs, p.get("prop", "kEventMuted"), value=p.get("value", "kAlways"), enable=True)
        return {"ok": sel["ok"] and len(res.get("properties") or []) > 0, "selected": sel["count"]}

    if name == "live_popover_entry":
        return POP.apply_popover(hs, p.get("kind", "dynamic"), p.get("text", "sfz"))

    if name == "live_set_option":
        return AC.set_option_live(hs, p.get("kind", "engraving"), p["option"], p["value"],
                                  layout_id=int(p.get("layout_id", 0)), flow_id=int(p.get("flow_id", 0)))

    if name == "live_new_flow":
        return SU.new_flow(hs, name=p.get("name", "Exam Flow"))

    if name == "live_new_layout":
        return SU.new_layout(hs, name=p.get("name", "Exam Layout"))

    if name == "live_duplicate_layout":
        return SU.duplicate_layout(hs, int(p.get("layout_id", 0)), name=p.get("name", "Exam Layout"))

    if name == "live_rename_player":
        return SU.rename_player(hs, int(p.get("player_id", 0)), p.get("name", "Lead"), short_name=p.get("short_name", "Ld"))

    if name == "live_export_pdf":
        ok, text = hs.export_pdf()
        return {"ok": bool(ok), "detail": text}

    raise ValueError("unknown recipe %r" % name)
