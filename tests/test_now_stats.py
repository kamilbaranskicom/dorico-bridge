"""The strip's numbers are read outside Hammerspoon (hammerspoon/now_stats.py)."""
import importlib.util
import json
import os
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("now_stats", os.path.join(HERE, "..", "hammerspoon", "now_stats.py"))
NS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(NS)


class NowStats(unittest.TestCase):
    def test_waiting_eta_and_unreadable_state(self):
        now = time.mktime((2026, 12, 30, 3, 0, 0, 0, 0, -1))
        with tempfile.TemporaryDirectory() as d:
            for sub in ("state", "queue"):
                os.mkdir(os.path.join(d, sub))

            def put(sub, name, data):
                with open(os.path.join(d, sub, name + ".json"), "w") as f:
                    f.write(data if isinstance(data, str) else json.dumps(data))
            put("state", "old", {"state": "done", "started": "2026-12-29 01:00:00", "finished": "2026-12-29 01:10:00"})
            put("state", "cur", {"state": "running", "started": "2026-12-30 02:50:00", "progress": "10 / 20"})
            put("state", "broken", "{")
            for j, h in (("cur", ["mac2"]), ("next", ["mac2"]), ("elsewhere", ["mac1"]), ("old", ["any"]), ("broken", ["any"])):
                put("queue", j, {"hosts": h})
            put(".", "now", {"id": "cur"})
            r = NS.stats(d, os.path.join(d, "now.json"), ["x"], now=now)
        self.assertEqual((r["runs"], r["progress"], r["eta"], r["waiting"]), ("10 min", "10 / 20", "03:10", 1))
        self.assertEqual(r["etaAll"], "03:40 (1 guessed at 30 min)")

    def test_the_dashboard_plan_wins(self):
        now = time.mktime((2026, 12, 30, 3, 0, 0, 0, 0, -1))
        with tempfile.TemporaryDirectory() as root:
            jobs = os.path.join(root, "jobs")
            for sub in ("jobs/state", "jobs/queue", "www"):
                os.makedirs(os.path.join(root, sub))
            plan = {"epoch": now, "hosts": {"mb16julia.local": {"current": now + 600, "current_certain": True,
                                                                 "waiting": 3, "all_done": now + 3600, "rough": 2}}}
            with open(os.path.join(root, "www", "eta.json"), "w") as f:
                json.dump(plan, f)
            r = NS.stats(jobs, os.path.join(root, "now.json"), ["mb16julia", "mb16julia.local"], now=now)
            self.assertEqual((r["eta"], r["waiting"], r["etaAll"]), ("~03:10", 3, "04:00 (2 rough)"))
            r = NS.stats(jobs, os.path.join(root, "now.json"), ["other"], now=now)
            self.assertEqual((r["waiting"], r["etaAll"]), (0, "?"))          # fresh plan, nothing for this one
            r = NS.stats(jobs, os.path.join(root, "now.json"), ["mb16julia"], now=now + 600)
            self.assertNotIn("rough", r["etaAll"])                           # stale plan: its own guess

    def test_no_queue(self):
        self.assertEqual(NS.stats("/nowhere", "/nowhere/q.json")["waiting"], 0)


if __name__ == "__main__":
    unittest.main()
