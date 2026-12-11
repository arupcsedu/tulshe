"""Pure synthetic receipt and custody controls, never native authority."""
import ast
import copy
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v = load(HERE / "extended_verification.py", "extended_full_receipt_cpu")
f = load(HERE / "test_extended_numeric.py", "extended_numeric_fixture_only")


def bundle(extended=False):
    _, expected, outcome, inputs = f.old.bundle()
    record = f.extended() if extended else f.fixture()
    record["schema_version"] = "tulshe-cupti-indexed-maya-source-gpu0-extended-v1"
    digest = v.sha(v.packed(record))
    outcome["receipt_sha256"] = digest
    return record, expected, outcome, inputs, digest


def verify(record, expected, outcome, inputs):
    digest = v.sha(v.packed(record))
    outcome = {**outcome, "receipt_sha256": digest}
    return v.verify_record(record, expected, outcome, digest, inputs)


class ExtendedReceiptControls(unittest.TestCase):
    def test_legacy_rows_in_distinct_schema_retain_full_original_acceptance(self):
        r, e, o, x, _ = bundle()
        result = verify(r, e, o, x)
        self.assertTrue(result["passed"])
        self.assertFalse(result["extended_launch_calibration"]["required"])
        self.assertFalse(result["full_request_kernel_time_established"])
        self.assertFalse(result["model_request_qualified"])
        self.assertIsNone(result["actual_fiat_cost"])

    def test_extended_calls_without_separate_rooted_native_calibration_are_refused(self):
        r, e, o, x, _ = bundle(True)
        with self.assertRaisesRegex(ValueError, "SEPARATE_ROOTED_EXTENDED_CALIBRATION_PINS_REQUIRED"):
            verify(r, e, o, x)

    def test_self_asserted_pass_boolean_does_not_supply_native_alias_authority(self):
        r, e, o, x, digest = bundle(True)
        proof = {"passed": True}
        with self.assertRaises(ValueError):
            v.verify_record(r, e, o, digest, x, proof, {"proof_sha256": "f" * 64}, "f" * 64)

    def test_original_old_receipt_schema_cannot_be_relabelled_implicitly(self):
        r, e, o, x, _ = bundle()
        r["schema_version"] = "tulshe-cupti-indexed-maya-source-gpu0-v1"
        with self.assertRaises(ValueError):
            verify(r, e, o, x)

    def test_drop_and_unknown_activity_refusals_are_preserved(self):
        for key in ("dropped_total", "unknown_activity_kinds", "parser_errors", "unsupported_launch_modes"):
            r, e, o, x, _ = bundle()
            r[key] = 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o, x)

    def test_callback_close_and_buffer_lifecycle_cannot_be_weakened(self):
        for section, key, value in (("lifecycle", "final_flush_confirmed", False),
                                    ("buffers", "outstanding", 1),
                                    ("closing", "observer_references_outstanding", 1),
                                    ("closing", "post_close_launch_guard", False)):
            r, e, o, x, _ = bundle()
            r[section][key] = value
            with self.subTest(section=section, key=key), self.assertRaises(ValueError):
                verify(r, e, o, x)

    def test_root_run_exit73_and_other_gpu_are_not_native_passes(self):
        for key, value in (("exit_code", 73), ("physical_device", 4), ("exclusive_root_custody", False)):
            r, e, o, x, _ = bundle()
            o[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o, x)

    def test_external_input_adapter_and_stock_source_pins_remain_required(self):
        for key in ("input_sha256", "assets_sha256", "stock_source_adapter_sha256"):
            r, e, o, x, _ = bundle()
            x[key] = "f" * 64
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(r, e, o, x)

    def test_source_reader_refuses_symlink_group_write_and_hardlink(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = root / "source.py"
            source.write_text("x = 1\n")
            source.chmod(0o644)
            link = root / "link.py"
            link.symlink_to(source)
            with self.assertRaises((ValueError, RuntimeError, OSError)):
                v.load_source(link, "never_follow")
            source.chmod(0o664)
            with self.assertRaises((ValueError, RuntimeError, OSError)):
                v.load_source(source, "never_group_writable")
            source.chmod(0o644)
            hard = root / "hard.py"
            hard.hardlink_to(source)
            with self.assertRaises((ValueError, RuntimeError, OSError)):
                v.load_source(source, "never_hardlinked")

    def test_helper_source_pin_is_checked_before_executing_replacement(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "replacement.py"
            path.write_text("raise AssertionError('untrusted replacement executed')\n")
            path.chmod(0o644)
            with self.assertRaisesRegex(RuntimeError, "PINNED_EXTENDED_INDEPENDENT_SOURCE_REQUIRED"):
                v.load_source(path, "never_execute_replacement", "f" * 64)
        self.assertEqual(hashlib.sha256((HERE / "extended_numeric.py").read_bytes()).hexdigest(), v.NUMERIC_SOURCE_SHA)

    def test_full_receipt_body_restores_exact_frozen_parent_AST_after_only_documented_changes(self):
        original = ast.parse(v.BASE_PATH.read_text())
        derivative = ast.parse((HERE / "extended_verification.py").read_text())
        old = next(n for n in original.body if isinstance(n, ast.FunctionDef) and n.name == "verify_record")
        new = copy.deepcopy(next(n for n in derivative.body if isinstance(n, ast.FunctionDef) and n.name == "verify_record"))
        new.args.args = new.args.args[:5]
        new.args.defaults = []
        new.body = [n for n in new.body if not (isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "calibration_result" for t in n.targets))]

        class Restore(ast.NodeTransformer):
            def visit_Constant(self, node):
                mapping = {
                    "tulshe-cupti-indexed-maya-source-gpu0-extended-v1": "tulshe-cupti-indexed-maya-source-gpu0-v1",
                    "independent-indexed-maya-source-gpu0-extended-verification-v1": "independent-indexed-maya-source-gpu0-verification-v1",
                }
                if type(node.value) is str and node.value in mapping:
                    node.value = mapping[node.value]
                return node

            def visit_Dict(self, node):
                self.generic_visit(node)
                keep = [i for i, key in enumerate(node.keys) if not (
                    isinstance(key, ast.Constant) and key.value == "extended_launch_calibration")]
                node.keys = [node.keys[i] for i in keep]
                node.values = [node.values[i] for i in keep]
                return node

        new = Restore().visit(new)
        self.assertEqual(ast.dump(new, include_attributes=False), ast.dump(old, include_attributes=False))
        self.assertEqual(hashlib.sha256(v.BASE_PATH.read_bytes()).hexdigest(), v.BASE_SOURCE_SHA)


if __name__ == "__main__":
    unittest.main()
