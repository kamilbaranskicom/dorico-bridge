"""
Run Remote Control API requests on the Mac that runs Dorico (the API listens on 127.0.0.1 only).

    python3 -m dorico_bridge.rc_runner REQUESTS.json RESULTS.json

REQUESTS.json: a list; each item is either a request {"message": "getstatus", ...} or {"command": "Edit.Foo?Bar=1"}.
RESULTS.json:  {"ok": bool, "responses": [...], "pushed": [...], "error": str|None}
Started by Hammerspoon (live.Hammerspoon.remote) so that agents in a VM or elsewhere can use the API.
The session token is kept in ~/.dorico-bridge/session.json; only the first connection shows "Allow".
"""
import json
import os
import sys
import traceback

from .live import RemoteControl


def main(argv=None):
    argv = argv or sys.argv[1:]
    src, dst = argv[0], argv[1]
    res = {"ok": False, "responses": [], "pushed": [], "error": None}
    try:
        with open(src) as f:
            reqs = json.load(f)
        rc = RemoteControl(timeout=30)
        rc.connect()
        for r in reqs:
            if "command" in r:
                res["responses"].append(rc.request("command", command=r["command"]))
            else:
                r = dict(r)
                res["responses"].append(rc.request(r.pop("message"), **r))
        res["pushed"] = rc.pushed[-20:]
        rc.close()
        res["ok"] = True
    except Exception:
        res["error"] = traceback.format_exc()[-2000:]
    tmp = dst + ".tmp"
    with open(tmp, "w") as f:
        json.dump(res, f, ensure_ascii=False)
    os.replace(tmp, dst)


if __name__ == "__main__":
    main()
