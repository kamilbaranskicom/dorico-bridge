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
import hashlib
import json
import os
import re
import shutil
import time
from fractions import Fraction

from .sweep import read_records

LEASE_MIN = 20
REOPEN_EVERY = 200          # trials on one copy before a fresh copy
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
        p = os.path.join(self.dir, key_hash(key))
        try:
            with open(p, encoding="utf-8") as f:
                who = f.read().strip()
            if who != self.me and time.time() - os.path.getmtime(p) < self.ttl:
                return False
        except OSError:
            pass
        with open(p, "w", encoding="utf-8") as f:
            f.write(self.me)
        return True

    def drop(self, key):
        try:
            os.remove(os.path.join(self.dir, key_hash(key)))
        except OSError:
            pass


# ------------------------------------------------------------------ the runner

class Runner:
    """dorico: an object with open(mac_path), close_all(discard=True), remote(requests) (live.Hammerspoon)."""

    def __init__(self, dorico, atlas, fixtures, work, me=None, log=print, log_file=None, version="", local=None):
        self.d, self.atlas, self.fixtures, self.work = dorico, atlas, fixtures, work
        self.me, self.log, self.version = me or host(), log, version
        self.local = local
        if local:
            os.makedirs(local, exist_ok=True)
        self.suffix = ""                    # set when this computer's results file on the share cannot be written
        self.log_file = log_file
        self.lease = Lease(atlas, self.me)
        self.open_fixture, self.score_id, self.on_copy = None, None, 0
        for d in ("results", "pdf", "heartbeat"):
            os.makedirs(os.path.join(atlas, d, self.me) if d != "heartbeat" else os.path.join(atlas, d), exist_ok=True)
        os.makedirs(work, exist_ok=True)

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
        shutil.move(m[-1], dest)
        return dest, text

    def ensure_open(self, fixture):
        if self.open_fixture == fixture and self.on_copy < REOPEN_EVERY:
            return
        self.d.close_all(discard=True)
        src = os.path.join(self.fixtures, fixture)
        if not os.path.exists(src):                                  # chosen for the atlas, on the shared volume
            src = os.path.join(self.atlas, "fixtures", fixture)
        dst = os.path.join(self.work, self.me + "-" + fixture)
        shutil.copyfile(src, dst)
        ok, text = self.d.open(dst)
        if not ok or not str(text).startswith("opened"):
            raise RuntimeError("could not open %s: %s" % (fixture, text))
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
        with open(os.path.join(self.atlas, "heartbeat", self.me + ".json"), "w", encoding="utf-8") as f:
            json.dump(dict(info, host=self.me, time=time.strftime("%Y-%m-%d %H:%M:%S")), f, ensure_ascii=False)

    def stop_requested(self):
        return os.path.exists(os.path.join(self.atlas, "stop", self.me))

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
        for t in todo:
            if self.stop_requested():
                why = "stop requested"; break
            if until and time.time() >= (until.timestamp() if hasattr(until, "timestamp") else until):
                why = "time is up"; break
            if max_trials is not None and n >= max_trials:
                why = "max trials"; break
            if t["key"] in done or not self.lease.take(t["key"]):
                continue
            try:
                rec = self.trial(t)
            except Exception as e:                                      # noqa: BLE001 - record it and go on
                rec = {"key": t["key"], "phase": t["phase"], "host": self.me, "result": "error", "error": repr(e)[:300],
                       "time": time.strftime("%Y-%m-%d %H:%M:%S")}
                self.open_fixture = None
            self._write(rec)
            self.lease.drop(t["key"])
            done.add(t["key"]); n += 1
            self._beat(state="running", now=t["key"], done_here=n, left=len(todo) - n)
            self.log("%d/%d %s: %s" % (n, len(todo), t["key"], rec.get("result")))
            if done_keys_every(n):
                done |= done_keys(self.atlas, self.local)                           # the other computer's progress
        self._beat(state="stopped", why=why, done_here=n)
        try:
            self.d.close_all(discard=True)
        except Exception:                                               # noqa: BLE001
            pass
        return n, why


def done_keys_every(n):
    return n % 50 == 0


def status(atlas):
    """Progress per phase and computer, and each computer's last heartbeat."""
    lines = []
    queue = load_queue(atlas)
    by_phase = {}
    for t in queue:
        by_phase.setdefault(t["phase"], set()).add(t["key"])
    per = {}
    rd = os.path.join(atlas, "results")
    for h in sorted(os.listdir(rd)) if os.path.isdir(rd) else []:
        if h.startswith(".") or not os.path.isdir(os.path.join(rd, h)):
            continue
        for f in os.listdir(os.path.join(rd, h)):
            if f.endswith(".jsonl") and not f.startswith("."):
                recs = records(os.path.join(rd, h, f), tries=2, wait=1.0)
                if recs is None:
                    lines.append("cannot read %s/%s now (locked on the share?)" % (h, f))
                    continue
                for r in recs:
                    per.setdefault((r.get("phase") or f.split(".")[0], h), {}).setdefault(r["key"], r.get("result"))
    for phase, keys in sorted(by_phase.items()):
        done = set()
        parts = []
        for (p, h), recs in sorted(per.items()):
            if p == phase:
                done |= set(recs)
                parts.append("%s %d" % (h, len(recs)))
        lines.append("%s: %d/%d done (%s)" % (phase, len(done & keys), len(keys), ", ".join(parts) or "none yet"))
    hb = os.path.join(atlas, "heartbeat")
    for f in sorted(os.listdir(hb)) if os.path.isdir(hb) else []:
        if f.endswith(".json") and not f.startswith("."):
            try:
                with open(os.path.join(hb, f), encoding="utf-8") as fh:
                    b = json.load(fh)
                lines.append("%s: %s at %s%s" % (b.get("host"), b.get("state"), b.get("time"),
                                                  " (%s)" % (b.get("now") or b.get("why") or "")))
            except (OSError, ValueError):
                pass
    return "\n".join(lines)


def atlas_dir(conf, given=None):
    if given:
        return given
    if conf.get("atlas"):
        return conf["atlas"]
    share = conf.get("share")
    return os.path.join(os.path.dirname(share.rstrip("/")), "atlas") if share else None

