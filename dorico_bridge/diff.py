#!/usr/bin/env python3
"""
Vendored from dorico-file-format/reference/dtndiff.py.

dtndiff.py - show what changed between two Dorico project files, as paths in the tree.

    python3 dtndiff.py BEFORE.dorico AFTER.dorico [--member scorelibrary.dtn] [--context]

This is the main tool for finding new properties: save a fixture, change ONE thing in Dorico, save under a
new name, and diff. Items of lists are matched by their id attribute (eventID, elementID, playerID,
layoutID, streamID, blockID, ...) when they have one, otherwise by position, so inserting an event does not
make every later event look changed.

Output lines:
    + path = value      added
    - path = value      removed
    ~ path: old -> new  changed
"""
import argparse
import collections

from .dtn import Doc

ID_KEYS = ("eventID", "elementID", "playerID", "instrumentID", "layoutID", "flowID", "streamID", "blockID",
           "blockInstanceID", "staveID", "groupID", "entityID", "propertyType", "id", "name")


def flatten_named(d, n, here, out):
    if n[0] == "e":
        out[here] = "(empty)"
        return
    sub = {}
    seen = {}
    labels = collections.Counter()
    for i, c in enumerate(n[3]):
        cname = d.name(c)
        label = cname
        if n[0] == "l" or cname in seen:
            ident = None
            if c[0] == "n":
                for k in ID_KEYS:
                    v = d.get(c, k)
                    if v is not None:
                        ident = "%s=%s" % (k, v)
                        break
            label = "%s[%s]" % (cname, ident or i)
        labels[label] += 1
        if labels[label] > 1:                       # same id twice (e.g. one property in two contexts)
            label = "%s#%d" % (label, labels[label])
        seen[cname] = True
        if c[0] == "a":
            sub[here + "/" + label] = d.val(c)
        else:
            flatten_named(d, c, here + "/" + label, sub)
    out.update(sub)


def tree(path, member):
    d = Doc(path, member)
    out = {}
    flatten_named(d, d.root, d.name(d.root), out)
    return out


def diff(a_path, b_path, member="score.dtn"):
    a, b = tree(a_path, member), tree(b_path, member)
    lines = []
    for k in sorted(set(a) | set(b)):
        if k not in a:
            lines.append("+ %s = %s" % (k, b[k]))
        elif k not in b:
            lines.append("- %s = %s" % (k, a[k]))
        elif a[k] != b[k]:
            lines.append("~ %s: %s -> %s" % (k, a[k], b[k]))
    return lines


IGNORE = ("/playModeData", "/printingModeData", "/cycleLocators")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--member", default="score.dtn")
    ap.add_argument("--all", action="store_true", help="also show playback and printing state")
    a = ap.parse_args()
    for line in diff(a.before, a.after, a.member):
        if not a.all and any(x in line.split(" ", 2)[1] for x in IGNORE):
            continue
        print(line)


if __name__ == "__main__":
    main()
