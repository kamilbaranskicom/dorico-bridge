"""Block 9: Searchable Dorico option catalog (API + UI labels + visual diff + Qwen summaries) & live setter."""

import json
import os
import re

from . import options_api as A
from . import status as DB
from . import discover as D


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


def find_option(query, atlas_dir=None, phase=None, limit=15):
    """Search Options Atlas knowledge across API dumps, UI labels, visual diff visibility, and summaries."""
    root = resolve_atlas_dir(atlas_dir)
    if not root:
        return []
    q = (query or "").strip().lower()
    qtoks = set(_tokens(q))

    labels = (DB._read_json(os.path.join(root, "labels.json")) or {}).get("labels") or {}
    diff_opts = (DB._read_json(os.path.join(root, "diff", "summary.json")) or {}).get("options") or {}
    summaries = {}
    sum_dir = os.path.join(root, "summaries")
    if os.path.isdir(sum_dir):
        for fname in sorted(os.listdir(sum_dir)):
            if not fname.startswith("options") or not fname.endswith(".jsonl") or fname.startswith("."):
                continue
            try:
                with open(os.path.join(sum_dir, fname), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        s = line.strip().strip("\x00")
                        if not s:
                            continue
                        try:
                            rec = json.loads(s)
                        except ValueError:
                            continue
                        if isinstance(rec, dict) and rec.get("path"):
                            summaries[rec["path"]] = rec
            except OSError:
                pass

    enriched = {}
    enr_dir = os.path.join(root, "enriched")
    if os.path.isdir(enr_dir):
        for fname in sorted(os.listdir(enr_dir)):
            if not fname.startswith("items") or not fname.endswith(".jsonl") or fname.startswith("."):
                continue
            try:
                with open(os.path.join(enr_dir, fname), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        s = line.strip().strip("\x00")
                        if not s:
                            continue
                        try:
                            rec = json.loads(s)
                        except ValueError:
                            continue
                        if isinstance(rec, dict) and rec.get("key"):
                            enriched[rec["key"]] = rec
            except OSError:
                pass

    phases = ("engraving", "layout", "notation") if not phase else (phase.replace("options-", ""),)
    hits = []
    for ph in phases:
        ap = os.path.join(root, "api", ph + ".json")
        opts = (DB._read_json(ap) or {}).get("options") or []
        for o in opts:
            path = o.get("path") or ""
            if not path:
                continue
            lb = labels.get(path) or {}
            df = diff_opts.get(path) or {}
            sm = summaries.get(path) or {}
            en = enriched.get("option:" + path) or {}
            hay = " ".join([
                path,
                lb.get("label") or "",
                sm.get("what_it_changes") or "",
                sm.get("when_to_use") or "",
                " ".join(sm.get("keywords") or []),
                " ".join(en.get("aliases_en") or []),
                " ".join(en.get("aliases_pl") or []),
            ]).lower()
            score = 0.0
            if q and q in path.lower():
                score += 6.0
            if q and q in (lb.get("label") or "").lower():
                score += 5.0
            if q and q in hay:
                score += 3.0
            htoks = set(_tokens(hay))
            if qtoks:
                overlap = len(qtoks & htoks)
                if overlap == 0 and score == 0:
                    continue
                score += 2.0 * overlap / float(len(qtoks))
            if df.get("changed_trials", 0) > 0:
                score += 0.5
            if score <= 0:
                continue
            hits.append({
                "path": path,
                "phase": "options-" + ph,
                "score": round(score, 2),
                "valueType": o.get("valueType") or "",
                "default": o.get("currentValue"),
                "enumValues": (o.get("enumValues") or [])[:12],
                "label": lb.get("label") or "",
                "manual_url": lb.get("manual_url") or "",
                "visible_on": df.get("visible_on") or [],
                "what_it_changes": sm.get("what_it_changes") or "",
                "when_to_use": sm.get("when_to_use") or "",
            })
    hits.sort(key=lambda x: (-x["score"], x["path"]))
    return hits[:max(1, int(limit))]


def set_option_live(hs, kind, path, value, layout_id=0, flow_id=0):
    """Set an Engraving, Layout, or Notation option on the active Dorico project via Remote Control API."""
    if kind not in A.KINDS:
        raise ValueError("kind must be engraving, layout, or notation")
    st = (hs.remote([{"message": "getstatus"}]) or [{}])[0] or {}
    score_id = st.get("activeOpenScoreID", st.get("openScoreID", 0))
    get_req = {"message": "getoptions", "optionsType": A.KINDS[kind]}
    if kind == "layout":
        get_req["layoutID"] = int(layout_id)
    elif kind == "notation":
        get_req["flowID"] = int(flow_id)
    before = {o["path"]: o for o in ((hs.remote([get_req]) or [{}])[0] or {}).get("options", [])}
    vtype = (before.get(path) or {}).get("valueType")
    if not vtype:
        sval = str(value).lower()
        vtype = "kBool" if sval in ("true", "false") else ("kInt" if sval.lstrip("-").isdigit() else "kEnum")
    cmd = A.set_command(kind, path, vtype, value, score_id, layout_id=int(layout_id), flow_id=int(flow_id))
    r = (hs.remote([{"message": "command", "command": cmd}]) or [{}])[0] or {}
    after = {o["path"]: o for o in ((hs.remote([get_req]) or [{}])[0] or {}).get("options", [])}
    cur = (after.get(path) or {}).get("currentValue")
    return {
        "ok": r.get("code") == "kOK",
        "code": r.get("detail") or r.get("code") or "?",
        "kind": kind,
        "path": path,
        "requested": str(value),
        "currentValue": cur,
    }
