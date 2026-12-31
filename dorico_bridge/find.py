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


def _terms(q):
    """A query word as alternatives, each a list of words: "x" -> [["x"]]; ["x", "y"] -> [["x"], ["y"]]; a concept
    of query_alternatives ([["harp", "pedal"], ["pedaly", "harfy"]]) stays as it is."""
    if isinstance(q, str):
        return [[q]]
    return [t if isinstance(t, (list, tuple)) else [t] for t in q]


def score(query_words, *fields, weights=None):
    """Mean over the query's words of the best match in the fields. A query word may carry alternatives (its
    synonyms, query_alternatives); an alternative of several words ("harp pedal") counts by all its words, so one
    of them alone ("pedal") is not enough."""
    if not query_words:
        return 0.0
    total = 0.0
    weights = weights or [1.0] * len(fields)
    from .terms import split_ident             # "Edit.CalculateHarpPedal" -> calculate harp pedal
    hay = [(words(split_ident(f)), wgt) for f, wgt in zip(fields, weights)]

    def best_of(w):
        return max([_match(w, h) * wgt for ws, wgt in hay for h in ws] or [0.0])

    for q in query_words:
        total += max(sum(best_of(w) for w in t) / len(t) for t in _terms(q))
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


def query_alternatives(query, vocabulary, single=False):
    """One list per word or known phrase of the query: the word and its synonyms (terms.py, data/synonyms.json), so
    "łuk" also matches "slur" and "pedały harfy" "harp pedal diagram". single=True keeps only one-word synonyms (for
    intents: "part layout", a synonym of "partia", must not bring "layout"). Words that match nothing the bridge knows
    are left out, as in known_words; all of them stay when none matches."""
    from . import terms as T
    alts = []
    for label, terms in T.concepts(query):
        if single:
            alts.append(sorted({t[0] for t in terms if len(t) == 1} | set(words(label))))
        else:
            seen, ts = set(), []
            for t in [list(t) for t in terms] + [words(label)]:
                if t and tuple(t) not in seen:
                    seen.add(tuple(t))
                    ts.append(t)
            alts.append(ts)
    flat = lambda a: [w for t in _terms(a) for w in t]           # noqa: E731
    kept = [a for a in alts if any(_match(q, h) for q in flat(a) for h in vocabulary)]
    return kept or alts


def intent_score(query_words, intents, own=None):
    """0.8 when every word of a several-word intent is in the query (synonyms count), 0.6 for a one-word intent the
    query itself says (`own`: its own words; a synonym is not enough there), else 0: a verb whose intent the request
    names keeps its place even when the rest of the request is about the music ("transpose the trumpet part", said
    in Polish, still finds transpose.score)."""
    best = 0.0
    flat = [w for q in query_words for t in _terms(q) for w in t]
    for phrase in intents or []:
        pw = words(phrase)
        pool = flat if len(pw) > 1 or own is None else own
        if pw and all(any(_match(q, h) >= 0.8 for q in pool) for h in pw):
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
    qw = query_alternatives(query, vocab)
    qi = query_alternatives(query, vocab, single=True)
    own = words(query)
    out = {"query": query, "state": state, "verbs": [], "capabilities": [], "knowledge": [], "options": [],
           "commands": [], "notes": []}
    used = set()
    for v in all_verbs:
        s = score(qw, v["id"].replace(".", " ").replace("_", " "), v["title"], " ".join(v.get("intent") or []),
                  v.get("notes", ""), weights=[1.0, 0.9, 1.0, 0.5])
        s = max(s, intent_score(qi, v.get("intent"), own))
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
