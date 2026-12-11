"""Bounded local evidence summary; never connects, dispatches, samples or decodes.

All elapsed times use one previously qualified host monotonic clock. NVML values
describe the physical devices; their energy is never attributed to requests.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

CASES = ('wave1-video', 'wave1-text', 'wave2-video', 'wave2-text')
MAX_BYTES = 64 * 1024 ** 2


class Refused(ValueError):
    pass


def need(value, code):
    if not value:
        raise Refused(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def strict(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            need(key not in result, 'DUPLICATE_JSON_KEY')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(Refused('NONFINITE_JSON')))


def finite(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def read(path, expected=None):
    path = Path(path)
    need(path.is_absolute() and path.resolve() == path, 'CANONICAL_INPUT')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        need(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
             and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1
             and 0 < before.st_size <= MAX_BYTES, 'BOUNDED_PRIVATE_INPUT')
        data = stream.read(MAX_BYTES + 1)
        after, linked = os.fstat(stream.fileno()), path.lstat()
        keys = ('st_dev', 'st_ino', 'st_size', 'st_mode', 'st_nlink', 'st_mtime_ns', 'st_ctime_ns')
        need(len(data) == before.st_size and all(getattr(before, k) == getattr(after, k) == getattr(linked, k)
                                               for k in keys), 'INPUT_CHANGED')
    if expected is not None:
        need(re.fullmatch('[a-f0-9]{64}', expected or '') and sha(data) == expected, 'EXACT_INPUT_HASH')
    return data


def document(path, expected=None):
    data = read(path, expected)
    return strict(data), sha(data)


def write_new(path, value):
    path = Path(path)
    need(path.is_absolute() and path.parent.resolve() == path.parent, 'CANONICAL_OUTPUT')
    info = path.parent.stat()
    need(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, 'PRIVATE_OUTPUT_DIRECTORY')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(packed(value) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def case_latency(item, proof):
    times = [item[k] for k in ('offered_at', 'submitted_at', 'first_output_at', 'finished_at')]
    need(all(finite(v) for v in times) and times == sorted(times), 'ORIGINAL_ORDERED_CASE_CLOCK')
    offered, submitted, first, finished = times
    need(item['admission'] == 'accepted' and item['outcome'] == 'completed'
         and item['quote_posts'] == item['job_posts'] == 1 and item['mechanical_valid'] is True,
         'ORIGINAL_COMPLETED_CASE')
    result = {'physical_device': proof['physical_device'], 'admission': item['admission'],
        'outcome': item['outcome'], 'offered_to_submitted_seconds': submitted - offered,
        'submitted_to_first_output_seconds': first - submitted,
        'submitted_to_finished_seconds': finished - submitted,
        'offered_to_finished_seconds': finished - offered,
        'first_output_kind': item['first_output_kind'],
        'logical_allocated_seconds': proof['logical_allocated_seconds'],
        'charged_credits': proof['charged_credits'], 'released_credits': proof['released_credits'],
        'per_request_gpu_time_seconds': None, 'per_request_energy_joules': None, 'actual_fiat_cost': None}
    need(finite(result['logical_allocated_seconds']), 'FINITE_LOGICAL_ALLOCATION')
    if item['mode'] == 'text':
        usage = proof['usage']
        need(type(usage['input_tokens']) is int and usage['input_tokens'] > 0
             and type(usage['output_tokens']) is int and 1 <= usage['output_tokens'] <= 512
             and usage['derived_total_tokens'] == usage['input_tokens'] + usage['output_tokens'], 'MEASURED_TEXT_USAGE')
        result['usage'] = usage
        result['output_tokens_per_submitted_to_finished_second'] = (
            usage['output_tokens'] / (finished - submitted) if finished > submitted else None)
    return result


def validate_samples(rows, cfg, start, end):
    need(1 <= end['rounds'] <= 7201 and len(rows) == end['rounds'] * 2, 'BOUNDED_EXACT_SAMPLE_ROWS')
    need(start['owner'] == end['owner'] == cfg['owner'] and start['clock_id'] == end['clock_id'] == cfg['clock_id'],
         'SAMPLER_OWNER_AND_BOOT')
    need(start['started_monotonic'] == end['started_monotonic']
         and finite(start['started_monotonic']) and finite(start['deadline_monotonic'])
         and 1 <= start['deadline_monotonic'] - start['started_monotonic'] <= 1800
         and finite(end['finished_monotonic']) and end['finished_monotonic'] >= start['started_monotonic']
         and end['session_closed'] is True and not end['issues'], 'CLOSED_FINITE_SAMPLER')
    previous_time = {0: 0.0, 4: 0.0}
    previous_energy = {0: None, 4: None}
    for number in range(1, end['rounds'] + 1):
        pair = rows[(number - 1) * 2:number * 2]
        need([r['physical_device'] for r in pair] == [0, 4] and all(r['round'] == number for r in pair),
             'ORIGINAL_ORDERED_0_4_ROUND')
        for row in pair:
            device = row['physical_device']
            need(row['uuid'] == cfg['expected_devices'][str(device)] and row['clock_id'] == cfg['clock_id'],
                 'EXACT_UUID_AND_BOOT')
            begin, finish = row['read_started_monotonic'], row['monotonic']
            need(finite(begin) and finite(finish)
                 and start['started_monotonic'] <= begin <= finish <= end['finished_monotonic']
                 and begin >= previous_time[device], 'ORDERED_SAMPLE_CLOCK')
            previous_time[device] = finish
            for prefix, fields in [('utilization', ('gpu_utilization_percent', 'memory_utilization_percent')),
                                  ('memory', ('memory_used_bytes', 'memory_total_bytes')),
                                  ('power', ('power_mw',)), ('energy', ('total_energy_mj',))]:
                code = row[prefix + '_code']
                need(type(code) is int and 0 <= code <= 999, 'NVML_STATUS')
                for key in fields:
                    value = row[key]
                    need((type(value) is int and 0 <= value <= 2 ** 64 - 1) if code == 0 else value is None,
                         'NVML_VALUE')
            if row['utilization_code'] == 0:
                need(row['gpu_utilization_percent'] <= 100 and row['memory_utilization_percent'] <= 100,
                     'UTILIZATION_RANGE')
            if row['memory_code'] == 0:
                need(row['memory_used_bytes'] <= row['memory_total_bytes'], 'MEMORY_RANGE')
            if row['energy_code'] == 0:
                value = row['total_energy_mj']
                need(previous_energy[device] is None or value >= previous_energy[device], 'ENERGY_COUNTER_RESET')
                previous_energy[device] = value
    return rows


def device_window(rows, device, begin, finish):
    values = [r for r in rows if r['physical_device'] == device and begin <= r['monotonic'] <= finish]
    need(values, 'NO_SAMPLE_IN_REQUEST_WINDOW')
    usable = [r['gpu_utilization_percent'] for r in values if r['utilization_code'] == 0]
    memory = [r['memory_used_bytes'] for r in values if r['memory_code'] == 0]
    energy = [r for r in values if r['energy_code'] == 0]
    complete_energy = len(energy) == len(values) and len(energy) >= 2
    return {'physical_device': device, 'sample_count': len(values), 'requested_start_monotonic': begin,
        'requested_end_monotonic': finish, 'first_sample_monotonic': values[0]['monotonic'],
        'last_sample_monotonic': values[-1]['monotonic'],
        'utilization_samples': len(usable), 'gpu_utilization_percent_min': min(usable) if usable else None,
        'gpu_utilization_percent_max': max(usable) if usable else None,
        'gpu_utilization_percent_arithmetic_sample_mean': sum(usable) / len(usable) if usable else None,
        'positive_device_activity_samples': sum(v > 0 for v in usable),
        'memory_samples': len(memory), 'maximum_memory_used_bytes': max(memory) if memory else None,
        'whole_device_energy_joules_between_inner_samples': (
            (energy[-1]['total_energy_mj'] - energy[0]['total_energy_mj']) / 1000 if complete_energy else None),
        'energy_counter_available_for_every_window_sample': complete_energy,
        'energy_start_monotonic': energy[0]['monotonic'] if complete_energy else None,
        'energy_end_monotonic': energy[-1]['monotonic'] if complete_energy else None,
        'request_attribution': False, 'actual_fiat_cost': None}


def pair_window(rows, begin, finish):
    values = []
    for i in range(0, len(rows), 2):
        pair = rows[i:i + 2]
        if all(begin <= row['monotonic'] <= finish and row['utilization_code'] == 0 for row in pair):
            values.append(pair)
    positive = [pair for pair in values if all(row['gpu_utilization_percent'] > 0 for row in pair)]
    return {'request_overlap_seconds': max(0.0, finish - begin), 'paired_rounds_in_overlap': len(values),
        'paired_rounds_with_both_devices_reporting_positive_activity': len(positive),
        'both_devices_sampled_active_during_request_overlap': bool(positive),
        'first_positive_round': positive[0][0]['round'] if positive else None,
        'last_positive_round': positive[-1][0]['round'] if positive else None,
        'scope': 'Sequential NVML device samples in one round; utilization may summarize a prior sampling interval.',
        'exact_simultaneous_kernels_verified': False, 'per_request_gpu_time_seconds': None}


def activity_receipt(row, peer, rows, cfg):
    """Check saved NVML receipt; later canonical GETs are not historical snapshots."""
    gate = row['job_activity_gate']
    check = gate['video_sample_monotonic'] + gate['gate_age_seconds']
    timing = row['timing']['job']
    need(gate['owner'] == cfg['owner'] and type(gate['round']) is int
         and gate['exact_simultaneous_kernel_proof'] is False
         and finite(check) and finite(gate['gate_age_seconds']) and gate['gate_age_seconds'] <= 2,
         'ORIGINAL_POST_FSYNC_ACTIVITY_RECEIPT')
    need(timing['before_send_journal']['durable_at'] - 1e-8 <= check
         <= timing['request_started_at'] + 1e-8, 'ACTIVITY_CHECK_AFTER_JOURNAL_BEFORE_POST')
    pair = [sample for sample in rows if sample['round'] == gate['round']]
    need(len(pair) == 2 and all(peer['submitted_at'] <= sample['monotonic']
         <= gate['observed_monotonic'] <= check and 0 <= check - sample['monotonic'] <= 2 + 1e-8
         for sample in pair), 'RECEIPT_BINDS_FRESH_ORIGINAL_SAMPLER_ROUND')
    video = next(sample for sample in pair if sample['physical_device'] == 4)
    need(video['monotonic'] == gate['video_sample_monotonic'] and video['utilization_code'] == 0
         and video['gpu_utilization_percent'] == gate['video_utilization_percent'] > 0,
         'ORIGINAL_GPU4_ACTIVITY_SAMPLE')
    return {'sampler_round': gate['round'], 'derived_activity_check_monotonic': check,
        'check_after_journal_and_before_post_verified': True,
        'scope': 'Saved NVML receipt and frozen source guard; no historical canonical snapshot or exact kernel inference.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source-sha256', 'execute-readonly', 'browser-output', 'sql-proof', 'sql-proof-sha256',
                'decode-proof', 'decode-proof-sha256', 'sampler-output', 'sampler-start-sha256',
                'sampler-manifest-sha256', 'sampler-samples-sha256', 'sampler-source-sha256',
                'device-config', 'device-config-sha256', 'output'):
        parser.add_argument('--' + key, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    need(args.execute_readonly == 'PINNED_ORIGINAL_CONCURRENCY_SUMMARY_ONLY'
         and sha(Path(__file__).read_bytes()) == args.source_sha256, 'EXPLICIT_REVIEWED_SUMMARY')
    directory, sampler = Path(args.browser_output), Path(args.sampler_output)
    sql, sql_sha = document(args.sql_proof, args.sql_proof_sha256)
    decode, decode_sha = document(args.decode_proof, args.decode_proof_sha256)
    raw, raw_sha = document(directory / 'raw.json')
    report, report_sha = document(directory / 'input.json')
    journal = read(directory / 'dispatch-journal.ndjson')
    evidence = {'raw_sha256': raw_sha, 'report_sha256': report_sha,
                'journal_sha256': sha(journal), 'acknowledged_original_posts': 8,
                'plan_file_sha256': sql['browser_evidence']['plan_file_sha256']}
    need(sql.get('passed') is True and sql['schema_version'] == 'concurrent-native-main-verification-v1'
         and decode.get('passed') is True and decode['schema_version'] == 'concurrent-native-original-download-full-decode-v1'
         and decode['sql_verification_sha256'] == sql_sha
         and sql['browser_evidence'] == decode['browser_evidence'] == evidence, 'ORIGINAL_SQL_DECODE_BROWSER_BINDING')
    need(sql['source_head'] == decode['source_head'] == report['source_head']
         == raw['source_context']['local_head'] == raw['source_context']['expected_head'], 'ONE_ORIGINAL_SOURCE_HEAD')
    need(set(sql['jobs']) == set(CASES) and set(decode['cases']) == {'wave1-video', 'wave2-video'}
         and all(item['full_decode_passed'] is True for item in decode['cases'].values()), 'FOUR_ACCEPTED_TWO_DECODED')
    cfg, cfg_sha = document(args.device_config, args.device_config_sha256)
    start, start_sha = document(sampler / 'manifest-start.json', args.sampler_start_sha256)
    end, end_sha = document(sampler / 'manifest.json', args.sampler_manifest_sha256)
    sample_data = read(sampler / 'samples.ndjson', args.sampler_samples_sha256)
    need(cfg['schema_version'] == 'tulshe-concurrent-device-config-v1' and set(cfg['expected_devices']) == {'0', '4'}
         and len(set(cfg['expected_devices'].values())) == 2 and cfg['maximum_seconds'] == 1800
         and cfg['interval_seconds'] == .25 and cfg['gate_ttl_seconds'] == 2, 'EXACT_BOUNDED_DEVICE_CONFIG')
    need(start['source_sha256'] == args.sampler_source_sha256
         and start['device_config_sha256'] == cfg_sha and start['interval_seconds'] == .25
         and start['gate_ttl_seconds'] == 2 and raw['main_scope']['device_config_sha256'] == cfg_sha
         and start['energy_helper_sha256'] == '56fa3eb5aa51540e960247b7a0c0b87c731da1aa56f99166d5ccdb3cf441d74c'
         and start['schema_version'] == end['schema_version'] == 'tulshe-concurrent-nvml-session-v1',
         'ORIGINAL_SAMPLER_SOURCE_CONFIG_BINDING')
    need(end['sample_sha256'] == sha(sample_data) and end['sample_bytes'] == len(sample_data), 'EXACT_CLOSED_SAMPLE_FILE')
    rows = validate_samples([strict(line) for line in sample_data.splitlines()], cfg, start, end)
    need(cfg['clock_id'] == report['clock_id'] == raw['clock']['clock_id'], 'ONE_HOST_BOOT')
    bracket = raw['clock']['shared_python_origin_bracket']
    need(bracket['clock_id'] == cfg['clock_id'] and bracket['same_monotonic_origin_bracket_verified'] is True
         and bracket['python_before'] <= bracket['node_hrtime'] <= bracket['python_after'], 'QUALIFIED_SHARED_MONOTONIC_ORIGIN')
    begin, finish = report['started_monotonic'], report['finished_monotonic']
    need(finite(begin) and finite(finish) and start['started_monotonic'] <= begin <= finish <= end['finished_monotonic']
         and finish - begin <= 1800, 'SAMPLER_COVERS_FINITE_BROWSER_WINDOW')
    cases = {item['case_id']: item for item in report['cases']}
    need(set(cases) == set(CASES) and len(report['cases']) == 4, 'EXACT_CASE_SET')
    originals = {item['id']: item for item in raw['cases']}
    need(set(originals) == set(CASES) and len(raw['cases']) == 4, 'EXACT_RAW_CASE_SET')
    outputs = {key: case_latency(cases[key], sql['jobs'][key]) for key in CASES}
    for item in cases.values():
        need(begin <= item['offered_at'] <= item['finished_at'] <= finish, 'CASE_IN_CAMPAIGN')
    waves = {}
    for wave in (1, 2):
        text, video = cases[f'wave{wave}-text'], cases[f'wave{wave}-video']
        left, right = max(text['submitted_at'], video['submitted_at']), min(text['finished_at'], video['finished_at'])
        need(left < right and sql['logical_cross_device_lease_overlap_seconds'][str(wave)] > 0,
             'ACTUAL_REQUEST_AND_LOGICAL_LEASE_OVERLAP')
        waves[str(wave)] = {**pair_window(rows, left, right),
            'logical_cross_device_lease_overlap_seconds': sql['logical_cross_device_lease_overlap_seconds'][str(wave)],
            'post_fsync_activity_receipt': activity_receipt(originals[f'wave{wave}-text'], video, rows, cfg)}
    result = {'schema_version': 'concurrent-native-evidence-summary-v1', 'passed': True,
        'source_head': sql['source_head'], 'summary_source_sha256': args.source_sha256,
        'input_hashes': {'sql': sql_sha, 'decode': decode_sha, 'raw': raw_sha, 'input': report_sha,
            'journal': sha(journal), 'sampler_start': start_sha, 'sampler_manifest': end_sha,
            'sampler_samples': sha(sample_data), 'device_config': cfg_sha},
        'clock_id': cfg['clock_id'], 'campaign_seconds': finish - begin, 'cases': outputs, 'waves': waves,
        'device_campaign_windows': {str(d): device_window(rows, d, begin, finish) for d in (0, 4)},
        'reliability': {'attempted_cases': 4, 'accepted_cases': 4, 'completed_cases': 4, 'failed_cases': 0,
            'scope': 'This bounded four-request campaign only; no production SLO qualification.'},
        'ledger': sql['ledger'], 'wallet': sql['wallet'],
        'exact_simultaneous_kernels_verified': False, 'per_request_gpu_time_seconds': None,
        'per_request_energy_joules': None, 'actual_operating_cost': None, 'human_quality_qualified': False,
        'new_model_calls': 0, 'new_admission_posts': 0, 'database_or_resource_actions': 0}
    write_new(args.output, result)
    print(json.dumps({'passed': True, 'output_sha256': sha(read(args.output)), 'resource_actions': 0}, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'passed': False, 'error_code': str(error) if isinstance(error, Refused) else type(error).__name__,
                          'original_evidence_preserved': True, 'resource_actions': 0}), flush=True)
        raise SystemExit(2)
