"""Token resolution for headers (layout.resolve). No Dorico project needed."""
import unittest

from dorico_bridge.layout import resolve


class Tokens(unittest.TestCase):
    def test_project_flow_layout_and_page(self):
        shown, un = resolve("{@projectTitle@} - {@flowComposer@} - {@layoutName@} - {@page@}",
                            {"title": "Song"}, {"composer": "Anna"}, {"name": "Violin I", "number": "3"})
        self.assertEqual((shown, un), ("Song - Anna - Violin I - #", []))

    def test_lower_case_and_empty_fields(self):
        self.assertEqual(resolve("{@projecttitle@}|{@flowLyricist@}", {"title": "Song"}, {})[0], "Song|")

    def test_unknown_tokens_are_kept_and_listed(self):
        self.assertEqual(resolve("{@projectDateTimeYear@}", {}, {}), ("{@projectDateTimeYear@}", ["projectDateTimeYear"]))

    def test_flow_number_and_symbols(self):
        self.assertEqual(resolve("{@flowNumber@}. B{@flat@}", {}, {}, flow_number=2)[0], "2. B♭")


if __name__ == "__main__":
    unittest.main()
