"""Engraving, layout and notation options through the Remote Control API: which values to try, how to write a
value in a command, the command that sets an option, and comparing read-back values (KNOWLEDGE LIVE-37 to LIVE-39)."""
import os
from fractions import Fraction

KINDS = {"engraving": "kEngraving", "layout": "kLayout", "notation": "kNotation"}
SKIPPED_TYPES = ("EntityID", "kPositionOnStave", "kPun", "kIntervalDegree", "kOptionalValue")
# Setting customPlayerOrder through Project.Layout.SetOptions crashes Dorico 6.2.40 (KNOWLEDGE LIVE-38).
SKIPPED_PATHS = frozenset({"customPlayerOrder"})


def _num(s):
    try:
        return Fraction(str(s).strip())
    except (ValueError, ZeroDivisionError):
        return None


def _rat(f):
    f = Fraction(f)
    return str(f.numerator) if f.denominator == 1 else "%d/%d" % (f.numerator, f.denominator)


def trial_values(opt):
    """A few values worth trying for one option from getoptions: every other enum value, the other bool,
    half and double of a number (1 and 1/2 for zero), a sample string. [] = not tried (entity ids and the like)."""
    t, cur = opt.get("valueType", ""), str(opt.get("currentValue", ""))
    if opt.get("path") in SKIPPED_PATHS or any(s in t for s in SKIPPED_TYPES):
        return []
    if t == "kEnum":
        return [v for v in opt.get("enumValues", []) if v != cur]
    if t == "kBool":
        return ["false" if cur == "true" else "true"]
    if t == "kString":
        return ["Atlas" if cur != "Atlas" else "Atlas 2"]
    x = _num(cur)
    if x is None:
        return []
    if t in ("kInt", "kInt32", "kUint8_t"):
        vals = [1, 5] if x == 0 else [int(x) // 2, int(x) * 2]
        if t == "kUint8_t":
            vals = [min(v, 255) for v in vals]
        return [str(v) for v in dict.fromkeys(vals) if v != int(x)]
    if t == "kDouble":
        vals = [Fraction(1), Fraction(1, 2)] if x == 0 else [x / 2, x * 2]
        return ["%g" % float(v) for v in vals]
    vals = [Fraction(1), Fraction(1, 2)] if x == 0 else [x / 2, x * 2]       # stave units, rationals
    return [_rat(v) for v in vals]


def encode(value_type, value):
    """A value as Dorico's command parameter syntax wants it (checked on 6.2: bool, int, string for enums,
    stave units, rationals and strings)."""
    if value_type == "kBool":
        return "{bool: %s}" % value
    if value_type in ("kInt", "kInt32", "kUint8_t"):
        return "{int: %s}" % value
    if value_type == "kDouble":
        return "{double: %s}" % value
    return '{string: "%s"}' % str(value).replace('"', '\\"')


def set_command(kind, path, value_type, value, score_id, layout_id=0, flow_id=0):
    d = 'Dictionary=list: {string: "%s"}\\, %s' % (path, encode(value_type, value))
    if kind == "engraving":
        return "Engrave.SetEngravingOptions?%s&OpenScoreID=%s" % (d, score_id)
    if kind == "layout":
        # a plain id ("3") or several ("1\\, 2"); "list: {int: 3}" is answered kOK but changes layout 0 (LIVE-38)
        ids = "\\, ".join(str(i) for i in layout_id) if isinstance(layout_id, (list, tuple)) else layout_id
        return "Project.Layout.SetOptions?%s&LayoutIDArray=%s&OpenScoreID=%s" % (d, ids, score_id)
    if kind == "notation":
        return "Project.Flow.SetNotationOptions?FlowIDArray=%s&%s&OpenScoreID=%s" % (flow_id, d, score_id)
    raise ValueError(kind)


def same(value_type, a, b):
    if str(a) == str(b):
        return True
    if value_type not in ("kEnum", "kBool", "kString"):
        x, y = _num(a), _num(b)
        if x is not None and y is not None:
            return abs(float(x) - float(y)) < 1e-6
    return False


def atlas_dir(conf, given=None):
    if given:
        return given
    if conf.get("atlas"):
        return conf["atlas"]
    share = conf.get("share")
    return os.path.join(os.path.dirname(share.rstrip("/")), "atlas") if share else None
