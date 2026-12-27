"""dorico_app: snapshot -> install -> verify -> rollback on a fake Dorico (no real installer, no Dorico)."""
import json
import os
import plistlib
import tempfile
import unittest
from unittest import mock

from dorico_bridge import dorico_app as DA
from dorico_bridge import ready as R


def fake_app(apps, version, build):
    c = os.path.join(apps, "Dorico 6.app", "Contents")
    os.makedirs(os.path.join(c, "MacOS"), exist_ok=True)
    with open(os.path.join(c, "Info.plist"), "wb") as f:
        plistlib.dump({"CFBundleShortVersionString": version, "CFBundleVersion": build,
                       "CFBundleIdentifier": "com.steinberg.dorico6"}, f)
    with open(os.path.join(c, "MacOS", "Dorico 6"), "w") as f:
        f.write("binary " + build)


class DoricoApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.apps = os.path.join(self.tmp, "Applications")
        self.settings = os.path.join(self.tmp, "Steinberg", "Dorico 6")
        os.makedirs(os.path.join(self.settings, "AutoSave"))
        with open(os.path.join(self.settings, "preferences.xml"), "w") as f:
            f.write("<prefs a='1'/>")
        with open(os.path.join(self.settings, "keycommands_en.json"), "w") as f:
            f.write('{"k": 1}')
        with open(os.path.join(self.settings, "application.log"), "w") as f:
            f.write("log")
        with open(os.path.join(self.settings, "AutoSave", "x.dorico"), "w") as f:
            f.write("autosave")
        fake_app(self.apps, "6.2.40", "6.2.40.6378")
        base = os.path.join(self.tmp, "home")
        self.patches = [
            mock.patch.dict(os.environ, {"DORICO_BRIDGE_APPS_DIR": self.apps,
                                         "DORICO_BRIDGE_DORICO_SETTINGS": self.settings}),
            mock.patch.object(DA, "BASE", base), mock.patch.object(DA, "SNAPSHOTS", os.path.join(base, "snaps")),
            mock.patch.object(DA, "STATE", os.path.join(base, "dorico-app.json")),
            mock.patch.object(R, "READY_FILE", os.path.join(base, "ready.json")),
            mock.patch.object(DA, "MAC", False), mock.patch.object(DA, "WIN", False),
            mock.patch.object(DA, "running", return_value=[]),
            mock.patch.object(DA, "FREE_MARGIN", 0),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_status_and_snapshot_skip_logs_and_autosaves(self):
        st = DA.status()
        self.assertEqual([a["version"] for a in st["installed"]], ["6.2.40"])
        snap = DA.snapshot()
        names = sorted(os.path.basename(f) for f in snap["files"])
        self.assertEqual(names, ["keycommands_en.json", "preferences.xml"])
        self.assertTrue(os.path.isdir(os.path.join(snap["path"], "app", "Dorico 6.app")))
        self.assertEqual(DA.snapshots()[0]["id"], snap["id"])

    def test_install_refuses_without_yes_while_running_and_without_a_file(self):
        inst = os.path.join(self.tmp, "Dorico_6.3.pkg")
        with self.assertRaisesRegex(DA.AppError, "explicit yes"):
            DA.install(inst)
        with self.assertRaisesRegex(DA.AppError, "no installer"):
            DA.install(inst, confirm=True)
        open(inst, "w").close()
        with mock.patch.object(DA, "MAC", True), mock.patch.object(DA, "running", return_value=[4242]):
            with self.assertRaisesRegex(DA.AppError, "Dorico is running"):
                DA.install(inst, confirm=True)
        self.assertEqual(DA.snapshots(), [])          # nothing was done

    def test_install_snapshots_turns_ready_off_and_runs_the_installer(self):
        inst = os.path.join(self.tmp, "Dorico_6.3.pkg")
        open(inst, "w").close()
        R.set_ready(True, by="menu")
        with mock.patch.object(DA, "MAC", True), mock.patch.object(DA, "_run_installer", return_value=0) as run:
            out = DA.install(inst, confirm=True)
        run.assert_called_once()
        self.assertFalse(R.state()["ready"])
        self.assertTrue(out["ready_was"])
        self.assertEqual(len(DA.snapshots()), 1)

    def test_verify_sees_the_new_version_and_a_lost_setting_then_rollback_restores(self):
        snap = DA.snapshot()
        fake_app(self.apps, "6.3.0", "6.3.0.100")              # "the update"
        os.remove(os.path.join(self.settings, "keycommands_en.json"))
        with open(os.path.join(self.settings, "preferences.xml"), "w") as f:
            f.write("<prefs a='2'/>")
        v = DA.verify()
        self.assertIn("Dorico 6.app: 6.2.40.6378 -> 6.3.0.100", v["notes"])
        self.assertFalse(v["ok"])
        self.assertIn("rollback", v["next"])
        with self.assertRaisesRegex(DA.AppError, "explicit yes"):
            DA.rollback(snap["id"])
        out = DA.rollback(snap["id"], confirm=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["settings"], 2)
        self.assertEqual(DA.installations()[0]["build"], "6.2.40.6378")
        with open(os.path.join(self.settings, "preferences.xml")) as f:
            self.assertEqual(f.read(), "<prefs a='1'/>")
        self.assertTrue(os.path.exists(os.path.join(self.settings, "keycommands_en.json")))
        aside = out["aside"]
        self.assertTrue(os.path.isdir(os.path.join(aside, "Dorico 6.app")))     # the 6.3 copy was kept aside
        with open(os.path.join(aside, "settings-before-rollback.json")) as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_no_space_leaves_nothing_behind(self):
        with mock.patch.object(DA, "FREE_MARGIN", 1e18):
            with self.assertRaisesRegex(DA.AppError, "free space"):
                DA.snapshot()
        self.assertEqual(os.listdir(DA.SNAPSHOTS), [])

    def test_rollback_writes_only_recorded_paths(self):
        snap = DA.snapshot(with_app=False)
        with open(os.path.join(snap["path"], "manifest.json")) as f:
            m = json.load(f)
        m["archive"] = {}                                       # an edited manifest: nothing recorded
        with open(os.path.join(snap["path"], "manifest.json"), "w") as f:
            json.dump(m, f)
        self.assertEqual(DA.rollback(snap["id"], confirm=True)["settings"], 0)

    def test_verify_launch_remembers_known_good(self):
        DA.snapshot(with_app=False)
        with mock.patch.object(DA, "_launch_and_ask", return_value={"answered": True, "after_s": 20}):
            v = DA.verify(launch=True)
        self.assertTrue(v["ok"], v)
        self.assertEqual(DA.status()["known_good"]["versions"][0]["build"], "6.2.40.6378")


if __name__ == "__main__":
    unittest.main()
