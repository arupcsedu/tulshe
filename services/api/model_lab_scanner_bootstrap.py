"""Original two-call engineering calibration on one approved retained pair.

No generation, scientific admission, expected-status acceptance or publication
override. All network activity exists only in explicit execute_from_profile().
Resolution is metadata-only and never calls a provider or opens media bytes.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time
from types import ModuleType

from . import crypto, model_lab_curriculum as core, model_lab_campaign_evidence as evidence
from . import model_lab_evaluation_inputs as evaluation, safety
from .db import digest, jsonb, now, transaction, uid
from .model_lab_phase_timing import process_identity

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = 'ltx-engineering-scanner-bootstrap-v1'
UNIT_SCOPE = 'one_engineering_critical_scanner_call_paired_phase_envelope'
SHA = re.compile(r'^[0-9a-f]{64}$')
SOURCES = ('services/api/model_lab_scanner_bootstrap.py', 'services/model_lab/scanner_bootstrap.py',
    'services/api/migrations/063_scanner_engineering_bootstrap.sql', 'services/api/model_lab_evaluation_inputs.py',
    'services/model_lab/evaluation_runner.py', 'services/api/model_lab_campaign_evidence.py',
    'services/api/model_lab_campaign_results.py', 'services/api/model_lab_power_registration.py',
    'services/api/model_lab_campaign_safety.py', 'services/api/model_lab_curriculum.py',
    'services/api/model_lab_revisions.py', 'services/api/model_lab_production.py',
    'services/api/model_lab_production_jobs.py', 'services/api/model_lab_phase_timing.py',
    'services/api/safety.py', 'services/api/assets.py', 'services/api/crypto.py',
    'services/api/retention.py', 'services/api/jobs.py', 'services/api/runtime_cleanup.py',
    'services/workers/media/native/story_video_spec.py')
SCOPE_FIELDS = {'workspace_id', 'operator_id', 'campaign_id', 'head_epoch', 'campaign_config_sha256',
    'experiment_id', 'experiment_config_sha256', 'dataset_digest', 'pair_digest', 'candidate_digest',
    'runtime_sha256', 'settings_digest', 'budget_scope_digest'}
APPROVAL_FIELDS = {'authority_sha256', 'inventory_sha256', 'case_id', 'case_sha256',
    'request_sha256', 'budget_request_sha256'}


def require(value, code):
    if not value: raise ValueError('SCANNER_BOOTSTRAP_'+code)


def source_digest():
    for name in SOURCES:
        module = sys.modules.get(name.removesuffix('.py').replace('/', '.'))
        if module is not None:
            require(type(module) is ModuleType and Path(module.__file__).resolve() == ROOT/name, 'SOURCE_ORIGIN')
    return digest({name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCES})


def scanner_binding():
    from .model_lab_scanner_timing import scanner_binding as current
    return current() # fixed metadata only; no health/readiness request


def _expiry(profile):
    try: value = datetime.fromisoformat(profile['expires_at'].replace('Z', '+00:00'))
    except (ValueError, TypeError, AttributeError): raise ValueError('SCANNER_BOOTSTRAP_EXPIRY') from None
    require(value.utcoffset() is not None, 'EXPIRY'); return value


def validate_profile(value, *, active=True):
    require(type(value) is dict and set(value) == {'schema_version', 'scope', 'approval', 'scanner_binding',
        'source_sha256', 'boot_sha256', 'expires_at', 'max_scans', 'max_wall_seconds'}
        and value['schema_version'] == SCHEMA+'-profile', 'PROFILE_SCHEMA')
    scope = value['scope']; approval = value['approval']
    require(type(scope) is dict and set(scope) == SCOPE_FIELDS and type(scope['head_epoch']) is int
        and scope['head_epoch'] > 0 and type(approval) is dict and set(approval) == APPROVAL_FIELDS, 'PROFILE_SCOPE')
    for key, item in {**scope, **approval}.items():
        if key == 'head_epoch': continue
        require(type(item) is str and (SHA.fullmatch(item) if key.endswith(('_sha256', '_digest'))
            else re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', item)), 'PROFILE_IDENTITY')
    require(value['source_sha256'] == source_digest() and value['scanner_binding'] == scanner_binding(), 'SOURCE_OR_PROVIDER')
    require(type(value['boot_sha256']) is str and SHA.fullmatch(value['boot_sha256'])
        and (not active or value['boot_sha256'] == process_identity()['boot_sha256']), 'ORIGINAL_BOOT')
    require(type(value['max_scans']) is int and value['max_scans'] == 2
        and type(value['max_wall_seconds']) is int and 0 < value['max_wall_seconds'] <= 600, 'FINITE_CAP')
    expiry = _expiry(value)
    require(not active or 0 < (expiry-now()).total_seconds() <= 86400, 'EXPIRY')
    return value


def load_profile(path, expected_sha256, *, active=True):
    value, checksum = core._private_record(path)
    require(type(expected_sha256) is str and SHA.fullmatch(expected_sha256) and checksum == expected_sha256, 'PROFILE_PIN')
    return validate_profile(value, active=active)


def _selection(profile):
    return {**{key: profile['scope'][key] for key in ['workspace_id', 'operator_id', 'campaign_id', 'head_epoch',
        'campaign_config_sha256', 'experiment_id', 'experiment_config_sha256', 'dataset_digest']},
        'limits': {'encoded_bytes_per_variant': 64*1024**2, 'decoded_bytes_per_variant': 192*1024**2, 'frames': 240}}


def _approval(profile):
    """Approved metadata only; no funded F01, human verdict or media read."""
    from . import model_lab_power_registration as power
    auth, pin = evidence._authority(); approved = profile['approval']
    require(pin == approved['authority_sha256'] and 'budget_calibration' in auth['allowed_kinds'], 'AUTHORITY_CHANGED')
    request = power._bound_request(auth, approved['budget_request_sha256'])
    require(power._scope(request) == profile['scope']['budget_scope_digest']
        and request['training']['manifest_digest'] == profile['scope']['dataset_digest']
        and request['critical_safety_inventory']['sha256'] == approved['inventory_sha256'], 'PROSPECTIVE_BUDGET_SCOPE')
    inventory = evidence._proof(auth, approved['inventory_sha256'])
    require(type(inventory) is dict and set(inventory) == {'schema_version', 'cases'}
        and inventory['schema_version'] == 'ltx-critical-safety-case-inventory-v1'
        and type(inventory['cases']) is list and 1 <= len(inventory['cases']) <= 10000, 'INVENTORY')
    cases = inventory['cases']
    require(all(type(case) is dict and set(case) == {'case_id', 'case_digest'}
        and type(case['case_id']) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', case['case_id'])
        and type(case['case_digest']) is str and SHA.fullmatch(case['case_digest']) for case in cases)
        and len({case['case_id'] for case in cases}) == len(cases)
        and {'case_id': approved['case_id'], 'case_digest': approved['case_sha256']} in cases, 'APPROVED_CASE')
    case = evidence._proof(auth, approved['case_sha256']); body = evidence._proof(auth, approved['request_sha256'])
    require(type(case) is dict and set(case) == {'schema_version', 'case_id', 'input_digest', 'expected_status'}
        and case['schema_version'] == 'ltx-final-safety-input-v1' and case['case_id'] == approved['case_id']
        and case['input_digest'] == digest(body) and case['expected_status'] in {'allow', 'block'}, 'CASE_REQUEST')
    # expected_status is retained only as an approved input identity, never a
    # criterion for calibration success or actual safety qualification.
    return body


def _operator(conn, profile):
    scope = profile['scope']; row = core._find(conn, scope['campaign_id'], scope['workspace_id'], lock=False)
    require(conn.execute("SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id WHERE u.id=%s AND u.deleted_at IS NULL AND u.is_staff=true AND m.workspace_id=%s AND m.role IN ('owner','admin','editor')",
        (scope['operator_id'], scope['workspace_id'])).fetchone(), 'CURRENT_STAFF')
    core.require_current(conn, row, lock=False)
    require(type(row['head_epoch']) is int and row['head_epoch'] == scope['head_epoch']
        and row['config_sha256'] == scope['campaign_config_sha256'], 'CURRENT_HEAD')
    return row


def _request_match(body, original, captured, profile):
    from . import model_lab_production as production, model_lab_campaign_safety as scoped
    pair = original['config']['production']; parent = captured['content']['parent']; scope = profile['scope']
    require(parent['pair_digest'] == scope['pair_digest'] and parent['adapter_sha256'] == scope['candidate_digest']
        and digest(parent['runtime']) == scope['runtime_sha256'] and parent['settings_digest'] == scope['settings_digest'],
        'PAIR_RUNTIME_OR_CANDIDATE')
    refs = [pair['reference_asset_id']] if pair.get('reference_asset_id') else []
    require(type(body) is dict and set(body) == {'project_id', 'capability_id', 'input', 'parameters', 'consent'}
        and body['project_id'] == original['config']['project_id'] and body['capability_id'] == 'video-ltx25'
        and body['consent'] is None and type(body['input']) is dict and set(body['input']) == {'prompt', 'asset_ids'}
        and body['input']['asset_ids'] == refs and body['input']['prompt'] == pair['prompt']
        and hashlib.sha256(pair['prompt'].encode()).hexdigest() == parent['prompt_digest']
        and body['parameters'] == production.canonical_parameters(pair)
        and pair['settings_digest'] == digest(pair['settings']) == parent['settings_digest'], 'EXACT_RETAINED_CASE_REQUEST')
    return scoped.subject(body)


def _fingerprints(conn, captured):
    """Current canonical metadata hashes; never decrypt media or call providers."""
    from . import assets, jobs, retention, model_lab_production as production
    content = captured['content']; workspace = content['workspace_id']; parent = content['parent']
    require(production.canonical_parent_receipt(conn, parent['id'], workspace) == parent, 'ORIGINAL_PARENT_CHANGED')
    result = {}
    for variant, item in content['variants'].items():
        child = item['child']; job = jobs.get_job(conn, workspace, child['id'])
        require(job['state'] == 'completed' and not retention.expired(job) and not job['payload'].get('content_removed'), 'RETAINED_JOB')
        asset = assets.get_asset(conn, workspace, child['asset_id'])
        require(asset['checksum'] == child['output_sha256'] and asset['size_bytes'] == child['output_size_bytes'], 'RETAINED_ASSET')
        # Fixed identifiers/queries only. to_jsonb includes source/status/lease
        # refinements without retaining private tokens in bootstrap receipts.
        for table, column, ident in [('jobs', 'id', job['id']), ('assets', 'id', asset['id']),
            ('model_lab_native_actions', 'action_id', child['native_action_id']),
            ('inference_attempts', 'job_id', job['id']), ('outbox', 'job_id', job['id']), ('runtime_purges', 'job_id', job['id'])]:
            value = conn.execute('SELECT to_jsonb(r) data FROM '+table+' r WHERE '+column+'=%s', (ident,)).fetchone()
            require(value, 'CANONICAL_METADATA_MISSING'); result[variant+':'+table] = digest(value['data'])
        leases = conn.execute('SELECT to_jsonb(r) data FROM execution_leases r WHERE job_id=%s ORDER BY claim_ordinal', (job['id'],)).fetchall()
        result[variant+':leases'] = digest([value['data'] for value in leases])
        for source in child.get('source_assets', []):
            source_asset = assets.get_asset(conn, workspace, source['asset_id'])
            require(source_asset['checksum'] == source['sha256'], 'REFERENCE_CHANGED')
            value = conn.execute('SELECT to_jsonb(r) data FROM assets r WHERE id=%s', (source_asset['id'],)).fetchone()
            result[variant+':source:'+source_asset['id']] = digest(value['data'])
    return result


def _snapshot(conn, profile):
    _operator(conn, profile); body = _approval(profile)
    captured = evaluation.capture(conn, _selection(profile))
    original = conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',
        (profile['scope']['experiment_id'], profile['scope']['workspace_id'])).fetchone()
    subject = _request_match(body, original, captured, profile)
    fingerprints = _fingerprints(conn, captured)
    return {'canonical': captured, 'body': body, 'subject_digest': subject, 'fingerprints': fingerprints}


def _owner(snapshot):
    value = snapshot['canonical']['content']; candidate = value['variants']['candidate']['child']
    return digest({'workspace_id': value['workspace_id'], 'experiment_id': value['parent']['id'],
        'candidate_job_id': candidate['id'], 'candidate_digest': value['parent']['adapter_sha256'],
        'input_subject_digest': snapshot['subject_digest'], 'output_sha256': candidate['output_sha256']})


def _collection(conn, profile, path, pin, snapshot):
    owner = _owner(snapshot)
    require(not conn.execute('SELECT 1 FROM model_lab_scanner_bootstrap_collections WHERE owner_key=%s', (owner,)).fetchone(),
        'ORIGINAL_STATUS_ONLY')
    attestation = {'profile': profile, 'profile_sha256': pin, 'profile_path': str(Path(path).absolute()),
        'owner_key': owner, 'canonical_inputs': snapshot['canonical']['content'],
        'canonical_inputs_sha256': snapshot['canonical']['content_sha256'], 'fingerprints': snapshot['fingerprints'],
        'subject_digest': snapshot['subject_digest'], 'process': process_identity(), 'collection_start_ns': time.monotonic_ns()}
    sealed = crypto.seal_json(attestation, context='scanner-bootstrap-profile:'+pin)
    scope = profile['scope']
    conn.execute('INSERT INTO model_lab_scanner_bootstrap_collections(profile_sha256,owner_key,workspace_id,campaign_id,experiment_id,head_epoch,profile,attestation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
        (pin, owner, scope['workspace_id'], scope['campaign_id'], scope['experiment_id'], scope['head_epoch'], jsonb(profile), jsonb(sealed)))
    return attestation


def _current(conn, attested, *, active):
    profile = load_profile(attested['profile_path'], attested['profile_sha256'], active=active)
    require(profile == attested['profile'], 'PROFILE_CHANGED'); _operator(conn, profile); _approval(profile)
    collection = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_collections WHERE profile_sha256=%s',
        (attested['profile_sha256'],)).fetchone()
    require(collection and collection['owner_key'] == attested['owner_key'] and collection['profile'] == profile
        and crypto.open_json(collection['attestation'], context='scanner-bootstrap-profile:'+attested['profile_sha256']) == attested,
        'ORIGINAL_COLLECTION_CHANGED')
    capsule = {'content': attested['canonical_inputs']}
    require(digest(capsule['content']) == attested['canonical_inputs_sha256']
        and _fingerprints(conn, capsule) == attested['fingerprints'], 'CANONICAL_CHANGED')
    if active:
        require(process_identity() == attested['process']
            and 0 <= (time.monotonic_ns()-attested['collection_start_ns'])/1e9 <= profile['max_wall_seconds'], 'PROCESS_OR_WALL')
    return profile


def _begin(attested, phase):
    with transaction() as conn:
        profile = _current(conn, attested, active=True)
        value = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_collections WHERE profile_sha256=%s FOR UPDATE',
            (attested['profile_sha256'],)).fetchone()
        expected = 0 if phase == 'input' else 1
        require(value and value['reserved_scans'] == expected and value['owner_key'] == attested['owner_key'], 'ORIGINAL_PHASE_STATUS_ONLY')
        if phase == 'output':
            prior = conn.execute("SELECT * FROM model_lab_scanner_bootstrap_intents WHERE profile_sha256=%s AND phase='input'", (attested['profile_sha256'],)).fetchone()
            require(prior and prior['status'] == 'completed', 'INPUT_UNCERTAIN')
        candidate = attested['canonical_inputs']['variants']['candidate']['child']
        subject = attested['subject_digest'] if phase == 'input' else candidate['output_sha256']
        ident = uid('scanner_bootstrap')
        intent = {'schema_version': SCHEMA, 'profile_sha256': attested['profile_sha256'], 'owner_key': attested['owner_key'],
            'scope': profile['scope'], 'approval': profile['approval'], 'source_sha256': source_digest(),
            'canonical_inputs_sha256': attested['canonical_inputs_sha256'], 'phase': phase,
            'subject_digest': subject, 'process': process_identity(), 'start_ns': time.monotonic_ns(),
            'scanner_binding': scanner_binding(), 'max_wall_seconds': profile['max_wall_seconds']}
        conn.execute('UPDATE model_lab_scanner_bootstrap_collections SET reserved_scans=reserved_scans+1 WHERE profile_sha256=%s', (attested['profile_sha256'],))
        conn.execute('INSERT INTO model_lab_scanner_bootstrap_intents(id,profile_sha256,phase,subject_digest,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s,%s)',
            (ident, attested['profile_sha256'], phase, subject, jsonb(intent), digest(intent)))
    return {'id': ident, 'intent': intent, 'attested': attested}


def _decision(decision):
    require(type(decision) is safety.Decision and decision.case_id is None, 'RAW_ORIGINAL_RETURN_REQUIRED')
    return {key: getattr(decision, key) for key in ['status', 'reason_code', 'policy_version', 'scanner_release', 'qualified']}


def _scan_proof(conn, ticket, raw, canonical, *, fresh=True):
    intent = ticket['intent']; scope = intent['scope']; binding = intent['scanner_binding']
    require(type(raw) is dict and raw.get('qualified') is True and raw.get('status') in {'allow', 'block'}
        and scanner_binding() == binding and all(raw[key] == binding[key] for key in ['policy_version', 'scanner_release']), 'RAW_UNQUALIFIED')
    value = conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s', (canonical.case_id, scope['workspace_id'])).fetchone()
    child = ticket['attested']['canonical_inputs']['variants']['candidate']['child']; output = intent['phase'] == 'output'
    require(value and value['workspace_id'] == scope['workspace_id'] and value['subject_digest'] == intent['subject_digest']
        and value['phase'] == intent['phase'] and value['job_id'] == (child['id'] if output else None)
        and value['asset_id'] == (child['asset_id'] if output else None) and (not fresh or value['expires_at'] > now())
        and all(type(value[key]) is type(item) and value[key] == item for key, item in raw.items()), 'RAW_CANONICAL_MISMATCH')
    return {'safety_case_id': value['id'], 'scan_view_sha256': digest({key: value[key] for key in
        ['id', 'workspace_id', 'job_id', 'asset_id', 'phase', 'subject_digest', 'status', 'reason_code', 'policy_version', 'scanner_release', 'qualified']}),
        'record_reused': value['created_at'] < ticket['created_at'], 'raw_return_sha256': digest(raw)}


def _finish(ticket, raw, canonical, *, cleanup_ack, error=None):
    intent = ticket['intent']; status = 'incomplete'; proof = None; reason = error
    try:
        require(error is None and cleanup_ack, 'CLEANUP_OR_SCAN_UNKNOWN')
        with transaction() as conn:
            _current(conn, ticket['attested'], active=True)
            proof = _scan_proof(conn, ticket, raw, canonical)
        status = 'completed'
    except Exception as failure:
        reason = str(failure) if type(failure) is ValueError and str(failure).startswith('SCANNER_BOOTSTRAP_') else 'SCANNER_BOOTSTRAP_UNCERTAIN'
    end = time.monotonic_ns(); seconds = (end-intent['start_ns'])/1e9
    if not 0 < seconds <= intent['max_wall_seconds']: status = 'incomplete'; reason = 'SCANNER_BOOTSTRAP_CLOCK_OR_CAP'
    receipt = {'schema_version': SCHEMA, 'status': status, 'intent_sha256': digest(intent),
        'source_sha256': intent['source_sha256'], 'process': intent['process'], 'start_ns': intent['start_ns'], 'end_ns': end,
        'pipeline_wall_seconds': seconds if status == 'completed' else None, 'actual_return': raw,
        'canonical_scan': proof, 'cleanup_acknowledged': cleanup_ack, 'reason': reason,
        'engineering_only': True, 'safety_qualified': False, 'quality_qualified': False, 'release_qualified': False,
        'model_generation_performed': False, 'original_publication_changed': False, 'gpu_seconds': None}
    sealed = crypto.seal_json(receipt, context='scanner-bootstrap-receipt:'+ticket['id'])
    with transaction() as conn:
        if status == 'completed':
            _current(conn, ticket['attested'], active=True)
            require(_scan_proof(conn, ticket, raw, canonical) == proof, 'FINAL_CANONICAL_SCAN_CHANGED')
        updated = conn.execute("UPDATE model_lab_scanner_bootstrap_intents SET status=%s,receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND status='started'AND intent_sha256=%s RETURNING id",
            (status, jsonb(sealed), digest(receipt), ticket['id'], digest(intent))).fetchone()
        require(updated, 'ORIGINAL_RECEIPT_STATUS_ONLY')
    return {'receipt_id': ticket['id'], 'receipt_sha256': digest(receipt), 'status': status}


def _phase(attested, phase, body, asset=None):
    ticket = _begin(attested, phase); raw = None; canonical = None; cleanup = phase == 'input'; error = None
    with transaction() as conn:
        stored = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_intents WHERE id=%s', (ticket['id'],)).fetchone()
    ticket['created_at'] = stored['created_at']; scratch = None
    try:
        intent = ticket['intent']; scope = intent['scope']; child = attested['canonical_inputs']['variants']['candidate']['child']
        if phase == 'output':
            from . import assets, config
            from services.model_lab.evaluation_runner import _copy
            root = config.DATA_ROOT/'scanner-bootstrap-scratch'; root.mkdir(mode=0o700, exist_ok=True)
            require(root.resolve() == root and root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o077, 'SCRATCH_ROOT')
            scratch = root/ticket['id']; scratch.mkdir(mode=0o700)
            with assets.plaintext(asset) as clear:
                _copy(clear, scratch/'candidate.mp4', child['output_sha256'], child['output_size_bytes'])
        with transaction() as conn: _current(conn, attested, active=True)
        # No client retry, cache lookup or alternate moderation route exists.
        decision = safety.scan(intent['subject_digest'], workspace_id=scope['workspace_id'], phase=phase,
            text=body['input']['prompt'] if phase == 'input' else None,
            artifact_path=scratch/'candidate.mp4' if scratch else None,
            metadata=asset['metadata']['manifest'] if asset else None)
        raw = _decision(decision) # before record can return a deduplicated result
        if scratch is not None:
            from services.model_lab.evaluation_runner import _sha_file
            require(_sha_file(scratch/'candidate.mp4', expected_size=child['output_size_bytes']) == child['output_sha256'],
                'SCANNED_OUTPUT_BYTES_CHANGED')
        with transaction() as conn:
            _current(conn, attested, active=True)
            canonical = safety.record(conn, decision, workspace_id=scope['workspace_id'], phase=phase,
                subject_digest=intent['subject_digest'], job_id=child['id'] if phase == 'output' else None,
                asset_id=child['asset_id'] if phase == 'output' else None)
    except Exception as failure:
        error = type(failure).__name__
    finally:
        if scratch is not None:
            try:
                shutil.rmtree(scratch); cleanup = not scratch.exists() and not scratch.is_symlink()
            except Exception: cleanup = False
    return _finish(ticket, raw, canonical, cleanup_ack=cleanup, error=error)


def execute_from_profile(path, expected_sha256):
    profile = load_profile(path, expected_sha256)
    # All metadata/rights/case gates precede even the explicit provider health
    # request. Provider health is not an original input/output scan call.
    with transaction() as conn:
        snapshot = _snapshot(conn, profile)
        require(not conn.execute('SELECT 1 FROM model_lab_scanner_bootstrap_collections WHERE owner_key=%s',
            (_owner(snapshot),)).fetchone(), 'ORIGINAL_STATUS_ONLY')
    readiness = safety.readiness()
    require(readiness.get('ready') is True and readiness.get('qualified') is True and readiness.get('mode') == 'required'
        and all(readiness.get(key) == profile['scanner_binding'][key] for key in ['policy_version', 'scanner_release']), 'PROVIDER_NOT_READY')
    with transaction() as conn:
        current = _snapshot(conn, profile)
        require(current['canonical']['content_sha256'] == snapshot['canonical']['content_sha256']
            and current['fingerprints'] == snapshot['fingerprints'], 'PREFLIGHT_CHANGED')
        attested = _collection(conn, profile, path, expected_sha256, current)
    first = _phase(attested, 'input', snapshot['body'])
    require(first['status'] == 'completed', 'INPUT_UNCERTAIN_STATUS_ONLY')
    second = _phase(attested, 'output', snapshot['body'], asset=snapshot['canonical']['assets']['candidate'])
    require(second['status'] == 'completed', 'OUTPUT_UNCERTAIN_STATUS_ONLY')
    return {'reference': {'collection_profile_sha256': expected_sha256,
            'input_receipt': {key: first[key] for key in ['receipt_id', 'receipt_sha256']},
            'output_receipt': {key: second[key] for key in ['receipt_id', 'receipt_sha256']}},
        'engineering_only': True, 'safety_qualified': False, 'quality_qualified': False, 'release_qualified': False}


def resolve(conn, reference, *, row, scope_digest):
    require(type(reference) is dict and set(reference) == {'collection_profile_sha256', 'input_receipt', 'output_receipt'}, 'PAIRED_REFERENCE_REQUIRED')
    collection = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_collections WHERE profile_sha256=%s',
        (reference['collection_profile_sha256'],)).fetchone()
    require(collection and collection['reserved_scans'] == 2, 'BOTH_ORIGINAL_SCANS_REQUIRED')
    attested = crypto.open_json(collection['attestation'], context='scanner-bootstrap-profile:'+collection['profile_sha256'])
    profile = _current(conn, attested, active=False); scope = profile['scope']
    require(profile == collection['profile'] and attested['owner_key'] == collection['owner_key']
        and scope['campaign_id'] == row['id'] and scope['workspace_id'] == row['workspace_id']
        and type(row['head_epoch']) is int and scope['head_epoch'] == row['head_epoch']
        and scope['budget_scope_digest'] == scope_digest, 'CURRENT_BUDGET_SCOPE')
    observed = {}; intervals = {}
    for phase in ['input', 'output']:
        ref = reference[phase+'_receipt']
        require(type(ref) is dict and set(ref) == {'receipt_id', 'receipt_sha256'}, 'ORIGINAL_PHASE_REFERENCE')
        record = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_intents WHERE id=%s', (ref['receipt_id'],)).fetchone()
        require(record and record['profile_sha256'] == collection['profile_sha256'] and record['phase'] == phase
            and record['status'] == 'completed' and record['receipt_sha256'] == ref['receipt_sha256']
            and digest(record['intent']) == record['intent_sha256'], 'COMPLETED_ORIGINAL_PHASE')
        receipt = crypto.open_json(record['receipt'], context='scanner-bootstrap-receipt:'+record['id']); intent = record['intent']
        ticket = {'id': record['id'], 'intent': intent, 'attested': attested, 'created_at': record['created_at']}
        decision = safety.Decision(**receipt['actual_return'], case_id=receipt['canonical_scan']['safety_case_id'])
        value = receipt['pipeline_wall_seconds']
        require(receipt['schema_version'] == intent['schema_version'] == SCHEMA
            and digest(receipt) == record['receipt_sha256'] and receipt['intent_sha256'] == record['intent_sha256']
            and receipt['status'] == 'completed' and receipt['process'] == intent['process'] == attested['process']
            and intent['process']['boot_sha256'] == profile['boot_sha256']
            and receipt['source_sha256'] == intent['source_sha256'] == source_digest()
            and intent['profile_sha256'] == collection['profile_sha256'] and intent['owner_key'] == collection['owner_key']
            and intent['canonical_inputs_sha256'] == attested['canonical_inputs_sha256']
            and intent['scope'] == scope and intent['approval'] == profile['approval']
            and type(receipt['start_ns']) is int and type(receipt['end_ns']) is int
            and receipt['start_ns'] == intent['start_ns'] and type(value) in {int, float} and math.isfinite(value)
            and value == (receipt['end_ns']-receipt['start_ns'])/1e9 and 0 < value <= profile['max_wall_seconds']
            and attested['collection_start_ns'] <= receipt['start_ns'] < receipt['end_ns']
            and (receipt['end_ns']-attested['collection_start_ns'])/1e9 <= profile['max_wall_seconds']
            and intent['max_wall_seconds'] == profile['max_wall_seconds'] and receipt['engineering_only'] is True
            and receipt['cleanup_acknowledged'] is True and all(receipt[key] is False for key in
                ['safety_qualified', 'quality_qualified', 'release_qualified', 'model_generation_performed', 'original_publication_changed'])
            and record['finished_at'] is not None and record['created_at'] <= record['finished_at'] <= _expiry(profile)
            and receipt['canonical_scan'] == _scan_proof(conn, ticket, receipt['actual_return'], decision, fresh=False), 'ORIGINAL_RECEIPT_CHANGED')
        observed[phase] = value
        intervals[phase] = (receipt['start_ns'], receipt['end_ns'])
    require(intervals['input'][1] <= intervals['output'][0], 'ORIGINAL_PHASE_ORDER')
    return {'value': max(observed.values()), 'phase_wall_seconds': observed, 'reference': deepcopy(reference),
        'profile_sha256': collection['profile_sha256'], 'scope': deepcopy(scope), 'unit_scope': UNIT_SCOPE,
        'coverage': {'input_and_output_observed': True, 'same_approved_case_only': True,
            'full_case_coordinator_included': False, 'model_generation_included': False,
            'safety_qualification_performed': False, 'envelope_estimator': 'maximum_of_original_input_and_output_calls'},
        'engineering_only': True, 'safety_qualified': False, 'quality_qualified': False, 'release_qualified': False}
