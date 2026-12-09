"""
Options atlas: every engraving, layout and notation option, set to each of a few values through the Remote
Control API, with a PDF of the result, so that later steps (image diff, summaries) can say what each option does.

Several computers share one queue in a shared folder and can stop and start at any time:

    ATLAS/queue/<phase>.jsonl            trials (written once by `atlas queue`)
    ATLAS/results/<host>/<phase>.jsonl   one record per trial; each computer writes only its own folder
    ATLAS/leases/<hash>                  "this computer is on it" (taken over after LEASE_MIN minutes)
    ATLAS/heartbeat/<host>.json          what each computer did last
    ATLAS/pdf/<host>/<hash>.pdf          the exported layout after the change (and <fixture>-baseline.pdf)
    ATLAS/stop/<host>                    present: that computer stops after its current trial

A trial is done when any computer has a record for its key. One computer walks the queue from the start, the
other from the end (--from-end), so they rarely meet; a lease covers the rest.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from fractions import Fraction

from . import discover as D
from .sweep import read_records

LEASE_MIN = 20
REOPEN_EVERY = 200
NOT_APPLIED_STOP = 3
OPEN_ANSWERS = [{"text": "factory playback template", "button": "Use Auto Playback Template"}]


class OpenFailed(RuntimeError):
    """A fixture could not be opened (a dialog without an answer): stop the run, record nothing."""        # 'not applied' in a row: stop and keep none of them          # trials on one copy before a fresh copy
KINDS = {"engraving": "kEngraving", "layout": "kLayout", "notation": "kNotation"}
SKIPPED_TYPES = ("EntityID", "kPositionOnStave", "kPun", "kIntervalDegree", "kOptionalValue")
# Setting customPlayerOrder through SetOptions crashes Dorico 6.2.40.
SKIPPED_PATHS = {"customPlayerOrder"}


def host():
    return (os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", "")) or "host"


def key_hash(key):
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ values to try and how to write them

def _num(s):
    try:
        return Fraction(str(s).strip())
    except (ValueError, ZeroDivisionError):
        return None


def _rat(f):
    f = Fraction(f)
    return str(f.numerator) if f.denominator == 1 else "%d/%d" % (f.numerator, f.denominator)


def trial_values(opt):
    """A few values worth trying for one option from getoptions: every other enum value, the other bool,
    half and double of a number (1 and 1/2 for zero), a sample string. [] = not tried (entity ids and the like)."""
    t, cur = opt.get("valueType", ""), str(opt.get("currentValue", ""))
    if opt.get("path") in SKIPPED_PATHS or any(s in t for s in SKIPPED_TYPES):
        return []
    if t == "kEnum":
        return [v for v in opt.get("enumValues", []) if v != cur]
    if t == "kBool":
        return ["false" if cur == "true" else "true"]
    if t == "kString":
        return ["Atlas" if cur != "Atlas" else "Atlas 2"]
    x = _num(cur)
    if x is None:
        return []
    if t in ("kInt", "kInt32", "kUint8_t"):
        vals = [1, 5] if x == 0 else [int(x) // 2, int(x) * 2]
        if t == "kUint8_t":
            vals = [min(v, 255) for v in vals]
        return [str(v) for v in dict.fromkeys(vals) if v != int(x)]
    if t == "kDouble":
        vals = [Fraction(1), Fraction(1, 2)] if x == 0 else [x / 2, x * 2]
        return ["%g" % float(v) for v in vals]
    vals = [Fraction(1), Fraction(1, 2)] if x == 0 else [x / 2, x * 2]       # stave units, rationals
    return [_rat(v) for v in vals]


def encode(value_type, value):
    """A value as Dorico's command parameter syntax wants it (checked on 6.2: bool, int, string for enums,
    stave units, rationals and strings)."""
    if value_type == "kBool":
        return "{bool: %s}" % value
    if value_type in ("kInt", "kInt32", "kUint8_t"):
        return "{int: %s}" % value
    if value_type == "kDouble":
        return "{double: %s}" % value
    return '{string: "%s"}' % str(value).replace('"', '\\"')


def set_command(kind, path, value_type, value, score_id, layout_id=0, flow_id=0):
    d = 'Dictionary=list: {string: "%s"}\\, %s' % (path, encode(value_type, value))
    if kind == "engraving":
        return "Engrave.SetEngravingOptions?%s&OpenScoreID=%s" % (d, score_id)
    if kind == "layout":
        return "Project.Layout.SetOptions?%s&LayoutIDArray=list: {int: %s}&OpenScoreID=%s" % (d, layout_id, score_id)
    if kind == "notation":
        return "Project.Flow.SetNotationOptions?FlowIDArray=%s&%s&OpenScoreID=%s" % (flow_id, d, score_id)
    raise ValueError(kind)


def same(value_type, a, b):
    if str(a) == str(b):
        return True
    if value_type not in ("kEnum", "kBool", "kString"):
        x, y = _num(a), _num(b)
        if x is not None and y is not None:
            return abs(float(x) - float(y)) < 1e-6
    return False


# ------------------------------------------------------------------ the queue

def make_queue(api_dir, fixtures, out_dir):
    """Trials from the getoptions dumps in api_dir (engraving.json, layout.json, notation.json), each on every
    fixture (a name in dorico-file-format's fixtures or in ATLAS/fixtures).
    Returns {phase: (trials, skipped options)}."""
    os.makedirs(out_dir, exist_ok=True)
    made = {}
    for kind in KINDS:
        p = os.path.join(api_dir, kind + ".json")
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            opts = json.load(f).get("options", [])
        fixture_list = [fixtures] if isinstance(fixtures, str) else list(fixtures)
        opt_vals = [(o, trial_values(o)) for o in opts]
        skipped = sum(1 for _, vals in opt_vals if not vals)
        rows = []
        for fixture in fixture_list:
            for o, vals in opt_vals:
                for v in vals:
                    rows.append({"key": "%s|%s|%s|%s" % (kind, o["path"], v, fixture), "kind": kind, "path": o["path"],
                                 "valueType": o["valueType"], "value": v, "fixture": fixture})
        phase = "options-" + kind
        with open(os.path.join(out_dir, phase + ".jsonl"), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        made[phase] = (len(rows), skipped)
    return made


def load_queue(atlas, phases=None):
    q = []
    qd = os.path.join(atlas, "queue")
    for name in sorted(os.listdir(qd)) if os.path.isdir(qd) else []:
        phase = name[:-6]
        if name.endswith(".jsonl") and not name.startswith(".") and (not phases or phase in phases):
            q += [dict(r, phase=phase) for r in read_records(os.path.join(qd, name))]
    return q


LOCAL_DIR = os.path.expanduser("~/.dorico-bridge/atlas-local")   # this computer's own copy of its records


def records(path, tries=3, wait=2.0):
    """The records of a results file, or None if it cannot be read: a file on a network volume can stay locked
    ("Resource temporarily unavailable") after a lost connection until the server lets go of it."""
    for i in range(tries):
        try:
            return list(read_records(path))
        except OSError:
            if i + 1 < tries:
                time.sleep(wait)
    return None


def done_keys(atlas, local=None, unreadable=None):
    """Keys with a record in any computer's results (and in this computer's local copy). Files that cannot be
    read are skipped and listed in `unreadable`."""
    keys = set()
    dirs = [os.path.join(atlas, "results")] + ([local] if local else [])
    for rd in dirs:
        for dp, _, fs in os.walk(rd):
            for f in fs:
                if f.endswith(".jsonl") and not f.startswith("."):
                    recs = records(os.path.join(dp, f))
                    if recs is None:
                        if unreadable is not None:
                            unreadable.append(os.path.join(dp, f))
                        continue
                    keys |= {r["key"] for r in recs}
    return keys


class Lease:
    def __init__(self, atlas, me, minutes=LEASE_MIN):
        self.dir, self.me, self.ttl = os.path.join(atlas, "leases"), me, minutes * 60
        os.makedirs(self.dir, exist_ok=True)

    def take(self, key):
        """True if this computer may do the trial. A lease that cannot be read or written (the share not
        answering) does not stop the run: the trial goes on without it."""
        p = os.path.join(self.dir, key_hash(key))
        try:
            with open(p, encoding="utf-8") as f:
                who = f.read().strip()
            if who != self.me and time.time() - os.path.getmtime(p) < self.ttl:
                return False
        except OSError:
            pass
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.me)
        except OSError:
            pass
        return True

    def drop(self, key):
        try:
            os.remove(os.path.join(self.dir, key_hash(key)))
        except OSError:
            pass


# ------------------------------------------------------------------ the runner

class Runner:
    """dorico: an object with open(mac_path), close_all(discard=True), remote(requests) (live.Hammerspoon)."""

    def __init__(self, dorico, atlas, fixtures, work, me=None, log=print, log_file=None, version="",
                 local=None, report_dir=None, open_report=False, keep_awake=False):
        self.d, self.atlas, self.fixtures, self.work = dorico, atlas, fixtures, work
        self.me, self.log, self.version = me or host(), log, version
        self.local = local
        if local:
            os.makedirs(local, exist_ok=True)
        self.suffix = ""                    # set when this computer's results file on the share cannot be written
        self.log_file, self.report_dir, self.open_report = log_file, report_dir, open_report
        self.keep_awake = keep_awake
        self.lease = Lease(atlas, self.me)
        self.open_fixture, self.score_id, self.on_copy = None, None, 0
        self.held = []
        self.recent = []
        for d in ("results", "pdf", "heartbeat"):
            os.makedirs(os.path.join(atlas, d, self.me) if d != "heartbeat" else os.path.join(atlas, d), exist_ok=True)
        os.makedirs(work, exist_ok=True)
        if report_dir:
            os.makedirs(report_dir, exist_ok=True)

    # Dorico's log (on the Mac it is a local file)
    def _mark(self):
        try:
            return os.path.getsize(self.log_file) if self.log_file else 0
        except OSError:
            return 0

    def _since(self, mark):
        if not self.log_file:
            return ""
        try:
            with open(self.log_file, "rb") as f:
                f.seek(mark)
                return f.read().decode("utf-8", "replace")
        except OSError:
            return ""

    def options(self, kind):
        req = {"message": "getoptions", "optionsType": KINDS[kind]}
        if kind == "layout":
            req["layoutID"] = 0
        if kind == "notation":
            req["flowID"] = 0
        r = {}
        for _ in range(4):                  # right after a command Dorico may still send something else first
            r = self.d.remote([req])[0] or {}
            if r.get("message") == "optionslist":
                break
            time.sleep(0.2)
        if r.get("openScoreID") is not None:
            self.score_id = r["openScoreID"]
        return {o["path"]: o for o in r.get("options", [])}

    def export(self, dest, wait=30):
        # a PDF left from an interrupted run makes Dorico ask "One or more output files already exist" and wait
        stem = os.path.splitext(getattr(self, "copy_path", "") or "")[0]
        for old in glob.glob(glob.escape(stem) + " [[]*.pdf") if stem else []:
            try:
                os.remove(old)
            except OSError:
                pass
        mark = self._mark()
        self.d.remote([{"message": "command", "command": "Print.ExportCurrentLayoutAsPDF"}])
        end, text = time.time() + wait, ""
        while time.time() < end:
            text = self._since(mark)
            if "notifyPostCommandExecute: Print.ExportCurrentLayoutAsPDF" in text:
                break
            time.sleep(0.15)
        m = re.findall(r"Exporting PDF to (.+\.pdf)", text)
        if not m or not os.path.exists(m[-1]):
            return None, text
        try:
            shutil.move(m[-1], dest)
        except OSError:
            try:
                os.remove(m[-1])
            except OSError:
                pass
            return None, text
        return dest, text

    def ensure_open(self, fixture):
        if self.open_fixture == fixture and self.on_copy < REOPEN_EVERY:
            return
        self.d.close_all(discard=True)
        src = os.path.join(self.fixtures, fixture)
        if not os.path.exists(src):                                  # chosen for the atlas, on the shared volume
            src = os.path.join(self.atlas, "fixtures", fixture)
        dst = os.path.join(self.work, self.me + "-" + fixture)
        self.copy_path = dst
        shutil.copyfile(src, dst)
        ok, text = self.d.open(dst, OPEN_ANSWERS)
        if not ok or not str(text).startswith("opened"):
            raise OpenFailed("could not open %s: %s" % (fixture, text))
        self.open_fixture, self.on_copy = fixture, 0
        self.options("engraving")                                   # the score's id
        base = os.path.join(self.atlas, "pdf", self.me, os.path.splitext(fixture)[0] + "-baseline.pdf")
        self.export(base)

    def trial(self, t):
        self.ensure_open(t["fixture"])
        self.on_copy += 1
        rec = {"key": t["key"], "phase": t["phase"], "kind": t["kind"], "path": t["path"], "valueType": t["valueType"],
               "value": t["value"], "fixture": t["fixture"], "host": self.me, "dorico": self.version,
               "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        t0, mark = time.time(), self._mark()
        before = self.options(t["kind"]).get(t["path"])
        if not before:
            rec["result"] = "no such option"
            return rec
        rec["before"] = before["currentValue"]
        if same(t["valueType"], before["currentValue"], t["value"]):
            rec["result"] = "already this value"
            return rec
        cmd = set_command(t["kind"], t["path"], t["valueType"], t["value"], self.score_id)
        rec["code"] = (self.d.remote([{"message": "command", "command": cmd}])[0] or {}).get("code")
        now = self.options(t["kind"]).get(t["path"], {}).get("currentValue")
        rec["after"], rec["applied"] = now, same(t["valueType"], now, t["value"])
        if rec["applied"]:
            pdf = os.path.join(self.atlas, "pdf", self.me, key_hash(t["key"]) + ".pdf")
            got, _ = self.export(pdf)
            rec["pdf"] = os.path.relpath(got, self.atlas) if got else None
        back = set_command(t["kind"], t["path"], t["valueType"], before["currentValue"], self.score_id)
        self.d.remote([{"message": "command", "command": back}])
        rec["reverted"] = same(t["valueType"], self.options(t["kind"]).get(t["path"], {}).get("currentValue"),
                               before["currentValue"])
        if not rec["reverted"] and t["valueType"] == "kEnum":
            # some enums read back shifted by one (the note-length options on 6.2): find the value that gives
            # the old reading back instead of opening a fresh copy (35 s on a large fixture)
            for v in before.get("enumValues", []):
                cmd = set_command(t["kind"], t["path"], "kEnum", v, self.score_id)
                self.d.remote([{"message": "command", "command": cmd}])
                if same("kEnum", self.options(t["kind"]).get(t["path"], {}).get("currentValue"),
                        before["currentValue"]):
                    rec["reverted"], rec["reverted_with"] = True, v
                    break
        if not rec["reverted"]:
            self.open_fixture = None                                # a fresh copy for the next trial
        errs = [l for l in self._since(mark).splitlines() if "[error]" in l or "[critical]" in l]
        rec["log_errors"] = errs[:5]
        rec["ms"] = int((time.time() - t0) * 1000)
        rec["result"] = ("set" if rec["applied"] else "not applied") + ("" if rec.get("pdf") or not rec["applied"]
                                                                       else ", no pdf")
        return rec

    def _write(self, rec):
        """Local copy first (never lost), then the share; a share file that cannot be written (locked after a lost
        connection) is left alone and the records go to a new file next to it."""
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        if self.local:
            with open(os.path.join(self.local, rec["phase"] + ".jsonl"), "a", encoding="utf-8") as f:
                f.write(line)
        for _ in range(3):
            p = os.path.join(self.atlas, "results", self.me, rec["phase"] + self.suffix + ".jsonl")
            try:
                with open(p, "a", encoding="utf-8") as f:
                    f.write(line)
                return True
            except OSError as e:
                self.log("cannot write %s (%s); next records go to a new file" % (p, e))
                self.suffix = "." + time.strftime("%Y%m%d-%H%M%S")
                time.sleep(2)
        return False

    def _beat(self, **info):
        try:
            self._beat_write(info)
        except OSError:
            pass

    def _beat_write(self, info):
        _atomic_write(os.path.join(self.atlas, "heartbeat", self.me + ".json"),
                      json.dumps(dict(info, host=self.me, time=time.strftime("%Y-%m-%d %H:%M:%S")), ensure_ascii=False))

    def stop_requested(self):
        return os.path.exists(os.path.join(self.atlas, "stop", self.me))

    def _keep_awake(self):
        """macOS, when keep_awake is enabled: keep display and system awake while atlas runs."""
        if not self.keep_awake:
            return None
        if sys.platform != "darwin":
            self.log("keep_awake: only on macOS; ignored")
            return None
        try:
            p = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
            self.log("keep_awake: caffeinate active (pid %d)" % p.pid)
            return p
        except OSError as e:
            self.log("keep_awake: caffeinate did not start (%s); the screen saver may pause the run" % e)
            return None

    def _write_report(self, finished=None, current=None, mirror_atlas=True):
        html_path = None
        progress = None
        if self.report_dir or mirror_atlas:
            try:
                progress = _collect_progress(self.atlas)
            except OSError as e:
                self.log("report skipped (%s)" % e)
                return None
        if self.report_dir:
            try:
                html_path = write_report(self.atlas, out_dir=self.report_dir, finished=finished, current=current,
                                         recent=self.recent, host_name=self.me, progress=progress)
            except OSError as e:
                self.log("report skipped (%s)" % e)
        if mirror_atlas:
            try:
                p = write_report(self.atlas, out_dir=self.atlas, finished=finished, current=current,
                                 recent=self.recent, host_name=self.me, progress=progress)
                html_path = html_path or p
            except OSError:
                pass
            try:
                from . import dashboard as DB
                www = os.path.join(os.path.dirname(self.atlas.rstrip("/")), "www")
                if os.path.isdir(www):
                    DB.publish_atlas(self.atlas, www, progress=progress)
            except Exception:
                pass
        return html_path

    def run(self, phases=None, from_end=False, until=None, max_trials=None, only=None):
        queue = [t for t in load_queue(self.atlas, phases) if not only or any(o in t.get("path", "") for o in only)]
        if from_end:
            queue.reverse()
        bad = []
        done, n, why = done_keys(self.atlas, self.local, bad), 0, "queue done"
        for b in bad:
            self.log("cannot read %s now (skipped; this computer's own records come from %s)" % (b, self.local))
        todo = [t for t in queue if t["key"] not in done]
        self.log("%d trials, %d left" % (len(queue), len(todo)))
        report_path = self._write_report(current="starting (%d left)" % len(todo))
        if self.open_report and report_path:
            D.open_in_browser(report_path)
        awake = self._keep_awake() if todo else None
        last_report = time.monotonic()
        try:
            for t in todo:
                if self.stop_requested():
                    why = "stop requested"; break
                if until and time.time() >= (until.timestamp() if hasattr(until, "timestamp") else until):
                    why = "time is up"; break
                if max_trials is not None and n >= max_trials:
                    why = "max trials"; break
                if t["key"] in done or not self.lease.take(t["key"]):
                    continue
                self._beat(state="running", now=t["key"], done_here=n, left=len(todo) - n)
                if n == 0:
                    self._write_report(current=t["key"], mirror_atlas=False)
                try:
                    rec = self.trial(t)
                except OpenFailed as e:
                    self.lease.drop(t["key"])
                    why = str(e)[:300]
                    break
                except Exception as e:                                      # noqa: BLE001 - record it and go on
                    rec = {"key": t["key"], "phase": t["phase"], "path": t.get("path"), "host": self.me, "result": "error", "error": repr(e)[:300],
                           "time": time.strftime("%Y-%m-%d %H:%M:%S")}
                    self.open_fixture = None
                if str(rec.get("result", "")).startswith("not applied") or rec.get("result") == "error":
                    # several options in a row: Dorico answers kOK but changes nothing (a dialog waiting): keep none
                    # (one option refusing several values, like the note-length options, is a real answer)
                    self.held.append(rec)
                    self.log("(held) %s: %s %s" % (t["key"], rec.get("result"), (rec.get("error") or "")[:300]))
                    if len(self.held) >= NOT_APPLIED_STOP and len({h.get("path") for h in self.held}) > 1:
                        for h in self.held:
                            self.lease.drop(h["key"])
                        self.held = []
                        why = "Dorico does not apply changes (a dialog open?)"
                        break
                    continue
                for h in self.held + [rec]:
                    self._write(h)
                    self.lease.drop(h["key"])
                    done.add(h["key"])
                n += 1 + len(self.held)
                self.held = []
                self.recent = ([rec] + self.recent)[:25]
                self._beat(state="running", now=t["key"], done_here=n, left=len(todo) - n)
                if n == 1 or n % 25 == 0 or (time.monotonic() - last_report) >= 30.0:
                    last_report = time.monotonic()
                    self._write_report(current=t["key"], mirror_atlas=True)
                self.log("%d/%d %s: %s" % (n, len(todo), t["key"], rec.get("result")))
                if done_keys_every(n):
                    try:
                        done |= done_keys(self.atlas, self.local)           # the other computer's progress
                    except OSError as e:
                        self.log("peer sync skipped (%s)" % e)
        finally:
            if awake is not None:
                try:
                    awake.terminate()
                except OSError:
                    pass
        for h in self.held:                       # one or two at the very end are real answers
            self._write(h)
            self.lease.drop(h["key"])
        n += len(self.held)
        self.held = []
        self._beat(state="stopped", why=why, done_here=n)
        self._write_report(finished=why)
        try:
            self.d.close_all(discard=True)
        except Exception:                                               # noqa: BLE001
            pass
        return n, why


def done_keys_every(n):
    return n % 50 == 0


def _collect_progress(atlas):
    """Collect per-phase totals, per-host counts, host heartbeats, and unreadable-file warnings."""
    by_phase = {}
    for t in load_queue(atlas):
        by_phase.setdefault(t["phase"], set()).add(t["key"])
    per, warnings = {}, []
    rd = os.path.join(atlas, "results")
    for h in sorted(os.listdir(rd)) if os.path.isdir(rd) else []:
        if h.startswith(".") or not os.path.isdir(os.path.join(rd, h)):
            continue
        for f in os.listdir(os.path.join(rd, h)):
            if f.endswith(".jsonl") and not f.startswith("."):
                recs = records(os.path.join(rd, h, f), tries=2, wait=1.0)
                if recs is None:
                    warnings.append("cannot read %s/%s now (locked on the share?)" % (h, f))
                    continue
                for r in recs:
                    per.setdefault((r.get("phase") or f.split(".")[0], h), {}).setdefault(r["key"], r.get("result"))
    beats = []
    hb = os.path.join(atlas, "heartbeat")
    for f in sorted(os.listdir(hb)) if os.path.isdir(hb) else []:
        if f.endswith(".json") and not f.startswith("."):
            try:
                with open(os.path.join(hb, f), encoding="utf-8") as fh:
                    beats.append(json.load(fh))
            except (OSError, ValueError):
                pass
    return by_phase, per, beats, warnings


def _atomic_write(path, content):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, path)


def write_report(atlas, out_dir=None, finished=None, current=None, recent=None, host_name=None, progress=None):
    """Write live report.md and auto-refreshing report.html for Options Atlas; return path to report.html."""
    target = out_dir or atlas
    os.makedirs(target, exist_ok=True)
    by_phase, per, beats, warnings = progress if progress is not None else _collect_progress(atlas)
    total_all = sum(len(keys) for keys in by_phase.values())
    done_all = 0
    phase_lines = []
    for phase, keys in sorted(by_phase.items()):
        done = set()
        parts = []
        for (p, h), recs in sorted(per.items()):
            if p == phase:
                done |= set(recs)
                parts.append("%s %d" % (h, len(recs)))
        n_done = len(done & keys)
        done_all += n_done
        phase_lines.append("- **%s**: %d / %d (%d left) — %s" % (
            phase, n_done, len(keys), len(keys) - n_done, ", ".join(parts) or "none yet"))
    left_all = max(0, total_all - done_all)
    pct = (100.0 * done_all / total_all) if total_all else 0.0
    eta = ""
    ms_vals = [r["ms"] for r in (recent or []) if isinstance(r.get("ms"), (int, float)) and r.get("result") != "error"]
    if ms_vals and left_all:
        hosts_running = max(1, sum(1 for b in beats if b.get("state") == "running"))
        mins = round((sum(ms_vals) / len(ms_vals)) * left_all / 1000.0 / 60.0 / hosts_running)
        eta = ", ~%d min left" % mins if mins < 60 else ", ~%d h %02d min left" % (mins // 60, mins % 60)

    md = ["# Options Atlas", "",
          "%s · %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), "finished (%s)" % finished if finished else "running"), "",
          "Total: **%d / %d** (%d left, %.1f%%%s)" % (done_all, total_all, left_all, pct, eta), "",
          "## What is running now", ""]
    seen_hosts = set()
    for b in beats:
        h = b.get("host") or "?"
        seen_hosts.add(h)
        what = (current if (h == host_name and current and not finished) else (b.get("now") or b.get("why") or ""))
        extra = ""
        if b.get("done_here") is not None and b.get("left") is not None:
            extra = " (%d done here, %d left)" % (b["done_here"], b["left"])
        md.append("- **%s**: %s at %s — `%s`%s" % (h, b.get("state", "?"), b.get("time", "?"), what, extra))
    if current and host_name and host_name not in seen_hosts and not finished:
        md.append("- **%s**: starting — `%s`" % (host_name, current))
    if not beats and not (current and host_name):
        md.append("- (no hosts active yet)")
    md += ["", "## Progress by phase", ""] + (phase_lines or ["- (empty queue)"])
    if warnings:
        md += ["", "## Warnings", ""] + ["- " + w for w in warnings]
    if recent:
        md += ["", "## Recent trials (newest first)", ""]
        for r in recent[:25]:
            ms = " (%d ms)" % r["ms"] if isinstance(r.get("ms"), (int, float)) else ""
            err = " — " + r["error"][:120] if r.get("error") else ""
            md.append("- %s · **%s** · `%s|%s = %s`: **%s**%s%s" % (
                r.get("time", ""), r.get("fixture", ""), r.get("kind", ""), r.get("path", ""),
                r.get("value", ""), r.get("result", "?"), ms, err))
    text = "\n".join(md) + "\n"
    html = D.md_to_html(text, "Options Atlas", refresh=None if finished else 15)
    _atomic_write(os.path.join(target, "report.md"), text)
    html_path = os.path.join(target, "report.html")
    _atomic_write(html_path, html)
    return html_path


def status(atlas):
    """Progress per phase and computer, and each computer's last heartbeat."""
    by_phase, per, beats, warnings = _collect_progress(atlas)
    lines = list(warnings)
    for phase, keys in sorted(by_phase.items()):
        done = set()
        parts = []
        for (p, h), recs in sorted(per.items()):
            if p == phase:
                done |= set(recs)
                parts.append("%s %d" % (h, len(recs)))
        lines.append("%s: %d/%d done (%s)" % (phase, len(done & keys), len(keys), ", ".join(parts) or "none yet"))
    for b in beats:
        lines.append("%s: %s at %s%s" % (b.get("host"), b.get("state"), b.get("time"),
                                          " (%s)" % (b.get("now") or b.get("why") or "")))
    return "\n".join(lines)


def atlas_dir(conf, given=None):
    if given:
        return given
    if conf.get("atlas"):
        return conf["atlas"]
    share = conf.get("share")
    return os.path.join(os.path.dirname(share.rstrip("/")), "atlas") if share else None

