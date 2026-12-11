"""Compare actual libc-only C writer output with the independent wire schema."""
import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WriterSchema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        producer = load(HERE / 'test_collector_v5.py', 'actual_writer_fixture')
        cls.fixture_type = producer.CapturedExtendedCollectorV5
        # This fixture verifies that its fake-API executable links only libc.
        cls.fixture_type.setUpClass()
        cls.fixture = cls.fixture_type()
        cls.verifier = load(HERE / 'independent/extended_verification_v5.py',
                            'independent_writer_schema')

    @classmethod
    def tearDownClass(cls):
        cls.fixture_type.tearDownClass()

    def test_actual_writer_matches_closed_independent_top_level_schema(self):
        expected = set(self.verifier.TOP_KEYS)
        self.assertIn('unknown_activity_kind_values', expected)
        for mode in ('positive', 'v5_memset', 'v3_captured_runtime'):
            with self.subTest(mode=mode):
                record = self.fixture.run_case(mode, 0)
                self.assertEqual(set(record), expected)
                self.assertEqual(record['unknown_activity_kind_values'], [])
                self.assertEqual(record['schema_version'],
                                 'tulshe-cupti-indexed-maya-source-gpu0-extended-v4')


if __name__ == '__main__':
    unittest.main()
