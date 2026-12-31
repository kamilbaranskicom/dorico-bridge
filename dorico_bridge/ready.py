"""
"Ready for testing": may automated runs (a test queue, e.g. dorico-lab's) use Dorico on this computer now?

One switch per computer, in ~/.dorico-bridge/ready.json, set from the Hammerspoon menu ("Ready for testing"),
from `dorico-bridge ready on|off`, or remotely (a dashboard). A scheduler reads it before it starts a job and
while one runs: switched off, the job stops at once (runner.lua ends its Hammerspoon job, announce.py its process) and
goes back to its queue.

    {"ready": true, "since": "2026-12-10 22:30:00", "by": "menu"}

Missing file = not ready: a computer someone works on is never taken by surprise. `allow_tests: false` in
discover.json wins over the switch (a computer that is never for tests).

A scheduler may write what runs now to ~/.dorico-bridge/queue-now.json ({"title", "owner", "progress", "since"});
the menu shows it.

"Lab" is the switch above it: is this computer part of a test cluster now (shared folder, updates, dashboard,
the cluster's services)? Off, for example for a concert or a rehearsal, nothing of the cluster runs here: Ready
is off with it, and every service that reads ~/.dorico-bridge/lab.json stands still. Ready switched on turns the
lab on too.

    {"on": false, "since": "2026-12-31 03:00:00", "by": "menu"}

Missing file = on, except on a computer whose discover.json says `allow_tests: false` (one used for production):
there it is off until someone switches it on.

The Hammerspoon runner writes the state of the shared folder to ~/.dorico-bridge/share-state.json ({"state":
"up" | "down" | "stale" | "not mounted" | ..., "time"}); services read it instead of touching a mount that may
hang (share_usable()).
"""
import json
import os
import time

BASE = os.environ.get("DORICO_BRIDGE_HOME", os.path.expanduser("~/.dorico-bridge"))
READY_FILE = os.path.join(BASE, "ready.json")
NOW_FILE = os.path.join(BASE, "queue-now.json")
LAB_FILE = os.path.join(BASE, "lab.json")
SHARE_STATE_FILE = os.path.join(BASE, "share-state.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def state(path=None):
    """{"ready": bool, "since": str, "by": str} (not ready when there is no file)."""
    path = path or READY_FILE
    d = _read(path) or {}
    return {"ready": bool(d.get("ready")), "since": d.get("since", ""), "by": d.get("by", "")}


def is_ready(conf=None, path=None):
    if conf and conf.get("allow_tests") is False:
        return False
    if not lab_on(conf, path=os.path.join(os.path.dirname(path), "lab.json") if path else None):
        return False
    return state(path)["ready"]


def set_ready(flag, by="cli", path=None):
    path = path or READY_FILE
    d = {"ready": bool(flag), "since": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by}
    _write(path, d)
    if flag:
        lab = os.path.join(os.path.dirname(path), "lab.json")
        if not lab_on(None, path=lab):
            set_lab(True, by=by, path=lab)
    return d


def lab_state(conf=None, path=None):
    """{"on": bool, "since": str, "by": str, "default": bool} (default: no file, the computer's default)."""
    path = path or LAB_FILE
    d = _read(path)
    if d is None:
        return {"on": not (conf and conf.get("allow_tests") is False), "since": "", "by": "", "default": True}
    return {"on": bool(d.get("on")), "since": d.get("since", ""), "by": d.get("by", ""), "default": False}


def lab_on(conf=None, path=None):
    return lab_state(conf, path)["on"]


def set_lab(flag, by="cli", path=None):
    """Lab on or off on this computer. Off switches Ready off as well (a running test stops)."""
    path = path or LAB_FILE
    d = {"on": bool(flag), "since": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by}
    _write(path, d)
    if not flag:
        ready = os.path.join(os.path.dirname(path), "ready.json")
        if state(ready)["ready"]:
            set_ready(False, by=by, path=ready)
    return d


def share_state(path=None, stale_after=180):
    """What the runner last saw of the shared folder: {"state", "time", ...}; {} when it does not watch it (no file,
    or no news for stale_after seconds)."""
    path = path or SHARE_STATE_FILE
    d = _read(path) or {}
    try:
        if time.time() - os.path.getmtime(path) > stale_after:
            return {}
    except OSError:
        return {}
    return d


def share_usable(path=None):
    """False only when the runner says the shared folder is down or hanging: then do not touch it (a call on a dead
    SMB mount does not come back). Unknown = usable, as before the runner watched it."""
    return share_state(path).get("state") not in ("down", "stale", "unmounting")


def now(path=None):
    path = path or NOW_FILE
    return _read(path) or {}


def set_now(info, path=None):
    """What the scheduler runs here now (None: nothing)."""
    path = path or NOW_FILE
    if not info:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    _write(path, dict(info, updated=time.strftime("%Y-%m-%d %H:%M:%S")))
