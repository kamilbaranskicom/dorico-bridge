"""Block 8: High-level Setup mode operations via Dorico Remote Control API + live verification."""

import os
import time

from . import status as DB
from . import experiments as X
from . import select as SEL
from . import sweep as S


def _switch_setup(hs):
    hs.command(SEL.MODES["setup"], via="remote")


def get_flows(hs):
    """Return flows list from RemoteControl getflows."""
    res = (hs.remote([{"message": "getflows"}]) or [{}])[0] or {}
    return res.get("flows") or []


def get_layouts(hs):
    """Return layouts list from RemoteControl getlayouts."""
    res = (hs.remote([{"message": "getlayouts"}]) or [{}])[0] or {}
    return res.get("layouts") or []


def get_library_collections(hs):
    """Return library collection names from RemoteControl getlibrarycollections."""
    res = (hs.remote([{"message": "getlibrarycollections"}]) or [{}])[0] or {}
    return res.get("collections") or []


def get_library_entities(hs, collection):
    """Return library entities for `collection` via getlibraryentities."""
    res = (hs.remote([{"message": "getlibraryentities", "collection": collection}]) or [{}])[0] or {}
    return res.get("libraryentities") or []            # LIVE-89


def _send_one(hs, url):
    r = (hs.remote([{"command": url}], timeout=30) or [{}])[0] or {}
    return {"command": url, "code": r.get("detail") or r.get("code") or "?", "ok": r.get("code") == "kOK"}


def new_flow(hs, name=None):
    _switch_setup(hs)
    before = {f.get("flowID") for f in get_flows(hs) if "flowID" in f}
    res = _send_one(hs, "Project.Flow.New")
    if name and res["ok"]:
        after = [f for f in get_flows(hs) if f.get("flowID") not in before]
        fid = after[-1]["flowID"] if after else (len(before))
        res["rename"] = rename_flow(hs, fid, name)
        res["flowID"] = fid
    return res


def rename_flow(hs, flow_id, name):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Flow.Rename", FlowID=flow_id, Name=name))


def duplicate_flow(hs, flow_id):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Flows.Duplicate", FlowIDArray=flow_id))


def reorder_flow(hs, flow_id, direction="right"):
    _switch_setup(hs)
    mapping = {
        "left": "Project.Flows.MoveLeftOne",
        "right": "Project.Flows.MoveRightOne",
        "start": "Project.Flows.MoveToStart",
        "end": "Project.Flows.MoveToEnd",
    }
    if direction not in mapping:
        raise ValueError("unknown flow direction: %s" % direction)
    return _send_one(hs, SEL.cmd_url(mapping[direction], FlowIDArray=flow_id))


def new_layout(hs, name=None):
    _switch_setup(hs)
    before = {l.get("layoutID") for l in get_layouts(hs) if "layoutID" in l}
    res = _send_one(hs, "Project.Layout.New")
    if name and res["ok"]:
        after = [l for l in get_layouts(hs) if l.get("layoutID") not in before]
        lid = after[-1]["layoutID"] if after else len(before)
        res["rename"] = rename_layout(hs, lid, name)
        res["layoutID"] = lid
    return res


def rename_layout(hs, layout_id, name):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Layout.Rename", LayoutID=layout_id, Name=name))


def duplicate_layout(hs, layout_id, name=None):
    _switch_setup(hs)
    before = {l.get("layoutID") for l in get_layouts(hs) if "layoutID" in l}
    res = _send_one(hs, SEL.cmd_url("Project.Layouts.Duplicate", LayoutIDArray=layout_id))
    if name and res["ok"]:
        after = [l for l in get_layouts(hs) if l.get("layoutID") not in before]
        lid = after[-1]["layoutID"] if after else len(before)
        res["rename"] = rename_layout(hs, lid, name)
        res["layoutID"] = lid
    return res


def include_flows(hs, layout_ids, flow_ids):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Layouts.IncludeFlows", LayoutIDArray=layout_ids, FlowIDArray=flow_ids))


def exclude_flows(hs, layout_ids, flow_ids):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Layouts.ExcludeFlows", LayoutIDArray=layout_ids, FlowIDArray=flow_ids))


def include_players(hs, layout_ids, player_ids):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Layouts.IncludePlayers", LayoutIDArray=layout_ids, PlayerIDArray=player_ids))


def exclude_players(hs, layout_ids, player_ids):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Layouts.ExcludePlayers", LayoutIDArray=layout_ids, PlayerIDArray=player_ids))


def propagate_formatting(hs, layout_ids):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Layouts.PropagateFormatting", LayoutIDArray=layout_ids))


def rename_player(hs, player_id, name, short_name=None):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Player.Rename", PlayerID=player_id, Name=name, ShortName=short_name))


def set_player_soloist(hs, player_id, soloist=True):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Player.SetAsSoloist", PlayerID=player_id, Set="true" if soloist else "false"))


def add_player_to_all_flows(hs, player_id):
    _switch_setup(hs)
    return _send_one(hs, SEL.cmd_url("Project.Player.AddToAllFlows", PlayerID=player_id))


def new_solo_player(hs):
    _switch_setup(hs)
    return _send_one(hs, "Project.SoloPlayer.New")


def new_section_player(hs):
    _switch_setup(hs)
    return _send_one(hs, "Project.SectionPlayer.New")


def new_player_group(hs, name=None):
    _switch_setup(hs)
    res = _send_one(hs, "Project.PlayerGroup.New")
    return res


def sort_players(hs):
    _switch_setup(hs)
    return _send_one(hs, "Project.Players.Sort")


def verify_setup_ops(hs, atlas, fixtures_dir, work_dir, www=None, fixture="F10-ensemble.dorico", log=print):
    """Run live end-to-end verification of Setup workflows on a temp copy and save results."""
    setup_dir = os.path.join(atlas, "setup")
    os.makedirs(setup_dir, exist_ok=True)
    lab = X.Lab(hs, fixtures_dir, work_dir)
    bench = lab.bench(fixture)
    results = []

    try:
        bench.open()
        flows_0 = get_flows(hs)
        layouts_0 = get_layouts(hs)
        colls = get_library_collections(hs)
        ok_s, _ = bench._save()
        before = bench._snap("before") if ok_s else {}

        checks = [
            ("new_flow", lambda: new_flow(hs, name="Verse 2")),
            ("new_layout", lambda: new_layout(hs, name="Conductor Cue")),
            ("rename_layout", lambda: rename_layout(hs, layouts_0[0]["layoutID"] if layouts_0 else 0, "Conductor Score")),
            ("new_solo_player", lambda: new_solo_player(hs)),
            ("new_player_group", lambda: new_player_group(hs)),
        ]
        for label, fn in checks:
            r = fn()
            ok2, _ = bench._save()
            diff_res = X.two_member_diff(before, bench._snap("after")) if (ok_s and ok2) else {}
            lines = S.changed_lines({"diff": diff_res})
            if ok2:
                before = bench._snap("after")
            results.append({"op": label, "ok": bool(r.get("ok")), "code": r.get("code"), "diff_lines": len(lines)})
            log("setup %s -> ok=%s (%d diff lines)" % (label, r.get("ok"), len(lines)))
    finally:
        try:
            hs.close_all(discard=True)
        except Exception:  # noqa: BLE001
            pass

    all_ok = bool(results) and all(r["ok"] for r in results)
    summary = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "fixture": fixture,
        "flows_initial": len(flows_0),
        "layouts_initial": len(layouts_0),
        "collections": len(colls),
        "all_ok": all_ok,
        "checks": results,
    }
    DB._atomic_json(os.path.join(setup_dir, "verification.json"), summary)
    if www and os.path.isdir(www):
        try:
            DB.update_stage(
                www, "block-8-setup-workflows",
                status="done" if all_ok else "error",
                progress="%d/%d passed" % (sum(1 for r in results if r["ok"]), len(results)),
                note="Setup API workflows live-verified on %s" % fixture,
            )
        except (OSError, ValueError):
            pass
    return summary
