"""Experiments in Dorico, with a stand-in for Dorico (no Dorico or Hammerspoon needed)."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest

from dorico_bridge import experiments as X
from dorico_bridge.discover import Agent
from dorico_bridge.dtn import Doc

SPEC = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format"))
FX = os.path.join(SPEC, "fixtures")


class FakeDorico:
    """Opens a file, 'runs' commands by changing the file the way Dorico would, saves on request."""
    owner = "test"

    def __init__(self, user_projects=()):
        self.opened, self.log, self.user_projects = None, [], list(user_projects)

    @contextlib.contextmanager
    def session(self, task):
        yield self

    def lease(self):
        return None

    def state(self):
        return "idle"

    def projects(self):
        return self.user_projects + ([os.path.splitext(os.path.basename(self.opened))[0]] if self.opened else [])

    def open(self, path):
        self.opened = path
        return True, "opened"

    def save(self):
        return True, "saved"

    def log_mark(self):
        return 0

    def call(self, expr, timeout=None):
        return [] if "logErrors" in expr else 0

    def remote_commands(self):
        return [{"name": "Edit.SelectAll"}, {"name": "Edit.CrossStaffBelow"},
                {"name": "Project.Instrument.Change", "displayName": "Change Instrument",
                 "requiredParameters": ["InstrumentID"]}, {"name": "File.Close"}]

    def command(self, *cmds, wait=30):
        self.log.append(cmds)
        if "Edit.CrossStaffBelow" in cmds:          # what Dorico does (SPEC.md NOTE-6): override the stave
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
            f.write("import json, os, sys\nsys.stdin.read()\nd = os.path.dirname(os.path.abspath(__file__))\n"
                    "c = os.path.join(d, 'n.txt')\nn = int(open(c).read()) if os.path.exists(c) else 0\n"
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


if __name__ == "__main__":
    unittest.main()
