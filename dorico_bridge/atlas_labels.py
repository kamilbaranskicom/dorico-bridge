"""Block 2b offline pipeline: attach Dorico UI strings and manual links to every option path."""

import json
import os
import re
import time

from . import dashboard as DB
from . import options as OPT

_STOP_TOKENS = frozenset({"options", "option", "engraving", "layout", "notation", "default", "enable", "show", "use", "is"})


def _tokens(text):
    raw = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|[0-9]+", str(text or ""))
    out = []
    for t in raw:
        tl = t.lower()
        if len(tl) >= 2 and tl not in _STOP_TOKENS:
            out.append(tl)
    return out


def _clean_label(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _build_index(by_ctx, help_links):
    token_map = {}
    entries = []
    for ctx, strings in sorted((by_ctx or {}).items()):
        ctx_toks = set(_tokens(ctx))
        for s in strings:
            lbl = _clean_label(s)
            if not lbl or len(lbl) > 160:
                continue
            toks = set(_tokens(lbl)) | ctx_toks
            if not toks:
                continue
            eid = len(entries)
            entries.append((ctx, lbl, toks, set(_tokens(lbl))))
            for tk in toks:
                token_map.setdefault(tk, []).append(eid)

    help_idx = []
    for h in help_links or []:
        hid = h.get("help_id") or ""
        url = h.get("url") or ""
        htoks = set(_tokens(hid)) | set(_tokens(h.get("path") or ""))
        if url and htoks:
            help_idx.append((hid, url, htoks))
    return entries, token_map, help_idx


def _best_match(path, entries, token_map, help_idx):
    parts = str(path).split(".", 1)
    cat = parts[0] if len(parts) > 1 else ""
    leaf = parts[-1]
    leaf_toks = set(_tokens(leaf))
    cat_toks = set(_tokens(cat))
    all_toks = leaf_toks | cat_toks
    if not all_toks:
        return None, "", "", 0.0

    cand_hits = {}
    for tk in leaf_toks or cat_toks:
        for eid in token_map.get(tk, ()):
            cand_hits[eid] = cand_hits.get(eid, 0) + 1

    best_score = 0.0
    best_ctx = ""
    best_lbl = ""
    for eid, hits in cand_hits.items():
        if hits == 0:
            continue
        ctx, lbl, etoks, lbl_toks = entries[eid]
        leaf_overlap = len(leaf_toks & lbl_toks)
        if not leaf_overlap and not (cat_toks & etoks):
            continue
        union = len(all_toks | etoks) or 1
        score = (2.0 * leaf_overlap + len(all_toks & etoks)) / float(union + 0.1 * len(lbl_toks))
        if score > best_score:
            best_score = score
            best_ctx = ctx
            best_lbl = lbl

    best_url = ""
    best_hscore = 0
    for _hid, url, htoks in help_idx:
        sc = len(cat_toks & htoks) * 2 + len(leaf_toks & htoks)
        if sc > best_hscore:
            best_hscore = sc
            best_url = url

    return best_lbl, best_ctx, best_url, round(best_score, 3)


def build_labels(atlas, www=None, app_path=None, log=print, qm_strings=None, help_links=None):
    """Map option paths in <atlas>/api/*.json to Dorico UI strings and manual links into <atlas>/labels.json."""
    api_dir = os.path.join(atlas, "api")
    if qm_strings is None or help_links is None:
        app = OPT.find_dorico_app(app_path)
        if qm_strings is None:
            qm = os.path.join(app, "Contents", "Resources", "l10n", "strings_en.qm") if app else None
            qm_strings = OPT.parse_qm_strings(qm) if (qm and os.path.isfile(qm)) else {}
        if help_links is None:
            help_links = OPT.help_connections(app) if app else []

    entries, token_map, help_idx = _build_index(qm_strings, help_links)
    labels = {}
    matched = 0
    for phase in ("engraving", "layout", "notation"):
        p = os.path.join(api_dir, phase + ".json")
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            opts = json.load(f).get("options") or []
        for o in opts:
            path = o.get("path") or ""
            if not path:
                continue
            lbl, ctx, url, score = _best_match(path, entries, token_map, help_idx)
            if lbl:
                matched += 1
            labels[path] = {
                "phase": "options-" + phase,
                "category": path.split(".", 1)[0],
                "label": lbl or "",
                "context": ctx,
                "manual_url": url,
                "score": score,
            }

    out = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "total": len(labels), "matched": matched, "labels": labels}
    DB._atomic_json(os.path.join(atlas, "labels.json"), out)
    if www and os.path.isdir(www):
        try:
            DB.update_stage(
                www, "block-2-merge-labels",
                status="done",
                progress="%d / %d matched" % (matched, len(labels)),
                note="Attached UI strings and manual URLs into atlas/labels.json",
            )
        except (OSError, ValueError):
            pass
    log("atlas labels: %d/%d options matched" % (matched, len(labels)))
    return out
