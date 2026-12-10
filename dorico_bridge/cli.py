"""
dorico-bridge command line.

  Install:
    dorico-bridge setup [--check] [--mcp DIR]     what is ready / missing; creates folders and the Hammerspoon hook
    dorico-bridge update [--check]                newer version from GitHub

  File (no Dorico needed):
    dorico-bridge info     PROJECT [--flow N] [--json]
    dorico-bridge notes    PROJECT [--flow N] [--instrument NAME] [--bars A-B] [--details]
    dorico-bridge markings PROJECT [--flow N] [--instrument NAME] [--bars A-B] [--kind K] [--json]
    dorico-bridge ranges   PROJECT [--flow N] [--transpose N] [--errors-only] [--json]
    dorico-bridge compare  PROJECT N [N ...]            compare global transpositions (semitones)
    dorico-bridge check    PROJECT                      parse + byte-identical round trip
    dorico-bridge dump     PROJECT [PATH-PREFIX] [DEPTH]
    dorico-bridge shift    PROJECT OUT --instrument NAME --bars A-B --semitones +-12 [--only-outside]
    dorico-bridge velocity PROJECT OUT (--instrument NAME [--bars A-B] (--value 1..127 | --clear) | --map FILE.json)
    dorico-bridge breaks   PROJECT OUT --layout NAME --bars 1,5,9 [--frame]
    dorico-bridge chords   PROJECT OUT --player NAME --mode show|hide|default

    dorico-bridge chords-erase-background PROJECT OUT [--layout NAME]    Erase background on all chord symbols
    dorico-bridge chords-simplify PROJECT OUT --players A,B [--max k7] [--keep kSuspended]
                           simplified instrument-specific chord symbols for the given players
    dorico-bridge lyrics   PROJECT show|compare|hyphenation|typos|reference|orphans|set|move|delete [--players A,B]
                           hyphenation: [--language pl] [--ignore WORD,WORD] [--strict] also lists divisions that are
                                        wrong in that language; --strict adds the stricter convention as
                                        suggestions (see lyrics.HYPHENATION_RULES)
                           reference: --reference FILE (a published version; only differences are printed) [--wordlist F] [--json]
                           orphans: syllables that print but belong to no note (no note starts under them)
                           set: --event ID [--text T] [--type kStart|kMiddle|kEnd|kWholeWord] [--duration 0] --out NEW
                           move: --event ID (--position QUARTERS | --to-next-note) --out NEW
                           delete: --event ID[,ID...] --out NEW
    dorico-bridge layout   PROJECT list | get LAYOUT [OPTION/PATH] | set LAYOUTS OPTION/PATH VALUE --out NEW |
                           page-size LAYOUTS A4|A3|Letter|WxH|WxHmm [--landscape] --out NEW | headers LAYOUT [--flow N] | tokens
                           LAYOUTS: a name, names joined by commas, '*', kPartLayout or kFullScoreLayout
    dorico-bridge options  PROJECT groups|get|set|search|ui ... [--kind engraving|layout|notation|playback|note-input|all]
                           [--target NAME|FLOW] [--out NEW] [--json]
                           read/search/edit all 5 option domains; `ui` searches local Dorico UI strings & help links
                           e.g. set kPartLayout barNumberLayoutOptions/barNumberFrequency kEveryBar --out NEW
    dorico-bridge project-info PROJECT [--flow N] [--set FIELD=VALUE ...] [--out NEW]   Project Info (project or flow N)
    dorico-bridge diff     BEFORE AFTER [--member scorelibrary.dtn]   what changed in the tree
    dorico-bridge caps     [--layer file|live|learn] [--status verified|implemented|recipe|learned]

  Live Dorico (Hammerspoon: --base DIR [--mac-base DIR] [--module LUA] [--dorico-script LUA]):
    dorico-bridge live --via remote      command CMD [CMD ...]
    dorico-bridge live --via hammerspoon ... reserve TASK|release [force]|finish [no-save]|lease|
                                             command|open|close [discard]|save|export-pdf|windows|layout|
                                             transpose INTERVAL up|down|menu-tree|dialog MENU>PATH TITLE|
                                             mark|since MARK|command-names|set-property FILTER TYPE [VALUE] [global|local] [LAYOUT]|
                                             chords-erase-background [global|local LAYOUT]|
                                             remote MESSAGE|JSON ... [ARGS]
    dorico-bridge transpose-score PROJECT INTERVAL up|down --base DIR [--mac-path PATH] [--layout NAME]
                                  [--editable galley|condensing]
    dorico-bridge learn begin SOURCE NAME --base DIR [--mac-path PATH]   copy + open; then do ONE thing in Dorico
    dorico-bridge learn end NAME --base DIR [--describe "what I did"]    commands + tree diff -> FINDING.md
    dorico-bridge learn list
    dorico-bridge export-pdfs PROJECT DEST --base DIR [--dest-mac PATH] [--layouts A,B]
                           PDFs of a copy into DEST; the project and its own export folder are untouched

  Library entities (styles, playing techniques, instruments, ...; SPEC.md LIB-3..LIB-7):
    dorico-bridge entities list FILE [--collection paragraphStyles] [--user]
    dorico-bridge entities needs FILE ID [ID ...]         what an entity brings along (parents, names, styles)
    dorico-bridge entities copy SRC DST OUT ID [ID ...] [--replace]   copy into DST, written to OUT
    dorico-bridge entities check FILE                     references to user-made entities that are not stored

  Discover (an AI agent proposes format properties; they are checked on your projects; see dorico_bridge/discover.py):
    dorico-bridge discover run --agent NAME --corpus DIR [DIR ...] [--until 10:30] [--max-tries N] [--max-calls N]
                           [--out DIR] [--spec DIR] [--focus PATH] [--agents FILE] [--sample N]
                           agents: ~/.dorico-bridge/agents.json (examples/agents.json): ollama, OpenAI-compatible
                           APIs, or command-line agents on a subscription (Claude Code, Gemini CLI, Cursor, ...)
    dorico-bridge discover check CHECK.py --corpus DIR [DIR ...] [--spec DIR] [--json]   one check, sandboxed
    dorico-bridge discover prompt --corpus DIR [--focus PATH]     what an agent is told (to use any agent by hand)
    dorico-bridge discover config [--corpus DIR ...] [--agent NAME] [--until HH:MM|none] [--spec DIR] [--sample N]
                           defaults for run (and for the menu bar on macOS: 🎼 > Discover)
    dorico-bridge discover live --agent NAME [--question TEXT ...] [--questions FILE] [--until HH:MM]
                           [--max-questions N] [--budget 4] [--share DIR]   experiments in a running Dorico
                           (macOS, Hammerspoon): the agent picks commands or file edits on copies of fixtures
    dorico-bridge discover dialogs [--agent NAME] [--catalogue FILE] [--only ID,...] [--max-dialogs N]
                           [--inspect-only] [--share DIR]   inspect dialog controls and probe safe edits
    dorico-bridge discover experiment command FIXTURE CMD [CMD ...] | edit FIXTURE EDIT.py    one, by hand
    dorico-bridge discover status | stop                        the current run; stop = finish the current step
    dorico-bridge discover report OUT | promote OUT N | agents [--agents FILE] | sandbox
                           report: rewrite OUT/report.md; promote: draft SPEC.md entry + run.py check (private-term scan)
    Stop a run early: create a file STOP in its output folder. Nothing is shared; see promote and contribute.

  Sharing (optional; see dorico_bridge/contribute.py):
    dorico-bridge contribute [NAME] [--repo DIR] [--title T] [--only PATH ...] [--include-diff] [--trailer T] [--yes]
                           checks the changes (tests, English, no projects or private data, size); with --yes
                           commits them on branch learn/NAME, pushes (to a fork if needed) and opens a pull request
    dorico-bridge contribute --check-only [--repo DIR] [--base REF]      checks only (GitHub Actions run this)
    dorico-bridge anonymize SRC DST [--title T]       copy without Project Info, user paths and previews
    dorico-bridge private-terms add PROJECT ... | list | path
                           names, titles and lyric phrases contribute must never send (kept on this computer)
"""
import argparse
import collections
import json
import os
import time
import sys
from fractions import Fraction

from .dtn import Doc
from .model import Project, pitch_name
from . import ranges, edit


def _instrument(p, name):
    for i in p.instruments.values():
        if name in (i.player_name, i.name, i.id):
            return i
    raise SystemExit("no instrument/player %r; try: %s" % (name, ", ".join(sorted({i.player_name for i in p.instruments.values()}))))


def _bars(spec):
    a, _, b = spec.partition("-")
    return a, (b or a)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dorico-bridge", description="Read, analyse and edit Dorico projects; drive Dorico.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("info"); s.add_argument("project"); s.add_argument("--flow", type=int, default=1); s.add_argument("--json", action="store_true")
    s = sub.add_parser("notes"); s.add_argument("project"); s.add_argument("--flow", type=int, default=1); s.add_argument("--instrument"); s.add_argument("--bars"); s.add_argument("--details", action="store_true")
    s = sub.add_parser("markings"); s.add_argument("project"); s.add_argument("--flow", type=int, default=1); s.add_argument("--instrument"); s.add_argument("--bars")
    s.add_argument("--kind", default="all", choices=["all", "dynamics", "slurs", "tempos", "keys", "clefs"]); s.add_argument("--json", action="store_true")
    s = sub.add_parser("ranges"); s.add_argument("project"); s.add_argument("--flow", type=int, default=1); s.add_argument("--transpose", type=int, default=0)
    s.add_argument("--errors-only", action="store_true"); s.add_argument("--json", action="store_true")
    s = sub.add_parser("compare"); s.add_argument("project"); s.add_argument("semitones", type=int, nargs="+")
    s = sub.add_parser("check"); s.add_argument("project")
    s = sub.add_parser("dump"); s.add_argument("project"); s.add_argument("prefix", nargs="?", default="kScore")
    s.add_argument("depth", nargs="?", type=int, default=2)
    s = sub.add_parser("shift"); s.add_argument("project"); s.add_argument("out"); s.add_argument("--instrument", required=True)
    s.add_argument("--bars", required=True); s.add_argument("--semitones", type=int, required=True)
    s.add_argument("--only-outside", action="store_true")
    s = sub.add_parser("velocity"); s.add_argument("project"); s.add_argument("out")
    s.add_argument("--instrument"); s.add_argument("--bars")
    s.add_argument("--value", type=int, help="MIDI velocity 1..127")
    s.add_argument("--clear", action="store_true", help="remove velocity overrides")
    s.add_argument("--map", help="JSON file mapping eventID -> velocity (1..127 or null)")
    s = sub.add_parser("breaks"); s.add_argument("project"); s.add_argument("out"); s.add_argument("--layout", required=True)
    s.add_argument("--bars", required=True); s.add_argument("--frame", action="store_true")
    s.add_argument("--wait-for-next", action="store_true", help="set kWaitForSystemBreak on each added break")
    s = sub.add_parser("system-indent"); s.add_argument("project"); s.add_argument("out")
    s.add_argument("--layout", required=True); s.add_argument("--bar", required=True)
    s.add_argument("--left", type=float, default=0); s.add_argument("--right", type=float, default=0)
    s.add_argument("--clear", action="store_true", help="remove an existing indent at --bar")
    s.add_argument("--flow", type=int, default=1)
    s = sub.add_parser("chords"); s.add_argument("project"); s.add_argument("out"); s.add_argument("--player", required=True)
    s.add_argument("--mode", choices=["show", "hide", "default"], required=True)
    s = sub.add_parser("chords-erase-background"); s.add_argument("project"); s.add_argument("out")
    s.add_argument("--layout", help="local to this layout (default: global)")
    s = sub.add_parser("chords-simplify"); s.add_argument("project"); s.add_argument("out")
    s.add_argument("--players", required=True, help="comma-separated player names, e.g. 'Bass Guitar,Electric Guitar'")
    s.add_argument("--max", default="k7", choices=["kNone", "k6", "k7", "k9", "k11", "k13"])
    s.add_argument("--keep", default="kSuspended", help="alteration types to keep (comma-separated; empty = drop all)")
    s = sub.add_parser("lyrics"); s.add_argument("project")
    s.add_argument("action", choices=["show", "compare", "hyphenation", "typos", "reference", "orphans", "set", "move", "delete"])
    s.add_argument("--reference", help="text file with a reference version of the lyrics, for 'reference'")
    s.add_argument("--players", help="comma-separated, e.g. Soprano,Alto,Tenor")
    s.add_argument("--wordlist", help="word list or hunspell .dic for 'typos'")
    s.add_argument("--event"); s.add_argument("--text"); s.add_argument("--type"); s.add_argument("--duration")
    s.add_argument("--out", help="new file for 'set', 'move' and 'delete'"); s.add_argument("--json", action="store_true")
    s.add_argument("--language", help="for 'hyphenation': also check this language's convention (e.g. pl)")
    s.add_argument("--ignore", help="for 'hyphenation --language': comma-separated words to skip (e.g. Latin words)")
    s.add_argument("--strict", action="store_true", help="for 'hyphenation --language': also the stricter convention")
    s.add_argument("--position", help="for 'move': absolute position in quarter notes, as printed by 'orphans'")
    s.add_argument("--to-next-note", action="store_true", help="for 'move': the first note of the lyric's instrument after it")
    s = sub.add_parser("layout"); s.add_argument("project")
    s.add_argument("action", choices=["list", "get", "set", "page-size", "headers", "tokens"]); s.add_argument("args", nargs="*")
    s.add_argument("--out"); s.add_argument("--landscape", action="store_true"); s.add_argument("--flow", type=int, default=1)
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("options")
    s.add_argument("project", help="path to .dorico project (or '-' for `ui`)")
    s.add_argument("action", choices=["groups", "get", "set", "search", "ui"])
    s.add_argument("args", nargs="*")
    s.add_argument("--kind", default="all", choices=["all", "engraving", "layout", "notation", "playback", "note-input"])
    s.add_argument("--target", help="layout name(s)/'*' for layout; 1-based flow/'*' for notation")
    s.add_argument("--out")
    s.add_argument("--app", help="installed Dorico .app path for `ui`")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("project-info"); s.add_argument("project"); s.add_argument("--flow", type=int)
    s.add_argument("--set", nargs="*", default=[]); s.add_argument("--out")
    s = sub.add_parser("diff"); s.add_argument("before"); s.add_argument("after"); s.add_argument("--member", default="score.dtn")
    s = sub.add_parser("contribute"); s.add_argument("name", nargs="?", help="learning session (learn begin/end)")
    s.add_argument("--repo", help="repository with the changes (default: this dorico-bridge checkout)")
    s.add_argument("--title"); s.add_argument("--only", nargs="*", default=[], help="send only these paths")
    s.add_argument("--include-diff", action="store_true", help="put the file-tree diff from FINDING.md in the description")
    s.add_argument("--yes", action="store_true", help="send: branch, commit, push, pull request")
    s.add_argument("--check-only", action="store_true"); s.add_argument("--base", help="with --check-only: check commits since REF")
    s.add_argument("--made-with", help="who made the change: a person (by hand) or the AI agent and model")
    s.add_argument("--agent-instructions", action="store_true",
                   help="the change edits AGENTS.md, CLAUDE.md or .claude/ because the owner asked for it")
    s.add_argument("--trailer", action="append", default=[], help="line added to the commit message, e.g. 'Signed-off-by: ...'")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("setup"); s.add_argument("--check", action="store_true"); s.add_argument("--mcp")
    s.add_argument("--hs-dir", help="Hammerspoon job folder (default ~/.dorico-bridge/hs)")
    s = sub.add_parser("update"); s.add_argument("--check", action="store_true")
    s = sub.add_parser("anonymize"); s.add_argument("src"); s.add_argument("dst"); s.add_argument("--title", default="Untitled Project")
    s = sub.add_parser("private-terms"); s.add_argument("action", choices=["add", "list", "path"]); s.add_argument("projects", nargs="*")
    s = sub.add_parser("entities", description="Library entities: list, what they need, copy between projects, "
                       "missing references (SPEC.md LIB-3..LIB-7)")
    s.add_argument("action", choices=["list", "needs", "copy", "check"])
    s.add_argument("args", nargs="+", help="list/check: FILE; needs: FILE ID...; copy: SRC DST OUT ID...")
    s.add_argument("--collection"); s.add_argument("--user", action="store_true", help="only user-made entities")
    s.add_argument("--replace", action="store_true", help="copy the given ids even if DST has them")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("discover", description="Let an AI agent propose properties of the file format; dorico-bridge "
                       "checks each one on your projects (read-only, sandboxed where the system allows) and keeps "
                       "a local report. Nothing is shared.")
    s.add_argument("action", choices=["run", "live", "sweep", "describe", "dialogs", "experiment", "status", "stop",
                                      "config", "check", "prompt", "report", "promote", "agents", "sandbox"])
    s.add_argument("args", nargs="*", help="check: CHECK.py; report/promote: OUT [N]")
    s.add_argument("--agent"); s.add_argument("--agents", help="agent definitions (default ~/.dorico-bridge/agents.json)")
    s.add_argument("--corpus", nargs="*", default=[], help="folders or .dorico files (the spec's fixtures are added)")
    s.add_argument("--no-fixtures", action="store_true"); s.add_argument("--spec", help="dorico-file-format checkout")
    s.add_argument("--out"); s.add_argument("--until", help="HH:MM or ISO time ('none' in config: no limit)")
    s.add_argument("--focus")
    s.add_argument("--max-tries", type=int); s.add_argument("--max-calls", type=int)
    s.add_argument("--quick", type=int, default=12, help="files in the sample checked first")
    s.add_argument("--sample", type=int, help="check survivors on N files spread over Dorico versions and "
                   "folders instead of every file (large collections)")
    s.add_argument("--jobs", type=int, help="check: parallel worker processes (default 1)")
    s.add_argument("--seed", type=int); s.add_argument("--json", action="store_true")
    s.add_argument("--question", action="append", default=[], help="live: a question to settle (repeatable)")
    s.add_argument("--questions", help="live: file with one question per line (default "
                   "~/.dorico-bridge/questions.txt); SPEC.md's open questions follow")
    s.add_argument("--no-spec-questions", action="store_true", help="live: only your own questions")
    s.add_argument("--max-questions", type=int); s.add_argument("--budget", type=int, default=4,
                                                                help="live: experiments per question")
    s.add_argument("--share", help="live: folder shared by several computers (each writes its own subfolder)")
    s.add_argument("--keep-awake", choices=("on", "off"), default=None,
                   help="live, macOS: no screen saver and no lock while the run goes on (the computer stays "
                        "unlocked); without it a locked screen pauses the run")
    s.add_argument("--catalogue", help="sweep: catalogue of commands (default: dorico-bridge's data/sweep-edit.json)")
    s.add_argument("--only", help="sweep: areas or commands, comma-separated (e.g. Edit,NoteEdit)")
    s.add_argument("--max-commands", type=int, help="sweep, describe: stop after N commands")
    s.add_argument("--max-dialogs", type=int, help="dialogs: stop after N dialogs")
    s.add_argument("--inspect-only", action="store_true", help="dialogs: inspect controls only (do not probe edits)")
    s.add_argument("--fresh-copies", action="store_true", help="sweep: a fresh copy for every command (slower; "
                   "by default one copy stays open and each command is undone)")
    s.add_argument("--describe", action="store_true", help="sweep: let the agent describe each change at once "
                   "(by default later, with `discover describe`)")
    s.add_argument("--hs-base", help="live: Hammerspoon bridge folder (default ~/.dorico-bridge/hs)")
    s.add_argument("--hs-module", help="live: path of hammerspoon/doricobridge.lua")
    s.add_argument("--work", help="live: folder for the experiment copies (Dorico must see it)")
    s.add_argument("--no-open", action="store_true", help="live, sweep: do not open report.html in the browser")
    s = sub.add_parser("atlas", description="Options atlas: every engraving, layout and notation option set to a few "
                       "values through the Remote Control API, with a PDF of each result. Several computers share "
                       "one queue (stop and start any time).")
    s.add_argument("action", choices=["queue", "run", "status", "stop", "report", "diff", "labels", "summarize", "enrich", "night",
                                      "properties", "popovers", "discover-all", "param-commands", "setup-verify", "exam",
                                      "popover-corpus"])
    s.add_argument("--corpus", help="popovers: corpus file (default: the built-in list; ATLAS/popovers/corpus.jsonl "
                   "after `atlas popover-corpus`)")
    s.add_argument("--per-kind", type=int, default=120, help="popover-corpus: entries per popover")
    s.add_argument("--ollama-url", default="http://127.0.0.1:11434/api/chat", help="popover-corpus: Ollama chat URL")
    s.add_argument("--workers", type=int, help="diff: parallel worker processes")
    s.add_argument("--model", default="qwen3:30b-a3b", help="summarize, night: Ollama model name")
    s.add_argument("--batch", type=int, default=8, help="summarize, night: options per LLM batch")
    s.add_argument("--atlas", help="atlas folder (default: 'atlas' next to the shared folder of discover.json)")
    s.add_argument("--api", help="queue: folder with engraving.json, layout.json, notation.json (getoptions dumps; "
                   "default ATLAS/api)")
    s.add_argument("--fixture", action="append", help="queue: fixture (repeatable): a name in "
                   "dorico-file-format's fixtures or in ATLAS/fixtures (default F08-chords.dorico)")
    s.add_argument("--phases", help="run: phases, comma-separated (default all)")
    s.add_argument("--from-end", action="store_true", help="run: walk the queue from the end (the second computer)")
    s.add_argument("--until", help="run: HH:MM or ISO time"); s.add_argument("--max-trials", type=int)
    s.add_argument("--only", help="run: only options whose path contains one of these, comma-separated")
    s.add_argument("--spec", help="dorico-file-format checkout (fixtures)")
    s.add_argument("--no-open", action="store_true", help="run, report: do not open report.html in the browser")
    s.add_argument("--keep-awake", choices=("on", "off"), default=None,
                   help="run, macOS: no screen saver and no lock while the run goes on (default from discover.json)")
    s = sub.add_parser("dashboard", description="Cluster web dashboard: publish host/task status and handle "
                       "on-demand multi-monitor screenshots.")
    s.add_argument("action", choices=["init", "update", "watch", "screenshot", "control", "stage"])
    s.add_argument("args", nargs="*", help="control: ACTION; stage: STAGE_ID STATUS [NOTE]")
    s.add_argument("--www", help="dashboard folder (default: 'www' next to share/atlas in discover.json)")
    s.add_argument("--atlas", help="atlas folder to summarize (default from discover.json)")
    s.add_argument("--port", type=int, default=18765, help="watch: HTTP listener port for direct screenshot calls")
    s.add_argument("--interval", type=float, default=15.0, help="watch: status publish interval in seconds")
    s = sub.add_parser("caps"); s.add_argument("--layer"); s.add_argument("--status"); s.add_argument("--json", action="store_true")
    for name in ("live", "transpose-score", "learn", "export-pdfs"):
        s = sub.add_parser(name)
        s.add_argument("--base"); s.add_argument("--mac-base"); s.add_argument("--module"); s.add_argument("--dorico-script")
        s.add_argument("--owner", help="who you are, for reservations (default: $DORICO_BRIDGE_AGENT or program@host)")
        if name == "live":
            s.add_argument("--via", choices=["remote", "hammerspoon"], default="hammerspoon")
            s.add_argument("action"); s.add_argument("args", nargs="*")
        elif name == "export-pdfs":
            s.add_argument("project"); s.add_argument("dest"); s.add_argument("--dest-mac"); s.add_argument("--layouts")
        elif name == "learn":
            s.add_argument("phase", choices=["begin", "end", "list"]); s.add_argument("args", nargs="*")
            s.add_argument("--mac-path"); s.add_argument("--describe", default="")
        else:
            s.add_argument("project"); s.add_argument("interval"); s.add_argument("direction", choices=["up", "down"])
            s.add_argument("--mac-path"); s.add_argument("--layout", default="Full score")
            s.add_argument("--editable", choices=["galley", "condensing"], default="galley")
    edits_note = ("Edits write a new file (OUT / --out) and never change the input. Steinberg does not support "
                  "projects changed outside Dorico: treat the new file as an experiment, open it in Dorico and "
                  "check it before you rely on it.")
    for name in ("shift", "velocity", "breaks", "system-indent", "chords", "chords-erase-background",
                 "chords-simplify", "lyrics", "layout", "project-info"):
        sub.choices[name].epilog = edits_note
    ap.epilog = edits_note
    a = ap.parse_args(argv)
    import os
    src = getattr(a, "project", None) or getattr(a, "src", None)
    if src and getattr(a, "out", None) and os.path.abspath(a.out) == os.path.abspath(src):
        raise SystemExit("the output must be a new file (the input is never overwritten)")

    if a.cmd == "info":
        p = Project(a.project, flow_index=a.flow - 1)
        sm = p.summary()
        if a.json:
            print(json.dumps(sm, indent=1, ensure_ascii=False))
        else:
            flow_s = " (flow %d/%d: %s)" % (a.flow, len(sm["flows"]), sm["flow_name"]) if len(sm["flows"]) > 1 or a.flow != 1 else ""
            print("%s%s: %d bars %s, %d players" % (a.project, flow_s, sm["bars"], ",".join(sm["time_signatures"]), sm["players"]))
            print("marks: " + ", ".join("%s %s" % (m["bar"], m["name"]) for m in sm["rehearsal_marks"]))
            if sm["key_signatures"]:
                print("keys: " + ", ".join("%s %s%s %s" % (k["bar"], k["root"], k["accidental"], k["mode"]) for k in sm["key_signatures"]))
            if sm["tempos"]:
                print("tempos: " + ", ".join("%s %s%s" % (t["bar"], t["text"] or t["kind"], " (%s=%s)" % (t["beat_unit"], t["bpm"]) if t["bpm"] else "") for t in sm["tempos"]))
            for i in sm["instruments"]:
                print("  %-28s %-28s range %s / %s%s" % (i["player"], i["name"], "-".join(i["standard_range"] or []),
                      "-".join(i["advanced_range"] or []), " (unpitched)" if i["unpitched"] else ""))
    elif a.cmd == "notes":
        p = Project(a.project, flow_index=a.flow - 1)
        iid = _instrument(p, a.instrument).id if a.instrument else None
        lo = hi = None
        if a.bars:
            b0, b1 = _bars(a.bars)
            lo = edit.bar_position(p, b0)
            lb = next(b for b in p.bars if b.label == b1)
            hi = lb.start + lb.length
        for n in p.notes(iid):
            if lo is not None and not (lo <= n.position < hi):
                continue
            vel_s = "  vel %d" % n.velocity if n.velocity is not None else ""
            det_s = ""
            if a.details:
                parts = []
                if n.articulations:
                    parts.append("art=" + ",".join(n.articulations))
                if n.voice_direction:
                    parts.append(n.voice_direction)
                if parts:
                    det_s = "  [" + " ".join(parts) + "]"
            print("%-24s %-8s %-6s dur %-5s%s%s" % (p.instruments[n.instrument_id].player_name, p.where(n.position),
                                                    pitch_name(n.pitch, n.spelling), n.duration, vel_s, det_s))
    elif a.cmd == "markings":
        p = Project(a.project, flow_index=a.flow - 1)
        iid = _instrument(p, a.instrument).id if a.instrument else None
        lo = hi = None
        if a.bars:
            b0, b1 = _bars(a.bars)
            lo = edit.bar_position(p, b0)
            lb = next(b for b in p.bars if b.label == b1)
            hi = lb.start + lb.length
        mk = p.markings(kind=a.kind, instrument_id=iid, first_pos=lo, last_pos=hi)
        if a.json:
            print(json.dumps(mk, indent=1, ensure_ascii=False))
        else:
            for section, rows in mk.items():
                if not rows:
                    continue
                print("%s (%d):" % (section, len(rows)))
                for r in rows:
                    print("  " + " ".join("%s=%s" % (k, v) for k, v in r.items() if v not in ("", False, None)))
    elif a.cmd == "ranges":
        p = Project(a.project, flow_index=a.flow - 1)
        r = ranges.check_ranges(p, transpose=a.transpose, include_warnings=not a.errors_only)
        print(json.dumps(r, indent=1, ensure_ascii=False) if a.json else ranges.format_report(r))
    elif a.cmd == "compare":
        p = Project(a.project)
        for row in ranges.compare_transpositions(p, a.semitones):
            print("%+3d semitones: %3d errors, %3d warnings  %s" % (row["transpose_semitones"], row["errors"], row["warnings"],
                                                                   ", ".join(row["instruments_affected"])))
    elif a.cmd == "check":
        for m in ("score.dtn", "scorelibrary.dtn"):
            d = Doc(a.project, m)
            print("%-17s records %8d  round trip %s" % (m, sum(1 for _ in d.walk()), "identical" if d.to_bytes() == d.raw else "DIFFERENT"))
    elif a.cmd == "dump":
        d = Doc(a.project)
        def walk(n, path, depth):
            here = path + "/" + d.name(n) if path else d.name(n)
            if here.startswith(a.prefix) or a.prefix.startswith(here):
                if here.startswith(a.prefix):
                    lvl = here.count("/") - a.prefix.count("/")
                    print("  " * lvl + (d.name(n) + " = " + repr(d.val(n)) if n[0] == "a" else d.name(n) + ("" if n[0] == "n" else " [%s]" % ("list %d" % len(n[3]) if n[0] == "l" else "empty"))))
                    if lvl >= a.depth:
                        return
                for c in d.children(n):
                    walk(c, here, depth + 1)
        walk(d.root, "", 0)
    elif a.cmd == "shift":
        p = Project(a.project)
        b0, b1 = _bars(a.bars)
        n = edit.shift_notes(p, _instrument(p, a.instrument).id, b0, b1, a.semitones, a.only_outside)
        p.doc.save(a.out)
        print("%d note(s) moved %+d semitones -> %s" % (n, a.semitones, a.out))
    elif a.cmd == "velocity":
        p = Project(a.project)
        if a.map:
            with open(a.map, encoding="utf-8") as fh:
                n = edit.set_note_velocity(p, json.load(fh))
        else:
            if not a.instrument or (a.value is None and not a.clear):
                raise SystemExit("pass --map FILE.json, or --instrument with --value N / --clear")
            b0, b1 = _bars(a.bars) if a.bars else (None, None)
            n = edit.set_velocities(p, _instrument(p, a.instrument).id, None if a.clear else a.value, b0, b1)
        p.doc.save(a.out)
        print("%d note(s) velocity updated -> %s" % (n, a.out))
    elif a.cmd == "breaks":
        p = Project(a.project)
        added = edit.add_system_breaks(
            p, a.layout, a.bars.split(","),
            "kFrameBreak" if a.frame else "kSystemBreak",
            wait_for_next=a.wait_for_next,
        )
        p.doc.save(a.out)
        print("breaks added before bars %s -> %s" % (", ".join(added) or "(none, already there)", a.out))
    elif a.cmd == "system-indent":
        p = Project(a.project)
        def _fmt(v):
            return str(int(v)) if float(v).is_integer() else str(v)
        pos = edit.set_system_indent(
            p, a.layout, a.bar,
            None if a.clear else _fmt(a.left),
            None if a.clear else _fmt(a.right),
            flow=a.flow,
        )
        p.doc.save(a.out)
        print("system indent %s at bar %s (pos %s) -> %s" % (
            "cleared" if a.clear else ("left=%s right=%s" % (_fmt(a.left), _fmt(a.right))),
            a.bar, pos, a.out,
        ))
    elif a.cmd == "chords":
        p = Project(a.project)
        if not edit.set_chord_symbols(p, a.player, a.mode):
            raise SystemExit("no player %r" % a.player)
        p.doc.save(a.out)
        print("chord symbols for %s: %s -> %s" % (a.player, a.mode, a.out))
    elif a.cmd == "live":
        from .live import RemoteControl, Hammerspoon
        if a.via == "remote":
            rc = RemoteControl()
            rc.connect()
            if a.action == "command":
                print(json.dumps(rc.command(*a.args), indent=1))
            else:
                print(json.dumps(rc.request(a.action, **dict(x.split("=", 1) for x in a.args)), indent=1)[:20000])
            rc.close()
        else:
            hs = _hs(a)
            k = None
            def learn(fn):
                from .knowledge import Knowledge
                kk = Knowledge(dorico_version=hs.dorico_version())
                return fn(kk)
            act = {"command": lambda: hs.command(*a.args), "open": lambda: hs.open(a.args[0]),
                   "close": lambda: hs.close_all(discard=("discard" in a.args)), "save": hs.save,
                   "export-pdf": hs.export_pdf, "windows": hs.windows,
                   "reserve": lambda: hs.reserve(" ".join(a.args) or "work in Dorico"),
                   "release": lambda: hs.release(force="force" in a.args),
                   "finish": lambda: hs.finish(save="no-save" not in a.args),
                   "lease": lambda: (True, hs.lease() or "not reserved"),
                   "layout": lambda: hs.switch_layout(a.args[0]) if a.args else (True, hs.current_layout()),
                   "transpose": lambda: (True, hs.transpose(a.args[0], a.args[1])),
                   "menu-tree": lambda: (True, learn(lambda kk: "%d items stored in %s" % (kk.store_menus(hs.menu_tree()), kk.folder))),
                   "dialog": lambda: (True, learn(lambda kk: kk.store_dialog(a.args[1], hs.inspect_dialog(a.args[0].split(">"), a.args[1])))),
                   "mark": lambda: (True, hs.log_mark()),
                   "set-property": lambda: (True, hs.set_property(a.args[0], a.args[1], a.args[2] if len(a.args) > 2 else "null: ",
                                                                  a.args[3] if len(a.args) > 3 else "global", a.args[4] if len(a.args) > 4 else None)),
                   "chords-erase-background": lambda: (True, hs.chords_erase_background(*(a.args[:2] or ["global"]))),
                   "since": lambda: (True, learn(lambda kk: (kk.add_commands(hs.commands_since(int(a.args[0])), "observed"),
                                                             hs.commands_since(int(a.args[0])))[1])),
                   "command-names": lambda: (True, learn(lambda kk: "%d commands from the Remote Control API" % kk.add_command_list(hs.remote_commands()))),
                   "command-names-app": lambda: (True, learn(lambda kk: "%d names, %d new" % (len(n := hs.app_command_names()),
                                                                                               kk.add_commands(n, "application")))),
                   "remote": lambda: (True, hs.remote([json.loads(x) if x.startswith("{") else {"message": x} for x in a.args])),
                   }[a.action]
            ok, text = act()
            print(text if isinstance(text, str) else json.dumps(text, indent=1, ensure_ascii=False, default=str))
            sys.exit(0 if ok else 1)
    elif a.cmd == "transpose-score":
        from .workflows import transpose_score
        r = transpose_score(_hs(a), a.project, a.interval, a.direction, mac_path=a.mac_path, layout=a.layout, editable=a.editable)
        rep = r.pop("range_report", "")
        print(json.dumps(r, indent=1, ensure_ascii=False, default=str))
        print(rep)
        sys.exit(0 if r.get("ok") else 1)
    elif a.cmd == "learn":
        from .knowledge import Knowledge
        from .workflows import learn_begin, learn_end
        hs = _hs(a)
        k = Knowledge()
        if a.phase == "begin":
            if len(a.args) != 2:
                raise SystemExit("learn begin SOURCE.dorico NAME [--mac-path PATH]")
            r = learn_begin(hs, k, a.args[0], a.args[1], a.mac_path)
        elif a.phase == "end":
            r = learn_end(hs, k, a.args[0], a.describe)
            if r.get("ok"):
                print("\n" + "=" * 72 + "\n" + r["share"] + "\n" + "=" * 72, file=sys.stderr)
        else:
            r = k.load("sessions.json", {})
        print(json.dumps(r, indent=1, ensure_ascii=False))
        sys.exit(0 if r.get("ok", True) else 1)
    elif a.cmd == "chords-erase-background":
        if a.out == a.project:
            raise SystemExit("out must be a new file")
        p = Project(a.project)
        n, staves = edit.chords_erase_background(p, a.layout)
        p.doc.save(a.out)
        print("%d chord symbol(s) changed (%s; staves %s) -> %s" % (n, "local: " + a.layout if a.layout else "global", ",".join(staves), a.out))
    elif a.cmd == "chords-simplify":
        if a.out == a.project:
            raise SystemExit("out must be a new file")
        p = Project(a.project)
        n = edit.chords_for_instruments(p, [x.strip() for x in a.players.split(",")], a.max, tuple(a.keep.split(",")) if a.keep else ())
        p.doc.save(a.out)
        print("%d instrument-specific chord symbol(s) added -> %s" % (n, a.out))
    elif a.cmd == "lyrics":
        from . import lyrics as L
        p = Project(a.project)
        pl = a.players.split(",") if a.players else None
        if a.action == "show":
            print(L.format_report(p, pl))
        elif a.action in ("move", "delete"):
            if not a.out or not a.event:
                raise SystemExit("lyrics PROJECT move --event ID (--position Q | --to-next-note) --out NEW | "
                                 "lyrics PROJECT delete --event ID[,ID...] --out NEW")
            if a.out == a.project:
                raise SystemExit("--out must be a new file")
            for ev in a.event.split(","):
                if a.action == "delete":
                    L.delete_syllable(p, ev)
                    print("deleted lyric event %s" % ev)
                    continue
                pos = L.next_note_position(p, ev) if a.to_next_note else a.position
                if pos is None:
                    raise SystemExit("event %s: give --position (or --to-next-note; no later note found)" % ev)
                L.move_syllable(p, ev, pos)
                print("moved lyric event %s to %s (%s)" % (ev, pos, p.where(Fraction(pos))))
            p.doc.save(a.out)
            print("-> %s" % a.out)
        elif a.action == "set":
            if not a.out or not a.event:
                raise SystemExit("lyrics PROJECT set --event ID [--text T] [--type kStart|kMiddle|kEnd|kWholeWord] [--duration 0] --out NEW")
            if a.out == a.project:
                raise SystemExit("--out must be a new file")
            L.set_syllable(p, a.event, a.text, a.type, a.duration)
            p.doc.save(a.out)
            print("changed lyric event %s -> %s" % (a.event, a.out))
        else:
            if a.action == "compare":
                r = L.compare_voices(p, pl or sorted({k[0] for k in L.read_lyrics(p)}))
            elif a.action == "hyphenation":
                r = L.hyphenation_issues(p)
                if a.language:
                    r += [dict(x, rule=a.language) for x in
                          L.hyphenation_style(p, a.language, pl, (a.ignore or "").split(",") if a.ignore else (), a.strict)]
            elif a.action == "orphans":
                r = [x for x in L.orphan_syllables(p) if not pl or x["player"] in pl]
            elif a.action == "reference":
                if not a.reference:
                    raise SystemExit("lyrics PROJECT reference --reference FILE [--players ...]")
                r = L.compare_reference(p, open(a.reference, encoding="utf-8").read(), pl)
            else:
                r = L.suspicious_words(p, L.load_wordlist(a.wordlist) if a.wordlist else None)
            if a.json:
                print(json.dumps(r, indent=1, ensure_ascii=False, default=str))
            else:
                print("%d item(s)" % len(r))
                for i in r:
                    print("  " + "; ".join("%s=%s" % (k, v) for k, v in i.items() if k not in ("event_ids",)))
    elif a.cmd == "options":
        from . import options as OPT
        act, args = a.action, a.args
        if act == "ui":
            q = " ".join(args)
            res = OPT.search_dorico_ui(q, app_path=a.app)
            if a.json:
                print(json.dumps(res, indent=1, ensure_ascii=False))
            else:
                print("App: %s  Contexts: %d  Help links: %d" % (res["app"], len(res["contexts"]), len(res["help_links"])))
                for c in res["contexts"]:
                    print("[%s] %s" % (c["context"], " | ".join(c["matches"][:8])))
                for h in res["help_links"]:
                    print("help %s -> %s" % (h["help_id"], h["url"] or h["path"]))
        else:
            d = Doc(a.project)
            if act == "set":
                if not a.out or a.out == a.project or len(args) != 2 or a.kind == "all":
                    raise SystemExit("options PROJECT set PATH VALUE --kind engraving|layout|notation|playback|note-input --out NEW")
                res = OPT.set_option(d, a.kind, args[0], args[1], target=a.target)
                d.save(a.out)
                for lbl, old, new in res:
                    print("%-24s %s -> %s" % (lbl, old, new))
                print("-> %s" % a.out)
            elif act == "groups":
                kind = "engraving" if a.kind == "all" else a.kind
                res = OPT.list_groups(d, kind, target=a.target)
                print(json.dumps(res, indent=1, ensure_ascii=False) if a.json else
                      "\n".join("%-42s %4d" % (g["group"], g["options"]) for g in res))
            elif act == "get":
                kind = "engraving" if a.kind == "all" else a.kind
                res = OPT.get_option(d, kind, args[0] if args else "", target=a.target)
                print(json.dumps(res, indent=1, ensure_ascii=False) if (a.json or not isinstance(res, str)) else res)
            else:
                res = OPT.search_options(d, " ".join(args), kind=a.kind, target=a.target)
                print(json.dumps(res, indent=1, ensure_ascii=False) if a.json else
                      "\n".join("[%s/%s] %s = %s" % (r["kind"], r["target"], r["path"], r["value"]) for r in res))
    elif a.cmd == "layout":
        from . import layout as LY
        d = Doc(a.project)
        act, args = a.action, a.args
        if act in ("set", "page-size"):
            if not a.out or a.out == a.project:
                raise SystemExit("--out NEW (a new file) is required")
            if act == "set":
                if len(args) != 3:
                    raise SystemExit("layout PROJECT set LAYOUTS OPTION/PATH VALUE --out NEW")
                r = LY.set_option(d, args[0], args[1], args[2])
            else:
                if len(args) != 2:
                    raise SystemExit("layout PROJECT page-size LAYOUTS SIZE [--landscape] --out NEW")
                r = LY.set_page_size(d, args[0], args[1], a.landscape)
            d.save(a.out)
            for lay, old, new in r:
                print("%-28s %s -> %s" % (lay, old, new))
            print("-> %s" % a.out)
        else:
            if act == "list":
                r = LY.layouts(d)
            elif act == "get":
                r = LY.get_option(d, args[0], args[1] if len(args) > 1 else "")
            elif act == "headers":
                r = LY.headers(d, args[0], a.flow)
            else:
                r = LY.tokens_used(d)
            if a.json or act in ("get", "tokens"):
                print(json.dumps(r, indent=1, ensure_ascii=False))
            elif act == "list":
                for x in r:
                    print("%-30s %-17s %-22s bars %-14s %s" % (x["name"], x["type"], x["page"], x["bar_numbers"], x["page_template_set"]))
            else:
                for x in r:
                    print("frame %-3s %-26s %s%s" % (x["frame"], x["style"], x["shown"],
                                                   "   (unresolved: %s)" % ", ".join(x["unresolved"]) if x["unresolved"] else ""))
    elif a.cmd == "project-info":
        from . import layout as LY
        d = Doc(a.project)
        if a.set:
            if not a.out or a.out == a.project:
                raise SystemExit("--out NEW (a new file) is required with --set")
            for kv in a.set:
                k, _, v = kv.partition("=")
                print("%s: %r -> %r" % (k, LY.set_info(d, k, v, a.flow), v))
            d.save(a.out)
            print("-> %s" % a.out)
        else:
            print(json.dumps(LY.project_info(d), indent=1, ensure_ascii=False))
    elif a.cmd == "export-pdfs":
        from .workflows import export_pdfs
        r = export_pdfs(_hs(a), a.project, a.dest, a.dest_mac or a.dest, a.layouts.split(",") if a.layouts else None)
        print(json.dumps(r, indent=1, ensure_ascii=False))
        sys.exit(0 if r.get("ok") else 1)
    elif a.cmd == "diff":
        from .diff import diff
        for line in diff(a.before, a.after, a.member):
            print(line)
    elif a.cmd == "contribute":
        from . import contribute as C
        if a.check_only:
            r = C.check(a.repo, a.base, a.only)
        else:
            r = C.contribute(a.name, a.repo, a.title, a.only, a.include_diff, send=a.yes, trailers=a.trailer,
                             agent_instructions=a.agent_instructions, made_with=a.made_with)
        print(json.dumps(r, indent=1, ensure_ascii=False) if a.json else C.format_report(r))
        sys.exit(0 if r["ok"] else 1)
    elif a.cmd == "setup":
        from . import setup as S
        rows = S.setup(a.check, a.hs_dir or S.HS_DIR, a.mcp)
        print(S.format_rows(rows))
        sys.exit(0 if all(r["ok"] for r in rows) else 1)
    elif a.cmd == "update":
        from . import setup as S
        print("\n".join(S.update(a.check)))
    elif a.cmd == "anonymize":
        from .privacy import anonymize
        if a.dst == a.src:
            raise SystemExit("DST must be a new file")
        left = anonymize(a.src, a.dst, a.title)
        print("-> %s%s" % (a.dst, "" if not left else "\nstill not anonymous:\n  " + "\n  ".join(left)))
        sys.exit(1 if left else 0)
    elif a.cmd == "private-terms":
        from .privacy import PrivateTerms
        pt = PrivateTerms()
        if a.action == "path":
            print(pt.path)
        elif a.action == "list":
            print("%d terms, %d lyric phrases in %s" % (len(pt.terms), len(pt.phrases), pt.path))
            for t in sorted(pt.terms):
                print("  " + t)
        else:
            for pr in a.projects:
                print("%s: %d new" % (pr, pt.add_project(pr)))
    elif a.cmd == "entities":
        _entities(a)
    elif a.cmd == "discover":
        _discover(a)
    elif a.cmd == "atlas":
        _atlas(a)
    elif a.cmd == "dashboard":
        _dashboard(a)
    elif a.cmd == "caps":
        from .catalog import catalog
        from .knowledge import Knowledge
        items = catalog(Knowledge(), a.layer, a.status)
        if a.json:
            print(json.dumps(items, indent=1, ensure_ascii=False))
        else:
            for c in items:
                print("%-30s %-6s %-11s %-14s %s" % (c["id"], c["layer"], c["status"], c["tested"], c["title"]))


def _entities(a):
    from . import entities as E
    if a.action == "list":
        rows = E.Library(a.args[0]).entities(a.collection, a.user)
        if a.json:
            print(json.dumps(rows, indent=1, ensure_ascii=False))
        for r in [] if a.json else rows:
            print("%-48s %-34s %s%s" % (r["id"], r["collection"], r["name"], "  < " + r["parent"] if r["parent"] else ""))
    elif a.action == "needs":
        lib = E.Library(a.args[0])
        for e in lib.closure(a.args[1:]):
            print(e)
    elif a.action == "copy":
        if len(a.args) < 4:
            raise SystemExit("entities copy SRC DST OUT ID [ID ...]")
        r = E.copy_entities(a.args[0], a.args[1], a.args[2], a.args[3:], a.replace)
        print(json.dumps(r, indent=1, ensure_ascii=False) if a.json else
              "copied %d: %s\nalready there: %s\nadded to lists: %s\n-> %s" % (
                  len(r["copied"]), ", ".join(r["copied"]), ", ".join(r["already"]) or "-",
                  "; ".join(r["lists"]) or "-", a.args[2]))
    else:
        rows = E.check_references(a.args[0])
        if a.json:
            print(json.dumps(rows, indent=1, ensure_ascii=False))
        else:
            for r in rows:
                print("%-17s %-44s %-24s %s" % (r["member"], r["owner"] or "-", r["attribute"], r["id"]))
            print("%d references to user-made entities that are not stored (Dorico itself leaves some, e.g. in "
                  "score orders; see SPEC.md LIB-5)" % len(rows))


def _lab(a, D, conf, log=print):
    from . import experiments as X
    from .live import Hammerspoon
    from .setup import HS_DIR, REPO_DIR
    spec = D.find_spec(a.spec or conf.get("spec"))
    if not spec:
        raise SystemExit("needs a dorico-file-format checkout (--spec) for its fixtures")
    base = a.hs_base or conf.get("hs_base") or HS_DIR
    module = a.hs_module or conf.get("hs_module") or os.path.join(REPO_DIR, "hammerspoon", "doricobridge.lua")
    owner = os.environ.get("DORICO_BRIDGE_AGENT") or "dorico-bridge discover live"
    hs = Hammerspoon(base, module=module, owner=owner)
    work = a.work or conf.get("work") or os.path.join(D.DISCOVER_DIR, "experiments-work")
    return X, spec, X.Lab(hs, os.path.join(spec, "fixtures"), work, log=log)


def _live(a, D, conf):
    X, spec, lab = _lab(a, D, conf)
    if a.action == "experiment":
        if len(a.args) < 3 or a.args[0] not in ("command", "edit"):
            raise SystemExit("discover experiment command FIXTURE CMD [CMD ...]   (selection first, e.g. "
                             "Edit.SelectAll)\n       discover experiment edit FIXTURE EDIT.py")
        if a.args[0] == "command":
            res = lab.command_experiment(a.args[1], a.args[2:], select=())
        else:
            with open(a.args[2], encoding="utf-8") as f:
                res = lab.edit_experiment(a.args[1], f.read())
        print(json.dumps(res, indent=1, ensure_ascii=False) if a.json else X.describe(res))
        return
    agents = D.load_agents(a.agents)
    name = a.agent or conf.get("agent")
    if name not in agents:
        raise SystemExit("--agent: one of %s" % ", ".join(agents))
    st = D.read_status()
    if st.get("state") in ("running", "paused"):
        raise SystemExit("a run is already going on (%s, %s); `discover stop` ends it" % (st["agent"], st["out"]))
    share = _share(a, conf)
    q_paths = [a.questions] if a.questions else [
        conf.get("questions"),
        os.path.join(os.path.dirname(D.DISCOVER_DIR), "questions.txt"),
        os.path.join(share, "questions.txt") if share else None,
    ]
    qs = X.user_questions([p for p in q_paths if p], a.question)
    if not a.no_spec_questions:
        qs += X.spec_questions(spec)
    if not qs:
        raise SystemExit("no questions: give --question TEXT or a questions file")
    out = a.out or os.path.join(D.DISCOVER_DIR, "live-" + time.strftime("%Y%m%d-%H%M"))
    until = a.until or conf.get("until")
    run = X.LiveDiscovery(D.Agent(name, agents[name]), lab, qs, out, budget=a.budget,
                          share=share, seed=a.seed,
                          log=lambda line: print(line, flush=True), status=D.STATUS_FILE,
                          keep_awake=(a.keep_awake == "on") if a.keep_awake else bool(conf.get("keep_awake")),
                          open_report=not a.no_open)
    run.run(D.parse_until(None if until == "none" else until), a.max_questions)
    print("report: %s" % os.path.join(out, "report.md"))
    if run.failed:
        sys.exit("FAILED: %s" % run.failed)



def _atlas(a):
    from . import atlas as A
    from . import discover as D
    conf = D.load_config()
    root = A.atlas_dir(conf, a.atlas)
    if not root or not os.path.isdir(os.path.dirname(root.rstrip("/"))):
        raise SystemExit("no atlas folder: give --atlas or set share in discover.json (is the volume mounted?)")
    if a.action == "queue":
        for phase, (n, skipped) in A.make_queue(a.api or os.path.join(root, "api"), a.fixture or ["F08-chords.dorico"],
                                                 os.path.join(root, "queue")).items():
            print("%s: %d trials (%d options not tried: entity ids and the like)" % (phase, n, skipped))
    elif a.action == "status":
        print(A.status(root))
    elif a.action == "report":
        html_path = A.write_report(root, out_dir=os.path.join(D.DISCOVER_DIR, "atlas-report"))
        print(html_path)
        if not a.no_open:
            D.open_in_browser(html_path)
    elif a.action == "stop":
        os.makedirs(os.path.join(root, "stop"), exist_ok=True)
        open(os.path.join(root, "stop", A.host()), "w").close()
        print("this computer stops after its current trial")
    elif a.action in ("diff", "labels", "summarize", "enrich", "night"):
        import subprocess
        import sys
        from . import atlas_diff as AD
        from . import atlas_enrich as AE
        from . import atlas_labels as AL
        from . import atlas_summarize as AS
        from . import dashboard as DB
        www = DB.www_dir(conf)
        log = lambda line: print(time.strftime("%H:%M:%S ") + line, flush=True)
        awake = None
        if a.action == "night" and sys.platform == "darwin":
            try:
                awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
            except OSError:
                awake = None
        try:
            if a.action in ("diff", "night"):
                AD.diff_atlas(root, www=www, workers=a.workers, log=log)
            if a.action in ("labels", "night"):
                AL.build_labels(root, www=www, log=log)
            if a.action in ("summarize", "night"):
                AS.summarize_atlas(root, www=www, model=a.model, batch_size=a.batch, from_end=bool(a.from_end), log=log)
            if a.action == "enrich":
                AE.enrich_atlas(root, www=www, model=a.model, batch_size=a.batch, from_end=bool(a.from_end), log=log)
        finally:
            if awake is not None:
                try:
                    awake.terminate()
                except OSError:
                    pass
    elif a.action == "popover-corpus":
        from . import popover_corpus as PC
        from . import popovers as POP
        n = PC.generate(root, per_kind=a.per_kind, model=a.model, url=a.ollama_url, seeds=POP.POPOVER_CORPUS,
                        log=lambda line: print(time.strftime("%H:%M:%S ") + line, flush=True))
        print("corpus %s: %s" % (PC.corpus_path(root), n))
    elif a.action in ("properties", "popovers", "discover-all", "param-commands", "setup-verify", "exam"):
        from . import dashboard as DB
        from . import exam as EX
        from . import param_commands as PC
        from . import popovers as POP
        from . import properties_atlas as PA
        from . import setup_ops as SU
        from .live import Hammerspoon
        from .setup import HS_DIR, REPO_DIR
        spec = D.find_spec(a.spec or conf.get("spec"))
        if not spec:
            raise SystemExit("needs a dorico-file-format checkout (--spec) for its fixtures")
        www = DB.www_dir(conf)
        log = lambda line: print(time.strftime("%H:%M:%S ") + line, flush=True)
        fx_dir = os.path.join(spec, "fixtures")
        work_dir = os.path.join(D.DISCOVER_DIR, "atlas-work")
        keep = (a.keep_awake == "on") if a.keep_awake else bool(conf.get("keep_awake"))
        hs = Hammerspoon(conf.get("hs_base") or HS_DIR, module=conf.get("hs_module") or
                         os.path.join(REPO_DIR, "hammerspoon", "doricobridge.lua"),
                         owner=os.environ.get("DORICO_BRIDGE_AGENT") or "dorico-bridge atlas")
        try:
            if a.action in ("properties", "discover-all"):
                PA.run_properties_atlas(hs, root, fx_dir, work_dir, www=www, max_props=a.max_trials, keep_awake=keep, log=log)
            if a.action in ("popovers", "discover-all"):
                POP.run_popovers_atlas(hs, root, fx_dir, work_dir, www=www, max_entries=a.max_trials, keep_awake=keep, log=log,
                                      corpus=_popover_corpus(a, root), from_end=a.from_end)
            if a.action == "param-commands":
                PC.run_param_commands_atlas(hs, root, fx_dir, work_dir, www=www, from_end=a.from_end,
                                            max_commands=a.max_trials, keep_awake=keep, log=log)
            if a.action == "setup-verify":
                SU.verify_setup_ops(hs, root, fx_dir, work_dir, www=www, log=log)
            if a.action == "exam":
                EX.run_exam(root, fx_dir, work_dir, hs=hs, www=www, log=log)
        finally:
            hs.release()
    else:
        from .live import DORICO_LOG, Hammerspoon
        from .setup import HS_DIR, REPO_DIR
        spec = D.find_spec(a.spec or conf.get("spec"))
        if not spec:
            raise SystemExit("needs a dorico-file-format checkout (--spec) for its fixtures")
        try:
            os.remove(os.path.join(root, "stop", A.host()))
        except OSError:
            pass
        hs = Hammerspoon(conf.get("hs_base") or HS_DIR, module=conf.get("hs_module") or
                         os.path.join(REPO_DIR, "hammerspoon", "doricobridge.lua"),
                         owner=os.environ.get("DORICO_BRIDGE_AGENT") or "dorico-bridge atlas")
        run = A.Runner(hs, root, os.path.join(spec, "fixtures"), os.path.join(D.DISCOVER_DIR, "atlas-work"),
                       log=lambda line: print(time.strftime("%H:%M:%S ") + line, flush=True), log_file=DORICO_LOG,
                       version=hs.dorico_version() or "", local=A.LOCAL_DIR,
                       report_dir=os.path.join(D.DISCOVER_DIR, "atlas-report"), open_report=not a.no_open,
                       keep_awake=(a.keep_awake == "on") if a.keep_awake else bool(conf.get("keep_awake")))
        n, why = run.run(a.phases.split(",") if a.phases else None, a.from_end,
                         D.parse_until(a.until) if a.until else None, a.max_trials,
                         a.only.split(",") if a.only else None)
        print("%d trials here; %s" % (n, why))

def _popover_corpus(a, root):
    from . import popover_corpus as PC
    path = a.corpus or (PC.corpus_path(root) if os.path.exists(PC.corpus_path(root)) else None)
    return PC.load_corpus(path) if path else None


def _share(a, conf):
    """The shared folder, which must exist: a network volume that is not mounted would otherwise be
    created as an empty local folder (under /Volumes on macOS) and the computers would not see each other."""
    share = a.share or conf.get("share")
    if share and not os.path.isdir(share):
        raise SystemExit("the shared folder %s is not there (is the network volume mounted?)" % share)
    return share


def _sweep(a, D, conf):
    from . import sweep as S
    X, spec, lab = _lab(a, D, conf)
    agents = D.load_agents(a.agents)
    name = a.agent or conf.get("agent")
    if name not in agents:
        raise SystemExit("--agent: one of %s" % ", ".join(agents))
    st = D.read_status()
    if st.get("state") in ("running", "paused"):
        raise SystemExit("a run is already going on (%s, %s); `discover stop` ends it" % (st["agent"], st["out"]))
    cat = S.load_catalogue(a.catalogue or S.default_catalogue())
    out = a.out or os.path.join(D.DISCOVER_DIR, ("describe-" if a.action == "describe" else "sweep-")
                                + time.strftime("%Y%m%d-%H%M"))
    until = a.until or conf.get("until")
    run = S.Sweep(D.Agent(name, agents[name]), lab, cat, out, share=_share(a, conf),
                  log=lambda line: print(line, flush=True), status=D.STATUS_FILE, only=a.only,
                  keep_awake=(a.keep_awake == "on") if a.keep_awake else bool(conf.get("keep_awake")),
                  fast=not a.fresh_copies, describe=a.describe, open_report=not a.no_open)
    until = D.parse_until(None if until == "none" else until)
    if a.action == "describe":
        run.describe_pending(until, a.max_commands)
    else:
        run.run(until, a.max_commands)
    print("report: %s" % os.path.join(out, "report.md"))
    if run.failed:
        sys.exit("FAILED: %s" % run.failed)


def _dialogs(a, D, conf):
    from . import dialogs as DLG
    X, spec, lab = _lab(a, D, conf)
    agents = D.load_agents(a.agents)
    name = a.agent or conf.get("agent")
    agent = D.Agent(name, agents[name]) if name and name in agents else None
    if name and agent is None and not a.inspect_only:
        raise SystemExit("--agent: one of %s" % ", ".join(agents))
    st = D.read_status()
    if st.get("state") in ("running", "paused"):
        raise SystemExit("a run is already going on (%s, %s); `discover stop` ends it" % (st["agent"], st["out"]))
    cat = DLG.load_dialog_catalogue(a.catalogue or DLG.default_dialog_catalogue())
    out = a.out or os.path.join(D.DISCOVER_DIR, "dialogs-" + time.strftime("%Y%m%d-%H%M"))
    until = a.until or conf.get("until")
    run = DLG.DialogSweep(agent, lab, cat, out, share=_share(a, conf),
                          log=lambda line: print(line, flush=True), status=D.STATUS_FILE, only=a.only,
                          keep_awake=(a.keep_awake == "on") if a.keep_awake else bool(conf.get("keep_awake")),
                          inspect_only=a.inspect_only)
    run.run(D.parse_until(None if until == "none" else until), a.max_dialogs)
    print("report: %s" % os.path.join(out, "report.md"))
    if run.failed:
        sys.exit("FAILED: %s" % run.failed)


def _discover(a):
    from . import discover as D
    conf = D.load_config()
    if a.action == "config":
        changes = {"agent": a.agent, "until": a.until, "spec": a.spec, "sample": a.sample, "share": a.share,
                   "questions": a.questions, "hs_base": a.hs_base, "hs_module": a.hs_module, "work": a.work,
                   "keep_awake": None if a.keep_awake is None else a.keep_awake == "on",
                   "corpus": [os.path.abspath(p) for p in a.corpus] if a.corpus else None}
        print(json.dumps(D.save_config(changes), indent=1, ensure_ascii=False))
        print("saved in %s (used by `discover run` without options and by the menu bar on macOS)" % D.CONFIG_FILE)
        return
    if a.action == "status":
        st = D.read_status()
        print(json.dumps(st, indent=1, ensure_ascii=False) if a.json else
              "no run yet" if not st else "%(state)s: %(agent)s, %(out)s" % st + (" (%s)" % st["note"] if st.get("note")
              else "") + "\n" + (("questions %(questions)d, experiments %(experiments)d, confirmed %(confirmed)d, "
                                  "refuted %(refuted)d" if st.get("mode") == "live" else
                                  "commands %(commands)d, changed the file %(changed)d, did not run %(not_run)d, "
                                  "crashed Dorico %(crashed)d" if st.get("mode") == "sweep" else
                                  "dialogs %(dialogs)d, inspected %(inspected)d, probed %(probed)d, "
                                  "changed the file %(changed)d" if st.get("mode") == "dialogs" else
                                  "tries %(tries)d, answers %(calls)d, hold %(holds)d") % collections.defaultdict(int, st.get("stats") or {})))
        return
    if a.action == "stop":
        print("asked the run to stop (it finishes its current step)" if D.stop_current() else "nothing is running")
        return
    if a.action in ("sweep", "describe"):
        return _sweep(a, D, conf)
    if a.action == "dialogs":
        return _dialogs(a, D, conf)
    if a.action in ("live", "experiment"):
        return _live(a, D, conf)
    spec = D.find_spec(a.spec or conf.get("spec"))
    corpus = a.corpus or conf.get("corpus") or []
    files = lambda: D.corpus_files(corpus, spec, not a.no_fixtures)  # noqa: E731
    if a.action == "sandbox":
        print("sandbox: %s" % D.sandbox()[0])
    elif a.action == "agents":
        agents = D.load_agents(a.agents)
        if not agents:
            print("no agents in %s; copy examples/agents.json there and edit it" % (a.agents or D.AGENTS_FILE))
        for n, c in agents.items():
            print("%-18s %-8s %s" % (n, c.get("kind"), c.get("model") or " ".join(c.get("command", []))))
    elif a.action == "check":
        if not a.args:
            raise SystemExit("discover check CHECK.py --corpus DIR")
        with open(a.args[0], encoding="utf-8") as f:
            r = D.run_check(f.read(), files(), jobs=a.jobs)
        print(json.dumps(r, indent=1, ensure_ascii=False) if a.json else
              r.get("rejected") or "pass %(pass)d fail %(fail)d skip %(skip)d error %(error)d, %(examined)d instances, "
              "%(seconds)s s, sandbox %(sandbox)s" % r + "".join("\n  " + x for x in r["fails"] + r["errors"]))
        sys.exit(0 if D.feedback(r) is None else 1)
    elif a.action == "prompt":
        import random
        system, ask, _ = D.prompt([f for f in files() if not spec or not f.startswith(os.path.join(spec, "fixtures"))]
                                  or files(), spec, a.focus, rnd=random.Random(a.seed))
        print(system + "\n\n---\n\n" + ask)
    elif a.action == "report":
        if os.path.exists(os.path.join(a.args[0], "experiments.jsonl")) or a.share or conf.get("share"):
            from .experiments import write_live_report
            print(write_live_report(a.args[0], share=a.share or conf.get("share")))
        else:
            print(D.write_report(a.args[0]))
    elif a.action == "promote":
        from .privacy import PrivateTerms
        if len(a.args) != 2:
            raise SystemExit("discover promote OUT N")
        path, problems = D.promote(a.args[0], int(a.args[1]), PrivateTerms())
        print("-> %s" % path)
        for line, hit in problems:
            print("  private term %r in: %s" % (hit, line[:100]))
        sys.exit(1 if problems else 0)
    else:
        agents = D.load_agents(a.agents)
        name = a.agent or conf.get("agent")
        if name not in agents:
            raise SystemExit("--agent: one of %s (defined in %s)" % (", ".join(agents) or "none",
                                                                       a.agents or D.AGENTS_FILE))
        st = D.read_status()
        if st.get("state") in ("running", "paused"):
            raise SystemExit("a run is already going on (%s, %s); `discover stop` ends it" % (st["agent"], st["out"]))
        until = a.until or conf.get("until")
        fs = files()
        if not fs:
            raise SystemExit("no .dorico files: give --corpus DIR (and/or a dorico-file-format checkout, --spec)")
        if not spec:
            print("note: no dorico-file-format checkout found (--spec): the agent cannot see the known properties")
        out = a.out or D.default_out()
        d = D.Discovery(D.Agent(name, agents[name]), fs, out, spec, quick=a.quick, seed=a.seed,
                        log=lambda line: print(line, flush=True), status=D.STATUS_FILE,
                        sample=a.sample or conf.get("sample"))
        d.run(D.parse_until(None if until == "none" else until), a.max_tries, a.max_calls, a.focus)
        print("report: %s" % os.path.join(out, "report.md"))
        if d.failed:
            sys.exit("FAILED: %s" % d.failed)


def _dashboard(a):
    from . import atlas as A
    from . import dashboard as DB
    from . import discover as D
    conf = D.load_config()
    www = DB.www_dir(conf, a.www)
    if not www:
        raise SystemExit("no dashboard folder: give --www or set share/atlas in discover.json")
    atlas = A.atlas_dir(conf, a.atlas)
    if a.action == "init":
        print(DB.install_www(www))
        if atlas and os.path.isdir(atlas):
            DB.publish_atlas(atlas, www)
        DB.publish_host(www, atlas=atlas, port=a.port)
    elif a.action == "update":
        DB.install_www(www)
        if atlas and os.path.isdir(atlas):
            DB.publish_atlas(atlas, www)
        print(DB.publish_host(www, atlas=atlas, port=a.port))
    elif a.action == "screenshot":
        meta = DB.capture_screens(www)
        DB.rebuild_manifest(www)
        print(json.dumps(meta, indent=1, ensure_ascii=False))
        if not meta.get("ok"):
            sys.exit(1)
    elif a.action == "control":
        if not a.args:
            raise SystemExit("dashboard control ACTION (%s)" % ", ".join(DB.CONTROL_ACTIONS))
        res = DB.run_control_action(a.args[0], www, atlas=atlas, conf=conf, port=a.port)
        print(json.dumps(res, indent=1, ensure_ascii=False))
        if not res.get("ok"):
            sys.exit(1)
    elif a.action == "stage":
        if len(a.args) < 2:
            raise SystemExit("dashboard stage STAGE_ID STATUS [NOTE]")
        note = " ".join(a.args[2:]) if len(a.args) > 2 else None
        stages = DB.update_stage(www, a.args[0], status=a.args[1], note=note)
        print(json.dumps(stages, indent=1, ensure_ascii=False))
    else:
        DB.watch(www, atlas=atlas, port=a.port, interval=a.interval)


def _hs(a):
    from .live import Hammerspoon
    if not a.base:
        raise SystemExit("--base (Hammerspoon bridge folder) is required")
    return Hammerspoon(a.base, a.mac_base, module=a.module, dorico_script=a.dorico_script, owner=a.owner)

if __name__ == "__main__":
    main()
