"""CPU-only source substitution boundary for the separate creator observer."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('extended_creator_builder', HERE / 'build_v3.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class CreatorSourceBoundary(unittest.TestCase):
    def test_only_collector_creator_and_source_policy_are_substituted(self):
        baseline = {name: ('original:' + name).encode() for name in M.BASE_NAMES}
        baseline['toolmetadata-option/build.py'] = M.PARENT.read_bytes()
        option = {name: ('reviewed:' + name).encode() for name in M.OPTION_NAMES}

        def read(path):
            path = Path(path)
            if path == M.PARENT:
                return M.PARENT.read_bytes()
            if path.parent == HERE:
                return option[path.name]
            return baseline[str(path.relative_to(M.BASE_ROOT))]

        with patch.object(M.B.H, 'read_owned', side_effect=read):
            actual = M.source_payloads()
        self.assertEqual({name for name in baseline if actual[name] != baseline[name]},
                         {'collector.c', 'creator_provenance.c', 'source_authority.c'})
        self.assertEqual(actual['collector.c'], option['collector_v3.c'])
        self.assertEqual(actual['creator_provenance.c'], option['creator_provenance_v3.c'])
        self.assertEqual(actual['source_authority.c'], option['source_authority_v3.c'])
        self.assertEqual(len(actual), len(baseline) + len(option))
        for name, raw in option.items():
            self.assertEqual(actual['extended-launch-option/' + name], raw)

    def test_parent_change_refused_before_any_source_substitution(self):
        with patch.object(M.B.H, 'read_owned', return_value=b'unreviewed parent'):
            with self.assertRaisesRegex(ValueError, 'LOADED_BUILD_PARENT_CHANGED'):
                M.source_payloads()


if __name__ == '__main__':
    unittest.main()
