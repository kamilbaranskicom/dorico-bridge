"""
Library entities (SPEC.md LIB-1..LIB-7): playing techniques, paragraph and font styles, line styles,
instruments, noteheads, ... They are identified by strings (`entityID`, e.g. `paragraph.user.1a2b...`), stored in
`scorelibrary.dtn` and, for those the project uses, also in `score.dtn` (kScore/library).

    Library(path).entities(collection=None, user_only=False)   # list
    Library(path).closure([ids])          # the ids plus everything they need that the project stores
    copy_entities(src, dst, out, [ids])   # copy into another project (new file), with what they need
    check_references(path)                # references to user-made entities that are not stored

An entity refers to others by id: `parentEntityID` (it inherits from that entity) and attributes such as
`nameID`, `fontStyle`, `techniqueIDs`, `lineStyleEntityID` (single ids, or lists separated by ", "). A
reference is recognised by its value: it names an entity stored in the project. References to built-in entities
that are not stored (`pt.natural`, `font.defaulttext`) need nothing: Dorico supplies them.

Other entities can list a copied one (an instrument in a score order's `instrumentIDs`). When such an entity
exists in the destination too, the copied id is added to its list (SPEC.md LIB-3).
"""
import os

from .dtn import Doc

MEMBERS = ("score.dtn", "scorelibrary.dtn")


def _tokens(v):
    return [x.strip() for x in v.split(",")] if "," in v else [v]


class Library:
    def __init__(self, path):
        self.path = path
        self.docs = {m: Doc(path, m) for m in MEMBERS}
        self.where = {}          # entityID -> [(member, node, keys from the root to the entity)]
        for m, d in self.docs.items():
            self._index(m, d, d.root, [])

    def _index(self, m, d, n, keys):
        here = keys + [d.name(n)]
        if n[0] == "n":
            eid = d.get(n, "entityID")
            if eid:
                self.where.setdefault(eid, []).append((m, n, here))
        for c in d.children(n):
            if c[0] in "nl":
                self._index(m, d, c, here)

    def entities(self, collection=None, user_only=False):
        """[{id, collection, kind, name, parent, members}] (collection = the node above `entities`)."""
        out = []
        for eid, places in sorted(self.where.items()):
            m, n, keys = places[0]
            d = self.docs[m]
            coll = keys[-3] if len(keys) >= 3 and keys[-2] == "entities" else keys[-2]
            if (collection and coll != collection) or (user_only and ".user." not in eid):
                continue
            out.append({"id": eid, "collection": coll, "kind": d.name(n), "name": d.get(n, "name") or "",
                        "parent": d.get(n, "parentEntityID") or "", "members": [p[0] for p in places]})
        return out

    def references(self, eid):
        """Ids of stored entities that entity `eid` refers to (parent first)."""
        found = []
        for m, n, _ in self.where.get(eid, []):
            d = self.docs[m]
            for x in d.walk(n):
                if x[0] != "a":
                    continue
                k = d.name(x)
                if k == "entityID" and any(x is c for c in d.children(n)):
                    continue
                for t in _tokens(d.val(x)):
                    if t != eid and t in self.where and t not in found:
                        if k == "parentEntityID":
                            found.insert(0, t)
                        else:
                            found.append(t)
        return found

    def closure(self, ids, have=()):
        """`ids` and every stored entity they need, transitively; entities in `have` (ids the destination
        already has) are not followed. Parents come before their children."""
        order, seen = [], set(have)

        def visit(e):
            if e in seen:
                return
            seen.add(e)
            for r in self.references(e):
                visit(r)
            order.append(e)
        for e in ids:
            if e not in self.where:
                raise KeyError("no entity %r in %s" % (e, os.path.basename(self.path)))
            visit(e)
        return order

    def listing_entities(self, eid):
        """(member, owner entityID, keys from the owner to the attribute, attribute) for every list attribute
        outside entity `eid` that names it (e.g. a score order's data/instrumentIDs)."""
        out = []
        for m, d in self.docs.items():
            def rec(n, owner, rel):
                if n[0] == "n" and d.get(n, "entityID"):
                    owner, rel = d.get(n, "entityID"), []
                for c in d.children(n):
                    if c[0] == "a":
                        if owner and owner != eid and d.name(c) != "parentEntityID" and "," in d.val(c) \
                                and eid in _tokens(d.val(c)):
                            out.append((m, owner, tuple(rel), d.name(c)))
                    else:
                        rec(c, owner, rel + [d.name(c)] if owner else rel)
            rec(d.root, None, [])
        return out


def _transplant(src, n, dst):
    """Copy node n of Doc src into Doc dst (keys and values re-interned)."""
    if n[0] == "a":
        return ["a", dst.key(src.K[n[1]]), dst.value(src.V[n[2]])]
    if n[0] == "e":
        return ["e", dst.key(src.K[n[1]]), 0]
    return [n[0], dst.key(src.K[n[1]]), 0, [_transplant(src, c, dst) for c in n[3]]]


def _node_at_keys(d, keys):
    n = d.root
    if d.name(n) != keys[0]:
        return None
    for k in keys[1:]:
        n = d.child(n, k)
        if n is None:
            return None
    return n


def copy_entities(src, dst, out, ids, replace=False):
    """
    Copy entities `ids` from project `src` into a copy of project `dst` written to `out` (never dst itself),
    with every stored entity they need that dst does not have (parents, names, styles, ...). Returns a report
    {copied, already, lists, members}. replace=True copies the given ids even if dst has them (their old
    definition is removed first); entities they need are still copied only when missing.
    """
    if os.path.abspath(out) == os.path.abspath(dst):
        raise ValueError("out must differ from dst (keep versions)")
    a, b = Library(src), Library(dst)
    have = set(b.where) - (set(ids) if replace else set())
    todo = [e for e in a.closure(ids, have) if e not in have]
    already = [e for e in ids if e in b.where and not replace]
    report = {"copied": [], "already": already, "lists": [], "members": set()}
    for e in todo:
        if e in b.where:                                     # replace: drop the old definition
            for m, n, keys in b.where[e]:
                parent = _node_at_keys(b.docs[m], keys[:-1])
                b.docs[m].children(parent).remove(n)
        for m, n, keys in a.where[e]:
            d = b.docs[m]
            coll = _node_at_keys(d, keys[:-1])
            if coll is None:
                raise ValueError("%s has no %s for %s" % (os.path.basename(dst), "/".join(keys[:-1]), e))
            if coll[0] == "e":                                # an empty list record becomes a list (ENC-13)
                coll[0] = "l"
                coll.append([])
            d.children(coll).append(_transplant(a.docs[m], n, d))
            report["members"].add(m)
        report["copied"].append(e)
    for e in report["copied"]:                               # lists in other entities that name it
        for m, owner, rel, attr in a.listing_entities(e):
            if owner in report["copied"] or owner not in b.where:
                continue
            for bm, bn, _ in b.where[owner]:
                if bm != m:
                    continue
                d = b.docs[bm]
                n = bn
                for k in rel:
                    n = d.child(n, k) if n is not None else None
                x = d.child(n, attr) if n is not None else None
                if x is None or x[0] != "a" or e in _tokens(d.val(x)):
                    continue
                v = d.val(x)
                d.set(n, attr, (v + (", " if ", " in v or not v else ",") + e) if v else e)
                item = "%s in %s %s (%s)" % (e, owner, "/".join(rel + (attr,)), bm)
                if item not in report["lists"]:
                    report["lists"].append(item)
                report["members"].add(bm)
    if not report["copied"] and not report["lists"]:
        raise ValueError("nothing to copy: %s already in %s" % (", ".join(ids), os.path.basename(dst)))
    docs = [b.docs[m] for m in MEMBERS]
    docs[0].save(out, docs[1])
    report["members"] = sorted(report["members"])
    return report


def check_references(path):
    """References by id that name user-made entities the project does not store (dangling), and parents of
    stored entities that are user-made and not stored. Built-in ids are fine: Dorico supplies them.
    Returns [{member, owner, attribute, id}]."""
    lib = Library(path)
    out = []
    for m, d in lib.docs.items():
        def rec(n, owner):
            if n[0] == "n" and d.get(n, "entityID"):
                owner = d.get(n, "entityID")
            for c in d.children(n):
                if c[0] == "a":
                    k = d.name(c)
                    if k == "entityID":
                        continue
                    for t in _tokens(d.val(c)):
                        if ".user." in t and t not in lib.where and " " not in t:
                            out.append({"member": m, "owner": owner or "", "attribute": k, "id": t})
                else:
                    rec(c, owner)
        rec(d.root, None)
    return out
