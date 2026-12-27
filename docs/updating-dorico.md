# Updating Dorico

Part of the [dorico-bridge README](../README.md).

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
