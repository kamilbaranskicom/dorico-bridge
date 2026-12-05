"""Library entities: listing, what an entity needs, copying between projects, missing references."""
import os
import shutil
import tempfile
import unittest

from dorico_bridge.entities import Library, check_references, copy_entities, MEMBERS

FX = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures"))


def _clone_entity(lib, src_id, new_id, changes):
    """In every member of lib that stores src_id, append a copy named new_id with attributes changed."""
    for m, n, keys in lib.where[src_id]:
        d = lib.docs[m]
        coll = d.root
        for k in keys[1:-1]:
            coll = d.child(coll, k)
        c = d.clone(n)
        d.children(coll).append(c)
        d.set(c, "entityID", new_id)
        for k, v in changes.items():
            if d.child(c, k) is None:
                d.children(c).append(d.A(k, v))
            else:
                d.set(c, k, v)


@unittest.skipUnless(os.path.isdir(FX), "needs dorico-file-format next to this checkout")
class Entities(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "src.dorico")
        lib = Library(os.path.join(FX, "F02-flute.dorico"))
        _clone_entity(lib, "paragraph.composer", "paragraph.user.t0", {"name": "T0", "parentEntityID": "paragraph.defaulttext"})
        _clone_entity(lib, "paragraph.composer", "paragraph.user.t1", {"name": "T1", "parentEntityID": "paragraph.user.t0"})
        _clone_entity(lib, "instrumentname.wind.flute", "instrumentname.user.t1", {})
        _clone_entity(lib, "instrument.wind.flute", "instrument.user.t1", {"name": "Flute T", "nameID": "instrumentname.user.t1",
                                                                          "parentEntityID": "instrument.wind.flute"})
        for m, d in lib.docs.items():                        # list the new instrument in the score orders
            for n in d.walk():
                if n[0] == "n" and d.name(n) == "data" and d.get(n, "instrumentIDs"):
                    d.set(n, "instrumentIDs", d.get(n, "instrumentIDs") + ", instrument.user.t1")
        lib.docs["score.dtn"].save(self.src, lib.docs["scorelibrary.dtn"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_listing_and_closure(self):
        lib = Library(self.src)
        users = {e["id"] for e in lib.entities(user_only=True)}
        self.assertEqual(users, {"paragraph.user.t0", "paragraph.user.t1", "instrumentname.user.t1", "instrument.user.t1"})
        self.assertEqual(lib.references("paragraph.user.t1")[0], "paragraph.user.t0")
        order = lib.closure(["paragraph.user.t1"], have=set(Library(os.path.join(FX, "F08-chords.dorico")).where))
        self.assertEqual(order, ["paragraph.user.t0", "paragraph.user.t1"])     # parent first
        self.assertIn("instrumentname.user.t1", lib.closure(["instrument.user.t1"]))

    def test_copy_with_parents_names_and_score_orders(self):
        dst = os.path.join(FX, "F08-chords.dorico")
        out = os.path.join(self.tmp, "out.dorico")
        r = copy_entities(self.src, dst, out, ["paragraph.user.t1", "instrument.user.t1"])
        c = r["copied"]
        for e in ("paragraph.user.t0", "paragraph.user.t1", "instrumentname.user.t1", "instrument.user.t1"):
            self.assertIn(e, c)
        self.assertLess(c.index("paragraph.user.t0"), c.index("paragraph.user.t1"))          # parent first
        self.assertLess(c.index("instrument.wind.flute"), c.index("instrument.user.t1"))     # F08 has no flute
        self.assertNotIn("paragraph.defaulttext", c)                                          # F08 has it
        self.assertTrue(r["lists"])
        self.assertEqual(r["members"], list(MEMBERS))
        lib, srclib = Library(out), Library(self.src)
        for e in r["copied"]:                                           # stored where the source stores it
            self.assertEqual(sorted(k for _, _, k in lib.where[e]), sorted(k for _, _, k in srclib.where[e]), e)
        d = lib.docs["scorelibrary.dtn"]
        orders = [d.get(n, "instrumentIDs") for n in d.walk() if n[0] == "n" and d.get(n, "instrumentIDs")]
        self.assertTrue(any("instrument.user.t1" in o.split(", ") for o in orders))
        self.assertEqual([x for x in check_references(out) if ".user.t" in x["id"]], [])
        before = Library(dst)
        self.assertEqual(len(lib.where) - len(before.where), len(c))       # nothing else added
        with self.assertRaises(ValueError):                              # never write over the destination
            copy_entities(self.src, dst, dst, ["paragraph.user.t1"])
        with self.assertRaises(ValueError):                              # already there
            copy_entities(self.src, out, os.path.join(self.tmp, "o2.dorico"), ["paragraph.user.t1"])
        r = copy_entities(self.src, out, os.path.join(self.tmp, "o3.dorico"), ["paragraph.user.t1"], replace=True)
        self.assertEqual(r["copied"], ["paragraph.user.t1"])
        self.assertEqual(len(Library(os.path.join(self.tmp, "o3.dorico")).where["paragraph.user.t1"]), 2)

    def test_missing_references(self):
        lib = Library(self.src)
        for m, n, _ in lib.where["paragraph.user.t1"]:
            lib.docs[m].set(n, "parentEntityID", "paragraph.user.gone")
        p = os.path.join(self.tmp, "broken.dorico")
        lib.docs["score.dtn"].save(p, lib.docs["scorelibrary.dtn"])
        miss = [x for x in check_references(p) if x["id"] == "paragraph.user.gone"]
        self.assertEqual({x["member"] for x in miss}, set(MEMBERS))
        self.assertEqual(miss[0]["owner"], "paragraph.user.t1")
        self.assertEqual(miss[0]["attribute"], "parentEntityID")


if __name__ == "__main__":
    unittest.main()
