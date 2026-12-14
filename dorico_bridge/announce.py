"""
Who drives Dorico right now - said by the bridge, not by the test (Kamil, 14.12.2026).

Every queue job runs with DORICO_JOB_ID in its environment (dorico-lab jobs.py). Inside such a job the bridge
lets nothing through to Dorico (Remote Control requests, Hammerspoon Lua) until the test has said what it tests:
dorico-lab now_testing.say(what, why=, where=, step=) from the same process (or its parent). Undeclared, the
bridge raises UndeclaredTest and puts "REFUSED" on the "now testing" strip. Declared, every command the bridge
sends is written into ~/.dorico-bridge/now-testing.json ("bridge": last command, count, time), so the strip shows
what really goes to Dorico and how long ago, whatever the test says or forgets to say.
Outside queue jobs (Kamil, MCP, other agents) nothing is gated or written.
"""
import json
import os
import time

PATH = os.path.expanduser("~/.dorico-bridge/now-testing.json")
_sent = 0


class UndeclaredTest(RuntimeError):
    """A queue job sent something to Dorico before saying what it tests."""


def job_id():
    return os.environ.get("DORICO_JOB_ID", "")


def _read():
    try:
        with open(PATH, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d):
    tmp = "%s.%d.bridge.tmp" % (PATH, os.getpid())
    try:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, PATH)
    except OSError:
        pass


def declared(d=None):
    d = _read() if d is None else d
    return d.get("pid") in (os.getpid(), os.getppid())


def gate(kind, what):
    """Called by the bridge before anything goes to Dorico. kind: "command" (a Dorico command), "request"
    (getstatus, getproperties, ...), "lua" (a Hammerspoon job)."""
    global _sent
    jid = job_id()
    if not jid:
        return
    what = " ".join(str(what or "").split())[:200]
    d = _read()
    if not declared(d):
        _write({"what": "REFUSED by the bridge: queue job %s did not say what it tests" % jid,
                "why": "it sent %s '%s' before now_testing.say(what, why=..., where=...); nothing goes to Dorico "
                       "until it does" % (kind, what[:120]),
                "job": os.environ.get("DORICO_JOB_TITLE", ""), "job_id": jid,
                "time": time.strftime("%Y-%m-%d %H:%M:%S"), "pid": d.get("pid"), "refused": True})
        raise UndeclaredTest("REFUSED by dorico-bridge: queue job %s sent %s '%s' to Dorico before saying what it "
                             "tests. Call now_testing.say(what, why=..., where=...) first (dorico-lab "
                             "dorico_lab/now_testing.py)." % (jid, kind, what[:120]))
    _sent += 1
    b = d.get("bridge") if isinstance(d.get("bridge"), dict) else {}
    b.update(n=_sent, epoch=int(time.time()), time=time.strftime("%H:%M:%S"), kind=kind)
    b["command" if kind == "command" else "other"] = what
    d["bridge"], d["job_id"] = b, jid
    _write(d)
