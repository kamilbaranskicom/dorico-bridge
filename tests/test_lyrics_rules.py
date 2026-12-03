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

    def test_errors_under_every_convention(self):
        from dorico_bridge.lyrics import division_problem
        self.assertIn("'cz'", division_problem("Pac", "zek", "pl"))
        self.assertIn("'sz'", division_problem("wies", "zać", "pl"))
        self.assertIn("no vowel", division_problem("Chr", "ystus", "pl"))

    def test_dictionary_or_convention_divisions_are_not_errors(self):
        from dorico_bridge.lyrics import division_problem
        for a, b in [("pręd", "ko"), ("prę", "dko"), ("Pan", "na"), ("Pa", "nna"), ("od", "zy"), ("roz", "bły"),
                     ("cza,", "Kró"), ("w_sta", "jen")]:
            self.assertIsNone(division_problem(a, b, "pl"), (a, b))

    def test_rule_is_described(self):
        self.assertIn("vowel", HYPHENATION_RULES["pl"]["rule"])


if __name__ == "__main__":
    unittest.main()
