import unittest

from dorico_bridge import live
from dorico_bridge import popovers as P
from dorico_bridge.select import cmd_url


class FakeHS(live.Hammerspoon):
    def __init__(self, projects):
        self._p, self.sent = list(projects), []

    def projects(self):
        return list(self._p)

    def run(self, lua, timeout=20):
        self.sent.append(lua)
        return True, "closed"


class CommandText(unittest.TestCase):
    def test_values_are_not_url_encoded(self):
        self.assertEqual(cmd_url("NoteInput.CreateTempo", Definition="Tempo di gavotte q=77"),
                         "NoteInput.CreateTempo?Definition=Tempo di gavotte q=77")
        self.assertEqual(cmd_url("Edit.GoToRhythmicPosition", FlowID=0, Position="1/4"),
                         "Edit.GoToRhythmicPosition?FlowID=0&Position=1/4")
        with self.assertRaises(ValueError):
            cmd_url("NoteInput.CreateText", Text="a & b")


class NeverCloseTheUsersProject(unittest.TestCase):
    def test_close_all_closes_only_work_copies(self):
        hs = FakeHS(["Nie bylo miejsca_k06", "exp-20261210-191500-bench-abc123", "mac1.local-F08-chords"])
        hs.close_all(discard=True)
        self.assertIn('"exp-20261210-191500-bench-abc123"', hs.sent[0])
        self.assertIn('"mac1.local-F08-chords"', hs.sent[0])
        self.assertNotIn("Nie bylo", hs.sent[0])
        self.assertEqual(hs.user_projects(), ["Nie bylo miejsca_k06"])

    def test_nothing_to_close(self):
        hs = FakeHS(["Nie bylo miejsca_k06"])
        self.assertEqual(hs.close_all(discard=True), (True, "closed"))
        self.assertEqual(hs.sent, [])


class KeyboardPopover(unittest.TestCase):
    def test_only_sent_counts_and_text_uses_cmd_return(self):
        class H:
            def __init__(self, reply): self.reply, self.lua = reply, ""
            def remote(self, *a, **k): return [{"code": "kError"}]
            def run(self, lua, t): self.lua = lua; return True, self.reply
        h = H("nofocus: focus is AXWindow")
        r = P.apply_popover(h, "text", "dolce")
        self.assertFalse(r["ok"]); self.assertTrue(r["needs_reset"])
        self.assertIn("{'cmd'}, 'return'", h.lua)
        h = H("sent")
        r = P.apply_popover(h, "ornament", "tr")
        self.assertTrue(r["ok"]); self.assertFalse(r["needs_reset"])
        self.assertNotIn("{'cmd'}, 'return'", h.lua)


if __name__ == "__main__":
    unittest.main()


class OpenProjectsGuard(unittest.TestCase):
    """12.12.2026: test computers ended up with ten projects open and a Dorico that no longer answered."""

    def test_work_copy_names(self):
        for n in ("exp-20261212-1-x", "atlas-chords", "mb16julia-F08-chords", "host-A3-chords", "F01-basic"):
            self.assertTrue(live.WORK_COPY.search(n), n)
        for n in ("Koleda 12", "Untitled Project", "Survey A1", "FF01-x"):
            self.assertFalse(live.WORK_COPY.search(n), n)

    def test_tidy_returns_closed_names(self):
        class H(live.Hammerspoon):
            def __init__(self):
                self.sent = []

            def run(self, lua, timeout=None, name=None, dorico=True):
                self.sent.append(lua)
                return True, "exp-1\nexp-2\n"
        h = H()
        self.assertEqual(h.tidy(1), (True, ["exp-1", "exp-2"]))
        self.assertIn("DB.limitOpen(1)", h.sent[0])

    def test_restart_refuses_with_unknown_projects(self):
        class H(live.Hammerspoon):
            def __init__(self):
                self.sent = []

            def guard(self):
                return {"responsive": False, "user": []}

            def guard_file(self):
                return None

            def run(self, lua, timeout=None, name=None, dorico=True):
                self.sent.append(lua)
                return True, "true true"
        h = H()
        ok, text = h.restart_dorico()
        self.assertFalse(ok)
        self.assertEqual(h.sent, [])
