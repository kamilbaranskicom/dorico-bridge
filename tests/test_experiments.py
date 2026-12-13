"""Experiments in Dorico, with a stand-in for Dorico (no Dorico or Hammerspoon needed)."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest

from dorico_bridge import experiments as X
from dorico_bridge.discover import UNSANDBOXED_ENV, Agent
from dorico_bridge.dtn import Doc

SPEC = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format"))
FX = os.path.join(SPEC, "fixtures")
os.environ.setdefault(UNSANDBOXED_ENV, "1")      # edits in these tests are ours (no sandbox on Windows CI)


class FakeDorico:
    """Opens a file, 'runs' commands by changing the file the way Dorico would, saves on request."""
    owner = "test"

    def __init__(self, user_projects=(), interrupt_at=0, locks=(), open_fails=0, dialog=None):
        self.opened, self.log, self.user_projects = None, [], list(user_projects)
        self.interrupt_at = interrupt_at
        self.locks = locks if locks is True else list(locks)   # answers to "is the screen locked?", then False (True: always locked)
        self.open_fails = open_fails        # how many opens fail (as with a locked screen)
        self.dialog = dialog                # a dialog Dorico shows on opening: {"text": ..., "buttons": [...]}
        self.opens = []

    @contextlib.contextmanager
    def session(self, task):
        yield self

    def lease(self):
        return None

    def state(self):
        return "idle"

    def projects(self):
        return self.user_projects + ([os.path.splitext(os.path.basename(self.opened))[0]] if self.opened else [])

    def open(self, path, answers=None, launch=True):
        self.opens.append((path, list(answers or []), launch))
        if self.dialog:                     # like DB.open: answered by a rule whose text is part of the dialog's
            rule = next((a for a in answers or [] if a["text"] in self.dialog["text"].lower()
                         and a["button"] in self.dialog["buttons"]), None)
            if not rule:
                return False, "ERROR dialog: " + json.dumps(self.dialog)
            self.opened = path
            return True, "opened | dialogs: " + json.dumps([dict(self.dialog, pressed=rule["button"])])
        if self.open_fails:
            self.open_fails -= 1
            return False, "ERROR could not open " + path
        self.opened = path
        return True, "opened"

    def save(self):
        return True, "saved"

    def log_mark(self):
        return 0

    def remote_status(self):
        return {"hasScore": False}

    def call(self, expr, timeout=None):
        if "projects = t" in expr:                           # the combined probe: not answered (old path)
            return None
        if "alive = " in expr:                               # after a command: running, no dialog
            return {"alive": True, "n": 0}
        if "ScreenIsLocked" in expr:
            return self.locks is True or (self.locks.pop(0) if self.locks else False)
        return [] if "logErrors" in expr else 0

    def remote_commands(self):
        return [{"name": "Edit.SelectAll"}, {"name": "Edit.CrossStaffBelow"},
                {"name": "Project.Instrument.Change", "displayName": "Change Instrument",
                 "requiredParameters": ["InstrumentID"]}, {"name": "File.Close"}]

    def close_all(self, discard=False):
        self.opened = None
        return True, "closed"

    def run_each(self, cmds, wait=4):
        out = []
        for c in cmds:
            ok, text = self.command(c, wait=wait, via="remote")
            code = "kCommandNotAllowed" if "refused" in text else "kOK"
            out.append((c, code, bool(ok) and "NOT CONFIRMED" not in text and code == "kOK"))
        return out

    def remote(self, requests, timeout=60):
        out = []
        for r in requests:
            if "command" in r:
                self.command(r["command"])
            out.append({"code": "kOK"})
        return out

    def command(self, *cmds, wait=30, via="auto"):
        self.log.append(cmds)
        if self.interrupt_at and len(self.log) >= self.interrupt_at:
            raise KeyboardInterrupt()
        if "Edit.Undo" in cmds and getattr(self, "_undo", None):
            shutil.copy2(self._undo, self.opened)
            self._undo = None
        if "Edit.CrossStaffBelow" in cmds:          # what Dorico does (SPEC.md NOTE-6): override the stave
            self._undo = self.opened + ".undo"
            shutil.copy2(self.opened, self._undo)
            d = Doc(self.opened)
            n = next(x for x in d.walk() if x[0] == "n" and d.get(x, "logicalStaveIDOverride") is not None)
            d.set(n, "logicalStaveIDOverride", "99")
            tmp = self.opened + ".tmp"
            d.save(tmp)
            os.replace(tmp, self.opened)
        return True, "done (remote) | log errors: 0"


@unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
class Experiments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lab = X.Lab(FakeDorico(), FX, os.path.join(self.tmp, "work"), log=None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_command_experiment_reports_what_changed(self):
        res = self.lab.command_experiment("F09", ["Edit.CrossStaffBelow"])
        self.assertTrue(res["ok"], res)
        lines = res["diff"]["score.dtn"]["lines"]
        self.assertEqual(res["diff"]["score.dtn"]["changes"], 1)
        self.assertIn("logicalStaveIDOverride", lines[0])
        self.assertIn("-> 99", lines[0])
        self.assertIn("Edit.CrossStaffBelow", X.describe(res))

    def test_refused_commands(self):
        self.lab.commands()
        self.assertIn("never run", self.lab.command_experiment("F02", ["File.Close"])["error"])
        err = self.lab.command_experiment("F02", ["Edit.ChangeTheInstrument"])["error"]
        self.assertIn("not a Dorico command", err)
        self.assertIn("Project.Instrument.Change", err)                        # suggested
        self.assertIn("0 player" if False else "player", self.lab.fixture_info("F02"))
        self.assertEqual(self.lab.find_commands("change instrument"),
                         ["Project.Instrument.Change - Change Instrument  params: InstrumentID"])

    def test_edit_experiment_shows_the_edit_and_what_dorico_kept(self):
        code = ("def edit(d, lib):\n"
                "    for pr in d.find('pluginRackContents'):\n"
                "        for e in d.children(d.child(pr, 'entries')):\n"
                "            d.set(e, 'slotID', '5')\n")
        res = self.lab.edit_experiment("F08", code)
        self.assertTrue(res["ok"], res)
        self.assertIn("slotID: 0 -> 5", res["edit"]["score.dtn"]["lines"][0])
        self.assertEqual(res["dorico_rewrote"]["score.dtn"]["changes"], 0)     # the stand-in keeps everything
        self.assertIn("kept your change", X.describe(res))
        self.assertIn("not allowed", self.lab.edit_experiment("F08", "def edit(d, lib):\n    d.save('x')\n")["error"])
        self.assertIn("changed nothing", self.lab.edit_experiment("F08", "def edit(d, lib):\n    pass\n")["error"])

    def test_waits_while_the_user_has_a_project_open(self):
        lab = X.Lab(FakeDorico(user_projects=["My Song"]), FX, os.path.join(self.tmp, "w2"), log=None)
        self.assertIn("My Song", lab.user_busy())
        self.assertIsNone(self.lab.user_busy())

    def test_questions(self):
        qs = X.spec_questions(SPEC)
        self.assertTrue(qs)                                     # SPEC.md always has untested statements
        self.assertTrue(all(q["id"] == "open" or q["id"].split("-")[0].isupper() for q in qs))
        p = os.path.join(self.tmp, "q.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("# mine\nDoes Dorico renumber slotID?\n")
        self.assertEqual([q["question"] for q in X.user_questions([p], ["Q2"])], ["Q2", "Does Dorico renumber slotID?"])

    def test_loop_with_a_stand_in_agent(self):
        answers = ["ACTION: commands change instrument",
                   "ACTION: command\nFIXTURE: F09\nSELECT: Edit.SelectAll\nCOMMAND: Edit.CrossStaffBelow\n"
                   "PREDICTION: logicalStaveIDOverride changes",
                   "ACTION: conclude\nRESULT: confirmed\nSTATEMENT: Cross to Staff Below sets logicalStaveIDOverride.\n"
                   "EVIDENCE: experiment 1"]
        script = os.path.join(self.tmp, "agent.py")
        with open(os.path.join(self.tmp, "answers.json"), "w") as f:
            json.dump(answers, f)
        with open(script, "w") as f:
            f.write("import json, os, sys\ninp = sys.stdin.read()\nd = os.path.dirname(os.path.abspath(__file__))\n"
                    "if 'connection test' in inp:\n    print('OK'); sys.exit()\nc = os.path.join(d, 'n.txt')\nn = int(open(c).read()) if os.path.exists(c) else 0\n"
                    "open(c, 'w').write(str(n + 1))\nprint(json.load(open(os.path.join(d, 'answers.json')))[n])\n")
        agent = Agent("stand-in", {"kind": "command", "command": [sys.executable, script], "made_with": "stand-in"})
        out, share = os.path.join(self.tmp, "out"), os.path.join(self.tmp, "share")
        run = X.LiveDiscovery(agent, self.lab, [{"id": "NOTE-6", "question": "What does Cross to Staff Below change?"}],
                              out, share=share)
        stats = run.run(max_questions=1)
        self.assertEqual((stats["confirmed"], stats["experiments"]), (1, 1))
        rec = json.loads(open(os.path.join(out, "experiments.jsonl"), encoding="utf-8").read())
        self.assertEqual(rec["result"], "confirmed")
        self.assertTrue(os.listdir(share))
        with open(os.path.join(out, "report.html"), encoding="utf-8") as f:
            self.assertIn("logicalStaveIDOverride", f.read())
        # a conclusion without any experiment that ran is downgraded
        answers2 = ["ACTION: conclude\nRESULT: refuted\nSTATEMENT: It cannot be done.\nEVIDENCE: none"]
        with open(os.path.join(self.tmp, "answers.json"), "w") as f:
            json.dump(answers2, f)
        os.remove(os.path.join(self.tmp, "n.txt"))
        r2 = X.LiveDiscovery(agent, self.lab, [{"id": "x", "question": "Q?"}], os.path.join(self.tmp, "o3")).run()
        self.assertEqual((r2["refuted"], r2["inconclusive"]), (0, 1))
        with open(os.path.join(self.tmp, "answers.json"), "w") as f:
            json.dump(answers, f)
        again = X.LiveDiscovery(agent, self.lab, [{"id": "NOTE-6", "question": "What does Cross to Staff Below change?"}],
                                os.path.join(self.tmp, "out2"), share=share)
        self.assertEqual(again.run()["questions"], 0)              # concluded elsewhere: not asked again


class Failures(unittest.TestCase):
    """A run that cannot work stops at once and says why; it does not mark questions as tried."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._old_discover_dir = X.D.DISCOVER_DIR
        X.D.DISCOVER_DIR = os.path.join(self.tmp, "discover")

    def tearDown(self):
        X.D.DISCOVER_DIR = self._old_discover_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, agent, dorico):
        out = os.path.join(self.tmp, "out")
        status = os.path.join(self.tmp, "current.json")
        lab = X.Lab(dorico, FX, os.path.join(self.tmp, "work"), log=None)
        run = X.LiveDiscovery(agent, lab, [{"id": "x", "question": "Q?"}], out, status=status)
        run.run()
        from dorico_bridge.discover import read_status
        return run, read_status(status), out

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_agent_not_signed_in(self):
        script = os.path.join(self.tmp, "a.py")
        with open(script, "w") as f:
            f.write("import sys\nsys.stdin.read()\nprint('Not logged in - Please run /login')\nsys.exit(1)\n")
        agent = Agent("cc", {"kind": "command", "command": [sys.executable, script]})
        run, st, out = self._run(agent, FakeDorico())
        self.assertIn("Not logged in", run.failed)
        self.assertEqual(st["state"], "failed")
        self.assertIn("Not logged in", st["note"])
        self.assertFalse(os.path.exists(os.path.join(out, "experiments.jsonl")))      # no question marked
        with open(os.path.join(out, "live.log"), encoding="utf-8") as f:
            self.assertIn("FAILED", f.read())

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_dorico_unavailable(self):
        class NoDorico(FakeDorico):
            def remote_status(self):
                raise TimeoutError("no answer from the Remote Control API")

            def run(self, lua, timeout=None, dorico=True):
                return True, "true"
        script = os.path.join(self.tmp, "a.py")
        with open(script, "w") as f:
            f.write("import sys\nsys.stdin.read()\nprint('OK')\n")
        agent = Agent("ok", {"kind": "command", "command": [sys.executable, script]})
        old = X.time.sleep
        X.time.sleep = lambda s: None                                     # do not wait 3 minutes
        try:
            lab_wait = X.Lab.ensure_dorico
            X.Lab.ensure_dorico = lambda self, wait=0: lab_wait(self, wait=0)
            run, st, out = self._run(agent, NoDorico())
        finally:
            X.time.sleep = old
            X.Lab.ensure_dorico = lab_wait
        self.assertIn("Remote Control", run.failed)
        self.assertEqual(st["state"], "failed")


class Questions(unittest.TestCase):
    """Which questions a run asks, what it says when none are left, and the report while it runs."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._old_discover_dir = X.D.DISCOVER_DIR
        X.D.DISCOVER_DIR = os.path.join(self.tmp, "discover")

    def tearDown(self):
        X.D.DISCOVER_DIR = self._old_discover_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _record(self, out, question, result, agent):
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "experiments.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"question": question, "result": result, "agent": agent, "steps": []}) + "\n")

    def test_tried_twice_counts_per_agent_and_the_end_says_why(self):
        share = os.path.join(self.tmp, "share")
        for _ in range(2):
            self._record(os.path.join(share, "h"), "Q1?", "inconclusive", "weak")
        self._record(os.path.join(share, "h"), "Q2?", "confirmed", "other")
        script = os.path.join(self.tmp, "a.py")
        with open(script, "w") as f:
            f.write("import sys\nsys.stdin.read()\nprint('OK')\n")
        qs = [{"id": "a", "question": "Q1?"}, {"id": "b", "question": "Q2?"}]
        weak = Agent("weak", {"kind": "command", "command": [sys.executable, script], "made_with": "weak"})
        strong = Agent("strong", {"kind": "command", "command": [sys.executable, script], "made_with": "strong"})
        lab = X.Lab(FakeDorico(), FX, os.path.join(self.tmp, "work"), log=None)
        run = X.LiveDiscovery(weak, lab, qs, os.path.join(self.tmp, "o1"), share=share)
        self.assertEqual(run.skipped(), {"Q1?": "tried twice", "Q2?": "settled"})
        run.run()
        log = open(os.path.join(self.tmp, "o1", "live.log"), encoding="utf-8").read()
        self.assertIn("0 to ask, 2 not asked again (1 settled, 1 tried twice", log)
        self.assertIn("no questions left", log)
        other = X.LiveDiscovery(strong, lab, qs, os.path.join(self.tmp, "o2"), share=share)
        self.assertEqual(other.skipped(), {"Q2?": "settled"})       # a stronger agent may still answer Q1

    def test_report_reloads_while_running_and_shows_the_current_question(self):
        out = os.path.join(self.tmp, "o")
        os.makedirs(out)
        X.write_live_report(out, current={"question": "Q now?", "steps": [], "since": "12:00"}, note="running")
        html = open(os.path.join(out, "report.html"), encoding="utf-8").read()
        self.assertIn('http-equiv="refresh"', html)
        self.assertIn("now: Q now?", html)
        X.write_live_report(out, finished="done")
        self.assertNotIn('http-equiv="refresh"', open(os.path.join(out, "report.html"), encoding="utf-8").read())


class Dialogs(unittest.TestCase):
    """A dialog Dorico shows while opening a copy: the agent chooses a button once, the answer is kept."""
    DLG = {"text": "This project uses the factory playback template 'X'. Would you like to use the 'Auto' "
                   "playback template instead?", "buttons": ["Continue", "Use Auto Playback Template"]}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._old_discover_dir = X.D.DISCOVER_DIR
        X.D.DISCOVER_DIR = os.path.join(self.tmp, "discover")

    def tearDown(self):
        X.D.DISCOVER_DIR = self._old_discover_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_unknown_dialog_is_answered_by_the_agent_and_remembered(self):
        answers = ["ACTION: command\nFIXTURE: F09\nSELECT: Edit.SelectAll\nCOMMAND: Edit.CrossStaffBelow\nPREDICTION: x",
                   "ACTION: conclude\nRESULT: confirmed\nSTATEMENT: s\nEVIDENCE: e"]
        with open(os.path.join(self.tmp, "answers.json"), "w") as f:
            json.dump(answers, f)
        script = os.path.join(self.tmp, "agent.py")
        with open(script, "w") as f:
            f.write("import json, os, sys\ninp = sys.stdin.read()\nd = os.path.dirname(os.path.abspath(__file__))\n"
                    "if 'connection test' in inp:\n    print('OK'); sys.exit()\n"
                    "if 'Which button' in inp:\n    print('Continue'); sys.exit()\n"
                    "open(os.path.join(d, 'last_prompt.txt'), 'w').write(inp)\n"
                    "c = os.path.join(d, 'n.txt')\nn = int(open(c).read()) if os.path.exists(c) else 0\n"
                    "open(c, 'w').write(str(n + 1))\nprint(json.load(open(os.path.join(d, 'answers.json')))[n])\n")
        agent = Agent("s", {"kind": "command", "command": [sys.executable, script], "made_with": "s"})
        dorico = FakeDorico(dialog=self.DLG)
        rules = os.path.join(self.tmp, "dialogs.json")
        lab = X.Lab(dorico, FX, os.path.join(self.tmp, "work"), log=None, dialogs_file=rules)
        run = X.LiveDiscovery(agent, lab, [{"id": "NOTE-6", "question": "Q?"}], os.path.join(self.tmp, "out"))
        stats = run.run()
        self.assertIsNone(run.failed)
        self.assertEqual(stats["confirmed"], 1)
        kept = json.load(open(rules, encoding="utf-8"))
        self.assertEqual(kept[0]["text"], "this project uses the factory playback template")
        self.assertEqual((kept[0]["button"], kept[0]["by"]), ("Continue", "s"))
        self.assertFalse(dorico.opens[1][2])                   # the second open waits, it does not launch again
        self.assertIn("Dorico showed a dialog", open(os.path.join(self.tmp, "last_prompt.txt")).read())
        # the next Lab answers from the file without asking
        lab2 = X.Lab(FakeDorico(dialog=self.DLG), FX, os.path.join(self.tmp, "work2"), log=None, dialogs_file=rules)
        self.assertTrue(lab2.command_experiment("F09", ["Edit.CrossStaffBelow"])["ok"])

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_no_answer_says_what_the_dialog_says(self):
        lab = X.Lab(FakeDorico(dialog=self.DLG), FX, os.path.join(self.tmp, "work"), log=None,
                    dialogs_file=os.path.join(self.tmp, "dialogs.json"))
        with self.assertRaises(X.Unavailable) as e:
            lab.command_experiment("F09", ["Edit.CrossStaffBelow"])
        self.assertIn("factory playback template", str(e.exception))
        self.assertIn("Continue / Use Auto Playback Template", str(e.exception))

    def test_dialog_key(self):
        self.assertEqual(X.dialog_key(self.DLG["text"]), "this project uses the factory playback template")


class ScreenLock(unittest.TestCase):
    """The screen saver or the lock screen pauses the run (Dorico does not open projects then); it is no failure."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sleep = X.time.sleep

    def tearDown(self):
        X.time.sleep = self.sleep
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _agent(self, answers):
        with open(os.path.join(self.tmp, "answers.json"), "w") as f:
            json.dump(answers, f)
        script = os.path.join(self.tmp, "agent.py")
        with open(script, "w") as f:
            f.write("import json, os, sys\ninp = sys.stdin.read()\nd = os.path.dirname(os.path.abspath(__file__))\n"
                    "if 'connection test' in inp:\n    print('OK'); sys.exit()\nc = os.path.join(d, 'n.txt')\n"
                    "n = int(open(c).read()) if os.path.exists(c) else 0\nopen(c, 'w').write(str(n + 1))\n"
                    "print(json.load(open(os.path.join(d, 'answers.json')))[n])\n")
        return Agent("s", {"kind": "command", "command": [sys.executable, script], "made_with": "s"})

    EXP = "ACTION: command\nFIXTURE: F09\nSELECT: Edit.SelectAll\nCOMMAND: Edit.CrossStaffBelow\nPREDICTION: x"
    Q = [{"id": "NOTE-6", "question": "What does Cross to Staff Below change?"}]

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_lock_during_an_experiment_waits_and_repeats_it(self):
        X.time.sleep = lambda s: None
        agent = self._agent([self.EXP, "ACTION: conclude\nRESULT: confirmed\nSTATEMENT: s\nEVIDENCE: e"])
        # checks: before the question, before the 1st answer, after the failed open, while waiting (locked), unlocked
        dorico = FakeDorico(locks=[False, False, True, True], open_fails=1)
        out, status = os.path.join(self.tmp, "out"), os.path.join(self.tmp, "current.json")
        run = X.LiveDiscovery(agent, X.Lab(dorico, FX, os.path.join(self.tmp, "work"), log=None), self.Q, out,
                              status=status)
        stats = run.run()
        self.assertIsNone(run.failed)
        self.assertEqual((stats["experiments"], stats["confirmed"]), (1, 1))
        with open(os.path.join(out, "live.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertIn("the screen got locked during the experiment", log)
        self.assertIn("waiting: the screen is locked", log)

    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_locked_until_the_end_is_a_stop_not_a_failure(self):
        out = os.path.join(self.tmp, "out")
        X.time.sleep = lambda s: open(os.path.join(out, "STOP"), "w").close()     # the end comes while locked
        agent = self._agent([self.EXP])
        dorico = FakeDorico(locks=[False, False, True], open_fails=1)
        dorico_locked = dorico.call

        def call(expr, timeout=None):                                            # stays locked after the failure
            if "ScreenIsLocked" in expr and not dorico.locks and dorico.open_fails == 0:
                return True
            return dorico_locked(expr, timeout)
        dorico.call = call
        run = X.LiveDiscovery(agent, X.Lab(dorico, FX, os.path.join(self.tmp, "work"), log=None), self.Q, out)
        run.run()
        self.assertIsNone(run.failed)
        recs = [json.loads(l) for l in open(os.path.join(out, "experiments.jsonl"), encoding="utf-8")]
        self.assertEqual(recs[-1]["result"], "interrupted")                     # asked again next time

    def test_screen_locked_reads_hammerspoon(self):
        lab = X.Lab(FakeDorico(locks=True), FX, os.path.join(self.tmp, "w"), log=None)
        self.assertTrue(lab.screen_locked())
        self.assertIn("screen is locked", lab.user_busy())


class Interruption(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
    def test_interrupted_question_keeps_its_experiments_and_resumes(self):
        tmp = tempfile.mkdtemp()
        try:
            exp = ("ACTION: command\nFIXTURE: F09\nSELECT: Edit.SelectAll\nCOMMAND: Edit.CrossStaffBelow\n"
                   "PREDICTION: x")
            answers = [exp, exp, "ACTION: conclude\nRESULT: confirmed\nSTATEMENT: s\nEVIDENCE: e"]
            with open(os.path.join(tmp, "answers.json"), "w") as f:
                json.dump(answers, f)
            script = os.path.join(tmp, "agent.py")
            with open(script, "w") as f:
                f.write("import json, os, sys\ninp = sys.stdin.read()\nd = os.path.dirname(os.path.abspath(__file__))\n"
                        "if 'connection test' in inp:\n    print('OK'); sys.exit()\n"
                        "open(os.path.join(d, 'last_prompt.txt'), 'w').write(inp)\n"
                        "if 'connection test' in inp:\n    print('OK'); sys.exit()\nc = os.path.join(d, 'n.txt')\nn = int(open(c).read()) if os.path.exists(c) else 0\n"
                        "open(c, 'w').write(str(n + 1))\nprint(json.load(open(os.path.join(d, 'answers.json')))[n])\n")
            agent = Agent("s", {"kind": "command", "command": [sys.executable, script], "made_with": "s"})
            out = os.path.join(tmp, "out")
            q = [{"id": "NOTE-6", "question": "What does Cross to Staff Below change?"}]
            lab = X.Lab(FakeDorico(interrupt_at=2), FX, os.path.join(tmp, "work"), log=None)
            run = X.LiveDiscovery(agent, lab, q, out)
            stats = run.run()                                   # the 2nd experiment is interrupted
            self.assertEqual(stats["experiments"], 2)
            recs = [json.loads(l) for l in open(os.path.join(out, "experiments.jsonl"), encoding="utf-8")]
            self.assertEqual(recs[-1]["result"], "interrupted")
            self.assertEqual(len(recs[-1]["steps"]), 1)           # the finished experiment is kept
            self.assertTrue(os.path.exists(os.path.join(out, "steps.jsonl")))
            with open(os.path.join(tmp, "n.txt"), "w") as f:
                f.write("2")                                    # next answer: conclude
            lab2 = X.Lab(FakeDorico(), FX, os.path.join(tmp, "work"), log=None)
            stats = X.LiveDiscovery(agent, lab2, q, out).run()
            self.assertEqual(stats["confirmed"], 1)             # resumed and concluded with the kept experiment
            self.assertIn("interrupted after these experiments", open(os.path.join(tmp, "last_prompt.txt")).read())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
