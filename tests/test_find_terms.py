import unittest

from dorico_bridge import terms as T


def _ix():
    return T.Index([
        ("verticalStaveGapOptions.staveToStaveGap", [("verticalStaveGapOptions.staveToStaveGap", 1.0)]),
        ("verticalStaveGapOptions.interSystemGap", [("verticalStaveGapOptions.interSystemGap", 1.0)]),
        ("hideEmptyStavesPolicy", [("hideEmptyStavesPolicy", 1.0), ("Hide empty staves:", 0.6)]),
        ("multiRestOptions.multiRestBarWidth", [("multiRestOptions.multiRestBarWidth", 1.0)]),
        ("Edit.Paste", [("Edit.Paste", 1.0), ("Paste", 1.0)]),
        ("Edit.Copy", [("Edit.Copy", 1.0), ("Copy", 1.0)]),
    ])


class TermsTest(unittest.TestCase):
    def test_split_ident(self):
        self.assertEqual(T.words(T.split_ident("verticalStaveGapOptions.staveToStaveGap")),
                         ["vertical", "stave", "gap", "options", "stave", "stave", "gap"])
        self.assertEqual(T.words(T.split_ident("kTransposingScore Edit.CreateSystemBreak")),
                         ["transposing", "score", "edit", "create", "system", "break"])

    def test_synonyms_across_languages(self):
        # requests in Polish (the synonym groups carry the English and internal names)
        ix = _ix()
        cases = {"odstep miedzy pieciolinami": "verticalStaveGapOptions.staveToStaveGap",
                 "odleglosc miedzy systemami": "verticalStaveGapOptions.interSystemGap",
                 "ukryj puste pieciolinie": "hideEmptyStavesPolicy",
                 "szerokosc pauzy wielotaktowej": "multiRestOptions.multiRestBarWidth",
                 "wklej": "Edit.Paste",
                 # diacritics are ignored: "pi\u0119ciolinie" (built with chr to keep this file in ASCII)
                 "ukryj puste pi" + chr(0x119) + "ciolinie": "hideEmptyStavesPolicy"}
        for q, want in cases.items():
            self.assertEqual(ix.search(T.concepts(q))[0][1], want, q)

    def test_unknown_words_do_not_count(self):
        self.assertEqual(_ix().search(T.concepts("hide empty staves in the Christmas carols score"))[0][1],
                         "hideEmptyStavesPolicy")


if __name__ == "__main__":
    unittest.main()
