"""
Verbs: one name per musical task, with up to two ways to do it and one way to check it.

    offline  a capability that edits a copy of the .dorico file (Dorico not needed, fast, exact)
    live     a capability that does it in a running Dorico, on the open project
    verify   how the result is checked: by reading the saved file, or a PDF/MIDI export

Ways are capability ids from catalog.py (built-in, recipes `recipe.<name>`, or plugin capabilities), so the
status of a way is the status of its capability. Plugins (plugins.py) add private verbs.

`choose_way(verb, state)` picks the way for the state of the project in Dorico; `find(text)` (find.py) searches
verbs, capabilities, recipes, plugins and the options atlas and answers with ready-to-use ways.
Order of preference, cheapest first: file edit, Remote Control API, Lua command, keys/popovers through
Hammerspoon or UI Automation, and screenshots only as a last resort with a reason.
"""
from dataclasses import dataclass, field, asdict

STATUS_RANK = {"verified": 4, "implemented": 3, "recipe": 2, "learned": 1}
STATES = ("closed", "open-saved", "open-unsaved", "user-working", "unknown")


@dataclass
class Verb:
    id: str
    title: str
    intent: list = field(default_factory=list)   # words people use for it (English and Polish)
    params: dict = field(default_factory=dict)
    offline: str = None                           # capability id
    live: str = None                              # capability id
    verify: str = ""
    offline_cli: str = ""
    live_how: str = ""
    notes: str = ""
    scope: str = "public"


V = Verb
VERBS = [
    # ----------------------------------------------------------------- layout and page
    V("breaks.system", "System or frame (page) breaks before given bars in one layout",
      ["system break", "frame break", "page break", "new line", "casting off", "łamanie systemu", "łamanie strony",
       "nowa linijka", "break"],
      {"layout": "layout name", "bars": "displayed bars, e.g. 5,9,45", "frame": "page break instead"},
      "file.breaks.add", "live.command",
      "file: `layout list`/breaks in the saved copy; page: export PDF and check the first bar of every system",
      "dorico-bridge breaks PROJECT OUT --layout 'Piano' --bars 5,9,45 [--frame] [--wait-for-next]",
      "system break in the layout shown: select bar N (verb bars.select), then Edit.CreateSystemBreak (KNOWLEDGE "
      "LIVE-43); Lua breaks are ignored by Dorico; a frame break has no checked live way yet"),
    V("layout.system_indent", "Narrow or indent one system (e.g. a short 3-bar line)",
      ["indent", "narrow system", "short system", "zwężenie systemu", "wcięcie"],
      {"layout": "", "bar": "first bar of the system", "left/right": "spaces"},
      "file.layout.system_indent", None, "file: system_indents() in the saved copy; page: PDF",
      "dorico-bridge system-indent PROJECT OUT --layout 'Tenor Saxophone' --bar 60 --right 60"),
    V("layout.option", "Any Layout Options value in chosen layouts (spacing, staff size, bar numbers, multirests...)",
      ["layout options", "opcje layoutu", "staff size", "rastral", "spacing", "odstępy"],
      {"layouts": "names or *", "option": "path", "value": ""},
      "file.layout.options", "recipe.live_set_option", "read the option back (file: layout get; live: getoptions)",
      "dorico-bridge layout PROJECT set LAYOUTS OPTION VALUE --out OUT",
      "Remote Control API Project.Layout.SetOptions (find the path with `find`)"),
    V("option.set", "Any Engraving or Notation option", ["engraving options", "notation options", "opcje grafiki",
      "opcje notacji", "option"], {"kind": "engraving|notation|playback|note-input", "option": "path", "value": ""},
      "file.options", "recipe.live_set_option", "read the option back",
      "dorico-bridge options PROJECT set OPTION VALUE --kind engraving --out OUT",
      "Remote Control API Engrave.SetEngravingOptions / Project.Flow.SetNotationOptions"),
    V("layout.page_size", "Page size and orientation per layout", ["page size", "A3", "A4", "landscape",
      "rozmiar strony", "poziomo"], {"layouts": "", "size": "A4, A3, mm or points"},
      "file.layout.page_size", None, "file: layout get pageSize",
      "dorico-bridge layout PROJECT page-size LAYOUTS A3 [--landscape] --out OUT"),
    V("bar_numbers", "Bar number frequency and interval in a layout", ["bar numbers", "numery taktów",
      "numeracja taktów"], {"layout": "", "frequency": "kEveryBar|kSystem|kInterval", "interval": "N"},
      "recipe.bar_numbers", "recipe.live_set_option", "read the layout option back; PDF shows the numbers"),
    V("multirests", "Multi-bar rests on or off in a layout", ["multirest", "multi-bar rest", "pauza wielotaktowa"],
      {"layout": "", "on": "true|false"}, "recipe.multirests", "recipe.live_set_option", "read the option back"),
    V("hide_empty_staves", "Hide empty staves in a layout", ["hide empty staves", "ukryj puste pięciolinie"],
      {"layout": "", "policy": "never|after first system|all systems"}, "recipe.hide_empty_staves",
      "recipe.live_set_option", "read the option back"),
    V("layout.headers", "What the page templates print (title, composer, tokens)", ["header", "page template",
      "nagłówek", "tokens"], {"layout": ""}, "file.layout.headers", None, "file only (read)"),
    V("project_info", "Project Info of the project and its flows (title, composer, arranger...)",
      ["project info", "title", "composer", "arranger", "tytuł", "kompozytor", "aranżer"],
      {"set": "field=value ..."}, "file.project_info", None, "file: project-info read back",
      "dorico-bridge project-info PROJECT --set title=... --out OUT",
      "the Project Info dialog takes no parameters in the log: use the file way"),
    # ----------------------------------------------------------------- chords
    V("chords.erase_background", "Erase background behind all chord symbols (global or one layout)",
      ["chord background", "erase background", "tło akordów"], {"layout": "optional"},
      "file.chords.erase_background", "live.chords.erase_background", "file: chord symbol properties in the copy",
      "dorico-bridge chords-erase-background PROJECT OUT [--layout L]"),
    V("chords.simplify", "Simpler chord symbols for chosen players (C13(#11) -> C7)", ["simplify chords",
      "uprość akordy", "chord simplification"], {"players": "", "max": "k7"}, "file.chords.simplify_for", None,
      "file: chord symbols per player in the copy",
      "dorico-bridge chords-simplify PROJECT OUT --players 'Bass Guitar' --max k7"),
    V("chords.visibility", "Show or hide chord symbols for a player", ["show chords", "hide chords",
      "pokaż akordy", "ukryj akordy"], {"player": "", "mode": "show|hide|default"},
      "file.chords.visibility", "recipe.live_set_option", "file: player chord setting",
      "dorico-bridge chords PROJECT OUT --player 'Piano' --mode show"),
    # ----------------------------------------------------------------- marks, notes, lyrics
    V("rehearsal.add", "Add rehearsal marks at bars (with a suffix such as ': VERSE 1')", ["add rehearsal mark",
      "new rehearsal mark", "dodaj mark", "nowy znak próby", "marki"], {"bar": "", "suffix": ""},
      "file.rehearsal.add", "live.command", "file: rehearsal_marks() in the saved copy; Dorico round trip",
      "dorico-bridge apply PLAN.json PROJECT   (plan: {\"marks\": {\"25\": \"VERSE 1\"}})",
      "select the barline of the bar, NoteInput.CreateRehearsalMark (Shift+A)"),
    V("barlines.set", "Barline type at bars (double before sections, thick mid-phrase, final, repeats)",
      ["barline", "double barline", "thick barline", "kreska taktowa", "podwójna kreska", "gruba kreska"],
      {"bar": "", "type": "double|thick|final|start-repeat|end-repeat"}, "file.barlines.set", "live.command",
      "file: barlines() in the saved copy; Dorico round trip",
      "dorico-bridge apply PLAN.json PROJECT   (plan: {\"barlines\": {\"25\": \"double\"}})",
      "select a mark or barline, NoteInput.CreateBarLine?Definition=double&UseLocalOverride=0"),
    V("rehearsal.suffix", "Rename a rehearsal mark (custom suffix, e.g. ': CHORUS 1')", ["rehearsal mark",
      "mark name", "nazwa marka", "rehearsal suffix", "znak próby"], {"mark": "", "suffix": ""},
      "file.rehearsal.suffix", "live.command", "file: mark suffix in the copy",
      live_how="select the mark, UI.InvokePropertyChangeValue?Type=kRehearsalMarkCustomSuffix&Value=string: \": X\""),
    V("notes.velocity", "MIDI velocity overrides of notes", ["velocity", "dynamika MIDI", "głośność nut"],
      {"instrument": "", "bars": "", "value": "1..127"}, "file.notes.velocity", None, "file: notes --details; MIDI export",
      "dorico-bridge velocity PROJECT OUT --instrument Flute --bars 1-8 --value 90"),
    V("notes.shift_octave", "Move notes by octaves (e.g. only those out of range)", ["octave", "oktawa",
      "out of range", "poza skalą"], {"instrument": "", "bars": "", "semitones": "±12"},
      "file.notes.shift_octave", None, "file: notes and ranges in the copy",
      "dorico-bridge shift PROJECT OUT --instrument Flute --bars 1-20 --semitones 12 [--only-outside]"),
    V("transpose.score", "Transpose a whole project by an interval", ["transpose", "transpozycja", "transponuj", "zmiana tonacji",
      "key change", "transposition"], {"interval": "m3, P5, ..."}, None, "live.transpose_score",
      "every note checked in the saved copy; ranges checked", notes="Dorico respells; there is no file way yet"),
    V("ranges.check", "Notes outside instrument ranges, with ranked fixes", ["range", "skala instrumentu",
      "zakres", "playable"], {"transpose": "semitones to try"}, "file.ranges.check", None, "read only",
      "dorico-bridge ranges PROJECT [--transpose N]"),
    V("lyrics.check", "Lyrics: differences between voices, hyphenation, typos, orphans", ["lyrics", "tekst",
      "sylaby", "hyphenation", "dzielenie wyrazów", "literówki"], {"players": ""}, "file.lyrics.check", None,
      "read only", "dorico-bridge lyrics PROJECT compare|hyphenation|typos|orphans"),
    V("lyrics.edit", "Fix, move or delete a lyric syllable", ["fix lyric", "popraw sylabę", "przesuń sylabę"],
      {"event": "", "text": ""}, "file.lyrics.edit", None, "file: lyrics in the copy",
      "dorico-bridge lyrics PROJECT set --event ID --text 'la' --out OUT"),
    V("property.set", "Set a property (Properties panel) on all items of one kind, globally or in one layout",
      ["property", "properties panel", "właściwość", "panel właściwości"], {"kind": "Filter.*", "property": ""},
      None, "live.set_property", "file: the property in the saved copy",
      notes="a few properties also have file ways (chords.erase_background, rehearsal.suffix)"),
    V("popover.enter", "Enter a marking through a popover (dynamics, tempo, meter, key, clef, chord...)",
      ["popover", "dynamic", "dynamics", "dynamika", "forte", "piano", "tempo", "tempo mark", "oznaczenie tempa",
       "meter", "time signature", "metrum", "zmiana metrum", "tonacja", "key signature", "akord", "chord symbol",
       "articulation", "artykulacja", "staccato", "accent", "akcent", "ornament"],
      {"popover": "Shift+D/T/M/K/C/Q...", "text": ""}, None, "recipe.live_popover_entry",
      "file: the new item in the saved copy; on a mismatch queue a targeted experiment, do not try variants blindly"),
    # ----------------------------------------------------------------- players, layouts, flows, library
    V("players.rename", "Rename a player or instrument", ["rename player", "zmień nazwę gracza", "nazwa instrumentu"],
      {"player": "", "name": ""}, "file.players.rename", "recipe.live_rename_player", "file: player names"),
    V("layouts.new", "New, duplicated or cloned layout", ["new layout", "duplicate layout", "part layout",
      "nowy layout", "nowa partia"], {"name": ""}, "file.layouts.clone_part", "recipe.live_duplicate_layout",
      "file: layout list"),
    V("flows.new", "New flow", ["new flow", "nowy flow"], {"name": ""}, None, "recipe.live_new_flow", "file: flows"),
    V("library.copy", "Copy library entities (styles, playing techniques, instruments) between projects",
      ["library", "biblioteka", "styles", "style", "copy from project", "library manager", "skopiuj style",
       "z innego projektu", "paragraph styles", "page templates", "szablony stron"],
      {"source": "", "entities": ""}, "file.library.copy_entities", None, "file: entities and references",
      "dorico-bridge entities copy SOURCE PROJECT OUT ..."),
    V("players.copy", "Copy a player with its music from another project", ["copy player", "kopiuj gracza"],
      {}, "file.players.copy", None, "file: notes of the player in the copy"),
    V("cues.add", "Cue regions in parts (e.g. a click track before entries)", ["cue", "click", "odliczanie",
      "cue notes"], {"source": "player", "bars": ""}, "file.cues.add", None, "file: cue regions; PDF of the parts"),
    V("drums.from_midi", "Drum-set notation from MIDI drums", ["drums", "perkusja", "drum set", "MIDI drums"],
      {}, "file.drums.from_midi", None, "file: notes; PDF"),
    # ----------------------------------------------------------------- live editing in the open project
    V("bars.select", "Select bar N (the whole bar, all staves) in the open project", ["select bar", "go to bar",
      "zaznacz takt", "przejdź do taktu", "selection"], {"bar": "N (flow index, 1 = first bar)"}, None,
      "live.command", "getstatus hasSelection; the next command acts on bar N (e.g. a system break lands there)",
      live_how="Edit.SelectAll, EventEdit.NavigateLeftBar (collapses to bar 1), EventEdit.NavigateRightBar x (N-1) "
               "(KNOWLEDGE LIVE-43); Edit.GoTo/GoToLocation move without selecting (LIVE-20)"),
    V("bars.delete", "Delete bars at a position (e.g. the last bar)", ["delete bar", "delete bars", "remove bar",
      "usuń takt", "usuń ostatni takt", "skasuj takty"], {"bar": "first bar", "count": "how many"}, None,
      "live.command", "file: bar count of the flow in the saved project; or Edit.Undo",
      live_how="caret at bar N (NoteInput.Enter, NoteInput.MoveUpTop, NoteInput.MoveRightBar x (N-1)), then the "
               "bars popover as a command NoteInput.CreateBarLine?Definition=-COUNT (KNOWLEDGE LIVE-44); "
               "Edit.DeleteBars after bars.select removed one bar too many in one test project"),
    V("clef.set", "Clef change at the selection or caret", ["clef", "change clef", "klucz", "zmiana klucza",
      "klucz basowy", "klucz wiolinowy", "bass clef", "treble clef"], {"clef": "treble|bass|alto|tenor|..."},
      None, "live.command", "file: clef events in the saved copy",
      live_how="NoteInput.CreateClef?Definition=treble (bass, alto, tenor confirmed; treble8vb, percussion... not "
               "checked yet)", notes="no file way yet"),
    V("mode.switch", "Switch Dorico mode (Setup, Write, Engrave, Play, Print)", ["mode", "tryb", "engrave mode",
      "write mode", "tryb engrave", "przełącz tryb", "setup mode"], {"mode": "kWriteMode|kEngraveMode|..."}, None,
      "live.command", "getstatus windowMode",
      live_how="Window.SwitchMode?WindowMode=kEngraveMode; some commands work only in Engrave or only in Write "
               "(KNOWLEDGE LIVE-42, dorico_bridge.modes.required_mode): switch first"),
    V("view.galley_page", "Galley view or page view", ["galley", "galley view", "page view", "widok strony",
      "widok galley"], {}, None, "live.command", "look at the window; no status field tells the view",
      live_how="Window.TogglePageAndGalleyView (Engrave mode always shows page view)"),
    V("layout.system_width", "Make the music on a system wider or narrower in small steps", ["system width",
      "szerokość systemu", "note spacing", "rozciągnij", "ściśnij", "nudge"], {"steps": "N"}, None, "live.command",
      "Engrave mode shows the system's width; PDF",
      live_how="Engrave mode, select the system's notes, EventEdit.Nudge?Direction=Left&Amount=kALot (kALittle, "
               "kModerate); one kALot step is about 1/100 of the width (KNOWLEDGE LIVE-45)"),
    V("project.open", "Open a project in Dorico", ["open project", "otwórz projekt", "otwórz plik"],
      {"path": ""}, None, "live.open", "getstatus hasScore; the window title shows the file"),
    V("project.close", "Close projects (optionally discarding changes)", ["close project", "zamknij projekt",
      "close all"], {"discard": "bool"}, None, "live.close_all", "getstatus hasScore = false"),
    V("project.save", "Save the open project", ["save", "zapisz", "zapisz projekt"], {}, None, "live.save",
      "file modification time"),
    V("project.status", "What Dorico is doing now: project open, mode, selection, open projects",
      ["status", "stan", "is a project open", "czy projekt jest otwarty", "ile projektów", "open projects",
       "hub"], {}, None, "live.remote_api", "read only",
      live_how="Remote Control getstatus (hasScore, windowMode, hasSelection, activeOpenScoreID); Steinberg Hub "
               "without a project answers kCommandNotAllowed to editing commands"),
    # ----------------------------------------------------------------- export and project
    V("export.pdf", "Export PDFs of layouts", ["pdf", "export pdf", "eksport pdf", "eksportuj pdf", "print", "drukuj"], {"layouts": ""},
      None, "live.export_pdfs_to", "the PDF files exist and list the expected bars (text layer)"),
    V("export.midi", "Export MIDI", ["midi", "export midi", "eksport midi"], {}, None, "live.command",
      "the .mid file exists; notes and velocities as expected",
      live_how="File.Export?FilterID=MIDIFileExportFilter (KNOWLEDGE LIVE-25)"),
    V("project.summary", "Players, instruments, bars, time signatures, rehearsal marks", ["summary", "info",
      "players", "instruments", "podsumowanie", "gracze", "instrumenty"], {}, "file.summary", None, "read only",
      "dorico-bridge info PROJECT"),
    V("project.notes", "Notes of an instrument with bar:beat positions", ["notes", "nuty", "pitches", "wysokości"],
      {"instrument": "", "bars": ""}, "file.notes", None, "read only",
      "dorico-bridge notes PROJECT --instrument Flute --bars 1-8"),
    V("project.apply_plan", "Make a project match a plan (what should be where), changing only what differs, then "
      "check the saved file", ["plan", "apply", "zastosuj plan", "stan docelowy", "uporządkuj", "porządek"],
      {"plan": "JSON: marks, breaks, layout_options, options, page_size, project_info, chords, steps"},
      "file.apply", None, "built in: the new version is read back; remaining differences are listed as failed",
      "dorico-bridge apply PLAN.json PROJECT [--out OUT] [--dry-run]"),
    V("project.diff", "What changed between two versions of a project", ["diff", "compare versions", "compare files", "porównaj wersje",
      "porównaj pliki", "różnice", "co się zmieniło"], {"before": "", "after": ""}, "file.tree.diff", None, "read only",
      "dorico-bridge diff BEFORE AFTER"),
    V("score.audit", "Check a score for mistakes without changing it: repeat structure, missing or unlinked dynamics, "
      "notes out of range (with ottavas), lyrics, user library references the project does not store",
      ["audit", "check the score", "score check", "proofread", "sprawdź partyturę", "korekta", "błędy w partyturze",
       "kontrola partytury", "brakujące dynamiki"], {"project": "", "flow": "1"}, "file.audit", None, "read only",
      "dorico-bridge audit PROJECT [--flow N] [--no-ranges] [--no-lyrics] [--json]   (MCP audit_score)"),
    V("lab.switch", "Switch this computer in or out of the test cluster (a concert, a rehearsal: out)",
      ["lab", "lab off", "concert mode", "rehearsal", "cluster", "tryb koncertowy", "koncert", "próba",
       "switch the lab off", "wyłącz lab", "switch the lab on", "włącz lab", "out of the cluster", "odłącz od klastra",
       "shared folder", "udział sieciowy", "mount of the share", "montowanie udziału"], {"on": "bool"},
      None, "setup.lab", "dorico-bridge lab status; ~/.dorico-bridge/share-state.json",
      live_how="Hammerspoon menu: Lab (above Ready for testing), or dorico-bridge lab on|off|status; off = Ready off, "
               "the cluster's services stand still, the shared folder stays mounted",
      notes="the computer's owner decides; never switch a computer's lab on or off without being asked"),
    V("dorico.update", "Update the Dorico application on a computer, with a snapshot to roll back to",
      ["update dorico", "new dorico version", "install dorico", "aktualizacja dorico", "zaktualizuj dorico",
       "nowa wersja dorico",
       "zainstaluj dorico", "rollback", "przywróć poprzednie dorico"], {"installer": "file from Steinberg"},
      None, "setup.dorico_app", "dorico-bridge dorico verify [--launch]: version, signature, settings, Remote Control",
      live_how="dorico-bridge dorico status | snapshot | install INSTALLER --yes | verify [--launch] | rollback "
               "(MCP dorico_app_*); refuses while Dorico runs; install switches Ready for testing off by itself",
      notes="updating Dorico on a computer is the owner's decision: ask first"),
]


def _caps_by_id(caps=None):
    if caps is None:
        from .catalog import catalog
        caps = catalog()
    return {c["id"]: c for c in caps}


def verbs(include_plugins=True):
    """All verbs as dicts: built-in first, then plugin verbs (scope private). A plugin verb with the id of a
    built-in one adds or replaces its ways (e.g. a private offline way for a public verb)."""
    out = {v.id: asdict(v) for v in VERBS}
    if include_plugins:
        from . import plugins as PL
        for pv in PL.load()["verbs"]:
            base = out.get(pv["id"]) or asdict(V(pv["id"], pv.get("title", pv["id"])))
            merged = dict(base)
            merged.update({k: v for k, v in pv.items() if v not in (None, "", [], {})})
            if pv["id"] in out:
                merged["scope"] = base.get("scope", "public")
                merged["extended_by"] = pv.get("source")
            out[pv["id"]] = merged
    return list(out.values())


def ways(verb, caps=None):
    """The verb's ways with the status of their capabilities: {"offline": {...} | None, "live": {...} | None}."""
    cb = _caps_by_id(caps)
    res = {}
    for w in ("offline", "live"):
        cid = verb.get(w)
        if not cid:
            res[w] = None
            continue
        c = cb.get(cid) or {}
        res[w] = {"capability": cid, "status": c.get("status", "unknown"), "entry": c.get("entry"),
                  "how": verb.get("offline_cli" if w == "offline" else "live_how") or c.get("how") or c.get("entry") or "",
                  "tested": c.get("tested", "")}
    return res


def _usable(way):
    return bool(way) and way["status"] in STATUS_RANK and (way["status"] != "recipe" or bool(way.get("how")))


def choose_way(verb, state="unknown", caps=None):
    """Pick offline or live for the project's state in Dorico.

    state: closed        project not open in Dorico
           open-saved    open, no unsaved changes, nobody working in it
           open-unsaved  open with unsaved changes
           user-working  someone works in it now (reservation, or the user said so)
           unknown       not checked
    Returns {"way": "offline"|"live"|"ask"|None, "capability", "status", "how", "reason", "then"}.
    A file edit on a project that is open with unsaved changes would be lost or would overwrite them, so in that
    state only live is allowed (or the user is asked)."""
    if state not in STATES:
        raise ValueError("state must be one of %s" % ", ".join(STATES))
    w = ways(verb, caps)
    off, live = w["offline"], w["live"]
    ok_off, ok_live = _usable(off), _usable(live)

    def pick(name, reason, then=""):
        x = w[name]
        return {"way": name, "capability": x["capability"], "status": x["status"], "how": x["how"],
                "reason": reason, "then": then}

    if not ok_off and not ok_live:
        return {"way": None, "capability": None, "status": None, "how": "",
                "reason": "no implemented way yet: learn it (skill learn-dorico-feature) or write a script", "then": ""}
    if state in ("open-unsaved", "user-working"):
        if ok_live:
            return pick("live", "the project is open with work in progress: a file edit would be lost or overwrite it")
        return {"way": "ask", "capability": off["capability"], "status": off["status"], "how": off["how"],
                "reason": "only a file way exists and the project is open with work in progress: ask to save and "
                          "close it (or to allow working on a copy)", "then": ""}
    if state == "closed":
        if ok_off:
            return pick("offline", "the project is closed: edit a copy of the file")
        return pick("live", "only a live way exists: open the project in Dorico first", "open the project")
    if state == "open-saved":
        if ok_off and (not ok_live or STATUS_RANK[off["status"]] >= STATUS_RANK[live["status"]]):
            return pick("offline", "the project is saved: edit a copy, then open the copy in Dorico",
                        "close the project without changes and open the new copy")
        return pick("live", "the live way is better tested than the file way")
    # unknown
    if ok_off:
        return pick("offline", "state not checked: the file way never touches the open project",
                    "if the project is open in Dorico with unsaved changes, save it first; open the new copy after")
    return pick("live", "only a live way exists")


def verb(verb_id):
    for v in verbs():
        if v["id"] == verb_id:
            return v
    return None


def capabilities_markdown(scope=None):
    """CAPABILITIES.md: what the bridge can do, generated from verbs.py and catalog.py (`caps --markdown`).
    With scope=None private items (plugins) are included; the repository's copy is made with scope='public'."""
    from .catalog import catalog
    caps = catalog(plugins=scope != "public")
    if scope:
        caps = [c for c in caps if c.get("scope", "public") == scope]
    vs = [v for v in verbs(include_plugins=scope != "public") if not scope or v.get("scope", "public") == scope]
    L = ["# What dorico-bridge can do", "",
         "Generated by `dorico-bridge caps --markdown%s`; do not edit by hand." % (" --scope " + scope if scope else ""),
         "", "Start with `dorico-bridge find \"what you want to do\"` (MCP: `find`). A verb is the task; its ways are",
         "**offline** (edit a copy of the file, Dorico not needed) and **live** (in a running Dorico). Prefer a",
         "verified way; check the result as the verb says.", "",
         "## Verbs", "", "| Verb | Task | Offline | Live | Check |", "|---|---|---|---|---|"]
    cb = {c["id"]: c for c in caps}
    for v in sorted(vs, key=lambda x: x["id"]):
        w = ways(v, caps)
        cell = lambda x: ("`%s` (%s)" % (x["capability"], x["status"])) if x else "—"
        L.append("| `%s` | %s | %s | %s | %s |" % (v["id"], v["title"], cell(w["offline"]), cell(w["live"]),
                                                    (v.get("verify") or "").replace("|", "/")))
    L += ["", "## Capabilities", "", "| Id | Layer | Status | Tested | What |", "|---|---|---|---|---|"]
    for c in sorted(cb.values(), key=lambda x: (x["layer"], x["id"])):
        L.append("| `%s` | %s | %s | %s | %s |" % (c["id"], c["layer"], c["status"], c.get("tested", ""),
                                                   c["title"].replace("|", "/")))
    return "\n".join(L) + "\n"
