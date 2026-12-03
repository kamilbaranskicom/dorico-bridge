"""
Range check with optional "what if transposed" and concrete repair proposals.

Severity
  error    outside the instrument's advanced range (not playable / unsafe)
  warning  outside the standard range but inside the advanced range (professional players only)

Proposals for each problem passage (ranked):
  octave        move the whole phrase an octave so it sits in the standard range
  swap          exchange lines with another instrument of the same family that plays at the same time,
                if both lines then fit both standard ranges ("re-voice inside the section")
  reassign      give the phrase to an instrument of the same family that is resting there
  octave_notes  last resort: move only the offending notes an octave
"""
from fractions import Fraction

from .model import pitch_name

SEVERITY_ORDER = {"error": 0, "warning": 1}


def label(inst):
    """Players are unique ('Trombone 2'); instrument names are not ('Trombone')."""
    return inst.player_name if inst.player_name else inst.name


def _in(rng, p):
    return rng is not None and rng[0] <= p <= rng[1]


def _fits(rng, pitches):
    return rng is not None and all(rng[0] <= p <= rng[1] for p in pitches)


def _phrases(notes, project):
    """Split one instrument's notes into phrases: a rest of at least a full bar ends a phrase."""
    out, cur, last_end = [], [], None
    for n in sorted(notes, key=lambda n: n.position):
        if cur and n.position - last_end >= project.bar_at(last_end).length:
            out.append(cur)
            cur = []
        cur.append(n)
        last_end = n.end if last_end is None else max(last_end, n.end)
    if cur:
        out.append(cur)
    return out


def check_ranges(project, transpose=0, instruments=None, include_warnings=True):
    """
    transpose: semitones applied before checking (e.g. -3 = minor third down). The file is not changed.
    Returns a dict with 'issues' (one per problem passage) and per-instrument statistics.
    """
    by_inst = {}
    for n in project.notes():
        by_inst.setdefault(n.instrument_id, []).append(n)
    insts = {i.id: i for i in project.instruments.values()
             if not i.unpitched and i.standard_range and (instruments is None or i.id in instruments or i.name in instruments)}
    T = transpose

    def P(n):
        return n.pitch + T

    issues, stats = [], []
    phrases_of = {iid: _phrases(ns, project) for iid, ns in by_inst.items()}
    for iid, inst in insts.items():
        notes = by_inst.get(iid, [])
        if not notes:
            continue
        lo, hi = min(P(n) for n in notes), max(P(n) for n in notes)
        stats.append({"instrument": label(inst), "instrument_type": inst.name, "lowest": pitch_name(lo),
                      "highest": pitch_name(hi), "standard_range": [pitch_name(x) for x in inst.standard_range],
                      "advanced_range": [pitch_name(x) for x in inst.advanced_range] if inst.advanced_range else None})
        for ph in phrases_of[iid]:
            bad = []
            for n in ph:
                if not _in(inst.standard_range, P(n)):
                    sev = "warning" if _in(inst.advanced_range, P(n)) else "error"
                    if sev == "warning" and not include_warnings:
                        continue
                    bad.append((n, sev))
            if not bad:
                continue
            ph_pitches = [P(n) for n in ph]
            start, end = ph[0].position, max(n.end for n in ph)
            sev = min((s for _, s in bad), key=SEVERITY_ORDER.get)
            worst = max(bad, key=lambda x: max(inst.standard_range[0] - P(x[0]), P(x[0]) - inst.standard_range[1]))[0]
            issue = {
                "instrument": label(inst), "instrument_type": inst.name, "instrument_id": iid, "severity": sev, "position": float(bad[0][0].position),
                "bars": "%s-%s" % (project.bar_at(bad[0][0].position).label, project.bar_at(bad[-1][0].position).label),
                "first": project.where(bad[0][0].position), "section": project.section_at(bad[0][0].position),
                "notes_out_of_range": len(bad),
                "out_of_range": sorted({pitch_name(P(n)) for n, _ in bad}, key=lambda s: s),
                "worst": pitch_name(P(worst)),
                "phrase_bars": "%s-%s" % (project.bar_at(start).label, project.bar_at(end - Fraction(1, 64)).label),
                "phrase_range": [pitch_name(min(ph_pitches)), pitch_name(max(ph_pitches))],
                "standard_range": [pitch_name(x) for x in inst.standard_range],
                "proposals": _proposals(project, inst, ph, start, end, insts, by_inst, P),
            }
            issues.append(issue)
    issues.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], x["instrument"], x["position"]))
    return {"transpose_semitones": T, "issues": issues, "instruments": stats,
            "summary": {"errors": sum(1 for i in issues if i["severity"] == "error"),
                        "warnings": sum(1 for i in issues if i["severity"] == "warning")}}


def _proposals(project, inst, phrase, start, end, insts, by_inst, P):
    pitches = [P(n) for n in phrase]
    bars = "%s-%s" % (project.bar_at(start).label, project.bar_at(end - Fraction(1, 64)).label)
    out = []
    for k, word in ((-12, "down"), (12, "up")):
        if _fits(inst.standard_range, [p + k for p in pitches]):
            out.append({"type": "octave", "text": "Move %s bars %s an octave %s (phrase becomes %s-%s)." % (
                label(inst), bars, word, pitch_name(min(pitches) + k), pitch_name(max(pitches) + k)),
                "instrument": label(inst), "bars": bars, "semitones": k})
    for oid, other in insts.items():
        if oid == inst.id or other.family != inst.family:
            continue
        theirs = [n for n in by_inst.get(oid, []) if n.position < end and n.end > start]
        if theirs:
            tp = [P(n) for n in theirs]
            if _fits(other.standard_range, pitches) and _fits(inst.standard_range, tp):
                out.append({"type": "swap", "text": "Swap lines of %s and %s in bars %s (re-voice inside the section)." % (
                    label(inst), label(other), bars), "instrument": label(inst), "with": label(other), "bars": bars})
        elif _fits(other.standard_range, pitches):
            out.append({"type": "reassign", "text": "Give bars %s to %s, which is resting there." % (bars, label(other)),
                        "instrument": label(inst), "to": label(other), "bars": bars})
    bad = [n for n in phrase if not _in(inst.standard_range, P(n))]
    if bad:
        k = -12 if P(bad[0]) > inst.standard_range[1] else 12
        if all(_in(inst.standard_range, P(n) + k) for n in bad):
            out.append({"type": "octave_notes", "text": "Last resort: move only the %d out-of-range note(s) an octave %s." % (
                len(bad), "down" if k < 0 else "up"), "instrument": label(inst), "semitones": k,
                "positions": [project.where(n.position) for n in bad][:20]})
    order = {"octave": 0, "swap": 1, "reassign": 2, "octave_notes": 3}
    out.sort(key=lambda x: order[x["type"]])
    return out


def format_report(result):
    T = result["transpose_semitones"]
    lines = ["Range check%s: %d error(s), %d warning(s)" % (
        " after transposing %+d semitone(s)" % T if T else "", result["summary"]["errors"], result["summary"]["warnings"])]
    for i in result["issues"]:
        lines.append("")
        lines.append("[%s] %s bars %s%s: %d note(s) out of range %s, worst %s; phrase %s spans %s-%s" % (
            i["severity"].upper(), i["instrument"], i["bars"],
            " in %s" % i["section"] if i["section"] else "", i["notes_out_of_range"],
            "-".join(i["standard_range"]), i["worst"], i["phrase_bars"], *i["phrase_range"]))
        if not i["proposals"]:
            lines.append("    no automatic proposal - needs re-arranging")
        for p in i["proposals"]:
            lines.append("    - " + p["text"])
    return "\n".join(lines)


def compare_transpositions(project, candidates=(-3, 9, -15)):
    """How many problems each global transposition would cause (e.g. a minor third down vs a major sixth up)."""
    out = []
    for t in candidates:
        r = check_ranges(project, transpose=t)
        out.append({"transpose_semitones": t, **r["summary"],
                    "instruments_affected": sorted({i["instrument"] for i in r["issues"]})})
    return out
