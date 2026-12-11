"""Synthetic data only: no database, network, Docker, NVML or media execution."""
import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('summary_source', Path(__file__).with_name('summary_helpers.py'))
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


def fixtures():
    cfg = {'owner': 'a' * 32, 'clock_id': 'boot', 'expected_devices': {'0': 'GPU-zero', '4': 'GPU-four'}}
    start = {'owner': cfg['owner'], 'clock_id': 'boot', 'started_monotonic': 1., 'deadline_monotonic': 1801.}
    end = {**start, 'rounds': 3, 'finished_monotonic': 3., 'session_closed': True, 'issues': []}
    rows = []
    for round_no in (1, 2, 3):
        for device in (0, 4):
            at = 1.2 + round_no * .25 + (0 if device == 0 else .01)
            rows.append({'round': round_no, 'physical_device': device, 'uuid': cfg['expected_devices'][str(device)],
                'clock_id': 'boot', 'read_started_monotonic': at - .001, 'monotonic': at,
                'gpu_utilization_percent': 50, 'memory_utilization_percent': 2, 'utilization_code': 0,
                'memory_used_bytes': 100, 'memory_total_bytes': 200, 'memory_code': 0,
                'power_mw': 100000, 'power_code': 0, 'total_energy_mj': round_no * 500, 'energy_code': 0})
    return cfg, start, end, rows


class SummaryTests(unittest.TestCase):
    def test_completed_latency_and_measured_usage(self):
        item = {'offered_at': 1., 'submitted_at': 2., 'first_output_at': 3., 'finished_at': 6.,
                'admission': 'accepted', 'outcome': 'completed', 'quote_posts': 1, 'job_posts': 1,
                'mechanical_valid': True, 'first_output_kind': 'visible_text', 'mode': 'text'}
        proof = {'physical_device': 0, 'logical_allocated_seconds': 3.5, 'charged_credits': 20,
                 'released_credits': 0, 'usage': {'input_tokens': 4096, 'output_tokens': 512, 'derived_total_tokens': 4608}}
        result = s.case_latency(item, proof)
        self.assertEqual(result['submitted_to_finished_seconds'], 4)
        self.assertEqual(result['output_tokens_per_submitted_to_finished_second'], 128)
        self.assertIsNone(result['per_request_gpu_time_seconds'])
        item['first_output_at'] = 7
        with self.assertRaises(s.Refused):
            s.case_latency(item, proof)

    def test_exact_two_devices_rounds_and_boot(self):
        cfg, start, end, rows = fixtures()
        self.assertIs(s.validate_samples(rows, cfg, start, end), rows)
        rows[3]['clock_id'] = 'other'
        with self.assertRaisesRegex(s.Refused, 'EXACT_UUID_AND_BOOT'):
            s.validate_samples(rows, cfg, start, end)

    def test_energy_counter_reset_refused(self):
        cfg, start, end, rows = fixtures()
        rows[-1]['total_energy_mj'] = 1
        with self.assertRaisesRegex(s.Refused, 'ENERGY_COUNTER_RESET'):
            s.validate_samples(rows, cfg, start, end)

    def test_missing_energy_is_unknown_not_interpolated(self):
        cfg, start, end, rows = fixtures()
        rows[2]['energy_code'], rows[2]['total_energy_mj'] = 3, None
        s.validate_samples(rows, cfg, start, end)
        result = s.device_window(rows, 0, 1, 3)
        self.assertIsNone(result['whole_device_energy_joules_between_inner_samples'])
        self.assertFalse(result['energy_counter_available_for_every_window_sample'])

    def test_energy_window_is_clipped_and_whole_device(self):
        _, _, _, rows = fixtures()
        result = s.device_window(rows, 4, 1, 3)
        self.assertEqual(result['whole_device_energy_joules_between_inner_samples'], 1)
        self.assertGreater(result['first_sample_monotonic'], 1)
        self.assertLess(result['last_sample_monotonic'], 3)
        self.assertFalse(result['request_attribution'])

    def test_pair_activity_does_not_claim_simultaneous_kernels(self):
        _, _, _, rows = fixtures()
        result = s.pair_window(rows, 1.6, 2.1)
        self.assertEqual(result['paired_rounds_with_both_devices_reporting_positive_activity'], 2)
        self.assertFalse(result['exact_simultaneous_kernels_verified'])
        self.assertIsNone(result['per_request_gpu_time_seconds'])

    def test_post_fsync_receipt_binds_original_round(self):
        cfg, _, _, rows = fixtures()
        video = rows[3]
        gate = {'owner': cfg['owner'], 'round': 2, 'video_sample_monotonic': video['monotonic'],
                'gate_age_seconds': .1, 'observed_monotonic': video['monotonic'] + .001,
                'video_utilization_percent': 50, 'exact_simultaneous_kernel_proof': False}
        row = {'job_activity_gate': gate, 'timing': {'job': {
               'before_send_journal': {'durable_at': 1.7}, 'request_started_at': 1.9}}}
        self.assertTrue(s.activity_receipt(row, {'submitted_at': 1.4}, rows, cfg)[
                        'check_after_journal_and_before_post_verified'])
        row['timing']['job']['before_send_journal']['durable_at'] = 1.9
        with self.assertRaisesRegex(s.Refused, 'ACTIVITY_CHECK_AFTER_JOURNAL_BEFORE_POST'):
            s.activity_receipt(row, {'submitted_at': 1.4}, rows, cfg)

    def test_duplicate_json_and_nonfinite_refused(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}'):
            with self.assertRaises(s.Refused):
                s.strict(raw)


if __name__ == '__main__':
    unittest.main()
