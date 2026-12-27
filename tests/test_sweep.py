import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dorico_bridge import experiments as X  # noqa: E402
from dorico_bridge import discover as D
from dorico_bridge import sweep as S  # noqa: E402
from dorico_bridge.discover import Agent  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_experiments import FX, FakeDorico  # noqa: E402


class SweepDorico(FakeDorico):
    """FakeDorico that does not run some commands and crashes on one."""
    def __init__(self, crash_on=None):
        super().__init__()
        self.crash_on, self.crashed = crash_on, False

    def command(self, *cmds, wait=30, via="auto"):
        if any(c.startswith("Edit.Refused") for c in cmds):
            return False, "Remote Control unavailable: refused by the Remote Control API even with Dorico active: %s" % list(cmds)
        if any(c.startswith("Edit.OpensDialog") for c in cmds):
            self.dialog_open = True
            return True, "NOT CONFIRMED (remote) | log errors: 0"
        if any(c.startswith("Edit.NeedsContext") for c in cmds):
            self.log.append(cmds)
            return True, "NOT CONFIRMED | log errors: 0"
        if self.crash_on and self.crash_on in cmds:
            self.crashed = True
            return True, "...doricobridge.lua:77: attempt to index a nil value"
        return super().command(*cmds, wait=wait, via=via)

    def call(self, expr, timeout=None):
        if "alive = " in expr:                                  # AFTER_COMMAND
            if self.crashed:
                self.crashed = False
                return {"alive": False, "n": 0}
            n, self.dialog_open = (1 if getattr(self, "dialog_open", False) else 0), False
            return {"alive": True, "n": n, "names": ["Type: Insert Bar Number Change"] if n else []}
        return super().call(expr, timeout)

    def run(self, lua, timeout=None, dorico=True):
        if "DB.app() ~= nil" in lua:
            was, self.crashed = self.crashed, False                # it is started again afterwards
            return True, "false" if was else "true"
        return True, "true"


@unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
class Sweeps(unittest.TestCase):
    CAT = {"version": 1, "fixture": "F09",
           "contexts": {"all": {"mode": "write", "select": ["Edit.SelectAll"]}},
           "tasks": [{"command": "Edit.CrossStaffBelow", "context": "all"},
                     {"command": "Edit.FlipItem", "context": "all"},
                     {"command": "Edit.NeedsContext", "context": "all"},
                     {"command": "Edit.Crashes", "context": "all"},
                     {"command": "Edit.Refused", "context": "all"},
                     {"command": "Edit.OpensDialog", "context": "all"},
                     {"command": "Edit.OpensDialog", "context": "notes"}],
           "skipped": [{"command": "Edit.SelectNone", "why": "selection only"}]}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        script = os.path.join(self.tmp, "agent.py")
        with open(script, "w") as f:
            f.write("import sys\ninp = sys.stdin.read()\n"
                    "print('It sets logicalStaveIDOverride of the selected notes to another staff.')\n"
                    "print('SURPRISING: no')\n")
        self.agent = Agent("s", {"kind": "command", "command": [sys.executable, script], "made_with": "s"})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _sweep(self, out, dorico, share, fast=True, describe=True):
        lab = X.Lab(dorico, FX, os.path.join(self.tmp, "work"), log=None)
        lab._commands = [{"name": t["command"]} for t in self.CAT["tasks"]] + [{"name": "Edit.SelectAll"}]
        return S.Sweep(self.agent, lab, self.CAT, out, share=share, fast=fast, describe=describe)

    def test_fresh_copies(self):
        self._check(fast=False)

    def test_records_changes_context_and_crashes_and_resumes(self):
        self._check(fast=True)

    def test_describe_later(self):
        sw = self._sweep(os.path.join(self.tmp, "o"), SweepDorico(), None, describe=False)
        self.assertEqual(sw.run()["changed"], 1)
        rec = [json.loads(l) for l in open(os.path.join(self.tmp, "o", "sweep.jsonl"))]
        self.assertFalse([r for r in rec if r.get("summary") and r["result"] == "changed"])
        later = self._sweep(os.path.join(self.tmp, "d"), SweepDorico(), None)
        later.history = sw.history                          # the earlier run's results
        self.assertEqual(later.describe_pending(), 1)
        last = [json.loads(l) for l in open(os.path.join(self.tmp, "d", "sweep.jsonl"))][-1]
        self.assertIn("logicalStaveIDOverride", last["summary"])

    def test_shared_folder_gets_records_in_this_computers_subfolder(self):
        share = os.path.join(self.tmp, "share")
        sw = self._sweep(os.path.join(self.tmp, "o"), SweepDorico(), share)
        sw._record({"key": "Edit.X@all", "command": "Edit.X", "host": "the-other-mac", "result": "changed"})
        self.assertTrue(os.path.exists(os.path.join(share, S.this_host() or "host", "sweep.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(share, "the-other-mac")))

    def test_missing_shared_folder_stops_before_the_run(self):
        from dorico_bridge.cli import _share
        a = type("A", (), {"share": os.path.join(self.tmp, "not-mounted")})()
        with self.assertRaises(SystemExit):
            _share(a, {})
        self.assertFalse(os.path.exists(a.share))
        a.share = self.tmp
        self.assertEqual(_share(a, {}), self.tmp)

    def test_progress_for_the_menu_and_the_report(self):
        sw = self._sweep(os.path.join(self.tmp, "o"), SweepDorico(crash_on="Edit.Crashes"), None, describe=False)
        sw.status_path = os.path.join(self.tmp, "current.json")
        seen = []
        write = D.write_status
        try:
            D.write_status = lambda st, path: seen.append(json.loads(json.dumps(st)))
            sw.run()
        finally:
            D.write_status = write
        running = [st for st in seen if st["state"] == "running" and st.get("now")]
        self.assertEqual(running[0]["now"], "Edit.CrossStaffBelow @all")      # shown before the command runs
        self.assertEqual(running[0]["progress"]["done"], 0)
        self.assertEqual(running[0]["progress"]["total"], 7)
        self.assertEqual(running[1]["progress"]["done"], 1)
        self.assertIsNotNone(running[1]["progress"]["left_min"])
        last = running[-1]["recent"]
        self.assertTrue(last[0]["what"].startswith("Edit.OpensDialog"))             # newest first
        self.assertTrue(any(r["result"] == "changed" and "changes" not in r["detail"] and r["detail"] for r in last))
        md = "\n".join(S.live_block(running[-1]))
        self.assertIn("**Now:** Edit.OpensDialog @notes", md)
        self.assertIn("6 of 7 done", md)
        self.assertIn("`Edit.CrossStaffBelow @all`: **changed**", md)

    def _check(self, fast):
        share = os.path.join(self.tmp, "share")
        dorico = SweepDorico(crash_on="Edit.Crashes")
        sw = self._sweep(os.path.join(self.tmp, "o1"), dorico, share, fast=fast)
        stats = sw.run()
        self.assertIsNone(sw.failed)
        self.assertEqual((stats["changed"], stats["unchanged"], stats["not_run"], stats["crashed"]), (1, 1, 2, 1))
        recs = {r["command"]: r for r in map(json.loads, open(os.path.join(self.tmp, "o1", "sweep.jsonl")))}
        self.assertIn("logicalStaveIDOverride", recs["Edit.CrossStaffBelow"]["summary"])
        self.assertFalse(recs["Edit.CrossStaffBelow"]["surprising"])
        self.assertTrue(any("Window.SwitchMode?WindowMode=kWriteMode" in e for e in dorico.log))  # the context's mode
        report = open(os.path.join(self.tmp, "o1", "report.md"), encoding="utf-8").read()
        self.assertIn("**Edit.Crashes** @all: crashed", report)
        doc = S.commands_doc([os.path.join(self.tmp, "o1", "sweep.jsonl")])
        self.assertIn("| `Edit.Crashes` | all | crashed |  | Dorico quit |", doc)   # Mode column empty (untested)
        self.assertIn("logicalStaveIDOverride", doc)
        # a second sweep runs nothing again (done, or crashed before)
        again = self._sweep(os.path.join(self.tmp, "o2"), SweepDorico(), share, fast=fast)
        todo, skipped = again.todo()
        self.assertEqual((todo, skipped["done"], skipped["crashed before"], skipped["opened a dialog before"]),
                         ([], 4, 1, 2))
        self.assertIn("Insert Bar Number Change", report)
        self.assertEqual(again.run()["commands"], 0)

    def test_only(self):
        sw = self._sweep(os.path.join(self.tmp, "o"), SweepDorico(), None)
        sw.only = ["Edit.FlipItem"]
        todo, skipped = sw.todo()
        self.assertEqual([t["command"] for t in todo], ["Edit.FlipItem"])

    def test_shipped_catalogue(self):
        cat = S.load_catalogue(S.default_catalogue())
        names = [(t["command"], t["context"]) for t in cat["tasks"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(t["context"] in cat["contexts"] for t in cat["tasks"]))
        self.assertTrue(all(s["why"] for s in cat["skipped"]))
        self.assertFalse({n for n, _ in names} & {s["command"] for s in cat["skipped"]})
        self.assertTrue(all(c.get("creates", 0) >= 0 for c in cat["contexts"].values()))


class Timings(unittest.TestCase):
    def test_timings_from_the_log(self):
        class Log(FakeDorico):
            def call(self, expr, timeout=None):
                return ("12:00 [info] notifyPostCommandExecute: Edit.SelectAll (3 ms)\n"
                        "12:00 [info] notifyPostCommandExecute: EventEdit.DurationHalve (99 ms)\n")
        lab = X.Lab(Log(), FX if os.path.isdir(FX) else ".", tempfile.mkdtemp(), log=None)
        self.assertEqual(lab._timings(0), {"Edit.SelectAll": 3, "EventEdit.DurationHalve": 99})
        self.assertEqual(S._weight("~ a: 1 -> 2"), 0)
        self.assertEqual(S._weight("+ x/context/blockInstanceID = -1"), 3)


class DialogSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_recovery_dialog_only_for_experiment_copies(self):
        auto = os.path.join(self.tmp, "AutoSave")
        os.makedirs(auto)
        lab = X.Lab(FakeDorico(), FX if os.path.isdir(FX) else self.tmp, os.path.join(self.tmp, "w"), log=None,
                    autosave_dir=auto)
        self.assertIsNone(lab.recovery_rule())                          # nothing auto-saved
        open(os.path.join(auto, "exp-20261207-1-cmd-x.dorico"), "w").close()
        self.assertEqual(lab.recovery_rule()["button"], "Discard All")
        open(os.path.join(auto, "My Song.dorico"), "w").close()
        self.assertIsNone(lab.recovery_rule())                          # the user's work: the user decides

    def test_user_only_dialogs_and_destructive_answers(self):
        lab = X.Lab(FakeDorico(), FX if os.path.isdir(FX) else self.tmp, os.path.join(self.tmp, "w"), log=None,
                    dialogs_file=os.path.join(self.tmp, "d.json"))
        lab.on_dialog = lambda d: ("Discard All", "agent")
        with self.assertRaises(X.Unavailable) as e:
            lab.answer_dialog({"text": "Dorico did not close correctly last time, and the following auto-saved "
                                       "projects can be recovered.", "buttons": ["Discard All", "Recover"]})
        self.assertIn("only you", str(e.exception))
        lab.on_dialog = lambda d: ("Delete", "agent")
        with self.assertRaises(X.Unavailable):
            lab.answer_dialog({"text": "Something new.", "buttons": ["Delete", "Keep"]})
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "d.json")))


if __name__ == "__main__":
    unittest.main()


class RemoteReplies(unittest.TestCase):
    """A command's reply is the next message "response"; what Dorico pushes in between is kept aside."""
    def test_command_reply_skips_pushed_messages(self):
        from dorico_bridge.live import RemoteControl
        rc = RemoteControl()
        incoming = [{"message": "selectionchanged"}, {"message": "modechanged"},
                    {"message": "response", "code": "kOK"}]
        rc._send = lambda obj: None
        rc._recv = lambda: incoming.pop(0)
        self.assertEqual(rc.request("command", command="Edit.SelectAll"), {"message": "response", "code": "kOK"})
        self.assertEqual(len(rc.pushed), 2)

    def test_report_skips_torn_lines_in_shared_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, other = os.path.join(tmp, "out"), os.path.join(tmp, "share", "other-mac")
            os.makedirs(out); os.makedirs(other)
            rec = {"key": "A.B@none@F01", "command": "A.B", "area": "A", "result": "unchanged"}
            with open(os.path.join(out, "sweep.jsonl"), "w") as f:
                f.write(json.dumps(rec) + "\n")
            with open(os.path.join(other, "sweep.jsonl"), "wb") as f:
                f.write(b'{"key": "A.C@none@F01", "comm' + b"\n" + b"\x00" * 500)
            S.write_sweep_report(out, share=os.path.join(tmp, "share"), finished="done")
            self.assertEqual([r["key"] for r in S.read_records(os.path.join(out, "sweep.jsonl"))], ["A.B@none@F01"])
            self.assertEqual(list(S.read_records(os.path.join(other, "sweep.jsonl"))), [])
