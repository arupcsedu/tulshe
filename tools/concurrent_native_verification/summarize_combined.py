"""Summarize three accepted native jobs and the preserved original guard refusal.

Local pinned evidence only. Import/main never query, dispatch, sample or decode.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
BASE_SHA = '4b402f9895b3cae83573e6b90460c511c30babb2a595e0a5e81931bf39d6420c'
SQL_SOURCE = 'd6546bdf51c75cbe16eae20591c01d6cfa4a007e9c3d15a85ea94be97a75947c'
DECODE_SOURCE = 'b7bc033cf2d0d6c0ab54f504223d1e6e8ad3017d8928be06e9f626fe63cf11c8'
NVML_SOURCE = 'e9e7477870b86b83af12defb84e706703ca391e65345a64aefc8237213c2f49c'


def load_base():
    path = HERE / 'summary_helpers.py'
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_SHA:
        raise ValueError('FROZEN_SUMMARY_HELPERS_REQUIRED')
    spec = importlib.util.spec_from_file_location('combined_summary_frozen_helpers', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if path.read_bytes() != raw:
        raise ValueError('SUMMARY_HELPERS_CHANGED')
    return module


def validate_wait(s, raw_text):
    wait = raw_text['post_journal_gate_wait']
    timing = raw_text['timing']['job']
    s.need(type(wait['attempts']) is int and 1 <= wait['attempts'] <= 100
           and wait['last_retry_code'] in (None, 'GATE_STALE_OR_PREJOB', 'GATE_WRONG_DEVICE_OR_STALE',
               'VIDEO_CANONICAL_OBSERVATION_STALE', 'GPU4_NOT_RECENTLY_ACTIVE')
           and s.finite(wait['started_at']) and s.finite(wait['finished_at'])
           and timing['before_send_journal']['durable_at'] <= wait['started_at'] <= wait['finished_at']
           <= timing['request_started_at'] and wait['finished_at'] - wait['started_at'] <= 10,
           'FINITE_POST_JOURNAL_GET_ONLY_GATE_WAIT')
    derived = raw_text['job_activity_gate']['video_sample_monotonic'] + raw_text['job_activity_gate']['gate_age_seconds']
    s.need(wait['finished_at'] <= derived + 1e-8, 'FRESH_FINAL_GATE_AFTER_BOUNDED_WAIT')
    return {'attempts': wait['attempts'], 'elapsed_seconds': wait['finished_at'] - wait['started_at'],
            'last_retry_code': wait['last_retry_code'], 'quote_or_job_retries': 0}


def run_evidence(s, args, name, expected):
    directory = Path(getattr(args, name + '_browser_output'))
    raw, raw_sha = s.document(directory / 'raw.json')
    report, report_sha = s.document(directory / 'input.json')
    journal = s.read(directory / 'dispatch-journal.ndjson')
    observed = {'raw_sha256': raw_sha, 'report_sha256': report_sha, 'journal_sha256': s.sha(journal),
        'journal_records': len(journal.splitlines()), 'plan_file_sha256': expected['plan_file_sha256'],
        'harness_sha256': raw['source_context']['harness_sha256']}
    s.need(observed == expected, 'ORIGINAL_CLOSED_BROWSER_HASH_BINDING')
    cfg, cfg_sha = s.document(getattr(args, name + '_device_config'), getattr(args, name + '_device_config_sha256'))
    sampler = Path(getattr(args, name + '_sampler_output'))
    start, start_sha = s.document(sampler / 'manifest-start.json', getattr(args, name + '_sampler_start_sha256'))
    end, end_sha = s.document(sampler / 'manifest.json', getattr(args, name + '_sampler_manifest_sha256'))
    data = s.read(sampler / 'samples.ndjson', getattr(args, name + '_sampler_samples_sha256'))
    s.need(cfg['schema_version'] == 'tulshe-concurrent-device-config-v1'
           and set(cfg['expected_devices']) == {'0', '4'} and len(set(cfg['expected_devices'].values())) == 2
           and all(re.fullmatch('GPU-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', value)
                   for value in cfg['expected_devices'].values())
           and cfg['maximum_seconds'] == 1800 and cfg['interval_seconds'] == .25 and cfg['gate_ttl_seconds'] == 2,
           'EXACT_BOUNDED_PHYSICAL_DEVICE_CONFIG')
    s.need(start['schema_version'] == end['schema_version'] == 'tulshe-concurrent-nvml-session-v1'
           and start['source_sha256'] == NVML_SOURCE and start['device_config_sha256'] == cfg_sha
           and start['energy_helper_sha256'] == '56fa3eb5aa51540e960247b7a0c0b87c731da1aa56f99166d5ccdb3cf441d74c'
           and start['interval_seconds'] == .25 and start['gate_ttl_seconds'] == 2
           and raw['main_scope']['device_config_sha256'] == cfg_sha
           and end['sample_sha256'] == s.sha(data) and end['sample_bytes'] == len(data), 'FROZEN_SAMPLER_AND_CONFIG')
    rows = s.validate_samples([s.strict(line) for line in data.splitlines()], cfg, start, end)
    bracket = raw['clock']['shared_python_origin_bracket']
    s.need(cfg['clock_id'] == report['clock_id'] == raw['clock']['clock_id'] == bracket['clock_id']
           and bracket['same_monotonic_origin_bracket_verified'] is True
           and bracket['python_before'] <= bracket['node_hrtime'] <= bracket['python_after'], 'QUALIFIED_ONE_HOST_CLOCK')
    begin, finish = report['started_monotonic'], report['finished_monotonic']
    s.need(s.finite(begin) and s.finite(finish)
           and start['started_monotonic'] <= begin <= finish <= end['finished_monotonic']
           and finish - begin <= 1800, 'SAMPLER_COVERS_CLOSED_FINITE_BROWSER_WINDOW')
    cases = {item['case_id']: item for item in report['cases']}
    raw_cases = {item['id']: item for item in raw['cases']}
    s.need(len(cases) == len(report['cases']) == len(raw_cases) == len(raw['cases']), 'UNIQUE_ORIGINAL_CASE_IDS')
    hashes = {**observed, 'sampler_start_sha256': start_sha, 'sampler_manifest_sha256': end_sha,
              'sampler_samples_sha256': s.sha(data), 'device_config_sha256': cfg_sha}
    return cfg, raw, report, cases, raw_cases, rows, hashes


def main():
    s = load_base()
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source-sha256', 'execute-readonly', 'sql-proof', 'sql-proof-sha256',
                'decode-proof', 'decode-proof-sha256', 'output'):
        parser.add_argument('--' + key, required=True)
    for name in ('original', 'continuation'):
        for key in ('browser-output', 'sampler-output', 'sampler-start-sha256', 'sampler-manifest-sha256',
                    'sampler-samples-sha256', 'device-config', 'device-config-sha256'):
            parser.add_argument('--' + name + '-' + key, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    s.need(args.execute_readonly == 'PINNED_ORIGINAL_COMBINED_CONCURRENCY_SUMMARY_ONLY'
           and s.sha(Path(__file__).read_bytes()) == args.source_sha256, 'EXPLICIT_REVIEWED_COMBINED_SUMMARY')
    sql, sql_sha = s.document(args.sql_proof, args.sql_proof_sha256)
    decode, decode_sha = s.document(args.decode_proof, args.decode_proof_sha256)
    s.need(sql.get('passed') is True and sql['schema_version'] == 'concurrent-native-main-combined-verification-v2'
           and sql['verifier_sha256'] == SQL_SOURCE and decode.get('passed') is True
           and decode['schema_version'] == 'concurrent-native-combined-original-download-full-decode-v2'
           and decode['script_sha256'] == DECODE_SOURCE and decode['sql_verification_sha256'] == sql_sha
           and decode['browser_evidence'] == sql['browser_evidence'], 'EXACT_ACCEPTED_SQL_AND_TWO_DECODES')
    s.need(set(sql['jobs']) == {'wave1-video', 'wave2-video', 'wave2-text'}
           and set(decode['cases']) == {'wave1-video', 'wave2-video'}
           and all(value['full_decode_passed'] is True for value in decode['cases'].values())
           and sql['original_partial_campaign_preserved'] is True and sql['original_refused_text_job_replayed'] is False,
           'THREE_COMPLETED_JOBS_AND_PRESERVED_HARNESS_FAILURE')
    original = run_evidence(s, args, 'original', sql['browser_evidence']['original'])
    continuation = run_evidence(s, args, 'continuation', sql['browser_evidence']['continuation'])
    cfg, raw, report, cases, raw_cases, rows, hashes = continuation
    orig_cfg, orig_raw, orig_report, orig_cases, orig_raw_cases, orig_rows, orig_hashes = original
    s.need(orig_cfg['clock_id'] == cfg['clock_id'] and orig_cfg['expected_devices'] == cfg['expected_devices']
           and orig_cfg['owner'] != cfg['owner'] and orig_report['finished_monotonic'] <= report['started_monotonic']
           and set(orig_cases) == {'wave1-video', 'wave1-text', 'wave2-video', 'wave2-text'}
           and set(cases) == {'wave2-video', 'wave2-text'}
           and sql['source_head'] == decode['source_head'] == report['source_head'] == orig_report['source_head'],
           'ONE_HOST_DEVICES_AND_SEPARATE_FINITE_CAMPAIGNS')
    outputs = {'wave1-video': s.case_latency(orig_cases['wave1-video'], sql['jobs']['wave1-video'])}
    outputs.update({key: s.case_latency(cases[key], sql['jobs'][key]) for key in cases})
    text, video = cases['wave2-text'], cases['wave2-video']
    begin, finish = max(text['submitted_at'], video['submitted_at']), min(text['finished_at'], video['finished_at'])
    s.need(begin < finish and sql['logical_cross_device_lease_overlap_seconds']['2'] > 0,
           'ACTUAL_COMPLETED_REQUEST_AND_LOGICAL_LEASE_OVERLAP')
    pair = {**s.pair_window(rows, begin, finish),
        'logical_cross_device_lease_overlap_seconds': sql['logical_cross_device_lease_overlap_seconds']['2'],
        'post_fsync_activity_receipt': s.activity_receipt(raw_cases['wave2-text'], video, rows, cfg),
        'bounded_post_journal_gate_wait': validate_wait(s, raw_cases['wave2-text'])}
    device_windows = {key: s.device_window(orig_rows if key == 'wave1-video' else rows,
        sql['jobs'][key]['physical_device'], (orig_cases if key == 'wave1-video' else cases)[key]['submitted_at'],
        (orig_cases if key == 'wave1-video' else cases)[key]['finished_at']) for key in outputs}
    result = {'schema_version': 'concurrent-native-combined-evidence-summary-v2', 'passed': True,
        'source_head': sql['source_head'], 'summary_source_sha256': args.source_sha256,
        'input_hashes': {'sql': sql_sha, 'decode': decode_sha, 'original': orig_hashes, 'continuation': hashes},
        'cases': outputs, 'completed_concurrent_pair': pair, 'whole_device_request_windows': device_windows,
        'original_browser': {'exit_code': 1, 'outcome': 'partial_harness_refusal_preserved',
            'text_job_admission': 'not_dispatched_after_guard_refusal', 'text_original_browser_admission': 'unknown',
            'guard_code': 'GPU4_NOT_RECENTLY_ACTIVE', 'subsequent_execution_code': 'ADMISSION_UNKNOWN',
            'unused_quote_has_no_job': True,
            'unused_quote_prompt_erased_after_expiry': sql['original_unused_quote_content_erased_after_expiry'],
            'original_wave2_unoffered': True, 'original_text_replayed': False},
        'reliability': {'offered_cases': 4, 'admitted_jobs': 3, 'completed_jobs': 3,
            'model_job_failures': 0, 'client_guard_refusals_before_job_fetch': 1,
            'original_four_job_campaign_success': False, 'production_SLO_qualified': False},
        'ledger': sql['ledger'], 'wallet': sql['wallet'], 'clock_id': cfg['clock_id'],
        'exact_simultaneous_kernels_verified': False, 'per_request_gpu_time_seconds': None,
        'per_request_energy_joules': None, 'actual_operating_cost': None, 'human_quality_qualified': False,
        'new_model_calls': 0, 'new_admission_posts': 0, 'database_or_resource_actions': 0}
    s.write_new(args.output, result)
    print(json.dumps({'passed': True, 'output_sha256': s.sha(s.read(args.output)), 'resource_actions': 0}, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'passed': False, 'error_class': type(error).__name__,
                          'original_evidence_preserved': True, 'resource_actions': 0}), flush=True)
        raise SystemExit(2)
