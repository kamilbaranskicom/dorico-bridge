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
"""
import json
import os
import time

BASE = os.environ.get("DORICO_BRIDGE_HOME", os.path.expanduser("~/.dorico-bridge"))
READY_FILE = os.path.join(BASE, "ready.json")
NOW_FILE = os.path.join(BASE, "queue-now.json")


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
    return state(path)["ready"]


def set_ready(flag, by="cli", path=None):
    path = path or READY_FILE
    d = {"ready": bool(flag), "since": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by}
    _write(path, d)
    return d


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
