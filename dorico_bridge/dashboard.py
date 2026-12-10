"""Cluster web dashboard for Dorico discovery tasks and on-demand multi-monitor screenshots."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time

from . import atlas as A
from . import discover as D

DEFAULT_PORT = 18765
HOST_STALE_SECONDS = 120
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAST_TASK_FILE = os.path.join(D.DISCOVER_DIR, "last-task.json")
CONTROL_ACTIONS = (
    "screenshot",
    "update",
    "restart_task",
    "start_atlas",
    "start_night",
    "start_dialogs",
    "start_properties",
    "start_popovers",
    "start_param_commands",
    "start_summarize_rev",
    "start_enrich",
    "start_enrich_rev",
    "stop_task",
    "restart_dorico",
    "reload_hs",
    "reboot",
)

DEFAULT_PIPELINE = [
    {
        "id": "block-0-options-atlas",
        "title": "Block 0: Options Atlas (engraving, layout, notation)",
        "owner": "Mac #1 + Mac #2",
        "needs_dorico": True,
        "auto_next": True,
        "status": "running",
        "progress": "",
        "eta": "",
        "note": "Shared queue running on both Macs (~27.6k trials across F08 + A1..A6)",
    },
    {
        "id": "block-1-atlas-diff",
        "title": "Block 1: atlas diff (PDF -> PNG crops & visual diff)",
        "owner": "Mac #2 (offline)",
        "needs_dorico": False,
        "auto_next": True,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Offline PDF comparison & Before|After crop extraction (auto-chained in atlas night)",
    },
    {
        "id": "block-2-merge-labels",
        "title": "Block 2: Merge UI labels & manual links",
        "owner": "Mac #2 (offline)",
        "needs_dorico": False,
        "auto_next": True,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Attach strings_en.qm labels & manual URLs into atlas/labels.json (auto-chained in atlas night)",
    },
    {
        "id": "block-3-qwen-summaries",
        "title": "Block 3: Nightly Qwen option summaries",
        "owner": "Mac #2 (qwen3:30b-a3b)",
        "needs_dorico": False,
        "auto_next": True,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Batch summarize option changes locally via Ollama (auto-chained in atlas night)",
    },
    {
        "id": "block-4-select-primitive",
        "title": "Block 4: Selection primitive select(...)",
        "owner": "Mac #1 (Claude)",
        "needs_dorico": True,
        "auto_next": False,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Jump bar, filters, keyboard navigation, and accessibility",
    },
    {
        "id": "block-5-properties-atlas",
        "title": "Block 5: Properties panel atlas",
        "owner": "Mac #1 + Mac #2",
        "needs_dorico": True,
        "auto_next": False,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Depends on Block 4 selection primitive",
    },
    {
        "id": "block-6-popovers-atlas",
        "title": "Block 6: Popovers grammar atlas",
        "owner": "Mac #1 + Mac #2",
        "needs_dorico": True,
        "auto_next": False,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Depends on Block 4 selection primitive",
    },
    {
        "id": "block-7-param-commands",
        "title": "Block 7: Parameterized commands sweep (412)",
        "owner": "Mac #1 + Mac #2",
        "needs_dorico": True,
        "auto_next": False,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Sweep commands with parameter values from getcommands/logs",
    },
    {
        "id": "block-8-setup-workflows",
        "title": "Block 8: Setup (players, instruments, layouts, flows)",
        "owner": "Mac #1",
        "needs_dorico": True,
        "auto_next": False,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Setup.* commands and Instrument picker via accessibility",
    },
    {
        "id": "block-9-recipes-exam",
        "title": "Block 9: Arranger recipes & final MCP exam",
        "owner": "Claude",
        "needs_dorico": True,
        "auto_next": False,
        "status": "planned",
        "progress": "",
        "eta": "",
        "note": "Verify ~120 arranger recipes and 30-task final exam",
    },
]


def _atomic_write(path, content):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = bytes(content) if isinstance(content, (bytes, bytearray)) else content.encode("utf-8")
    last_err = None
    for attempt in range(3):
        try:
            if os.path.isfile(path) and attempt == 0:
                # Update existing file in place so SMB/Linux permissions on the inode are preserved.
                with open(path, "r+b") as f:
                    f.write(data)
                    f.truncate()
                return
            tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
            with open(tmp, "wb") as f:
                f.write(data)
            try:
                os.chmod(tmp, 0o644)
            except OSError:
                pass
            os.replace(tmp, path)
            return
        except OSError as e:
            last_err = e
            time.sleep(0.15)
    raise last_err


def _atomic_json(path, data):
    _atomic_write(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _safe_name(name):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in str(name or "host")) or "host"


def www_dir(conf, given=None):
    """Resolve the shared dashboard directory (e.g. /Volumes/kb/dorico/www)."""
    if given:
        return given
    conf = conf or {}
    if conf.get("www"):
        return conf["www"]
    base = A.atlas_dir(conf) or conf.get("share")
    return os.path.join(os.path.dirname(base.rstrip("/")), "www") if base else None


def lan_ip():
    """Return the host's primary LAN IPv4 address without sending network traffic."""
    for target in (("192.168.50.3", 80), ("10.255.255.255", 1)):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(target)
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
        finally:
            s.close()
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def _process_running(name):
    if sys.platform != "darwin":
        return None
    try:
        r = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            return True
        if name == "Dorico":
            r = subprocess.run(["pgrep", "-f", r"Dorico [0-9]+\.app/Contents/MacOS/Dorico"],
                               capture_output=True, text=True, timeout=3)
            return r.returncode == 0
        return False
    except (OSError, subprocess.SubprocessError):
        return None


def list_monitors():
    """Return connected displays metadata via macOS system_profiler, if available."""
    if sys.platform != "darwin":
        return []
    try:
        r = subprocess.run(
            ["/usr/sbin/system_profiler", "SPDisplaysDataType", "-json"],
            capture_output=True, text=True, timeout=8,
        )
        if r.returncode != 0 or not r.stdout:
            return []
        data = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    out = []
    for gpu in data.get("SPDisplaysDataType", []):
        for nd in gpu.get("spdisplays_ndrvs", []):
            out.append({
                "index": len(out) + 1,
                "name": nd.get("_name") or ("Display %d" % (len(out) + 1)),
                "resolution": nd.get("_spdisplays_resolution") or nd.get("spdisplays_resolution") or "",
                "main": nd.get("spdisplays_main") == "spdisplays_yes",
            })
    return out


def capture_screens(www, host_name=None, screencapture_bin="/usr/sbin/screencapture", max_displays=8, runner=None):
    """Capture every connected display for host_name on demand into <www>/screens/<host>/."""
    host_name = _safe_name(host_name or A.host())
    out_dir = os.path.join(www, "screens", host_name)
    os.makedirs(out_dir, exist_ok=True)
    run = runner or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=15))
    monitors = list_monitors()
    captured = []
    errors = []
    with tempfile.TemporaryDirectory(prefix="dorico-screens-") as tmpdir:
        for idx in range(1, max_displays + 1):
            fname = "display-%d.jpg" % idx
            final_path = os.path.join(out_dir, fname)
            tmp_path = os.path.join(tmpdir, fname)
            try:
                proc = run([screencapture_bin, "-x", "-t", "jpg", "-D", str(idx), tmp_path])
            except (OSError, subprocess.SubprocessError) as e:
                errors.append(str(e))
                break
            ok_file = os.path.isfile(tmp_path) and os.path.getsize(tmp_path) > 0
            if getattr(proc, "returncode", 1) != 0 or not ok_file:
                msg = ((getattr(proc, "stderr", "") or "") + " " + (getattr(proc, "stdout", "") or "")).strip()
                if idx == 1 and msg:
                    errors.append(msg)
                break
            with open(tmp_path, "rb") as rf:
                data = rf.read()
            _atomic_write(final_path, data)
            size = len(data)
            mon = monitors[idx - 1] if idx - 1 < len(monitors) else {}
            captured.append({
                "index": idx,
                "file": fname,
                "url": "screens/%s/%s" % (host_name, fname),
                "size": size,
                "name": mon.get("name") or ("Display %d" % idx),
                "resolution": mon.get("resolution") or "",
            })
    for existing in os.listdir(out_dir):
        if existing.startswith(".") or not (existing.startswith("display-") and existing.endswith(".jpg")):
            continue
        try:
            num = int(existing[len("display-"):-len(".jpg")])
        except ValueError:
            continue
        if num > len(captured):
            try:
                os.unlink(os.path.join(out_dir, existing))
            except OSError:
                pass
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    meta = {
        "host": host_name,
        "time": now_str,
        "epoch": int(time.time()),
        "ok": len(captured) > 0,
        "count": len(captured),
        "error": ("; ".join(errors) if errors else ("" if captured else "no display captured")),
        "screens": captured,
    }
    _atomic_json(os.path.join(out_dir, "meta.json"), meta)
    return meta


def publish_task(www, task_id, data):
    """Publish or update a discovery task JSON under <www>/tasks/<task_id>.json."""
    tid = _safe_name(task_id)
    payload = dict(data)
    payload.setdefault("id", tid)
    payload.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    payload.setdefault("epoch", int(time.time()))
    path = os.path.join(www, "tasks", tid + ".json")
    _atomic_json(path, payload)
    return path


def seed_hosts_from_atlas(www, beats):
    """Ensure every host appearing in Atlas heartbeats has at least a baseline host entry."""
    hosts_dir = os.path.join(www, "hosts")
    os.makedirs(hosts_dir, exist_ok=True)
    for b in beats or []:
        h = b.get("host")
        if not h:
            continue
        hname = _safe_name(h)
        path = os.path.join(hosts_dir, hname + ".json")
        existing = _read_json(path)
        if existing and existing.get("source") != "atlas_heartbeat":
            if existing.get("time", "") >= b.get("time", ""):
                continue
            merged = dict(existing)
            for k in ("state", "now", "done_here", "left", "why"):
                if k in b:
                    merged[k] = b[k]
            merged["atlas_heartbeat_time"] = b.get("time")
            _atomic_json(path, merged)
            continue
        rec = {
            "host": hname,
            "source": "atlas_heartbeat",
            "state": b.get("state") or "unknown",
            "mode": "atlas",
            "now": b.get("now") or "",
            "done_here": b.get("done_here", 0),
            "left": b.get("left", 0),
            "why": b.get("why") or "",
            "time": b.get("time") or "",
            "epoch": 0,
            "monitors": [],
        }
        _atomic_json(path, rec)


def _format_duration(seconds):
    if seconds is None:
        return "calculating..."
    if seconds <= 0:
        return "done"
    mins = max(1, int(round(seconds / 60.0)))
    if mins < 60:
        return "~%dm" % mins
    return "~%dh %02dm" % (mins // 60, mins % 60)


def _prune_samples(samples, now_epoch, latest_val, reset_on_drop=False):
    pts = [list(p) for p in (samples or []) if isinstance(p, (list, tuple)) and len(p) == 2]
    if reset_on_drop and pts and latest_val < pts[-1][1]:
        pts = []
    pts = [p for p in pts if (now_epoch - p[0]) <= 1800]
    if not pts or (now_epoch - pts[-1][0]) >= 20 or latest_val != pts[-1][1]:
        pts.append([now_epoch, latest_val])
    return pts[-60:]


def _rate_from_samples(samples):
    if not samples or len(samples) < 2:
        return None
    t0, v0 = samples[0]
    t1, v1 = samples[-1]
    dt = t1 - t0
    dv = v1 - v0
    if dt < 20 or dv <= 0:
        return None
    return round(dv / (dt / 60.0), 1)


def load_pipeline(www):
    """Return ordered cluster pipeline stages from <www>/pipeline.json (or defaults)."""
    path = os.path.join(www, "pipeline.json")
    data = _read_json(path)
    if isinstance(data, list) and data:
        return data
    if isinstance(data, dict) and isinstance(data.get("stages"), list):
        return data["stages"]
    return [dict(s) for s in DEFAULT_PIPELINE]


def save_pipeline(www, stages):
    path = os.path.join(www, "pipeline.json")
    _atomic_json(path, list(stages))
    return path


PHASE2_STAGES = [
    ("block-11-popover-grammar", "Block 11: Popover grammar at scale (Ollama corpus, tried in Dorico)", "Mac #1 + Mac #2", True),
    ("block-12-param-commands-values", "Block 12: Commands with real parameter values (Ollama proposals, Dorico check)", "Mac #1 + Mac #2", True),
    ("block-13-properties-all", "Block 13: Properties atlas on all fixtures and contexts", "Mac #1 + Mac #2", True),
    ("block-14-visual", "Block 14: PDF + image diff for popovers and properties", "Mac #1 + Mac #2", True),
    ("block-15-summaries", "Block 15: Ollama descriptions + Claude errata sample", "Mac #2 (Ollama)", False),
    ("block-16-live-exam", "Block 16: Live exam (30 tasks from real arranging work)", "Mac #1", True),
]


def ensure_phase2_stages(www):
    """Blocks 11-16 appear on the dashboard (planned) before their runners first report."""
    stages = load_pipeline(www)
    have = {s.get("id") for s in stages}
    for sid, title, owner, dorico in PHASE2_STAGES:
        if sid not in have:
            stages.append({"id": sid, "title": title, "owner": owner, "needs_dorico": dorico, "auto_next": False,
                           "status": "planned", "progress": "", "eta": "", "note": ""})
    _atomic_json(os.path.join(www, "pipeline.json"), stages)
    return stages


def update_stage(www, stage_id, status=None, note=None, progress=None, eta=None, rate=None, auto_next=None):
    """Update a single stage in <www>/pipeline.json and refresh manifest.json."""
    stages = load_pipeline(www)
    matched = False
    for st in stages:
        if st.get("id") == stage_id:
            if status is not None:
                st["status"] = status
            if note is not None:
                st["note"] = note
            if progress is not None:
                st["progress"] = progress
            if eta is not None:
                st["eta"] = eta
            if rate is not None:
                st["rate"] = rate
            if auto_next is not None:
                st["auto_next"] = bool(auto_next)
            st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
            matched = True
            break
    if not matched:
        raise ValueError("unknown stage id: %s" % stage_id)
    save_pipeline(www, stages)
    rebuild_manifest(www)
    return stages


def publish_atlas(atlas, www, progress=None):
    """Aggregate Options Atlas queue, results, heartbeats, and ETA into <www>/tasks/atlas.json."""
    if not atlas or not os.path.isdir(atlas):
        return None
    by_phase, per, beats, warnings = progress if progress is not None else A._collect_progress(atlas)
    phases = []
    total_all = 0
    done_all = 0
    for phase in sorted(by_phase):
        keys = by_phase[phase]
        done = set()
        host_counts = {}
        for (p, h), recs in sorted(per.items()):
            if p == phase:
                done.update(k for k in recs if k in keys)
                host_counts[h] = len([k for k in recs if k in keys])
        total_all += len(keys)
        done_all += len(done)
        phases.append({
            "phase": phase,
            "done": len(done),
            "total": len(keys),
            "pct": round(100.0 * len(done) / len(keys), 1) if keys else 0.0,
            "hosts": host_counts,
        })

    # If a peer's jsonl was locked on SMB when reading progress, avoid undercounting its active run.
    beat_by_host = {b.get("host"): b for b in beats if b.get("host")}
    estimated_extra = 0
    counted_locked = set()
    for w in warnings:
        if "cannot read " in w:
            part = w.split("cannot read ", 1)[1].split(" now", 1)[0]
            if "/" in part:
                lh, lf = part.split("/", 1)
                lphase = lf.split(".")[0]
                if lh not in counted_locked and not per.get((lphase, lh)):
                    counted_locked.add(lh)
                    estimated_extra += int((beat_by_host.get(lh) or {}).get("done_here") or 0)
    effective_done = min(total_all, done_all + estimated_extra) if total_all else done_all
    remaining = max(0, total_all - effective_done)
    eff_pct = round(100.0 * effective_done / total_all, 1) if total_all else 0.0

    now_ep = int(time.time())
    prev = _read_json(os.path.join(www, "tasks", "atlas.json")) or {}
    history = _prune_samples(prev.get("history"), now_ep, effective_done, reset_on_drop=False)
    prev_hh = prev.get("host_history") if isinstance(prev.get("host_history"), dict) else {}
    host_history = {}
    host_rates = {}
    for b in beats:
        h = b.get("host")
        if not h or b.get("state") != "running":
            continue
        dh = int(b.get("done_here") or 0)
        pts = _prune_samples(prev_hh.get(h), now_ep, dh, reset_on_drop=True)
        host_history[h] = pts
        r = _rate_from_samples(pts)
        if r:
            host_rates[h] = r

    rate_per_min = round(sum(host_rates.values()), 1) if host_rates else (_rate_from_samples(history) or 0.0)
    if remaining == 0 and total_all > 0:
        eta_seconds = 0
    elif rate_per_min > 0 and remaining > 0:
        eta_seconds = int(round(remaining / (rate_per_min / 60.0)))
    else:
        eta_seconds = None
    eta_text = _format_duration(eta_seconds)
    eta_at = time.strftime("%Y-%m-%d %H:%M", time.localtime(now_ep + eta_seconds)) if eta_seconds else ""

    payload = {
        "id": "atlas",
        "title": "Options Atlas",
        "kind": "atlas",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch": now_ep,
        "total": total_all,
        "done": done_all,
        "effective_done": effective_done,
        "remaining": remaining,
        "pct": eff_pct,
        "rate_per_min": rate_per_min,
        "host_rates": host_rates,
        "eta_seconds": eta_seconds,
        "eta_text": eta_text,
        "eta_at": eta_at,
        "history": history,
        "host_history": host_history,
        "phases": phases,
        "beats": beats,
        "warnings": warnings,
    }
    path = publish_task(www, "atlas", payload)
    seed_hosts_from_atlas(www, beats)
    stages = load_pipeline(www)
    for st in stages:
        if st.get("id") == "block-0-options-atlas":
            st["status"] = "done" if (total_all > 0 and remaining == 0) else "running"
            st["progress"] = "%d / %d (%.1f%%)" % (effective_done, total_all, eff_pct)
            st["eta"] = eta_text + (" (at %s)" % eta_at if eta_at else "")
            st["rate"] = "%.1f trials/min" % rate_per_min if rate_per_min else ""
            st["updated"] = payload["time"]
            break
    save_pipeline(www, stages)
    rebuild_manifest(www)
    return path


def _best_atlas_heartbeat(atlas, host_name):
    if not atlas:
        return {}
    return _read_json(os.path.join(atlas, "heartbeat", host_name + ".json")) or {}


def detect_running_task():
    """Return CLI args (e.g. ['atlas', 'night']) of active atlas/discover task, or None."""
    if sys.platform == "win32":
        return None
    try:
        r = subprocess.run(["pgrep", "-fl", r"dorico_bridge\.cli (atlas (run|night|diff|labels|summarize|enrich|properties|popovers|discover-all|param-commands|setup-verify|exam)|discover )"],
                           capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        tokens = parts[1].split()
        for i, tok in enumerate(tokens):
            if tok in ("atlas", "discover") and i + 1 < len(tokens):
                return tokens[i:]
    return None


def save_last_task(args):
    if not args:
        return
    _atomic_json(LAST_TASK_FILE, {"args": list(args), "time": time.strftime("%Y-%m-%d %H:%M:%S")})


def load_last_task():
    data = _read_json(LAST_TASK_FILE) or {}
    args = data.get("args")
    if isinstance(args, list) and args:
        return list(args)
    return ["atlas", "run", "--no-open"]


def publish_host(www, host_name=None, atlas=None, port=DEFAULT_PORT, extra=None):
    """Write this host's current status, local discover state, and monitor count to <www>/hosts/<host>.json."""
    hname = _safe_name(host_name or A.host())
    st = D.read_status() or {}
    hb = _best_atlas_heartbeat(atlas, hname)
    atlas_active = bool(hb) and hb.get("state") in ("running", "starting")
    mode = "atlas" if atlas_active else (st.get("mode") or ("atlas" if hb else "idle"))
    state = hb.get("state") if atlas_active else (st.get("state") or hb.get("state") or "idle")
    now = hb.get("now") if atlas_active else (st.get("note") or hb.get("now") or "")
    monitors = list_monitors()
    screens_meta = _read_json(os.path.join(www, "screens", hname, "meta.json"))
    existing_host = _read_json(os.path.join(www, "hosts", hname + ".json")) or {}
    atlas_task = _read_json(os.path.join(www, "tasks", "atlas.json")) or {}
    host_rate = (atlas_task.get("host_rates") or {}).get(hname)
    running_args = detect_running_task()
    if running_args:
        save_last_task(running_args)
    atlas_done = bool(atlas_task) and atlas_task.get("total", 0) > 0 and atlas_task.get("remaining", 1) == 0
    if atlas_done:
        atlas_active = False
        if not running_args:
            mode = "idle"
            state = "idle"
            now = "idle"
    night_active = bool(running_args and len(running_args) >= 2 and running_args[0] == "atlas" and running_args[1] in ("night", "diff", "labels", "summarize", "enrich"))
    if night_active and not atlas_active:
        mode = " ".join(running_args[:2])
        state = "running"
        for tid in ("atlas-enrich", "atlas-summarize", "atlas-diff"):
            tdata = _read_json(os.path.join(www, "tasks", tid + ".json")) or {}
            if tdata.get("state") == "running":
                now = tdata.get("note") or now or tid
                break
    rec = {
        "host": hname,
        "source": "watcher",
        "ip": lan_ip(),
        "port": port,
        "platform": sys.platform,
        "state": state,
        "mode": mode,
        "now": now,
        "done_here": hb.get("done_here", 0),
        "left": 0 if atlas_done else hb.get("left", 0),
        "rate_per_min": host_rate,
        "why": hb.get("why") or "",
        "atlas_time": hb.get("time") or "",
        "running_task": running_args,
        "last_command": existing_host.get("last_command"),
        "discover": {
            "mode": st.get("mode") or "",
            "state": st.get("state") or "",
            "agent": st.get("agent") or "",
            "note": st.get("note") or "",
            "stats": st.get("stats") or {},
            "time": st.get("time") or "",
        } if st else None,
        "dorico_running": _process_running("Dorico"),
        "hammerspoon_running": _process_running("Hammerspoon"),
        "monitors": monitors,
        "last_screenshot": {
            "time": screens_meta.get("time"),
            "epoch": screens_meta.get("epoch", 0),
            "count": screens_meta.get("count", 0),
            "ok": screens_meta.get("ok", False),
        } if screens_meta else None,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch": int(time.time()),
    }
    if extra:
        rec.update(extra)
    path = os.path.join(www, "hosts", hname + ".json")
    _atomic_json(path, rec)
    if st and st.get("mode"):
        publish_task(www, "%s-%s" % (st["mode"], hname), {
            "id": "%s-%s" % (st["mode"], hname),
            "title": "%s (%s)" % (st["mode"], hname),
            "kind": st["mode"],
            "host": hname,
            "agent": st.get("agent") or "",
            "state": st.get("state") or "",
            "note": st.get("note") or "",
            "stats": st.get("stats") or {},
            "updated": st.get("time") or rec["time"],
        })
    rebuild_manifest(www)
    return path


def publish_discover_report(kind, share=None, stats=None, finished=None, note=None, current=None):
    """Best-effort publish of a live or sweep discovery run when a shared www folder exists."""
    base = share or (D.load_config() or {}).get("share")
    if not base:
        return None
    www = os.path.join(os.path.dirname(base.rstrip("/")), "www")
    if not os.path.isdir(www):
        return None
    hname = _safe_name(A.host())
    tid = "%s-%s" % (_safe_name(kind), hname)
    state = "finished" if finished else "running"
    summary = note or (finished and str(finished)) or ""
    if current and isinstance(current, dict) and current.get("question"):
        summary = current["question"][:160]
    path = publish_task(www, tid, {
        "id": tid,
        "title": "%s (%s)" % (kind, hname),
        "kind": kind,
        "host": hname,
        "state": state,
        "note": summary,
        "stats": stats or {},
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    rebuild_manifest(www)
    return path


def _list_json_dir(directory):
    items = []
    if not os.path.isdir(directory):
        return items
    for name in sorted(os.listdir(directory)):
        if name.startswith(".") or not name.endswith(".json"):
            continue
        data = _read_json(os.path.join(directory, name))
        if isinstance(data, dict):
            items.append(data)
    return items


def rebuild_manifest(www):
    """Build <www>/manifest.json combining hosts, tasks, and latest screenshot metadata."""
    now_epoch = int(time.time())
    hosts = _list_json_dir(os.path.join(www, "hosts"))
    for h in hosts:
        ep = h.get("epoch") or 0
        h["stale"] = bool(ep and (now_epoch - ep) > HOST_STALE_SECONDS)
    tasks = {}
    for t in _list_json_dir(os.path.join(www, "tasks")):
        tid = t.get("id") or "task"
        tasks[tid] = t
    screens = {}
    sdir = os.path.join(www, "screens")
    if os.path.isdir(sdir):
        for hname in sorted(os.listdir(sdir)):
            if hname.startswith("."):
                continue
            meta = _read_json(os.path.join(sdir, hname, "meta.json"))
            if isinstance(meta, dict):
                screens[hname] = meta
    manifest = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "generated_epoch": now_epoch,
        "stale_after_seconds": HOST_STALE_SECONDS,
        "hosts": hosts,
        "tasks": tasks,
        "screens": screens,
        "pipeline": load_pipeline(www),
    }
    path = os.path.join(www, "manifest.json")
    _atomic_json(path, manifest)
    return path


def process_requests(www, host_name=None, screencapture_bin="/usr/sbin/screencapture", runner=None):
    """If <www>/requests/<host>.req exists, clear it and capture all monitors for this host."""
    hname = _safe_name(host_name or A.host())
    req_path = os.path.join(www, "requests", hname + ".req")
    if not os.path.isfile(req_path):
        return None
    try:
        os.unlink(req_path)
    except OSError:
        return None
    meta = capture_screens(www, host_name=hname, screencapture_bin=screencapture_bin, runner=runner)
    try:
        rebuild_manifest(www)
    except OSError:
        pass
    return meta


def _record_command(www, host_name, cmd_res):
    hname = _safe_name(host_name or A.host())
    path = os.path.join(www, "hosts", hname + ".json")
    rec = _read_json(path) or {"host": hname, "source": "watcher"}
    rec["last_command"] = {
        "action": cmd_res.get("action"),
        "ok": bool(cmd_res.get("ok")),
        "output": (cmd_res.get("output") or cmd_res.get("error") or "")[:300],
        "time": cmd_res.get("time") or time.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch": int(time.time()),
    }
    _atomic_json(path, rec)
    try:
        rebuild_manifest(www)
    except OSError:
        pass


def _stop_active_tasks(atlas, host_name, wait_sec=25.0):
    if atlas and os.path.isdir(atlas):
        os.makedirs(os.path.join(atlas, "stop"), exist_ok=True)
        _atomic_write(os.path.join(atlas, "stop", host_name), time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
    D.stop_current()
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if not detect_running_task():
            return True
        time.sleep(0.5)
    subprocess.run(["pkill", "-f", r"dorico_bridge\.cli (atlas (run|night|diff|labels|summarize|enrich|properties|popovers|discover-all|param-commands|setup-verify|exam)|discover )"], capture_output=True)
    return not bool(detect_running_task())


def _launch_detached_task(args, repo, python_bin, atlas_log=None):
    launch_args = list(args)
    if len(launch_args) >= 2 and launch_args[:2] == ["atlas", "run"] and "--no-open" not in launch_args:
        launch_args.append("--no-open")
    env = dict(os.environ)
    env["PYTHONPATH"] = repo
    env["PYTHONUNBUFFERED"] = "1"
    log_path = atlas_log or os.path.expanduser("~/atlas-run.log")
    with open(log_path, "a", encoding="utf-8") as lf:
        p = subprocess.Popen(
            [python_bin, "-m", "dorico_bridge.cli"] + launch_args,
            cwd=repo,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=lf,
            start_new_session=True,
        )
    return p.pid, launch_args


def run_control_action(action, www, atlas=None, conf=None, host_name=None, port=DEFAULT_PORT,
                       detach_watcher_restart=True, runner=None):
    """Execute one allowlisted remote-control action on this host and record the result."""
    hname = _safe_name(host_name or A.host())
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    if action not in CONTROL_ACTIONS:
        res = {"ok": False, "host": hname, "action": action, "error": "unsupported action", "output": "", "time": now_str}
        return res

    if action == "screenshot":
        meta = capture_screens(www, host_name=hname, runner=runner)
        res = {
            "ok": bool(meta.get("ok")),
            "host": hname,
            "action": action,
            "output": "captured %d screen(s)" % meta.get("count", 0) if meta.get("ok") else (meta.get("error") or "capture failed"),
            "meta": meta,
            "time": now_str,
        }
        try:
            _record_command(www, hname, res)
        except OSError:
            pass
        return res

    conf = conf or D.load_config() or {}
    repo = conf.get("pythonpath") or REPO_DIR
    python_bin = conf.get("python") or sys.executable
    hs_base = conf.get("hs_base") or os.path.expanduser("~/.dorico-bridge/hs")
    atlas = atlas or A.atlas_dir(conf)
    run_cmd = runner or (lambda cmd, cwd=None: subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=60))

    ok = True
    output = ""
    try:
        if action == "stop_task":
            stopped = _stop_active_tasks(atlas, hname, wait_sec=20.0)
            output = "stopped task cleanly" if stopped else "stop signal sent"
        elif action == "start_atlas":
            running = detect_running_task()
            if running:
                output = "already running: %s" % " ".join(running)
            else:
                if atlas:
                    try:
                        os.remove(os.path.join(atlas, "stop", hname))
                    except OSError:
                        pass
                args = load_last_task()
                pid, final_args = _launch_detached_task(args, repo, python_bin)
                output = "started pid=%d (%s)" % (pid, " ".join(final_args))
        elif action == "start_night":
            running = detect_running_task()
            if running and running[:2] == ["atlas", "night"]:
                output = "already running: %s" % " ".join(running)
            else:
                if running:
                    _stop_active_tasks(atlas, hname, wait_sec=20.0)
                pid, final_args = _launch_detached_task(
                    ["atlas", "night"], repo, python_bin, atlas_log=os.path.expanduser("~/atlas-night.log")
                )
                save_last_task(final_args)
                output = "started night pipeline pid=%d (%s)" % (pid, " ".join(final_args))
        elif action == "start_dialogs":
            running = detect_running_task()
            if running and running[:2] == ["discover", "dialogs"]:
                output = "already running: %s" % " ".join(running)
            else:
                if running:
                    _stop_active_tasks(atlas, hname, wait_sec=20.0)
                pid, final_args = _launch_detached_task(
                    ["discover", "dialogs"], repo, python_bin, atlas_log=os.path.expanduser("~/discover-dialogs.log")
                )
                save_last_task(final_args)
                output = "started dialogs sweep pid=%d (%s)" % (pid, " ".join(final_args))
        elif action in ("start_enrich", "start_enrich_rev"):
            running = detect_running_task()
            if running and running[:2] == ["atlas", "enrich"]:
                output = "already running: %s" % " ".join(running)
            else:
                if running:
                    _stop_active_tasks(atlas, hname, wait_sec=20.0)
                cmd_args = ["atlas", "enrich", "--batch", "10"] + (["--from-end"] if action == "start_enrich_rev" else [])
                log_name = "~/atlas-enrich-rev.log" if action == "start_enrich_rev" else "~/atlas-enrich.log"
                pid, final_args = _launch_detached_task(cmd_args, repo, python_bin, atlas_log=os.path.expanduser(log_name))
                save_last_task(final_args)
                output = "started %s pid=%d (%s)" % (action, pid, " ".join(final_args))
        elif action == "start_summarize_rev":
            running = detect_running_task()
            if running and running[:2] == ["atlas", "summarize"]:
                output = "already running: %s" % " ".join(running)
            else:
                if running:
                    _stop_active_tasks(atlas, hname, wait_sec=20.0)
                pid, final_args = _launch_detached_task(
                    ["atlas", "summarize", "--from-end"], repo, python_bin, atlas_log=os.path.expanduser("~/atlas-summarize-rev.log")
                )
                save_last_task(final_args)
                output = "started summarize (--from-end) pid=%d (%s)" % (pid, " ".join(final_args))
        elif action in ("start_properties", "start_popovers", "start_param_commands"):
            sub = {"start_properties": "properties", "start_popovers": "popovers",
                   "start_param_commands": "param-commands"}[action]
            running = detect_running_task()
            if running and running[:2] == ["atlas", sub]:
                output = "already running: %s" % " ".join(running)
            else:
                if running:
                    _stop_active_tasks(atlas, hname, wait_sec=20.0)
                pid, final_args = _launch_detached_task(
                    ["atlas", sub], repo, python_bin, atlas_log=os.path.expanduser("~/atlas-%s.log" % sub)
                )
                save_last_task(final_args)
                output = "started %s pid=%d (%s)" % (sub, pid, " ".join(final_args))
        elif action == "restart_task":
            args = detect_running_task() or load_last_task()
            save_last_task(args)
            _stop_active_tasks(atlas, hname, wait_sec=20.0)
            if atlas:
                try:
                    os.remove(os.path.join(atlas, "stop", hname))
                except OSError:
                    pass
            pid, final_args = _launch_detached_task(args, repo, python_bin)
            output = "restarted pid=%d (%s)" % (pid, " ".join(final_args))
        elif action == "reload_hs":
            os.makedirs(hs_base, exist_ok=True)
            _atomic_write(os.path.join(hs_base, "_reload.req"), now_str + "\n")
            output = "requested Hammerspoon reload"
        elif action == "restart_dorico":
            run_cmd(["osascript", "-e", 'tell application "Dorico 6" to quit'])
            time.sleep(3)
            run_cmd(["pkill", "-f", r"Dorico [0-9]+\.app/Contents/MacOS/Dorico"])
            time.sleep(1)
            r = run_cmd(["open", "-a", "Dorico 6"])
            ok = getattr(r, "returncode", 0) == 0
            output = "restarted Dorico 6" if ok else ((getattr(r, "stderr", "") or "failed to open Dorico 6").strip())
        elif action == "reboot":
            r = run_cmd(["osascript", "-e", 'tell application "System Events" to restart'])
            ok = getattr(r, "returncode", 0) == 0
            output = "reboot requested" if ok else ((getattr(r, "stderr", "") or "reboot failed").strip())
        elif action == "update":
            running = detect_running_task()
            if running:
                save_last_task(running)
            r = run_cmd(["git", "pull", "--rebase", "--autostash", "origin", "dev"], cwd=repo)
            rc = getattr(r, "returncode", 1)
            git_out = ((getattr(r, "stdout", "") or "") + " " + (getattr(r, "stderr", "") or "")).strip()
            ok = rc == 0
            notes = ["git: " + (git_out.splitlines()[-1] if git_out else ("ok" if ok else "failed"))]
            os.makedirs(hs_base, exist_ok=True)
            _atomic_write(os.path.join(hs_base, "_reload.req"), now_str + "\n")
            notes.append("hs reload queued")
            if running:
                _stop_active_tasks(atlas, hname, wait_sec=20.0)
                if atlas:
                    try:
                        os.remove(os.path.join(atlas, "stop", hname))
                    except OSError:
                        pass
                pid, final_args = _launch_detached_task(running, repo, python_bin)
                notes.append("restarted task pid=%d (%s)" % (pid, " ".join(final_args)))
            if detach_watcher_restart and ok:
                watch_log = os.path.expanduser("~/dashboard-watch.log")
                cmd_line = (
                    "sleep 2; kill %d 2>/dev/null || true; sleep 1; "
                    "PYTHONPATH=%s PYTHONUNBUFFERED=1 nohup %s -m dorico_bridge.cli dashboard watch "
                    "--www %s --port %d >> %s 2>&1 < /dev/null &"
                ) % (os.getpid(), shlex.quote(repo), shlex.quote(python_bin), shlex.quote(www), int(port), shlex.quote(watch_log))
                subprocess.Popen(["/bin/sh", "-c", cmd_line], cwd=repo, start_new_session=True)
                notes.append("watcher restart scheduled")
            output = "; ".join(notes)
    except Exception as e:  # noqa: BLE001
        ok = False
        output = str(e)[:300]

    res = {"ok": ok, "host": hname, "action": action, "output": output, "time": now_str}
    try:
        _record_command(www, hname, res)
    except OSError:
        pass
    return res


def process_commands(www, host_name=None, atlas=None, port=DEFAULT_PORT, runner=None):
    """If <www>/requests/<host>.cmd.json exists, clear it and run the allowlisted control action."""
    hname = _safe_name(host_name or A.host())
    cmd_path = os.path.join(www, "requests", hname + ".cmd.json")
    if not os.path.isfile(cmd_path):
        return None
    data = _read_json(cmd_path)
    try:
        os.unlink(cmd_path)
    except OSError:
        return None
    action = data.get("action") if isinstance(data, dict) else ""
    return run_control_action(
        action, www, atlas=atlas, host_name=hname, port=port, detach_watcher_restart=True, runner=runner
    )


_REQUEST_PHP = """<?php
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$host = isset($_REQUEST['host']) ? $_REQUEST['host'] : '';
if (!preg_match('/^[A-Za-z0-9._-]+$/', $host)) {
    http_response_code(400);
    echo json_encode(array('ok' => false, 'error' => 'invalid host'));
    exit;
}

$allowed = array('screenshot', 'update', 'restart_task', 'start_atlas', 'start_night', 'start_dialogs', 'start_properties', 'start_popovers', 'start_param_commands', 'start_summarize_rev', 'start_enrich', 'start_enrich_rev', 'stop_task', 'restart_dorico', 'reload_hs', 'reboot');
$action = isset($_REQUEST['action']) && $_REQUEST['action'] !== '' ? $_REQUEST['action'] : 'screenshot';
if (!in_array($action, $allowed, true)) {
    http_response_code(400);
    echo json_encode(array('ok' => false, 'error' => 'unsupported action'));
    exit;
}

$reqDir = __DIR__ . '/requests';
if (!is_dir($reqDir)) {
    @mkdir($reqDir, 0777, true);
}
$payload = json_encode(array('host' => $host, 'action' => $action, 'requested_at' => time(), 'source' => 'web')) . "\\n";
$target = $action === 'screenshot' ? ($reqDir . '/' . $host . '.req') : ($reqDir . '/' . $host . '.cmd.json');
if (@file_put_contents($target, $payload) === false) {
    http_response_code(500);
    echo json_encode(array('ok' => false, 'error' => 'cannot write request file'));
    exit;
}
echo json_encode(array('ok' => true, 'host' => $host, 'action' => $action, 'time' => date('Y-m-d H:i:s'), 'epoch' => time()));
"""


_INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dorico Cluster Dashboard</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #0f1218;
    --panel: #171c25;
    --panel2: #1d2330;
    --border: #2a3242;
    --text: #e6ebf5;
    --muted: #93a0b8;
    --accent: #5aa9ff;
    --green: #3ddc97;
    --amber: #f7b955;
    --red: #ff6b6b;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.45;
  }
  header {
    padding: 16px 24px;
    border-bottom: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: center;
    justify-content: space-between;
    background: var(--panel);
  }
  h1 { margin: 0; font-size: 18px; font-weight: 600; }
  .meta { color: var(--muted); font-size: 13px; display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
  main { max-width: 1320px; margin: 0 auto; padding: 20px 24px 48px; }
  section { margin-bottom: 28px; }
  h2 { font-size: 15px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); margin: 0 0 12px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 16px; }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .host-name { font-size: 16px; font-weight: 600; }
  .badge {
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 3px 8px;
    border-radius: 999px;
    background: var(--panel2);
    border: 1px solid var(--border);
  }
  .badge.running { color: var(--green); border-color: rgba(61,220,151,0.4); }
  .badge.idle { color: var(--accent); border-color: rgba(90,169,255,0.4); }
  .badge.stopped { color: var(--muted); }
  .badge.stale { color: var(--amber); border-color: rgba(247,185,85,0.4); }
  .badge.error { color: var(--red); border-color: rgba(255,107,107,0.4); }
  .kv { font-size: 13px; color: var(--muted); display: grid; grid-template-columns: 92px 1fr; gap: 4px 10px; }
  .kv b { color: var(--text); font-weight: 500; word-break: break-word; }
  .bar { width: 100%; height: 10px; background: var(--panel2); border-radius: 6px; overflow: hidden; border: 1px solid var(--border); }
  .bar > div { height: 100%; background: linear-gradient(90deg, #4b8eff, #3ddc97); transition: width 0.3s ease; }
  button {
    background: var(--panel2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 7px 12px;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
  }
  button:hover { border-color: var(--accent); color: #fff; }
  button:disabled { opacity: 0.55; cursor: wait; }
  .btn-primary { background: rgba(90,169,255,0.16); border-color: rgba(90,169,255,0.45); color: #cbe4ff; }
  .btn-warn { background: rgba(247,185,85,0.14); border-color: rgba(247,185,85,0.45); color: #fde2ad; }
  .btn-danger { background: rgba(255,107,107,0.14); border-color: rgba(255,107,107,0.45); color: #ffc5c5; }
  .actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 2px; }
  .actions button { font-size: 12px; padding: 5px 9px; }
  .pipe-table { width: 100%; border-collapse: collapse; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; font-size: 13px; }
  .pipe-table th, .pipe-table td { padding: 9px 12px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
  .pipe-table th { color: var(--muted); font-weight: 600; background: var(--panel2); font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; }
  .pipe-table tr:last-child td { border-bottom: none; }
  .shot-status { font-size: 12px; color: var(--muted); min-height: 18px; }
  .shots { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-top: 4px; }
  .shot-tile {
    background: var(--panel2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 6px;
  }
  .shot-tile img { width: 100%; height: auto; display: block; border-radius: 4px; cursor: zoom-in; }
  .shot-cap { font-size: 11px; color: var(--muted); margin-top: 4px; }
  .phases { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-top: 10px; }
  .phase-box { background: var(--panel2); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
  .warn { background: rgba(247,185,85,0.12); border: 1px solid rgba(247,185,85,0.35); color: var(--amber); padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-top: 8px; }
  .modal {
    position: fixed; inset: 0; background: rgba(6, 8, 12, 0.88);
    display: none; align-items: center; justify-content: center; padding: 24px; z-index: 100;
  }
  .modal.open { display: flex; }
  .modal img { max-width: 96vw; max-height: 92vh; border-radius: 8px; border: 1px solid var(--border); }
  code { background: var(--panel2); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
</style>
</head>
<body>
<header>
  <div>
    <h1>Dorico Cluster Dashboard</h1>
  </div>
  <div class="meta">
    <span id="summary">Loading...</span>
    <span id="updated"></span>
    <label><input type="checkbox" id="autorefresh" checked> Auto-refresh (5s)</label>
    <button onclick="refreshManifest()">Refresh now</button>
  </div>
</header>
<main>
  <section>
    <h2>Computers &amp; Monitors</h2>
    <div id="hosts" class="grid"></div>
  </section>
  <section>
    <h2>Discovery Tasks</h2>
    <div id="tasks"></div>
  </section>
  <section>
    <h2>Pipeline / Next Steps (Blocks 0–9)</h2>
    <div id="pipeline"></div>
  </section>
</main>
<div id="modal" class="modal" onclick="this.classList.remove('open')">
  <img id="modal-img" src="" alt="Full monitor screenshot">
</div>
<script>
let manifest = null;
const captureState = {};
const controlState = {};

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function ago(epoch) {
  if (!epoch) return "never";
  const d = Math.max(0, Math.floor(Date.now() / 1000) - epoch);
  if (d < 60) return d + "s ago";
  if (d < 3600) return Math.floor(d / 60) + "m ago";
  return Math.floor(d / 3600) + "h " + Math.floor((d % 3600) / 60) + "m ago";
}

function badgeClass(h) {
  if (h.stale && h.state === "running") return "stale";
  if (h.state === "running" || h.state === "starting") return "running";
  if (h.state === "error" || h.state === "failed") return "error";
  if (h.state === "stopped") return "stopped";
  return "idle";
}

function renderShots(hname, meta) {
  if (!meta) return "";
  if (!meta.screens || !meta.screens.length) {
    return '<div class="shot-status">' + esc(meta.error || "No screenshot captured yet") + '</div>';
  }
  const stamp = meta.epoch || Date.now();
  return '<div class="shot-status">Captured ' + esc(meta.time) + ' (' + meta.screens.length + ' monitor' + (meta.screens.length === 1 ? '' : 's') + ')</div>' +
    '<div class="shots">' + meta.screens.map(s =>
      '<div class="shot-tile">' +
      '<img src="' + esc(s.url) + '?t=' + stamp + '" alt="' + esc(s.name) + '" onclick="openModal(this.src)">' +
      '<div class="shot-cap">#' + esc(s.index) + ' ' + esc(s.name) + (s.resolution ? ' · ' + esc(s.resolution) : '') + '</div>' +
      '</div>'
    ).join("") + '</div>';
}

function renderHosts(data) {
  const box = document.getElementById("hosts");
  const hosts = data.hosts || [];
  if (!hosts.length) {
    box.innerHTML = '<div class="card">No hosts registered yet. Run <code>dorico-bridge dashboard watch</code> on a Mac.</div>';
    return;
  }
  const atlasTask = (data.tasks && data.tasks.atlas) || {};
  const atlasHostRates = atlasTask.host_rates || {};
  box.innerHTML = hosts.map(h => {
    const cls = badgeClass(h);
    const label = (h.stale && h.state === "running") ? "stale" : (h.state || "idle");
    const cs = captureState[h.host] || {};
    const cmdSt = controlState[h.host] || {};
    const meta = cs.meta || (data.screens && data.screens[h.host]);
    const mons = (h.monitors || []).map(m => m.name + (m.resolution ? " (" + m.resolution + ")" : "")).join(", ");
    const stats = h.discover && h.discover.stats ? JSON.stringify(h.discover.stats) : "";
    const rate = h.rate_per_min || atlasHostRates[h.host] || 0;
    const rateTxt = rate ? (rate + " trials/min") : "";
    const lastCmd = h.last_command;
    const lastCmdTxt = lastCmd ? (lastCmd.action + " · " + (lastCmd.ok ? "ok" : "err") + " · " + lastCmd.time + (lastCmd.output ? " (" + lastCmd.output + ")" : "")) : "";
    return '<div class="card">' +
      '<div class="row"><span class="host-name">' + esc(h.host) + '</span><span class="badge ' + cls + '">' + esc(label) + '</span></div>' +
      '<div class="kv">' +
        '<span>Mode</span><b>' + esc(h.mode || "-") + (rateTxt ? ' · ' + esc(rateTxt) : '') + '</b>' +
        '<span>Current</span><b>' + esc(h.now || h.why || "-") + '</b>' +
        '<span>Progress</span><b>' + esc((h.done_here || 0) + ' done' + (h.left ? ', ' + h.left + ' left' : '')) + '</b>' +
        '<span>IP / Port</span><b>' + esc((h.ip || "-") + (h.port ? ":" + h.port : "")) + '</b>' +
        '<span>Dorico</span><b>' + esc(h.dorico_running === true ? "running" : (h.dorico_running === false ? "not running" : "-")) + '</b>' +
        '<span>Monitors</span><b>' + esc(mons || ((h.monitors && h.monitors.length) ? h.monitors.length : "-")) + '</b>' +
        (stats ? '<span>Stats</span><b>' + esc(stats) + '</b>' : '') +
        (lastCmdTxt ? '<span>Last cmd</span><b>' + esc(lastCmdTxt) + '</b>' : '') +
        '<span>Last seen</span><b>' + esc(h.time || "-") + (h.epoch ? ' (' + ago(h.epoch) + ')' : '') + '</b>' +
      '</div>' +
      '<div class="actions">' +
        '<button class="btn-primary" ' + (cs.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" onclick="requestScreens(this.dataset.host)">' +
          (cs.busy ? 'Capturing...' : 'Capture screens') +
        '</button>' +
        '<button class="btn-warn" ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="update" onclick="runControl(this.dataset.host, this.dataset.action)">Update &amp; Continue</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="start_night" onclick="runControl(this.dataset.host, this.dataset.action)">Start Night (B1-B3)</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="start_dialogs" onclick="runControl(this.dataset.host, this.dataset.action)">Start Dialogs</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="start_param_commands" onclick="runControl(this.dataset.host, this.dataset.action)">Start Params (B7)</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="restart_task" onclick="runControl(this.dataset.host, this.dataset.action)">Restart task</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="start_atlas" onclick="runControl(this.dataset.host, this.dataset.action)">Start Atlas</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="stop_task" onclick="runControl(this.dataset.host, this.dataset.action)">Stop task</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="restart_dorico" onclick="runControl(this.dataset.host, this.dataset.action)">Restart Dorico</button>' +
        '<button ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="reload_hs" onclick="runControl(this.dataset.host, this.dataset.action)">Reload HS</button>' +
        '<button class="btn-danger" ' + (cmdSt.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" data-action="reboot" onclick="runControl(this.dataset.host, this.dataset.action)">Reboot Mac</button>' +
      '</div>' +
      (cmdSt.status ? '<div class="shot-status">' + esc(cmdSt.status) + '</div>' : '') +
      (cs.status ? '<div class="shot-status">' + esc(cs.status) + '</div>' : '') +
      renderShots(h.host, meta) +
    '</div>';
  }).join("");
}

function renderTasks(data) {
  const box = document.getElementById("tasks");
  const tasks = Object.values(data.tasks || {});
  if (!tasks.length) {
    box.innerHTML = '<div class="card">No active or recorded discovery tasks yet.</div>';
    return;
  }
  const cards = [];
  for (const t of tasks) {
    if (t.kind === "atlas") {
      const effDone = t.effective_done != null ? t.effective_done : t.done;
      const rem = t.remaining != null ? t.remaining : Math.max(0, (t.total || 0) - effDone);
      const rateTxt = t.rate_per_min ? (t.rate_per_min + " trials/min") : "measuring...";
      const etaTxt = t.eta_text ? ("ETA: " + t.eta_text + (t.eta_at ? " (finish ~" + t.eta_at + ")" : "")) : "";
      const phasesHtml = (t.phases || []).map(p => {
        const perHost = Object.entries(p.hosts || {}).map(([k, v]) => k + ": " + v).join(" · ");
        return '<div class="phase-box">' +
          '<div class="row"><b>' + esc(p.phase) + '</b><span>' + p.done + ' / ' + p.total + ' (' + p.pct + '%)</span></div>' +
          '<div class="bar" style="margin:6px 0"><div style="width:' + p.pct + '%"></div></div>' +
          '<div style="font-size:12px;color:var(--muted)">' + esc(perHost || "none yet") + '</div>' +
        '</div>';
      }).join("");
      const warns = (t.warnings || []).map(w => '<div class="warn">' + esc(w) + '</div>').join("");
      cards.push('<div class="card" style="margin-bottom:14px">' +
        '<div class="row"><span class="host-name">' + esc(t.title || "Options Atlas") + '</span><span class="badge running">' + effDone + ' / ' + t.total + ' (' + t.pct + '%)</span></div>' +
        '<div class="bar"><div style="width:' + t.pct + '%"></div></div>' +
        '<div class="shot-status">Remaining: <b>' + esc(rem) + '</b> · Speed: <b>' + esc(rateTxt) + '</b>' + (etaTxt ? ' · <b>' + esc(etaTxt) + '</b>' : '') + '</div>' +
        '<div class="phases">' + phasesHtml + '</div>' +
        warns +
        '<div class="shot-status">Updated ' + esc(t.time) + (effDone !== t.done ? ' (includes active locked peer estimate)' : '') + '</div>' +
      '</div>');
    } else if (t.total > 0) {
      const doneN = t.done || 0;
      const pctN = t.pct != null ? t.pct : Math.round(1000 * doneN / t.total) / 10;
      const remN = t.remaining != null ? t.remaining : Math.max(0, t.total - doneN);
      const rateTxt = t.rate_per_min ? (t.rate_per_min + "/min") : "measuring...";
      const etaTxt = t.eta_text ? ("ETA: " + t.eta_text + (t.eta_at ? " (finish ~" + t.eta_at + ")" : "")) : "";
      cards.push('<div class="card" style="margin-bottom:14px">' +
        '<div class="row"><span class="host-name">' + esc(t.title || t.id) + '</span><span class="badge ' + badgeClass(t) + '">' + doneN + ' / ' + t.total + ' (' + pctN + '%)</span></div>' +
        '<div class="bar"><div style="width:' + pctN + '%"></div></div>' +
        '<div class="shot-status">Host: <b>' + esc(t.host || "-") + '</b> · Remaining: <b>' + esc(remN) + '</b> · Speed: <b>' + esc(rateTxt) + '</b>' + (etaTxt ? ' · <b>' + esc(etaTxt) + '</b>' : '') + '</div>' +
        '<div class="shot-status">' + esc(t.note || "") + (t.updated ? ' · Updated ' + esc(t.updated) : '') + '</div>' +
      '</div>');
    } else {
      cards.push('<div class="card" style="margin-bottom:14px">' +
        '<div class="row"><span class="host-name">' + esc(t.title || t.id) + '</span><span class="badge ' + badgeClass(t) + '">' + esc(t.state || t.kind || "task") + '</span></div>' +
        '<div class="kv">' +
          '<span>Host</span><b>' + esc(t.host || "-") + '</b>' +
          '<span>Agent</span><b>' + esc(t.agent || "-") + '</b>' +
          '<span>Note</span><b>' + esc(t.note || "-") + '</b>' +
          '<span>Stats</span><b>' + esc(t.stats ? JSON.stringify(t.stats) : "-") + '</b>' +
          '<span>Updated</span><b>' + esc(t.updated || t.time || "-") + '</b>' +
        '</div>' +
      '</div>');
    }
  }
  box.innerHTML = cards.join("");
}

function renderPipeline(data) {
  const box = document.getElementById("pipeline");
  const stages = data.pipeline || [];
  if (!stages.length) {
    box.innerHTML = '<div class="card">Pipeline not initialized yet.</div>';
    return;
  }
  const rows = stages.map(s => {
    const cls = badgeClass({ state: s.status });
    const modeTag = (s.status === "done")
      ? '<span class="badge done">Completed</span>'
      : (s.auto_next ? '<span class="badge running">Auto</span>' : '<span class="badge idle">Manual / Needs code</span>');
    return '<tr>' +
      '<td><b>' + esc(s.title) + '</b><div style="font-size:12px;color:var(--muted)">' + esc(s.note || "") + '</div></td>' +
      '<td>' + esc(s.owner || "-") + '</td>' +
      '<td>' + (s.needs_dorico ? 'Yes' : 'No (offline)') + '</td>' +
      '<td>' + modeTag + '</td>' +
      '<td><span class="badge ' + cls + '">' + esc(s.status || "planned") + '</span></td>' +
      '<td>' + esc([s.progress, s.rate, s.eta].filter(Boolean).join(" · ") || "-") + '</td>' +
    '</tr>';
  }).join("");
  box.innerHTML = '<table class="pipe-table"><thead><tr><th>Block</th><th>Owner</th><th>Dorico</th><th>Transition</th><th>Status</th><th>Progress / ETA</th></tr></thead><tbody>' + rows + '</tbody></table>';
}

async function requestScreens(hostName) {
  const hostObj = ((manifest && manifest.hosts) || []).find(h => h.host === hostName);
  const prevEpoch = (manifest && manifest.screens && manifest.screens[hostName] && manifest.screens[hostName].epoch) || 0;
  captureState[hostName] = { busy: true, status: "Sending on-demand screenshot request..." };
  if (manifest) renderHosts(manifest);

  // 1. Try server-side request.php (works when Apache/Nginx PHP is active on 192.168.50.3).
  let queuedViaPhp = false;
  try {
    const res = await fetch("request.php?host=" + encodeURIComponent(hostName), { method: "POST" });
    if (res.ok) {
      const js = await res.json();
      if (js && js.ok) queuedViaPhp = true;
    }
  } catch (e) {}

  if (queuedViaPhp) {
    captureState[hostName].status = "Waiting for " + hostName + " to capture all monitors...";
    if (manifest) renderHosts(manifest);
    const deadline = Date.now() + 18000;
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 1000));
      try {
        const mr = await fetch("screens/" + encodeURIComponent(hostName) + "/meta.json?t=" + Date.now(), { cache: "no-store" });
        if (mr.ok) {
          const meta = await mr.json();
          if (meta && meta.epoch && meta.epoch > prevEpoch) {
            captureState[hostName] = { busy: false, status: meta.ok ? "Updated just now." : ("Capture error: " + meta.error), meta: meta };
            if (manifest) renderHosts(manifest);
            return;
          }
        }
      } catch (e) {}
    }
    captureState[hostName] = { busy: false, status: "Timed out waiting for watcher on " + hostName + " to pick up .req." };
    if (manifest) renderHosts(manifest);
    return;
  }

  // 2. Fallback: direct CORS request to the host's local dashboard watch port (works without PHP).
  if (hostObj && hostObj.ip && hostObj.port) {
    captureState[hostName].status = "Triggering direct capture on " + hostObj.ip + ":" + hostObj.port + "...";
    if (manifest) renderHosts(manifest);
    try {
      const dr = await fetch("http://" + hostObj.ip + ":" + hostObj.port + "/screenshot", { method: "POST" });
      const meta = await dr.json();
      captureState[hostName] = {
        busy: false,
        status: meta.ok ? "Captured directly just now." : ("Capture failed: " + (meta.error || "unknown error")),
        meta: meta,
      };
      if (manifest) renderHosts(manifest);
      return;
    } catch (e) {}
  }

  captureState[hostName] = {
    busy: false,
    status: "Could not reach request.php or " + hostName + " watcher directly. Check PHP or watcher port.",
  };
  if (manifest) renderHosts(manifest);
}

async function runControl(hostName, action) {
  if (action === "reboot" && !window.confirm("Reboot " + hostName + "? This will interrupt any local Dorico run.")) {
    return;
  }
  const hostObj = ((manifest && manifest.hosts) || []).find(h => h.host === hostName);
  const prevEpoch = (hostObj && hostObj.last_command && hostObj.last_command.epoch) || 0;
  controlState[hostName] = { busy: true, status: "Sending " + action + " to " + hostName + "..." };
  if (manifest) renderHosts(manifest);

  let queuedViaPhp = false;
  try {
    const res = await fetch("request.php?host=" + encodeURIComponent(hostName) + "&action=" + encodeURIComponent(action), { method: "POST" });
    if (res.ok) {
      const js = await res.json();
      if (js && js.ok) queuedViaPhp = true;
    }
  } catch (e) {}

  if (queuedViaPhp) {
    controlState[hostName].status = "Queued " + action + "; waiting for " + hostName + "...";
    if (manifest) renderHosts(manifest);
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 1200));
      try {
        const hr = await fetch("hosts/" + encodeURIComponent(hostName) + ".json?t=" + Date.now(), { cache: "no-store" });
        if (hr.ok) {
          const hdata = await hr.json();
          const lc = hdata && hdata.last_command;
          if (lc && lc.epoch && lc.epoch > prevEpoch && lc.action === action) {
            controlState[hostName] = {
              busy: false,
              status: (lc.ok ? "Done (" : "Failed (") + lc.time + "): " + (lc.output || "ok"),
            };
            await refreshManifest();
            return;
          }
        }
      } catch (e) {}
    }
    controlState[hostName] = { busy: false, status: "Command queued; check host status shortly." };
    if (manifest) renderHosts(manifest);
    return;
  }

  if (hostObj && hostObj.ip && hostObj.port) {
    try {
      const dr = await fetch("http://" + hostObj.ip + ":" + hostObj.port + "/control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: action }),
      });
      const res = await dr.json();
      controlState[hostName] = {
        busy: false,
        status: (res.ok ? "Done (" : "Failed (") + action + "): " + (res.output || res.error || "ok"),
      };
      await refreshManifest();
      return;
    } catch (e) {}
  }

  controlState[hostName] = { busy: false, status: "Could not reach request.php or " + hostName + " control endpoint." };
  if (manifest) renderHosts(manifest);
}

function openModal(src) {
  document.getElementById("modal-img").src = src;
  document.getElementById("modal").classList.add("open");
}

async function refreshManifest() {
  try {
    const r = await fetch("manifest.json?t=" + Date.now(), { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    manifest = await r.json();
    const hosts = manifest.hosts || [];
    const running = hosts.filter(h => h.state === "running" && !h.stale).length;
    const atlas = manifest.tasks && manifest.tasks.atlas;
    const etaPart = atlas && atlas.eta_text ? (" · Atlas ETA: " + atlas.eta_text) : "";
    document.getElementById("summary").textContent = hosts.length + " host(s), " + running + " active" + etaPart;
    document.getElementById("updated").textContent = "Manifest: " + (manifest.generated_at || "-");
    renderHosts(manifest);
    renderTasks(manifest);
    renderPipeline(manifest);
  } catch (e) {
    document.getElementById("summary").textContent = "Waiting for manifest.json (" + e.message + ")";
  }
}

refreshManifest();
setInterval(() => {
  if (document.getElementById("autorefresh").checked) refreshManifest();
}, 5000);
</script>
</body>
</html>
"""


def install_www(www):
    """Create the shared www directory structure and static/PHP dashboard files."""
    for sub in ("hosts", "tasks", "screens", "requests"):
        os.makedirs(os.path.join(www, sub), exist_ok=True)
    for fname, body in (("index.html", _INDEX_HTML), ("request.php", _REQUEST_PHP)):
        target = os.path.join(www, fname)
        raw = body.encode("utf-8")
        try:
            with open(target, "rb") as f:
                if f.read() == raw:
                    continue
        except OSError:
            pass
        _atomic_write(target, raw)
    if not os.path.exists(os.path.join(www, "pipeline.json")):
        save_pipeline(www, [dict(s) for s in DEFAULT_PIPELINE])
    manifest = os.path.join(www, "manifest.json")
    if not os.path.exists(manifest):
        rebuild_manifest(www)
    return www


def _make_handler(www, host_name, atlas, port, capture_lock):
    class Handler(BaseHTTPRequestHandler):
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Cache-Control", "no-store")

        def _json(self, code, data):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 65536))
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                return {}

        def do_OPTIONS(self):  # noqa: N802
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):  # noqa: N802
            if self.path.startswith("/health"):
                return self._json(200, {"ok": True, "host": host_name, "time": time.strftime("%Y-%m-%d %H:%M:%S")})
            if self.path.startswith("/screenshot"):
                return self.do_POST()
            return self._json(404, {"ok": False, "error": "not found"})

        def do_POST(self):  # noqa: N802
            if self.path.startswith("/screenshot"):
                with capture_lock:
                    meta = capture_screens(www, host_name=host_name)
                    try:
                        publish_host(www, host_name=host_name, atlas=atlas, port=port)
                    except OSError:
                        pass
                return self._json(200 if meta.get("ok") else 500, meta)
            if self.path.startswith("/control"):
                body = self._read_json_body()
                action = body.get("action") or ""
                if not action and "action=" in self.path:
                    action = self.path.split("action=", 1)[1].split("&", 1)[0]
                if action not in CONTROL_ACTIONS:
                    return self._json(400, {"ok": False, "action": action, "error": "unsupported action"})
                with capture_lock:
                    res = run_control_action(action, www, atlas=atlas, host_name=host_name, port=port)
                return self._json(200 if res.get("ok") else 500, res)
            return self._json(404, {"ok": False, "error": "not found"})

        def log_message(self, fmt, *args):
            return

    return Handler


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        # Skip HTTPServer's socket.getfqdn("0.0.0.0") lookup, which can block >30s on macOS.
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


def _try_remount_smb(www, log=print):
    """Attempt to recover a stale /Volumes/kb SMB mount on macOS without blocking."""
    if sys.platform != "darwin" or not str(www or "").startswith("/Volumes/kb"):
        return False
    log("SMB share unavailable (%s); attempting remount..." % www)
    try:
        subprocess.run(["diskutil", "unmount", "force", "/Volumes/kb"], capture_output=True, text=True, timeout=15)
        time.sleep(1)
        r = subprocess.run(
            ["osascript", "-e", 'mount volume "smb://kb@192.168.50.3/kb"'],
            capture_output=True, text=True, timeout=20,
        )
        time.sleep(1)
        ok = os.path.isdir(www)
        log("SMB remount %s (rc=%s)" % ("succeeded" if ok else "failed", r.returncode))
        return ok
    except (OSError, subprocess.SubprocessError) as e:
        log("SMB remount error: %s" % e)
        return False


def watch(www, atlas=None, port=DEFAULT_PORT, interval=15.0, poll_interval=2.0, atlas_interval=60.0, host_name=None, log=print):
    """Run the cluster dashboard publisher and on-demand screenshot listener."""
    host_name = _safe_name(host_name or A.host())
    install_www(www)
    capture_lock = threading.Lock()
    server = _HTTPServer(("0.0.0.0", port), _make_handler(www, host_name, atlas, port, capture_lock))
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    log("dashboard watching host=%s ip=%s port=%d www=%s atlas=%s" % (host_name, lan_ip(), port, www, atlas or "-"))
    last_pub = 0.0
    last_atlas = 0.0
    smb_errors = 0
    try:
        while True:
            now = time.monotonic()
            try:
                if not os.path.isdir(www):
                    raise OSError("missing www dir: %s" % www)
                with capture_lock:
                    meta = process_requests(www, host_name=host_name)
                    if meta is not None:
                        log("captured %d screen(s) on request (ok=%s%s)" % (
                            meta.get("count", 0), meta.get("ok"),
                            ", err=" + meta["error"] if meta.get("error") else ""))
                    cmd_res = process_commands(www, host_name=host_name, atlas=atlas, port=port)
                    if cmd_res is not None:
                        log("control %s -> ok=%s (%s)" % (
                            cmd_res.get("action"), cmd_res.get("ok"), cmd_res.get("output") or ""))
                smb_errors = 0
            except OSError as e:
                smb_errors += 1
                log("request poll error (%d): %s" % (smb_errors, e))
                if smb_errors >= 3:
                    smb_errors = 0
                    _try_remount_smb(www, log=log)
            if now - last_pub >= interval:
                last_pub = now
                try:
                    if atlas and os.path.isdir(atlas) and (now - last_atlas >= atlas_interval):
                        last_atlas = now
                        publish_atlas(atlas, www)
                    publish_host(www, host_name=host_name, atlas=atlas, port=port)
                except OSError as e:
                    smb_errors += 1
                    log("publish error (%d): %s" % (smb_errors, e))
                    if smb_errors >= 3:
                        smb_errors = 0
                        _try_remount_smb(www, log=log)
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
