"""Synthetic gate receipt tests only; no live workloads, SQL or decodes."""
import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('combined_summary_under_test', Path(__file__).with_name('summarize_combined.py'))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
S = C.load_base()


class WaitReceipts(unittest.TestCase):
    def fixture(self):
        return {'post_journal_gate_wait': {'started_at': 10.1, 'finished_at': 10.5, 'attempts': 2,
                'last_retry_code': 'GPU4_NOT_RECENTLY_ACTIVE'},
            'timing': {'job': {'before_send_journal': {'durable_at': 10}, 'request_started_at': 10.6}},
            'job_activity_gate': {'video_sample_monotonic': 10.4, 'gate_age_seconds': .15}}

    def test_get_only_retries_preserve_no_post_replay(self):
        value = C.validate_wait(S, self.fixture())
        self.assertEqual(value['quote_or_job_retries'], 0)
        self.assertAlmostEqual(value['elapsed_seconds'], .4)

    def test_wait_cannot_precede_durable_intent_or_exceed_ten_seconds(self):
        for change in ({'started_at': 9.9}, {'finished_at': 21}, {'attempts': 0}):
            fixture = self.fixture()
            fixture['post_journal_gate_wait'].update(change)
            with self.assertRaises(S.Refused):
                C.validate_wait(S, fixture)

    def test_identity_or_schema_failures_are_not_read_retry_results(self):
        fixture = self.fixture()
        fixture['post_journal_gate_wait']['last_retry_code'] = 'GATE_WRONG_DEVICE'
        with self.assertRaises(S.Refused):
            C.validate_wait(S, fixture)

    def test_final_post_activity_must_follow_completed_gate_wait(self):
        fixture = self.fixture()
        fixture['job_activity_gate']['gate_age_seconds'] = .01
        with self.assertRaisesRegex(S.Refused, 'FRESH_FINAL_GATE_AFTER_BOUNDED_WAIT'):
            C.validate_wait(S, fixture)


if __name__ == '__main__':
    unittest.main()
