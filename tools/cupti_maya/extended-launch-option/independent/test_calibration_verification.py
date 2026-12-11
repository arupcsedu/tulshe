"""Original synthetic control records; no native origin or resource actions."""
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


c = load(HERE / "calibration_verification.py", "calibration_cpu_verifier")
model = load(HERE / "test_extended_verification.py", "model_fixture_for_calibration_cpu")


def fixture(route="paired"):
    e = {**model.bundle()[1], "route": route, "build_id": "1" * 64,
         "source_sha256": "2" * 64, "binary_sha256": "3" * 64}
    cfg = {"grid": [1, 1, 1], "block": [32, 1, 1], "shared_memory_bytes": 0, "attribute_count": 0}
    r = {"schema_version": "tulshe-cupti-extended-launch-control-raw-v1", "route": route,
        "hardware": {"physical_device": 0, "logical_device": 0, "uuid": e["gpu_uuid"],
            "driver_version": e["driver_version"], "compute_major": 8, "compute_minor": 0,
            "device_count": 1, "total_memory_bytes": 80 * 1024 ** 3},
        "cupti_version": 26, "runtime_version": 12080, "process_id": 1,
        "monotonic_start_ns": 1, "monotonic_finish_ns": 1000, "start_ns": 10, "finish_ns": 500,
        "errors": 0, "callbacks": [], "kernels": [], "api_activities": [],
        "resource_observations": [], "node_queries": [], "readbacks": [], "api_results": [],
        "unknown_activity_kinds": [], "dropped_records": 0, "parser_errors": 0,
        "buffer_stats": {"requested": 1, "handed": 1, "returned": 1, "denied": 0,
            "outstanding": 0, "active_callbacks": 0, "pool_count": 4, "buffer_bytes": 1024 ** 2},
        "finalization": {"normal_flush_result": 0, "forced_flush_result": 0, "disable_kernel_result": 0,
            "disable_driver_result": 0, "disable_runtime_result": 0, "unsubscribe_result": 0,
            "full_process_measurement": False}}
    counter = 0

    def seq():
        nonlocal counter
        counter += 1
        return counter

    def event(domain, cbid, site, correlation, phase, config=cfg):
        row = {"domain": domain, "cbid": cbid, "site": site, "sequence": seq(), "host_thread_id": 11,
            "context_id": 9, "stream_id": 7, "correlation_id": correlation, "phase": phase,
            "result": None if site == 0 else 0, "config": copy.deepcopy(config)}
        r["callbacks"].append(row)
        return row

    calls = (*c.SHARED_SETUP, *c.ROUTE_CALLS[route], c.SHARED_CLOSE[0],
             *(("RUNTIME_LIBRARY_UNLOAD",) if route == "paired" else ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY")),
             *c.SHARED_CLOSE[1:])
    read = 0
    for operation in calls:
        if operation in ("DRIVER_EXTENDED_LAUNCH", "DRIVER_CAPTURED_EXTENDED_LAUNCH"):
            event(1, 652, 0, 100, 1 if route == "paired" else 3)
            if route != "paired":
                r["resource_observations"].append({"cbid": 13, "graph_id": 7, "node_id": 100,
                    "original_node_id": 0, "raw_node_type": 0, "host_thread_id": 11, "sequence": seq(), "phase": 3})
            event(1, 652, 1, 100, 1 if route == "paired" else 3)
        elif operation == "RUNTIME_EXTENDED_LAUNCH":
            event(2, 430, 0, 101, 2)
            event(1, 652, 0, 101, 2)
            event(1, 652, 1, 101, 2)
            event(2, 430, 1, 101, 2)
        elif operation == "DRIVER_GRAPH_LAUNCH":
            event(1, 514, 0, 2000, 4, None)
            event(1, 514, 1, 2000, 4, None)
        r["api_results"].append({"operation": operation, "result": 0, "sequence": seq()})
        if operation == "CUPTI_QUERY_NODE_ID":
            r["node_queries"].append({"graph_id": 7, "node_id": 100, "node_type": 0, "result": 0, "sequence": seq()})
        if operation == "DRIVER_READBACK":
            read += 1
            slot, value = (read, read * 11) if route == "paired" else (3, 33)
            r["readbacks"].append({"slot": slot, "expected": value, "observed": value, "result": 0, "sequence": seq()})
    for row in r["callbacks"]:
        if row["site"] == 0:
            r["api_activities"].append({"kind": 4 if row["domain"] == 1 else 5,
                "cbid": row["cbid"], "process_id": 1, "host_thread_id": 11,
                "correlation_id": row["correlation_id"], "result": 0,
                "start_ns": 20 + row["sequence"], "end_ns": 23 + row["sequence"]})
    for i, correlation in enumerate((100, 101) if route == "paired" else (2000,)):
        r["kernels"].append({"start_ns": 200 + i * 20, "end_ns": 210 + i * 20,
            "device_id": 0, "context_id": 9, "stream_id": 7, "correlation_id": correlation,
            "graph_id": 0 if route == "paired" else 7, "graph_node_id": 0 if route == "paired" else 100,
            "grid_id": i + 1, "execution_config": {key: copy.deepcopy(cfg[key]) for key in c.n.EXECUTION_KEYS}})
    digest = c.v.sha(c.v.packed(r))
    o = {"schema_version": "tulshe-cupti-control-run-v1", "mode": "extended_launch_calibration_gpu0", "route": route,
        "binary_sha256": e["binary_sha256"], "receipt_sha256": digest, "exit_code": 0,
        "timed_out": False, "signal": None, "output_fsync_confirmed": True, "exclusive_root_custody": True,
        "physical_device": 0, "gpu_uuid_before": e["gpu_uuid"], "gpu_uuid_after": e["gpu_uuid"]}
    return r, e, o


def verify(r, e, o):
    digest = c.v.sha(c.v.packed(r))
    return c.verify_record(r, e, {**o, "receipt_sha256": digest}, digest, "4" * 64, "5" * 64)


class CalibrationControls(unittest.TestCase):
    def test_synthetic_paired_pattern_has_no_cryptographic_or_captured_creator_authority(self):
        proof = verify(*fixture())
        self.assertTrue(proof["passed"])
        self.assertEqual(set(proof), set(c.v.CALIBRATION_KEYS))
        self.assertEqual(proof["numeric_policy"], c.v.CALIBRATION_POLICY)
        self.assertFalse(proof["cryptographic_origin_authenticated"])
        self.assertFalse(proof["numeric_policy"]["captured_extended_creator_authority"])

    def test_captured_control_requires_explicit_query_and_remains_distinct_observation(self):
        proof = verify(*fixture("captured_driver"))
        self.assertEqual(proof["schema_version"], "tulshe-maya-captured-extended-native-observation-verification-v1")
        self.assertFalse(proof["numeric_policy"]["model_captured_extended_creator_authority"])

    def test_runtime430_lowering_to307_is_not_assumed_the652_pattern(self):
        r, e, o = fixture()
        for row in r["callbacks"]:
            if row["phase"] == 2 and row["domain"] == 1:
                row["cbid"] = 307
        for row in r["api_activities"]:
            if row["kind"] == 4 and row["correlation_id"] == 101:
                row["cbid"] = 307
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_shared_correlation_is_proved_not_inferred_from_adjacent_errors(self):
        r, e, o = fixture()
        for row in r["callbacks"]:
            if row["domain"] == 2:
                row["correlation_id"] = 999
        next(row for row in r["api_activities"] if row["kind"] == 5)["correlation_id"] = 999
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_runtime_and_driver_geometry_must_match(self):
        r, e, o = fixture()
        for row in r["callbacks"]:
            if row["domain"] == 2:
                row["config"]["block"][0] = 64
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_nonzero_api_status_and_missing_results_refused(self):
        for value in (1, None):
            r, e, o = fixture()
            r["callbacks"][-1]["result"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                verify(r, e, o)

    def test_loss_unknown_kind_or_open_buffer_refuses_calibration(self):
        for key in ("dropped_records", "parser_errors", "errors"):
            r, e, o = fixture()
            r[key] = 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o)
        r, e, o = fixture()
        r["unknown_activity_kinds"] = [999]
        with self.assertRaises(ValueError):
            verify(r, e, o)
        r, e, o = fixture()
        r["buffer_stats"]["active_callbacks"] = 1
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_internal48_not_treated_as_unused_cbid652_alias(self):
        r, e, o = fixture()
        row = copy.deepcopy(r["api_activities"][0])
        row["kind"] = 48
        r["api_activities"].append(row)
        with self.assertRaisesRegex(ValueError, "INTERNAL_LAUNCH_ACTIVITY_IS_A_SEPARATE_UNCALIBRATED_ENQUEUE"):
            verify(r, e, o)

    def test_wrong_root_gpu_failure_or_binary_refuses_even_perfect_numbers(self):
        for key, value in (("physical_device", 4), ("exit_code", 73), ("binary_sha256", "f" * 64)):
            r, e, o = fixture()
            o[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o)

    def test_readbacks_are_exact_control_values(self):
        r, e, o = fixture()
        r["readbacks"][0].update(expected=22, observed=22)
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_explicit_api_and_readback_sequences_are_not_merely_unique(self):
        r, e, o = fixture()
        a, b = r["api_results"][:2]
        a["sequence"], b["sequence"] = b["sequence"], a["sequence"]
        with self.assertRaises(ValueError):
            verify(r, e, o)
        r, e, o = fixture()
        r["readbacks"][0]["sequence"] = max(row["sequence"] for row in r["api_results"]) + 1
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_wrapped_signed_kernel_metadata_cannot_supply_calibration(self):
        for value in (-1, 2 ** 31):
            r, e, o = fixture()
            r["kernels"][0]["execution_config"]["shared_memory_bytes"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                verify(r, e, o)

    def test_captured_query_does_not_borrow_raw_type_or_other_node(self):
        for key, value in (("node_type", 1), ("node_id", 999)):
            r, e, o = fixture("captured_driver")
            r["node_queries"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o)

    def test_actual_activity_geometry_and_count_refuse_unjoined_extra_work(self):
        r, e, o = fixture()
        r["kernels"][0]["execution_config"]["block"][0] = 64
        with self.assertRaises(ValueError):
            verify(r, e, o)
        r, e, o = fixture()
        extra = copy.deepcopy(r["kernels"][0])
        extra["grid_id"] = 99
        r["kernels"].append(extra)
        with self.assertRaises(ValueError):
            verify(r, e, o)

    def test_separately_pinned_synthetic_proof_can_join_model_but_never_sets_model_qualification(self):
        proof = verify(*fixture())
        r, e, o, x, digest = model.bundle(True)
        proof_digest = c.v.sha(c.v.packed(proof))
        pins = {"schema_version": "tulshe-maya-extended-native-calibration-pins-v1", "proof_sha256": proof_digest,
            "receipt_sha256": proof["receipt_sha256"], "root_run_sha256": proof["root_run_sha256"],
            "control_source_sha256": proof["source_sha256"], "control_binary_sha256": proof["binary_sha256"],
            "control_build_id": proof["build_id"], "verifier_sha256": proof["verifier_sha256"]}
        result = model.v.verify_record(r, e, o, digest, x, proof, pins, proof_digest)
        self.assertTrue(result["extended_launch_calibration"]["required"])
        self.assertFalse(result["model_request_qualified"])
        self.assertFalse(result["full_request_kernel_time_established"])
        bad = {**pins, "root_run_sha256": "f" * 64}
        with self.assertRaises(ValueError):
            model.v.verify_record(r, e, o, digest, x, proof, bad, proof_digest)


if __name__ == "__main__":
    unittest.main()
