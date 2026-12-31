"""Engraving, layout and notation options through the Remote Control API: which values to try, how to write a
value in a command, the command that sets an option, and comparing read-back values (KNOWLEDGE LIVE-37 to LIVE-39);
checking a value before it is sent, because Dorico refuses none (LIVE-93)."""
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


INT_TYPES = ("kInt", "kInt32", "kUint8_t")
FRACTION_TYPES = ("kStaveUnit", "kRationalInt32")


def check_value(opt, value):
    """The value written the way Dorico reads it right, or ValueError. Dorico itself refuses no string: a bool that
    is not exactly "true" becomes false, a decimal stave unit is cut to a whole number, an enum name that does not
    exist becomes the first of the list (KNOWLEDGE LIVE-93). `opt` is the option as getoptions lists it (valueType,
    enumValues). Values of the other types (strings, entity ids, lists) are passed on unchanged."""
    t = opt.get("valueType", "")
    if isinstance(value, bool):
        value = "true" if value else "false"
    s = str(value).strip()
    if t == "kBool":
        if s.lower() in ("true", "false"):
            return s.lower()
        raise ValueError("a bool option takes true or false, not %r" % (value,))
    if t == "kEnum":
        names = opt.get("enumValues") or []
        if s in names or not names:
            return s
        close = [n for n in names if n.lower() in (s.lower(), "k" + s.lower())]
        if len(close) == 1:
            return close[0]
        raise ValueError("%r is not a value of this option; it takes %s" % (value, ", ".join(names)))
    if t in INT_TYPES or t == "kDouble" or t in FRACTION_TYPES:
        x = _num(s.replace(",", ".")) if s.count(",") <= 1 else None
        if x is None:
            raise ValueError("%r is not a number" % (value,))
        if t in INT_TYPES:
            if x.denominator != 1:
                raise ValueError("this option takes a whole number, not %r" % (value,))
            if t == "kUint8_t" and not 0 <= x <= 255:
                raise ValueError("this option takes 0 to 255, not %r" % (value,))
            return str(int(x))
        if t == "kDouble":
            return ("%.6f" % float(x)).rstrip("0").rstrip(".") or "0"
        return _rat(x)                          # 0.9 -> 9/10: Dorico cuts a decimal at the point
    return str(value)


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
