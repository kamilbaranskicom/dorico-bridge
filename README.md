# dorico-bridge

Tools that let scripts and AI agents work with Steinberg Dorico projects: read and analyse them, edit
them safely, drive a running Dorico, and learn new parts of Dorico as they go.

The file-format knowledge comes from the separate specification
[**dorico-file-format**](https://github.com/kamilbaranskicom/dorico-file-format) (SPEC.md). Capabilities here cite its property ids.

## Who it is for

- **Arrangers, copyists and engravers** who want checks Dorico does not do for them: every note outside an
  instrument's range with a ranked fix, lyrics that differ between voices that sing together, broken or
  wrong word division, syllables that print under no note, what each layout's headers will actually print.
- **Anyone with repetitive Dorico chores**: export the PDFs of every layout of a project in one command,
  change one Layout Options value in all part layouts, transpose a whole project and verify every note.
- **People who work with an AI assistant** (Claude, Gemini, local models): the bridge is an MCP server, so the
  assistant can read your project, change a copy and check the result instead of guessing.
- **Developers** who need to read or write `.dorico` files: a dependency-free Python reader and writer that
  round-trips projects byte for byte.

## Try it in five minutes (Dorico does not need to be running)

The file layer needs only Python 3.10 or newer: no Hammerspoon, no Remote Control, any operating system.
It never changes the project you give it.

![A range check in the terminal: a note below the flute's range is found, the phrase is moved an octave up into a new file, and the check passes](docs/demo.gif)

```sh
pipx install dorico-bridge
dorico-bridge info   MyProject.dorico          # bars, time signature, players, instrument ranges
dorico-bridge ranges MyProject.dorico          # notes out of range, grouped into phrases, with fixes
dorico-bridge lyrics MyProject.dorico hyphenation    # broken word division (add --language pl for Polish rules)
dorico-bridge layout MyProject.dorico list     # every layout: page size, bar numbers, page template set
```

For example, on a small test project from the specification:

```text
$ dorico-bridge notes F02-flute.dorico
Flute                    1:1      C5     dur 1
Flute                    1:2      D5     dur 1/2
Flute                    1:2.50   E5     dur 1/2
Flute                    1:3      F#5    dur 2
Flute                    2:1      G5     dur 4
$ dorico-bridge layout F08-chords.dorico list
Full score                     kFullScoreLayout  A4 594x841             bars kEverySystem   pageset.fullscore
Piano                          kPartLayout       A4 594x841             bars kEveryBar      pageset.part
```

On macOS the system `python3` may be older than 3.10; install a current Python from
[python.org](https://www.python.org/downloads/) or with Homebrew (`brew install python pipx`).

### What works where

| | macOS | Windows | Linux |
|---|---|---|---|
| File layer (read, check, edit copies) | yes | yes | yes |
| Remote Control API (commands, status) | yes | should work, not yet tested | (no Dorico) |
| Menus and dialogs, PDF export, transposition, learning | yes (Hammerspoon) | not yet: [help wanted](https://github.com/kamilbaranskicom/dorico-bridge/issues?q=is%3Aissue+is%3Aopen+label%3Awindows) | (no Dorico) |

Questions, ideas and "can it do X?" go to
[Discussions](https://github.com/kamilbaranskicom/dorico-bridge/discussions); bugs to
[Issues](https://github.com/kamilbaranskicom/dorico-bridge/issues).

## How it works

Three layers, from safest to most powerful:

1. **File layer** (Python only, any OS): reads and edits `.dorico` files directly, using the independent,
   unofficial description in [dorico-file-format](https://github.com/kamilbaranskicom/dorico-file-format).
   Dorico's project format is not a documented interchange format: Steinberg makes no promise that it stays
   the same, so any Dorico release may change it (MusicXML is the supported export). Edits always go to a new
   file; you open it in Dorico and check the result.
2. **Live layer**: drives a running Dorico through its Remote Control API (a local WebSocket, any OS) and,
   on macOS, through menus and dialogs with Hammerspoon. Every step is confirmed in Dorico's log.
3. **Learning**: when the bridge cannot do something, you show it once in Dorico; it records the commands
   and the file changes and drafts a new capability. Sharing what it learned is optional.

The same functions are available as a command line (`dorico-bridge ...`), a Python library and an MCP
server, so AI agents (Claude, other assistants, local models) can use them.

## What it can do

Start with `dorico-bridge find "what you want to do"` (MCP: `find`), in English or Polish. It answers with the
*verb* for the task and its two ways: **offline** (edit a copy of the file, Dorico not needed) and **live** (in a
running Dorico), each with its status and a ready command, which way to take for the project's state in Dorico
(`--state closed|open-saved|open-unsaved|user-working`), and how to check the result. It also searches recipes,
private plugins and, if you have one, an options atlas (a folder of measured Engraving/Layout/Notation option
effects: `atlas` in `~/.dorico-bridge/discover.json`; it is not published, so without it `find` simply has no options
section). [CAPABILITIES.md](CAPABILITIES.md) lists all verbs and
capabilities (generated by `dorico-bridge caps --markdown --scope public`). `dorico-bridge --help` lists every
command line command (`info`, `notes`, `markings`, `ranges`, `compare`, `check`, `dump`, `shift`, `velocity`,
`breaks`, `system-indent`, `chords`, `chords-erase-background`, `chords-simplify`, `lyrics`, `layout`, `options`,
`project-info`, `diff`, `anonymize`, `entities`, `apply`, `find`, `caps`, `discover`, `contribute`, `setup`,
`update`, `ready`, `private-terms`, `dorico`); `dorico-bridge <command> --help` shows its options.

**Plugins** add your own tools without publishing them: a Python file with `CAPABILITIES` and `VERBS` lists
(see `dorico_bridge/plugins.py`), enabled with `dorico-bridge caps --add-plugin PATH`. They appear in `find`,
`caps` and the MCP tools on your computer only (scope `private`).

`dorico-bridge caps` (CLI) or the `capabilities` MCP tool lists everything, with status and the Dorico
version it was tested in:

| Layer | Examples |
|---|---|
| **file** (no Dorico needed) | project summary; Layout Options (bar numbers, page size, ...) and Project Info, read and change; what headers print (tokens resolved); notes with displayed bar:beat; range check with ranked fixes (octave, swap within section, reassign); compare transpositions; system/frame breaks; rehearsal-mark suffixes; chord-symbol visibility; simplified chord symbols for chosen players; octave shifts; lyrics (compare voices, broken hyphenation, typos, syllables without a note, language-dependent division of sung words, fix/move/delete a syllable); tree dump and diff |
| **live** (Dorico running) | open / close / save / export PDF; any Dorico command; switch layout; drive any dialog by control id; Write › Transpose by interval; **transpose a whole project, verify every note and check ranges** in one call |
| **learn** | menu tree; dialog inspection (every control and option); recording what the user does (commands from Dorico's log); command names from the application files; tree diff of before/after files; guided learning sessions; notes; sharing what was learned as a pull request (optional) |

Status: `verified` (tested end to end), `implemented` (parts tested), `recipe` (done before by hand or by
project scripts, spec ids given, not yet a function), `learned` (discovered at run time).

## Example: the agent task "transpose down a minor third, check ranges, propose fixes"

```sh
dorico-bridge transpose-score Song.dorico m3 down --base ~/dorico-bridge-hs
```

1. copies `Song.dorico` to `Song_TR-m3.dorico` (the original is never touched);
2. opens the copy in Dorico and switches to the full score (projects can open in a part);
3. switches to Galley View, where every instrument has its own staff (Dorico does not edit condensed
   staves; `--editable condensing` switches condensing off instead), and back to Page View afterwards;
4. Write › Transpose, interval set through the dialog's "Calculate interval" fields;
5. saves (confirmed by `File.Save` in Dorico's log), reads the file and checks that every pitched note moved by exactly −3 semitones;
6. runs the range check: every note outside an instrument's range, grouped into phrases, with fixes.

Output: JSON report + text report, e.g.
`[ERROR] Bassoon 2 bars 42-50 in REF1: 9 note(s) out of range Bb1-A4 … Move Bassoon 2 bars 42-51 an octave up`.

## Plans: describe the result, let the bridge make it so (`apply`)

Instead of a list of steps, write what the project should look like. `apply` compares the plan with the file,
changes only what differs, saves the **next version** (`Song_k03.dorico` → `Song_k04.dorico`; the input is never
touched), reads that file back and reports what is still different. Running it again changes nothing.

```json
{
  "marks":    {"25": "VERSE 1", "41": "CHORUS 1"},
  "barlines": {"25": "double", "41": "thick", "88": "final"},
  "breaks":   {"Piano": [5, 9, 45], "Flute 1": {"system": [9], "frame": [61]}},
  "layout_options": {"*": {"barNumberLayoutOptions/barNumberFrequency": "kEveryBar"}},
  "page_size": {"Full score": "A3"},
  "project_info": {"title": "Song", "composer": "Me"},
  "chords": {"erase_background": true, "hide": ["Flute 1"]},
  "steps": [{"verb": "layout.page_turns", "note": "after the breaks"}]
}
```

```sh
dorico-bridge apply plan.json Song_k03.dorico --dry-run   # what would change
dorico-bridge apply plan.json Song_k03.dorico             # writes Song_k04.dorico and checks it
```

Every key is optional: `marks` (rehearsal marks, added if missing, and their suffixes), `barlines` (`double`,
`thick`, `final`, `start-repeat`, ... at the start of a displayed bar), `breaks` per layout, `layout_options` (`"*"`
= every layout), `options` (`engraving`, `notation`), `page_size`, `project_info`, `flow_info`, `chords`, and
`steps` (other verbs, listed with the command that runs them). The reference is the docstring of
`dorico_bridge/apply.py`; in MCP the tool is `apply_plan`. Chord settings are applied without a read-back yet.

**Does Dorico keep a file edit?** `roundtrip` answers that on a test file, never on your project:

```sh
dorico-bridge roundtrip data/plans/roundtrip-marks-barlines.json fixture.dorico --work /tmp/rt --base ~/dorico-bridge-hs
```

It applies the plan to a copy, opens and saves the copy in Dorico (macOS with Hammerspoon; no other project may be
open), reads the saved file back and lists what Dorico kept and what it dropped. A capability moves from
`implemented` to `verified` only after such a check. New rehearsal marks and barline types written offline passed
it (fixture F10, 11.12.2026: Dorico kept 2 marks and the double, thick and final barlines).

**Problem list.** What `apply` or `roundtrip` could not do goes to a problem list instead of being retried blindly:
`~/.dorico-bridge/problems.jsonl`, or `<share>/../problems/inbox/<host>.jsonl` when `share` (or `problems`) is set in
`~/.dorico-bridge/discover.json`. Each record says what failed, how to tell it is solved and what it needs (Dorico
or nothing). The bridge only records them; working through them (a test queue on a spare computer) is left to
your own tooling for now. Only the project's file name goes into a shared record, never its path.

## Layouts, headers and Project Info

```sh
dorico-bridge layout Song.dorico list                       # page size, bar numbers, page template set
dorico-bridge layout Song.dorico get "Violin I" barNumberLayoutOptions
dorico-bridge layout Song.dorico set kPartLayout barNumberLayoutOptions/barNumberFrequency kEveryBar --out Song_v2.dorico
dorico-bridge layout Song.dorico page-size "Full score" A3 --landscape --out Song_v2.dorico
dorico-bridge layout Song.dorico headers "Full score"       # text frames, tokens resolved from Project Info
dorico-bridge project-info Song.dorico --set "composer=..." --out Song_v2.dorico
dorico-bridge export-pdfs Song_v2.dorico ~/check --base ~/dorico-bridge-hs   # PDFs of a copy into ~/check
```

Any Layout Options value can be read and changed by its path (names as stored, close to the dialog's).
Tokens (`{@flowComposer@}`, `{@projectTitle@}`, `{@layoutName@}`, ...) are resolved the way Dorico does it
for Project Info, layout and player tokens; others (date and time, page count) are listed as unresolved.

## Lyrics

```sh
dorico-bridge lyrics Song.dorico compare --players Soprano,Alto,Tenor   # where voices that sing together differ
dorico-bridge lyrics Song.dorico orphans                # syllables that print but belong to no note
dorico-bridge lyrics Song.dorico move --event 32488 --to-next-note --out Song_v2.dorico
dorico-bridge lyrics Song.dorico delete --event 28297 --out Song_v2.dorico
dorico-bridge lyrics Song.dorico hyphenation --language pl --ignore excelsis
```

`hyphenation` always reports words whose syllable types are broken. With `--language` it also lists
divisions that are wrong in that language under any convention: in Polish (`pl`) a split letter pair
(*c-z*, *s-z*, *r-z*, *c-h*, *d-z* except after a prefix such as *od-*) or a part with no vowel. Sung text
often follows a stricter convention than dictionary hyphenation; in Polish choral practice, dividing after a
vowel (*prę-dko*, *wię-kszy*, where dictionaries also allow *pręd-ko*, *więk-szy*). `--strict` lists those
differences too, as suggestions. Change both syllables with `lyrics set`; skip words in another language
with `--ignore`. Rules live in `lyrics.HYPHENATION_RULES`: add a language there, with a test in `tests/`.

## Install

```sh
pipx install "dorico-bridge[mcp]"   # [mcp]: the MCP server for AI assistants; without it, the CLI and library only
# development version: git clone https://github.com/kamilbaranskicom/dorico-bridge && pip install -e ".[mcp]"
dorico-bridge setup --check     # what is ready and what is missing (changes nothing)
dorico-bridge setup             # folders, Hammerspoon hook on macOS (backup of init.lua), Dorico script file
dorico-bridge setup --mcp .     # also .mcp.json for MCP clients in this folder
```

Then, once: turn on Remote Control in Dorico's Preferences and click "Allow" when the bridge first connects;
on macOS install [Hammerspoon](https://www.hammerspoon.org/) and allow it Accessibility. The file layer
needs none of this.

**Updates:** `dorico-bridge update --check` lists new changes; `dorico-bridge update` installs them (a git
checkout is fast-forwarded, together with a dorico-file-format checkout next to it; a pip install is
upgraded). Nothing updates by itself. After an update that changes `hammerspoon/`, reload Hammerspoon (menu
*Reload Config*); a machine that runs queued jobs can instead write `<bridge folder>/_reload.req`, and the runner
reloads between jobs, never while one holds Dorico.

**Windows:** the file layer and the Remote Control API work; menus and dialogs (Hammerspoon on macOS) are
not available yet. The likely route is Windows UI Automation (e.g. pywinauto, or AutoHotkey). Help welcome.

### Manual setup (macOS)

**Live control** uses [Hammerspoon](https://www.hammerspoon.org/) on the Mac that runs Dorico:

1. Create a private bridge folder (e.g. `~/dorico-bridge-hs`). In `~/.hammerspoon/init.lua`:
   ```lua
   DORICO_BRIDGE_BASE = "/Users/you/dorico-bridge-hs"
   dofile("/path/to/dorico-bridge/hammerspoon/runner.lua")
   ```
   The runner executes every `jobs/*.lua` file once; **anyone who can write to that folder can run code
   on your Mac**, so keep it private.
2. A menu-bar icon shows what the bridge is doing: 🎼 waiting, 🎼● working in Dorico (hands off the
   keyboard and mouse), 🎼⏸ paused. Its menu pauses the bridge (queued work waits, nothing new is sent to
   Dorico) and chooses the screen on which the bridge places the Dorico windows it opens. It also has
   **Find a tool for a task…**: type what you want to do, and the `find` answer opens as a text file.
   The **Hammerspoon Console** logs what the bridge does in Dorico: every job (name, owner, result, time) and
   every call that drives Dorico (commands, Lua, menus, open/save/close, dialogs, layouts, PDF export).
   `DORICO_BRIDGE_QUIET = true` in `init.lua` turns that off. Test-queue entries (Ready for testing, Update &
   Continue, Cluster & Remote) appear only when `labpath` is set in `~/.dorico-bridge/discover.json`.
   `labpath` is an optional extension for computers that run an automated test queue (the maintainer's
   dorico-lab, not published). Without it none of the following happens. With it, Hammerspoon keeps that
   queue's dashboard process running, shows a "now testing" strip, and records **kinds and counts** of your own
   mouse and keyboard input (never which keys, never where) in `~/.dorico-bridge/user-input.json`, so a test
   step you disturbed is marked; `"user_input": false` in discover.json turns that recording off. A queue job
   must say what it tests before the bridge lets it reach Dorico: it writes `~/.dorico-bridge/now-testing.json`
   (`what`, `why`, `pid`), see `dorico_bridge/announce.py`.
3. In Dorico, run a small Lua file once with *Script › Run Script…*; the bridge then uses
   *Run Last Script* to execute commands (pass that file as `--dorico-script`).
4. Grant Hammerspoon Accessibility permission.

Dorico's Remote Control API is used for status, flows, layouts, the official command list (with parameter
names) and commands. It listens on 127.0.0.1 only, so the bridge runs its client on the Mac through
Hammerspoon (`dorico-bridge live remote getstatus`, MCP `dorico_remote`). Turn it on in Dorico's
Preferences and click "Allow" once; the session token is kept in `~/.dorico-bridge/session.json`.

## MCP server

```sh
DORICO_BRIDGE_HS_BASE=/path/to/bridge dorico-bridge-mcp     # or: python3 -m dorico_bridge.mcp_server
```

The server needs the `mcp` package (`pipx install "dorico-bridge[mcp]"`, or `pipx inject dorico-bridge mcp` for an existing installation). `dorico-bridge setup --mcp DIR` writes a
ready `.mcp.json`; other MCP clients (Claude Desktop, Gemini CLI, Cursor, ...) take the same `mcpServers`
entry in their own settings file, see [`.mcp.json.example`](.mcp.json.example).

Optional: `DORICO_BRIDGE_HS_MAC_BASE`, `DORICO_BRIDGE_HS_MODULE`, `DORICO_BRIDGE_DORICO_SCRIPT` (when the
agent runs in a VM that sees the folder under another path), `DORICO_BRIDGE_PATH_MAP=<local>=<mac>`,
`DORICO_BRIDGE_KNOWLEDGE` (knowledge folder, default `~/.dorico-bridge/knowledge`).

Tools: start with `find` (which tool, which way) and `apply_plan`; then `choose_way` and `capabilities`. The
others are file tools (`project_summary`, `list_notes`, `check_ranges`, `add_breaks`, `diff_projects`, ...), live
tools (`dorico_status`, `dorico_open`, `dorico_save`, `dorico_export_pdf`, `dorico_command`, `dorico_remote`, ...),
learning tools (`learn_begin`, `learn_end`, `find_commands`, `experiment_*`, ...), lyrics tools and Dorico
installation tools (`dorico_app_*`, see below). All of them, with their parameters:
[docs/mcp-tools.md](docs/mcp-tools.md) (generated by `python3 tools/mcp_tools_doc.py`).

## Using it with AI agents

Any MCP client can use the bridge (`dorico-bridge setup --mcp DIR` writes the configuration). Agent
instructions are in [AGENTS.md](AGENTS.md); step-by-step procedures in `.claude/skills/*/SKILL.md` are plain
Markdown. Without an MCP client, `examples/ollama_agent.py` lets a local model (Ollama) call the same tools;
qwen3:30b answered layout questions and changed a layout option correctly with all tools offered (46 at the time).

### Claude Code


Both repositories carry a `CLAUDE.md` (principles, map, common tasks) and project skills in
`.claude/skills/`: `dorico-task` (do a task safely and verify it), `learn-dorico-feature` (teach the
bridge something new) and `contribute` (share it as a pull request, optional); in dorico-file-format `add-format-property` and `check-dorico-version`. Copy
`.mcp.json.example` to `.mcp.json`, fill in your paths, and Claude Code gets the MCP tools in this folder.
A typical request: *"Teach the bridge to hide empty staves in the full score"* - Claude runs
`learn_begin`, asks you to do it once in Dorico, reads the finding, and turns it into a property, a
check and a capability.

## Learning something new

The bridge is built to be extended by the agent that uses it:

0. **Guided**: `dorico-bridge learn begin PROJECT NAME` → do the one thing in Dorico → `learn end NAME`
   writes `_learning/NAME/FINDING.md` (commands with parameters, tree diff, draft spec entry, checklist).
1. **Find the UI**: `find_menu("condens")`, `learn_dialog(["Library","Layout Options..."], "Layout Options")`.
2. **Find the command**: `record_start` → the user does it once by hand → `record_stop` gives the
   command with its parameters; `find_commands("Layout")` searches known names.
3. **Find the data**: save before and after, `diff_projects` shows the changed tree paths. Write the finding
   into dorico-file-format as a new property (status Hypothesis), with a check.
4. **Make it repeatable**: `dorico_dialog(...)` / `dorico_command(...)` for live steps, or a file edit;
   once it works, add a function and a catalog entry (status verified, Dorico version).

## Copying styles, playing techniques and instruments between projects

Library entities (paragraph and font styles, line styles, playing techniques, noteheads, instruments, ...) refer
to each other by id: a style inherits from a parent, an instrument has a name entity and playing techniques. To
reuse one in another project, copy it with everything it needs:

```sh
dorico-bridge entities list Song.dorico --user                         # user-made entities
dorico-bridge entities needs Song.dorico paragraph.user.1a2b...         # what it brings along
dorico-bridge entities copy Song.dorico Other.dorico Other-2.dorico paragraph.user.1a2b...
dorico-bridge entities check Other-2.dorico                             # references to missing entities
```

`copy` writes a new file (the destination is not changed), copies the entity into both `score.dtn` and
`scorelibrary.dtn` where the source has it, adds what the destination lacks (parents first), and adds the id to
lists that name it (an instrument in score orders). MCP: `entity_list`, `entity_copy`, `entity_check`.

## Let an AI agent map the format while your computer is free (discover)

Your own projects hold more of the file format than any public collection. `discover` lets an AI agent of
your choice look for new properties in them: the agent proposes one property at a time with a short Python
check, the bridge runs the check on all your projects plus the public fixtures, and the agent narrows the
statement until it holds or gives up. What holds on every file goes into a local report for you to review
(`report.md`, and `report.html` for any browser).

```sh
cp examples/agents.json ~/.dorico-bridge/agents.json      # keep the agents you use
dorico-bridge discover run --agent local-qwen --corpus ~/Documents/Dorico --until 07:00
dorico-bridge discover run --agent claude-code --corpus ~/Documents/Dorico --max-calls 30
```

- **From the menu bar** (macOS): 🎼 > Discover chooses the project folders and the stop time, starts a run
  with any of your agents, shows how it is going ("🔎" in the menu bar while it runs; during a sweep "🔎 123/652", and the menu lists
  the command being checked, the progress with the time left and the last results), stops it and opens the
  report. The report shows the same at its top while the run goes on. `dorico-bridge setup` (or `discover config`) records how the menu starts the bridge; elsewhere use
  `discover config` once and then `discover run`, `discover status`, `discover stop`.
- **Agents**: a model on your computer (Ollama, LM Studio, llama.cpp), any OpenAI-compatible API, or a
  command-line agent on the subscription you already have (Claude Code, Gemini CLI, Cursor). `--max-calls`,
  `--max-tries` and `--until` keep a subscription or an API bill under control; a file `STOP` in the output
  folder ends a run.
- **Your music stays yours.** Checks only read; the report and all results stay in `~/.dorico-bridge/discover/`.
  A local model sends nothing anywhere. A cloud agent sees short excerpts of the project trees (option values,
  ids, structure); Project Info, paths, the project's names, titles and lyric phrases and your
  `private-terms` are hidden from them, but other text in a project may remain, so prefer a local model for
  projects you may not show.
- **Checks cannot change anything.** A static guard allows only read-only code, the check runs in a separate
  process with restricted built-ins and, where the system offers one, in a sandbox without network or writes
  (macOS `sandbox-exec`, Linux bubblewrap; `dorico-bridge discover sandbox` says which).
- **Large or one-sided collections**: `--sample 300` checks what holds on a sample spread over the Dorico
  versions and folders instead of every file; a collection of revisions of one project makes weak evidence
  (properties of its template "hold"), so mix in projects from other sources. The agent is told what
  dorico-file-format's catalogue already lists and is sent less often to option tables, more often to the
  library, playback data, events and layouts.
- **Local models and memory** (macOS): when the system starts writing to swap, the run pauses and unloads the
  model; it loads it again when there is room.
- **From the report to the specification**: `dorico-bridge discover promote OUT N` drafts the SPEC.md entry
  (status `Observed`: a corpus is not an experiment) and the check for `experiments/run.py`, and scans the
  draft for your private terms. A person reviews it; a fixture makes it reproducible; `contribute` shares it.
- **Any MCP agent can do the same by hand**: `discover_prompt` gives the instructions and a focus area,
  `discover_check` runs a candidate check on your projects.

## Experiments in a running Dorico (discover live, macOS)

What a file *contains* can be observed; what Dorico *does* needs an experiment. `discover live` lets an AI agent
run experiments in Dorico on copies of the dorico-file-format fixtures, never on your projects:

- **command experiments**: open a copy, let Dorico save it, run commands (`Edit.SelectAll`,
  `Edit.CrossStaffBelow`, `NoteEdit.PitchUpOctave`, ...), save, and report which records changed;
- **edit experiments**: change the copy with a small `edit(d, lib)` function, open it in Dorico, and report the
  errors Dorico logged and what Dorico changed when it saved the file (did it keep the change?).

```sh
dorico-bridge discover live --agent local-qwen --question "Does Dorico renumber plugin rack slots?" --budget 4
dorico-bridge discover live --agent claude-code --until 07:00          # SPEC.md's open questions
dorico-bridge discover experiment command F09 Edit.SelectAll Edit.CrossStaffBelow   # one, by hand
```

The agent can look commands up (Dorico's own list of 1090), proposes one experiment at a time, reads the
changed records and concludes `confirmed`, `refuted` or `inconclusive`; the report keeps the evidence. Commands
for files, windows, the application, scripts and playback, and commands that open dialogs, are refused. Dorico
is reserved for each experiment, and a run waits while you have a project of your own open in Dorico (editing
commands bring Dorico to the front). Questions come from `--question`, `~/.dorico-bridge/questions.txt` and the
open questions of SPEC.md. MCP: `experiment_command`, `experiment_edit`, `experiment_commands`. Menu bar:
🎼 > Discover > Experiments in Dorico with agent.

**Stopping and interruptions**: 🎼 > Stop … (after the current step) finishes the step in progress; Stop … now,
Ctrl+C, `kill` or a crash end at once. Nothing finished is lost:
- each try of `discover run` is written when it ends (only the try in progress is lost);
- each experiment of `discover live` is written as soon as it is done (`steps.jsonl`). An interrupted question
  is recorded with its experiments, and the next run resumes it first and gives the agent those experiments;
  questions settled in any earlier run, or tried twice without result by the same agent, are not asked again
  (the log says how many at the start; a run out of questions says so);
- a bridge job that was running when Hammerspoon stopped is not run again after a reload: its caller gets
  `ERROR (interrupted)`, because part of it may have happened;
- experiments only use copies of fixtures, and edits never overwrite their input, so an interruption cannot
  damage a project. Copies older than 7 days are removed when a run starts.

**Dialogs while a copy opens**: Dorico sometimes asks something when it opens a file ("Activate playback?",
"created in an earlier version", "uses the factory playback template ..."). The bridge answers the dialogs it
knows (always keeping the project as it is; "Do not show this again" is never ticked). A dialog it does not know
ends the open within seconds with the dialog's text and buttons, instead of waiting. In `discover live` the agent
then chooses the button that changes the least, the answer is kept in `~/.dorico-bridge/dialogs.json` (with who
chose it; edit or delete entries there) and used by later experiments, and the agent is told what Dorico asked,
since that is Dorico's behaviour too. These learned answers are used only for experiment copies.

**Missing playback content (REVerence)**: if the VST Audio Engine cannot find the REVerence impulse responses, it
shows "Cannot locate Impulse Response File" (Cancel, Locate, sometimes Cancel All) while a project loads, and
loading waits for an answer. The bridge answers it with Cancel All, or Cancel where there is no Cancel All, so a
run is not held up; playback then has no reverb. By hand, click the same; do not click Locate (it opens a file
picker). The dialog comes back with every project until the content is found again: check that the Steinberg
content folders (on Windows `C:\ProgramData\Steinberg\Content`, often linked to a sample drive) point to the
real `.vstsound` files, not to an old folder of `.lnk` shortcuts, or reinstall the content with Steinberg
Download Assistant. `application.log` names what is missing (`Missing content: ...`). See KNOWLEDGE LIVE-47.

**Screen saver and lock screen**: Dorico does not open projects while macOS shows the screen saver or the lock
screen. A run then pauses ("waiting: the screen is locked ..." in the log, *paused* in the menu) and goes on when
you unlock the screen; an experiment that the lock interrupted is run again. To let a run go on while you are
away, turn on 🎼 > Discover > Keep the screen awake during experiments (or `discover config --keep-awake on`, or
`discover live --keep-awake on`): the run holds `caffeinate -d` until it ends, so no screen saver and no lock
start, and the computer stays **unlocked** while you are away. Use it only where that is safe.

**Crashes**: if Dorico quits while an experiment runs, the command is recorded as having crashed Dorico and is
not run again automatically. When Dorico starts again it offers its auto-saves; the bridge discards them only if
every auto-save is an experiment copy (`exp-…`), and otherwise stops and leaves the dialog to you. Dialogs about
auto-saves, recovering, discarding, deleting or overwriting are never answered by the bridge or an agent.

### Command sweep (discover sweep)

`discover live` asks open questions; `discover sweep` works through a **catalogue** of Dorico commands instead,
one experiment per command, and records what each one changes in the file. The catalogue says in which context
each command runs (fixture, Dorico mode, selection) and which commands are left out and why
(`dorico_bridge/data/sweep-edit.json`: the 244 editing commands of Dorico 6.2 that need no parameters and open no
dialog, on fixture F10; 85 others are listed as skipped with a reason). The sweep itself chooses nothing, so a
small local model is enough: it only describes each change in one to three sentences and flags what looks
surprising. A capable agent or a person then reviews the report and extends the catalogue (more contexts,
parameter values).

```sh
dorico-bridge discover sweep --agent local-qwen                    # the whole catalogue (resumes)
dorico-bridge discover sweep --agent local-qwen --only NoteEdit,EventEdit --max-commands 20
dorico-bridge discover describe --agent local-qwen                 # describe the changes afterwards (no Dorico)
```

**Fast by default.** One copy of the fixture stays open: each command runs after its context is prepared and
saved, Dorico saves again, and Edit.Undo puts the copy back (checked; if it is not back, the next command gets
a fresh copy). On the Mac that runs Dorico the bridge talks to the Remote Control API directly and reads
Dorico's log from the file, so one command takes about 12-20 s instead of about a minute (`--fresh-copies`: a
new copy for every command). The agent no longer describes each change during the run; `discover describe`
(menu: Describe sweep results with agent) does it later, without Dorico, so a local model and Dorico are not in
memory at the same time. The catalogue's second pass tries every command that changed nothing or did not run
in pass 1 in other contexts: top notes of chords, chord symbols, a dynamic created first, nothing selected,
Engrave mode.

A sweep resumes where the last one stopped (commands done in any earlier sweep are not run again), waits like
`discover live` (your own project open, locked screen, memory), and writes `sweep.jsonl`, `report.md` and
`report.html` (grouped by area; the same change on many objects is one line). Menu bar: 🎼 > Discover > Sweep
Dorico commands with agent. About one minute per command. The first full sweep (Dorico 6.2.40) is in
[`docs/commands-6.2.md`](docs/commands-6.2.md) (which commands need Write or Engrave mode: [`docs/command-modes-6.2.md`](docs/command-modes-6.2.md), `dorico_bridge.modes`): what each of the 244 commands wrote, generated from the results
with `dorico_bridge.sweep.commands_doc(["…/sweep.jsonl", …])`.

**Several computers**: give each the same `--share DIR` (e.g. a folder in iCloud Drive or Dropbox, or set it once
with `discover config --share DIR`). Each writes its experiments to its own subfolder there; a question that one
computer has confirmed or refuted is not asked again by another, and `discover report OUT --share DIR` shows
them all. Computers without Dorico can run `discover run` (file format properties) at the same time.

## Sharing what you taught the bridge (optional)

Whatever the bridge learns works on your computer at once; nothing is sent anywhere. If you want others to
have it too, open a pull request:

```sh
dorico-bridge contribute hide-empty-staves                 # checks only, shows what would be sent
dorico-bridge contribute hide-empty-staves --yes           # branch learn/hide-empty-staves, commit, push, PR
dorico-bridge contribute NAME --repo ../dorico-file-format # spec changes live in the other repository
```

Before anything is sent the changes must pass: the tests (`tests/`, and `experiments/run.py --fixtures`
in dorico-file-format), English-only messages and documentation, no Dorico projects except new fixtures,
no tokens, session files or personal paths, at most 3 MB per file and 10 MB in total. The title and the
description come from the session's FINDING.md (the score.dtn diff only with `--include-diff`, because it
can contain the music of the project you used). Without write access the bridge forks the repository
with the GitHub CLI (`gh auth login` once). Pull requests run the same checks on GitHub
(`.github/workflows/checks.yml`). Claude Code: skill `/contribute`.

## Contributing

The bridge and the format specification grow with every Dorico user who teaches them something. See
[CONTRIBUTING.md](CONTRIBUTING.md). In short: `learn begin` / `learn end`, turn the finding into a function
and a test, `dorico-bridge contribute NAME --yes`. Shared changes describe Dorico and its format, never
your music: `contribute` refuses titles, names, lyrics and projects (see `dorico-bridge private-terms`).

**No code needed** to help: run the bridge on your Dorico version and operating system and report what works,
or check the format specification on your version (dorico-file-format, `experiments/run.py`). Issues marked
[good first issue](https://github.com/kamilbaranskicom/dorico-bridge/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
and [help wanted](https://github.com/kamilbaranskicom/dorico-bridge/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22)
are good places to start; Windows support is the biggest open piece. Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## Several agents at once

One agent can review pull requests while another edits a score. Live work in Dorico is reserved by one agent
at a time; the file layer needs no reservation.

```sh
export DORICO_BRIDGE_AGENT="Gemini CLI"                          # who you are (MCP: also via the environment)
dorico-bridge live --base ~/dorico-bridge-hs reserve "fix notes in Song"
dorico-bridge live --base ~/dorico-bridge-hs lease               # who has reserved Dorico, for what
dorico-bridge live --base ~/dorico-bridge-hs finish              # save and close what you opened, release
```

Another agent then gets, at once and without queuing: *BUSY: Gemini CLI is working in Dorico (fix notes in
Song) since 20:50 CET; try again in about 110 s, or use the file tools meanwhile*. The reservation is renewed
by every live call and expires 2 minutes after the last one; multi-step workflows (PDF export, transposition,
learning sessions, fixtures) reserve by themselves. The Hammerspoon runner refuses other agents' jobs too, and
its menu shows who works on what and can release a forgotten reservation. MCP tools: `dorico_reserve`,
`dorico_status`, `dorico_finish`.

Jobs that never touch Dorico (reading files, git, a shell command) can pass a reservation:
`Hammerspoon.run(lua, dorico=False)` marks the job `-- dorico-bridge uses-dorico: no`, the runner runs it between
the reserving agent's jobs and shows 🎼○ meanwhile. Keep such jobs short: the runner does one job at a time.

## Updating Dorico

Sooner or later every computer gets a new Dorico. Tools that read its files and log can break on any release, and
an update can also fail the plain way (an installer that stops half way, settings migrated badly, the Remote
Control connection to allow again, a first-start dialog). `dorico-bridge dorico` (MCP: `dorico_app_*`) makes an
update a step you can undo:

```sh
dorico-bridge dorico status                        # versions, builds, running?, snapshots, last known good
dorico-bridge dorico snapshot                      # settings + a copy of the application (--no-app: settings only)
dorico-bridge dorico install ~/Downloads/Dorico_6.x_Installer.dmg --yes
dorico-bridge dorico verify --launch               # version, signature, settings; Dorico starts and answers
dorico-bridge dorico rollback --yes                # if anything is wrong: the snapshot comes back
```

- `install` refuses while Dorico runs (save and quit it yourself), makes a snapshot first unless there is one of
  the installed build from the last 24 hours, switches Ready for testing off, and opens Steinberg's installer,
  which asks for the administrator password itself. The bridge never downloads installers (Steinberg Download
  Assistant does, with your account) and never types or stores a password.
- `verify` compares with the snapshot and lists problems; with `--launch` Dorico must start and answer the Remote
  Control API (a new version may ask you to allow the connection again). A good result is remembered as
  *known good*.
- `rollback` puts the application copy and the settings back and moves the current ones aside
  (`~/.dorico-bridge/dorico-snapshots/<id>/replaced-<time>/`), never deleting them. If `/Applications` needs an
  administrator, it prints the exact command to run.
- Several computers: one at a time, a test computer first. After `verify --launch` there, run your own checks
  (whatever your scripts rely on: commands, the log, the file format) before the next computer.

## Safety rules (built in)

- File edits always write a new file; tools refuse `out_path == input`.
- Live workflows work on copies and refuse to run while another project is open (they never close the
  user's work).
- No free typing into Dorico: keystrokes in a score are shortcuts (space = play, letters = notes). The
  bridge types only into a dialog field after confirming the focus is there, and stops playback if an
  action started it.
- Every live step is checked against Dorico's `application.log`; results are checked by reading the saved file.
  Neither the log nor the file format is a stable interface of Dorico, so after a Dorico update the checks
  themselves are checked again (`dorico-bridge dorico verify`, see "Updating Dorico").

See [KNOWLEDGE.md](KNOWLEDGE.md) for what was learned about driving Dorico.

## Principles

The bridge observes and drives Dorico through what any user has: its files, its menus and dialogs (macOS
accessibility), its scripting and Remote Control features, its log, and text that ships in the
application files (it reads command names from them on the user's own Mac; the list stays local). It does
not decompile, disassemble, debug or patch Dorico; contributions must follow the same rule. The file-format side follows the principles of dorico-file-format.

## A note on file edits

Steinberg advises against changing Dorico projects with any software other than Dorico, and cannot support
projects that were changed that way ([Steinberg's reply on the forum](https://forums.steinberg.net/t/free-tools-to-check-and-script-dorico-projects-and-a-shared-map-of-the-file-format-help-wanted/1047863/3)).
We respect that. The checks only read a project. The file edits always write a new copy and never touch the
original: treat that copy as an experiment, open it in Dorico and check it before you rely on it. Where Dorico
can make a change itself, the live layer asks it to, through its own commands, menus and dialogs.

Not affiliated with Steinberg. Dorico is a trademark of Steinberg Media Technologies GmbH.
