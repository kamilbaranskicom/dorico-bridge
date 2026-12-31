# Changelog

All notable changes to dorico-bridge. Versions follow [Semantic Versioning](https://semver.org/); until 1.0
a minor version may change command-line options or MCP tool arguments.

## Unreleased

- `live_set_option` checks before it sends: the option's path (with close matches when it does not exist), the value
  against the option's type and enum names, and that `getoptions` lists anything for the layout or flow id. Dorico
  answers `kOK` to all of these when they are wrong (LIVE-86, LIVE-87, LIVE-93): `True` for a bool became false, `0.9`
  for a stave unit became 0 (it is now sent as `9/10`), a flow id that does not exist stopped Dorico behind a dialog.
  The answer has `applied` (does the option hold the value now), `sent` and `previousValue`; `ok` is true only when
  applied. An option that `getoptions` does not list is no longer set on a guess of its type.
- New page [docs/remote-control.md](docs/remote-control.md): the Remote Control API as Dorico 6.2.51 answers it
  (connecting, `Origin` and `Host`, every message and its reply, errors, `setoptions` and its selectors, what Dorico
  accepts without checking). Three rules for agents in AGENTS.md; a paragraph for client authors in docs/install.md.
- Remote Control API checked against Steinberg's documentation on Dorico 6.2.51 (KNOWLEDGE LIVE-85 to LIVE-92):
  `dorico verify --launch` asks `getappinfo` with `info=version` and gets the version (it got `kUnhandledMessage`);
  `get_library_entities` reads the list Dorico really sends (`libraryentities`).
- Remote Control API: `playbackconfigurationchanged`, the fourth notification Dorico pushes, is put aside like
  `optionschanged` and `librarychanged` and can no longer be taken for the reply to another request.
- Lab switch (`dorico-bridge lab on|off|status`, `~/.dorico-bridge/lab.json`, menu item "Lab" above Ready for
  testing, 🔕 in the menu bar while off): is this computer part of the test cluster now? Off (a concert, a
  rehearsal): Ready is off, the dashboard process ends and does not start, services that read lab.json stand
  still. Ready switched on switches the lab on. No file = on, except with `"allow_tests": false`.
- The "now testing" strip takes its ETA and queue numbers from the lab's plan when one is published next to the queue
  (`www/eta.json`, dorico-lab): the strip and the dashboard no longer show two different guesses.
- The menu greys out "Ready for testing" where discover.json says `"allow_tests": false` (the queue never ran there,
  but the menu showed the switch on). The share watchdog no longer takes another share of the same server
  (`/Volumes/Web`) for the test share mounted elsewhere.
- Shared-folder watchdog in the Hammerspoon runner (discover.json `share_url`): the server is checked with a TCP
  connection to its SMB port, never through the mount; mount when the lab is on, force-unmount a mount that stopped
  answering, unmount after about 45 s without the server; all in background tasks. The runner no longer reads the
  dashboard's request files on the share from its main thread while the share is not up (a dead SMB mount froze
  Hammerspoon, and once the whole computer). `ready.share_usable()` for other processes.
- `find` uses the synonyms of `data/synonyms.json` (Polish and English) for verbs, capabilities and findings too, not
  only for atlas options; identifiers in titles are split ("Edit.CalculateHarpPedal"), and a several-word synonym
  counts only by all its words. New synonym groups: note/nuta, harp/harfa, harp pedals, "łuk" for slur.
- New verbs `score.audit` (`dorico-bridge audit`, MCP `audit_score`) and `dorico.update` (`dorico-bridge dorico`,
  MCP `dorico_app_*`, capability `setup.dorico_app`): both existed but `find` did not know them.
- Fixed: "Missing Fonts" with a long list of fonts (79 rows, seen 31 December 2026) was never answered. The table stands
  before OK and Cancel, the search for the dialog's buttons ended inside it, the dialog counted as a progress window, and
  the open waited until the watchdogs quit Dorico and Hammerspoon. Rows of tables, outlines and lists are no longer
  walked when a dialog's buttons are looked for.
- Fixed: "This project uses a playback template that is not installed" stopped every job when Accessibility could not read the
  text of the dialog. It is now known by its buttons too, and answered as before (Continue: the project stays as it is).
  A work copy whose "Don't Save" cannot be read is closed with Save (into that copy), instead of blocking the queue.
  The same for "Missing Fonts": with an unreadable text Dorico's log tells that it is this question.
- Fixed: an experiment's copy (`exp-<date>-...`) could stand for half an hour at a "Save changes?" that Accessibility could not read, and
  exports waiting behind it failed. It is saved into its own file first and closes without a question; a close that stands is not
  clicked again (Dorico queued every click), and after about 45 s the caller is told.
- Fixed: closing a work copy while its options window was open crashed Dorico (6.2.40). The window is closed first.
- Fixed: after a crash, Dorico's offer to recover auto-saves stopped every export when the only auto-saves were the bridge's own
  `exp-*` copies. They are now discarded there too, as in experiments; anything else on the list is still left to you.
- Opening, exporting and closing a work copy in a job of a test queue go on behind your windows while you work in another
  app; only steps that need the mouse or the keys wait for you. When Dorico takes the front by itself (it does on opening
  and closing), your app gets it back at once.
- Ready for testing switched on starts the queue at once (2 s after the pointer stops; it used to take up to 35 s).
- A step is marked as disturbed by your mouse or keyboard only when it used them itself or when Dorico got the input.
- Fixed: a job of a test queue took the mouse out of the user's hand while Dorico was in front (the pointer was put back
  every second). It now makes no click, key, scroll or pointer move until your mouse and keys have been still for 20 s
  (`user_away_resume_seconds` in `config.json`), and says so in the menu bar (🎼💤).
- Ready for testing switched off ends the running job of a test queue at once (it used to finish its step, up to a minute);
  the job goes back to its queue and records nothing about the step it was in.
- Faster: opening, exporting and closing no longer wait in fixed steps. Dialogs are looked for every 0.2 s (was 1 s), a
  project counts as open when Dorico's log says it is ready, closing goes on when the window is gone, and a job starts
  within 0.2 s (was up to 1.3 s). `export-pdfs` says how long each step took (`seconds`).
- Fixed: Hammerspoon stood still for 20 s and more, once a minute, while the "now testing" strip read every job file of
  the test queue; a job that needs no time waited 23 s. The numbers are read by a process of their own now
  (`hammerspoon/now_stats.py`).
- `export-pdfs` to a mounted share writes to the Mac's own disk first and copies the finished PDFs.
- Fixed: `export-pdfs` of a big project reported a failure although every PDF was there, because Dorico was still busy
  when the copy was to be closed (Dorico 6.2.40, 48 layouts). It now waits until Dorico answers again.
- Extended `dorico-bridge markings` (and `list_markings`): now reads `CombinedDynamicDefinition` (`fp`, `ffp`),
  `ForceDynamicDefinition` (`sfz`, `sffz`, `rfz`, `fz`), linked dynamic flags (`DYN-3`), repeat markers,
  repeat endings and barlines (`REP-1`), fermatas/breath marks/caesuras (`PAUSE-1`), octave lines (`OTT-1`),
  playing techniques (`PT-1`), pedal lines (`PED-1`), and tuplets (`NOTE-4`).
- New `dorico-bridge audit PROJECT` (and MCP tool `audit_score`): read-only score consistency audit checking
  repeat jumps/markers, missing or unlinked dynamics, instrument ranges (annotated with active ottava lines),
  lyric issues, and dangling user library references. Tuned before merging (27.12.2026): one dynamics warning per
  instrument name (a player with dynamics on any of its instruments counts as covered); a user-library entity used
  directly (a layout's page set, a playback template) is a warning, ids named only inside other library definitions
  (kit maps, score orders) are one info line per kind; kit names with line breaks print on one line.
- `dorico-bridge dorico status|snapshot|install|verify|rollback` and MCP `dorico_app_*`: update Dorico without losing a
  working setup (a copy of the settings and the application first, Steinberg's installer, a check that Dorico starts
  and answers, and a way back). Never downloads installers, never handles the administrator password.
- Hammerspoon: the dashboard watcher is started without hanging Hammerspoon (the shell kept the read pipe open).
- Hammerspoon: input recording (kinds and counts of mouse/keyboard events, to mark disturbed test steps) runs only
  where a test queue runs (`labpath` in discover.json) and can be turned off with `"user_input": false`; the
  dashboard commands are not offered without dorico-lab.
- `docs/mcp-tools.md`: every MCP tool with its parameters, generated (`tools/mcp_tools_doc.py`) and checked by a test.
- README: the file format is an unofficial description of an undocumented format that may change in any release.
- Layout Options set live for a part went to the full score: the id was sent as `list: {int: N}`, which Dorico answers
  with kOK and applies to layout 0. It is sent as a plain id now, and several ids can be given (KNOWLEDGE LIVE-38).
- `options_api.trial_values` failed with a NameError (`SKIPPED_PATHS` was missing); `customPlayerOrder`, which crashes
  Dorico when set this way, is not tried.
- KNOWLEDGE: LIVE-30, LIVE-35 and LIVE-38 corrected; LIVE-54 to LIVE-74 from the live editing tests of 14-20 December 2026.
- The window "Override Flow Headings – <layout>" is no longer taken for an open project (KNOWLEDGE LIVE-53).
- Opening a project: the VST Audio Engine dialog "Cannot locate Impulse Response File" (REVerence impulse responses
  missing) is answered with Cancel All, or Cancel, instead of holding the open up; Locate is never pressed. README
  explains the dialog and how to make it go away (KNOWLEDGE LIVE-47).
- Security: candidate code from agents (`discover check`, `discover_check`, `experiment_edit`) could leave the
  restricted process (`operator.attrgetter("__globals__")` passed the static guard and reached `subprocess`).
  Now the sandbox is the boundary and is required: macOS `sandbox-exec` denies by default (reads only Python,
  this package and the corpus; writes only an edit's temporary folder; no network, no other programs or
  services), Linux bubblewrap hides the home folders, `/tmp`, `/run` and `/mnt`. Without a working sandbox
  (Windows, Linux without bubblewrap) candidate code is not run unless `DORICO_BRIDGE_UNSANDBOXED=1`.
  The guard also refuses reflection (frames, `mro`, class patterns, attribute access by name), and allowed
  modules are given as stand-ins without the modules they import (`fractions.sys`). `discover sandbox` says
  why there is no sandbox.
- Security: the bridge opened projects with `open -b … "PATH"`, so a project named `x $(…).dorico` ran the
  command in the parentheses. File names are now passed in single quotes (`DB.shq`); the runner's watcher start
  quotes the same way.

- `dorico_bridge.modes`: barlines (`NoteInput.CreateBarLine?Definition=start|end|single|double|tick|short`) work only in Write mode; in Engrave mode Dorico shows a message about adding bars and creates nothing (`dotted`, `startend` work in both; KNOWLEDGE LIVE-46). Rows not from the mode probe carry a `source`, marked in `docs/command-modes-6.2.md`.
- `find` knows more of what we already do: new verbs `bars.select`, `bars.delete`, `clef.set`, `mode.switch`,
  `view.galley_page`, `layout.system_width`, `project.open` / `close` / `save` / `status`, and a live way for
  `breaks.system` (select bar N, then `Edit.CreateSystemBreak`; KNOWLEDGE LIVE-43, LIVE-44, LIVE-45). `find` also
  lists matching findings from KNOWLEDGE.md, and query words the bridge knows nothing about ("the trumpet part")
  no longer hide a match ("transponuj partię trąbki" finds `transpose.score`). More Polish intents.
- Plugins: a plugin file called `dorico_bridge_plugin.py` is reported under the name of its folder
  (`plugin:<repository>`), so several repositories' plugins can be told apart in `caps` and `find`.
- `dorico_bridge.modes`: which Remote Control commands work only in Write or only in Engrave mode (`required_mode(cmd)`, `switch_command(cmd, current)`), measured on Dorico 6.2 (KNOWLEDGE LIVE-42); `docs/command-modes-6.2.md`, and a Mode column in `sweep.commands_doc`.
- Runner: you can step in while a job works. Bring another app to the front and the job waits (menu bar 🎼💤) before
  its next keystroke, click or activation of Dorico, so nothing is typed into your app; it goes on when Dorico is in
  front again or keyboard and mouse have been idle for `user_away_resume_seconds` (config.json, default 20), and then
  brings Dorico back itself. The answer's first line gets `[interrupted: <app> <s> s]`; `Hammerspoon.run` waits
  without a timeout meanwhile and counts these in `Hammerspoon.interruptions`, so a test can repeat the trial.
- Runner: the timer that starts a job is kept referenced, and a runner that is "busy" with no job for 15 s goes
  back to idle. An unreferenced timer could be garbage-collected before it fired: the job never started and the
  runner stayed busy for good, so every later job (and the test queue's checks) timed out.
- Runner: jobs run as coroutines. Every wait inside a job (`DB.sleep`, `hs.timer.usleep`, `hs.execute`) hands
  control back to Hammerspoon, so the menu bar (pause, release, Ready, Restart Dorico) answers while a job works;
  before, a long job or a hanging Dorico froze the menu until it ended.
- Accessibility calls wait at most 3 s (`DB.axTimeout`; macOS default 6 s per call), so a hanging Dorico no longer
  stalls Hammerspoon for minutes.
- Open projects are limited: `DB.open` and `DB.newProject` close the oldest work copies (exp-*, atlas/fixture copies,
  projects the bridge created from the Hub, config.json `disposable_patterns`) so that at most `max_open_projects`
  (config.json, default 2) are open. The user's projects are never closed.
- Guard on test computers (only while Ready for testing is on), every 20 s: a Dorico that does not answer for
  `hang_restart_seconds` (default 120) with only work copies open is quit and started again (with a project of the
  user's open it only warns); work copies over the limit are closed; with nothing running, leftover work copies are
  closed after `idle_close_seconds` (default 120). State in `out/_guard.json`, actions in `out/_guard.log`. The menu
  shows how many projects are open and has "Close test copies now" and "Restart Dorico now".
- `live guard`, `live tidy [KEEP]`, `live restart-dorico [force]` (Python: `Hammerspoon.guard()`, `tidy()`,
  `restart_dorico()`) for test schedulers: tidy before and after every test.

## 0.4.0 (2026-12-11)

One entry point for agents and people: `find` (which tool, offline or live), plans with `apply`, `roundtrip` checks
that Dorico keeps file edits, private plugins, a problem list, and a Hammerspoon Console that logs what the bridge
does in Dorico.

- Hammerspoon menu: test-queue and cluster entries only when `labpath` is set in discover.json; the dashboard link
  comes from `dashboard_url` (no address in the code); Reload Hammerspoon is in the main menu.
- CLI: the `atlas` and `dashboard` placeholders are gone from `--help` (they only pointed elsewhere).
- README: the options atlas is optional and not published; the problem list is only recorded by the bridge.
- Runner: while Ready for testing is on and no job runs, it answers Dorico's crash and start-up dialogs every 15 s
  ("Send Crash Reports": Don't Send; "An essential component used by Dorico for playback": OK; audio engine "taking
  longer": Continue to Wait). After a crash on 11.12.2026 they stopped the next queue job from opening its copy.
- `file.rehearsal.add` and `file.barlines.set` are `verified`: the first `roundtrip` (F10, test queue) showed Dorico
  keeps new rehearsal marks and double/thick/final barlines written offline after open + save.
- `roundtrip` works in a new subfolder of `--work` per run (a second run stopped on the first run's `_k01` copy).
- `roundtrip` waits (up to 90 s) while the Hammerspoon runner is busy instead of failing with TIMEOUT on its first
  call; this happened every time the job preempted another queue job.
- Opening a project answers "This project uses the factory playback template ..." (template not installed on
  this computer) with "Use Auto Playback Template"; it stopped the roundtrip job on a Mac without HSO.
- README: plans (`apply` and its JSON keys), `roundtrip`, the problem list, the Hammerspoon Console and
  "Find a tool for a task…", reloading after an update; MCP tools start with `find` and `apply_plan`.
- Hammerspoon: `axapp()` is nil while Dorico is not running (it raised, so `projects()` and `roundtrip` failed
  before Dorico was started).
- Runner keeps dorico-lab's `dashboard watch` running (checked every minute; started when missing, e.g. after a
  reboot or after it restarted itself with new code). `"watch": false` in discover.json turns this off.
- Runner: `<bridge folder>/_reload.req` (dorico-lab updater, dashboard "Update & Continue") reloads Hammerspoon,
  now only between jobs.
- Hammerspoon Console says what the bridge does in Dorico: every job (name, owner, result, time) and every call
  that drives Dorico (commands, Lua, menus, open/save/close, dialogs and their controls, layouts, PDF export).
  `DORICO_BRIDGE_QUIET = true` in init.lua turns it off. Missing JSON files (ready.json while Ready is off,
  queue-now.json, ...) are no longer read, so LuaSkin stops logging "Error reading JSON from file" every second.
- File edits: add rehearsal marks (`edit.add_rehearsal_mark`, MARK-1) and set barline types at bars
  (`edit.set_barline`: reuses the bar's division, or copies the element in force with a hidden time signature,
  BAR-1); readers `rehearsal_marks`, `barlines`. `apply` plans take `"marks"` (added if missing) and `"barlines"`.
- `roundtrip PLAN FIXTURE --work DIR` (`workflows.roundtrip`, `tools/roundtrip_job.py` for the test queue): apply a
  plan to a fixture copy, open and save it in Dorico, read it back; edits Dorico did not keep go to the problem list.
- Hammerspoon menu: "Find a tool for a task…" asks what to do and opens the `find` answer as a text file
  (`~/.dorico-bridge/find-last.txt`). Needs a Hammerspoon reload.
- `apply PLAN.json PROJECT` (MCP `apply_plan`): make a project match a plan (rehearsal-mark suffixes, system and
  frame breaks, layout/engraving/notation options, page size, Project Info, chord settings). Only what differs is
  changed, in the next `_kNN` version; that file is read back and items still different are reported as failed and
  written to the problem list (`problems.py`: `<share>/../problems/inbox/<host>.jsonl`). A second run changes
  nothing. Other verbs in `steps` are listed with how to run them.
- `find` (CLI and MCP): one search, in English or Polish, over verbs, capabilities, recipes, plugins and the
  options atlas. Verbs (`verbs.py`) name a task and its two ways, offline (file) and live (Dorico), with
  `choose_way` picking one for the project's state in Dorico (a file edit is never chosen while the project is
  open with unsaved work). Recipes are now capabilities (`recipe.<name>`). Plugins (`plugins.py`: plugin folders,
  discover.json `plugins`, entry point `dorico_bridge.capabilities`) add private capabilities and verbs; `caps
  --plugins`, `--add-plugin`, `--scope`, `--markdown`. `CAPABILITIES.md` is generated and checked by a test.
- Popovers: `apply_popover` replaces the text a popover already shows (Cmd+A, then typing; the chord popover on a
  chord showed "C" and "C7sus4" became "CC7sus4") and checks the field before Return; a Create* value Dorico does
  not take is answered kOK but leaves an empty popover open: it is now escaped and reported as `rejected`;
  `NoteInput.CreateBarLine` takes `Definition` (e.g. `||`), not `Value`.
- "Ready for testing": one switch per computer (`dorico-bridge ready on|off|status`, the Hammerspoon menu,
  `~/.dorico-bridge/ready.json`) that says whether a test queue may use Dorico there now; off when not set. The
  menu bar shows 🧪 while it is on, and the menu shows what a queue runs there (`queue-now.json`).
- Experiments close options windows a command opens (Engrave > Chord Symbol Options stayed open in front of the
  next tests): a dialog with no buttons found is looked at again after 1.5 s and closed if it is still there
  (Cancel, Close, the window's close button, else Escape), and `Lab.after_command(late=1.0)` looks once more for
  windows that open a moment after the command is in Dorico's log.
- The options atlas runners, the cluster dashboard and the Ollama jobs moved to a separate (private) package,
  dorico-lab; `dorico-bridge atlas` and `dorico-bridge dashboard` now say where they went. What stays: `select`,
  `setup_ops`, `popovers.apply_popover`, `properties_atlas.set_property`, `atlas_catalog`, `recipes`, the new
  `options_api` (Remote API option syntax, from the atlas) and `status` (a progress hook, silent by default).
- New `dorico-bridge atlas queue|run|status|stop`: every engraving, layout and notation option set to a few values
  through the Remote Control API (no dialogs), each result exported as a PDF of the current layout and every change
  undone. Several computers share one queue in a shared folder: each writes its own results, one walks from the end
  (`--from-end`), a lease covers the rest, and a stopped run goes on where it stopped. `--only` limits a run to
  options whose path contains a text.
- Remote Control API: `optionschanged` and `librarychanged` that Dorico pushes after a command are no longer taken
  for the reply to the next request.
- New `dorico-bridge options` (and MCP tools `search_options`, `get_options`, `set_project_option`,
  `search_dorico_ui`): read, search, and edit all five option domains (`engraving`, `layout`, `notation`,
  `playback`, `note-input`) in `score.dtn`, and look up UI strings / manual links from a local Dorico install.
- New `dorico-bridge discover dialogs`: inspects Dorico dialogs' accessibility controls (opened via Remote Control
  commands or menus) and, for safe editing dialogs, lets an agent propose settings to probe what writes to the
  file; supports `--share` per-host subfolders just like `discover sweep`.
- Sweep report: lines of a `sweep.jsonl` that are not a whole record (a torn line or NUL bytes in a file another
  computer is appending to on a network volume) are skipped instead of stopping the sweep with a JSON error.
- `--share`: every computer writes to its own subfolder, also when it describes results measured on another
  (`discover describe` on a second Mac appended to the first Mac's file before). A shared folder that is not
  there (a network volume not mounted) stops the run before it starts, instead of being created as an empty
  local folder.
- New `dorico-bridge markings PROJECT` (and the MCP tool `list_markings`): key signatures, tempos, dynamics, slurs
  and clefs of a flow; `notes --details` adds articulations and voice direction; `--flow N` for `info`, `notes`,
  `markings` and `ranges`. Dynamics read as Dorico writes them (family 0 = forte, 1 = piano; mezzo or a count).
- `discover check`: a corpus can be a list of files (`.txt`, paths relative to the list) or a manifest
  (`.jsonl` with `file`); folders and files starting with "." are skipped (macOS `._*` files on network
  volumes); `--jobs N` checks in N parallel processes (default 1).
- Sweep progress: the menu bar shows "🎼🔎 123/652" while a sweep runs; the Discover menu (and the icon's
  tooltip) shows the command being checked now, the progress with an estimate of the time left and the last
  results; the report shows the same at its top. `discover/current.json` gets the fields `now`, `progress`
  (`done`, `total`, `left_min`) and `recent`.
- Fix (sweep pass 2 results not reliable): commands sent back to back through the Remote Control API could
  be dropped (a filter after Edit.SelectAll) or, through a reply taken for the wrong request, sent twice
  (KNOWLEDGE LIVE-33). `RemoteControl.request` takes only a message "response" as a command's reply and
  `drain()`s what Dorico pushed before each request; new `Hammerspoon.run_each` sends commands one at a time,
  each confirmed in the log, never twice. The bench prepares contexts and runs commands with it; a context that
  does not apply gives the result "no context" (tried again next time) instead of a result about another
  context.
- Sweep: Dorico refusing to save (a dialog, another app in front after a pause) is retried with Dorico brought
  forward and, if it persists, waited for once more, instead of ending the run as a bug.
- KNOWLEDGE LIVE-32..36: commands that open a dialog without "…", Dorico's command queue behind a dialog,
  back-to-back commands, cost of the bridge's paths, navigation through the API, editing commands with another
  app in front.
- `discover sweep` is fast by default: one copy stays open and each command is undone (`experiments.Bench`;
  `--fresh-copies` for the old way), about 12-20 s per command instead of about a minute. Descriptions come
  later from `discover describe` (menu: Describe sweep results with agent); `--describe` keeps the old way.
  Catalogue pass 2: 652 tasks in new contexts (top notes, chord symbols, a created dynamic, nothing selected,
  Engrave mode) for the 164 commands that changed nothing or did not run. Contexts can create items first
  (`"creates": n` undo steps).
- On the Mac that runs Dorico, `live.Hammerspoon` uses the Remote Control API directly (one connection) and
  reads Dorico's log from the file instead of going through a Hammerspoon job each time
  (`DORICO_BRIDGE_DIRECT=0` turns this off).
- Fix: one command that failed through the Remote Control API switched the whole session to the Lua script
  path silently, where "done" could be reported for commands Dorico never logged; experiments now use only the
  Remote Control API, and a command Dorico refuses in its context (`kCommandNotAllowed`) counts as not run.
- `docs/commands-6.2.md`: what 244 editing commands of Dorico 6.2 write, from the first full `discover sweep`
  (fixture F10), generated by `sweep.commands_doc`; KNOWLEDGE LIVE-26..31 (a Remote Control command that
  crashes Dorico, the auto-save dialog after a crash, Run Last Script forgotten after a restart, keystrokes,
  `ChangeVoiceTo…` commands, saves after a no-op command).
- Experiments record how long Dorico took for each command (`ms`, from the log); the sweep keeps it and the
  catalogue shows it: a command that ran in a few ms and changed nothing probably acts on something else.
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
