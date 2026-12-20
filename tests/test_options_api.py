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


if __name__ == "__main__":
    unittest.main()
