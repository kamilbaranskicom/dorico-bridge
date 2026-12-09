"""Block 7: Systematically sweep Dorico parameterized Remote Control commands with safe bindings + DTN diff."""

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

UNSAFE_PREFIXES = ("File.", "Application.", "Video.", "Audio.", "Print.")
UNSAFE_SUBSTRS = (
    "Delete", "Dialog", "Initiate", "Show", "Open", "Export", "Import", "Choose",
    "Remove", "Reset", "Quit", "Close", "Record", "Playback", "Start", "Stop",
)

SAFE_PARAM_VALUES = {
    "FlowID": "0",
    "LayoutID": "0",
    "PlayerID": "0",
    "PlayerGroupID": "0",
    "InstrumentID": "0",
    "OpenScoreID": "0",
    "LayoutIDArray": "0",
    "FlowIDArray": "0",
    "PlayerIDArray": "0",
    "InstrumentIDArray": "0",
    "Set": "true",
    "enabled": "true",
    "UseLocalOverride": "true",
    "IsLayoutSpecific": "true",
    "kAnimate": "false",
    "Value": "1",
    "Text": "Atlas",
    "Name": "Atlas",
    "ShortName": "Atl",
    "Definition": "mf",
    "PageIndex": "0",
    "FrameIndexOnPage": "0",
    "SlotID": "0",
    "ScoreLayoutViewID": "0",
    "ScoreLayoutViewContainerID": "0",
    "ScoreInstrumentID": "0",
    "Position": "1/4",
    "EndPosition": "1/2",
    "Index": "0",
    "DestinationIndex": "0",
}


def is_safe_param_command(cmd):
    """Return True if a command from getcommands is parameterized and safe for unattended probing."""
    name = cmd.get("name") or ""
    if not (cmd.get("requiredParameters") or cmd.get("optionalParameters")):
        return False
    if any(name.startswith(p) for p in UNSAFE_PREFIXES):
        return False
    if any(s in name for s in UNSAFE_SUBSTRS):
        return False
    return True


def build_param_queue(commands_json):
    """Build deterministic {key, command, url, params} list for safe parameterized Dorico commands."""
    data = DB._read_json(commands_json) if isinstance(commands_json, str) else commands_json
    cmds = (data or {}).get("commands") or []
    queue = []
    for c in cmds:
        if not is_safe_param_command(c):
            continue
        name = c["name"]
        req = list(c.get("requiredParameters") or [])
        opt = list(c.get("optionalParameters") or [])
        params = {}
        unknown_req = False
        for p in req:
            if p not in SAFE_PARAM_VALUES:
                unknown_req = True
                break
            params[p] = SAFE_PARAM_VALUES[p]
        if unknown_req:
            continue
        for p in opt[:2]:
            if p in SAFE_PARAM_VALUES and p not in params:
                params[p] = SAFE_PARAM_VALUES[p]
        url = SEL.cmd_url(name, **params)
        queue.append({
            "key": "param|" + url,
            "command": name,
            "url": url,
            "params": params,
            "required": req,
            "optional": opt,
        })
    return queue


def _all_done_keys(param_dir):
    done = set()
    if not os.path.isdir(param_dir):
        return done
    for fname in sorted(os.listdir(param_dir)):
        if fname.startswith(".") or not fname.endswith(".jsonl"):
            continue
        for rec in A.read_records(os.path.join(param_dir, fname)):
            if rec.get("key"):
                done.add(rec["key"])
    return done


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
    DB.publish_task(www, "atlas-param-commands", {
        "id": "atlas-param-commands",
        "title": "Block 7: Parameterized Commands Sweep",
        "kind": "atlas-param-commands",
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
            www, "block-7-param-commands",
            status="done" if finished else "running",
            progress="%d / %d (%d changed)" % (done, total, changed),
            rate="%.1f cmds/min" % rate if rate else "",
            eta=eta_txt + (" (at %s)" % eta_at if eta_at else ""),
        )
    except (OSError, ValueError):
        pass


def build_param_summary(param_dir):
    by_cmd = {}
    total = 0
    changed = 0
    for fname in sorted(os.listdir(param_dir)) if os.path.isdir(param_dir) else []:
        if fname.startswith(".") or not fname.endswith(".jsonl"):
            continue
        for r in A.read_records(os.path.join(param_dir, fname)):
            total += 1
            if r.get("changed"):
                changed += 1
            cmd = r.get("command") or ""
            if cmd:
                by_cmd[cmd] = {
                    "url": r.get("url"),
                    "code": r.get("code"),
                    "changed": bool(r.get("changed")),
                    "diff_lines": (r.get("diff_lines") or [])[:10],
                }
    return {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "total": total, "changed": changed, "commands": by_cmd}


def run_param_commands_atlas(hs, atlas, fixtures_dir, work_dir, www=None, fixture="F08-chords.dorico",
                             from_end=False, max_commands=None, keep_awake=True, log=print):
    """Execute safe parameterized Dorico commands with DTN diff + Undo, resumable across hosts."""
    cmds_json = os.path.join(atlas, "api", "commands.json")
    if not os.path.isfile(cmds_json):
        raise SystemExit("missing %s; dump RemoteControl getcommands first" % cmds_json)
    queue = build_param_queue(cmds_json)
    if from_end:
        queue.reverse()
    if max_commands is not None:
        queue = queue[:max_commands]

    param_dir = os.path.join(atlas, "param_commands")
    os.makedirs(param_dir, exist_ok=True)
    out_jsonl = os.path.join(param_dir, A.host() + ".jsonl")
    done_keys = _all_done_keys(param_dir)

    awake = None
    if keep_awake and sys.platform == "darwin":
        try:
            awake = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
        except OSError:
            awake = None

    started = time.monotonic()
    total = len(queue)
    done_count = 0
    changed_count = 0
    lab = X.Lab(hs, fixtures_dir, work_dir)
    bench = lab.bench(fixture)

    try:
        bench.open()
        SEL.select(hs, kind="notes", mode="write")
        ok_save, _ = bench._save()
        before = bench._snap("before") if ok_save else {}

        for item in queue:
            if item["key"] in done_keys:
                done_count += 1
                continue
            mark = hs.log_mark()
            try:
                r = (hs.remote([{"command": item["url"]}], timeout=25) or [{}])[0] or {}
                code = r.get("detail") or r.get("code") or "?"
            except Exception as e:  # noqa: BLE001
                code = "error: %s" % str(e)[:120]

            lines = []
            if code == "kOK":
                ok2, _ = bench._save()
                diff_res = X.two_member_diff(before, bench._snap("after")) if (ok_save and ok2) else {}
                lines = S.changed_lines({"diff": diff_res})
                if lines:
                    hs.command("Edit.Undo", via="remote")
                    ok_re, _ = bench._save()
                    if ok_re:
                        before = bench._snap("before")
            errs = hs.log_errors_in(hs.log_since(mark)) if hasattr(hs, "log_errors_in") else []

            rec = {
                "key": item["key"],
                "command": item["command"],
                "url": item["url"],
                "params": item["params"],
                "fixture": fixture,
                "host": A.host(),
                "code": code,
                "changed": bool(lines),
                "diff_lines": S.compact(lines, 40),
                "log_errors": errs,
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            with open(out_jsonl, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done_keys.add(item["key"])
            done_count += 1
            if lines:
                changed_count += 1
            _publish_status(www, done_count, total, changed_count, started, current=item["command"])
            log("param %d/%d %s -> %s (%d diff lines)" % (done_count, total, item["command"], code, len(lines)))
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

    summary = build_param_summary(param_dir)
    DB._atomic_json(os.path.join(param_dir, "summary.json"), summary)
    _publish_status(www, done_count, total, changed_count, started, finished=True)
    log("param commands done: %d/%d (%d changed)" % (done_count, total, changed_count))
    return summary
