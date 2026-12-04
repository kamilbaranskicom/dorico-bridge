"""Two agents share one bridge folder: the reservation keeps them from interfering (no Dorico needed)."""
import json
import os
import tempfile
import time
import unittest

from dorico_bridge.live import Hammerspoon
from dorico_bridge.workflows import export_pdfs


class Reservation(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        for d in ("jobs", "out"):
            os.makedirs(os.path.join(self.base, d))
        self.a = Hammerspoon(self.base, owner="Agent A", timeout=1)
        self.b = Hammerspoon(self.base, owner="Agent B", timeout=1)

    def jobs(self):
        return [f for f in os.listdir(os.path.join(self.base, "jobs")) if f.endswith(".lua")]

    def test_other_agent_gets_busy_at_once(self):
        self.assertTrue(self.a.reserve("export PDFs of Song")[0])
        t = time.time()
        ok, text = self.b.run("return 1")
        self.assertFalse(ok)
        self.assertTrue(text.startswith("BUSY: Agent A is working in Dorico (export PDFs of Song)"), text)
        self.assertLess(time.time() - t, 0.5)
        self.assertEqual(self.jobs(), [])
        self.assertFalse(self.b.reserve("something else")[0])
        self.assertFalse(self.b.release()[0])

    def test_owner_jobs_carry_the_owner_and_renew(self):
        self.a.reserve("task", ttl=60)
        before = self.a.lease()["expires"]
        time.sleep(0.05)
        self.a.run("return 1", timeout=0.2)                 # no runner here: TIMEOUT, but the job was queued
        job = open(os.path.join(self.base, "jobs", self.jobs()[0])).read()
        self.assertTrue(job.startswith("-- dorico-bridge owner: Agent A\n"))
        self.assertGreater(self.a.lease()["expires"], before)

    def test_jobs_without_dorico_pass_a_reservation(self):
        self.a.reserve("export PDFs of Song", ttl=60)
        before = self.a.lease()["expires"]
        ok, text = self.b.run("return 1", timeout=0.2, dorico=False)   # no runner here: TIMEOUT, but queued
        self.assertFalse(text.startswith("BUSY"), text)
        job = open(os.path.join(self.base, "jobs", self.jobs()[0])).read()
        self.assertTrue(job.startswith("-- dorico-bridge owner: Agent B\n-- dorico-bridge uses-dorico: no\n"))
        self.assertEqual(self.a.lease()["owner"], "Agent A")
        self.a.run("return 1", timeout=0.1, dorico=False)               # the owner's no-Dorico job does not renew
        self.assertEqual(self.a.lease()["expires"], before)

    def test_runner_reads_the_header(self):
        lua = open(os.path.join(os.path.dirname(__file__), "..", "hammerspoon", "runner.lua"), encoding="utf-8").read()
        self.assertIn('uses%-dorico: no', lua)
        self.assertIn('l.owner ~= owner and not withoutDorico', lua)

    def test_expired_and_released(self):
        self.a.reserve("task", ttl=1)
        with open(os.path.join(self.base, "out", "_lease.json")) as f:
            l = json.load(f)
        l["expires"] = time.time() - 1
        with open(os.path.join(self.base, "out", "_lease.json"), "w") as f:
            json.dump(l, f)
        self.assertTrue(self.b.reserve("now B")[0])
        self.assertTrue(self.b.release()[0])
        self.assertIsNone(self.a.lease())
        self.a.reserve("again")
        self.assertTrue(self.b.release(force=True)[0])

    def test_workflows_answer_busy(self):
        self.a.reserve("long task")
        r = export_pdfs(self.b, "/x/Song.dorico", "/x/out", "/x/out")
        self.assertFalse(r["ok"])
        self.assertTrue(r.get("busy"))
        self.assertIn("Agent A", r["error"])


if __name__ == "__main__":
    unittest.main()
