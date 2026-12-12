"""
apply: bring a project to a described state, then check it.

A plan (JSON) says what the project should look like; `plan_diff` compares it with the file and lists only what
differs; `apply` changes a copy for those items (file edits, no Dorico), saves the next version and reads that
version back: whatever still differs is reported as failed (and, when a share is configured, sent to the problem
list so the cluster can find out why). Running it again changes nothing when the state already matches.

Plan keys (all optional):
  "flow": 1
  "marks":          {"25": "VERSE 1", "41": "PRE 1"}           rehearsal marks (added if missing) and suffixes
  "barlines":       {"25": "double", "33": "thick"}             barline at the start of displayed bars
  "breaks":         {"Piano": [5, 9, 45], "Flute 1": {"system": [9], "frame": [61]}}
  "layout_options": {"Piano": {"barNumberLayoutOptions/barNumberFrequency": "kEveryBar"}}   ('*' = every layout)
  "options":        {"engraving": {"path": "value"}, "notation": {...}}
  "page_size":      {"Full score": "A3", "Piano": "A4 landscape"}
  "project_info":   {"title": "...", "composer": "..."}  and  "flow_info": {"1": {"title": "..."}}
  "chords":         {"erase_background": true, "show": ["Piano"], "hide": ["Flute 1"]}
  "steps":          [{"verb": "layout.page_turns", "note": "..."}]   other verbs: listed with how to run them
"""
import json
import os
import re
from fractions import Fraction

from . import edit as ED
from . import layout as LY
from . import options as OPT
from .model import Project


def load_plan(plan):
    if isinstance(plan, dict):
        return plan
    with open(plan, encoding="utf-8") as f:
        return json.load(f)


def _suffix(s):
    s = (s or "").strip()
    return s[1:].strip() if s.startswith(":") else s


def breaks_of(p, layout_name):
    """{displayed bar: 'system'|'frame'} of the breaks in one layout."""
    d = p.doc
    lid = ED.layout_id(p, layout_name)
    lay = "steamVariantList:list: {int: %s}, {int: 0}, {bool: false}" % lid
    out = {}
    for e in ED._timebase_events(p):
        if d.name(e) == "BreakEventDefinition" and d.get(e, "layoutIDWithFrameChainID") == lay:
            label = p.bar_at(Fraction(d.get(e, "position"))).label
            out[label] = "frame" if d.get(e, "breakType") == "kFrameBreak" else "system"
    return out


def _page(p, layout):
    for l in LY.layouts(p.doc):
        if l["name"] == layout:
            return l["page"]
    raise KeyError("no layout named %r" % layout)


def plan_diff(plan, p):
    """Items of the plan with their state in the file: [{"kind", "target", "want", "have", "ok"}]."""
    plan = load_plan(plan)
    d = p.doc
    items = []

    def add(kind, target, want, have, ok=None):
        items.append({"kind": kind, "target": target, "want": want, "have": have,
                      "ok": (str(want) == str(have)) if ok is None else ok})

    marks = ED.rehearsal_marks(p)
    for bar, name in (plan.get("marks") or {}).items():
        have = marks.get(str(bar))
        add("mark", str(bar), name, have, ok=have is not None and have == name)
    bls = ED.barlines(p)
    for bar, kind in (plan.get("barlines") or {}).items():
        want = ED.BARLINES.get(str(kind).lower(), kind)
        add("barline", str(bar), want, bls.get(str(bar)))
    for lay, spec in (plan.get("breaks") or {}).items():
        spec = {"system": spec} if isinstance(spec, list) else spec
        have = breaks_of(p, lay)
        for kind in ("system", "frame"):
            for bar in spec.get(kind) or []:
                add("break", "%s @ %s" % (lay, bar), kind, have.get(str(bar)))
    for lay, opts in (plan.get("layout_options") or {}).items():
        names = LY._select(d, lay)
        for name in names:
            for path, val in opts.items():
                add("layout_option", "%s: %s" % (name, path), val, LY.get_option(d, name, path))
    for kind, opts in (plan.get("options") or {}).items():
        for path, val in opts.items():
            add("option", "%s: %s" % (kind, path), val, OPT.get_option(d, kind, path))
    for lay, size in (plan.get("page_size") or {}).items():
        have = _page(p, lay)
        want_land = "landscape" in size
        name = size.replace("landscape", "").strip()
        ok = have.split(" ")[0] == name and (("landscape" in have) == want_land)
        add("page_size", lay, size, have, ok=ok)
    info = LY.project_info(d)
    for field, val in (plan.get("project_info") or {}).items():
        add("project_info", field, val, info["project"].get(field, ""))
    for flow, fields in (plan.get("flow_info") or {}).items():
        fi = info["flows"][int(flow) - 1] if int(flow) - 1 < len(info["flows"]) else {}
        for field, val in fields.items():
            add("flow_info", "%s: %s" % (flow, field), val, fi.get(field, ""))
    ch = plan.get("chords") or {}
    if ch.get("erase_background"):
        add("chords", "erase_background", True, None, ok=False)      # no reader yet: always applied
    for mode in ("show", "hide"):
        for player in ch.get(mode) or []:
            add("chords", "%s: %s" % (player, mode), mode, None, ok=False)
    for st in plan.get("steps") or []:
        add("step", st.get("verb", "?"), st.get("note", ""), None, ok=False)
    return items


def _apply_item(p, it, plan):
    d, k = p.doc, it["kind"]
    if k == "mark":
        if it["have"] is None:
            ED.add_rehearsal_mark(p, it["target"], it["want"])
        elif not ED.set_rehearsal_mark_suffix(p, it["target"], it["want"]):
            raise KeyError("no rehearsal mark at bar %s" % it["target"])
    elif k == "barline":
        ED.set_barline(p, it["target"], it["want"])
    elif k == "break":
        lay, bar = it["target"].rsplit(" @ ", 1)
        ED.add_system_breaks(p, lay, [bar], kind="kFrameBreak" if it["want"] == "frame" else "kSystemBreak")
    elif k == "layout_option":
        lay, path = it["target"].split(": ", 1)
        LY.set_option(d, lay, path, it["want"])
    elif k == "option":
        kind, path = it["target"].split(": ", 1)
        OPT.set_option(d, kind, path, it["want"])
    elif k == "page_size":
        size = it["want"]
        LY.set_page_size(d, it["target"], size.replace("landscape", "").strip(), "landscape" in size)
    elif k == "project_info":
        LY.set_info(d, it["target"], it["want"])
    elif k == "flow_info":
        flow, field = it["target"].split(": ", 1)
        LY.set_info(d, field, it["want"], flow=int(flow))
    elif k == "chords":
        if it["target"] == "erase_background":
            ED.chords_erase_background(p)
        else:
            player, mode = it["target"].split(": ", 1)
            ED.set_chord_symbols(p, player, mode)
    else:
        raise ValueError(k)


def next_version(path):
    """X_k07.dorico -> X_k08.dorico; X.dorico -> X_k01.dorico (same folder)."""
    stem, ext = os.path.splitext(path)
    m = re.search(r"_k(\d+)$", stem)
    if m:
        n = len(m.group(1))
        return "%s_k%0*d%s" % (stem[:m.start()], n, int(m.group(1)) + 1, ext)
    return stem + "_k01" + ext


def _how(verb_id):
    try:
        from . import verbs as VB
        v = VB.verb(verb_id)
        if v:
            w = VB.choose_way(v)
            return "%s (%s): %s" % (w.get("way"), w.get("capability"), w.get("how") or "")
    except Exception:
        pass
    return "unknown verb: dorico-bridge find '%s'" % verb_id


def apply(plan, project, out=None, dry_run=False, report_problems=True):
    """Make `project` match `plan` in a new file (`out`, default: next _kNN version). Returns
    {"out", "changed", "ok", "failed", "manual"}; nothing is written when nothing differs."""
    plan = load_plan(plan)
    flow = int(plan.get("flow", 1))
    p = Project(project, flow_index=flow - 1)
    items = plan_diff(plan, p)
    res = {"project": project, "out": None, "ok": [i for i in items if i["ok"]], "changed": [], "failed": [],
           "manual": []}
    todo = [i for i in items if not i["ok"]]
    for it in todo:
        if it["kind"] == "step":
            res["manual"].append({"verb": it["target"], "note": it["want"], "how": _how(it["target"])})
            continue
        if dry_run:
            res["changed"].append(it)
            continue
        try:
            _apply_item(p, it, plan)
            res["changed"].append(it)
        except Exception as e:
            res["failed"].append(dict(it, error="%s: %s" % (type(e).__name__, e)))
    if dry_run or not res["changed"]:
        return res
    out = out or next_version(project)
    if os.path.exists(out):
        raise FileExistsError("%s exists; give another out path" % out)
    p.doc.save(out)
    res["out"] = out
    # check: read the new file back
    p2 = Project(out, flow_index=flow - 1)
    still = {(i["kind"], i["target"]) for i in plan_diff(plan, p2) if not i["ok"] and i["kind"] not in ("chords", "step")}
    for it in list(res["changed"]):
        if (it["kind"], it["target"]) in still:
            res["changed"].remove(it)
            res["failed"].append(dict(it, error="not in the saved file after the edit"))
    if report_problems and res["failed"]:
        try:
            from . import problems
            problems.report_failures(project, res["failed"], source="apply")
        except Exception:
            pass
    return res


def format_text(res):
    L = ["%s -> %s" % (res["project"], res["out"] or "(no file written)"),
         "already right: %d, changed: %d, failed: %d, other steps: %d"
         % (len(res["ok"]), len(res["changed"]), len(res["failed"]), len(res["manual"]))]
    for it in res["changed"]:
        L.append("  changed  %-13s %s: %s -> %s" % (it["kind"], it["target"], it["have"], it["want"]))
    for it in res["failed"]:
        L.append("  FAILED   %-13s %s: %s" % (it["kind"], it["target"], it["error"]))
    for m in res["manual"]:
        L.append("  step     %s %s\n           %s" % (m["verb"], m["note"], m["how"]))
    return "\n".join(L)
