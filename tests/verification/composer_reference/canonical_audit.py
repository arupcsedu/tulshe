#!/usr/bin/env python3
"""Independently audit two acknowledged main-web canaries without admitting work.

SQL runs inside a read-only repeatable-read transaction. The only other actions
are local Docker GET inspection, reading retained receipts, local decryption of
these synthetic sources and isolated CPU-broker decoding. No application API,
model generation, retry, grant, preparation, migration or service change exists.
Raw rows and plaintext stay in a new private output directory. report.json is a
sanitized result; it deliberately makes no claim about visual/identity quality.
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

MAX_JSON = 16 * 1024 * 1024
VIDEO = {'capability': 'video-ltx25', 'route': 'native-story-video',
         'release': 'ltx25-formats-49b093a3-v2', 'target': 'ltx25-story', 'device': 4}
IMAGE = {'capability': 'image-flux-klein-edit', 'route': 'native-diffusers-image',
         'release': 'flux2-klein-e7b7dc27-d037-reference-v1', 'device': 0}


def require(value, label):
    if not value:
        raise ValueError(label)


def utc(): return datetime.now(timezone.utc).isoformat()
def sha(raw): return hashlib.sha256(raw).hexdigest()
def packed(value): return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
def digest(value): return sha(packed(value))


def canonical(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path, 'canonical_absolute_path_required')
    return path


def private_directory(path):
    path = canonical(path)
    row = path.lstat()
    require(stat.S_ISDIR(row.st_mode) and row.st_uid == os.getuid() and not row.st_mode & 0o077,
            'private_owned_directory_required')
    return path


def json_pairs(rows):
    result = {}
    for key, value in rows:
        require(key not in result, 'duplicate_json_key')
        result[key] = value
    return result


class Evidence:
    def __init__(self):
        self.files = {}
        self.absent = set()

    def read(self, path, maximum=MAX_JSON, *, private=True):
        path = canonical(path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                    and before.st_nlink == 1 and 0 < before.st_size <= maximum,
                    'owned_bounded_regular_file_required')
            require(not before.st_mode & 0o002, 'evidence_world_writable')
            if private and before.st_mode & 0o077:
                # Native receipts can be mode0644 under their mode0700 cell.
                require(any(parent.is_dir() and parent.stat().st_uid == os.getuid()
                            and not parent.stat().st_mode & 0o077 for parent in path.parents),
                        'private_evidence_boundary_required')
            raw = stream.read(maximum + 1)
            after, linked = os.fstat(stream.fileno()), path.lstat()
            seal = lambda row: (row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns)
            require(len(raw) == before.st_size and seal(before) == seal(after) == seal(linked), 'evidence_changed_while_reading')
        current = {'sha256': sha(raw), 'size_bytes': len(raw), 'maximum': maximum, 'private': private}
        require(str(path) not in self.files or self.files[str(path)] == current, 'frozen_evidence_changed')
        self.files[str(path)] = current
        return raw

    def json(self, path, maximum=MAX_JSON, *, private=True):
        return json.loads(self.read(path, maximum, private=private), object_pairs_hook=json_pairs,
                          parse_constant=lambda _value: (_ for _ in ()).throw(ValueError('nonfinite_json')))

    def require_absent(self, path):
        path = canonical(path)
        require(not path.exists() and not path.is_symlink(), 'private_payload_not_purged')
        self.absent.add(path)

    def recheck(self):
        for path, record in list(self.files.items()):
            self.read(Path(path), record['maximum'], private=record['private'])
        for path in self.absent:
            self.require_absent(path)


class ReadOnly:
    def __init__(self, connection): self.connection = connection

    def all(self, query, parameters=()):
        require(type(query) is str and query.lstrip().upper().startswith('SELECT ')
                and ';' not in query and not re.search(r'\bFOR\s+(UPDATE|SHARE)\b', query, re.I),
                'read_only_select_required')
        return self.connection.execute(query, parameters).fetchall()

    def one(self, query, parameters=()):
        rows = self.all(query, parameters)
        require(len(rows) == 1, 'canonical_row_count_changed')
        return rows[0]


def database_route(root, settings, evidence):
    if 'DATABASE_URL' in settings:
        require(type(settings['DATABASE_URL']) is str and settings['DATABASE_URL'], 'invalid_private_database_override')
        return settings['DATABASE_URL']
    source = evidence.read(root / 'services/api/config.py', private=False)
    tree = ast.parse(source)
    matches = [node.value for node in tree.body if isinstance(node, ast.Assign)
               and any(isinstance(target, ast.Name) and target.id == 'DATABASE_URL' for target in node.targets)]
    require(len(matches) == 1, 'database_default_ambiguous')
    call = matches[0]
    require(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name) and call.func.value.id == 'os' and call.func.attr == 'getenv'
            and len(call.args) == 2 and not call.keywords and isinstance(call.args[0], ast.Constant)
            and call.args[0].value == 'DATABASE_URL' and isinstance(call.args[1], ast.Constant)
            and type(call.args[1].value) is str, 'database_default_source_changed')
    return call.args[1].value


def browser_boundary(state, mode):
    """Distinguish one blocked local request from an upstream submission.

    The retained client-aborted plan is never erased or called successful.
    A continuation is accepted only with its separate mutation ledger and the
    historical SQL/source/turn proof checked by resume_audit below.
    """
    counts = state.get('browser_mutations', {})
    resuming = state.get('unsubmitted_resume_intent') is True
    initial = {'login', 'chat', 'upload', 'part-url', 'part-put', 'complete', 'copy', 'turn', 'plan'}
    if resuming:
        require(mode == 'video-run' and state.get('blocked_request') == 'video plan binding differs'
                and not state.get('resume_blocked_request') and state.get('original_turn_replayed') is True,
                'original_client_abort_continuation_boundary_changed')
        require(set(counts) == initial and all(value == 1 for value in counts.values()),
                'original_aborted_request_ledger_changed')
        effective = state.get('resume_browser_mutations', {})
        names = {'login', 'open', 'turn', 'plan', 'approval', 'quote', 'job'}
    else:
        require(not state.get('blocked_request') and not state.get('resume_blocked_request'), 'browser_boundary_violation')
        effective = counts
        names = {'login', 'chat', 'upload', 'part-url', 'part-put', 'complete', 'copy', 'turn', 'quote', 'job'}
        if mode == 'video-run': names |= {'plan', 'approval'}
    require(all(effective.get(name) == 1 for name in names)
            and effective.get('preparation', 0) == (1 if state.get('initial_can_prepare') else 0)
            and set(effective) <= names | {'preparation'}, 'original_mutations_repeated')
    require(set(state.get('observation_mutations', {})) <= {'login', 'open'}, 'unexpected_observation_mutations')
    return resuming


def retained_resume(path, state, evidence):
    """Read the operator's historical zero-admission attestation and old state."""
    if state.get('unsubmitted_resume_intent') is not True:
        return None
    attestation_path = path.parent / 'unsubmitted-attestation.json'
    attestation = evidence.json(attestation_path)
    require(evidence.files[str(attestation_path)]['sha256'] == state['resume_attestation_sha256'], 'resume_attestation_changed')
    snapshots = list(path.parent.glob('observations/*/original-state-before-unsubmitted-resume.json'))
    require(len(snapshots) == 1, 'single_retained_pre_resume_state_required')
    original = evidence.json(snapshots[0])
    require(evidence.files[str(snapshots[0])]['sha256'] == attestation['state_sha256'], 'original_aborted_state_changed')
    require(original.get('blocked_request') == 'video plan binding differs'
            and not any(original.get(key) for key in ('plan_id', 'quote_id', 'job_id', 'generation_intent', 'unsubmitted_resume_intent'))
            and not any(original.get('receipts', {}).get(key) for key in ('plan', 'quote', 'job')),
            'original_client_abort_had_upstream_receipt')
    preserved = ('account', 'mode', 'stamp', 'chat_id', 'project_id', 'asset_id', 'copy_id', 'fixture_sha256', 'fixture_size',
                 'expected_release', 'expected_image', 'expected_checkpoint', 'expected_adapter', 'browser_mutations',
                 'mutation_intent_at', 'max_total_credits', 'max_video_credits', 'max_planning_credits', 'generation_retries')
    require(all(original.get(key) == state.get(key) for key in preserved), 'original_unsubmitted_intent_changed')
    original_turn = original['receipts']['turn']['turn']
    bindings = {'schema_version': 'composer-reference-unsubmitted-attestation-v1',
                'chat_id': state['chat_id'], 'project_id': state['project_id'], 'turn_id': original_turn['id'],
                'workspace_id': 'workspace_beta' if state['account'] == 'bob' else 'workspace_alpha',
                'user_id': 'user_' + state['account'], 'source_asset_id': state['asset_id'], 'copy_asset_id': state['copy_id'],
                'source_sha256': state['fixture_sha256'], 'plan_count': 0, 'job_count': 0, 'quote_count': 0}
    require(all(attestation.get(key) == value for key, value in bindings.items())
            and state['receipts']['turn']['turn']['id'] == original_turn['id'] and original_turn.get('job_id') is None,
            'original_turn_or_zero_admission_attestation_changed')
    observed = datetime.fromisoformat(attestation['observed_at'].replace('Z', '+00:00'))
    resumed = datetime.fromisoformat(state['unsubmitted_resume_at'].replace('Z', '+00:00'))
    require(observed.tzinfo is not None and resumed.tzinfo is not None and 0 <= (resumed - observed).total_seconds() <= 1800,
            'resume_not_bound_to_recent_zero_admission_proof')
    return attestation


def resume_audit(db, state, job, evidence, state_path):
    attestation = retained_resume(state_path, state, evidence)
    if attestation is None: return {'original_client_abort_retained': False}
    scope = (job['workspace_id'], job['user_id'], job['project_id'])
    for table in ('jobs', 'quotes', 'video_prompt_plans'):
        require(db.one('SELECT count(*) count FROM ' + table + ' WHERE workspace_id=%s AND user_id=%s AND project_id=%s AND created_at<=%s',
                       (*scope, attestation['observed_at']))['count'] == 0, 'historical_zero_admission_sql_proof_failed')
    turns = db.all('SELECT * FROM chat_turns WHERE chat_id=%s ORDER BY ordinal', (state['chat_id'],))
    require(len(turns) == 1 and turns[0]['id'] == attestation['turn_id'] and turns[0]['job_id'] == job['id']
            and turns[0]['idempotency_key'] == attestation['turn_idempotency_key'] and turns[0]['ordinal'] == 1
            and turns[0]['created_at'] <= datetime.fromisoformat(attestation['observed_at'].replace('Z', '+00:00')),
            'original_turn_was_not_replayed')
    require(db.one('SELECT count(*) count FROM video_prompt_plans WHERE workspace_id=%s AND user_id=%s AND project_id=%s', scope)['count'] == 1,
            'more_than_one_upstream_plan')
    require(db.one("SELECT count(*) count FROM jobs WHERE workspace_id=%s AND user_id=%s AND project_id=%s AND payload->>'capability_id'=%s",
                   (*scope, VIDEO['capability']))['count'] == 1, 'more_than_one_video_job')
    require(db.one("SELECT count(*) count FROM quotes WHERE workspace_id=%s AND user_id=%s AND project_id=%s AND payload->>'capability_id'=%s",
                   (*scope, VIDEO['capability']))['count'] == 1, 'more_than_one_video_quote')
    return {'original_client_abort_retained': True, 'historical_zero_admissions_verified': True,
            'original_turn_idempotently_replayed': True, 'canonical_video_plan_count': 1, 'canonical_video_job_count': 1,
            'canonical_video_quote_count': 1, 'generation_retries': 0}


def validate_state(path, state, root, mode):
    require(path.parent.parent == root / '.data/composer-reference-main-canary'
            and path.name == 'state.json' and path.parent.name == state.get('stamp')
            and re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[a-f0-9]{6}', path.parent.name), 'retained_main_canary_path_required')
    private_directory(path.parent)
    require(state.get('schema_version') == 'composer-reference-main-canary-v1' and state.get('mode') == mode
            and state.get('account') in {'alice', 'bob'}, 'original_case_identity_changed')
    require(state.get('browser_passed') is True and state.get('download_sha256_verified') is True
            and state.get('mutation_intent') is True and state.get('generation_intent') is True
            and state.get('generation_retries') == 0 and state.get('no_credit_grants') is True
            and state.get('quote_verified') is True,
            'completed_acknowledged_original_canary_required')
    for key in ('job_id', 'quote_id', 'chat_id', 'project_id', 'asset_id', 'copy_id'):
        require(type(state.get(key)) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', state[key]), 'invalid_canary_identity')
    browser_boundary(state, mode)
    if mode == 'video-run':
        require(state.get('normal_speed_full_playback') is True and state.get('circle_completed_100') is True
                and state.get('native_30_second_inference_exercised') is True and state.get('approval_verified') is True,
                'completed_30_second_browser_video_required')
    require(state.get('price_credits') == (225 if mode == 'video-run' else state.get('capability', {}).get('price_credits'))
            and type(state['price_credits']) is int and 0 < state['price_credits'] <= (225 if mode == 'video-run' else 150),
            'canary_price_budget_changed')
    require(state['max_total_credits'] == (345 if mode == 'video-run' else 150), 'original_maximum_budget_changed')


def ledger_audit(db, job):
    journals = db.all('SELECT * FROM journals WHERE job_id=%s ORDER BY created_at,id', (job['id'],))
    require(len(journals) == 2 and {row['kind'] for row in journals} == {'reserve', 'settle'}
            and {row['operation_id'] for row in journals} == {'reserve:' + job['id'], 'settle:' + job['id']},
            'one_reserve_and_settle_required')
    totals = {'available': 0, 'held': 0, 'spent': 0}
    for journal in journals:
        require(journal['workspace_id'] == job['workspace_id'], 'journal_scope_changed')
        postings = db.all('SELECT lot_id,account,credits FROM postings WHERE journal_id=%s', (journal['id'],))
        require(len(postings) >= 2 and sum(row['credits'] for row in postings) == 0, 'unbalanced_job_journal')
        require(all(row['account'] in totals for row in postings), 'unexpected_posting_account')
        for row in postings: totals[row['account']] += row['credits']
        require(sum(row['credits'] for row in postings if row['account'] == 'held')
                == (job['max_credits'] if journal['kind'] == 'reserve' else -job['max_credits']), 'reservation_postings_changed')
    require(totals == {'available': -job['charged_credits'], 'held': 0, 'spent': job['charged_credits']}, 'job_settlement_totals_changed')
    require(db.one('SELECT coalesce(sum(credits),0) total FROM reservations WHERE job_id=%s', (job['id'],))['total']
            == job['max_credits'], 'reservation_total_changed')
    return {'reserve_count': 1, 'settlement_count': 1, 'balanced': True, 'held_posting_sum': 0}


def lease_audit(db, job, device):
    rows = db.all('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal', (job['id'],))
    require(len(rows) == 1, 'single_execution_lease_required')
    row = rows[0]
    require(row['claim_ordinal'] == 1 and row['physical_device'] == device and row['gpu_policy_profile'] == 'two-a100'
            and row['placement_status'] == 'known' and row['closed_at'] is not None and row['effective_end_at'] is not None
            and row['close_reason'] == 'completed' and not row['clock_anomaly'], 'closed_two_a100_lease_required')
    require(row['workspace_id'] == job['workspace_id'] and all(row[key] == job['payload'][key]
            for key in ('route', 'capability_id', 'model_id', 'release_id')), 'lease_binding_changed')
    outbox = db.one('SELECT attempts,done,lease_token FROM outbox WHERE job_id=%s', (job['id'],))
    require(outbox['attempts'] == 1 and outbox['done'] is True and outbox['lease_token'] is None, 'single_closed_outbox_claim_required')
    capacity = db.one('SELECT pool_id,released_at FROM job_capacity WHERE job_id=%s', (job['id'],))
    require(capacity['pool_id'] == row['pool_id'] and capacity['released_at'] is not None, 'capacity_not_released')
    return row


def isolated_decode(path, manifest, *, video=False):
    from services.asset_processing import client
    raw = path.read_bytes()
    require(sha(raw) == manifest['sha256'] and len(raw) == manifest['size_bytes'], 'artifact_bytes_manifest_mismatch')
    if not video:
        value = client.validate_content({'mime_type': manifest['mime_type'], 'size_bytes': len(raw), 'checksum': sha(raw)}, path)
        require(value.get('full_decode') is True and value.get('width') == manifest['width']
                and value.get('height') == manifest['height'], 'independent_image_full_decode_changed')
        return {'passed': True, 'width': value['width'], 'height': value['height'], 'sha256': sha(raw),
                'size_bytes': len(raw), 'sandbox': value.get('_sandbox', {}), 'full_decode': True}
    value = client.probe(path, count_frames=True, timeout=180, max_duration_seconds=30.08,
                         max_width=854, max_height=480, max_tracks=2, max_frame_rate=24, max_frames=720)
    require(value.get('_sandbox', {}).get('full_decode') is True, 'independent_video_full_decode_missing')
    videos = [row for row in value['streams'] if row['codec_type'] == 'video']
    audios = [row for row in value['streams'] if row['codec_type'] == 'audio']
    require(len(videos) == len(audios) == 1 and len(value['streams']) == 2, 'ltx_audio_video_track_policy_changed')
    row = videos[0]
    num, den = map(int, row['avg_frame_rate'].split('/'))
    duration = float(row['duration'])
    require(row['codec_name'] == 'h264' and (row['width'], row['height']) == (854, 480)
            and int(row['nb_read_frames']) == 720 and den > 0 and abs(num / den - 24) < .001
            and math.isfinite(duration) and round(duration * 1000) == 30000
            and audios[0]['codec_name'] == 'aac' and abs(float(audios[0]['duration']) - 30) <= .08,
            'completed_30_second_video_decode_changed')
    return {'passed': True, 'width': 854, 'height': 480, 'duration_ms': 30000, 'frames': 720, 'frame_rate': 24,
            'sha256': sha(raw), 'size_bytes': len(raw), 'full_decode': True, 'sandbox': value['_sandbox']}


def materialize(root, folder, row, settings, evidence, name):
    """Read existing local objects only; never fetch/cache remote objects."""
    require(row['metadata'].get('storage_backend', 'local') == 'local', 'local_retained_object_required')
    source = canonical(root / '.data/objects' / row['object_key'])
    require(source.is_relative_to(root / '.data/objects'), 'object_outside_main_store')
    raw = evidence.read(source, maximum=128 * 1024 * 1024)
    encryption = row['metadata'].get('encryption')
    target = folder / name
    require(not target.exists(), 'fresh_plaintext_audit_artifact_required')
    if encryption:
        require(settings.get('TULSHE_CRYPTO_BACKEND', 'local') == 'local', 'local_decryption_only')
        ring = canonical(Path(settings['TULSHE_CRYPTO_KEYRING_FILE']))
        evidence.read(ring, maximum=1024 * 1024)
        require(len(raw) == encryption['ciphertext_size'] and sha(raw) == encryption['ciphertext_sha256'], 'ciphertext_changed')
        from services.api import crypto
        crypto.decrypt_file(source, target, context='artifact:' + row['workspace_id'] + ':' + row['id'],
                            keyring=crypto.Keyring(ring), max_bytes=row['size_bytes'])
    else:
        target.write_bytes(raw)
    target.chmod(0o600)
    clear = evidence.read(target, maximum=64 * 1024 * 1024)
    require(len(clear) == row['size_bytes'] and sha(clear) == row['checksum'], 'canonical_plaintext_integrity_failed')
    return target, clear


def source_audit(db, root, folder, state, settings, evidence, mode):
    original = db.one('SELECT * FROM assets WHERE id=%s', (state['asset_id'],))
    copy = db.one('SELECT * FROM assets WHERE id=%s', (state['copy_id'],))
    workspace = 'workspace_' + ('beta' if state['account'] == 'bob' else 'alpha')
    for row in (original, copy):
        require(row['workspace_id'] == workspace and row['project_id'] == state['project_id'] and row['status'] == 'ready',
                'source_scope_or_safety_state_changed')
    fixture = canonical(Path(state['input_fixture']))
    require(fixture.parent == root / '.data/composer-reference-main-canary' / state['stamp'] and fixture.name == 'synthetic-oriented-geometric-reference.jpg', 'original_fixture_path_changed')
    fixture_raw = evidence.read(fixture, maximum=5 * 1024 * 1024)
    require(sha(fixture_raw) == state['fixture_sha256'] == original['checksum']
            and len(fixture_raw) == state['fixture_size'] == original['size_bytes'] and original['mime_type'] == 'image/jpeg',
            'original_uploaded_bytes_changed')
    _, original_raw = materialize(root, folder, original, settings, evidence, mode + '-original.jpg')
    require(original_raw == fixture_raw, 'canonical_original_differs_from_upload')
    manifest = copy['metadata'].get('manifest', {})
    expected_policy = ('image' if mode == 'image-run' else 'video') + '-reference-copy-v1'
    lineage = {'asset_id': original['id'], 'workspace_id': workspace, 'project_id': state['project_id'],
               'sha256': original['checksum'], 'mime_type': original['mime_type'], 'size_bytes': original['size_bytes']}
    require(manifest == {'purpose': expected_policy, 'policy_version': expected_policy, 'source_assets': [lineage],
                         'original_sources_unchanged': True, 'no_crop': mode != 'image-run'}, 'copy_lineage_or_policy_changed')
    public = state['normalized_copy']
    require(copy['checksum'] == public['sha256'] and copy['size_bytes'] == public['size_bytes'] and copy['mime_type'] == 'image/png'
            and copy['expires_at'] <= original['expires_at'], 'frozen_copy_integrity_or_expiry_changed')
    require(db.one("SELECT count(*) count FROM assets WHERE workspace_id=%s AND project_id=%s "
                   "AND metadata->'manifest'->>'purpose'=%s AND metadata->'manifest'->'source_assets' @> %s::jsonb",
                   (workspace, state['project_id'], expected_policy, json.dumps([{'asset_id': original['id'], 'sha256': original['checksum']}]))
                   )['count'] == 1, 'duplicate_normalized_reference_copy')
    width, height = copy['metadata']['width'], copy['metadata']['height']
    require(width == public['technical']['width'] and height == public['technical']['height']
            and 32 <= height < width <= (1024 if mode == 'image-run' else 2048)
            and (mode != 'image-run' or width % 32 == height % 32 == 0), 'copy_geometry_changed')
    path, raw = materialize(root, folder, copy, settings, evidence, mode + '-reference.png')
    decode = isolated_decode(path, {'sha256': copy['checksum'], 'size_bytes': copy['size_bytes'],
                                  'mime_type': copy['mime_type'], 'width': width, 'height': height})
    return original, copy, raw, {'original_upload_unchanged': True, 'original_sha256': original['checksum'],
                                'copy_sha256': copy['checksum'], 'width': width, 'height': height,
                                'duplicate_copy_count': 0, 'full_cpu_decode': decode}


def docker_get(ident):
    require(type(ident) is str and re.fullmatch('[a-f0-9]{64}', ident), 'immutable_container_id_required')
    result = subprocess.run(['docker', 'inspect', ident], capture_output=True, text=True, check=True, timeout=10)
    require(len(result.stdout) <= 1024 * 1024, 'container_inspection_oversized')
    rows = json.loads(result.stdout)
    require(len(rows) == 1 and rows[0]['Id'] == ident, 'container_identity_changed')
    return rows[0]


def device_request(inspected, device):
    requests = inspected.get('HostConfig', {}).get('DeviceRequests', [])
    require(type(requests) is list and len(requests) == 1 and requests[0].get('Driver') == 'nvidia'
            and requests[0].get('Count') == 0 and requests[0].get('DeviceIDs') == [str(device)]
            and requests[0].get('Capabilities') == [['gpu']], 'exact_physical_gpu_request_required')


def image_receipt(root, registry, job, quote, raw, state, evidence):
    profile = registry['cells']['image-reference']
    require(profile['assigned_device'] == 0 and profile['image'] == state['expected_image'], 'image_cell_pin_or_device_changed')
    inspected = docker_get(profile['id'])
    require(inspected['Image'] == state['expected_image'], 'image_container_image_changed')
    device_request(inspected, 0)
    command = inspected['Config']['Cmd']
    require(command[:2] == ['-m', 'services.workers.image.server'] and command.count('--root') == 1, 'image_native_command_changed')
    native_root = Path(command[command.index('--root') + 1])
    mounts = [row for row in inspected['Mounts'] if native_root.is_relative_to(Path(row['Destination']))]
    require(len(mounts) == 1 and mounts[0]['RW'] is True, 'image_runtime_mount_ambiguous')
    local = canonical(Path(mounts[0]['Source']) / native_root.relative_to(mounts[0]['Destination'])) / job['id']
    require(local.is_relative_to(root / '.data'), 'image_receipt_outside_main_private_data')
    receipt = evidence.json(local / 'state.json')
    from services.workers.image.validation import settings as image_settings
    from services.workers.image.registry import MODELS
    body = {'schema_version': '2.0.0', 'request_id': job['id'], 'job_id': job['id'], 'workspace_id': job['workspace_id'],
            'model_id': quote['model_id'], 'release_id': quote['release_id'], 'prompt': quote['input']['prompt'],
            'parameters': image_settings(quote['parameters'], MODELS['image-flux-klein-edit']),
            'checkpoint_digest': quote['checkpoint_digest'], 'runtime_image_digest': quote['runtime_image_digest'],
            'capability_id': IMAGE['capability'], 'conditioning_refs': quote['conditioning_refs'],
            'conditioning_adapter_digest': quote['conditioning_adapter_digest'], 'reference_base64': base64.b64encode(raw).decode('ascii')}
    require(receipt['body_hash'] == sha(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()), 'native_image_request_body_hash_changed')
    for name in ('image.png',): evidence.require_absent(local / name)
    require(not list(local.glob('image-reference-*')), 'native_reference_plaintext_not_purged')
    return receipt, local / 'state.json'


def story_receipt(root, registry, runtime, job, quote, raw, state, evidence):
    target = runtime['targets']['ltx25-story']
    require(all(target[key] == quote[key] for key in ('runtime_image_digest', 'checkpoint_digest', 'adapter_digest')),
            'story_runtime_pins_changed')
    profile = registry['cells']['story-ltx']
    require(profile['assigned_device'] == 4 and profile['image'] == state['expected_image'], 'story_cell_pin_or_device_changed')
    inspected = docker_get(profile['id'])
    require(inspected['Image'] == state['expected_image'], 'story_container_image_changed')
    device_request(inspected, 4)
    cell = canonical(Path(target['token_file']).parent / 'cell')
    require(cell.is_relative_to(root / '.data'), 'story_receipt_outside_main_private_data')
    mounts = [row for row in inspected['Mounts'] if row['Destination'] == '/runtime']
    require(len(mounts) == 1 and Path(mounts[0]['Source']) == cell and mounts[0]['RW'] is True,
            'story_receipt_mount_binding_changed')
    command = inspected['Config']['Cmd']
    require(command.count('--root') == 1 and command[command.index('--root') + 1] == '/runtime', 'story_runtime_root_changed')
    path = cell / 'attempts' / (sha(job['id'].encode()) + '.json')
    receipt = evidence.json(path)
    from services.workers.media.native import story_video_spec as spec
    require(spec.source_digest() == quote['adapter_digest'], 'story_source_closure_changed')
    body = {'schema_version': '1.0.0', 'request_id': job['id'], 'workspace_id': job['workspace_id'],
            'job_id': job['id'], 'capability_id': VIDEO['capability'], 'target': VIDEO['target'],
            **{key: quote[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest')},
            'prompt': quote['input']['prompt'], 'parameters': quote['parameters'], 'conditioning_refs': quote['conditioning_refs'],
            'assets': {'reference': base64.b64encode(raw).decode('ascii')}, 'master_offset_ms': 0,
            'scene_plan': spec.scene_plan(quote['input']['prompt'], quote['parameters'])}
    require(receipt['body_hash'] == sha(spec.packed(body)), 'native_story_request_body_hash_changed')
    evidence.require_absent(path.with_suffix('.mp4'))
    return receipt, path


def accepted_approval_deadline(plan, job, quote, quote_row):
    """Admission stayed within the original window; readable content can outlive it."""
    payload, authorization = plan['payload'], quote['video_planning']
    approved_at = datetime.fromisoformat(authorization['approved_at'].replace('Z', '+00:00'))
    deadline = datetime.fromisoformat(authorization['expires_at'].replace('Z', '+00:00'))
    proposal = payload.get('proposal')
    require(type(proposal) is dict and proposal.get('proposal_sha256')
            == digest({key:value for key,value in proposal.items() if key != 'proposal_sha256'}),
            'accepted_proposal_content_seal_changed')
    require(approved_at.tzinfo is not None and deadline.tzinfo is not None and plan['expires_at'] == deadline
            and approved_at <= quote_row['created_at'] <= job['created_at'] < deadline
            and authorization['approved_at'] == payload.get('approved_at')
            and authorization['approval_id'] == payload.get('approval_id')
            and authorization['approved_prompt'] == payload.get('approved_prompt')
            and authorization['proposal_sha256'] == proposal.get('proposal_sha256')
            and authorization['grounding_sha256'] == proposal.get('grounding_sha256'),
            'original_approval_deadline_or_seals_changed')


def planner_audit(db, state, job, quote, quote_row):
    plan = db.one('SELECT * FROM video_prompt_plans WHERE id=%s', (state['plan_id'],))
    payload = plan['payload']
    accepted_approval_deadline(plan, job, quote, quote_row)
    require(plan['request_hash'] == state['receipts']['ready_plan']['draft_sha256'], 'original_plan_draft_hash_changed')
    require(plan['workspace_id'] == job['workspace_id'] and plan['user_id'] == job['user_id']
            and plan['project_id'] == job['project_id'] and plan['quote_id'] == job['quote_id'] and plan['state'] == 'approved'
            and quote['video_planning']['id'] == plan['id'] and quote['input']['prompt'] == payload['approved_prompt'], 'approved_scene_plan_binding_changed')
    require(payload['proposal']['context']['kind'] == 'creative' and payload['proposal']['sources'] == []
            and payload['proposal']['verified_facts'] == [] and payload['grounding']['sources'] == []
            and payload['grounding']['facts'] == [] and quote['video_planning']['source_urls'] == [], 'unexpected_external_planner_sources')
    require(payload['request']['prompt'] == state['receipts']['ready_plan']['original_prompt']
            and sha(payload['request']['prompt'].encode()) == state['prompt_sha256'], 'original_scene_prompt_changed')
    stages = db.all('SELECT s.stage,j.* FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s ORDER BY s.created_at,s.stage', (plan['id'],))
    require(0 < len(stages) <= 6 and len({row['id'] for row in stages}) == len(stages), 'planner_stage_budget_changed')
    charged = 0
    for row in stages:
        require(row['workspace_id'] == job['workspace_id'] and row['project_id'] == job['project_id']
                and row['state'] == 'completed' and row['charge_state'] == 'settled'
                and 0 < row['charged_credits'] <= row['max_credits'] <= 20
                and row['charged_credits'] + row['released_credits'] == row['max_credits'], 'planner_settlement_changed')
        ledger_audit(db, row); lease_audit(db, row, 0)
        require(db.one("SELECT count(*) count FROM inference_attempts WHERE job_id=%s AND state='completed'", (row['id'],))['count'] == 1,
                'planner_native_attempt_count_changed')
        charged += row['charged_credits']
    budget = state['receipts']['settled_plan']['budget']
    require(charged <= 120 and budget['model_calls_used'] == len(stages) and budget['charged_credits'] == charged
            and budget['reserved_credits'] == 0, 'planner_public_sql_budget_mismatch')
    return charged, [row['id'] for row in stages]


def audit_case(db, root, folder, state_path, state, settings, registry, runtime, evidence):
    video = state['mode'] == 'video-run'
    expected = VIDEO if video else IMAGE
    job = db.one('SELECT * FROM jobs WHERE id=%s', (state['job_id'],))
    quote_row = db.one('SELECT * FROM quotes WHERE id=%s', (job['quote_id'],))
    quote = job['payload']
    workspace = 'workspace_' + ('beta' if state['account'] == 'bob' else 'alpha')
    require(job['workspace_id'] == workspace and job['user_id'] == 'user_' + state['account']
            and job['project_id'] == state['project_id'] and job['state'] == 'completed' and job['charge_state'] == 'settled'
            and job['max_credits'] == job['charged_credits'] == state['price_credits'] and job['released_credits'] == 0,
            'canonical_completed_settled_job_required')
    require(quote_row['id'] == state['quote_id'] == quote['id'] and quote_row['payload'] == quote == state['receipts']['quote']
            and all(quote_row[key] == job[key] for key in ('workspace_id', 'user_id', 'project_id'))
            and job['request_hash'] == digest({'quote_id': job['quote_id']}), 'accepted_quote_or_request_hash_changed')
    require(quote['capability_id'] == expected['capability'] and quote['route'] == expected['route']
            and quote['release_id'] == expected['release'] == state['expected_release']
            and quote['runtime_image_digest'] == state['expected_image'] and quote['checkpoint_digest'] == state['expected_checkpoint']
            and quote['adapter_digest' if video else 'conditioning_adapter_digest'] == state['expected_adapter']
            and quote['environment_profile'] == 'gpu-staging', 'accepted_native_pins_changed')
    require(quote['input']['reference_asset_id'] == state['copy_id'] and not quote['input'].get('asset_ids')
            and not quote['input'].get('master_asset_id') and not quote['input'].get('attachment_ids')
            and quote['chat']['chat_id'] == state['chat_id'], 'accepted_reference_or_chat_binding_changed')
    require(db.one('SELECT count(*) count FROM jobs WHERE quote_id=%s', (job['quote_id'],))['count'] == 1, 'duplicate_quote_admission')
    original, copy, raw, source = source_audit(db, root, folder, state, settings, evidence, state['mode'])
    ref = quote['conditioning_refs']['reference']
    require(ref['asset_id'] == copy['id'] and ref['workspace_id'] == workspace and ref['project_id'] == job['project_id']
            and ref['sha256'] == copy['checksum'] and ref['size_bytes'] == copy['size_bytes'] and ref['mime_type'] == 'image/png'
            and ref['expires_at'] == copy['expires_at'].isoformat(), 'frozen_conditioning_reference_changed')
    if not video:
        require(ref['width'] == source['width'] and ref['height'] == source['height'] and set(quote['conditioning_refs']) == {'reference'}, 'image_reference_dimensions_changed')
    else:
        require(all(quote['parameters'][key] == value for key, value in
                    {'duration_seconds': 30, 'resolution': '480p', 'aspect_ratio': '16:9', 'width': 854, 'height': 480}.items())
                and quote['conditioning_refs']['duration_ms'] == 30000 and quote['conditioning_refs']['master_offset_ms'] == 0
                and set(quote['conditioning_refs']) == {'reference', 'duration_ms', 'master_offset_ms'}, 'accepted_30_second_video_geometry_changed')
    resumed = resume_audit(db, state, job, evidence, state_path)
    ledger = ledger_audit(db, job)
    lease = lease_audit(db, job, expected['device'])
    attempts = db.all('SELECT * FROM inference_attempts WHERE job_id=%s', (job['id'],))
    if video:
        require(len(attempts) == 1 and attempts[0]['state'] == 'completed' and attempts[0]['workspace_id'] == workspace
                and attempts[0]['route'] == expected['route'] and attempts[0]['request_hash'] == digest({key: quote[key] for key in
                    ('input_digest', 'conditioning_refs', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest')})
                and sha(attempts[0]['lease_token'].encode()) == lease['lease_token_sha256'], 'durable_story_attempt_changed')
        receipt, receipt_path = story_receipt(root, registry, runtime, job, quote, raw, state, evidence)
        planning, stages = planner_audit(db, state, job, quote, quote_row)
    else:
        # This preserved adapter's durable no-repeat fence is its server receipt,
        # not an invented SQL inference_attempts row. Record the actual count.
        require(len(attempts) == 0, 'image_route_inference_intent_contract_changed')
        from services.workers.image import reference
        require(reference.source_digest() == quote['conditioning_adapter_digest'], 'image_adapter_source_closure_changed')
        receipt, receipt_path = image_receipt(root, registry, job, quote, raw, state, evidence)
        planning, stages = 0, []
    require(receipt['request_id'] == receipt['job_id'] == job['id'] and receipt['workspace_id'] == workspace
            and receipt['state'] == 'completed' and receipt.get('artifact_purged') is True and receipt.get('purge_requested') is True
            and not receipt.get('error'), 'native_receipt_not_completed_and_purged')
    all_ids = [job['id'], *stages]
    purges = db.all('SELECT * FROM runtime_purges WHERE job_id=ANY(%s)', (all_ids,))
    require(any(row['job_id'] == job['id'] for row in purges)
            and all(row['state'] == 'done' and row['last_error_class'] is None for row in purges), 'runtime_purge_incomplete')
    manifests = job['result']['assets']
    require(len(manifests) == 1 and manifests[0] == state['manifest'], 'canonical_browser_manifest_mismatch')
    manifest = manifests[0]
    require(manifest['synthetic'] is False and manifest['qualified'] is False and manifest['capability_id'] == expected['capability']
            and manifest['source_assets'] == ([{'role': 'reference', 'asset_id': copy['id'], 'workspace_id': workspace,
                'mime_type': copy['mime_type'], 'sha256': copy['checksum'], 'size_bytes': copy['size_bytes']}] if video else
                [{'asset_id': copy['id'], 'sha256': copy['checksum'], 'role': 'reference'}]), 'native_source_provenance_changed')
    asset = db.one('SELECT * FROM assets WHERE id=%s', (manifest['asset_id'],))
    require(asset['workspace_id'] == workspace and asset['project_id'] == job['project_id'] and asset['status'] == 'ready'
            and asset['checksum'] == manifest['sha256'] and asset['size_bytes'] == manifest['size_bytes']
            and asset['metadata']['manifest'] == manifest, 'canonical_output_asset_changed')
    download = state_path.parent / ('download.mp4' if video else 'download.png')
    evidence.read(download, maximum=64 * 1024 * 1024)
    decode = isolated_decode(download, manifest, video=video)
    before, after = state['wallet_before'], state['wallet_after']
    sibling_before, sibling_after = state.get('sibling_before', {}), state.get('sibling_after', {})
    require(before['held_credits'] == sibling_before.get('hold', 0)
            and after['held_credits'] == sibling_after.get('hold', 0)
            and before['available_credits'] - after['available_credits'] == job['charged_credits'] + planning
                + sibling_after.get('consumed', 0) - sibling_before.get('consumed', 0), 'browser_wallet_delta_changed')
    start, end = state['mutation_intent_at'], state['finished_at']
    require(db.one("SELECT count(*) count FROM journals WHERE workspace_id=%s AND kind='grant' AND created_at>=%s AND created_at<=%s",
                   (workspace, start, end))['count'] == 0, 'credit_grant_during_case')
    require(db.one('SELECT count(*) count FROM credit_lots WHERE workspace_id=%s AND created_at>=%s AND created_at<=%s',
                   (workspace, start, end))['count'] == 0, 'new_credit_lot_during_case')
    return {'passed': True, 'job_id_sha256': sha(job['id'].encode()), 'state_sha256': evidence.files[str(state_path)]['sha256'],
            'capability_id': expected['capability'], 'canonical_completed_job': True, 'charged_credits': job['charged_credits'],
            'planner_charged_credits': planning, 'planner_stage_count': len(stages), 'continuation': resumed, 'sql_inference_attempt_count': len(attempts),
            'native_server_receipt_count': 1, 'native_request_body_hash_verified': True, 'exact_container_gpu_verified': expected['device'],
            'native_receipt_sha256': evidence.files[str(receipt_path)]['sha256'], 'private_native_payload_purged': True,
            'source': source, 'decode': decode, 'ledger': ledger,
            'closed_lease': {'physical_device': expected['device'], 'count': 1, 'closed': True},
            'wallet_delta_matches_charges': True, 'no_credit_grants': True, 'perceptual_quality_evaluated': False}, {'job': job, 'quote': quote_row,
                'original': original, 'copy': copy, 'output_asset': asset, 'attempts': attempts, 'purges': purges,
                'lease': lease, 'native_receipt': receipt, 'planner_jobs': stages}


def canonical_plan_request(captured):
    """Apply the API's declared defaults to the captured original HTTP body."""
    require(type(captured) is dict, 'captured_plan_request_required')
    if 'body' in captured:
        require(set(captured) <= {'body','captured_at','idempotency_key'} and type(captured['body']) is dict,
                'captured_plan_request_wrapper_changed')
        captured = captured['body']
    allowed = {'prompt','capability_id','parameters','project_id','reference_asset_id','master_asset_id',
               'master_offset_ms','chat_id','chat_turn_id'}
    require(set(captured) <= allowed and isinstance(captured.get('prompt'),str)
            and captured.get('capability_id') in {'video-ltx25','video-wan22'}, 'captured_plan_request_fields_changed')
    # PlanCreate.model_dump(exclude_none=True) supplies these two defaults before
    # video_planning.create seals the request. No source/model/approval is added.
    return {key:value for key,value in {'parameters':{},'master_offset_ms':0,**captured}.items() if value is not None}


def blocked_plan_retention(plan, terminal, captured_request, observed):
    """Bind a retained failed receipt to live or normally erased SQL metadata."""
    payload = plan['payload']
    require(plan['state'] in {'blocked','expired'} and plan['quote_id'] is None and not payload.get('approval_id') and not payload.get('approved_prompt'),
            'original_blocked_plan_was_approved_or_reactivated')
    require(plan['request_hash'] == terminal['draft_sha256'] == digest(canonical_plan_request(captured_request))
            and plan['expires_at'] == datetime.fromisoformat(terminal['expires_at'].replace('Z', '+00:00')),
            'original_failed_request_seal_changed')
    proposal = terminal.get('proposal')
    require(type(proposal) is dict and re.fullmatch('[a-f0-9]{64}', str(proposal.get('proposal_sha256', '')))
            and re.fullmatch('[a-f0-9]{64}', str(proposal.get('grounding_sha256', '')))
            and proposal['proposal_sha256'] == digest({key:value for key,value in proposal.items() if key != 'proposal_sha256'}),
            'retained_failed_proposal_seal_invalid')
    hashes = {key:proposal[key] for key in ('proposal_sha256', 'grounding_sha256')}
    if plan['state'] == 'blocked':
        require(not payload.get('content_removed') and payload.get('proposal') == proposal
                and payload.get('critic') == terminal.get('critic'), 'live_failed_plan_differs_from_frozen_receipt')
        return {'sql_state':'blocked', 'content_removed':False, 'request_hash_verified':True, 'proposal_hashes_verified':True}
    require(plan['state'] == 'expired' and payload.get('content_removed') is True
            and plan['expires_at'] <= datetime.now(timezone.utc) and plan['updated_at'] >= plan['expires_at']
            and plan['updated_at'] >= observed, 'failed_plan_erasure_not_bound_to_original_expiry')
    require(payload.get('retained_hashes') == hashes and payload.get('proposal') is None and payload.get('critic') is None
            and payload.get('request', {}).get('prompt') == '[Expired video draft]', 'erased_failed_plan_hashes_or_redaction_changed')
    return {'sql_state':'expired', 'content_removed':True, 'request_hash_verified':True, 'proposal_hashes_verified':True,
            'ordinary_retention_respected':True}


def compiler_campaign_audit(db, root, state_path, state, image_state, image_result, video_result, evidence):
    """Account for the rejected five-stage plan rather than hiding its costs.

    The compiler correction creates one fresh request revision. This function
    neither approves the blocked plan nor converts it into the successful one.
    """
    variant = state.get('intent_variant')
    if variant is None:
        require(not state.get('prior_blocked_case_state'), 'unrecorded_compiler_revision')
        return None
    require(variant == 'after-compiler-fix-v1' and state.get('prompt_revision') == 'continuous-shot-timing-beats-v2'
            and not state.get('unsubmitted_resume_intent'), 'fresh_compiler_revision_required')
    require(state.get('campaign_credit_cap') == 495 and state.get('campaign_previous_charged_credits') == 120
            and state.get('campaign_maximum_total') == 465 and state['max_total_credits'] == 345,
            'campaign_revision_budget_changed')
    old_path = canonical(Path(state['prior_blocked_case_state']))
    require(old_path != state_path and old_path.name == 'state.json' and old_path.parent.parent == state_path.parent.parent,
            'original_blocked_case_must_be_retained_separately')
    old = evidence.json(old_path)
    require(old.get('mode') == 'video-run' and old.get('plan_id') == state['prior_blocked_plan_id']
            and old.get('account') == state['account'] and old.get('generation_retries') == 0
            and not old.get('browser_passed') and not old.get('generation_intent')
            and not any(old.get(key) for key in ('quote_id', 'job_id'))
            and not any(old.get('receipts', {}).get(key) for key in ('quote', 'job', 'approval')),
            'original_failed_plan_had_video_admission')
    require(old['chat_id'] != state['chat_id'] and old['project_id'] != state['project_id']
            and old['asset_id'] != state['asset_id'] and old['copy_id'] != state['copy_id'], 'new_revision_reused_original_intent_identity')
    require(old.get('unsubmitted_resume_intent') is True and old.get('original_turn_replayed') is True
            and old.get('blocked_request') == 'video plan binding differs' and not old.get('resume_blocked_request'),
            'original_failed_plan_client_history_changed')
    historical = retained_resume(old_path, old, evidence)
    require(historical is not None, 'original_preplan_zero_admission_proof_required')
    old_counts = old['resume_browser_mutations']
    require(set(old_counts) == {'login', 'open', 'turn', 'plan'} and all(value == 1 for value in old_counts.values()),
            'original_failed_plan_requests_repeated')
    attestation_path = canonical(Path(state['compiler_fix_attestation_path']))
    require(attestation_path == old_path.parent / 'compiler-fix-attestation.json', 'compiler_attestation_path_changed')
    attestation = evidence.json(attestation_path)
    require(evidence.files[str(attestation_path)]['sha256'] == state['compiler_fix_attestation_sha256'],
            'compiler_fix_attestation_changed')
    require(attestation.get('original_state_sha256') == evidence.files[str(old_path)]['sha256'],
            'blocked_state_changed_after_compiler_fix_attestation')
    bindings = {'schema_version': 'composer-reference-compiler-fix-attestation-v1',
        'original_plan_id': old['plan_id'], 'original_chat_id': old['chat_id'], 'original_project_id': old['project_id'],
        'user_id': 'user_' + old['account'], 'workspace_id': 'workspace_beta' if old['account'] == 'bob' else 'workspace_alpha',
        'original_plan_state': 'blocked', 'original_planning_calls': 5, 'original_planning_charged_credits': 100,
        'original_planning_reserved_credits': 0, 'original_video_quote_count': 0, 'original_video_job_count': 0,
        'completed_image_job_id': image_state['job_id'], 'completed_image_state': 'completed',
        'completed_image_charged_credits': 20, 'completed_image_held_credits': 0,
        'compiler_fix_commit': state['compiler_fix_commit'], 'compiler_source_sha256': state['compiler_source_sha256'],
        'deployed_compiler_source_sha256': state['compiler_source_sha256'], 'failure_code': 'compiler-introduced-camera-cut',
        'campaign_credit_cap': 495}
    require(all(attestation.get(key) == value for key, value in bindings.items()), 'compiler_fix_attestation_binding_changed')
    observed = datetime.fromisoformat(attestation['observed_at'].replace('Z', '+00:00'))
    new_start = datetime.fromisoformat(state['mutation_intent_at'].replace('Z', '+00:00'))
    require(observed.tzinfo is not None and new_start.tzinfo is not None and 0 <= (new_start - observed).total_seconds() <= 1800,
            'new_request_not_bound_to_recent_compiler_fix_proof')
    terminal_path = old_path.parent / 'terminal-blocked-plan.json'
    terminal = evidence.json(terminal_path)
    require(terminal['id'] == old['plan_id'] and terminal['state'] == 'blocked'
            and terminal['budget']['model_calls_used'] == 5 and terminal['budget']['charged_credits'] == 100
            and terminal['budget']['reserved_credits'] == 0 and not terminal.get('approval_id') and not terminal.get('approved_prompt'),
            'retained_original_terminal_failure_changed')
    commit, expected_source = state['compiler_fix_commit'], state['compiler_source_sha256']
    require(re.fullmatch('[a-f0-9]{40}', commit) and re.fullmatch('[a-f0-9]{64}', expected_source), 'compiler_source_pins_required')
    source_path = 'services/api/video_planning_protocol.py'
    require(sha(evidence.read(root / source_path, maximum=1024 * 1024, private=False)) == expected_source,
            'deployed_compiler_source_changed')
    committed = subprocess.check_output(['git', 'show', commit + ':' + source_path], cwd=root)
    require(sha(committed) == expected_source and subprocess.run(['git', 'merge-base', '--is-ancestor', commit, 'HEAD'], cwd=root).returncode == 0,
            'compiler_fix_not_in_committed_deployed_history')
    old_plan = db.one('SELECT * FROM video_prompt_plans WHERE id=%s', (old['plan_id'],))
    workspace = 'workspace_beta' if old['account'] == 'bob' else 'workspace_alpha'
    scope = (workspace, 'user_' + old['account'], old['project_id'])
    require(old_plan['workspace_id'] == workspace and old_plan['user_id'] == scope[1]
            and old_plan['project_id'] == old['project_id'], 'original_failed_plan_scope_changed')
    retention = blocked_plan_retention(old_plan, terminal, old['receipts']['plan_request'], observed)
    require(db.one("SELECT count(*) count FROM audit WHERE workspace_id=%s AND user_id=%s AND resource_id=%s AND action=%s",
                   (workspace, scope[1], old['plan_id'], 'video_plan.approval_requested'))['count'] == 0,
            'original_failed_plan_received_approval')
    for table in ('jobs', 'quotes', 'video_prompt_plans'):
        require(db.one('SELECT count(*) count FROM ' + table + ' WHERE workspace_id=%s AND user_id=%s AND project_id=%s AND created_at<=%s',
                       (*scope, historical['observed_at']))['count'] == 0, 'failed_case_historical_zero_admissions_changed')
    for table in ('jobs', 'quotes'):
        require(db.one('SELECT count(*) count FROM ' + table + " WHERE workspace_id=%s AND user_id=%s AND project_id=%s AND payload->>'capability_id'=%s",
                       (*scope, VIDEO['capability']))['count'] == 0, 'original_blocked_plan_created_native_video')
    require(db.one('SELECT count(*) count FROM video_prompt_plans WHERE workspace_id=%s AND user_id=%s AND project_id=%s',scope)['count'] == 1,
            'original_blocked_case_has_extra_plans')
    stages = db.all('SELECT s.stage,j.* FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s ORDER BY s.created_at,s.stage',
                    (old['plan_id'],))
    require(len(stages) == 5 and len({row['id'] for row in stages}) == 5, 'original_five_planner_stages_not_retained')
    charged = 0
    for job in stages:
        require(job['workspace_id'] == workspace and job['project_id'] == old['project_id']
                and job['state'] == 'completed' and job['charge_state'] == 'settled'
                and job['max_credits'] == job['charged_credits'] == 20 and job['released_credits'] == 0
                and job['updated_at'] <= observed,
                'original_failed_planner_stage_not_settled')
        ledger_audit(db,job); lease_audit(db,job,0)
        require(db.one("SELECT count(*) count FROM inference_attempts WHERE job_id=%s AND state='completed'",(job['id'],))['count']==1,
                'original_failed_planner_native_attempt_repeated')
        charged += job['charged_credits']
    require(charged == 100 and image_result['charged_credits'] == 20
            and charged + image_result['charged_credits'] == state['campaign_previous_charged_credits'],
            'retained_campaign_previous_charges_changed')
    # The frozen successful image receipt is independently audited above; never
    # count an anonymous allowance/grant as the prior twenty-credit operation.
    require(image_state['job_id'] != state['job_id'], 'campaign_image_job_identity_reused')
    total = charged + image_result['charged_credits'] + video_result['charged_credits'] + video_result['planner_charged_credits']
    require(total <= state['campaign_maximum_total'] <= state['campaign_credit_cap'], 'campaign_actual_charge_cap_exceeded')
    return {'original_failed_plan_retained': True, 'original_failed_plan_id_sha256': sha(old['plan_id'].encode()),
            'original_failed_plan_state': 'blocked', 'original_plan_retention': retention,
            'original_terminal_receipt_sha256': evidence.files[str(terminal_path)]['sha256'], 'original_plan_approved_or_reactivated': False,
            'original_planner_calls': 5, 'original_planner_charged_credits': 100, 'original_planner_reserved_credits': 0,
            'original_native_video_quotes': 0, 'original_native_video_jobs': 0,
            'original_historical_zero_admissions_verified': True, 'compiler_fix_committed_and_deployed': True,
            'successful_image_charged_credits': 20, 'successful_video_charged_credits': video_result['charged_credits'],
            'successful_video_planner_charged_credits': video_result['planner_charged_credits'],
            'campaign_actual_charged_credits': total, 'campaign_maximum_total': 465, 'campaign_credit_cap': 495,
            'no_credit_grants': True, 'native_video_generation_retries': 0}


def write_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2, default=lambda value: value.isoformat() if isinstance(value, datetime) else str(value))
        stream.write('\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-read-only-audit', action='store_true', required=True)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--image-state', type=Path, required=True)
    parser.add_argument('--video-state', type=Path, required=True)
    parser.add_argument('--broker-directory', type=Path, help='Existing pinned CPU broker; default is the documented main conditioned-runtime broker.')
    parser.add_argument('--output', type=Path, required=True, help='New directory under project .data; never overwrite an earlier audit.')
    args = parser.parse_args(argv)
    os.umask(0o077)
    root, output = canonical(args.project_root), canonical(args.output)
    require(output.is_relative_to(root / '.data') and output.parent.is_dir(), 'fresh_private_output_under_main_data_required')
    output.mkdir(mode=0o700, exist_ok=False)
    evidence = Evidence()
    result = {'schema_version': 'composer-reference-canonical-audit-v1', 'passed': False, 'started_at': utc(),
              'main_sql_read_only': True, 'native_generation_calls': 0, 'credit_grants': 0, 'lifecycle_actions': 0,
              'cpu_broker_decode_only': True, 'runs': {}, 'audit_script_sha256': sha(Path(__file__).read_bytes())}
    try:
        states = {}
        for name, path in [('image-run', args.image_state), ('video-run', args.video_state)]:
            path = canonical(path)
            state = evidence.json(path)
            validate_state(path, state, root, name)
            states[name] = (path, state)
        require(len({state['job_id'] for _, state in states.values()}) == 2, 'distinct_original_jobs_required')
        result['source_commit'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
        require(subprocess.run(['git', 'diff-index', '--quiet', 'HEAD', '--'], cwd=root).returncode == 0, 'tracked_source_not_clean')
        settings = evidence.json(root / '.data/runtime-env.json', maximum=1024 * 1024)
        require(type(settings) is dict and all(type(key) is str and type(value) is str for key, value in settings.items()), 'runtime_environment_schema_changed')
        require(Path(settings.get('TULSHE_DATA_ROOT', str(root / '.data'))).resolve() == root / '.data'
                and settings.get('TULSHE_GPU_PROFILE') == 'two-a100', 'main_runtime_scope_changed')
        dsn = database_route(root, settings, evidence)
        registry = evidence.json(root / '.data/two-a100/applied.json')
        runtime = evidence.json(canonical(Path(settings['TULSHE_STORY_VIDEO_RUNTIME_FILE'])))
        decoder = canonical(Path(settings.get('TULSHE_DECODE_RUNTIME_FILE', str(root / '.data/decode-runtime.json'))))
        evidence.json(decoder)
        broker_dir = canonical(args.broker_directory or root / '.data/conditioned-runtime/broker')
        require(broker_dir.is_relative_to(root / '.data'), 'main_private_cpu_broker_required')
        preflight_source = root / 'tests/verification/video_dimensions/decode_preflight.py'
        evidence.read(preflight_source, maximum=1024 * 1024, private=False)
        module = importlib.util.spec_from_file_location('canonical_audit_cpu_boundary', preflight_source)
        boundary = importlib.util.module_from_spec(module); module.loader.exec_module(boundary)
        broker, broker_token, broker_socket = boundary.broker_boundary(broker_dir)
        broker_before = boundary.broker_identity(broker)
        evidence.read(broker_token, maximum=4096)
        result['broker_identity_sha256'] = digest(broker_before)
        write_new(output / 'broker-identity-private.json', broker_before)
        context = subprocess.run(['docker', 'context', 'inspect'], capture_output=True, text=True, check=True, timeout=10)
        require(json.loads(context.stdout)[0]['Endpoints']['docker']['Host'].startswith('unix://'), 'local_docker_get_only')
        environment = {key: value for key, value in os.environ.items() if key in {'HOME', 'USER', 'LOGNAME', 'PATH', 'LANG', 'LC_ALL', 'TZ'}}
        environment.update(TULSHE_PROFILE='cpu-dev', TULSHE_DATA_ROOT=str(root / '.data'), TULSHE_DECODE_MODE='broker',
                           TULSHE_DECODE_RUNTIME_FILE=str(decoder), TULSHE_DECODE_BROKER_SOCKET=str(broker_socket),
                           TULSHE_DECODE_BROKER_TOKEN_FILE=str(broker_token), TULSHE_DECODE_TMPDIR=str(output / 'decoder-scratch'),
                           CUDA_VISIBLE_DEVICES='', NVIDIA_VISIBLE_DEVICES='void', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                           PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1')
        os.environ.clear(); os.environ.update(environment); sys.path.insert(0, str(root))
        import psycopg
        from psycopg.rows import dict_row
        from psycopg.conninfo import conninfo_to_dict
        info = conninfo_to_dict(dsn)
        require(set(info) <= {'host', 'port', 'user', 'dbname', 'password', 'connect_timeout', 'sslmode', 'application_name'}
                and info.get('host') == '127.0.0.1' and info.get('port') == '55432'
                and info.get('user') == info.get('dbname') == 'tulshe', 'main_database_scope_changed')
        with psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row) as connection:
            with connection.transaction():
                connection.execute('SET TRANSACTION READ ONLY')
                connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                db = ReadOnly(connection)
                identity = db.one('SELECT current_database() database,current_user owner,(SELECT system_identifier::text FROM pg_control_system()) system_identifier')
                require(identity['database'] == identity['owner'] == 'tulshe'
                        and db.one("SELECT current_setting('transaction_read_only') value")['value'] == 'on', 'main_read_only_identity_changed')
                result['database_system_identifier_sha256'] = sha(identity['system_identifier'].encode())
                raw = {}
                for name, (path, state) in states.items():
                    case_folder = output / name
                    case_folder.mkdir(mode=0o700)
                    result['runs'][name], raw[name] = audit_case(db, root, case_folder, path, state, settings, registry, runtime, evidence)
                video_path, video_state = states['video-run']
                _image_path, image_state = states['image-run']
                result['campaign'] = compiler_campaign_audit(db, root, video_path, video_state, image_state,
                    result['runs']['image-run'], result['runs']['video-run'], evidence)
                write_new(output / 'canonical-private.json', raw)
        require(boundary.broker_identity(broker) == broker_before, 'cpu_broker_identity_changed_during_audit')
        result['broker_identity_unchanged'] = True
        evidence.recheck()
        require(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip() == result['source_commit']
                and sha(Path(__file__).read_bytes()) == result['audit_script_sha256'], 'audit_source_changed')
        write_new(output / 'evidence-private.json', evidence.files)
        result['passed'] = len(result['runs']) == 2
    except BaseException as error:
        result.update(passed=False, error_class=type(error).__name__, failure=str(error) if isinstance(error, ValueError) else 'audit_execution_failed')
    result['finished_at'] = utc()
    write_new(output / 'report.json', result)
    print(json.dumps({'passed': result['passed'], 'runs': len(result['runs']), 'failure': result.get('failure')}), flush=True)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
