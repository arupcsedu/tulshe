"""Synthetic controls; no CUDA, model, SDK library or resource execution."""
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


n = load(HERE / "extended_numeric.py", "extended_numeric_cpu_controls")
old = load(HERE.parents[1] / "independent/test_maya_verification.py", "frozen_synthetic_maya_controls")


def fixture():
    record = old.bundle()[0]
    for row in record["launches"]:
        row.update(launch_config=None, runtime_result=0 if row["runtime_correlation_id"] else None,
                   driver_entry_sequence=0)
    for row in record["kernels"]:
        row["execution_config"] = {"grid": [1, 1, 1], "block": [32, 1, 1], "shared_memory_bytes": 0}
    return record


def extended(driver_only=False):
    record = fixture()
    row = record["launches"][0]
    cfg = {"grid": [8, 1, 1], "block": [128, 1, 1], "shared_memory_bytes": 256,
           "attribute_count": 0}
    row.update(driver_cbid=652, runtime_cbid=430, launch_config=copy.deepcopy(cfg), driver_entry_sequence=6)
    record["kernels"][0]["execution_config"] = {key: copy.deepcopy(cfg[key]) for key in n.EXECUTION_KEYS}
    if driver_only:
        row.update(runtime_cbid=0, runtime_correlation_id=0, runtime_entry_sequence=0,
                   runtime_exit_sequence=0, runtime_result=None)
    return record


class ExtendedNumericControls(unittest.TestCase):
    def test_legacy_geometry_extension_preserves_all_original_numeric_joins(self):
        r = fixture()
        result = n.verify_numeric(r)
        self.assertEqual(result["metrics"]["kernel_events"], 26)
        self.assertEqual(result["launch_aliases"]["extended_nested_runtime_enqueue_calls"], 0)
        self.assertFalse(result["full_request_kernel_time_established"])
        self.assertFalse(result["model_request_qualified"])

    def test_closed_shared_correlation_nested_extended_launch_with_activity_geometry(self):
        r = extended()
        before = copy.deepcopy(r)
        result = n.verify_numeric(r)
        self.assertEqual(r, before)
        self.assertEqual(result["launch_aliases"]["extended_nested_runtime_enqueue_calls"], 1)
        self.assertTrue(result["launch_aliases"]["external_extended_native_calibration_required"])
        self.assertEqual(result["metrics"]["extended_kernel_geometry_matches"], 1)

    def test_driver_only_extended_launch_has_no_runtime_status_or_alias(self):
        result = n.verify_numeric(extended(True))
        self.assertEqual(result["launch_aliases"]["extended_driver_only_enqueue_calls"], 1)

    def test_all_nonzero_attributes_are_refused(self):
        for count in (1, 2, 65536, True):
            with self.subTest(count=count):
                r = extended()
                r["launches"][0]["launch_config"]["attribute_count"] = count
                with self.assertRaises(ValueError):
                    n.verify_numeric(r)

    def test_cooperative_cluster_device_and_extra_attribute_claims_are_refused(self):
        for key in ("cooperative", "cluster_dimension", "device_id", "attrs", "function"):
            r = extended()
            r["launches"][0]["launch_config"][key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_missing_extended_configuration_is_refused(self):
        r = extended()
        r["launches"][0]["launch_config"] = None
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_dimensions_are_three_positive_uint32_integers(self):
        for key in ("grid", "block"):
            for value in ([], [1, 1], [1, 1, 1, 1], [0, 1, 1], [-1, 1, 1],
                          [1.0, 1, 1], [True, 1, 1], [2 ** 32, 1, 1]):
                r = extended()
                r["launches"][0]["launch_config"][key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    n.verify_numeric(r)

    def test_block_product_is_bounded_before_multiplication_can_supply_authority(self):
        r = extended()
        r["launches"][0]["launch_config"]["block"] = [33, 33, 1]
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_dynamic_shared_memory_is_bounded_integer(self):
        for value in (-1, 2 ** 32, 1.0, True):
            r = extended()
            r["launches"][0]["launch_config"]["shared_memory_bytes"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_captured_extended_creator_is_not_relabelled_as_driver307(self):
        r = extended()
        r["launches"][0]["capture_active"] = True
        with self.assertRaisesRegex(ValueError, "CAPTURED_EXTENDED_CREATOR_NOT_CALIBRATED"):
            n.verify_numeric(r)

    def test_ptsz_cooperative_and_unknown_driver_cbids_are_refused(self):
        for cbid in (653, 442, 477, 0, 9999):
            r = extended()
            r["launches"][0]["driver_cbid"] = cbid
            with self.subTest(cbid=cbid), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_extended_runtime_requires_exact_extended_driver_pair(self):
        r = extended()
        r["launches"][0].update(driver_cbid=307, driver_entry_sequence=0, launch_config=None)
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_different_runtime_correlation_is_not_an_assumed_alias(self):
        r = extended()
        r["launches"][0]["runtime_correlation_id"] += 1
        with self.assertRaisesRegex(ValueError, "ONLY_CLOSED_SHARED_CORRELATION_RUNTIME_ALIAS"):
            n.verify_numeric(r)

    def test_runtime_only_enqueues_are_refused(self):
        r = extended()
        r["launches"][0]["driver_correlation_id"] = 0
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_both_api_return_values_must_be_observed_success(self):
        for key in ("runtime_result", "result"):
            for value in (1, None, True):
                r = extended()
                r["launches"][0][key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    n.verify_numeric(r)

    def test_driver_only_cannot_claim_a_runtime_result(self):
        r = extended(True)
        r["launches"][0]["runtime_result"] = 0
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_runtime_must_strictly_enclose_driver_entry_and_exit(self):
        for entry in (0, 5, 7, 8, 9):
            r = extended()
            r["launches"][0]["driver_entry_sequence"] = entry
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_extended_entry_cannot_reuse_a_global_marker_sequence(self):
        r = extended()
        r["launches"][0]["driver_entry_sequence"] = r["stages"][0]["sequence"]
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_every_extended_activity_geometry_component_matches(self):
        for key in ("grid", "block", "shared_memory_bytes"):
            r = extended()
            geometry = r["kernels"][0]["execution_config"]
            if key == "shared_memory_bytes":
                geometry[key] += 1
            else:
                geometry[key][0] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_kernel_configuration_schema_is_closed(self):
        r = extended()
        r["kernels"][0]["execution_config"]["attribute_count"] = 0
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_signed_activity_geometry_cannot_wrap_negative_or_exceed_int32(self):
        for key, value in (("shared_memory_bytes", -1), ("shared_memory_bytes", 2 ** 31),
                           ("grid", [-1, 1, 1]), ("grid", [2 ** 31, 1, 1])):
            r = extended()
            r["kernels"][0]["execution_config"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                n.verify_numeric(r)

    def test_unjoined_kernel_remains_refused(self):
        r = extended()
        r["kernels"][0]["correlation_id"] += 999
        with self.assertRaises(ValueError):
            n.verify_numeric(r)

    def test_legacy_launch_cannot_acquire_extended_config(self):
        r = fixture()
        r["launches"][0]["launch_config"] = extended()["launches"][0]["launch_config"]
        with self.assertRaises(ValueError):
            n.verify_numeric(r)


if __name__ == "__main__":
    unittest.main()
