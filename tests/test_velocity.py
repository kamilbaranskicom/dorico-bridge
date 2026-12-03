import os
import tempfile
import unittest

from dorico_bridge.dtn import Doc
from dorico_bridge.edit import _set_note_velocity_entry, set_note_velocity, set_velocities
from dorico_bridge.model import Project

FIXTURE = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "..", "dorico-file-format", "fixtures", "F02-flute.dorico"))


class VelocityEntry(unittest.TestCase):
    def _dummy_doc_and_note(self):
        d = object.__new__(Doc)
        d.K, d.V = [], [""]
        d.Ki, d.Vi = {}, {"": 0}
        note = d.Node("NoteEventDefinition", [
            d.A("eventID", "2"),
            d.Node("propertyTable", [["l", d.key("entries"), 0, [
                d.Node("entry", [d.A("propertyType", "kNoteSpelling"), d.A("value", 'string: "C"')])
            ]]]),
        ])
        return d, note

    def test_set_update_and_clear(self):
        d, note = self._dummy_doc_and_note()
        self.assertTrue(_set_note_velocity_entry(d, note, 40))
        ent = d.list_of(d.child(note, "propertyTable"), "entries")
        vel = [x for x in ent if d.get(x, "propertyType") == "kNoteVelocity"]
        self.assertEqual(len(vel), 1)
        self.assertEqual(d.get(vel[0], "value"), "int: 40")

        self.assertTrue(_set_note_velocity_entry(d, note, 120))
        vel = [x for x in ent if d.get(x, "propertyType") == "kNoteVelocity"]
        self.assertEqual(len(vel), 1)
        self.assertEqual(d.get(vel[0], "value"), "int: 120")

        self.assertTrue(_set_note_velocity_entry(d, note, None))
        vel = [x for x in ent if d.get(x, "propertyType") == "kNoteVelocity"]
        self.assertEqual(len(vel), 0)
        self.assertFalse(_set_note_velocity_entry(d, note, None))

    def test_rejects_out_of_range_velocity(self):
        d, note = self._dummy_doc_and_note()
        for bad in (0, -1, 128, 999):
            with self.assertRaises(ValueError):
                _set_note_velocity_entry(d, note, bad)

    @unittest.skipUnless(os.path.exists(FIXTURE), "sibling dorico-file-format fixture not present")
    def test_roundtrip_on_fixture(self):
        with tempfile.TemporaryDirectory() as td:
            out1 = os.path.join(td, "vel1.dorico")
            out2 = os.path.join(td, "vel2.dorico")
            p = Project(FIXTURE)
            ns = p.notes()
            self.assertGreaterEqual(len(ns), 2)
            self.assertEqual(set_note_velocity(p, {ns[0].event_id: 40, ns[1].event_id: 120}), 2)
            p.doc.save(out1)

            p1 = Project(out1)
            vels = {n.event_id: n.velocity for n in p1.notes()}
            self.assertEqual(vels[ns[0].event_id], 40)
            self.assertEqual(vels[ns[1].event_id], 120)

            iid = ns[0].instrument_id
            self.assertEqual(set_velocities(p1, iid, None), 2)
            p1.doc.save(out2)
            p2 = Project(out2)
            self.assertTrue(all(n.velocity is None for n in p2.notes()))


if __name__ == "__main__":
    unittest.main()
