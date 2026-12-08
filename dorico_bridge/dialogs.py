"""
discover dialogs: inspect Dorico dialogs' accessibility controls (AXIdentifier, roles, menu options) and,
for safe editing dialogs, ask a local/API agent to propose safe settings, confirm them in Dorico, and
record what changed in the saved file.

Supports `--share` (multi-Mac): reads every share/*/dialogs.jsonl (skipping torn lines on SMB) and
writes only to this computer's subfolder `share/<host>/dialogs.jsonl`.
"""
import datetime as dt
import json
import os
import re
import time

from . import discover as D
from . import experiments as X
from . import knowledge as K
from . import sweep as S

PROPOSE_SETTINGS = """A Dorico dialog was inspected in Dorico %(dorico)s.

Dialog id: %(id)s (title: %(title)s)
Context: %(context)s
Controls (AXIdentifier, role, title, current value, enabled, options):
%(controls)s

Propose up to 2 small, safe test configurations to see what this dialog writes into the .dorico file when confirmed with OK.
Reply with JSON ONLY (no prose outside JSON), as a list of objects:
[{"label": "short description", "settings": [["control_id", value], ...]}]
Rules:
- Use only enabled controls from the list above (with valid option titles for AXMenuButton, booleans for AXCheckBox/AXRadioButton, or short strings/numbers for text/spin fields).
- If no safe probe is obvious, return []."""

DESCRIBE_DIALOG = """A Dorico dialog probe was applied and confirmed in Dorico.

Dialog: %(id)s (%(title)s)
Probe: %(label)s (settings: %(settings)s)
Commands logged: %(commands)s

What changed in the saved file (records of score.dtn and scorelibrary.dtn):
%(changes)s

In one to three plain sentences, say what those dialog settings wrote in the file."""


def default_dialog_catalogue():
    """The dialog catalogue shipped with dorico-bridge."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sweep-dialogs.json")


def load_dialog_catalogue(path):
    with open(path, encoding="utf-8") as f:
        cat = json.load(f)
    if not isinstance(cat.get("dialogs"), list):
        raise ValueError("%s: no dialogs" % path)
    return cat


def _strip_json(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    m = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    m2 = re.search(r"\[.*\]", text, re.S)
    if m2:
        return json.loads(m2.group(0))
    return json.loads(text)


def read_dialog_records(path):
    """Read dialogs.jsonl safely, skipping torn or NUL-padded lines on shared volumes."""
    with open(path, encoding="utf-8", errors="replace") as f:
        for l in f:
            l = l.strip().strip("\x00")
            if not l:
                continue
            try:
                x = json.loads(l)
            except ValueError:
                continue
            if isinstance(x, dict) and "id" in x:
                yield x


class DialogSweep:
    def __init__(self, agent, lab, catalogue, out, share=None, log=None, status=None,
                 keep_awake=False, only=None, inspect_only=False, knowledge_dir=None):
        self.agent, self.lab, self.cat, self.out, self.share = agent, lab, catalogue, out, share
        self.inspect_only = inspect_only
        self.only = [a.strip() for a in only.split(",")] if isinstance(only, str) else only
        self._print, self.status_path, self.keep_awake = log, status, keep_awake
        self.benches = {}
        self.cmd_cat = S.load_catalogue(S.default_catalogue())
        self.knowledge = K.Knowledge(knowledge_dir or K.DEFAULT_DIR)
        self.stats = dict(dialogs=0, inspected=0, probed=0, changed=0, not_run=0, errors=0)
        self.failed = None
        self.now = None
        self.recent = []
        self.progress = None
        self._note = ""
        os.makedirs(out, exist_ok=True)

    def log(self, *a):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
        with open(os.path.join(self.out, "dialogs.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self._print:
            self._print(line)

    def live_info(self):
        """Progress, current dialog, and recent results for the macOS menu bar and live report."""
        info = {"now": self.now or "", "recent": self.recent[:10]}
        p = self.progress
        if p and p["total"]:
            left = None
            if p["done"]:
                left = round((time.time() - p["started"]) / p["done"] * (p["total"] - p["done"]) / 60)
            info["progress"] = {"done": p["done"], "total": p["total"], "left_min": left}
        return info

    def _remember(self, rec):
        detail = "%d controls" % len(rec.get("controls") or [])
        if rec.get("probes"):
            detail += ", %d probe(s)" % len(rec["probes"])
        self.recent.insert(0, {"t": time.strftime("%H:%M:%S"), "what": rec["id"],
                               "result": rec["result"], "detail": detail[:90]})
        del self.recent[10:]

    def status(self, state, note=""):
        self._note = "%s%s" % (state, ": " + note if note else "")
        if self.status_path:
            st = dict(self.stats, questions=self.stats["dialogs"], experiments=self.stats["probed"],
                      confirmed=self.stats["changed"], refuted=0, inconclusive=self.stats["not_run"],
                      unfinished=0, tries=self.stats["dialogs"], holds=self.stats["inspected"])
            D.write_status(dict({"state": state, "pid": os.getpid(), "out": os.path.abspath(self.out),
                                 "mode": "dialogs", "agent": self.agent.made_with if self.agent else "",
                                 "stats": st, "note": note, "until": ""}, **self.live_info()), self.status_path)

    def history(self):
        seen, hist = set(), {}
        for r in [self.out, D.DISCOVER_DIR] + ([self.share] if self.share else []):
            if not r or not os.path.isdir(r):
                continue
            for dp, _, fs in os.walk(r):
                if "dialogs.jsonl" not in fs or "experiments-work" in dp:
                    continue
                p = os.path.realpath(os.path.join(dp, "dialogs.jsonl"))
                if p in seen:
                    continue
                seen.add(p)
                for rec in read_dialog_records(p):
                    hist.setdefault(rec["id"], []).append(rec)
        return hist

    def todo(self):
        hist = self.history()
        out, skipped = [], {"done": 0, "not in --only": 0}
        for t in self.cat["dialogs"]:
            if self.only and t["id"] not in self.only and not any(t["id"].startswith(o) for o in self.only):
                skipped["not in --only"] += 1
            elif any(r.get("result") in ("inspected", "probed") for r in hist.get(t["id"], [])):
                skipped["done"] += 1
            else:
                out.append(dict(t, fixture=t.get("fixture") or self.cat.get("fixture", "F10")))
        return out, skipped

    def _context(self, task):
        ctx_name = task.get("context", "none")
        if ctx_name == "engrave":
            return [S.MODES["engrave"]], []
        if ctx_name == "engrave-notes":
            return [S.MODES["engrave"]], ["Edit.SelectAll"]
        c = (self.cmd_cat.get("contexts") or {}).get(ctx_name) or {}
        setup = [S.MODES[c.get("mode", "write")]] + list(c.get("setup", []))
        select = list(c.get("select", [] if ctx_name == "none" else ["Edit.SelectAll"]))
        return setup, select

    def _bench(self, fixture):
        b = self.benches.get(fixture)
        if b is None:
            b = self.benches[fixture] = self.lab.bench(fixture)
            b.open()
        return b

    def _trigger(self, bench, task):
        setup, select = self._context(task)
        bench.hs.run_each(setup + select, wait=4)
        ok, text = bench._save()
        if not ok:
            return None, "could not save before trigger: %s" % text
        before = bench._snap("before")
        if task.get("menu"):
            res = bench.hs.inspect_dialog(task["menu"], task["title"])
            return (before, res), None
        # Trigger via Remote Control command directly (non-blocking) then inspect open dialog
        cmd = task["command"]
        try:
            bench.hs.remote([{"command": cmd}], timeout=20)
        except Exception as e:  # noqa: BLE001 - Remote Control may answer/close while dialog is open
            self.log("  remote trigger note (%s): %s" % (cmd, e))
        res = bench.hs.inspect_open_dialog(wait_seconds=5, close="Cancel")
        return (before, res), None

    def _run_probe(self, bench, task, before, probe):
        label = probe.get("label", "probe")
        settings = probe.get("settings") or []
        setup, select = self._context(task)
        bench.hs.run_each(setup + select, wait=4)
        if task.get("menu"):
            drv = bench.hs.dialog(task["menu"], task["title"], settings, confirm="OK", timeout=60)
        else:
            try:
                bench.hs.remote([{"command": task["command"]}], timeout=20)
            except Exception:  # noqa: BLE001
                pass
            drv = bench.hs.drive_open_dialog(settings, confirm="OK", timeout=60)
        entry = {"label": label, "settings": settings, "ok": bool(drv and drv.get("ok")),
                 "commands": (drv or {}).get("commands") or [], "error": (drv or {}).get("error", "")}
        if entry["ok"]:
            ok2, _ = bench._save()
            after = bench._snap("after")
            diff_res = X.two_member_diff(before, after) if ok2 else {}
            lines = S.changed_lines({"diff": diff_res})
            entry["diff"] = {m: {"changes": dd["changes"], "lines": S.compact(dd["lines"], 60)}
                             for m, dd in (diff_res or {}).items() if dd.get("changes")}
            if lines and self.agent:
                ask = DESCRIBE_DIALOG % {
                    "id": task["id"], "title": task["title"], "label": label,
                    "settings": json.dumps(settings, ensure_ascii=False),
                    "commands": ", ".join(entry["commands"]) or "(none)",
                    "changes": "\n".join(lines)[:6000],
                }
                try:
                    entry["summary"] = (self.agent.ask([{"role": "user", "content": ask}]) or "").strip()[:600]
                except Exception as e:  # noqa: BLE001
                    entry["summary"] = "agent error: %s" % e
            # Restore clean state
            bench.hs.run_each(["Edit.Undo"], wait=3)
            bench._save()
            if not bench.clean():
                bench.open()
        return entry

    def one(self, task):
        rec = {
            "id": task["id"], "title": task["title"], "fixture": task["fixture"],
            "context": task.get("context", "none"), "mode": task.get("mode", "inspect"),
            "host": S.this_host(), "agent": self.agent.made_with if self.agent else "",
            "time": time.strftime("%Y-%m-%d %H:%M"),
        }
        bench = self._bench(task["fixture"])
        trig, err = self._trigger(bench, task)
        if err:
            rec.update(result="error", error=err)
            self.stats["errors"] += 1
            return rec
        before, inspected = trig
        if not inspected or not inspected.get("ok"):
            rec.update(result="not_run", error=(inspected or {}).get("error", "dialog did not open"))
            self.stats["not_run"] += 1
            return rec

        stored = self.knowledge.store_dialog(task["id"], inspected)
        rec["controls"] = stored["controls"]
        rec["labels"] = stored["labels"]
        rec["result"] = "inspected"
        self.stats["inspected"] += 1

        if task.get("mode") == "probe" and not self.inspect_only and self.agent:
            ctrl_txt = json.dumps(stored["controls"], ensure_ascii=False)[:6000]
            ask = PROPOSE_SETTINGS % {
                "dorico": self.knowledge.version or "6.x",
                "id": task["id"], "title": stored.get("title") or task["title"],
                "context": task.get("context", "none"), "controls": ctrl_txt,
            }
            probes = []
            try:
                proposals = _strip_json(self.agent.ask([{"role": "user", "content": ask}]))
                if isinstance(proposals, list):
                    for p in proposals[:2]:
                        if isinstance(p, dict) and p.get("settings"):
                            pr = self._run_probe(bench, task, before, p)
                            probes.append(pr)
                            self.stats["probed"] += 1
                            if pr.get("diff"):
                                self.stats["changed"] += 1
            except Exception as e:  # noqa: BLE001
                rec["probe_error"] = str(e)
            if probes:
                rec["probes"] = probes
                rec["result"] = "probed"
        return rec

    def _record(self, rec):
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with open(os.path.join(self.out, "dialogs.jsonl"), "a", encoding="utf-8") as f:
            f.write(line)
        if self.share:
            d = os.path.join(self.share, S.this_host() or "host")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "dialogs.jsonl"), "a", encoding="utf-8") as f:
                f.write(line)

    def report(self, finished=None):
        write_dialog_report(self.out, self.stats, finished, self.share,
                            live=None if finished else self.live_info())

    def run(self, until=None, max_dialogs=None):
        todo, skipped = self.todo()
        self.log("dialog sweep: %d to inspect (%s)%s" % (
            len(todo), ", ".join("%d %s" % (v, k) for k, v in skipped.items() if v) or "fresh",
            "; share " + self.share if self.share else ""))
        guard = D.MemoryGuard(self.agent, log=self.log,
                              on_change=lambda p, why: self.status("paused" if p else "running", why)) if self.agent else None
        live_disc = X.LiveDiscovery(self.agent, self.lab, [], self.out, keep_awake=self.keep_awake, log=self._print)
        live_disc.guard = guard or D.MemoryGuard(self.agent, log=self.log)
        awake = live_disc._keep_awake() if todo else None
        session = None
        stop = lambda: ("stopped by STOP file" if os.path.exists(os.path.join(self.out, "STOP")) else  # noqa: E731
                        "until reached" if until and dt.datetime.now() > until else
                        "max dialogs reached" if max_dialogs and self.stats["dialogs"] >= max_dialogs else None)
        with D.stop_on_sigterm():
            try:
                if todo:
                    self.lab.ensure_dorico()
                    try:
                        session = self.lab.hs.session("discover dialogs (%d)" % len(todo), save=False)
                        session.__enter__()
                    except Exception:  # noqa: BLE001
                        session = None
                self.progress = {"done": 0, "total": len(todo), "started": time.time()}
                for i, t in enumerate(todo):
                    if stop() or not live_disc.wait_for_dorico(lambda: bool(stop())):
                        break
                    self.now = t["id"]
                    self.status("running", "%d of %d dialogs" % (i, len(todo)))
                    self.stats["dialogs"] += 1
                    rec = self.one(t)
                    self._record(rec)
                    self._remember(rec)
                    self.now = None
                    self.progress["done"] = i + 1
                    self.log("%s: %s (%d controls)" % (t["id"], rec["result"], len(rec.get("controls") or [])))
                    self.report()
                    self.status("running", "%d of %d dialogs" % (i + 1, len(todo)))
            except Exception as e:  # noqa: BLE001
                self.failed = "%s: %s" % (type(e).__name__, e)
                self.log("FAILED: %s" % self.failed)
            finally:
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
                    try:
                        awake.wait(timeout=2)
                    except Exception:  # noqa: BLE001
                        pass
                if self.agent:
                    self.agent.unload()
                self.report(finished=self.failed or stop() or "done")
                self.status("failed" if self.failed else "finished", self.failed or "done")
        return self.stats


def write_dialog_report(out, stats=None, finished=None, share=None, live=None):
    recs = {}
    for r in [out] + ([share] if share else []):
        if not r or not os.path.isdir(r):
            continue
        for dp, _, fs in os.walk(r):
            if "dialogs.jsonl" in fs:
                for x in read_dialog_records(os.path.join(dp, "dialogs.jsonl")):
                    recs[x["id"]] = x
    md = ["# Dorico dialogs: controls and file changes", ""]
    if live:
        md += S.live_block(live)
    if finished:
        md.append("Finished (%s): %s" % (finished, json.dumps(stats or {})))
        md.append("")
    for did in sorted(recs):
        r = recs[did]
        ctrls = r.get("controls") or []
        md.append("## %s (`%s`) — %s (%d controls)" % (r.get("title") or did, did, r.get("result"), len(ctrls)))
        if r.get("error"):
            md.append("- Error: %s" % r["error"])
        for c in ctrls[:20]:
            opts = (" options=%s" % c["options"]) if c.get("options") else ""
            md.append("- `%s` (%s) title=%r value=%r%s" % (c.get("id"), c.get("role"), c.get("title"), c.get("value"), opts))
        if len(ctrls) > 20:
            md.append("- ... %d more controls" % (len(ctrls) - 20))
        for pr in r.get("probes") or []:
            md.append("- Probe **%s**: `%s` -> %s" % (
                pr.get("label"), json.dumps(pr.get("settings"), ensure_ascii=False),
                pr.get("summary") or pr.get("error") or "done"))
        md.append("")
    text = "\n".join(md) + "\n"
    html = D.md_to_html(text, "Dorico dialogs", refresh=None if finished else 15)
    for name, body in (("report.md", text), ("report.html", html)):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write(body)
    return os.path.join(out, "report.md")
