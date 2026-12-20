"""Prospective, bounded server phase clocks. Never an admission or GPU meter.

The parent process measures moderation/admission, queue wait, original worker,
publication, acknowledged cleanup and (agents) canonical decision parsing. A
separate original-worker receipt proves the local finally boundary. Unknown or
replayed intervals cannot be filled in by a later process.
"""
from dataclasses import dataclass
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import time

from . import crypto
from .db import digest, jsonb, now, transaction, uid

PROFILE_SCHEMA = 'tulshe-model-lab-phase-profile-v1'
SCHEMA = 'tulshe-model-lab-phase-wall-v1'
WORKER_SCHEMA = 'tulshe-model-lab-phase-worker-v1'
SHA = re.compile(r'^[0-9a-f]{64}$')
ROOT = Path(__file__).resolve().parents[2]
SOURCE_FILES = ('services/api/model_lab_phase_timing.py', 'services/api/worker.py',
    'services/api/jobs.py','services/api/model_lab.py','services/api/model_lab_campaigns.py',
    'services/api/model_lab_budget_schedule.py',
    'services/api/model_lab_production_jobs.py', 'services/api/execution_accounting.py',
    'services/api/runtime_cleanup.py', 'services/api/runtime_cleanup_worker.py',
    'services/api/cleanup.py', 'tools/dev-services.py',
    'services/api/assets.py', 'services/api/crypto.py','services/api/safety.py',
    'services/model_lab/agent_jobs.py',
    'services/model_lab/campaign_agents.py', 'services/model_lab/production_orchestrator.py',
    'services/model_lab/roles.py', 'services/api/model_lab_production.py',
    'agents/model_lab_private_serving_v1/data_developer/SKILL.md',
    'agents/model_lab_private_serving_v1/training_developer/SKILL.md',
    'agents/model_lab_private_serving_v1/evaluation_developer/SKILL.md',
    'agents/model_lab_private_serving_v1/data_verifier/SKILL.md',
    'agents/model_lab_private_serving_v1/training_verifier/SKILL.md',
    'agents/model_lab_private_serving_v1/evaluation_verifier/SKILL.md',
    'agents/model_lab_private_serving_v1/master/SKILL.md',
    'services/api/model_lab_coordinator_timing.py')


def require(value, code):
    if not value: raise ValueError(code)


def source_digest():
    return digest({name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCE_FILES})


def process_identity():
    # /proc stat field22, accounting for whitespace/parentheses in comm.
    fields = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()
    return {'pid': os.getpid(), 'start_ticks': fields[19],
            'boot_sha256': hashlib.sha256(Path('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()}


def _pairs(rows):
    result = {}
    for key, value in rows:
        require(key not in result, 'PHASE_PROFILE_DUPLICATE_KEY'); result[key] = value
    return result


def validate_profile(value, *, instant=None, current_source=None):
    require(type(value) is dict and set(value) == {'schema_version', 'scope', 'source_sha256',
        'expires_at', 'max_jobs', 'max_quoted_credits', 'max_phase_wall_seconds', 'cleanup_wait_seconds'}, 'PHASE_PROFILE_SCHEMA')
    require(value['schema_version'] == PROFILE_SCHEMA and value['source_sha256'] == (current_source or source_digest()), 'PHASE_PROFILE_SOURCE')
    scope = value['scope']
    common = {'workspace_id', 'operator_id', 'campaign_id', 'head_epoch', 'config_sha256'}
    require(type(scope) is dict and set(scope) in (common | {'experiment_id', 'pair_digest'},
        common | {'run_id', 'attempt_id'}), 'PHASE_PROFILE_SCOPE')
    require(all(type(scope[key]) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', scope[key])
        for key in set(scope)-{'head_epoch'}) and type(scope['head_epoch']) is int and scope['head_epoch'] >= 1
        and SHA.fullmatch(scope['config_sha256'])
        and ('pair_digest' not in scope or SHA.fullmatch(scope['pair_digest'])), 'PHASE_PROFILE_SCOPE')
    require(type(value['max_jobs']) is int and 1 <= value['max_jobs'] <= 11
        and type(value['max_quoted_credits']) is int and 1 <= value['max_quoted_credits'] <= 630,
        'PHASE_PROFILE_FINITE_BUDGET')
    require(all(type(value[k]) in (int, float) and math.isfinite(value[k]) for k in
        ['max_phase_wall_seconds', 'cleanup_wait_seconds']) and 0 < value['max_phase_wall_seconds'] <= 7200
        and 0 <= value['cleanup_wait_seconds'] <= 60, 'PHASE_PROFILE_FINITE_TIME')
    try: expiry = datetime.fromisoformat(value['expires_at'].replace('Z', '+00:00'))
    except (ValueError, TypeError, AttributeError): raise ValueError('PHASE_PROFILE_EXPIRY') from None
    current = instant or now()
    require(expiry.utcoffset() is not None and 0 < (expiry-current).total_seconds() <= 86400, 'PHASE_PROFILE_EXPIRY')
    return value


def profile():
    path = os.getenv('TULSHE_MODEL_LAB_PHASE_PROFILE')
    expected = os.getenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256')
    if not path and not expected: return None
    require(path and expected and SHA.fullmatch(expected), 'PHASE_PROFILE_PIN_REQUIRED')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and not info.st_mode & 0o077 and 0 < info.st_size <= 16384, 'PHASE_PROFILE_PRIVATE_FILE')
        raw = stream.read(16385)
    require(hashlib.sha256(raw).hexdigest() == expected, 'PHASE_PROFILE_PIN_CHANGED')
    value = json.loads(raw, object_pairs_hook=_pairs,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('PHASE_PROFILE_NUMBER')))
    validate_profile(value)
    return expected, value


def _scope(row, attempt=None):
    if attempt is not None:
        return {key: row[key] for key in ('workspace_id', 'operator_id', 'campaign_id', 'head_epoch', 'config_sha256')} | {
            'run_id': row['id'], 'attempt_id': attempt['id']}
    pair = row['config']['production']
    return {key: row[key] for key in ('workspace_id', 'operator_id', 'config_sha256')} | {
        'campaign_id': pair['campaign_id'], 'head_epoch': pair['head_epoch'],
        'experiment_id': row['id'], 'pair_digest': pair['pair_digest']}


def _owner(scope):
    return ('experiment:'+scope['experiment_id']) if 'experiment_id' in scope else ('attempt:'+scope['attempt_id'])


def _authority(conn, row, scope):
    # Never invert canonical workspace -> parent -> job lock ordering.
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (scope['workspace_id'],))
    if 'experiment_id' in scope:
        from .model_lab import authority
    else:
        from .model_lab_campaigns import authority
    current = authority(conn, row)
    require(_scope(current, {'id': scope['attempt_id']}) == scope if 'attempt_id' in scope
        else _scope(current) == scope, 'PHASE_CANONICAL_SCOPE_CHANGED')
    return current


@dataclass
class Ticket:
    id: str
    intent: dict
    start_ns: int
    profile: dict
    row: dict


def _begin(row, phase, key, expected, *, attempt=None):
    if attempt is None and (row.get('operation') != 'production_evaluation'or row['config'].get('campaign_safety')): return None
    selected = profile()
    if selected is None: return None
    pin, settings = selected; scope = _scope(row, attempt)
    if settings['scope'] != scope: return None
    # Check mounted authenticated-encryption capability before any timed work.
    crypto.configured().read()
    owner = _owner(scope); started = time.monotonic_ns(); identity = process_identity()
    intent = {'schema_version': SCHEMA, 'profile_sha256': pin, 'source_sha256': settings['source_sha256'],
        'scope': scope, 'owner_key': owner, 'unit_key': key, 'phase': phase,
        'profile_content_sha256': digest(settings),
        'parent_lease_sha256': digest(row['lease_token']), 'parent_worker_id': row['worker_id'],
        'process': identity, 'start_ns': started, 'expected': expected,
        'max_phase_wall_seconds': settings['max_phase_wall_seconds'], 'cleanup_wait_seconds': settings['cleanup_wait_seconds']}
    with transaction() as conn:
        _authority(conn, row, scope)
        # Existing ORIGINAL call/child cannot acquire a retrospective timer.
        if phase == 'agent':
            if 'experiment_id' in scope:
                previous = conn.execute('SELECT 1 FROM model_lab_agent_calls WHERE experiment_id=%s AND slot=%s', (row['id'], expected['slot'])).fetchone()
            else:
                previous = conn.execute('SELECT 1 FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s', (row['id'], expected['slot'])).fetchone()
        else:
            previous = conn.execute("SELECT 1 FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production' AND payload->'model_lab_production_context'->>'experiment_id'=%s AND payload->'model_lab_production_context'->>'variant'=%s", (scope['workspace_id'], row['id'], expected['variant'])).fetchone()
        if previous: return None
        if conn.execute('SELECT 1 FROM model_lab_phase_intents WHERE owner_key=%s AND unit_key=%s', (owner, key)).fetchone(): return None
        existing_collection=conn.execute('SELECT 1 FROM model_lab_phase_collections WHERE owner_key=%s',(owner,)).fetchone()
        if not existing_collection:
            # Opt in before the first child/call, never halfway through an
            # original comparison after some of its phases were already used.
            if 'experiment_id'in scope:
                previous_work=conn.execute("SELECT 1 FROM model_lab_agent_calls WHERE experiment_id=%s UNION ALL SELECT 1 FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s LIMIT 1",(scope['experiment_id'],scope['workspace_id'],scope['experiment_id'])).fetchone()
            else:
                previous_work=conn.execute('SELECT 1 FROM model_lab_campaign_agent_calls WHERE attempt_id=%s LIMIT 1',(scope['attempt_id'],)).fetchone()
            if previous_work:return None
        attestation=crypto.seal_json({'profile_sha256':pin,'profile':settings},context='model-lab-phase-profile:'+pin)
        conn.execute('INSERT INTO model_lab_phase_collections(profile_sha256,owner_key,workspace_id,profile,attestation)VALUES(%s,%s,%s,%s,%s)ON CONFLICT DO NOTHING', (pin, owner, scope['workspace_id'], jsonb(settings),jsonb(attestation)))
        collection = conn.execute('SELECT * FROM model_lab_phase_collections WHERE owner_key=%s FOR UPDATE', (owner,)).fetchone()
        require(collection and collection['profile_sha256'] == pin and collection['profile'] == settings, 'PHASE_COLLECTION_ORIGINAL_PROFILE')
        credits = expected['quoted_credit_ceiling']
        require(collection['reserved_jobs']+1 <= settings['max_jobs'] and collection['reserved_credits']+credits <= settings['max_quoted_credits'], 'PHASE_COLLECTION_BUDGET_EXHAUSTED')
        conn.execute('UPDATE model_lab_phase_collections SET reserved_jobs=reserved_jobs+1,reserved_credits=reserved_credits+%s WHERE profile_sha256=%s', (credits, pin))
        ident = uid('phase')
        conn.execute('INSERT INTO model_lab_phase_intents(id,profile_sha256,workspace_id,owner_key,unit_key,phase,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)', (ident, pin, scope['workspace_id'], owner, key, phase, jsonb(intent), digest(intent)))
    return Ticket(ident, intent, started, settings, deepcopy(row))


def begin_agent(row, slot, role, round, request_sha256, *, attempt=None):
    try:
        return _begin(row, 'agent', 'agent:'+slot, {'slot': slot, 'role': role, 'round': round,
            'request_sha256': request_sha256, 'quoted_credit_ceiling': 20}, attempt=attempt)
    except Exception:
        # Collector configuration grants no admission and cannot take down an
        # unrelated original call. Missing prospective proof stays missing.
        return None


def begin_media(row):
    try:return _begin_media(row)
    except Exception:return None


def _begin_media(row):
    if not os.getenv('TULSHE_MODEL_LAB_PHASE_PROFILE'): return None
    if row.get('operation') != 'production_evaluation' or row['config'].get('campaign_safety'): return None
    from . import model_lab_production_jobs as media
    with transaction() as conn:
        from .model_lab import authority
        current = authority(conn, row); pair = media._pair(conn, current)
        children = media._children(conn, current)
        present = {media._context(j['payload'])['variant']: j for j in children}
        variant = next((v for v in media.expected_variants(pair) if v not in present), None)
        if variant is None or any(j['state'] != 'completed' for j in children): return None
    from services.workers.media.native import story_video_spec
    return _begin(row, 'media', 'media:'+variant, {'variant': variant,
        'settings_digest': pair['settings_digest'], 'prompt_digest': pair['prompt_digest'],
        'max_output_bytes':row['config']['parameters']['max_storage_bytes'],
        'quoted_credit_ceiling': story_video_spec.PRICE_CREDITS})


def before_media_admission(row,conn=None):
    """A resumed parent cannot forget an original profiled cleanup boundary."""
    if row.get('operation')!='production_evaluation':return
    if conn is None:
        with transaction()as connection:return _before_media_admission(connection,row)
    return _before_media_admission(conn,row)


def _before_media_admission(conn,row):
    scope=_scope(row)
    collection=conn.execute('SELECT * FROM model_lab_phase_collections WHERE owner_key=%s',(_owner(scope),)).fetchone()
    if not collection:return
    _authority(conn,row,scope)
    from . import model_lab_production_jobs as media
    for job in media._children(conn,row):
        if job['state']!='completed':continue
        phase=_job_context(conn,job)
        require(phase and phase['status']=='completed','PHASE_PRIOR_VARIANT_STATUS_ONLY')
        receipt=_open(phase,'phase',phase['id'])
        require(receipt['status']=='completed'and receipt['intent_sha256']==phase['intent_sha256']
            and receipt['source_sha256']==source_digest(),'PHASE_PRIOR_VARIANT_RECEIPT_CHANGED')
        evidence=_completed_unit(conn,phase,job)
        require(evidence is not None and evidence==receipt['evidence'],'PHASE_PRIOR_VARIANT_CLEANUP_REQUIRED')


def _job_context(conn, job):
    payload = job['payload']; purpose = payload.get('internal_purpose')
    if purpose == 'model_lab_production':
        ctx = payload['model_lab_production_context']; owner = 'experiment:'+ctx['experiment_id']; key = 'media:'+ctx['variant']
    elif purpose == 'model_lab':
        ctx = payload['model_lab_context']; owner = 'experiment:'+ctx['experiment_id']; key = 'agent:'+ctx['slot']
    elif purpose == 'model_lab_campaign':
        ctx = payload['model_lab_campaign_context']; owner = 'attempt:'+ctx['attempt_id']; key = 'agent:'+ctx['slot']
    else: return None
    record = conn.execute('SELECT * FROM model_lab_phase_intents WHERE owner_key=%s AND unit_key=%s', (owner, key)).fetchone()
    if not record: return None
    intent = record['intent']; expected = intent['expected']; scope = intent['scope']
    collection = conn.execute('SELECT * FROM model_lab_phase_collections WHERE profile_sha256=%s', (record['profile_sha256'],)).fetchone()
    require(collection and digest(collection['profile']) == intent['profile_content_sha256']
        and collection['profile']['scope'] == scope and collection['owner_key'] == owner
        and 1 <= collection['reserved_jobs'] <= collection['profile']['max_jobs'] <= 11
        and 1 <= collection['reserved_credits'] <= collection['profile']['max_quoted_credits'] <= 630, 'PHASE_COLLECTION_PROOF_CHANGED')
    attested=crypto.open_json(collection['attestation'],context='model-lab-phase-profile:'+record['profile_sha256'])
    require(attested=={'profile_sha256':record['profile_sha256'],'profile':collection['profile']}, 'PHASE_PROFILE_ATTESTATION_CHANGED')
    require(digest(intent) == record['intent_sha256'] and job['workspace_id'] == scope['workspace_id']
        and job['user_id'] == scope['operator_id'] and job['created_at'] >= record['created_at']
        and job['max_credits'] <= expected['quoted_credit_ceiling'] and ctx['config_sha256'] == scope['config_sha256'], 'PHASE_JOB_BINDING')
    if purpose == 'model_lab_production':
        require(record['phase'] == 'media' and ctx['pair_digest'] == scope['pair_digest']
            and ctx['campaign_id'] == scope['campaign_id'] and ctx['head_epoch'] == scope['head_epoch']
            and digest(ctx['parent_lease_token'])==intent['parent_lease_sha256']
            and ctx['parent_worker_id']==intent['parent_worker_id'], 'PHASE_MEDIA_CONTEXT')
    else:
        require(record['phase'] == 'agent' and all(ctx[k] == expected[k] for k in ('slot', 'role', 'round')), 'PHASE_AGENT_CONTEXT')
        if purpose == 'model_lab':
            call = conn.execute('SELECT * FROM model_lab_agent_calls WHERE experiment_id=%s AND slot=%s', (scope['experiment_id'], ctx['slot'])).fetchone()
            request = call.get('body_hash') if call else None
        else:
            call = conn.execute('SELECT * FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s', (scope['run_id'], ctx['slot'])).fetchone()
            request = call.get('request_sha256') if call else None
        require(call and call['job_id'] == job['id'] and request == expected['request_sha256']
            and call['quote_id'] == job['quote_id'] and call['credits'] == job['max_credits'], 'PHASE_AGENT_ORIGINAL_REQUEST')
    require(record['job_id'] in (None, job['id']), 'PHASE_REPLACEMENT_JOB_FORBIDDEN')
    return record


def _lease(conn, job, *, completed):
    token = job.get('_lease_token'); require(type(token) is str and token, 'PHASE_REAL_LEASE_REQUIRED')
    leases = conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal', (job['id'],)).fetchall()
    require(len(leases) == 1 and leases[0]['claim_ordinal'] == 1 and leases[0]['lease_token_sha256'] == hashlib.sha256(token.encode()).hexdigest()
        and not leases[0]['clock_anomaly'], 'PHASE_REPLACEMENT_OR_UNKNOWN_LEASE')
    lease = leases[0]
    outbox = conn.execute('SELECT * FROM outbox WHERE job_id=%s', (job['id'],)).fetchone()
    if completed:
        require(lease['closed_at'] is not None and lease['close_reason'] == 'completed'
            and outbox and outbox['done'] and outbox['lease_token'] is None, 'PHASE_ORIGINAL_LEASE_NOT_COMPLETED')
    else:
        require(lease['closed_at'] is None and outbox and not outbox['done'] and outbox['lease_token'] == token
            and conn.execute('SELECT %s>clock_timestamp() AS live', (outbox['lease_until'],)).fetchone()['live'], 'PHASE_ORIGINAL_LEASE_NOT_LIVE')
    return lease


def worker_begin(job):
    """Commit original worker identity before execution; disabled is a no-op."""
    if job['payload'].get('internal_purpose') not in {'model_lab', 'model_lab_production', 'model_lab_campaign'}: return None
    with transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
        current = conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE', (job['id'],)).fetchone()
        phase = _job_context(conn, current)
        if not phase or phase['status'] != 'started': return None
        collection=conn.execute('SELECT profile FROM model_lab_phase_collections WHERE profile_sha256=%s',(phase['profile_sha256'],)).fetchone()
        validate_profile(collection['profile'])
        require(phase['intent']['source_sha256'] == source_digest() and current['payload'] == job['payload'], 'PHASE_WORKER_SOURCE_OR_PAYLOAD_CHANGED')
        if conn.execute('SELECT 1 FROM model_lab_phase_worker_receipts WHERE job_id=%s', (job['id'],)).fetchone(): return None
        lease = _lease(conn, job, completed=False)
        require(current['state'] == 'processing', 'PHASE_WORKER_NOT_PROCESSING')
        intent = {'schema_version': WORKER_SCHEMA, 'phase_intent_id': phase['id'], 'job_id': job['id'],
            'workspace_id': job['workspace_id'], 'payload_sha256': digest(current['payload']),
            'lease_id': lease['id'], 'lease_token_sha256': lease['lease_token_sha256'], 'claim_ordinal': lease['claim_ordinal'],
            'source_sha256': source_digest(), 'process': process_identity(), 'start_ns': time.monotonic_ns()}
        conn.execute('UPDATE model_lab_phase_intents SET job_id=%s WHERE id=%s AND job_id IS NULL', (job['id'], phase['id']))
        conn.execute('INSERT INTO model_lab_phase_worker_receipts(job_id,phase_intent_id,intent,intent_sha256)VALUES(%s,%s,%s,%s)', (job['id'], phase['id'], jsonb(intent), digest(intent)))
        return intent


def _seal(table, ident, receipt):
    context = 'model-lab-phase:'+table+':'+ident
    return jsonb(crypto.seal_json(receipt, context=context)), digest(receipt)


def _open(record, table, ident):
    receipt = crypto.open_json(record['receipt'], context='model-lab-phase:'+table+':'+ident)
    require(digest(receipt) == record['receipt_sha256'], 'PHASE_RECEIPT_DIGEST_CHANGED')
    return receipt


def _closed_job(conn, job, original):
    require(job['state'] == 'completed' and not job['reconciling'] and not job['cancel_requested']
        and job['charge_state'] == 'settled' and job['charged_credits']+job['released_credits'] == job['max_credits'], 'PHASE_JOB_NOT_SETTLED_COMPLETED')
    require(digest(job['payload']) == original['payload_sha256'], 'PHASE_ACCEPTED_PAYLOAD_CHANGED')
    lease = _lease(conn, {**job, '_lease_token': original['_lease_token']}, completed=True)
    require(lease['id'] == original['lease_id'], 'PHASE_ORIGINAL_LEASE_CHANGED')
    attempt = conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()
    require(attempt and attempt['lease_token'] == original['_lease_token'] and attempt['state'] == 'completed', 'PHASE_INFERENCE_ORIGINAL_NOT_COMPLETED')
    capacity = conn.execute('SELECT * FROM job_capacity WHERE job_id=%s', (job['id'],)).fetchone()
    require(capacity and capacity['released_at'] is not None, 'PHASE_CAPACITY_NOT_RELEASED')
    require(conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type='terminal' AND data->>'state'='completed'", (job['id'],)).fetchone(), 'PHASE_TERMINAL_EVENT_MISSING')


def worker_finish(job, intent, *, lost, heartbeat_alive, failed):
    if intent is None: return
    receipt = {'schema_version': WORKER_SCHEMA, 'intent_sha256': digest(intent), 'status': 'incomplete',
        'reason': 'PHASE_WORKER_UNKNOWN', 'worker_wall_seconds': None}
    try:
        end = time.monotonic_ns()
        require(not failed and not lost and not heartbeat_alive, 'PHASE_WORKER_INTERRUPTED_OR_HEARTBEAT_UNKNOWN')
        require(process_identity() == intent['process'] and source_digest() == intent['source_sha256'] and end > intent['start_ns'], 'PHASE_WORKER_CLOCK_OR_SOURCE_CHANGED')
        folder = __import__('services.api.worker', fromlist=['attempt_folder']).attempt_folder(job)
        try: folder.lstat()
        except FileNotFoundError: pass
        else: raise ValueError('PHASE_WORKER_SCRATCH_REMAINS')
        with transaction() as conn:
            current = conn.execute('SELECT * FROM jobs WHERE id=%s', (job['id'],)).fetchone()
            _closed_job(conn, current, intent | {'_lease_token': job['_lease_token']})
            receipt.update(status='completed', reason=None, worker_wall_seconds=(end-intent['start_ns'])/1e9,
                result_sha256=digest(current['result']), output_text_sha256=digest(current['output_text']),
                local_scratch_absent=True, heartbeat_stopped=True, original_lease_completed=True)
    except Exception as error:
        receipt['reason'] = str(error) if type(error) is ValueError and str(error).startswith('PHASE_') else 'PHASE_WORKER_PROOF_UNAVAILABLE'
    sealed, checksum = _seal('worker', job['id'], receipt)
    with transaction() as conn:
        conn.execute('UPDATE model_lab_phase_worker_receipts SET status=%s,receipt=%s,receipt_sha256=%s WHERE job_id=%s AND intent_sha256=%s AND status=\'started\'', (receipt['status'], sealed, checksum, job['id'], digest(intent)))


def _worker_proof(conn, phase, job):
    record = conn.execute('SELECT * FROM model_lab_phase_worker_receipts WHERE job_id=%s', (job['id'],)).fetchone()
    if not record or record['status'] == 'started': return None
    require(record['status'] == 'completed' and record['phase_intent_id'] == phase['id']
        and digest(record['intent']) == record['intent_sha256'], 'PHASE_WORKER_INCOMPLETE')
    proof = _open(record, 'worker', job['id']); original = record['intent']
    require(proof['status'] == 'completed' and proof['intent_sha256'] == record['intent_sha256']
        and original['source_sha256'] == phase['intent']['source_sha256'] and original['payload_sha256'] == digest(job['payload'])
        and proof['result_sha256'] == digest(job['result']) and proof['output_text_sha256'] == digest(job['output_text']), 'PHASE_WORKER_PROOF_CHANGED')
    # Original raw token is not stored in phase metadata; resolve the canonical
    # inference intent, and recheck its hash against the retained lease identity.
    attempt = conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()
    require(attempt and hashlib.sha256(attempt['lease_token'].encode()).hexdigest() == original['lease_token_sha256'], 'PHASE_WORKER_TOKEN_CHANGED')
    _closed_job(conn, job, original | {'_lease_token': attempt['lease_token']})
    return {'receipt_sha256': record['receipt_sha256'], 'intent_sha256': record['intent_sha256'],
            'lease_id': original['lease_id'], 'payload_sha256': original['payload_sha256']}


def _completed_unit(conn, phase, job):
    require(_job_context(conn, job)['id'] == phase['id'], 'PHASE_CANONICAL_UNIT_CHANGED')
    worker = _worker_proof(conn, phase, job)
    if worker is None: return None
    intent = phase['intent']; expected = intent['expected']; scope = intent['scope']
    if phase['phase'] == 'media':
        from .model_lab_production_jobs import canonical_child_receipt
        child = canonical_child_receipt(conn, job['id'], job['workspace_id'])
        require(child['settings_digest'] == expected['settings_digest'] and child['prompt_digest'] == expected['prompt_digest'], 'PHASE_MEDIA_SETTINGS_CHANGED')
        purge = conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s', (job['id'],)).fetchone()
        if not purge or purge['state'] != 'done': return None
        require(purge['workspace_id']==job['workspace_id']and purge['route']==job['payload']['route']
            and type(purge['attempts'])is int and purge['attempts']>=1 and purge['last_error_class']is None
            and purge['updated_at']>=phase['created_at']and purge['updated_at']>=job['updated_at'],
            'PHASE_RUNTIME_PURGE_ACK_LINEAGE_CHANGED')
        purge_identity={key:purge[key]for key in ['job_id','workspace_id','route','state','attempts','last_error_class']}
        purge_identity['acknowledged_at']=purge['updated_at'].isoformat()
        return {'worker': worker, 'canonical_child_sha256': digest(child), 'output_sha256': child['output_sha256'],
            'asset_id':child['asset_id'],'output_size_bytes':child['output_size_bytes'],
            'runtime_purge_ack_sha256':digest(purge_identity),
            'runtime_purge_acknowledged': True}
    from services.model_lab.agent_jobs import parse
    decision = parse(job['output_text'], expected['role'])
    if 'experiment_id' in scope:
        event = conn.execute("SELECT id,detail FROM model_lab_events WHERE experiment_id=%s AND role=%s AND kind='task_update' AND detail->>'status'='completed' AND detail->'evidence'->>'canonical_job_id'=%s ORDER BY id DESC LIMIT 1", (scope['experiment_id'], expected['role'], job['id'])).fetchone()
        require(event and event['detail']['evidence']['decision_sha256'] == digest(decision), 'PHASE_AGENT_DECISION_COMMIT_MISSING')
        decision_source = {'event_id': event['id'], 'event_sha256': digest(event['detail'])}
    else:
        call = conn.execute('SELECT * FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s', (scope['run_id'], expected['slot'])).fetchone()
        require(call and call['decision'] == decision and call['decision_sha256'] == digest(decision)
            and call['attempt_id'] == scope['attempt_id'], 'PHASE_AGENT_DECISION_COMMIT_MISSING')
        decision_source = {'decision_sha256': call['decision_sha256']}
    return {'worker': worker, 'decision_sha256': digest(decision), 'decision_source': decision_source,
            'client_cleanup_completed': True, 'planning_lane_cleanup_included': False}


def _verify_retained_output(evidence, intent):
    if intent['phase']!='media':return
    from . import assets
    with transaction()as conn:
        asset=assets.get_asset(conn,intent['scope']['workspace_id'],evidence['asset_id'])
    require(type(evidence['output_size_bytes'])is int and 0<evidence['output_size_bytes']<=intent['expected']['max_output_bytes']
        and asset['size_bytes']==evidence['output_size_bytes']and asset['checksum']==evidence['output_sha256'],
        'PHASE_RETAINED_OUTPUT_ENVELOPE_CHANGED')
    # Decrypt/materialize/hash outside workspace/parent locks; heartbeat remains
    # able to renew. Recheck canonical identity and authority after this I/O.
    with assets.plaintext(asset)as path:
        with path.open('rb')as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
        require(path.stat().st_size==evidence['output_size_bytes']and checksum==evidence['output_sha256'],
            'PHASE_RETAINED_OUTPUT_BYTES_CHANGED')


def incomplete(ticket, reason='PHASE_PARENT_INTERRUPTED'):
    if ticket is None: return
    receipt = {'schema_version': SCHEMA, 'status': 'incomplete', 'intent_sha256': digest(ticket.intent),
        'reason': reason, 'pipeline_wall_seconds': None, 'gpu_seconds': None, 'operating_cost_usd': None}
    sealed, checksum = _seal('phase', ticket.id, receipt)
    with transaction() as conn:
        conn.execute("UPDATE model_lab_phase_intents SET status='incomplete',receipt=%s,receipt_sha256=%s WHERE id=%s AND status='started' AND intent_sha256=%s", (sealed, checksum, ticket.id, digest(ticket.intent)))


def finish(ticket, job_id, guard):
    """Observe only original cleanup; never dispatch/purge or backfill later."""
    if ticket is None: return None
    deadline = time.monotonic()+ticket.profile['cleanup_wait_seconds']
    try:
        while True:
            guard()
            require(digest(ticket.row['lease_token'])==ticket.intent['parent_lease_sha256']
                and ticket.row['worker_id']==ticket.intent['parent_worker_id'],'PHASE_ORIGINAL_PARENT_LEASE_CHANGED')
            require(profile() is not None and profile()[0] == ticket.intent['profile_sha256'], 'PHASE_PROFILE_CHANGED')
            require(process_identity() == ticket.intent['process'] and source_digest() == ticket.intent['source_sha256'], 'PHASE_PROCESS_OR_SOURCE_CHANGED')
            with transaction() as conn:
                _authority(conn, ticket.row, ticket.intent['scope'])
                phase = conn.execute('SELECT * FROM model_lab_phase_intents WHERE id=%s', (ticket.id,)).fetchone()
                require(phase and phase['status'] == 'started' and phase['intent'] == ticket.intent, 'PHASE_ORIGINAL_INTENT_NOT_OPEN')
                job = conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s', (job_id, ticket.intent['scope']['workspace_id'])).fetchone()
                require(job and job['state'] == 'completed', 'PHASE_ORIGINAL_JOB_NOT_COMPLETED')
                evidence = _completed_unit(conn, phase, job)
            if evidence is not None:
                _verify_retained_output(evidence,ticket.intent)
                guard()
                with transaction()as conn:
                    _authority(conn,ticket.row,ticket.intent['scope'])
                    phase=conn.execute('SELECT * FROM model_lab_phase_intents WHERE id=%s',(ticket.id,)).fetchone()
                    job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s',(job_id,ticket.intent['scope']['workspace_id'])).fetchone()
                    require(phase and phase['status']=='started'and phase['intent']==ticket.intent
                        and _completed_unit(conn,phase,job)==evidence,'PHASE_POST_IO_CANONICAL_CHANGED')
                    end = time.monotonic_ns(); seconds = (end-ticket.start_ns)/1e9
                    require(ticket.start_ns == ticket.intent['start_ns'] and 0 < seconds <= ticket.profile['max_phase_wall_seconds'], 'PHASE_CLOCK_OR_WALL_CAP')
                    from .model_lab_budget_schedule import PHASE_METHODS
                    method, unit_scope = PHASE_METHODS[phase['phase']]
                    receipt = {'schema_version': SCHEMA, 'status': 'completed', 'intent_sha256': phase['intent_sha256'],
                        'job_id': job_id, 'phase': phase['phase'], 'scope': ticket.intent['scope'],
                        'source_sha256': ticket.intent['source_sha256'], 'profile_sha256': ticket.intent['profile_sha256'],
                        'process': ticket.intent['process'], 'start_ns': ticket.start_ns, 'end_ns': end,
                        'pipeline_wall_seconds': seconds, 'method_id': method, 'unit_scope': unit_scope,
                        'includes_queue_cpu_idle': True, 'gpu_seconds': None, 'operating_cost_usd': None,
                        'quality_qualified': False, 'release_qualified': False, 'evidence': evidence}
                    sealed, checksum = _seal('phase', ticket.id, receipt)
                    selected=profile()
                    require(selected and selected[0]==ticket.intent['profile_sha256']
                        and process_identity()==ticket.intent['process']and source_digest()==ticket.intent['source_sha256']
                        and 0<(time.monotonic_ns()-ticket.start_ns)/1e9<=ticket.profile['max_phase_wall_seconds'],
                        'PHASE_POST_IO_CLOCK_PROFILE_OR_SOURCE_CHANGED')
                    _authority(conn,ticket.row,ticket.intent['scope'])
                    conn.execute("UPDATE model_lab_phase_intents SET status='completed',job_id=%s,receipt=%s,receipt_sha256=%s WHERE id=%s AND status='started'", (job_id, sealed, checksum, ticket.id))
                    return receipt
            if time.monotonic() >= deadline: raise ValueError('PHASE_CLEANUP_ACK_TIMEOUT')
            time.sleep(.1)
    except Exception as error:
        reason = str(error) if type(error) is ValueError and str(error).startswith('PHASE_') else 'PHASE_PARENT_OR_PROOF_UNAVAILABLE'
        if reason=='PHASE_PARENT_OR_PROOF_UNAVAILABLE':reason+=':'+type(error).__name__
        incomplete(ticket, reason)
        return None


def finish_media(tickets, observed, guard):
    for key, ticket in list(tickets.items()):
        child = observed.get('jobs', {}).get(key)
        if child and child['state'] == 'completed':
            receipt=finish(ticket, child['id'], guard); del tickets[key]
            require(receipt is not None, 'PHASE_MEDIA_CLEANUP_NOT_ACKNOWLEDGED')


def resolve(conn, job_id, *, phase, scope_digest, campaign_id=None, head_epoch=None):
    """Read-only canonical phase context, not a caller-labelled measurement."""
    record = conn.execute('SELECT * FROM model_lab_phase_intents WHERE job_id=%s', (job_id,)).fetchone()
    require(record and record['status'] == 'completed' and record['phase'] == phase, 'POWER_BUDGET_PHASE_RECEIPT_REQUIRED:'+phase)
    require(digest(record['intent']) == record['intent_sha256'], 'PHASE_INTENT_DIGEST_CHANGED')
    receipt = _open(record, 'phase', record['id'])
    require(receipt['status'] == 'completed' and receipt['intent_sha256'] == record['intent_sha256']
        and receipt['source_sha256'] == source_digest(), 'PHASE_RECEIPT_SOURCE_OR_INTENT_CHANGED')
    require(receipt['scope'] == record['intent']['scope'] and receipt['profile_sha256'] == record['profile_sha256']
        and (campaign_id is None or receipt['scope']['campaign_id'] == campaign_id)
        and (head_epoch is None or receipt['scope']['head_epoch'] == head_epoch), 'PHASE_RECEIPT_CAMPAIGN_CHANGED')
    job = conn.execute('SELECT * FROM jobs WHERE id=%s', (job_id,)).fetchone()
    from .retention import expired
    require(job and not expired(job)and not job['payload'].get('content_removed'),'PHASE_ORIGINAL_CONTENT_EXPIRED')
    require(job and job['payload'].get('model_lab_campaign_budget_scope_digest') == scope_digest, 'POWER_BUDGET_ACCEPTED_CALIBRATION_SCOPE')
    evidence = _completed_unit(conn, record, job)
    require(evidence is not None and evidence == receipt['evidence'], 'PHASE_CANONICAL_PROOF_CHANGED')
    _verify_retained_output(evidence,record['intent'])
    from .model_lab_budget_schedule import PHASE_METHODS
    method, unit_scope = PHASE_METHODS[phase]
    require(receipt['method_id'] == method and receipt['unit_scope'] == unit_scope
        and receipt['pipeline_wall_seconds'] == (receipt['end_ns']-receipt['start_ns'])/1e9
        and 0 < receipt['pipeline_wall_seconds'] <= record['intent']['max_phase_wall_seconds'], 'PHASE_RECEIPT_BOUNDARY_CHANGED')
    return {'job_id': job_id, 'phase': phase, 'receipt_id': record['id'],
        'receipt_sha256': record['receipt_sha256'], 'profile_sha256': record['profile_sha256'],
        'value': receipt['pipeline_wall_seconds'], 'method_id': method, 'unit_scope': unit_scope,
        'context': record['intent']['scope'], 'quality_qualified': False, 'release_qualified': False}


def public_summary(conn,row):
    """Authenticated historical clock facts only; no locks or artifact I/O."""
    from .model_lab_budget_schedule import PHASE_METHODS
    from .retention import expired
    records=conn.execute('SELECT * FROM model_lab_phase_intents WHERE owner_key=%s AND workspace_id=%s ORDER BY created_at,id LIMIT 11',
        ('experiment:'+row['id'],row['workspace_id'])).fetchall()
    summary={'schema_version':'tulshe-model-lab-phase-summary-v1','status':'recorded'if records else'unrecorded',
        'records':[],'quality_qualified':False,'gpu_busy_measured':False,'operating_cost_measured':False}
    roles={'master','data_developer','training_developer','evaluation_developer','data_verifier','training_verifier','evaluation_verifier'}
    for record in records[:11]:
        phase=record['phase'];intent=record['intent'];expected=intent.get('expected',{})
        role=expected.get('role')if expected.get('role')in roles else None
        variant=expected.get('variant')if expected.get('variant')in{'baseline','candidate'}else None
        item={'phase':phase,'label':(variant.title()+' video')if variant else((role.replace('_',' ').capitalize()+' agent')if role else'Agent call'),
            'role':role,'variant':variant,'status':'unavailable','wall_seconds':None,
            'scope':PHASE_METHODS[phase][1],'budget_qualified':False}
        try:
            require(digest(intent)==record['intent_sha256']and intent['scope']==_scope(row)
                and intent['owner_key']==record['owner_key']and record['phase']==intent['phase'],'PHASE_SUMMARY_IDENTITY')
            collection=conn.execute('SELECT * FROM model_lab_phase_collections WHERE profile_sha256=%s',(record['profile_sha256'],)).fetchone()
            attested=crypto.open_json(collection['attestation'],context='model-lab-phase-profile:'+record['profile_sha256'])
            require(attested=={'profile_sha256':record['profile_sha256'],'profile':collection['profile']}
                and digest(collection['profile'])==intent['profile_content_sha256']
                and collection['profile']['scope']==intent['scope']
                and collection['profile']['source_sha256']==intent['source_sha256'],'PHASE_SUMMARY_PROFILE')
            job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s',(record['job_id'],row['workspace_id'])).fetchone()if record['job_id']else None
            if record['status']=='started':
                if (row['status']=='running'and source_digest()==intent['source_sha256']
                    and datetime.fromisoformat(collection['profile']['expires_at'].replace('Z','+00:00'))>now()
                    and (job is None or job['state']in{'queued','processing','completed'})):item['status']='pending'
            elif record['status']=='completed':
                receipt=_open(record,'phase',record['id'])
                require(job and job['state']=='completed'and not expired(job)and not job['payload'].get('content_removed')
                    and receipt['status']=='completed'and receipt['intent_sha256']==record['intent_sha256']
                    and receipt['profile_sha256']==record['profile_sha256']and receipt['source_sha256']==intent['source_sha256']
                    and receipt['scope']==intent['scope']and receipt['job_id']==job['id']
                    and receipt['phase']==phase and receipt['method_id']==PHASE_METHODS[phase][0]
                    and receipt['unit_scope']==PHASE_METHODS[phase][1]
                    and type(receipt['pipeline_wall_seconds'])in{int,float}and math.isfinite(receipt['pipeline_wall_seconds'])
                    and type(receipt['start_ns'])is int and type(receipt['end_ns'])is int
                    and receipt['process']==intent['process']
                    and receipt['pipeline_wall_seconds']==(receipt['end_ns']-receipt['start_ns'])/1e9
                    and receipt['start_ns']==intent['start_ns']and 0<receipt['pipeline_wall_seconds']<=intent['max_phase_wall_seconds']
                    and receipt['evidence']['worker']==_worker_proof(conn,record,job),'PHASE_SUMMARY_COMPLETED_PROOF')
                item.update(status='measured',wall_seconds=receipt['pipeline_wall_seconds'])
        except Exception:pass # A damaged/expired receipt is unavailable, never a fabricated zero.
        summary['records'].append(item)
    return summary
