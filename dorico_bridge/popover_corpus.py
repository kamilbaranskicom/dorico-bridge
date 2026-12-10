"""Block 11: a large corpus of popover entries, written by a local model (Ollama), to be tried in Dorico.

The model only proposes what an arranger might type; whether Dorico accepts an entry, and what it creates,
is decided by `atlas popovers --corpus` (Block 6 runner), not by the model. Resumable: entries already in the
corpus file are kept and not asked for again.
"""
import json
import os
import re

from .atlas_summarize import _ollama_chat, _resolve_model

KINDS = {
    "dynamic": "dynamics popover (Shift+D): dynamics, combinations, hairpins, niente, subito, poco a poco, messa di voce",
    "tempo": "tempo popover (Shift+T): tempo words, metronome marks with note values, relative changes, tempo equations",
    "meter": "time signature popover (Shift+M): simple, compound, additive, interchangeable, alternating, pick-up bars, open meter",
    "key": "key signature popover (Shift+K): major and minor keys, modes, open/atonal key, microtonal",
    "clef": "clef popover (Shift+C): clef names and octave-transposing clefs",
    "barline": "bars and barlines popover (Shift+B): barline types and inserting or deleting bars",
    "chord": "chord symbols popover (Shift+Q): triads, sevenths, extensions, alterations, slash chords, polychords, N.C.",
    "repeat": "repeat markers popover (Shift+R): D.C., D.S., segno, coda, fine, repeat endings and repeat counts",
    "ornament": "ornaments popover (Shift+O): trills with intervals, mordents, turns, arpeggios, glissandos, jazz articulations",
    "hold": "holds and pauses popover (Shift+H): fermatas of all kinds, breath marks, caesuras",
    "tuplet": "tuplets popover (;): ratios with and without note values",
    "playing_technique": "playing techniques popover (Shift+P): string, wind, brass, percussion and keyboard techniques",
    "text": "text items typical in scores (Shift+X): expressive and instructional text",
    "rehearsal": "rehearsal marks popover",
    "fingering": "fingering popover (Shift+F): numbers, substitutions, string indicators",
}

SYSTEM = ("You know the Dorico Pro 6 popovers well. Propose entries a composer, arranger or music editor would "
          "really type into the given popover, using Dorico's popover syntax. Mix common and advanced entries. "
          "Answer only JSON: {\"items\": [{\"text\": \"<exactly what is typed>\", \"expect\": \"<what it should "
          "create, a few words>\"}]}")


def corpus_path(atlas):
    return os.path.join(atlas, "popovers", "corpus.jsonl")


def load_corpus(path):
    """[(kind, text)] from a corpus file (other fields are kept in the file, not needed by the runner)."""
    out, seen = [], set()
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                k = (r.get("kind"), r.get("text"))
                if r.get("kind") and r.get("text") and k not in seen:
                    seen.add(k)
                    out.append(k)
    return out


def _items(content):
    clean = re.sub(r"<think>.*?</think>", "", str(content or ""), flags=re.S).strip()
    try:
        data = json.loads(clean)
    except ValueError:
        m = re.search(r"\{.*\}", clean, flags=re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except ValueError:
            data = {}
    items = data.get("items") if isinstance(data, dict) else data
    return [x for x in items or [] if isinstance(x, dict) and str(x.get("text") or "").strip()]


def generate(atlas, per_kind=120, model="qwen3:30b-a3b", url="http://127.0.0.1:11434/api/chat", kinds=None,
             seeds=(), log=print, call=None):
    """Ask the model for entries until each kind has `per_kind` distinct ones (or 8 rounds give nothing new)."""
    path = corpus_path(atlas)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    have = {}
    for kind, text in load_corpus(path):
        have.setdefault(kind, set()).add(text)
    with open(path, "a", encoding="utf-8") as f:
        for kind, text in seeds:                                     # the hand-written Block 6 entries first
            if text not in have.setdefault(kind, set()):
                have[kind].add(text)
                f.write(json.dumps({"kind": kind, "text": text, "source": "seed"}, ensure_ascii=False) + "\n")
    call = call or (lambda p: _ollama_chat(p, url=url, timeout=600))
    model = _resolve_model(model, url) if call is None or url else model
    for kind in kinds or KINDS:
        stale = 0
        while len(have.setdefault(kind, set())) < per_kind and stale < 8:
            known = sorted(have[kind])[-60:]
            payload = {"model": model, "stream": False, "format": "json", "think": False,
                       "options": {"temperature": 0.7, "num_ctx": 8192},
                       "messages": [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": "Popover: %s.\nGive 40 NEW entries, none of these: %s"
                                     % (KINDS.get(kind, kind), json.dumps(known, ensure_ascii=False))}]}
            try:
                resp = call(payload)
                got = _items((resp.get("message") or {}).get("content") if isinstance(resp, dict) else resp)
            except Exception as e:                                   # noqa: BLE001 - try again, then give up
                log("%s: model error %s" % (kind, e))
                got = []
            new = 0
            with open(path, "a", encoding="utf-8") as f:
                for x in got:
                    t = str(x["text"]).strip()[:80]
                    if t and t not in have[kind]:
                        have[kind].add(t); new += 1
                        f.write(json.dumps({"kind": kind, "text": t, "expect": str(x.get("expect") or "")[:120],
                                            "source": model}, ensure_ascii=False) + "\n")
            stale = 0 if new else stale + 1
            log("%s: +%d (%d)" % (kind, new, len(have[kind])))
    return {k: len(v) for k, v in have.items()}
