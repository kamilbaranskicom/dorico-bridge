"""
find: one search over everything the bridge knows, in English or Polish.

    find("system breaks in the piano part")      # or the same request in Polish
    -> verbs with their ways (offline / live, status, ready command) and which way to take,
       capabilities and recipes not attached to a verb,
       findings about driving Dorico (KNOWLEDGE.md rows, LIVE-nn) when the file is next to the package,
       options from the options atlas (path, label, what it changes) and Dorico commands (name, menu text,
       whether it opens a window) when the atlas folder is configured. Words are matched with synonyms,
       English and Polish (terms.py, data/synonyms.json); `python -m dorico_bridge.find_eval` measures it.

Use it before doing anything by hand: if a verb has a verified way, use that way; screenshots and clicking are the
last resort. Matching is word-based, ignores accents and letter case, and accepts word stems (Polish endings).
Query words that appear nowhere in what the bridge knows ("the trumpet part" in "transpose the trumpet part")
do not count against a match.
"""
import os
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


KNOWLEDGE_MD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "KNOWLEDGE.md")
_knowledge = None


def knowledge_rows(path=None):
    """Rows of KNOWLEDGE.md ({"id", "text", "status", "how"}); [] when the file is not there (installed package)."""
    global _knowledge
    if _knowledge is not None and path is None:
        return _knowledge
    rows = []
    try:
        with open(path or KNOWLEDGE_MD, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\|\s*([A-Z]+-\d+)\s*\|(.*)\|\s*([^|]*)\|\s*([^|]*)\|\s*$", line.strip())
                if m:
                    rows.append({"id": m.group(1), "text": m.group(2).strip(), "status": m.group(3).strip(),
                                 "how": m.group(4).strip()})
    except OSError:
        pass
    if path is None:
        _knowledge = rows
    return rows


def known_words(query_words, vocabulary):
    """The query words that match something the bridge knows; all of them when none does."""
    kept = [q for q in query_words if any(_match(q, h) for h in vocabulary)]
    return kept or query_words


def intent_score(query_words, intents):
    """0.8 when every word of a several-word intent is in the query, 0.6 for a one-word intent, else 0: a verb
    whose intent the request names keeps its place even when the rest of the request is about the music
    ("transpose the trumpet part", said in Polish, still finds transpose.score)."""
    best = 0.0
    for phrase in intents or []:
        pw = words(phrase)
        if pw and all(any(_match(q, h) >= 0.8 for q in query_words) for h in pw):
            best = max(best, 0.8 if len(pw) > 1 else 0.6)
    return best


def find(query, state="unknown", limit=8, atlas=True, atlas_dir=None):
    """Verbs, capabilities, findings and atlas options for a task described in words. `state` is the project's
    state in Dorico (see verbs.choose_way); each verb hit says which way to take in that state."""
    from .catalog import catalog
    caps = catalog()
    all_verbs = VB.verbs()
    rows = knowledge_rows()
    vocab = set()
    for v in all_verbs:
        vocab.update(words(" ".join([v["id"].replace(".", " ").replace("_", " "), v["title"],
                                     " ".join(v.get("intent") or [])])))
    for c in caps:
        vocab.update(words(c["id"].replace(".", " ").replace("_", " ") + " " + c["title"]))
    for r in rows:
        vocab.update(words(r["text"]))
    qw = known_words(words(query), vocab)
    out = {"query": query, "state": state, "verbs": [], "capabilities": [], "knowledge": [], "options": [],
           "commands": [], "notes": []}
    used = set()
    for v in all_verbs:
        s = score(qw, v["id"].replace(".", " ").replace("_", " "), v["title"], " ".join(v.get("intent") or []),
                  v.get("notes", ""), weights=[1.0, 0.9, 1.0, 0.5])
        s = max(s, intent_score(qw, v.get("intent")))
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
    for r in rows:
        s = score(qw, r["text"])
        if s >= 0.5:
            out["knowledge"].append({"score": round(s, 2), "id": r["id"], "status": r["status"], "text": r["text"]})
    out["knowledge"].sort(key=lambda x: -x["score"])
    out["knowledge"] = out["knowledge"][:3]
    if atlas:
        try:
            from . import atlas_catalog as AC
            if AC.resolve_atlas_dir(atlas_dir):
                out["options"] = AC.find_option(query, atlas_dir=atlas_dir, limit=limit)
                out["commands"] = AC.find_command(query, atlas_dir=atlas_dir, limit=limit)
            else:
                out["notes"].append("options atlas not configured (discover.json 'atlas' / share): option search skipped")
        except Exception as e:                   # the atlas is optional
            out["notes"].append("options atlas: %s" % e)
    if not out["verbs"] and not out["capabilities"] and not out["options"] and not out["commands"]:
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
    if res.get("knowledge"):
        lines.append("findings (KNOWLEDGE.md):")
        for k in res["knowledge"]:
            t = k["text"]
            lines.append("    %-8s %-10s %s" % (k["id"], k["status"], t if len(t) <= 220 else t[:217] + "..."))
    if res["options"]:
        lines.append("options (atlas):")
        for o in res["options"]:
            lines.append("    %-14s %s  %s" % (o.get("phase", ""), o["path"], o.get("label") or o.get("what_it_changes") or ""))
    if res.get("commands"):
        lines.append("Dorico commands (atlas/api/commands.json):")
        for c in res["commands"]:
            lines.append("    %-44s %s%s" % (c["command"], c.get("menu") or "", "  [opens a window]" if c.get("dialog") else ""))
    for n in res["notes"]:
        lines.append("note: " + n)
    return "\n".join(lines) or "nothing found"
