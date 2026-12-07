# Changelog

All notable changes to dorico-bridge. Versions follow [Semantic Versioning](https://semver.org/); until 1.0
a minor version may change command-line options or MCP tool arguments.

## Unreleased

- `discover sweep`: runs a catalogue of Dorico commands mechanically, one experiment each, and records what each
  changes in the file (`sweep.jsonl`, grouped report that reloads while running); the agent only describes the
  changes. Shipped catalogue `data/sweep-edit.json` (244 editing commands on fixture F10, 85 skipped with a
  reason). Resumes; commands that crashed Dorico are not run again. Menu bar: Sweep Dorico commands with agent.
- Experiments: a crash of Dorico is detected; its auto-save dialog is answered only when every auto-save is an
  experiment copy. Dialogs about auto-saves, recovering, discarding, deleting or overwriting are left to the user,
  and an agent may never choose a destructive button. `command_experiment(..., setup=[...])` runs trusted setup
  commands (e.g. a mode switch) before the checked ones.
- discover live: the log says at the start how many questions will be asked and why the others are not
  (settled, or tried twice without result by *this* agent: another agent may still ask them); a run that runs
  out of questions says so ("no questions left: ...") in its log, status and a notification that stays, instead
  of an ordinary "done". The menu bar shows a notification that stays for every finished run.
- The live report shows the question being asked and its experiments so far; `report.html` reloads itself every
  15 s while the run goes on, keeping the reader's place or following the end.
- Opening a project: dialogs Dorico shows on the way are read (text and buttons). Known ones are answered as
  before; an unknown one ends the open within seconds with `ERROR dialog: {"text": ..., "buttons": [...]}`
  instead of a 3-minute wait for "could not open". `live.Hammerspoon.open(path, answers, launch)` takes extra
  answers. discover live: the agent chooses an answer for a new dialog once; it is kept in
  `~/.dorico-bridge/dialogs.json` for later experiments, and experiment results say which dialogs Dorico showed.
- discover live: the screen saver or the lock screen pauses a run (Dorico does not open projects then) instead of
  failing it; an experiment the lock interrupted runs again after the unlock. New setting `keep_awake` (menu
  "Keep the screen awake during experiments", `--keep-awake on|off`): on macOS the run holds `caffeinate -d`, so
  no screen saver or lock starts while it goes on (the computer stays unlocked).
- discover runs check before they start: the agent must answer a connection test, and for experiments Dorico is
  started if needed and its Remote Control API must answer (the list of commands is saved for later runs). A run
  that cannot work stops at once with the reason (state `failed` in `discover status` and the menu, `FAILED: ...`
  in the log, exit code 1) instead of going through every question; agent or Dorico failures during a run stop it
  and do not mark questions as tried; unexpected errors are logged with their traceback.
- Menu bar: everything a run prints goes to `~/.dorico-bridge/discover/menu-run.log`; a failed run shows a
  notification that stays, with an "Open log" button; the Discover menu shows "Last run FAILED: reason" and
  "Open the log".

- Interruptions: a bridge job that was running when Hammerspoon stopped is not run again after a reload (its
  caller gets `ERROR (interrupted)`); `discover live` writes every experiment as soon as it is done, records an
  interrupted question with its experiments and resumes it in the next run (questions settled or tried twice in
  any earlier run are skipped); `kill`/"Stop now" end runs like Ctrl+C, with records and status written;
  experiment copies older than 7 days are pruned; `discover status` works for live runs.

- Menu bar: while a discover run (file format or experiments in Dorico) is going on, the 🎼 menu itself shows
  "Stop … (after the current step)" and "Stop … now" (ends the process, unloads local models, releases Dorico
  if the run held it), and the Discover item says which run and its state. Experiments wait while the bridge is
  paused. **Reload Hammerspoon** after updating.

- **discover live**: an AI agent runs experiments in a running Dorico on copies of the fixtures: commands
  (selection + action, then a diff of what Dorico changed) and file edits (does Dorico keep them?). Questions from
  `--question`, a questions file and SPEC.md's open questions; results with evidence in a report; `--share DIR`
  for several computers. CLI `discover live | experiment`, MCP `experiment_command`, `experiment_edit`,
  `experiment_commands`; menu bar: Discover > Experiments in Dorico. **Reload Hammerspoon** after updating.

- discover: `--sample N` (and `discover config --sample`) checks survivors on files spread over Dorico versions
  and folders; the quick sample is spread the same way; the agent is told what the catalogue already lists and
  is sent less often to option tables.
- **entities**: list library entities, see what one needs, copy entities between projects with their parents,
  names, styles and playing techniques (and add them to score orders), and find references to missing
  user-made entities. CLI `dorico-bridge entities list|needs|copy|check`, MCP `entity_list`, `entity_copy`,
  `entity_check` (SPEC.md LIB-3, LIB-5, LIB-6).
- discover writes `report.html` next to `report.md`; the menu bar opens the HTML (a `.md` file may belong to
  any app, e.g. a notation program). `discover report OUT` regenerates both for earlier runs.
- **discover**: an AI agent (Ollama, an OpenAI-compatible API, or a command-line agent such as Claude Code,
  Gemini CLI or Cursor on your subscription) proposes properties of the file format; each check runs on your
  projects (read-only: static guard, restricted built-ins, sandbox where available) and the agent narrows it
  until it holds. Local report; `discover promote` drafts a SPEC.md entry and a run.py check. CLI
  `dorico-bridge discover run|check|prompt|report|promote|agents|sandbox`, MCP `discover_prompt`,
  `discover_check`, `examples/agents.json`. On macOS a local model pauses before it pushes other programs
  into swap. Menu bar (🎼 > Discover): project folders, stop time, start with an agent, progress, stop,
  report; `discover config | status | stop` for the same from the command line. **Reload Hammerspoon**
  after updating to get the new menu.
- README and `--help` of the file-edit commands: Steinberg does not support projects changed outside
  Dorico; an edited copy is an experiment to open and check in Dorico.
- Jobs without Dorico (`Hammerspoon.run(..., dorico=False)`) pass another agent's reservation; the runner
  shows 🎼○ while one runs. **Reload Hammerspoon** after updating to get the new runner.
- README: a short demo of the range check (`docs/demo.gif`, recorded on a copy of fixture F02).
- Published on PyPI: `pipx install dorico-bridge` (`[mcp]` for the MCP server); `dorico-bridge update`
  upgrades a package installation from PyPI.

## 0.3.1 (2026-12-04)

- README: who the bridge is for, a five-minute start without Dorico running, what works on which operating
  system, installing the MCP server (`pipx inject dorico-bridge mcp`, `dorico-bridge-mcp`).
- `setup --check` suggests the right command to add the `mcp` package (pipx or the exact Python in use).
- Tests also run on macOS and Windows; releases are built and published from version tags.
- SECURITY.md, CODE_OF_CONDUCT.md, CODEOWNERS, links to Discussions in the issue chooser.

## 0.3.0 (2026-12-03): first public release

- **File layer** (no Dorico needed): project summary, notes with displayed bar:beat, range check with ranked
  fixes, transposition comparison, Layout Options and Project Info (read and change), headers with tokens
  resolved, system and frame breaks, chord-symbol visibility, simplified and background-free chord symbols,
  octave shifts, note velocities, lyrics checks and edits (voices, hyphenation with Polish rules, orphans,
  typos, published reference), tree dump and diff.
- **Live layer** (macOS, Hammerspoon and Dorico's Remote Control API): open, close, save, PDF export of all
  layouts, any Dorico command, dialogs by control id, whole-project transposition with verification.
- **Learning**: menu tree, dialog inspection, recording commands from Dorico's log, guided learning sessions
  that write a FINDING.md, sharing as a pull request (`contribute`) with privacy and size checks.
- **Several agents at once**: reservations of Dorico (`reserve`, `lease`, `finish`; MCP `dorico_reserve`,
  `dorico_status`, `dorico_finish`).
- CLI, Python library and MCP server with the same capabilities; `setup` and `update` commands.
