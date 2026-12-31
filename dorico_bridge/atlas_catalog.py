"""Block 9: Searchable Dorico option catalog (API + UI labels + visual diff + Qwen summaries) & live setter."""

import json
import os
import re

from . import options_api as A
from . import status as DB
from . import discover as D
from . import terms as T


def resolve_atlas_dir(given=None):
    if given and os.path.isdir(given):
        return given
    conf = D.load_config() or {}
    d = A.atlas_dir(conf)
    if d and os.path.isdir(d):
        return d
    return None


def _tokens(s):
    return [t.lower() for t in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|[0-9]+", str(s or "")) if len(t) >= 2]


def _jsonl(path, key):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip().strip("\x00")
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get(key):
                    out[rec[key]] = rec
    except OSError:
        pass
    return out


def _stamp(root):
    st = []
    for rel in ("labels.json", "enriched/index.json", "api/engraving.json", "api/layout.json", "api/notation.json",
                "api/commands.json", "summaries", "enriched"):
        try:
            st.append(os.stat(os.path.join(root, rel)).st_mtime)
        except OSError:
            st.append(0)
    return tuple(st)


_CACHE = {}


def _atlas(root):
    """Everything find_option/find_command search, read once per atlas state: options with their labels, model
    summaries, aliases (English and Polish, enriched/index.json and items*.jsonl) and the command list."""
    key = (root, _stamp(root))
    if _CACHE.get("key") == key:
        return _CACHE
    labels = (DB._read_json(os.path.join(root, "labels.json")) or {}).get("labels") or {}
    diff_opts = (DB._read_json(os.path.join(root, "diff", "summary.json")) or {}).get("options") or {}
    summaries = {}
    sum_dir = os.path.join(root, "summaries")
    if os.path.isdir(sum_dir):
        for fname in sorted(os.listdir(sum_dir)):
            if fname.startswith("options") and fname.endswith(".jsonl") and not fname.startswith("."):
                summaries.update(_jsonl(os.path.join(sum_dir, fname), "path"))
    enriched = dict((DB._read_json(os.path.join(root, "enriched", "index.json")) or {}).get("items") or {})
    enr_dir = os.path.join(root, "enriched")
    if os.path.isdir(enr_dir):
        for fname in sorted(os.listdir(enr_dir)):
            if fname.startswith("items") and fname.endswith(".jsonl"):
                enriched.update(_jsonl(os.path.join(enr_dir, fname), "key"))
    options, docs = {}, []
    for ph in ("engraving", "layout", "notation"):
        for o in (DB._read_json(os.path.join(root, "api", ph + ".json")) or {}).get("options") or []:
            path = o.get("path") or ""
            if not path:
                continue
            lb, sm, en = labels.get(path) or {}, summaries.get(path) or {}, enriched.get("option:" + path) or {}
            options[path] = (ph, o, lb, sm, en, diff_opts.get(path) or {})
            docs.append((path, [(path, 1.0), (ph + " options", 0.3), (lb.get("label") or "", 0.6),
                                (sm.get("what_it_changes") or "", 0.6), (" ".join(sm.get("keywords") or []), 0.7),
                                (en.get("what_it_changes") or "", 0.6),
                                (" ".join(en.get("aliases_en") or []), 0.8),
                                (" ".join(en.get("aliases_pl") or []), 0.8)]))
    commands, cdocs = {}, []
    for c in (DB._read_json(os.path.join(root, "api", "commands.json")) or {}).get("commands") or []:
        if not c.get("name"):
            continue
        en = enriched.get("command:" + c["name"]) or {}
        commands[c["name"]] = c
        cdocs.append((c["name"], [(c["name"], 1.0), (c.get("displayName") or "", 1.0),
                                  (" ".join(en.get("aliases_en") or []), 0.8),
                                  (" ".join(en.get("aliases_pl") or []), 0.8)]))
    _CACHE.clear()
    _CACHE.update(key=key, options=options, commands=commands, oindex=T.Index(docs), cindex=T.Index(cdocs))
    return _CACHE


def find_option(query, atlas_dir=None, phase=None, limit=15):
    """Options of the atlas for a request in words, English or Polish, synonyms included (terms.py,
    data/synonyms.json): path, label, what it changes, values. Best first."""
    root = resolve_atlas_dir(atlas_dir)
    if not root:
        return []
    at = _atlas(root)
    want = None if not phase else phase.replace("options-", "")
    hits = []
    for score, path in at["oindex"].search(T.concepts(query), limit=max(1, int(limit)) * (4 if want else 1)):
        ph, o, lb, sm, en, df = at["options"][path]
        if want and ph != want:
            continue
        hits.append({
            "path": path,
            "phase": "options-" + ph,
            "score": score,
            "valueType": o.get("valueType") or "",
            "default": o.get("currentValue"),
            "enumValues": (o.get("enumValues") or [])[:12],
            "label": lb.get("label") or "",
            "manual_url": lb.get("manual_url") or "",
            "visible_on": df.get("visible_on") or [],
            "what_it_changes": sm.get("what_it_changes") or en.get("what_it_changes") or "",
            "when_to_use": sm.get("when_to_use") or en.get("when_to_use") or "",
        })
    return hits[:max(1, int(limit))]


def find_command(query, atlas_dir=None, limit=8):
    """Dorico commands (api/commands.json, 1090 in 6.2) for a request in words: name, menu text, and whether it
    opens a window ("..." in the menu text). Same matching and synonyms as find_option."""
    root = resolve_atlas_dir(atlas_dir)
    if not root:
        return []
    at = _atlas(root)
    out = []
    for score, name in at["cindex"].search(T.concepts(query), limit=max(1, int(limit))):
        c = at["commands"][name]
        dn = c.get("displayName") or ""
        out.append({"command": name, "menu": dn, "dialog": dn.endswith("...") or dn.endswith("\u2026"),
                    "score": score})
    return out


def set_option_live(hs, kind, path, value, layout_id=0, flow_id=0):
    """Set an Engraving, Layout, or Notation option on the active Dorico project via Remote Control API.
    Dorico answers kOK to a path, a value or an id that is wrong (KNOWLEDGE LIVE-86, LIVE-87, LIVE-93), so all three
    are checked here first and nothing is sent when one of them is wrong; "applied" says whether the option holds
    the value afterwards, and "ok" is true only then."""
    if kind not in A.KINDS:
        raise ValueError("kind must be engraving, layout, or notation")
    st = (hs.remote([{"message": "getstatus"}]) or [{}])[0] or {}
    score_id = st.get("activeOpenScoreID", st.get("openScoreID", 0))
    get_req = {"message": "getoptions", "optionsType": A.KINDS[kind]}
    if kind == "layout":
        get_req["layoutID"] = int(layout_id)
    elif kind == "notation":
        get_req["flowID"] = int(flow_id)
    listed = (hs.remote([get_req]) or [{}])[0] or {}
    before = {o["path"]: o for o in listed.get("options", [])}
    res = {"ok": False, "kind": kind, "path": path, "requested": str(value)}
    if not before:
        why = listed.get("detail") or listed.get("code") or "no answer"
        what = {"layout": "layout %s" % layout_id, "notation": "flow %s" % flow_id}.get(kind, "the project")
        return dict(res, code=why, error="getoptions listed no %s options (%s): is a project open, and does %s "
                    "exist? Nothing was sent: an id that does not exist stops Dorico behind a dialog (LIVE-87)."
                    % (kind, why, what))
    opt = before.get(path)
    if not opt:
        import difflib
        return dict(res, code="unknown path", error="no %s option has this path; Dorico would answer kOK and change "
                    "nothing (LIVE-86). Nothing was sent." % kind,
                    did_you_mean=difflib.get_close_matches(path, list(before), n=5, cutoff=0.5))
    if path in A.SKIPPED_PATHS:
        return dict(res, code="refused", error="setting %s crashes Dorico (LIVE-38). Nothing was sent." % path)
    vtype = opt.get("valueType")
    try:
        sent = A.check_value(opt, value)
    except ValueError as e:
        return dict(res, code="wrong value", error="%s (type %s). Dorico would answer kOK and set something else "
                    "(LIVE-93). Nothing was sent." % (e, vtype), valueType=vtype, enumValues=opt.get("enumValues"),
                    currentValue=opt.get("currentValue"))
    cmd = A.set_command(kind, path, vtype, sent, score_id, layout_id=int(layout_id), flow_id=int(flow_id))
    r = (hs.remote([{"message": "command", "command": cmd}]) or [{}])[0] or {}
    after = {o["path"]: o for o in ((hs.remote([get_req]) or [{}])[0] or {}).get("options", [])}
    cur = (after.get(path) or {}).get("currentValue")
    applied = cur is not None and A.same(vtype, cur, sent)
    return dict(res, ok=r.get("code") == "kOK" and applied, code=r.get("detail") or r.get("code") or "?", sent=sent,
                previousValue=opt.get("currentValue"), currentValue=cur, applied=applied)
