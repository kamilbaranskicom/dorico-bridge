"""The dialogs that hammerspoon/doricobridge.lua answers by itself while a project opens (M.openAnswers)."""
import os
import re
import unittest

LUA = os.path.join(os.path.dirname(__file__), "..", "hammerspoon", "doricobridge.lua")


def open_answers():
    with open(LUA, encoding="utf-8") as f:
        src = f.read()
    block = re.search(r"^M\.openAnswers = \{\n(.*?)^\}", src, re.S | re.M).group(1)
    rules = []
    for line in block.splitlines():
        m = re.match(r'\s*\{\s*(?:text = "([^"]*)",\s*)?button = "([^"]*)"', line)
        if m:
            rules.append((m.group(1), m.group(2)))
    return rules


def answer(text, buttons, rules):
    """Same choice as answerFor() in the Lua: the first rule whose text is in the dialog and whose button is there."""
    low = text.lower()
    for t, b in rules:
        if (t is None or t.lower() in low) and b in buttons:
            return b
    return None


class OpenAnswersTest(unittest.TestCase):
    def setUp(self):
        self.rules = open_answers()

    def test_rules_parsed(self):
        self.assertIn(("essential component", "OK"), self.rules)

    def test_missing_impulse_response(self):
        # KNOWLEDGE LIVE-40: VST Audio Engine, REVerence impulse responses missing
        text = "Cannot locate Impulse Response File"
        self.assertEqual(answer(text, ["Cancel", "Cancel All", "Locate"], self.rules), "Cancel All")
        self.assertEqual(answer(text, ["Cancel", "Locate"], self.rules), "Cancel")

    def test_never_locate_or_browse(self):
        for _, button in self.rules:
            self.assertNotIn(button.lower().rstrip(". …"), ("locate", "browse", "find"))


if __name__ == "__main__":
    unittest.main()
