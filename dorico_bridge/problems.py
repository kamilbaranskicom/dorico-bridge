"""
Problems: things the bridge could not do or check, written where a test cluster can pick them up.

When `apply` reads a saved file back and an item is still not as planned, the item becomes a problem record
(question, how to tell it is solved, what it needs). Records go to <share>/../problems/inbox/<host>.jsonl when a
share is configured in ~/.dorico-bridge/discover.json ("share" or "problems"), otherwise to
~/.dorico-bridge/problems.jsonl. A test-queue tool can turn them into jobs. Project paths are kept local: only the
project's file name goes into a shared record.
"""
import json
import os
import socket
import time


def problems_dir():
    try:
        from .discover import load_config
        c = load_config()
    except Exception:
        c = {}
    if os.environ.get("DORICO_BRIDGE_TEST_PROBLEMS"):
        return os.environ["DORICO_BRIDGE_TEST_PROBLEMS"]
    if c.get("problems"):
        return c["problems"]
    if c.get("share"):
        return os.path.join(os.path.dirname(c["share"].rstrip("/\\")), "problems")
    return None


def report(record):
    rec = dict(record, time=time.strftime("%Y-%m-%d %H:%M:%S"), host=socket.gethostname())
    d = problems_dir()
    if d:
        path = os.path.join(d, "inbox", "%s.jsonl" % rec["host"])
    else:
        path = os.path.expanduser("~/.dorico-bridge/problems.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return path


def report_failures(project, failed, source="apply"):
    for it in failed:
        report({"source": source, "project": os.path.basename(project), "kind": it["kind"],
                "target": it["target"], "want": it["want"], "have": it.get("have"), "error": it.get("error"),
                "question": "Why does '%s %s = %s' not hold after a file edit?" % (it["kind"], it["target"], it["want"]),
                "solved_when": "apply of the same item reads back as planned (or a live way does it and the "
                               "file shows how)",
                "needs": "dorico"})
