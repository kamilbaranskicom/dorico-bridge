"""Progress reporting hook and small file helpers.

dorico-bridge's long runs (popovers, properties, Setup checks) report progress through this module. By default
nothing is published; a cluster tool (dorico-lab's dashboard) calls `set_reporter(module)` with an object that has
`update_stage(www, stage_id, **kw)`, `publish_task(www, **kw)` and `activate(www, ...)`.
"""
import json
import os
import socket
import time

from .sweep import read_records  # noqa: F401  (re-exported)

_REPORTER = None


def set_reporter(obj):
    global _REPORTER
    _REPORTER = obj


def _call(name, *a, **kw):
    fn = getattr(_REPORTER, name, None) if _REPORTER is not None else None
    if fn is None:
        return None
    try:
        return fn(*a, **kw)
    except Exception:  # noqa: BLE001 - reporting never stops a run
        return None


def update_stage(*a, **kw):
    return _call("update_stage", *a, **kw)


def publish_task(*a, **kw):
    return _call("publish_task", *a, **kw)


def activate(*a, **kw):
    return _call("activate", *a, **kw)


def host():
    return (os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", "")) or socket.gethostname() or "host"


def atomic_json(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default if default is not None else {}


def format_duration(seconds):
    s = int(max(0, seconds or 0))
    return "%d h %02d min" % (s // 3600, s % 3600 // 60) if s >= 3600 else "%d min %02d s" % (s // 60, s % 60)


# names used by the modules moved from the dashboard era
_atomic_json, _read_json, _format_duration = atomic_json, read_json, format_duration
now = time.time
