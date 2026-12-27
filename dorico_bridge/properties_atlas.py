"""Block 5: systematically probe Dorico Properties panel switches/values via Remote Control + file diff."""

import json
import os
import subprocess
import sys
import time

from . import experiments as X
from . import select as SEL
from . import sweep as S

DEFAULT_CONTEXTS = [
    ("F08-chords.dorico", "write", "notes"),
    ("F08-chords.dorico", "engrave", "notes"),
    ("F08-chords.dorico", "write", "chord_symbols"),
    ("A1-lyrics-percussion.dorico", "write", "lyrics"),
    ("A1-lyrics-percussion.dorico", "write", "notes"),
    ("A2-cues-divisi-harp.dorico", "write", "cues"),
    ("A2-cues-divisi-harp.dorico", "write", "dynamics"),
    ("A3-chords-evergreen.dorico", "write", "chord_symbols"),
    ("A4-bigband-slashes.dorico", "write", "slurs"),
    ("A5-voltas-barnums.dorico", "write", "rehearsal_marks"),
    ("A5-voltas-barnums.dorico", "write", "tempos"),
    ("A6-tablature-bends.dorico", "write", "playing_techniques"),
    ("F09-cross-staff.dorico", "write", "clefs"),
    ("F02-flute.dorico", "write", "time_signatures"),
    ("F02-flute.dorico", "write", "key_signatures"),
]


def test_values_for(prop):
    """Return safe probe values for a Dorico property entry from getproperties."""
    vt = prop.get("valueType") or ""
    enums = prop.get("enumValues") or []
    if enums:
        return list(enums[:3])
    if vt == "kBool":
        return ["true", "false"]
    if vt == "kBoolAsNull":
        return ["true"]
    if vt in ("kInt", "kPlaybackTicks"):
        return ["2"]
    if vt in ("kDouble", "kFloat", "kStaveUnit", "kFraction"):
        return ["1.5"] if vt in ("kDouble", "kFloat") else ["1/2"]
    if vt == "kRangeString":
        return ["1"]
    if vt in ("kString",):
        return ["Atlas"]
    if vt == "kNull":
        return ["true"]
    return ["1"]


def set_property(hs, prop_name, value=None, enable=True, scope=None):
    """Enable and/or change a property on the current Dorico selection and return updated getproperties."""
    cmds = []
    if scope == "local":
        cmds.append("Edit.PropertiesSetLocal")
    elif scope == "global":
        cmds.append("Edit.PropertiesSetGlobal")
    if enable is not None:
        cmds.append(SEL.cmd_url("UI.InvokePropertyEnableSwitch", Type=prop_name, Value="true" if enable else "false"))
    if value is not None:
        cmds.append(SEL.cmd_url("UI.InvokePropertyChangeValue", Type=prop_name, Value=value))
    if cmds:
        hs.run_each(cmds, wait=4)
    return SEL.get_properties(hs)
