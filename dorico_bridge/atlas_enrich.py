"""Block 10 (Phase II): Bilingual (EN + PL) arranger enrichment for Properties, Popovers, and Options via Ollama."""

import json
import os
import re
import time

from . import atlas as A
from . import atlas_summarize as AS
from . import dashboard as DB

ENRICH_SYSTEM_PROMPT = (
    "You build a concise music-arranger search index for Dorico 6 settings, Properties panel overrides, "
    "and Popover grammars. For every input item, output ONLY a JSON object: "
    '{"items": [{"key": "<exact input key>", "what_it_changes": "<1 concise English sentence>", '
    '"when_to_use": "<1 concise English arranger use case>", '
    '"aliases_en": ["2-4 natural English arranger search phrases"], '
    '"aliases_pl": ["2-4 natural Polish arranger search phrases"]}]}. '
    "Include every requested key verbatim. Do not invent unsupported Dorico features."
)


def _extract_keyed_items(text):
    clean = re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.S).strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", clean, flags=re.S).strip()
    try:
        data = json.loads(clean)
    except ValueError:
        m = re.search(r"(\{.*\})", clean, flags=re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return []
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return [x for x in data["items"] if isinstance(x, dict) and (x.get("key") or x.get("path"))]
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict) and (x.get("key") or x.get("path"))]
    return []


def _load_existing_keys(sum_dir):
    done = set()
    if not os.path.isdir(sum_dir):
        return done
    try:
        names = sorted(os.listdir(sum_dir))
    except OSError:
        return done
    for fname in names:
        if not fname.startswith("items") or not fname.endswith(".jsonl") or fname.startswith("."):
            continue
        p = os.path.join(sum_dir, fname)
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip().strip("\x00")
                    if not s:
                        continue
                    try:
                        rec = json.loads(s)
                    except ValueError:
                        continue
                    if isinstance(rec, dict) and rec.get("key"):
                        done.add(rec["key"])
        except OSError:
            pass
    return done


def build_enrich_queue(atlas):
    """Build deterministic deduplicated queue of Properties, Popovers, and Options from <atlas>."""
    items = []
    seen = set()

    # 1. Properties panel overrides (Block 5)
    props_doc = DB._read_json(os.path.join(atlas, "properties", "summary.json")) or {}
    for name, info in sorted((props_doc.get("items") or {}).items()):
        key = "property:" + name
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "key": key,
            "kind": "property",
            "name": name,
            "displayName": info.get("displayName") or "",
            "valueType": info.get("valueType") or "",
            "contexts": (info.get("contexts") or [])[:8],
            "changed": info.get("changed", 0),
        })

    # 2. Popover kinds & accepted syntax (Block 6)
    pop_doc = DB._read_json(os.path.join(atlas, "popovers", "summary.json")) or {}
    for kind, info in sorted((pop_doc.get("by_kind") or {}).items()):
        key = "popover:" + kind
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "key": key,
            "kind": "popover",
            "name": kind,
            "accepted": (info.get("accepted") or [])[:12],
            "trials": info.get("trials", 0),
            "changed": info.get("changed", 0),
        })

    # 3. Options Atlas (Blocks 0-3, deduplicated across options*.jsonl + api/*.json)
    summaries = {}
    sum_dir = os.path.join(atlas, "summaries")
    if os.path.isdir(sum_dir):
        for fname in sorted(os.listdir(sum_dir)):
            if not fname.startswith("options") or not fname.endswith(".jsonl") or fname.startswith("."):
                continue
            try:
                with open(os.path.join(sum_dir, fname), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        s = line.strip().strip("\x00")
                        if not s:
                            continue
                        try:
                            rec = json.loads(s)
                        except ValueError:
                            continue
                        if isinstance(rec, dict) and rec.get("path"):
                            summaries[rec["path"]] = rec
            except OSError:
                pass

    for o in AS._load_all_options(atlas):
        path = o["path"]
        key = "option:" + path
        if key in seen:
            continue
        seen.add(key)
        sm = summaries.get(path) or {}
        items.append({
            "key": key,
            "kind": "option",
            "path": path,
            "phase": o["phase"],
            "label": o.get("label") or sm.get("label") or "",
            "what_it_changes": sm.get("what_it_changes") or "",
            "when_to_use": sm.get("when_to_use") or "",
            "visible_on": (o.get("visible_on") or [])[:4],
        })

    return items


def _publish_enrich_status(www, done, total, started, now_epoch, model, finished=False, session_done=None):
    if not www or not os.path.isdir(www):
        return
    pct = round(100.0 * done / total, 1) if total else 100.0
    rem = max(0, total - done)
    elapsed = max(1.0, time.monotonic() - started)
    sd = done if session_done is None else session_done
    rate = round(sd / (elapsed / 60.0), 1) if (sd > 0 and elapsed >= 5.0) else 0.0
    eta_sec = 0 if rem == 0 else (int(round(rem / (rate / 60.0))) if rate > 0 else None)
    eta_txt = DB._format_duration(eta_sec)
    eta_at = time.strftime("%Y-%m-%d %H:%M", time.localtime(now_epoch + eta_sec)) if eta_sec else ""
    try:
        DB.publish_task(www, "atlas-enrich", {
            "id": "atlas-enrich",
            "title": "Block 10: Bilingual Atlas Enrichment (%s)" % model,
            "kind": "atlas-enrich",
            "host": A.host(),
            "state": "finished" if finished else "running",
            "total": total,
            "done": done,
            "remaining": rem,
            "pct": pct,
            "rate_per_min": rate,
            "eta_seconds": eta_sec,
            "eta_text": eta_txt,
            "eta_at": eta_at,
            "note": "Enriching Properties, Popovers & Options with EN/PL arranger aliases",
            "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
    except OSError:
        pass
    try:
        stages = DB.load_pipeline(www)
        if not any(s.get("id") == "block-10-ollama-enrich" for s in stages):
            stages.append({
                "id": "block-10-ollama-enrich",
                "title": "Block 10: Phase II Bilingual Atlas & Properties/Popovers Enrichment",
                "owner": "Mac #1 + Mac #2 (Ollama)",
                "needs_dorico": False,
                "auto_next": False,
                "status": "running",
                "progress": "",
                "eta": "",
                "note": "EN + PL arranger search aliases and Properties/Popovers docs via Ollama",
            })
            DB._atomic_json(os.path.join(www, "pipeline.json"), stages)
        DB.update_stage(
            www, "block-10-ollama-enrich",
            status="done" if finished else "running",
            progress="%d / %d (%.1f%%)" % (done, total, pct),
            rate="%.1f items/min" % rate if rate else "",
            eta=eta_txt + (" (at %s)" % eta_at if eta_at else ""),
        )
    except (OSError, ValueError):
        pass


def build_enriched_index(enrich_dir):
    """Merge all items*.jsonl shards into a deduplicated summary index JSON."""
    merged = {}
    if os.path.isdir(enrich_dir):
        for fname in sorted(os.listdir(enrich_dir)):
            if not fname.startswith("items") or not fname.endswith(".jsonl") or fname.startswith("."):
                continue
            try:
                with open(os.path.join(enrich_dir, fname), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        s = line.strip().strip("\x00")
                        if not s:
                            continue
                        try:
                            rec = json.loads(s)
                        except ValueError:
                            continue
                        if isinstance(rec, dict) and rec.get("key"):
                            merged[rec["key"]] = rec
            except OSError:
                pass
    by_kind = {}
    for rec in merged.values():
        k = rec.get("kind") or "other"
        by_kind[k] = by_kind.get(k, 0) + 1
    out = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(merged),
        "by_kind": by_kind,
        "items": merged,
    }
    try:
        DB._atomic_json(os.path.join(enrich_dir, "index.json"), out)
    except OSError:
        pass
    return out


def enrich_atlas(atlas, www=None, model="qwen3:30b-a3b", ollama_url="http://127.0.0.1:11434/api/chat",
                 batch_size=10, from_end=False, log=print, transport=None):
    """Run resumable multi-host Ollama enrichment across Properties, Popovers, and Options."""
    enrich_dir = os.path.join(atlas, "enriched")
    os.makedirs(enrich_dir, exist_ok=True)
    out_jsonl = os.path.join(enrich_dir, "items-%s.jsonl" % DB._safe_name(A.host()))

    all_items = build_enrich_queue(atlas)
    done_keys = _load_existing_keys(enrich_dir)
    todo = [it for it in all_items if it["key"] not in done_keys]
    if from_end:
        todo = list(reversed(todo))

    if transport is None:
        model = AS._resolve_model(model, ollama_url)

    total = len(all_items)
    done_count = len(done_keys)
    log("atlas enrich: %d items total (%d done, %d left%s) via %s" % (
        total, done_count, len(todo), ", from-end" if from_end else "", model))

    call = transport or (lambda payload: AS._ollama_chat(payload, url=ollama_url))
    started = time.monotonic()
    session_done = 0
    _publish_enrich_status(www, done_count, total, started, int(time.time()), model, finished=not todo, session_done=0)

    for i in range(0, len(todo), batch_size):
        done_keys = _load_existing_keys(enrich_dir)
        batch = [it for it in todo[i:i + batch_size] if it["key"] not in done_keys]
        if not batch:
            continue
        prompt = json.dumps(batch, ensure_ascii=False, indent=1)
        payload = {
            "model": model,
            "stream": False,
            "format": "json",
            "think": False,
            "options": {"temperature": 0.1, "num_ctx": 8192},
            "messages": [
                {"role": "system", "content": ENRICH_SYSTEM_PROMPT},
                {"role": "user", "content": "Enrich these Dorico items:\n" + prompt},
            ],
        }
        try:
            resp = call(payload)
            content = ((resp.get("message") or {}).get("content")) if isinstance(resp, dict) else str(resp)
            raw_items = _extract_keyed_items(content)
            parsed = {(x.get("key") or x.get("path")): x for x in raw_items if isinstance(x, dict)}
        except Exception as e:  # noqa: BLE001
            log("enrich batch error: %s" % e)
            parsed = {}

        with open(out_jsonl, "a", encoding="utf-8") as f:
            for orig in batch:
                item = parsed.get(orig["key"])
                if not item:
                    continue
                rec = {
                    "key": orig["key"],
                    "kind": orig["kind"],
                    "name": orig.get("name") or orig.get("path") or "",
                    "what_it_changes": item.get("what_it_changes") or orig.get("what_it_changes") or "",
                    "when_to_use": item.get("when_to_use") or orig.get("when_to_use") or "",
                    "aliases_en": item.get("aliases_en") or [],
                    "aliases_pl": item.get("aliases_pl") or [],
                    "model": model,
                    "host": A.host(),
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done_keys.add(orig["key"])
                session_done += 1

        done_count = len(_load_existing_keys(enrich_dir) | done_keys)
        _publish_enrich_status(www, done_count, total, started, int(time.time()), model, session_done=session_done)

    idx = build_enriched_index(enrich_dir)
    done_count = idx["total"]
    _publish_enrich_status(www, done_count, total, started, int(time.time()), model, finished=(done_count >= total), session_done=session_done)
    log("atlas enrich done: %d/%d" % (done_count, total))
    return {"total": total, "enriched": done_count, "out": out_jsonl}
