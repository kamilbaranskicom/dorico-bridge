"""Verbs, plugins and find: every way points at a real capability, the way chosen fits the project's state,
private plugins add tools without being in this repository, and CAPABILITIES.md is up to date."""
import os
import tempfile
import textwrap
import unittest

from dorico_bridge import plugins as PL
from dorico_bridge import verbs as VB
from dorico_bridge.catalog import catalog
from dorico_bridge.find import find, norm

EMPTY = {"capabilities": [], "verbs": [], "sources": [], "errors": []}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Verbs(unittest.TestCase):
    def setUp(self):
        self._saved = PL._loaded
        PL._loaded = dict(EMPTY)             # no plugins of this computer in the tests

    def tearDown(self):
        PL._loaded = self._saved

    def test_ways_point_at_capabilities(self):
        ids = {c["id"] for c in catalog(plugins=False)}
        for v in VB.VERBS:
            self.assertTrue(v.offline or v.live, v.id)
            for w in (v.offline, v.live):
                if w:
                    self.assertIn(w, ids, "%s -> %s" % (v.id, w))
        self.assertEqual(len({v.id for v in VB.VERBS}), len(VB.VERBS))

    def test_recipes_are_capabilities(self):
        ids = {c["id"] for c in catalog(plugins=False)}
        self.assertIn("recipe.bar_numbers", ids)
        self.assertIn("recipe.live_set_option", ids)

    def test_choose_way(self):
        both = VB.verb("chords.erase_background")
        self.assertEqual(VB.choose_way(both, "closed")["way"], "offline")
        self.assertEqual(VB.choose_way(both, "open-unsaved")["way"], "live")
        self.assertEqual(VB.choose_way(both, "user-working")["way"], "live")
        file_only = VB.verb("breaks.system")
        self.assertEqual(VB.choose_way(file_only, "user-working")["way"], "ask")
        self.assertEqual(VB.choose_way(file_only, "unknown")["way"], "offline")
        live_only = VB.verb("transpose.score")
        self.assertEqual(VB.choose_way(live_only, "closed")["way"], "live")
        with self.assertRaises(ValueError):
            VB.choose_way(both, "sleeping")

    def test_find_polish_and_english(self):
        self.assertEqual(norm("Łamanie systemów"), "lamanie systemow")
        for q, want in [("łamanie systemów w partii fortepianu", "breaks.system"),
                        ("system breaks in the piano part", "breaks.system"),
                        ("tło akordów", "chords.erase_background"),
                        ("numery taktów", "bar_numbers"),
                        ("rozmiar strony A3", "layout.page_size")]:
            res = find(q, atlas=False)
            self.assertTrue(res["verbs"], q)
            self.assertEqual(res["verbs"][0]["id"], want, q)
            self.assertIn("choose", res["verbs"][0])

    def test_unknown_task_says_so(self):
        res = find("zzqx", atlas=False)
        self.assertFalse(res["verbs"])
        self.assertTrue(res["notes"])


class Plugins(unittest.TestCase):
    def test_plugin_adds_private_tools_and_extends_a_verb(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "studio.py"), "w", encoding="utf-8") as f:
                f.write(textwrap.dedent('''
                    CAPABILITIES = [{"id": "studio.turns", "title": "Page turns on rests", "layer": "file",
                                     "status": "implemented", "entry": "studio/turns.py"}]
                    VERBS = [{"id": "layout.page_turns", "title": "Page turns on rests", "intent": ["page turn"],
                              "offline": "studio.turns"},
                             {"id": "breaks.system", "live": "studio.turns"}]
                '''))
            with open(os.path.join(d, "broken.py"), "w", encoding="utf-8") as f:
                f.write("raise RuntimeError('boom')\n")
            res = PL.load(dirs=[d], entry_points=False)
            self.assertEqual([c["id"] for c in res["capabilities"]], ["studio.turns"])
            self.assertEqual(res["capabilities"][0]["scope"], "private")
            self.assertEqual(len(res["errors"]), 1)
            saved, PL._loaded = PL._loaded, res
            try:
                self.assertIn("studio.turns", {c["id"] for c in catalog()})
                self.assertNotIn("studio.turns", {c["id"] for c in catalog(scope="public")})
                v = VB.verb("layout.page_turns")
                self.assertEqual(v["scope"], "private")
                b = VB.verb("breaks.system")
                self.assertEqual(b["live"], "studio.turns")
                self.assertEqual(b["offline"], "file.breaks.add")
                self.assertEqual(b["scope"], "public")
                self.assertEqual(find("page turns", atlas=False)["verbs"][0]["id"], "layout.page_turns")
            finally:
                PL._loaded = saved


class Generated(unittest.TestCase):
    def test_capabilities_md_is_current(self):
        path = os.path.join(ROOT, "CAPABILITIES.md")
        with open(path, encoding="utf-8") as f:
            have = f.read()
        self.assertEqual(have, VB.capabilities_markdown(scope="public"),
                         "CAPABILITIES.md is out of date: dorico-bridge caps --markdown --scope public > CAPABILITIES.md")
