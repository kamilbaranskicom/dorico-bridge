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
    lua = (
        "DB.activate()\n"
        "hs.timer.usleep(120000)\n"
        "hs.eventtap.keyStroke(%s, %s)\n"
        "hs.timer.usleep(220000)\n"
        "hs.eventtap.keyStrokes(%s)\n"
        "hs.timer.usleep(120000)\n"
        "hs.eventtap.keyStroke({}, 'return')\n"
        "hs.timer.usleep(300000)\n"
        "return 'sent'"
    ) % (mod_tbl, _lua_str(key), _lua_str(text))
    ok, msg = hs.run(lua, 25)
    return {"ok": bool(ok), "via": "keyboard", "detail": str(msg).strip()}
