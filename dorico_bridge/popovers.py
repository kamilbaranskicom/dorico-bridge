"""Block 6: Popovers grammar atlas using Dorico Remote Control Create* API + Hammerspoon keyboard fallback."""

import json
import os
import subprocess
import sys
import time

from . import atlas as A
from . import dashboard as DB
from . import experiments as X
from . import select as SEL
from . import sweep as S

DIRECT_COMMANDS = {
    "dynamic": ("NoteInput.CreateDynamic", "Definition"),
    "tempo": ("NoteInput.CreateTempo", "Definition"),
    "meter": ("NoteInput.CreateTimeSignature", "Definition"),
    "key": ("NoteInput.CreateKeySignature", "Definition"),
    "clef": ("NoteInput.CreateClef", "Definition"),
    "barline": ("NoteInput.CreateBarLine", "Value"),
    "grace": ("NoteInput.CreateGraceNote", "Definition"),
}

SHORTCUTS = {
    "dynamic": ({"shift"}, "d"),
    "tempo": ({"shift"}, "t"),
    "meter": ({"shift"}, "m"),
    "key": ({"shift"}, "k"),
    "clef": ({"shift"}, "c"),
    "barline": ({"shift"}, "b"),
    "chord": ({"shift"}, "q"),
    "lyric": ({"shift"}, "l"),
    "repeat": ({"shift"}, "r"),
    "ornament": ({"shift"}, "o"),
    "hold": ({"shift"}, "h"),
    "tuplet": ({}, ";"),
    "playing_technique": ({"shift"}, "p"),
    "text": ({"shift"}, "x"),
    "rehearsal": ({"shift"}, "a"),
    "fingering": ({"shift"}, "f"),
}

POPOVER_CORPUS = [
    ("dynamic", "pp"), ("dynamic", "p"), ("dynamic", "mp"), ("dynamic", "mf"),
    ("dynamic", "f"), ("dynamic", "ff"), ("dynamic", "sfz"), ("dynamic", "fp"),
    ("dynamic", "<"), ("dynamic", ">"), ("dynamic", "cresc."), ("dynamic", "dim."),
    ("tempo", "q=120"), ("tempo", "Allegro"), ("tempo", "Andante q=76"),
    ("tempo", "rit."), ("tempo", "accel."), ("tempo", "a tempo"),
    ("meter", "4/4"), ("meter", "3/4"), ("meter", "6/8"), ("meter", "5/8"),
    ("meter", "[2+3]/8"), ("meter", "C"),
    ("key", "C"), ("key", "G"), ("key", "Bb"), ("key", "F#"), ("key", "eb"), ("key", "am"),
    ("clef", "treble"), ("clef", "bass"), ("clef", "alto"), ("clef", "tenor"), ("clef", "G8ba"),
    ("barline", "double"), ("barline", "final"), ("barline", "start repeat"), ("barline", "end repeat"),
    ("chord", "Cmaj7"), ("chord", "Dm7/G"), ("chord", "F#m7b5"), ("chord", "G7alt"), ("chord", "N.C."),
    ("lyric", "la"), ("lyric", "verse 1"),
    ("repeat", "dc"), ("repeat", "ds"), ("repeat", "coda"), ("repeat", "segno"),
    ("ornament", "tr"), ("ornament", "mordent"), ("ornament", "turn"), ("ornament", "arp"),
    ("hold", "fermata"), ("hold", "caesura"), ("hold", ","),
    ("tuplet", "3:2"), ("tuplet", "5:4"),
    ("playing_technique", "pizz."), ("playing_technique", "arco"), ("playing_technique", "stacc."),
    ("text", "dolce"), ("rehearsal", "A"),
]


def _lua_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def apply_popover(hs, kind, text):
    """Apply a Dorico popover input via direct Remote Control Create* API or keyboard shortcut fallback."""
    if kind in DIRECT_COMMANDS:
        cmd, param = DIRECT_COMMANDS[kind]
        url = SEL.cmd_url(cmd, **{param: text})
        res = (hs.remote([{"command": url}], timeout=20) or [{}])[0] or {}
        if res.get("code") == "kOK":
            return {"ok": True, "via": "remote", "command": url}

    if kind not in SHORTCUTS:
        return {"ok": False, "via": "unsupported", "error": "unknown popover kind %s" % kind}

    mods, key = SHORTCUTS[kind]
    mod_tbl = "{" + ",".join(_lua_str(m) for m in sorted(mods)) + "}"
    lua = (
        "DB.activate()\n"
        "hs.timer.usleep(120000)\n"
        "hs.eventtap.keyStroke(%s, %s)\n"
        "hs.timer.usleep(220000)\n"
        "hs.eventtap.keyStrokes(%s)\n"
        "hs.timer.usleep(120000)\n"
        "hs.eventtap.keyStroke({}, 'return')\n"
        "hs.timer.usleep(300000)\n"
        "return 'sent'"
    ) % (mod_tbl, _lua_str(key), _lua_str(text))
    ok, msg = hs.run(lua, 25)
    return {"ok": bool(ok), "via": "keyboard", "detail": str(msg).strip()}


def _load_done_keys(path):
    done = set()
    if not os.path.isfile(path):
        return done
    for rec in A.read_records(path):
        if rec.get("key"):
            done.add(rec["key"])
    return done


STAGE_ID = ["block-6-popovers-atlas"]       # block 11 (large corpus) reports under its own stage


def _publish_status(www, done, total, changed, started, current="", finished=False):
    if not www or not os.path.isdir(www):
        return
    pct = round(100.0 * done / total, 1) if total else 100.0
    rem = max(0, total - done)
    elapsed = max(1.0, time.monotonic() - started)
    rate = round(done / (elapsed / 60.0), 1) if (done > 0 and elapsed >= 10.0) else 0.0
    eta_sec = 0 if rem == 0 else (int(round(rem / (rate / 60.0))) if rate > 0 else None)
    eta_txt = DB._format_duration(eta_sec)
    eta_at = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + eta_sec)) if eta_sec else ""
    DB.publish_task(www, "atlas-popovers", {
        "id": "atlas-popovers",
        "title": "Block 6: Popovers Grammar Atlas",
        "kind": "atlas-popovers",
        "host": A.host(),
        "state": "finished" if finished else "running",
        "total": total,
        "done": done,
        "remaining": rem,
        "changed": changed,
        "pct": pct,
        "rate_per_min": rate,
        "eta_seconds": eta_sec,
        "eta_text": eta_txt,
        "eta_at": eta_at,
        "note": current or ("%d changed score.dtn" % changed),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    try:
        DB.update_stage(
            www, STAGE_ID[0],
            status="done" if finished else "running",
            progress="%d / %d (%d changed)" % (done, total, changed),
            rate="%.1f entries/min" % rate if rate else "",
            eta=eta_txt + (" (at %s)" % eta_at if eta_at else ""),
        )
    except (OSError, ValueError):
        pass


def build_popovers_summary(pop_dir):
    by_kind = {}
    total = 0
    changed = 0
    for fname in sorted(os.listdir(pop_dir)) if os.path.isdir(pop_dir) else []:
        if fname.startswith(".") or not fname.endswith(".jsonl"):
            continue
        for r in A.read_records(os.path.join(pop_dir, fname)):
            total += 1
            if r.get("changed"):
                changed += 1
            k = r.get("kind") or "other"
            ent = by_kind.setdefault(k, {"trials": 0, "changed": 0, "accepted": []})
            ent["trials"] += 1
            if r.get("changed"):
                ent["changed"] += 1
                ent["accepted"].append(r.get("text"))
    return {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "total": total, "changed": changed, "by_kind": by_kind}


def _all_done_keys(pop_dir):
    """Keys done by any computer (each writes <host>.jsonl in the popovers folder)."""
    done = set()
    for f in os.listdir(pop_dir) if os.path.isdir(pop_dir) else []:
        if f.endswith(".jsonl") and not f.startswith(".") and f != "corpus.jsonl":
            try:
                done |= _load_done_keys(os.path.join(pop_dir, f))
            except OSError:
                pass
    return done


def run_popovers_atlas(hs, atlas, fixtures_dir, work_dir, www=None, fixture="F08-chords.dorico",
                       corpus=None, max_entries=None, keep_awake=True, log=print, from_end=False):
    """Test POPOVER_CORPUS entries on a clean project copy, diff score.dtn, and undo cleanly."""
    pop_dir = os.path.join(atlas, "popovers")
    os.makedirs(pop_dir, exist_ok=True)
    out_jsonl = os.path.join(pop_dir, A.host() + ".jsonl")
    done_keys = _load_done_keys(out_jsonl) | _all_done_keys(pop_dir)
    entries = list(corpus or POPOVER_CORPUS)
    STAGE_ID[0] = "block-11-popover-grammar" if corpus else "block-6-popovers-atlas"
    if from_end:
        entries.reverse()
    if max_entries is not None:
        entries = entries[:max_entries]

    awake = None
    if keep_awake and sys.platform == "darwin":
        try:
            awake = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
        except OSError:
            awake = None

    started = time.monotonic()
    total = len(entries)
    done_count = 0
    changed_count = 0
    lab = X.Lab(hs, fixtures_dir, work_dir)
    bench = lab.bench(fixture)

    try:
        bench.open()
        SEL.select(hs, kind="notes", mode="write")
        ok_save, _ = bench._save()
        before = bench._snap("before") if ok_save else {}

        for kind, text in entries:
            key = "popover|%s|%s|%s" % (kind, text, fixture)
            if done_count and done_count % 25 == 0:
                done_keys |= _all_done_keys(pop_dir)              # the other computer's progress
            if key in done_keys:
                done_count += 1
                continue
            SEL.select(hs, kind="notes", mode="write")
            mark = hs.log_mark()
            res = apply_popover(hs, kind, text)
            ok2, _ = bench._save()
            diff_res = X.two_member_diff(before, bench._snap("after")) if (ok_save and ok2) else {}
            lines = S.changed_lines({"diff": diff_res})
            errs = hs.log_errors_in(hs.log_since(mark)) if hasattr(hs, "log_errors_in") else []
            hs.command("Edit.Undo", via="remote")
            ok_re, _ = bench._save()
            if ok_re:
                before = bench._snap("before")

            rec = {
                "key": key,
                "kind": kind,
                "text": text,
                "fixture": fixture,
                "host": A.host(),
                "via": res.get("via"),
                "ok": bool(res.get("ok")),
                "changed": bool(lines),
                "diff_lines": S.compact(lines, 40),
                "log_errors": errs,
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            with open(out_jsonl, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done_keys.add(key)
            done_count += 1
            if lines:
                changed_count += 1
            _publish_status(www, done_count, total, changed_count, started, current="%s: %s" % (kind, text))
            log("popover %d/%d [%s %s] via=%s -> %d diff lines" % (done_count, total, kind, text, res.get("via"), len(lines)))
    finally:
        try:
            hs.close_all(discard=True)
        except Exception:  # noqa: BLE001
            pass
        if awake is not None:
            try:
                awake.terminate()
            except OSError:
                pass

    summary = build_popovers_summary(pop_dir)
    DB._atomic_json(os.path.join(pop_dir, "summary.json"), summary)
    _publish_status(www, done_count, total, changed_count, started, finished=True)
    log("popovers atlas done: %d/%d (%d changed)" % (done_count, total, changed_count))
    return summary
