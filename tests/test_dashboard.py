import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge import dashboard as DB  # noqa: E402


class TestDashboard(unittest.TestCase):
    def test_install_www_and_ignore_appledouble(self):
        with tempfile.TemporaryDirectory() as td:
            www = os.path.join(td, "www")
            DB.install_www(www)
            for name in ("index.html", "request.php", "manifest.json"):
                self.assertTrue(os.path.isfile(os.path.join(www, name)), name)
            for sub in ("hosts", "tasks", "screens", "requests"):
                self.assertTrue(os.path.isdir(os.path.join(www, sub)), sub)

            # AppleDouble files (._*) must never break or enter manifest.json
            with open(os.path.join(www, "hosts", "._mac1.json"), "wb") as f:
                f.write(b"\x00\x05\x16\x07junk")
            with open(os.path.join(www, "tasks", "._atlas.json"), "wb") as f:
                f.write(b"\x00\x05\x16\x07junk")
            os.makedirs(os.path.join(www, "screens", "._mac1"), exist_ok=True)

            DB.publish_task(www, "live-mac1", {"kind": "live", "host": "mac1", "state": "running", "note": "chords"})
            with open(os.path.join(www, "hosts", "mac1.json"), "w", encoding="utf-8") as f:
                json.dump({"host": "mac1", "state": "running", "epoch": 1}, f)

            mpath = DB.rebuild_manifest(www)
            with open(mpath, encoding="utf-8") as f:
                manifest = json.load(f)
            self.assertEqual([h["host"] for h in manifest["hosts"]], ["mac1"])
            self.assertTrue(manifest["hosts"][0]["stale"])
            self.assertIn("live-mac1", manifest["tasks"])
            self.assertNotIn("._mac1", manifest["screens"])

    def test_publish_atlas_and_seed_hosts(self):
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            www = os.path.join(td, "www")
            os.makedirs(os.path.join(atlas, "queue"))
            os.makedirs(os.path.join(atlas, "results", "mac1"))
            os.makedirs(os.path.join(atlas, "heartbeat"))
            DB.install_www(www)

            with open(os.path.join(atlas, "queue", "engraving.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"key": "k1", "phase": "engraving", "path": "a.b"}) + "\n")
                f.write(json.dumps({"key": "k2", "phase": "engraving", "path": "a.c"}) + "\n")
            with open(os.path.join(atlas, "results", "mac1", "engraving.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"key": "k1", "phase": "engraving", "result": "changed"}) + "\n")
            with open(os.path.join(atlas, "heartbeat", "mac1.json"), "w", encoding="utf-8") as f:
                json.dump({"host": "mac1", "state": "running", "now": "k2", "done_here": 1, "left": 1,
                           "time": "2026-12-09 16:00:00"}, f)
            with open(os.path.join(atlas, "heartbeat", "mac2.json"), "w", encoding="utf-8") as f:
                json.dump({"host": "mac2", "state": "running", "now": "k1", "done_here": 0, "left": 2,
                           "time": "2026-12-09 15:59:00"}, f)

            # Rich watcher host record with newer timestamp should not be overwritten by atlas_heartbeat source.
            with open(os.path.join(www, "hosts", "mac2.json"), "w", encoding="utf-8") as f:
                json.dump({"host": "mac2", "source": "watcher", "ip": "192.168.50.20", "port": 18765,
                           "time": "2026-12-09 16:05:00"}, f)

            DB.publish_atlas(atlas, www)
            with open(os.path.join(www, "tasks", "atlas.json"), encoding="utf-8") as f:
                task = json.load(f)
            self.assertEqual(task["done"], 1)
            self.assertEqual(task["total"], 2)
            self.assertEqual(task["phases"][0]["phase"], "engraving")
            self.assertEqual(task["phases"][0]["hosts"], {"mac1": 1})

            with open(os.path.join(www, "hosts", "mac1.json"), encoding="utf-8") as f:
                h1 = json.load(f)
            self.assertEqual(h1["source"], "atlas_heartbeat")
            self.assertEqual(h1["now"], "k2")

            with open(os.path.join(www, "hosts", "mac2.json"), encoding="utf-8") as f:
                h2 = json.load(f)
            self.assertEqual(h2["source"], "watcher")
            self.assertEqual(h2["ip"], "192.168.50.20")

            # Passing precollected progress skips re-reading SMB files.
            DB.publish_atlas(atlas, www, progress=({"layout": {"k3"}}, {("layout", "mac2"): {"k3": "set"}}, [], ["warn1"]))
            with open(os.path.join(www, "tasks", "atlas.json"), encoding="utf-8") as f:
                task2 = json.load(f)
            self.assertEqual(task2["done"], 1)
            self.assertEqual(task2["warnings"], ["warn1"])
            self.assertEqual(task2["phases"][0]["phase"], "layout")

    def test_capture_screens_and_process_requests(self):
        with tempfile.TemporaryDirectory() as td:
            www = os.path.join(td, "www")
            DB.install_www(www)
            sdir = os.path.join(www, "screens", "mac-test")
            os.makedirs(sdir, exist_ok=True)
            stale = os.path.join(sdir, "display-3.jpg")
            with open(stale, "wb") as f:
                f.write(b"old")

            req = os.path.join(www, "requests", "mac-test.req")
            with open(req, "w", encoding="utf-8") as f:
                f.write("{}\n")

            def fake_run(cmd):
                disp = cmd[cmd.index("-D") + 1]
                out = cmd[-1]
                if disp in ("1", "2"):
                    with open(out, "wb") as f:
                        f.write(b"JPEGDATA-" + disp.encode("ascii"))
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="no display")

            meta = DB.process_requests(www, host_name="mac-test", runner=fake_run)
            self.assertIsNotNone(meta)
            self.assertTrue(meta["ok"])
            self.assertEqual(meta["count"], 2)
            self.assertFalse(os.path.exists(req))
            self.assertTrue(os.path.isfile(os.path.join(sdir, "display-1.jpg")))
            self.assertTrue(os.path.isfile(os.path.join(sdir, "display-2.jpg")))
            self.assertFalse(os.path.exists(stale))
            self.assertIsNone(DB.process_requests(www, host_name="mac-test", runner=fake_run))

    def test_atomic_write_and_install_preserve_inode_and_mode(self):
        with tempfile.TemporaryDirectory() as td:
            www = os.path.join(td, "www")
            DB.install_www(www)
            idx = os.path.join(www, "index.html")
            os.chmod(idx, 0o644)
            st1 = os.stat(idx)
            DB.install_www(www)
            st2 = os.stat(idx)
            self.assertEqual(st1.st_ino, st2.st_ino)
            self.assertEqual(st1.st_mtime_ns, st2.st_mtime_ns)

            p = os.path.join(www, "tasks", "note.json")
            DB._atomic_write(p, "0123456789abcdef")
            os.chmod(p, 0o644)
            ino_before = os.stat(p).st_ino
            DB._atomic_write(p, "short")
            st_after = os.stat(p)
            self.assertEqual(ino_before, st_after.st_ino)
            self.assertEqual(st_after.st_mode & 0o777, 0o644)
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(), "short")


if __name__ == "__main__":
    unittest.main()
