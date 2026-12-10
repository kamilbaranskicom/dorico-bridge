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
    "barline": ("NoteInput.CreateBarLine", "Value"),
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
hs.eventtap.keyStrokes(%(text)s)
hs.timer.usleep(150000)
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


def _lua_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def apply_popover(hs, kind, text):
    """Apply a Dorico popover input via direct Remote Control Create* API or keyboard shortcut fallback."""
    if kind in DIRECT_COMMANDS:
        cmd, param = DIRECT_COMMANDS[kind]
        url = SEL.cmd_url(cmd, **{param: text})
        res = (hs.remote([{"command": url}], timeout=20) or [{}])[0] or {}
        if res.get("code") == "kOK":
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
