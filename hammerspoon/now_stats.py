"""Numbers for the right corner of the "now testing" strip (runner.lua, nowStats): how long the job runs, its ETA, how
much waits in the queue. Reads the test queue's folder, which may be on a slow share, so it runs as its own process.

    python3 now_stats.py JOBS_DIR QUEUE_NOW_JSON [HOST_NAME ...]     -> one JSON object on stdout
"""
import json
import os
import re
import sys
import time


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def stamp(s):
    m = re.search(r"\d+-\d+-\d+ \d+:\d+:\d+", str(s or ""))
    return time.mktime(time.strptime(m.group(0), "%Y-%m-%d %H:%M:%S")) if m else None


def dur(sec):
    sec = max(0, int(sec or 0))
    if sec < 60:
        return "%d s" % sec
    return "%d min" % (sec // 60) if sec < 3600 else "%d h %02d min" % (sec // 3600, sec % 3600 // 60)


def template(jid):
    return re.sub(r"-\d{8}-\d{4}$", "", str(jid))


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def shared_plan(jobs, hosts, now):
    """The dashboard's plan, if a lab publishes one next to the queue (<jobs>/../www/eta.json, dorico-lab): the strip
    then shows the same ETA as the dashboard. None without a fresh one; {} when it has nothing for this computer."""
    d = read(os.path.join(os.path.dirname(os.path.normpath(jobs)), "www", "eta.json"))
    if not isinstance(d, dict) or now - float(d.get("epoch") or 0) > 180:
        return None
    want = {str(h).lower().split(".")[0] for h in hosts if h}
    for name, v in (d.get("hosts") or {}).items():
        if str(name).lower().split(".")[0] in want:
            return v if isinstance(v, dict) else {}
    return {}


def stats(jobs, queue_now, hosts=(), now=None):
    now = now or time.time()
    q, st, states, last = read(queue_now) or {}, {}, {}, {}
    names = {d: [f[:-5] for f in (os.listdir(os.path.join(jobs, d)) if os.path.isdir(os.path.join(jobs, d)) else [])
                 if f.endswith(".json") and not f.startswith("._")] for d in ("state", "queue")}
    for jid in names["state"]:
        s = read(os.path.join(jobs, "state", jid + ".json"))
        if not s:
            states[jid] = {}                             # unreadable is not the same as never started
            continue
        states[jid] = s
        a, b = stamp(s.get("started")), stamp(s.get("finished"))
        if s.get("state") == "done" and a and b and b - a > 120:      # under 2 min = failed early, not a duration
            if last.get(template(jid), (0, 0))[0] < b:
                last[template(jid)] = (b, b - a)
    cur, eta_cur, jid = states.get(q.get("id")), 0, q.get("id")
    if cur:
        started = stamp(cur.get("started"))
        if started:
            st["runs"] = dur(now - started)
        log = os.path.expanduser("~/.dorico-bridge/jobs/%s.log" % jid)
        if os.path.exists(log):
            st["lastStep"] = dur(now - os.path.getmtime(log)) + " ago"
        prog = str(cur.get("progress") or "")
        m = re.search(r"ETA (\d+:\d+)", prog)
        eta = m.group(1) if m else None
        m = re.search(r"(\d+) / (\d+)", prog)
        if not m:
            m = next(filter(None, (re.search(r"(\d+)/(\d+)", str(x)) for x in reversed(cur.get("log_tail") or []))), None)
        n, total = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        if total:
            st["progress"] = "%d / %d" % (n, total)
        if started and n and total:
            eta_cur = max(0, (now - started) * (total - n) / n)
            eta = eta or clock(now + eta_cur)
        elif started and template(jid) in last:
            eta_cur = max(0, last[template(jid)][1] - (now - started))
            eta = eta or "~" + clock(now + eta_cur)
        if eta:
            st["eta"] = eta
    waiting, total, guessed = 0, eta_cur, 0
    for w in names["queue"]:
        if w == jid or (w in states and states[w].get("state") != "queued"):
            continue
        j = read(os.path.join(jobs, "queue", w + ".json"))
        if j and any(h in ("any", "mac2") or h in hosts for h in j.get("hosts") or ["any"]):
            waiting += 1
            known = last.get(template(w))
            total += known[1] if known else 1800
            guessed += not known
    st["waiting"] = waiting
    st["etaAll"] = clock(now + total) + (" (%d guessed at 30 min)" % guessed if guessed else "")
    plan = shared_plan(jobs, hosts, now)
    if plan is not None:                  # the dashboard's numbers win: one ETA, not two (31.12.2026)
        if plan.get("current"):
            st["eta"] = ("~" if plan.get("current_certain", True) else "≈") + clock(plan["current"])
        st["waiting"] = int(plan.get("waiting") or 0)
        st["etaAll"] = (clock(plan["all_done"]) if plan.get("all_done") else "?") + (
            " (%d rough)" % plan["rough"] if plan.get("rough") else "")
    return st


if __name__ == "__main__":
    print(json.dumps(stats(sys.argv[1], sys.argv[2], [h for h in sys.argv[3:] if h])))
