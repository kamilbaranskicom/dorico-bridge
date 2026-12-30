"""
Who drives Dorico right now, and was the user's hand in it - said by the bridge, not by the test (Kamil, 14.12.2026).

Identity. Every queue job runs with DORICO_JOB_ID (dorico-lab jobs.py). Inside such a job the bridge lets nothing
through to Dorico (Remote Control requests, Hammerspoon Lua) until the process that sends it has said what it tests:
dorico-lab now_testing.say(what, why=, where=, step=) in the same process (a declaration by a parent counts only if
the parent is a test, not the queue). Undeclared: UndeclaredTest, and "REFUSED" on the strip.

What goes to Dorico. Every call is written into ~/.dorico-bridge/now-testing.json ("bridge": last command, count,
time), so the strip shows what really reaches Dorico.

The user's hand. Hammerspoon (runner.lua) records the user's own mouse/keyboard input in
~/.dorico-bridge/user-input.json (events the tests post are skipped). The bridge checks it on every call and writes
~/.dorico-bridge/jobs/<job id>.disturbed.jsonl, whatever the test does:
  {"type": "input", ...}  every burst of input once, with the bridge calls just before it and the next call -
                          the exact place in any test, also one that never declares steps;
  {"type": "step", ...}   every step that had input. A step starts at each now_testing.say() of the test and at
                          each experiment the bridge runs (experiments.py: Lab.command_experiment, Bench.experiment),
                          so an atlas or sweep job is marked per experiment, not as one block.
Experiment results carry it themselves: res["disturbed"] = True and res["user_input"] = [bursts].
Not every touch disturbs (30.12.2026): a step counts as disturbed when it used the mouse or the keys itself ("[input]" in
the runner's answer) or when the user clicked, typed or scrolled in Dorico. An export, a file check or a Remote Control
test goes on while the user works in another app, and its result counts.
jobs.py counts the entries into the job's state; the dashboard shows a warning; the strip says it while it happens.
Ready for testing (30.12.2026). Switched off while a queue job runs, the job's process ends at its next call to Dorico
(NotReady, exit code STOPPED_EXIT; the queue takes the job back), so no probe records a refused step as a result.
Outside queue jobs (Kamil, MCP, other agents) nothing is gated or written.
"""
import atexit
import json
import os
import sys
import time

from . import ready

PATH = os.path.expanduser("~/.dorico-bridge/now-testing.json")
UI_PATH = os.path.expanduser("~/.dorico-bridge/user-input.json")
_sent = 0
_step = {"decl": None, "start": None, "what": "", "open": False, "atexit": False, "input": False}
_calls = []          # (epoch, kind, what) of the last bridge calls
_logged = set()      # bursts already written (their start time)


class UndeclaredTest(RuntimeError):
    """A queue job sent something to Dorico before saying what it tests."""


STOPPED_EXIT = 75     # EX_TEMPFAIL: not a failure of the test, run it again later


class NotReady(SystemExit):
    """Ready for testing was switched off under a queue job. A SystemExit: probes catch Exception around one step and
    would go on with the next one."""

    def __init__(self):
        super().__init__(STOPPED_EXIT)

    def __str__(self):
        return "Ready for testing is off: the job ends here and goes back to its queue"


def check_ready():
    """End this queue job's process when the user has switched Ready for testing off."""
    if not job_id() or ready.is_ready():
        return
    time.sleep(0.2)                      # the file is being written at this very moment
    if not ready.is_ready():
        stop()


def stop():
    e = NotReady()
    print(str(e), file=sys.stderr, flush=True)
    raise e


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
    if d.get("pid") == os.getpid():
        return True
    # the queue's own line ("queue job <id>", written by jobs.py) does not declare the test it starts; a script job
    # whose queue entry says what it tests is written as "script job <id>" and counts as the parent's declaration
    return d.get("pid") == os.getppid() and not str(d.get("job") or "").startswith("queue job ")


def user_input(t0, t1):
    """The user's own mouse/keyboard bursts (runner.lua) that overlap [t0, t1] (epoch seconds)."""
    try:
        with open(UI_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    return [b for b in (d.get("bursts") or []) if isinstance(b, dict)
            and float(b.get("to") or 0) >= t0 and float(b.get("from") or 0) <= t1]


def used_input():
    """The step that runs now used the mouse or the keys itself (live.py, from the runner's answer)."""
    _step["input"] = True


def disturbing(t0, t1):
    """The user's input in [t0, t1] that can have changed the result of the step (a runner from before 30.12.2026 does
    not say whether Dorico got it: then all of it)."""
    hits = user_input(t0, t1)
    return hits if _step["input"] else [b for b in hits if b.get("dorico", True)]


def disturbed_log(jid=None):
    return os.path.expanduser("~/.dorico-bridge/jobs/%s.disturbed.jsonl" % (jid or job_id()))


def _ts(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def _append(rec):
    try:
        os.makedirs(os.path.dirname(disturbed_log()), exist_ok=True)
        with open(disturbed_log(), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _kinds(bursts):
    k = {}
    for b in bursts:
        for n, c in (b.get("kinds") or {}).items():
            k[n] = k.get(n, 0) + int(c)
    return ", ".join("%s %d" % (n, c) for n, c in sorted(k.items()))


def _close_step(now=None):
    """The step that just ended: if the user's input fell into it, write it down."""
    if not _step["open"] or not job_id():
        return
    now = now or time.time()
    hits = disturbing(_step["start"], now)
    if hits:
        _append({"type": "step", "job": job_id(), "step": _step["what"], "from": _ts(_step["start"]), "to": _ts(now),
                 "input": hits})
    _step["open"] = False


def _open_step(what, start):
    _step.update(start=start, what=" ".join(str(what or "").split())[:200], open=True, input=False)
    if not _step["atexit"]:
        atexit.register(_close_step)
        _step["atexit"] = True


def step(what):
    """The bridge starts a step of its own (one experiment). Ends the step before it."""
    if not job_id():
        return
    now = time.time()
    _close_step(now)
    _open_step(what, now)
    d = _read()
    if declared(d):
        d["step"] = " ".join(str(what or "").split())[:200]
        _write(d)


def experiment(label, run):
    """Run one experiment as one step; its result dict gets "disturbed" and "user_input" when the user's input
    fell into it (queue jobs only)."""
    t0 = time.time()
    step(label)
    res = run()
    if job_id() and isinstance(res, dict):
        hits = disturbing(t0, time.time())
        if hits:
            res["disturbed"], res["user_input"] = True, hits
    return res


def _decl_start(d, now):
    try:
        return min(now, time.mktime(time.strptime(str(d.get("time"))[:19], "%Y-%m-%d %H:%M:%S")))
    except (ValueError, OverflowError):
        return now


def _bursts_once(now, what):
    """Each burst of input once, with the bridge calls around it: the exact place, for any test."""
    for b in user_input(now - 600, now):
        key = round(float(b.get("from") or 0), 3)
        if key in _logged:
            continue
        _logged.add(key)
        before = [{"time": _ts(t), "kind": k, "what": w} for t, k, w in _calls if t <= float(b.get("from") or 0)][-5:]
        _append({"type": "input", "job": job_id(), "step": _step["what"], "from": _ts(float(b["from"])),
                 "to": _ts(float(b.get("to") or b["from"])), "kinds": b.get("kinds"), "src": b.get("src"),
                 "calls_before": before, "next_call": what})


def gate(kind, what, dorico=True):
    """Called by the bridge before anything goes to Dorico. kind: "command" (a Dorico command), "request"
    (getstatus, getproperties, ...), "lua" (a Hammerspoon job; dorico=False: one that does not touch Dorico)."""
    global _sent
    jid = job_id()
    if not jid:
        return
    if dorico:
        check_ready()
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
    decl = (d.get("what"), d.get("time"), d.get("pid"))
    if decl != _step["decl"]:                     # the test declared a new step
        _close_step(now)
        _step["decl"] = decl
        _open_step(d.get("what"), _decl_start(d, now))
    _bursts_once(now, what)
    _calls.append((now, kind, what))
    del _calls[:-20]
    hits = disturbing(_step["start"], now)
    if hits:
        d["disturbed"] = ("YOUR MOUSE/KEYBOARD during this step (%s) - the step is marked as disturbed"
                          % _kinds(hits))
    else:
        d.pop("disturbed", None)
    b = d.get("bridge") if isinstance(d.get("bridge"), dict) else {}
    b.update(n=_sent, epoch=int(now), time=time.strftime("%H:%M:%S"), kind=kind)
    b["command" if kind == "command" else "other"] = what
    d["bridge"], d["job_id"] = b, jid
    _write(d)
