"""dorico_bridge.options_api: the commands that set options, and the values to try (no Dorico needed)."""
import unittest

from dorico_bridge import options_api as A


class SetCommand(unittest.TestCase):
    def test_part_layout_is_named_by_a_plain_id(self):
        cmd = A.set_command("layout", "barNumberLayoutOptions.barNumberFrequency", "kInt", "4", 1, layout_id=3)
        self.assertIn("&LayoutIDArray=3&", cmd)
        self.assertNotIn("LayoutIDArray=list:", cmd)       # kOK, but Dorico changes layout 0 (KNOWLEDGE LIVE-38)

    def test_several_layouts(self):
        cmd = A.set_command("layout", "x.y", "kBool", "true", 1, layout_id=[1, 2])
        self.assertIn("&LayoutIDArray=1\\, 2&", cmd)

    def test_default_is_the_first_layout(self):
        self.assertIn("&LayoutIDArray=0&", A.set_command("layout", "x.y", "kBool", "true", 1))


class TrialValues(unittest.TestCase):
    def test_bool_enum_and_number(self):
        self.assertEqual(A.trial_values({"path": "a", "valueType": "kBool", "currentValue": "true"}), ["false"])
        self.assertEqual(A.trial_values({"path": "a", "valueType": "kEnum", "currentValue": "kA", "enumValues": ["kA", "kB"]}), ["kB"])
        self.assertEqual(A.trial_values({"path": "a", "valueType": "kStaveUnit", "currentValue": "1/2"}), ["1/4", "1"])

    def test_option_that_crashes_dorico_is_not_tried(self):
        self.assertEqual(A.trial_values({"path": "customPlayerOrder", "valueType": "kString", "currentValue": ""}), [])


class CheckValue(unittest.TestCase):
    """Dorico refuses no value (KNOWLEDGE LIVE-93), so the bridge does."""

    def test_bool_is_true_or_false_only(self):
        o = {"valueType": "kBool"}
        self.assertEqual(A.check_value(o, "True"), "true")          # Dorico reads "True" as false
        self.assertEqual(A.check_value(o, False), "false")
        for wrong in ("yes", "1", "", "banana"):
            with self.assertRaises(ValueError):
                A.check_value(o, wrong)

    def test_enum_name_must_exist(self):
        o = {"valueType": "kEnum", "enumValues": ["kNone", "kMatchingNoteDuration"]}
        self.assertEqual(A.check_value(o, "kNone"), "kNone")
        self.assertEqual(A.check_value(o, "matchingnoteduration"), "kMatchingNoteDuration")
        with self.assertRaises(ValueError):                         # Dorico would set the first value of the list
            A.check_value(o, "kBogus")

    def test_decimal_stave_unit_becomes_a_fraction(self):
        o = {"valueType": "kStaveUnit"}
        self.assertEqual(A.check_value(o, "0.9"), "9/10")           # Dorico reads "0.9" as 0
        self.assertEqual(A.check_value(o, "0,9"), "9/10")
        self.assertEqual(A.check_value(o, "8/10"), "4/5")
        self.assertEqual(A.check_value(o, 2), "2")
        for wrong in ("1 1/2", "abc", ""):
            with self.assertRaises(ValueError):
                A.check_value(o, wrong)

    def test_integer_and_double(self):
        self.assertEqual(A.check_value({"valueType": "kInt"}, " 140"), "140")
        with self.assertRaises(ValueError):                         # Dorico would take 140
            A.check_value({"valueType": "kInt"}, "140.7")
        with self.assertRaises(ValueError):
            A.check_value({"valueType": "kUint8_t"}, "300")
        self.assertEqual(A.check_value({"valueType": "kDouble"}, "0,6"), "0.6")     # Dorico reads "0,6" as 0
        self.assertEqual(A.check_value({"valueType": "kDouble"}, "3/5"), "0.6")
        self.assertEqual(A.check_value({"valueType": "kDouble"}, "0"), "0")

    def test_other_types_pass(self):
        self.assertEqual(A.check_value({"valueType": "kString"}, " unis. "), " unis. ")
        self.assertEqual(A.check_value({"valueType": "kNoteheadSetEntityID"}, "noteheadset.large"), "noteheadset.large")


class PretendedDorico:
    """getstatus, getoptions and commands as the Remote Control API answers them; a command sets `becomes`."""

    def __init__(self, options, becomes=None, listing_error=None):
        self.options, self.becomes, self.listing_error, self.commands = options, becomes, listing_error, []

    def remote(self, requests, timeout=None):
        r = requests[0]
        if r.get("message") == "getstatus":
            return [{"message": "status", "hasScore": True, "activeOpenScoreID": 7}]
        if r.get("message") == "getoptions":
            if self.listing_error:
                return [{"message": "response", "code": "kError", "detail": self.listing_error}]
            return [{"message": "optionslist", "options": [dict(o) for o in self.options]}]
        self.commands.append(r["command"])
        if self.becomes is not None:
            self.options[0]["currentValue"] = self.becomes
        return [{"message": "response", "code": "kOK"}]


class SetOptionLive(unittest.TestCase):
    GAP = {"path": "rhythmDotPositionOptions.minimumVoiceColumnGap", "valueType": "kStaveUnit", "currentValue": "7/10"}

    def setUp(self):
        from dorico_bridge import atlas_catalog
        self.set = atlas_catalog.set_option_live

    def test_value_is_sent_the_way_dorico_reads_it(self):
        d = PretendedDorico([dict(self.GAP)], becomes="9/10")
        r = self.set(d, "engraving", self.GAP["path"], "0.9")
        self.assertIn('{string: "9/10"}', d.commands[0])
        self.assertTrue(r["ok"] and r["applied"])
        self.assertEqual((r["previousValue"], r["currentValue"]), ("7/10", "9/10"))

    def test_kok_without_the_value_is_not_ok(self):
        d = PretendedDorico([dict(self.GAP)])                        # kOK, the option stays as it was
        r = self.set(d, "engraving", self.GAP["path"], "4/5")
        self.assertEqual((r["code"], r["applied"], r["ok"]), ("kOK", False, False))

    def test_wrong_path_value_or_id_sends_nothing(self):
        d = PretendedDorico([dict(self.GAP)])
        r = self.set(d, "engraving", "rhythmDotPositionOptions.minimumVoiceColumGap", "4/5")
        self.assertEqual(r["did_you_mean"], [self.GAP["path"]])
        r = self.set(d, "engraving", self.GAP["path"], "wide")
        self.assertEqual(r["code"], "wrong value")
        d2 = PretendedDorico([], listing_error="kInvalidIDSpecified")
        r = self.set(d2, "notation", "a.b", "true", flow_id=9999)    # LIVE-87: such an id stops Dorico
        self.assertIn("flow 9999", r["error"])
        self.assertEqual(d.commands + d2.commands, [])


if __name__ == "__main__":
    unittest.main()
