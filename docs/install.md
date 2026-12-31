# Install and set up

Part of the [dorico-bridge README](../README.md).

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
   With `labpath` the menu also has **Lab** above Ready for testing: is this computer part of the test cluster now?
   Off (a concert, a rehearsal) nothing of the cluster runs there: Ready goes off, the dashboard process ends, and
   services that read `~/.dorico-bridge/lab.json` stand still (`dorico-bridge lab on|off|status`; no file = on,
   except with `"allow_tests": false`, a computer used for production). The menu bar shows 🔕 while it is off.
   `"share_url": "smb://user@server/share"` in discover.json adds a watchdog for the shared folder (the mount point
   is taken from `share`): a TCP connection to the server's SMB port tells whether the server is there without
   touching the mount (works over a VPN too); with the lab on it mounts the share when the server is there, it
   unmounts a mount that stopped answering and mounts it again, and it unmounts the share when the server has been
   gone for about 45 s, so nothing hangs on a dead SMB mount. Switching the lab off never unmounts a working share.
   Everything runs as background tasks, never on Hammerspoon's main thread; the state is in
   `~/.dorico-bridge/share-state.json` (`dorico_bridge.ready.share_usable()`).
3. In Dorico, run a small Lua file once with *Script › Run Script…*; the bridge then uses
   *Run Last Script* to execute commands (pass that file as `--dorico-script`).
4. Grant Hammerspoon Accessibility permission.

Dorico's Remote Control API is used for status, flows, layouts, options, the official command list (with
parameter names) and commands. It listens on 127.0.0.1 only, so the bridge runs its client on the Mac through
Hammerspoon (`dorico-bridge live remote getstatus`, MCP `dorico_remote`). Turn it on in Dorico's
Preferences and click "Allow" once; the session token is kept in `~/.dorico-bridge/session.json`.

If you write a client of your own: connect to `ws://127.0.0.1:4560`, not to `localhost` (Dorico accepts the
connection and then never answers), and send no `Origin` header. A web page served by a web server cannot
connect, also not from the same computer (Dorico refuses its origin); a page opened from a file can. The
details, every message and what Dorico accepts without checking are in
[remote-control.md](remote-control.md).
