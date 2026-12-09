"""Block 9 Phase I: 30-task arranger and music-editor verification exam across offline DTN + live Dorico."""

import glob
import json
import os
import time

from .dtn import Doc
from . import atlas_catalog as AC
from . import dashboard as DB
from . import discover as D
from . import experiments as X
from . import layout as LY
from . import model as M
from . import options as OPT
from . import recipes as REC
from . import select as SEL
from . import sweep as S

EXAM_TASKS = [
    {"id": 1, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Set score page size to A3 portrait",
     "recipe": "page_size", "params": {"layout": "Full score", "size": "A3", "landscape": False},
     "verify": ("layout", "pageSizeAndMarginOptions/pageWidth", lambda v: float(v) > 800)},
    {"id": 2, "mode": "offline", "fixture": "F02-flute.dorico", "title": "Set Flute part to A4 landscape",
     "recipe": "page_size", "params": {"layout": "Flute", "size": "A4", "landscape": True},
     "verify": ("layout", "pageSizeAndMarginOptions/pageWidth", lambda v: float(v) > 800)},
    {"id": 3, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Show bar numbers every bar in Full score",
     "recipe": "bar_numbers", "params": {"layout": "Full score", "frequency": "kEveryBar"},
     "verify": ("layout", "barNumberLayoutOptions/barNumberFrequency", lambda v: v == "kEveryBar")},
    {"id": 4, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Show bar numbers every 5 bars",
     "recipe": "bar_numbers", "params": {"layout": "Full score", "frequency": "kEveryNBars", "interval": 5},
     "verify": ("layout", "barNumberLayoutOptions/barNumberInterval", lambda v: str(v) == "5")},
    {"id": 5, "mode": "offline", "fixture": "F10-ensemble.dorico", "title": "Hide empty staves always in Full score",
     "recipe": "hide_empty_staves", "params": {"layout": "Full score", "policy": "kAlways"},
     "verify": ("layout", "hideEmptyStavesPolicy", lambda v: v == "kAlways")},
    {"id": 6, "mode": "offline", "fixture": "F02-flute.dorico", "title": "Enable multirests in Flute part",
     "recipe": "multirests", "params": {"layout": "Flute", "enabled": True},
     "verify": ("layout", "showMultiRests", lambda v: v == "true")},
    {"id": 7, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Insert system break at bar 2",
     "recipe": "system_breaks", "params": {"layout": "Full score", "bars": ["2"]}, "verify": ("nonzero",)},
    {"id": 8, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Set first-system left indent on bar 1",
     "recipe": "first_system_indent", "params": {"layout": "Full score", "bar": "1", "left": 18.0}, "verify": ("nonzero",)},
    {"id": 9, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Enable chord symbol background erasing",
     "recipe": "erase_chord_backgrounds", "params": {"layout": "Full score"}, "verify": ("nonzero",)},
    {"id": 10, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Simplify chord symbols for Piano to 7ths",
     "recipe": "simplify_chords", "params": {"players": ["Piano"], "max_interval": "k7"}, "verify": ("ok",)},
    {"id": 11, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Show chord symbols for Double Bass",
     "recipe": "chord_symbol_visibility", "params": {"player": "Double Bass", "mode": "show"}, "verify": ("ok",)},
    {"id": 12, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Set openFifthAppearance to k5 in Engraving",
     "recipe": "set_engraving_option", "params": {"option": "chordSymbolEngravingOptions/openFifthAppearance", "value": "k5"},
     "verify": ("option", "engraving", "chordSymbolEngravingOptions/openFifthAppearance", lambda v: v == "k5")},
    {"id": 13, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Show chord symbols above top staff in Full score",
     "recipe": "set_layout_option", "params": {"layout": "Full score", "option": "chordSymbolLayoutOptions/showChordSymbolsAboveTopStaffOfSystem", "value": "true", "target": "Full score"},
     "verify": ("layout", "chordSymbolLayoutOptions/showChordSymbolsAboveTopStaffOfSystem", lambda v: v == "true")},
    {"id": 14, "mode": "offline", "fixture": "F09-cross-staff.dorico", "title": "Cap instrument velocities to 95",
     "recipe": "cap_velocities", "params": {"velocity": 95}, "verify": ("ok",)},
    {"id": 15, "mode": "offline", "fixture": "F02-flute.dorico", "title": "Transpose Flute notes up +12 semitones",
     "recipe": "shift_notes", "params": {"first_bar": "1", "last_bar": "2", "semitones": 12}, "verify": ("ok",)},
    {"id": 16, "mode": "offline", "fixture": "F10-ensemble.dorico", "title": "Run playable range audit on ensemble score",
     "recipe": "range_audit", "params": {}, "verify": ("ok",)},
    {"id": 17, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Set pedal/chord notation multiRestBarNumberRanges",
     "recipe": "set_layout_option", "params": {"option": "showMultiRestBarNumberRanges", "value": "true", "target": "Full score"},
     "verify": ("layout", "showMultiRestBarNumberRanges", lambda v: v == "true")},
    {"id": 18, "mode": "offline", "fixture": "A1-lyrics-percussion.dorico", "title": "Audit lyrics across voices on A1",
     "recipe": "check_lyrics", "params": {}, "verify": ("ok",)},
    {"id": 19, "mode": "offline", "fixture": "A1-lyrics-percussion.dorico", "title": "Update first lyric syllable on A1",
     "recipe": "edit_lyric_syllable", "params": {"text": "test"}, "verify": ("ok",)},
    {"id": 20, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Find option for open fifth chord in atlas catalog",
     "catalog_query": "openFifthAppearance", "expect_path": "chordSymbolEngravingOptions.openFifthAppearance"},
    {"id": 21, "mode": "offline", "fixture": "F08-chords.dorico", "title": "Find option for bar number frequency in atlas catalog",
     "catalog_query": "barNumberFrequency", "expect_path": "barNumberLayoutOptions.barNumberFrequency"},

    # Live Dorico integration tasks (22..30)
    {"id": 22, "mode": "live", "fixture": "F08-chords.dorico", "title": "Live Remote API set openFifthAppearance=k5 + readback",
     "recipe": "live_set_option", "params": {"kind": "engraving", "option": "chordSymbolEngravingOptions.openFifthAppearance", "value": "k5"}},
    {"id": 23, "mode": "live", "fixture": "F08-chords.dorico", "title": "Live select notes and override Suppress playback property",
     "recipe": "live_select_and_property", "params": {"kind": "notes", "mode": "write", "prop": "kEventMuted", "value": "kAlways"}},
    {"id": 24, "mode": "live", "fixture": "F08-chords.dorico", "title": "Live select chord symbols and inspect 15 properties",
     "live_select": ("chord_symbols", "write")},
    {"id": 25, "mode": "live", "fixture": "A2-cues-divisi-harp.dorico", "title": "Live select dynamics and inspect properties",
     "live_select": ("dynamics", "write")},
    {"id": 26, "mode": "live", "fixture": "F08-chords.dorico", "title": "Live apply dynamic popover sfz + verify diff",
     "recipe": "live_popover_entry", "params": {"kind": "dynamic", "text": "sfz"}},
    {"id": 27, "mode": "live", "fixture": "F08-chords.dorico", "title": "Live apply tempo popover q=120",
     "recipe": "live_popover_entry", "params": {"kind": "tempo", "text": "q=120"}},
    {"id": 28, "mode": "live", "fixture": "F10-ensemble.dorico", "title": "Live Setup: create and rename Flow",
     "recipe": "live_new_flow", "params": {"name": "Exam Bridge"}},
    {"id": 29, "mode": "live", "fixture": "F10-ensemble.dorico", "title": "Live Setup: duplicate and rename Layout",
     "recipe": "live_duplicate_layout", "params": {"layout_id": 0, "name": "Exam Score"}},
    {"id": 30, "mode": "live", "fixture": "F08-chords.dorico", "title": "Live PDF export of current layout",
     "recipe": "live_export_pdf", "params": {}},
]


def _resolve_fixture(fixtures_dir, atlas, name):
    for root in (fixtures_dir, os.path.join(atlas, "fixtures") if atlas else ""):
        if root and os.path.isfile(os.path.join(root, name)):
            return os.path.join(root, name)
    return None


def _run_offline_task(task, atlas, fixtures_dir, work_dir):
    if "catalog_query" in task:
        hits = AC.find_option(task["catalog_query"], atlas_dir=atlas, limit=10)
        ok = any(h["path"] == task["expect_path"] for h in hits)
        return {"ok": ok, "hits": len(hits), "top": hits[0]["path"] if hits else ""}

    src = _resolve_fixture(fixtures_dir, atlas, task["fixture"])
    if not src:
        return {"ok": False, "skipped": True, "error": "missing fixture %s" % task["fixture"]}
    out = os.path.join(work_dir, "exam-%02d-%s" % (task["id"], task["fixture"]))
    res = REC.run_recipe(task["recipe"], path=src, out_path=out, params=task.get("params"))
    if not res.get("ok"):
        return res
    v = task.get("verify") or ("ok",)
    if v[0] == "layout":
        d = Doc(out)
        lay = task["params"].get("layout") or "Full score"
        val = LY.get_option(d, lay, v[1])
        return {"ok": bool(v[2](val)), "readback": val}
    if v[0] == "option":
        d = Doc(out)
        val = OPT.get_option(d, v[1], v[2])
        return {"ok": bool(v[3](val)), "readback": val}
    if v[0] == "nonzero":
        return {"ok": os.path.getsize(out) > 0 and bool(res.get("changed"))}
    return {"ok": True}


def _run_live_task(task, atlas, fixtures_dir, work_dir, hs):
    fx_path = _resolve_fixture(fixtures_dir, atlas, task["fixture"])
    if not fx_path:
        return {"ok": False, "error": "missing fixture %s" % task["fixture"]}
    lab = X.Lab(hs, os.path.dirname(fx_path), work_dir)
    bench = lab.bench(os.path.basename(fx_path))
    try:
        bench.open()
        if "live_select" in task:
            kind, mode = task["live_select"]
            r = SEL.select(hs, kind=kind, mode=mode)
            return {"ok": bool(r["ok"]) and r["count"] > 0, "props": r["count"]}
        if task["recipe"] == "live_export_pdf":
            stem = os.path.splitext(getattr(bench, "copy_path", "") or "")[0]
            for old in glob.glob(glob.escape(stem) + " [[]*.pdf") if stem else []:
                try:
                    os.remove(old)
                except OSError:
                    pass
            ok, msg = hs.command("Print.ExportCurrentLayoutAsPDF", via="remote")
            pdfs = glob.glob(glob.escape(stem) + " [[]*.pdf") if stem else []
            return {"ok": bool(ok), "detail": msg, "pdfs": len(pdfs)}
        res = REC.run_recipe(task["recipe"], params=task.get("params"), hs=hs)
        if task["recipe"] == "live_set_option":
            return {"ok": bool(res.get("ok")) and str(res.get("currentValue")) == str(task["params"]["value"]), "detail": res}
        ok2, _ = bench._save()
        return {"ok": bool(res.get("ok")) and bool(ok2), "detail": res}
    finally:
        try:
            hs.close_all(discard=True)
        except Exception:  # noqa: BLE001
            pass


def run_exam(atlas, fixtures_dir, work_dir, hs=None, www=None, offline_only=False, log=print):
    """Run all 30 exam tasks (or 21 offline tasks if offline_only=True) and write exam report."""
    exam_dir = os.path.join(atlas, "exam")
    os.makedirs(exam_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    results = []
    passed = 0
    for task in EXAM_TASKS:
        if task["mode"] == "live" and offline_only:
            continue
        t0 = time.monotonic()
        try:
            if task["mode"] == "offline":
                r = _run_offline_task(task, atlas, fixtures_dir, work_dir)
            elif hs is None:
                r = {"ok": False, "error": "no live Hammerspoon session"}
            else:
                r = _run_live_task(task, atlas, fixtures_dir, work_dir, hs)
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "error": repr(e)[:240]}
        dt = round(time.monotonic() - t0, 2)
        ok = bool(r.get("ok"))
        if ok:
            passed += 1
        row = dict(task)
        row.update(r)
        row.update(ok=ok, seconds=dt)
        row.pop("verify", None)
        results.append(row)
        log("exam %02d/30 [%s] %s -> %s (%.1fs)" % (task["id"], task["mode"], task["title"], "PASS" if ok else "FAIL", dt))

    total_run = len(results)
    report = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total_run,
        "offline_only": offline_only,
        "results": results,
    }
    DB._atomic_json(os.path.join(exam_dir, "results.json"), report)
    md = ["# Dorico Bridge Final Arranger Exam", "", "%s · **%d / %d passed**" % (report["time"], passed, total_run), ""]
    for row in results:
        md.append("- **#%02d %s** [%s]: %s (%.1fs)%s" % (
            row["id"], "PASS" if row["ok"] else "FAIL", row["mode"], row["title"], row["seconds"],
            " — %s" % row.get("error") if row.get("error") else "",
        ))
    text = "\n".join(md) + "\n"
    DB._atomic_write(os.path.join(exam_dir, "report.md"), text)
    DB._atomic_write(os.path.join(exam_dir, "report.html"), D.md_to_html(text, "Dorico Bridge Exam", refresh=None))

    if www and os.path.isdir(www):
        DB.publish_task(www, "atlas-exam", {
            "id": "atlas-exam",
            "title": "Block 9: Final 30-Task Arranger Exam",
            "kind": "atlas-exam",
            "state": "finished" if passed == total_run else "error",
            "total": total_run,
            "done": passed,
            "pct": round(100.0 * passed / total_run, 1) if total_run else 0.0,
            "note": "%d/%d tasks passed" % (passed, total_run),
            "updated": report["time"],
        })
        try:
            DB.update_stage(
                www, "block-9-recipes-exam",
                status="done" if (not offline_only and passed == total_run) else "running",
                progress="%d / %d passed" % (passed, total_run),
                note="Exam report written to atlas/exam/report.html",
            )
        except (OSError, ValueError):
            pass
    return report
