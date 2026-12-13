"""
Plugins: capabilities and verbs that live outside this repository.

A plugin is a Python file in a plugin folder, or a package that declares the entry point group
`dorico_bridge.capabilities`. It may define:

    CAPABILITIES = [ {"id": ..., "title": ..., "layer": "file"|"live"|"learn", "status": ..., "entry": ...}, ... ]
    VERBS        = [ {"id": ..., "title": ..., "intent": [...], "offline": "<capability id>",
                      "live": "<capability id>", "verify": "...", "params": {...}}, ... ]

Both may also be functions returning such lists. Items from plugins default to scope "private": they show up in
`caps`, `find` and the MCP tools on this computer and are never part of this repository. This is how private
workflows (a studio's own scripts, a house style) sit next to the public tools without being published.

Plugin folders: ~/.dorico-bridge/plugins, every folder in DORICO_BRIDGE_PLUGINS (separated like PATH) and the
"plugins" list in ~/.dorico-bridge/discover.json (folders or single .py files, e.g. a private repository's
`dorico_bridge_plugin.py`; `dorico-bridge caps --add-plugin PATH` adds one).
Plugins are code run by the bridge: put only your own or trusted files there.
"""
import importlib.util
import os
import re

GROUP = "dorico_bridge.capabilities"
_loaded = None


def plugin_dirs():
    dirs = [os.path.expanduser("~/.dorico-bridge/plugins")]
    for d in (os.environ.get("DORICO_BRIDGE_PLUGINS") or "").split(os.pathsep):
        if d.strip():
            dirs.append(os.path.expanduser(d.strip()))
    try:
        from .discover import load_config
        for d in load_config().get("plugins") or []:
            dirs.append(os.path.expanduser(str(d)))
    except Exception:
        pass
    seen, out = set(), []
    for d in dirs:
        k = os.path.normcase(os.path.abspath(d))
        if k not in seen:
            seen.add(k)
            out.append(d)
    return out


def _items(obj, name):
    v = getattr(obj, name, None) if not isinstance(obj, dict) else obj.get(name.lower(), obj.get(name))
    if callable(v):
        v = v()
    return [dict(x) if isinstance(x, dict) else _asdict(x) for x in (v or [])]


def _asdict(x):
    from dataclasses import asdict, is_dataclass
    return asdict(x) if is_dataclass(x) else dict(vars(x))


def _take(res, obj, source):
    for kind in ("CAPABILITIES", "VERBS"):
        for it in _items(obj, kind):
            if not it.get("id"):
                res["errors"].append("%s: %s item without id" % (source, kind.lower()))
                continue
            it.setdefault("scope", "private")
            it["source"] = source
            res[kind.lower()].append(it)


def _entry_points():
    try:
        from importlib.metadata import entry_points
    except ImportError:          # pragma: no cover
        return []
    eps = entry_points()
    if hasattr(eps, "select"):
        return list(eps.select(group=GROUP))
    return list(eps.get(GROUP, []))   # pragma: no cover  (Python < 3.10 style)


def load(reload=False, dirs=None, entry_points=True):
    """All plugin capabilities and verbs: {"capabilities", "verbs", "sources", "errors"}. Broken plugins are
    reported in "errors" and skipped; they never stop the bridge."""
    global _loaded
    if _loaded is not None and not reload and dirs is None:
        return _loaded
    res = {"capabilities": [], "verbs": [], "sources": [], "errors": []}
    files = []
    for d in (dirs if dirs is not None else plugin_dirs()):
        if os.path.isfile(d) and d.endswith(".py"):
            files.append((os.path.basename(d), d))
        elif os.path.isdir(d):
            files += [(fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                      if fn.endswith(".py") and not fn.startswith(("_", "."))]
    for fn, path in files:
        name = fn[:-3]
        if name == "dorico_bridge_plugin":      # the usual name in a repository: call it after the repository
            name = os.path.basename(os.path.dirname(os.path.abspath(path))) or name
        source = "plugin:" + name
        try:
            spec = importlib.util.spec_from_file_location("dorico_bridge_plugin_" + re.sub(r"\W", "_", name), path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _take(res, mod, source)
            res["sources"].append({"source": source, "path": path})
        except Exception as e:          # a broken plugin must not break the bridge
            res["errors"].append("%s: %s: %s" % (path, type(e).__name__, e))
    if entry_points:
        for ep in _entry_points():
            source = "entry:" + ep.name
            try:
                obj = ep.load()
                if callable(obj) and not hasattr(obj, "CAPABILITIES") and not hasattr(obj, "VERBS"):
                    obj = obj()
                _take(res, obj, source)
                res["sources"].append({"source": source, "path": getattr(ep, "value", "")})
            except Exception as e:
                res["errors"].append("%s: %s: %s" % (source, type(e).__name__, e))
    if dirs is None:
        _loaded = res
    return res


def add_plugin(path):
    """Remember a plugin file or folder in ~/.dorico-bridge/discover.json ("plugins"). Only that key changes:
    the Python and paths the menu bar uses to start runs stay as they are."""
    import json
    from .discover import CONFIG_FILE, load_config
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    c = load_config()
    cur = list(c.get("plugins") or [])
    if path not in cur:
        cur.append(path)
        c["plugins"] = cur
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=1, ensure_ascii=False)
        os.replace(tmp, CONFIG_FILE)
    return cur
