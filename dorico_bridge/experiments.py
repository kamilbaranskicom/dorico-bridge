"""
Experiments in a running Dorico: the way to move a property from `Observed` to `Confirmed` (SPEC.md, Status
levels). Two kinds, both on copies of fixtures, never on the user's projects:

    command experiment   open a copy, let Dorico save it (the "before"), run Remote Control commands (select,
                         then act), save, close, and diff before/after: which records Dorico changed
                         (how NOTE-6, cross-staff notes, was found)
    edit experiment      change a copy of a fixture with a small Python function edit(d, lib) (sandboxed, like
                         discover checks), open it in Dorico, read application.log, let Dorico save it, and
                         diff: did Dorico keep the change, rewrite it, or refuse the file?

    Lab(hs, fixtures, work).command_experiment("F09", ["Edit.SelectAll", "Edit.CrossStaffBelow"])
    Lab(hs, fixtures, work).edit_experiment("F08", code)
    LiveDiscovery(agent, lab, questions, out).run(until=...)   # an AI agent chooses the experiments

Commands come from Dorico's own list (Remote Control `getcommands`); some are never run (files, the
application, windows, scripts, playback, preferences). A command that opens a dialog is closed with Escape
and remembered. Dorico is reserved for each experiment (other agents get BUSY), and a run pauses while the
user has a project of their own open in Dorico, so it does not take the screen from them.
"""
import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from . import announce
from . import discover as D
from .diff import diff as tree_diff

NEVER = re.compile(r"^(File\.|Application\.|Window\.|Script\.|Help\.|Play\.|ScrubPlayback\.|Video\.|UI\.|"
                   r"Print\.|OptionsDialog\.|Preferences|Library\.(Import|Export)|Project\.(Close|Save|Export|"
                   r"Import|Open|New))")
# Dialogs only the user answers (they may delete or lose work), and buttons an agent may never choose.
USER_ONLY = re.compile(r"(?i)auto-?sav|recover|discard|delete|overwrite|replace|don.t save|lose|lost")
DESTRUCTIVE = re.compile(r"(?i)discard|delete|don.t save|remove|overwrite|replace|erase")
DIFF_IGNORE = ("/playModeData", "/printingModeData", "/cycleLocators", "/playModeDataExtra", "/info/",
               "/lastSaved", "/workspace")
EDIT_WRITE_OK = {"set", "list_of", "A", "E", "Node", "key", "value", "clone"}


def validate_edit(code):
    """Like discover.validate, for a function edit(d, lib) that may change the trees in memory."""
    import ast
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return "syntax error: %s" % e
    problem = D.guard_problem(tree, D.BAN_ATTRS - EDIT_WRITE_OK)
    if problem:
        return problem
    if not any(isinstance(n, ast.FunctionDef) and n.name == "edit" and len(n.args.args) == 2 for n in ast.walk(tree)):
        return "no function edit(d, lib) with two arguments"
    return None


def run_edit(code, src, out, budget=120):
    """Apply edit(d, lib) to a copy of src (d = score.dtn, lib = scorelibrary.dtn) in a sandboxed process and
    write the result to out. Returns None or an error text."""
    problem = validate_edit(code)
    if problem:
        return problem
    tmp = tempfile.mkdtemp(prefix="dorico-edit-")
    try:
        target = os.path.join(tmp, "edited.dorico")
        src = os.path.realpath(src)
        args = json.dumps({"code": code, "src": src, "out": os.path.realpath(target), "edit": True})
        worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discover_worker.py")
        try:
            name, cmd, sb_tmp = D.sandboxed([sys.executable, "-I", "-B", worker], read_files=[src], write_dirs=[tmp])
        except D.SandboxUnavailable as e:
            return str(e)
        try:
            p = subprocess.run(cmd, input=args, capture_output=True, text=True, encoding="utf-8", timeout=budget,
                               cwd=tmp)
        except subprocess.TimeoutExpired:
            return "the edit took longer than %d s" % budget
        finally:
            for t in sb_tmp:
                try:
                    os.remove(t)
                except OSError:
                    pass
        try:
            r = json.loads((p.stdout or "").strip().splitlines()[-1])
        except (IndexError, ValueError):
            return "the edit process failed: %s" % (p.stderr or "").strip()[-500:]
        if r.get("error"):
            return r["error"]
        shutil.copy2(target, out)
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _path(line):
    return line.split(" ", 2)[1].rstrip(":")


def summarize(lines, limit=40, keep=()):
    """Diff lines without playback/printing state and Project Info dates, except under the nodes in `keep`
    (the nodes an edit touched: if Dorico drops a node the edit changed, all of it is shown)."""
    nodes = tuple(k.rsplit("/", 1)[0] + "/" for k in keep)
    lines = [l for l in lines if _path(l).startswith(nodes) or not any(x in _path(l) for x in DIFF_IGNORE)]
    head = lines[:limit]
    return {"changes": len(lines), "lines": head + (["... %d more" % (len(lines) - limit)] if len(lines) > limit else [])}


def two_member_diff(a, b, filtered=True, keep=()):
    out = {}
    for m in ("score.dtn", "scorelibrary.dtn"):
        try:
            lines = tree_diff(a, b, m)
            out[m] = summarize(lines, keep=keep) if filtered else summarize(lines, limit=60, keep=[_path(l) for l in lines])
        except KeyError:
            out[m] = {"changes": 0, "lines": []}
    return out


class Unavailable(D.AgentUnavailable):
    """Dorico, the bridge or the agent cannot be used: the run stops (questions are not marked as tried)."""


class Stopped(Exception):
    """The run's end (time, STOP file) came while it waited in the middle of a question."""


class Lab:
    """
    Runs experiments. hs: a dorico_bridge.live.Hammerspoon. fixtures: folder with F*.dorico. work: folder for
    the copies (visible to Dorico). to_dorico: maps a local path to the path Dorico sees (identity on the Mac
    itself; set it when this runs in a VM that sees the folder elsewhere).
    """
    def __init__(self, hs, fixtures, work, to_dorico=None, log=print, dialogs_file=None, autosave_dir="default"):
        self.hs, self.fixtures, self.work = hs, fixtures, work
        self.to_dorico = to_dorico or (lambda p: p)
        self.log = log
        self.dialogs = set()
        # answers to dialogs Dorico shows while opening copies, learned in experiments (see answer_dialog)
        self.dialogs_file = dialogs_file or os.path.join(os.path.dirname(D.DISCOVER_DIR), "dialogs.json")
        self.on_dialog = None           # dialog -> (button, who chose it) or None; set by LiveDiscovery
        self.open_dialogs = []          # the dialogs answered while the last copy opened
        # Dorico's auto-saves (macOS): after a crash, Dorico offers them at the next start (see recovery_rule)
        self.autosave_dir = (os.path.expanduser("~/Library/Application Support/Steinberg/Dorico 6/AutoSave")
                             if sys.platform == "darwin" else None) if autosave_dir == "default" else autosave_dir
        self._normalized = {}
        os.makedirs(work, exist_ok=True)
        self._commands = None

    # -- what is available
    def fixture(self, name):
        for f in sorted(os.listdir(self.fixtures)):
            if f.endswith(".dorico") and (f == name or f.startswith(name + "-") or f[:-7] == name):
                return os.path.join(self.fixtures, f)
        raise ValueError("no fixture %r (have: %s)" % (name, ", ".join(self.fixture_names())))

    def fixture_names(self):
        return [f[:-7] for f in sorted(os.listdir(self.fixtures)) if f.endswith(".dorico")]

    def commands(self):
        if self._commands is None:
            try:
                cmds = self.hs.remote_commands()
                with open(os.path.join(self.work, "commands.json"), "w", encoding="utf-8") as f:
                    json.dump(cmds, f)
            except Exception as e:  # noqa: BLE001 - fall back to the list saved by an earlier run
                p = os.path.join(self.work, "commands.json")
                if not os.path.exists(p):
                    raise Unavailable("Dorico's list of commands is not available (%s)" % e)
                with open(p, encoding="utf-8") as f:
                    cmds = json.load(f)
            self._commands = [c for c in cmds if not NEVER.match(c["name"])]
        return self._commands

    def ensure_dorico(self, wait=180):
        """Start Dorico if it is not running and wait until its Remote Control API answers. Raises Unavailable
        with what to do."""
        try:
            self.hs.remote_status()
            return "running"
        except Exception:  # noqa: BLE001 - not running, or not answering yet
            pass
        ok, text = self.hs.run('return tostring(hs.application.launchOrFocusByBundleID(DB.bundle))', 30, dorico=False)
        if not ok or "true" not in text:
            raise Unavailable("could not start Dorico (%s)" % text.strip()[:200])
        t_end, last = time.time() + wait, ""
        while time.time() < t_end:
            time.sleep(5)
            try:
                self.hs.remote_status()
                return "started"
            except Exception as e:  # noqa: BLE001
                last = str(e)
        raise Unavailable("Dorico 6 is running but its Remote Control API does not answer after %d s (%s). In "
                          "Dorico: Preferences > General > Remote Control on; allow dorico-bridge when asked."
                          % (wait, last[:200]))

    def find_commands(self, words, limit=25):
        ws = [w.lower() for w in words.split()]
        hits = [c for c in self.commands()
                if all(w in (c["name"] + " " + c.get("displayName", "")).lower() for w in ws)]
        return ["%s%s%s" % (c["name"], " - " + c["displayName"] if c.get("displayName") else "",
                            "  params: " + ", ".join(c.get("requiredParameters", []) +
                                                     ["[%s]" % p for p in c.get("optionalParameters", [])])
                            if c.get("requiredParameters") or c.get("optionalParameters") else "")
                for c in hits[:limit]]

    def allowed(self, command):
        name = command.split("?", 1)[0]
        if NEVER.match(name):
            return "never run: %s" % name
        if name in self.dialogs:
            return "opens a dialog (seen before): %s" % name
        if self._commands is not None:
            known = {c["name"]: c for c in self._commands}
            if name not in known:
                return "not a Dorico command: %s. Similar: %s" % (name, "; ".join(self.similar(name)) or "none")
            if known[name].get("displayName", "").endswith(("...", "…")):
                return "%s opens a dialog (%s), which experiments cannot fill in" % (name, known[name]["displayName"])
        return None

    def similar(self, name, limit=8):
        """Commands sharing the most words with a guessed name (Edit.TransposeOctaveUp -> NoteEdit.PitchUpOctave)."""
        words = {w.lower() for w in re.findall(r"[A-Z][a-z]+|[a-z]+", name.split(".", 1)[-1]) if len(w) > 2}
        scored = []
        for c in self._commands or []:
            text = (c["name"] + " " + c.get("displayName", "")).lower()
            n = sum(w in text for w in words)
            if n:
                scored.append((-n, c["name"]))
        return [n for _, n in sorted(scored)[:limit]]

    def fixture_info(self, name):
        """One line about a fixture: players and how many notes and chord symbols it has."""
        from .dtn import Doc
        d = Doc(self.fixture(name))
        players = [d.get(p, "displayName") or d.get(p, "baseName") or "?" for p in d.find("scorePlayer")]
        notes = len(d.find("NoteEventDefinition"))
        chords = len(d.find("ChordSymbolEventDefinition"))
        return "%s: %d player(s) (%s), %d notes%s" % (name, len(players), ", ".join(players[:6]), notes,
                                                      ", %d chord symbols" % chords if chords else "")

    def prune(self, days=7):
        """Remove experiment copies older than `days` (the results are kept in the runs' records)."""
        limit = time.time() - days * 86400
        for n in os.listdir(self.work):
            p = os.path.join(self.work, n)
            if n.startswith("exp-") and os.path.isdir(p) and os.path.getmtime(p) < limit:
                shutil.rmtree(p, ignore_errors=True)

    # -- the free-time rule
    def screen_locked(self):
        """True while macOS shows the screen saver or the lock screen: Dorico does not open projects then."""
        try:
            return bool(self.hs.call(
                "(function() local p = hs.caffeinate.sessionProperties() or {}; "
                "return p.CGSSessionScreenIsLocked == true or "
                "hs.application.get('com.apple.ScreenSaver.Engine') ~= nil end)()", 15))
        except Exception:  # noqa: BLE001 - unknown: let the experiment say what is wrong
            return False

    def _probe(self):
        """One job instead of two: {"locked": bool, "projects": [...]} (None if the bridge cannot say)."""
        try:
            r = self.hs.call(
                "(function() local p = hs.caffeinate.sessionProperties() or {}; local t = {}; "
                "if DB.app() then for _, x in ipairs(DB.projects()) do t[#t + 1] = x.name end end; "
                "return {locked = (p.CGSSessionScreenIsLocked == true or "
                "hs.application.get('com.apple.ScreenSaver.Engine') ~= nil), projects = t} end)()", 20)
            return r if isinstance(r, dict) and "locked" in r else None
        except Exception:  # noqa: BLE001
            return None

    def user_busy(self):
        """Why Dorico is not free (the screen locked, another agent's reservation, a project of the user's
        open), or None."""
        probe = self._probe()
        if probe is not None:
            if probe["locked"]:
                return ("the screen is locked or the screen saver is on (Dorico does not open projects then); "
                        "the run goes on when the screen is unlocked")
            if self.hs.state() == "paused":
                return "the bridge is paused in the menu bar"
            l = self.hs.lease()
            if l and l.get("owner") != self.hs.owner:
                return "reserved by %s (%s)" % (l["owner"], l.get("task", "?"))
            others = [p for p in probe.get("projects") or [] if not p.startswith("exp-")]
            return "the user has %s open in Dorico" % ", ".join(others[:3]) if others else None
        if self.screen_locked():
            return ("the screen is locked or the screen saver is on (Dorico does not open projects then); "
                    "the run goes on when the screen is unlocked")
        try:
            if self.hs.state() == "paused":
                return "the bridge is paused in the menu bar"
        except Exception:  # noqa: BLE001
            pass
        l = self.hs.lease()
        if l and l.get("owner") != self.hs.owner:
            return "reserved by %s (%s)" % (l["owner"], l.get("task", "?"))
        try:
            mine = os.path.abspath(self.work)
            others = [p for p in self.hs.projects() if not p.startswith("exp-")]
        except Exception:  # noqa: BLE001 - Dorico not running: free
            return None
        if others:
            return "the user has %s open in Dorico" % ", ".join(others[:3])
        return None

    # -- one experiment
    def _new_dir(self, kind):
        d = os.path.join(self.work, "exp-%s-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), kind, uuid.uuid4().hex[:6]))
        os.makedirs(d)
        return d

    def _close_dialogs(self):
        """Close the dialogs a command opened (Cancel or Close, else Escape); returns how many."""
        try:
            r = self.hs.call(AFTER_COMMAND, 30)
            if isinstance(r, dict) and "alive" in r:
                self.closed_dialogs = list(r.get("names") or [])
                return int(r.get("n") or 0)
        except Exception:  # noqa: BLE001
            pass
        try:
            n = self.hs.call("(function() local n = 0; for _, w in ipairs(DB.app():allWindows()) do "
                             "if not DB.projectName(w:title() or '') then n = n + 1 end end; "
                             "if n > 0 then hs.eventtap.keyStroke({}, 'escape', 0, DB.app()); DB.sleep(0.5) end; "
                             "return n end)()", 20)
            return int(n or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _escape_dialogs(self):
        """Bring each open dialog to the front and press Escape (editors such as Edit Lines ignore Escape when they
        are not in front, and their buttons have no titles). True when none is left."""
        try:
            r = self.hs.call("(function() local n0 = #DB.dialogs(); for _, d in ipairs(DB.dialogs()) do "
                             "pcall(function() d.el:setAttributeValue('AXMain', true) end); "
                             "pcall(function() d.el:performAction('AXRaise') end); DB.sleep(0.4); "
                             "hs.eventtap.keyStroke({}, 'escape', 20000, DB.app()); DB.sleep(0.8) end; "
                             "return {before = n0, after = #DB.dialogs()} end)()", 30) or {}
            return int(r.get("before") or 0) > 0 and int(r.get("after") or 0) == 0
        except Exception:  # noqa: BLE001
            return False

    def _open_copy(self, src, d, name):
        work = os.path.join(d, name + ".dorico")
        shutil.copy2(src, work)
        self.open_dialogs = []
        answers, launch = self.dialog_answers(), True
        escaped = False
        rec = self.recovery_rule()
        if rec:
            answers.append(rec)
        for _ in range(6):
            ok, text = self.hs.open(self.to_dorico(work), answers, launch=launch)
            text = text or ""
            if ok and text.startswith("opened"):
                if "| dialogs: " in text:
                    self.open_dialogs += json.loads(text.split("| dialogs: ", 1)[1])
                return work
            m = re.match(r"ERROR dialog: (.*)", text, re.S)
            if not m:
                raise RuntimeError("Dorico could not open the copy: %s" % text)
            if not escaped and self._escape_dialogs():
                # Mac #2, 13.12 18:26: atlas param-values ran Engrave.EditLines; the Edit Lines editor (no OK/Cancel
                # titles, Escape ignored while it was not in front) stayed open and every later job stopped here for
                # 40 min. A dialog left over from a command is not a question: raise it, Escape, open again.
                escaped = True
                if self.log:
                    self.log("  a dialog was left open (%s): closed with Escape, opening again"
                             % json.loads(m.group(1)).get("text", "")[:80])
                continue
            answers = answers + [self.answer_dialog(json.loads(m.group(1)))]
            launch = False                              # the file is already opening behind the dialog
        raise RuntimeError("Dorico could not open the copy: it kept showing dialogs")

    # -- dialogs Dorico shows while opening a copy
    def dialog_answers(self):
        try:
            with open(self.dialogs_file, encoding="utf-8") as f:
                return [a for a in json.load(f) if isinstance(a, dict) and a.get("button")]
        except (OSError, ValueError):
            return []

    def recovery_rule(self):
        """After Dorico crashed during an experiment, it offers its auto-saves when it starts again ("did not
        close correctly ... Discard All / Recover Selected Projects"). Discard them only when every auto-save is
        a copy made by experiments (exp-*); otherwise the dialog is left to the user."""
        d = self.autosave_dir
        if not d or not os.path.isdir(d):
            return None
        files = [f for f in os.listdir(d) if not f.startswith(".")]
        if files and all(f.startswith("exp-") for f in files):
            return {"text": "did not close correctly", "button": "Discard All"}
        return None

    def after_command(self, late=0.0):
        """One job: is Dorico still running, and Escape any dialog a command opened. Returns (alive, closed).
        late: seconds to look once more when nothing was open (some windows open a moment after the command is in
        Dorico's log; Chord Symbol Options stayed open in front of the next tests, 10 December 2026)."""
        try:
            r = self.hs.call(AFTER_COMMAND, 30)
            if isinstance(r, dict) and "alive" in r:
                self.closed_dialogs = list(r.get("names") or [])
                alive, n = bool(r["alive"]), int(r.get("n") or 0)
                if alive and not n and late:
                    time.sleep(late)
                    if self.hs.call("#DB.dialogs()", 20):
                        r = self.hs.call(AFTER_COMMAND, 30) or {}
                        self.closed_dialogs = list(r.get("names") or [])
                        n = int(r.get("n") or 0)
                return alive, n
        except Exception:  # noqa: BLE001
            pass
        alive = self.dorico_running()
        return alive, (self._close_dialogs() if alive else 0)

    def dorico_running(self):
        """Is Dorico's process there (after a command: did it crash)?"""
        try:
            ok, text = self.hs.run("return tostring(DB.app() ~= nil)", 20, dorico=False)
            return bool(ok) and "true" in text
        except Exception:  # noqa: BLE001
            return False

    def answer_dialog(self, dlg):
        """A dialog without an answer: ask on_dialog (the agent), remember the answer in dialogs_file (used by
        later experiments, also on other runs) and return it as a rule. No answer: Unavailable with the text."""
        text, buttons = dlg.get("text", ""), [b for b in dlg.get("buttons", []) if b]
        if USER_ONLY.search(text):
            raise Unavailable("Dorico asks something that only you should answer (work could be lost): %r "
                              "(buttons: %s). Answer it in Dorico, then start again." % (text[:300], " / ".join(buttons)))
        choice = None
        if self.on_dialog:
            try:
                choice = self.on_dialog({"text": text, "buttons": buttons})
            except Exception as e:  # noqa: BLE001
                if self.log:
                    self.log("  could not ask about the dialog: %s" % e)
        if choice and DESTRUCTIVE.search(choice[0]):
            if self.log:
                self.log("  the agent chose %r: refused (it may delete something)" % choice[0])
            choice = None
        if not choice or choice[0] not in buttons:
            raise Unavailable("Dorico shows a dialog the bridge has no answer for: %r (buttons: %s). Answer it in "
                              "Dorico; to answer it automatically from now on, add {\"text\": \"part of the text\", "
                              "\"button\": \"...\"} to %s" % (text[:300], " / ".join(buttons), self.dialogs_file))
        rule = {"text": dialog_key(text), "button": choice[0], "by": choice[1],
                "time": time.strftime("%Y-%m-%d %H:%M"), "dialog": text[:600], "buttons": buttons}
        rules = [a for a in self.dialog_answers() if a.get("text") != rule["text"]] + [rule]
        try:
            os.makedirs(os.path.dirname(self.dialogs_file), exist_ok=True)
            tmp = self.dialogs_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rules, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.dialogs_file)
        except OSError as e:
            if self.log:
                self.log("  could not save the answer in %s: %s" % (self.dialogs_file, e))
        if self.log:
            self.log("  new dialog: %r -> %s (chosen by %s, kept in %s)" % (text[:160], choice[0], choice[1],
                                                                            self.dialogs_file))
        return rule

    def _log_errors(self, mark):
        try:
            if getattr(self.hs, "direct", None) and self.hs.direct():
                text = self.hs.log_errors_in(self.hs.log_since(mark))
            else:
                text = self.hs.call("DB.logErrors(DB.logSince(%d))" % int(mark), 30) or []
        except Exception:  # noqa: BLE001
            return []
        noise = ("invalid proofers examination", "NudgeController", "Missing content")
        return [e for e in text if not any(x in e for x in noise)][:20]

    def _timings(self, mark):
        """{command: milliseconds} from Dorico's log since mark (notifyPostCommandExecute lines). A command
        that ran in a few ms and changed nothing probably acts on something else (note input, the view)."""
        try:
            if getattr(self.hs, "direct", None) and self.hs.direct():
                text = self.hs.log_since(mark)
            else:
                text = self.hs.call("DB.logSince(%d)" % int(mark), 30)
        except Exception:  # noqa: BLE001
            return {}
        text = text if isinstance(text, str) else "\n".join(text) if isinstance(text, list) else ""
        return {m.group(1): int(m.group(2)) for m in re.finditer(r"notifyPostCommandExecute: (\S+) \((\d+) ms\)", text)}

    def command_experiment(self, fixture, commands, select=("Edit.SelectAll",), setup=()):
        """Run select + commands on a copy of the fixture; returns a result dict (see module doc). setup:
        commands run first without the checks of allowed() (e.g. a mode switch from a trusted catalogue).
        One experiment = one step for the bridge: res["disturbed"] when the user's input fell into it."""
        return announce.experiment("experiment %s: %s" % (fixture, " ; ".join(list(setup or []) + list(select or []) + list(commands))),
                                   lambda: self._command_experiment(fixture, commands, select, setup))

    def _command_experiment(self, fixture, commands, select=("Edit.SelectAll",), setup=()):
        for c in list(select or []) + list(commands):
            why = self.allowed(c)
            if why:
                return {"ok": False, "error": why}
        cmds = list(setup or []) + list(select or []) + list(commands)
        src = self.fixture(fixture)
        d = self._new_dir("cmd")
        name = "exp-" + os.path.basename(d)[4:]
        res = {"ok": False, "kind": "command", "fixture": os.path.basename(src), "commands": cmds, "dir": d}
        with self.hs.session("experiment: %s" % " ; ".join(cmds)[:120]):
            work = self._open_copy(src, d, name)
            if self.open_dialogs:
                res["open_dialogs"] = self.open_dialogs
            ok, text = self.hs.save()                 # the "before" is what Dorico itself writes
            if not ok:
                res["error"] = "could not save the copy first: %s" % text
                return res
            time.sleep(1)
            before = os.path.join(d, "before.dorico")
            shutil.copy2(work, before)
            mark = self.hs.log_mark()
            ok, text = self.hs.command(*cmds, wait=30, via="remote")
            res["dorico"] = text.strip()[:600]
            alive, n = self.after_command(late=1.0)
            if not alive:
                res.update(ok=True, crashed=True, diff={})
                return res
            if n:
                res["dialogs"] = n
                res["dialog_names"] = getattr(self, "closed_dialogs", [])
                self.dialogs.update(c.split("?", 1)[0] for c in commands)
            ok2, text2 = self.hs.save()
            res["saved"] = ok2
            res["log_errors"] = self._log_errors(mark)
            res["ms"] = self._timings(mark)
        time.sleep(1)
        res["diff"] = two_member_diff(before, work)
        res["ok"] = True
        return res

    def bench(self, fixture):
        """A copy of the fixture kept open in Dorico for many command experiments in a row (see Bench)."""
        return Bench(self, fixture)

    def normalized(self, fixture):
        """The fixture as Dorico itself saves it (cached for this Lab). Dorico rewrites some records the first
        time it saves a file written by other tools (e.g. chord symbol composites); edits start from this copy
        so that what Dorico changes afterwards is caused by the edit."""
        src = self.fixture(fixture)
        if src not in self._normalized:
            d = self._new_dir("base")
            name = "exp-" + os.path.basename(d)[4:]
            with self.hs.session("experiment: base copy of %s" % fixture):
                work = self._open_copy(src, d, name)
                ok, text = self.hs.save()
                if not ok:
                    raise RuntimeError("could not save the base copy: %s" % text)
            time.sleep(1)
            self._normalized[src] = work
        return self._normalized[src]

    def edit_experiment(self, fixture, code):
        """Apply edit(d, lib) to a copy, open it in Dorico, let Dorico save it; returns what the edit changed,
        the log errors and what Dorico changed when saving (empty = kept as written)."""
        src = self.normalized(fixture)
        d = self._new_dir("edit")
        edited = os.path.join(d, "edited.dorico")
        err = run_edit(code, src, edited)
        if err:
            return {"ok": False, "kind": "edit", "error": err}
        res = {"ok": False, "kind": "edit", "fixture": os.path.basename(self.fixture(fixture)), "dir": d,
               "edit": two_member_diff(src, edited, filtered=False)}
        touched = set()
        for m in ("score.dtn", "scorelibrary.dtn"):
            touched |= {_path(l) for l in tree_diff(src, edited, m)}
        if not any(v["changes"] for v in res["edit"].values()):
            res["error"] = "the edit changed nothing"
            return res
        name = "exp-" + os.path.basename(d)[4:]
        with self.hs.session("experiment: edit of %s" % fixture):
            mark = self.hs.log_mark()
            work = self._open_copy(edited, d, name)
            if self.open_dialogs:
                res["open_dialogs"] = self.open_dialogs
            time.sleep(2)
            res["log_errors"] = self._log_errors(mark)
            ok, text = self.hs.save()
            res["saved"] = ok
        time.sleep(1)
        res["dorico_rewrote"] = two_member_diff(edited, work, keep=touched)
        res["ok"] = True
        return res


# ------------------------------------------------------------------ questions

def user_questions(paths=(), texts=()):
    """Questions given by the user: --question TEXT, or lines of a text file (# comments)."""
    out = [{"id": "user", "question": t, "priority": True} for t in texts]
    for p in paths:
        if p and os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                out += [{"id": "user", "question": l.strip(), "priority": True} for l in f
                        if l.strip() and not l.startswith("#")]
    return out


# One Hammerspoon job after a command: is Dorico still running, and close the dialogs it opened. Dialogs are
# found by their role (DB.dialogs: AXDialog windows and sheets), not by title: a dialog's title can look like
# a project's (e.g. "Insert Bar Number Change"). A dialog with only Cancel is Dorico working: left alone.
# A command that opens a dialog does not finish (and Dorico queues every later command) until it is closed.
# Close the dialogs a command opened: Cancel or Close, else the window's close button, else Escape. A dialog with
# only Cancel is Dorico working (a progress window) and stays. A dialog with no buttons found may be a progress
# window too, or a large options window (Engrave > Chord Symbol Options: M.dialogInfo stops at 400 elements before
# reaching its buttons, 10 December 2026): it is looked at again after 1.5 s and closed if it is still there.
AFTER_COMMAND = (
    "(function() if not DB.app() then return {alive = false, n = 0} end; local n, names, later = 0, {}, false; "
    "local function close(d) "
    "  local c = DB.find(d.el, 'AXButton', '^Cancel$', 10) or DB.find(d.el, 'AXButton', '^Close$', 10); "
    "  local x = d.el:attributeValue('AXCloseButton'); "
    "  if c then c:performAction('AXPress') elseif x then x:performAction('AXPress') "
    "  else hs.eventtap.keyStroke({}, 'escape', 0, DB.app()) end; "
    "  n = n + 1; names[#names + 1] = (d.text or ''):sub(1, 120) "
    "end; "
    "for _, d in ipairs(DB.dialogs()) do "
    "  if #d.buttons == 0 then later = true "
    "  elseif not (#d.buttons == 1 and d.buttons[1] == 'Cancel') then close(d) end "
    "end; "
    "if later then DB.sleep(1.5); for _, d in ipairs(DB.dialogs()) do if #d.buttons == 0 then close(d) end end end; "
    "if n > 0 then DB.sleep(0.8) end; return {alive = true, n = n, names = names} end)()")

_BENCH_IGNORE = re.compile(r"/idGenerators/|/info/|/lastSaved")


class Bench:
    """
    Fast command experiments: one copy of a fixture stays open in Dorico (opened once, about 5 s). Each
    experiment prepares its context (mode, selection, items created for it), saves, runs the command, saves
    again and compares the two saves; then Edit.Undo (once, plus once per item created) puts the copy back. If
    the copy is not back where it started (anything but id counters and dates differs), or a dialog was
    closed, or Dorico quit, the next experiment starts from a fresh copy. About 20 s per experiment instead of
    about a minute with a fresh copy each time. The caller holds the reservation (hs.session) around the run.
    """
    def __init__(self, lab, fixture):
        self.lab, self.hs, self.fixture = lab, lab.hs, fixture
        self.work = self.base = self.name = None
        self.reopened = 0
        self.wait = 8          # s to wait for a command in Dorico's log: commands run in ms; one that does not
                               # run in the context is never logged, and waiting longer only slows the sweep

    def _snap(self, name):
        p = os.path.join(os.path.dirname(self.work), name + ".dorico")
        shutil.copy2(self.work, p)
        return p

    def open(self):
        if self.name:
            self.hs.close_all(discard=[self.name])
        src = self.lab.fixture(self.fixture)
        d = self.lab._new_dir("bench")
        self.name = "exp-" + os.path.basename(d)[4:]
        try:
            self.work = self.lab._open_copy(src, d, self.name)
        except RuntimeError as e:
            if "not opening another" in str(e):         # hard limit in DB.open (13.12.2026): stop, do not pile up
                self.name = None
                raise Unavailable(str(e))
            raise
        self.open_dialogs = self.lab.open_dialogs
        ok, text = self._save()
        if not ok:
            self.name = None
            raise Unavailable("Dorico does not save the experiment copy (%s); is a dialog open in Dorico, or is "
                              "another app in front while the bridge was paused?" % text[:160])
        time.sleep(0.5)
        self.base = self._snap("base")
        self.reopened += 1

    def close(self):
        if self.name:
            self.hs.close_all(discard=[self.name])
            self.name = None

    def is_open(self):
        """Is the bench copy open in Dorico? False on the Steinberg Hub (no project), after a crash, or when the
        copy was closed: commands then answer kCommandNotAllowed, which is no result about the command
        (Mac #2, 11 December 2026: 612 such records in param_values)."""
        if not self.name:
            return False
        try:
            return any(self.name in str(p) for p in (self.hs.projects() or []))
        except Exception:  # noqa: BLE001
            return False

    def ensure_open(self):
        """Open a fresh copy when the bench copy is not open. Returns True when it (re)opened one."""
        if self.is_open():
            return False
        self.open()
        return True

    def _save(self):
        """File.Save through the Remote Control API only (the script path waits up to 90 s behind a dialog). Not
        saved: close any dialog and try once more."""
        text = ""
        for attempt in (1, 2, 3):
            ok, text = self.hs.command("File.Save", wait=15, via="remote")
            if ok and text.startswith("done"):
                return True, "saved (remote)"
            # a dialog in the way, or Dorico not in front (File.Save is refused then, e.g. after the user
            # paused the bridge and worked in another app): close dialogs, bring Dorico forward, try again
            self.lab.after_command()
            try:
                self.hs.run("DB.activate(); return 1", 20)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2 * attempt)
        return False, text

    def _send(self, cmds):
        """Send commands through the Remote Control API without waiting for them in the log (context and undo
        steps: they are checked by the saves around the experiment). Returns the answers, e.g. "kOK kOK"."""
        if not cmds:
            return ""
        try:
            res = self.hs.remote([{"command": c} for c in cmds], timeout=40)
            codes = [(r or {}).get("detail") or (r or {}).get("code") or "?" for r in res]
            if "kCommandNotAllowed" in codes:          # editing commands need Dorico active (LIVE-18)
                self.hs.run("DB.activate(); return 1", 20)
                res = self.hs.remote([{"command": c} for c in cmds], timeout=40)
                codes = [(r or {}).get("detail") or (r or {}).get("code") or "?" for r in res]
            return " ".join(codes)
        except Exception as e:  # noqa: BLE001 - the saves show what happened
            return "error: %s" % e

    def clean(self):
        """Is the open copy where it started (ignoring id counters and dates)?"""
        for m in ("score.dtn", "scorelibrary.dtn"):           # playback/printing state and dates aside
            try:
                lines = tree_diff(self.base, self.work, m)
            except KeyError:
                continue
            if any(not _BENCH_IGNORE.search(_path(l)) and not any(x in _path(l) for x in DIFF_IGNORE) for l in lines):
                return False
        return True

    def experiment(self, commands, select=(), setup=(), creates=0):
        """Like Lab.command_experiment, on the open copy. creates: how many undo steps the context's own
        commands add (items created for the experiment). One experiment = one step for the bridge."""
        return announce.experiment("experiment %s: %s" % (self.fixture, " ; ".join(list(setup) + list(select) + list(commands))),
                                   lambda: self._experiment(commands, select, setup, creates))

    def _experiment(self, commands, select=(), setup=(), creates=0):
        for c in list(select or []) + list(commands):
            why = self.lab.allowed(c)
            if why:
                return {"ok": False, "error": why}
        self.ensure_open()
        res = {"ok": False, "kind": "command", "fixture": self.fixture, "commands": list(setup) + list(select) +
               list(commands), "dir": os.path.dirname(self.work), "bench": True}
        if self.open_dialogs and self.reopened == 1:
            res["open_dialogs"] = self.open_dialogs
        ctx = self.hs.run_each(list(setup) + list(select), wait=4)
        res["context"] = " ".join("%s:%s" % (c.split("?")[0], "ok" if ok else code) for c, code, ok in ctx)
        missed = [c for c, code, ok in ctx if not ok and not c.startswith("Window.SwitchMode")]
        if missed:                     # the context did not apply: a result would be about another context
            res.update(ok=False, context_failed=missed, error="the context did not apply: %s" % ", ".join(missed))
            return res
        ok, text = self._save()
        if not ok:
            res["error"] = "could not save before the command: %s" % text
            self.name = None
            return res
        before = self._snap("before")
        mark = self.hs.log_mark()
        done = self.hs.run_each(list(commands), wait=self.wait)
        if all(ok for _, _, ok in done):
            res["dorico"] = "done (remote)"
        elif any(code == "kCommandNotAllowed" for _, code, _ in done):
            if not self.is_open():                     # refused because there was no project: not a result
                self.name = None
                res.update(ok=False, context_lost=True,
                           error="the experiment copy is not open in Dorico (Steinberg Hub?): no result")
                return res
            res["dorico"] = "NOT CONFIRMED (refused: kCommandNotAllowed)"
        else:
            res["dorico"] = "NOT CONFIRMED (remote)"
        alive, n = self.lab.after_command(late=1.0)
        if not alive:
            self.name = None                                   # the copy is gone with Dorico
            res.update(ok=True, crashed=True)
            return res
        if n:
            res["dialogs"] = n
            res["dialog_names"] = getattr(self.lab, "closed_dialogs", [])
            self.lab.dialogs.update(c.split("?", 1)[0] for c in commands)
        ok2, text2 = self._save()
        res["saved"] = ok2
        res["log_errors"] = self.lab._log_errors(mark)
        res["ms"] = self.lab._timings(mark)
        time.sleep(0.3)
        after = self._snap("after")
        res["diff"] = two_member_diff(before, after)
        res["ok"] = True
        # put the copy back
        if n:
            self.open()
            return res
        self.hs.run_each(["Edit.Undo"] * (1 + int(creates or 0)), wait=3)
        self._save()
        time.sleep(0.3)
        if self.clean():
            self.base = self._snap("base")                     # counters may stay raised: the new start
        else:
            res["reopened"] = True
            self.open()
        return res


def spec_questions(spec):
    """Open questions from SPEC.md: Hypothesis entries, "not tested" / "not known" / "Whether ..." sentences and
    the Open questions list, as [{"id", "question"}]."""
    if not spec:
        return []
    with open(os.path.join(spec, "SPEC.md"), encoding="utf-8") as f:
        text = f.read()
    out = []
    for m in re.finditer(r"^### ([A-Z]+-\d+) · (.+?)\n(.*?)(?=^### |^## |\Z)", text, re.S | re.M):
        pid, title, body = m.group(1), m.group(2), m.group(3)
        flat = " ".join(body.split())
        for s in re.split(r"(?<=[.;])\s+", flat):
            if re.search(r"not (been )?tested|not known|is unknown|Whether |probably|Hypothesis\b", s) \
                    and len(s) < 400 and not s.startswith("`"):
                out.append({"id": pid, "question": "%s (%s): %s" % (pid, title, s)})
    oq = re.search(r"^## Open questions\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    for line in (oq.group(1).splitlines() if oq else []):
        if line.startswith("- "):
            out.append({"id": "open", "question": line[2:].strip()})
    return out


# ------------------------------------------------------------------ the agent loop

SYSTEM = """You run experiments in a real, running copy of Steinberg Dorico to learn how its project file format
(.dorico) behaves. A harness does the work; you choose what to do, one step at a time, by answering in exactly
one of these forms (nothing else):

ACTION: commands <words>
    lists Dorico commands whose name contains all the words, with their parameters.

ACTION: command
FIXTURE: <fixture name>
SELECT: <command that selects, e.g. Edit.SelectAll; one per line; optional>
COMMAND: <Dorico command, e.g. Edit.CrossStaffBelow or Project.Instrument.Change?InstrumentID=instrument.wind.flute>
PREDICTION: <what you expect to change in the file>
    opens a copy of the fixture, lets Dorico save it, runs the commands, saves, and tells you which records of
    the file changed (paths in the tree, + added, - removed, ~ changed) and any errors Dorico logged.

ACTION: edit
FIXTURE: <fixture name>
PREDICTION: <what you expect Dorico to do with the change>
```python
def edit(d, lib):
    ...
```
    changes a copy of the fixture with your function (d = score.dtn, lib = scorelibrary.dtn), opens it in
    Dorico, and tells you what your edit changed, the errors Dorico logged, and what Dorico changed when it
    saved the file again (nothing = Dorico kept your change as written).

ACTION: conclude
RESULT: confirmed | refuted | inconclusive
STATEMENT: <one or two sentences: what the experiments showed>
EVIDENCE: <which experiment showed it>

Tree API inside edit(): d.root; d.name(n); d.val(n); d.children(n); d.child(n, key); d.get(n, key);
d.set(n, key, value); d.walk(start=None); d.find(key, start=None); d.A(key, value) makes an attribute node;
d.children(n).append(node) adds it. Nodes are lists; n[0] is 'a' (attribute), 'n' (node), 'l' (list),
'e' (empty list). All values are strings. Allowed imports: %(imports)s. No files, no network.

Fixtures (small projects; Dorico 6.2.40):
%(fixtures)s

Rules: look a command up with ACTION: commands before you use it unless you know its exact name; commands
whose name ends in "..." open dialogs and cannot be used; change one thing per experiment; if Dorico does not
log a command, it did not run (wrong context or selection): try another command, do not conclude from it; you have at most %(budget)d experiments for this question, so conclude when the
evidence is enough. Write in English."""

QUESTION = """Question to settle by experiment:
%s

Choose your first step."""


def parse_action(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = re.search(r"^[ \t]*ACTION:[ \t]*(\w+)[ \t]*(.*)$", text, re.M)
    if not m:
        return None
    act = {"action": m.group(1).lower(), "arg": m.group(2).strip()}
    for k in ("FIXTURE", "PREDICTION", "RESULT", "STATEMENT", "EVIDENCE"):
        mm = re.search(r"^[ \t]*%s:[ \t]*(.+)$" % k, text, re.M)
        act[k.lower()] = mm.group(1).strip() if mm else ""
    act["select"] = re.findall(r"^[ \t]*SELECT:[ \t]*(\S+)", text, re.M)
    act["command"] = re.findall(r"^[ \t]*COMMAND:[ \t]*(\S+)", text, re.M)
    mm = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    act["code"] = mm.group(1) if mm else ""
    return act


def dialog_key(text):
    """The part of a dialog's text that identifies it: lowercase, up to the first quote (names of templates,
    projects or files follow there) and at most 80 characters."""
    t = re.split(r"[\"'\u2018\u201c]", (text or "").lower(), maxsplit=1)[0].strip()
    return t[:80] or (text or "").lower()[:80]


def describe(res, hints=()):
    """A result as text for the agent; hints: commands worth trying when one did not run."""
    if not res.get("ok"):
        return "The experiment did not run: %s" % res.get("error")
    parts = []
    for dl in res.get("open_dialogs") or []:
        parts.append("While the copy opened, Dorico showed a dialog: %r; the bridge answered %r. This is Dorico's "
                     "behaviour too: it may matter for the question." % (dl.get("text", "")[:300], dl.get("pressed")))
    if res["kind"] == "command":
        parts.append("Commands run: %s\nDorico: %s" % (" ; ".join(res["commands"]), res.get("dorico", "")))
        if "NOT CONFIRMED" in res.get("dorico", ""):
            parts.append("Dorico did not log the command: it did NOT run (wrong context or selection). Nothing below "
                         "is caused by it; try another command.%s" % (
                             " Commands matching words of the question: " + "; ".join(hints) if hints else ""))
        if res.get("dialogs"):
            parts.append("A dialog opened and was closed with Escape: this command needs a dialog; do not use it again.")
        for m, dd in res["diff"].items():
            parts.append("%s: %d changes%s" % (m, dd["changes"], (":\n" + "\n".join(dd["lines"])) if dd["lines"] else ""))
    else:
        for m, dd in res["edit"].items():
            if dd["changes"]:
                parts.append("Your edit changed %s:\n%s" % (m, "\n".join(dd["lines"])))
        for m, dd in res["dorico_rewrote"].items():
            parts.append("When Dorico saved the file, it changed %s in %s%s" % (
                dd["changes"], m, (":\n" + "\n".join(dd["lines"])) if dd["lines"] else " (it kept your change as written)"))
    parts.append("Errors in Dorico's log: %s" % ("; ".join(res.get("log_errors") or []) or "none"))
    return "\n".join(parts)


DIALOG = """Dorico shows a dialog while it opens a throwaway copy of a test file for an experiment:

%(text)s

Buttons:
%(buttons)s

Which button lets the experiment go on with the file and Dorico's settings changed as little as possible? Reply
with the exact title of one button, nothing else."""


class LiveDiscovery:
    """Questions -> experiments -> conclusions, recorded in out/experiments.jsonl and out/report.md/html.
    share: an optional folder that several computers write to (each its own subfolder), so that one does not
    repeat what another already concluded."""
    def __init__(self, agent, lab, questions, out, budget=4, share=None, seed=None, log=None, status=None,
                 keep_awake=False, open_report=False):
        self.agent, self.lab, self.out, self.budget, self.share = agent, lab, out, budget, share
        self.keep_awake, self.open_report = keep_awake, open_report
        if getattr(lab, "on_dialog", "x") is None:
            lab.on_dialog = self.choose_dialog_answer
        self.questions = list(questions)
        self.rnd = random.Random(seed)
        self._print = log
        self.status_path = status
        self.stats = dict(questions=0, experiments=0, confirmed=0, refuted=0, inconclusive=0, unfinished=0)
        self._result = None
        self.failed = None
        self._current = None            # the question being asked: shown in the report while it runs
        self._note = ""
        os.makedirs(out, exist_ok=True)

    def log(self, *a):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
        with open(os.path.join(self.out, "live.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self._print:
            self._print(line)

    def status(self, state, note=""):
        self._note = "%s%s" % (state, ": " + note if note else "")
        if self.status_path:
            D.write_status({"state": state, "pid": os.getpid(), "out": os.path.abspath(self.out), "mode": "live",
                            "agent": self.agent.made_with, "stats": dict(self.stats, tries=self.stats["questions"],
                                                                         holds=self.stats["confirmed"]),
                            "note": note, "until": ""}, self.status_path)

    def history(self):
        """What earlier runs did, from every live run in DISCOVER_DIR (so a new run resumes where the last one
        stopped), this run's folder and the shared folder: {question: [records]}."""
        seen, hist = set(), {}
        roots = [self.out, D.DISCOVER_DIR] + ([self.share] if self.share else [])
        for r in roots:
            if not r or not os.path.isdir(r):
                continue
            for dp, _, fs in os.walk(r):
                if "experiments.jsonl" not in fs or "experiments-work" in dp:
                    continue
                p = os.path.realpath(os.path.join(dp, "experiments.jsonl"))
                if p in seen:
                    continue
                seen.add(p)
                with open(p, encoding="utf-8") as f:
                    for l in f:
                        try:
                            x = json.loads(l)
                        except ValueError:
                            continue
                        hist.setdefault(x.get("question"), []).append(x)
        return hist

    def done_elsewhere(self):
        """Questions not to ask again: settled (confirmed or refuted) by any agent, or tried twice without result
        by this agent (another agent may still find the answer)."""
        return set(self.skipped())

    def skipped(self):
        """{question: why it is not asked again} (see done_elsewhere)."""
        out = {}
        for q, recs in self.history().items():
            if any(r.get("result") in ("confirmed", "refuted") for r in recs):
                out[q] = "settled"
            elif sum(r.get("result") == "inconclusive" and r.get("agent") == self.agent.made_with
                     for r in recs) >= 2:
                out[q] = "tried twice"
        return out

    def interrupted_steps(self, question):
        """Experiments of the latest interrupted attempt at a question (to give the agent, not to redo)."""
        for r in reversed(self.history().get(question, [])):
            if r.get("result") == "interrupted":
                return r.get("steps", [])
            if r.get("result") in ("confirmed", "refuted", "inconclusive", "unfinished"):
                return []
        return []

    def _stop(self, until, max_questions):
        if os.path.exists(os.path.join(self.out, "STOP")):
            return "STOP file"
        if until and dt.datetime.now() > until - dt.timedelta(minutes=3):
            return "time is up"
        if max_questions and self.stats["questions"] >= max_questions:
            return "%d questions done" % max_questions
        return None

    def wait_for_dorico(self, stop):
        """Dorico free (no other agent's reservation, no project of the user's open) and, for a model on this
        computer, memory free (discover.MemoryGuard)."""
        if not self.guard.wait(stop):
            return False
        noted = False
        while not stop():
            why = self.lab.user_busy()
            if not why:
                if noted:
                    self.status("running")
                return True
            if not noted:
                self.log("waiting: %s" % why)
                self.status("paused", why)
                noted = True
            time.sleep(60)
        return False

    def preflight(self):
        """Before the first question: the agent answers, Dorico runs and answers, the commands are known.
        Raises Unavailable with the reason."""
        self.log("checking the agent ...")
        try:
            reply = self.agent.ask([{"role": "user", "content": "This is a connection test. Reply with the word OK."}])
        except Exception as e:  # noqa: BLE001
            raise Unavailable("the agent %s does not answer: %s" % (self.agent.name, e))
        if not (reply or "").strip():
            raise Unavailable("the agent %s answered with nothing" % self.agent.name)
        self.log("checking Dorico ...")
        self.log("Dorico: %s" % self.lab.ensure_dorico())
        self.log("Dorico commands: %d" % len(self.lab.commands()))

    def run(self, until=None, max_questions=None, guard=None):
        stop = lambda: self._stop(until, max_questions)  # noqa: E731
        self.guard = guard or D.MemoryGuard(self.agent, log=self.log,
                                            on_change=lambda p, why: self.status("paused" if p else "running", why))
        self.status("running")
        self.lab.prune()
        skipped = self.skipped()
        done = set(skipped)
        resumed = [q for q in self.questions if q["question"] not in done and self.interrupted_steps(q["question"])]
        first = [q for q in self.questions if q.get("priority") and q["question"] not in done and q not in resumed]
        rest = [q for q in self.questions if not q.get("priority") and q["question"] not in done and q not in resumed]
        self.rnd.shuffle(rest)
        todo = resumed + first + rest
        n_skip = sum(q["question"] in done for q in self.questions)
        n_settled = sum(skipped.get(q["question"]) == "settled" for q in self.questions)
        self.log("start: agent %s; %d questions: %d to ask%s, %d not asked again (%d settled, %d tried twice "
                 "without result by this agent)" % (self.agent.made_with, len(self.questions), len(todo),
                                                    " (%d interrupted, resumed first)" % len(resumed) if resumed else "",
                                                    n_skip, n_settled, n_skip - n_settled))
        self.status("running", "%d questions to ask" % len(todo))
        self.report()
        if self.open_report:
            D.open_in_browser(os.path.join(self.out, "report.html"))
        self._out_of_questions = ("no questions left: each of the %d was asked now or before (settled, or tried "
                                  "twice by %s); add questions to ~/.dorico-bridge/questions.txt (or --question), "
                                  "or use another agent" % (len(self.questions), self.agent.made_with))
        why = None
        awake = self._keep_awake() if todo else None
        with D.stop_on_sigterm():
            try:
                if todo:
                    self.preflight()
                    self.guard.loaded = self.guard.enabled and self.agent.is_loaded()   # the test loaded it
                for i, q in enumerate(todo):
                    if stop() or not self.wait_for_dorico(stop):
                        break
                    self.one(q, lambda: self._stop(until, None))      # a started question may finish
                    self.report()
                    self.status("running", "%d of %d questions asked" % (i + 1, len(todo)))
                else:
                    why = self._out_of_questions
                    self.log(why)
            except (KeyboardInterrupt, SystemExit):
                why = "stopped (interrupted)"
            except Stopped:
                pass
            except Unavailable as e:
                self.failed = str(e)
                self.log("FAILED: %s" % e)
            except Exception as e:  # noqa: BLE001 - a bug: say so, with the traceback in the log
                import traceback
                self.failed = "%s: %s" % (type(e).__name__, e)
                self.log("FAILED (bug in dorico-bridge, please report): %s\n%s" % (self.failed, traceback.format_exc()))
            finally:
                why = why or (self.failed and "failed: " + self.failed) or stop() or "done"
                if awake:
                    awake.terminate()
                self.agent.unload()
                self.report(finished=why)
                self.status("failed" if self.failed else "finished", why)
                self.log("end (%s): %s" % (why, self.stats))
        return self.stats

    def choose_dialog_answer(self, dlg):
        """A dialog Dorico shows while opening a throwaway copy, and the bridge has no answer yet: the agent
        chooses; returns (button, who chose it)."""
        ask = DIALOG % {"text": dlg["text"][:1500], "buttons": "\n".join("- " + b for b in dlg["buttons"])}
        reply = (self.agent.ask([{"role": "user", "content": ask}]) or "").strip()
        low = reply.lower()
        found = [b for b in dlg["buttons"] if b.lower() in low]
        exact = [b for b in found if b.lower() == low.strip(" .\"'`*")]
        pick = (exact or sorted(found, key=len, reverse=True) or [None])[0]
        self.log("  Dorico shows a dialog the bridge does not know: %r; buttons %s; %s chose %r" % (
            dlg["text"][:200], " / ".join(dlg["buttons"]), self.agent.name, pick or reply[:80]))
        return (pick, self.agent.made_with) if pick else None

    def _keep_awake(self):
        """macOS, when asked (keep_awake): no screen saver and no lock while the run goes on (`caffeinate -d`,
        ended with the run). The computer then stays unlocked."""
        if not self.keep_awake:
            return None
        if sys.platform != "darwin":
            self.log("keep_awake: only on macOS; ignored")
            return None
        try:
            p = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
        except OSError as e:
            self.log("keep_awake: caffeinate did not start (%s); the screen saver may pause the run" % e)
            return None
        self.log("keeping the screen awake while the run goes on (no screen saver, no lock)")
        return p

    def one(self, q, stop):
        self.stats["questions"] += 1
        self.log("question: %s" % q["question"][:120])
        info = []
        for f in self.lab.fixture_names():
            try:
                info.append("  " + self.lab.fixture_info(f))
            except Exception:  # noqa: BLE001
                info.append("  " + f)
        system = SYSTEM % {"imports": ", ".join(sorted(D.ALLOWED_IMPORTS)), "budget": self.budget,
                           "fixtures": "\n".join(info)}
        earlier = self.interrupted_steps(q["question"])
        ask = QUESTION % q["question"]
        if earlier:
            ask += ("\n\nAn earlier attempt was interrupted after these experiments (they count, do not repeat "
                    "them):\n" + "\n\n".join(describe(s["result"]) for s in earlier)[:8000])
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": ask}]
        steps, result = list(earlier), None
        experiments = len(earlier)
        self._current = {"question": q["question"], "steps": steps, "since": time.strftime("%H:%M")}
        self.report()
        try:
            self._ask_loop(q, stop, msgs, steps, experiments)
        except (KeyboardInterrupt, SystemExit, Unavailable, Stopped):
            self._current = None
            self._record(q, "interrupted", None, steps)
            self.log("  -> interrupted (%d experiments kept)" % len(steps))
            raise
        result = self._result
        self._current = None
        self._finish(q, result, steps)

    def _ask_loop(self, q, stop, msgs, steps, experiments):
        self._result = None
        for _ in range(self.budget * 3):
            if stop() or not self.wait_for_dorico(stop):
                break
            try:
                text = self.agent.ask(msgs)
            except Exception as e:  # noqa: BLE001 - one retry, then the run stops: no point asking more questions
                self.log("  agent error: %s (retrying once)" % e)
                time.sleep(20)
                try:
                    text = self.agent.ask(msgs)
                except Exception as e2:  # noqa: BLE001
                    raise Unavailable("the agent %s stopped answering: %s" % (self.agent.name, e2))
            msgs.append({"role": "assistant", "content": text})
            act = parse_action(text)
            if act is None:
                msgs.append({"role": "user", "content": "Answer with one ACTION as described."})
                continue
            if act["action"] == "conclude":
                self._result = act
                break
            if act["action"] == "commands":
                found = self.lab.find_commands(act["arg"])
                reply = "\n".join(found) or "no command matches %r" % act["arg"]
            elif act["action"] in ("command", "edit"):
                if experiments >= self.budget:
                    msgs.append({"role": "user", "content": "No experiments left: conclude now."})
                    continue
                experiments += 1
                self.stats["experiments"] += 1
                res = self._experiment(act, stop)
                self.log("  %s experiment on %s: %s" % (act["action"], act["fixture"] or "F02",
                         "ok" if res.get("ok") else res.get("error")))
                steps.append({"action": act, "result": res})
                self._journal(q, act, res)
                self.report()
                reply = describe(res, self.hints(q["question"]))
            else:
                reply = "Unknown action %r." % act["action"]
            msgs.append({"role": "user", "content": reply[:12000]})

    def _experiment(self, act, stop):
        """One experiment. The screen locked while it ran: wait for the unlock and run it again."""
        while True:
            try:
                if act["action"] == "command":
                    if not act["command"]:
                        raise ValueError("COMMAND: missing")
                    return self.lab.command_experiment(act["fixture"] or "F02", act["command"], act["select"])
                return self.lab.edit_experiment(act["fixture"] or "F02", act["code"])
            except Unavailable:
                raise
            except (TimeoutError, RuntimeError) as e:                # Dorico or the bridge, not the agent
                if not re.search(r"TIMEOUT|could not open|PAUSED|Remote Control|not running", str(e)):
                    return {"ok": False, "kind": act["action"], "error": "%s: %s" % (type(e).__name__, e)}
                if not self.lab.screen_locked():
                    raise Unavailable("Dorico or the bridge stopped working during an experiment: %s" % e)
                self.log("  the screen got locked during the experiment; it runs again after the unlock")
                if not self.wait_for_dorico(stop):
                    raise Stopped()
            except Exception as e:  # noqa: BLE001 - a failed experiment is a result for the agent
                return {"ok": False, "kind": act["action"], "error": "%s: %s" % (type(e).__name__, e)}

    def _journal(self, q, act, res):
        """Every experiment as soon as it is done (nothing is lost if the run stops)."""
        with open(os.path.join(self.out, "steps.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "question": q["question"],
                                "action": {k: v for k, v in act.items() if v},
                                "result": {k: v for k, v in res.items() if k != "dir"}}, ensure_ascii=False) + "\n")

    def _finish(self, q, result, steps):
        verdict = (result or {}).get("result", "").lower().split()[0] if result and result.get("result") else ""
        verdict = verdict if verdict in ("confirmed", "refuted", "inconclusive") else "unfinished"
        ran = [st for st in steps if st["result"].get("ok") and (
            st["result"]["kind"] == "edit" or "NOT CONFIRMED" not in st["result"].get("dorico", ""))]
        if verdict in ("confirmed", "refuted") and not ran:
            verdict = "inconclusive"            # a conclusion needs at least one experiment that ran
            result = dict(result, statement="(downgraded: no experiment ran) " + result.get("statement", ""))
        self.stats[verdict] += 1
        self.log("  -> %s" % verdict)
        self._record(q, verdict, result, steps)

    def _record(self, q, verdict, result, steps):
        rec = {"time": time.strftime("%Y-%m-%d %H:%M"), "host": os.uname().nodename if hasattr(os, "uname") else "",
               "agent": self.agent.made_with, "question": q["question"], "id": q.get("id"), "result": verdict,
               "statement": (result or {}).get("statement", ""), "evidence": (result or {}).get("evidence", ""),
               "steps": [{"action": {k: v for k, v in s["action"].items() if v},
                          "result": {k: v for k, v in s["result"].items() if k != "dir"}} for s in steps]}
        with open(os.path.join(self.out, "experiments.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if self.share:
            d = os.path.join(self.share, rec["host"] or "host")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "experiments.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def hints(self, question, limit=10):
        """Commands whose names contain a word of the question (octave -> NoteEdit.PitchUpOctave)."""
        out = []
        for w in re.findall(r"[A-Za-z]{5,}", question):
            w = w.lower().rstrip("sd") if w.lower().endswith(("ed", "es")) else w.lower()
            if w in ("which", "where", "there", "fixture", "project", "change", "changes", "dorico", "selected",
                     "notes", "write", "file", "first", "command", "commands", "record", "records"):
                continue
            for c in self.lab.commands():
                if w[:6] in c["name"].lower() and c["name"] not in out and \
                        not c.get("displayName", "").endswith(("...", "…")):
                    out.append(c["name"])
        return out[:limit]

    def report(self, finished=None):
        write_live_report(self.out, self.stats, finished, self.share,
                          current=None if finished else self._current, note=None if finished else self._note)


def write_live_report(out, stats=None, finished=None, share=None, current=None, note=None):
    """report.md and report.html (which reloads itself while the run goes on). current: the question being
    asked and its experiments so far."""
    rows = []
    for r in [out] + ([share] if share else []):
        for dp, _, fs in os.walk(r):
            if "experiments.jsonl" in fs:
                with open(os.path.join(dp, "experiments.jsonl"), encoding="utf-8") as f:
                    rows += [json.loads(l) for l in f if l.strip()]
    md = ["# Experiments in Dorico", "", "%s · %s" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                                     "finished (%s)" % finished if finished else (note or "running")), ""]
    if stats:
        md += ["Questions %(questions)d · experiments %(experiments)d · confirmed %(confirmed)d · refuted "
               "%(refuted)d · inconclusive %(inconclusive)d · unfinished %(unfinished)d" % stats, ""]
    md += ["An agent's conclusion is a claim: read the evidence (the changed records) before moving a property "
           "to `Confirmed` in SPEC.md.", ""]
    if current:
        rows = rows + [{"result": "now", "question": current["question"], "statement": "(being asked since %s: "
                        "%d experiments so far)" % (current.get("since", ""), len(current["steps"])), "evidence": "",
                        "agent": "", "host": "", "time": "", "steps": current["steps"]}]
    for i, r in enumerate(rows, 1):
        if r["result"] in ("unfinished", "interrupted") and not r["steps"]:
            continue
        md += ["## %d. %s: %s" % (i, r["result"], r["question"][:160]), "",
               r.get("statement") or "(no conclusion)", ""]
        if r["result"] != "now":
            md += ["- Evidence: %s" % (r.get("evidence") or "-"),
                   "- %s · %s · %s" % (r.get("agent", ""), r.get("host", ""), r.get("time", "")), ""]
        for s in r.get("steps") or []:
            a, res = s["action"], s["result"]
            what = " ; ".join(a.get("select", []) + a.get("command", [])) if a.get("action") == "command" else "edit"
            md.append("- **%s** on %s: %s" % (what, a.get("fixture", "F02"), "ok" if res.get("ok") else res.get("error")))
            for key in ("diff", "dorico_rewrote", "edit"):
                for m, dd in (res.get(key) or {}).items():
                    if dd.get("changes"):
                        md.append("  - %s %s: %d changes" % (key.replace("_", " "), m, dd["changes"]))
                        md += ["    - `%s`" % l[:160] for l in dd["lines"][:8]]
            if res.get("log_errors"):
                md.append("  - log errors: %s" % "; ".join(res["log_errors"])[:300])
            if a.get("code"):
                md += ["", "```python", a["code"].rstrip(), "```", ""]
        md.append("")
    text = "\n".join(md) + "\n"
    html = D.md_to_html(text, "Experiments in Dorico", refresh=None if finished else 15)
    for name, body in (("report.md", text), ("report.html", html)):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(body)
    try:
        from . import dashboard as DB
        DB.publish_discover_report("live", share=share, stats=stats, finished=finished, note=note, current=current)
    except Exception:
        pass
    return os.path.join(out, "report.md")
