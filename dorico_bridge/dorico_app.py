"""
Updating Dorico on a computer without losing a working setup: `dorico-bridge dorico ...`, MCP `dorico_app_*`.

    status                 installed Dorico versions, is Dorico running, snapshots, the last known good version
    snapshot [--no-app]    copy Dorico's settings (and the application) before anything changes
    install INSTALLER      snapshot if needed, Ready for testing off, run Steinberg's installer (.dmg/.pkg/.exe/.msi)
    verify [--launch]      what changed: version, signature, settings; with --launch: Dorico starts and answers
                           the Remote Control API; a good result is remembered as "known good"
    rollback [SNAPSHOT]    put the application and the settings of a snapshot back (the current ones are kept aside)

Without the installer window, by scripts only (macOS; 31.12.2026, Mac #2: 6.2.40 <-> 6.2.50 <-> 6.2.51):
    catalog                Steinberg's own list of Dorico installers (its downloads page): versions and addresses
    fetch VERSION          download that installer from download.steinberg.net
    unpack INSTALLER       take the application out of the installer into ~/.dorico-bridge/dorico-versions/<build>/
                           (nothing is installed; package and application must be signed and notarized by Steinberg)
    versions               the unpacked versions
    switch VERSION         make an unpacked version the installed one: the installed application is moved into the
                           version store, the wanted one copied to its place; older or newer alike
`install --click-through [--accept-licence]`: the bridge presses the buttons of the macOS Installer itself (Continue,
Install, Close, Keep; Agree only when told); the person gives the password or Touch ID. Mac #2, 31.12.2026: 6.2.40 ->
6.2.51 this way. NOT a way back: the installer of an older version leaves a newer application alone ("PackageKit:
Skipping component ... because the version 6.2.51 is already installed"), although it says it succeeded and the
package receipt then names the old version. Going back needs the newer application out of the applications folder
first (Finder, or an administrator), or the older version is started from the version store.
The installers of 6.2.40, 6.2.50 and 6.2.51 differ only in the application: fonts, font metadata, examples and VST
Sound content carry the same package versions, and the application unpacked from the 6.2.40 installer is identical,
file by file, to the one that installer had put into /Applications. So for such updates the exchange of the
application is the whole update. `unpack` says when an installer carries other components that differ from the
installed ones ("other_components_differ"): then the application alone is not the whole update, run `install`.

Why. A Dorico update can change what tools depend on but Dorico does not promise: the project file format,
application.log, command names and their parameters (Steinberg, 23.12.2026: neither the file nor the log is a
stable interface). It can also fail the plain way: an installer that stops half way, settings migrated badly,
the Remote Control connection to allow again, a first-start dialog. So an update is: snapshot -> install ->
verify -> (if anything is wrong) rollback, one computer at a time, a test computer first.

What it never does: download anything but Steinberg's own installer from download.steinberg.net (`fetch`, with an
explicit yes; content sold with an account stays with Steinberg Download Assistant), type or store an administrator password (the installer asks for it itself), quit a running Dorico
(unsaved work: you quit it), or touch projects. Fetch, install, switch and rollback need an explicit yes (`--yes`,
MCP `confirm=True`).

Where things are (overridable for tests): applications DORICO_BRIDGE_APPS_DIR (macOS /Applications, Windows
%ProgramFiles%\\Steinberg), settings DORICO_BRIDGE_DORICO_SETTINGS (os.pathsep-separated folders; default
macOS ~/Library/Application Support/Steinberg/Dorico <N> and ~/Library/Preferences/com.steinberg.dorico*,
Windows %APPDATA%\\Steinberg\\Dorico <N>), snapshots ~/.dorico-bridge/dorico-snapshots/, history
~/.dorico-bridge/dorico-app.json.
"""
import glob
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import time

from . import ready as R

BASE = R.BASE
SNAPSHOTS = os.path.join(BASE, "dorico-snapshots")
STATE = os.path.join(BASE, "dorico-app.json")
MAC = sys.platform == "darwin"
WIN = sys.platform.startswith("win")


FREE_MARGIN = 2e9          # bytes left free on the disk after a copy of the application


class AppError(RuntimeError):
    """A step that must not go on (Dorico running, no installer, no snapshot, no confirmation)."""


# ------------------------------------------------------------------ where

def apps_dir():
    if os.environ.get("DORICO_BRIDGE_APPS_DIR"):
        return os.environ["DORICO_BRIDGE_APPS_DIR"]
    if WIN:
        return os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Steinberg")
    return "/Applications"


def settings_dirs():
    if os.environ.get("DORICO_BRIDGE_DORICO_SETTINGS") is not None:
        return [p for p in os.environ["DORICO_BRIDGE_DORICO_SETTINGS"].split(os.pathsep) if p]
    if WIN:
        return sorted(glob.glob(os.path.join(os.environ.get("APPDATA", ""), "Steinberg", "Dorico *")))
    home = os.path.expanduser("~")
    return sorted(glob.glob(os.path.join(home, "Library", "Application Support", "Steinberg", "Dorico *")) +
                  glob.glob(os.path.join(home, "Library", "Preferences", "com.steinberg.dorico*")))


def _settings_files(dirs):
    """Settings worth keeping: everything except logs, crash reports, autosaves, caches and temporary files."""
    skip = re.compile(r"(?i)(^|[\\/])(autosave|crash|logs?|cache[s]?|temp|tmp)([\\/]|$)|\.log(\.\d+)?$|\.tmp$")
    out = []
    for d in dirs:
        if os.path.isfile(d):
            out.append(d)
            continue
        for root, subdirs, files in os.walk(d):
            subdirs[:] = [s for s in subdirs if not skip.search(s + os.sep)]
            rel = os.path.relpath(root, d)          # judge only the part inside the settings folder
            out += [os.path.join(root, f) for f in files
                    if not skip.search(os.path.normpath(os.path.join(rel, f)))]
    return sorted(out)


# ------------------------------------------------------------------ what is installed

def _mac_app(path):
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            p = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return {"name": os.path.basename(path), "path": path, "version": p.get("CFBundleShortVersionString"),
            "build": p.get("CFBundleVersion"), "bundle_id": p.get("CFBundleIdentifier")}


def _win_app(path):
    ver = None
    try:
        ps = "(Get-Item -LiteralPath '%s').VersionInfo.ProductVersion" % path.replace("'", "''")
        ver = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=30).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    return {"name": os.path.basename(os.path.dirname(path)), "path": path, "version": ver, "build": ver}


def installations():
    """Installed Dorico applications, newest name first: [{"name", "path", "version", "build"}]."""
    found = []
    if WIN:
        for exe in glob.glob(os.path.join(apps_dir(), "Dorico*", "Dorico*.exe")):
            found.append(_win_app(exe))
    else:
        for app in glob.glob(os.path.join(apps_dir(), "Dorico*.app")):
            a = _mac_app(app)
            if a:
                found.append(a)
    return sorted(found, key=lambda a: a["name"], reverse=True)


def running():
    """Process ids of a running Dorico (not its audio engine)."""
    try:
        if WIN:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=30).stdout
            return [int(m.group(2)) for m in re.finditer(r'"(Dorico\d*\.exe)","(\d+)"', out)]
        out = subprocess.run(["/usr/bin/pgrep", "-f", r"/Dorico[^/]*\.app/Contents/MacOS/Dorico"], capture_output=True,
                             text=True, timeout=30).stdout
        return [int(x) for x in out.split()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


# ------------------------------------------------------------------ history

def _state():
    try:
        with open(STATE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(d):
    os.makedirs(BASE, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def _event(kind, **info):
    d = _state()
    d.setdefault("events", []).append(dict(info, kind=kind, time=time.strftime("%Y-%m-%d %H:%M:%S")))
    d["events"] = d["events"][-100:]
    _save_state(d)
    return d


def snapshots():
    """Snapshots, newest first: [{"id", "path", "versions", "time", "app"}]."""
    out = []
    for m in glob.glob(os.path.join(SNAPSHOTS, "*", "manifest.json")):
        try:
            with open(m, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        d["path"] = os.path.dirname(m)
        out.append(d)
    return sorted(out, key=lambda d: d.get("id", ""), reverse=True)


def status():
    st = _state()
    return {"platform": platform.platform(), "installed": installations(), "running": running(),
            "settings": settings_dirs(), "snapshots": [{k: s.get(k) for k in ("id", "time", "versions", "app")}
                                                       for s in snapshots()][:10],
            "known_good": st.get("known_good"), "last": (st.get("events") or [None])[-1],
            "ready": R.state()}


# ------------------------------------------------------------------ snapshot

def _version_tag(apps):
    return "+".join((a.get("version") or "unknown") for a in apps) or "none"


def snapshot(with_app=True, note=""):
    """Copy Dorico's settings (tar.gz with a file list and checksums) and, by default, the application itself."""
    apps = installations()
    sid = time.strftime("%Y%m%d-%H%M%S") + "-" + re.sub(r"[^0-9A-Za-z.+_-]", "_", _version_tag(apps))
    path = os.path.join(SNAPSHOTS, sid)
    os.makedirs(SNAPSHOTS, exist_ok=True)
    srcs = [a["path"] if not WIN else os.path.dirname(a["path"]) for a in apps] if with_app else []
    need = sum(_size(p) for p in srcs)
    free = shutil.disk_usage(SNAPSHOTS).free
    if srcs and free < need * 1.2 + FREE_MARGIN:     # checked before anything is written
        raise AppError("not enough free space to copy the application: %.1f GB needed, %.1f GB free "
                       "(use --no-app to keep only the settings)" % ((need * 1.2 + FREE_MARGIN) / 1e9, free / 1e9))
    os.makedirs(path, exist_ok=False)
    dirs = settings_dirs()
    files = _settings_files(dirs)
    sums, arcs = {}, {}
    with tarfile.open(os.path.join(path, "settings.tar.gz"), "w:gz") as tar:
        for i, f in enumerate(files):
            try:
                with open(f, "rb") as fh:
                    sums[f] = hashlib.sha256(fh.read()).hexdigest()
                arcs[f] = "settings/%05d-%s" % (i, os.path.basename(f))   # the real path is in the manifest
                tar.add(f, arcname=arcs[f], recursive=False)
            except OSError:
                sums.pop(f, None)
                arcs.pop(f, None)
    copied = []
    for a, src in zip(apps, srcs):
        dst = os.path.join(path, "app", os.path.basename(src))
        _copy_tree(src, dst)
        copied.append({"name": a["name"], "from": src, "copy": dst})
    manifest = {"id": sid, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "versions": apps, "note": note,
                "settings_dirs": dirs, "files": sums, "archive": arcs, "app": copied}
    with open(os.path.join(path, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    _event("snapshot", id=sid, versions=[a.get("version") for a in apps], app=bool(copied), files=len(sums))
    manifest["path"] = path
    return manifest


def _size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _copy_tree(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if MAC and os.path.exists("/usr/bin/ditto"):
        # ditto keeps the code signature, extended attributes and symlinks of an app bundle
        subprocess.run(["/usr/bin/ditto", src, dst], check=True)
    else:
        shutil.copytree(src, dst, symlinks=True)


# ------------------------------------------------------------------ install

def _recent_snapshot(apps, hours=24):
    want = [a.get("build") for a in apps]
    for s in snapshots():
        if [a.get("build") for a in s.get("versions") or []] == want and s.get("app"):
            t = time.mktime(time.strptime(s["time"], "%Y-%m-%d %H:%M:%S"))
            if time.time() - t < hours * 3600:
                return s
    return None


def install(installer, confirm=False, with_app=True, wait=True, ready_off=True, click_through=None, accept_license=False,
            log=None):
    """Run Steinberg's installer for a Dorico update. Refuses while Dorico runs; makes a snapshot first unless one
    of the installed version (with the application) is less than a day old; switches Ready for testing off so a
    test queue does not start Dorico half way; remembers what was installed before for verify."""
    if not confirm:
        raise AppError("install needs an explicit yes (--yes / confirm=True): it changes the installed Dorico")
    installer = os.path.abspath(os.path.expanduser(installer))
    if not os.path.isfile(installer):
        raise AppError("no installer file: %s (download it with Steinberg Download Assistant)" % installer)
    ext = os.path.splitext(installer)[1].lower()
    if (MAC and ext not in (".dmg", ".pkg")) or (WIN and ext not in (".exe", ".msi")):
        raise AppError("not an installer this system runs: %s" % os.path.basename(installer))
    pids = running()
    if pids:
        raise AppError("Dorico is running (pid %s): save your work and quit Dorico first; the bridge never quits it"
                       % ", ".join(map(str, pids)))
    before = installations()
    snap = _recent_snapshot(before) or snapshot(with_app=with_app, note="before installing %s"
                                                  % os.path.basename(installer))
    was_ready = R.state().get("ready")
    if ready_off:               # False inside a job of the test queue (not resumable): see switch
        R.set_ready(False, by="dorico update")
    _event("install", installer=installer, before=before, snapshot=snap["id"], ready_before=was_ready)
    # click_through: a dorico_bridge.live.Hammerspoon; the bridge then presses the Installer's buttons itself (macOS)
    drive = {}
    code = _run_installer(installer, ext, wait, (lambda: drive.update(drive_installer(click_through, accept_license, log=log)))
                          if click_through is not None and MAC else None)
    _event("installer finished", code=code, pressed=drive.get("pressed"), finished=drive.get("finished"))
    return {"installer": installer, "before": before, "snapshot": snap["id"], "exit": code, "clicked": drive or None,
            "ready_was": was_ready,
            "next": "dorico-bridge dorico verify --launch (then ready on, if it was on)"}


def _run_installer(installer, ext, wait, drive=None):
    """drive: called once the Installer is open; it clicks through and returns when the Installer is gone."""
    if WIN:
        argv = ["msiexec", "/i", installer] if ext == ".msi" else [installer]
        return subprocess.run(argv).returncode if wait else subprocess.Popen(argv).pid and 0

    def show(pkg):
        if not drive:
            # the macOS Installer asks for the administrator password itself; -W waits until it is closed
            return subprocess.run(["/usr/bin/open", "-W", "-a", "Installer", pkg]).returncode
        code = subprocess.run(["/usr/bin/open", "-a", "Installer", pkg]).returncode
        time.sleep(4)
        drive()
        return code
    if ext == ".pkg":
        return show(installer)
    mount = subprocess.run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-plist", installer],
                           capture_output=True, check=True).stdout
    points = [e.get("mount-point") for e in plistlib.loads(mount).get("system-entities", []) if e.get("mount-point")]
    try:
        pkgs = [p for m in points for p in glob.glob(os.path.join(m, "*.pkg")) + glob.glob(os.path.join(m, "*", "*.pkg"))]
        if not pkgs:
            raise AppError("no .pkg inside %s" % os.path.basename(installer))
        return show(pkgs[0])
    finally:
        for m in points:
            subprocess.run(["/usr/bin/hdiutil", "detach", m, "-quiet"])


# ------------------------------------------------------------------ the macOS Installer clicked through by the bridge

# Titles of the Installer's buttons, as macOS words them (English, Polish, German, French, Spanish, Italian).
INSTALLER_BUTTONS = {
    "agree": ["Agree", "Akceptuję", "Akzeptieren", "Accepter", "Acepto", "Accetta"],
    "keep": ["Keep", "Pozostaw", "Zachowaj", "Behalten", "Conserver", "Conservar", "Conserva"],   # "Pozostaw": macOS 26, Polish
    "install": ["Install", "Instaluj", "Zainstaluj", "Installieren", "Installer", "Instalar", "Installa"],
    "next": ["Continue", "Dalej", "Fortfahren", "Continuer", "Continuar", "Continua"],
    "close": ["Close", "Zamknij", "Schließen", "Fermer", "Cerrar", "Chiudi"],
}
_INSTALLER_STEP = """
local ax = require("hs.axuielement")
local app = hs.application.get("com.apple.installer")
if not app then return hs.json.encode({gone = true}) end
local found, titles = {}, {}
local function walk(e, d)
  if d > 14 then return end
  if e:attributeValue("AXRole") == "AXButton" then
    local t = e:attributeValue("AXTitle")
    if type(t) == "string" and t ~= "" then
      found[#found + 1] = {t = t, e = e, on = e:attributeValue("AXEnabled") ~= false}
      titles[#titles + 1] = t .. (found[#found].on and "" or " (off)")
    end
  end
  for _, c in ipairs(e:attributeValue("AXChildren") or {}) do walk(c, d + 1) end
end
walk(ax.applicationElement(app), 0)
local order = %s
for _, step in ipairs(order) do
  for _, b in ipairs(found) do
    if b.on then
      for _, name in ipairs(step.names) do
        if b.t == name and step.wait then
          return hs.json.encode({pressed = "", waiting = step.kind, buttons = titles})
        end
        if b.t == name then
          b.e:performAction("AXPress")
          return hs.json.encode({pressed = step.kind, title = b.t, buttons = titles})
        end
      end
    end
  end
end
return hs.json.encode({pressed = "", buttons = titles})
"""


def drive_installer(hs, accept_license=False, timeout=1200, log=None):
    """Click through the macOS Installer that is open (a package of Steinberg's): Continue, Install, Close, and Keep
    when it asks about moving the installer to the Trash. Agree (the licence agreement) is pressed only with
    accept_license=True: that is the user's decision, given for this installer. The password or Touch ID is asked by
    macOS and given by the person at the computer; the bridge waits. hs: dorico_bridge.live.Hammerspoon.
    Returns {"pressed": [...], "finished": the Installer is gone, "waited_s"}."""
    names = lambda k: ",".join(json.dumps(n, ensure_ascii=False) for n in INSTALLER_BUTTONS[k])  # noqa: E731
    order = "{" + ",".join(
        ['{kind = "agree", names = {%s}%s}' % (names("agree"), "" if accept_license else ", wait = true")] +   # not agreed: nothing is pressed
        ['{kind = "%s", names = {%s}}' % (k, names(k)) for k in ("keep", "install", "next", "close")]) + "}"
    body = _INSTALLER_STEP % order
    t0, pressed, last, quiet = time.time(), [], None, 0
    while time.time() - t0 < timeout:
        ok, text = hs.run(body, 40, dorico=False)
        try:
            r = json.loads((text or "").strip() or "{}") if ok else {"error": (text or "")[:200]}
        except ValueError:
            r = {"error": (text or "")[:200]}
        if r.get("gone"):
            return {"pressed": pressed, "finished": True, "waited_s": round(time.time() - t0)}
        if r.get("pressed"):
            if r["pressed"] == "install":         # it stays enabled while macOS asks for the password: once is enough
                body = body.replace('{kind = "install", names = {', '{kind = "install", wait = true, names = {')
            pressed.append([r["pressed"], r.get("title")])
            quiet = 0
            if log:
                log("Installer: pressed %s (%s)" % (r.get("title"), r["pressed"]))
            time.sleep(1.5)
            continue
        why = {"agree": "the licence agreement waits for the person: ", "install": "macOS asks for the password or Touch ID: "}
        state = r.get("error") or (why.get(r.get("waiting"), "") + ", ".join(r.get("buttons") or []))
        quiet += 1
        if log and (state != last or quiet % 15 == 0):
            log("Installer: waiting (%s)" % (state or "no buttons: installing, or the password is asked"))
        last = state
        time.sleep(2)
    return {"pressed": pressed, "finished": False, "waited_s": round(time.time() - t0), "last": last}


# ------------------------------------------------------------------ verify

def _signature_ok(path):
    if not MAC:
        return None
    r = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", path], capture_output=True, text=True)
    return r.returncode == 0


def _settings_changes(snap):
    """Files of the snapshot that are gone or different now (Dorico migrates settings on its first start)."""
    gone, changed = [], []
    for f, digest in (snap.get("files") or {}).items():
        try:
            with open(f, "rb") as fh:
                if hashlib.sha256(fh.read()).hexdigest() != digest:
                    changed.append(f)
        except OSError:
            gone.append(f)
    return {"gone": gone, "changed": changed}


def _launch_and_ask(app, wait=180):
    """Start Dorico and wait until its Remote Control API answers getappinfo (Preferences > General > Remote
    Control must be on; a new version may ask to allow the connection again: click Allow)."""
    from .live import RemoteControl
    if MAC:
        subprocess.run(["/usr/bin/open", "-a", app["path"]])
    else:
        subprocess.Popen([app["path"]])
    t0, last = time.time(), None
    while time.time() - t0 < wait:
        try:
            rc = RemoteControl(timeout=10)
            rc.connect()
            info = rc.request("getappinfo", info="version")     # LIVE-85: the field is required
            return {"answered": True, "after_s": round(time.time() - t0), "appinfo": info}
        except Exception as e:      # not started yet, the API off, or the connection not allowed yet
            last = "%s: %s" % (type(e).__name__, e)
            time.sleep(5)
    return {"answered": False, "after_s": round(time.time() - t0), "last_error": last,
            "hint": "Dorico did not answer the Remote Control API: is it on in Preferences, and was the "
                    "connection allowed? First-start dialogs (Steinberg Hub, What's New) may wait for a click."}


def verify(launch=False, snapshot_id=None):
    """Compare with the last install (or a snapshot): version, signature, settings; with launch, Dorico must start
    and answer. Problems are listed; with none, the version is remembered as known good."""
    st = _state()
    snaps = snapshots()
    snap = next((s for s in snaps if s["id"] == snapshot_id), None) if snapshot_id else (snaps[0] if snaps else None)
    now = installations()
    before = (snap or {}).get("versions") or []
    problems, notes = [], []
    if not now:
        problems.append("no Dorico installed in %s" % apps_dir())
    builds_before = {a.get("name"): a.get("build") for a in before}
    for a in now:
        if a.get("build") == builds_before.get(a["name"]):
            notes.append("%s unchanged (%s)" % (a["name"], a.get("version")))
        elif a["name"] in builds_before:
            notes.append("%s: %s -> %s" % (a["name"], builds_before[a["name"]], a.get("build")))
        else:
            notes.append("%s new (%s)" % (a["name"], a.get("version")))
        sig = _signature_ok(a["path"])
        if sig is False:
            problems.append("%s: code signature broken (an installer stopped half way?)" % a["name"])
    for name in builds_before:
        if name not in {a["name"] for a in now}:
            problems.append("%s is gone" % name)
    changes = _settings_changes(snap) if snap else {"gone": [], "changed": []}
    if changes["gone"]:
        problems.append("%d settings files are gone, e.g. %s" % (len(changes["gone"]), changes["gone"][0]))
    result = {"installed": now, "snapshot": (snap or {}).get("id"), "notes": notes,
              "settings_changed": len(changes["changed"]), "settings_gone": changes["gone"][:20]}
    if launch and now and not problems:
        if running():
            notes.append("Dorico was already running: not started again")
        else:
            result["launch"] = _launch_and_ask(now[0])
            if not result["launch"]["answered"]:
                problems.append("Dorico did not answer after start: " + result["launch"].get("hint", ""))
    result["problems"] = problems
    result["ok"] = not problems
    if result["ok"] and launch:
        st = _state()
        st["known_good"] = {"versions": now, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        _save_state(st)
    result["next"] = ("rollback: dorico-bridge dorico rollback %s --yes" % (snap or {}).get("id", "SNAPSHOT")
                      if problems else
                      "known good; switch Ready for testing back on if it was on, then run the check set "
                      "(a test computer first)" if launch else "run with --launch to start Dorico and ask it")
    _event("verify", ok=result["ok"], problems=problems, launch=bool(launch))
    return result


# ------------------------------------------------------------------ rollback

def rollback(snapshot_id=None, confirm=False, settings=True, app=True):
    """Put back the application copy and the settings of a snapshot (default: the newest). The current ones are
    moved aside into the snapshot folder (replaced-<time>/), never deleted."""
    if not confirm:
        raise AppError("rollback needs an explicit yes (--yes / confirm=True): it replaces the installed Dorico")
    if running():
        raise AppError("Dorico is running: save your work and quit Dorico first")
    snaps = snapshots()
    snap = next((s for s in snaps if s["id"] == snapshot_id), None) if snapshot_id else (snaps[0] if snaps else None)
    if not snap:
        raise AppError("no snapshot%s" % (" %s" % snapshot_id if snapshot_id else ""))
    aside = os.path.join(snap["path"], "replaced-" + time.strftime("%Y%m%d-%H%M%S"))
    done = {"snapshot": snap["id"], "aside": aside, "app": [], "settings": 0, "manual": []}
    if app:
        for c in snap.get("app") or []:
            if not os.path.isdir(c["copy"]):
                continue
            try:
                if os.path.exists(c["from"]):
                    os.makedirs(aside, exist_ok=True)
                    shutil.move(c["from"], os.path.join(aside, os.path.basename(c["from"])))
                _copy_tree(c["copy"], c["from"])
                done["app"].append(c["from"])
            except (OSError, subprocess.CalledProcessError) as e:
                # /Applications may need an administrator: say exactly what to run, never ask for the password
                done["manual"].append("sudo /usr/bin/ditto %s %s   # %s" % (_q(c["copy"]), _q(c["from"]), e)
                                      if MAC else "copy %s to %s as administrator (%s)" % (c["copy"], c["from"], e))
    if settings:
        arch = os.path.join(snap["path"], "settings.tar.gz")
        current = _settings_files(snap.get("settings_dirs") or [])
        if current:
            os.makedirs(aside, exist_ok=True)
            with tarfile.open(os.path.join(aside, "settings-before-rollback.tar.gz"), "w:gz") as tar:
                for i, f in enumerate(current):
                    tar.add(f, arcname="settings/%05d-%s" % (i, os.path.basename(f)), recursive=False)
            with open(os.path.join(aside, "settings-before-rollback.json"), "w", encoding="utf-8") as fh:
                json.dump({f: "settings/%05d-%s" % (i, os.path.basename(f)) for i, f in enumerate(current)}, fh,
                          ensure_ascii=False, indent=1)
        # only files the snapshot recorded go back, to the paths in its manifest (an edited archive cannot
        # write anywhere else)
        back = {arc: path for path, arc in (snap.get("archive") or {}).items()}
        with tarfile.open(arch, "r:gz") as tar:
            for m in tar.getmembers():
                if not (m.isfile() and m.name in back):
                    continue
                dst = back[m.name]
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with tar.extractfile(m) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
                done["settings"] += 1
    done["ok"] = not done["manual"]
    _event("rollback", **{k: v for k, v in done.items() if k != "aside"})
    return done

# ------------------------------------------------------------------ versions side by side, exchanged by scripts (macOS)

VERSIONS = os.path.join(BASE, "dorico-versions")
INSTALLERS = os.path.join(BASE, "dorico-installers")
DOWNLOADS_PAGE = "https://download.steinberg.net/downloads/software/dorico-6.html"
DOWNLOAD_HOST = "https://download.steinberg.net/"


def _vkey(v):
    return [int(x) for x in re.findall(r"\d+", v or "")]


def catalog(page=None):
    """Steinberg's own list of Dorico installers for this system, from its downloads page: {version: address}."""
    if page is None:
        import urllib.request
        with urllib.request.urlopen(DOWNLOADS_PAGE, timeout=60) as r:
            page = r.read().decode("utf-8", "replace")
    tail = r"_Installer_win64\.zip" if WIN else r"_Installer_mac\.dmg"
    out = {}
    for m in re.finditer(r"https://download\.steinberg\.net/[A-Za-z0-9_./-]+/Dorico_([0-9][0-9.]*)" + tail, page):
        out.setdefault(m.group(1), m.group(0))
    return dict(sorted(out.items(), key=lambda kv: _vkey(kv[0]), reverse=True))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(version, confirm=False, folder=None):
    """Download Steinberg's installer of one Dorico version (about 600 MB) from download.steinberg.net."""
    if not confirm:
        raise AppError("fetch needs an explicit yes (--yes / confirm=True): it downloads about 600 MB")
    found = catalog()
    url = found.get(version)
    if not url:
        raise AppError("Steinberg's page lists no installer for %s (it has: %s)" % (version, ", ".join(found)))
    if not url.startswith(DOWNLOAD_HOST):
        raise AppError("not an address at download.steinberg.net: %s" % url)
    folder = folder or INSTALLERS
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, os.path.basename(url))
    if not os.path.exists(dst):
        import urllib.request
        with urllib.request.urlopen(url, timeout=120) as r, open(dst + ".part", "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        os.replace(dst + ".part", dst)
    info = {"version": version, "url": url, "file": dst, "bytes": os.path.getsize(dst), "sha256": _sha256(dst),
            "next": "dorico-bridge dorico unpack %s" % _q(dst)}
    _event("fetch", version=version, url=url, file=dst, bytes=info["bytes"], sha256=info["sha256"])
    return info


def _receipt(package_id):
    """Version of an installed macOS package, or None."""
    try:
        out = subprocess.run(["/usr/sbin/pkgutil", "--pkg-info", package_id], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"^version: (.+)$", out, re.M)
    return m.group(1).strip() if m else None


def versions():
    """Unpacked versions, newest first: [{"build", "version", "name", "path", "complete", ...}]."""
    out = []
    for app in glob.glob(os.path.join(VERSIONS, "*", "Dorico*.app")):
        a = _mac_app(app)
        if not a:
            continue
        try:
            with open(os.path.join(os.path.dirname(app), "version.json"), encoding="utf-8") as f:
                a.update({k: v for k, v in json.load(f).items() if k not in a})
        except (OSError, ValueError):
            pass
        out.append(a)
    return sorted(out, key=lambda a: _vkey(a.get("build")), reverse=True)


def unpack(installer):
    """macOS: take the application out of Steinberg's installer into the version store. Nothing is installed and no
    administrator is needed. The package and the unpacked application must be signed and notarized by Steinberg."""
    if not MAC:
        raise AppError("unpack reads macOS installers (.dmg with a .pkg inside, or the .pkg)")
    installer = os.path.abspath(os.path.expanduser(installer))
    if not os.path.isfile(installer):
        raise AppError("no installer file: %s" % installer)
    import tempfile
    points, work = [], tempfile.mkdtemp(prefix="dorico-unpack-")
    try:
        pkg = installer
        if installer.lower().endswith(".dmg"):
            mount = subprocess.run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-plist", installer],
                                   capture_output=True, check=True).stdout
            points = [e.get("mount-point") for e in plistlib.loads(mount).get("system-entities", []) if e.get("mount-point")]
            pkgs = [p for m in points for p in glob.glob(os.path.join(m, "*.pkg")) + glob.glob(os.path.join(m, "*", "*.pkg"))]
            if not pkgs:
                raise AppError("no .pkg inside %s" % os.path.basename(installer))
            pkg = pkgs[0]
        r = subprocess.run(["/usr/sbin/spctl", "-a", "-t", "install", "-vv", pkg], capture_output=True, text=True)
        said = (r.stdout + r.stderr).strip()
        if r.returncode != 0 or "Steinberg" not in said:
            raise AppError("the package is not signed and notarized by Steinberg: %s" % said[:300])
        x = os.path.join(work, "x")
        subprocess.run(["/usr/sbin/pkgutil", "--expand-full", pkg, x], check=True, capture_output=True)
        with open(os.path.join(x, "Distribution"), encoding="utf-8", errors="replace") as f:
            parts = dict(re.findall(r"<pkg-ref id='([^']+)' version='([^']+)'", f.read()))
        apps = glob.glob(os.path.join(x, "*.pkg", "Payload", "Dorico*.app"))
        a = _mac_app(apps[0]) if apps else None
        if not a or not a.get("build"):
            raise AppError("no Dorico application inside %s" % os.path.basename(installer))
        dst = os.path.join(VERSIONS, a["build"], a["name"])
        if not os.path.isdir(dst):
            _copy_tree(apps[0], dst)
        if not _signature_ok(dst):
            shutil.rmtree(dst, ignore_errors=True)
            raise AppError("the code signature of the unpacked application is broken: not kept")
        other = {}
        for pid, ver in parts.items():
            have = _receipt(pid)
            if pid != a.get("bundle_id") and have != ver:
                other[pid] = {"installer": ver, "installed": have}
        info = {"version": a["version"], "build": a["build"], "name": a["name"], "path": dst, "installer": installer,
                "signed": said.splitlines()[-1] if said else "", "components": parts, "other_components_differ": other,
                "complete": not other, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(os.path.join(VERSIONS, a["build"], "version.json"), "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
    finally:
        for m in points:
            subprocess.run(["/usr/bin/hdiutil", "detach", m, "-quiet"])
        shutil.rmtree(work, ignore_errors=True)
    info["next"] = ("dorico-bridge dorico switch %s --yes" % a["build"] if info["complete"] else
                    "the installer also changes %s: the application alone is not the whole update; run "
                    "dorico-bridge dorico install" % ", ".join(sorted(other)))
    _event("unpack", build=a["build"], installer=installer, complete=info["complete"])
    return info


def _same_bundle(a, b):
    """Two application bundles with the same seal (CodeResources lists a hash of every file) and the same executable."""
    try:
        for rel in (os.path.join("Contents", "_CodeSignature", "CodeResources"),
                    os.path.join("Contents", "MacOS", os.path.splitext(os.path.basename(a))[0])):
            if _sha256(os.path.join(a, rel)) != _sha256(os.path.join(b, rel)):
                return False
        return True
    except OSError:
        return False


def _aside_names(build, name):
    """Applications of this build that were moved out of the applications folder earlier."""
    return sorted(glob.glob(os.path.join(VERSIONS, build, "installed-*", name)) +
                  glob.glob(os.path.join(apps_dir(), ".%s.%s*.aside" % (name, build))))


def _move_aside(target, cur):
    """Move the installed application out of the way and say where it is: into the version store, or, when the user
    may not do that, to a hidden name beside it. (Mac #2, 31.12.2026: the bundle the installer put there belongs to
    root; a folder moves to another parent only with write permission in the folder itself, but it can be renamed
    inside a folder the user may write, as /Applications is for administrators.)"""
    build, stamp = cur.get("build") or "unknown", time.strftime("%Y%m%d-%H%M%S")
    aside = os.path.join(VERSIONS, build, "installed-" + stamp, cur["name"])
    os.makedirs(os.path.dirname(aside))
    try:
        os.rename(target, aside)
        return aside
    except OSError:
        os.rmdir(os.path.dirname(aside))
    beside = os.path.join(os.path.dirname(target), ".%s.%s.aside" % (cur["name"], build))
    if os.path.exists(beside):
        beside = beside[:-len(".aside")] + "." + stamp + ".aside"
    os.rename(target, beside)
    return beside


def switch(version, confirm=False, ready_off=True):
    """macOS: make an unpacked version the installed Dorico, older or newer. The installed application is moved into
    the version store (a copy the store already has is dropped instead; a bundle the user may not move goes to a
    hidden name beside it, see _move_aside), the wanted one is copied to its place; an application that was moved
    out earlier (the one the installer had put there) is moved back as it is. No
    installer runs; no administrator is needed where the user may change the applications folder. The settings are
    snapshotted first and Ready for testing goes off, as with install. ready_off=False is for a job of the test queue
    that exchanges versions itself: switching Ready off would stop that very job (and, 31.12.2026, a print job that
    had just started: never switch Ready off while the queue works for someone else)."""
    if not MAC:
        raise AppError("switch exchanges macOS application bundles; on Windows run install with the wanted installer")
    if not confirm:
        raise AppError("switch needs an explicit yes (--yes / confirm=True): it replaces the installed Dorico")
    have = versions()
    want = [v for v in have if version in (v["build"], v["version"]) or (v["build"] or "").startswith(version + ".")]
    if len(want) != 1:
        raise AppError("%s unpacked version matches %s (unpacked: %s); unpack its installer first"
                       % ("no" if not want else "more than one", version, ", ".join(v["build"] for v in have) or "none"))
    want = want[0]
    pids = running()
    if pids:
        raise AppError("Dorico is running (pid %s): save your work and quit Dorico first; the bridge never quits it"
                       % ", ".join(map(str, pids)))
    target = os.path.join(apps_dir(), want["name"])
    cur = next((a for a in installations() if a["path"] == target), None)
    if cur and cur.get("build") == want["build"] and _same_bundle(target, want["path"]):
        return {"ok": True, "unchanged": True, "installed": installations()}
    snap = snapshot(with_app=False, note="before switching to %s" % want["build"])
    was_ready = R.state().get("ready")
    if ready_off:
        R.set_ready(False, by="dorico switch")
    aside, moved_back = None, None
    try:
        if cur:
            aside = _move_aside(target, cur)
        for old in _aside_names(want["build"], want["name"]):
            if _same_bundle(old, want["path"]):   # the very application that was installed before: back as it is
                os.rename(old, target)
                moved_back = old
                if old.startswith(VERSIONS + os.sep):
                    try:
                        os.rmdir(os.path.dirname(old))
                    except OSError:
                        pass
                break
        if not moved_back:
            _copy_tree(want["path"], target)
    except (OSError, shutil.Error, subprocess.CalledProcessError) as e:
        if aside and os.path.isdir(aside) and not os.path.exists(target):
            try:
                os.rename(aside, target)          # nothing half done is left behind
            except OSError:
                pass
        _event("switch failed", to=want["build"], error=str(e))
        raise AppError("the applications folder could not be changed (%s). macOS may want the program that runs this "
                       "allowed under System Settings > Privacy & Security > App Management; or as administrator: "
                       "sudo /usr/bin/ditto %s %s" % (e, _q(want["path"]), _q(target)))
    dropped = False
    kept = os.path.join(VERSIONS, (cur or {}).get("build") or "unknown", want["name"])
    if aside and os.path.isdir(kept) and _same_bundle(aside, kept):
        try:                                      # the store has this very bundle already
            shutil.rmtree(aside)
            dropped = True
            if aside.startswith(VERSIONS + os.sep):
                os.rmdir(os.path.dirname(aside))
        except OSError:
            pass                                  # e.g. owned by root (put there by the installer): stays, once
    ok = _signature_ok(target) is not False
    _event("switch", to=want["build"], was=(cur or {}).get("build"), moved_to=None if dropped else aside,
           snapshot=snap["id"], ready_before=was_ready, signature=ok)
    return {"ok": ok, "installed": installations(), "was": cur, "moved_to": None if dropped else aside,
            "moved_back": moved_back, "snapshot": snap["id"], "ready_was": was_ready, "complete": want.get("complete"),
            "next": "dorico-bridge dorico verify --launch (then ready on, if it was on)"}


def _q(p):
    return "'" + p.replace("'", "'\\''") + "'"
