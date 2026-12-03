"""setup on a fresh Mac (simulated in a temporary home folder)."""
import os
import tempfile
import unittest
from unittest import mock

from dorico_bridge import setup as S


class FreshMac(unittest.TestCase):
    def test_hook_is_added_once_with_backup(self):
        home = tempfile.mkdtemp()
        init = os.path.join(home, ".hammerspoon", "init.lua")
        os.makedirs(os.path.dirname(init))
        with open(init, "w") as f:
            f.write("hs.alert('hello')\n")
        real_isdir = os.path.isdir
        with mock.patch.object(S.sys, "platform", "darwin"), \
                mock.patch.object(S, "HOME_DIR", os.path.join(home, ".dorico-bridge")), \
                mock.patch.object(S, "remote_control_ok", lambda: False), \
                mock.patch.object(S, "find_dorico", lambda: [("/Applications/Dorico 6.app", "6.2")]), \
                mock.patch.object(S.os.path, "expanduser", lambda p: p.replace("~", home)), \
                mock.patch.object(S.os.path, "isdir", lambda p: True if p == "/Applications/Hammerspoon.app" else real_isdir(p)):
            hs_dir = os.path.join(home, ".dorico-bridge", "hs")
            S.setup(check=False, hs_dir=hs_dir)
            S.setup(check=False, hs_dir=hs_dir)
        text = open(init).read()
        self.assertEqual(text.count("dofile("), 1)
        self.assertIn("DORICO_BRIDGE_BASE", text)
        self.assertTrue(os.path.exists(init + ".before-dorico-bridge"))
        self.assertTrue(os.path.isdir(os.path.join(hs_dir, "jobs", "done")))
        self.assertTrue(os.path.exists(os.path.join(hs_dir, "dorico_command.lua")))


if __name__ == "__main__":
    unittest.main()
