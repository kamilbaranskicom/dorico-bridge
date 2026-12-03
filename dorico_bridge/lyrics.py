"""
Lyrics: read, compare between voices, find likely typos, and fix syllables in the file.

Format: dorico-file-format SPEC LYR-1..LYR-4. A LyricEventDefinition in a voice stream (position, duration,
lyricElementID) points at a LyricElementDefinition (text, syllableType, lineNumber, richText...).

    lines = read_lyrics(project)                        # {(player, instrument, line): [Syllable, ...]}
    words(lines[key])                                    # syllables joined into words
    compare_voices(project, ["Soprano", "Alto"])         # where voices that should match do not
    suspicious_words(project)                            # words that look like typos of more frequent words
    set_syllable(project, event_id, text="ku", syllable_type="kEnd", duration=0)   # then project.doc.save(out)
    orphan_syllables(project)                            # lyrics that print but belong to no note
    move_syllable(project, event_id, next_note_position(project, event_id))   # put one on the next note
    hyphenation_style(project, "pl")                     # divisions wrong in a language (strict=True: house convention too)
"""
import collections
import difflib
from dataclasses import dataclass
from fractions import Fraction

SYLLABLE_JOIN = {"kWholeWord": (True, True), "kStart": (True, False), "kMiddle": (False, False), "kEnd": (False, True)}


@dataclass
class Syllable:
    player: str
    instrument: str
    line: str
    position: Fraction
    duration: Fraction
    text: str
    syllable_type: str
    event_id: str
    element_id: str
    where: str


def _elements(project):
    d = project.doc
    out = {}
    for e in d.find("LyricElementDefinition"):
        out[d.get(e, "elementID")] = e
    return out


def read_lyrics(project):
    """{(player, instrument, line): [Syllable sorted by position]}. line = lineType/lineNumber, e.g. kVerse/1."""
    d = project.doc
    els = _elements(project)
    out = collections.defaultdict(list)
    for iid, streams in project.voice_streams.items():
        inst = project.instruments.get(iid)
        if inst is None:
            continue
        for sid in streams:
            for pos, e in project.events(sid):
                if d.name(e) != "LyricEventDefinition":
                    continue
                el = els.get(d.get(e, "lyricElementID"))
                if el is None:
                    continue
                line = "%s/%s" % ((d.get(el, "lineType") or "kVerse").replace("k", "", 1), d.get(el, "lineNumber") or "1")
                out[(inst.player_name, inst.name, line)].append(Syllable(
                    inst.player_name, inst.name, line, pos, Fraction(d.get(e, "duration") or "0"),
                    d.get(el, "text") or "", d.get(el, "syllableType") or "kWholeWord",
                    d.get(e, "eventID"), d.get(el, "elementID"), project.where(pos)))
    for k in out:
        out[k].sort(key=lambda s: s.position)
    return dict(out)


def words(syllables):
    """Join syllables into words: [(word, first_syllable)]. Broken hyphenation is kept visible with '?'."""
    out, cur, first = [], [], None
    for s in syllables:
        starts, ends = SYLLABLE_JOIN.get(s.syllable_type, (True, True))
        if starts and cur:                       # a new word starts while the previous did not end
            out.append(("".join(cur) + "?", first))
            cur = []
        if not cur:
            first = s
        cur.append(s.text.replace("_", " "))
        if ends:
            out.append(("".join(cur), first))
            cur = []
    if cur:
        out.append(("".join(cur) + "?", first))
    return out


def lyrics_text(syllables):
    return " ".join(w for w, _ in words(syllables))


def compare_voices(project, players, line=None):
    """
    For voices that should sing the same words (e.g. a choir in homophony): differences in the word
    sequence, and syllables at the same position with different text, hyphenation or melisma.
    """
    lines = read_lyrics(project)
    if line is None:                                   # first line that all the given players have
        common = None
        for pl in players:
            have = {ln for (p2, _, ln) in lines if p2 == pl}
            common = have if common is None else common & have
        line = sorted(common or [""])[0]
    seqs = {}
    for (pl, _, ln), syl in lines.items():
        if pl in players and ln == line and pl not in seqs:
            seqs[pl] = syl
    issues = []
    names = [p for p in players if p in seqs]
    if len(names) < 2:
        return issues
    ref = names[0]
    for other in names[1:]:
        a = [w for w, _ in words(seqs[ref])]
        b = [w for w, _ in words(seqs[other])]
        wa, wb = words(seqs[ref]), words(seqs[other])
        sm = difflib.SequenceMatcher(a=[x.lower().strip(",.;:!?") for x in a], b=[x.lower().strip(",.;:!?") for x in b], autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                continue
            issues.append({"kind": "words", "voices": (ref, other),
                           "where": (wa[i1][1].where if i1 < len(wa) else (wb[j1][1].where if j1 < len(wb) else "")),
                           ref: " ".join(a[i1:i2]), other: " ".join(b[j1:j2])})
        by_pos = {s.position: s for s in seqs[other]}
        for s in seqs[ref]:
            t = by_pos.get(s.position)
            if t is None:
                continue
            diff = []
            if s.text.strip(",.;:!?").lower() != t.text.strip(",.;:!?").lower():
                diff.append("text")
            if s.syllable_type != t.syllable_type:
                diff.append("hyphenation")
            if (s.duration > 0) != (t.duration > 0):
                diff.append("melisma")
            if diff:
                issues.append({"kind": "syllable", "voices": (ref, other), "where": s.where, "differs": diff,
                               ref: (s.text, s.syllable_type, str(s.duration)), other: (t.text, t.syllable_type, str(t.duration)),
                               "event_ids": (s.event_id, t.event_id)})
    return issues


def hyphenation_issues(project):
    """Syllables whose type breaks a word: a word that never ends, or a middle/end syllable with no start."""
    out = []
    for key, syl in read_lyrics(project).items():
        open_word = None
        for s in syl:
            starts, ends = SYLLABLE_JOIN.get(s.syllable_type, (True, True))
            if starts and open_word is not None:
                out.append({"player": key[0], "line": key[2], "where": open_word.where,
                            "problem": "word '%s...' does not end (next syllable '%s' %s starts a new word)"
                                       % (open_word.text, s.text, s.syllable_type), "event_id": open_word.event_id})
                open_word = None
            if not starts and open_word is None:
                out.append({"player": key[0], "line": key[2], "where": s.where,
                            "problem": "syllable '%s' (%s) continues a word that never started" % (s.text, s.syllable_type),
                            "event_id": s.event_id})
            if ends:
                open_word = None
            elif open_word is None:
                open_word = s
        if open_word is not None:
            out.append({"player": key[0], "line": key[2], "where": open_word.where,
                        "problem": "word '%s...' does not end before the lyrics end" % open_word.text, "event_id": open_word.event_id})
    return out


def suspicious_words(project, dictionary=None, max_ratio=0.25, min_length=4):
    """
    Likely typos. With a `dictionary` (set of lower-case words): every word not in it. Without: words of at
    least `min_length` letters that are one small edit away from a word used at least twice as often in
    the project (often the same word in another voice). Broken words (see hyphenation_issues) are skipped.
    """
    lines = read_lyrics(project)
    occ = collections.defaultdict(list)
    for key, syl in lines.items():
        for w, first in words(syl):
            if "?" in w:
                continue
            occ[w.strip(",.;:!\"'()").lower()].append((key, first))
    counts = {w: len(v) for w, v in occ.items() if w}
    out = []
    for w, n in counts.items():
        if dictionary is not None:
            if w in dictionary or not w.replace("-", "").isalpha():
                continue
            best = difflib.get_close_matches(w, list(dictionary), n=1, cutoff=0.8)
            out.append({"word": w, "count": n, "maybe": best[0] if best else None,
                        "where": ["%s %s @ %s" % (k[0], k[2], f.where) for k, f in occ[w][:5]]})
            continue
        if len(w) < min_length:
            continue
        best = None
        for other, m in counts.items():
            if other == w or m < 2 * n or abs(len(other) - len(w)) > 1:
                continue
            r = 1 - difflib.SequenceMatcher(a=w, b=other).ratio()
            if r <= max_ratio and (best is None or r < best[1]):
                best = (other, r)
        if best:
            out.append({"word": w, "count": n, "maybe": best[0],
                        "where": ["%s %s @ %s" % (k[0], k[2], f.where) for k, f in occ[w][:5]]})
    return sorted(out, key=lambda x: x["word"])


def _norm(w):
    return "".join(ch for ch in w.lower() if ch.isalnum())


def compare_reference(project, reference_text, players=None, line=None, context=2):
    """
    Compare each voice's lyrics with a reference text (e.g. a published version of the song that the
    agent or user found). Only differences are returned, as single words with bar:beat, never the
    reference text itself. Repeats and refrains are handled by aligning against the reference word
    sequence repeated as often as the voice needs.
    """
    ref = [_norm(w) for w in reference_text.split() if _norm(w)]
    if not ref:
        return []
    lines = read_lyrics(project)
    out, seen = [], set()
    for (pl, inst, ln), syl in sorted(lines.items()):
        if players and pl not in players or line and ln != line:
            continue
        ws, carry = [], None
        for w, f in words(syl):
            if carry is not None:                 # a word with broken hyphenation continues here
                w, f = carry[0] + w, carry[1]
                carry = None
            if w.endswith("?"):
                carry = (w[:-1], f)
                continue
            for part in w.split():                # elisions ("z_smacznego") are two words
                if _norm(part):
                    ws.append((part, f))
        mine = [_norm(w) for w, _ in ws]
        if not mine:
            continue
        reps = max(1, -(-len(mine) // len(ref)) + 1)
        sm = difflib.SequenceMatcher(a=mine, b=ref * reps, autojunk=False)
        blocks = sm.get_matching_blocks()
        covered = sum(b.size for b in blocks)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal" or op == "insert":
                continue                       # reference words the voice does not sing are not errors
            got = " ".join(w for w, _ in ws[i1:i2])
            exp = " ".join((ref * reps)[j1:j2]) if op == "replace" else ""
            if op == "replace" and ((i2 - i1) > 6 or (j2 - j1) > 6):
                continue                       # a long different passage: another verse or ad lib, not a typo
            item = {"player": pl, "line": ln, "where": ws[i1][1].where, "sung": got,
                    "reference": exp[:60], "kind": "different" if op == "replace" else "not in reference"}
            key = (pl, ln, item["where"], got)
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        out.append({"player": pl, "line": ln, "summary": "%d of %d words match the reference" % (covered, len(mine))})
    return out


def load_wordlist(path):
    """A plain word list or a hunspell .dic file -> set of lower-case words."""
    out = set()
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            w = line.strip().split("/")[0].lower()
            if w and not w.isdigit():
                out.add(w)
    return out


def set_syllable(project, event_id, text=None, syllable_type=None, duration=None):
    """Change one syllable in the file tree (save with project.doc.save(new_path)). Keeps text and richText in step."""
    d = project.doc
    ev = next((e for e in d.find("LyricEventDefinition") if d.get(e, "eventID") == str(event_id)), None)
    if ev is None:
        raise KeyError("no lyric event %s" % event_id)
    el = _elements(project).get(d.get(ev, "lyricElementID"))
    if text is not None:
        old = d.get(el, "text") or ""
        d.set(el, "text", text)
        for x in d.walk(el):    # rich text fragments hold the same text; the paragraph's own content stays as it is
            if x[0] == "a" and d.name(x) == "content" and d.V[x[2]] == old:
                x[2] = d.value(text)
    if syllable_type is not None:
        d.set(el, "syllableType", syllable_type)
    if duration is not None:
        d.set(ev, "duration", str(duration))
    return True


def _event_slot(project, event_id):
    """(events_list_node, event_node, block_offset) of a lyric event."""
    d = project.doc
    for sid, inst in project.instances.items():
        for bid, off in inst:
            ev = d.child(project.blocks[bid], "events")
            for e in d.children(ev):
                if d.name(e) == "LyricEventDefinition" and d.get(e, "eventID") == str(event_id):
                    return ev, e, off
    raise KeyError("no lyric event %s" % event_id)


def move_syllable(project, event_id, position):
    """Move a lyric event to another absolute position (quarter notes) in the same block; keeps the block sorted."""
    d = project.doc
    ev, e, off = _event_slot(project, event_id)
    rel = Fraction(position) - off
    if rel < 0:
        raise ValueError("position is before the start of the event's block")
    d.set(e, "position", str(rel))
    kids = d.children(ev)
    kids.remove(e)
    i = 0
    for i0, x in enumerate(kids):
        if Fraction(d.get(x, "position") or "0") <= rel:
            i = i0 + 1
    kids.insert(i, e)
    return True


def delete_syllable(project, event_id):
    """Remove a lyric event and its lyric element (the only places that refer to it)."""
    d = project.doc
    ev, e, off = _event_slot(project, event_id)
    elid = d.get(e, "lyricElementID")
    d.children(ev).remove(e)
    for x in d.walk():
        if x[0] in "nl":
            for c in list(d.children(x)):
                if d.name(c) == "LyricElementDefinition" and d.get(c, "elementID") == elid:
                    if (d.get(c, "referencingEventIDs") or "") != str(event_id):
                        raise NotImplementedError("lyric element %s is shared by other events" % elid)
                    d.children(x).remove(c)
                    return True
    return True


def orphan_syllables(project):
    """Lyrics that sit where their instrument has no note starting: they print, but belong to no note."""
    d = project.doc
    onsets = {}
    for n in project.notes():
        onsets.setdefault(n.instrument_id, set()).add(n.position)
    els = _elements(project)
    out = []
    for iid, streams in project.voice_streams.items():
        inst = project.instruments.get(iid)
        if inst is None:
            continue
        for sid in streams:
            for pos, e in project.events(sid):
                if d.name(e) == "LyricEventDefinition" and pos not in onsets.get(iid, ()):
                    el = els.get(d.get(e, "lyricElementID"))
                    nxt = min((p for p in onsets.get(iid, ()) if p > pos), default=None)
                    out.append({"player": inst.player_name, "where": project.where(pos), "position": str(pos),
                                "text": d.get(el, "text") if el is not None else None,
                                "event": d.get(e, "eventID"),
                                "next_note": project.where(nxt) if nxt is not None else None})
    return out


def format_report(project, players=None):
    lines = read_lyrics(project)
    out = []
    for (pl, inst, ln), syl in sorted(lines.items()):
        if players and pl not in players:
            continue
        out.append("%s (%s) %s: %s" % (pl, inst, ln, lyrics_text(syl)))
    return "\n".join(out)


# ---------------------------------------------------------------------- language-dependent hyphenation

# How a language divides words between notes in sung text. Two levels:
#   errors      divisions wrong under every convention of the language (split digraph, a part with no vowel);
#               these are always reported
#   convention  a stricter house rule (Polish choral practice: divide after a vowel); reported only on request
#               (strict=True), as suggestions
# Add a language by adding an entry, with a test in tests/.
HYPHENATION_RULES = {
    "pl": {"name": "Polish",
           "vowels": "aąeęioóuyAĄEĘIOÓUY",
           "digraphs": ("ch", "cz", "dz", "dź", "dż", "rz", "sz"),
           "prefix_ends": ("od", "pod", "nad", "przed"),   # od-zy-skać: d|z across a prefix is not a digraph
           "may_close": "jJ",
           "rule": "divide after a vowel: consonants between two vowels go to the next syllable "
                   "(prę-dko, wię-kszy; dictionary hyphenation also allows pręd-ko, więk-szy)"},
}


def _letters(t):
    return t.strip(".,;:!?'\"()[]«»„”…-–—")


def division_problem(first, second, language):
    """Why dividing a word between `first` and `second` is wrong in `language` under any convention, or None."""
    rule = HYPHENATION_RULES[language]
    a, b = _letters(first), _letters(second)
    if not a or not b or not a.isalpha() or not b.isalpha():
        return None                                         # elisions, spaces, symbols: not judged
    for part in (a, b):
        if not any(c in rule["vowels"] for c in part):
            return "'%s' has no vowel" % part
    pair = (a[-1] + b[0]).lower()
    if pair in rule["digraphs"] and not a.lower().endswith(rule["prefix_ends"]):
        return "splits the letter pair '%s'" % pair
    return None


def divide_after_vowel(first, second, language):
    """
    The division the language's convention expects for two consecutive syllables of one word, as (first,
    second). Consonants after the last vowel of `first` move to the start of `second` (except `may_close`
    letters right after that vowel). Returns the input unchanged when it already follows the convention, or
    when `first` has no vowel or holds punctuation, spaces or elisions.
    """
    rule = HYPHENATION_RULES[language]
    vowels, may_close = rule["vowels"], rule["may_close"]
    if not first or not second or not first.isalpha() or not second[:1].isalpha():
        return first, second
    i = len(first)
    while i > 0 and first[i - 1] not in vowels:
        i -= 1
    if i == 0 or i == len(first):
        return first, second
    if first[i] in may_close:
        i += 1
    tail = first[i:]
    if not tail:
        return first, second
    if second[0].isupper() and tail[0].islower():      # keep a capital at the start of the word part
        tail = tail.lower()
    return first[:i], tail + second


def hyphenation_style(project, language, players=None, ignore_words=(), strict=False):
    """
    Divisions inside words that are wrong in `language` (kind "error": wrong under every convention, see
    HYPHENATION_RULES). With strict=True also divisions that differ from the language's stricter convention
    (kind "convention", with a suggestion). ignore_words: whole words to skip (e.g. Latin "excelsis" in a
    Polish song), case-insensitive. Each finding: kind, player, line, bar:beat, word, found, problem or
    suggest, and the two lyric event ids (change both syllables with set_syllable).
    """
    if language not in HYPHENATION_RULES:
        raise ValueError("no hyphenation rule for %r; known: %s" % (language, ", ".join(sorted(HYPHENATION_RULES))))
    skip = {w.lower() for w in ignore_words}
    out = []
    for key, syl in read_lyrics(project).items():
        if players and key[0] not in players:
            continue
        word = []
        for s in syl + [None]:
            starts, ends = SYLLABLE_JOIN.get(s.syllable_type, (True, True)) if s else (True, True)
            if s is not None and not starts:
                word.append(s)
                if not ends:
                    continue
            if len(word) > 1 and "".join(x.text for x in word).lower() not in skip:
                text = "".join(x.text for x in word)
                for x, y in zip(word, word[1:]):
                    f = {"player": key[0], "line": key[2], "where": x.where, "word": text,
                         "found": "%s-%s" % (x.text, y.text), "event_ids": [x.event_id, y.event_id]}
                    problem = division_problem(x.text, y.text, language)
                    if problem:
                        out.append(dict(f, kind="error", problem=problem))
                    elif strict:
                        nx, ny = divide_after_vowel(x.text, y.text, language)
                        if (nx, ny) != (x.text, y.text):
                            out.append(dict(f, kind="convention", suggest="%s-%s" % (nx, ny)))
            word = []
            if s is not None and starts:
                word = [s]
                if ends:
                    word = []
    return out


def next_note_position(project, event_id):
    """Absolute position of the first note of the lyric's own instrument that starts after the lyric (or None)."""
    d = project.doc
    for iid, streams in project.voice_streams.items():
        for sid in streams:
            for pos, e in project.events(sid):
                if d.name(e) == "LyricEventDefinition" and d.get(e, "eventID") == str(event_id):
                    return min((n.position for n in project.notes(iid) if n.position > pos), default=None)
    raise KeyError("no lyric event %s" % event_id)
