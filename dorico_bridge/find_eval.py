"""
How well find() answers requests in words: data/find_eval.json (tuning set) and data/find_holdout.json (never
used to tune the synonyms). Each row: [query, regex of the expected option path, or CMD:regex of a command].
Prints top-1 and top-3 hits and the misses. Needs the options atlas (discover.json "atlas" or --atlas).

    python -m dorico_bridge.find_eval [--atlas DIR]
"""
import argparse
import json
import os
import re

from . import atlas_catalog as AC

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def evaluate(rows, atlas_dir=None):
    top1 = top3 = 0
    misses = []
    for q, exp in rows:
        cmd = exp.startswith("CMD:")
        rx = re.compile(exp[4:] if cmd else exp)
        got = ([c["command"] for c in AC.find_command(q, atlas_dir=atlas_dir, limit=3)] if cmd
               else [o["path"] for o in AC.find_option(q, atlas_dir=atlas_dir, limit=3)])
        top1 += bool(got) and bool(rx.search(got[0]))
        ok = any(rx.search(g) for g in got)
        top3 += ok
        if not ok:
            misses.append((q, exp, got))
    return {"n": len(rows), "top1": top1, "top3": top3, "misses": misses}


def main():
    ap = argparse.ArgumentParser(description="How well find() answers requests in words")
    ap.add_argument("--atlas", default=None)
    a = ap.parse_args()
    if not AC.resolve_atlas_dir(a.atlas):
        raise SystemExit("no options atlas (discover.json 'atlas' or --atlas)")
    for name in ("find_eval.json", "find_holdout.json"):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            r = evaluate(json.load(f), a.atlas)
        print("%-18s top-1 %d/%d   top-3 %d/%d" % (name, r["top1"], r["n"], r["top3"], r["n"]))
        for q, exp, got in r["misses"]:
            print("    miss: %-40s want %-40s got %s" % (q, exp, ", ".join(got)))


if __name__ == "__main__":
    main()
