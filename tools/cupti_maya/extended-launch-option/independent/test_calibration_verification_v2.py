"""Synthetic regression controls for observed nested Driver API suppression."""
import copy
import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


c = load(HERE / "calibration_verification_v2.py", "calibration_v2_cpu")
old = load(HERE / "test_calibration_verification.py", "calibration_original_fixture_only")


def fixture(suppressed=True):
    r, e, o = old.fixture()
    if suppressed:
        r["api_activities"] = [row for row in r["api_activities"] if not (
            row["kind"] == 4 and row["cbid"] == 652 and row["correlation_id"] == 101)]
    return r, e, o


def verify(r, e, o):
    digest = c.v.sha(c.v.packed(r))
    return c.verify_record(r, e, {**o, "receipt_sha256": digest}, digest, "4" * 64, "5" * 64)


class NestedAPIActivityControls(unittest.TestCase):
    def test_outer_runtime_activity_and_closed_driver_callbacks_are_sufficient(self):
        result = verify(*fixture())
        self.assertTrue(result["passed"])
        self.assertEqual(result["schema_version"], "tulshe-maya-extended-native-calibration-verification-v2")
        self.assertEqual(result["api_activity_join_observations"], {
            "standalone_driver_api_activities": 1, "outer_runtime_api_activities": 1,
            "nested_driver_frames": 1, "nested_driver_api_activities_observed": 0,
            "nested_driver_api_activities_suppressed": 1})

    def test_present_nested_driver_activity_still_requires_successful_exact_identity(self):
        result = verify(*fixture(False))
        self.assertEqual(result["api_activity_join_observations"]["nested_driver_api_activities_observed"], 1)
        self.assertEqual(result["api_activity_join_observations"]["nested_driver_api_activities_suppressed"], 0)
        r, e, o = fixture(False)
        next(row for row in r["api_activities"] if row["kind"] == 4 and row["correlation_id"] == 101)["result"] = 1
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_standalone_driver_activity_remains_mandatory(self):
        r, e, o = fixture()
        r["api_activities"] = [row for row in r["api_activities"] if row["correlation_id"] != 100]
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_outer_runtime_activity_remains_mandatory_even_if_nested_driver_activity_exists(self):
        for suppressed in (False, True):
            r, e, o = fixture(suppressed)
            r["api_activities"] = [row for row in r["api_activities"] if row["kind"] != 5]
            with self.subTest(suppressed=suppressed), self.assertRaises(ValueError):
                verify(r, e, o)

    def test_no_suppression_tolerance_for_mismatched_runtime_context_stream_correlation_or_config(self):
        for key, value in (("context_id", 10), ("stream_id", 8), ("correlation_id", 999),
                           ("config", {"grid": [2, 1, 1], "block": [32, 1, 1], "shared_memory_bytes": 0, "attribute_count": 0})):
            r, e, o = fixture()
            for row in r["callbacks"]:
                if row["domain"] == 2:
                    row[key] = copy.deepcopy(value)
            if key == "correlation_id":
                next(row for row in r["api_activities"] if row["kind"] == 5)["correlation_id"] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o)

    def test_no_suppression_tolerance_outside_strict_runtime_entry_driver_entry_exit_runtime_exit(self):
        r, e, o = fixture()
        runtime_exit = next(row for row in r["callbacks"] if row["domain"] == 2 and row["site"] == 1)
        driver_exit = next(row for row in r["callbacks"] if row["domain"] == 1 and row["phase"] == 2 and row["site"] == 1)
        runtime_exit["sequence"], driver_exit["sequence"] = driver_exit["sequence"], runtime_exit["sequence"]
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_duplicate_api_activity_cannot_supply_a_second_or_ambiguous_alias(self):
        r, e, o = fixture()
        r["api_activities"].append(copy.deepcopy(r["api_activities"][-1]))
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_orphan_tracked_enqueue_api_activity_is_refused(self):
        for kind, cbid in ((4, 652), (4, 307), (4, 514), (5, 430), (5, 211)):
            r, e, o = fixture()
            extra = copy.deepcopy(r["api_activities"][0])
            extra.update(kind=kind, cbid=cbid, correlation_id=999)
            r["api_activities"].append(extra)
            with self.subTest(kind=kind, cbid=cbid), self.assertRaisesRegex(
                    ValueError, "EVERY_TRACKED_ENQUEUE_API_ACTIVITY_HAS_ONE_CLOSED_CALLBACK_FRAME"):
                verify(r, e, o)

    def test_original_refusal_is_reproducible_under_original_source(self):
        with self.assertRaisesRegex(ValueError, "EXACT_SUCCESSFUL_ENQUEUE_CALLBACK_AND_API_ACTIVITY_JOIN"):
            old.verify(*fixture())

    def test_unknown_internal_launch_activity_is_not_the_nested_api_suppression_case(self):
        r, e, o = fixture()
        extra = copy.deepcopy(r["api_activities"][0])
        extra["kind"] = 48
        r["api_activities"].append(extra)
        with self.assertRaisesRegex(ValueError, "INTERNAL_LAUNCH_ACTIVITY_IS_A_SEPARATE_UNCALIBRATED_ENQUEUE"):
            verify(r, e, o)


if __name__ == "__main__":
    unittest.main()
