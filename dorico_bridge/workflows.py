"""
Multi-step operations that combine the live layer (Dorico running) with file analysis.

Every workflow works on a NEW copy of the project (never on the original), checks its own result by
reading the saved file, and returns a report an agent can act on.
"""
import collections
import os
import shutil
import sys
import tempfile
import time

from .model import Project
from . import ranges as _ranges



def reserved(task, ttl=None, keep=False, end=False):
    """Decorator for multi-step live workflows: reserve Dorico for the whole task (other agents get a BUSY
    answer), and release it afterwards unless the caller already held it or keep=True (learn_begin);
    end=True always releases (learn_end)."""
    import functools

    def deco(f):
        @functools.wraps(f)
        def w(hs, *a, **k):
            if not hasattr(hs, "reserve"):
                return f(hs, *a, **k)
            from .live import LEASE_TTL
            l = hs.lease()
            held = bool(l and l["owner"] == hs.owner)
            ok, msg = hs.reserve(task(*a, **k), ttl or LEASE_TTL)
            if not ok:
                return {"ok": False, "error": msg, "busy": True}
            try:
                return f(hs, *a, **k)
            finally:
                if end or (not held and not keep):
                    hs.release()
        return w
    return deco

def next_version_path(path, tag):
    """'/x/Song_k10.dorico', 'TR-m3' -> '/x/Song_k10_TR-m3.dorico' (with _2, _3 ... if taken)."""
    base, ext = os.path.splitext(path)
    out = "%s_%s%s" % (base, tag, ext)
    n = 2
    while os.path.exists(out):
        out = "%s_%s_%d%s" % (base, tag, n, ext)
        n += 1
    return out


def layout_condensing(project, layout_name):
    d = project.doc
    for l in d.children(d.child(d.child(d.root, "layouts"), "array")):
        if d.get(l, "layoutName") == layout_name:
            for x in d.walk(l):
                if x[0] == "a" and d.name(x) == "enableCondensing":
                    return d.val(x) == "true"
            return False
    raise KeyError("no layout named %r" % layout_name)


def pitch_shift_report(before, after):
    """Per instrument: Counter of pitch differences between two versions of a project (same note order)."""
    out = {}
    for k, ins in before.instruments.items():
        if k not in after.instruments:
            continue
        c = collections.Counter(y.pitch - x.pitch for x, y in zip(before.notes(k), after.notes(k)))
        out[ins.player_name + (" / " + ins.name if ins.name != ins.player_name else "")] = (ins.unpitched, dict(c))
    return out


@reserved(lambda local_path, *a, **k: "transpose %s" % os.path.basename(local_path))
def transpose_score(hs, local_path, interval, direction, mac_path=None, layout="Full score",
                    check_ranges=True, out_path=None, editable="galley"):
    """
    Transpose a whole project in Dorico and check the result.

    hs          live.Hammerspoon
    local_path  the project as seen by this process; mac_path: the same file as seen by the Mac
                (default: local_path, when running on the Mac)
    interval    'm3', 'P5', ...; direction 'up' / 'down'

    Steps: copy -> open copy -> switch to `layout` -> make every staff editable -> select all ->
    Write > Transpose -> restore the view -> save -> verify every pitched note moved by the interval ->
    range check with proposals.

    editable: how condensed staves (which Dorico does not edit) are opened up:
      "galley"     - View > Galley View, which shows every instrument on its own staff (default)
      "condensing" - switch the layout's condensing off and on again (Edit.ToggleLayoutCondensing)
    """
    from .live import interval_notes
    semis = interval_notes(interval, direction)[1]["semitones"]
    out_local = out_path or next_version_path(local_path, "TR%s%s" % ("-" if semis < 0 else "+", interval))
    shutil.copy2(local_path, out_local)
    mac_dir = os.path.dirname(mac_path or local_path)
    out_mac = os.path.join(mac_dir, os.path.basename(out_local))
    before = Project(local_path)
    condensed = layout_condensing(before, layout)
    steps = []

    def step(name, result):
        steps.append((name, result))
        return result

    open_now = step("check open projects", hs.projects())
    if open_now:
        return {"ok": False, "error": "another project is open in Dorico (%s); close it first - the bridge works on one "
                "project at a time and never closes the user's work" % ", ".join(open_now), "steps": steps}
    ok, text = step("open copy", hs.open(out_mac))
    if not ok or "ERROR" in text:
        return {"ok": False, "error": "could not open %s: %s" % (out_mac, text), "steps": steps}
    nlayouts = len(before.doc.find("layout")) + 2
    sw = step("switch layout", hs.switch_layout(layout, nlayouts))
    if not sw[0]:
        return {"ok": False, "error": "could not show layout %r: %s" % (layout, sw[1]), "steps": steps}
    if editable == "galley":
        step("galley view", hs.run("return tostring(DB.selectMenu({'View', 'Galley View'}))", 30))
    elif condensed:
        step("condensing off", hs.command("Edit.ToggleLayoutCondensing"))
    r = step("transpose", hs.transpose(interval, direction))
    if editable == "galley":
        step("page view", hs.run("return tostring(DB.selectMenu({'View', 'Page View'}))", 30))
    elif condensed:
        step("condensing on", hs.command("Edit.ToggleLayoutCondensing"))
    if not r or not r.get("ok"):
        hs.close_all(discard=True)
        return {"ok": False, "error": "transpose dialog: %s" % (r or {}).get("error"), "steps": steps}
    sv = step("save", hs.save())
    if not sv[0]:
        return {"ok": False, "error": "Dorico did not save: %s (project left open, unsaved)" % sv[1], "steps": steps}
    time.sleep(2)
    after = Project(out_local)
    shifts = pitch_shift_report(before, after)
    wrong = {k: c for k, (unp, c) in shifts.items() if c and ((not unp and set(c) != {semis}) or (unp and set(c) != {0}))}
    report = {"ok": not wrong, "file": out_local, "interval": interval, "direction": direction, "semitones": semis,
              "condensing_was_on": condensed, "editable_via": editable, "instruments_checked": len(shifts), "not_transposed_as_expected": wrong,
              "steps": [(n, str(x)[:200]) for n, x in steps]}
    if check_ranges:
        res = _ranges.check_ranges(after)
        report["range_errors"] = res["summary"]["errors"]
        report["range_warnings"] = res["summary"]["warnings"]
        report["range_report"] = _ranges.format_report(res)
    return report


# ---------------------------------------------------------------------- learning sessions

NOISE_COMMANDS = ("View.CentreSelection", "Edit.GoToPage", "Edit.GoTo?", "File.AutoSave", "Script.RunLastScript",
                  "Play.SetProjectAudioEngineState", "Play.PostLoadFixup", "Video.ShowWindow", "Window.ShowToolbar",
                  "Play.StopScrubPlayback")
NOISE_PATHS = ("/playModeData", "/printingModeData", "/playModeDataExtra", "/cycleLocators", "/info/lastSavedDate")


def _sessions(knowledge):
    return knowledge.load("sessions.json", {})


@reserved(lambda knowledge, source_local, name, *a, **k: "learning session %s" % name, ttl=1800, keep=True)
def learn_begin(hs, knowledge, source_local, name, source_mac=None):
    """
    Start a learning session: copy `source` to <dir>/_learning/<name>/work.dorico, open the copy in Dorico,
    keep a 'before' copy and mark the log. The user then does ONE thing in Dorico (by hand); learn_end()
    records what Dorico executed and what changed in the file. The original is never opened.
    """
    open_now = hs.projects()
    if open_now:
        return {"ok": False, "error": "close the open project first (%s)" % ", ".join(open_now)}
    d_local = os.path.join(os.path.dirname(source_local), "_learning", name)
    d_mac = os.path.join(os.path.dirname(source_mac or source_local), "_learning", name)
    if os.path.exists(d_local):
        return {"ok": False, "error": "session %r exists (%s); choose another name" % (name, d_local)}
    os.makedirs(d_local)
    work = os.path.join(d_local, "work.dorico")
    shutil.copy2(source_local, work)
    ok, text = hs.open(os.path.join(d_mac, "work.dorico"))
    if not ok or "ERROR" in text:
        return {"ok": False, "error": "could not open the copy: %s" % text}
    ok, text = hs.save()                         # the 'before' state is what Dorico itself writes
    if not ok:
        return {"ok": False, "error": "could not save the copy before the session: %s" % text}
    time.sleep(1)
    shutil.copy2(work, os.path.join(d_local, "before.dorico"))
    mark = hs.log_mark()
    knowledge.version = knowledge.version or hs.dorico_version()
    s = _sessions(knowledge)
    s[name] = {"dir": d_local, "mac_dir": d_mac, "mark": mark, "source": source_local,
               "dorico": knowledge.version, "started": time.strftime("%Y-%m-%d %H:%M")}
    knowledge.save("sessions.json", s)
    return {"ok": True, "session": name, "dir": d_local,
            "next": "Do the one thing you want the bridge to learn in Dorico now (in this copy), then run learn_end(%r)." % name}


@reserved(lambda knowledge, name, *a, **k: "learning session %s" % name, end=True)
def learn_end(hs, knowledge, name, description=""):
    """Finish a session: commands from the log, save, tree diff, draft FINDING.md. Leaves the copy open."""
    from .diff import diff
    s = _sessions(knowledge)
    if name not in s:
        return {"ok": False, "error": "no session %r" % name}
    sess = s[name]
    cmds = [c["command"] for c in (hs.commands_since(int(sess["mark"])) or [])]
    useful = [c for c in cmds if not c.startswith(NOISE_COMMANDS)]
    ok, text = hs.save()
    if not ok:
        return {"ok": False, "error": "Dorico did not save: %s" % text, "commands": useful}
    time.sleep(1)
    d = sess["dir"]
    after = os.path.join(d, "after.dorico")
    shutil.copy2(os.path.join(d, "work.dorico"), after)
    before = os.path.join(d, "before.dorico")
    changes = {}
    for member in ("score.dtn", "scorelibrary.dtn"):
        lines = [l for l in diff(before, after, member) if not any(x in l.split(" ", 2)[1] for x in NOISE_PATHS)]
        changes[member] = lines
    knowledge.add_commands(useful, "observed")
    gen = [l for l in changes["score.dtn"] if "/idGenerators/" in l]
    body = [l for l in changes["score.dtn"] if "/idGenerators/" not in l]
    md = ["# Finding: %s" % name, "",
          "- Dorico: %s" % sess.get("dorico"), "- Date: %s" % sess.get("started"),
          "- What was done: %s" % (description or "(describe the action here)"),
          "- Files: `before.dorico`, `after.dorico` (Dorico saved both)", "",
          "## Commands Dorico executed", "", "```"] + (useful or ["(none logged - dialog commands are logged without parameters)"]) + ["```", "",
          "## What changed in score.dtn (%d lines; id counters: %d)" % (len(body), len(gen)), "", "```"] + body[:400] + \
         (["... %d more lines" % (len(body) - 400)] if len(body) > 400 else []) + ["```", ""]
    if changes["scorelibrary.dtn"]:
        md += ["## What changed in scorelibrary.dtn", "", "```"] + changes["scorelibrary.dtn"][:200] + ["```", ""]
    md += ["## Draft for dorico-file-format/SPEC.md", "",
           "### XXX-n · <one-line claim>",
           "`Hypothesis` · %s · fixture: <F..> · check `XXX-n` · repro: pending" % sess.get("dorico"), "",
           "<What the change above shows, in one paragraph. Name the records and values.>", "",
           "*Verify:* repeat this session on the fixture: `dorico-bridge learn begin FIXTURE NAME`, do the same action, "
           "`learn end NAME`; the diff must show the lines above.", "",
           "## Draft for dorico-bridge", "",
           "- KNOWLEDGE.md row if Dorico behaved unexpectedly (status Observed).",
           "- Catalog entry: live (command%s above) or file (edit the records above), status implemented until tested.",
           "",
           "## Checklist", "",
           "- [ ] Claim written as one testable sentence; status Hypothesis",
           "- [ ] Check added to experiments/run.py",
           "- [ ] Fixture recipe exists or added",
           "- [ ] Repeated once more (same result) -> Observed; predicted and written by a tool, Dorico agrees -> Confirmed",
           "- [ ] Optional: share it - `dorico-bridge contribute %s` (checks, then a pull request with --yes)" % name]
    path = os.path.join(d, "FINDING.md")
    with open(path, "w") as f:
        f.write("\n".join(md) + "\n")
    sess["finished"] = time.strftime("%Y-%m-%d %H:%M")
    knowledge.save("sessions.json", s)
    from .contribute import SHARE_HINT
    return {"ok": True, "finding": path, "commands": useful, "changed_lines": len(body),
            "library_changed_lines": len(changes["scorelibrary.dtn"]), "id_counter_changes": gen,
            "share": SHARE_HINT % name}


# ---------------------------------------------------------------------- fixtures (dorico-file-format)

@reserved(lambda build_dir_mac, name, *a, **k: "build fixture %s" % name)
def make_fixture(hs, build_dir_mac, name, bars, out_mac, steps_local=None, step_delay=0.6):
    """
    Build a dorico-file-format fixture: Hub > Empty project (4/4, `bars` bars), run build/<name>.lua through
    Dorico's Lua, send the Remote Control commands of build/<name>.steps.json (if any), save to `out_mac`.
    Requires no other project open. Returns a report dict.
    """
    import json as _json
    if hs.projects():
        return {"ok": False, "error": "close the open project first (%s)" % ", ".join(hs.projects())}
    ok, title = hs.run("return tostring(DB.newProject({bars = %d}))" % int(bars), 150)
    if not ok or title.strip() == "nil":
        return {"ok": False, "error": "new project: %s" % title}
    out_file = out_mac.rsplit("/", 1)[0] + "/.fixture_result.txt"
    lua = ('FX_DIR = %s\nNO_SAVE = true\nlocal r = dofile(FX_DIR .. %s)\n'
           'local f = io.open(%s, "w"); f:write(tostring(r)); f:close()'
           % (_json.dumps(build_dir_mac.rstrip("/") + "/", ensure_ascii=False), _json.dumps(name + ".lua"),
              _json.dumps(out_file, ensure_ascii=False)))
    ok, res = hs.run("return tostring(DB.doricoLua(%s, %s, 60))" % (_json.dumps(lua, ensure_ascii=False),
                                                                   _json.dumps(out_file, ensure_ascii=False)), 120)
    report = {"ok": False, "project": title.strip(), "build": res.strip(), "steps": []}
    if steps_local and os.path.exists(steps_local):
        steps = _json.load(open(steps_local))["steps"]
        hs.run("DB.activate(); return 1", 20)
        for c in steps:
            if isinstance(c, dict) and "press" in c:          # {"press": "OK", "window": "<dialog title>"}
                ok2, t2 = hs.run("local w = DB.findWindow(%s, 40); if not w then return 'no window' end "
                                 "return tostring(DB.pressTitled(w, %s))" % (_json.dumps(c["window"]), _json.dumps(c["press"])), 60)
                report["steps"].append((c, t2.strip(), None))
            else:
                r = hs.remote([{"command": c}])[0] or {}
                report["steps"].append((c, r.get("code"), r.get("detail")))
            time.sleep(step_delay)
    save_lua = ('dofile(%s .. "_lib.lua")\nlocal ok = FX.app:save(FX.score, %s)\n'
                'local f = io.open(%s, "w"); f:write(tostring(ok)); f:close()'
                % (_json.dumps(build_dir_mac.rstrip("/") + "/", ensure_ascii=False), _json.dumps(out_mac, ensure_ascii=False),
                   _json.dumps(out_file, ensure_ascii=False)))
    ok, saved = hs.run("return tostring(DB.doricoLua(%s, %s, 60))" % (_json.dumps(save_lua, ensure_ascii=False),
                                                                     _json.dumps(out_file, ensure_ascii=False)), 120)
    report["saved"] = saved.strip()
    report["ok"] = saved.strip() == "true"
    hs.close_all(discard=True)
    return report


# ---------------------------------------------------------------------- PDF export into a chosen folder

@reserved(lambda source_local, *a, **k: "export PDFs of %s" % os.path.basename(source_local))
def export_pdfs(hs, source_local, dest_local, dest_mac, layouts=None):
    """
    Export the PDFs of a project into `dest` without touching the project or its usual export folder:
    copy it into dest/_source/ with every export folder set to dest (KNOWLEDGE LIVE-24), open the copy,
    Print.ExportAllLayoutsAsPDF, close the copy. layouts: report only these layouts' files (all are exported).
    Requires no other project open. Returns {'ok', 'pdfs': [file names], 'log_errors', 'seconds': {step: s}}.
    On the Mac itself, a `dest` on a mounted share (/Volumes/...) gets the PDFs at the end, copied from a folder on
    the Mac's own disk: Dorico writes one file after another and waits for the share each time (30.12.2026).
    """
    if dest_local == dest_mac and sys.platform == "darwin" and os.path.realpath(dest_local).startswith("/Volumes/"):
        return _export_pdfs_via_disk(hs, source_local, dest_local, layouts)
    t0, seconds = time.time(), {}

    def step(name):
        nonlocal t0
        seconds[name], t0 = round(time.time() - t0, 1), time.time()
    from .layout import copy_with_export_folder
    if hs.projects():
        return {"ok": False, "error": "close the open project first (%s)" % ", ".join(hs.projects())}
    os.makedirs(os.path.join(dest_local, "_source"), exist_ok=True)
    name = os.path.basename(source_local)
    copy_local = os.path.join(dest_local, "_source", name)
    copy_with_export_folder(source_local, copy_local, dest_mac.rstrip("/"))
    before = set(os.listdir(dest_local))
    ok, text = hs.open(dest_mac.rstrip("/") + "/_source/" + name)
    if not ok or "ERROR" in text:
        return {"ok": False, "error": "could not open the copy: %s" % text}
    step("open")
    ok, text = hs.command("Print.ExportAllLayoutsAsPDF", wait=240, via="auto")
    step("export")
    _projects_when_ready(hs, wait=2)                  # a big project keeps Dorico busy for some time after the export
    hs.close_all(discard=[os.path.splitext(name)[0]])
    step("close")
    stray = [f for f in os.listdir(os.path.join(dest_local, "_source")) if f.endswith(".pdf")]
    for f in stray:                                   # layouts without an export entry go next to the project
        os.replace(os.path.join(dest_local, "_source", f), os.path.join(dest_local, f))
    pdfs = sorted(f for f in set(os.listdir(dest_local)) - before if f.endswith(".pdf"))
    if layouts:                                       # Dorico names files "<project> [NN <layout>].pdf"
        pdfs = [f for f in pdfs if any(f[:-4].endswith(" %s]" % l) or f[:-4].endswith("[%s]" % l) for l in layouts)]
    return {"ok": ok and text.startswith("done"), "pdfs": pdfs, "dest": dest_local, "log": text.strip()[:300],
            "seconds": seconds}


def _export_pdfs_via_disk(hs, source, dest, layouts):
    from concurrent.futures import ThreadPoolExecutor
    root = os.path.expanduser("~/.dorico-bridge/export-tmp")
    os.makedirs(root, exist_ok=True)
    work = tempfile.mkdtemp(prefix="pdf-", dir=root)
    try:
        r = export_pdfs(hs, source, work, work, layouts)
        t0 = time.time()
        os.makedirs(dest, exist_ok=True)
        with ThreadPoolExecutor(8) as pool:                # a share answers slowly, but several files at once
            list(pool.map(lambda f: shutil.copyfile(os.path.join(work, f), os.path.join(dest, f)), r.get("pdfs") or []))
        if "seconds" in r:
            r["seconds"]["copy"] = round(time.time() - t0, 1)
        r["dest"] = dest
        return r
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _projects_when_ready(hs, tries=9, wait=10):
    """hs.projects(), waiting while the Hammerspoon runner is busy: right after a queue job is preempted the runner
    may still be closing its work copies or reloading, and the first calls time out."""
    for i in range(tries):
        try:
            return hs.projects()
        except RuntimeError as e:
            if "TIMEOUT" not in str(e) or i == tries - 1:
                raise
            time.sleep(wait)


def roundtrip(hs, plan, fixture_local, work_local, work_mac=None, report_problems=True):
    """
    Does Dorico keep a file edit? Apply `plan` offline to a copy of `fixture_local` in `work_local`, open the
    copy in Dorico, save it, close it and read the saved file back. Items still as planned are accepted by Dorico;
    the others (and edits Dorico could not open) go to the problem list. Requires no other project open.
    Returns {"ok", "applied", "kept", "lost", "out", "log"}.
    """
    from . import apply as AP
    open_now = _projects_when_ready(hs)
    if open_now:
        return {"ok": False, "error": "close the open project first (%s)" % ", ".join(open_now)}
    stamp = time.strftime("%Y%m%d-%H%M%S")                  # one folder per run: copies of an earlier run stay apart
    work_local = os.path.join(work_local, stamp)
    if work_mac:
        work_mac = work_mac.rstrip("/") + "/" + stamp
    os.makedirs(work_local, exist_ok=True)
    base = os.path.splitext(os.path.basename(fixture_local))[0]
    src = os.path.join(work_local, "rt-%s_k00.dorico" % base)
    shutil.copy(fixture_local, src)
    res = AP.apply(plan, src, report_problems=False)
    if not res["out"]:
        return {"ok": False, "error": "nothing to apply", "failed": res["failed"]}
    name = os.path.basename(res["out"])
    mac = (work_mac.rstrip("/") + "/" + name) if work_mac else res["out"]
    ok, text = hs.open(mac)
    if not ok or "ERROR" in text:
        if report_problems:
            from . import problems
            problems.report_failures(fixture_local, [dict(i, error="Dorico could not open the edited copy: %s"
                                                          % text[:200]) for i in res["changed"]], source="parity")
        return {"ok": False, "error": "Dorico could not open the copy: %s" % text, "applied": res["changed"]}
    hs.save()
    hs.close_all(discard=[])
    from .model import Project
    after = AP.plan_diff(plan, Project(res["out"], flow_index=int(AP.load_plan(plan).get("flow", 1)) - 1))
    lost = [i for i in after if not i["ok"] and i["kind"] not in ("chords", "step")
            and (i["kind"], i["target"]) in {(c["kind"], c["target"]) for c in res["changed"]}]
    kept = [c for c in res["changed"] if (c["kind"], c["target"]) not in {(l["kind"], l["target"]) for l in lost}]
    if report_problems and lost:
        from . import problems
        problems.report_failures(fixture_local, [dict(i, error="Dorico did not keep the file edit after open + save")
                                                 for i in lost], source="parity")
    return {"ok": not lost, "applied": res["changed"], "kept": kept, "lost": lost, "out": res["out"],
            "log": text.strip()[:300]}
