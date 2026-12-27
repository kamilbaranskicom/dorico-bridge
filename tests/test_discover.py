"""discover: the guard, checks on the fixtures, the loop with a stand-in agent, the report and promote."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

from dorico_bridge import discover as D

# Without a sandbox (Windows, Linux without bubblewrap) candidate code runs only when asked; these checks are ours.
os.environ.setdefault(D.UNSANDBOXED_ENV, "1")

SPEC = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format"))

GOOD = '''def check(c):
    d = c.doc()
    n = 0
    for f in d.find("flow"):
        n += 1
        expect(d.get(f, "flowID") is not None, "flow without flowID")
    return n
'''

ANSWER = """TITLE: Every flow has a flowID
STATEMENT: In every file examined, each flow element has a flowID attribute.
WHY_USEFUL: Tools can address flows by id.
COUNTEREXAMPLE: A flow element without flowID.
```python
%s```""" % GOOD


class Guard(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_the_macos_sandbox_works(self):
        self.assertEqual(D.sandbox(), ("sandbox-exec", None))

    def test_accepts_a_read_only_check(self):
        self.assertIsNone(D.validate(GOOD))

    def test_rejects_files_imports_writes_and_private_attributes(self):
        bad = ["def check(c):\n    return open('x').read()",
               "import os\ndef check(c):\n    return 1",
               "from subprocess import run\ndef check(c):\n    return 1",
               "def check(c):\n    c.doc().save('x')\n    return 1",
               "def check(c):\n    return (1).__class__",
               "def check(c):\n    return eval('1')",
               "def check(c, d):\n    return 1",
               "def other(c):\n    return 1",
               "def check(c):\n    return ("]
        for code in bad:
            self.assertIsNotNone(D.validate(code), code)

    def test_rejects_reflection_and_attribute_access_by_name(self):
        # 13.12.2026: operator.attrgetter("__globals__")(expect) reached subprocess from inside a check
        bad = ['import operator\ng = operator.attrgetter("__globals__")(expect)\ndef check(c):\n    return 0',
               "from operator import attrgetter as ag\ndef check(c):\n    return 0",
               "from operator import methodcaller\ndef check(c):\n    return 0",
               "import string\ndef check(c):\n    return string.Formatter().get_field('0', [c], {})",
               "def check(c):\n    def g():\n        yield it.gi_frame.f_back.f_globals\n    it = g()\n    return 0",
               "def check(c):\n    return int.mro()",
               "def check(c):\n    match expect:\n        case Exception(__globals__=g):\n            return 0\n    return 0",
               "def check(c):\n    return __build_class__",
               "def check(c):\n    try:\n        1 / 0\n    except Exception as e:\n        return e.with_traceback(None)"]
        for code in bad:
            self.assertIsNotNone(D.validate(code), code)

    def test_parse_answer(self):
        a = D.parse_answer("<think>hmm</think>\n" + ANSWER)
        self.assertEqual(a["title"], "Every flow has a flowID")
        self.assertIn("def check(c)", a["code"])
        self.assertIsNone(D.parse_answer("ABANDON - it does not hold"))


@unittest.skipUnless(os.path.isdir(os.path.join(SPEC, "fixtures")), "needs dorico-file-format next to this checkout")
class OnFixtures(unittest.TestCase):
    def setUp(self):
        self.files = D.corpus_files([], SPEC)
        self.assertGreater(len(self.files), 0)

    def test_pass_fail_error_rejected(self):
        r = D.run_check(GOOD, self.files)
        self.assertEqual((r["pass"], r["fail"], r["error"]), (len(self.files), 0, 0))
        self.assertGreater(r["examined"], 0)
        self.assertTrue(r["versions"])
        self.assertIsNone(D.feedback(r))
        r = D.run_check(GOOD.replace("is not None", "is None"), self.files)
        self.assertEqual(r["fail"], len(self.files))
        self.assertIn("VIOLATED", D.feedback(r))
        r = D.run_check("def check(c):\n    return 1 // 0\n", self.files)
        self.assertEqual(r["error"], len(self.files))
        self.assertIn("ZeroDivisionError", r["errors"][0])
        r = D.run_check("def check(c):\n    raise Skip('nothing')\n", self.files)
        self.assertIn("0 instances", D.feedback(r))
        self.assertIn("rejected", D.run_check("import os\ndef check(c):\n    return 1\n", self.files))

    def test_modules_are_stand_ins_without_the_modules_they_import(self):
        r = D.run_check("import fractions\ndef check(c):\n    return fractions.sys\n", self.files)
        self.assertEqual(r["error"], len(self.files))
        self.assertIn("no attribute 'sys'", r["errors"][0])
        ok = ("from collections import Counter, abc\nimport collections.abc, re, operator, functools\n"
              "def check(c):\n    expect(operator.itemgetter(0)([5]) == 5, 'itemgetter')\n"
              "    expect(isinstance({}, collections.abc.Mapping), 'abc')\n    return len(Counter('aab'))\n")
        r = D.run_check(ok, self.files)
        self.assertEqual((r["pass"], r["error"]), (len(self.files), 0), r)

    def test_without_a_sandbox_candidate_code_is_not_run_unless_asked(self):
        saved, env = list(D._sandbox_cache), os.environ.pop(D.UNSANDBOXED_ENV, None)
        D._sandbox_cache[:] = [("none", "no sandbox on this system")]
        try:
            r = D.run_check(GOOD, self.files[:1])
            self.assertIn(D.UNSANDBOXED_ENV, r.get("rejected", ""))
        finally:
            D._sandbox_cache[:] = saved
            if env is not None:
                os.environ[D.UNSANDBOXED_ENV] = env

    @unittest.skipUnless(D.sandbox()[0] != "none", "no sandbox on this system")
    def test_sandbox_reads_only_python_and_the_corpus(self):
        # the security boundary itself: plain Python (no guard, no stand-ins) inside the sandbox
        import subprocess
        outside = tempfile.mkdtemp(prefix="dorico-secret-")
        secret = os.path.join(outside, "secret.txt")
        with open(secret, "w") as fh:
            fh.write("secret")
        probe = ("import socket\nfor p in (%r, %r):\n    try:\n        open(p, 'rb').read(); print('READ', p)\n"
                 "    except OSError:\n        print('NO', p)\ntry:\n    open(%r, 'w').write('x'); print('WROTE')\n"
                 "except OSError:\n    print('NOWRITE')\ntry:\n    socket.create_connection(('1.1.1.1', 80), 3); print('NET')\n"
                 "except OSError:\n    print('NONET')\n") % (self.files[0], secret, self.files[0] + ".x")
        name, cmd, tmp = D.sandboxed([sys.executable, "-I", "-c", probe], read_files=self.files[:1])
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
        self.assertIn("READ " + self.files[0], out, out)
        self.assertIn("NO " + secret, out)
        self.assertIn("NOWRITE", out)
        self.assertIn("NONET", out)
        self.assertFalse(os.path.exists(self.files[0] + ".x"))

    def test_builtins_are_restricted_at_run_time(self):
        self.assertIn("rejected", D.run_check("def check(c):\n    return len(dir())\n", self.files))   # guard
        r = D.run_check("def check(c):\n    f = [x for x in (len,)][0]\n    return id(c)\n", self.files)
        self.assertEqual(r["error"], len(self.files))          # id is not among the allowed built-ins

    def test_prompt_lists_known_properties_and_an_excerpt(self):
        import random
        system, ask, path = D.prompt(self.files, SPEC, rnd=random.Random(1))
        self.assertIn("ENC-1", system)
        self.assertIn("Focus area: " + path, ask)
        self.assertIn("def check(c)", ask)

    def test_excerpt_hides_project_info(self):
        system, ask, _ = D.prompt(self.files, SPEC, focus="kScore/info")
        self.assertIn("title = '<hidden>'", ask)

    def _agent(self, tmp, answers):
        script = os.path.join(tmp, "agent.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write("import sys\nsys.stdin.read()\nprint(open(%r, encoding='utf-8').read())\n"
                    % os.path.join(tmp, "answer.txt"))
        with open(os.path.join(tmp, "answer.txt"), "w", encoding="utf-8") as f:
            f.write(answers)
        return D.Agent("stand-in", {"kind": "command", "command": [sys.executable, script], "stdin": True,
                                    "made_with": "stand-in agent"})

    def test_loop_report_and_promote(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "session")
            status = os.path.join(tmp, "current.json")
            d = D.Discovery(self._agent(tmp, ANSWER), self.files, out, SPEC, quick=3, seed=1, status=status)
            stats = d.run(max_tries=1)
            st = D.read_status(status)
            self.assertEqual((st["state"], st["stats"]["holds"]), ("finished", 1))
            with open(os.path.join(out, "discover.log"), encoding="utf-8") as f:
                self.assertEqual(stats["holds"], 1, f.read())
            rows = D.read_candidates(out)
            self.assertEqual(rows[0]["status"], "holds")
            self.assertEqual(rows[0]["agent"], "stand-in agent")
            with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
                self.assertIn("Every flow has a flowID", f.read())
            with open(os.path.join(out, "report.html"), encoding="utf-8") as f:
                page = f.read()
            self.assertIn("<h2>1. Every flow has a flowID</h2>", page)
            self.assertIn("<pre><code>def check(c):", page)
            self.assertIn("&quot;flow&quot;", page.replace('"flow"', "&quot;flow&quot;"))
            path, problems = D.promote(out, 1)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("`Observed`", text)
            self.assertIn("def _candidate(c)", text)
            self.assertEqual(problems, [])

    def test_whole_corpus_check_uses_the_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = D.Discovery(self._agent(tmp, ANSWER), self.files, os.path.join(tmp, "s"), SPEC, sample=1, seed=3)
            self.assertEqual(sorted(d.full), sorted(self.files))      # fixtures are always in; nothing else here

    def test_abandon_and_stop_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "session")
            stats = D.Discovery(self._agent(tmp, "ABANDON"), self.files, out, SPEC, seed=2).run(max_tries=2)
            self.assertEqual(stats["abandoned"], 2)
            open(os.path.join(out, "STOP"), "w").close()
            stats = D.Discovery(self._agent(tmp, ANSWER), self.files, out, SPEC, seed=2).run(max_tries=5)
            self.assertEqual(stats["tries"], 0)

    def test_parallel_run_check_matches_serial(self):
        files = self.files * 3  # 12 paths to trigger sharding (>= 8)
        r1 = D.run_check(GOOD, files, jobs=1)
        r2 = D.run_check(GOOD, files, jobs=2)
        for k in ("pass", "fail", "skip", "error", "examined", "files", "versions"):
            self.assertEqual(r1[k], r2[k])

    def test_file_version_on_fixtures(self):
        for f in self.files:
            v = D.file_version(f)
            self.assertNotEqual(v, "?", f)

    def test_cli_check(self):
        from dorico_bridge.cli import main
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "c.py")
            with open(p, "w", encoding="utf-8") as f:
                f.write(GOOD)
            buf = io.StringIO()
            with redirect_stdout(buf), self.assertRaises(SystemExit) as e:
                main(["discover", "check", p, "--spec", SPEC, "--json"])
            self.assertEqual(e.exception.code, 0)
            self.assertEqual(json.loads(buf.getvalue())["fail"], 0)


class SettingsAndStatus(unittest.TestCase):
    def test_config_records_how_to_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "discover.json")
            D.save_config({"corpus": ["/x"], "agent": "a"}, path)
            c = D.save_config({"until": "07:00", "agent": None}, path)
            self.assertEqual((c["corpus"], c["agent"], c["until"]), (["/x"], "a", "07:00"))
            self.assertEqual(c["python"], sys.executable)
            self.assertTrue(os.path.isdir(os.path.join(c["pythonpath"], "dorico_bridge")))

    def test_status_of_a_dead_process_is_finished_and_stop_writes_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, out = os.path.join(tmp, "current.json"), os.path.join(tmp, "run")
            os.makedirs(out)
            D.write_status({"state": "running", "pid": os.getpid(), "out": out, "agent": "x", "stats": {}}, path)
            self.assertEqual(D.read_status(path)["state"], "running")
            self.assertTrue(D.stop_current(path))
            self.assertTrue(os.path.exists(os.path.join(out, "STOP")))
            D.write_status({"state": "paused", "pid": 2 ** 22 + 12345, "out": out}, path)
            self.assertEqual(D.read_status(path)["state"], "failed")
            self.assertFalse(D.stop_current(path))

    def test_menu_bar_lua_avoids_the_keyword_until(self):
        import re
        lua = open(os.path.join(os.path.dirname(__file__), "..", "hammerspoon", "runner.lua"), encoding="utf-8").read()
        self.assertIn("discover", lua)
        self.assertIsNone(re.search(r"\.until\b", lua), "use t[\"until\"]: until is a Lua keyword")


class Corpus(unittest.TestCase):
    def test_stratified_sample_spreads_over_folders(self):
        files = ["/a/%d.dorico" % i for i in range(50)] + ["/b/%d.dorico" % i for i in range(3)] + ["/c/x.dorico"]
        got = D.stratified_sample(files, 8, seed=1)
        self.assertEqual(len(got), 8)
        self.assertEqual({os.path.dirname(f) for f in got}, {"/a", "/b", "/c"})
        self.assertEqual(D.stratified_sample(files[:5], 8), files[:5])

    def test_focus_weights_and_catalogue_note(self):
        self.assertLess(D.focus_weight("kScore/scoreOptions/engravingOptions/tieOptions"), 1)
        self.assertGreater(D.focus_weight("kScore/library/paragraphStyles"), 1)
        self.assertGreater(D.focus_weight("kScore/playModeData/pluginRackContents"), 1)
        self.assertEqual(D.focus_weight("kScore/info"), 1)
        if os.path.isdir(os.path.join(SPEC, "docs")):
            self.assertIn("Do NOT propose", D.catalogue_note(SPEC))
        self.assertEqual(D.catalogue_note(None), "")

    def test_corpus_files_skips_dotdirs_and_reads_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".tmp"))
            os.makedirs(os.path.join(tmp, "files"))
            a = os.path.join(tmp, "files", "a.dorico")
            b = os.path.join(tmp, "b.dorico")
            hidden = os.path.join(tmp, ".tmp", "bad.dorico")
            for p in (a, b, hidden):
                open(p, "wb").close()
            got_dir = D.corpus_files([tmp], fixtures=False)
            self.assertEqual(got_dir, sorted([os.path.abspath(a), os.path.abspath(b)]))

            txt = os.path.join(tmp, "list.txt")
            with open(txt, "w", encoding="utf-8") as fh:
                fh.write("# comment\nfiles/a.dorico\n" + os.path.abspath(b) + "\n")
            self.assertEqual(D.corpus_files([txt], fixtures=False), sorted([os.path.abspath(a), os.path.abspath(b)]))

            jl = os.path.join(tmp, "manifest.jsonl")
            with open(jl, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"file": "a.dorico"}) + "\n")
                fh.write(json.dumps({"file": "b.dorico"}) + "\n")
            self.assertEqual(D.corpus_files([jl], fixtures=False), sorted([os.path.abspath(a), os.path.abspath(b)]))


class Html(unittest.TestCase):
    def test_md_to_html_escapes_and_formats(self):
        page = D.md_to_html("# T <x>\n\nA **b** `c<d`\n\n- one\n- two\n\n```python\nif a < b:\n```\n", "T")
        for part in ("<h1>T &lt;x&gt;</h1>", "<p>A <b>b</b> <code>c&lt;d</code></p>", "<ul>\n<li>one</li>",
                     "<pre><code>if a &lt; b:\n</code></pre>"):
            self.assertIn(part, page)


class Agents(unittest.TestCase):
    def test_example_agents_load(self):
        path = os.path.join(os.path.dirname(__file__), "..", "examples", "agents.json")
        agents = D.load_agents(path)
        self.assertIn("local-qwen", agents)
        for name, conf in agents.items():
            a = D.Agent(name, conf)
            self.assertTrue(a.made_with)
        self.assertTrue(D.Agent("x", agents["local-qwen"]).local)
        self.assertFalse(D.Agent("x", agents["claude-code"]).local)

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            D.Agent("x", {"kind": "telepathy"})


if __name__ == "__main__":
    unittest.main()
