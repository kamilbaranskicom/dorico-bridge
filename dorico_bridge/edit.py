"""
File-level edits that were verified in Dorico 6.2 (opened without errors, checked in exported PDFs).
Every function edits a Project in memory; call project.doc.save(new_path) to write a new .dorico
(save() also raises kScore/idGenerators). Never overwrite the original - write a new version.
"""
from fractions import Fraction

from .model import Project


def _timebase_events(p):
    return p.doc.list_of(p.timebase, "events")


def _insert_sorted(doc, events, node):
    pos = Fraction(doc.get(node, "position"))
    k = 0
    while k < len(events) and Fraction(doc.get(events[k], "position") or "0") <= pos:
        k += 1
    events.insert(k, node)


def _new_event_id(doc, state={}):
    key = id(doc)
    state[key] = max(state.get(key, doc.max_id("eventID")), doc.max_id("eventID")) + 1
    return str(state[key])


def layout_id(p, name):
    for l in p.doc.find("layout"):
        if p.doc.get(l, "layoutName") == name:
            return p.doc.get(l, "layoutID")
    raise KeyError("no layout named %r" % name)


def bar_position(p, label):
    """Displayed bar number ('12', '0b') -> position of the bar start."""
    for b in p.bars:
        if b.label == str(label):
            return b.start
    raise KeyError("no bar %r" % label)


# ---------------------------------------------------------------- breaks, marks, chords

def add_system_breaks(p: Project, layout_name, bars, kind="kSystemBreak"):
    """Add system (or frame: kind='kFrameBreak') breaks before the given displayed bars in one layout."""
    d = p.doc
    lid = layout_id(p, layout_name)
    lay = "steamVariantList:list: {int: %s}, {int: 0}, {bool: false}" % lid
    ev = _timebase_events(p)
    have = {(d.get(e, "position"), d.get(e, "layoutIDWithFrameChainID")) for e in ev if d.name(e) == "BreakEventDefinition"}
    added = []
    for bar in bars:
        pos = str(bar_position(p, bar))
        if (pos, lay) in have:
            continue
        node = d.Node("BreakEventDefinition", [
            d.A("eventID", _new_event_id(d)), d.A("position", pos), d.A("secondaryPosition", "0"), d.A("duration", "0"),
            d.A("secondaryEndOffset", "0"), d.Node("propertyTable", [d.E("entries")]),
            d.A("layoutIDWithFrameChainID", lay), d.A("breakType", kind), d.E("hideEmptyStaveOverrides")])
        _insert_sorted(d, ev, node)
        added.append(bar)
    return added


def set_rehearsal_mark_suffix(p: Project, bar, suffix):
    d = p.doc
    pos = bar_position(p, bar)
    for e in _timebase_events(p):
        if d.name(e) == "RehearsalMarkEventDefinition" and Fraction(d.get(e, "position")) == pos:
            d.set(d.child(e, "data"), "customSuffix", ": " + suffix if suffix else "")
            return True
    return False


CHORD_MODES = {"show": "kShowForAllInstruments", "hide": "kDoNotShowForAnyInstruments",
               "default": "kShowIfPlayerHasRhythmSectionInstrument"}


def set_chord_symbols(p: Project, player_name, mode):
    """mode: 'show' | 'hide' | 'default' (rhythm-section instruments only)."""
    d = p.doc
    ids = {x["id"] for x in p.players if x["name"] == player_name}
    for sp in d.find("scorePlayer"):
        if d.get(sp, "playerID") in ids:
            d.set(sp, "chordSymbolPlayerInstrumentVisibility", CHORD_MODES[mode])
            return True
    return False


# ---------------------------------------------------------------- notes

def shift_notes(p: Project, instrument_id, first_bar, last_bar, semitones, only_outside_range=False):
    """
    Transpose the notes of one instrument between two displayed bars (inclusive) by `semitones`.
    Octave shifts (+-12) keep Dorico's spelling valid; other intervals would need respelling and are refused.
    """
    if semitones % 12:
        raise ValueError("only octave shifts are safe in the file; use Dorico's Transpose for other intervals")
    d = p.doc
    start = bar_position(p, first_bar)
    lb = next(b for b in p.bars if b.label == str(last_bar))
    end = lb.start + lb.length
    inst = p.instruments[instrument_id]
    n = 0
    for sid in p.voice_streams.get(instrument_id, []):
        for pos, e in p.events(sid):
            if d.name(e) != "NoteEventDefinition" or not (start <= pos < end):
                continue
            pitch = int(d.get(e, "pitch"))
            if only_outside_range and inst.standard_range and inst.standard_range[0] <= pitch <= inst.standard_range[1]:
                continue
            d.set(e, "pitch", pitch + semitones)
            n += 1
    return n
