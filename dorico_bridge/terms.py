"""
Words of a request -> concepts, with synonyms (English, Dorico's internal names, Polish), for find().

    C = concepts("odstęp między pięcioliniami")      # one concept per word or known phrase
    ix = Index([("verticalStaveGapOptions.staveToStaveGap", ["Gap between staves", ...]), ...])
    ix.search(C, limit=5)                          # [(score, key), ...]

A concept matches a document when any of its words matches a word of the document: same word, same stem
(first 4-5 letters, which also covers Polish endings) or one a prefix of the other. Synonym groups live in
data/synonyms.json; a phrase from a group ("multi-bar rest", "pauza wielotaktowa") becomes one concept carrying
every word of its group. Rare concepts weigh more than common ones (idf), so "multirest width" ranks by multirest.
"""
import json
import math
import os
import re
import unicodedata

_PL = str.maketrans("łŁ", "lL")
STOP = {"the", "a", "an", "of", "in", "on", "to", "for", "and", "or", "with", "how", "do", "i", "is", "it",
        "w", "na", "z", "ze", "oraz", "dla", "jak", "sie", "po", "od", "przy", "wszystkie", "wszystkich", "o", "co",
        "czy", "ten", "ta", "te", "tym", "tego", "by", "be", "when", "if"}
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "synonyms.json")


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").translate(_PL))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def split_ident(s):
    """staveToStaveGap / Edit.CreateSystemBreak / kTransposingScore -> plain words."""
    s = re.sub(r"\bk(?=[A-Z])", "", str(s or ""))
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return re.sub(r"[._/]+", " ", s)


def words(s):
    return [w for w in re.findall(r"[a-z0-9#]+", norm(s)) if len(w) >= 2 and w not in STOP]


def match(q, h):
    if q == h:
        return 1.0
    n = 5 if min(len(q), len(h)) >= 5 else 4
    if len(q) >= 4 and len(h) >= 4 and q[:n] == h[:n]:
        return 0.8
    if min(len(q), len(h)) >= 3 and (h.startswith(q) or q.startswith(h)):
        return 0.6
    return 0.0


_GROUPS = None


def groups():
    global _GROUPS
    if _GROUPS is None:
        try:
            with open(DATA, encoding="utf-8") as f:
                raw = json.load(f).get("groups") or []
        except (OSError, ValueError):
            raw = []
        _GROUPS = []
        for g in raw:
            terms = [words(split_ident(t)) for t in g]
            terms = [t for t in terms if t]
            if terms:
                flat = sorted({w for t in terms for w in t})
                _GROUPS.append((terms, flat))
    return _GROUPS


def concepts(query):
    """[(label, [term, ...])], a term being a list of words: the query's phrases found in the synonym groups
    (longest first) carry every term of their group; other words carry themselves and, when a one-word term of
    a group, that group's terms."""
    toks = words(split_ident(query))
    out, i = [], 0
    while i < len(toks):
        best = None                                  # (length, group terms)
        for terms, _flat in groups():
            for t in terms:
                k = len(t)
                if k > len(toks) - i or (best and k <= best[0]) or (k == 1 and len(toks[i]) < 3):
                    continue
                if all(match(a, b) >= 0.8 for a, b in zip(t, toks[i:i + k])):
                    best = (k, terms)
        if best:
            k, terms = best
            out.append((" ".join(toks[i:i + k]), [list(t) for t in terms] + [toks[i:i + k]]))
            i += k
        else:
            out.append((toks[i], [[toks[i]]]))
            i += 1
    return out


class Index:
    """docs: [(key, [(text, weight), ...])]; texts may be identifiers (split) or prose. Fields of weight 1.0 are
    the document's name: a document whose name words the query covers ranks above one that only mentions them."""

    def __init__(self, docs):
        self.keys, self.docw, self.names, self.vocab = [], [], [], set()
        for key, fields in docs:
            dw, nm = {}, set()
            for text, wgt in fields:
                for w in words(split_ident(text)):
                    if dw.get(w, 0) < wgt:
                        dw[w] = wgt
                    if wgt >= 1.0:
                        nm.add(w)
            self.keys.append(key)
            self.docw.append(dw)
            self.names.append(nm)
            self.vocab.update(dw)
        self.n = max(1, len(self.keys))
        self._wcache = {}

    def _word_hits(self, w):
        h = self._wcache.get(w)
        if h is None:
            h = {}
            for v in self.vocab:
                m = match(w, v)
                if m:
                    h[v] = m
            self._wcache[w] = h
        return h

    def _concept_score(self, terms, dw):
        """best term: mean of its words' best matches in the document (field-weighted); missing words cost."""
        best, used = 0.0, set()
        for t in terms:
            tot, miss, u = 0.0, 0, set()
            for w in t:
                hits = self._word_hits(w)
                b, bw = 0.0, None
                for v, fw in dw.items():
                    m = hits.get(v)
                    if m and m * fw > b:
                        b, bw = m * fw, v
                if b < 0.5:
                    miss += 1
                else:
                    u.add(bw)
                tot += b
            s = tot / len(t)
            if miss:
                s *= 0.5 if miss < len(t) else 0.0
            if s > best:
                best, used = s, u
        return best, used

    def search(self, cons, limit=10, min_score=0.3):
        cons = [(lab, terms) for lab, terms in cons
                if any(self._word_hits(w) for t in terms for w in t)]   # words known nowhere do not count
        if not cons:
            return []
        per = []                                     # per concept: [(score, used words)] by doc
        idf = []
        for _lab, terms in cons:
            sc = [self._concept_score(terms, dw) for dw in self.docw]
            df = sum(1 for s, _u in sc if s >= 0.8)
            idf.append(math.log(1.0 + self.n / (1.0 + df)))
            per.append(sc)
        tot = sum(idf) or 1.0
        res = []
        for i, key in enumerate(self.keys):
            rec, used = 0.0, set()
            for c, wi in enumerate(idf):
                s, u = per[c][i]
                rec += s * wi
                used |= u
            rec /= tot
            nm = self.names[i]
            prec = len(nm & used) / float(len(nm)) if nm else 0.0
            s = 0.85 * rec + 0.15 * prec
            if rec >= min_score:
                res.append((round(s, 3), key))
        res.sort(key=lambda x: (-x[0], x[1]))
        return res[:limit]
