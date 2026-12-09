"""Block 1 offline pipeline: compare Options Atlas trial PDFs against fixture baselines and save visual crops."""

from concurrent.futures import ProcessPoolExecutor, as_completed
import io
import json
import os
import time

from . import atlas as A
from . import dashboard as DB

_WORKER_BASELINES = {}


def _render_pdf_pages(pdf_path, dpi=120):
    import numpy as np
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_path)
    pages = []
    scale = dpi / 72.0
    try:
        for i in range(len(doc)):
            page = doc[i]
            bmp = page.render(scale=scale)
            try:
                pil = bmp.to_pil().convert("L")
                pages.append(np.asarray(pil, dtype=np.uint8))
            finally:
                bmp.close()
                page.close()
    finally:
        doc.close()
    return pages


def _crop_side_by_side(before_arr, after_arr, bbox, min_w=240, min_h=140, pad=24, max_total_w=1200):
    from PIL import Image, ImageDraw

    h, w = before_arr.shape[:2]
    x0, y0, x1, y1 = bbox
    x0 = max(0, x0 - pad)
    y0 = max(0, y0 - pad)
    x1 = min(w - 1, x1 + pad)
    y1 = min(h - 1, y1 + pad)
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    if bw < min_w:
        extra = (min_w - bw) // 2
        x0 = max(0, x0 - extra)
        x1 = min(w - 1, x0 + min_w - 1)
    if bh < min_h:
        extra = (min_h - bh) // 2
        y0 = max(0, y0 - extra)
        y1 = min(h - 1, y0 + min_h - 1)

    box = (x0, y0, x1 + 1, y1 + 1)
    left = Image.fromarray(before_arr, mode="L").crop(box).convert("RGB")
    right = Image.fromarray(after_arr, mode="L").crop(box).convert("RGB")
    cw, ch = left.size
    sep = 3
    canvas = Image.new("RGB", (cw * 2 + sep, ch), (217, 72, 72))
    canvas.paste(left, (0, 0))
    canvas.paste(right, (cw + sep, 0))
    draw = ImageDraw.Draw(canvas)
    draw.line([(cw + 1, 0), (cw + 1, ch)], fill=(217, 72, 72), width=1)
    if canvas.width > max_total_w:
        nh = max(1, int(round(canvas.height * (max_total_w / float(canvas.width)))))
        canvas = canvas.resize((max_total_w, nh), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _diff_worker(job):
    import numpy as np

    rec, pdf_path, baseline_path, dpi, threshold = job
    out = {
        "key": rec["key"],
        "phase": rec.get("phase") or "",
        "path": rec.get("path") or "",
        "value": rec.get("value"),
        "fixture": rec.get("fixture") or "",
        "host": rec.get("host") or "",
        "changed": False,
        "changed_pixels": 0,
        "changed_ratio": 0.0,
        "changed_pages": [],
        "bbox": None,
        "error": "",
    }
    try:
        base_pages = _WORKER_BASELINES.get((baseline_path, dpi))
        if base_pages is None:
            base_pages = _render_pdf_pages(baseline_path, dpi=dpi)
            _WORKER_BASELINES[(baseline_path, dpi)] = base_pages
        trial_pages = _render_pdf_pages(pdf_path, dpi=dpi)
    except Exception as e:  # noqa: BLE001
        out["error"] = repr(e)[:240]
        return out, None

    total_pixels = 0
    changed_pixels = 0
    changed_pages = []
    best_crop = None
    best_count = 0
    best_bbox = None

    if len(base_pages) != len(trial_pages):
        changed_pages.append(-1)

    for idx in range(min(len(base_pages), len(trial_pages))):
        b = base_pages[idx]
        a = trial_pages[idx]
        h = min(b.shape[0], a.shape[0])
        w = min(b.shape[1], a.shape[1])
        total_pixels += h * w
        diff = np.abs(a[:h, :w].astype(np.int16) - b[:h, :w].astype(np.int16)) > threshold
        cnt = int(np.count_nonzero(diff))
        if b.shape != a.shape:
            cnt += abs(a.shape[0] * a.shape[1] - b.shape[0] * b.shape[1])
        if cnt > 0:
            changed_pixels += cnt
            changed_pages.append(idx)
            ys, xs = np.nonzero(diff)
            if len(xs) and cnt > best_count:
                best_count = cnt
                best_bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
                best_crop = (b[:h, :w], a[:h, :w], best_bbox)

    out["changed_pixels"] = changed_pixels
    out["changed_pages"] = changed_pages
    out["changed"] = changed_pixels > 0 or len(base_pages) != len(trial_pages)
    out["changed_ratio"] = round(changed_pixels / float(total_pixels), 6) if total_pixels else 0.0
    out["bbox"] = best_bbox
    crop_bytes = _crop_side_by_side(*best_crop) if best_crop is not None else None
    return out, crop_bytes


def _load_trial_records(atlas):
    rd = os.path.join(atlas, "results")
    by_key = {}
    if not os.path.isdir(rd):
        return by_key
    for h in sorted(os.listdir(rd)):
        hdir = os.path.join(rd, h)
        if h.startswith(".") or not os.path.isdir(hdir):
            continue
        for fname in sorted(os.listdir(hdir)):
            if fname.startswith(".") or not fname.endswith(".jsonl"):
                continue
            recs = A.records(os.path.join(hdir, fname), tries=3, wait=0.5) or []
            for r in recs:
                k = r.get("key")
                if not k or not r.get("pdf"):
                    continue
                prev = by_key.get(k)
                if prev is None or (prev.get("result") != "set" and r.get("result") == "set"):
                    by_key[k] = r
    return by_key


def _load_done_diffs(diff_dir):
    done = {}
    if not os.path.isdir(diff_dir):
        return done
    for fname in sorted(os.listdir(diff_dir)):
        if fname.startswith(".") or not fname.endswith(".jsonl"):
            continue
        for r in A.read_records(os.path.join(diff_dir, fname)):
            if r.get("key"):
                done[r["key"]] = r
    return done


def _resolve_baseline(atlas, fixture, preferred_host, host_dirs, cache):
    stem = os.path.splitext(fixture or "")[0]
    ck = (stem, preferred_host)
    if ck in cache:
        return cache[ck]
    candidates = [preferred_host] + [h for h in host_dirs if h != preferred_host]
    for h in candidates:
        p = os.path.join(atlas, "pdf", h, "%s-baseline.pdf" % stem)
        if os.path.isfile(p):
            cache[ck] = p
            return p
    cache[ck] = None
    return None


def build_diff_summary(diff_dir):
    """Aggregate all per-trial visual diffs into per-option and overall counts."""
    records = list(_load_done_diffs(diff_dir).values())
    by_opt = {}
    total_changed = 0
    total_errors = 0
    for r in records:
        if r.get("error"):
            total_errors += 1
        if r.get("changed"):
            total_changed += 1
        path = r.get("path") or ""
        if not path:
            continue
        ent = by_opt.setdefault(path, {
            "phase": r.get("phase") or "",
            "trials": 0,
            "changed_trials": 0,
            "visible_on": [],
            "changed_values": [],
            "max_changed_pixels": 0,
            "sample_crops": [],
        })
        ent["trials"] += 1
        if r.get("changed"):
            ent["changed_trials"] += 1
            fx = r.get("fixture") or ""
            if fx and fx not in ent["visible_on"]:
                ent["visible_on"].append(fx)
            val = r.get("value")
            if val is not None and val not in ent["changed_values"] and len(ent["changed_values"]) < 8:
                ent["changed_values"].append(val)
            if r.get("changed_pixels", 0) > ent["max_changed_pixels"]:
                ent["max_changed_pixels"] = r["changed_pixels"]
            if r.get("crop") and len(ent["sample_crops"]) < 4:
                ent["sample_crops"].append(r["crop"])
    return {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "totals": {
            "diffed": len(records),
            "changed": total_changed,
            "errors": total_errors,
            "options": len(by_opt),
            "visible_options": sum(1 for v in by_opt.values() if v["changed_trials"] > 0),
        },
        "options": by_opt,
    }


def _publish_diff_status(www, done, total, changed, started, now_epoch, finished=False, note=""):
    if not www or not os.path.isdir(www):
        return
    pct = round(100.0 * done / total, 1) if total else 100.0
    rem = max(0, total - done)
    elapsed = max(1.0, time.monotonic() - started)
    rate = round(done / (elapsed / 60.0), 1) if (done > 0 and elapsed >= 5.0) else 0.0
    eta_sec = 0 if rem == 0 else (int(round(rem / (rate / 60.0))) if rate > 0 else None)
    eta_txt = DB._format_duration(eta_sec)
    eta_at = time.strftime("%Y-%m-%d %H:%M", time.localtime(now_epoch + eta_sec)) if eta_sec else ""
    state = "finished" if finished else "running"
    DB.publish_task(www, "atlas-diff", {
        "id": "atlas-diff",
        "title": "Block 1: Atlas Visual Diff (PDF -> PNG + crops)",
        "kind": "atlas-diff",
        "host": A.host(),
        "state": state,
        "total": total,
        "done": done,
        "remaining": rem,
        "changed": changed,
        "pct": pct,
        "rate_per_min": rate,
        "eta_seconds": eta_sec,
        "eta_text": eta_txt,
        "eta_at": eta_at,
        "note": note or ("%d changed visuals found" % changed),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    try:
        DB.update_stage(
            www, "block-1-atlas-diff",
            status="done" if finished else "running",
            progress="%d / %d (%.1f%%, %d changed)" % (done, total, pct, changed),
            rate="%.1f trials/min" % rate if rate else "",
            eta=eta_txt + (" (at %s)" % eta_at if eta_at else ""),
            note=note or None,
        )
    except (OSError, ValueError):
        pass


def diff_atlas(atlas, www=None, workers=None, dpi=120, threshold=15, log=print):
    """Compare every Option Atlas trial PDF against its fixture baseline and extract Before|After crops."""
    diff_dir = os.path.join(atlas, "diff")
    os.makedirs(diff_dir, exist_ok=True)
    records_by_key = _load_trial_records(atlas)
    done_map = _load_done_diffs(diff_dir)
    pdf_root = os.path.join(atlas, "pdf")
    host_dirs = [h for h in sorted(os.listdir(pdf_root)) if not h.startswith(".") and os.path.isdir(os.path.join(pdf_root, h))] if os.path.isdir(pdf_root) else []

    baseline_cache = {}
    jobs = []
    missing_files = 0
    for k in sorted(records_by_key):
        if k in done_map:
            continue
        r = records_by_key[k]
        rel_pdf = r.get("pdf") or ""
        pdf_path = os.path.join(atlas, rel_pdf)
        if not os.path.isfile(pdf_path):
            alt = os.path.join(atlas, "pdf", r.get("host") or "", os.path.basename(rel_pdf))
            pdf_path = alt if os.path.isfile(alt) else ""
        base_path = _resolve_baseline(atlas, r.get("fixture"), r.get("host") or "", host_dirs, baseline_cache)
        if not pdf_path or not base_path:
            missing_files += 1
            continue
        jobs.append((r, pdf_path, base_path, dpi, threshold))

    total = len(done_map) + len(jobs)
    done_count = len(done_map)
    changed_count = sum(1 for r in done_map.values() if r.get("changed"))
    log("atlas diff: %d total (%d already diffed, %d to process, %d missing PDFs)" % (
        total, done_count, len(jobs), missing_files))

    started = time.monotonic()
    last_pub = 0.0
    max_workers = workers or min(8, os.cpu_count() or 4)
    if jobs:
        _publish_diff_status(www, done_count, total, changed_count, started, int(time.time()))
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_diff_worker, j) for j in jobs]
            for fut in as_completed(futures):
                rec, crop_bytes = fut.result()
                phase = rec.get("phase") or "other"
                if crop_bytes:
                    kh = A.key_hash(rec["key"])
                    crop_rel = os.path.join("crops", phase, kh + ".png")
                    crop_abs = os.path.join(atlas, crop_rel)
                    os.makedirs(os.path.dirname(crop_abs), exist_ok=True)
                    with open(crop_abs, "wb") as cf:
                        cf.write(crop_bytes)
                    rec["crop"] = crop_rel
                phase_file = os.path.join(diff_dir, phase + ".jsonl")
                with open(phase_file, "a", encoding="utf-8") as df:
                    df.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done_count += 1
                if rec.get("changed"):
                    changed_count += 1
                now_m = time.monotonic()
                if done_count % 200 == 0 or (now_m - last_pub) >= 15.0:
                    last_pub = now_m
                    log("atlas diff: %d/%d (%d changed)" % (done_count, total, changed_count))
                    _publish_diff_status(www, done_count, total, changed_count, started, int(time.time()))

    summary = build_diff_summary(diff_dir)
    summary_path = os.path.join(diff_dir, "summary.json")
    DB._atomic_json(summary_path, summary)
    _publish_diff_status(
        www, summary["totals"]["diffed"], max(total, summary["totals"]["diffed"]),
        summary["totals"]["changed"], started, int(time.time()), finished=True,
        note="%d visible options out of %d" % (summary["totals"]["visible_options"], summary["totals"]["options"]),
    )
    log("atlas diff done: %s" % summary["totals"])
    return summary
