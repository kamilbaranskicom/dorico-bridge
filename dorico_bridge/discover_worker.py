"""
Runs one candidate check for dorico_bridge.discover.run_check, in a separate process (and in a sandbox where
the system has one). Reads {"code", "files", "per_file"} as JSON from stdin. Prints one JSON line.
Read-only: restricted built-ins, imports limited to dorico_bridge.discover.ALLOWED_IMPORTS and given as
stand-ins without the modules they import themselves. These layers catch mistakes; the sandbox around this
process is the security boundary (see dorico_bridge.discover).
"""
import builtins
import json
import os
import signal
import sys
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge.discover import ALLOWED_IMPORTS, Ctx, Skip, expect, validate  # noqa: E402

SAFE = ("len range int str float bool sorted set frozenset dict list tuple min max sum any all enumerate zip "
        "isinstance abs round map filter reversed repr hex ord chr divmod iter next print bytes bytearray format "
        "hash slice Exception AssertionError ValueError KeyError IndexError TypeError ZeroDivisionError "
        "StopIteration AttributeError ArithmeticError LookupError True False None").split()


# names of allowed modules that stay out of reach: attribute access by name
HIDDEN = {"operator": {"attrgetter", "methodcaller", "call"}, "string": {"Formatter"}}


def _proxy(mod, seen=None):
    """A stand-in for an allowed module: its public names, without the other modules it imported (fractions.sys,
    statistics.random, re.enum, ...) and without HIDDEN. Sub-modules of the same package become stand-ins too."""
    seen = {} if seen is None else seen
    if mod.__name__ in seen:
        return seen[mod.__name__]
    ns = types.SimpleNamespace()
    seen[mod.__name__] = ns
    top = mod.__name__.split(".")[0]
    hide = HIDDEN.get(top, set())
    for k, v in list(vars(mod).items()):
        if k.startswith("_") or k in hide:
            continue
        if isinstance(v, types.ModuleType):
            if v.__name__.startswith(top + "."):
                setattr(ns, k, _proxy(v, seen))
            continue
        setattr(ns, k, v)
    return ns


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError("import of %s is not allowed" % name)
    m = __import__(name, None, None, fromlist or (), 0)
    return _proxy(m if fromlist else sys.modules[name.split(".")[0]])


class _Timeout(Exception):
    pass


def _alarm(*_):
    raise _Timeout()


def edit_main(a):
    """{"edit": true, "code", "src", "out"}: apply edit(d, lib) to src and write out (in a temporary folder)."""
    from dorico_bridge.experiments import validate_edit
    from dorico_bridge.dtn import Doc
    problem = validate_edit(a["code"])
    if problem:
        print(json.dumps({"error": problem}))
        return
    b = {n: getattr(builtins, n) for n in SAFE if hasattr(builtins, n)}
    b["__import__"] = _import
    ns = {"__builtins__": b, "__name__": "candidate"}
    try:
        exec(compile(a["code"], "edit", "exec"), ns)
        d, lib = Doc(a["src"], "score.dtn"), Doc(a["src"], "scorelibrary.dtn")
        ns["edit"](d, lib)
        d.save(a["out"], lib)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": "%s: %s" % (type(e).__name__, str(e)[:400])}))
        return
    print(json.dumps({"ok": True}))


def main():
    a = json.loads(sys.stdin.read())
    if a.get("edit"):
        return edit_main(a)
    code, files, per = a["code"], a["files"], int(a.get("per_file", 20))
    problem = validate(code)
    if problem:
        print(json.dumps({"rejected": problem}))
        return
    b = {n: getattr(builtins, n) for n in SAFE if hasattr(builtins, n)}
    b["__import__"] = _import
    ns = {"__builtins__": b, "__name__": "candidate", "expect": expect, "Skip": Skip}
    try:
        exec(compile(code, "candidate", "exec"), ns)
        f = ns["check"]
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"rejected": "does not run: %s: %s" % (type(e).__name__, e)}))
        return
    r = {"pass": 0, "fail": 0, "skip": 0, "error": 0, "examined": 0, "files": len(files), "fails": [],
         "errors": [], "versions": []}
    versions = set()
    alarm = hasattr(signal, "SIGALRM")
    if alarm:
        signal.signal(signal.SIGALRM, _alarm)
    t0 = time.time()
    for p in files:
        name = os.path.basename(p)
        try:
            if alarm:
                signal.alarm(per)
            c = Ctx(p)
            n = f(c)
            r["pass"] += 1
            r["examined"] += n if isinstance(n, int) and not isinstance(n, bool) else 0
            versions.add(c.scoreinfo("lastSavedVersion") or "?")
        except Skip:
            r["skip"] += 1
        except AssertionError as e:
            r["fail"] += 1
            if len(r["fails"]) < 6:
                r["fails"].append("%s: %s" % (name, str(e)[:300]))
        except _Timeout:
            r["error"] += 1
            if len(r["errors"]) < 4:
                r["errors"].append("%s: slower than %d s" % (name, per))
        except Exception as e:  # noqa: BLE001
            r["error"] += 1
            if len(r["errors"]) < 4:
                r["errors"].append("%s: %s: %s" % (name, type(e).__name__, str(e)[:300]))
        finally:
            if alarm:
                signal.alarm(0)
    key = lambda v: [int(x) if x.isdigit() else 0 for x in v.split(".")]  # noqa: E731
    r["versions"] = sorted(versions, key=key)
    r["seconds"] = round(time.time() - t0, 1)
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
