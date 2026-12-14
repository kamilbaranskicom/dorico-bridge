"""
Who drives Dorico right now - said by the bridge, not by the test (Kamil, 14.12.2026).

Every queue job runs with DORICO_JOB_ID in its environment (dorico-lab jobs.py). Inside such a job the bridge
lets nothing through to Dorico (Remote Control requests, Hammerspoon Lua) until the test has said what it tests:
dorico-lab now_testing.say(what, why=, where=, step=) from the same process (or its parent). Undeclared, the
bridge raises UndeclaredTest and puts "REFUSED" on the "now testing" strip. Declared, every command the bridge
sends is written into ~/.dorico-bridge/now-testing.json ("bridge": last command, count, time), so the strip shows
what really goes to Dorico and how long ago, whatever the test says or forgets to say.
Outside queue jobs (Kamil, MCP, other agents) nothing is gated or written.

Disturbed steps (Kamil, 14.12): a step is what a test declared with one now_testing.say() until the next one.
Hammerspoon (runner.lua) records the user's own mouse/keyboard input in ~/.dorico-bridge/user-input.json (events
the tests post are skipped). When a step had such input, the bridge appends it to
~/.dorico-bridge/jobs/<job id>.disturbed.jsonl ({"job", "step", "from", "to", "input": [bursts]}); jobs.py counts
them into the job's state ("disturbed") and the dashboard shows a warning. The strip says it while it happens.
Results recorded during a marked step should not count as proof (user_input(t0, t1) answers it for any window).
"""
import atexit
import json
import os
import time

PATH = os.path.expanduser("~/.dorico-bridge/now-testing.json")
UI_PATH = os.path.expanduser("~/.dorico-bridge/user-input.json")
_sent = 0
_step = {"key": None, "start": None, "what": "", "atexit": False}


def user_input(t0, t1):
    """The user's own mouse/keyboard bursts (runner.lua) that overlap [t0, t1] (epoch seconds)."""
    try:
        with open(UI_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    return [b for b in (d.get("bursts") or []) if isinstance(b, dict)
            and float(b.get("to") or 0) >= t0 and float(b.get("from") or 0) <= t1]


def disturbed_log(jid=None):
    return os.path.expanduser("~/.dorico-bridge/jobs/%s.disturbed.jsonl" % (jid or job_id()))


def _kinds(bursts):
    k = {}
    for b in bursts:
        for n, c in (b.get("kinds") or {}).items():
            k[n] = k.get(n, 0) + int(c)
    return ", ".join("%s %d" % (n, c) for n, c in sorted(k.items()))


def _close_step(now=None):
    """The step that just ended: if the user's input fell into it, write it down."""
    if _step["key"] is None or not job_id():
        return
    now = now or time.time()
    hits = user_input(_step["start"], now)
    if hits:
        rec = {"job": job_id(), "step": _step["what"], "from": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_step["start"])),
               "to": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), "input": hits}
        try:
            os.makedirs(os.path.dirname(disturbed_log()), exist_ok=True)
            with open(disturbed_log(), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
    _step["key"] = None


def _step_start(d, now):
    try:
        return time.mktime(time.strptime(str(d.get("time"))[:19], "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return now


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
    now = time.time()
    key = (d.get("what"), d.get("time"), d.get("step"))
    if key != _step["key"]:
        _close_step(now)
        _step.update(key=key, start=min(now, _step_start(d, now)), what=" ".join(str(d.get("what") or "").split())[:200])
        if not _step["atexit"]:
            atexit.register(_close_step)
            _step["atexit"] = True
    hits = user_input(_step["start"], now)
    if hits:
        d["disturbed"] = ("YOUR MOUSE/KEYBOARD during this step (%s) - the step is marked as disturbed"
                          % _kinds(hits))
    else:
        d.pop("disturbed", None)
    b = d.get("bridge") if isinstance(d.get("bridge"), dict) else {}
    b.update(n=_sent, epoch=int(time.time()), time=time.strftime("%H:%M:%S"), kind=kind)
    b["command" if kind == "command" else "other"] = what
    d["bridge"], d["job_id"] = b, jid
    _write(d)
