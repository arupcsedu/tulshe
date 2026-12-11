"""Inert build-boundary controls; synthetic compiler/ELF results, no target run."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('extended_compile_only_tests', HERE / 'build.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class BuildBoundaries(unittest.TestCase):
    def test_exact_parent_before_any_module_execution(self):
        self.assertEqual(M.digest(M.PARENT.read_bytes()), M.PARENT_SHA)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'substitution.py'
            path.write_bytes(b'raise AssertionError("must never execute")')
            with self.assertRaisesRegex(ValueError, 'EXACT_TOOL_METADATA_PARENT_REQUIRED'):
                M.load_parent(path)

    def test_collector_only_override_and_all_option_inputs_recorded(self):
        original = {name: ('base:' + name).encode() for name in M.BASE_NAMES}
        original['toolmetadata-option/build.py'] = M.PARENT.read_bytes()
        option = {name: ('option:' + name).encode() for name in M.OPTION_NAMES}
        def read(path):
            path = Path(path)
            if path == M.PARENT:
                return M.PARENT.read_bytes()
            if path.parent == HERE:
                return option[path.name]
            return original[str(path.relative_to(M.BASE_ROOT))]
        with patch.object(M.B.H, 'read_owned', side_effect=read):
            result = M.source_payloads()
        self.assertEqual([name for name in original if result[name] != original[name]], ['collector.c'])
        self.assertEqual(result['collector.c'], option['collector.c'])
        self.assertEqual(len(result), len(M.BASE_NAMES) + len(M.OPTION_NAMES))
        for name, raw in option.items():
            self.assertEqual(result['extended-launch-option/' + name], raw)

    def test_loaded_parent_substitution_stops_before_source_use(self):
        with patch.object(M.B.H, 'read_owned', return_value=b'changed'):
            with self.assertRaisesRegex(ValueError, 'LOADED_BUILD_PARENT_CHANGED'):
                M.source_payloads()

    def test_private_parent_and_fresh_output_required(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            folder.chmod(0o755)
            with self.assertRaisesRegex(ValueError, 'OWNED_PRIVATE_CANONICAL'):
                M.private_parent(folder / 'output')
            folder.chmod(0o700)
            M.private_parent(folder / 'output')
            (folder / 'output').mkdir()
            with self.assertRaisesRegex(ValueError, 'FRESH_BUILD_OUTPUT_REQUIRED'):
                M.private_parent(folder / 'output')

    def test_source_snapshot_is_new_private_and_path_closed(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'source'
            M.snapshot(target, {'one.c': b'one', 'nested/two.h': b'two'})
            self.assertEqual((target / 'nested/two.h').read_bytes(), b'two')
            self.assertEqual(target.stat().st_mode & 0o777, 0o700)
            self.assertEqual((target / 'one.c').stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                M.snapshot(target, {'one.c': b'replacement'})
            with self.assertRaisesRegex(ValueError, 'CLOSED_SOURCE_SNAPSHOT_PATH'):
                M.snapshot(Path(root) / 'bad', {'../escape': b'no'})
            self.assertFalse((Path(root) / 'escape').exists())

    def test_builder_globals_restored_even_when_compiler_path_fails(self):
        before = M.B.ROOT, M.B.NAMES
        with patch.object(M.B, 'main', side_effect=RuntimeError('synthetic failure')):
            with self.assertRaisesRegex(RuntimeError, 'synthetic failure'):
                M.build_observer(Path('/synthetic-source'), ('one.c',))
        self.assertEqual((M.B.ROOT, M.B.NAMES), before)

    def compile_fixture(self, directory, *, compiler_status=0, dynamic=None, versions=b'GLIBC_2.34'):
        folder = Path(directory)
        folder.chmod(0o700)
        out = folder / 'build'
        out.mkdir(mode=0o700)
        mirror = folder / 'source'
        (mirror / 'extended-launch-option').mkdir(parents=True, mode=0o700)
        (mirror / 'extended-launch-option/native_control.c').write_bytes(b'synthetic C fixture')
        args = SimpleNamespace(sdk=folder / 'sdk', output=out, driver_library=folder / 'driver')
        observer = {'sdk_verified_sha256': 'a' * 64, 'driver_link_input': {'sha256': 'b' * 64},
                    'compiler_sha256': M.digest(Path('/usr/bin/gcc').resolve().read_bytes()),
                    'build_id': 'c' * 64}
        calls = []
        if dynamic is None:
            dynamic = b'NEEDED libcudart.so.12 NEEDED libcupti.so.12 NEEDED libcuda.so.1'
        def run(argv, **kwargs):
            calls.append(argv)
            if argv[0] == '/usr/bin/readelf':
                return subprocess.CompletedProcess(argv, 0, dynamic if argv[1] == '-d' else versions, b'')
            Path(argv[-1]).write_bytes(b'synthetic output, not executable ELF')
            return subprocess.CompletedProcess(argv, compiler_status, b'synthetic compiler output', b'')
        return args, mirror, observer, calls, run

    def test_control_compile_invokes_only_compiler_and_passive_elf_reader(self):
        with tempfile.TemporaryDirectory() as root:
            args, mirror, observer, calls, run = self.compile_fixture(root)
            with patch.object(M.B.H, 'authenticate', return_value=('a' * 64, {})), \
                    patch.object(M.B.REQUEST, 'system_input', return_value=(args.driver_library, observer['driver_link_input'])), \
                    patch.object(M.subprocess, 'run', side_effect=run):
                result = M.compile_control(args, mirror, observer)
            self.assertEqual(len(calls), 3)
            self.assertTrue(all(command[0] in (str(Path('/usr/bin/gcc').resolve()), '/usr/bin/readelf') for command in calls))
            self.assertFalse(result['compiled_outputs_executed'])
            self.assertFalse(result['native_calibration_qualified'])
            self.assertEqual(result['gpu_calls'], 0)
            self.assertEqual(json.loads((args.output / 'calibration-build.json').read_bytes()), result)

    def test_failed_compile_preserved_and_never_produces_acceptance(self):
        with tempfile.TemporaryDirectory() as root:
            args, mirror, observer, calls, run = self.compile_fixture(root, compiler_status=1)
            with patch.object(M.B.H, 'authenticate', return_value=('a' * 64, {})), \
                    patch.object(M.B.REQUEST, 'system_input', return_value=(args.driver_library, observer['driver_link_input'])), \
                    patch.object(M.subprocess, 'run', side_effect=run):
                with self.assertRaisesRegex(ValueError, 'CALIBRATION_COMPILE_FAILED_NO_OUTPUT_EXECUTED'):
                    M.compile_control(args, mirror, observer)
            self.assertEqual(len(calls), 1)
            self.assertTrue((args.output / 'calibration-intent.json').exists())
            self.assertTrue((args.output / 'calibration-compiler.log').exists())
            self.assertFalse((args.output / 'calibration-build.json').exists())

    def test_incompatible_runtime_or_glibc_refused_without_execution(self):
        for dynamic, versions in [(b'NEEDED libcudart.so.12 NEEDED libcupti.so.12 NEEDED libstdc++', b'GLIBC_2.34'),
                                  (b'NEEDED libcudart.so.12 NEEDED libcupti.so.12', b'GLIBC_2.38')]:
            with self.subTest(dynamic=dynamic, versions=versions), tempfile.TemporaryDirectory() as root:
                args, mirror, observer, calls, run = self.compile_fixture(root, dynamic=dynamic, versions=versions)
                with patch.object(M.B.H, 'authenticate', return_value=('a' * 64, {})), \
                        patch.object(M.B.REQUEST, 'system_input', return_value=(args.driver_library, observer['driver_link_input'])), \
                        patch.object(M.subprocess, 'run', side_effect=run), self.assertRaises(ValueError):
                    M.compile_control(args, mirror, observer)
                self.assertEqual(len(calls), 3)
                self.assertFalse((args.output / 'calibration-build.json').exists())


if __name__ == '__main__':
    unittest.main()
