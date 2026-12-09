"""Block 5: systematically probe Dorico Properties panel switches/values via Remote Control + file diff."""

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

DEFAULT_CONTEXTS = [
    ("F08-chords.dorico", "write", "notes"),
    ("F08-chords.dorico", "engrave", "notes"),
    ("F08-chords.dorico", "write", "chord_symbols"),
    ("A1-lyrics-percussion.dorico", "write", "lyrics"),
    ("A1-lyrics-percussion.dorico", "write", "notes"),
    ("A2-cues-divisi-harp.dorico", "write", "cues"),
    ("A2-cues-divisi-harp.dorico", "write", "dynamics"),
    ("A3-chords-evergreen.dorico", "write", "chord_symbols"),
    ("A4-bigband-slashes.dorico", "write", "slurs"),
    ("A5-voltas-barnums.dorico", "write", "rehearsal_marks"),
    ("A5-voltas-barnums.dorico", "write", "tempos"),
    ("A6-tablature-bends.dorico", "write", "playing_techniques"),
    ("F09-cross-staff.dorico", "write", "clefs"),
    ("F02-flute.dorico", "write", "time_signatures"),
    ("F02-flute.dorico", "write", "key_signatures"),
]


def test_values_for(prop):
    """Return safe probe values for a Dorico property entry from getproperties."""
    vt = prop.get("valueType") or ""
    enums = prop.get("enumValues") or []
    if enums:
        return list(enums[:3])
    if vt == "kBool":
        return ["true", "false"]
    if vt == "kBoolAsNull":
        return ["true"]
    if vt in ("kInt", "kPlaybackTicks"):
        return ["2"]
    if vt in ("kDouble", "kFloat", "kStaveUnit", "kFraction"):
        return ["1.5"] if vt in ("kDouble", "kFloat") else ["1/2"]
    if vt == "kRangeString":
        return ["1"]
    if vt in ("kString",):
        return ["Atlas"]
    if vt == "kNull":
        return ["true"]
    return ["1"]


def set_property(hs, prop_name, value=None, enable=True, scope=None):
    """Enable and/or change a property on the current Dorico selection and return updated getproperties."""
    cmds = []
    if scope == "local":
        cmds.append("Edit.PropertiesSetLocal")
    elif scope == "global":
        cmds.append("Edit.PropertiesSetGlobal")
    if enable is not None:
        cmds.append(SEL.cmd_url("UI.InvokePropertyEnableSwitch", Type=prop_name, Value="true" if enable else "false"))
    if value is not None:
        cmds.append(SEL.cmd_url("UI.InvokePropertyChangeValue", Type=prop_name, Value=value))
    if cmds:
        hs.run_each(cmds, wait=4)
    return SEL.get_properties(hs)


def _load_done_keys(path):
    done = set()
    if not os.path.isfile(path):
        return done
    for rec in A.read_records(path):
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
    DB.publish_task(www, "atlas-properties", {
        "id": "atlas-properties",
        "title": "Block 5: Properties Panel Atlas",
        "kind": "atlas-properties",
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
        "note": current or ("%d changed the file" % changed),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    try:
        DB.update_stage(
            www, "block-5-properties-atlas",
            status="done" if finished else "running",
            progress="%d / %d (%d changed)" % (done, total, changed),
            rate="%.1f trials/min" % rate if rate else "",
            eta=eta_txt + (" (at %s)" % eta_at if eta_at else ""),
        )
    except (OSError, ValueError):
        pass


def build_properties_summary(prop_dir):
    by_name = {}
    for fname in sorted(os.listdir(prop_dir)) if os.path.isdir(prop_dir) else []:
        if fname.startswith(".") or not fname.endswith(".jsonl"):
            continue
        for r in A.read_records(os.path.join(prop_dir, fname)):
            nm = r.get("name") or ""
            if not nm:
                continue
            ent = by_name.setdefault(nm, {
                "name": nm,
                "displayName": r.get("displayName") or "",
                "valueType": r.get("valueType") or "",
                "contexts": [],
                "trials": 0,
                "changed": 0,
                "diff_lines": [],
            })
            ent["trials"] += 1
            ctx = "%s:%s" % (r.get("mode"), r.get("kind"))
            if ctx not in ent["contexts"]:
                ent["contexts"].append(ctx)
            if r.get("changed"):
                ent["changed"] += 1
                for l in (r.get("diff_lines") or [])[:6]:
                    if l not in ent["diff_lines"] and len(ent["diff_lines"]) < 12:
                        ent["diff_lines"].append(l)
    return {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "properties": len(by_name),
        "changed_properties": sum(1 for v in by_name.values() if v["changed"] > 0),
        "items": by_name,
    }


def _find_fixture(spec_fx, atlas, name):
    for root in (os.path.join(atlas, "fixtures"), spec_fx):
        if root and os.path.isfile(os.path.join(root, name)):
            return os.path.dirname(os.path.join(root, name))
    return spec_fx


def run_properties_atlas(hs, atlas, fixtures_dir, work_dir, www=None, contexts=None, max_props=None,
                         keep_awake=True, log=print):
    """Explore Dorico selection Properties across curated contexts, diffing score.dtn per change."""
    prop_dir = os.path.join(atlas, "properties")
    os.makedirs(prop_dir, exist_ok=True)
    out_jsonl = os.path.join(prop_dir, A.host() + ".jsonl")
    done_keys = _load_done_keys(out_jsonl)
    ctx_list = list(contexts or DEFAULT_CONTEXTS)

    awake = None
    if keep_awake and sys.platform == "darwin":
        try:
            awake = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
        except OSError:
            awake = None

    started = time.monotonic()
    total_trials = 0
    changed_trials = 0
    lab_cache = {}

    try:
        for fx_name, mode, kind in ctx_list:
            if max_props is not None and total_trials >= max_props:
                break
            fx_root = _find_fixture(fixtures_dir, atlas, fx_name)
            if not fx_root or not os.path.isfile(os.path.join(fx_root, fx_name)):
                log("properties skip missing fixture %s" % fx_name)
                continue
            lab = lab_cache.get(fx_root)
            if lab is None:
                lab = lab_cache[fx_root] = X.Lab(hs, fx_root, work_dir)
            bench = lab.bench(fx_name)
            try:
                try:
                    bench.open()
                except Exception as e:  # noqa: BLE001
                    log("properties open failed %s: %s" % (fx_name, e))
                    continue
                sel = SEL.select(hs, kind=kind, mode=mode)
                props = sel.get("properties") or []
                log("properties %s [%s/%s]: selected=%s count=%d" % (fx_name, mode, kind, sel.get("hasSelection"), len(props)))
                if not sel.get("hasSelection") or not props:
                    continue

                ok_save, _ = bench._save()
                before = bench._snap("before") if ok_save else {}
                for p in props:
                    if max_props is not None and total_trials >= max_props:
                        break
                    pname = p.get("name") or ""
                    if not pname or p.get("valueType") == "kNull":
                        continue
                    for val in test_values_for(p):
                        if max_props is not None and total_trials >= max_props:
                            break
                        key = "prop|%s|%s|%s|%s|%s" % (mode, kind, pname, val, fx_name)
                        if key in done_keys:
                            continue
                        mark = hs.log_mark()
                        set_property(hs, pname, value=val, enable=True)
                        ok2, _ = bench._save()
                        diff_res = X.two_member_diff(before, bench._snap("after")) if (ok_save and ok2) else {}
                        lines = S.changed_lines({"diff": diff_res})
                        errs = hs.log_errors_in(hs.log_since(mark)) if hasattr(hs, "log_errors_in") else []
                        hs.command("Edit.Undo", via="remote")
                        # Re-apply selection in case undo cleared it
                        SEL.select(hs, kind=kind, mode=mode)
                        before_ok, _ = bench._save()
                        if before_ok:
                            before = bench._snap("before")

                        rec = {
                            "key": key,
                            "name": pname,
                            "displayName": p.get("displayName") or "",
                            "valueType": p.get("valueType") or "",
                            "value": val,
                            "mode": mode,
                            "kind": kind,
                            "fixture": fx_name,
                            "host": A.host(),
                            "changed": bool(lines),
                            "diff_lines": S.compact(lines, 40),
                            "log_errors": errs,
                            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        with open(out_jsonl, "a", encoding="utf-8") as f:
                            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        done_keys.add(key)
                        total_trials += 1
                        if lines:
                            changed_trials += 1
                        _publish_status(www, total_trials, max(total_trials + 10, max_props or 120),
                                        changed_trials, started, current="%s=%s (%s)" % (pname, val, kind))
                        log("  prop %s=%s -> %d diff lines" % (pname, val, len(lines)))
            finally:
                try:
                    hs.close_all(discard=True)
                except Exception:  # noqa: BLE001
                    pass
    finally:
        if awake is not None:
            try:
                awake.terminate()
            except OSError:
                pass

    summary = build_properties_summary(prop_dir)
    DB._atomic_json(os.path.join(prop_dir, "summary.json"), summary)
    _publish_status(www, total_trials, total_trials, changed_trials, started, finished=True)
    log("properties atlas done: %d trials (%d changed)" % (total_trials, changed_trials))
    return summary
