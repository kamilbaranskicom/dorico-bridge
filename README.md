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
installation tools (`dorico_app_*`, [docs/updating-dorico.md](docs/updating-dorico.md)). All of them, with their parameters:
[docs/mcp-tools.md](docs/mcp-tools.md) (generated by `python3 tools/mcp_tools_doc.py`).

## Install

```sh
pipx install "dorico-bridge[mcp]"   # [mcp]: the MCP server for AI assistants; without it, the CLI and library only
dorico-bridge setup --check         # what is ready and what is missing (changes nothing)
dorico-bridge setup                 # folders, Hammerspoon hook on macOS (backup of init.lua), Dorico script file
```

Then, once: turn on Remote Control in Dorico's Preferences and click "Allow" when the bridge first connects; on
macOS install [Hammerspoon](https://www.hammerspoon.org/) and allow it Accessibility. The file layer needs none of
this. Updates of the bridge, Windows, the manual setup on macOS and the test-queue extension (`labpath`):
[docs/install.md](docs/install.md).

## More

| Topic | Where |
|---|---|
| Plans (`apply`): describe the result, the bridge makes it so; a worked agent example | [docs/plans.md](docs/plans.md) |
| Layouts, page headers, Project Info, lyrics | [docs/layouts-and-lyrics.md](docs/layouts-and-lyrics.md) |
| Install, updates, Windows, manual macOS setup, `labpath` | [docs/install.md](docs/install.md) |
| AI agents: MCP clients, Claude Code, Ollama, several agents at once | [docs/agents.md](docs/agents.md) |
| Teaching the bridge: learning, copying styles, `discover`, live experiments, sharing | [docs/learning.md](docs/learning.md) |
| Updating Dorico safely (`dorico-bridge dorico`) | [docs/updating-dorico.md](docs/updating-dorico.md) |
| Every MCP tool | [docs/mcp-tools.md](docs/mcp-tools.md) |
| Dorico's Remote Control API as Dorico answers it: connecting, every message, options, what it does not check | [docs/remote-control.md](docs/remote-control.md) |
| Every verb and capability | [CAPABILITIES.md](CAPABILITIES.md) |
| What was learned about driving Dorico | [KNOWLEDGE.md](KNOWLEDGE.md) |
| Instructions for agents | [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md) |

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

## Safety rules (built in)

- File edits always write a new file; tools refuse `out_path == input`.
- Live workflows work on copies and refuse to run while another project is open (they never close the
  user's work).
- No free typing into Dorico: keystrokes in a score are shortcuts (space = play, letters = notes). The
  bridge types only into a dialog field after confirming the focus is there, and stops playback if an
  action started it.
- Every live step is checked against Dorico's `application.log`; results are checked by reading the saved file.
  Neither the log nor the file format is a stable interface of Dorico, so after a Dorico update the checks
  themselves are checked again (`dorico-bridge dorico verify`, see [docs/updating-dorico.md](docs/updating-dorico.md)).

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
