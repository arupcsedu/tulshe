"""Synthetic captured-652 creator and historical-graph geometry controls."""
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


n = load(HERE / "extended_numeric_v4.py", "extended_numeric_v4_cpu")
old = load(HERE / "test_extended_numeric.py", "extended_numeric_original_fixture")


def fixture(extended=True):
    r = old.fixture()
    r["creator_provenance"]["policy"] = "captured_driver_307_652_kernel_281_memcpy"
    if extended:
        row = next(row for row in r["launches"] if row["capture_active"])
        frame = next(frame for frame in r["creator_provenance"]["frames"]
                     if frame["correlation_id"] == row["correlation_id"])
        row.update(driver_cbid=652, runtime_cbid=0, runtime_correlation_id=0,
                   runtime_entry_sequence=0, runtime_exit_sequence=0, runtime_result=None,
                   driver_entry_sequence=frame["enter_sequence"],
                   launch_config={"grid": [1, 1, 1], "block": [32, 1, 1], "shared_memory_bytes": 0, "attribute_count": 0})
        frame["driver_cbid"] = 652
        for raw in r["raw_resource_observations"]:
            if raw["driver_origin_correlation_id"] == frame["correlation_id"]:
                raw["driver_origin_cbid"] = 652
        r["runtime_api"]["entry_callbacks"] -= 1
        r["runtime_api"]["exit_callbacks"] -= 1
        next(row for row in r["api_results"] if row["operation"] == "RUNTIME_STREAM_ID_ERROR")["calls"] -= 1
    return r


class CapturedExtendedNumericControls(unittest.TestCase):
    def test_legacy_roles_still_work_under_distinct_creator_policy(self):
        result = n.verify_numeric(fixture(False))
        self.assertEqual(result["metrics"]["kernel_events"], 26)
        self.assertEqual(result["source_creator_authority"]["captured_extended_creator_frames"], 0)

    def test_captured652_entry_is_globally_counted_once_and_all_replays_match_its_geometry(self):
        baseline = fixture(False)
        row = next(row for row in baseline["launches"] if row["capture_active"])
        row.update(runtime_cbid=0, runtime_correlation_id=0, runtime_entry_sequence=0,
                   runtime_exit_sequence=0, runtime_result=None)
        before = n.verify_numeric(baseline)
        r = fixture()
        unchanged = copy.deepcopy(r)
        result = n.verify_numeric(r)
        self.assertEqual(r, unchanged)
        self.assertEqual(result["global_sequence_identities"], before["global_sequence_identities"])
        self.assertEqual(result["source_creator_authority"]["captured_extended_creator_frames"], 1)
        self.assertEqual(result["metrics"]["extended_graph_activity_geometry_matches"], 4)
        self.assertTrue(result["launch_aliases"]["external_captured_extended_native_calibration_required"])
        self.assertFalse(result["full_request_kernel_time_established"])

    def test_captured_runtime430_has_closed_frame_and_requires_separate_external_calibration(self):
        r = fixture()
        old.old.scale_sequences(r)
        row = next(row for row in r["launches"] if row["driver_cbid"] == 652)
        row.update(runtime_cbid=430, runtime_correlation_id=row["driver_correlation_id"],
                   runtime_entry_sequence=row["driver_entry_sequence"] - 1,
                   runtime_exit_sequence=row["driver_exit_sequence"] + 1, runtime_result=0)
        result = n.verify_numeric(r)
        self.assertEqual(result['launch_aliases']['captured_extended_runtime_creator_definitions'],1)
        self.assertTrue(result['launch_aliases']['external_captured_runtime_extended_native_calibration_required'])
        self.assertEqual(result['source_creator_authority']['captured_extended_runtime_creator_frames'],1)
        self.assertFalse(result['model_request_qualified'])
        for key,value in (('runtime_correlation_id',999),('runtime_result',1),('runtime_entry_sequence',row['driver_entry_sequence'])):
            bad=copy.deepcopy(r)
            next(x for x in bad['launches']if x['driver_cbid']==652)[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):n.verify_numeric(bad)

    def test_307_creator_cannot_supply_type_for652_launch(self):
        r = fixture()
        frame = next(frame for frame in r["creator_provenance"]["frames"] if frame["driver_cbid"] == 652)
        frame["driver_cbid"] = 307
        for raw in r["raw_resource_observations"]:
            if raw["driver_origin_correlation_id"] == frame["correlation_id"]:
                raw["driver_origin_cbid"] = 307
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_creator_must_reuse_its_exact_observed_extended_driver_entry(self):
        r = fixture()
        old.old.scale_sequences(r)
        frame = next(frame for frame in r["creator_provenance"]["frames"] if frame["driver_cbid"] == 652)
        frame["enter_sequence"] -= 1
        with self.assertRaisesRegex(ValueError, "CAPTURED_EXTENDED_CREATOR_REUSES_ONLY_ITS_ALREADY_INDEXED_ENTRY"):
            n.verify_numeric(r)

    def test_duplicate_extended_global_entry_is_not_ignored(self):
        r = fixture()
        row = next(row for row in r["launches"] if row["driver_cbid"] == 652)
        row["driver_entry_sequence"] = r["launches"][0]["runtime_entry_sequence"]
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_created_node_keeps_exact_origin_callback_context_and_thread(self):
        for key, value in (("driver_origin_cbid", 307), ("driver_origin_correlation_id", 999), ("host_thread_id", 999)):
            r = fixture()
            raw = next(raw for raw in r["raw_resource_observations"] if raw["callback_id"] == 13 and raw["driver_origin_cbid"] == 652)
            raw[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_source_kernel_type_comes_from_exact_calibrated_creator_class(self):
        r = fixture()
        next(frame for frame in r["creator_provenance"]["frames"] if frame["driver_cbid"] == 652)["derived_node_type"] = 1
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_captured_extended_attributes_are_still_refused(self):
        r = fixture()
        next(row for row in r["launches"] if row["driver_cbid"] == 652)["launch_config"]["attribute_count"] = 1
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_each_historical_clone_replay_geometry_matches_the_captured_source(self):
        for key, value in (("grid", [2, 1, 1]), ("block", [64, 1, 1]), ("shared_memory_bytes", 1)):
            r = fixture()
            kernel = next(kernel for kernel in r["kernels"] if kernel["graph_node_id"] == 200)
            kernel["execution_config"][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "GRAPH_ACTIVITY_GEOMETRY_MATCHES_CAPTURED_EXTENDED_SOURCE"):
                n.verify_numeric(r)

    def test_clone_cannot_borrow_another_source_root_or_raw_node_type(self):
        r = fixture()
        node = next(node for node in r["graph_nodes"] if node["node_id"] == 200)
        node.update(original_node_id=101, source_node_id=101)
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_unknown_captured_creator_remains_refused(self):
        r = fixture()
        next(frame for frame in r["creator_provenance"]["frames"] if frame["driver_cbid"] == 652)["driver_cbid"] = 653
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_old_creator_policy_is_not_implicitly_promoted(self):
        r = fixture()
        r["creator_provenance"]["policy"] = "captured_driver_307_kernel_281_memcpy"
        with self.assertRaises(ValueError):
            n.verify_numeric(r)


if __name__ == "__main__":
    unittest.main()
