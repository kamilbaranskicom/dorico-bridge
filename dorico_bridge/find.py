"""
find: one search over everything the bridge knows, in English or Polish.

    find("system breaks in the piano part")      # or the same request in Polish
    -> verbs with their ways (offline / live, status, ready command) and which way to take,
       capabilities and recipes not attached to a verb,
       options from the options atlas (path, label, what it changes) when the atlas folder is configured.

Use it before doing anything by hand: if a verb has a verified way, use that way; screenshots and clicking are the
last resort. Matching is word-based, ignores accents and letter case, and accepts word stems (Polish endings).
"""
import re
import unicodedata

from . import verbs as VB

_PL = str.maketrans("łŁ", "lL")
STOP = {"the", "a", "an", "of", "in", "on", "to", "for", "and", "or", "with", "all", "how", "do", "i", "w", "na",
        "do", "z", "ze", "i", "oraz", "dla", "jak", "się", "sie", "po", "od", "przy", "wszystkie", "wszystkich"}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").translate(_PL))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def words(s):
    return [w for w in re.findall(r"[a-z0-9#]+", norm(s)) if len(w) >= 2 and w not in STOP]


def _match(q, h):
    if q == h:
        return 1.0
    n = 5 if min(len(q), len(h)) >= 5 else 4
    if len(q) >= 4 and len(h) >= 4 and q[:n] == h[:n]:
        return 0.8                       # same stem: break / breaks (also Polish case endings)
    if len(q) >= 3 and (h.startswith(q) or q.startswith(h)) and min(len(q), len(h)) >= 3:
        return 0.6
    return 0.0


def score(query_words, *fields, weights=None):
    if not query_words:
        return 0.0
    total = 0.0
    weights = weights or [1.0] * len(fields)
    for q in query_words:
        best = 0.0
        for f, wgt in zip(fields, weights):
            for h in words(f):
                m = _match(q, h) * wgt
                if m > best:
                    best = m
        total += best
    return total / len(query_words)


def find(query, state="unknown", limit=8, atlas=True, atlas_dir=None):
    """Verbs, capabilities and atlas options for a task described in words. `state` is the project's state in
    Dorico (see verbs.choose_way); each verb hit says which way to take in that state."""
    from .catalog import catalog
    qw = words(query)
    caps = catalog()
    out = {"query": query, "state": state, "verbs": [], "capabilities": [], "options": [], "notes": []}
    used = set()
    for v in VB.verbs():
        s = score(qw, v["id"].replace(".", " ").replace("_", " "), v["title"], " ".join(v.get("intent") or []),
                  v.get("notes", ""), weights=[1.0, 0.9, 1.0, 0.5])
        if s < 0.34:
            continue
        w = VB.ways(v, caps)
        out["verbs"].append({"score": round(s, 2), "id": v["id"], "title": v["title"], "scope": v.get("scope"),
                             "params": v.get("params") or {}, "offline": w["offline"], "live": w["live"],
                             "verify": v.get("verify", ""), "choose": VB.choose_way(v, state, caps),
                             "notes": v.get("notes", "")})
    out["verbs"].sort(key=lambda x: -x["score"])
    out["verbs"] = out["verbs"][:limit]
    for h in out["verbs"]:
        for w in ("offline", "live"):
            if h[w]:
                used.add(h[w]["capability"])
    for c in caps:
        if c["id"] in used:
            continue
        s = score(qw, c["id"].replace(".", " ").replace("_", " "), c["title"], c.get("notes", ""),
                  weights=[0.9, 1.0, 0.4])
        if s >= 0.4:
            out["capabilities"].append({"score": round(s, 2), "id": c["id"], "title": c["title"], "layer": c["layer"],
                                        "status": c["status"], "entry": c.get("entry"), "scope": c.get("scope")})
    out["capabilities"].sort(key=lambda x: -x["score"])
    out["capabilities"] = out["capabilities"][:limit]
    if atlas:
        try:
            from . import atlas_catalog as AC
            if AC.resolve_atlas_dir(atlas_dir):
                out["options"] = AC.find_option(query, atlas_dir=atlas_dir, limit=limit)
            else:
                out["notes"].append("options atlas not configured (discover.json 'atlas' / share): option search skipped")
        except Exception as e:                   # the atlas is optional
            out["notes"].append("options atlas: %s" % e)
    if not out["verbs"] and not out["capabilities"] and not out["options"]:
        out["notes"].append("nothing known: learn it (skill learn-dorico-feature), or look for Dorico commands with "
                            "find_commands, then keep the result as a recipe or plugin")
    return out


def format_text(res):
    """Short human-readable answer."""
    lines = []
    for v in res["verbs"]:
        ch = v["choose"]
        lines.append("%s  — %s%s" % (v["id"], v["title"], "  [private]" if v.get("scope") == "private" else ""))
        for w in ("offline", "live"):
            x = v[w]
            if x:
                lines.append("    %-7s %-26s %-11s %s" % (w, x["capability"], x["status"], x["how"]))
        lines.append("    -> %s: %s%s" % (ch["way"], ch["reason"], ("; then " + ch["then"]) if ch.get("then") else ""))
        if v.get("verify"):
            lines.append("    check: %s" % v["verify"])
    if res["capabilities"]:
        lines.append("other capabilities:")
        for c in res["capabilities"]:
            lines.append("    %-32s %-5s %-11s %s" % (c["id"], c["layer"], c["status"], c["title"]))
    if res["options"]:
        lines.append("options (atlas):")
        for o in res["options"]:
            lines.append("    %-14s %s  %s" % (o.get("phase", ""), o["path"], o.get("label") or o.get("what_it_changes") or ""))
    for n in res["notes"]:
        lines.append("note: " + n)
    return "\n".join(lines) or "nothing found"
