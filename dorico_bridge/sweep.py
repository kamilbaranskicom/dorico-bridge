"""
discover sweep: run every command of a catalogue in Dorico, one experiment each, and record what it changes
in the file.

The catalogue (JSON) is written once by a capable agent or a person: which commands to run, in which context
(fixture, Dorico mode, selection), and which ones not to run and why. The sweep itself is mechanical: it does
not choose experiments. An agent (a small local model is enough) only describes each change in one to three
sentences and flags what looks surprising; a capable agent or a person reviews the results afterwards.

Results: OUT/sweep.jsonl (one record per command, written as soon as it is done), OUT/report.md and
OUT/report.html. A sweep resumes: commands done in any earlier sweep (DISCOVER_DIR, --share) are not run
again, and commands that crashed Dorico are never run again automatically.

Catalogue:
{
  "version": 1,
  "fixture": "F10",
  "contexts": {"all": {"mode": "write", "select": ["Edit.SelectAll"]}, ...},
  "tasks": [{"command": "Edit.FlipItem", "context": "all", "area": "Edit"}, ...],
  "skipped": [{"command": "Edit.SelectAll", "why": "changes only the selection"}, ...]
}
"""
import datetime as dt
import json
import os
import re
import time

from . import discover as D
from . import experiments as X

MODES = {"write": "Window.SwitchMode?WindowMode=kWriteMode", "engrave": "Window.SwitchMode?WindowMode=kEngraveMode",
         "setup": "Window.SwitchMode?WindowMode=kSetupMode"}

DESCRIBE = """A Dorico command was run in an experiment on a test file.

Command: %(command)s (%(display)s)
Context: %(context)s
Dorico: %(dorico)s

What changed in the saved file (records of score.dtn and scorelibrary.dtn; "a -> b" is a changed value, "+" an
added and "-" a removed record):
%(changes)s

In one to three plain sentences, say what the command changed in the file. Then one line:
SURPRISING: yes or no  (yes if the change does not match what the command's name says, or if something
unrelated changed)"""


def load_catalogue(path):
    with open(path, encoding="utf-8") as f:
        cat = json.load(f)
    if not isinstance(cat.get("tasks"), list):
        raise ValueError("%s: no tasks" % path)
    return cat


def default_catalogue():
    """The catalogue shipped with dorico-bridge."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sweep-edit.json")


_PREFIXES = [(re.compile(r"kScore/flows/array/flow\[flowID=(\d+)\]/blocks/array/block\[blockID=(\d+)\]/events/"),
              r"flow \1, block \2: "),
             (re.compile(r"kScore/flows/array/flow\[flowID=(\d+)\]/"), r"flow \1: "),
             (re.compile(r"/propertyTable/entries/entry\[propertyType=([^\]]+)\]"), r" property \1"),
             (re.compile(r"/array/"), "/")]
_IDS = re.compile(r"\[(\w*ID)=\d+\]")


def short(line):
    """A changed record's path made readable: flow 0, block 11: NoteEventDefinition[eventID=34] property X/..."""
    for rx, rep in _PREFIXES:
        line = rx.sub(rep, line)
    return line


def compact(lines, limit=40):
    """Changed records grouped: the same change on many objects (ids aside) is one line with (xN)."""
    groups, order = {}, []
    for l in lines:
        k = _IDS.sub(r"[\1=*]", short(l))
        if k not in groups:
            order.append(k)
            groups[k] = 0
        groups[k] += 1
    out = ["%s%s" % (k, " (x%d)" % groups[k] if groups[k] > 1 else "") for k in order]
    return out[:limit] + (["... %d more kinds of change" % (len(out) - limit)] if len(out) > limit else [])


def changed_lines(res, limit=40):
    lines = []
    for m, dd in (res.get("diff") or {}).items():
        if dd.get("changes"):
            lines.append("%s: %d changes" % (m, dd["changes"]))
            lines += ["  " + l[:240] for l in compact(dd.get("lines", []), limit)]
    return lines


class Sweep:
    def __init__(self, agent, lab, catalogue, out, share=None, log=None, status=None, keep_awake=False,
                 only=None, fast=True, describe=False, open_report=False):
        self.agent, self.lab, self.cat, self.out, self.share = agent, lab, catalogue, out, share
        self.fast, self.describe_now, self.open_report = fast, describe, open_report          # describe=False: `discover describe` later
        self.benches = {}
        self.only = [a.strip() for a in only.split(",")] if isinstance(only, str) else only
        self._print, self.status_path, self.keep_awake = log, status, keep_awake
        self.stats = dict(commands=0, changed=0, unchanged=0, not_run=0, crashed=0, errors=0, surprising=0, dialogs=0)
        self.failed = None
        self._note = ""
        self.now = None               # what is being checked: shown in the menu bar and the report
        self.recent = []              # the last results, newest first
        self.progress = None          # {"done", "total", "started"}
        os.makedirs(out, exist_ok=True)
        if getattr(lab, "on_dialog", "x") is None:
            lab.on_dialog = self._dialog_answer

    # -- the same plumbing as discover live
    def log(self, *a):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
        with open(os.path.join(self.out, "sweep.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self._print:
            self._print(line)

    def status(self, state, note=""):
        self._note = "%s%s" % (state, ": " + note if note else "")
        if self.status_path:
            st = dict(self.stats, questions=self.stats["commands"], experiments=self.stats["commands"],
                      confirmed=self.stats["changed"], refuted=0, inconclusive=self.stats["not_run"],
                      unfinished=0, tries=self.stats["commands"], holds=self.stats["changed"])
            D.write_status(dict({"state": state, "pid": os.getpid(), "out": os.path.abspath(self.out), "mode": "sweep",
                                 "agent": self.agent.made_with if self.agent else "", "stats": st, "note": note,
                                 "until": ""}, **self.live_info()), self.status_path)

    def live_info(self):
        """What the menu bar and the report show while the run goes on: now, progress (with an estimate of
        the time left from this run's pace) and the last results."""
        info = {"now": self.now or "", "recent": self.recent[:10]}
        p = self.progress
        if p and p["total"]:
            left = None
            if p["done"]:
                left = round((time.time() - p["started"]) / p["done"] * (p["total"] - p["done"]) / 60)
            info["progress"] = {"done": p["done"], "total": p["total"], "left_min": left}
        return info

    def _remember(self, rec):
        what = rec.get("summary") or ""
        if rec["result"] == "changed":
            what = ", ".join("%s %d" % (m, dd["changes"]) for m, dd in (rec.get("diff") or {}).items())
        self.recent.insert(0, {"t": time.strftime("%H:%M:%S"), "what": "%s @%s" % (rec["command"], rec.get("context")),
                               "result": rec["result"], "ms": rec.get("ms"), "detail": what[:90]})
        del self.recent[10:]

    def _dialog_answer(self, dlg):
        live = X.LiveDiscovery.__new__(X.LiveDiscovery)          # reuse its prompt and parsing
        live.agent, live.log = self.agent, self.log
        return X.LiveDiscovery.choose_dialog_answer(live, dlg)

    # -- what to run
    def history(self):
        """{command@context: [records]} from every earlier sweep (DISCOVER_DIR, this folder, --share)."""
        seen, hist = set(), {}
        for r in [self.out, D.DISCOVER_DIR] + ([self.share] if self.share else []):
            if not r or not os.path.isdir(r):
                continue
            for dp, _, fs in os.walk(r):
                if "sweep.jsonl" not in fs or "experiments-work" in dp:
                    continue
                p = os.path.realpath(os.path.join(dp, "sweep.jsonl"))
                if p in seen:
                    continue
                seen.add(p)
                with open(p, encoding="utf-8") as f:
                    for l in f:
                        try:
                            x = json.loads(l)
                        except ValueError:
                            continue
                        hist.setdefault(x.get("key", ""), []).append(x)
        return hist

    @staticmethod
    def key(task):
        return "%s@%s@%s" % (task["command"], task.get("context", "all"), task.get("fixture", ""))

    def todo(self):
        hist = self.history()
        crashed = {k.split("@", 1)[0] for k, recs in hist.items() if any(r.get("result") == "crashed" for r in recs)}
        dialog = {k.split("@", 1)[0] for k, recs in hist.items() if any(r.get("result") == "dialog" for r in recs)}
        out, skipped = [], {"done": 0, "crashed before": 0, "opened a dialog before": 0, "not in --only": 0}
        for t in self.cat["tasks"]:
            t = dict(t, fixture=t.get("fixture") or self.cat.get("fixture", "F02"))
            area = t.get("area") or t["command"].split(".", 1)[0]
            if self.only and area not in self.only and t["command"] not in self.only:
                skipped["not in --only"] += 1
            elif t["command"].split("?", 1)[0] in crashed:
                skipped["crashed before"] += 1
            elif t["command"].split("?", 1)[0] in dialog:
                skipped["opened a dialog before"] += 1
            elif any(r.get("result") in ("changed", "unchanged", "not run", "error", "dialog")
                     for r in hist.get(self.key(t), [])):
                skipped["done"] += 1
            else:
                out.append(t)
        return out, skipped

    # -- one command
    def context(self, task):
        c = (self.cat.get("contexts") or {}).get(task.get("context", "all")) or {}
        setup = [MODES[c.get("mode", "write")]] + list(c.get("setup", []))
        return setup, list(c.get("select", ["Edit.SelectAll"]))

    def creates(self, task):
        """Undo steps the context's own commands add (items it creates before the command)."""
        return int(((self.cat.get("contexts") or {}).get(task.get("context", "all")) or {}).get("creates", 0))

    def one(self, task):
        setup, select = self.context(task)
        cmd = task["command"]
        rec = {"key": self.key(task), "command": cmd, "context": task.get("context", "all"),
               "fixture": task["fixture"], "area": task.get("area") or cmd.split(".", 1)[0],
               "display": task.get("display", ""), "time": time.strftime("%Y-%m-%d %H:%M"),
               "host": this_host(),
               "agent": self.agent.made_with if self.agent else ""}
        if self.fast:
            bench = self.benches.get(task["fixture"])
            if bench is None:
                bench = self.benches[task["fixture"]] = self.lab.bench(task["fixture"])
            res = bench.experiment([cmd], select=select, setup=setup, creates=self.creates(task))
            if res.get("reopened"):
                rec["reopened"] = True
        else:
            res = self.lab.command_experiment(task["fixture"], [cmd], select=select, setup=setup)
        said = res.get("dorico") or ""
        if "refused by the Remote Control API" in said:          # kCommandNotAllowed: not in this context
            res["dorico"] = "NOT CONFIRMED (refused: kCommandNotAllowed)"
        elif "Remote Control unavailable" in said:
            raise X.Unavailable("Dorico's Remote Control API does not answer: %s" % said[:200])
        if res.get("crashed") or (not self.fast and not self.lab.dorico_running()):
            rec.update(result="crashed", summary="Dorico quit (crashed) when this command ran; it is not run "
                                                 "again automatically.", dorico=res.get("dorico", ""))
            self.stats["crashed"] += 1
            return rec
        rec["dorico"] = (res.get("dorico") or "")[:300]
        ms = (res.get("ms") or {}).get(cmd)
        if ms is not None:
            rec["ms"] = ms
        rec["log_errors"] = res.get("log_errors") or []
        if res.get("open_dialogs"):
            rec["open_dialogs"] = res["open_dialogs"]
        if res.get("context_failed"):
            rec.update(result="no context", summary="The context did not apply (%s did not run); the command was "
                                                    "not run and is tried again next time." % ", ".join(res["context_failed"]))
            self.stats["errors"] += 1
            return rec
        if res.get("dialogs"):
            names = "; ".join(n for n in res.get("dialog_names") or [] if n) or "a dialog"
            rec.update(result="dialog", summary="The command opens a dialog (%s); it was closed with Cancel. Such "
                                                "commands need their dialog driven: not run again by the sweep." % names[:200])
            self.stats["dialogs"] = self.stats.get("dialogs", 0) + 1
        elif not res.get("ok") and "opens a dialog" in (res.get("error") or ""):
            rec.update(result="dialog", summary="The command opened a dialog earlier in this run; not run again.")
            self.stats["dialogs"] = self.stats.get("dialogs", 0) + 1
        elif not res.get("ok"):
            rec.update(result="error", summary=res.get("error", ""))
            self.stats["errors"] += 1
        elif "NOT CONFIRMED" in rec["dorico"]:
            rec.update(result="not run", summary="Dorico did not run the command in this context (selection or "
                                                 "mode).")
            self.stats["not_run"] += 1
        else:
            lines = changed_lines(res)
            rec["diff"] = {m: {"changes": dd["changes"], "lines": compact(dd["lines"], 60)}
                           for m, dd in (res.get("diff") or {}).items() if dd.get("changes")}
            if res.get("dialogs"):
                rec["dialog_closed"] = True
            if not lines:
                rec.update(result="unchanged", summary="The command ran%s; the saved file did not change." % (
                    " in %d ms" % rec["ms"] if "ms" in rec else ""))
                self.stats["unchanged"] += 1
            else:
                rec["result"] = "changed"
                self.stats["changed"] += 1
                if self.describe_now:
                    rec["summary"], rec["surprising"] = self.describe(task, rec, lines)
                    self.stats["surprising"] += bool(rec["surprising"])
        return rec

    def describe(self, task, rec, lines):
        if not self.agent:
            return "", False
        setup, select = self.context(task) if task else (["?=k" + rec.get("context", "?")], [])
        ask = DESCRIBE % {"command": rec["command"], "display": rec["display"] or "-",
                          "context": "%s, mode %s, selection: %s" % (rec["fixture"], setup[0].rsplit("=k", 1)[-1],
                                                                     " ; ".join(select) or "none"),
                          "dorico": rec["dorico"][:200], "changes": "\n".join(lines)[:6000]}
        try:
            text = (self.agent.ask([{"role": "user", "content": ask}]) or "").strip()
        except Exception as e:  # noqa: BLE001 - the record stays; the description can be written later
            self.log("  agent error: %s" % e)
            return "", False
        surprising = False
        keep = []
        for l in text.splitlines():
            if l.strip().upper().startswith("SURPRISING:"):
                surprising = "yes" in l.lower()
            elif l.strip():
                keep.append(l.strip())
        return " ".join(keep)[:600], surprising

    def describe_pending(self, until=None, max_commands=None):
        """Describe the changed results that have no description yet (from any earlier sweep), with the agent.
        Needs no Dorico. The described record is appended to this run's sweep.jsonl (the latest record of a
        command is the one that counts)."""
        tasks = {self.key(dict(t, fixture=t.get("fixture") or self.cat.get("fixture", "F02"))): t
                 for t in self.cat["tasks"]}
        todo = [recs[-1] for recs in self.history().values()
                if recs and recs[-1].get("result") == "changed" and not recs[-1].get("summary")]
        self.log("describe: agent %s; %d changed results without a description" % (self.agent.made_with, len(todo)))
        self.status("running", "describing %d results" % len(todo))
        guard = D.MemoryGuard(self.agent, log=self.log, on_change=lambda p, why: self.status(
            "paused" if p else "running", why))
        n = 0
        with D.stop_on_sigterm():
            try:
                for rec in todo:
                    if os.path.exists(os.path.join(self.out, "STOP")) or (max_commands and n >= max_commands) or \
                            (until and dt.datetime.now() > until):
                        break
                    if not guard.wait(lambda: os.path.exists(os.path.join(self.out, "STOP"))):
                        break
                    lines = []
                    for m, dd in (rec.get("diff") or {}).items():
                        lines.append("%s: %d changes" % (m, dd["changes"]))
                        lines += ["  " + l[:240] for l in dd.get("lines", [])[:40]]
                    rec = dict(rec, time_described=time.strftime("%Y-%m-%d %H:%M"), agent=self.agent.made_with)
                    rec["summary"], rec["surprising"] = self.describe(tasks.get(rec["key"]), rec, lines)
                    if not rec["summary"]:
                        continue
                    self._record(rec)
                    n += 1
                    self.stats["changed"] += 1
                    self.stats["surprising"] += bool(rec["surprising"])
                    self.log("%s @%s: %s" % (rec["command"], rec.get("context"), rec["summary"][:160]))
                    self.status("running", "%d of %d described" % (n, len(todo)))
            except (KeyboardInterrupt, SystemExit):
                pass
            finally:
                self.agent.unload()
                self.report(finished="described %d" % n)
                self.status("finished", "described %d of %d results" % (n, len(todo)))
        return n

    # -- the run
    def run(self, until=None, max_commands=None, guard=None):
        live = X.LiveDiscovery(self.agent, self.lab, [], self.out, keep_awake=self.keep_awake, log=self._print)
        live.log, live.status = self.log, self.status           # waiting and memory, as in discover live
        live.guard = guard or D.MemoryGuard(self.agent, log=self.log, on_change=lambda p, why: self.status(
            "paused" if p else "running", why))
        self.guard = live.guard

        def stop():
            if os.path.exists(os.path.join(self.out, "STOP")):
                return "STOP file"
            if until and dt.datetime.now() > until - dt.timedelta(minutes=3):
                return "time is up"
            if max_commands and self.stats["commands"] >= max_commands:
                return "%d commands done" % max_commands
            return None
        todo, skipped = self.todo()
        self.log("start: agent %s; catalogue %d commands: %d to run, %s" % (
            self.agent.made_with if self.agent else "none", len(self.cat["tasks"]), len(todo),
            ", ".join("%d %s" % (v, k) for k, v in skipped.items() if v) or "none skipped"))
        self.status("running", "%d commands to run" % len(todo))
        self.report()
        if self.open_report:
            D.open_in_browser(os.path.join(self.out, "report.html"))
        why = None
        awake = live._keep_awake() if todo else None
        session = None
        with D.stop_on_sigterm():
            try:
                if todo:
                    self.log("checking Dorico ...")
                    self.log("Dorico: %s" % self.lab.ensure_dorico())
                    self.lab.commands()
                    if self.fast:                     # one reservation for the whole run: the copies stay open
                        try:
                            session = self.lab.hs.session("discover sweep (%d commands)" % len(todo), save=False)
                            session.__enter__()
                        except Exception as e:  # noqa: BLE001 - BusyError: wait like for any other reservation
                            session = None
                            self.log("not reserved yet (%s); each experiment waits for Dorico" % e)
                self.progress = {"done": 0, "total": len(todo), "started": time.time()}
                for i, t in enumerate(todo):
                    if stop() or not live.wait_for_dorico(stop):
                        break
                    self.now = "%s @%s" % (t["command"], t.get("context", "all"))
                    self.status("running", "%d of %d commands" % (i, len(todo)))
                    self.stats["commands"] += 1
                    try:
                        rec = self.one(t)
                    except X.Unavailable as e:     # once more after waiting: a dialog, a pause, Dorico behind
                        self.log("  %s; waiting, then once more" % e)
                        self.benches.clear()
                        if not live.wait_for_dorico(stop):
                            break
                        time.sleep(30)
                        rec = self.one(t)
                    self._record(rec)
                    self._remember(rec)
                    self.now = None
                    self.progress["done"] = i + 1
                    self.log("%s @%s: %s%s" % (t["command"], rec["context"], rec["result"],
                                               (" - " + rec["summary"][:160]) if rec.get("summary") else ""))
                    self.report()
                    self.status("running", "%d of %d commands" % (i + 1, len(todo)))
                    if rec["result"] == "crashed":
                        self.log("Dorico crashed: starting it again")
                        self.log("Dorico: %s" % self.lab.ensure_dorico())
                        self.benches.clear()
                else:
                    if self.only:
                        why = "done: the commands chosen with --only were run now or before"
                    elif todo or skipped["done"]:
                        why = ("catalogue done: every command was run now or before; review the report, then extend "
                               "the catalogue (contexts, parameters)")
                    if why:
                        self.log(why)
            except (KeyboardInterrupt, SystemExit):
                why = "stopped (interrupted)"
            except X.Unavailable as e:
                self.failed = str(e)
                self.log("FAILED: %s" % e)
            except Exception as e:  # noqa: BLE001
                import traceback
                self.failed = "%s: %s" % (type(e).__name__, e)
                self.log("FAILED (bug in dorico-bridge, please report): %s\n%s" % (self.failed, traceback.format_exc()))
            finally:
                why = why or (self.failed and "failed: " + self.failed) or stop() or "done"
                for b in self.benches.values():
                    try:
                        b.close()
                    except Exception:  # noqa: BLE001
                        pass
                if session is not None:
                    try:
                        session.__exit__(None, None, None)
                    except Exception:  # noqa: BLE001
                        pass
                if awake:
                    awake.terminate()
                if self.agent:
                    self.agent.unload()
                self.report(finished=why)
                self.status("failed" if self.failed else "finished", why)
                self.log("end (%s): %s" % (why, self.stats))
        return self.stats

    def _record(self, rec):
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with open(os.path.join(self.out, "sweep.jsonl"), "a", encoding="utf-8") as f:
            f.write(line)
        if self.share:                    # this computer's own subfolder, also for results measured on another
            d = os.path.join(self.share, this_host() or "host")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "sweep.jsonl"), "a", encoding="utf-8") as f:
                f.write(line)

    def report(self, finished=None):
        write_sweep_report(self.out, self.stats, finished, self.share, note=None if finished else self._note,
                           live=None if finished else self.live_info())


ORDER = {"crashed": 0, "changed": 1, "dialog": 2, "error": 3, "unchanged": 4, "not run": 5}


def this_host():
    return os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", "")


def live_block(live):
    """The top of a report while the run goes on: now, progress, the last results (newest first)."""
    if not live:
        return []
    md = []
    p = live.get("progress")
    if live.get("now") or p:
        line = "**Now:** %s" % (live.get("now") or "between commands")
        if p:
            line += " · %d of %d done (%d %%)" % (p["done"], p["total"], 100 * p["done"] // max(p["total"], 1))
            if p.get("left_min") is not None:
                line += ", about %s left" % fmt_minutes(p["left_min"])
        md += [line, ""]
    if live.get("recent"):
        md += ["**Last results** (newest first):", ""]
        for r in live["recent"]:
            md.append("- %s `%s`: **%s**%s%s" % (r["t"], r["what"], r["result"],
                                                 " (%d ms)" % r["ms"] if r.get("ms") is not None else "",
                                                 " - " + r["detail"] if r.get("detail") else ""))
        md.append("")
    return md


def fmt_minutes(m):
    return "%d min" % m if m < 60 else "%d h %02d min" % (m // 60, m % 60)


def read_records(path):
    """The records of a sweep.jsonl, skipping lines that are not a whole record: a file on a network volume that
    another computer is appending to can show a torn line or a run of NUL bytes until the write arrives."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for l in f:
            l = l.strip().strip("\x00")
            if not l:
                continue
            try:
                x = json.loads(l)
            except ValueError:
                continue
            if isinstance(x, dict) and "key" in x:
                yield x


def write_sweep_report(out, stats=None, finished=None, share=None, note=None, live=None):
    recs = {}
    for r in [out] + ([share] if share else []):
        for dp, _, fs in os.walk(r):
            if "sweep.jsonl" in fs:
                for x in read_records(os.path.join(dp, "sweep.jsonl")):
                    recs[x["key"]] = x                            # the latest record of each command
    md = ["# Dorico commands: what they change in the file", "",
          "%s · %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), "finished (%s)" % finished if finished else (note or "running")), ""]
    md += live_block(live)
    if stats:
        md += ["Commands %(commands)d · changed the file %(changed)d · ran without changing it %(unchanged)d · "
               "did not run in the context %(not_run)d · opened a dialog %(dialogs)d · crashed Dorico %(crashed)d · "
               "errors %(errors)d · flagged surprising %(surprising)d" % dict({"dialogs": 0}, **stats), ""]
    md += ["Descriptions are written by the agent from the changed records: read the records before using a "
           "description. Commands that did not run need another context (selection, mode, parameters).", ""]
    by_area = {}
    for r in recs.values():
        by_area.setdefault(r.get("area", "?"), []).append(r)
    for area in sorted(by_area):
        rows = sorted(by_area[area], key=lambda r: (ORDER.get(r["result"], 9), r["command"]))
        counts = {}
        for r in rows:
            counts[r["result"]] = counts.get(r["result"], 0) + 1
        md += ["## %s (%s)" % (area, ", ".join("%d %s" % (v, k) for k, v in sorted(counts.items()))), ""]
        for r in rows:
            flag = " ⚠ surprising" if r.get("surprising") else ""
            md.append("- **%s** @%s: %s%s%s" % (r["command"], r.get("context", ""), r["result"], flag,
                                              (" - " + r["summary"]) if r.get("summary") and r["result"] != "not run" else ""))
            for m, dd in (r.get("diff") or {}).items():
                md.append("  - %s: %d changes" % (m, dd["changes"]))
                md += ["    - `%s`" % l[:220] for l in dd.get("lines", [])[:8]]
            for dl in r.get("open_dialogs") or []:
                md.append("  - Dorico asked on opening: %s → %s" % (dl.get("text", "")[:120], dl.get("pressed")))
        md.append("")
    text = "\n".join(md) + "\n"
    html = D.md_to_html(text, "Dorico commands", refresh=None if finished else 15)
    for name, body in (("report.md", text), ("report.html", html)):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(body)
    try:
        from . import dashboard as DB
        DB.publish_discover_report("sweep", share=share, stats=stats, finished=finished, note=note)
    except Exception:
        pass
    return os.path.join(out, "report.md")


_BOILER = re.compile(r"/context/|/propertyType = |/eventID = |/blockInstanceID = |/streamID = |/position = 0|"
                     r"/duration = 0|/propertyTable/entries = |/secondaryEndOffset = |/hideEmptyStaveOverrides = |"
                     r"automationStreamTable/entries = \(empty\)")


def _weight(kind):
    """What says most about a change first: changed values, then added values, then the rest."""
    if _BOILER.search(kind):
        return 3
    return 0 if kind.startswith("~") else 1 if "/value" in kind or kind.startswith("+") else 2


def _mode_cell(command):
    """Write / Engrave only (dorico_bridge.modes, docs/command-modes-6.2.md), empty when it works in both or untested."""
    from . import modes
    return {"engrave": "Engrave only", "write": "Write only"}.get(modes.mode_of(command) or "", "")


def commands_doc(paths, title="Dorico commands: what they write"):
    """A Markdown catalogue from sweep.jsonl files: every command with its context and result, and for those
    that changed the file the kinds of records changed (ids replaced by *, the same change counted once)."""
    recs = {}
    for p in paths:
        for x in read_records(p):
            recs[x["key"]] = x
    if not recs:
        return "# %s\n\nNo results.\n" % title
    counts = {}
    for r in recs.values():
        counts[r["result"]] = counts.get(r["result"], 0) + 1
    md = ["# " + title, "",
          "%d commands: %s. Generated by `dorico_bridge.sweep.commands_doc` from `discover sweep` results; each "
          "command ran once, on a fresh copy of the fixture saved by Dorico first, in the context shown "
          "(`all`: everything selected; `notes`: all notes and chords; `engrave`: Engrave mode, everything "
          "selected; `none`: nothing selected; `setup`: Setup mode). \"changed\" lists the kinds of records "
          "that differ between Dorico's saves before and after the command (`+` added, `-` removed, `~` changed; "
          "`(xN)`: on N objects). \"unchanged\" means Dorico ran the command and saved, and nothing but the save "
          "date changed; \"not run\" means Dorico did not run it in that context." % (
              len(recs), ", ".join("%d %s" % (v, k) for k, v in sorted(counts.items()))),
          "", "\"Mode\": the command does something only in that window mode (`dorico_bridge.modes`, "
          "[command-modes-6.2.md](command-modes-6.2.md)); switch first with `Window.SwitchMode`.", ""]
    by_area = {}
    for r in recs.values():
        by_area.setdefault(r.get("area", "?"), []).append(r)
    for area in sorted(by_area):
        md += ["## " + area, "", "| Command | Context | Result | Mode | What changed in the file |", "|---|---|---|---|---|"]
        for r in sorted(by_area[area], key=lambda r: (ORDER.get(r["result"], 9), r["command"])):
            what = []
            for m, dd in (r.get("diff") or {}).items():
                kinds = [k for k in compact([l for l in dd.get("lines", []) if not l.startswith("...")], 200)
                         if not k.startswith("...")]
                kinds = sorted(kinds, key=_weight)[:4]
                what.append("%s, %d records: %s" % (m, dd["changes"], "; ".join(
                    "`%s`" % k.replace("|", "\\|")[:150] for k in kinds)))
            if r["result"] == "crashed":
                what.append("Dorico quit")
            if "ms" in r:
                what.append("ran in %d ms" % r["ms"])
            md.append("| `%s` | %s | %s | %s | %s |" % (r["command"], r.get("context", ""), r["result"],
                                                         _mode_cell(r["command"]), "<br>".join(what)))
        md.append("")
    return "\n".join(md) + "\n"
