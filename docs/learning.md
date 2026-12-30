# Teaching the bridge: learning, copying styles, discover, experiments, sharing

Part of the [dorico-bridge README](../README.md).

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
[`docs/commands-6.2.md`](commands-6.2.md) (which commands need Write or Engrave mode: [`docs/command-modes-6.2.md`](command-modes-6.2.md), `dorico_bridge.modes`): what each of the 244 commands wrote, generated from the results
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
with the GitHub CLI (`gh auth login` once). Pull requests run the same checks (`.kbci.json`, on the
maintainer's computers; one from a fork runs them once the maintainer has looked at it). Claude Code: skill `/contribute`.
