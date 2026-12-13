"""Block 4 primitive: deterministic selection and Properties inspection in Dorico via Remote Control + Hammerspoon."""

import time

MODES = {
    "setup": "Window.SwitchMode?WindowMode=kSetupMode",
    "write": "Window.SwitchMode?WindowMode=kWriteMode",
    "engrave": "Window.SwitchMode?WindowMode=kEngraveMode",
    "play": "Window.SwitchMode?WindowMode=kPlayMode",
    "print": "Window.SwitchMode?WindowMode=kPrintMode",
}

FILTERS = {
    "all": None,
    "notes": "Filter.NotesAndChords",
    "chords": "Filter.NotesAndChords",
    "rests": "Filter.Rests",
    "dynamics": "Filter.Dynamics",
    "immediate_dynamics": "Filter.ImmediateDynamics",
    "gradual_dynamics": "Filter.GradualDynamics",
    "lyrics": "Filter.Lyrics",
    "chord_symbols": "Filter.ChordSymbols",
    "clefs": "Filter.Clefs",
    "time_signatures": "Filter.TimeSignatures",
    "meters": "Filter.TimeSignatures",
    "key_signatures": "Filter.KeySignatures",
    "tempos": "Filter.Tempo",
    "slurs": "Filter.Slurs",
    "text": "Filter.Text",
    "playing_techniques": "Filter.PlayingTechniques",
    "tuplets": "Filter.Tuplets",
    "breaks": "Filter.Breaks",
    "system_breaks": "Filter.SystemBreaks",
    "frame_breaks": "Filter.FrameBreaks",
    "rehearsal_marks": "Filter.RehearsalMarks",
    "repeat_endings": "Filter.RepeatEndings",
    "repeat_markers": "Filter.RepeatMarkers",
    "ornaments": "Filter.OrnamentsAndTrills",
    "arpeggios": "Filter.ArpeggioSigns",
    "cues": "Filter.Cues",
    "glissandos": "Filter.GlissandoLines",
    "holds": "Filter.HoldsAndPauses",
    "pedal_lines": "Filter.PedalLines",
    "octave_lines": "Filter.OctaveLines",
    "guitar_bends": "Filter.GuitarBends",
}


def cmd_url(name, **params):
    """Build a Dorico Remote Control command string: Name?Param=value&Param2=value.

    Values go in exactly as typed, NOT URL-encoded: Dorico does not decode them, so "Tempo%20di%20gavotte"
    was written into the score literally (10 December 2026; values with spaces and lists as in LIVE-38).
    '&' and line breaks cannot be inside a value."""
    parts = []
    for k, v in params.items():
        if v is None:
            continue
        v = str(v)
        if "&" in v or "\n" in v or "\r" in v:
            raise ValueError("%s: '&' or a line break cannot be sent in a Remote Control value: %r" % (k, v))
        parts.append("%s=%s" % (k, v))
    return "%s?%s" % (name, "&".join(parts)) if parts else name


def get_status(hs):
    """Query Dorico getstatus over the Remote Control API."""
    res = hs.remote([{"message": "getstatus"}])
    return (res[0] if res else None) or {}


def get_properties(hs, retries=3):
    """Query Dorico getproperties over the Remote Control API for the current selection."""
    last = {}
    for _ in range(retries):
        res = hs.remote([{"message": "getproperties"}])
        msg = (res[0] if res else None) or {}
        if msg.get("message") == "propertieslist" or "properties" in msg:
            return {
                "openScoreID": msg.get("openScoreID"),
                "currentScope": msg.get("currentScope") or "",
                "eventTypes": msg.get("eventTypes") or [],
                "properties": msg.get("properties") or [],
            }
        last = msg
        time.sleep(0.15)
    return {
        "openScoreID": last.get("openScoreID"),
        "currentScope": last.get("currentScope") or "",
        "eventTypes": last.get("eventTypes") or [],
        "properties": last.get("properties") or [],
        "raw": last,
    }


def goto(hs, flow_id=0, position=None, end_position=None, instrument_id=None, rehearsal_mark=None):
    """Navigate selection/cursor to a flow, rhythmic position/range, or rehearsal mark."""
    cmds = []
    if flow_id is not None:
        cmds.append(cmd_url("Edit.GoToFlow", FlowID=flow_id))
    if rehearsal_mark is not None:
        cmds.append(cmd_url("Edit.GoToRehearsalMark", FlowID=flow_id or 0, Index=rehearsal_mark))
    elif position is not None:
        cmds.append(cmd_url(
            "Edit.GoToLocation",
            Position=position,
            FlowID=0 if flow_id is None else flow_id,
            EndPosition=end_position,
            ScoreInstrumentID=instrument_id,
        ))
    if cmds:
        hs.run_each(cmds, wait=4)
    return get_status(hs)


def select(hs, kind="all", mode="write", flow_id=0, position=None, end_position=None, instrument_id=None):
    """Switch mode, select elements of `kind` (in a flow/range or whole flow), and inspect properties."""
    if mode not in MODES:
        raise ValueError("unknown mode %r (expected one of %s)" % (mode, ", ".join(sorted(MODES))))
    if kind not in FILTERS:
        raise ValueError("unknown element kind %r (expected one of %s)" % (kind, ", ".join(sorted(FILTERS))))

    hs.command(MODES[mode], via="remote")
    cmds = ["Edit.SelectNone"]
    if position is not None:
        cmds.append(cmd_url(
            "Edit.GoToLocation",
            Position=position,
            FlowID=0 if flow_id is None else flow_id,
            EndPosition=end_position,
            ScoreInstrumentID=instrument_id,
        ))
    else:
        if flow_id is not None:
            cmds.append(cmd_url("Edit.GoToFlow", FlowID=flow_id))
        cmds.append("Edit.SelectAll")
    flt = FILTERS[kind]
    if flt:
        cmds.append(flt)
    hs.run_each(cmds, wait=4)
    status = get_status(hs)
    props = get_properties(hs)
    return {
        "ok": bool(status.get("hasSelection")) or bool(props.get("properties")),
        "kind": kind,
        "mode": mode,
        "hasSelection": bool(status.get("hasSelection")),
        "selectedEventType": status.get("selectedEventType") or "",
        "currentScope": props.get("currentScope") or "",
        "eventTypes": props.get("eventTypes") or [],
        "properties": props.get("properties") or [],
        "count": len(props.get("properties") or []),
    }
