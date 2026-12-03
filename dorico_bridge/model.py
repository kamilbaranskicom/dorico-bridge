"""
High-level, read-only view of a Dorico project: players, instruments (ranges, transposition),
bars (time signatures, displayed bar numbers, rehearsal marks) and notes.

All pitches are MIDI numbers at CONCERT pitch (C4 = 60), which is how Dorico stores them.
All positions are quarter notes from the start of the flow (fractions.Fraction).
"""
from dataclasses import dataclass, field
from fractions import Fraction
import bisect
import re

from .dtn import Doc

NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_MAJ_PERF = {1: 0, 2: 2, 3: 4, 4: 5, 5: 7, 6: 9, 7: 11}


def clean_name(s):
    """Dorico name markup -> plain text ('Trumpet (B{@flat@}) 1' -> 'Trumpet (Bb) 1')."""
    return re.sub(r"\{@(flat|sharp|natural)@\}", lambda m: {"flat": "b", "sharp": "#", "natural": ""}[m.group(1)], s or "")


def pitch_from_name(s):
    """'A#3' / 'Bb2' / 'C4' -> MIDI number (C4 = 60)."""
    s = s.strip()
    letter, rest = s[0].upper(), s[1:]
    acc = 0
    while rest and rest[0] in "#b":
        acc += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    return 12 * (int(rest) + 1) + _STEP[letter] + acc


def pitch_name(p, spelling=None):
    """MIDI -> 'F#4'. With a Dorico spelling letter ('G' for 68) the name follows it ('G#4' not 'Ab4')."""
    octave = p // 12 - 1
    if spelling and spelling[0] in _STEP:
        base = _STEP[spelling[0]]
        diff = (p % 12 - base + 6) % 12 - 6
        oct_ = (p - base - diff) // 12 - 1
        return spelling[0] + ("#" * diff if diff > 0 else "b" * -diff) + str(oct_)
    return NOTE_NAMES[p % 12] + str(octave)


def interval_semitones(number, quality="kIntervalMajorOrPerfect"):
    """Dorico stores transpositions as diatonic interval numbers (2 = major 2nd, 5 = perfect 5th, 8 = octave)."""
    sign = -1 if number < 0 else 1
    n = abs(number)
    octaves, simple = (n - 1) // 7, (n - 1) % 7 + 1
    semis = _MAJ_PERF[simple] + 12 * octaves
    if quality == "kIntervalMinor":
        semis -= 1
    elif quality == "kIntervalAugmented":
        semis += 1
    elif quality == "kIntervalDiminished":
        semis -= 1 if simple in (1, 4, 5) else 2
    return sign * semis


@dataclass
class Instrument:
    id: str
    entity: str
    name: str
    player_id: str
    player_name: str
    standard_range: tuple = None      # (low, high) MIDI, concert pitch
    advanced_range: tuple = None
    written_offset: int = 0           # semitones: written pitch = concert + written_offset
    staves: int = 1
    unpitched: bool = False

    @property
    def family(self):
        parts = self.entity.split(".")
        return parts[1] if len(parts) > 1 else self.entity


@dataclass
class Note:
    instrument_id: str
    position: Fraction
    duration: Fraction
    pitch: int
    spelling: str = ""
    event_id: str = ""
    stave: int = 0
    velocity: int = None

    @property
    def end(self):
        return self.position + self.duration


@dataclass
class Bar:
    index: int            # 1-based bar of the flow
    start: Fraction
    length: Fraction      # in quarter notes
    time_signature: str
    label: str = ""       # displayed bar number ("0a", "12")
    mark: str = ""        # rehearsal mark suffix starting here


class Project:
    def __init__(self, path, flow_index=0):
        self.path = path
        self.doc = d = Doc(path)
        flows = d.find("flow")
        self.flow = flows[flow_index]
        self._load_players()
        self._load_streams()
        self._load_bars()

    # ------------------------------------------------------------ players
    def _load_players(self):
        d = self.doc
        self.players, self.instruments = [], {}
        for p in d.find("scorePlayer"):
            pid, pname = d.get(p, "playerID"), clean_name(d.get(p, "displayName"))
            self.players.append({"id": pid, "name": pname})
            ins = d.child(p, "instruments")
            for i in d.children(ins):
                if d.name(i) != "instrument":
                    continue
                entity = d.get(i, "entityID") or ""
                nd = d.child(i, "nameData")
                name = clean_name(d.get(nd, "uiName")) if nd is not None else entity
                std, adv = d.get(i, "standardRange"), d.get(i, "advancedRange")
                tr = d.child(i, "transposition")
                off = 0
                if tr is not None:
                    v = d.get(tr, "intervalForTransposingScores") or ""
                    if "int:" in v:
                        num = int(v.split("int:")[1].split("}")[0])
                        q = v.split("string:")[1].split('"')[1] if "string:" in v else "kIntervalMajorOrPerfect"
                        off = interval_semitones(num, q)
                rng = lambda s: tuple(pitch_from_name(x) for x in s.split("-")) if s and "-" in s else None
                unp = ("unpitched" in entity) or (".kit." in entity) or entity.startswith("instrument.kit")
                self.instruments[d.get(i, "instrumentID")] = Instrument(
                    id=d.get(i, "instrumentID"), entity=entity, name=name or entity, player_id=pid, player_name=pname,
                    standard_range=rng(std), advanced_range=rng(adv), written_offset=off,
                    staves=int(d.get(i, "numStaves") or 1), unpitched=unp)

    # ------------------------------------------------------------ streams
    def _load_streams(self):
        d, f = self.doc, self.flow
        self.blocks = {d.get(b, "blockID"): b for b in d.find("block", f)}
        self.instances = {}
        for bi in d.find("blockInstance", f):
            self.instances.setdefault(d.get(bi, "streamID"), []).append(
                (d.get(bi, "blockID"), Fraction(d.get(bi, "position"))))
        self.voice_streams, self.stave_streams = {}, {}   # instrumentID -> [streamID]
        self.stream_stave = {}
        for fp in d.find("flowPlayer", f):
            for v in d.find("voiceStreamInfo", fp):
                self.voice_streams.setdefault(d.get(v, "instrumentID"), []).append(d.get(v, "voiceStreamID"))
                self.stream_stave[d.get(v, "voiceStreamID")] = d.get(v, "defaultLogicalStaveID")
            for s in d.find("staveStreamInfo", fp):
                self.stave_streams.setdefault(d.get(s, "instrumentID"), []).append(
                    (int(d.get(s, "nthStaveInInstrument") or 0), d.get(s, "staveStreamID"), d.get(s, "staveID")))
        tb = [b for b in self.blocks.values() if d.get(b, "parentEventStreamType") == "kGlobalTimebaseStream"]
        self.timebase = tb[0] if tb else None

    def events(self, stream_id):
        """(absolute_position, event_node) for every event of a stream."""
        d = self.doc
        out = []
        for bid, off in self.instances.get(stream_id, []):
            ev = d.child(self.blocks[bid], "events")
            for e in d.children(ev):
                out.append((off + Fraction(d.get(e, "position") or "0"), e))
        return out

    # ------------------------------------------------------------ bars
    def _load_bars(self):
        d = self.doc
        ts, numbering, marks = [], [], {}
        elements = {}
        for t in d.find("BarDivisionElementTableDefinition", self.flow):
            for e in d.find("BarDivisionElementDefinition", t):
                elements[d.get(e, "elementID")] = e
        end = Fraction(0)
        if self.timebase is not None:
            for e in d.children(d.child(self.timebase, "events")):
                pos = Fraction(d.get(e, "position") or "0")
                kind = d.name(e)
                if kind == "BarDivisionEventDefinition":
                    el = elements.get(d.get(e, "barDivisionElementID"))
                    if el is None:
                        continue
                    num = [d.val(x) for x in d.walk(el) if x[0] == "a" and d.name(x) == "numerator"]
                    den = [d.val(x) for x in d.walk(el) if x[0] == "a" and d.name(x) == "denominator"]
                    if num:
                        ts.append((pos, int(num[0]), int(den[0])))
                    bn = d.child(d.child(el, "barDivisionData"), "barNumberChangeIfAny")
                    if bn is not None:
                        numbering.append((pos, d.get(bn, "sequence"), int(d.get(bn, "index") or 1),
                                          d.get(bn, "newPrimaryIndexForSubordinateChange")))
                elif kind == "RehearsalMarkEventDefinition":
                    data = d.child(e, "data")
                    marks[pos] = (d.get(data, "customSuffix") if data is not None else "") or ""
                end = max(end, pos)
        for iid in self.voice_streams:
            for sid in self.voice_streams[iid]:
                for p, e in self.events(sid):
                    end = max(end, p + Fraction(d.get(e, "duration") or "0"))
        ts.sort()
        if not ts:
            ts = [(Fraction(0), 4, 4)]
        self.bars = []
        pos, i, primary, sub = Fraction(0), 0, 1, None
        changes = {p: (s, ix, np) for p, s, ix, np in numbering}
        while pos < end or not self.bars:
            while i + 1 < len(ts) and ts[i + 1][0] <= pos:
                i += 1
            _, n, dd = ts[i]
            if pos in changes:
                s, ix, np = changes[pos]
                if s == "kUseSubordinateSequence":
                    primary = int(np) if np not in (None, "") else primary
                    sub = ix
                else:
                    primary, sub = ix, None
            label = "%d%s" % (primary, chr(96 + sub)) if sub else str(primary)
            length = Fraction(n * 4, dd)
            self.bars.append(Bar(len(self.bars) + 1, pos, length, "%d/%d" % (n, dd), label,
                                 marks.get(pos, "").lstrip(": ").strip()))
            if sub:
                sub += 1
            else:
                primary += 1
            pos += length
        self._bar_starts = [b.start for b in self.bars]

    def bar_at(self, position):
        i = bisect.bisect_right(self._bar_starts, position) - 1
        return self.bars[max(i, 0)]

    def where(self, position):
        """'bar 12 beat 3' style location (displayed bar number, 1-based beat in quarter notes)."""
        b = self.bar_at(position)
        beat = position - b.start + 1
        beat_s = str(int(beat)) if beat.denominator == 1 else "%.2f" % float(beat)
        return "%s:%s" % (b.label, beat_s)

    def section_at(self, position):
        """Most recent rehearsal mark at or before position."""
        name = ""
        for b in self.bars:
            if b.start > position:
                break
            if b.mark:
                name = b.mark
        return name

    # ------------------------------------------------------------ notes
    def notes(self, instrument_id=None):
        d = self.doc
        out = []
        for iid, streams in self.voice_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for sid in streams:
                for pos, e in self.events(sid):
                    if d.name(e) != "NoteEventDefinition":
                        continue
                    sp = ""
                    vel = None
                    for en in d.children(d.child(d.child(e, "propertyTable"), "entries")):
                        pt = d.get(en, "propertyType")
                        if pt == "kNoteSpelling":
                            sp = (d.get(en, "value") or "").split('"')[1] if '"' in (d.get(en, "value") or "") else ""
                        elif pt == "kNoteVelocity":
                            raw_v = d.get(en, "value") or ""
                            if raw_v.startswith("int:"):
                                vel = int(raw_v.split(":", 1)[1].strip())
                    out.append(Note(iid, pos, Fraction(d.get(e, "duration") or "0"), int(d.get(e, "pitch") or 0),
                                    sp, d.get(e, "eventID") or "", velocity=vel))
        out.sort(key=lambda n: (n.instrument_id, n.position, n.pitch))
        return out

    def summary(self):
        b = self.bars
        return {
            "file": self.path,
            "players": len(self.players),
            "instruments": [
                {"id": i.id, "player": i.player_name, "name": i.name, "entity": i.entity,
                 "standard_range": [pitch_name(x) for x in i.standard_range] if i.standard_range else None,
                 "advanced_range": [pitch_name(x) for x in i.advanced_range] if i.advanced_range else None,
                 "written_offset_semitones": i.written_offset, "unpitched": i.unpitched}
                for i in self.instruments.values()],
            "bars": len(b),
            "time_signatures": sorted({x.time_signature for x in b}),
            "rehearsal_marks": [{"bar": x.label, "name": x.mark} for x in b if x.mark],
        }
