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


class Versions(DoricoApp):
    """catalog / versions / switch: the application exchanged without an installer (macOS)."""
    def setUp(self):
        super().setUp()
        self.store = os.path.join(self.tmp, "home", "dorico-versions")
        more = [mock.patch.object(DA, "VERSIONS", self.store), mock.patch.object(DA, "MAC", True),
                mock.patch.object(DA, "_signature_ok", return_value=True),
                mock.patch.object(DA, "_copy_tree", side_effect=lambda a, b: __import__("shutil").copytree(a, b, symlinks=True))]
        for p in more:
            p.start()
        self.patches += more
        for version, build in (("6.2.40", "6.2.40.6378"), ("6.2.51", "6.2.51.6419")):
            fake_app(os.path.join(self.store, build), version, build)
            seal = os.path.join(self.store, build, "Dorico 6.app", "Contents", "_CodeSignature")
            os.makedirs(seal)
            with open(os.path.join(seal, "CodeResources"), "w") as f:
                f.write("seal " + build)
        seal = os.path.join(self.apps, "Dorico 6.app", "Contents", "_CodeSignature")     # the installed 6.2.40 is the stored one
        os.makedirs(seal)
        with open(os.path.join(seal, "CodeResources"), "w") as f:
            f.write("seal 6.2.40.6378")

    def test_catalog_reads_steinbergs_page(self):
        page = ('<a href="https://download.steinberg.net/automated_updates/sda_downloads/aa-11/Dorico_6.2.40_Installer_mac.dmg">'
                '<a href="https://download.steinberg.net/automated_updates/sda_downloads/bb-22/Dorico_6.2.51_Installer_mac.dmg">'
                '<a href="https://download.steinberg.net/automated_updates/sda_downloads/bb-22/Dorico_6.2.51_Installer_win64.zip">'
                '<a href="https://elsewhere.example/Dorico_9.9_Installer_mac.dmg">')
        got = DA.catalog(page)
        self.assertEqual(list(got), ["6.2.51", "6.2.40"])
        self.assertTrue(got["6.2.51"].endswith("bb-22/Dorico_6.2.51_Installer_mac.dmg"))

    def test_switch_up_and_down_keeps_nothing_twice(self):
        self.assertEqual([v["build"] for v in DA.versions()], ["6.2.51.6419", "6.2.40.6378"])
        with self.assertRaises(DA.AppError):
            DA.switch("6.2.51")                                   # no explicit yes
        with self.assertRaises(DA.AppError):
            DA.switch("6.3", confirm=True)                        # not unpacked
        R.set_ready(True, by="test")
        up = DA.switch("6.2.51", confirm=True)
        self.assertTrue(up["ok"])
        self.assertEqual(DA.installations()[0]["build"], "6.2.51.6419")
        self.assertIsNone(up["moved_to"])                         # the store had the installed 6.2.40 already
        self.assertFalse(R.state()["ready"])
        self.assertTrue(DA.switch("6.2.51.6419", confirm=True).get("unchanged"))
        down = DA.switch("6.2.40", confirm=True)
        self.assertEqual(DA.installations()[0]["build"], "6.2.40.6378")
        self.assertEqual(down["was"]["build"], "6.2.51.6419")
        self.assertEqual(sorted(os.listdir(os.path.join(self.store, "6.2.51.6419"))), ["Dorico 6.app"])

    def test_switch_refuses_while_dorico_runs_and_keeps_an_unknown_installed_bundle(self):
        with mock.patch.object(DA, "running", return_value=[42]):
            with self.assertRaises(DA.AppError):
                DA.switch("6.2.51", confirm=True)
        with open(os.path.join(self.apps, "Dorico 6.app", "Contents", "_CodeSignature", "CodeResources"), "w") as f:
            f.write("another seal")                               # not the bundle the store has
        r = DA.switch("6.2.51", confirm=True)
        self.assertTrue(r["moved_to"] and os.path.isdir(r["moved_to"]))

    def test_switch_back_returns_the_application_that_was_moved_out_and_can_leave_ready_alone(self):
        marker = os.path.join(self.apps, "Dorico 6.app", "Contents", "put-here-by-the-installer")
        with open(marker, "w") as f:
            f.write("x")
        with mock.patch.object(DA, "_same_bundle", side_effect=lambda a, b: "installed-" in a and "6.2.40" in a):
            R.set_ready(True, by="test")
            with mock.patch.object(DA.shutil, "rmtree", side_effect=PermissionError("owned by root")):
                up = DA.switch("6.2.51", confirm=True, ready_off=False)
            self.assertTrue(R.state()["ready"])
            self.assertTrue(up["moved_to"])                       # kept: the installer's bundle cannot be removed by the user
            down = DA.switch("6.2.40", confirm=True, ready_off=False)
        self.assertEqual(down["moved_back"], up["moved_to"])
        self.assertTrue(os.path.exists(marker))                   # the very same bundle is back
        self.assertEqual(DA.installations()[0]["build"], "6.2.40.6378")

    def test_a_bundle_that_cannot_leave_its_folder_is_renamed_beside_and_comes_back(self):
        marker = os.path.join(self.apps, "Dorico 6.app", "Contents", "put-here-by-the-installer")
        with open(marker, "w") as f:
            f.write("x")
        rename = os.rename

        def no_other_parent(src, dst):                            # like a bundle owned by root on macOS
            if os.path.dirname(src) != os.path.dirname(dst) and "put-here" in " ".join(os.listdir(os.path.join(src, "Contents"))):
                raise PermissionError(13, "Permission denied")
            return rename(src, dst)
        with mock.patch.object(DA.os, "rename", side_effect=no_other_parent), \
                mock.patch.object(DA, "_same_bundle", side_effect=lambda a, b: a.endswith(".aside")), \
                mock.patch.object(DA.shutil, "rmtree", side_effect=PermissionError("owned by root")):
            up = DA.switch("6.2.51", confirm=True, ready_off=False)
            self.assertEqual(up["moved_to"], os.path.join(self.apps, ".Dorico 6.app.6.2.40.6378.aside"))
            self.assertEqual([a["build"] for a in DA.installations()], ["6.2.51.6419"])    # the hidden one is no installation
            down = DA.switch("6.2.40", confirm=True, ready_off=False)
        self.assertEqual(down["moved_back"], up["moved_to"])
        self.assertTrue(os.path.exists(marker))
        self.assertEqual(os.listdir(self.apps), ["Dorico 6.app"])


if __name__ == "__main__":
    unittest.main()
