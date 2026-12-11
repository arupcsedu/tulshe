"""Synthetic dual-calibration and unchanged full-receipt boundary controls."""
import ast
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


v = load(HERE / "extended_verification_v3.py", "extended_v3_full_cpu")
f = load(HERE / "test_extended_numeric_v3.py", "extended_v3_numeric_fixture")
c = load(HERE / "test_calibration_verification_v2.py", "extended_v2_calibration_fixture")


def calibration(route):
    r, e, o = c.old.fixture(route)
    digest = v.sha(v.packed(r))
    proof = c.c.verify_record(r, e, o, digest, "4" * 64, "5" * 64)
    return proof


def pins(proof, captured=False):
    digest = v.sha(v.packed(proof))
    return {"schema_version": "tulshe-maya-captured-extended-native-calibration-pins-v1" if captured
            else "tulshe-maya-extended-native-calibration-pins-v1", "proof_sha256": digest,
        "receipt_sha256": proof["receipt_sha256"], "root_run_sha256": proof["root_run_sha256"],
        "control_source_sha256": proof["source_sha256"], "control_binary_sha256": proof["binary_sha256"],
        "control_build_id": proof["build_id"], "verifier_sha256": proof["verifier_sha256"]}


def bundle(extended=True):
    _, e, o, x = f.old.old.bundle()
    r = f.fixture(extended)
    r["schema_version"] = "tulshe-cupti-indexed-maya-source-gpu0-extended-v2"
    digest = v.sha(v.packed(r))
    o["receipt_sha256"] = digest
    pair, capture = calibration("paired"), calibration("captured_driver")
    p, q = pins(pair), pins(capture, True)
    return r, e, o, digest, x, pair, p, p["proof_sha256"], capture, q, q["proof_sha256"]


class DualCalibrationControls(unittest.TestCase):
    def test_separate_native_calibration_roots_and_model_creator_joins_are_all_required(self):
        result = v.verify_record(*bundle())
        self.assertTrue(result["passed"])
        self.assertTrue(result["extended_launch_calibration"]["required"])
        self.assertTrue(result["captured_extended_calibration"]["required"])
        self.assertTrue(result["captured_extended_calibration"]["model_source_creator_join_required"])
        self.assertEqual(result["numeric_ledger"]["metrics"]["extended_graph_activity_geometry_matches"], 4)
        self.assertFalse(result["model_request_qualified"])
        self.assertFalse(result["full_request_kernel_time_established"])

    def test_no_extended_calls_do_not_borrow_calibration_authority(self):
        result = v.verify_record(*bundle(False))
        self.assertFalse(result["extended_launch_calibration"]["required"])
        self.assertFalse(result["captured_extended_calibration"]["required"])

    def test_missing_one_of_the_independent_calibration_roots_is_refused(self):
        for indices in ((5, 6, 7), (8, 9, 10)):
            args = list(bundle())
            for index in indices:
                args[index] = None
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                v.verify_record(*args)

    def test_paired_observation_cannot_replace_captured_source_query(self):
        args = list(bundle())
        args[8] = copy.deepcopy(args[5])
        args[9] = pins(args[8], True)
        args[10] = args[9]["proof_sha256"]
        with self.assertRaises(ValueError):
            v.verify_record(*args)

    def test_captured_proof_cannot_be_from_other_control_source_binary_or_hardware(self):
        for key in ("source_sha256", "binary_sha256", "build_id", "gpu_uuid"):
            args = list(bundle())
            args[8][key] = "f" * 64 if key != "gpu_uuid" else "GPU-00000000-0000-0000-0000-000000000001"
            args[9] = pins(args[8], True)
            args[10] = args[9]["proof_sha256"]
            with self.subTest(key=key), self.assertRaises(ValueError):
                v.verify_record(*args)

    def test_captured_proof_does_not_supply_inherited_model_authority(self):
        args = list(bundle())
        args[8]["numeric_policy"]["model_captured_extended_creator_authority"] = True
        args[9] = pins(args[8], True)
        args[10] = args[9]["proof_sha256"]
        with self.assertRaises(ValueError):
            v.verify_record(*args)

    def test_captured_runtime_composition_is_refused_even_with_both_separate_native_roots(self):
        args = list(bundle())
        row = next(row for row in args[0]["launches"] if row["driver_cbid"] == 652)
        row.update(runtime_cbid=430, runtime_correlation_id=row["driver_correlation_id"],
                   runtime_entry_sequence=row["driver_entry_sequence"] - 1,
                   runtime_exit_sequence=row["driver_exit_sequence"] + 1, runtime_result=0)
        with self.assertRaisesRegex(ValueError, "CAPTURED_RUNTIME_EXTENDED_COMPOSITION_NOT_NATIVE_QUALIFIED"):
            v.verify_record(*args)

    def test_actual_api_observations_are_closed_exact_typed_counts(self):
        for key, value in (("outer_runtime_api_activities", 0), ("nested_driver_frames", 2),
                           ("nested_driver_api_activities_suppressed", 1.0)):
            args = list(bundle())
            args[5]["api_activity_join_observations"][key] = value
            args[6] = pins(args[5])
            args[7] = args[6]["proof_sha256"]
            with self.subTest(key=key), self.assertRaises(ValueError):
                v.verify_record(*args)

    def test_unpinned_calibration_verifier_cannot_be_substituted(self):
        args = list(bundle())
        args[5]["verifier_sha256"] = "f" * 64
        args[6] = pins(args[5])
        args[7] = args[6]["proof_sha256"]
        with self.assertRaises(ValueError):
            v.verify_record(*args)

    def test_original_full_receipt_AST_is_preserved_except_schemas_and_two_calibration_joins(self):
        parent = ast.parse(v.BASE_PATH.read_text())
        own = ast.parse((HERE / "extended_verification_v3.py").read_text())
        original = next(n for n in parent.body if isinstance(n, ast.FunctionDef) and n.name == "verify_record")
        derived = copy.deepcopy(next(n for n in own.body if isinstance(n, ast.FunctionDef) and n.name == "verify_record"))
        derived.args.args = derived.args.args[:5]
        derived.args.defaults = []
        derived.body = [node for node in derived.body if not (isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in ("calibration_result", "capture_result") for target in node.targets))]

        class Restore(ast.NodeTransformer):
            def visit_Constant(self, node):
                changes = {"tulshe-cupti-indexed-maya-source-gpu0-extended-v2": "tulshe-cupti-indexed-maya-source-gpu0-v1",
                           "independent-indexed-maya-source-gpu0-extended-verification-v3": "independent-indexed-maya-source-gpu0-verification-v1"}
                if type(node.value) is str and node.value in changes:
                    node.value = changes[node.value]
                return node

            def visit_Dict(self, node):
                self.generic_visit(node)
                keep = [i for i, key in enumerate(node.keys) if not (isinstance(key, ast.Constant) and
                    key.value in ("extended_launch_calibration", "captured_extended_calibration"))]
                node.keys, node.values = [node.keys[i] for i in keep], [node.values[i] for i in keep]
                return node

        self.assertEqual(ast.dump(Restore().visit(derived), include_attributes=False), ast.dump(original, include_attributes=False))


if __name__ == "__main__":
    unittest.main()
