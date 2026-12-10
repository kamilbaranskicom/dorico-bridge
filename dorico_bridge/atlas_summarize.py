"""Block 3 offline pipeline: batch-summarize Options Atlas options via local Ollama."""

import json
import os
import re
import time
import urllib.request

from . import atlas as A
from . import dashboard as DB

SYSTEM_PROMPT = (
    "You document Dorico music-notation settings based strictly on the provided API metadata, UI labels, "
    "and PDF visual diff evidence. Output ONLY a JSON object: "
    '{"items": [{"path": "<exact option path>", "what_it_changes": "<1 concise sentence>", '
    '"when_to_use": "<1 concise arranger/engraver use case>", "keywords": ["kw1", "kw2"]}]}. '
    "Include every requested path verbatim. Do not invent facts."
)


def _resolve_model(model, ollama_url):
    tags_url = re.sub(r"/api/chat/?$", "/api/tags", ollama_url)
    try:
        with urllib.request.urlopen(tags_url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
    except Exception:  # noqa: BLE001
        return model
    if model in names:
        return model
    for cand in ("qwen3:30b-a3b", "qwen3:30b"):
        if cand in names:
            return cand
    for n in names:
        if n.startswith("qwen3"):
            return n
    return model


def _ollama_chat(payload, url="http://127.0.0.1:11434/api/chat", timeout=180):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_items(text):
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
        return [x for x in data["items"] if isinstance(x, dict) and x.get("path")]
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict) and x.get("path")]
    return []


def _load_existing_paths(path_or_dir):
    done = set()
    sum_dir = path_or_dir if os.path.isdir(path_or_dir) else os.path.dirname(os.path.abspath(path_or_dir))
    if not os.path.isdir(sum_dir):
        return done
    try:
        names = sorted(os.listdir(sum_dir))
    except OSError:
        return done
    for fname in names:
        if not fname.startswith("options") or not fname.endswith(".jsonl") or fname.startswith("."):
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
                    if isinstance(rec, dict) and rec.get("path"):
                        done.add(rec["path"])
        except OSError:
            pass
    return done


def _load_all_options(atlas):
    api_dir = os.path.join(atlas, "api")
    diff_summary = DB._read_json(os.path.join(atlas, "diff", "summary.json")) or {}
    diff_opts = diff_summary.get("options") or {}
    labels_doc = DB._read_json(os.path.join(atlas, "labels.json")) or {}
    labels_map = labels_doc.get("labels") or {}

    items = []
    for phase in ("engraving", "layout", "notation"):
        p = os.path.join(api_dir, phase + ".json")
        if not os.path.isfile(p):
            continue
        opts = (DB._read_json(p) or {}).get("options") or []
        for o in opts:
            path = o.get("path") or ""
            if not path:
                continue
            d = diff_opts.get(path) or {}
            lb = labels_map.get(path) or {}
            items.append({
                "phase": "options-" + phase,
                "category": path.split(".", 1)[0],
                "path": path,
                "valueType": o.get("valueType") or "",
                "default": o.get("currentValue"),
                "enumValues": (o.get("enumValues") or [])[:12],
                "label": lb.get("label") or "",
                "manual_url": lb.get("manual_url") or "",
                "trials": d.get("trials", 0),
                "changed_trials": d.get("changed_trials", 0),
                "visible_on": d.get("visible_on") or [],
            })
    return items


def _publish_summarize_status(www, done, total, started, now_epoch, model, finished=False, session_done=None):
    if not www or not os.path.isdir(www):
        return
    pct = round(100.0 * done / total, 1) if total else 100.0
    rem = max(0, total - done)
    elapsed = max(1.0, time.monotonic() - started)
    SD = done if session_done is None else session_done
    rate = round(SD / (elapsed / 60.0), 1) if (SD > 0 and elapsed >= 5.0) else 0.0
    eta_sec = 0 if rem == 0 else (int(round(rem / (rate / 60.0))) if rate > 0 else None)
    eta_txt = DB._format_duration(eta_sec)
    eta_at = time.strftime("%Y-%m-%d %H:%M", time.localtime(now_epoch + eta_sec)) if eta_sec else ""
    try:
        DB.publish_task(www, "atlas-summarize", {
            "id": "atlas-summarize",
            "title": "Block 3: Option Summaries (%s)" % model,
            "kind": "atlas-summarize",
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
            "note": "Summarizing options locally via Ollama (%s)" % model,
            "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
    except OSError:
        pass
    try:
        DB.update_stage(
            www, "block-3-qwen-summaries",
            status="done" if finished else "running",
            progress="%d / %d (%.1f%%)" % (done, total, pct),
            rate="%.1f opts/min" % rate if rate else "",
            eta=eta_txt + (" (at %s)" % eta_at if eta_at else ""),
        )
    except (OSError, ValueError):
        pass


def summarize_atlas(atlas, www=None, model="qwen3:30b-a3b", ollama_url="http://127.0.0.1:11434/api/chat",
                    batch_size=8, from_end=False, log=print, transport=None):
    """Summarize every option in <atlas>/api/*.json using local Ollama and write <atlas>/summaries/options*.jsonl."""
    sum_dir = os.path.join(atlas, "summaries")
    os.makedirs(sum_dir, exist_ok=True)
    out_jsonl = os.path.join(sum_dir, "options-%s.jsonl" % DB._safe_name(A.host())) if from_end else os.path.join(sum_dir, "options.jsonl")
    all_opts = _load_all_options(atlas)
    done_paths = _load_existing_paths(sum_dir)
    todo = [o for o in all_opts if o["path"] not in done_paths]

    if transport is None:
        model = _resolve_model(model, ollama_url)
    total = len(all_opts)
    done_count = len(done_paths)
    log("atlas summarize: %d options total (%d already summarized, %d left%s) via %s" % (
        total, done_count, len(todo), ", from-end" if from_end else "", model))

    call = transport or (lambda payload: _ollama_chat(payload, url=ollama_url))
    started = time.monotonic()
    session_done = 0
    _publish_summarize_status(www, done_count, total, started, int(time.time()), model, finished=not todo, session_done=0)

    # Group sequentially by (phase, category) in chunks of batch_size.
    groups = {}
    for o in todo:
        groups.setdefault((o["phase"], o["category"]), []).append(o)

    ordered_groups = list(reversed(sorted(groups.items()))) if from_end else sorted(groups.items())
    for (_phase, _cat), group_items in ordered_groups:
        for i in range(0, len(group_items), batch_size):
            done_paths = _load_existing_paths(sum_dir)
            batch = [o for o in group_items[i:i + batch_size] if o["path"] not in done_paths]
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
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": "Summarize these Dorico options:\n" + prompt},
                ],
            }
            try:
                resp = call(payload)
                content = ((resp.get("message") or {}).get("content")) if isinstance(resp, dict) else str(resp)
                parsed = {x["path"]: x for x in _extract_items(content)}
            except Exception as e:  # noqa: BLE001
                log("summarize batch error: %s" % e)
                parsed = {}

            with open(out_jsonl, "a", encoding="utf-8") as f:
                for orig in batch:
                    item = parsed.get(orig["path"])
                    if not item:
                        continue
                    rec = {
                        "key": orig["path"],
                        "path": orig["path"],
                        "phase": orig["phase"],
                        "label": orig["label"],
                        "manual_url": orig["manual_url"],
                        "visible_on": orig["visible_on"],
                        "what_it_changes": item.get("what_it_changes") or "",
                        "when_to_use": item.get("when_to_use") or "",
                        "keywords": item.get("keywords") or [],
                        "model": model,
                        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    done_paths.add(orig["path"])
                    session_done += 1
            done_count = len(_load_existing_paths(sum_dir) | done_paths)
            _publish_summarize_status(www, done_count, total, started, int(time.time()), model, session_done=session_done)

    done_count = len(_load_existing_paths(sum_dir))
    _publish_summarize_status(www, done_count, total, started, int(time.time()), model, finished=True, session_done=session_done)
    log("atlas summarize done: %d/%d" % (done_count, total))
    return {"total": total, "summarized": done_count, "out": out_jsonl}
