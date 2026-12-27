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
    voice_stream_id: str = ""
    voice_direction: str = ""
    articulations: tuple = ()
    pitch_exact: Fraction = None

    @property
    def end(self):
        return self.position + self.duration


@dataclass
class KeySignature:
    position: Fraction
    root: str
    accidental: str
    mode: str
    event_id: str = ""
    element_id: str = ""
    instrument_id: str = ""


@dataclass
class Tempo:
    position: Fraction
    kind: str
    text: str = ""
    bpm: float = None
    beat_unit: str = ""
    duration: Fraction = Fraction(0)
    final_percent: float = None
    event_id: str = ""


@dataclass
class Dynamic:
    instrument_id: str
    stave: int
    position: Fraction
    duration: Fraction
    kind: str
    marking: str
    subito: bool = False
    group_id: str = ""
    event_id: str = ""
    linked: bool = False
    linked_count: int = 1
    intensity_modifier: str = ""


@dataclass
class Slur:
    instrument_id: str
    voice_stream_id: str
    position: Fraction
    duration: Fraction
    slur_type: str = "kCurvedSlur"
    line_type: str = ""
    element_id: str = ""
    event_id: str = ""


@dataclass
class Clef:
    instrument_id: str
    stave: int
    position: Fraction
    clef_id: str
    non_transposing_clef_id: str = ""
    event_id: str = ""


@dataclass
class Barline:
    position: Fraction
    barline_type: str
    event_id: str = ""
    element_id: str = ""


@dataclass
class RepeatMarker:
    position: Fraction
    kind: str
    qualification: str = ""
    is_jump: bool = False
    event_id: str = ""


@dataclass
class RepeatEnding:
    position: Fraction
    duration: Fraction
    event_id: str = ""


@dataclass
class Pause:
    position: Fraction
    pause_type: str
    style: str = ""
    instrument_id: str = ""
    stave: int = 0
    event_id: str = ""


@dataclass
class Ottava:
    instrument_id: str
    stave: int
    position: Fraction
    duration: Fraction
    shift: str
    entity_id: str = ""
    event_id: str = ""


@dataclass
class PlayingTechnique:
    instrument_id: str
    voice_stream_id: str
    position: Fraction
    duration: Fraction
    name: str
    entity_id: str = ""
    appearance_type: str = ""
    event_id: str = ""


@dataclass
class PedalLine:
    instrument_id: str
    stave: int
    position: Fraction
    duration: Fraction
    pedal_type: str = ""
    event_id: str = ""


@dataclass
class Tuplet:
    instrument_id: str
    voice_stream_id: str
    position: Fraction
    duration: Fraction
    num: int
    den: int
    event_id: str = ""


_ARTICULATION_PROPS = (
    "kArticulationDuration",
    "kArticulationForce",
    "kNoteOutwardJazzArticulationType",
    "kNoteInwardJazzArticulationType",
)
# beatUnits: only 8 (a quarter note) has been seen in real files so far; other values are shown as "unit=N"
# until a file with a known tempo in another beat unit confirms them.
_BEAT_UNITS = {8: "1/4"}


def _unquote_prop(raw):
    if not raw:
        return ""
    if '"' in raw:
        return raw.split('"', 1)[1].rsplit('"', 1)[0]
    if ":" in raw:
        return raw.split(":", 1)[1].strip()
    return raw


def _parse_intensity(intensity_str, custom_after=""):
    """
    Parse ImmediateChangeDynamicDefinition/intensity into a readable dynamic marking. The first value is the
    family: 0 = forte, 1 = piano; then mezzo (mf, mp) or a count (f, ff, fff / p, pp, ppp). Observed in Dorico
    6.2.40: NoteInput.CreateDynamic?Definition=mf writes {int: 0}, {}, {bool: true}, {} and
    EventEdit.DynamicIntensityIncrease turns it into {int: 0}, {}, {bool: false}, {int: 1} (f).
    """
    parts = re.findall(r"\{([^}]*)\}", intensity_str or "")
    base = ""
    if len(parts) >= 4:
        p0 = parts[0].strip()
        p2 = parts[2].strip()
        p3 = parts[3].strip()
        ch = "f" if p0 == "int: 0" else ("p" if p0 == "int: 1" else "")
        if ch:
            if p2 == "bool: true":
                base = "m" + ch
            elif p3.startswith("int:"):
                cnt = int(p3.split(":", 1)[1].strip())
                base = ch * max(1, cnt)
    if not base:
        base = intensity_str or ""
    return (base + " " + custom_after).strip() if custom_after else base


def _parse_beat_unit(bu_str):
    nums = [int(x) for x in re.findall(r"int:\s*(-?\d+)", bu_str or "")]
    if not nums:
        return ""
    unit = _BEAT_UNITS.get(nums[0], "unit=%d" % nums[0])
    dots = nums[1] if len(nums) > 1 and nums[1] > 0 else 0
    return unit + ("." * dots)


def _parse_combined_dynamic(direction, start_s, end_s):
    try:
        s_cnt = max(1, int(start_s or 1))
        e_cnt = max(1, int(end_s or 1))
    except ValueError:
        return direction or "combined"
    if direction == "kDown":
        return "f" * s_cnt + "p" * e_cnt
    if direction == "kUp":
        return "p" * s_cnt + "f" * e_cnt
    return "%s(%d->%d)" % (direction or "combined", s_cnt, e_cnt)


def _parse_force_dynamic(dtype, level_s):
    try:
        lvl = max(1, int(level_s or 1))
    except ValueError:
        lvl = 1
    if dtype == "kForceDynamicSfz":
        return "s" + ("f" * lvl) + "z"
    if dtype == "kForceDynamicFz":
        return ("f" * lvl) + "z"
    if dtype == "kForceDynamicRfz":
        return "r" + ("f" * lvl) + "z"
    return dtype or "force"


_OTTAVA_LABELS = {
    "line.ottava.up.8": "8va",
    "line.ottava.down.8": "8vb",
    "line.ottava.up.15": "15ma",
    "line.ottava.down.15": "15mb",
}
_REPEAT_BARLINES = {"kStartRepeat", "kEndRepeat", "kEndAndStartRepeat"}


def _parse_tuplet(tdef):
    nums = [int(x) for x in re.findall(r"\{int:\s*(-?\d+)\}", tdef or "")]
    if len(nums) >= 2 and nums[1] != 0:
        return nums[0], nums[1]
    return (nums[0], 1) if nums else (3, 2)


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
        self.flow_index = flow_index
        self.flows = [
            {"index": i, "id": d.get(fl, "flowID") or str(i), "name": d.get(fl, "flowName") or ("Flow %d" % (i + 1))}
            for i, fl in enumerate(flows)
        ]
        self._load_players()
        if not flows:
            self.flow_name = ""
            self.flow = None
            self.blocks, self.instances = {}, {}
            self.voice_streams, self.stave_streams = {}, {}
            self.stream_stave, self.voice_info, self.stave_stream_to_inst = {}, {}, {}
            self.timebase = None
            self.bars, self._bar_starts = [], []
            return
        if not (0 <= flow_index < len(flows)):
            raise IndexError("flow_index %d out of range (0..%d)" % (flow_index, len(flows) - 1))
        self.flow_name = self.flows[flow_index]["name"]
        self.flow = flows[flow_index]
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
        self.voice_info = {}
        self.stave_stream_to_inst = {}
        for fp in d.find("flowPlayer", f):
            for v in d.find("voiceStreamInfo", fp):
                vid = d.get(v, "voiceStreamID")
                iid = d.get(v, "instrumentID")
                stave = d.get(v, "defaultLogicalStaveID")
                self.voice_streams.setdefault(iid, []).append(vid)
                self.stream_stave[vid] = stave
                self.voice_info[vid] = {
                    "instrument_id": iid,
                    "stave": stave,
                    "direction": d.get(v, "voiceDirection") or "",
                    "ossia": d.get(v, "ossia") or "",
                    "slash_type": d.get(v, "slashType") or "",
                }
            for s in d.find("staveStreamInfo", fp):
                iid = d.get(s, "instrumentID")
                ssid = d.get(s, "staveStreamID")
                stave_idx = int(d.get(s, "nthStaveInInstrument") or 0)
                stave_id = d.get(s, "staveID")
                self.stave_streams.setdefault(iid, []).append((stave_idx, ssid, stave_id))
                if ssid:
                    self.stave_stream_to_inst[ssid] = (iid, stave_id)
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
            length = Fraction(n * 4, dd) if n > 0 and dd > 0 else Fraction(4)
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
                vinfo = self.voice_info.get(sid, {})
                def_stave = vinfo.get("stave")
                def_stave_int = int(def_stave) if def_stave and def_stave.lstrip("-").isdigit() else 0
                vdir = vinfo.get("direction", "")
                for pos, e in self.events(sid):
                    if d.name(e) != "NoteEventDefinition":
                        continue
                    sp = ""
                    vel = None
                    arts = []
                    for en in d.children(d.child(d.child(e, "propertyTable"), "entries")):
                        pt = d.get(en, "propertyType")
                        if pt == "kNoteSpelling":
                            sp = (d.get(en, "value") or "").split('"')[1] if '"' in (d.get(en, "value") or "") else ""
                        elif pt == "kNoteVelocity":
                            raw_v = d.get(en, "value") or ""
                            if raw_v.startswith("int:"):
                                vel = int(raw_v.split(":", 1)[1].strip())
                        elif pt in _ARTICULATION_PROPS:
                            val = _unquote_prop(d.get(en, "value"))
                            if val:
                                arts.append(val)
                    ov = d.get(e, "logicalStaveIDOverride")
                    stave = int(ov) if ov not in (None, "", "-1") and ov.lstrip("-").isdigit() else def_stave_int
                    raw_pitch = d.get(e, "pitch") or "0"
                    if "/" in raw_pitch:
                        p_exact = Fraction(raw_pitch)
                        pitch_i = int(round(p_exact))
                    else:
                        p_exact = None
                        pitch_i = int(raw_pitch)
                    out.append(Note(iid, pos, Fraction(d.get(e, "duration") or "0"), pitch_i,
                                    sp, d.get(e, "eventID") or "", stave=stave, velocity=vel,
                                    voice_stream_id=sid or "", voice_direction=vdir, articulations=tuple(arts),
                                    pitch_exact=p_exact))
        out.sort(key=lambda n: (n.instrument_id, n.position, n.pitch))
        return out

    # ------------------------------------------------------------ musical markings
    def key_signatures(self, instrument_id=None):
        """Key signatures from TonalityDivisionEventDefinition (global timebase and local staff streams)."""
        if self.flow is None:
            return []
        d, f = self.doc, self.flow
        els = {}
        for el in d.find("TonalityDivisionElementDefinition", f):
            ks = d.child(d.child(el, "tonalityDivisionData"), "keySignature")
            if ks is None:
                continue
            rn = d.child(ks, "root")
            mode = d.get(rn, "tonalityType") or "" if rn is not None else ""
            inner = d.child(rn, "root") if rn is not None else None
            root = (d.get(inner, "noteName") or "") if inner is not None else ""
            acc_id = (d.get(inner, "accidentalID") or "") if inner is not None else ""
            acc = acc_id.rsplit(".", 1)[-1] if "." in acc_id else acc_id
            els[d.get(el, "elementID")] = (root, acc, mode)

        out = []
        if self.timebase is not None and instrument_id is None:
            for e in d.children(d.child(self.timebase, "events")):
                if d.name(e) == "TonalityDivisionEventDefinition":
                    eid = d.get(e, "tonalityDivisionElementID") or ""
                    root, acc, mode = els.get(eid, ("", "", ""))
                    out.append(KeySignature(
                        position=Fraction(d.get(e, "position") or "0"),
                        root=root, accidental=acc, mode=mode,
                        event_id=d.get(e, "eventID") or "", element_id=eid, instrument_id="",
                    ))
        for iid, stave_list in self.stave_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for _, ssid, _ in stave_list:
                for pos, e in self.events(ssid):
                    if d.name(e) == "TonalityDivisionEventDefinition":
                        eid = d.get(e, "tonalityDivisionElementID") or ""
                        root, acc, mode = els.get(eid, ("", "", ""))
                        out.append(KeySignature(
                            position=pos, root=root, accidental=acc, mode=mode,
                            event_id=d.get(e, "eventID") or "", element_id=eid, instrument_id=iid,
                        ))
        out.sort(key=lambda k: (k.position, k.instrument_id))
        return out

    def tempos(self):
        """Immediate and gradual tempo changes from the flow's global timebase stream."""
        d = self.doc
        out = []
        if self.timebase is None:
            return out
        for e in d.children(d.child(self.timebase, "events")):
            nm = d.name(e)
            pos = Fraction(d.get(e, "position") or "0")
            ev_id = d.get(e, "eventID") or ""
            dt = d.child(e, "data")
            if nm == "ImmediateTempoChangeEventDefinition":
                kind = (d.get(dt, "type") or "kAbsolute") if dt is not None else "kAbsolute"
                text = ((d.get(dt, "text") or "") or (d.get(dt, "presetID") or "")) if dt is not None else ""
                at = d.child(dt, "absoluteTempo") if dt is not None else None
                bpm = None
                bu = ""
                if at is not None:
                    tv = d.get(at, "tempoValue")
                    if tv and tv.lstrip("-").isdigit() and int(tv) > 0:
                        bpm = round(60_000_000 / int(tv), 2)
                    bu = _parse_beat_unit(d.get(at, "beatUnits"))
                out.append(Tempo(position=pos, kind=kind, text=text, bpm=bpm, beat_unit=bu, event_id=ev_id))
            elif nm == "GradualTempoChangeEventDefinition":
                text = ((d.get(dt, "text") or "") or (d.get(dt, "presetID") or "")) if dt is not None else ""
                fp = d.get(dt, "finalTempoPercent") if dt is not None else None
                out.append(Tempo(
                    position=pos, kind="kGradual", text=text,
                    duration=Fraction(d.get(e, "duration") or "0"),
                    final_percent=float(fp) if fp else None, event_id=ev_id,
                ))
        out.sort(key=lambda t: t.position)
        return out

    def dynamics(self, instrument_id=None):
        """Immediate, gradual, combined, and force dynamics from DynamicGroupEventDefinition in staff and voice streams."""
        if self.flow is None:
            return []
        d, f = self.doc, self.flow
        groups = {}
        ref_counts = {}
        for el in d.find("DynamicGroupElementDefinition", f):
            gid = d.get(el, "elementID")
            refs = [x for x in (d.get(el, "referencingEventIDs") or "").split(",") if x.strip()]
            ref_counts[gid] = max(1, len(refs))
            subs = []
            for sub in d.children(d.child(el, "subElements")):
                snm = d.name(sub)
                spos = Fraction(d.get(sub, "position") or "0")
                cd = d.child(sub, "commonDef")
                subito = (d.get(cd, "subito") == "true") if cd is not None else False
                if snm == "ImmediateChangeDynamicDefinition":
                    custom_after = ""
                    pt = d.child(sub, "propertyTable")
                    ent = d.child(pt, "entries") if pt is not None else None
                    for en in d.children(ent) if ent is not None else ():
                        if d.get(en, "propertyType") == "kDynamicCustomTextAfter":
                            custom_after = _unquote_prop(d.get(en, "value"))
                    marking = _parse_intensity(d.get(sub, "intensity") or "", custom_after)
                    raw_mod = d.get(sub, "intensityModifier") or ""
                    mod = "" if raw_mod in ("", "steamVariantList:list: {}, {}") else raw_mod
                    subs.append((spos, Fraction(0), "immediate", marking, subito, mod))
                elif snm == "GradualChangeDynamicDefinition":
                    gdir = d.get(sub, "direction") or ""
                    gtype = d.get(sub, "type") or "kCrescOrDim"
                    marking = "cresc." if gdir == "kGradualDynamicUp" else ("dim." if gdir == "kGradualDynamicDown" else gdir)
                    if gtype == "kMessaDiVoce":
                        marking = "messa di voce"
                    if d.get(sub, "hasNiente") == "true":
                        marking = (marking + " (niente)").strip()
                    gdur = Fraction(d.get(sub, "duration") or "0")
                    subs.append((spos, gdur, "gradual", marking, subito, ""))
                elif snm == "CombinedDynamicDefinition":
                    marking = _parse_combined_dynamic(
                        d.get(sub, "direction") or "",
                        d.get(sub, "startIntensity"),
                        d.get(sub, "endIntensity"),
                    )
                    subs.append((spos, Fraction(0), "combined", marking, subito, ""))
                elif snm == "ForceDynamicDefinition":
                    marking = _parse_force_dynamic(d.get(sub, "type") or "", d.get(sub, "intensityLevel"))
                    subs.append((spos, Fraction(0), "force", marking, subito, ""))
            groups[gid] = subs

        out = []
        seen_ev = set()
        streams_to_scan = []
        for iid, stave_list in self.stave_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for stave_idx, ssid, _ in stave_list:
                streams_to_scan.append((iid, stave_idx, ssid))
        for iid, sids in self.voice_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for sid in sids:
                st = self.voice_info.get(sid, {}).get("stave")
                st_idx = int(st) if st and st.lstrip("-").isdigit() else 0
                streams_to_scan.append((iid, st_idx, sid))

        for iid, st_idx, sid in streams_to_scan:
            for pos, e in self.events(sid):
                if d.name(e) != "DynamicGroupEventDefinition":
                    continue
                ev_id = d.get(e, "eventID") or ""
                if ev_id and ev_id in seen_ev:
                    continue
                seen_ev.add(ev_id)
                gid = d.get(e, "dynamicGroupID") or ""
                ev_dur = Fraction(d.get(e, "duration") or "0")
                rc = ref_counts.get(gid, 1)
                subs = groups.get(gid) or [(Fraction(0), ev_dur, "group", "", False, "")]
                for spos, sdur, kind, marking, subito, mod in subs:
                    out.append(Dynamic(
                        instrument_id=iid, stave=st_idx, position=pos + spos,
                        duration=sdur if sdur else ev_dur, kind=kind, marking=marking,
                        subito=subito, group_id=gid, event_id=ev_id,
                        linked=rc > 1, linked_count=rc, intensity_modifier=mod,
                    ))
        out.sort(key=lambda x: (x.instrument_id, x.position, x.stave))
        return out

    def slurs(self, instrument_id=None):
        """Slurs from SlurEventDefinition (voice streams) resolved against SlurElementTableDefinition."""
        if self.flow is None:
            return []
        d, f = self.doc, self.flow
        els = {}
        for el in d.find("SlurElementDefinition", f):
            stype, ltype = "kCurvedSlur", ""
            for en in d.children(d.child(d.child(el, "propertyTable"), "entries")):
                pt = d.get(en, "propertyType")
                if pt == "kSlurCurvatureStyle":
                    stype = _unquote_prop(d.get(en, "value")) or stype
                elif pt == "kSlurLineType":
                    ltype = _unquote_prop(d.get(en, "value"))
            els[d.get(el, "elementID")] = (stype, ltype)

        out = []
        for iid, sids in self.voice_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for sid in sids:
                for pos, e in self.events(sid):
                    if d.name(e) != "SlurEventDefinition":
                        continue
                    eid = d.get(e, "slurElementID") or ""
                    stype, ltype = els.get(eid, ("kCurvedSlur", ""))
                    out.append(Slur(
                        instrument_id=iid, voice_stream_id=sid or "", position=pos,
                        duration=Fraction(d.get(e, "duration") or "0"),
                        slur_type=stype, line_type=ltype, element_id=eid,
                        event_id=d.get(e, "eventID") or "",
                    ))
        out.sort(key=lambda x: (x.instrument_id, x.position))
        return out

    def clefs(self, instrument_id=None):
        """Clefs from ClefEventDefinition in staff streams."""
        d = self.doc
        out = []
        for iid, stave_list in self.stave_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for stave_idx, ssid, _ in stave_list:
                for pos, e in self.events(ssid):
                    if d.name(e) != "ClefEventDefinition":
                        continue
                    eids = d.child(e, "entityIDs")
                    tr = (d.get(eids, "idForTransposingLayouts") or "") if eids is not None else ""
                    ntr = (d.get(eids, "idForNonTransposingLayouts") or "") if eids is not None else ""
                    out.append(Clef(
                        instrument_id=iid, stave=stave_idx, position=pos,
                        clef_id=tr, non_transposing_clef_id=ntr,
                        event_id=d.get(e, "eventID") or "",
                    ))
        out.sort(key=lambda c: (c.instrument_id, c.position, c.stave))
        return out

    def barlines(self):
        """Non-default barline changes from BarDivisionEventDefinition in the flow's timebase stream."""
        if self.flow is None or self.timebase is None:
            return []
        d, f = self.doc, self.flow
        btypes = {}
        for bd in d.find("BarDivisionElementDefinition", f):
            bc = d.child(d.child(bd, "barDivisionData"), "barlineChangeIfAny")
            if bc is not None:
                bt = d.get(bc, "type") or ""
                if bt:
                    btypes[d.get(bd, "elementID")] = bt
        out = []
        for e in d.children(d.child(self.timebase, "events")):
            if d.name(e) != "BarDivisionEventDefinition":
                continue
            el_id = d.get(e, "barDivisionElementID") or ""
            bt = btypes.get(el_id)
            if bt:
                out.append(Barline(
                    position=Fraction(d.get(e, "position") or "0"),
                    barline_type=bt,
                    event_id=d.get(e, "eventID") or "",
                    element_id=el_id,
                ))
        out.sort(key=lambda x: x.position)
        return out

    def repeats(self):
        """Repeat barlines, repeat markers (Segno/Coda/Fine/D.S./D.C./To Coda), and repeat endings."""
        rep_bars = [b for b in self.barlines() if b.barline_type in _REPEAT_BARLINES]
        markers, endings = [], []
        if self.timebase is not None:
            d = self.doc
            for e in d.children(d.child(self.timebase, "events")):
                nm = d.name(e)
                pos = Fraction(d.get(e, "position") or "0")
                ev_id = d.get(e, "eventID") or ""
                if nm == "RepeatMarkerEventDefinition":
                    st = d.get(e, "sectionType") or ""
                    jq = d.child(e, "jumpTypeAndQualification")
                    jt = (d.get(jq, "jumpType") or "") if jq is not None else ""
                    qual = (d.get(jq, "jumpQualification") or "") if jq is not None else ""
                    if st or jt:
                        markers.append(RepeatMarker(
                            position=pos, kind=st or jt, qualification=qual, is_jump=bool(jt), event_id=ev_id,
                        ))
                elif nm == "RepeatEndingLineEventDefinition":
                    endings.append(RepeatEnding(
                        position=pos, duration=Fraction(d.get(e, "duration") or "0"), event_id=ev_id,
                    ))
        markers.sort(key=lambda x: x.position)
        endings.sort(key=lambda x: x.position)
        return {"barlines": rep_bars, "markers": markers, "endings": endings}

    def pauses(self, instrument_id=None):
        """Fermatas, breath marks, and caesuras from PauseEventDefinition (timebase and staff streams)."""
        d = self.doc
        out = []

        def _parse_pause(pos, e, iid, stave_idx):
            pd = d.child(e, "pauseData")
            ptype = (d.get(pd, "pauseType") or "") if pd is not None else ""
            style = ""
            if pd is not None:
                style = (d.get(pd, "fermataDuration") or d.get(pd, "breathMarkAppearance")
                         or d.get(pd, "caesuraAppearance") or "")
            out.append(Pause(
                position=pos, pause_type=ptype, style=style, instrument_id=iid,
                stave=stave_idx, event_id=d.get(e, "eventID") or "",
            ))

        if self.timebase is not None and instrument_id is None:
            for e in d.children(d.child(self.timebase, "events")):
                if d.name(e) == "PauseEventDefinition":
                    _parse_pause(Fraction(d.get(e, "position") or "0"), e, "", 0)
        for iid, stave_list in self.stave_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for stave_idx, ssid, _ in stave_list:
                for pos, e in self.events(ssid):
                    if d.name(e) == "PauseEventDefinition":
                        _parse_pause(pos, e, iid, stave_idx)
        out.sort(key=lambda x: (x.position, x.instrument_id, x.stave))
        return out

    def ottavas(self, instrument_id=None):
        """Octave lines (8va/8vb/15ma/15mb) from OttavaLineEventDefinition in staff streams."""
        d = self.doc
        out = []
        for iid, stave_list in self.stave_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for stave_idx, ssid, _ in stave_list:
                for pos, e in self.events(ssid):
                    if d.name(e) == "OttavaLineEventDefinition":
                        eid = d.get(e, "entityID") or ""
                        out.append(Ottava(
                            instrument_id=iid, stave=stave_idx, position=pos,
                            duration=Fraction(d.get(e, "duration") or "0"),
                            shift=_OTTAVA_LABELS.get(eid, eid), entity_id=eid,
                            event_id=d.get(e, "eventID") or "",
                        ))
        out.sort(key=lambda x: (x.instrument_id, x.position, x.stave))
        return out

    def playing_techniques(self, instrument_id=None):
        """Playing techniques from PlayingTechniqueEventDefinition in voice streams."""
        d = self.doc
        names = {}
        for ent in d.find("PlayingTechniqueAppearanceEntityDefinition"):
            eid = d.get(ent, "entityID")
            if eid:
                names[eid] = d.get(ent, "name") or eid
        out = []
        for iid, sids in self.voice_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for sid in sids:
                for pos, e in self.events(sid):
                    if d.name(e) == "PlayingTechniqueEventDefinition":
                        eid = d.get(e, "appearanceEntityID") or d.get(e, "entityID") or ""
                        out.append(PlayingTechnique(
                            instrument_id=iid, voice_stream_id=sid or "", position=pos,
                            duration=Fraction(d.get(e, "duration") or "0"),
                            name=names.get(eid, eid.rsplit(".", 1)[-1] if "." in eid else eid),
                            entity_id=eid, appearance_type=d.get(e, "appearanceType") or "",
                            event_id=d.get(e, "eventID") or "",
                        ))
        out.sort(key=lambda x: (x.instrument_id, x.position))
        return out

    def pedal_lines(self, instrument_id=None):
        """Pedal lines from PedalLineEventDefinition in staff streams."""
        d = self.doc
        out = []
        for iid, stave_list in self.stave_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for stave_idx, ssid, _ in stave_list:
                for pos, e in self.events(ssid):
                    if d.name(e) == "PedalLineEventDefinition":
                        out.append(PedalLine(
                            instrument_id=iid, stave=stave_idx, position=pos,
                            duration=Fraction(d.get(e, "duration") or "0"),
                            pedal_type=d.get(e, "pedalLineType") or "",
                            event_id=d.get(e, "eventID") or "",
                        ))
        out.sort(key=lambda x: (x.instrument_id, x.position, x.stave))
        return out

    def tuplets(self, instrument_id=None):
        """Tuplets from TupletEventDefinition in voice streams."""
        d = self.doc
        out = []
        for iid, sids in self.voice_streams.items():
            if instrument_id is not None and iid != instrument_id:
                continue
            for sid in sids:
                for pos, e in self.events(sid):
                    if d.name(e) == "TupletEventDefinition":
                        num, den = _parse_tuplet(d.get(e, "tupletDefinition"))
                        out.append(Tuplet(
                            instrument_id=iid, voice_stream_id=sid or "", position=pos,
                            duration=Fraction(d.get(e, "duration") or "0"),
                            num=num, den=den, event_id=d.get(e, "eventID") or "",
                        ))
        out.sort(key=lambda x: (x.instrument_id, x.position))
        return out

    def markings(self, kind="all", instrument_id=None, first_pos=None, last_pos=None):
        """Combined musical markings (keys, tempos, dynamics, slurs, clefs, repeats, pauses, ottavas, techniques, pedals, tuplets)."""
        def _in_range(pos):
            return (first_pos is None or pos >= first_pos) and (last_pos is None or pos < last_pos)

        def _inst_name(iid):
            return self.instruments[iid].player_name if iid in self.instruments else iid

        res = {}
        if kind in ("all", "keys"):
            res["key_signatures"] = [
                {"where": self.where(k.position), "position": str(k.position), "root": k.root,
                 "accidental": k.accidental, "mode": k.mode,
                 "instrument": _inst_name(k.instrument_id) if k.instrument_id else "global"}
                for k in self.key_signatures(instrument_id) if _in_range(k.position)
            ]
        if kind in ("all", "tempos"):
            res["tempos"] = [
                {"where": self.where(t.position), "position": str(t.position), "kind": t.kind,
                 "text": t.text, "bpm": t.bpm, "beat_unit": t.beat_unit,
                 "duration": str(t.duration), "final_percent": t.final_percent}
                for t in self.tempos() if _in_range(t.position)
            ]
        if kind in ("all", "dynamics"):
            res["dynamics"] = [
                {"instrument": _inst_name(x.instrument_id), "stave": x.stave, "where": self.where(x.position),
                 "position": str(x.position), "duration": str(x.duration), "kind": x.kind,
                 "marking": x.marking, "subito": x.subito, "linked": x.linked}
                for x in self.dynamics(instrument_id) if _in_range(x.position)
            ]
        if kind in ("all", "slurs"):
            res["slurs"] = [
                {"instrument": _inst_name(s.instrument_id), "voice_stream": s.voice_stream_id,
                 "where": self.where(s.position), "position": str(s.position),
                 "duration": str(s.duration), "slur_type": s.slur_type, "line_type": s.line_type}
                for s in self.slurs(instrument_id) if _in_range(s.position)
            ]
        if kind in ("all", "clefs"):
            res["clefs"] = [
                {"instrument": _inst_name(c.instrument_id), "stave": c.stave,
                 "where": self.where(c.position), "position": str(c.position),
                 "clef": c.clef_id, "non_transposing_clef": c.non_transposing_clef_id}
                for c in self.clefs(instrument_id) if _in_range(c.position)
            ]
        if kind in ("all", "repeats"):
            rep = self.repeats()
            items = (
                [{"type": "barline", "where": self.where(b.position), "position": str(b.position), "kind": b.barline_type}
                 for b in rep["barlines"] if _in_range(b.position)]
                + [{"type": "jump" if m.is_jump else "marker", "where": self.where(m.position),
                    "position": str(m.position), "kind": m.kind, "qualification": m.qualification}
                   for m in rep["markers"] if _in_range(m.position)]
                + [{"type": "ending", "where": self.where(e.position), "position": str(e.position),
                    "duration": str(e.duration)}
                   for e in rep["endings"] if _in_range(e.position)]
            )
            items.sort(key=lambda x: Fraction(x["position"]))
            res["repeats"] = items
        if kind in ("all", "pauses"):
            res["pauses"] = [
                {"instrument": _inst_name(p.instrument_id) if p.instrument_id else "global", "stave": p.stave,
                 "where": self.where(p.position), "position": str(p.position),
                 "pause_type": p.pause_type, "style": p.style}
                for p in self.pauses(instrument_id) if _in_range(p.position)
            ]
        if kind in ("all", "ottavas"):
            res["ottavas"] = [
                {"instrument": _inst_name(o.instrument_id), "stave": o.stave,
                 "where": self.where(o.position), "position": str(o.position),
                 "duration": str(o.duration), "shift": o.shift, "entity": o.entity_id}
                for o in self.ottavas(instrument_id) if _in_range(o.position)
            ]
        if kind in ("all", "techniques"):
            res["techniques"] = [
                {"instrument": _inst_name(t.instrument_id), "voice_stream": t.voice_stream_id,
                 "where": self.where(t.position), "position": str(t.position),
                 "duration": str(t.duration), "name": t.name, "entity": t.entity_id}
                for t in self.playing_techniques(instrument_id) if _in_range(t.position)
            ]
        if kind in ("all", "pedals"):
            res["pedals"] = [
                {"instrument": _inst_name(p.instrument_id), "stave": p.stave,
                 "where": self.where(p.position), "position": str(p.position),
                 "duration": str(p.duration), "pedal_type": p.pedal_type}
                for p in self.pedal_lines(instrument_id) if _in_range(p.position)
            ]
        if kind in ("all", "tuplets"):
            res["tuplets"] = [
                {"instrument": _inst_name(t.instrument_id), "voice_stream": t.voice_stream_id,
                 "where": self.where(t.position), "position": str(t.position),
                 "duration": str(t.duration), "ratio": "%d:%d" % (t.num, t.den)}
                for t in self.tuplets(instrument_id) if _in_range(t.position)
            ]
        return res

    def summary(self):
        b = self.bars
        rep = self.repeats()
        return {
            "file": self.path,
            "flow_index": self.flow_index,
            "flow_name": self.flow_name,
            "flows": self.flows,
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
            "key_signatures": [
                {"bar": self.bar_at(k.position).label, "root": k.root, "accidental": k.accidental, "mode": k.mode}
                for k in self.key_signatures() if not k.instrument_id
            ],
            "tempos": [
                {"bar": self.bar_at(t.position).label, "kind": t.kind, "text": t.text, "bpm": t.bpm, "beat_unit": t.beat_unit}
                for t in self.tempos()
            ],
            "repeat_markers": [
                {"bar": self.bar_at(m.position).label, "kind": m.kind}
                for m in rep["markers"]
            ],
            "repeat_barlines": len(rep["barlines"]),
        }
