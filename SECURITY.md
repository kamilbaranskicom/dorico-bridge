# Security

## What to keep in mind

- **The Hammerspoon runner executes every `jobs/*.lua` file in the bridge folder** on the Mac that runs
  Dorico. Anyone who can write to that folder can run code on that Mac. Keep the folder private: not in a
  shared or synced folder that others can write to.
- **Dorico's Remote Control session token** is stored in `~/.dorico-bridge/session.json`. Treat it like a
  password; `contribute` refuses to send it.
- **Code written by agents runs only in a sandbox.** `discover` checks and `experiment_edit` edits are Python
  written by an AI agent, and an agent can be steered by text inside the projects it reads. They run in the
  system's sandbox (macOS `sandbox-exec`, Linux bubblewrap): no network, no writes outside a temporary folder,
  reads only Python, dorico-bridge and the corpus. The static guard and the restricted built-ins only catch
  mistakes. Without a sandbox (Windows, Linux without bubblewrap) such code is not run; `DORICO_BRIDGE_UNSANDBOXED=1`
  overrides that, for code you wrote or checked yourself only. `dorico-bridge discover sandbox` shows what this
  computer has.
- **Input recording on test computers only.** With `labpath` set in `~/.dorico-bridge/discover.json` (a test
  queue runs on that Mac), the Hammerspoon runner records kinds and counts of mouse and keyboard events with the
  name of the process that sent them in `~/.dorico-bridge/user-input.json`, to mark test steps you disturbed. It
  never records which keys or where, and nothing leaves the computer. Without `labpath`, or with
  `"user_input": false`, it is off.
- **Updating Dorico** (`dorico-bridge dorico …`) copies the application and Dorico's settings before it installs
  anything, and installs only an installer file you name. On macOS the installer asks for an administrator
  password itself; the bridge never stores or types it.
- **Agents act with your permissions.** An AI assistant connected through the MCP server can open, edit and
  export projects. File edits always go to new files and live work happens on copies, but review what an
  agent proposes before you let it run long tasks unattended.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private reporting instead: **Security → Report a
vulnerability** on this repository. The maintainer aims to answer within a week. Fixes are released as a new
version and listed in CHANGELOG.md.
