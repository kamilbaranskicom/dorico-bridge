"""Block 6: Popovers grammar atlas using Dorico Remote Control Create* API + Hammerspoon keyboard fallback."""

import json
import os
import subprocess
import sys
import time

from . import experiments as X
from . import select as SEL
from . import sweep as S

DIRECT_COMMANDS = {
    "dynamic": ("NoteInput.CreateDynamic", "Definition"),
    "tempo": ("NoteInput.CreateTempo", "Definition"),
    "meter": ("NoteInput.CreateTimeSignature", "Definition"),
    "key": ("NoteInput.CreateKeySignature", "Definition"),
    "clef": ("NoteInput.CreateClef", "Definition"),
    "barline": ("NoteInput.CreateBarLine", "Definition"),   # not Value: that creates nothing (11.12.2026)
    "grace": ("NoteInput.CreateGraceNote", "Definition"),
}

SHORTCUTS = {
    "dynamic": ({"shift"}, "d"),
    "tempo": ({"shift"}, "t"),
    "meter": ({"shift"}, "m"),
    "key": ({"shift"}, "k"),
    "clef": ({"shift"}, "c"),
    "barline": ({"shift"}, "b"),
    "chord": ({"shift"}, "q"),
    "lyric": ({"shift"}, "l"),
    "repeat": ({"shift"}, "r"),
    "ornament": ({"shift"}, "o"),
    "hold": ({"shift"}, "h"),
    "tuplet": ({}, ";"),
    "playing_technique": ({"shift"}, "p"),
    "text": ({"shift"}, "x"),
    "rehearsal": ({"shift"}, "a"),
    "fingering": ({"shift"}, "f"),
}

POPOVER_CORPUS = [
    ("dynamic", "pp"), ("dynamic", "p"), ("dynamic", "mp"), ("dynamic", "mf"),
    ("dynamic", "f"), ("dynamic", "ff"), ("dynamic", "sfz"), ("dynamic", "fp"),
    ("dynamic", "<"), ("dynamic", ">"), ("dynamic", "cresc."), ("dynamic", "dim."),
    ("tempo", "q=120"), ("tempo", "Allegro"), ("tempo", "Andante q=76"),
    ("tempo", "rit."), ("tempo", "accel."), ("tempo", "a tempo"),
    ("meter", "4/4"), ("meter", "3/4"), ("meter", "6/8"), ("meter", "5/8"),
    ("meter", "[2+3]/8"), ("meter", "C"),
    ("key", "C"), ("key", "G"), ("key", "Bb"), ("key", "F#"), ("key", "eb"), ("key", "am"),
    ("clef", "treble"), ("clef", "bass"), ("clef", "alto"), ("clef", "tenor"), ("clef", "G8ba"),
    ("barline", "double"), ("barline", "final"), ("barline", "start repeat"), ("barline", "end repeat"),
    ("chord", "Cmaj7"), ("chord", "Dm7/G"), ("chord", "F#m7b5"), ("chord", "G7alt"), ("chord", "N.C."),
    ("lyric", "la"), ("lyric", "verse 1"),
    ("repeat", "dc"), ("repeat", "ds"), ("repeat", "coda"), ("repeat", "segno"),
    ("ornament", "tr"), ("ornament", "mordent"), ("ornament", "turn"), ("ornament", "arp"),
    ("hold", "fermata"), ("hold", "caesura"), ("hold", ","),
    ("tuplet", "3:2"), ("tuplet", "5:4"),
    ("playing_technique", "pizz."), ("playing_technique", "arco"), ("playing_technique", "stacc."),
    ("text", "dolce"), ("rehearsal", "A"),
]


MULTILINE_KINDS = ("text",)

# Keyboard path with checked focus (the rule from LIVE-40: no keystrokes into Dorico without a verified focus).
# Typed only when Dorico is in front, no dialog is open and the focus is a text field of a popover in the score
# window; otherwise Esc and "nofocus: why". After Return the field must be gone, else Esc and "stuck".
KEYBOARD_LUA = """
local ax = hs.axuielement
local function A(e, k) local ok, v = pcall(function() return e:attributeValue(k) end); if ok then return v end end
local function field()
  local app = DB.app()
  local front = hs.application.frontmostApplication()
  if not (app and front and front:pid() == app:pid()) then return false, "Dorico not in front (" .. (front and front:name() or "?") .. ")" end
  if #DB.dialogs() > 0 then return false, "a dialog is open" end
  local f = A(ax.systemWideElement(), "AXFocusedUIElement")
  if not f then return false, "no focus" end
  local role = A(f, "AXRole") or ""
  if role ~= "AXTextField" and role ~= "AXTextArea" then return false, "focus is " .. role end
  local w = A(f, "AXWindow")
  if not w or A(w, "AXSubrole") ~= "AXStandardWindow" or not DB.projectName(A(w, "AXTitle")) then
    return false, "text field outside the score window" end
  return true
end
DB.activate()
hs.timer.usleep(150000)
if field() then hs.eventtap.keyStroke({}, "escape"); hs.timer.usleep(200000) end
do
  local app = DB.app(); local front = hs.application.frontmostApplication()
  if not (app and front and front:pid() == app:pid()) then return "nofocus: Dorico not in front" end
  if #DB.dialogs() > 0 then return "nofocus: a dialog is open" end
end
hs.eventtap.keyStroke(%(mods)s, %(key)s)
local ok, why = false, ""
for _ = 1, 10 do
  hs.timer.usleep(100000)
  ok, why = field()
  if ok then break end
end
if not ok then
  local app = DB.app(); local front = hs.application.frontmostApplication()
  if app and front and front:pid() == app:pid() and #DB.dialogs() == 0 then hs.eventtap.keyStroke({}, "escape") end
  return "nofocus: " .. tostring(why)
end
-- A popover opened on an existing item shows its text (the chord popover on a chord: "C"); typing would add to it
-- ("CG7sus4", 11.12.2026). Cmd+A selects the whole field on the Mac (Shift+Home does not), typing replaces it.
-- Backspace is never used: in an empty popover it deletes the item and moves on to the previous one.
hs.eventtap.keyStroke({"cmd"}, "a")
hs.timer.usleep(120000)
hs.eventtap.keyStrokes(%(text)s)
hs.timer.usleep(150000)
do
  local f = A(ax.systemWideElement(), "AXFocusedUIElement")
  local v = f and A(f, "AXValue")
  if v ~= nil and tostring(v) ~= %(text)s then
    -- Escape is no way out either: the chord popover takes the text on Escape. The caller starts a fresh copy.
    hs.eventtap.keyStroke({}, "escape")
    return "mismatch: the popover shows " .. tostring(v)
  end
end
%(commit)s
hs.timer.usleep(350000)
if field() then
  hs.eventtap.keyStroke({}, "escape"); hs.timer.usleep(200000)
  if field() then hs.eventtap.keyStroke({}, "escape") end
  return "stuck: the popover did not close"
end
if #DB.dialogs() > 0 then return "stuck: a dialog opened" end
return "sent"
"""


POPOVER_LEFT_LUA = """
local ax = hs.axuielement
local function A(e, k) local ok, v = pcall(function() return e:attributeValue(k) end); if ok then return v end end
-- the popover appears up to about a second after the kOK: look for 1.5 s
local f
for _ = 1, 15 do
  hs.timer.usleep(100000)
  local g = A(ax.systemWideElement(), "AXFocusedUIElement")
  if g and A(g, "AXRole") == "AXTextField" then
    local w = A(g, "AXWindow")
    if w and A(w, "AXSubrole") == "AXStandardWindow" and DB.projectName(A(w, "AXTitle")) then f = g; break end
  end
end
if not f then return "none" end
local v = tostring(A(f, "AXValue") or "")
hs.eventtap.keyStroke({}, "escape"); hs.timer.usleep(250000)
return "open:" .. v
"""


def popover_left_open(hs):
    """After a Create* command: is a popover's text field focused in the score window? Escapes it and returns
    what it showed; None when no popover is open (or it cannot be told)."""
    try:
        ok, msg = hs.run(POPOVER_LEFT_LUA, 15, dorico=False)
    except Exception:  # noqa: BLE001
        return None
    msg = str(msg).strip()
    return msg[5:] if ok and msg.startswith("open:") else None


def _lua_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def apply_popover(hs, kind, text):
    """Apply a Dorico popover input via direct Remote Control Create* API or keyboard shortcut fallback."""
    if kind in DIRECT_COMMANDS:
        cmd, param = DIRECT_COMMANDS[kind]
        url = SEL.cmd_url(cmd, **{param: text})
        res = (hs.remote([{"command": url}], timeout=20) or [{}])[0] or {}
        if res.get("code") == "kOK":
            # A value Dorico does not understand is answered kOK too, but it leaves the (empty) popover open in
            # the score, and every later command went in behind it (NoteInput.CreateBarLine?Value=single thick,
            # 11.12.2026): Escape it and report the value as not taken.
            left = popover_left_open(hs)
            if left is not None:
                return {"ok": False, "via": "remote", "command": url, "rejected": True,
                        "detail": "not taken: Dorico opened the popover (%r)" % left}
            return {"ok": True, "via": "remote", "command": url}

    if kind not in SHORTCUTS:
        return {"ok": False, "via": "unsupported", "error": "unknown popover kind %s" % kind}

    mods, key = SHORTCUTS[kind]
    mod_tbl = "{" + ",".join(_lua_str(m) for m in sorted(mods)) + "}"
    # Text (Shift+X) is a multi-line editor: Return is a new line there, Cmd+Return enters the text.
    commit = "hs.eventtap.keyStroke({'cmd'}, 'return')" if kind in MULTILINE_KINDS else "hs.eventtap.keyStroke({}, 'return')"
    lua = KEYBOARD_LUA % {"mods": mod_tbl, "key": _lua_str(key), "text": _lua_str(text), "commit": commit}
    ok, msg = hs.run(lua, 25)
    detail = str(msg).strip()
    # Only "sent" is a result. Anything else: nothing was typed into the score (no focus), or the popover did not
    # close (stuck) — the caller starts again from a fresh copy, because the state of Dorico is not known.
    return {"ok": bool(ok) and detail == "sent", "via": "keyboard", "detail": detail,
            "needs_reset": not detail.startswith("sent")}
