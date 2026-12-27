"""
Updating Dorico on a computer without losing a working setup: `dorico-bridge dorico ...`, MCP `dorico_app_*`.

    status                 installed Dorico versions, is Dorico running, snapshots, the last known good version
    snapshot [--no-app]    copy Dorico's settings (and the application) before anything changes
    install INSTALLER      snapshot if needed, Ready for testing off, run Steinberg's installer (.dmg/.pkg/.exe/.msi)
    verify [--launch]      what changed: version, signature, settings; with --launch: Dorico starts and answers
                           the Remote Control API; a good result is remembered as "known good"
    rollback [SNAPSHOT]    put the application and the settings of a snapshot back (the current ones are kept aside)

Why. A Dorico update can change what tools depend on but Dorico does not promise: the project file format,
application.log, command names and their parameters (Steinberg, 23.12.2026: neither the file nor the log is a
stable interface). It can also fail the plain way: an installer that stops half way, settings migrated badly,
the Remote Control connection to allow again, a first-start dialog. So an update is: snapshot -> install ->
verify -> (if anything is wrong) rollback, one computer at a time, a test computer first.

What it never does: download installers (Steinberg Download Assistant / Activation Manager do that, with your
account), type or store an administrator password (the installer asks for it itself), quit a running Dorico
(unsaved work: you quit it), or touch projects. Install and rollback need an explicit yes (`--yes`, MCP
`confirm=True`).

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


def install(installer, confirm=False, with_app=True, wait=True):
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
    R.set_ready(False, by="dorico update")
    _event("install", installer=installer, before=before, snapshot=snap["id"], ready_before=was_ready)
    code = _run_installer(installer, ext, wait)
    _event("installer finished", code=code)
    return {"installer": installer, "before": before, "snapshot": snap["id"], "exit": code,
            "ready_was": was_ready,
            "next": "dorico-bridge dorico verify --launch (then ready on, if it was on)"}


def _run_installer(installer, ext, wait):
    if WIN:
        argv = ["msiexec", "/i", installer] if ext == ".msi" else [installer]
        return subprocess.run(argv).returncode if wait else subprocess.Popen(argv).pid and 0
    if ext == ".pkg":
        # the macOS Installer asks for the administrator password itself; -W waits until it is closed
        return subprocess.run(["/usr/bin/open", "-W", "-a", "Installer", installer]).returncode
    mount = subprocess.run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-plist", installer],
                           capture_output=True, check=True).stdout
    points = [e.get("mount-point") for e in plistlib.loads(mount).get("system-entities", []) if e.get("mount-point")]
    try:
        pkgs = [p for m in points for p in glob.glob(os.path.join(m, "*.pkg")) + glob.glob(os.path.join(m, "*", "*.pkg"))]
        if not pkgs:
            raise AppError("no .pkg inside %s" % os.path.basename(installer))
        return subprocess.run(["/usr/bin/open", "-W", "-a", "Installer", pkgs[0]]).returncode
    finally:
        for m in points:
            subprocess.run(["/usr/bin/hdiutil", "detach", m, "-quiet"])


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
            info = rc.request("getappinfo")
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


def _q(p):
    return "'" + p.replace("'", "'\\''") + "'"
