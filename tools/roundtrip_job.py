"""Test-queue entry for `dorico-bridge roundtrip` (a job runs a script from this checkout):
    python3 tools/roundtrip_job.py PLAN.json FIXTURE --work DIR
Runs the bridge from this checkout, so the job tests the code in it. The Hammerspoon bridge folder and module
come from ~/.dorico-bridge/discover.json (hs_base, hs_module) unless --base/--module are given."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge.cli import main  # noqa: E402

args = sys.argv[1:]
try:
    with open(os.path.expanduser("~/.dorico-bridge/discover.json"), encoding="utf-8") as f:
        conf = json.load(f)
except (OSError, ValueError):
    conf = {}
if "--base" not in args:
    args += ["--base", conf.get("hs_base") or os.path.expanduser("~/.dorico-bridge/hs")]
if "--module" not in args and conf.get("hs_module"):
    args += ["--module", conf["hs_module"]]
if "--owner" not in args:
    args += ["--owner", "test queue: roundtrip"]
main(["roundtrip"] + args)
