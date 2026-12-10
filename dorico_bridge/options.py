"""
Read, search, and edit Dorico option trees across all five domains in score.dtn, and look up local
Dorico UI labels and manual help links from the installed application bundle (read-only, never
bundled into the repository):

  engraving   kScore/scoreOptions/engravingOptions
  layout      kScore/layouts/array/layout[layoutName=target]/layoutOptions
  notation    kScore/flows/array/flow[idx]/notationOptions
  playback    kScore/scoreOptions/playbackOptions
  note-input  kScore/scoreOptions/noteInputOptions
"""
import json
import os
import struct

from . import layout as _lay

OPTION_KINDS = ("engraving", "layout", "notation", "playback", "note-input")
HELP_BASE_URL = "https://archive.steinberg.help/dorico/v6/en"


def _score_options_node(d, name):
    so = d.child(d.root, "scoreOptions")
    n = d.child(so, name) if so is not None else None
    if n is None:
        raise KeyError("missing scoreOptions/%s in score.dtn" % name)
    return n


def _targets(d, kind, target=None):
    """Return [(target_label, option_root_node), ...] for the given domain and optional target selector."""
    if kind not in OPTION_KINDS:
        raise ValueError("unknown option kind %r (choose from %s)" % (kind, ", ".join(OPTION_KINDS)))
    if kind == "engraving":
        return [("score", _score_options_node(d, "engravingOptions"))]
    if kind == "playback":
        return [("score", _score_options_node(d, "playbackOptions"))]
    if kind == "note-input":
        return [("score", _score_options_node(d, "noteInputOptions"))]
    if kind == "layout":
        if target is None:
            ls = d.find("layout")
            if not ls:
                raise KeyError("no layouts in project")
            return [(d.get(ls[0], "layoutName") or "layout 0", d.child(ls[0], "layoutOptions"))]
        return [(name, d.child(_lay._layout(d, name), "layoutOptions")) for name in _lay._select(d, target)]
    # kind == "notation"
    flows = d.find("flow")
    if not flows:
        raise KeyError("no flows in project")
    if target in (None, ""):
        selected = [0]
    elif str(target) in ("*", "all"):
        selected = list(range(len(flows)))
    else:
        selected = [int(x.strip()) - 1 for x in str(target).split(",")]
    out = []
    for idx in selected:
        if idx < 0 or idx >= len(flows):
            raise IndexError("flow %d out of range (1..%d)" % (idx + 1, len(flows)))
        f = flows[idx]
        no = d.child(f, "notationOptions")
        if no is None:
            raise KeyError("flow %d has no notationOptions" % (idx + 1))
        fname = d.get(f, "flowName") or ("flow %d" % (idx + 1))
        out.append(("flow %d (%s)" % (idx + 1, fname), no))
    return out


def _count_leaves(d, node):
    return sum(1 for x in d.walk(node) if x[0] == "a")


def list_groups(d, kind, target=None):
    """Top-level groups / scalar options under an option root: [{'group', 'options'}]."""
    _, root = _targets(d, kind, target)[0]
    out = []
    for c in d.children(root):
        out.append({"group": d.name(c), "options": 1 if c[0] == "a" else _count_leaves(d, c)})
    return out


def get_option(d, kind, path="", target=None):
    """Read an option value or nested dict from one domain (path '' = whole domain)."""
    _, root = _targets(d, kind, target)[0]
    n = _lay._node(d, root, path) if path else root
    return _lay._tree(d, n)


def set_option(d, kind, path, value, target=None):
    """Set an existing scalar option across all matching targets in a domain. Returns [(target, old, new)]."""
    out = []
    for label, root in _targets(d, kind, target):
        n = _lay._node(d, root, path)
        if n[0] != "a":
            raise ValueError("%s is a group, not a value; options there: %s"
                             % (path, ", ".join(d.name(c) for c in d.children(n))))
        old = d.val(n)
        val = str(value)
        if (old.startswith("k") and (old[1:2].isupper() or old[1:2].isdigit())
                and not (val.startswith("k") and (val[1:2].isupper() or val[1:2].isdigit()))):
            raise ValueError("%s takes a Dorico enum name such as %s, not %r" % (path, old, val))
        if old in ("true", "false") and val not in ("true", "false"):
            raise ValueError("%s takes true or false" % path)
        n[2] = d.value(val)
        out.append((label, old, val))
    return out


def search_options(d, query, kind="all", target=None, limit=200):
    """Case-insensitive substring search over option paths and values across one or all 5 domains."""
    q = (query or "").strip().lower()
    kinds = OPTION_KINDS if kind in ("all", "", None) else (kind,)
    hits = []
    for k in kinds:
        for tlabel, root in _targets(d, k, target):
            def walk(node, prefix):
                if len(hits) >= limit:
                    return
                for c in d.children(node):
                    p = "%s/%s" % (prefix, d.name(c)) if prefix else d.name(c)
                    if c[0] == "a":
                        v = d.val(c)
                        if not q or q in p.lower() or q in str(v).lower():
                            hits.append({"kind": k, "target": tlabel, "path": p, "value": v})
                            if len(hits) >= limit:
                                return
                    elif c[0] == "n":
                        walk(c, p)
                    elif c[0] == "l":
                        vals = [d.val(x) if x[0] == "a" else "..." for x in d.children(c)[:8]]
                        if not q or q in p.lower() or any(q in str(x).lower() for x in vals):
                            hits.append({"kind": k, "target": tlabel, "path": p, "value": vals})
                            if len(hits) >= limit:
                                return
            walk(root, "")
    return hits


# ------------------------------------------------------------------ local Dorico app UI & manual

def find_dorico_app(app_path=None):
    """Locate the local Dorico .app bundle if installed (used read-only)."""
    candidates = [app_path] if app_path else [
        "/Applications/Dorico 6.app",
        "/Applications/Dorico 5.app",
        "/Applications/Dorico 4.app",
    ]
    for p in candidates:
        if p and os.path.isdir(p):
            return p
    return None


def _read_qm_str(buf, pos, utf16):
    if pos + 4 > len(buf):
        return "", len(buf)
    ln = struct.unpack(">I", buf[pos:pos + 4])[0]
    pos += 4
    if ln == 0xFFFFFFFF:
        return "", pos
    end = min(len(buf), pos + ln)
    return buf[pos:end].decode("utf-16-be" if utf16 else "utf-8", "replace"), end


def parse_qm_strings(qm_path):
    """Parse a Qt .qm localization binary into {context: [strings...]} without Qt dependencies."""
    with open(qm_path, "rb") as f:
        raw = f.read()
    magic = bytes([0x3C, 0xB8, 0x64, 0x18, 0xCA, 0xEF, 0x9C, 0x95, 0xCD, 0x21, 0x1C, 0xBF, 0x60, 0xA1, 0xBD, 0xDD])
    if raw[:16] != magic:
        raise ValueError("%s: not a Qt .qm file" % qm_path)
    pos, msgs = 16, b""
    while pos + 5 <= len(raw):
        tag = raw[pos]
        ln = struct.unpack(">I", raw[pos + 1:pos + 5])[0]
        sec = raw[pos + 5:pos + 5 + ln]
        pos += 5 + ln
        if tag == 0x69:
            msgs = sec
            break
    out = {}
    p, n = 0, len(msgs)
    while p < n:
        ctx = src = tr = ""
        while p < n:
            t = msgs[p]
            p += 1
            if t == 1:
                break
            elif t == 2:
                src, p = _read_qm_str(msgs, p, True)
            elif t == 3:
                tr, p = _read_qm_str(msgs, p, True)
            elif t == 4:
                ctx, p = _read_qm_str(msgs, p, True)
            elif t == 5:
                p += 4
            elif t == 6:
                src, p = _read_qm_str(msgs, p, False)
            elif t == 7:
                ctx, p = _read_qm_str(msgs, p, False)
            elif t == 8:
                _, p = _read_qm_str(msgs, p, False)
            else:
                p = n
                break
        text = tr or src
        if text:
            out.setdefault(ctx or "", []).append(text)
    return out


def help_connections(app_path=None):
    """Read local helpconnections.json mapping Dorico helpIDs to manual topic paths/URLs."""
    app = find_dorico_app(app_path)
    if not app:
        return []
    hp = os.path.join(app, "Contents", "Resources", "helpconnections.json")
    if not os.path.isfile(hp):
        return []
    with open(hp, encoding="utf-8") as f:
        rows = json.load(f)
    out = []
    for r in rows:
        hid = r.get("helpID") or ""
        conn = r.get("connection") or ""
        url = (HELP_BASE_URL + conn) if conn.startswith("/") else conn
        out.append({"help_id": hid, "path": conn, "url": url})
    return out


def search_dorico_ui(query, app_path=None, limit=60):
    """Search local Dorico strings_en.qm contexts/labels and helpconnections.json (read-only)."""
    app = find_dorico_app(app_path)
    if not app:
        return {"app": None, "contexts": [], "help_links": []}
    q = (query or "").strip().lower()
    ctxs = []
    qm = os.path.join(app, "Contents", "Resources", "l10n", "strings_en.qm")
    if os.path.isfile(qm):
        by_ctx = parse_qm_strings(qm)
        for ctx, strings in sorted(by_ctx.items()):
            ctx_hit = q in ctx.lower()
            matches = [s for s in strings if ctx_hit or q in s.lower()]
            if matches:
                ctxs.append({"context": ctx, "matches": matches[:25]})
                if len(ctxs) >= limit:
                    break
    help_links = [h for h in help_connections(app) if q in h["help_id"].lower() or q in h["path"].lower()][:limit]
    return {"app": app, "contexts": ctxs, "help_links": help_links}
