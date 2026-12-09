import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge import atlas as A  # noqa: E402


class FakeDorico:
    """getoptions/command through remote(); a PDF export logged like Dorico does."""

    def __init__(self, log_file, folder, sticky=()):
        self.log_file, self.folder, self.sticky = log_file, folder, set(sticky)
        self.opts = {"a.enum": {"path": "a.enum", "valueType": "kEnum", "currentValue": "kX", "enumValues": ["kX", "kY", "kZ"]},
                     "a.bool": {"path": "a.bool", "valueType": "kBool", "currentValue": "true"},
                     "a.unit": {"path": "a.unit", "valueType": "kStaveUnit", "currentValue": "1/2"}}
        self.opened, self.commands = [], []

    def open(self, path, answers=None):
        self.opened.append(path)
        if getattr(self, "open_dialog", None):
            return True, "ERROR dialog: " + self.open_dialog
        return True, "opened"

    def close_all(self, discard=False):
        return True, "closed"

    def _log(self, line):
        with open(self.log_file, "a") as f:
            f.write(line + "\n")

    def remote(self, reqs):
        out = []
        for r in reqs:
            if r["message"] == "getoptions":
                out.append({"message": "optionslist", "openScoreID": 7, "options": [dict(o) for o in self.opts.values()]})
            elif r["command"].startswith("Print.Export"):
                pdf = os.path.join(self.folder, "F [01 Full score].pdf")
                open(pdf, "w").write("pdf")
                self._log("Exporting PDF to %s" % pdf)
                self._log("notifyPostCommandExecute: Print.ExportCurrentLayoutAsPDF (5 ms)")
                out.append({"code": "kOK"})
            else:
                self.commands.append(r["command"])
                path = r["command"].split('{string: "', 1)[1].split('"', 1)[0]
                val = r["command"].split("\\, ", 1)[1].split("}", 1)[0].split(": ", 1)[1].strip('"')
                if path not in self.sticky:
                    self.opts[path]["currentValue"] = val
                out.append({"code": "kOK"})
        return out


class Atlas(unittest.TestCase):
    def test_values_and_encoding(self):
        self.assertEqual(A.trial_values({"valueType": "kEnum", "currentValue": "kA", "enumValues": ["kA", "kB"]}), ["kB"])
        self.assertEqual(A.trial_values({"valueType": "kStaveUnit", "currentValue": "7/10"}), ["7/20", "7/5"])
        self.assertEqual(A.trial_values({"valueType": "kInt", "currentValue": "0"}), ["1", "5"])
        self.assertEqual(A.trial_values({"valueType": "kNoteheadSetEntityID", "currentValue": "3"}), [])
        self.assertEqual(A.trial_values({"path": "customPlayerOrder", "valueType": "kStaveUnit", "currentValue": "0"}), [])
        self.assertEqual(A.set_command("engraving", "x.y", "kEnum", "k5", 231),
                         'Engrave.SetEngravingOptions?Dictionary=list: {string: "x.y"}\\, {string: "k5"}&OpenScoreID=231')
        self.assertIn("LayoutIDArray=list: {int: 0}", A.set_command("layout", "x", "kBool", "true", 1))
        self.assertTrue(A.same("kStaveUnit", "0.5", "1/2"))

    def _setup(self, tmp):
        atlas, fx, work = (os.path.join(tmp, x) for x in ("atlas", "fx", "work"))
        os.makedirs(os.path.join(atlas, "api")); os.makedirs(fx)
        open(os.path.join(fx, "F.dorico"), "w").write("x")
        d = FakeDorico(os.path.join(tmp, "app.log"), work)
        json.dump({"options": list(d.opts.values())}, open(os.path.join(atlas, "api", "engraving.json"), "w"))
        made = A.make_queue(os.path.join(atlas, "api"), "F.dorico", os.path.join(atlas, "queue"))
        self.assertEqual(made["options-engraving"], (5, 0))           # 2 enum + 1 bool + 2 units
        return atlas, fx, work, d

    def test_two_computers_share_the_queue_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            r1 = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file)
            self.assertEqual(r1.run(max_trials=2), (2, "max trials"))
            r2 = A.Runner(d, atlas, fx, work, me="mac2", log=lambda s: None, log_file=d.log_file)
            n, why = r2.run(from_end=True)
            self.assertEqual((n, why), (3, "queue done"))
            recs = [r for h in ("mac1", "mac2") for r in A.read_records(os.path.join(atlas, "results", h, "options-engraving.jsonl"))]
            self.assertEqual(len({r["key"] for r in recs}), 5)
            self.assertTrue(all(r["applied"] and r["reverted"] and r["pdf"] for r in recs))
            self.assertEqual(d.opts["a.enum"]["currentValue"], "kX")   # every change undone
            self.assertTrue(os.path.exists(os.path.join(atlas, "pdf", "mac1", "F-baseline.pdf")))
            self.assertIn("options-engraving: 5/5 done", A.status(atlas))
            self.assertEqual(r1.run(), (0, "queue done"))

    def test_lease_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            first = A.load_queue(atlas)[0]["key"]
            self.assertTrue(A.Lease(atlas, "mac2").take(first))
            r1 = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file)
            r1.run(max_trials=1)
            keys = [r["key"] for r in A.read_records(os.path.join(atlas, "results", "mac1", "options-engraving.jsonl"))]
            self.assertNotIn(first, keys)                                 # leased by the other computer
            os.makedirs(os.path.join(atlas, "stop")); open(os.path.join(atlas, "stop", "mac1"), "w").close()
            self.assertEqual(r1.run(), (0, "stop requested"))

    def test_not_applied_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            d.sticky = {"a.bool"}
            A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file).run()
            recs = {r["path"]: r for r in A.read_records(os.path.join(atlas, "results", "mac1", "options-engraving.jsonl"))}
            self.assertEqual(recs["a.bool"]["result"], "not applied")
            self.assertNotIn("pdf", recs["a.bool"])

    def test_make_queue_groups_by_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = os.path.join(tmp, "api")
            os.makedirs(api)
            opts = [
                {"path": "a.enum", "valueType": "kEnum", "currentValue": "kX", "enumValues": ["kX", "kY", "kZ"]},
                {"path": "a.bool", "valueType": "kBool", "currentValue": "true"},
                {"path": "a.skip", "valueType": "kNoteheadSetEntityID", "currentValue": "1"},
            ]
            with open(os.path.join(api, "engraving.json"), "w") as f:
                json.dump({"options": opts}, f)
            qdir = os.path.join(tmp, "queue")
            made = A.make_queue(api, ["F1.dorico", "F2.dorico"], qdir)
            self.assertEqual(made["options-engraving"], (6, 1))
            rows = A.load_queue(tmp)
            self.assertEqual([r["fixture"] for r in rows], ["F1.dorico"] * 3 + ["F2.dorico"] * 3)

    def test_status_and_load_queue_ignore_dotfiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            with open(os.path.join(atlas, "queue", "._options-engraving.jsonl"), "wb") as f:
                f.write(b"\x00\x05\x16\x07AppleDouble")
            os.makedirs(os.path.join(atlas, "results", "mac1"), exist_ok=True)
            with open(os.path.join(atlas, "results", "._mac1"), "wb") as f:
                f.write(b"\x00\x05\x16\x07AppleDouble")
            rows = A.load_queue(atlas)
            self.assertEqual(len(rows), 5)
            self.assertIn("options-engraving: 0/5 done", A.status(atlas))

    def test_locked_results_file_does_not_stop_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            local = os.path.join(tmp, "local")
            r1 = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file, local=local)
            r1.run(max_trials=2)
            locked = os.path.join(atlas, "results", "mac1", "options-engraving.jsonl")
            real_open = open

            def fake_open(path, *a, **k):              # the share file stays locked, as after a lost connection
                if os.path.abspath(str(path)) == locked:
                    raise BlockingIOError(35, "Resource temporarily unavailable")
                return real_open(path, *a, **k)
            import builtins
            from dorico_bridge import sweep as S
            builtins.open, S.open = fake_open, fake_open
            try:
                orig_sleep, A.time.sleep = A.time.sleep, lambda s: None
                r1b = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file, local=local)
                self.assertEqual(r1b.run(), (3, "queue done"))   # the 2 done before come from the local copy
                self.assertIn("cannot read mac1/options-engraving.jsonl", A.status(atlas))
            finally:
                builtins.open, A.time.sleep = real_open, orig_sleep
                del S.open
            files = sorted(os.listdir(os.path.join(atlas, "results", "mac1")))
            self.assertEqual(len(files), 2)                       # the locked file and a new one
            self.assertEqual(len(list(A.read_records(os.path.join(local, "options-engraving.jsonl")))), 5)

    def test_write_report_html_and_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            report_dir = os.path.join(tmp, "local-report")
            r = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file,
                         report_dir=report_dir, open_report=False)
            r.run(max_trials=2)
            html_path = os.path.join(report_dir, "report.html")
            md_path = os.path.join(report_dir, "report.md")
            self.assertTrue(os.path.exists(html_path) and os.path.exists(md_path))
            md = open(md_path, encoding="utf-8").read()
            self.assertIn("Total: **2 / 5** (3 left", md)
            self.assertIn("options-engraving", md)
            self.assertIn("Recent trials", md)
            self.assertNotIn('http-equiv="refresh"', open(html_path, encoding="utf-8").read())

            live_html = A.write_report(atlas, out_dir=report_dir, current="engraving|a.bool|false|F.dorico",
                                       recent=[{"time": "2026-12-09 12:00:00", "fixture": "F.dorico",
                                                "kind": "engraving", "path": "a.bool", "value": "false",
                                                "result": "set", "ms": 900}],
                                       host_name="mac1")
            self.assertIn('http-equiv="refresh"', open(live_html, encoding="utf-8").read())

    def test_a_dialog_that_blocks_every_change_stops_the_run_and_records_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            d.sticky = {"a.enum", "a.bool", "a.unit"}
            n, why = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file).run()
            self.assertEqual((n, why), (0, "Dorico does not apply changes (a dialog open?)"))
            self.assertEqual(A.done_keys(atlas), set())

    def test_a_fixture_that_does_not_open_stops_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            d.open_dialog = '{"buttons": ["OK"], "text": "something new"}'
            n, why = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file).run()
            self.assertEqual(n, 0)
            self.assertIn("could not open F.dorico", why)
            self.assertEqual(A.done_keys(atlas), set())

    def test_one_option_refusing_values_is_an_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            d.sticky = {"a.unit"}                                  # both its trials are refused
            n, why = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file).run()
            self.assertEqual((n, why), (5, "queue done"))

    def test_an_enum_read_back_shifted_is_set_back_without_reopening(self):
        with tempfile.TemporaryDirectory() as tmp:
            atlas, fx, work, d = self._setup(tmp)
            real = d.remote
            order = d.opts["a.enum"]["enumValues"]

            def shifted(reqs):                     # reads back one value lower: kY reads as kX, kZ as kY
                for r in reqs:
                    if r.get("command", "").startswith("Engrave.Set") and '"a.enum"' in r["command"]:
                        v = r["command"].split('{string: "')[2].split('"')[0]
                        i = order.index(v)
                        r = dict(r, command=r["command"].replace('"%s"}' % v, '"%s"}' % order[max(i - 1, 0)]))
                    real([r])
                return real([{"message": "getoptions"}]) if False else [{"code": "kOK"}] if any(
                    "command" in r for r in reqs) else real(reqs)
            d.remote = shifted
            r = A.Runner(d, atlas, fx, work, me="mac1", log=lambda s: None, log_file=d.log_file)
            r.run()
            recs = {(x["path"], x["value"]): x for x in A.read_records(
                os.path.join(atlas, "results", "mac1", "options-engraving.jsonl"))}
            self.assertEqual(len(d.opened), 1)                           # never reopened
            self.assertTrue(all(x.get("reverted") for x in recs.values()))

    def test_write_report_ignores_smb_oserror(self):
        with tempfile.TemporaryDirectory() as td:
            fx = os.path.join(td, "fx")
            os.makedirs(fx)
            atlas = os.path.join(td, "atlas")
            work = os.path.join(td, "work")
            report_dir = os.path.join(td, "rep")
            open(os.path.join(fx, "F08-chords.dorico"), "wb").write(b"PK")
            d = FakeDorico(os.path.join(td, "d.log"), work)
            logs = []
            r = A.Runner(d, atlas, fx, work, me="mac1", log=logs.append, report_dir=report_dir)
            orig = A.write_report

            def boom(*args, **kwargs):
                raise OSError(5, "Input/output error")

            A.write_report = boom
            try:
                self.assertIsNone(r._write_report(current="k1"))
            finally:
                A.write_report = orig
            self.assertTrue(any("report skipped" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
