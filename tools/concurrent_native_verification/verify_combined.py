"""Private bounded main-DB verifier. Import never connects or dispatches work.

capture and verify use SELECT-only repeatable-read transactions. decode invokes
only the separately pinned offline CPU decoder after explicit root opt-in.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import http.client
import importlib.util
import json
import math
import os
from pathlib import Path
import stat
import time

ROOT = None
HERE = None
HELPER = Path(__file__).resolve().with_name('read_only_helpers.py')
HELPER_SHA = 'd6420600bbcd68f9c1026baa38bce10da009f0b1e0e1c13afbec02cab075ad0f'
RUNTIME = None
EXPECTED_RUNTIME_SHA = None
IDENTITY = None
CASES = ('wave1-video', 'wave1-text', 'wave2-video', 'wave2-text')
COMPLETED = ('wave1-video', 'wave2-video', 'wave2-text')
PROFILES = {
    'text': ('text-qwen35-9b', 'native-vllm-text', 0),
    'video': ('video-kandinsky-native720', 'native-kandinsky-video-hd', 4),
}
SERVICES = ('api', 'api-s3', 'worker', 'worker-media', 'worker-image',
    'worker-short-media', 'worker-long-media', 'worker-research', 'worker-provider',
    'worker-encoding', 'temporal-interactive', 'temporal-long-media',
    'temporal-native-relay', 'model-preparation', 'cleanup', 'admin-worker', 'web')


class Refused(RuntimeError):
    pass


def need(value, code):
    if not value:
        raise Refused(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def helper():
    raw = HELPER.read_bytes()
    need(sha(raw) == HELPER_SHA, 'EXACT_READONLY_HELPER')
    spec = importlib.util.spec_from_file_location('concurrent_frozen_sql_helpers', HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.configure(ROOT, HERE)
    need(HELPER.read_bytes() == raw, 'HELPER_CHANGED_DURING_IMPORT')
    return module


def readiness():
    result = {}
    for port in (8000, 8001, 5173):
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            client.request('GET', '/' if port == 5173 else '/healthz')
            response = client.getresponse()
            raw = response.read(1024 ** 2 + 1)
            need(response.status == 200 and len(raw) <= 1024 ** 2, 'MAIN_HTTP_READINESS')
            if port != 5173:
                need(json.loads(raw).get('status') == 'ok', 'MAIN_API_READINESS')
            result[str(port)] = response.status
        finally:
            client.close()
    return result


def processes(env):
    result = {}
    for name in SERVICES:
        record = json.loads((ROOT / '.data/run' / (name + '.json')).read_bytes())
        pid = record['pid']
        need(type(pid) is int and pid > 1, 'ORIGINAL_SERVICE_PID')
        proc = Path('/proc') / str(pid)
        fields = (proc / 'stat').read_text().rsplit(')', 1)[1].split()
        command = [part.decode() for part in (proc / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')]
        need(proc.stat().st_uid == os.getuid() and fields[0] != 'Z'
             and fields[19] == str(record['start_ticks']) and command == record['command']
             and os.getpgid(pid) == pid, 'SAME_LIVE_OWNED_SERVICE')
        process_env = dict(value.split(b'=', 1) for value in (proc / 'environ').read_bytes().split(b'\0') if b'=' in value)
        if name != 'web':
            original = json.loads(RUNTIME.read_bytes())
            need(all(process_env.get(key.encode()) == value.encode() for key, value in env.items()
                     if key != 'DATABASE_URL' or key in original), 'SERVICE_RUNTIME_CHANGED')
        result[name] = {'pid': pid, 'start_ticks': record['start_ticks'],
                        'command_sha256': sha(json.dumps(command, separators=(',', ':')).encode())}
    return result


def configuration_equivalence(h, body, expected):
    import itertools
    need(type(body.get('Mounts')) is list and len(body['Mounts']) <= 6,
         'BOUNDED_DOCKER_MOUNT_ORDER_RECONCILIATION')
    matches = []
    for order in itertools.permutations(range(len(body['Mounts']))):
        candidate = {**body, 'Mounts': [body['Mounts'][index] for index in order]}
        if h.digest(candidate) == expected:
            matches.append(list(order))
    need(len(matches) == 1, 'EXACTLY_ONE_ORIGINAL_FULL_CONFIG_HASH_UP_TO_MOUNT_ORDER')
    return {'actual_current_raw_configuration_sha256': h.digest(body),
        'baseline_equivalent_configuration_sha256': expected,
        'matching_mount_order_indices': matches[0], 'matching_full_hash_count': 1,
        'mount_count': len(body['Mounts']), 'Config_HostConfig_and_all_mount_values_unchanged': True,
        'only_Mounts_array_order_may_differ': True}


def preserve_raw_get(h, label, raw):
    path = HERE / ('combined-final-raw-inspection-' + label + '-v3.json')
    need(path.parent == HERE and HERE.resolve() == HERE, 'EXACT_PRIVATE_BOOKEND_OUTPUT')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(HERE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return {'raw_inspection_filename': path.name, 'raw_inspection_sha256': h.sha(raw)}


def deployment_bookend(applied, h, expected=None, observations=None):
    import socket

    result = {}
    for label, device in (('text', 0), ('video-native720', 4)):
        cell = applied['cells'][label]
        need(cell['assigned_device'] == device, 'EXACT_DEPLOYED_DEVICE')
        connection = http.client.HTTPConnection('localhost', timeout=5)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(5)
            sock.connect('/var/run/docker.sock')
            connection.sock = sock
            connection.request('GET', '/v1.47/containers/' + cell['id'] + '/json')
            response = connection.getresponse()
            raw = response.read(2 * 1024 ** 2 + 1)
            need(response.status == 200 and len(raw) <= 2 * 1024 ** 2, 'SCOPED_DEPLOYMENT_GET')
            value = h.strict(raw)
        finally:
            connection.close()
            sock.close()
        need(value['Id'] == cell['id'] and value['Image'] == cell['image'] and value['State']['Running'] is True,
             'EXACT_RUNNING_CANONICAL_CONTAINER')
        body = {key: value[key] for key in ('Config', 'HostConfig', 'Mounts')}
        result[label] = {'id': value['Id'], 'image': value['Image'], 'pid': value['State']['Pid'],
            'started_at': value['State']['StartedAt'], 'restart_count': value['RestartCount'],
            'configuration_sha256': h.digest(body)}
        if expected is not None:
            need(type(observations) is dict, 'BOOKEND_OBSERVATION_RECEIPT_REQUIRED')
            raw_receipt = preserve_raw_get(h, label, raw)
            observations[label] = {**configuration_equivalence(h, body, expected[label]['configuration_sha256']),
                                   **raw_receipt}
    return result


def capture(conn, env, h, args, source):
    need(h.identity(conn) == IDENTITY, 'EXACT_MAIN_CLUSTER')
    versions = h.schema(conn)
    need(len(versions) == 40 and '041_model_preparations_public64k.sql' in versions, 'EXPECTED_MAIN_SCHEMA')
    checks = h.quiet(conn)
    wallet = h.wallet(conn)
    need(wallet == {'available': args.expected_available, 'held': 0} and args.expected_available >= 500, 'NO_GRANT_OR_BASELINE_BALANCE_CHANGE')
    applied, applied_sha = h.document(ROOT / '.data/two-a100/applied.json')
    need(applied.get('profile') == 'two-a100' and applied.get('schema_version') == '1.0.0'
         and applied.get('allowed_devices') == [0, 4]
         and applied['cells']['text']['assigned_device'] == 0
         and applied['cells']['video-native720']['assigned_device'] == 4, 'EXACT_EXISTING_TWO_A100_DEPLOYMENT')
    return {'schema_version': 'concurrent-native-main-baseline-v1', 'passed': True,
        'captured_at': datetime.now(timezone.utc).isoformat(), 'source_head': args.expected_head,
        'source_files': source, 'runtime_sha256': args.runtime_sha256, 'main_identity': IDENTITY,
        'schema_migrations': versions, 'counts': h.counts(conn), 'wallet': wallet, 'checks': checks,
        'lot_balances': h.lot_balances(conn), 'tables': h.snapshot(conn),
        'pool_virtual_times': {row['id']: str(row['virtual_time']) for row in conn.execute('SELECT id,virtual_time FROM resource_pools')},
        'scheduler_virtual_times': {h.digest([row['workspace_id'], row['task_queue']]): str(row['virtual_finish'])
                                    for row in conn.execute('SELECT * FROM workspace_scheduler')},
        'deployment_sha256': applied_sha, 'deployment': applied,
        'deployment_bookend': deployment_bookend(applied, h),
        'service_epochs': processes(env), 'http_readiness': readiness(),
        'maximum_jobs': 4, 'maximum_quote_posts': 4, 'maximum_credits': 500,
        'database_writes': 0, 'model_or_post_calls': 0}


def original_run(h, directory, plan_path, plan_expected, harness_path, harness_expected, head):
    directory = Path(directory)
    need(directory.is_absolute() and directory.resolve() == directory and directory.is_relative_to(HERE), 'ORIGINAL_BROWSER_DIRECTORY')
    raw, raw_sha = h.document(directory / 'raw.json')
    report, report_sha = h.document(directory / 'input.json')
    plan, plan_sha = h.document(plan_path, plan_expected)
    need(raw.get('plan') == plan and raw.get('plan_sha256') == h.digest(plan), 'ORIGINAL_PLAN_AND_BODY_HASH')
    need(raw['source_context']['local_head'] == raw['source_context']['expected_head'] == report['source_head'] == head,
         'ORIGINAL_BROWSER_SOURCE_HEAD')
    need(raw['source_context']['tracked_source_clean'] is True
         and raw['source_context']['local_head_unchanged_at_finish'] is True
         and raw['source_context']['harness_sha256'] == harness_expected
         and sha(h.file_bytes(harness_path)) == harness_expected, 'EXACT_ORIGINAL_BROWSER_DRIVER')
    need(not raw.get('blocked_mutations') and not raw.get('unexpected_origins'), 'UNPLANNED_BROWSER_MUTATION_OR_ORIGIN')
    definitions = {case['id']: case for wave in plan['waves'] for case in wave}
    rows = {case['id']: case for case in raw['cases']}
    summaries = {case['case_id']: case for case in report['cases']}
    need(set(rows) == set(summaries) == set(definitions)
         and len(rows) == len(raw['cases']) == len(report['cases']), 'EXACT_ORIGINAL_CASE_SET')
    journal_raw = h.file_bytes(directory / 'dispatch-journal.ndjson')
    journal = [h.strict(line) for line in journal_raw.splitlines()]
    need(1 <= len(journal) <= 16 and raw['dispatch_journal']['records'] == len(journal)
         and raw['dispatch_journal']['sha256'] == sha(journal_raw), 'SIXTEEN_ORIGINAL_DISPATCH_RECORDS')
    previous = 0.0
    events = defaultdict(dict)
    for number, event in enumerate(journal, 1):
        need(event['sequence'] == number and event['observed_at'] >= previous, 'ORDERED_DISPATCH_JOURNAL')
        previous = event['observed_at']
        key = (event['phase'], event['event'])
        need(event['case_id'] in rows and key in {('quote', 'before_send'), ('quote', 'classified_response'),
             ('job', 'before_send'), ('job', 'classified_response')} and key not in events[event['case_id']], 'NO_POST_REPLAY')
        events[event['case_id']][key] = event
    for case_id, row in rows.items():
        need(row['definition'] == definitions[case_id] and row['definition']['user'] == 'alice', 'ORIGINAL_PLANNED_DEFINITION')
        row['_journal'] = events[case_id]
        row['_download_directory'] = str(directory)
    return directory, raw, report, rows, summaries, {'raw_sha256': raw_sha, 'report_sha256': report_sha,
        'plan_file_sha256': plan_sha, 'journal_sha256': sha(journal_raw), 'journal_records': len(journal),
        'harness_sha256': harness_expected}


def accepted(h, directory, raw, row, item, case_id, head):
        intent, _ = h.document(directory / (case_id + '.intent.json'))
        need(intent['case_id'] == case_id and intent['source_head'] == head
             and intent['plan_sha256'] == raw['plan_sha256'] and intent['workspace_id'] == 'workspace_alpha'
             and intent['quote_posts_maximum'] == intent['job_posts_maximum'] == 1
             and intent['automatic_replay_allowed'] is False, 'ORIGINAL_ONCE_ONLY_INTENT')
        need(row.get('phase') == 'finished' and not row.get('errors') and row['quote_status'] == 201
             and row['admission_status'] == 202 and row['admission']['id'] == item['job_id']
             and item['quote_posts'] == item['job_posts'] == 1 and item['admission'] == 'accepted'
             and item['outcome'] == 'completed' and item['mechanical_valid'] is True, 'FOUR_ORIGINAL_COMPLETED_ACKNOWLEDGED_CASES')
        need(len(row['_journal']) == 4, 'EXACT_TWO_POSTS_PER_CASE')
        for phase, identity in (('quote', row['quote']['id']), ('job', row['admission']['id'])):
            before = row['_journal'][phase, 'before_send']
            ack = row['_journal'][phase, 'classified_response']
            need(ack['classification'] == 'accepted' and ack['identity_sha256'] == h.digest(identity)
                 and ack['request_sha256'] == before['request_sha256'] and before['observed_at'] <= ack['observed_at'], 'ORIGINAL_POST_ACK_IDENTITY')


def browser(h, args):
    need(all(type(value) is str and len(value) == 64 and all(c in '0123456789abcdef' for c in value) for value in
             (args.baseline_sha256,args.original_plan_sha256,args.original_harness_sha256,args.harness_sha256,args.plan_sha256)),
         'EXACT_FROZEN_ORIGINAL_AND_CONTINUATION_CAMPAIGNS')
    first = original_run(h, args.original_output, args.original_plan, args.original_plan_sha256,
                         args.original_harness, args.original_harness_sha256, args.expected_head)
    second = original_run(h, args.browser_output, args.plan, args.plan_sha256,
                          args.harness, args.harness_sha256, args.expected_head)
    directory, raw, report, rows, items, evidence = first
    next_directory, next_raw, next_report, next_rows, next_items, next_evidence = second
    need(set(rows) == set(CASES) and raw['plan']['max_total_credits'] == 500
         and evidence['journal_records'] == 7 and set(next_rows) == {'wave2-video', 'wave2-text'}
         and next_raw['plan']['max_total_credits'] == 245 and next_evidence['journal_records'] == 8,
         'EXACT_ORIGINAL_PARTIAL_AND_ONE_CONTINUATION_PAIR')
    need(evidence['raw_sha256'] == args.original_raw_sha256
         and evidence['report_sha256'] == args.original_report_sha256
         and evidence['journal_sha256'] == args.original_journal_sha256,
         'EXACT_CLOSED_ORIGINAL_PARTIAL_HASHES')
    need(raw['main_scope']['explicit_opt_in'] is True and raw['main_scope']['maximum_jobs'] == 4
         and raw['main_scope']['maximum_credits'] == 500 and raw['credit_maximum_committed'] == 245
         and next_raw['main_scope']['explicit_opt_in'] is True and next_raw['main_scope']['maximum_jobs'] == 2
         and next_raw['main_scope']['maximum_credits'] == next_raw['credit_maximum_committed'] == 245,
         'EXACT_ORIGINAL_AND_CONTINUATION_ADMISSION_CAPS')
    accepted(h, directory, raw, rows['wave1-video'], items['wave1-video'], 'wave1-video', args.expected_head)
    for key in ('wave2-video', 'wave2-text'):
        accepted(h, next_directory, next_raw, next_rows[key], next_items[key], key, args.expected_head)
        need(not next_raw.get('errors') and next_rows[key]['definition'] == rows[key]['definition'], 'NEW_PAIR_USES_ORIGINAL_UNOFFERED_DEFINITIONS')
        need(items[key]['offered_at'] is None and items[key]['submitted_at'] is None
             and items[key]['job_id'] is None and items[key]['quote_posts'] == items[key]['job_posts'] == 0
             and items[key]['admission'] == 'not_offered' and items[key]['outcome'] == 'not_started'
             and not rows[key]['_journal'] and not (directory / (key + '.intent.json')).exists(),
             'ORIGINAL_WAVE2_UNOFFERED_WITHOUT_REPLAY')
    refused, refused_item = rows['wave1-text'], items['wave1-text']
    journal = refused['_journal']
    need(set(journal) == {('quote', 'before_send'), ('quote', 'classified_response'), ('job', 'before_send')}
         and refused['quote_status'] == 201 and refused_item['quote_posts'] == refused_item['job_posts'] == 1
         and refused_item['job_id'] is None and refused_item['submitted_at'] is None
         and refused_item['admission'] == refused_item['outcome'] == 'unknown'
         and 'request_started_at' not in refused['timing']['job'] and 'admission' not in refused
         and 'admission_status' not in refused, 'ORIGINAL_TEXT_FENCED_BEFORE_JOB_FETCH')
    quote_ack = journal['quote', 'classified_response']
    need(quote_ack['classification'] == 'accepted' and quote_ack['identity_sha256'] == h.digest(refused['quote']['id'])
         and quote_ack['request_sha256'] == journal['quote', 'before_send']['request_sha256'], 'ORIGINAL_UNUSED_QUOTE_ACK')
    intent, _ = h.document(directory / 'wave1-text.intent.json')
    need(intent['source_head'] == args.expected_head and intent['case_id'] == 'wave1-text'
         and intent['workspace_id'] == 'workspace_alpha' and intent['plan_sha256'] == raw['plan_sha256']
         and intent['quote_posts_maximum'] == intent['job_posts_maximum'] == 1
         and intent['automatic_replay_allowed'] is False, 'ORIGINAL_REFUSED_TEXT_INTENT_PRESERVED')
    failures = refused['errors']
    need(args.original_guard_code == 'GPU4_NOT_RECENTLY_ACTIVE'
         and failures == [{'stage': 'request_guard', 'code': 'GPU4_NOT_RECENTLY_ACTIVE'},
                          {'stage': 'execution', 'code': 'ADMISSION_UNKNOWN'}]
         and raw['errors'] == [{'id': 'wave1-text', **failure} for failure in failures], 'EXACT_ORIGINAL_HARNESS_REFUSAL_PRESERVED')
    merged = {'wave1-video': rows['wave1-video'], **next_rows}
    return directory, next_raw, next_report, merged, {'original': evidence, 'continuation': next_evidence,
        'original_harness_guard_code': args.original_guard_code,
        'original_browser_outcome': 'partial_harness_refusal_preserved', 'accepted_job_posts': 3,
        'accepted_quote_posts': 4, 'original_unused_quote': refused['quote']['id']}, first, second


def check_usage(value, maximum):
    need(type(value) is dict and value.get('authoritative') is True, 'AUTHORITATIVE_TEXT_USAGE')
    incoming = value.get('input_tokens', value.get('prompt_tokens'))
    outgoing = value.get('output_tokens', value.get('completion_tokens'))
    need(type(incoming) is int and incoming > 0 and type(outgoing) is int and 1 <= outgoing <= maximum, 'NATIVE_TOKEN_COUNTS')
    if 'total_tokens' in value:
        need(type(value['total_tokens']) is int and value['total_tokens'] == incoming + outgoing, 'OPTIONAL_TOTAL_TOKEN_CONTRACT')
    if 'cached_tokens' in value:
        need(type(value['cached_tokens']) is int and 0 <= value['cached_tokens'] <= incoming, 'BOUNDED_NATIVE_CACHE_TOKENS')
    return {'input_tokens': incoming, 'output_tokens': outgoing, 'derived_total_tokens': incoming + outgoing}


def unused_payload_matches(quote, original, observed):
    erased = {**{key: value for key, value in original.items() if key not in {'input', 'consent'}},
              'input': {'prompt': '', 'asset_ids': []}, 'content_removed': True}
    return quote['payload'] == original or (quote['payload'] == erased and quote['expires_at'] <= observed)


def verify_job(conn, h, case_id, row):
    group = row['definition']['group']
    capability, route, device = PROFILES[group]
    job = h.one(conn, 'jobs', 'id', row['admission']['id'])
    quote = h.one(conn, 'quotes', 'id', row['quote']['id'])
    q = quote['payload']
    need(job['workspace_id'] == quote['workspace_id'] == 'workspace_alpha'
         and job['user_id'] == quote['user_id'] == 'user_alice'
         and job['project_id'] == quote['project_id'] and job['quote_id'] == quote['id'], 'ORIGINAL_TENANT_AND_QUOTE')
    need(job['payload'] == q == row['quote'] and q['capability_id'] == capability and q['route'] == route,
         'EXACT_ACCEPTED_NATIVE_PAYLOAD')
    need(q['input']['prompt'] == row['definition']['prompt']
         and all(q['parameters'].get(key) == value for key, value in row['definition']['parameters'].items()),
         'ORIGINAL_PLANNED_PROMPT_AND_PARAMETERS')
    need(type(q['max_credits']) is int and q['max_credits'] == row['capability']['price_credits'], 'ACCEPTED_PROFILE_CREDIT_PRICE')
    need(job['request_hash'] == h.digest({'quote_id': quote['id']})
         == row['_journal']['job', 'before_send']['request_sha256']
         and q['input_digest'] == row['_journal']['quote', 'before_send']['request_sha256'], 'ORIGINAL_REQUEST_BODY_HASHES')
    need(conn.execute('SELECT count(*) n FROM jobs WHERE quote_id=%s', (quote['id'],)).fetchone()['n'] == 1,
         'ONE_ORIGINAL_JOB_PER_QUOTE')
    for key in ('model_id', 'release_id', 'runtime_image_digest', 'checkpoint_digest', 'adapter_digest'):
        if key in row['capability']:
            need(q.get(key) == row['capability'][key], 'QUOTED_PROFILE_PINS_UNCHANGED')
    need(job['state'] == 'completed' and job['charge_state'] == 'settled' and job['charged_credits'] == job['max_credits'] == q['max_credits']
         and job['released_credits'] == 0 and job['error'] is None and not job['reconciling'], 'COMPLETED_SETTLED_ORIGINAL_JOB')
    need(job['result'] == row['canonical']['result'] and job['output_text'] == row['canonical']['output_text'], 'CANONICAL_SQL_BROWSER_RESULT')
    need(job['result']['provenance']['synthetic'] is False, 'NATIVE_NOT_SYNTHETIC')
    intent = h.one(conn, 'inference_attempts', 'job_id', job['id'])
    expected_hash = h.digest({'input_digest': q['input_digest'], 'text_profile_sha256': q['text_profile_sha256']}) if q.get('text_profile_sha256') else q['input_digest']
    need(intent['workspace_id'] == 'workspace_alpha' and intent['route'] == route and intent['request_hash'] == expected_hash
         and intent['state'] == 'completed', 'ONE_ORIGINAL_NATIVE_DISPATCH_INTENT')
    outbox = h.one(conn, 'outbox', 'job_id', job['id'])
    need(outbox['done'] is True and outbox['lease_token'] is None and outbox['lease_until'] is None, 'CLOSED_OUTBOX')
    capacity = h.one(conn, 'job_capacity', 'job_id', job['id'])
    need(capacity['released_at'] and capacity['capability_id'] == capability, 'RELEASED_ORIGINAL_CAPACITY')
    leases = [dict(value) for value in conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal', (job['id'],))]
    need(leases and len(leases) == outbox['attempts'] and [value['claim_ordinal'] for value in leases] == list(range(1, len(leases) + 1)), 'ALL_ORIGINAL_CLAIMS_RECONCILED')
    pin_sha = h.digest({key: q[key] for key in h.PIN_FIELDS if key in q})
    for lease in leases:
        need(lease['workspace_id'] == 'workspace_alpha' and lease['route'] == route and lease['capability_id'] == capability
             and lease['pins_sha256'] == pin_sha and lease['gpu_policy_profile'] == 'two-a100' and lease['physical_device'] == device
             and lease['placement_status'] == 'known' and lease['pool_id'] == capacity['pool_id'] and lease['closed_at']
             and lease['effective_end_at'] and not lease['clock_anomaly'], 'CLOSED_LEASE_WITH_EXACT_PLACEMENT_AND_PINS')
        need(lease['claimed_at'] <= lease['last_confirmed_at'] < lease['last_expires_at']
             and lease['claimed_at'] <= lease['effective_end_at'] <= lease['last_expires_at'], 'FINITE_ALLOCATION_INTERVAL')
    need(all(left['effective_end_at'] <= right['claimed_at'] for left, right in zip(leases, leases[1:])), 'NO_OVERLAPPING_REPLAY_CLAIMS')
    matched = [lease for lease in leases if lease['lease_token_sha256'] == h.sha(intent['lease_token'].encode())]
    need(len(matched) == 1 and matched[0]['close_reason'] == 'completed', 'NATIVE_INTENT_MATCHES_ONE_COMPLETED_CLAIM')
    proof = {'case_id': case_id, 'job_sha256': h.sha(job['id'].encode()), 'quote_sha256': h.sha(quote['id'].encode()),
        'physical_device': device, 'route': route, 'pins_sha256': pin_sha, 'native_dispatch_intents': 1,
        'pool_id': capacity['pool_id'],
        'recorded_claims': len(leases), 'charged_credits': job['charged_credits'], 'released_credits': 0,
        'logical_allocated_seconds': sum((lease['effective_end_at'] - lease['claimed_at']).total_seconds() for lease in leases),
        'native_request_kernel_time': None, 'actual_fiat_cost': None}
    if group == 'text':
        proof['usage'] = check_usage(job['result'].get('usage'), q['parameters']['max_output_tokens'])
        need(intent['usage'] == job['result']['usage'], 'SAME_ORIGINAL_NATIVE_USAGE')
        need(not job['result'].get('assets'), 'PLAIN_TEXT_HAS_NO_MEDIA')
    else:
        purge = h.one(conn, 'runtime_purges', 'job_id', job['id'])
        need(purge['state'] == 'done' and purge['workspace_id'] == 'workspace_alpha' and purge['route'] == route, 'ORIGINAL_NATIVE_VIDEO_PAYLOAD_PURGED')
        assets = job['result'].get('assets')
        need(type(assets) is list and len(assets) == 1 and len(row['downloads']) == 1, 'ONE_ORIGINAL_VIDEO_ARTIFACT')
        manifest = assets[0]
        asset = h.one(conn, 'assets', 'id', manifest['asset_id'])
        download = row['downloads'][0]
        need(asset['metadata']['manifest'] == manifest and asset['status'] == 'ready'
             and asset['workspace_id'] == manifest['workspace_id'] == 'workspace_alpha'
             and asset['project_id'] == manifest['project_id'] == job['project_id']
             and manifest['job_id'] == job['id'] and manifest['capability_id'] == capability,
             'ORIGINAL_SCOPED_READY_ASSET')
        need(asset['checksum'] == manifest['sha256'] == download['sha256']
             and asset['size_bytes'] == manifest['size_bytes'] == download['size_bytes']
             and asset['mime_type'] == manifest['mime_type'] == download['mime_type'] == 'video/mp4',
             'DATABASE_MANIFEST_AND_ORIGINAL_DOWNLOAD_BYTES')
        need(asset['expires_at'] > datetime.now(timezone.utc), 'CURRENT_ASSET_RETENTION')
        for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest'):
            need(manifest.get(key) == q.get(key), 'ORIGINAL_NATIVE_VIDEO_ASSET_PINS')
        expected = {'synthetic': False, 'qualified': False, 'native_generation': True,
            'native_720_generation': True, 'native_1080_generation': False, 'width': 1280, 'height': 720,
            'frame_count': 121, 'frame_rate': 24.0, 'audio_present': True, 'sample_rate': 44100, 'channels': 2,
            'codec': 'h264+aac', 'num_inference_steps': 10, 'base_transformer_evaluations': 10,
            'sr_transformer_evaluations': 0, 'generation_chains': 1, 'input_training_included': False,
            'final_resize': 'none', 'cuda_synchronized_before_release': True}
        need(all(type(manifest.get(key)) is type(value) and manifest.get(key) == value for key, value in expected.items()),
             'EXACT_NATIVE720_TECHNICAL_MANIFEST')
        need(manifest['raw_generated_frames']['shape'] == manifest['final_frames']['shape'] == [121, 720, 1280, 3]
             and 5000 <= manifest['duration_ms'] <= 5100 and manifest['decode_sandbox']['full_decode'] is True
             and manifest['child_execution']['reaped'] is True
             and manifest['child_execution']['cuda_synchronized_before_exit'] is True
             and manifest['child_execution']['forced'] is False, 'ACTUAL_NATIVE_FRAMES_AND_CLOSED_CHILD')
        need(not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s OR asset_id=%s', (job['id'], asset['id'])).fetchone(), 'NO_QUARANTINED_CAMPAIGN_ASSET')
        proof['asset'] = {'asset_id_sha256': h.sha(asset['id'].encode()), 'sha256': asset['checksum'],
            'size_bytes': asset['size_bytes'], 'download_filename': download['filename'],
            'independent_full_cpu_decode_pending': True, 'human_quality_qualified': False}
    return job, leases, proof


def ledger(conn, h, jobs, before):
    postings_all = []
    reservation_count = 0
    for job in jobs:
        reserves = [dict(row) for row in conn.execute('SELECT * FROM reservations WHERE job_id=%s', (job['id'],))]
        need(1 <= len(reserves) <= 16 and sum(row['credits'] for row in reserves) == job['max_credits'], 'ORIGINAL_RESERVATIONS')
        reservation_count += len(reserves)
        journals = [dict(row) for row in conn.execute('SELECT * FROM journals WHERE job_id=%s', (job['id'],))]
        need(len(journals) == 2 and {row['operation_id'] for row in journals} == {'reserve:' + job['id'], 'settle:' + job['id']}, 'ONCE_ONLY_RESERVE_SETTLE')
        for journal in journals:
            kind = journal['operation_id'].split(':')[0]
            need(journal['kind'] == kind and journal['workspace_id'] == 'workspace_alpha', 'SCOPED_LEDGER_OPERATION')
            rows = [dict(row) for row in conn.execute('SELECT * FROM postings WHERE journal_id=%s', (journal['id'],))]
            expected = Counter()
            for reserve in reserves:
                if kind == 'reserve':
                    expected.update([(reserve['lot_id'], 'available', -reserve['credits']), (reserve['lot_id'], 'held', reserve['credits'])])
                else:
                    expected.update([(reserve['lot_id'], 'held', -reserve['credits']), (reserve['lot_id'], 'spent', reserve['credits'])])
            need(Counter((row['lot_id'], row['account'], row['credits']) for row in rows) == expected
                 and sum(row['credits'] for row in rows) == 0, 'EXACT_BALANCED_POSTINGS')
            postings_all.extend(rows)
    previous = {row['id']: row for row in before['lot_balances']}
    current = {row['id']: row for row in h.lot_balances(conn)}
    need(set(previous) == set(current), 'NO_NEW_FUNDING_LOTS_OR_GRANTS')
    changes = defaultdict(Counter)
    for row in postings_all:
        if row['account'] in {'available', 'held'}:
            changes[row['lot_id']][row['account']] += row['credits']
    for ident, old in previous.items():
        row = current[ident]
        need(row['workspace_id'] == old['workspace_id'] and row['available'] == old['available'] + changes[ident]['available']
             and row['held'] == old['held'] + changes[ident]['held'], 'ONLY_ORIGINAL_JOB_WALLET_DELTAS')
        if changes[ident]:
            need(row['workspace_id'] == 'workspace_alpha', 'NO_FOREIGN_WALLET_CHANGE')
    charged = sum(job['charged_credits'] for job in jobs)
    need(0 <= charged <= 500 and h.wallet(conn) == {'available': before['wallet']['available'] - charged, 'held': 0}, 'FINITE_ACTUAL_CHARGES_NO_TOPUP')
    return {'charged_credits': charged, 'available_after': before['wallet']['available'] - charged,
            'new_journals': 2 * len(jobs), 'new_postings': len(postings_all), 'reservations': reservation_count,
            'funding_lots_created': 0, 'all_original_lot_deltas_reconciled': True}


def verify(conn, env, h, args, source):
    before, baseline_sha = h.document(args.baseline, args.baseline_sha256)
    need(before['schema_version'] == 'concurrent-native-main-baseline-v1' and before['passed'] is True
         and before['source_head'] == args.expected_head and before['source_files'] == source
         and before['runtime_sha256'] == args.runtime_sha256, 'ORIGINAL_CURRENT_BASELINE')
    need(h.identity(conn) == IDENTITY == before['main_identity'] and h.schema(conn) == before['schema_migrations'], 'SAME_CLUSTER_AND_SCHEMA')
    directory, raw, report, rows, evidence, first, second = browser(h, args)
    first_raw, first_report, first_rows = first[1], first[2], first[3]
    boot = (Path('/proc/sys/kernel/random/boot_id')).read_text().strip()
    need(before['clock_id'] == boot == report['clock_id'] == raw['clock']['clock_id']
         == first_report['clock_id'] == first_raw['clock']['clock_id'], 'SAME_ORIGINAL_HOST_MONOTONIC_CLOCK')
    times = [before['baseline_closed_monotonic'], first_report['started_monotonic'], first_report['finished_monotonic'],
             report['started_monotonic'], report['finished_monotonic'], time.monotonic()]
    need(all(type(value) in (int, float) and math.isfinite(value) for value in times)
         and times == sorted(times) and 0 < times[0]
         and times[2] - times[1] <= 1800 and times[4] - times[3] <= 1800,
         'ORIGINAL_FINITE_CAMPAIGN_WINDOW')
    jobs = []
    proofs = {}
    leases = {}
    for case_id in COMPLETED:
        job, intervals, proof = verify_job(conn, h, case_id, rows[case_id])
        jobs.append(job)
        leases[case_id] = intervals
        proofs[case_id] = proof
    need(len({job['id'] for job in jobs}) == len({job['quote_id'] for job in jobs}) == len({job['idempotency_key'] for job in jobs}) == 3, 'THREE_DISTINCT_ORIGINAL_IDENTITIES')
    unused = h.one(conn, 'quotes', 'id', evidence['original_unused_quote'])
    payload = unused['payload']
    refused = first_rows['wave1-text']
    need(unused['workspace_id'] == 'workspace_alpha' and unused['user_id'] == 'user_alice'
         and unused_payload_matches(unused, refused['quote'], conn.execute('SELECT now() observed_at').fetchone()['observed_at'])
         and payload['capability_id'] == 'text-qwen35-9b'
         and payload['route'] == 'native-vllm-text' and payload['max_credits'] == 20
         and payload['input_digest'] == refused['_journal']['quote', 'before_send']['request_sha256']
         and h.digest({'quote_id': unused['id']}) == refused['_journal']['job', 'before_send']['request_sha256']
         and not conn.execute('SELECT 1 FROM jobs WHERE quote_id=%s', (unused['id'],)).fetchone(),
         'PRESERVED_ACKNOWLEDGED_UNUSED_QUOTE_WITHOUT_ANY_JOB')
    original_payload = refused['quote']
    need(original_payload['input']['prompt'] == refused['definition']['prompt']
         and all(original_payload['parameters'].get(key) == value for key, value in refused['definition']['parameters'].items()),
         'UNUSED_QUOTE_ORIGINAL_PROMPT_AND_PARAMETERS')
    for key in ('model_id', 'release_id', 'runtime_image_digest', 'checkpoint_digest', 'adapter_digest'):
        if key in refused['capability']:
            need(original_payload.get(key) == refused['capability'][key], 'UNUSED_QUOTE_ORIGINAL_PROFILE_PINS')
    need(unused['id'] not in {job['quote_id'] for job in jobs}, 'NO_REPLAY_OF_ORIGINAL_REFUSED_TEXT')
    after = h.snapshot(conn)
    new, changed = h.preservation(before['tables'], after)
    need({row['id'] for row in h.new_rows(conn, 'jobs', before)} == {job['id'] for job in jobs}
         and {row['id'] for row in h.new_rows(conn, 'quotes', before)} == {job['quote_id'] for job in jobs} | {unused['id']}, 'NO_UNPLANNED_JOB_OR_QUOTE')
    for table in ('jobs', 'inference_attempts', 'outbox', 'job_capacity'):
        need(len(new[table]) == 3, 'EXACT_NEW_' + table.upper())
    need(len(new['quotes']) == 4 and len(new['journals']) == 6 and len(new['assets']) == len(new['runtime_purges']) == 2
         and len(new['model_preparations']) == 0, 'EXACT_CAMPAIGN_PUBLICATION_COUNTS')
    job_ids = {job['id'] for job in jobs}
    for table in ('job_events', 'outbox', 'job_capacity', 'reservations', 'journals', 'inference_attempts', 'execution_leases', 'runtime_purges', 'push_deliveries'):
        need(all(row['job_id'] in job_ids for row in h.new_rows(conn, table, before)), 'NO_FOREIGN_NEW_' + table.upper())
    need(len(new['execution_leases']) == sum(len(value) for value in leases.values()), 'ONLY_ORIGINAL_EXECUTION_LEASES')
    pools = {value['pool_id'] for value in proofs.values()}
    for row in conn.execute('SELECT id,virtual_time FROM resource_pools'):
        if h.digest([row['id']]) in changed['resource_pools']:
            need(row['id'] in pools and h.Decimal(str(row['virtual_time'])) >= h.Decimal(before['pool_virtual_times'][row['id']]),
                 'ONLY_USED_POOL_MONOTONIC_SCHEDULING')
    for row in conn.execute('SELECT * FROM workspace_scheduler'):
        key = h.digest([row['workspace_id'], row['task_queue']])
        if key in changed['workspace_scheduler'] or key in new['workspace_scheduler']:
            need(row['workspace_id'] == 'workspace_alpha' and row['task_queue'] in {'pool:' + value for value in pools}
                 and h.Decimal(str(row['virtual_finish'])) >= h.Decimal(before['scheduler_virtual_times'].get(key, '0')),
                 'ONLY_ORIGINAL_WORKSPACE_USED_POOL_SCHEDULING')
    need(not changed['model_preparation_device'], 'NO_MODEL_PREPARATION_SWITCH')
    need(all(row['user_id'] == 'user_alice' for row in h.new_rows(conn, 'sessions', before)), 'ONLY_ALICE_SESSIONS')
    actions = h.new_rows(conn, 'audit', before)
    need(Counter(row['action'] for row in actions) == {'session.created': 4, 'job.admitted': 3}
         and all(row['user_id'] == 'user_alice' and row['workspace_id'] in (None, 'workspace_alpha') for row in actions), 'ONLY_EXPECTED_SESSION_AND_JOB_AUDIT')
    led = ledger(conn, h, jobs, before)
    need(led['charged_credits'] == 470 and led['available_after'] == before['wallet']['available'] - 470 and led['new_journals'] == 6,
         'EXACT_470_ORDINARY_CREDITS_AND_BASELINE_WALLET_DELTA')
    counts = h.counts(conn)
    need(counts == {**before['counts'], 'jobs': before['counts']['jobs'] + 3,
         'quotes': before['counts']['quotes'] + 4, 'journals': before['counts']['journals'] + 6,
         'postings': before['counts']['postings'] + led['new_postings']}, 'EXACT_COUNTS_AND_NO_FIAT_CHANGE')
    need(len(new['postings']) == led['new_postings'] and len(new['reservations']) == led['reservations'], 'LEDGER_ROW_COUNT_MATCH')
    current_deployment, deployment_sha = h.document(ROOT / '.data/two-a100/applied.json')
    need(deployment_sha == before['deployment_sha256'], 'CONTROLLER_DEPLOYMENT_UNCHANGED')
    bookend_observations = {}
    bookends = deployment_bookend(current_deployment, h, before['deployment_bookend'], bookend_observations)
    need({key: {field: value for field, value in row.items() if field != 'configuration_sha256'}
          for key, row in bookends.items()} ==
         {key: {field: value for field, value in row.items() if field != 'configuration_sha256'}
          for key, row in before['deployment_bookend'].items()},
         'EXACT_CANONICAL_GPU_CONTAINER_IDS_IMAGES_PIDS_EPOCHS_RESTARTS')
    overlap = {}
    for wave in (2,):
        overlap[str(wave)] = sum(max(0.0, (min(left['effective_end_at'], right['effective_end_at']) - max(left['claimed_at'], right['claimed_at'])).total_seconds())
            for left in leases[f'wave{wave}-text'] for right in leases[f'wave{wave}-video'])
    need(overlap['2'] > 0, 'ONE_COMPLETED_CROSS_DEVICE_LOGICAL_ALLOCATION_OVERLAP')
    return {'schema_version': 'concurrent-native-main-combined-verification-v2', 'passed': True,
        'baseline_sha256': baseline_sha, 'browser_evidence': evidence, 'counts': counts, 'wallet': h.wallet(conn),
        'checks': h.quiet(conn), 'jobs': proofs, 'ledger': led, 'source_head': args.expected_head,
        'original_partial_campaign_preserved': True, 'original_refused_text_job_replayed': False,
        'original_unused_quote_id_sha256': sha(unused['id'].encode()),
        'original_unused_quote_content_erased_after_expiry': payload.get('content_removed') is True,
        'original_harness_failure_is_not_a_model_failure': True,
        'deployment_bookend_observed': bookends, 'deployment_bookend_comparison': bookend_observations,
        'all_original_stable_row_hashes_preserved': True, 'new_rows_by_table': {key: len(value) for key, value in new.items() if value},
        'changed_original_rows_by_table': {key: len(value) for key, value in changed.items() if value},
        'logical_cross_device_lease_overlap_seconds': overlap, 'simultaneous_kernels_verified': False,
        'full_request_gpu_time': None, 'actual_fiat_cost': None, 'human_quality_qualified': False,
        'schema_migrations': before['schema_migrations'], 'http_readiness': readiness(),
        'service_epochs': processes(env), 'database_writes': 0, 'model_or_post_calls': 0}


def configure_paths(args):
    global ROOT, HERE, RUNTIME, EXPECTED_RUNTIME_SHA, IDENTITY
    ROOT, HERE, RUNTIME = Path(args.root), Path(args.evidence_root), Path(args.runtime)
    need(ROOT.is_absolute() and ROOT.resolve() == ROOT and HERE.is_absolute() and HERE.resolve() == HERE
         and HERE.is_relative_to(ROOT / '.data') and RUNTIME.is_absolute() and RUNTIME.resolve() == RUNTIME
         and RUNTIME.is_relative_to(ROOT / '.data'), 'EXPLICIT_SCOPED_PROJECT_AND_RUNTIME')
    need(type(args.system_identifier) is str and args.system_identifier.isdigit()
         and 1 <= len(args.system_identifier) <= 30, 'EXPLICIT_DATABASE_SYSTEM_IDENTIFIER')
    EXPECTED_RUNTIME_SHA = args.runtime_sha256
    IDENTITY = {'database': 'tulshe', 'owner': 'tulshe', 'system_identifier': args.system_identifier}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('verify',), required=True)
    parser.add_argument('--source-sha256', required=True)
    parser.add_argument('--execute-readonly', required=True)
    parser.add_argument('--expected-head', required=True)
    parser.add_argument('--runtime-sha256', required=True)
    for key in ('root', 'evidence-root', 'runtime', 'system-identifier'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--expected-available', type=int)
    parser.add_argument('--output', type=Path, required=True)
    for name in ('baseline', 'baseline-sha256', 'browser-output', 'plan', 'plan-sha256', 'harness', 'harness-sha256',
                 'original-output', 'original-plan', 'original-plan-sha256', 'original-harness',
                 'original-harness-sha256', 'original-guard-code', 'original-raw-sha256',
                 'original-report-sha256', 'original-journal-sha256'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    configure_paths(args)
    os.umask(0o077)
    need(args.execute_readonly == ('MAIN_SQL_BASELINE_ONLY' if args.mode == 'capture' else 'MAIN_SQL_VERIFY_ONLY'), 'EXPLICIT_ROOT_READONLY_MODE')
    need(sha(Path(__file__).read_bytes()) == args.source_sha256, 'EXACT_REVIEWED_VERIFIER')
    need(type(args.runtime_sha256) is str and len(args.runtime_sha256) == 64 and all(c in '0123456789abcdef' for c in args.runtime_sha256), 'EXPLICIT_CURRENT_RUNTIME_PIN')
    h = helper()
    source = h.current_source(args.expected_head)
    h.document(RUNTIME, args.runtime_sha256)
    if args.mode == 'verify':
        need(all(getattr(args, name.replace('-', '_')) for name in ('baseline', 'baseline-sha256', 'browser-output', 'plan', 'plan-sha256', 'harness', 'harness-sha256')), 'ALL_ORIGINAL_CAMPAIGN_INPUTS')
    conn = None
    try:
        conn, env = h.connect(RUNTIME)
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            result = capture(conn, env, h, args, source) if args.mode == 'capture' else verify(conn, env, h, args, source)
        if args.mode == 'capture':
            result['clock_id'] = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            result['baseline_closed_monotonic'] = time.monotonic()
        need(h.current_source(args.expected_head) == source and sha(h.file_bytes(RUNTIME)) == args.runtime_sha256, 'SOURCE_OR_RUNTIME_CHANGED')
        result['verifier_sha256'] = args.source_sha256
        result['helper_sha256'] = HELPER_SHA
        result['written_at'] = datetime.now(timezone.utc).isoformat()
        h.write_new(args.output, result)
        print(json.dumps({'mode': args.mode, 'passed': True, 'output_sha256': sha(h.file_bytes(args.output)),
                          'database_writes': 0, 'model_or_post_calls': 0}, sort_keys=True))
    finally:
        if conn:
            conn.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'passed': False, 'error_code': str(error) if isinstance(error, Refused) else type(error).__name__,
                          'database_writes': 0, 'model_or_post_calls': 0, 'original_evidence_preserved': True}), flush=True)
        raise SystemExit(2)
