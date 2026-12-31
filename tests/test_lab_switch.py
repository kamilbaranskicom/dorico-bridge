"""Lab switch (ready.py): the default per computer, lab off switches Ready off, Ready on switches the lab on, Ready
counts only with the lab on; the runner's share state tells services whether they may touch the shared folder."""
import json
import os
import tempfile
import time
import unittest

from dorico_bridge import ready as R


class LabSwitch(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.lab, self.ready = os.path.join(self.d, "lab.json"), os.path.join(self.d, "ready.json")
        self.share = os.path.join(self.d, "share-state.json")

    def test_default_depends_on_the_computer(self):
        self.assertTrue(R.lab_on({}, path=self.lab))
        self.assertTrue(R.lab_state({}, path=self.lab)["default"])
        self.assertFalse(R.lab_on({"allow_tests": False}, path=self.lab))   # a computer for production
        R.set_lab(True, by="test", path=self.lab)
        self.assertTrue(R.lab_on({"allow_tests": False}, path=self.lab))

    def test_off_switches_ready_off_and_ready_on_switches_lab_on(self):
        R.set_ready(True, by="test", path=self.ready)
        self.assertTrue(R.is_ready({}, path=self.ready))
        R.set_lab(False, by="test", path=self.lab)
        self.assertFalse(R.state(self.ready)["ready"])
        self.assertFalse(R.is_ready({}, path=self.ready))
        R.set_ready(True, by="test", path=self.ready)
        self.assertTrue(R.lab_on({}, path=self.lab))
        self.assertTrue(R.is_ready({}, path=self.ready))

    def test_ready_counts_only_with_the_lab_on(self):
        with open(self.ready, "w") as f:
            json.dump({"ready": True}, f)
        with open(self.lab, "w") as f:
            json.dump({"on": False}, f)
        self.assertFalse(R.is_ready({}, path=self.ready))

    def test_share_usable(self):
        self.assertTrue(R.share_usable(self.share))                 # not watched: as before
        for state, usable in (("up", True), ("down", False), ("stale", False), ("not mounted", True)):
            with open(self.share, "w") as f:
                json.dump({"state": state}, f)
            self.assertEqual(R.share_usable(self.share), usable, state)
        old = time.time() - 3600
        os.utime(self.share, (old, old))
        self.assertTrue(R.share_usable(self.share))                 # the runner stopped writing: unknown


if __name__ == "__main__":
    unittest.main()
