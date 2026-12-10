import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge import popover_corpus as PC  # noqa: E402


class Corpus(unittest.TestCase):
    def test_generate_resumes_and_dedupes(self):
        answers = iter([{"items": [{"text": "mf"}, {"text": "fp"}, {"text": "mf"}]},
                        {"items": [{"text": "sfz"}]}, {"items": []}] + [{"items": []}] * 20)

        def call(p):
            return {"message": {"content": json.dumps(next(answers))}}
        with tempfile.TemporaryDirectory() as atlas:
            n = PC.generate(atlas, per_kind=3, kinds=["dynamic"], seeds=[("dynamic", "p")], call=call, url=None,
                            log=lambda s: None)
            self.assertEqual(n["dynamic"], 3)                             # p (seed), mf, fp
            self.assertEqual(PC.load_corpus(PC.corpus_path(atlas)),
                             [("dynamic", "p"), ("dynamic", "mf"), ("dynamic", "fp")])
            n = PC.generate(atlas, per_kind=4, kinds=["dynamic"], call=call, url=None, log=lambda s: None)
            self.assertEqual(n["dynamic"], 4)                             # sfz added on resume


if __name__ == "__main__":
    unittest.main()
