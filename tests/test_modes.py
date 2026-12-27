import unittest

from dorico_bridge import modes


class Modes(unittest.TestCase):
    def test_known_commands(self):
        self.assertEqual(modes.required_mode("Page.MoveBarsToNextSystem"), "kEngraveMode")
        self.assertEqual(modes.required_mode("Page.MoveBarsToPreviousSystem"), "kEngraveMode")
        self.assertEqual(modes.required_mode("Edit.SwapVoices"), "kWriteMode")
        self.assertIsNone(modes.required_mode("Edit.Undo"))           # works in both
        self.assertIsNone(modes.required_mode("No.SuchCommand"))      # not tested

    def test_switch_command(self):
        self.assertEqual(modes.switch_command("Page.LockSystem", "kWriteMode"),
                         "Window.SwitchMode?WindowMode=kEngraveMode")
        self.assertIsNone(modes.switch_command("Page.LockSystem", "kEngraveMode"))

    def test_markdown(self):
        md = modes.markdown()
        self.assertIn("## Engrave mode only", md)
        self.assertIn("`Page.MoveBarsToNextSystem`", md)


if __name__ == "__main__":
    unittest.main()
