"""Test-queue entry for `dorico-bridge roundtrip` (a job runs a script from this checkout):
    python3 tools/roundtrip_job.py PLAN.json FIXTURE --work DIR
Runs the bridge from this checkout, so the job tests the code in it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge.cli import main  # noqa: E402

main(["roundtrip"] + sys.argv[1:])
