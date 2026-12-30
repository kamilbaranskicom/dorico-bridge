"""Ready for testing switched off under a queue job: its process ends at the next call to Dorico, whatever it catches."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = r'''
import os, sys, threading, time
from dorico_bridge import announce, live
hs = live.Hammerspoon(base=sys.argv[1])
announce._write({"what": "a test", "pid": os.getpid()})
def runner():                                   # answers every job as runner.lua does
    jobs, out = os.path.join(sys.argv[1], "jobs"), os.path.join(sys.argv[1], "out")
    while True:
        for n in [x for x in os.listdir(jobs) if x.endswith(".lua")]:
            os.remove(os.path.join(jobs, n))
            with open(os.path.join(out, n[:-4] + ".txt.tmp"), "w") as f:
                f.write(ANSWER)
            os.replace(os.path.join(out, n[:-4] + ".txt.tmp"), os.path.join(out, n[:-4] + ".txt"))
        time.sleep(0.02)
ANSWER = "OK (0.1 s)\nfine\n"
threading.Thread(target=runner, daemon=True).start()
print(hs.run("return 1", 5), flush=True)
if sys.argv[2] == "off":
    os.remove(os.path.join(os.environ["DORICO_BRIDGE_HOME"], "ready.json"))
else:
    ANSWER = "ERROR (runner)\nSTOPPED: Ready for testing is off\n"
for _ in range(3):
    try:
        print("recorded", hs.run("return 2", 5), flush=True)
    except Exception as e:
        print("caught", e, flush=True)
'''


class ReadyOff(unittest.TestCase):
    def go(self, how, job="job1"):
        with tempfile.TemporaryDirectory() as d:
            home = os.path.join(d, ".dorico-bridge")
            for x in ("jobs", "out"):
                os.makedirs(os.path.join(home, "hs", x))
            with open(os.path.join(home, "ready.json"), "w") as f:
                json.dump({"ready": True}, f)
            env = dict(os.environ, HOME=d, USERPROFILE=d, DORICO_BRIDGE_HOME=home, DORICO_JOB_ID=job,
                       PYTHONPATH=os.path.dirname(HERE))
            return subprocess.run([sys.executable, "-c", PROBE, os.path.join(home, "hs"), how], env=env, capture_output=True,
                                  text=True, timeout=60)

    def test_the_process_ends_and_records_nothing(self):
        for how in ("off", "stopped by the runner"):
            r = self.go(how)
            self.assertEqual(r.returncode, 75, r.stderr)
            self.assertIn("fine", r.stdout)
            self.assertNotIn("recorded", r.stdout)
            self.assertNotIn("caught", r.stdout)
            self.assertIn("Ready for testing is off", r.stderr)

    def test_work_outside_the_queue_goes_on(self):
        r = self.go("off", job="")
        self.assertEqual((r.returncode, r.stdout.count("recorded")), (0, 3), r.stderr)


if __name__ == "__main__":
    unittest.main()
