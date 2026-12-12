"""Pure contract checks for the separate, honest media planning stage."""
from copy import deepcopy
import json
import unittest

from .scene_planning import MAX_EVIDENCE, MAX_SOURCE_BYTES, activity, plan_media


class ScenePlanningTests(unittest.TestCase):
    def payload(self, mode="video"):
        return {
            "mode": mode, "capability_id": "selected-native-profile",
            "model_id": "exact/model", "release_id": "pinned-release",
            "runtime_image_digest": "sha256:" + "a" * 64,
            "checkpoint_digest": "b" * 64, "price_credits": 225,
            "input": {
                "prompt": "Subject: Maya. No camera movement; soft lighting in a studio. Single take.",
                "lyrics": "[Verse 1]\nআকাশে আলো\n[Chorus]\nফিরে এসো\n[Verse 2]\nশেষের সুর",
                "style": "Gentle piano", "master_offset_ms": 2500,
                "performer_consent": {"subject_id": "subject-7", "evidence": "private-proof"},
            },
            "parameters": {"width": 1024, "height": 704, "duration_seconds": 5,
                           "seed": 14, "num_inference_steps": 40, "custom_control": 0.7},
            "conditioning_refs": {
                "reference": {"asset_id": "original-image", "sha256": "c" * 64},
                "master": {"asset_id": "original-master", "sha256": "d" * 64},
            },
            "limits": {"max_execution_seconds": 3000},
        }

    def test_all_media_modes_plan_without_inference_or_input_mutation(self):
        for mode in ("song", "speech", "effects", "image", "video"):
            with self.subTest(mode=mode):
                source = self.payload(mode)
                original = deepcopy(source)
                plan = plan_media(source)
                self.assertEqual(source, original)
                self.assertEqual(plan["model_calls"], 0)
                self.assertEqual(plan["brief"]["text"], source["input"]["prompt"])
                self.assertEqual(plan["constraints"]["parameters"]["seed"], 14)
                self.assertEqual(plan["constraints"]["parameters"]["duration_seconds"], 5)
                self.assertEqual(plan["constraints"]["selection"]["price_credits"], 225)
                self.assertEqual(plan["constraints"]["additional_parameter_names"], ["custom_control"])
                self.assertFalse(plan["scope"]["uploaded_media_inspected"])

    def test_source_spans_preserve_negation_and_unicode_offsets(self):
        source = self.payload()
        source["input"]["prompt"] = "বাংলা 🌅। No camera movement; বিষয়: Maya. নরম আলো।"
        plan = plan_media(source)
        for row in plan["outline"].values():
            for evidence in row["evidence"]:
                original = source["input"][evidence["source"].split(".")[1]]
                self.assertEqual(evidence["text"], original[evidence["start"]:evidence["end"]])
        self.assertEqual(plan["outline"]["motion"]["evidence"][0]["text"], "No camera movement")
        self.assertEqual(plan["outline"]["subject"]["evidence"][0]["text"], "বিষয়: Maya")

    def test_unmentioned_details_stay_unspecified(self):
        source = self.payload("image")
        source["input"]["prompt"] = "একটি সুন্দর ছবি আঁকো"
        source["input"]["style"] = ""
        plan = plan_media(source)
        self.assertTrue(all(row["status"] == "unspecified" for row in plan["outline"].values()))
        self.assertFalse(plan["scope"]["unspecified_details_invented"])

    def test_lyrics_order_and_all_protected_fields_are_bound(self):
        source = self.payload("song")
        original = deepcopy(source)
        plan = plan_media(source)
        self.assertEqual([row["label"] for row in plan["constraints"]["lyrics_sections"]], ["Verse 1", "Chorus", "Verse 2"])
        for mutate in (
            lambda q: q["input"].update(lyrics="different words"),
            lambda q: q["input"]["performer_consent"].update(subject_id="different"),
            lambda q: q["parameters"].update(seed=99),
            lambda q: q["conditioning_refs"]["reference"].update(asset_id="different"),
            lambda q: q.update(runtime_image_digest="sha256:" + "e" * 64),
            lambda q: q.update(price_credits=226),
        ):
            changed = deepcopy(source)
            mutate(changed)
            self.assertNotEqual(plan["source_sha256"], plan_media(changed)["source_sha256"])
        self.assertEqual(source, original)
        reversed_keys = dict(reversed(list(source.items())))
        self.assertEqual(plan["source_sha256"], plan_media(reversed_keys)["source_sha256"])

    def test_bounded_evidence_discloses_omissions_without_rewriting_prompt(self):
        source = self.payload()
        source["input"]["prompt"] = "; ".join("No camera movement " + str(index) for index in range(20))
        plan = plan_media(source)
        self.assertEqual(len(plan["outline"]["camera"]["evidence"]), MAX_EVIDENCE)
        self.assertEqual(plan["outline"]["camera"]["omitted_evidence_count"], 20 - MAX_EVIDENCE)
        self.assertEqual(plan["brief"]["text"], source["input"]["prompt"])

    def test_activity_is_honest_bounded_and_does_not_leak_input(self):
        source = self.payload()
        event = activity(plan_media(source))
        serialized = json.dumps(event, ensure_ascii=False)
        self.assertIn("Rule-based", event["summary"])
        self.assertEqual(event["details"]["model_calls"], 0)
        self.assertLess(len(serialized), 1800)
        for sensitive in (source["input"]["prompt"], "আকাশে আলো", "private-proof", "original-image", "original-master"):
            self.assertNotIn(sensitive, serialized)
        self.assertNotIn("reasoning", serialized)

    def test_rejects_invalid_input_with_value_error(self):
        values = [None, {}, {"mode": "text"}, {"mode": "research"}, {"mode": []}]
        for inputs in ({}, {"prompt": " "}, {"prompt": 4}, {"prompt": "x", "lyrics": []}):
            values.append({"mode": "song", "input": inputs})
        source = self.payload()
        source["parameters"]["seed"] = float("nan")
        values.append(source)
        source = self.payload()
        source["input"]["prompt"] = "x" * (MAX_SOURCE_BYTES + 1)
        values.append(source)
        for value in values:
            with self.subTest(value_type=type(value).__name__), self.assertRaises(ValueError):
                plan_media(value)

    def test_style_is_grounded_separately_and_unknown_reference_names_do_not_expand_activity(self):
        source = self.payload("song")
        source["input"]["prompt"] = "My original requested song"
        source["conditioning_refs"] = {"reference": {}, "master": {}, "x" * 10000: {}}
        plan = plan_media(source)
        self.assertEqual(plan["outline"]["audio_style"]["evidence"][0], {
            "source": "input.style", "text": "Gentle piano", "start": 0, "end": 12,
        })
        event = activity(plan)
        self.assertEqual(event["details"]["reference_count"], 3)
        self.assertEqual(event["details"]["reference_roles"], ["master", "reference"])
        self.assertLess(len(json.dumps(event)), 1800)


if __name__ == "__main__":
    unittest.main()
