"""Cluster web dashboard for Dorico discovery tasks and on-demand multi-monitor screenshots."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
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


def _atomic_write(path, content):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = bytes(content) if isinstance(content, (bytes, bytearray)) else content.encode("utf-8")
    if os.path.isfile(path):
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


def publish_atlas(atlas, www, progress=None):
    """Aggregate Options Atlas queue, results, and heartbeats into <www>/tasks/atlas.json."""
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
    payload = {
        "id": "atlas",
        "title": "Options Atlas",
        "kind": "atlas",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch": int(time.time()),
        "total": total_all,
        "done": done_all,
        "pct": round(100.0 * done_all / total_all, 1) if total_all else 0.0,
        "phases": phases,
        "beats": beats,
        "warnings": warnings,
    }
    path = publish_task(www, "atlas", payload)
    seed_hosts_from_atlas(www, beats)
    rebuild_manifest(www)
    return path


def _best_atlas_heartbeat(atlas, host_name):
    if not atlas:
        return {}
    return _read_json(os.path.join(atlas, "heartbeat", host_name + ".json")) or {}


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
        "left": hb.get("left", 0),
        "why": hb.get("why") or "",
        "atlas_time": hb.get("time") or "",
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


_REQUEST_PHP = """<?php
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$host = isset($_REQUEST['host']) ? $_REQUEST['host'] : '';
if (!preg_match('/^[A-Za-z0-9._-]+$/', $host)) {
    http_response_code(400);
    echo json_encode(array('ok' => false, 'error' => 'invalid host'));
    exit;
}

$reqDir = __DIR__ . '/requests';
if (!is_dir($reqDir)) {
    @mkdir($reqDir, 0777, true);
}
$reqFile = $reqDir . '/' . $host . '.req';
$payload = json_encode(array('host' => $host, 'requested_at' => time(), 'source' => 'web')) . "\\n";
if (@file_put_contents($reqFile, $payload) === false) {
    http_response_code(500);
    echo json_encode(array('ok' => false, 'error' => 'cannot write request file'));
    exit;
}
echo json_encode(array('ok' => true, 'host' => $host, 'time' => date('Y-m-d H:i:s'), 'epoch' => time()));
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
</main>
<div id="modal" class="modal" onclick="this.classList.remove('open')">
  <img id="modal-img" src="" alt="Full monitor screenshot">
</div>
<script>
let manifest = null;
const captureState = {};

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
  box.innerHTML = hosts.map(h => {
    const cls = badgeClass(h);
    const label = (h.stale && h.state === "running") ? "stale" : (h.state || "idle");
    const cs = captureState[h.host] || {};
    const meta = cs.meta || (data.screens && data.screens[h.host]);
    const mons = (h.monitors || []).map(m => m.name + (m.resolution ? " (" + m.resolution + ")" : "")).join(", ");
    const stats = h.discover && h.discover.stats ? JSON.stringify(h.discover.stats) : "";
    return '<div class="card">' +
      '<div class="row"><span class="host-name">' + esc(h.host) + '</span><span class="badge ' + cls + '">' + esc(label) + '</span></div>' +
      '<div class="kv">' +
        '<span>Mode</span><b>' + esc(h.mode || "-") + '</b>' +
        '<span>Current</span><b>' + esc(h.now || h.why || "-") + '</b>' +
        '<span>Progress</span><b>' + esc((h.done_here || 0) + ' done' + (h.left ? ', ' + h.left + ' left' : '')) + '</b>' +
        '<span>IP / Port</span><b>' + esc((h.ip || "-") + (h.port ? ":" + h.port : "")) + '</b>' +
        '<span>Dorico</span><b>' + esc(h.dorico_running === true ? "running" : (h.dorico_running === false ? "not running" : "-")) + '</b>' +
        '<span>Monitors</span><b>' + esc(mons || ((h.monitors && h.monitors.length) ? h.monitors.length : "-")) + '</b>' +
        (stats ? '<span>Stats</span><b>' + esc(stats) + '</b>' : '') +
        '<span>Last seen</span><b>' + esc(h.time || "-") + (h.epoch ? ' (' + ago(h.epoch) + ')' : '') + '</b>' +
      '</div>' +
      '<div class="row">' +
        '<button class="btn-primary" ' + (cs.busy ? 'disabled ' : '') + 'data-host="' + esc(h.host) + '" onclick="requestScreens(this.dataset.host)">' +
          (cs.busy ? 'Capturing monitors...' : 'Capture screens (on demand)') +
        '</button>' +
      '</div>' +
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
        '<div class="row"><span class="host-name">' + esc(t.title || "Options Atlas") + '</span><span class="badge running">' + t.done + ' / ' + t.total + ' (' + t.pct + '%)</span></div>' +
        '<div class="bar"><div style="width:' + t.pct + '%"></div></div>' +
        '<div class="phases">' + phasesHtml + '</div>' +
        warns +
        '<div class="shot-status">Updated ' + esc(t.time) + '</div>' +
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
    document.getElementById("summary").textContent = hosts.length + " host(s), " + running + " active";
    document.getElementById("updated").textContent = "Manifest: " + (manifest.generated_at || "-");
    renderHosts(manifest);
    renderTasks(manifest);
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
            if not self.path.startswith("/screenshot"):
                return self._json(404, {"ok": False, "error": "not found"})
            with capture_lock:
                meta = capture_screens(www, host_name=host_name)
                try:
                    publish_host(www, host_name=host_name, atlas=atlas, port=port)
                except OSError:
                    pass
            return self._json(200 if meta.get("ok") else 500, meta)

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
    try:
        while True:
            now = time.monotonic()
            try:
                with capture_lock:
                    meta = process_requests(www, host_name=host_name)
                    if meta is not None:
                        log("captured %d screen(s) on request (ok=%s%s)" % (
                            meta.get("count", 0), meta.get("ok"),
                            ", err=" + meta["error"] if meta.get("error") else ""))
            except OSError as e:
                log("request poll error: %s" % e)
            if now - last_pub >= interval:
                last_pub = now
                try:
                    if atlas and os.path.isdir(atlas) and (now - last_atlas >= atlas_interval):
                        last_atlas = now
                        publish_atlas(atlas, www)
                    publish_host(www, host_name=host_name, atlas=atlas, port=port)
                except OSError as e:
                    log("publish error: %s" % e)
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
