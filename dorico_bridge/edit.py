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

def add_system_breaks(p: Project, layout_name, bars, kind="kSystemBreak", wait_for_next=False):
    """Add system (or frame: kind='kFrameBreak') breaks before the given displayed bars in one layout.
    With wait_for_next=True, sets kWaitForSystemBreak on each added break (keeps bars on one system until
    the next break)."""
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
        if wait_for_next:
            pt = d.Node("propertyTable", [["l", d.key("entries"), 0, [
                d.Node("entry", [
                    d.A("propertyType", "kWaitForSystemBreak"),
                    d.A("value", "null: "),
                    d.Node("context", [
                        d.A("layoutIDWithFrameChainID", lay),
                        d.A("blockInstanceID", "-1"),
                        d.A("propertyOffset", ""),
                    ]),
                ])
            ]]])
        else:
            pt = d.Node("propertyTable", [d.E("entries")])
        node = d.Node("BreakEventDefinition", [
            d.A("eventID", _new_event_id(d)), d.A("position", pos), d.A("secondaryPosition", "0"), d.A("duration", "0"),
            d.A("secondaryEndOffset", "0"), pt,
            d.A("layoutIDWithFrameChainID", lay), d.A("breakType", kind), d.E("hideEmptyStaveOverrides")])
        _insert_sorted(d, ev, node)
        added.append(bar)
    return added


def _layout_node(p: Project, layout_name):
    d = p.doc
    for l in d.find("layout"):
        if d.get(l, "layoutName") == layout_name:
            return l
    raise KeyError("no layout named %r" % layout_name)


def _flow_id(p: Project, flow=1):
    d = p.doc
    fls = d.find("flow")
    idx = int(flow) - 1
    if idx < 0 or idx >= len(fls):
        raise IndexError("flow %r out of range (1..%d)" % (flow, len(fls)))
    return d.get(fls[idx], "flowID") or str(idx)


def system_indents(p: Project, layout_name, flow=1):
    """Read per-system horizontal indents (LAY-7) for one layout and flow (1-based).
    Returns [{'position': str, 'left_indent': str, 'right_indent': str}, ...]."""
    d = p.doc
    lay = _layout_node(p, layout_name)
    fid = _flow_id(p, flow)
    sa = d.child(lay, "spacingAdjustments")
    if sa is None or sa[0] == "e":
        return []
    out = []
    for fsa in d.children(sa):
        if d.name(fsa) == "flowSpacingAdjustments" and d.get(fsa, "flowID") == fid:
            for si in d.find("systemIndents", fsa):
                out.append({
                    "position": d.get(si, "position"),
                    "left_indent": d.get(si, "leftIndent"),
                    "right_indent": d.get(si, "rightIndent"),
                })
    return out


def set_system_indent(p: Project, layout_name, bar, left_indent=0, right_indent=0, flow=1):
    """Set, update, or clear a per-system horizontal indent (LAY-7, in staff spaces) at the start of `bar`.
    Pass left_indent=None and right_indent=None to remove an existing indent at `bar`.
    Returns the bar start position string."""
    d = p.doc
    lay = _layout_node(p, layout_name)
    fid = _flow_id(p, flow)
    pos = str(bar_position(p, bar))
    clearing = (left_indent is None and right_indent is None)

    sa_list = d.list_of(lay, "spacingAdjustments")
    fsa = next((x for x in sa_list if d.name(x) == "flowSpacingAdjustments" and d.get(x, "flowID") == fid), None)
    if fsa is None:
        if clearing:
            return pos
        fsa = d.Node("flowSpacingAdjustments", [
            d.A("flowID", fid),
            d.Node("flowAdjustments", [d.E("adjustments"), d.E("horizontalAdjustments")]),
        ])
        sa_list.append(fsa)

    fa = d.child(fsa, "flowAdjustments")
    ha_list = d.list_of(fa, "horizontalAdjustments")
    adj = None
    for x in ha_list:
        loc = d.child(x, "location")
        fc = d.child(loc, "frameChainID") if loc else None
        if fc is not None and d.get(fc, "frameChainDefinitionID") == "0" and d.get(fc, "isLayoutSpecific") == "false":
            adj = x
            break
    if adj is None:
        if clearing:
            return pos
        adj = d.Node("adjustment", [
            d.Node("location", [
                d.Node("frameChainID", [
                    d.A("frameChainDefinitionID", "0"),
                    d.A("isLayoutSpecific", "false"),
                ])
            ]),
            d.E("adjustments"),
            d.E("systemIndentsList"),
        ])
        ha_list.append(adj)

    si_list = d.list_of(adj, "systemIndentsList")
    existing = next((i for i, x in enumerate(si_list) if d.get(x, "position") == pos), None)
    if clearing:
        if existing is not None:
            si_list.pop(existing)
        return pos

    li = "0" if left_indent is None else str(left_indent)
    ri = "0" if right_indent is None else str(right_indent)
    if existing is not None:
        d.set(si_list[existing], "leftIndent", li)
        d.set(si_list[existing], "rightIndent", ri)
    else:
        node = d.Node("systemIndents", [d.A("position", pos), d.A("leftIndent", li), d.A("rightIndent", ri)])
        _insert_sorted(d, si_list, node)
    return pos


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


def _set_note_velocity_entry(d, note_node, velocity):
    ent = d.list_of(d.child(note_node, "propertyTable"), "entries")
    existing = [x for x in ent if d.get(x, "propertyType") == "kNoteVelocity"]
    if velocity is None:
        for x in existing:
            ent.remove(x)
        return bool(existing)
    v = int(velocity)
    if not (1 <= v <= 127):
        raise ValueError("velocity must be in 1..127 (or None to clear), got %r" % (velocity,))
    val = "int: %d" % v
    if existing:
        d.set(existing[0], "value", val)
        for x in existing[1:]:
            ent.remove(x)
    else:
        ent.append(d.Node("entry", [d.A("propertyType", "kNoteVelocity"), d.A("value", val)]))
    return True


def set_note_velocity(p: Project, velocities):
    """
    Set or clear per-note MIDI playback velocity overrides (SPEC NOTE-5).
    velocities: dict {event_id: int (1..127) | None}. Returns count of updated notes.
    """
    want = {str(k): v for k, v in velocities.items()}
    d = p.doc
    changed = 0
    for sid_list in p.voice_streams.values():
        for sid in sid_list:
            for _, e in p.events(sid):
                if d.name(e) != "NoteEventDefinition":
                    continue
                eid = d.get(e, "eventID")
                if eid in want:
                    if _set_note_velocity_entry(d, e, want[eid]):
                        changed += 1
    return changed


def set_velocities(p: Project, instrument_id, velocity, first_bar=None, last_bar=None):
    """
    Set (1..127) or clear (None) playback velocity on all notes of one instrument, optionally within a bar range.
    """
    d = p.doc
    start = bar_position(p, first_bar) if first_bar else None
    end = None
    if last_bar:
        lb = next(b for b in p.bars if b.label == str(last_bar))
        end = lb.start + lb.length
    changed = 0
    for sid in p.voice_streams.get(instrument_id, []):
        for pos, e in p.events(sid):
            if d.name(e) != "NoteEventDefinition":
                continue
            if start is not None and pos < start:
                continue
            if end is not None and pos >= end:
                continue
            if _set_note_velocity_entry(d, e, velocity):
                changed += 1
    return changed


# ------------------------------------------------------------------ chord symbols (SPEC CHORD-1, CHORD-2, TREE-3)

def _context(d, layout_id, offset):
    lay = "steamVariantList:list: {int: -1}, {int: -1}, {bool: false}" if layout_id is None else \
          "steamVariantList:list: {int: %s}, {int: 0}, {bool: false}" % layout_id
    return d.Node("context", [d.A("layoutIDWithFrameChainID", lay), d.A("blockInstanceID", "-1"),
                              d.A("propertyOffset", 'string: "%s"' % offset), d.A("assignedStaveType", "kNormal")])


def chords_erase_background(p, layout=None):
    """
    Switch Erase background on for every chord symbol, globally (layout=None) or locally in the layout with
    that name. Dorico writes one entry per staff that shows the chord symbols (propertyOffset
    "2:<staveID>:0:0"); which staves those are cannot be derived reliably from the file, so this reuses
    the staves of entries Dorico already wrote and otherwise uses the first staff of every player set to
    show chord symbols for all instruments. Prefer the live method (live.Hammerspoon.chords_erase_background),
    which lets Dorico decide. Returns (number changed, staves used).
    """
    d = p.doc
    lid = layout_id(p, layout) if layout else None
    want = "steamVariantList:list: {int: -1}" if lid is None else "steamVariantList:list: {int: %s}" % lid
    events = d.find("ChordSymbolEventDefinition")
    staves = []
    for e in events:
        for x in d.walk(e):
            if x[0] == "n" and d.name(x) == "entry" and d.get(x, "propertyType") == "kChordSymbolEraseBackground":
                off = (d.get(d.child(x, "context"), "propertyOffset") or "").split('"')[1:2]
                if off and off[0].split(":")[1] not in staves:
                    staves.append(off[0].split(":")[1])
    if not staves:
        shown = {d.get(x, "playerID") for x in d.children(d.child(d.child(d.root, "scorePlayers"), "array"))
                 if d.get(x, "chordSymbolPlayerInstrumentVisibility") == "kShowForAllInstruments"}
        for iid, ins in p.instruments.items():
            if ins.player_id in shown:
                first = sorted(p.stave_streams.get(iid, []))
                if first and first[0][2] not in staves:
                    staves.append(first[0][2])
    n = 0
    for e in events:
        ent = d.list_of(d.child(e, "propertyTable"), "entries")
        have = [x for x in ent if d.get(x, "propertyType") == "kChordSymbolEraseBackground"
                and (d.get(d.child(x, "context"), "layoutIDWithFrameChainID") or "").startswith(want)]
        if have:
            continue
        for st in staves:
            ent.append(d.Node("entry", [d.A("propertyType", "kChordSymbolEraseBackground"), d.A("value", "null: "),
                                        _context(d, lid, "2:%s:0:0" % st)]))
        n += 1
    return n, staves


# chord-symbol intervals in order of size (SPEC CHORD-1)
INTERVAL_ORDER = ["kNone", "k6", "k7", "k9", "k11", "k13"]


def _first(d, node, name):
    for x in d.walk(node):
        if d.name(x) == name:
            return x
    return None


def chords_for_instruments(p, players, max_interval="k7", keep_alterations=("kSuspended",), only_if_changed=True):
    """
    Instrument-specific chord symbols (what Dorico writes for "input to one instrument only"): for every
    chord symbol, the given players get their own simplified copy at the same position, e.g. C13(#11) ->
    C7 for bass and guitar, while the score and other players keep the full chord.
      max_interval      highest interval kept ("kNone" = triads, "k7" = sevenths, ...)
      keep_alterations  alteration types kept (default: suspensions); "kAltered", "kAdded", ... are dropped
      only_if_changed   add a copy only where the simplified chord differs from the original
    Players are matched by player name. Returns the number of chord symbols added.
    """
    d = p.doc
    targets = []
    for iid, ins in p.instruments.items():
        if ins.player_name in players and p.stave_streams.get(iid):
            sid = sorted(p.stave_streams[iid])[0][1]
            blocks = p.instances.get(sid, [])
            if blocks:
                targets.append((ins.player_name, blocks[0][0], blocks[0][1]))
    if not targets:
        raise KeyError("no players named %s" % players)
    next_id = d.max_id("eventID") + 1
    added = 0
    limit = INTERVAL_ORDER.index(max_interval)
    for e in d.find("ChordSymbolEventDefinition"):
        new = d.clone(e)
        new[1] = d.key("ChordSymbolInInstrumentStaveStreamEventDefinition")
        de = _first(d, new, "definition")
        changed = False
        iv = _first(d, de, "interval")
        if iv is not None and d.val(iv) in INTERVAL_ORDER and INTERVAL_ORDER.index(d.val(iv)) > limit:
            iv[2] = d.value(max_interval)
            changed = True
        alts = d.child(de, "alterations")
        if alts is not None and alts[0] == "l":
            keep = [a for a in alts[3] if d.get(a, "type") in keep_alterations]
            if len(keep) != len(alts[3]):
                changed = True
                if keep:
                    alts[3] = keep
                else:
                    alts[0], alts[2] = "e", 0
                    del alts[3]
        if only_if_changed and not changed:
            continue
        for x in d.walk(new):                    # fresh copy: no overrides, no played pitches
            if x[0] == "l" and d.name(x) in ("entries", "playedPrimaryPitches", "playedSecondaryPitches"):
                x[0], x[2] = "e", 0
                del x[3]
        pos = Fraction(d.get(e, "position"))
        for name, bid, off in targets:
            ev = d.child(p.blocks[bid], "events")
            if ev[0] == "e":
                ev[0] = "l"; ev.append([])
            if any(d.name(x) == "ChordSymbolInInstrumentStaveStreamEventDefinition"
                   and Fraction(d.get(x, "position")) == pos - off for x in ev[3]):
                continue                          # this player already has its own chord symbol here
            c = d.clone(new)
            d.set(c, "eventID", str(next_id)); next_id += 1
            d.set(c, "position", str(pos - off))
            i = 0
            while i < len(ev[3]) and Fraction(d.get(ev[3][i], "position") or "0") <= pos - off:
                i += 1
            ev[3].insert(i, c)
            added += 1
    return added


# ---------------------------------------------------------------- create rehearsal marks and barlines (MARK-1, BAR-1)

BARLINES = {"double": "kDouble", "thick": "kThick", "final": "kFinal", "single": "kSingle", "dashed": "kDashed",
            "dotted": "kDotted", "start-repeat": "kStartRepeat", "end-repeat": "kEndRepeat", "none": "kNone"}


def rehearsal_marks(p: Project):
    """{displayed bar: suffix without ': '} of the rehearsal marks in the flow."""
    d = p.doc
    out = {}
    for e in _timebase_events(p):
        if d.name(e) == "RehearsalMarkEventDefinition":
            data = d.child(e, "data")
            suf = (d.get(data, "customSuffix") if data is not None else "") or ""
            out[p.bar_at(Fraction(d.get(e, "position"))).label] = suf[1:].strip() if suf.startswith(":") else suf
    return out


def add_rehearsal_mark(p: Project, bar, suffix=""):
    """A rehearsal mark at the start of a displayed bar (Dorico numbers it; the suffix is ours). Returns False if
    one is there already (then set_rehearsal_mark_suffix)."""
    d = p.doc
    pos = bar_position(p, bar)
    ev = _timebase_events(p)
    if any(d.name(e) == "RehearsalMarkEventDefinition" and Fraction(d.get(e, "position")) == pos for e in ev):
        return False
    node = d.Node("RehearsalMarkEventDefinition", [
        d.A("eventID", _new_event_id(d)), d.A("position", str(pos)), d.A("secondaryPosition", "0"),
        d.A("duration", "0"), d.A("secondaryEndOffset", "0"), d.Node("propertyTable", [d.E("entries")]),
        d.Node("data", [d.A("customSuffix", ": " + suffix if suffix else "")])])
    _insert_sorted(d, ev, node)
    return True


def _bar_division_table(d):
    t = d.find("BarDivisionElementTableDefinition")
    if not t:
        raise KeyError("no bar division element table")
    return d.list_of(t[0], "array")


def barlines(p: Project):
    """{displayed bar: barline type (kDouble, kThick, ...)} for bars that start with a barline change."""
    d = p.doc
    els = {d.get(e, "elementID"): e for e in _bar_division_table(d)}
    out = {}
    for e in _timebase_events(p):
        if d.name(e) != "BarDivisionEventDefinition":
            continue
        el = els.get(d.get(e, "barDivisionElementID"))
        data = d.child(el, "barDivisionData") if el is not None else None
        bl = d.child(data, "barlineChangeIfAny") if data is not None else None
        if bl is not None and bl[0] == "n" and d.get(bl, "type"):
            out[p.bar_at(Fraction(d.get(e, "position"))).label] = d.get(bl, "type")
    return out


def _set_barline_type(d, element, kind):
    data = d.child(element, "barDivisionData")
    bl = d.child(data, "barlineChangeIfAny")
    if bl is not None and bl[0] == "n":
        d.set(bl, "type", kind)
        return
    new = d.Node("barlineChangeIfAny", [d.A("type", kind)])
    kids = data[3]
    if bl is not None:
        kids[kids.index(bl)] = new
    else:
        kids.append(new)


def set_barline(p: Project, bar, kind):
    """The barline at the start of a displayed bar ('double', 'thick', ... or a Dorico name such as kDouble).
    Reuses the bar division event at that bar (a shared element is copied first); otherwise copies the element
    in force there (same time signature, hidden) and adds an event pointing to it (BAR-1)."""
    d = p.doc
    kind = BARLINES.get(str(kind).lower(), kind)
    pos = bar_position(p, bar)
    table = _bar_division_table(d)
    els = {d.get(e, "elementID"): e for e in table}
    ev = _timebase_events(p)
    divs = [e for e in ev if d.name(e) == "BarDivisionEventDefinition"]
    here = [e for e in divs if Fraction(d.get(e, "position")) == pos]
    new_el_id = str(max(int(x) for x in els if str(x).lstrip("-").isdigit()) + 1)
    if here:
        e = here[0]
        el = els[d.get(e, "barDivisionElementID")]
        refs = [r for r in str(d.get(el, "referencingEventIDs") or "").replace(",", " ").split() if r]
        if len(refs) > 1:                       # shared: give this event its own copy
            el2 = d.clone(el)
            d.set(el2, "elementID", new_el_id)
            d.set(el2, "referencingEventIDs", d.get(e, "eventID"))
            d.set(el, "referencingEventIDs", " ".join(r for r in refs if r != d.get(e, "eventID")))
            table.append(el2)
            d.set(e, "barDivisionElementID", new_el_id)
            el = el2
        _set_barline_type(d, el, kind)
        return "changed"
    before = [e for e in divs if Fraction(d.get(e, "position")) < pos]
    if not before:
        raise KeyError("no bar division before bar %s to copy the time signature from" % bar)
    src = els[d.get(before[-1], "barDivisionElementID")]
    el = d.clone(src)
    eid = _new_event_id(d)
    d.set(el, "elementID", new_el_id)
    d.set(el, "referencingEventIDs", eid)
    pt = d.child(el, "propertyTable")                # hide the repeated time signature
    entries = d.list_of(pt, "entries")
    entries[:] = [x for x in entries if d.get(x, "propertyType") != "kTimeSignatureHide"]
    entries.append(d.Node("entry", [d.A("propertyType", "kTimeSignatureHide"), d.A("value", 'string: "true"')]))
    _set_barline_type(d, el, kind)
    table.append(el)
    node = d.Node("BarDivisionEventDefinition", [
        d.A("eventID", eid), d.A("position", str(pos)), d.A("secondaryPosition", "0"), d.A("duration", "0"),
        d.A("secondaryEndOffset", "0"), d.Node("propertyTable", [d.E("entries")]),
        d.A("barDivisionElementID", new_el_id)])
    _insert_sorted(d, ev, node)
    return "added"
