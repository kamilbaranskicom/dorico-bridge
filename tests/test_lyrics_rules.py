"""Language-dependent division of sung words (lyrics.HYPHENATION_RULES). No Dorico project needed."""
import unittest

from dorico_bridge.lyrics import divide_after_vowel, HYPHENATION_RULES


class PolishDivision(unittest.TestCase):
    def f(self, a, b):
        return divide_after_vowel(a, b, "pl")

    def test_consonants_move_to_the_next_syllable(self):
        self.assertEqual(self.f("pręd", "ko"), ("prę", "dko"))
        self.assertEqual(self.f("więk", "szy"), ("wię", "kszy"))
        self.assertEqual(self.f("Kol", "ędy"), ("Ko", "lędy"))

    def test_correct_divisions_stay(self):
        for a, b in [("prę", "dko"), ("Bo", "ga"), ("Chry", "stus"), ("wsta", "wa"), ("nie", "bo")]:
            self.assertEqual(self.f(a, b), (a, b))

    def test_glide_may_close_a_syllable(self):
        self.assertEqual(self.f("naj", "wię"), ("naj", "wię"))

    def test_left_alone(self):
        self.assertEqual(self.f("w", "szy"), ("w", "szy"))            # no vowel in the first part
        self.assertEqual(self.f("cza,", "Kró"), ("cza,", "Kró"))  # punctuation
        self.assertEqual(self.f("", "ko"), ("", "ko"))

    def test_unknown_language(self):
        with self.assertRaises(KeyError):
            divide_after_vowel("ab", "cd", "xx")

    def test_rule_is_described(self):
        self.assertIn("vowel", HYPHENATION_RULES["pl"]["rule"])


if __name__ == "__main__":
    unittest.main()
