"""Checks run before anything is shared (dorico_bridge.contribute). No git or network needed."""
import os
import tempfile
import unittest

from dorico_bridge import contribute as C


class Lines(unittest.TestCase):
    def test_english_passes(self):
        self.assertEqual(C.scan_lines("x.py", ['raise SystemExit("no layout named %r" % name)']), [])

    def test_accented_words_in_english_text_pass(self):
        self.assertFalse(C.looks_non_english("Polish vocal music divides after a vowel (prę-dko, wię-kszy)."))
        self.assertFalse(C.looks_non_english('VOWELS = "aąeęioóuy"'))
        self.assertFalse(C.looks_non_english('"(prę-dko, wię-kszy; dictionary hyphenation also allows pręd-ko, więk-szy)"},'))

    def test_polish_sentence_is_flagged(self):
        # a Polish sentence, written with escapes so this file itself stays English
        line = 'print("Nie uda\\u0142o si\\u0119 otworzy\\u0107 pliku")'.encode().decode("unicode_escape")
        self.assertTrue(C.looks_non_english(line))
        self.assertEqual(C.scan_lines("x.py", [line])[0][0], "error")
        self.assertEqual(C.scan_lines("x.md", [line])[0][0], "warning")

    def test_tokens_and_personal_paths(self):
        probs = C.scan_lines("x.md", ["token: ghp_" + "a" * 36, "open " + "/Users/" + "somebody/Music/song.dorico"])
        self.assertEqual(len([p for p in probs if p[0] == "error"]), 2)

    def test_placeholder_paths_pass(self):
        self.assertEqual(C.scan_lines("x.md", ["/Users/you/bridge", "/Users/<name>/x", "/Users/$USER/x"]), [])


class Files(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def write(self, rel, data=b"x"):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def test_projects_only_as_new_fixtures(self):
        self.write("fixtures/F09-new.dorico"); self.write("song.dorico")
        probs = C.check_files(self.d, [("fixtures/F09-new.dorico", "A"), ("song.dorico", "A")])
        errors = [(p[1], p[2]) for p in probs if p[0] == "error"]
        self.assertIn("song.dorico", [e[0] for e in errors])
        self.assertTrue(all("outside fixtures" not in m for f, m in errors if f.startswith("fixtures/")))

    def test_session_files_and_size(self):
        self.write("sessions.json", b"{}"); self.write("big.bin", b"0" * (C.MAX_FILE + 1))
        probs = C.check_files(self.d, [("sessions.json", "A"), ("big.bin", "A")])
        self.assertEqual(sorted(p[1] for p in probs if p[0] == "error"), ["big.bin", "sessions.json"])

    def test_nothing_to_send(self):
        self.assertEqual(C.check_files(self.d, [])[0][0], "error")



class Private(unittest.TestCase):
    def test_terms_and_lyric_phrases(self):
        from dorico_bridge.privacy import PrivateTerms
        pt = PrivateTerms(path=os.path.join(tempfile.mkdtemp(), "none.txt"))
        pt.update({"Jan Kowalski", "Silent Road"}, {"over the hills"})
        self.assertEqual(pt.find("composer = 'Jan\u00a0Kowalski'"), "Jan Kowalski")
        self.assertEqual(pt.find("text: Over the HILLS and far"), "lyrics: over the hills")
        self.assertIsNone(pt.find("barNumberFrequency = kEveryBar"))
        probs = C.scan_lines("SPEC.md", ["e.g. title 'Silent Road'"], pt)
        self.assertEqual(probs[0][0], "error")
        self.assertEqual(C.scan_lines("LICENSE", ["Copyright (c) Jan Kowalski"], pt), [])



class Instructions(unittest.TestCase):
    def test_agent_instructions(self):
        f = C.instruction_problems
        self.assertEqual(f([("README.md", "M")]), [])
        self.assertEqual(f([("AGENTS.md", "M")])[0][0], "error")
        self.assertEqual(f([("AGENTS.md", "M")], allowed=True), [])
        self.assertEqual(f([(".claude/skills/x/SKILL.md", "M")], base="origin/main")[0][0], "warning")
        self.assertEqual(f([("AGENTS.md", "M"), ("dorico_bridge/cli.py", "M")], allowed=True)[0][0], "error")


if __name__ == "__main__":
    unittest.main()
