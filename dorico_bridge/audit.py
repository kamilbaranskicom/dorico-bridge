"""
Read-only musical & engraving consistency audit for a Dorico project flow.

Inspects repeat structure (D.S./Segno/To Coda/Coda/Fine/repeat barlines), dynamics coverage
(missing part dynamics, unlinked simultaneous dynamics, missing tutti dynamics), instrument
ranges (annotated when inside an ottava line), lyric alignment/hyphenation, and dangling user
library references. Never writes to the project file.
"""
import collections
from fractions import Fraction

from . import entities, lyrics, ranges

_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _issue(severity, category, where, instrument, message, **details):
    return {
        "severity": severity,
        "category": category,
        "where": where,
        "instrument": instrument,
        "message": message,
        "details": details,
    }


def _inst_label(project, iid):
    ins = project.instruments.get(iid)
    if ins is None:
        return iid
    # a kit's name can hold line breaks ("Percussion\nTriangle\n..."): one line in a report
    return " / ".join(x.strip() for x in (ins.player_name or ins.name or iid).splitlines() if x.strip())


def _audit_repeats(project):
    rep = project.repeats()
    markers = rep["markers"]
    barlines = rep["barlines"]
    issues = []

    sections = {m.kind for m in markers if not m.is_jump}
    jumps = [m for m in markers if m.is_jump]
    for j in jumps:
        where = project.where(j.position)
        if j.kind == "kDalSegno" and "kSegno" not in sections:
            issues.append(_issue(
                "error", "repeat_structure", where, "global",
                "Dal Segno jump has no Segno marker in the flow", jump=j.kind,
            ))
        elif j.kind == "kToCoda" and "kCoda" not in sections:
            issues.append(_issue(
                "error", "repeat_structure", where, "global",
                "To Coda jump has no Coda marker in the flow", jump=j.kind,
            ))
        if j.qualification == "kAlFine" and "kFine" not in sections:
            issues.append(_issue(
                "error", "repeat_structure", where, "global",
                "Repeat qualification 'al Fine' has no Fine marker in the flow",
                jump=j.kind, qualification=j.qualification,
            ))

    seen_start = False
    for b in barlines:
        if b.barline_type in ("kStartRepeat", "kEndAndStartRepeat"):
            seen_start = True
        elif b.barline_type == "kEndRepeat" and not seen_start:
            bar = project.bar_at(b.position)
            if bar.index > 1:
                issues.append(_issue(
                    "info", "repeat_structure", project.where(b.position), "global",
                    "End repeat barline at bar %s with no preceding start repeat (repeats from bar 1)" % bar.label,
                    bar=bar.label,
                ))
    return issues


def _audit_dynamics(project):
    notes = project.notes()
    dyns = project.dynamics()
    issues = []

    note_counts = collections.Counter(n.instrument_id for n in notes)
    dyn_by_inst = collections.Counter(d.instrument_id for d in dyns)
    onsets_by_pos = collections.defaultdict(set)
    for n in notes:
        onsets_by_pos[n.position].add(n.instrument_id)

    # One warning per name, not per instrument: a player's other instruments (a kit, a doubling) count as covered
    # when the player has dynamics anywhere, and several players with the same name are reported together.
    player_has_dyn = {ins.player_id for i, ins in project.instruments.items() if dyn_by_inst[i]}
    uncovered = collections.defaultdict(lambda: [0, 0])          # label -> [notes, instruments]
    for iid, ins in project.instruments.items():
        if ins.unpitched or note_counts[iid] == 0 or dyn_by_inst[iid] or ins.player_id in player_has_dyn:
            continue
        u = uncovered[_inst_label(project, iid)]
        u[0] += note_counts[iid]
        u[1] += 1
    for label, (count, n_inst) in sorted(uncovered.items()):
        issues.append(_issue(
            "warning", "dynamics_coverage", "", label,
            "%s %d note(s) with no dynamic markings in the flow" % (
                "Instrument plays" if n_inst == 1 else "%d instruments of this name play" % n_inst, count),
            note_count=count, instruments=n_inst,
        ))

    # Simultaneous dynamics at the same position: unlinked identical markings & tutti gaps
    at_pos = collections.defaultdict(list)
    for d in dyns:
        if d.kind in ("immediate", "force"):
            at_pos[d.position].append(d)

    for pos in sorted(at_pos):
        group = at_pos[pos]
        where = project.where(pos)
        by_marking = collections.defaultdict(list)
        for d in group:
            by_marking[d.marking].append(d)
        for marking, ds in by_marking.items():
            insts = sorted({_inst_label(project, x.instrument_id) for x in ds})
            if len(insts) >= 2 and len({x.group_id for x in ds}) > 1:
                issues.append(_issue(
                    "info", "dynamics_coverage", where, ", ".join(insts),
                    "Unlinked simultaneous %r dynamics across %d instruments" % (marking, len(insts)),
                    marking=marking, instruments=insts,
                ))

        dyn_insts = {x.instrument_id for x in group}
        starting_pitched = {iid for iid in onsets_by_pos.get(pos, ())
                            if iid in project.instruments and not project.instruments[iid].unpitched}
        active_with_dyn = starting_pitched & dyn_insts
        if len(starting_pitched) >= 4 and len(active_with_dyn) >= 3:
            missing = sorted(_inst_label(project, iid) for iid in (starting_pitched - dyn_insts))
            if missing and len(active_with_dyn) * 4 >= len(starting_pitched) * 3:
                issues.append(_issue(
                    "warning", "dynamics_coverage", where, ", ".join(missing),
                    "%d/%d active instruments have an immediate dynamic here; missing on: %s" % (
                        len(active_with_dyn), len(starting_pitched), ", ".join(missing)),
                    missing_instruments=missing, active_count=len(starting_pitched),
                ))
    return issues


def _audit_ranges(project):
    ottavas_by_inst = collections.defaultdict(list)
    for o in project.ottavas():
        ottavas_by_inst[o.instrument_id].append(o)
    r = ranges.check_ranges(project, include_warnings=True)
    issues = []
    for item in r["issues"]:
        iid = item["instrument_id"]
        pos = Fraction(str(item["position"])).limit_denominator(1024)
        active_ott = [o.shift for o in ottavas_by_inst.get(iid, ()) if o.position <= pos < o.position + o.duration]
        msg = "%s bars %s: %d note(s) outside %s range %s (worst %s)" % (
            item["instrument"], item["bars"], item["notes_out_of_range"],
            "advanced" if item["severity"] == "error" else "standard",
            "-".join(item["standard_range"]), item["worst"],
        )
        if active_ott:
            msg += " [within %s line]" % ", ".join(active_ott)
        issues.append(_issue(
            item["severity"], "ranges", item["first"], item["instrument"], msg,
            bars=item["bars"], worst=item["worst"], ottava=active_ott,
            proposals=[p["text"] for p in item.get("proposals", [])[:2]],
        ))
    return issues


def _audit_lyrics(project):
    issues = []
    if not project.doc.find("LyricEventDefinition", project.flow):
        return issues
    for orph in lyrics.orphan_syllables(project):
        issues.append(_issue(
            "warning", "lyrics", orph["where"], orph["player"],
            "Orphan syllable %r has no note starting at %s" % (orph.get("text") or "", orph["where"]),
            event=orph.get("event"), next_note=orph.get("next_note"),
        ))
    for hyph in lyrics.hyphenation_issues(project):
        issues.append(_issue(
            "warning", "lyrics", hyph["where"], hyph["player"],
            hyph["problem"], line=hyph.get("line"), event=hyph.get("event_id"),
        ))
    return issues


def _audit_library_refs(project):
    """User-library entities the project names but does not store. Used directly (a layout's page set, an
    endpoint) -> a warning per id: Dorico falls back to a default. Named inside other library definitions (drum kit
    maps, kit definitions, score orders, instrument families) -> one info line per kind of definition: harmless
    while nothing in the music uses them. score.dtn and scorelibrary.dtn hold the same definitions; count once."""
    direct, inside = collections.defaultdict(set), collections.defaultdict(set)
    for ref in entities.check_references(project.path):
        owner = ref["owner"] or ""
        if owner:
            inside[owner.split(".")[0]].add((ref["id"], ref["attribute"]))
        else:
            direct[ref["id"]].add((ref["member"], ref["attribute"]))
    issues = []
    for eid, where in sorted(direct.items()):
        attrs = sorted({a for _, a in where})
        issues.append(_issue(
            "warning", "library_references", sorted({m for m, _ in where})[0], ", ".join(attrs),
            "Dangling user library reference %r (%s): Dorico uses its default instead" % (eid, ", ".join(attrs)),
            id=eid, attributes=attrs,
        ))
    for kind, refs in sorted(inside.items()):
        ids = sorted({i for i, _ in refs})
        issues.append(_issue(
            "info", "library_references", "", kind,
            "%d user-library id(s) named inside %s definitions but not stored, e.g. %s (harmless unless used)"
            % (len(ids), kind, ids[0]),
            ids=ids[:20], count=len(ids),
        ))
    return issues


def audit_score(project, include_ranges=True, include_lyrics=True):
    """Run read-only musical & engraving consistency checks on a single Project flow."""
    issues = []
    if project.flow is not None:
        issues.extend(_audit_repeats(project))
        issues.extend(_audit_dynamics(project))
        if include_ranges:
            issues.extend(_audit_ranges(project))
        if include_lyrics:
            issues.extend(_audit_lyrics(project))
    issues.extend(_audit_library_refs(project))
    issues.sort(key=lambda x: (_SEVERITY_ORDER.get(x["severity"], 9), x["category"], x["instrument"], x["where"]))
    return {
        "file": project.path,
        "flow_index": project.flow_index,
        "flow_name": project.flow_name,
        "summary": {
            "errors": sum(1 for i in issues if i["severity"] == "error"),
            "warnings": sum(1 for i in issues if i["severity"] == "warning"),
            "info": sum(1 for i in issues if i["severity"] == "info"),
        },
        "issues": issues,
    }


def format_audit(report):
    """Render audit_score() result as compact human-readable lines."""
    s = report["summary"]
    lines = [
        "Score audit (%s): %d error(s), %d warning(s), %d info"
        % (report["flow_name"] or "template", s["errors"], s["warnings"], s["info"])
    ]
    for it in report["issues"]:
        loc = (" @ %s" % it["where"]) if it["where"] else ""
        lines.append("[%s] (%s) %s%s: %s" % (
            it["severity"].upper(), it["category"], it["instrument"], loc, it["message"]
        ))
    return "\n".join(lines)
