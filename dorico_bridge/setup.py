"""
Set up and update dorico-bridge on this computer.

    dorico-bridge setup --check          # what is ready and what is missing; changes nothing
    dorico-bridge setup                  # create the folders, the Hammerspoon hook (macOS) and the Dorico script file
    dorico-bridge setup --mcp DIR        # also write DIR/.mcp.json for MCP clients (Claude Code and others)
    dorico-bridge update [--check]       # newer version (git checkout: pull; pip install: upgrade from PyPI)

Layers: the file layer needs only Python. Live control needs Dorico's Remote Control API (Preferences, any
platform); dialogs and menus additionally use Hammerspoon on macOS. On Windows only the Remote Control API
is used for now.
"""
import json
import os
import platform
import shutil
import subprocess
import sys

REPO_URL = "https://github.com/kamilbaranskicom/dorico-bridge"
HOME_DIR = os.path.expanduser("~/.dorico-bridge")
HS_DIR = os.path.join(HOME_DIR, "hs")
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(PKG_DIR)
HOOK_MARK = "-- dorico-bridge"


def _row(rows, ok, what, detail="", todo=""):
    rows.append({"ok": ok, "what": what, "detail": detail, "todo": "" if ok else todo})


def find_dorico():
    """[(app path, version)] of installed Dorico applications."""
    out = []
    if sys.platform == "darwin":
        for app in sorted(os.listdir("/Applications")) if os.path.isdir("/Applications") else []:
            if app.startswith("Dorico") and app.endswith(".app"):
                plist = os.path.join("/Applications", app, "Contents", "Info.plist")
                ver = ""
                try:
                    import plistlib
                    with open(plist, "rb") as f:
                        ver = plistlib.load(f).get("CFBundleShortVersionString", "")
                except Exception:  # noqa: BLE001
                    pass
                out.append((os.path.join("/Applications", app), ver))
    elif sys.platform.startswith("win"):
        root = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Steinberg")
        for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if d.lower().startswith("dorico"):
                out.append((os.path.join(root, d), ""))
    return out


def remote_control_ok(timeout=3):
    """True if Dorico's Remote Control API answers on this computer."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 4560), timeout=timeout):
            return True
    except OSError:
        return False


def _hook_text(hs_dir):
    runner = os.path.join(REPO_DIR, "hammerspoon", "runner.lua")
    return ('\n%s (added by `dorico-bridge setup`; remove these lines to uninstall)\n'
            'DORICO_BRIDGE_BASE = %s\ndofile(%s)\n' % (HOOK_MARK, json.dumps(hs_dir), json.dumps(runner)))


def setup(check=False, hs_dir=HS_DIR, mcp_dir=None):
    """Report (and unless check=True, fix) what dorico-bridge needs. Returns rows [{ok, what, detail, todo}]."""
    rows = []
    v = sys.version_info
    _row(rows, v >= (3, 10), "Python %d.%d" % v[:2], sys.executable, "" if v >= (3, 10) else "install Python 3.10 or newer")
    if not check:
        os.makedirs(os.path.join(HOME_DIR, "knowledge"), exist_ok=True)
        from .discover import save_config
        save_config({}, os.path.join(HOME_DIR, "discover.json"))   # how to start dorico-bridge (menu bar Discover)
    _row(rows, os.path.isdir(HOME_DIR), "bridge home", HOME_DIR, "run `dorico-bridge setup`")
    apps = find_dorico()
    _row(rows, bool(apps), "Dorico", ", ".join("%s %s" % (os.path.basename(a), ver) for a, ver in apps) or "not found",
         "" if apps else "install Dorico (Pro for page templates and some dialogs)")
    rc = remote_control_ok()
    _row(rows, rc, "Dorico Remote Control API", "127.0.0.1:4560" + ("" if rc else " not answering"),
         "" if rc else "start Dorico, turn on Remote Control in its Preferences, then click Allow when the bridge first connects")
    if sys.platform == "darwin":
        hsapp = os.path.isdir("/Applications/Hammerspoon.app")
        _row(rows, hsapp, "Hammerspoon (menus, dialogs)", "/Applications/Hammerspoon.app" if hsapp else "not installed",
             "" if hsapp else "brew install --cask hammerspoon (or hammerspoon.org), start it, allow Accessibility")
        init = os.path.expanduser("~/.hammerspoon/init.lua")
        text = open(init, encoding="utf-8").read() if os.path.exists(init) else ""
        own = [l.strip() for l in text.splitlines() if not l.strip().startswith("--")
               and any(k in l.lower() for k in ("dorico", "runner.lua", "bridge.lua"))]
        hooked = bool(own)
        custom = hooked and HOOK_MARK not in text
        if not hooked and not check and hsapp:
            for d in ("jobs", os.path.join("jobs", "done"), "out"):
                os.makedirs(os.path.join(hs_dir, d), exist_ok=True)
            os.makedirs(os.path.dirname(init), exist_ok=True)
            if text:
                shutil.copy2(init, init + ".before-dorico-bridge")
            with open(init, "a", encoding="utf-8") as f:
                f.write(_hook_text(hs_dir))
            hooked = True
            _row(rows, True, "Hammerspoon hook", "added to %s; reload Hammerspoon's config once" % init)
        else:
            _row(rows, hooked, "Hammerspoon hook", init + (": " + own[0][:80] if hooked else ""),
                 "" if hooked else "run `dorico-bridge setup` (adds 3 lines to init.lua, keeps a backup)")
        script = os.path.join(hs_dir, "dorico_command.lua")
        if custom:
            _row(rows, True, "Dorico script file", "set up by your own Hammerspoon hook (not changed)")
        elif not check and hooked and not os.path.exists(script):
            os.makedirs(hs_dir, exist_ok=True)
            with open(script, "w") as f:
                f.write("-- dorico-bridge writes Dorico commands here; Dorico runs it with Script > Run Last Script\n")
        if not custom:
            _row(rows, os.path.exists(script), "Dorico script file", script, "run `dorico-bridge setup`")
            if os.path.exists(script):
                rows[-1]["detail"] += " (once after each Dorico start: Script > Run Script... and choose it)"
    else:
        _row(rows, True, "menus and dialogs", "not available on %s yet (Remote Control API only)" % platform.system())
    try:
        import mcp  # noqa: F401
        has_mcp = True
    except ImportError:
        has_mcp = False
    _row(rows, has_mcp, "MCP server (for AI agents)", "python package mcp" + ("" if has_mcp else " missing"),
         "" if has_mcp else _mcp_install_hint())
    if mcp_dir:
        cfg = mcp_config(hs_dir)
        path = os.path.join(mcp_dir, ".mcp.json")
        if not check:
            with open(path, "w") as f:
                json.dump(cfg, f, indent=2)
        _row(rows, os.path.exists(path), "MCP config", path)
    src = "git checkout %s" % REPO_DIR if os.path.isdir(os.path.join(REPO_DIR, ".git")) else "installed package"
    _row(rows, True, "installed from", src)
    return rows


def _mcp_install_hint():
    """How to add the mcp package to the Python that runs the bridge (pipx keeps it in its own environment)."""
    if "pipx" in sys.prefix.replace("\\", "/").split("/"):
        return "pipx inject dorico-bridge mcp"
    return '"%s" -m pip install mcp' % sys.executable


def mcp_config(hs_dir=HS_DIR):
    """MCP client configuration (the common `mcpServers` format)."""
    env = {"DORICO_BRIDGE_HS_BASE": hs_dir} if sys.platform == "darwin" else {}
    env["DORICO_BRIDGE_REMOTE"] = "1"
    return {"mcpServers": {"dorico-bridge": {"command": sys.executable, "args": ["-m", "dorico_bridge.mcp_server"],
                                             "env": env}}}


def format_rows(rows):
    out = []
    for r in rows:
        out.append("%s %-30s %s" % ("OK  " if r["ok"] else "TODO", r["what"], r["detail"]))
        if r["todo"]:
            out.append("     -> " + r["todo"])
    return "\n".join(out)


# ---------------------------------------------------------------------- update

def _git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip())
    return r.stdout.strip()


def update(check=False):
    """Bring dorico-bridge (and a dorico-file-format checkout next to it) up to date. Returns report lines."""
    lines = []
    repos = [REPO_DIR, os.path.join(os.path.dirname(REPO_DIR), "dorico-file-format")]
    repos = [r for r in repos if os.path.isdir(os.path.join(r, ".git"))]
    if not repos:
        cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "dorico-bridge"]   # from PyPI
        if check:
            return ["installed as a package; `dorico-bridge update` runs: " + " ".join(cmd),
                    "(pipx users: pipx upgrade dorico-bridge)"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        return [(r.stdout + r.stderr).strip()[-1500:]]
    for repo in repos:
        name = os.path.basename(repo)
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        _git(repo, "fetch", "-q", "origin")
        upstream = "origin/" + ("main" if branch.startswith("learn/") else branch)
        behind = _git(repo, "log", "--oneline", "HEAD..%s" % upstream, check=False).splitlines()
        if not behind:
            lines.append("%s: up to date (%s)" % (name, branch))
            continue
        lines.append("%s: %d new change(s) on %s:" % (name, len(behind), upstream))
        lines += ["    " + l for l in behind[:20]]
        if check:
            continue
        if branch != upstream.split("/", 1)[1]:
            lines.append("    not updated: you are on branch %s (git switch %s first)" % (branch, upstream.split("/", 1)[1]))
            continue
        if _git(repo, "status", "--porcelain", "--untracked-files=no"):
            lines.append("    not updated: uncommitted changes (send them with `dorico-bridge contribute` or stash them)")
            continue
        _git(repo, "merge", "--ff-only", "-q", upstream)
        lines.append("    updated to %s" % _git(repo, "log", "--oneline", "-1"))
    if not check:
        lines.append("Hammerspoon loads the bridge fresh for every job; restart the MCP server to use the new version.")
    return lines
