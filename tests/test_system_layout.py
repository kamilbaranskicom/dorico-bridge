import os
import tempfile
import unittest

from dorico_bridge.edit import add_system_breaks, set_system_indent, system_indents
from dorico_bridge.model import Project

FIXTURE = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures", "F02-flute.dorico"))


@unittest.skipUnless(os.path.exists(FIXTURE), "sibling dorico-file-format fixture not present")
class SystemLayoutEdits(unittest.TestCase):
    def test_wait_for_system_break_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "brk_wait.dorico")
            p = Project(FIXTURE)
            added = add_system_breaks(p, "Full score", ["1"], kind="kSystemBreak", wait_for_next=True)
            self.assertEqual(added, ["1"])
            p.doc.save(out)

            p2 = Project(out)
            d2 = p2.doc
            brks = [b for b in d2.find("BreakEventDefinition") if d2.get(b, "position") == "0"]
            self.assertEqual(len(brks), 1)
            pt = d2.child(brks[0], "propertyTable")
            entries = [e for e in d2.find("entry", pt) if d2.get(e, "propertyType") == "kWaitForSystemBreak"]
            self.assertEqual(len(entries), 1)
            self.assertEqual(d2.get(entries[0], "value"), "null: ")
            ctx = d2.child(entries[0], "context")
            self.assertEqual(d2.get(ctx, "layoutIDWithFrameChainID"), d2.get(brks[0], "layoutIDWithFrameChainID"))
            self.assertEqual(d2.get(ctx, "blockInstanceID"), "-1")

    def test_system_indent_set_update_multiple_and_clear(self):
        with tempfile.TemporaryDirectory() as td:
            out1 = os.path.join(td, "si1.dorico")
            out2 = os.path.join(td, "si2.dorico")
            p = Project(FIXTURE)
            self.assertEqual(system_indents(p, "Full score"), [])

            pos1 = set_system_indent(p, "Full score", "1", left_indent=0, right_indent=47)
            self.assertEqual(pos1, "0")
            pos2 = set_system_indent(p, "Full score", "2", left_indent=5, right_indent=25)
            self.assertEqual(pos2, "4")
            # Update bar 1 in place
            set_system_indent(p, "Full score", "1", left_indent=0, right_indent=50)
            p.doc.save(out1)

            p1 = Project(out1)
            got = system_indents(p1, "Full score")
            self.assertEqual(got, [
                {"position": "0", "left_indent": "0", "right_indent": "50"},
                {"position": "4", "left_indent": "5", "right_indent": "25"},
            ])

            # Clear bar 1, keep bar 2
            set_system_indent(p1, "Full score", "1", left_indent=None, right_indent=None)
            p1.doc.save(out2)
            p2 = Project(out2)
            self.assertEqual(system_indents(p2, "Full score"), [
                {"position": "4", "left_indent": "5", "right_indent": "25"},
            ])


if __name__ == "__main__":
    unittest.main()
