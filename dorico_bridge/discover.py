"""
Discover new properties of the .dorico format on your own projects, with an AI agent of your choice.

An agent (a local model, an API, or a command-line agent on your subscription) proposes one property at a
time together with a Python check. dorico-bridge runs the check on a corpus of projects (yours, plus the
public fixtures) and feeds the result back: the agent may narrow the statement or give up. What holds on
every file is written to a local report; nothing leaves the computer. `promote` drafts a SPEC.md entry and a
check for dorico-file-format/experiments/run.py, to be shared with `contribute` after a person has reviewed it.

    run_check(code, files)                    # one candidate check on a list of files (sandboxed subprocess)
    prompt(corpus, focus=None)                # the instructions and the excerpt an agent needs for one try
    Discovery(agent, corpus, out).run(...)    # the loop: ask, check, feed back, record, report
    promote(session_dir, n)                   # draft for SPEC.md + run.py from candidate n of a session

Checks use the API of dorico-file-format's experiments/run.py (Ctx, expect, Skip), so a promoted check runs
there unchanged. A check is code written by an agent, so it is treated as untrusted:
  1. a static guard rejects file, network and write access, reflection and private attributes;
  2. it runs in a separate process with restricted built-ins and stripped-down modules;
  3. that process runs in the system's sandbox (macOS sandbox-exec, deny by default; Linux bubblewrap with the
     home folders, /tmp and /run hidden): no network, no writes, reads only Python, this package and the
     corpus. Only this layer is a security boundary: 1 and 2 catch mistakes, a determined check can get past
     them. Without a sandbox (Windows, Linux without bubblewrap) checks are not run at all, unless
     DORICO_BRIDGE_UNSANDBOXED=1 says that the code is trusted (e.g. the tests).

Status: what holds on every file of a corpus is at most `Observed` (SPEC.md, Status levels). `Confirmed`
needs an experiment in Dorico; public reproduction needs a fixture.
"""
import ast
import collections
import concurrent.futures
import datetime as dt
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

from .dtn import Doc, read_string_table, read_uleb

# ------------------------------------------------------------------ the check API (as in run.py)


class Skip(Exception):
    """Raise in a check when a file has nothing to check."""


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


class Ctx:
    """Lazy, read-only access to one project file (same interface as Ctx in dorico-file-format's run.py)."""
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        self.zip = zipfile.ZipFile(path)
        self._docs, self._raw = {}, {}

    def raw(self, member):
        if member not in self._raw:
            self._raw[member] = self.zip.read(member)
        return self._raw[member]

    def doc(self, member="score.dtn"):
        if member not in self._docs:
            self._docs[member] = Doc(self.path, member)
        return self._docs[member]

    def scoreinfo(self, tag):
        try:
            s = self.raw("supplementary_data/scoreinfo/scoreinfo.xml").decode("utf-8")
        except KeyError:
            return None
        m = re.search(r"<%s>(.*?)</%s>" % (tag, tag), s)
        return m.group(1) if m else None


# ------------------------------------------------------------------ static guard

ALLOWED_IMPORTS = {"re", "math", "fractions", "collections", "itertools", "struct", "statistics", "functools",
                   "string", "operator", "bisect", "heapq"}
BAN_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
             "delattr", "input", "breakpoint", "exit", "quit", "help", "memoryview", "type", "object", "super",
             "classmethod", "staticmethod", "property", "Ctx", "Doc", "dir", "hasattr",
             # attribute access by name (13.12.2026: operator.attrgetter("__globals__") left the restricted process)
             "attrgetter", "methodcaller", "Formatter"}
BAN_ATTRS = {"save", "set", "write", "writestr", "extract", "extractall", "bump_id_generators", "system", "popen",
             "remove", "unlink", "rmtree", "to_bytes", "clone", "list_of", "Node", "A", "E", "key", "value", "open",
             "mkdir", "makedirs", "rename", "replace"}
# Reflection: frames, code objects, the class hierarchy and attribute access by name. Never needed by a check
# (or an edit), so banned for both.
BAN_REFLECTION = {"gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code", "cr_await", "cr_origin", "ag_frame",
                  "ag_code", "ag_await", "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "f_trace",
                  "tb_frame", "tb_next", "co_consts", "co_code", "co_names", "func_globals", "mro", "with_traceback",
                  "attrgetter", "methodcaller", "call", "get_field", "Formatter", "modules"}


def guard_problem(tree, banned_attrs):
    """The first construct of a parsed check or edit that the static guard refuses, or None. Shared by
    validate (checks) and experiments.validate_edit (edits)."""
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mods:
                if m.split(".")[0] not in ALLOWED_IMPORTS:
                    return "import of %s is not allowed (allowed: %s)" % (m, ", ".join(sorted(ALLOWED_IMPORTS)))
            for a in n.names:                            # from operator import attrgetter (as x)
                for name in (a.name, a.asname or ""):
                    if name.startswith("_") or name in BAN_NAMES or name in BAN_REFLECTION:
                        return "import of %s is not allowed" % name
        elif isinstance(n, ast.Name) and (n.id in BAN_NAMES or n.id.startswith("__")):
            return "use of %s is not allowed" % n.id
        elif isinstance(n, ast.Attribute) and (n.attr.startswith("_") or n.attr in banned_attrs
                                               or n.attr in BAN_REFLECTION):
            return "attribute .%s is not allowed (read-only API, no private attributes)" % n.attr
        elif hasattr(ast, "MatchClass") and isinstance(n, ast.MatchClass) and any(
                k.startswith("_") or k in banned_attrs or k in BAN_REFLECTION for k in n.kwd_attrs):
            return "class pattern with a private or forbidden attribute is not allowed"
        elif isinstance(n, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Await, ast.ClassDef)):
            return "%s is not allowed" % type(n).__name__
    return None


def validate(code):
    """Why the code may not run (None = it may). It catches mistakes; the sandbox is the security boundary."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return "syntax error: %s" % e
    problem = guard_problem(tree, BAN_ATTRS)
    if problem:
        return problem
    if not any(isinstance(n, ast.FunctionDef) and n.name == "check" and len(n.args.args) == 1
               for n in ast.walk(tree)):
        return "no function check(c) with one argument"
    return None


# ------------------------------------------------------------------ sandbox and run

UNSANDBOXED_ENV = "DORICO_BRIDGE_UNSANDBOXED"    # "1": run candidate code without a sandbox (trusted code only)
_PKG_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
# macOS: what any Python needs to start (system libraries, frameworks, Homebrew/MacPorts, time zones)
_MAC_SYSTEM_READ = ("/System", "/usr", "/Library/Frameworks", "/Library/Developer/CommandLineTools",
                    "/Applications/Xcode.app/Contents/Developer", "/opt/homebrew", "/opt/local",
                    "/private/var/db/timezone", "/private/var/db/dyld")
# Linux: hidden inside bubblewrap (credentials, sockets of other services, other users' and temporary files)
_LINUX_HIDE = ("/home", "/root", "/run", "/var/run", "/tmp", "/var/tmp", "/mnt", "/media", "/srv")
_sandbox_cache = []


class SandboxUnavailable(RuntimeError):
    """No working sandbox on this system, and running without one was not asked for."""


def _home():
    return os.path.realpath(os.path.expanduser("~"))


def _too_wide(p):
    """A read root that would open the home folder (or the whole disk): never granted as a folder."""
    home = _home()
    p = p.rstrip(os.sep) or os.sep
    return p == os.sep or p == home or home.startswith(p + os.sep)


def _cover(paths):
    """The shortest list of folders that contains every path in `paths` (sub-folders of a listed one dropped)."""
    out = []
    for p in sorted({x.rstrip(os.sep) or os.sep for x in paths if x}, key=len):
        if not any(p == q or p.startswith(q.rstrip(os.sep) + os.sep) for q in out):
            out.append(p)
    return out


def _python_roots():
    """Folders a worker needs to read: this Python (prefixes, executable) and this package."""
    exe = os.path.abspath(sys.executable)
    cands = {sys.prefix, sys.base_prefix, sys.exec_prefix, getattr(sys, "base_exec_prefix", sys.base_prefix),
             os.path.dirname(exe), os.path.dirname(os.path.dirname(exe)), _PKG_ROOT,
             os.path.dirname(os.path.realpath(exe)), os.path.dirname(os.path.dirname(os.path.realpath(exe)))}
    out = set()
    for p in cands:
        if p:
            for q in (os.path.abspath(p), os.path.realpath(p)):
                if not _too_wide(q):
                    out.add(q)
    return _cover(out)


def _data_roots(files):
    """(folders, single files) that give read access to `files` without opening the home folder."""
    dirs, single = set(), set()
    for f in files:
        f = os.path.realpath(f)
        d = os.path.dirname(f)
        if _too_wide(d):
            single.add(f)
        else:
            dirs.add(d)
    return _cover(dirs), sorted(single)


def _sb(s):
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')


def mac_profile(read_dirs=(), read_files=(), write_dirs=()):
    """sandbox-exec profile: deny by default; read Python, this package and the given data; write only to
    `write_dirs` (and /dev/null); no network, no other programs, no services (open, AppleEvents).
    Python aborts at start without reading "/" itself (macOS 26, Homebrew Python 3.15: SIGABRT)."""
    py = _python_roots()
    reads = _cover(list(_MAC_SYSTEM_READ) + py + [os.path.realpath(d) for d in read_dirs])
    lines = [
        "(version 1)",
        "(deny default)",
        "(allow process-exec %s)" % " ".join("(subpath %s)" % _sb(p) for p in py),
        "(allow file-read-metadata)",
        "(allow file-read* %s)" % " ".join(["(subpath %s)" % _sb(p) for p in reads]
                                         + ["(literal %s)" % _sb(os.path.realpath(f)) for f in read_files]
                                         + ['(literal "/")', '(literal "/private/etc/localtime")', '(literal "/dev/null")',
                                            '(literal "/dev/urandom")', '(literal "/dev/random")']),
        "(allow file-map-executable %s)" % " ".join("(subpath %s)" % _sb(p) for p in _cover(list(_MAC_SYSTEM_READ) + py)),
        '(allow file-write-data (literal "/dev/null"))',
        '(allow file-read* file-write-data file-ioctl (literal "/dev/dtracehelper"))',   # dyld, else log noise
        "(allow sysctl-read)",
        "(allow signal (target self))",
        '(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo"))',
    ]
    if write_dirs:
        lines.append("(allow file-write* %s)" % " ".join("(subpath %s)" % _sb(os.path.realpath(d)) for d in write_dirs))
    return "\n".join(lines) + "\n"


def _bwrap_args(read_dirs=(), read_files=(), write_dirs=()):
    """bubblewrap: the system read-only, the home folders, /tmp and /run hidden, back only what is needed."""
    a = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    hidden = []
    for p in _cover([x for x in _LINUX_HIDE + (_home(),) if os.path.isdir(x) and not os.path.islink(x)]):
        a += ["--tmpfs", p]
        hidden.append(p)

    def under_hidden(p):
        return any(p == h or p.startswith(h + os.sep) for h in hidden)
    for p in _cover(_python_roots() + [os.path.realpath(d) for d in read_dirs]):
        if under_hidden(p):
            a += ["--ro-bind", p, p]
    for f in read_files:
        f = os.path.realpath(f)
        if under_hidden(f):
            a += ["--ro-bind", f, f]
    for w in write_dirs:
        w = os.path.realpath(w)
        a += ["--bind", w, w]
    return a + ["--unshare-all", "--new-session", "--die-with-parent", "--chdir", "/", "--"]


def _probe(prefix):
    """None if this Python starts and imports the worker inside `prefix`, else the error."""
    code = "import sys; sys.path.insert(0, %r); import dorico_bridge.discover_worker; print('ok')" % _PKG_ROOT
    try:
        p = subprocess.run(prefix + [sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True,
                           timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return None if p.returncode == 0 and "ok" in p.stdout else ((p.stderr or p.stdout or "").strip()[-300:]
                                                                 or "exit %d" % p.returncode)


def sandbox():
    """(name, problem) of the sandbox this system offers: "sandbox-exec" (macOS), "bubblewrap" (Linux) or "none".
    The sandbox is tried once (Python must start inside it); problem says why there is none."""
    if _sandbox_cache:
        return _sandbox_cache[0]
    found = ("none", "no sandbox on this system (macOS sandbox-exec or Linux bubblewrap is needed)")
    if sys.platform == "darwin" and shutil.which("sandbox-exec"):
        err = _probe(["sandbox-exec", "-p", mac_profile()])
        found = ("sandbox-exec", None) if err is None else ("none", "sandbox-exec does not work here: %s" % err)
    elif sys.platform.startswith("linux") and shutil.which("bwrap"):
        err = _probe(_bwrap_args())            # user namespaces may be disabled (e.g. some Ubuntu setups)
        found = ("bubblewrap", None) if err is None else ("none", "bubblewrap does not work here: %s" % err)
    _sandbox_cache.append(found)
    return found


def sandboxed(cmd, read_files=(), write_dirs=()):
    """(name, full command, temporary files to delete afterwards) running `cmd` (this Python) in the sandbox,
    able to read `read_files` (and their folders, unless that would open the home folder) and to write in
    `write_dirs`. Raises SandboxUnavailable when there is no sandbox and DORICO_BRIDGE_UNSANDBOXED is not 1."""
    name, problem = sandbox()
    dirs, single = _data_roots(read_files)
    if name == "sandbox-exec":
        prof = mac_profile(dirs, single, write_dirs)
        if len(prof) < 100000:
            return name, ["sandbox-exec", "-p", prof] + list(cmd), []
        fd, path = tempfile.mkstemp(prefix="dorico-sandbox-", suffix=".sb")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(prof)
        return name, ["sandbox-exec", "-f", path] + list(cmd), [path]
    if name == "bubblewrap":
        return name, _bwrap_args(dirs, single, write_dirs) + list(cmd), []
    if os.environ.get(UNSANDBOXED_ENV) == "1":
        return "none (%s=1)" % UNSANDBOXED_ENV, list(cmd), []
    raise SandboxUnavailable("%s; candidate code is not run without one. Set %s=1 to run it anyway, only for "
                             "code you wrote or checked yourself." % (problem, UNSANDBOXED_ENV))


def _run_worker_shard(code, files, per_file, budget, worker):
    files = [os.path.realpath(p) for p in files]   # inside the sandbox, paths through hidden folders do not exist
    args = json.dumps({"code": code, "files": files, "per_file": per_file})
    try:
        name, cmd, tmp = sandboxed([sys.executable, "-I", "-B", worker], read_files=files)
    except SandboxUnavailable as e:
        return {"rejected": str(e)}
    try:                                       # arguments on stdin: the sandbox may hide temporary folders
        p = subprocess.run(cmd, input=args, capture_output=True, text=True, encoding="utf-8", timeout=budget,
                           cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired:
        return {"rejected": "the check took longer than %d s on %d files" % (budget, len(files))}
    finally:
        for t in tmp:
            try:
                os.remove(t)
            except OSError:
                pass
    lines = (p.stdout or "").strip().splitlines()
    try:
        r = json.loads(lines[-1])
    except (IndexError, ValueError):
        return {"rejected": "the check process failed: %s" % (p.stderr or "").strip()[-500:]}
    r["sandbox"] = name
    return r


def run_check(code, files, per_file=20, budget=600, jobs=None):
    """
    Run a candidate check (Python source defining check(c)) on .dorico files, read-only, in a separate process.
    Returns {"pass", "fail", "skip", "error", "examined", "files", "fails", "errors", "versions", "seconds",
    "sandbox"} or {"rejected": reason}. A failed expect() is a FAIL (the property does not hold there); any other
    exception is an ERROR (the check is broken). check(c) returns how many instances it examined.
    """
    problem = validate(code)
    if problem:
        return {"rejected": problem}
    files = list(files)
    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discover_worker.py")
    jobs = max(1, int(jobs or 1))      # parallel only when asked (--jobs): several workers can push a 16 GB Mac into swap
    if jobs == 1 or len(files) < 8:
        return _run_worker_shard(code, files, per_file, budget, worker)
    n_shards = min(jobs, len(files) // 2)
    shards = [files[i::n_shards] for i in range(n_shards)]
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_shards) as ex:
        results = list(ex.map(lambda s: _run_worker_shard(code, s, per_file, budget, worker), shards))
    for r in results:
        if "rejected" in r:
            return r
    versions = set()
    merged = {"pass": 0, "fail": 0, "skip": 0, "error": 0, "examined": 0, "files": len(files),
              "fails": [], "errors": [], "versions": [], "seconds": round(time.time() - t0, 1),
              "sandbox": results[0].get("sandbox")}
    for r in results:
        for k in ("pass", "fail", "skip", "error", "examined"):
            merged[k] += r.get(k, 0)
        for msg in r.get("fails", []):
            if len(merged["fails"]) < 6:
                merged["fails"].append(msg)
        for msg in r.get("errors", []):
            if len(merged["errors"]) < 4:
                merged["errors"].append(msg)
        versions.update(r.get("versions", []))
    vkey = lambda v: [int(x) if x.isdigit() else 0 for x in v.split(".")]  # noqa: E731
    merged["versions"] = sorted(versions, key=vkey)
    return merged


# ------------------------------------------------------------------ corpus and the specification

def find_spec(path=None):
    """A dorico-file-format checkout: `path`, $DORICO_FILE_FORMAT, or next to this dorico-bridge checkout."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in (path, os.environ.get("DORICO_FILE_FORMAT"), os.path.join(here, "..", "dorico-file-format"),
              os.path.join(os.getcwd(), "dorico-file-format"), os.path.join(os.getcwd(), "..", "dorico-file-format")):
        if p and os.path.isfile(os.path.join(p, "SPEC.md")):
            return os.path.abspath(p)
    return None


def _resolve_manifest_file(base_dir, entry):
    if os.path.isabs(entry):
        return entry if os.path.isfile(entry) else None
    for cand in (os.path.join(base_dir, "files", entry), os.path.join(base_dir, entry)):
        if os.path.isfile(cand):
            return cand
    return None


def corpus_files(paths=(), spec=None, fixtures=True):
    """Every .dorico file under the given folders, manifest files (.txt/.jsonl), or file paths, plus the spec's fixtures."""
    out = []
    for p in paths:
        if os.path.isdir(p):
            for dp, dn, fs in os.walk(p):
                dn[:] = [d for d in sorted(dn) if not d.startswith(".")]
                for f in fs:
                    if f.endswith(".dorico") and not f.startswith("."):
                        out.append(os.path.join(dp, f))
        elif p.endswith(".txt") and os.path.isfile(p):
            base_dir = os.path.dirname(os.path.abspath(p))
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    cand = s if os.path.isabs(s) else os.path.join(base_dir, s)
                    if os.path.isfile(cand):
                        out.append(cand)
        elif p.endswith(".jsonl") and os.path.isfile(p):
            base_dir = os.path.dirname(os.path.abspath(p))
            with open(p, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    rel = obj.get("file") if isinstance(obj, dict) else None
                    if rel:
                        cand = _resolve_manifest_file(base_dir, rel)
                        if cand:
                            out.append(cand)
        elif p.endswith(".dorico") and os.path.isfile(p):
            out.append(p)
    if fixtures and spec:
        out += glob.glob(os.path.join(spec, "fixtures", "*.dorico"))
    seen, res = set(), []
    for p in out:
        a = os.path.abspath(p)
        if a not in seen:
            seen.add(a)
            res.append(a)
    return sorted(res)


def saved_version(path):
    """Dorico version that last saved a project (scoreinfo.xml; '?' before Dorico 6.0.22 or if unreadable)."""
    try:
        with zipfile.ZipFile(path) as z:
            s = z.read("supplementary_data/scoreinfo/scoreinfo.xml").decode("utf-8", "replace")
        m = re.search(r"<lastSavedVersion>([\d.]+)</lastSavedVersion>", s)
        return ".".join(m.group(1).split(".")[:2]) if m else "?"
    except (KeyError, OSError, zipfile.BadZipFile, ValueError):
        return "?"


def file_version(path):
    """Saved Dorico version, falling back to score.dtn fileVersion ('fv:1.1301') or 'xml' for pre-6.0 files."""
    sv = saved_version(path)
    if sv != "?":
        return sv
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "score.dtn" not in names:
                return "xml" if "score.xml" in names else "?"
            buf = z.read("score.dtn")
        keys, p = read_string_table(buf, 8)
        vals, p = read_string_table(buf, p)
        p += 4
        N = buf[p]
        A, E, L = (N - 2) & 0xFF, (N - 1) & 0xFF, (N + 1) & 0xFF
        for _ in range(30):
            if p >= len(buf):
                break
            t = buf[p]
            k, p = read_uleb(buf, p + 1)
            if t == A:
                v, p = read_uleb(buf, p)
                if keys[k] == "fileVersion":
                    return "fv:" + vals[v]
            elif t == E:
                _, p = read_uleb(buf, p)
            elif t in (N, L):
                _, p = read_uleb(buf, p)
                n, p = read_uleb(buf, p)
                for _ in range(n):
                    _, p = read_uleb(buf, p)
            else:
                break
        return "?"
    except (KeyError, OSError, zipfile.BadZipFile, ValueError, IndexError):
        return "?"


def _size_bucket(path):
    try:
        sz = os.path.getsize(path)
    except OSError:
        return "?"
    if sz < 1_000_000:
        return "<1MB"
    if sz < 2_000_000:
        return "1-2MB"
    if sz < 4_000_000:
        return "2-4MB"
    return ">4MB"


def stratified_sample(files, n, seed=None):
    """Up to n files, spread over the Dorico versions that saved them and over their folders (or sizes), so
    that a property is tested on many versions and projects, not on many revisions of one project."""
    if n is not None and n <= 0:
        return []
    if not n or len(files) <= n:
        return list(files)
    rnd = random.Random(seed)
    if len(files) > 32:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            vers = list(ex.map(file_version, files))
    else:
        vers = [file_version(f) for f in files]
    dirs = {os.path.dirname(f) for f in files}
    use_size = len(dirs) <= 5 and len(files) > 50
    groups = collections.defaultdict(list)
    for f, ver in zip(files, vers):
        key = (ver, os.path.dirname(f), _size_bucket(f)) if use_size else (ver, os.path.dirname(f))
        groups[key].append(f)
    for g in groups.values():
        rnd.shuffle(g)
    order = sorted(groups, key=lambda k: rnd.random())
    out = []
    while len(out) < n:
        for k in order:
            if groups[k] and len(out) < n:
                out.append(groups[k].pop())
        if not any(groups.values()):
            break
    return sorted(out)


# areas the catalogue (dorico-file-format/docs) already describes in bulk get fewer tries
FOCUS_WEIGHTS = ((re.compile(r"/scoreOptions/|/layoutOptions/|Options$|Options/"), 0.15),
                 (re.compile(r"kScore/library|kScoreLibrary|/playModeData|/events|/blocks|/elementTables|"
                             r"/scorePlayers|/layouts/array/layout/[a-z]+(?!Options)"), 2.0))


def focus_weight(path):
    for rx, w in FOCUS_WEIGHTS:
        if rx.search(path):
            return w
    return 1.0


def catalogue_note(spec):
    """What dorico-file-format already lists in bulk (docs/catalogue*.md), so the agent looks elsewhere."""
    if not spec or not os.path.isdir(os.path.join(spec, "docs")):
        return ""
    have = sorted(os.path.basename(p) for p in glob.glob(os.path.join(spec, "docs", "catalogue*.md")))
    if not have:
        return ""
    return ("\nAlready catalogued from about 2000 projects (%s): every tree path, the kind of every option value "
            "(bool, enum, int, rational, decimal), every enum value, the most common option values, integer id "
            "references, library entity id prefixes, references by entity id and parentEntityID. Do NOT propose "
            "properties that only restate these (value kinds or spellings, that an option key is present, that "
            "enum values start with k, that ids are unique). Look for relations between values: one value "
            "computed from others, counts that must agree, order, references between parts of the tree, "
            "what changes together.\n" % ", ".join(have))


def spec_titles(spec):
    if not spec:
        return []
    with open(os.path.join(spec, "SPEC.md"), encoding="utf-8") as f:
        return re.findall(r"^### ([A-Z]+-\d+ · .+)$", f.read(), re.M)


def dump(d, n, maxdepth=3, maxlines=170, redact=None):
    """Short text excerpt of a subtree: repeated children shortened, long values cut; redact(key, value) -> the
    value to show."""
    lines = []

    def rec(n, depth, pad):
        if len(lines) > maxlines:
            return
        name = d.name(n)
        if n[0] == "a":
            v = redact(name, d.val(n)) if redact else d.val(n)
            lines.append("%s%s = %r" % (pad, name, v if len(v) <= 60 else v[:57] + "..."))
            return
        if n[0] == "e":
            lines.append("%s%s (empty)" % (pad, name))
            return
        kids = d.children(n)
        lines.append("%s%s%s" % (pad, name, " [list %d]" % len(kids) if n[0] == "l" else ""))
        if depth >= maxdepth:
            if kids:
                lines.append("%s  ... %d children" % (pad, len(kids)))
            return
        run_key, run_n = None, 0
        for c in kids:
            k = d.name(c)
            run_n = run_n + 1 if k == run_key else 1
            run_key = k
            if run_n <= 2:
                rec(c, depth + 1, pad + "  ")
            elif run_n == 3:
                lines.append("%s  ... (%d %s in all)" % (pad, sum(1 for x in kids if d.name(x) == k), k))
    rec(n, 0, "")
    return "\n".join(lines)


def focus_paths(d, maxdepth=5):
    """Paths of the nodes and lists worth looking at (two or more children), e.g. kScore/flows/array/flow."""
    seen, out = set(), []

    def rec(n, path, depth):
        for c in d.children(n):
            if c[0] not in "nl":
                continue
            p = path + "/" + d.name(c)
            if p not in seen:
                seen.add(p)
                if len(d.children(c)) >= 2:
                    out.append(p)
            if depth < maxdepth:
                rec(c, p, depth + 1)
    rec(d.root, d.name(d.root), 1)
    return out


def node_at(d, path):
    names = path.split("/")[1:]

    def rec(n, i):
        if i == len(names):
            return n
        for c in d.children(n):
            if d.name(c) == names[i] and c[0] in "nl" and d.children(c):
                r = rec(c, i + 1)
                if r is not None:
                    return r
        return None
    return rec(d.root, 0)


# ------------------------------------------------------------------ what the agent is told

SYSTEM = """You help map the file format of Steinberg Dorico projects (.dorico) by OBSERVATION only.
Each time, propose ONE new, specific, falsifiable property (an invariant) of the format, with a Python check.
A harness runs your check on a corpus of real projects and small public fixtures and tells you the result.
Properties that hold on every file are reviewed by a person and may enter the public specification.

Good properties: structural facts a program that reads or writes these files needs - which children a node
always has, how ids refer to each other across tables, value formats and units, counts that must agree,
ordering, defaults. Prefer general statements that cover many nodes (every option of a kind, every element
of a table, every reference of one kind) over one or two named fields. Say what is observed ("in every file
examined ..."), never what Dorico requires or accepts: that needs an experiment in Dorico, not done here.
Bad properties: trivially true ("a node has a name"), restatements of a property listed below, anything about
the music, titles, names or text of one piece. Never quote titles, names or lyrics from the excerpt.

Inside check(c) only these imports are allowed: %(imports)s. API:
  c.name -> file name; c.raw(member) -> bytes; c.doc(member="score.dtn") -> Doc (also "scorelibrary.dtn")
  c.scoreinfo(tag) -> str or None (e.g. "lastSavedVersion"); c.zip.namelist(); c.zip.read(member)
  Doc d: d.root; d.name(n) -> key name; d.val(n) -> value string (attribute nodes only);
  d.children(n) -> list of child nodes; d.child(n, key) -> first child with that key or None;
  d.get(n, key) -> value string of an attribute child, or None; d.walk(start=None) -> every node, depth first;
  d.find(key, start=None) -> every element node with that key; d.max_id(attr) -> int
  A node n is a Python list; n[0] is 'a' (attribute with a value), 'n' (node with children), 'l' (list with
  children) or 'e' (empty list). All values are strings.
  expect(cond, msg): call it for every instance; it raises when the property is violated.
  raise Skip("reason") when a file has nothing to check.
check(c) must RETURN an int: how many instances it examined in this file. Read only; no files, no network;
under 5 seconds per file. Do not use tools, do not edit files: answer with text only.

Example (an existing check, slightly simplified):

def check(c):
    d = c.doc()
    n = 0
    for t in d.find("array"):
        ids = [int(i) for i in (d.get(e, "elementID") for e in d.children(t)) if i is not None]
        n += len(ids)
        expect(len(ids) == len(set(ids)), "duplicate elementID in one array")
    return n

Properties already known (do not repeat them):
%(known)s"""

ASK = """Focus area: %(path)s
Excerpt of this subtree from one corpus file (repeated children shortened, long values cut):

%(excerpt)s

Propose one new property about this area, or about how it relates to other parts of the tree.
Answer exactly in this form:
TITLE: <short title>
STATEMENT: <one or two precise sentences>
WHY_USEFUL: <one sentence: what a program that reads or writes these files gains>
COUNTEREXAMPLE: <what a file that violates it would look like>
```python
def check(c):
    ...
```"""

FORM = ("Answer in the exact form: TITLE:, STATEMENT:, WHY_USEFUL:, COUNTEREXAMPLE:, then the python block "
        "with def check(c).")


def prompt(files, spec=None, focus=None, known=(), rnd=None):
    """System text and one question (focus area + excerpt) for an agent; known = extra titles to avoid.
    The excerpt hides Project Info, paths, the sample project's names, titles and lyric phrases, and the terms
    in `dorico-bridge private-terms`."""
    rnd = rnd or random.Random()
    if not files:
        raise ValueError("no .dorico files in the corpus")
    src = rnd.choice(files)
    d = Doc(src)
    paths = focus_paths(d)
    path = focus if focus else rnd.choices(paths, weights=[focus_weight(p) for p in paths])[0]
    n = node_at(d, path)
    if n is None:
        raise ValueError("no node %s in the sample file; e.g. %s" % (path, ", ".join(paths[:5])))
    known = list(spec_titles(spec)) + list(known)
    from .privacy import INFO_FIELDS, PATH_FIELDS, PrivateTerms, project_terms
    private = PrivateTerms()
    try:
        private.update(*project_terms(src))
    except Exception:  # noqa: BLE001 - redaction of Project Info and paths still applies
        pass
    hide = set(INFO_FIELDS) | set(PATH_FIELDS)
    redact = lambda k, v: "<hidden>" if v and (k in hide or private.find(v)) else v  # noqa: E731
    system = SYSTEM % {"imports": ", ".join(sorted(ALLOWED_IMPORTS)),
                       "known": "\n".join(known) or "(no dorico-file-format checkout found: none listed)"}
    system += catalogue_note(spec)
    return system, ASK % {"path": path, "excerpt": dump(d, n, redact=redact)}, path


def parse_answer(text):
    """The fields of an agent's answer; None when it gave up (ABANDON)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    if re.search(r"^\s*ABANDON\b", text, re.M):
        return None
    f = {}
    for k in ("TITLE", "STATEMENT", "WHY_USEFUL", "COUNTEREXAMPLE"):
        m = re.search(r"^\**%s\**:\s*(.+)$" % k, text, re.M)
        f[k.lower()] = m.group(1).strip() if m else ""
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    f["code"] = m.group(1) if m else ""
    return f


def feedback(r):
    """What to tell the agent about a result, or None when the check holds and examined something."""
    if "rejected" in r:
        return "Your check was rejected: %s. Fix the code (same property unless it is wrong)." % r["rejected"]
    if r["error"]:
        return ("Your check crashed on %d of %d files:\n%s\nFix the code (same property unless it is wrong)."
                % (r["error"], r["files"], "\n".join(r["errors"])))
    if r["fail"]:
        return ("The property was VIOLATED in %d of %d files (passed %d, skipped %d). First messages:\n%s\n"
                "Either narrow the statement to what really holds and update the check, or reply ABANDON."
                % (r["fail"], r["files"], r["pass"], r["skip"], "\n".join(r["fails"])))
    if r["examined"] == 0 or r["pass"] == 0:
        return ("Your check examined 0 instances (passed %d, skipped %d of %d files): it tests nothing. Fix it so "
                "that it finds the nodes it is about, or reply ABANDON." % (r["pass"], r["skip"], r["files"]))
    return None


# ------------------------------------------------------------------ agents

AGENTS_FILE = os.environ.get("DORICO_BRIDGE_AGENTS", os.path.expanduser("~/.dorico-bridge/agents.json"))


def load_agents(path=None):
    """Agent definitions: {"name": {"kind": "ollama" | "openai" | "command", ...}} (see examples/agents.json)."""
    path = path or AGENTS_FILE
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    agents = data.get("agents", data)
    return {k: v for k, v in agents.items() if not k.startswith("_")}


class Agent:
    """
    kind "ollama":  {"model": "qwen3:30b", "url": "http://127.0.0.1:11434", "think": true, "num_ctx": 16384}
    kind "openai":  {"model": "...", "base_url": "http://127.0.0.1:1234/v1", "api_key_env": "OPENAI_API_KEY"}
                    (any OpenAI-compatible chat API: LM Studio, llama.cpp server, vLLM, OpenRouter, ...)
    kind "command": {"command": ["claude", "-p"], "stdin": true}   a command-line agent on your subscription
                    (Claude Code, Gemini CLI, Cursor, ...); the prompt goes to stdin, or replaces "{prompt}"
                    in the command; it runs in an empty temporary folder and must answer with text only.
    Common: "made_with" (shown in reports and promotions), "timeout" (s per answer), "max_calls", "local"
    (a model on this computer: pause when memory runs short; default true for ollama).
    """
    def __init__(self, name, conf):
        self.name, self.conf = name, dict(conf)
        self.kind = self.conf.get("kind", "command")
        if self.kind not in ("ollama", "openai", "command"):
            raise ValueError("agent %s: unknown kind %r (ollama, openai, command)" % (name, self.kind))
        self.local = self.conf.get("local", self.kind == "ollama")
        self.made_with = self.conf.get("made_with") or "%s (%s)" % (name, self.conf.get("model") or " ".join(
            self.conf.get("command", [])[:1]))
        self.timeout = int(self.conf.get("timeout", 1200))
        self.calls = 0

    def ask(self, messages):
        self.calls += 1
        return getattr(self, "_" + self.kind)(messages)

    def _post(self, url, body, headers=None):
        req = urllib.request.Request(url, json.dumps(body).encode(), dict({"Content-Type": "application/json"},
                                                                          **(headers or {})))
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)

    def _ollama(self, messages):
        c = self.conf
        body = {"model": c["model"], "messages": messages, "stream": False, "keep_alive": c.get("keep_alive", "15m"),
                "options": dict({"num_ctx": c.get("num_ctx", 16384), "temperature": c.get("temperature", 0.6)},
                                **c.get("options", {}))}
        if "think" in c:
            body["think"] = c["think"]
        url = c.get("url", "http://127.0.0.1:11434").rstrip("/")
        return self._post(url + "/api/chat", body)["message"].get("content", "")

    def is_loaded(self):
        if self.kind != "ollama":
            return False
        try:
            url = self.conf.get("url", "http://127.0.0.1:11434").rstrip("/")
            with urllib.request.urlopen(url + "/api/ps", timeout=10) as r:
                return any(m.get("name", "").split(":latest")[0] == self.conf["model"].split(":latest")[0]
                           for m in json.load(r).get("models", []))
        except Exception:  # noqa: BLE001
            return False

    def unload(self):
        if self.kind != "ollama":
            return
        try:
            url = self.conf.get("url", "http://127.0.0.1:11434").rstrip("/")
            self._post(url + "/api/generate", {"model": self.conf["model"], "keep_alive": 0})
        except Exception:  # noqa: BLE001 - nothing to unload
            pass

    def _openai(self, messages):
        c = self.conf
        key = os.environ.get(c.get("api_key_env", ""), "") if c.get("api_key_env") else ""
        body = dict({"model": c["model"], "messages": messages, "temperature": c.get("temperature", 0.6)},
                    **c.get("extra", {}))
        r = self._post(c.get("base_url", "http://127.0.0.1:1234/v1").rstrip("/") + "/chat/completions", body,
                       {"Authorization": "Bearer " + key} if key else None)
        return r["choices"][0]["message"].get("content") or ""

    def _command(self, messages):
        text = "\n\n".join("%s:\n%s" % (m["role"].upper(), m["content"]) for m in messages) + "\n\nASSISTANT:\n"
        cmd = list(self.conf["command"])
        use_stdin = self.conf.get("stdin", "{prompt}" not in cmd)
        cmd = [x.replace("{prompt}", text) for x in cmd]
        if not shutil.which(cmd[0]):
            raise RuntimeError("agent %s: command %r not found" % (self.name, cmd[0]))
        with tempfile.TemporaryDirectory(prefix="dorico-discover-agent-") as tmp:
            p = subprocess.run(cmd, input=text if use_stdin else None, capture_output=True, text=True,
                               encoding="utf-8", timeout=self.timeout, cwd=tmp)
        if p.returncode != 0:
            msg = ((p.stderr or "").strip() or (p.stdout or "").strip())[-400:]
            raise RuntimeError("agent %s exited with %d: %s" % (self.name, p.returncode, msg))
        return p.stdout


# ------------------------------------------------------------------ memory (local models)

def _swapouts():
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout
        return int(re.search(r"Swapouts:\s+(\d+)", out).group(1))
    except Exception:  # noqa: BLE001
        return None


def _free_percent():
    try:
        out = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True, timeout=20).stdout
        return int(re.search(r"(\d+)%", out).group(1))
    except Exception:  # noqa: BLE001
        return None


class MemoryGuard:
    """macOS: stop a local model from pushing other programs into swap. Pause (and unload the model) when the
    system writes more than `swap_mb` to swap between checks; load it again only with `load_free` % free.
    Elsewhere it never pauses."""
    def __init__(self, agent, swap_mb=64, load_free=65, log=print, sleep=120, on_change=None):
        self.agent, self.swap_mb, self.load_free, self.log, self.sleep = agent, swap_mb, load_free, log, sleep
        self.on_change = on_change or (lambda paused, why: None)
        self.enabled = agent.local and sys.platform == "darwin" and _swapouts() is not None
        self.loaded = self.enabled and agent.is_loaded()
        self.last = _swapouts() if self.enabled else None

    def wait(self, stop):
        if not self.enabled:
            return True
        paused = False
        while not stop():
            so, free = _swapouts(), _free_percent()
            mb = ((so or 0) - (self.last or 0)) * 16384 / 2 ** 20
            self.last = so
            if self.loaded and mb > self.swap_mb:
                why = "the system wrote %d MB to swap" % mb
            elif not self.loaded and free is not None and free < self.load_free:
                why = "%d%% memory free, %d%% needed to load the model without swapping" % (free, self.load_free)
            else:
                if paused:
                    self.log("resume (%s%% memory free)" % free)
                    self.on_change(False, "")
                self.loaded = True
                return True
            if not paused:
                self.log("pause: " + why)
                self.on_change(True, why)
                self.agent.unload()
                self.loaded, paused = False, True
            time.sleep(self.sleep)
            self.last = _swapouts()
        return False


# ------------------------------------------------------------------ settings and status (CLI, menu bar)

DISCOVER_DIR = os.environ.get("DORICO_BRIDGE_DISCOVER", os.path.expanduser("~/.dorico-bridge/discover"))
CONFIG_FILE = os.path.join(os.path.dirname(DISCOVER_DIR), "discover.json")
STATUS_FILE = os.path.join(DISCOVER_DIR, "current.json")


def load_config(path=None):
    """Defaults for `discover run` and the menu bar: {"corpus": [...], "agent", "until", "spec", "python",
    "pythonpath"}."""
    try:
        with open(path or CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(changes, path=None):
    """Merge `changes` into the settings. Also records how to start dorico-bridge (this Python and this
    package), so the menu bar can start a run without a shell."""
    c = load_config(path)
    c.update({k: v for k, v in changes.items() if v is not None})
    c["python"] = sys.executable
    c["pythonpath"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.environ.get("PATH"):                # so the menu bar finds command-line agents (claude, gemini, ...)
        c["path"] = os.environ["PATH"]
    path = path or CONFIG_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    return c


def _alive(pid):
    try:
        pid = int(pid)
    except (ValueError, TypeError):
        return False
    if sys.platform == "win32":                # os.kill(pid, 0) would send CTRL_C_EVENT on Windows
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:                    # exists, belongs to someone else
        return True
    except OSError:
        return False


def read_status(path=None):
    """The current or last run: {"state": running | paused | finished | failed, "pid", "out", "agent", "stats",
    "until", "note", "updated"}; a run whose process is gone without finishing counts as failed."""
    try:
        with open(path or STATUS_FILE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    if st.get("state") in ("running", "paused") and not _alive(st.get("pid")):
        st["state"], st["note"] = "failed", "the process ended without finishing (killed or crashed)"
    return st


def write_status(st, path=None):
    path = path or STATUS_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dict(st, updated=time.strftime("%Y-%m-%d %H:%M:%S")), f, ensure_ascii=False)
    os.replace(tmp, path)


def stop_current(path=None):
    """Ask the current run to stop (it finishes the step it is in and unloads a local model)."""
    st = read_status(path)
    if st.get("state") not in ("running", "paused") or not st.get("out"):
        return False
    open(os.path.join(st["out"], "STOP"), "w").close()
    return True


# ------------------------------------------------------------------ the loop

class AgentUnavailable(RuntimeError):
    """The agent cannot be reached or keeps failing: the run stops with this reason."""


def stop_on_sigterm():
    """`kill` (SIGTERM, e.g. "Stop now" in the menu bar) ends a run like Ctrl+C, so records and the status
    file are written first."""
    import contextlib
    import signal

    @contextlib.contextmanager
    def cm():
        def handler(*_):
            raise SystemExit(143)
        try:
            old = signal.signal(signal.SIGTERM, handler)
        except (ValueError, AttributeError):      # not the main thread, or no SIGTERM
            yield
            return
        try:
            yield
        finally:
            signal.signal(signal.SIGTERM, old)
    return cm()


class Discovery:
    """
    One session: ask the agent, check its candidate on a quick sample, feed back (up to `rounds` answers per
    try), check survivors on the whole corpus, record everything in out/candidates.jsonl and out/report.md.
    Stop at `until` (datetime), after `max_tries` tries or `max_calls` answers, or when a file STOP appears in out.
    """
    def __init__(self, agent, files, out, spec=None, quick=12, rounds=4, seed=None, log=None, status=None,
                 sample=None):
        self.agent, self.files, self.out, self.spec = agent, list(files), out, spec
        self.status_path = status            # None: no status file (tests, library use)
        self.rounds = rounds
        self.rnd = random.Random(seed)
        fixtures = [f for f in self.files if spec and os.path.dirname(f) == os.path.join(spec, "fixtures")]
        rest = [f for f in self.files if f not in fixtures]
        self.full = fixtures + stratified_sample(rest, sample - len(fixtures), seed) if sample else list(self.files)
        spread = stratified_sample(rest, max(0, quick - len(fixtures)), seed)     # many versions in the sample too
        self.quick = fixtures + spread
        self.samples = rest or fixtures
        os.makedirs(out, exist_ok=True)
        self._print = log
        self.stats = dict(tries=0, calls=0, abandoned=0, broken=0, full_fail=0, holds=0)
        self.known = []
        self.failed = None
        self.until = None

    def log(self, *a):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
        with open(os.path.join(self.out, "discover.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if self._print:
            self._print(line)

    def _stop(self, until, max_tries, max_calls):
        if os.path.exists(os.path.join(self.out, "STOP")):
            return "STOP file"
        if until and dt.datetime.now() > until - dt.timedelta(minutes=2):
            return "time is up"
        if max_tries and self.stats["tries"] >= max_tries:
            return "%d tries done" % max_tries
        if max_calls and self.agent.calls >= max_calls:
            return "%d answers used" % max_calls
        return None

    def status(self, state, note=""):
        if self.status_path:
            write_status({"state": state, "pid": os.getpid(), "out": os.path.abspath(self.out),
                          "agent": self.agent.made_with, "stats": self.stats, "note": note,
                          "until": self.until.strftime("%H:%M") if self.until else ""}, self.status_path)

    def run(self, until=None, max_tries=None, max_calls=None, focus=None, guard=None):
        max_calls = max_calls if max_calls is not None else self.agent.conf.get("max_calls")
        self.until = until
        guard = guard or MemoryGuard(self.agent, log=self.log,
                                     on_change=lambda p, why: self.status("paused" if p else "running", why))
        self.status("running")
        self.log("start: agent %s, %d files (checked on %d, quick sample %d), sandbox %s" % (
            self.agent.made_with, len(self.files), len(self.full), len(self.quick), sandbox()[0]))
        stop = lambda: self._stop(until, max_tries, max_calls)  # noqa: E731
        inner = lambda: self._stop(until, None, max_calls)       # noqa: E731  (a started try may finish)
        why = None
        with stop_on_sigterm():
            try:
                if guard.wait(stop):
                    self.preflight()
                    guard.loaded = guard.enabled and self.agent.is_loaded()          # the test loaded it
                while not stop():
                    if not guard.wait(stop):
                        break
                    self.one(focus, inner, guard)       # each try is written to candidates.jsonl when it ends
                    self.report()
                    self.status("running")
            except (KeyboardInterrupt, SystemExit):
                why = "stopped (interrupted; the try in progress is lost)"
            except AgentUnavailable as e:
                self.failed = str(e)
                self.log("FAILED: %s" % e)
            except Exception as e:  # noqa: BLE001 - a bug: say so, with the traceback in the log
                import traceback
                self.failed = "%s: %s" % (type(e).__name__, e)
                self.log("FAILED (bug in dorico-bridge, please report): %s\n%s" % (self.failed, traceback.format_exc()))
            finally:
                why = why or (self.failed and "failed: " + self.failed) or stop() or "done"
                self.agent.unload()
                self.report(finished=why)
                self.log("end (%s): %s" % (why, self.stats))
                self.status("failed" if self.failed else "finished", why)
        return self.stats

    def preflight(self):
        self.log("checking the agent ...")
        try:
            reply = self.agent.ask([{"role": "user", "content": "This is a connection test. Reply with the word OK."}])
        except Exception as e:  # noqa: BLE001
            raise AgentUnavailable("the agent %s does not answer: %s" % (self.agent.name, e))
        if not (reply or "").strip():
            raise AgentUnavailable("the agent %s answered with nothing" % self.agent.name)

    def one(self, focus, stop, guard):
        try:
            system, ask, path = prompt(self.samples, self.spec, focus, self.known, self.rnd)
        except ValueError as e:
            self.log("no focus: %s" % e)
            self.stats["tries"] += 1
            return
        self.stats["tries"] += 1
        self.log("try %d: %s" % (self.stats["tries"], path))
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": ask}]
        status, ans, quick, full = "broken", None, {}, {}
        for i in range(1, self.rounds + 1):
            if stop() or not guard.wait(stop):
                break
            try:
                t = time.time()
                text = self.agent.ask(msgs)
                self.log("  answer in %d s" % (time.time() - t))
            except Exception as e:  # noqa: BLE001 - one retry, then the run stops
                self.log("  agent error: %s (retrying once)" % e)
                time.sleep(20)
                try:
                    text = self.agent.ask(msgs)
                except Exception as e2:  # noqa: BLE001
                    raise AgentUnavailable("the agent %s stopped answering: %s" % (self.agent.name, e2))
            self.stats["calls"] += 1
            msgs.append({"role": "assistant", "content": text})
            a = parse_answer(text)
            if a is None:
                status = "abandoned"
                break
            if not a["code"] or not a["title"]:
                msgs.append({"role": "user", "content": FORM})
                continue
            ans = a
            quick = run_check(a["code"], self.quick, per_file=20, budget=900)
            fb = feedback(quick)
            self.log("  round %d: %s -> %s" % (i, a["title"][:70], quick.get("rejected") or
                     "pass %(pass)d fail %(fail)d skip %(skip)d error %(error)d examined %(examined)d" % quick))
            if fb is None:
                status = "holds-sample"
                break
            msgs.append({"role": "user", "content": fb})
        if status == "holds-sample":
            full = run_check(ans["code"], self.full, per_file=30, budget=3600)
            status = "holds" if feedback(full) is None else "holds-sample-only"
            self.log("  whole corpus: %s" % (full.get("rejected") or
                     "pass %(pass)d fail %(fail)d skip %(skip)d error %(error)d" % full))
        key = {"abandoned": "abandoned", "broken": "broken", "holds-sample-only": "full_fail", "holds": "holds"}
        self.stats[key[status]] += 1
        if ans:
            if status == "holds":
                self.known.append("(candidate) " + ans["title"])
            with open(os.path.join(self.out, "candidates.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(ans, time=time.strftime("%Y-%m-%d %H:%M"), status=status, focus=path,
                                        agent=self.agent.made_with, rounds=sum(m["role"] == "assistant" for m in msgs),
                                        sample=quick, corpus=full), ensure_ascii=False) + "\n")

    def report(self, finished=None):
        write_report(self.out, self.stats, len(self.full), finished)


def read_candidates(out):
    p = os.path.join(out, "candidates.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def write_report(out, stats=None, nfiles=0, finished=None):
    rows = read_candidates(out)
    holds = [(i, r) for i, r in enumerate(rows, 1) if r["status"] == "holds"]
    md = ["# Discovered candidate properties", "",
          "%s · corpus %d files · %s" % (time.strftime("%Y-%m-%d %H:%M"), nfiles,
                                         "finished (%s)" % finished if finished else "running"), ""]
    if stats:
        md += ["Tries %(tries)d · answers %(calls)d · abandoned %(abandoned)d · broken %(broken)d · failed on the "
               "whole corpus %(full_fail)d · **hold on every file: %(holds)d**" % stats, ""]
    md += ["Nothing here has been shared. Review each candidate (trivial? already in SPEC.md? worded as an "
           "observation?), then `dorico-bridge discover promote %s N` drafts the SPEC.md entry and the check."
           % out, ""]
    for i, r in holds:
        c = r["corpus"]
        md += ["## %d. %s" % (i, r["title"]), "", r["statement"], "",
               "- Why: %s" % r["why_useful"], "- Counter-example: %s" % r["counterexample"],
               "- Corpus: %d passed, %d skipped, %d instances; Dorico %s" % (
                   c["pass"], c["skip"], c["examined"], ", ".join(c.get("versions", [])) or "?"),
               "- Area `%s` · %s · %s · %d answers" % (r["focus"], r["agent"], r["time"], r["rounds"]), "",
               "```python", r["code"].rstrip(), "```", ""]
    near = [(i, r) for i, r in enumerate(rows, 1) if r["status"] == "holds-sample-only"]
    if near:
        md += ["## Held on the sample, not on the whole corpus", ""]
        md += ["- %d. **%s** (`%s`): %s" % (i, r["title"], r["focus"], "; ".join(r["corpus"].get("fails", [])[:2]))
               for i, r in near]
    text = "\n".join(md) + "\n"
    for name, body in (("report.md", text), ("report.html", md_to_html(text, "Discovered candidate properties"))):
        tmp = os.path.join(out, "." + name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(tmp, os.path.join(out, name))
    return os.path.join(out, "report.md")


_CSS = ("body{font:15px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:52em;margin:2em auto;"
        "padding:0 1em;color:#222}h1{font-size:1.6em}h2{font-size:1.2em;margin-top:2em;border-bottom:1px solid #ddd}"
        "code{background:#f3f3f3;padding:0 .2em;border-radius:3px}pre{background:#f6f6f6;padding:.8em;"
        "overflow:auto;border-radius:4px}pre code{background:none;padding:0}li{margin:.2em 0}"
        "@media(prefers-color-scheme:dark){body{background:#1e1e1e;color:#ddd}code,pre{background:#2a2a2a}"
        "h2{border-color:#444}}")


_FOLLOW = """<script>
(function () {   // reloaded while the run goes on: keep the reader's place, or follow the end like `tail -f`
  var k = "pos:" + location.pathname, s = null;
  try { s = JSON.parse(sessionStorage.getItem(k)); } catch (e) {}
  window.addEventListener("load", function () {
    var end = document.documentElement.scrollHeight;
    window.scrollTo(0, !s || s.atEnd ? end : s.y);
  });
  window.addEventListener("pagehide", function () {
    var atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 40;
    try { sessionStorage.setItem(k, JSON.stringify({ y: window.scrollY, atEnd: atEnd })); } catch (e) {}
  });
})();
</script>"""


def md_to_html(text, title="", refresh=None):
    """The small Markdown subset of the reports (headings, paragraphs, lists, code blocks, **bold**, `code`) as
    a self-contained HTML page, so a report opens in any browser. refresh: reload every N seconds (a report
    that is still being written); the page then keeps the reader's place, or follows the end."""
    import html

    def inline(s):
        s = html.escape(s, quote=False)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    out, para, in_list, in_code = [], [], False, False

    def flush():
        if para:
            out.append("<p>%s</p>" % inline(" ".join(para)))
            para.clear()
    for line in text.splitlines():
        if line.startswith("```"):
            flush()
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append("</code></pre>" if in_code else "<pre><code>")
            in_code = not in_code
        elif in_code:
            out.append(html.escape(line, quote=False))
        elif re.match(r"#{1,6} ", line):
            flush()
            level = len(line) - len(line.lstrip("#"))
            out.append("<h%d>%s</h%d>" % (level, inline(line[level + 1:]), level))
        elif line.startswith("- "):
            flush()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>%s</li>" % inline(line[2:]))
        elif not line.strip():
            flush()
            if in_list:
                out.append("</ul>")
                in_list = False
        else:
            para.append(line.strip())
    flush()
    if in_list:
        out.append("</ul>")
    body = "\n".join(out).replace("<pre><code>\n", "<pre><code>")
    head = ('<meta http-equiv="refresh" content="%d">%s' % (int(refresh), _FOLLOW)) if refresh else ""
    return ('<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>%s</title><style>%s</style>%s</head>'
            "<body>\n%s\n</body></html>\n" % (html.escape(title), _CSS, head, body))


def open_in_browser(path):
    """Open a local HTML report in the default browser (best-effort, non-blocking)."""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif os.name == "nt":
            os.startfile(path)
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ------------------------------------------------------------------ promote

def promote(out, n, private=None):
    """Draft a SPEC.md entry and a run.py check from candidate n (1-based) of a session. Writes
    out/promote-N.md and returns (path, problems): lines that may contain private terms."""
    rows = read_candidates(out)
    if not 1 <= n <= len(rows):
        raise ValueError("no candidate %d (the session has %d)" % (n, len(rows)))
    r = rows[n - 1]
    if r["status"] != "holds":
        raise ValueError("candidate %d did not hold on the whole corpus (%s)" % (n, r["status"]))
    vs = r["corpus"].get("versions", [])
    vrange = "%s–%s" % (vs[0], vs[-1]) if len(vs) > 1 else (vs[0] if vs else "?")
    body = r["code"].replace("def check(c)", "def _candidate(c)", 1).rstrip()
    md = ["# Draft from `dorico-bridge discover` (review before sharing)", "",
          "Made with: %s. Holds on %d files of a private corpus; no fixture yet, so `repro: pending`." % (
              r["agent"], r["corpus"]["pass"]), "",
          "## For SPEC.md", "", "### XXX-n · %s" % r["title"],
          "`Observed` · %s · fixture: none yet · check `XXX-n` · repro: pending" % vrange, "",
          r["statement"], "", "*Verify:* %s" % r["counterexample"], "",
          "## For experiments/run.py", "", "```python", "@check(\"XXX-n\")", "def _(c):",
          "    return \"%d instances\" % _candidate(c)", "", "", body, "```", "",
          "Next: pick the section and id, add both to dorico-file-format, run `python3 experiments/run.py "
          "--fixtures --only XXX-n`, then `dorico-bridge contribute --repo ../dorico-file-format --made-with "
          "\"%s\"`." % r["agent"]]
    text = "\n".join(md) + "\n"
    problems = []
    if private is not None:
        problems = [(line, hit) for line in text.splitlines() for hit in [private.find(line)] if hit]
    path = os.path.join(out, "promote-%d.md" % n)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path, problems


def default_out():
    return os.path.join(DISCOVER_DIR, time.strftime("%Y%m%d-%H%M"))


def parse_until(s):
    """'10:30' (next occurrence, local time) or an ISO date-time."""
    if not s:
        return None
    if re.fullmatch(r"\d{1,2}:\d{2}", s):
        h, m = (int(x) for x in s.split(":"))
        t = dt.datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
        return t if t > dt.datetime.now() else t + dt.timedelta(days=1)
    return dt.datetime.fromisoformat(s)
