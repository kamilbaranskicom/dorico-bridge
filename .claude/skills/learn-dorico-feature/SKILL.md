---
name: learn-dorico-feature
description: Teach dorico-bridge a Dorico feature it does not know yet (a command, dialog, or file change) by watching the user do it once, then turn the finding into a spec property, a check and a bridge capability.
---

# Learn a Dorico feature

Goal: from "I want the bridge to be able to X" to a tested capability, using only observation.

## 1. Check what is already known

- `python3 -m dorico_bridge.cli caps` — maybe it exists (status `recipe` means: known, not wrapped yet).
- `find_menu("<word>")`, `find_commands("<word>")` (MCP) or the knowledge folder: maybe the menu item,
  command or dialog is already recorded. Run `learn_command_names` once per Dorico version so command
  names are searchable (parameters still need the log).
- dorico-file-format/SPEC.md and KNOWLEDGE.md for related properties.

## 2. Pick a small project

Prefer a fixture from dorico-file-format/fixtures (small, public). Never the user's original: the session
copies the file anyway.

## 3. Watch the user do it once

```
dorico-bridge learn begin <project.dorico> <short-name> --base <bridge folder>
```
(MCP: `learn_begin`). Then ask the user to do exactly ONE thing in Dorico — the feature — and nothing else.
If the feature is in a dialog, first run `learn_dialog(menu, title)` so its controls are known.

```
dorico-bridge learn end <short-name> --describe "<what the user did>"
```
(MCP: `learn_end`). Read `_learning/<short-name>/FINDING.md`: commands Dorico logged (menu commands come
with parameters; dialog commands without — LIVE-2) and every changed path in the file.

## 4. Decide which layer can do it

- **Command** logged with parameters → it can be replayed with `dorico_command`. Try it on a copy, confirm
  in the log and in the saved file.
- **Dialog** → `dorico_dialog(menu, title, [[control_id, value], ...])` with ids from `learn_dialog`.
- **File change** small and self-contained (attribute values, new events like the ones in SPEC) → a file
  edit in `edit.py`, using the paths from the diff.

## 5. Record it, with evidence

- Format finding → new property in dorico-file-format/SPEC.md (status **Hypothesis**, Dorico version,
  verification method, fixture), plus a check in `experiments/run.py` (skill `add-format-property` there).
- Behaviour finding (something surprising about Dorico) → row in KNOWLEDGE.md (`LIVE-n`, Observed, with the
  Dorico version: the log and the file may change in any release).
- Repeat once on another file. Same result → Observed. Predict a change, make it with the tool, Dorico
  shows exactly that → Confirmed.

## 6. Make it a capability

Add a function (live.py / workflows.py / edit.py), expose it in both `cli.py` and `mcp_server.py`, and add
a catalog entry with status `implemented`; `verified` only after an end-to-end run, with the Dorico version.

## 7. Invite the user to share it

After `learn end`, and again once the capability or spec property works (and contains no private data),
end the reply with a short block of its own that the user cannot miss, for example:

> **Share this with other Dorico users?** `dorico-bridge contribute <name>` checks it and opens a pull
> request with <what would be shared>. Optional: it already works on your computer.

Once per finding, not in every reply. Do not send anything without their yes (skill `contribute`).

Rules: never decompile, disassemble, debug or patch Dorico; never type into a score window; one project
at a time; originals untouched.
