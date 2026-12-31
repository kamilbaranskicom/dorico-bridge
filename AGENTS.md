# dorico-bridge: notes for AI agents

For any agent (Claude Code, Codex, Cursor, Gemini CLI, local models through an MCP client, ...).
Claude Code reads this file through CLAUDE.md.

Tools for reading, editing and driving Steinberg Dorico. The file format is specified in the sibling
repository **dorico-file-format** (SPEC.md, property ids such as `CUE-2`); Dorico's runtime behaviour is
in `KNOWLEDGE.md` (ids `LIVE-n`). Read both before changing anything that touches them.

## Principles (non-negotiable)

- Learn by observation: files Dorico saves, its UI (accessibility), its log, its scripting and Remote
  Control features, and text that ships in the application files (command names). Never decompile,
  disassemble, debug or patch Dorico; never commit bulk text extracted from it.
- Never modify a user's original project. File edits write a new file; live work happens on copies.
- One project open in Dorico at a time. Never close or save the user's own work; if another project is
  open, stop and ask.
- Do not type into Dorico unless focus is confirmed in a dialog field: in a score, keys are shortcuts
  (space = play). Use menu items, dialog controls (AXIdentifier) and commands.
- An action counts as done only when its command appears in Dorico's log, and a result only when the
  saved file shows it (see LIVE-15). Neither the log nor the file format is a stable interface of Dorico: name
  the Dorico version with every finding, and where the Remote Control API can read the result (`getoptions`,
  `getlayouts`, `getflows`, the `selectionchanged` notification), read it there as well.
- The Remote Control API answers `kOK` to almost anything, wrong ids, paths and values included
  ([docs/remote-control.md](docs/remote-control.md), LIVE-86, LIVE-87, LIVE-93). So: (1) flow and layout ids come
  only from `getflows` and `getlayouts` of the project open now, never from memory or a guess: an id that does not
  exist puts up a dialog behind which Dorico stops running commands while still answering `kOK`; (2) an option's
  path, type and enum names come from `getoptions`, and the value is written the way `currentValue` is written
  (`live_set_option` checks all of this and sends nothing when something is wrong; raw `setoptions` and
  `Set…Options` commands check nothing); (3) `kOK` is not "done": read the option back.
- Status words mean the same everywhere: Confirmed (controlled experiment), Observed, Hypothesis; plus
  verified / implemented / recipe / learned for capabilities (`dorico_bridge/catalog.py`).

## Map

| Path | What |
|---|---|
| `dorico_bridge/dtn.py` | binary tree reader/writer (library part of the spec's reference parser) |
| `dorico_bridge/model.py` | Project: players, instruments, bars with displayed labels, notes |
| `dorico_bridge/ranges.py` | range check and proposals |
| `dorico_bridge/edit.py` | file edits (breaks, chord-symbol visibility, octave shifts, ...) |
| `dorico_bridge/live.py` | Hammerspoon queue client, Remote Control API client, interval maths |
| `hammerspoon/doricobridge.lua` | runs inside Hammerspoon: menus, dialogs, layouts, save, transpose, log |
| `dorico_bridge/workflows.py` | multi-step operations (transpose_score, learn_begin/learn_end) |
| `dorico_bridge/catalog.py` | every capability with status, Dorico version, spec ids |
| `dorico_bridge/knowledge.py` | learned menus/commands/dialogs/notes (JSON, `~/.dorico-bridge/knowledge`) |
| `dorico_bridge/lyrics.py` | lyrics: read, compare, typos, orphans, move/delete, language rules (`HYPHENATION_RULES`) |
| `dorico_bridge/contribute.py` | checks before sharing; branch, commit, push (fork), pull request |
| `dorico_bridge/verbs.py`, `find.py` | verbs (one name per task, offline and live ways, check); `find` answers with them |
| `dorico_bridge/apply.py` | plans: bring a project to a described state, then check it |
| `dorico_bridge/options_api.py` | option values and SetOptions syntax through the Remote Control API; `check_value` before sending |
| `docs/remote-control.md` | the Remote Control API as Dorico answers it: connecting, every message, what it does not check |
| `dorico_bridge/experiments.py`, `discover.py` | live experiments (Observed -> Confirmed), agent-written checks in a sandbox |
| `dorico_bridge/announce.py`, `ready.py` | test-queue gate ("say what you test"), Ready for testing |
| `dorico_bridge/dorico_app.py` | updating Dorico: snapshot, install, verify, rollback |
| `hammerspoon/runner.lua` | the Hammerspoon side: job runner, menu bar, strips, watcher of a test queue |
| `dorico_bridge/mcp_server.py`, `cli.py` | the two front ends; keep them in step (`docs/mcp-tools.md` is generated) |
| `tests/` | unit tests without Dorico (`python3 -m unittest discover -s tests`) |

## Common tasks

- Any task on a project → first `python3 -m dorico_bridge.cli find "the task in words"` (MCP `find`). It
  returns the verb, its offline and live ways with status and a ready command, which way to take for the
  project's state, and how to check the result. Use what it finds before driving Dorico by keys or
  screenshots; if you still go down to clicking, say why. `CAPABILITIES.md` is the full list (regenerate with
  `caps --markdown --scope public` when you add a verb or capability; a test checks it).
- "What can the bridge do?" → `python3 -m dorico_bridge.cli caps` (add `--status recipe` for known but
  not yet wrapped abilities; `--plugins` for private plugins on this computer).
- Do something for the user → skill `dorico-task`.
- Teach the bridge a new Dorico feature → skill `learn-dorico-feature`.
- Share what was learned → skill `contribute`. After every `learn end`, and when a new capability or
  property works, invite the user visibly to share it (see Rules for changes); send only after their yes.
- After changing Lua: Hammerspoon loads `doricobridge.lua` fresh for every job; no reload needed. A change in
  `runner.lua` needs a reload (menu *Reload Config*, or `<bridge folder>/_reload.req` between jobs).
- A new Dorico version on a computer → `dorico-bridge dorico snapshot`, `install`, `verify --launch` (MCP
  `dorico_app_*`; install and rollback only after the user's yes), then `learn_command_names` and, in
  dorico-file-format, skill `check-dorico-version`. One computer at a time; on a failed check, `rollback`.
- Test file-layer changes on a copy, then open the result in Dorico and check `application.log` and a PDF.

## Procedures

Step-by-step procedures live in `.claude/skills/<name>/SKILL.md`. They are plain Markdown: agents without
skill support should read the matching file before such a task.

- `contribute`
- `dorico-task`
- `learn-dorico-feature`

## Rules for changes (agents and people)

- **Agent instructions** (AGENTS.md, CLAUDE.md, `.claude/skills/`, the principles) change only when the
  owner asks for it, in a pull request that says so in its title and changes no code. `dorico-bridge contribute`
  refuses them otherwise (`--agent-instructions` once the owner asked).
- **Invitations to share** must be seen: after a finding, end the reply with a short block of its own (a
  bold line or small heading) that says what would be shared, that sharing is optional, and how (`contribute`).
  Once per finding, not in every reply; nothing is sent without the user's yes.
- **Test queues** (computers with `labpath` in discover.json): a queue job must say what it tests before the
  bridge lets it reach Dorico (`announce.py`); never work around a refusal.
- **Tests that need fixtures** read them from a dorico-file-format checkout next to this one (the checks clone
  it: `.kbci.json`), so they run on every pull request; do not make them skip silently.
- **Sharing Dorico with other agents.** Several agents may work at once (one reviewing pull requests, another
  editing a score). Say who you are (`DORICO_BRIDGE_AGENT="<agent and model>"`) and reserve Dorico before live
  work (`dorico_reserve` / `dorico-bridge live reserve TASK`; multi-step workflows reserve by themselves). A
  BUSY answer names who works on what: wait the time it gives or do file-layer work meanwhile; never retry in
  a loop or work around it. When done, `dorico_finish` (saves and closes what you opened, releases). Leaving a
  project open is fine while you keep working on it; say so in the reservation's task, so others know.
- **Status follows the evidence.** Confirmed / verified only when Dorico shows, plays or exports exactly
  the predicted result. A file that opens without errors and keeps the values on saving is Observed /
  implemented. The entry says what was checked.
- **Name the agent.** Every change says who made it: `dorico-bridge contribute --made-with "<agent and model>"`
  (or "<name>, by hand"); commits made without `contribute` carry a `Co-Authored-By:` trailer.

## Privacy (non-negotiable)

Shared changes describe the format, never someone's music: no real titles, names, lyrics or passages, also
not as examples; no user projects (fixtures only, made from recipes and anonymized). `dorico-bridge
contribute` enforces this; do not work around it.
