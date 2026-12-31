"""
Catalogue of what the bridge can do with Dorico.

Every capability has:
  id        stable name, e.g. "file.breaks.add", "live.transpose"
  layer     file   - reads/writes .dorico files directly (Dorico not needed)
            live   - drives a running Dorico (Hammerspoon or Remote Control API)
            learn  - discovers new commands, dialogs and format properties
  status    verified     - tested end to end on the version in `tested`
            implemented  - code exists, tested only in parts
            recipe       - known to work (see `spec` / `notes`), not yet wrapped as a bridge function
            learned      - added at run time from the knowledge base (commands, dialogs)
  tested    Dorico version(s)
  spec      dorico-file-format property ids the capability relies on
  entry     where it is implemented (module.function), or None for recipes
  scope     public  - part of this repository
            private - from a plugin on this computer (see plugins.py); never published

Capabilities are the ways to do something. A *verb* (verbs.py) is the musical task itself and names up to two
of them: one that edits the file (offline) and one that works in a running Dorico (live).

`catalog()` returns the built-in list plus whatever the knowledge base has learned, so an agent sees
new abilities as soon as they are discovered. Add an entry here when a recipe becomes a function.
"""
from dataclasses import dataclass, field, asdict


@dataclass
class Capability:
    id: str
    title: str
    layer: str
    status: str
    tested: str = ""
    spec: list = field(default_factory=list)
    entry: str = None
    notes: str = ""
    scope: str = "public"


C = Capability
BUILTIN = [
    # ------------------------------------------------------------------ file: read
    C("file.summary", "Players, instruments, ranges, bars, time signatures, rehearsal marks", "file", "verified", "6.1.10-6.2.40",
      ["MAP-1", "TIME-1", "BAR-1", "BAR-2", "PLY-4"], "model.Project.summary"),
    C("file.notes", "Notes of an instrument with displayed bar:beat positions (concert pitch) and velocity overrides", "file", "verified", "6.2.31-6.2.40",
      ["NOTE-1", "NOTE-2", "NOTE-5", "TIME-4"], "model.Project.notes"),
    C("file.bars", "Displayed bar labels incl. bar-number changes and subordinate numbers (0a)", "file", "verified", "6.2.31-6.2.40",
      ["BAR-2"], "model.Project.bars"),
    C("file.markings", "Key signatures, tempos, dynamics (incl. combined/force/linked), slurs, clefs, repeats, pauses, ottavas, playing techniques, pedals, tuplets, voices and note articulations across flows",
      "file", "implemented", "6.1.10-6.2.40",
      ["DYN-1", "DYN-2", "DYN-3", "SLUR-1", "KEY-1", "TEMPO-1", "CLEF-1", "BAR-1", "REP-1", "PAUSE-1", "OTT-1", "PED-1", "NOTE-4", "PT-1", "ART-1"],
      "model.Project.markings"),
    C("file.audit", "Read-only score consistency audit: repeat structure, dynamics coverage (missing/unlinked/tutti gaps), ranges with ottavas, lyrics, and dangling user library references",
      "file", "implemented", "6.1.10-6.2.40",
      ["REP-1", "DYN-2", "DYN-3", "OTT-1", "LYR-1", "LIB-5"], "audit.audit_score"),
    C("file.ranges.check", "Notes outside standard/advanced instrument ranges, with ranked fixes "
      "(octave, swap within section, reassign, octave for single notes)", "file", "verified", "6.2.40",
      ["NOTE-1", "PLY-4"], "ranges.check_ranges"),
    C("file.ranges.compare", "Range problems for several candidate transpositions", "file", "verified", "6.2.40",
      ["NOTE-1", "PLY-4"], "ranges.compare_transpositions"),
    C("file.tree.dump", "Raw tree of score.dtn / scorelibrary.dtn", "file", "verified", "6.1.10-6.2.40", ["ENC-4"], "dtn.Doc"),
    C("file.tree.diff", "What changed between two project files (paths in the tree)", "learn", "implemented", "6.2.40",
      ["ENC-8"], "diff.diff"),
    C("file.check", "Parse + byte-identical round trip of both .dtn members", "file", "verified", "6.1.10-6.2.40", ["ENC-9"], "cli check"),
    # ------------------------------------------------------------------ file: edit (new file, original kept)
    C("file.notes.shift_octave", "Move an instrument's notes by octaves in a bar range (optionally only out-of-range notes)",
      "file", "implemented", "6.2.40", ["NOTE-1", "TIME-4"], "edit.shift_notes"),
    C("file.notes.velocity", "Read, set or clear per-note MIDI playback velocity overrides (1..127)",
      "file", "verified", "6.2.40", ["NOTE-5"], "edit.set_note_velocity / set_velocities"),
    C("file.breaks.add", "System/frame breaks at displayed bars in one layout (incl. wait_for_next / kWaitForSystemBreak)", "file", "verified", "6.2.31-6.2.40",
      ["BRK-1", "ENC-10", "TREE-4"], "edit.add_system_breaks"),
    C("file.layout.system_indent", "Read, set or clear per-system horizontal indents (left/right indent in spaces, e.g. narrowing short systems)",
      "file", "verified", "6.2.40", ["LAY-7"], "edit.set_system_indent / system_indents"),
    C("file.chords.erase_background", "Erase background on all chord symbols, global or local to a layout (file edit, batch)",
      "file", "verified", "6.2.40", ["CHORD-2", "TREE-3"], "edit.chords_erase_background",
      "staves: reused from Dorico's own entries, else first staff of players showing chords; prefer live"),
    C("file.chords.simplify_for", "Simplified instrument-specific chord symbols for chosen players (e.g. C13(#11) -> C7 for bass)",
      "file", "implemented", "6.2.40", ["CHORD-1", "CHORD-3"], "edit.chords_for_instruments",
      "structure learned from a demonstration ('input to one instrument only')"),
    C("file.rehearsal.suffix", "Set a rehearsal mark's custom suffix", "file", "verified", "6.2.31", ["MARK-1"], "edit.set_rehearsal_mark_suffix"),
    C("file.rehearsal.add", "Add a rehearsal mark at a displayed bar (Dorico numbers it), with an optional suffix",
      "file", "verified", "6.2.40", ["MARK-1"], "edit.add_rehearsal_mark",
      "kept by Dorico after open + save: roundtrip on F10, 11.12.2026"),
    C("file.barlines.set", "Barline type at the start of a displayed bar (double, thick, final, repeat...): reuses the "
      "bar's division or copies the element in force with a hidden time signature", "file", "verified", "6.2.40",
      ["BAR-1"], "edit.set_barline / barlines", "kept by Dorico after open + save: roundtrip on F10, 11.12.2026"),
    C("file.chords.visibility", "Chord-symbol visibility per player", "file", "verified", "6.2.31", ["PLY-2"], "edit.set_chord_symbols"),
    C("file.cues.add", "Cue regions (e.g. click track) in every part, octave and stem direction", "file", "recipe", "6.2.31-6.2.40",
      ["CUE-1", "CUE-2", "TIME-4"], None, "done with project scripts; not yet ported"),
    C("file.layout.options", "Read and change any Layout Options value per layout (bar numbers, page numbers, "
      "staff spacing, ...)", "file", "verified", "6.2.40", ["LAY-3"], "layout.get_option / set_option"),
    C("file.options", "Read, search, and change all 5 option domains (Engraving, Layout, Notation, Playback, Note Input)",
      "file", "implemented", "6.1.10-6.2.40", ["LAY-3"], "options.search_options / get_option / set_option"),
    C("file.layout.page_size", "Page size per layout (presets, points or mm, landscape)", "file", "verified", "6.2.40",
      ["LAY-4"], "layout.set_page_size"),
    C("file.layout.headers", "What page templates print: text frames, tokens, resolved text", "file", "verified",
      "6.2.40", ["LAY-5", "INFO-1"], "layout.headers / tokens_used"),
    C("file.project_info", "Read and set Project Info of the project and of each flow", "file", "verified", "6.2.40",
      ["INFO-1"], "layout.project_info / set_info"),
    C("file.lyrics.check", "Lyrics per voice; differences between voices (words, syllables, hyphenation, melisma); "
      "broken hyphenation; likely typos (optionally against a word list)", "file", "verified", "6.2.40",
      ["LYR-1", "LYR-2"], "lyrics.compare_voices / hyphenation_issues / suspicious_words"),
    C("file.lyrics.edit", "Fix a syllable: text (+ rich text), hyphenation type, melisma duration", "file", "implemented", "6.2.31",
      ["LYR-1", "LYR-2", "LYR-3"], "lyrics.set_syllable"),
    C("file.lyrics.orphans", "Syllables that print but belong to no note (no note of their instrument starts under them)",
      "file", "verified", "6.2.40", ["LYR-1"], "lyrics.orphan_syllables"),
    C("file.lyrics.move_delete", "Move a syllable to a position or to the next note; delete a syllable", "file", "verified",
      "6.2.40", ["LYR-1", "LYR-2"], "lyrics.move_syllable / next_note_position / delete_syllable"),
    C("file.lyrics.hyphenation_style", "Language-dependent division of sung words: divisions wrong in the language; "
      "optionally a stricter convention as suggestions (pl: divide after a vowel)", "file", "implemented", "6.2.40", ["LYR-2"], "lyrics.hyphenation_style / HYPHENATION_RULES"),
    C("file.players.rename", "Player/instrument names; keep names fixed (automaticBaseName)", "file", "recipe", "6.2.31",
      ["PLY-1", "PLY-3"], None, "Double Bass naming"),
    C("file.players.copy", "Copy a player with its music from another project (all ids remapped)", "file", "recipe", "6.2.40",
      ["TIME-4", "KIT-1", "LAY-2", "TREE-4"], None, "done with project scripts; not yet ported"),
    C("file.layouts.clone_part", "New part layout for a player by cloning an existing one", "file", "recipe", "6.2.31", ["LAY-2"]),
    C("file.drums.from_midi", "Drum-set notation from MIDI drums (kit voices, tuplets, open hi-hat)", "file", "recipe", "6.2.40",
      ["KIT-1", "KIT-2", "NOTE-4", "PT-1"], None, "done with project scripts; not yet ported"),
    C("file.library.copy_entities", "Copy library entities (instruments, styles, playing techniques, ...) between "
      "projects with their parents, names and other entities they need; add them to lists such as score orders",
      "file", "implemented", "6.2.31-6.2.40", ["LIB-3", "LIB-5", "LIB-6"], "entities.copy_entities"),
    C("file.library.check_references", "Find references to user-made library entities a project does not store",
      "file", "implemented", "6.1.10-6.2.40", ["LIB-5"], "entities.check_references"),
    C("file.apply", "Bring a project to a planned state (marks, breaks, layout/engraving/notation options, page "
      "size, Project Info, chord settings): only what differs, saved as the next version and read back; what still "
      "differs is reported (and sent to the problem list)", "file", "implemented", "6.2.40",
      ["MARK-1", "BRK-1", "LAY-3", "LAY-4", "INFO-1", "CHORD-2", "PLY-2"], "apply.apply"),
    # ------------------------------------------------------------------ live
    C("live.roundtrip", "Check file edits with Dorico: apply a plan to a fixture copy, open it in Dorico, save, read "
      "back; items Dorico kept are accepted, the rest go to the problem list", "live", "implemented", "6.2.40", [],
      "workflows.roundtrip"),
    C("live.open", "Open a project (answers 'older version' and activation prompts)", "live", "verified", "6.2.40", [], "live.Hammerspoon.open"),
    C("live.close_all", "Close projects (optionally discarding changes)", "live", "verified", "6.2.40", [], "live.Hammerspoon.close_all"),
    C("live.save", "File > Save", "live", "verified", "6.2.40", [], "live.Hammerspoon.save"),
    C("live.reservation", "Reserve Dorico for one agent; others get BUSY with who/what/when; finish saves and closes "
      "what the agent opened", "live", "verified", "6.2.40", [], "live.Hammerspoon.reserve / release / finish / session"),
    C("live.export_pdfs_to", "Export all PDFs from a copy into a chosen folder (project and its export folder untouched)",
      "live", "verified", "6.2.40", ["LAY-6"], "workflows.export_pdfs"),
    C("live.export_pdf", "Export all layouts as PDF", "live", "verified", "6.2.31-6.2.40", [], "live.Hammerspoon.export_pdf"),
    C("live.command", "Run any Dorico command by name (see knowledge: commands)", "live", "verified", "6.2.40", [], "live.Hammerspoon.command",
      "kOK / log line means executed, not that it did what you expected: check the result"),
    C("live.layout.switch", "Show a layout in the front window", "live", "verified", "6.2.40", [], "live.Hammerspoon.switch_layout",
      "Window.SwitchToLayout with ids from the Remote Control API; fallback Window > Next Layout"),
    C("live.dialog", "Open any dialog from the menu, set controls by AXIdentifier, confirm, wait for its command", "live", "verified", "6.2.40",
      [], "live.Hammerspoon.dialog"),
    C("live.transpose", "Write > Transpose by an interval (m3, P5, ...) on the selection or everything", "live", "verified", "6.2.40",
      [], "live.Hammerspoon.transpose"),
    C("live.transpose_score", "Transpose a whole project in Dorico on a new copy, verify every note, check ranges", "live", "verified", "6.2.40",
      ["NOTE-1"], "workflows.transpose_score", "Galley View (default) or condensing off, so condensed staves are edited"),
    C("live.set_property", "Set a property on all items of one kind (Filter.*), globally or locally in one layout",
      "live", "verified", "6.2.40", ["TREE-3"], "live.Hammerspoon.set_property", "learned from a demonstration; Engrave mode + Properties panel"),
    C("live.chords.erase_background", "All chord symbols: Erase background (global or local to a layout)", "live", "verified",
      "6.2.40", ["TREE-3", "CHORD-2"], "live.Hammerspoon.chords_erase_background"),
    C("live.remote_api", "Dorico Remote Control API: status, flows, layouts, library, commands", "live", "verified", "6.2.40", [],
      "live.Hammerspoon.remote", "client runs on the Mac via Hammerspoon; Allow once, token reused"),
    # ------------------------------------------------------------------ learn
    C("learn.contribute", "Share what was learned: checks (tests, English, no projects or private data, size), "
      "then branch, commit, push (fork if needed) and pull request on GitHub; optional", "learn", "implemented", "", [],
      "contribute.contribute / contribute.check"),
    C("learn.anonymize", "Anonymize a project (Project Info, user paths, export folders, previews); private-terms "
      "list that contribute refuses", "learn", "verified", "6.2.40", [], "privacy.anonymize / PrivateTerms"),
    C("setup.setup", "Check and set up this computer (Dorico, Remote Control, Hammerspoon hook, MCP config); update",
      "learn", "implemented", "", [], "setup.setup / setup.update"),
    C("setup.lab", "Lab switch of this computer: part of the test cluster now or not (shared folder, updates, the "
      "cluster's services); off for a concert or a rehearsal; with share_url a watchdog for the shared folder",
      "learn", "implemented", "", [], "ready.set_lab / ready.lab_on (CLI `dorico-bridge lab`, Hammerspoon menu)"),
    C("setup.dorico_app", "Update Dorico itself without losing a working setup: status, snapshot (settings and the "
      "application), install from Steinberg's installer file, verify (version, signature, settings, Remote Control), "
      "rollback", "learn", "implemented", "6.2.40", [], "dorico_app (CLI `dorico-bridge dorico`, MCP dorico_app_*)"),
    C("learn.menu_tree", "All menu items with enabled state and shortcuts", "learn", "verified", "6.2.40", [], "live.Hammerspoon.menu_tree"),
    C("learn.dialog", "Describe a dialog's controls and the options of each menu button", "learn", "verified", "6.2.40", [],
      "live.Hammerspoon.inspect_dialog"),
    C("learn.record_commands", "Commands Dorico executed since a mark (learn by watching the user)", "learn", "verified", "6.2.40", [],
      "live.Hammerspoon.commands_since", "dialog commands are logged without their parameters"),
    C("learn.command_names", "All 1090 commands with parameter names (Remote Control API; fallback: names from the application files)",
      "learn", "verified", "6.2.40", [], "live.Hammerspoon.remote_commands"),
    C("learn.session", "Guided session: copy+open, user does one thing, then commands + tree diff -> draft FINDING.md",
      "learn", "implemented", "6.2.40", [], "workflows.learn_begin / learn_end"),
    C("learn.format", "Run the dorico-file-format checks / write experiments", "learn", "implemented", "6.2.40", [],
      None, "dorico-file-format/experiments/run.py"),
    C("learn.discover", "An AI agent (local model, API or command-line agent) proposes format properties; each is "
      "checked on your projects (read-only, sandboxed) and kept in a local report; promote drafts a SPEC.md entry",
      "learn", "implemented", "6.1.10-6.2.40", [], "discover.Discovery / discover.run_check"),
    C("learn.options_ui", "Search local Dorico UI labels (strings_en.qm) and manual topic links (helpconnections.json)",
      "learn", "implemented", "6.2.40", [], "options.search_dorico_ui"),
    C("learn.discover_dialogs", "Inspect Dorico dialog AX controls and probe safe edits across computers (--share)",
      "learn", "implemented", "6.2.40", [], "dialogs.DialogSweep"),
]


def recipe_capabilities():
    """The curated recipes (recipes.py) as capabilities `recipe.<name>`, run with run_recipe(name, ...)."""
    from .recipes import RECIPES
    out = []
    for r in RECIPES:
        live = r.get("mode") == "live"
        out.append(asdict(C("recipe." + r["name"], r["summary"], "live" if live else "file", "implemented",
                            "6.2.40", [], "recipes.run_recipe('%s')" % r["name"],
                            "passed the arranger exam on public fixtures" if r["name"] in EXAMINED else "")))
    return out


# recipes the arranger exam (dorico-lab, 10.12.2026: 30/30) ran on public fixtures
EXAMINED = {"page_size", "bar_numbers", "hide_empty_staves", "multirests", "system_breaks", "first_system_indent",
            "erase_chord_backgrounds", "simplify_chords", "chord_symbol_visibility", "set_engraving_option",
            "set_layout_option", "shift_notes", "cap_velocities", "check_lyrics",
            "edit_lyric_syllable", "range_audit", "live_select_and_property", "live_popover_entry", "live_set_option",
            "live_new_flow", "live_new_layout", "live_export_pdf"}


def catalog(knowledge=None, layer=None, status=None, plugins=True, scope=None):
    """Everything the bridge can do here: built-in capabilities, recipes, plugin capabilities (private) and what
    the knowledge base has learned. Filter by layer, status or scope."""
    items = [asdict(c) for c in BUILTIN] + recipe_capabilities()
    if plugins:
        from . import plugins as PL
        known = {i["id"] for i in items}
        for c in PL.load()["capabilities"]:
            if c["id"] in known:
                continue
            base = asdict(C(c["id"], c.get("title", c["id"]), c.get("layer", "file"), c.get("status", "implemented")))
            base.update(c)
            items.append(base)
    if knowledge is not None:
        for name in knowledge.dialogs():
            d = knowledge.dialog(name) or {}
            items.append(asdict(C("learned.dialog." + name, "Dialog '%s' (%s)" % (d.get("title"), " > ".join(d.get("menu") or [])),
                                  "live", "learned", (d.get("seen") or {}).get("dorico") or "", [], "live.Hammerspoon.dialog",
                                  "%d controls; run with dialog(menu, title, [(control_id, value), ...])" % len(d.get("controls", [])))))
        n = len(knowledge.load("commands.json", {}))
        if n:
            items.append(asdict(C("learned.commands", "%d Dorico command names known (find_commands)" % n, "live", "learned")))
    return [i for i in items if (not layer or i["layer"] == layer) and (not status or i["status"] == status)
            and (not scope or i.get("scope", "public") == scope)]
