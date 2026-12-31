"""
Drive a running Dorico.

Two transports:

RemoteControl   Dorico's built-in Remote Control API (WebSocket, ws://127.0.0.1:4560; enable it in
                Dorico > Preferences). The first connection shows an "Allow" prompt in Dorico; the session
                token is stored in ~/.dorico-bridge/session.json and reused. Commands are Dorico command
                strings ("Edit.SelectAll", "File.SaveAs?File=/path/x.dorico"). A "kOK" reply only means the
                command was queued, not that it succeeded - verify results (log, saved file, export).
                Must run on the Mac that runs Dorico (localhost only).

Hammerspoon     A file queue run by hammerspoon/doricobridge.lua. Works from anywhere that can write into the
                bridge folder (a VM or a sandbox on this Mac). Every job is code run on the Mac: keep the
                folder private, not in a shared or synced folder others can write to (SECURITY.md). Besides
                Dorico commands it can open and close projects, answer dialogs and export PDFs.

Both expose .command(*cmds). Use whichever is available; for opening/closing projects use Hammerspoon.
"""
import base64
import json
import os
import socket
import sys
import struct
import time
import uuid
import re

try:
    from . import announce
except ImportError:          # live.py loaded as a top-level module
    import announce  # noqa

# ------------------------------------------------------------------ Remote Control API


# The bridge's own work copies: experiment copies (exp-YYYYMMDD-...) and atlas copies (<host>-F08-chords,
# <host>-A3-..., atlas-...). Anything else open in Dorico is treated as the user's work. Hammerspoon's
# DB.isWorkCopy also counts projects the bridge created from the Hub and config.json "disposable_patterns".
WORK_COPY = re.compile(r"^exp-|^atlas-|-(F\d\d|A\d+)[-_ ]|^(F\d\d|A\d+)-")

class RemoteControl:
    def __init__(self, host="127.0.0.1", port=4560, client_name="dorico-bridge",
                 token_file=os.path.expanduser("~/.dorico-bridge/session.json"), timeout=30):
        self.host, self.port, self.client_name, self.token_file, self.timeout = host, port, client_name, token_file, timeout
        self.sock = None
        self.pushed = []          # unsolicited messages (status, selectionchanged, ...)

    # minimal RFC 6455 client (text frames, client masking) - no dependencies
    def _open(self):
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall(("GET / HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (self.host, self.port, key)).encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = s.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake failed")
            resp += chunk
        if b" 101 " not in resp.split(b"\r\n")[0]:
            raise ConnectionError("WebSocket upgrade refused: %r" % resp[:200])
        self.sock = s

    def _send(self, obj):
        data = json.dumps(obj).encode()
        hdr = bytearray([0x81])
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        hdr += mask
        self.sock.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("connection closed by Dorico")
            buf += chunk
        return buf

    def _recv(self):
        msg = b""
        while True:
            b0, b1 = self._recv_exact(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if b1 & 0x80 else None
            payload = self._recv_exact(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 0x8:
                raise ConnectionError("Dorico closed the connection")
            if op == 0x9:                       # ping -> pong
                self.sock.sendall(bytes([0x8A, len(payload)]) + payload)
                continue
            msg += payload
            if b0 & 0x80:
                return json.loads(msg.decode() or "null")

    def _load_token(self):
        try:
            return json.load(open(self.token_file)).get("sessionToken")
        except (OSError, ValueError):
            return None

    def _save_token(self, token):
        os.makedirs(os.path.dirname(self.token_file), exist_ok=True)
        json.dump({"sessionToken": token, "saved": time.time()}, open(self.token_file, "w"))

    def connect(self):
        """Handshake: connect -> (Allow in Dorico) -> sessiontoken -> acceptsessiontoken. Reuses a stored token."""
        self._open()
        token = self._load_token()
        hello = {"message": "connect", "clientName": self.client_name, "handshakeVersion": "1.0"}
        if token:
            hello["sessionToken"] = token
        self._send(hello)
        deadline = time.time() + max(self.timeout, 120)      # leave time to click "Allow"
        while time.time() < deadline:
            m = self._recv()
            kind = (m or {}).get("message", "")
            if kind == "sessiontoken" or "sessionToken" in (m or {}):
                token = m.get("sessionToken")
                self._save_token(token)
                self._send({"message": "acceptsessiontoken", "sessionToken": token})
                return self._settle()
            if kind == "response" and (m.get("code") == "kConnected" or m.get("code") == "kOK"):
                return m
            self.pushed.append(m)
        raise TimeoutError("no session token from Dorico (was the Allow prompt answered?)")

    def _settle(self):
        """After acceptsessiontoken Dorico may answer with a response; read it if it comes quickly."""
        self.sock.settimeout(3)
        try:
            return self._recv()
        except (socket.timeout, OSError):
            return None
        finally:
            self.sock.settimeout(self.timeout)

    def drain(self, wait=0.05):
        """Read what Dorico sent without being asked (notifications, late replies) so that the next reply is
        the answer to the next request."""
        if not self.sock:
            return
        self.sock.settimeout(wait)
        try:
            while True:
                self.pushed.append(self._recv())
        except (socket.timeout, OSError, ValueError):
            pass
        finally:
            self.sock.settimeout(self.timeout)
        del self.pushed[:-50]

    def request(self, message, **fields):
        """Send a request ('getstatus', 'getappinfo', 'getcommands', 'getflows', 'getlayouts', ...) and return the reply.
        For a command, only a message "response" is its reply: anything else Dorico pushes is kept aside."""
        announce.gate("command" if message == "command" else "request",
                      fields.get("command") if message == "command" else message)
        self._send(dict(message=message, **fields))
        partial = 0
        while True:
            m = self._recv()
            if message == "command" and (m or {}).get("message") != "response":
                self.pushed.append(m)
                continue
            if m and m.get("message") in ("status", "selectionchanged", "optionschanged", "librarychanged",
                                           "playbackconfigurationchanged") and message != "getstatus":
                self.pushed.append(m)
                continue
            if message == "getstatus" and m and m.get("message") != "response" and "hasScore" not in m \
                    and partial < 5:
                # Mac #2, 13.12: Dorico also pushes partial "status" notifications (only what changed, ~13 keys,
                # no noteInputActive/inStepTimeInput), and one was taken as the reply: 74 caret trials on F08, F09,
                # A1, A2 were recorded as "no caret" with the caret in place. A full reply has hasScore.
                self.pushed.append(m)
                partial += 1
                continue
            return m

    def command(self, *cmds):
        """Run Dorico commands in order. Returns the replies ('kOK' = queued, not proof of success)."""
        return [self.request("command", command=c) for c in cmds]

    def close(self):
        if self.sock:
            try:
                self._send({"message": "disconnect"})
            except OSError:
                pass
            self.sock.close()
            self.sock = None

# ------------------------------------------------------------------ Hammerspoon file queue

def _lua(s):
    """Python str -> Lua string literal (JSON escapes are valid Lua; keep UTF-8 as is, Lua has no \\uXXXX)."""
    return json.dumps(s, ensure_ascii=False)


DORICO_LOG = os.path.expanduser("~/Library/Application Support/Steinberg/Dorico 6/application.log")
LEASE_TTL = 120     # seconds a reservation lasts after the owner's last job


class BusyError(RuntimeError):
    """Dorico is reserved by another agent."""


def default_owner():
    """Who this process is, for reservations: $DORICO_BRIDGE_AGENT (e.g. "Gemini CLI"), else program@host."""
    import sys
    prog = os.path.basename(sys.argv[0] or "python").replace(".py", "") or "python"
    return os.environ.get("DORICO_BRIDGE_AGENT") or "%s@%s" % (prog, socket.gethostname().split(".")[0])


def busy_message(l):
    left = max(5, int(float(l.get("expires") or 0) - time.time()))
    return ("BUSY: %s is working in Dorico (%s) since %s; try again in about %d s, or use the file tools "
            "meanwhile (they do not need Dorico)" % (l.get("owner"), l.get("task") or "?", l.get("since") or "?", left))


class Hammerspoon:
    """
    Talks to hammerspoon/doricobridge.lua through <base>/jobs and <base>/out.
    base      the bridge folder as seen by THIS process (on the Mac itself, or a mounted/synced copy)
    mac_base  the same folder as seen by the Mac (defaults to base)
    module    path of doricobridge.lua on the Mac (defaults to <mac_base>/doricobridge.lua)
    dorico_script  the Lua file Dorico runs on Script > Run Last Script (defaults to <mac_base>/dorico_command.lua;
                   run that file once with Script > Run Script... so Dorico remembers it)
    """

    def __init__(self, base, mac_base=None, module=None, dorico_script=None, timeout=170, owner=None):
        self.base, self.timeout = base, timeout
        self.interruptions = 0     # jobs during which the user worked in another app (runner: "[interrupted: ...]")
        self.dorico_script = dorico_script
        self.mac_base = mac_base or base
        self.module = module or self.mac_base.rstrip("/") + "/doricobridge.lua"
        self.owner = owner or default_owner()

    # reservation of Dorico by one agent (out/_lease.json; the runner enforces it too) ----------------
    def _lease_path(self):
        return os.path.join(self.base, "out", "_lease.json")

    def lease(self):
        """The current reservation {owner, task, since, expires, opened} or None (none, or expired)."""
        try:
            with open(self._lease_path()) as f:
                l = json.load(f)
        except (OSError, ValueError):
            return None
        return l if l.get("owner") and float(l.get("expires") or 0) > time.time() else None

    def _write_lease(self, l):
        tmp = self._lease_path() + ".%s.tmp" % uuid.uuid4().hex[:6]
        with open(tmp, "w") as f:
            json.dump(l, f, ensure_ascii=False)
        os.replace(tmp, self._lease_path())

    def reserve(self, task, ttl=LEASE_TTL):
        """Reserve Dorico for a multi-step task. Returns (ok, message). Renewed by every job this owner sends;
        expires `ttl` seconds after the last one. Another owner's reservation is answered with a BUSY message."""
        l = self.lease()
        if l and l["owner"] != self.owner:
            return False, busy_message(l)
        mine = l if l else {}
        import datetime
        new = {"owner": self.owner, "task": task,
               "since": mine.get("since") or datetime.datetime.now().astimezone().strftime("%H:%M %Z"),
               "expires": time.time() + ttl, "ttl": ttl, "opened": mine.get("opened", [])}
        self._write_lease(new)
        time.sleep(0.05)                                   # two agents at the same moment: the last write wins
        l = self.lease()
        if not l or l["owner"] != self.owner:
            return False, busy_message(l) if l else "BUSY: another agent reserved Dorico at the same moment; try again"
        return True, "reserved Dorico for %s (%s); release it when done" % (self.owner, task)

    def release(self, force=False):
        """End this owner's reservation (force: anyone's). Returns (ok, message)."""
        l = self.lease()
        if not l:
            return True, "not reserved"
        if l["owner"] != self.owner and not force:
            return False, busy_message(l)
        try:
            os.remove(self._lease_path())
        except OSError:
            self._write_lease(dict(l, expires=0))
        return True, "released (%s)" % l.get("task")

    def finish(self, save=True):
        """End of the work: save (save=True) and close the projects this owner opened, then release Dorico.
        Never discards changes and never closes other projects. Returns (ok, message)."""
        l = self.lease()
        if l and l["owner"] != self.owner:
            return False, busy_message(l)
        notes = []
        ok_all = True
        for name in (l or {}).get("opened", []):
            ok, text = self.run("local ok, msg = DB.closeOne(%s, %s); return (ok and 'ok ' or 'ERROR ') .. tostring(msg)"
                                % (_lua(name), "true" if save else "false"), 120)
            notes.append(text.strip())
            ok_all = ok_all and ok and text.startswith("ok")
        if ok_all:
            self.release()
        return ok_all, "; ".join(notes + ["released" if ok_all else "still reserved: close the rest, then release"])

    def session(self, task, ttl=LEASE_TTL, save=True):
        """with hs.session("export PDFs"): ...  reserves Dorico, then saves, closes what was opened, releases."""
        hs = self

        class _Session:
            def __enter__(self_):
                ok, msg = hs.reserve(task, ttl)
                if not ok:
                    raise BusyError(msg)
                return hs

            def __exit__(self_, *exc):
                hs.finish(save=save)
                return False
        return _Session()

    def state(self):
        """'idle', 'busy', 'paused' (menu-bar switch of the runner), 'away' (a job waits while the user works in
        another app) or 'unknown'."""
        try:
            with open(os.path.join(self.base, "out", "_state.txt")) as f:
                return f.read().strip() or "unknown"
        except OSError:
            return "unknown"

    def run(self, lua_body, timeout=None, name=None, dorico=True):
        """Run Lua in Hammerspoon. `DB` is bound to the doricobridge module. Returns (ok, text).
        Refuses to queue anything while the user has paused the bridge (menu-bar icon).
        dorico=False: the job does not touch Dorico (files, git, a shell command), so another agent's
        reservation does not block it and it does not renew this agent's reservation. Keep such jobs short:
        the runner does one job at a time, so a long one makes the reserving agent wait."""
        if self.state() == "paused":
            return False, "PAUSED: the user paused the bridge in the menu bar; nothing was sent to Dorico"
        announce.gate("lua", next((x.strip() for x in str(lua_body).splitlines()
                                   if x.strip() and not x.strip().startswith(("--", "local DB"))), ""), dorico)
        l = self.lease()
        if dorico and l and l["owner"] != self.owner:
            return False, busy_message(l)
        if dorico and l:                                   # renew this owner's reservation
            self._write_lease(dict(l, expires=time.time() + float(l.get("ttl") or LEASE_TTL)))
        name = name or "job_" + time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        jid = announce.job_id()                   # runner.lua: such a job gives way to the user's hand and stops with Ready
        code = '-- dorico-bridge owner: %s\n' % self.owner.replace("\n", " ")[:300] + (
            "-- dorico-bridge queue-job: %s\n" % "".join(jid.split()) if jid else "") + (
            "" if dorico else "-- dorico-bridge uses-dorico: no\n") + 'local DB = dofile(%s)\nDB.base = DB.base or %s\nDB.script = %s or (DB.base .. "/dorico_command.lua")\n%s\n' % (
            _lua(self.module), _lua(self.mac_base), _lua(self.dorico_script) if self.dorico_script else "nil", lua_body)
        tmp = os.path.join(self.base, "jobs", ".%s.tmp" % name)
        with open(tmp, "w") as f:
            f.write(code)
        os.replace(tmp, os.path.join(self.base, "jobs", name + ".lua"))
        out = os.path.join(self.base, "out", name + ".txt")
        t_end, pause = time.time() + (timeout or self.timeout), 0.05
        while time.time() < t_end:
            if os.path.exists(out):
                with open(out) as f:
                    text = f.read()
                for _ in range(10):                # a runner from before 30.12.2026 writes the answer in place
                    if text.endswith("\n"):
                        break
                    time.sleep(0.05)
                    with open(out) as f:
                        text = f.read()
                first = text.split("\n", 1)[0]
                if "[interrupted:" in first:
                    self.interruptions += 1
                if "[input]" in first or "[interrupted:" in first:
                    announce.used_input()
                if announce.job_id() and text.startswith("ERROR (runner)\nSTOPPED:"):
                    announce.stop()
                return text.startswith("OK"), text.split("\n", 1)[1] if "\n" in text else text
            if self.state() == "away":       # the job waits while the user works in another app: no timeout
                t_end = max(t_end, time.time() + 30)
            time.sleep(pause)
            pause = min(0.25, pause * 1.3)
        if self.state() == "paused":
            return False, "PAUSED while waiting: job %s is queued and will run when the user resumes" % name
        return False, "TIMEOUT (job %s still queued or running)" % name

    # convenience wrappers ------------------------------------------------
    def windows(self):
        return self.run("return DB.windows()", 20)

    def projects(self):
        """Names of the projects open in Dorico (one entry per score window)."""
        return self.call("(function() local t = {} for _, p in ipairs(DB.projects()) do t[#t + 1] = p.name end return t end)()", 20) or []

    def open(self, mac_path, answers=None, launch=True):
        """Open a project. With a reservation, it is remembered so that finish() saves and closes it.
        Dialogs on the way are answered from DB.openAnswers and `answers` ([{"text": part of the dialog's text,
        lowercase, "button": title}]); the answered ones follow "opened | dialogs: " as JSON. A dialog without an
        answer gives "ERROR dialog: {"text": ..., "buttons": [...]}" at once (it stays on screen; open again
        with an answer and launch=False to go on)."""
        rules = "{" + ",".join("{text=%s, button=%s}" % (_lua(a.get("text") or ""), _lua(a["button"]))
                               for a in (answers or []) if a.get("button")) + "}"
        ok, text = self.run("local w, e, d = DB.open(%s, %s, %s); if not w then return 'ERROR ' .. tostring(e) end; "
                            "if d and #d > 0 then return 'opened | dialogs: ' .. hs.json.encode(d, false) end; "
                            "return 'opened'" % (_lua(mac_path), rules, "true" if launch else "false"), 200)
        l = self.lease()
        if ok and text.startswith("opened") and l and l["owner"] == self.owner:
            name = os.path.splitext(mac_path.replace("\\", "/").rsplit("/", 1)[-1])[0]
            self._write_lease(dict(l, opened=sorted(set(l.get("opened", [])) | {name})))
        return ok, text

    def user_projects(self):
        """Open projects that are not the bridge's work copies: the user's own work."""
        return [p for p in (self.projects() or []) if not WORK_COPY.search(str(p))]

    def wait_no_user_project(self, log=print, poll=60, status=None):
        """Runs that send commands to Dorico wait here while the user has a project open (commands go to the
        project in front, which could be the user's). Nothing is closed or changed meanwhile."""
        said = False
        while True:
            mine = self.user_projects()
            if not mine:
                return
            if not said:
                log("waiting: %s open in Dorico; the run goes on when it is closed" % ", ".join(mine))
                if status:
                    status("waiting for the user's project to close: %s" % ", ".join(mine))
                said = True
            time.sleep(poll)

    def close_everything(self, discard=False):
        """Close every open project (explicit user command only: `dorico-bridge live close`, the MCP tool).
        discard=True drops unsaved changes in all of them."""
        arg = "true" if discard is True else "{}"
        return self.run("local ok, e = DB.closeAll(%s); return ok and 'closed' or ('ERROR ' .. tostring(e))" % arg, 120)

    def guard(self):
        """Open projects and whether Dorico answers: {"responsive": true|false|null, "open": [...], "work": [...],
        "user": [...], "max": N}. Uses no Dorico reservation; a hanging Dorico costs about 3 s here."""
        ok, text = self.run('return hs.json.encode({v = (function() local r, why = DB.responsive(); local s = r and '
                            'DB.openSummary() or {all = {}, work = {}, user = {}}; return {responsive = r, why = why, '
                            'open = s.all, work = s.work, user = s.user, max = DB.maxOpenProjects()} end)()}, false)',
                            30, dorico=False)
        if not ok:
            raise RuntimeError(text)
        return json.loads(text.strip() or "{}").get("v")

    def guard_file(self):
        """The runner's guard state (out/_guard.json, written every 20 s while Ready for testing is on) or None."""
        try:
            with open(os.path.join(self.base, "out", "_guard.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def tidy(self, keep=0):
        """Close work copies (never the user's projects) until at most `keep` stay open. Call it before and after a
        test so copies do not pile up. Returns (ok, closed names)."""
        ok, text = self.run("return table.concat(DB.limitOpen(%d), '\\n')" % int(keep), 180)
        return ok, [x for x in text.strip().split("\n") if x] if ok else text

    def restart_dorico(self, only_work_copies=True, wait=180):
        """Quit Dorico (forced if it hangs) and start it again. With only_work_copies (default) it refuses while a
        project of the user's is open. Returns (ok, text)."""
        try:
            g = self.guard()
        except Exception:  # noqa: BLE001
            g = {}
        if not (g or {}).get("responsive"):          # hangs: only the runner's last list says what is open
            g = {"user": (self.guard_file() or {}).get("user_projects")}
        if only_work_copies and (g.get("user") is None or g.get("user")):
            return False, "not restarted: projects of the user are open or unknown (%s)" % (g.get("user") or "?")
        return self.run("local ok = DB.quitDorico(20); hs.timer.usleep(3e6); "
                        "return tostring(ok) .. ' ' .. tostring(hs.application.launchOrFocusByBundleID(DB.bundle))",
                        wait, dorico=True)

    def close_all(self, discard=False):
        """Close the bridge's work copies (exp-*, atlas copies of fixtures) without saving; with a list, only
        those names. Projects the user has open are NEVER closed (before 10 December 2026 this closed every
        project, discarding changes when asked)."""
        names = [p for p in (self.projects() or []) if WORK_COPY.search(str(p))]
        if discard not in (True, False, None):      # named projects: exactly those, whatever they are
            names = [p for p in (self.projects() or []) if any(str(d) == p or str(d) in p for d in discard)]
        if not names:
            return True, "closed"
        arg = "{" + ",".join(_lua(x) for x in names) + "}"
        return self.run("local ok, e = DB.closeNamed(%s); return ok and 'closed' or ('ERROR ' .. tostring(e))" % arg, 120)

    def command(self, *cmds, wait=30, via="auto"):
        """
        Run Dorico commands in order and confirm them in Dorico's log. Returns (ok, text).
        via: "remote"  - Remote Control API: window/view/project commands run in the background; editing
                         commands (Edit.*, NoteInput.*) need Dorico active, so it is activated for those only;
             "script"  - Dorico Lua (Script > Run Last Script): brings Dorico to the front;
             "auto"    - remote, falling back to script if the API is unavailable.
        """
        lst = "{" + ",".join(_lua(c) for c in cmds) + "}"
        if via in ("auto", "remote") and getattr(self, "_remote_ok", None) is not False:
            try:
                mark = self.log_mark()
                res = self.remote([{"command": c} for c in cmds], timeout=wait + 30)
                refused = [c for c, r in zip(cmds, res) if (r or {}).get("detail") == "kCommandNotAllowed"]
                if refused:
                    # editing commands are allowed only while Dorico is the active app (KNOWLEDGE LIVE-18)
                    self.run("DB.activate(); return 'ok'", 20)
                    res2 = self.remote([{"command": c} for c in refused], timeout=wait + 30)
                    refused = [c for c, r in zip(refused, res2) if (r or {}).get("detail") == "kCommandNotAllowed"]
                if refused:
                    raise RuntimeError("refused by the Remote Control API even with Dorico active: %s" % refused)
                self._remote_ok = True
                if self.direct():
                    ok, log = self._wait_commands_direct(cmds, mark, wait)
                    e = self.log_errors_in(log)
                    return True, "%s (remote) | log errors: %d\n%s" % ("done" if ok else "NOT CONFIRMED", len(e), "\n".join(e))
                return self.run("local ok, log = DB.waitCommands(%s, %d, %d); local e = DB.logErrors(log)\n"
                                "return (ok and 'done' or 'NOT CONFIRMED') .. ' (remote) | log errors: ' .. #e .. '\\n' .. table.concat(e, '\\n')"
                                % (lst, int(mark), wait), wait + 30)
            except Exception as e:  # noqa: BLE001
                if via == "remote":
                    return False, "Remote Control unavailable: %s" % e
                # only an API that does not answer at all sends later commands through the script; one
                # command that fails must not switch the whole session over silently
                if isinstance(e, (OSError, ConnectionError, TimeoutError)) and \
                        "refused by the Remote Control API" not in str(e):
                    self._remote_ok = False
        return self.run("local ok, log = DB.cmd(%s, %d); local e = DB.logErrors(log)\n"
                        "return (ok and 'done' or 'NOT CONFIRMED') .. ' | log errors: ' .. #e .. '\\n' .. table.concat(e, '\\n')" % (lst, wait),
                        wait + 30)

    def run_each(self, cmds, wait=4):
        """Run commands one at a time through the Remote Control API, each confirmed in Dorico's log before
        the next is sent (sent back to back, a filter after Edit.SelectAll could be dropped and a late reply
        taken for the next command's). Nothing is sent twice. Returns [(command, code, executed)]."""
        out = []
        for c in cmds:
            mark = self.log_mark()
            try:
                r = (self.remote([{"command": c}], timeout=30) or [{}])[0] or {}
            except Exception as e:  # noqa: BLE001
                out.append((c, "error: %s" % e, False))
                continue
            code = r.get("detail") or r.get("code") or "?"
            if code == "kCommandNotAllowed":
                out.append((c, code, False))
                continue
            if self.direct():
                ok, _ = self._wait_commands_direct([c], mark, wait)
            else:
                ok2, text = self.run("local ok = DB.waitCommands({%s}, %d, %d); return tostring(ok)"
                                     % (_lua(c), int(mark), wait), wait + 20)
                ok = ok2 and "true" in text
            out.append((c, code, ok))
        return out

    def save(self):
        """Save the active project; ok only if Dorico logged File.Save. Remote Control first (background)."""
        if getattr(self, "_remote_ok", None) is not False:
            ok, text = self.command("File.Save", wait=40, via="remote")
            if ok and text.startswith("done"):
                return True, "saved (remote)"
        ok, text = self.run("return DB.save() and 'saved' or 'NOT SAVED (no File.Save in the log)'", 90)
        return ok and text.strip() == "saved", text

    def export_pdf(self):
        return self.run("local ok, dir, n = DB.exportPdf(); return tostring(ok) .. ' ' .. tostring(n) .. ' files, first: ' .. tostring(dir)", 260)

    # discovery and generic dialogs ----------------------------------------
    def call(self, lua_expr, timeout=None):
        """Evaluate a Lua expression in Hammerspoon and decode its JSON result."""
        ok, text = self.run("return hs.json.encode({v = %s}, false)" % lua_expr, timeout)
        if not ok:
            raise RuntimeError(text)
        return json.loads(text.strip() or "{}").get("v")

    def menu_tree(self):
        """Every Dorico menu item: [{'path': [...], 'enabled': bool, 'shortcut': str|None}]."""
        return self.call("DB.menuTree()", 60)

    def inspect_dialog(self, menu, title):
        """Open a dialog from the menu, list its controls (ids, roles, values, menu options), cancel it."""
        return self.call("DB.inspectDialog(%s, %s)" % (_lua_list(menu), _lua(title)), 120)

    def dialog(self, menu, title, settings, confirm="OK", wait_command=None, timeout=150):
        """
        Open a dialog, apply settings [(control_id, value), ...] in order, press `confirm`
        ("OK", "Apply", "Cancel", or None to leave it open), wait for the command in the log.
        """
        sets = "{" + ",".join("{%s,%s}" % (_lua(k), _lua_value(v)) for k, v in settings) + "}"
        conf = "false" if confirm is None else _lua(confirm)
        wait = _lua(wait_command) if wait_command else "nil"
        return self.call("DB.dialog(%s, %s, %s, %s, %s, %d)" % (_lua_list(menu), _lua(title), sets, conf, wait, timeout),
                         timeout + 30)

    def inspect_open_dialog(self, wait_seconds=5, close="Cancel"):
        """Inspect the currently open dialog's controls and options, then close it."""
        return self.call("DB.inspectOpenDialog(%s, %s)" % (float(wait_seconds), _lua(close)), 120)

    def drive_open_dialog(self, settings, confirm="OK", wait_command=None, timeout=150):
        """Apply [(control_id, value), ...] to the currently open dialog, confirm, and wait for its command."""
        sets = "{" + ",".join("{%s,%s}" % (_lua(k), _lua_value(v)) for k, v in settings) + "}"
        conf = "false" if confirm is None else _lua(confirm)
        wait = _lua(wait_command) if wait_command else "nil"
        return self.call("DB.driveOpenDialog(%s, %s, %s, %d)" % (sets, conf, wait, timeout), timeout + 30)

    def log_mark(self):
        """Current size of application.log; pass to commands_since() later."""
        if self.direct():
            try:
                return os.path.getsize(DORICO_LOG)
            except OSError:
                pass
        return self.call("DB.logsize()", 20)

    def log_since(self, mark):
        """Dorico's log after `mark` (log_mark())."""
        if self.direct():
            return self._log_since_direct(mark)
        return self.call("DB.logSince(%d)" % int(mark), 30) or ""

    def commands_since(self, mark):
        """Commands Dorico executed since `mark` (what the user did by hand, with logged parameters)."""
        return self.call("DB.commandsSince(%d)" % int(mark), 30)

    def transpose(self, interval, direction="up", select_all=True):
        """
        Transpose the selection (or everything) with Write > Transpose. interval: "m3", "P5", "M2", "A4",
        "d5", "P8", "M9", ...; direction "up"/"down". Condensed staves cannot be edited: call
        command("Window.TogglePageAndGalleyView") first if the layout uses condensing.
        """
        src, dst = interval_notes(interval, direction)
        sel = "true" if select_all else "false"
        return self.call("DB.transpose(%s, %s, %s)" % (_lua_note(src), _lua_note(dst), sel), 200)


    def current_layout(self):
        return self.call("DB.currentLayout()", 30)

    def switch_layout(self, name, max_steps=80):
        """
        Show layout `name` in the front window. Uses Window.SwitchToLayout with the ids from the Remote
        Control API (KNOWLEDGE LIVE-4); falls back to Window > Next Layout when the API is unavailable.
        """
        try:
            st, lay = self.remote([{"message": "getstatus"}, {"message": "getlayouts"}])
            ids = [l["layoutID"] for l in lay.get("layouts", []) if l.get("layoutName") == name]
            if not ids:
                return False, "no layout named %r" % name
            self.command("Window.SwitchToLayout?OpenScoreID=%s&ScoreLayoutViewContainerID=%s&LayoutID=%s"
                         % (st["activeOpenScoreID"], st["activeViewContainerID"], ids[0]))
            if self.current_layout() == name:
                return True, None
        except Exception:  # noqa: BLE001  - API off or not allowed: use the menu
            pass
        ok, text = self.run("local ok, e = DB.switchLayout(%s, %d); return tostring(ok) .. '|' .. tostring(e)"
                            % (_lua(name), int(max_steps)), 30 + max_steps)
        res, _, err = text.strip().partition("|")
        return ok and res == "true", (None if err == "nil" else err)

    def dorico_version(self):
        return self.call("DB.app() and hs.application.infoForBundleID(DB.bundle).CFBundleShortVersionString", 20)

    # Remote Control API through the Mac ------------------------------------------
    # -- direct path: this process runs on the Mac with Dorico ----------------------------------------
    # Every job through Hammerspoon costs about a second (the runner polls its folder), and every
    # remote() through Hammerspoon starts a new Python. On the Mac that runs Dorico, the Remote Control API
    # and Dorico's log are reachable directly: one connection kept open, the log read from the file.
    # Off with DORICO_BRIDGE_DIRECT=0; anywhere else (a VM, another computer) nothing changes.
    def direct(self):
        if getattr(self, "_direct", None) is None:
            self._direct = (sys.platform == "darwin" and os.environ.get("DORICO_BRIDGE_DIRECT", "1") != "0"
                            and os.path.exists(DORICO_LOG))
        return self._direct

    def _rc_direct(self, requests, timeout=30):
        for attempt in (1, 2):
            try:
                if getattr(self, "_rc", None) is None:
                    self._rc = RemoteControl(timeout=timeout)
                    self._rc.connect()
                out = []
                for r in requests:
                    self._rc.drain()
                    if "command" in r:
                        out.append(self._rc.request("command", command=r["command"]))
                    else:
                        r = dict(r)
                        out.append(self._rc.request(r.pop("message"), **r))
                return out
            except (OSError, ConnectionError, TimeoutError, ValueError):
                try:
                    if getattr(self, "_rc", None):
                        self._rc.close()
                except Exception:  # noqa: BLE001
                    pass
                self._rc = None
                if attempt == 2:
                    raise

    @staticmethod
    def _log_since_direct(mark):
        try:
            with open(DORICO_LOG, "rb") as f:
                size = f.seek(0, 2)
                f.seek(int(mark) if 0 <= int(mark) <= size else 0)
                return f.read().decode("utf-8", "replace")
        except OSError:
            return ""

    @staticmethod
    def log_errors_in(text):
        return [l for l in text.splitlines() if any(x in l.lower() for x in ("error", "corrupt", "assert"))]

    def _wait_commands_direct(self, cmds, mark, wait):
        """Like DB.waitCommands: every command logged as executed after `mark`, within `wait` s."""
        names = [c.split("?", 1)[0] for c in cmds]
        t_end = time.time() + wait
        while True:
            text = self._log_since_direct(mark)
            if all("notifyPostCommandExecute: " + n in text for n in names):
                return True, text
            if time.time() > t_end:
                return False, text
            time.sleep(0.2)

    def remote(self, requests, timeout=60):
        """
        Send Remote Control API requests from anywhere: Hammerspoon starts dorico_bridge.rc_runner on the Mac
        (the API listens on 127.0.0.1 there). requests: [{"message": "getstatus"}, {"command": "File.Save"}, ...].
        Returns the list of responses. First use: Dorico shows "Allow" once. On the Mac with Dorico the
        connection is direct (see direct()).
        """
        cmds = [r.get("command") for r in requests if isinstance(r, dict) and r.get("command")]
        announce.gate("command" if cmds else "request",
                      " ; ".join(cmds) if cmds else " ; ".join(str((r or {}).get("message")) for r in requests))
        if self.direct():
            try:
                return self._rc_direct(requests, timeout=min(timeout, 60))
            except Exception:  # noqa: BLE001 - fall back to the Hammerspoon path
                self._direct = False
        name = "rc_" + time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        os.makedirs(os.path.join(self.base, "rc"), exist_ok=True)
        req_l = os.path.join(self.base, "rc", name + "_req.json")
        res_l = os.path.join(self.base, "rc", name + "_res.json")
        with open(req_l, "w") as f:
            json.dump(requests, f, ensure_ascii=False)
        mac = self.mac_base.rstrip("/") + "/rc/" + name
        repo = os.path.dirname(os.path.dirname(self.module))      # .../dorico-bridge
        # login shell: the user's python3 (Hammerspoon tasks get a minimal PATH)
        sh = 'cd "$1" && exec python3 -m dorico_bridge.rc_runner "$2" "$3"'
        lua = ('local t = hs.task.new("/bin/zsh", nil, {"-lc", %s, "rc", %s, %s, %s}); '
               'DORICO_BRIDGE_RC = t; return tostring(t:start() ~= nil)'
               % (_lua(sh), _lua(repo), _lua(mac + "_req.json"), _lua(mac + "_res.json")))
        ok, text = self.run(lua, 30)
        if not ok:
            raise RuntimeError(text)
        t_end = time.time() + timeout
        while time.time() < t_end:
            if os.path.exists(res_l):
                with open(res_l) as f:
                    res = json.load(f)
                if not res.get("ok"):
                    raise RuntimeError(res.get("error"))
                return res["responses"]
            time.sleep(0.4)
        raise TimeoutError("no answer from the Remote Control API (Allow prompt open? Remote Control off?)")

    def remote_status(self):
        return self.remote([{"message": "getstatus"}])[0]

    def remote_commands(self):
        """All commands with display names and required/optional parameter names (official list)."""
        return self.remote([{"message": "getcommands"}])[0].get("commands", [])

    def steps(self, cmds, delay=1.0):
        """Send commands one by one through the Remote Control API (Dorico activated once), `delay` s apart.
        Returns [(command, code, detail)]. For sequences where Dorico must finish one step before the next."""
        self.run("DB.activate(); return 1", 20)
        out = []
        for c in cmds:
            r = self.remote([{"command": c}])[0] or {}
            out.append((c, r.get("code"), r.get("detail")))
            time.sleep(delay)
        return out

    def set_property(self, filter_name, prop_type, value="null: ", scope="global", layout=None):
        """
        Set a property on every item of one kind, like Properties panel + Select All + Filter:
          filter_name  Filter.<name> command, e.g. "ChordSymbols", "Dynamics", "Slurs"
          prop_type    property id as in the file, e.g. "kChordSymbolEraseBackground"
          value        typed value as in the file ("null: " switches a flag property on; "int: 2", 'string: "x"')
          scope        "global" (all layouts) or "local" (only `layout`, which is then shown first)
        Learned from a demonstration (KNOWLEDGE LIVE-21): needs Engrave mode with the Properties panel shown.
        """
        cmds = []
        if layout:
            st, lay = self.remote([{"message": "getstatus"}, {"message": "getlayouts"}])
            ids = [l["layoutID"] for l in lay.get("layouts", []) if l.get("layoutName") == layout]
            if not ids:
                return {"ok": False, "error": "no layout named %r" % layout}
            cmds.append("Window.SwitchToLayout?OpenScoreID=%s&ScoreLayoutViewContainerID=%s&LayoutID=%s"
                        % (st["activeOpenScoreID"], st["activeViewContainerID"], ids[0]))
        elif scope == "local":
            return {"ok": False, "error": "scope 'local' needs a layout"}
        cmds += ["Window.SwitchMode?WindowMode=kWriteMode", "Edit.SelectAll", "Filter.%s" % filter_name,
                 "Window.SwitchMode?WindowMode=kEngraveMode", "Window.ShowBottomPanel?Set=true",
                 "Edit.PropertiesSetGlobal" if scope == "global" else "Edit.PropertiesSetLocal",
                 "UI.InvokePropertyChangeValue?Type=%s&Value=%s" % (prop_type, value),
                 "Edit.PropertiesSetLocal", "Edit.SelectNone", "Window.SwitchMode?WindowMode=kWriteMode"]
        res = self.steps(cmds)
        bad = [r for r in res if r[1] != "kOK"]
        return {"ok": not bad, "steps": res, "refused": bad}

    def chords_erase_background(self, scope="global", layout=None):
        """All chord symbols: Erase background on (global, or local to one layout)."""
        return self.set_property("ChordSymbols", "kChordSymbolEraseBackground", "null: ", scope, layout)

    def app_command_names(self):
        """
        Command names that ship as text in the Dorico application file on the Mac (read with `strings`,
        like any other file). Names only; the list stays in the local knowledge base.
        """
        lua = ('local p = hs.application.pathForBundleID(DB.bundle) .. "/Contents/MacOS/" .. '
               'hs.application.infoForBundleID(DB.bundle).CFBundleExecutable; '
               'return hs.execute("strings -n 6 \'" .. p .. "\' | grep -E \'^[A-Z][A-Za-z]+\\\\.[A-Za-z0-9]+$\' | sort -u")')
        ok, text = self.run(lua, 170)
        if not ok:
            raise RuntimeError(text)
        from .knowledge import command_names_from_text
        return command_names_from_text(text)


_ACC = {0: "Natural", -1: "Flat", 1: "Sharp", -2: "Double flat", 2: "Double sharp", -3: "Triple flat", 3: "Triple sharp"}


def interval_notes(interval, direction="up"):
    """'m3', 'down' -> ({'name': 'C', 'accidental': 'Natural', 'octave': 4}, {'name': 'A', ..., 'octave': 3})."""
    import re
    m = re.fullmatch(r"([PMmAd])(\d+)", interval.strip())
    if not m:
        raise ValueError("interval like m3, M6, P5, A4, d7, P8: %r" % interval)
    q, n = m.group(1), int(m.group(2))
    if n < 1:
        raise ValueError(interval)
    steps = n - 1
    deg, octs = steps % 7, steps // 7
    base = [0, 2, 4, 5, 7, 9, 11][deg] + 12 * octs
    perfect = deg in (0, 3, 4)
    adj = ({"P": 0, "A": 1, "d": -1} if perfect else {"M": 0, "m": -1, "A": 1, "d": -2}).get(q)
    if adj is None:
        raise ValueError("%s is not a valid quality for a %d" % (q, n))
    semis = base + adj
    sign = -1 if direction.lower().startswith("d") else 1
    idx = sign * steps
    letter = "CDEFGAB"[idx % 7]
    octave = 4 + idx // 7
    natural = 12 * (octave + 1) + [0, 2, 4, 5, 7, 9, 11]["CDEFGAB".index(letter)]
    acc = 60 + sign * semis - natural
    if acc not in _ACC:
        raise ValueError("interval too far from C to spell: %r" % interval)
    return ({"name": "C", "accidental": "Natural", "octave": 4},
            {"name": letter, "accidental": _ACC[acc], "octave": octave, "semitones": sign * semis})


def _lua_note(n):
    return "{name=%s, accidental=%s, octave=%s}" % (_lua(n["name"]), _lua(n["accidental"]), _lua(str(n["octave"])))


def _lua_list(items):
    return "{" + ",".join(_lua(x) for x in items) + "}"


def _lua_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return _lua(str(v))
