"""Tests for Block 1-3 offline atlas pipeline (diff, labels, summarize)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dorico_bridge import atlas as A  # noqa: E402
from dorico_bridge import atlas_diff as AD  # noqa: E402
from dorico_bridge import atlas_enrich as AE  # noqa: E402
from dorico_bridge import atlas_labels as AL  # noqa: E402
from dorico_bridge import atlas_summarize as AS  # noqa: E402
from dorico_bridge import dashboard as DB  # noqa: E402


class TestAtlasPipeline(unittest.TestCase):
    def test_diff_atlas_detects_change_writes_crop_and_resumes(self):
        from PIL import Image, ImageDraw

        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            www = os.path.join(td, "www")
            DB.install_www(www)
            pdir = os.path.join(atlas, "pdf", "mac1")
            rdir = os.path.join(atlas, "results", "mac1")
            os.makedirs(pdir, exist_ok=True)
            os.makedirs(rdir, exist_ok=True)

            base_img = Image.new("RGB", (200, 120), "white")
            base_img.save(os.path.join(pdir, "F08-baseline.pdf"))
            base_img.save(os.path.join(pdir, "same.pdf"))

            changed_img = Image.new("RGB", (200, 120), "white")
            ImageDraw.Draw(changed_img).rectangle([80, 40, 130, 75], fill="black")
            changed_img.save(os.path.join(pdir, "diff.pdf"))

            recs = [
                {"key": "engraving|a.same|1|F08.dorico", "phase": "options-engraving", "path": "a.same",
                 "value": "1", "fixture": "F08.dorico", "host": "mac1", "result": "set", "pdf": "pdf/mac1/same.pdf"},
                {"key": "engraving|a.diff|1|F08.dorico", "phase": "options-engraving", "path": "a.diff",
                 "value": "1", "fixture": "F08.dorico", "host": "mac1", "result": "set", "pdf": "pdf/mac1/diff.pdf"},
            ]
            with open(os.path.join(rdir, "options-engraving.jsonl"), "w", encoding="utf-8") as f:
                for r in recs:
                    f.write(json.dumps(r) + "\n")

            summary = AD.diff_atlas(atlas, www=www, workers=1, log=lambda s: None)
            self.assertEqual(summary["totals"]["diffed"], 2)
            self.assertEqual(summary["totals"]["changed"], 1)
            self.assertEqual(summary["totals"]["visible_options"], 1)
            diff_opt = summary["options"]["a.diff"]
            self.assertEqual(diff_opt["visible_on"], ["F08.dorico"])
            self.assertEqual(len(diff_opt["sample_crops"]), 1)
            crop_abs = os.path.join(atlas, diff_opt["sample_crops"][0])
            self.assertTrue(os.path.isfile(crop_abs))

            # Second run should resume cleanly with zero additional work.
            summary2 = AD.diff_atlas(atlas, www=www, workers=1, log=lambda s: None)
            self.assertEqual(summary2["totals"]["diffed"], 2)

            with open(os.path.join(www, "manifest.json"), encoding="utf-8") as f:
                manifest = json.load(f)
            b1 = [s for s in manifest["pipeline"] if s["id"] == "block-1-atlas-diff"][0]
            self.assertEqual(b1["status"], "done")

    def test_labels_and_summarize_resumable(self):
        with tempfile.TemporaryDirectory() as td:
            atlas = os.path.join(td, "atlas")
            www = os.path.join(td, "www")
            os.makedirs(os.path.join(atlas, "api"), exist_ok=True)
            os.makedirs(os.path.join(atlas, "diff"), exist_ok=True)
            DB.install_www(www)

            with open(os.path.join(atlas, "api", "engraving.json"), "w", encoding="utf-8") as f:
                json.dump({"options": [
                    {"path": "chordSymbolEngravingOptions.openFifthAppearance", "valueType": "kEnum",
                     "currentValue": "k5", "enumValues": ["k5", "kOmit3"]},
                    {"path": "restsEngravingOptions.combineMultipleRests", "valueType": "kBool",
                     "currentValue": "true"},
                ]}, f)
            with open(os.path.join(atlas, "diff", "summary.json"), "w", encoding="utf-8") as f:
                json.dump({"options": {
                    "chordSymbolEngravingOptions.openFifthAppearance": {
                        "trials": 2, "changed_trials": 2, "visible_on": ["F08.dorico"],
                    },
                }}, f)

            qm = {"EngravingOptionsDialog": ["Open fifth appearance", "Combine multiple bar rests"]}
            help_links = [{"help_id": "chord_symbol_engraving_options", "path": "/en/chord.html",
                           "url": "https://help.steinberg.net/en/chord.html"}]
            lbl_res = AL.build_labels(atlas, www=www, qm_strings=qm, help_links=help_links, log=lambda s: None)
            self.assertEqual(lbl_res["matched"], 2)
            ent = lbl_res["labels"]["chordSymbolEngravingOptions.openFifthAppearance"]
            self.assertEqual(ent["label"], "Open fifth appearance")
            self.assertIn("chord.html", ent["manual_url"])

            calls = []

            def fake_transport(payload):
                calls.append(payload)
                req_items = json.loads(payload["messages"][1]["content"].split("\n", 1)[1])
                items = [{"path": it["path"], "what_it_changes": "Changes " + it["path"],
                          "when_to_use": "Use for layout.", "keywords": ["dorico"]} for it in req_items]
                return {"message": {"content": json.dumps({"items": items})}}

            s1 = AS.summarize_atlas(atlas, www=www, batch_size=1, log=lambda s: None, transport=fake_transport)
            self.assertEqual(s1["summarized"], 2)
            self.assertEqual(len(calls), 2)

            # Second call with from_end=True should skip all already-summarized paths cleanly (0 new calls).
            s2 = AS.summarize_atlas(atlas, www=www, batch_size=1, from_end=True, log=lambda s: None, transport=fake_transport)
            self.assertEqual(s2["summarized"], 2)
            self.assertEqual(len(calls), 2)

            # Removing one option from primary shard and running from_end=True writes only the missing one to host shard.
            with open(os.path.join(atlas, "api", "engraving.json"), "w", encoding="utf-8") as f:
                json.dump({"options": [
                    {"path": "chordSymbolEngravingOptions.openFifthAppearance", "valueType": "kEnum",
                     "currentValue": "k5", "enumValues": ["k5", "kOmit3"]},
                    {"path": "restsEngravingOptions.combineMultipleRests", "valueType": "kBool",
                     "currentValue": "true"},
                    {"path": "barlineOptions.extraTest", "valueType": "kBool", "currentValue": "false"},
                ]}, f)
            s3 = AS.summarize_atlas(atlas, www=www, batch_size=1, from_end=True, log=lambda s: None, transport=fake_transport)
            self.assertEqual(s3["summarized"], 3)
            self.assertEqual(len(calls), 3)
            self.assertTrue(os.path.isfile(s3["out"]) and os.path.basename(s3["out"]).startswith("options-"))

            with open(os.path.join(www, "manifest.json"), encoding="utf-8") as f:
                manifest = json.load(f)
            b2 = [s for s in manifest["pipeline"] if s["id"] == "block-2-merge-labels"][0]
            b3 = [s for s in manifest["pipeline"] if s["id"] == "block-3-qwen-summaries"][0]
            self.assertEqual(b2["status"], "done")
            self.assertEqual(b3["status"], "done")

            # Block 10 bilingual enrichment across properties, popovers, and options (forward + from-end)
            os.makedirs(os.path.join(atlas, "properties"), exist_ok=True)
            os.makedirs(os.path.join(atlas, "popovers"), exist_ok=True)
            with open(os.path.join(atlas, "properties", "summary.json"), "w", encoding="utf-8") as f:
                json.dump({"items": {"kEventMuted": {"displayName": "Suppress playback", "contexts": ["write:notes"], "changed": 1}}}, f)
            with open(os.path.join(atlas, "popovers", "summary.json"), "w", encoding="utf-8") as f:
                json.dump({"by_kind": {"dynamic": {"trials": 2, "changed": 2, "accepted": ["f", "p"]}}}, f)

            ecalls = []

            def fake_enrich(payload):
                ecalls.append(payload)
                req_items = json.loads(payload["messages"][1]["content"].split("\n", 1)[1])
                out = [{"key": it["key"], "what_it_changes": "Changes " + it["key"],
                        "when_to_use": "Use in score.", "aliases_en": ["en alias"], "aliases_pl": ["pl alias"]}
                       for it in req_items]
                return {"message": {"content": json.dumps({"items": out})}}

            e1 = AE.enrich_atlas(atlas, www=www, batch_size=2, log=lambda s: None, transport=fake_enrich)
            self.assertEqual(e1["enriched"], 5)
            e2 = AE.enrich_atlas(atlas, www=www, batch_size=2, from_end=True, log=lambda s: None, transport=fake_enrich)
            self.assertEqual(e2["enriched"], 5)
            self.assertEqual(len(ecalls), 3)
            self.assertTrue(os.path.isfile(os.path.join(atlas, "enriched", "index.json")))


if __name__ == "__main__":
    unittest.main()
