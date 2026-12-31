"""
MCP server for dorico-bridge: gives an AI agent tools to inspect, analyse and edit Dorico projects
and to drive a running Dorico.

Run (stdio):   python3 -m dorico_bridge.mcp_server
Requires:      pip install mcp
Config (env):  DORICO_BRIDGE_HS_BASE   bridge folder of hammerspoon/doricobridge.lua (enables live tools via Hammerspoon)
               DORICO_BRIDGE_REMOTE=1  use Dorico's Remote Control API for live commands

All file tools take absolute paths of .dorico files and never overwrite their input:
edits are written to `out_path` (a new file). Positions and bars are Dorico's displayed bar numbers.
Steinberg does not support projects changed outside Dorico: an edited copy is an experiment for the user to
open and check in Dorico (README, "A note on file edits").
"""
import json
import os

try:                                    # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:                     # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .model import Project, pitch_name
from . import ranges as _ranges, edit as _edit, audit as _audit

mcp = _Server("dorico-bridge")
_cache = {}


def _project(path, flow_index=0):
    st = os.stat(path)
    key = (path, st.st_mtime, st.st_size, flow_index)
    if key not in _cache:
        _cache.clear()
        _cache[key] = Project(path, flow_index=flow_index)
    return _cache[key]


def _inst(p, name):
    for i in p.instruments.values():
        if name in (i.player_name, i.name, i.id):
            return i
    raise ValueError("unknown instrument/player %r; known: %s" % (name, sorted({i.player_name for i in p.instruments.values()})))


def _guard(out_path, path):
    if os.path.abspath(out_path) == os.path.abspath(path):
        raise ValueError("out_path must differ from the input file (keep versions)")


# ------------------------------------------------------------------ read

@mcp.tool()
def project_summary(path: str, flow: int = 1) -> str:
    """Players, instruments (concert-pitch standard/advanced ranges, transposition), flows, bars, time signatures, key signatures, tempos, rehearsal marks."""
    return json.dumps(_project(path, flow_index=flow - 1).summary(), ensure_ascii=False)


@mcp.tool()
def list_notes(path: str, instrument: str, first_bar: str = "", last_bar: str = "", flow: int = 1) -> str:
    """Notes of one player/instrument as 'bar:beat pitch duration' lines (concert pitch, C4 = middle C), including velocity, voice direction, and articulations."""
    p = _project(path, flow_index=flow - 1)
    iid = _inst(p, instrument).id
    lo = _edit.bar_position(p, first_bar) if first_bar else None
    hi = None
    if last_bar:
        b = next(x for x in p.bars if x.label == str(last_bar))
        hi = b.start + b.length
    rows = [
        "%s %s %s%s%s" % (
            p.where(n.position), pitch_name(n.pitch, n.spelling), n.duration,
            " vel=%d" % n.velocity if n.velocity is not None else "",
            " [%s]" % ",".join(n.articulations) if n.articulations else "",
        )
        for n in p.notes(iid) if (lo is None or n.position >= lo) and (hi is None or n.position < hi)
    ]
    return "\n".join(rows[:2000]) or "(no notes)"


@mcp.tool()
def list_markings(path: str, kind: str = "all", instrument: str = "", first_bar: str = "", last_bar: str = "",
                  flow: int = 1) -> str:
    """Musical markings in one flow; kind: all|dynamics|slurs|tempos|keys|clefs|repeats|pauses|ottavas|techniques|pedals|tuplets."""
    p = _project(path, flow_index=flow - 1)
    iid = _inst(p, instrument).id if instrument else None
    lo = _edit.bar_position(p, first_bar) if first_bar else None
    hi = None
    if last_bar:
        b = next(x for x in p.bars if x.label == str(last_bar))
        hi = b.start + b.length
    return json.dumps(p.markings(kind=kind, instrument_id=iid, first_pos=lo, last_pos=hi), ensure_ascii=False)


@mcp.tool()
def audit_score(path: str, flow: int = 1, include_ranges: bool = True, include_lyrics: bool = True) -> str:
    """Read-only musical & engraving consistency audit (repeat structure, dynamics coverage, ranges with ottavas, lyrics, user library references)."""
    p = _project(path, flow_index=flow - 1)
    return json.dumps(_audit.audit_score(p, include_ranges=include_ranges, include_lyrics=include_lyrics), ensure_ascii=False)


@mcp.tool()
def check_ranges(path: str, transpose_semitones: int = 0, errors_only: bool = False, flow: int = 1) -> str:
    """
    Find notes outside each instrument's range, optionally as if the piece were transposed first
    (e.g. -3 = minor third down; the file is not changed). Returns JSON issues, each with ranked proposals:
    octave (move the phrase), swap (re-voice with another instrument of the section), reassign (give the
    phrase to a resting instrument), octave_notes (last resort).
    """
    r = _ranges.check_ranges(_project(path, flow_index=flow - 1), transpose=transpose_semitones, include_warnings=not errors_only)
    return json.dumps(r, ensure_ascii=False)


@mcp.tool()
def compare_transpositions(path: str, semitones: list[int]) -> str:
    """Count range problems for several global transpositions (e.g. [-3, 9]) to choose the best one."""
    return json.dumps(_ranges.compare_transpositions(_project(path), semitones), ensure_ascii=False)


@mcp.tool()
def dump_tree(path: str, prefix: str = "kScore", depth: int = 2) -> str:
    """Raw view of the score.dtn tree under a path prefix (e.g. 'kScore/idGenerators'). For exploring the format."""
    d = _project(path).doc
    out = []

    def walk(n, pth):
        here = pth + "/" + d.name(n) if pth else d.name(n)
        if not (here.startswith(prefix) or prefix.startswith(here)):
            return
        if here.startswith(prefix):
            lvl = here.count("/") - prefix.count("/")
            out.append("  " * lvl + (d.name(n) + " = " + repr(d.val(n)) if n[0] == "a" else d.name(n)))
            if lvl >= depth or len(out) > 3000:
                return
        for c in d.children(n):
            walk(c, here)
    walk(d.root, "")
    return "\n".join(out)

# ------------------------------------------------------------------ edit (writes a new file)

@mcp.tool()
def shift_notes(path: str, out_path: str, instrument: str, first_bar: str, last_bar: str, semitones: int,
                only_outside_range: bool = False) -> str:
    """Move one instrument's notes in a bar range by whole octaves (+-12, +-24). Writes out_path."""
    _guard(out_path, path)
    p = Project(path)
    n = _edit.shift_notes(p, _inst(p, instrument).id, first_bar, last_bar, semitones, only_outside_range)
    p.doc.save(out_path)
    return "%d note(s) moved %+d semitones; written %s" % (n, semitones, out_path)


@mcp.tool()
def set_note_velocities(path: str, out_path: str, instrument: str = "", velocity: int = None,
                        first_bar: str = "", last_bar: str = "", velocities_by_event: dict = None) -> str:
    """
    Set (1..127) or clear (None) per-note MIDI playback velocity overrides (SPEC NOTE-5).
    Either pass velocities_by_event ({eventID: vel_or_None}) or instrument + velocity (+ optional bar range).
    Writes out_path.
    """
    _guard(out_path, path)
    p = Project(path)
    if velocities_by_event is not None:
        n = _edit.set_note_velocity(p, velocities_by_event)
    else:
        if not instrument:
            raise ValueError("pass either velocities_by_event or instrument")
        n = _edit.set_velocities(p, _inst(p, instrument).id, velocity, first_bar or None, last_bar or None)
    p.doc.save(out_path)
    return "%d note(s) velocity updated; written %s" % (n, out_path)


@mcp.tool()
def add_breaks(path: str, out_path: str, layout: str, bars: list[str], frame_break: bool = False,
               wait_for_next: bool = False) -> str:
    """Add system (or frame) breaks before the given bars in one layout (optionally with kWaitForSystemBreak). Writes out_path."""
    _guard(out_path, path)
    p = Project(path)
    added = _edit.add_system_breaks(
        p, layout, bars, "kFrameBreak" if frame_break else "kSystemBreak", wait_for_next=wait_for_next
    )
    p.doc.save(out_path)
    return "added before bars %s; written %s" % (added, out_path)


@mcp.tool()
def set_system_indent(path: str, out_path: str, layout: str, bar: str,
                      left_indent: float = 0, right_indent: float = 0,
                      clear: bool = False, flow: int = 1) -> str:
    """Set or clear a per-system horizontal indent (in staff spaces) at `bar` in one layout (e.g. narrowing a short system). Writes out_path."""
    _guard(out_path, path)
    p = Project(path)
    def _fmt(v):
        return str(int(v)) if float(v).is_integer() else str(v)
    pos = _edit.set_system_indent(
        p, layout, bar,
        None if clear else _fmt(left_indent),
        None if clear else _fmt(right_indent),
        flow=flow,
    )
    p.doc.save(out_path)
    return "system indent at bar %s (pos %s) updated; written %s" % (bar, pos, out_path)


@mcp.tool()
def set_chord_symbols(path: str, out_path: str, player: str, mode: str) -> str:
    """Chord symbols for a player: 'show', 'hide' or 'default' (rhythm section only). Writes out_path."""
    _guard(out_path, path)
    p = Project(path)
    if not _edit.set_chord_symbols(p, player, mode):
        raise ValueError("unknown player %r" % player)
    p.doc.save(out_path)
    return "written %s" % out_path

@mcp.tool()
def chords_erase_background(path: str, out_path: str, layout: str = "") -> str:
    """File edit (Dorico not needed): Erase background on every chord symbol, globally or locally in one
    layout (by name). Writes the same records Dorico writes. Use for many files at once."""
    _guard(out_path, path)
    p = Project(path)
    n, staves = _edit.chords_erase_background(p, layout or None)
    p.doc.save(out_path)
    return "%d chord symbol(s) changed (staves %s) -> %s. Prefer dorico_set_property in Dorico when unsure which staves show chords." % (n, ",".join(staves), out_path)


@mcp.tool()
def chords_simplify_for(path: str, out_path: str, players: list[str], max_interval: str = "k7",
                        keep_alterations: list[str] = ["kSuspended"]) -> str:
    """
    File edit: give the named players their own simplified chord symbols (Dorico's 'input to one
    instrument only'), e.g. C13(#11) -> C7, while the score keeps the full chords. max_interval: kNone
    (triads), k6, k7, k9, k11, k13. Alterations are dropped except the types in keep_alterations.
    Only chords that actually change get a copy.
    """
    _guard(out_path, path)
    p = Project(path)
    n = _edit.chords_for_instruments(p, players, max_interval, tuple(keep_alterations))
    p.doc.save(out_path)
    return "%d instrument-specific chord symbol(s) added -> %s" % (n, out_path)


# ------------------------------------------------------------------ lyrics

@mcp.tool()
def lyrics_check(path: str, players: list[str] = [], what: str = "all", wordlist: str = "",
                 language: str = "", ignore_words: list[str] = [], strict: bool = False) -> str:
    """
    Check lyrics: what = "show" (text per voice), "compare" (voices that should sing the same words:
    word and syllable differences incl. hyphenation and melisma), "hyphenation" (broken words),
    "typos" (likely misspellings; give a word list / hunspell .dic for a dictionary check), "orphans"
    (syllables that print but belong to no note), or "all".
    language (e.g. "pl"): with "hyphenation"/"all", also list divisions that are wrong in that language
    (split letter pairs such as "c-z", a part with no vowel). strict=True adds the stricter convention for
    sung text (Polish: divide after a vowel) as suggestions; the user decides on those. Skip words in other
    languages with ignore_words.
    Each finding has bar:beat and the lyric event id(s) for lyrics_set_syllable / move / delete.
    """
    from . import lyrics as L
    p = _project(path)
    names = players or sorted({k[0] for k in L.read_lyrics(p)})
    out = {}
    if what in ("show", "all"):
        out["text"] = L.format_report(p, players or None)
    if what in ("compare", "all"):
        out["compare"] = L.compare_voices(p, names)
    if what in ("hyphenation", "all"):
        out["hyphenation"] = L.hyphenation_issues(p)
        if language:
            out["hyphenation_style"] = L.hyphenation_style(p, language, players or None, ignore_words, strict)
    if what in ("orphans", "all"):
        out["orphans"] = [x for x in L.orphan_syllables(p) if not players or x["player"] in players]
    if what in ("typos", "all"):
        out["typos"] = L.suspicious_words(p, L.load_wordlist(wordlist) if wordlist else None)
    return json.dumps(out, ensure_ascii=False, default=str)


@mcp.tool()
def lyrics_compare_reference(path: str, reference_text: str, players: list[str] = []) -> str:
    """
    Compare the lyrics of each voice with a reference version of the song text (found by you on the web or
    given by the user). Returns only differences (single words with bar:beat) and a match summary per voice.
    Use public-domain or user-provided texts; do not store or reproduce the reference text.
    """
    from . import lyrics as L
    return json.dumps(L.compare_reference(_project(path), reference_text, players or None), ensure_ascii=False, default=str)


@mcp.tool()
def lyrics_set_syllable(path: str, out_path: str, event_id: str, text: str = "", syllable_type: str = "",
                        melisma_duration: str = "") -> str:
    """Fix one syllable (text, syllableType kStart|kMiddle|kEnd|kWholeWord, melisma duration in quarters; 0 = none)
    and write a new file. Open it in Dorico to check."""
    from . import lyrics as L
    _guard(out_path, path)
    p = Project(path)
    L.set_syllable(p, event_id, text or None, syllable_type or None, melisma_duration or None)
    p.doc.save(out_path)
    return "written %s" % out_path


@mcp.tool()
def lyrics_move_syllable(path: str, out_path: str, event_ids: list[str], position: str = "",
                         to_next_note: bool = False) -> str:
    """Move lyric events (e.g. orphans from lyrics_check) to an absolute position in quarter notes, or with
    to_next_note=True to the next note of their own instrument, and write a new file."""
    from . import lyrics as L
    from fractions import Fraction
    _guard(out_path, path)
    p = Project(path)
    done = []
    for ev in event_ids:
        pos = L.next_note_position(p, ev) if to_next_note else position
        if pos in (None, ""):
            raise ValueError("event %s: no position (give position, or no later note for to_next_note)" % ev)
        L.move_syllable(p, ev, pos)
        done.append("%s -> %s" % (ev, p.where(Fraction(pos))))
    p.doc.save(out_path)
    return "moved %s; written %s" % (", ".join(done), out_path)


@mcp.tool()
def lyrics_delete_syllable(path: str, out_path: str, event_ids: list[str]) -> str:
    """Delete lyric events (and their lyric elements), e.g. orphans that duplicate a syllable, and write a new file."""
    from . import lyrics as L
    _guard(out_path, path)
    p = Project(path)
    for ev in event_ids:
        L.delete_syllable(p, ev)
    p.doc.save(out_path)
    return "deleted %d lyric event(s); written %s" % (len(event_ids), out_path)


# ------------------------------------------------------------------ layouts, page templates, Project Info

@mcp.tool()
def layout_list(path: str) -> str:
    """Start here for layout questions: every layout with its type, page size (A4, A3, Letter, ... with points),
    bar-number frequency and page template set."""
    from . import layout as LY
    from .dtn import Doc
    return json.dumps(LY.layouts(Doc(path)), ensure_ascii=False)


@mcp.tool()
def search_options(path: str, query: str, kind: str = "all", target: str = "", limit: int = 100) -> str:
    """Search Engraving, Layout, Notation, Playback, and Note Input options in score.dtn (kind: all|engraving|layout|notation|playback|note-input)."""
    from . import options as OPT
    from .dtn import Doc
    return json.dumps(OPT.search_options(Doc(path), query, kind=kind, target=target or None, limit=limit), ensure_ascii=False)


@mcp.tool()
def get_options(path: str, kind: str, option_path: str = "", target: str = "") -> str:
    """Read an option value or group dictionary from Engraving, Layout, Notation, Playback, or Note Input options."""
    from . import options as OPT
    from .dtn import Doc
    return json.dumps(OPT.get_option(Doc(path), kind, option_path, target=target or None), ensure_ascii=False)


@mcp.tool()
def set_project_option(path: str, out_path: str, kind: str, option_path: str, value: str, target: str = "") -> str:
    """Change any scalar Engraving, Layout, Notation, Playback, or Note Input option and write out_path."""
    from . import options as OPT
    from .dtn import Doc
    _guard(out_path, path)
    d = Doc(path)
    res = OPT.set_option(d, kind, option_path, value, target=target or None)
    d.save(out_path)
    return json.dumps({"changes": res, "out_path": out_path}, ensure_ascii=False)


@mcp.tool()
def search_dorico_ui(query: str, app_path: str = "", limit: int = 40) -> str:
    """Search installed Dorico application UI strings and manual help links locally (read-only)."""
    from . import options as OPT
    return json.dumps(OPT.search_dorico_ui(query, app_path=app_path or None, limit=limit), ensure_ascii=False)


@mcp.tool()
def layout_get_option(path: str, layout: str, option: str = "") -> str:
    """A Layout Options value or group by path ('' = every option of the layout). Common paths:
    barNumberLayoutOptions/barNumberFrequency (kEverySystem | kEveryBar | kEveryNBars), barNumberLayoutOptions/
    barNumberInterval, pageSizeAndMarginOptions/pageWidth and /pageHeight (points), pageNumberOptions,
    defaultSpaceSize, showMultiRests, hideEmptyStavesPolicy. A wrong name returns the names that exist there."""
    from . import layout as LY
    from .dtn import Doc
    return json.dumps(LY.get_option(Doc(path), layout, option), ensure_ascii=False)


@mcp.tool()
def layout_set_option(path: str, out_path: str, layouts: str, option: str, value: str) -> str:
    """Change an existing Layout Options value and write a new file. layouts: a name, names joined by commas,
    '*', 'kPartLayout' or 'kFullScoreLayout'. Enum values are Dorico names (kEveryBar); read them first with
    layout_get_option. Check the result in an exported PDF."""
    from . import layout as LY
    from .dtn import Doc
    _guard(out_path, path)
    d = Doc(path)
    r = LY.set_option(d, layouts, option, value)
    d.save(out_path)
    return json.dumps({"changed": r, "written": out_path}, ensure_ascii=False)


@mcp.tool()
def layout_page_size(path: str, out_path: str, layouts: str, size: str, landscape: bool = False) -> str:
    """Set the page size (A4, A3, A5, B4, Letter, Tabloid, Concert, 'WxH' points or 'WxHmm') and write a new file."""
    from . import layout as LY
    from .dtn import Doc
    _guard(out_path, path)
    d = Doc(path)
    r = LY.set_page_size(d, layouts, size, landscape)
    d.save(out_path)
    return json.dumps({"changed": r, "written": out_path}, ensure_ascii=False)


@mcp.tool()
def layout_headers(path: str, layout: str, flow: int = 1) -> str:
    """What the layout's page templates print: every text frame with its paragraph style, raw text with tokens
    ({@flowComposer@}), the text shown (tokens resolved from Project Info) and tokens the bridge cannot resolve."""
    from . import layout as LY
    from .dtn import Doc
    return json.dumps(LY.headers(Doc(path), layout, flow), ensure_ascii=False)


@mcp.tool()
def anonymize_project(path: str, out_path: str) -> str:
    """Copy a project without Project Info, user paths, export folders and preview images, and list what still
    looks personal (names, titles or lyrics remembered as private). Use before attaching a project anywhere."""
    from .privacy import anonymize, fixture_problems
    from .contribute import private_terms
    _guard(out_path, path)
    anonymize(path, out_path)
    return json.dumps({"written": out_path, "still_personal": fixture_problems(out_path, private_terms())}, ensure_ascii=False)


@mcp.tool()
def project_info(path: str, set_fields: dict = {}, flow: int = 0, out_path: str = "") -> str:
    """Read Project Info (project and every flow); with set_fields {field: value} change fields of the project
    (flow=0) or of flow N and write out_path. Fields: title, subtitle, composer, arranger, lyricist, artist,
    copyist, publisher, editor, copyright, dedication, workNumber, composerDates, compositionYear, otherInfo."""
    from . import layout as LY
    from .dtn import Doc
    d = Doc(path)
    if not set_fields:
        return json.dumps(LY.project_info(d), ensure_ascii=False)
    _guard(out_path, path)
    old = {k: LY.set_info(d, k, v, flow or None) for k, v in set_fields.items()}
    d.save(out_path)
    return json.dumps({"old": old, "written": out_path}, ensure_ascii=False)


# ------------------------------------------------------------------ live Dorico

def _hs():
    """
    Hammerspoon transport from the environment:
      DORICO_BRIDGE_HS_BASE       bridge folder as seen by this process (required)
      DORICO_BRIDGE_HS_MAC_BASE   the same folder as seen by the Mac (if different, e.g. from a VM)
      DORICO_BRIDGE_HS_MODULE     path of hammerspoon/doricobridge.lua on the Mac
      DORICO_BRIDGE_DORICO_SCRIPT Lua file Dorico runs on Script > Run Last Script
      DORICO_BRIDGE_AGENT         who this agent is, for reservations (default: mcp-<process id>@<host>)
    """
    from .live import Hammerspoon
    base = os.environ.get("DORICO_BRIDGE_HS_BASE")
    if not base:
        raise RuntimeError("live tools need DORICO_BRIDGE_HS_BASE (Hammerspoon bridge folder)")
    return Hammerspoon(base, mac_base=os.environ.get("DORICO_BRIDGE_HS_MAC_BASE"),
                       module=os.environ.get("DORICO_BRIDGE_HS_MODULE"),
                       dorico_script=os.environ.get("DORICO_BRIDGE_DORICO_SCRIPT"), owner=_OWNER)


_OWNER = os.environ.get("DORICO_BRIDGE_AGENT") or "mcp-%d@%s" % (os.getpid(), __import__("socket").gethostname().split(".")[0])


@mcp.tool()
def dorico_reserve(task: str, minutes: int = 2) -> str:
    """Reserve the running Dorico for a multi-step task (open, edit, export, close) so other agents get a BUSY
    answer instead of interfering. Renewed by every live call; expires `minutes` after the last one. If another
    agent holds it, the answer starts with BUSY: wait the time it names or use the file tools meanwhile.
    Multi-step workflows (dorico_export_pdfs, transpose_score, learning) reserve by themselves."""
    return _hs().reserve(task, ttl=max(1, minutes) * 60)[1]


@mcp.tool()
def dorico_finish(save: bool = True) -> str:
    """End your work in Dorico: save (save=True) and close the projects you opened, then release the reservation.
    Never discards changes and never closes projects you did not open. Call it when your task is done."""
    return _hs().finish(save=save)[1]


@mcp.tool()
def dorico_status() -> str:
    """Who has reserved Dorico (if anyone), for what, until when; and the bridge state (idle, busy, paused)."""
    hs = _hs()
    l = hs.lease()
    return json.dumps({"you": hs.owner, "state": hs.state(), "reservation": l}, ensure_ascii=False)


def _mac_path(path):
    """Map a local path to the Mac's view: DORICO_BRIDGE_PATH_MAP='<local prefix>=<mac prefix>'."""
    m = os.environ.get("DORICO_BRIDGE_PATH_MAP")
    if m and "=" in m:
        loc, mac = m.split("=", 1)
        if path.startswith(loc):
            return mac + path[len(loc):]
    return path


def _knowledge():
    from .knowledge import Knowledge
    return Knowledge()


@mcp.tool()
def find(query: str, state: str = "unknown", limit: int = 8) -> str:
    """
    START HERE for any task on a Dorico project. Describe the task in words (English or Polish), e.g.
    "system breaks in the piano part", "nawroty stron w pauzach". Returns verbs (the task) with their ways:
    offline (edit a copy of the file, no Dorico) and live (running Dorico), each with status and a ready command,
    which way to take for `state`, and how to check the result; plus capabilities, recipes, private plugin tools
    and matching options from the options atlas.
    state: closed | open-saved | open-unsaved | user-working | unknown (the project's state in Dorico).
    Take a verified way; check the result as `verify` says; use screenshots/clicking only if nothing fits, and say why.
    """
    from .find import find as _find
    return json.dumps(_find(query, state=state, limit=limit), ensure_ascii=False)


@mcp.tool()
def apply_plan(plan: dict, path: str, out_path: str = "", dry_run: bool = False) -> str:
    """
    Make the project at `path` match `plan`, changing only what differs, in a new file (default: next _kNN
    version; never the input). The new file is read back: items still different are returned as failed and go to
    the problem list. Plan keys: marks {bar: suffix}, breaks {layout: [bars] | {system: [...], frame: [...]}},
    layout_options {layout|'*': {path: value}}, options {engraving|notation: {path: value}},
    page_size {layout: 'A3' | 'A4 landscape'}, project_info {field: value}, flow_info {flow: {field: value}},
    chords {erase_background, show: [players], hide: [players]}, steps [{verb, note}] (other verbs: listed with
    how to run them). Use dry_run to see what would change.
    """
    from . import apply as AP
    return json.dumps(AP.apply(plan, path, out=out_path or None, dry_run=dry_run), ensure_ascii=False, default=str)


@mcp.tool()
def choose_way(verb_id: str, state: str = "unknown") -> str:
    """
    For a verb id from `find` (e.g. breaks.system), which way to take — offline file edit or live in Dorico — for
    the project's state in Dorico (closed | open-saved | open-unsaved | user-working | unknown), with the reason.
    """
    from . import verbs as VB
    v = VB.verb(verb_id)
    if not v:
        return json.dumps({"error": "unknown verb %r; use find" % verb_id})
    return json.dumps(VB.choose_way(v, state), ensure_ascii=False)


@mcp.tool()
def capabilities(layer: str = "", status: str = "") -> str:
    """
    What the bridge can do: built-in capabilities, recipes (recipe.*), private plugin capabilities and what it has
    learned (dialogs, commands). For a task, use `find` first: it also says which way to take.
    layer: file | live | learn; status: verified | implemented | recipe | learned.
    'recipe' = known to work (spec ids, notes) but not yet a tool: do it with dump_tree/edit tools or ask.
    """
    from .catalog import catalog
    return json.dumps(catalog(_knowledge(), layer or None, status or None), ensure_ascii=False)


@mcp.tool()
def dorico_command(commands: list[str]) -> str:
    """
    Run Dorico commands in the active project, in order, e.g. ["Edit.SelectAll", "Print.ExportAllLayoutsAsPDF"].
    Names: find_commands(). Executed != succeeded: check the result (file, log, PDF).
    """
    if os.environ.get("DORICO_BRIDGE_REMOTE"):
        from .live import RemoteControl
        rc = RemoteControl()
        rc.connect()
        try:
            return json.dumps(rc.command(*commands), ensure_ascii=False)
        finally:
            rc.close()
    return _hs().command(*commands)[1]


@mcp.tool()
def dorico_open(path: str) -> str:
    """Open a project in Dorico. Work on copies; one project at a time."""
    return _hs().open(_mac_path(path))[1]


@mcp.tool()
def dorico_close_all(discard_changes: bool = False) -> str:
    """Close every open project. Unsaved changes are kept (close cancelled) unless discard_changes=true."""
    return _hs().close_everything(discard=bool(discard_changes))[1]


@mcp.tool()
def dorico_save() -> str:
    """Save the active project (File > Save)."""
    return _hs().save()[1]


@mcp.tool()
def dorico_export_pdf() -> str:
    """Export every layout of the active project to PDF (Dorico's current export folder)."""
    return _hs().export_pdf()[1]


@mcp.tool()
def dorico_export_pdfs(path: str, dest: str, layouts: list[str] = []) -> str:
    """Export the PDFs of a project into folder `dest` from a copy, so neither the project nor its usual export
    folder changes (KNOWLEDGE LIVE-24). Requires no other project open. layouts: report only these."""
    from .workflows import export_pdfs
    return json.dumps(export_pdfs(_hs(), path, dest, _mac_path(dest), layouts or None), ensure_ascii=False)


@mcp.tool()
def dorico_switch_layout(name: str) -> str:
    """Show layout `name` (e.g. 'Full score') in the front window. Projects may open in a part layout."""
    ok, err = _hs().switch_layout(name)
    return "ok" if ok else "failed: %s" % err


@mcp.tool()
def dorico_dialog(menu: list[str], title: str, settings: list[list], confirm: str = "OK",
                  wait_command: str = "") -> str:
    """
    Drive any dialog: open it from `menu` (e.g. ["Write", "Transpose..."]), set controls in order
    (settings = [[control_id, value], ...]; ids from learn_dialog), press `confirm` ("OK", "Apply",
    "Cancel", or "" to leave it open), wait for `wait_command` in the log. Menu buttons take the item
    title, check boxes true/false, buttons are pressed. Returns the dialog state and executed commands.
    """
    r = _hs().dialog(menu, title, [tuple(x) for x in settings], confirm or None, wait_command or None)
    return json.dumps(r, ensure_ascii=False)


@mcp.tool()
def dorico_transpose(interval: str, direction: str) -> str:
    """Write > Transpose on everything in the CURRENT layout and view (interval m3, P5, ...; up/down).
    Condensed staves are not edited by Dorico: prefer transpose_score for whole projects."""
    return json.dumps(_hs().transpose(interval, direction), ensure_ascii=False)


@mcp.tool()
def transpose_score(path: str, interval: str, direction: str, layout: str = "Full score") -> str:
    """
    Transpose a whole project in Dorico on a NEW copy (original untouched), verify that every pitched note
    moved by the interval, and run the range check with proposals. path: local path of the project.
    Requires no other project open in Dorico.
    """
    from .workflows import transpose_score as ts
    r = ts(_hs(), path, interval, direction, mac_path=_mac_path(path), layout=layout)
    return json.dumps(r, ensure_ascii=False, default=str)


@mcp.tool()
def dorico_set_property(filter_name: str, property_type: str, value: str = "null: ", scope: str = "global",
                        layout: str = "") -> str:
    """
    In the open project: select every item of one kind (Filter.<filter_name>, e.g. "ChordSymbols") and set
    a property (id as stored in the file, e.g. "kChordSymbolEraseBackground"; value "null: " switches a
    flag on) globally or locally in one layout. Save with dorico_save. Example: all chord symbols erase
    background -> filter_name="ChordSymbols", property_type="kChordSymbolEraseBackground".
    """
    return json.dumps(_hs().set_property(filter_name, property_type, value, scope, layout or None), ensure_ascii=False)


# ------------------------------------------------------------------ learning

@mcp.tool()
def learn_menu_tree() -> str:
    """Read every Dorico menu item (path, enabled, shortcut) into the knowledge base. Returns the count."""
    h = _hs()
    k = _knowledge()
    k.version = h.dorico_version()
    tree = h.menu_tree()
    return "%d menu items stored (Dorico %s)" % (k.store_menus(tree), k.version)


@mcp.tool()
def find_menu(text: str) -> str:
    """Menu paths containing `text` (from learn_menu_tree)."""
    return json.dumps(_knowledge().find_menu(text), ensure_ascii=False)


@mcp.tool()
def learn_dialog(menu: list[str], title: str, name: str = "") -> str:
    """Open a dialog, record every control (AXIdentifier, role, value, menu options), cancel it, store it."""
    h = _hs()
    k = _knowledge()
    k.version = h.dorico_version()
    d = h.inspect_dialog(menu, title)
    if not d or not d.get("ok"):
        return "failed: %s" % (d or {}).get("error")
    return json.dumps(k.store_dialog(name or title, d), ensure_ascii=False)


@mcp.tool()
def learn_command_names() -> str:
    """
    Store every Dorico command name with its required/optional parameter names in the knowledge base.
    Source: the Remote Control API (official; needs Remote Control on, Allow once); fallback: names read
    from the application files (no parameters). Run once per Dorico version.
    """
    h = _hs()
    k = _knowledge()
    k.version = h.dorico_version()
    try:
        cmds = h.remote_commands()
        k.add_command_list(cmds)
        return "%d commands (%d with parameters) from the Remote Control API" % (
            len(cmds), sum(1 for c in cmds if c.get("requiredParameters") or c.get("optionalParameters")))
    except Exception as e:  # noqa: BLE001
        names = h.app_command_names()
        k.add_commands(names, "application")
        return "%d command names from the application files (Remote Control unavailable: %s)" % (len(names), str(e)[:120])


@mcp.tool()
def dorico_remote(requests: list[dict]) -> str:
    """
    Raw Remote Control API: e.g. [{"message": "getstatus"}, {"message": "getlayouts"},
    {"message": "getflows"}, {"command": "Edit.SelectAll"}]. Runs on the Mac through Hammerspoon.
    """
    return json.dumps(_hs().remote(requests), ensure_ascii=False)[:100000]


@mcp.tool()
def record_start() -> str:
    """Start watching: returns a mark. Ask the user to do something in Dorico, then call record_stop(mark)."""
    return str(_hs().log_mark())


@mcp.tool()
def record_stop(mark: int) -> str:
    """Commands Dorico executed since `mark` (with parameters when Dorico logs them); stored as learned."""
    h = _hs()
    cmds = h.commands_since(int(mark))
    k = _knowledge()
    k.version = h.dorico_version()
    k.add_commands(cmds, "observed")
    return json.dumps(cmds, ensure_ascii=False)


@mcp.tool()
def learn_begin(source_path: str, name: str) -> str:
    """
    Start a guided learning session: the bridge copies the project into <dir>/_learning/<name>/, opens the
    copy, saves a 'before' state and marks Dorico's log. Then ask the user to do ONE thing in Dorico by hand
    (the feature to learn) and call learn_end. Requires no other project open.
    """
    from .workflows import learn_begin as lb
    return json.dumps(lb(_hs(), _knowledge(), source_path, name, _mac_path(source_path)), ensure_ascii=False)


@mcp.tool()
def learn_end(name: str, description: str = "") -> str:
    """
    Finish a learning session: the commands Dorico executed (with parameters), save, tree diff before/after,
    and a draft FINDING.md (spec entry as Hypothesis, catalog/KNOWLEDGE drafts, checklist). Read the finding,
    then turn it into a spec property, a check, or a bridge function.
    Then invite the user to share it so they cannot miss it: end the reply with a short block of its own
    (bold line or small heading) saying what would be shared, that it is optional, and that `contribute`
    does it (the result's "share" text). Once per finding; send nothing without their yes.
    """
    from .workflows import learn_end as le
    return json.dumps(le(_hs(), _knowledge(), name, description), ensure_ascii=False)


@mcp.tool()
def contribute(name: str = "", repo: str = "", title: str = "", only: list[str] = [], send: bool = False,
               made_with: str = "") -> str:
    """
    Share what was learned (optional for the user). Checks the changed files of `repo` (default: this
    dorico-bridge checkout; use the dorico-file-format checkout for spec changes): tests, English only, no
    .dorico projects outside fixtures/, no tokens/sessions/personal paths, size limits. Title and description
    come from learning session `name` (FINDING.md). send=False shows the plan; call with send=True only
    after the user agreed to publish: branch learn/<name>, commit, push (fork if needed), pull request.
    made_with: who made the change, e.g. your agent name and model (required to send).
    """
    from . import contribute as C
    r = C.contribute(name or None, repo or None, title or None, only, False, send=send, knowledge=_knowledge(),
                     made_with=made_with or None)
    return C.format_report(r)


@mcp.tool()
def entity_list(path: str, collection: str = "", user_only: bool = False) -> str:
    """
    Library entities of a project (playing techniques, paragraph and font styles, line styles, instruments, ...):
    id, collection (e.g. paragraphStyles), kind, name, parent (parentEntityID) and the members storing it.
    user_only: only user-made entities (ids containing ".user.").
    """
    from .entities import Library
    return json.dumps(Library(path).entities(collection or None, user_only), ensure_ascii=False)


@mcp.tool()
def entity_copy(src: str, dst: str, out_path: str, ids: list[str], replace: bool = False) -> str:
    """
    Copy library entities `ids` from project `src` into a copy of `dst` written to `out_path` (dst is not
    changed), together with every stored entity they need that dst lacks (parents, names, styles, playing
    techniques), and add the ids to lists in dst that name them in src (e.g. score orders). Returns what was
    copied. Open the result in Dorico to check it (application.log).
    """
    from .entities import copy_entities
    r = copy_entities(src, dst, out_path, ids, replace)
    return json.dumps(r, ensure_ascii=False)


@mcp.tool()
def entity_check(path: str) -> str:
    """References by id to user-made entities that the project does not store (member, owning entity,
    attribute, id). Dorico itself leaves some (e.g. user instruments in built-in score orders)."""
    from .entities import check_references
    return json.dumps(check_references(path), ensure_ascii=False)


def _lab():
    from . import discover as D
    from .experiments import Lab
    spec = D.find_spec()
    if not spec:
        raise RuntimeError("needs a dorico-file-format checkout next to dorico-bridge (fixtures)")
    return Lab(_hs(), os.path.join(spec, "fixtures"), os.path.join(D.DISCOVER_DIR, "experiments-work"), log=None)


@mcp.tool()
def experiment_command(fixture: str, commands: list[str], select: list[str] = ["Edit.SelectAll"]) -> str:
    """
    Experiment in a running Dorico (live, macOS): open a copy of a dorico-file-format fixture (e.g. "F02",
    "F08", "F09"), let Dorico save it, run `select` then `commands` (Dorico command names with parameters, e.g.
    "Edit.CrossStaffBelow", "Project.Instrument.Change?InstrumentID=instrument.wind.flute"), save, and return
    which records of the file changed, plus errors in Dorico's log. Reserves Dorico; never touches the user's
    projects. Commands for files, windows, the application, scripts and playback are refused.
    """
    from .experiments import describe
    return describe(_lab().command_experiment(fixture, commands, select))


@mcp.tool()
def experiment_edit(fixture: str, code: str) -> str:
    """
    Experiment in a running Dorico (live, macOS): apply `code` (Python defining edit(d, lib); d = score.dtn,
    lib = scorelibrary.dtn; d.set(node, key, value), d.children(n).append(d.A(key, value)), ...) to a copy of a
    fixture in a sandbox, open it in Dorico, and return what the edit changed, the errors Dorico logged and what
    Dorico changed when it saved the file again (nothing = kept as written).
    """
    from .experiments import describe
    return describe(_lab().edit_experiment(fixture, code))


@mcp.tool()
def experiment_commands(words: str) -> str:
    """Dorico commands whose name contains all the words, with their parameters (for experiment_command)."""
    return "\n".join(_lab().find_commands(words)) or "no match"


@mcp.tool()
def discover_prompt(corpus: list[str], focus: str = "", spec: str = "") -> str:
    """
    Help map the file format: instructions plus one focus area (an excerpt of a project's tree) for proposing
    ONE new property of the .dorico format with a Python check(c). corpus: folders or .dorico files (the
    dorico-file-format fixtures are added); focus: a tree path such as kScore/flows (default: random);
    spec: dorico-file-format checkout (default: found next to this one). Then test the check with
    discover_check, narrow the statement until it holds, and show it to the user. Nothing is shared.
    """
    from . import discover as D
    sp = D.find_spec(spec or None)
    files = D.corpus_files(corpus, sp)
    own = [f for f in files if not sp or not f.startswith(os.path.join(sp, "fixtures"))]
    system, ask, path = D.prompt(own or files, sp, focus or None)
    return json.dumps({"instructions": system, "task": ask, "focus": path, "files": len(files)}, ensure_ascii=False)


@mcp.tool()
def discover_check(code: str, corpus: list[str], spec: str = "") -> str:
    """
    Run a candidate check (Python source defining check(c), API as in dorico-file-format's run.py; see
    discover_prompt) on every .dorico file in `corpus` plus the spec's fixtures. Read-only: a static guard,
    restricted built-ins and, where the system has one, a sandbox without network or writes. Returns counts
    (pass, fail, skip, error, examined), the first failure messages and the Dorico versions seen. A property
    that holds on every file is at most `Observed`; nothing is shared.
    """
    from . import discover as D
    return json.dumps(D.run_check(code, D.corpus_files(corpus, D.find_spec(spec or None))), ensure_ascii=False)


@mcp.tool()
def find_commands(text: str) -> str:
    """Known command names containing `text`, with parameter examples and where they were seen."""
    return json.dumps(_knowledge().find_commands(text), ensure_ascii=False)


@mcp.tool()
def diff_projects(before: str, after: str, member: str = "score.dtn") -> str:
    """Tree diff of two project files: what Dorico changed. Use with record_start/stop to map a UI action
    to the file format (then add a property to dorico-file-format)."""
    from .diff import diff
    lines = [l for l in diff(before, after, member) if not any(x in l for x in ("/playModeData", "/printingModeData"))]
    return "\n".join(lines[:2000]) + ("\n... %d more" % (len(lines) - 2000) if len(lines) > 2000 else "")


@mcp.tool()
def add_note(topic: str, text: str, status: str = "observed") -> str:
    """Record a finding about Dorico (status confirmed | observed | hypothesis) in the knowledge base."""
    return "note %d" % _knowledge().add_note(topic, text, status)


@mcp.tool()
def atlas_find_option(query: str, phase: str = "", limit: int = 15) -> str:
    """Search Options Atlas knowledge across API metadata, UI labels, visual diff visibility, and summaries."""
    from . import atlas_catalog as AC
    return json.dumps(AC.find_option(query, phase=phase or None, limit=limit), ensure_ascii=False)


@mcp.tool()
def live_set_option(kind: str, option_path: str, value: str, layout_id: int = 0, flow_id: int = 0) -> str:
    """Set an Engraving, Layout, or Notation option on the active Dorico project via Remote Control API; the path, the value (type, enum names) and the layout or flow id are checked first, because Dorico answers kOK to wrong ones, and `applied` says whether the option now holds the value.
    A refused request says why and sends nothing: a path that does not exist (with close matches), "yes" for a
    bool, a name that is not in the enum, an id for which getoptions lists nothing. Values are sent the way
    Dorico reads them: 0.9 for a stave unit goes as 9/10 (docs/remote-control.md)."""
    from . import atlas_catalog as AC
    return json.dumps(AC.set_option_live(_hs(), kind, option_path, value, layout_id=layout_id, flow_id=flow_id), ensure_ascii=False)


@mcp.tool()
def live_select(kind: str = "all", mode: str = "write", flow_id: int = 0, position: str = "", end_position: str = "") -> str:
    """Select musical elements of `kind` in Dorico (`notes`, `lyrics`, `dynamics`, `chord_symbols`, etc.) and return Properties."""
    from . import select as SEL
    return json.dumps(SEL.select(_hs(), kind=kind, mode=mode, flow_id=flow_id,
                                 position=position or None, end_position=end_position or None), ensure_ascii=False)


@mcp.tool()
def live_get_properties() -> str:
    """Inspect all visible Properties panel controls and types for the current selection in Dorico."""
    from . import select as SEL
    return json.dumps(SEL.get_properties(_hs()), ensure_ascii=False)


@mcp.tool()
def live_set_property(prop_name: str, value: str = "", enable: bool = True, scope: str = "") -> str:
    """Enable and/or change a Properties panel value on the current Dorico selection."""
    from . import properties_atlas as PA
    return json.dumps(PA.set_property(_hs(), prop_name, value=value or None, enable=enable, scope=scope or None), ensure_ascii=False)


@mcp.tool()
def live_popover(kind: str, text: str) -> str:
    """Apply a Dorico popover input (`dynamic`, `tempo`, `meter`, `key`, `clef`, `chord`, `lyric`, `repeat`, etc.)."""
    from . import popovers as POP
    return json.dumps(POP.apply_popover(_hs(), kind, text), ensure_ascii=False)


@mcp.tool()
def live_setup(action: str, flow_id: int = 0, layout_id: int = 0, player_id: int = 0, name: str = "", ids: str = "") -> str:
    """Run Setup mode operations (`get_flows`, `get_layouts`, `new_flow`, `rename_flow`, `duplicate_layout`, `rename_layout`, `include_flows`, `exclude_flows`, `rename_player`)."""
    from . import setup_ops as SU
    hs = _hs()
    if action == "get_flows":
        return json.dumps(SU.get_flows(hs), ensure_ascii=False)
    if action == "get_layouts":
        return json.dumps(SU.get_layouts(hs), ensure_ascii=False)
    if action == "new_flow":
        return json.dumps(SU.new_flow(hs, name=name or None), ensure_ascii=False)
    if action == "rename_flow":
        return json.dumps(SU.rename_flow(hs, flow_id, name), ensure_ascii=False)
    if action == "duplicate_layout":
        return json.dumps(SU.duplicate_layout(hs, layout_id, name=name or None), ensure_ascii=False)
    if action == "rename_layout":
        return json.dumps(SU.rename_layout(hs, layout_id, name), ensure_ascii=False)
    if action == "include_flows":
        return json.dumps(SU.include_flows(hs, layout_id, ids or str(flow_id)), ensure_ascii=False)
    if action == "exclude_flows":
        return json.dumps(SU.exclude_flows(hs, layout_id, ids or str(flow_id)), ensure_ascii=False)
    if action == "rename_player":
        return json.dumps(SU.rename_player(hs, player_id, name), ensure_ascii=False)
    raise ValueError("unknown live_setup action: %s" % action)


@mcp.tool()
def list_recipes() -> str:
    """List all curated offline and live arranger/editor recipes available via run_recipe."""
    from . import recipes as REC
    return json.dumps(REC.list_recipes(), ensure_ascii=False)


@mcp.tool()
def run_recipe(name: str, path: str = "", out_path: str = "", params_json: str = "{}") -> str:
    """Execute a curated arranger/music-editor recipe (offline DTN write or live Dorico workflow)."""
    from . import recipes as REC
    if path and out_path:
        _guard(out_path, path)
    params = json.loads(params_json) if params_json else {}
    hs = _hs() if name.startswith("live_") else None
    return json.dumps(REC.run_recipe(name, path=path or None, out_path=out_path or None, params=params, hs=hs), ensure_ascii=False)


# ------------------------------------------------------------------ the Dorico installation (updates)

def _app(call):
    from . import dorico_app as DA
    try:
        return json.dumps(call(DA), ensure_ascii=False, default=str)
    except DA.AppError as e:
        return json.dumps({"refused": str(e)}, ensure_ascii=False)


@mcp.tool()
def dorico_app_status() -> str:
    """The Dorico installation on the computer that runs the bridge: versions and builds, is Dorico running, settings folders, snapshots, the last known good version, Ready for testing. Start here before an update."""
    return _app(lambda DA: DA.status())


@mcp.tool()
def dorico_app_snapshot(with_app: bool = True) -> str:
    """Copy Dorico's settings (preferences, key commands, user library) and, by default, the application itself, so an update can be rolled back. Takes minutes and several GB with the application."""
    return _app(lambda DA: DA.snapshot(with_app=with_app))


@mcp.tool()
def dorico_app_install(installer: str, confirm: bool = False) -> str:
    """Install a Dorico update from Steinberg's installer file (.dmg/.pkg on macOS, .exe/.msi on Windows) that the user downloaded. Refuses while Dorico runs; makes a snapshot first; switches Ready for testing off. The installer asks the user for the administrator password itself. Only with confirm=True, after the user said yes to this update on this computer."""
    return _app(lambda DA: DA.install(installer, confirm=confirm))


@mcp.tool()
def dorico_app_verify(launch: bool = False, snapshot_id: str = "") -> str:
    """After an update: version, code signature and settings compared with the snapshot; with launch=True Dorico is started and must answer the Remote Control API. Lists problems and the next step (rollback or run the checks)."""
    return _app(lambda DA: DA.verify(launch=launch, snapshot_id=snapshot_id or None))


@mcp.tool()
def dorico_app_rollback(snapshot_id: str = "", confirm: bool = False) -> str:
    """Put back the Dorico application and settings of a snapshot (default: the newest); the current ones are moved aside, not deleted. Refuses while Dorico runs. Only with confirm=True, after the user said yes."""
    return _app(lambda DA: DA.rollback(snapshot_id or None, confirm=confirm))


def main():
    mcp.run()


if __name__ == "__main__":
    main()
