"""Workspace-scoped curriculum setup and server-verified import registration.

No route accepts a filesystem path, arbitrary evidence, completion flag or
publication decision. Actual execution still needs separately qualified native
recipes; creating a campaign never starts a model.
"""
from copy import deepcopy
import base64
import os
import hashlib
import json
import math
from pathlib import Path
import re
import stat
from zipfile import BadZipFile
from fastapi import HTTPException

from . import config, model_lab
from .db import audit, digest, jsonb, uid
from .errors import fail
from services.model_lab import curriculum as definitions

ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$')


def _public(row, receipts):
    state = definitions.derive(receipts)
    imported = next((r['content'] for r in receipts if r['kind'] == 'dataset_import'), None)
    from services.model_lab import review_packets
    packet = review_packets.summary(_dataset_root(), state['dataset_manifest_digest'], row['id']) if state['dataset_manifest_digest'] else None
    return {key: row[key] for key in ('id', 'request_id', 'dataset_id', 'config_sha256', 'created_at')} | state | {
        'dataset_counts': imported.get('splits') if imported else None,
        'review_packet': packet,
        'resource_profiles': [{key:r['content'][key] for key in ('config_digest','image_digest','executor_digest','engine_digest','trial_id','recipe_digest','matrix_digest','updates','measurements') if key in r['content']}
            for r in receipts if r['kind']=='resource_profile' and r['source']=='native_controller' and r['content'].get('status')=='verified'],
        'receipts': [{key: r[key] for key in ('kind', 'slot', 'content_sha256')} for r in receipts]}


def _dataset_root():
    return Path(os.environ.get('TULSHE_KUBRIC_DATA_ROOT', str(config.DATA_ROOT / 'datasets' / 'kubric5d')))


def review_packet(conn, request, campaign_id):
    from services.model_lab import review_packets
    _, workspace = model_lab.scope(conn, request)
    row = _find(conn, campaign_id, workspace['id'])
    imported = next((r['content'] for r in _receipts(conn, row['id']) if r['kind'] == 'dataset_import'), None)
    if not imported: fail(404, 'model_lab_review_packet_unavailable', 'No verified source-review packet is recorded for this campaign.')
    try: return review_packets.read(_dataset_root(), imported['manifest_digest'])
    except (OSError, ValueError, KeyError, TypeError, BadZipFile):
        fail(404, 'model_lab_review_packet_unavailable', 'The source-review packet cannot be verified.')


def _receipts(conn, ident):
    return conn.execute('SELECT kind,slot,source,content,content_sha256 FROM model_lab_curriculum_receipts WHERE campaign_id=%s ORDER BY created_at,id', (ident,)).fetchall()


def _find(conn, ident, workspace):
    row = conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s AND workspace_id=%s FOR UPDATE', (ident, workspace)).fetchone()
    if not row: fail(404, 'model_lab_campaign_not_found', 'This campaign is unavailable in the current workspace.')
    return row


def _authorization(conn, user, workspace):
    permitted = workspace['role'] in {'owner', 'admin', 'editor'} and bool(user.get('is_staff'))
    reason = None if permitted else 'A current staff role and workspace editing permission are required.'
    if permitted:
        from .teams import require_stepup
        try: require_stepup(conn, user)
        except HTTPException:
            permitted = False; reason = 'Recent strong authentication is required.'
    return {'can_setup': permitted, 'reason': reason}


def listing(conn, request):
    user, workspace = model_lab.scope(conn, request)
    rows = conn.execute('SELECT * FROM model_lab_campaigns WHERE workspace_id=%s ORDER BY created_at,id', (workspace['id'],)).fetchall()
    by_dataset = {r['dataset_id']: _public(r, _receipts(conn, r['id'])) for r in rows}
    stages = []; predecessor_closed = True
    for index, dataset in enumerate(definitions.DATASETS):
        campaign = by_dataset.get(dataset['id']); derived = campaign or definitions.derive([])
        locked = not predecessor_closed
        stages.append({**dataset, 'order': index + 1, 'status': 'locked' if locked else derived['state'],
            'locked': locked, 'lock_reason': 'The preceding dataset must finish its complete technique matrix and release decision.' if locked else None,
            'campaign': campaign, 'techniques': derived['techniques'], 'prerequisites': derived['prerequisites']})
        predecessor_closed = predecessor_closed and bool(campaign and campaign['closed'])
    return {'schema_version': definitions.SCHEMA, 'authorization': _authorization(conn, user, workspace),
            'policy': definitions.policy(), 'stages': stages}


def create(conn, request, body):
    user, workspace = model_lab.scope(conn, request, write=True)
    if (type(body) is not dict or set(body) != {'request_id', 'dataset_id'}
        or type(body['request_id']) is not str or not ID.fullmatch(body['request_id'])
        or type(body['dataset_id']) is not str
        or body['dataset_id'] not in {row['id'] for row in definitions.DATASETS}):
        fail(422, 'model_lab_campaign_invalid', 'Use a known dataset and a stable bounded request ID.')
    key = request.headers.get('idempotency-key', '')
    if not ID.fullmatch(key): fail(422, 'idempotency_key_required', 'Use a stable bounded Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('model-lab-curriculum:' + workspace['id'],))
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('model-lab-curriculum-request:' + user['user_id'] + ':' + key,))
    expected = digest({'workspace_id': workspace['id'], **body})
    prior = conn.execute('SELECT * FROM model_lab_campaigns WHERE (operator_id=%s AND idempotency_key=%s) OR (workspace_id=%s AND request_id=%s) FOR UPDATE', (user['user_id'], key, workspace['id'], body['request_id'])).fetchall()
    if prior:
        if (len(prior) != 1 or prior[0]['workspace_id'] != workspace['id'] or prior[0]['request_hash'] != expected
            or prior[0]['operator_id'] != user['user_id'] or prior[0]['idempotency_key'] != key):
            fail(409, 'idempotency_conflict', 'This request identity belongs to another immutable campaign.')
        return _public(prior[0], _receipts(conn, prior[0]['id']))
    current = next(stage for stage in listing(conn, request)['stages'] if stage['id'] == body['dataset_id'])
    if current['locked']: fail(409, 'model_lab_dataset_locked', current['lock_reason'])
    if current['campaign']: fail(409, 'model_lab_campaign_exists', 'Recover the existing immutable campaign from the curriculum listing.')
    policy = definitions.policy(); policy['dataset_id'] = body['dataset_id']
    row = conn.execute('INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
        (uid('campaign'), workspace['id'], user['user_id'], body['dataset_id'], body['request_id'], key, expected, jsonb(policy), digest(policy))).fetchone()
    audit(conn, workspace['id'], user['user_id'], 'model_lab.campaign_created', row['id'], {'dataset_id': body['dataset_id'], 'config_sha256': row['config_sha256']})
    return _public(row, [])


def _append_import(conn, row, manifest):
    """Only invoked after the trusted importer rechecks its private files."""
    if (type(manifest) is not dict or manifest.get('schema_version') != 'tulshe-kubric5d-import-v1'
        or manifest.get('dataset_id') != row['dataset_id'] or manifest.get('status') != 'validated'
        or not definitions.SHA.fullmatch(str(manifest.get('manifest_digest', '')))):
        fail(409, 'model_lab_import_unverified', 'The local dataset import has not passed immutable validation.')
    source = manifest.get('source', {}); validation = manifest.get('validation', {})
    if (type(source) is not dict or type(validation) is not dict or source.get('license') != 'CC-BY-4.0'
        or validation.get('all_media_decoded') is not True
        or validation.get('all_camera_arrays_valid') is not True
        or validation.get('group_disjoint') is not True
        or type(validation.get('exact_media_duplicates_across_splits')) is not int
        or validation['exact_media_duplicates_across_splits'] != 0):
        fail(409, 'model_lab_import_unverified', 'Media, camera arrays, rights and disjoint groups must pass the trusted importer.')
    # Explicit allowlist keeps private paths, prompts and sealed sample IDs out
    # of dashboard/DB public summaries. The source manifest remains private.
    splits = manifest.get('splits', {})
    if type(splits) is not dict or set(splits) != {'train', 'validation', 'test'}:
        fail(409, 'model_lab_import_unverified', 'Independent train, validation and test manifests are required.')
    counts = {}
    for name, entry in splits.items():
        if (type(entry) is not dict or type(entry.get('groups')) is not int or entry['groups'] < 1
            or type(entry.get('records')) is not int or entry['records'] < entry['groups']
            or not definitions.SHA.fullmatch(str(entry.get('sha256', '')))):
            fail(409, 'model_lab_import_unverified', 'The local split manifest is incomplete.')
        counts[name] = {key: entry[key] for key in ('groups', 'records', 'sha256')}
    content = {'status': 'verified', 'dataset_id': row['dataset_id'],
        'manifest_digest': manifest['manifest_digest'], 'splits': counts,
        'license': source['license'], 'archive_sha256': source.get('sha256'),
        'release_qualified': False,
        'limitations': ['Provisional development splits; release power and perceptual duplicate audit remain unqualified.']}
    previous = conn.execute("SELECT * FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='dataset_import' AND slot='import'", (row['id'],)).fetchone()
    if previous:
        if previous['content_sha256'] != digest(content): fail(409, 'model_lab_import_conflict', 'The campaign already binds a different immutable dataset import.')
        return
    conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,'dataset_import','import','importer',%s,%s)",
                 (uid('curriculum_receipt'), row['id'], jsonb(content), digest(content)))


def register_import_from_root(conn, campaign_id, root, import_id, *, workspace_id, operator_id):
    """Trusted operator/CLI integration. Never register caller-provided summaries."""
    row = _find(conn, campaign_id, workspace_id)
    if not conn.execute("SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND m.workspace_id=%s AND m.role IN ('owner','admin','editor')", (operator_id, workspace_id)).fetchone():
        fail(403, 'operator_required', 'A current staff operator with workspace editing permission must register the import.')
    if row['dataset_id'] != definitions.DATASETS[0]['id'] or not definitions.SHA.fullmatch(str(import_id)):
        fail(422, 'model_lab_import_invalid', 'Only a checksum-identified Kubric import is currently supported.')
    from ml.ltx_lab import kubric
    manifest = kubric.verify_import(Path(root), import_id)
    if manifest.get('import_id') != import_id: fail(409, 'model_lab_import_changed', 'The imported manifest identity changed.')
    _append_import(conn, row, manifest)
    audit(conn, workspace_id, operator_id, 'model_lab.dataset_import_registered', row['id'], {'dataset_id': row['dataset_id'], 'import_id': import_id, 'manifest_digest': manifest['manifest_digest']})
    return _public(row, _receipts(conn, row['id']))


def register_import(conn, request, campaign_id, body):
    user, workspace = model_lab.scope(conn, request, write=True)
    if (type(body) is not dict or set(body) != {'request_id', 'import_id'}
        or type(body['request_id']) is not str or not ID.fullmatch(body['request_id'])
        or not definitions.SHA.fullmatch(str(body['import_id']))):
        fail(422, 'model_lab_import_invalid', 'Use a stable request ID and the verified local import ID.')
    key = request.headers.get('idempotency-key', '')
    if not ID.fullmatch(key): fail(422, 'idempotency_key_required', 'Use a stable bounded Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('model-lab-curriculum:' + workspace['id'],))
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('model-lab-curriculum-request:' + user['user_id'] + ':' + key,))
    row = _find(conn, campaign_id, workspace['id'])
    expected = digest({'workspace_id': workspace['id'], 'campaign_id': row['id'], **body})
    prior = conn.execute('SELECT * FROM model_lab_curriculum_operations WHERE (operator_id=%s AND idempotency_key=%s) OR (campaign_id=%s AND request_id=%s) FOR UPDATE', (user['user_id'], key, campaign_id, body['request_id'])).fetchall()
    if prior:
        if (len(prior) != 1 or prior[0]['campaign_id'] != campaign_id or prior[0]['request_hash'] != expected
            or prior[0]['operator_id'] != user['user_id'] or prior[0]['idempotency_key'] != key):
            fail(409, 'idempotency_conflict', 'This registration identity belongs to a different immutable import.')
        return _public(row, _receipts(conn, row['id']))
    # No HTTP-controlled path, URL, artifact payload or status is accepted.
    root = _dataset_root()
    try:
        result = register_import_from_root(conn, campaign_id, root, body['import_id'], workspace_id=workspace['id'], operator_id=user['user_id'])
        conn.execute('INSERT INTO model_lab_curriculum_operations(id,campaign_id,operator_id,request_id,idempotency_key,request_hash,result_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s)',
            (uid('curriculum_operation'), campaign_id, user['user_id'], body['request_id'], key, expected,
             digest({'campaign_id': campaign_id, 'import_id': body['import_id'], 'manifest_digest': result['dataset_manifest_digest']})))
        return result
    except (OSError, ValueError, ImportError):
        fail(409, 'model_lab_import_unavailable', 'The server-owned local import cannot yet be independently verified.')


def _private_record(path):
    """Read an operator-owned proof without following symlinks or public files."""
    path = Path(path).absolute()
    if path.resolve() != path: raise ValueError('CURRICULUM_PRIVATE_PROOF_PATH')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        metadata = os.fstat(descriptor)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077 or metadata.st_nlink != 1
            or not 0 < metadata.st_size <= 1048576):
            raise ValueError('CURRICULUM_PRIVATE_PROOF_FILE')
        raw = os.read(descriptor, metadata.st_size + 1)
        current = os.fstat(descriptor)
        if (len(raw) != metadata.st_size or current.st_mtime_ns != metadata.st_mtime_ns
            or current.st_size != metadata.st_size): raise ValueError('CURRICULUM_PRIVATE_PROOF_CHANGED')
    finally:
        os.close(descriptor)
    value = json.loads(raw)
    if type(value) is not dict: raise ValueError('CURRICULUM_PRIVATE_PROOF_SCHEMA')
    return value, hashlib.sha256(raw).hexdigest()


def _operator_campaign(conn, campaign_id, workspace_id, operator_id):
    row = _find(conn, campaign_id, workspace_id)
    if not conn.execute("SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND m.workspace_id=%s AND m.role IN ('owner','admin','editor')", (operator_id, workspace_id)).fetchone():
        fail(403, 'operator_required', 'A current staff operator with workspace editing permission is required.')
    return row


def register_native_profile_from_files(conn, campaign_id, intent_path, receipt_path, *, workspace_id, operator_id):
    """Local operator bridge for actual bounded native qualification only.

    These files originate in the trusted controller runner. No public route can
    register them, and the registry does not infer technique/production readiness
    from a successful engineering update. The controller remains responsible for
    the native process, locks, receipt authenticity and profile restoration.
    """
    row = _operator_campaign(conn, campaign_id, workspace_id, operator_id)
    imported = next((r['content'] for r in _receipts(conn, row['id']) if r['kind'] == 'dataset_import'), None)
    if not imported: fail(409, 'model_lab_import_required', 'Register the independently checked local import first.')
    intent, intent_sha = _private_record(intent_path); proof, proof_sha = _private_record(receipt_path)
    keys = ('dataset_digest', 'config_digest', 'image_digest', 'executor_digest', 'engine_digest',
            'base_revision', 'device', 'gpu_uuid', 'native_action_id')
    if (intent.get('schema_version') != 'tulshe-ltx-campaign-probe-intent-v1'
        or proof.get('schema_version') != 'tulshe-ltx-campaign-probe-receipt-v1'
        or proof.get('status') != 'completed' or proof.get('intent_sha256') != intent_sha
        or any(key not in intent or proof.get(key) != intent[key] for key in keys)
        or intent.get('dataset_digest') != imported['manifest_digest']
        or intent.get('base_revision') != definitions.POLICY['base_revision']
        or type(intent.get('device')) is not int or intent['device'] != 4
        or not re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', str(intent.get('gpu_uuid', '')))
        or not ID.fullmatch(str(intent.get('native_action_id', '')))
        or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(intent.get('image_digest', '')))
        or any(not definitions.SHA.fullmatch(str(intent.get(key, ''))) for key in ('dataset_digest','config_digest','executor_digest','engine_digest'))):
        fail(409, 'model_lab_profile_unverified', 'The completed native proof must match the admitted intent, dataset, runtime and physical A100 4.')
    qualification = proof.get('qualification', {}); measurements = proof.get('measurements', {}); custody = proof.get('custody', {})
    if any(type(value) is not dict for value in (qualification,measurements,custody)):
        fail(409, 'model_lab_profile_unverified', 'The native qualification proof is incomplete.')
    finite_positive = lambda value: type(value) in {int, float} and math.isfinite(value) and value > 0
    gradients = qualification.get('grad_norms')
    if (type(qualification.get('updates')) is not int or not 0 < qualification['updates'] <= 2000
        or type(qualification.get('trainable_parameters')) is not int or qualification['trainable_parameters'] <= 0
        or not definitions.SHA.fullmatch(str(qualification.get('adapter_sha256', '')))
        or not finite_positive(qualification.get('adapter_delta_l2')) or qualification.get('all_finite') is not True
        or type(gradients) is not list or len(gradients) != qualification['updates'] or not all(finite_positive(v) for v in gradients)
        or not finite_positive(measurements.get('elapsed_seconds'))
        or type(measurements.get('peak_vram_bytes')) is not int or not 0 < measurements['peak_vram_bytes'] <= 80 * 1024**3
        or any(custody.get(key) is not True for key in ('mutex_held_through_cuda_drain','drain_confirmed','prior_profile_restored'))):
        fail(409, 'model_lab_profile_unverified', 'Finite real updates, measured resources and confirmed CUDA drain/restoration are required.')
    content = {'status': 'verified', 'dataset_digest': imported['manifest_digest'],
        'intent_sha256': intent_sha, 'proof_sha256': proof_sha,
        'config_digest': intent['config_digest'], 'image_digest': intent['image_digest'],
        'executor_digest': intent['executor_digest'], 'engine_digest': intent['engine_digest'],
        'device': 4, 'native_action_id': intent['native_action_id'],
        'updates': qualification['updates'], 'measurements': {key: measurements[key] for key in ('elapsed_seconds','peak_vram_bytes')},
        'production_qualified': False, 'matrix_completed': False}
    for key in ('recipe_digest','matrix_digest'):
        if key in intent:
            if not definitions.SHA.fullmatch(str(intent[key])): fail(409, 'model_lab_profile_unverified', 'The native recipe identity is invalid.')
            content[key] = intent[key]
    if 'trial_id' in intent:
        if not re.fullmatch(r'S\d{2}', str(intent['trial_id'])): fail(409, 'model_lab_profile_unverified', 'The native comparison identity is invalid.')
        content['trial_id'] = intent['trial_id']
    if _private_record(intent_path)[1] != intent_sha or _private_record(receipt_path)[1] != proof_sha:
        fail(409, 'model_lab_profile_changed', 'The private native proof changed during registration.')
    slot = 'native-qualification:' + intent['config_digest']
    prior = conn.execute("SELECT * FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='resource_profile' AND slot=%s", (row['id'],slot)).fetchone()
    if prior:
        if prior['content_sha256'] != digest(content): fail(409, 'model_lab_profile_conflict', 'This campaign already records a different immutable qualification proof.')
    else:
        conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,'resource_profile',%s,'native_controller',%s,%s)",
                     (uid('curriculum_receipt'), row['id'], slot, jsonb(content), digest(content)))
        audit(conn, workspace_id, operator_id, 'model_lab.native_qualification_registered', row['id'], {'proof_sha256': proof_sha, 'native_action_id': intent['native_action_id']})
    return _public(row, _receipts(conn, row['id']))


def require_training_ready(conn, campaign_id, *, workspace_id, comparison_id, dataset_digest, matrix_digest, recipe_digest):
    """Admission fence for a future qualified campaign runner; no side effects.

    The prerequisite qualification runner intentionally has a separate bounded
    authority. It does not invoke this function or complete training comparisons.
    """
    row = _find(conn, campaign_id, workspace_id); receipts = _receipts(conn, row['id'])
    state = definitions.derive(receipts)
    if state['closed']: fail(409, 'model_lab_campaign_closed', 'This immutable campaign has already closed.')
    # Recheck predecessors even for an already admitted campaign; public setup
    # is not a substitute for execution authority.
    index = next(i for i, dataset in enumerate(definitions.DATASETS) if dataset['id']==row['dataset_id'])
    for dataset in definitions.DATASETS[:index]:
        previous = conn.execute('SELECT id FROM model_lab_campaigns WHERE workspace_id=%s AND dataset_id=%s', (workspace_id, dataset['id'])).fetchone()
        if not previous or not definitions.derive(_receipts(conn, previous['id']))['closed']:
            fail(409, 'model_lab_dataset_locked', 'The preceding dataset is not closed.')
    missing = [p['id'] for p in state['prerequisites'] if p['status'] != 'completed']
    if missing: fail(409, 'model_lab_campaign_unqualified', 'Required executed prerequisites are missing: '+', '.join(missing)+'.')
    matrix = next((r['content'] for r in receipts if r['kind']=='matrix_freeze' and r['content'].get('matrix_digest')==matrix_digest), None)
    if (not matrix or state['dataset_manifest_digest'] != dataset_digest or matrix['dataset_digest'] != dataset_digest
        or not any(s['id']==comparison_id and s['recipe_digest']==recipe_digest for s in matrix['comparisons'])):
        fail(409, 'model_lab_campaign_recipe_changed', 'This comparison does not match the frozen dataset, matrix and recipe.')
    activation = _effective_native_activation(row, receipts, recipe_digest)
    return {'campaign_id': row['id'], 'dataset_id': row['dataset_id'], 'dataset_digest': dataset_digest,
            'matrix_digest': matrix_digest, 'recipe_digest': recipe_digest, 'comparison_id': comparison_id,
            'native_activation_sha256': activation['content_sha256'], 'runtime': activation['content']['authorization']['manifest']['runtime']}


def native_activation_source_digest():
    """Bind admission and the reviewed execution source without starting CUDA."""
    root=Path(__file__).resolve().parents[2]
    names=['services/api/model_lab_curriculum.py','services/model_lab/curriculum.py',
           'ml/ltx_lab/campaign.py','ml/ltx_lab/campaign_engine.py','infra/gpu/ltx_campaign_probe.py']
    return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})


def _native_activation_authority():
    """Operator configuration is separate from immutable campaign defaults."""
    supplied=os.environ.get('TULSHE_MODEL_LAB_CURRICULUM_AUTHORITY_FILE')
    if not supplied: raise ValueError('ACTIVATION_AUTHORITY_UNAVAILABLE')
    authority,checksum=_private_record(supplied)
    if (set(authority)!={'schema_version','allowed','public_key','runtime','proof_root'}
        or authority['schema_version']!='ltx-campaign-activation-authority-v1' or authority['allowed'] is not True):
        raise ValueError('ACTIVATION_AUTHORITY_UNAVAILABLE')
    runtime=authority['runtime']
    if (type(runtime)is not dict or set(runtime)!={'runtime_image_digest','executor_digest','engine_digest','source_digest','base_revision','native_source_revision'}
        or not re.fullmatch(r'sha256:[0-9a-f]{64}',str(runtime['runtime_image_digest']))
        or any(not definitions.SHA.fullmatch(str(runtime[key])) for key in ['executor_digest','engine_digest','source_digest'])
        or runtime['source_digest']!=native_activation_source_digest()
        or runtime['base_revision']!=definitions.POLICY['base_revision']
        or runtime['native_source_revision']!=definitions.POLICY['source_revision']):
        raise ValueError('ACTIVATION_RUNTIME_CHANGED')
    root=Path(__file__).resolve().parents[2]
    if runtime['engine_digest']!=hashlib.sha256((root/'ml/ltx_lab/campaign_engine.py').read_bytes()).hexdigest():
        raise ValueError('ACTIVATION_ENGINE_CHANGED')
    proof_root=Path(authority['proof_root'])
    if (not proof_root.is_absolute() or proof_root.resolve()!=proof_root or not proof_root.is_dir()
        or proof_root.stat().st_uid!=os.getuid() or proof_root.stat().st_mode&0o077):
        raise ValueError('ACTIVATION_PROOF_ROOT')
    return authority,checksum


def _activation_signature(envelope, authority):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if (type(envelope)is not dict or set(envelope)!={'algorithm','manifest','signature'}
        or envelope['algorithm']!='Ed25519' or type(envelope['manifest'])is not dict):
        raise ValueError('ACTIVATION_SIGNATURE')
    try:
        public=Ed25519PublicKey.from_public_bytes(base64.b64decode(authority['public_key'],validate=True))
        raw=json.dumps(envelope['manifest'],sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
        public.verify(base64.b64decode(envelope['signature'],validate=True),raw)
    except Exception as error: raise ValueError('ACTIVATION_SIGNATURE') from error
    return envelope['manifest']


def _activation_proof(authority, checksum):
    if not definitions.SHA.fullmatch(str(checksum)): raise ValueError('ACTIVATION_PROOF_ID')
    value,observed=_private_record(Path(authority['proof_root'])/(checksum+'.json'))
    if observed!=checksum: raise ValueError('ACTIVATION_PROOF_CHANGED')
    return value


def _qualified_execution_profile(authority, checksum, snapshot, matrix):
    """Require signed reviewed profiles and actual full-envelope evidence files.

    The resource-probe schema, its qualification_only flag and its two optimizer
    updates are deliberately insufficient for this contract.
    """
    envelope=_activation_proof(authority,checksum); profile=_activation_signature(envelope,authority)
    resource=matrix.get('execution_envelope')
    if (type(resource)is not dict or set(resource)!={'max_steps','max_wall_seconds','max_storage_bytes','max_peak_vram_bytes','physical_devices'}
        or type(resource['max_steps'])is not int or not 1<=resource['max_steps']<=2000
        or type(resource['max_wall_seconds'])is not int or not 60<=resource['max_wall_seconds']<=7200
        or type(resource['max_storage_bytes'])is not int or not 1024**2<=resource['max_storage_bytes']<=256*1024**3
        or type(resource['max_peak_vram_bytes'])is not int or not 0<resource['max_peak_vram_bytes']<=80*1024**3
        or resource['physical_devices']!=[4]): raise ValueError('ACTIVATION_RESOURCE_ENVELOPE')
    if (profile.get('schema_version')!='ltx-campaign-qualified-execution-profile-v1'
        or profile.get('decision')!='approve' or profile.get('qualification_only')is not False
        or profile.get('runtime')!=snapshot['runtime'] or profile.get('dataset_digest')!=snapshot['dataset_digest']
        or profile.get('matrix_digest')!=snapshot['matrix_digest'] or profile.get('resource_envelope')!=resource
        or profile.get('resource_envelope_digest')!=digest(resource)):
        raise ValueError('ACTIVATION_EXECUTION_PROFILE')
    coverage=profile.get('recipe_qualifications')
    if (type(coverage)is not dict or not coverage or len(coverage)>26
        or not set(snapshot['recipe_digests'])<=set(coverage)
        or any(not definitions.SHA.fullmatch(str(key)) for key in coverage)
        or profile.get('recipe_coverage_digest')!=digest(coverage)):
        raise ValueError('ACTIVATION_RECIPE_COVERAGE')
    for recipe in snapshot['recipe_digests']:
        evidence=_activation_proof(authority,coverage[recipe]); execution=evidence.get('execution',{}); custody=evidence.get('custody',{})
        if (evidence.get('schema_version')!='ltx-campaign-full-execution-evidence-v1'
            or evidence.get('operation')!='full_recipe_envelope_qualification' or evidence.get('state')!='completed'
            or evidence.get('qualification_only')is not False or evidence.get('runtime')!=snapshot['runtime']
            or type(evidence.get('physical_device'))is not int or evidence['physical_device']!=4
            or not ID.fullmatch(str(evidence.get('native_action_id','')))
            or evidence.get('dataset_digest')!=snapshot['dataset_digest'] or evidence.get('matrix_digest')!=snapshot['matrix_digest']
            or evidence.get('recipe_digest')!=recipe or evidence.get('resource_envelope_digest')!=digest(resource)
            or type(execution)is not dict or type(custody)is not dict):
            raise ValueError('ACTIVATION_EXECUTION_EVIDENCE')
        positive=lambda v:type(v)in{int,float}and math.isfinite(v)and v>0
        gradients=execution.get('grad_norms')
        if (type(execution.get('updates'))is not int or execution['updates']!=resource['max_steps']
            or type(gradients)is not list or len(gradients)!=resource['max_steps'] or not all(positive(v)for v in gradients)
            or not positive(execution.get('adapter_delta_l2')) or not definitions.SHA.fullmatch(str(execution.get('adapter_sha256')))
            or not positive(execution.get('elapsed_seconds')) or execution['elapsed_seconds']>resource['max_wall_seconds']
            or type(execution.get('peak_vram_bytes'))is not int or not 0<execution['peak_vram_bytes']<=resource['max_peak_vram_bytes']
            or type(execution.get('output_bytes'))is not int or not 0<execution['output_bytes']<=resource['max_storage_bytes']
            or any(custody.get(key)is not True for key in ['mutex_held_through_cuda_drain','drain_confirmed','prior_profile_restored','bounded_cancellation_verified','recovery_fence_verified'])):
            raise ValueError('ACTIVATION_FULL_ENVELOPE_UNVERIFIED')
    return {'resource_envelope_digest':digest(resource),'recipe_coverage_digest':digest(coverage)}


def _native_activation_decision(row, authorization, authority):
    """Authenticate decision order/scope without consulting qualification files.

    A signed denial remains a fence if its former positive qualification files
    disappear. Likewise a newer allow with broken dependencies cannot uncover
    an older allow. Dependency validation belongs after selecting the epoch.
    """
    claims=_activation_signature(authorization,authority)
    recipes=claims.get('recipe_digests')
    if (claims.get('schema_version')!='ltx-campaign-native-activation-v1'
        or claims.get('campaign_id')!=row['id']or claims.get('workspace_id')!=row['workspace_id']
        or claims.get('campaign_config_sha256')!=row['config_sha256']
        or any(not definitions.SHA.fullmatch(str(claims.get(key,'')))for key in ['dataset_digest','matrix_digest'])
        or type(claims.get('allowed'))is not bool or type(claims.get('epoch'))is not int or not 1<=claims['epoch']<=2**31-1
        or type(recipes)is not list or not 1<=len(recipes)<=26
        or any(type(recipe)is not str or not definitions.SHA.fullmatch(recipe)for recipe in recipes)
        or len(set(recipes))!=len(recipes)):
        raise ValueError('ACTIVATION_DECISION')
    return claims


def _verify_native_activation(row, receipts, authorization, authority):
    claims=_native_activation_decision(row,authorization,authority)
    snapshot=definitions.activation_snapshot(receipts,campaign_id=row['id'],workspace_id=row['workspace_id'],
        campaign_config_sha256=row['config_sha256'],runtime=authority['runtime'],recipe_digests=claims.get('recipe_digests'))
    expected={**snapshot,'allowed':claims['allowed'],'epoch':claims['epoch'],
              'qualified_execution_profile_sha256':claims.get('qualified_execution_profile_sha256'),
              'recipe_coverage_digest':claims.get('recipe_coverage_digest')}
    if claims!=expected: raise ValueError('ACTIVATION_SNAPSHOT_CHANGED')
    runtime=authority['runtime']
    profiles=[r for r in receipts if r['kind']=='resource_profile'and r['source']=='native_controller'
        and r['content'].get('status')=='verified'and r['content'].get('dataset_digest')==snapshot['dataset_digest']
        and r['content'].get('image_digest')==runtime['runtime_image_digest']
        and r['content'].get('device')==4
        and r['content'].get('executor_digest')==runtime['executor_digest']and r['content'].get('engine_digest')==runtime['engine_digest']]
    if not profiles: raise ValueError('ACTIVATION_RUNTIME_PROFILE_MISSING')
    matrix=next(r['content']for r in receipts if r['kind']=='matrix_freeze'and r['content'].get('matrix_digest')==snapshot['matrix_digest'])
    verified=_qualified_execution_profile(authority,claims['qualified_execution_profile_sha256'],snapshot,matrix)
    if verified['resource_envelope_digest']!=claims['resource_envelope_digest']or verified['recipe_coverage_digest']!=claims['recipe_coverage_digest']:
        raise ValueError('ACTIVATION_RESOURCE_COVERAGE_CHANGED')
    return claims


def register_native_activation_from_file(conn, campaign_id, activation_path, *, workspace_id, operator_id):
    """Trusted local-only promotion of one immutable campaign snapshot.

    No HTTP route calls this function. It cannot turn the original policy flag
    on, replace missing prerequisites or promote resource-only GPU probes.
    """
    row=_operator_campaign(conn,campaign_id,workspace_id,operator_id);receipts=_receipts(conn,row['id'])
    try:
        authority,authority_sha=_native_activation_authority()
        authorization,file_sha=_private_record(activation_path)
        claims=_native_activation_decision(row,authorization,authority)
        if claims['allowed']:
            claims=_verify_native_activation(row,receipts,authorization,authority)
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        fail(409,'model_lab_activation_unverified','The trusted activation, complete prerequisites and full qualified execution profile must match.')
    content={'status':'verified'if claims['allowed']else'rejected','authorization':authorization,
        'authority_sha256':authority_sha,'authorization_file_sha256':file_sha,'epoch':claims['epoch'],
        'dataset_digest':claims['dataset_digest'],'matrix_digest':claims['matrix_digest']}
    prior=[r for r in receipts if r['kind']=='native_activation'and r['source']=='native_controller']
    if any(r['content']==content for r in prior): return _public(row,receipts)
    maximum=max((r['content']['epoch']for r in prior if type(r['content'].get('epoch'))is int),default=0)
    if claims['epoch']<=maximum:
        fail(409,'model_lab_activation_epoch_conflict','Use a newer decision epoch; prior activation records remain immutable.')
    if _private_record(activation_path)[1]!=file_sha or _native_activation_authority()[1]!=authority_sha:
        fail(409,'model_lab_activation_changed','The trusted activation changed before registration.')
    conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,'native_activation',%s,'native_controller',%s,%s)",
        (uid('curriculum_receipt'),row['id'],'activation:'+str(claims['epoch']),jsonb(content),digest(content)))
    audit(conn,workspace_id,operator_id,'model_lab.native_activation_recorded',row['id'],{'epoch':claims['epoch'],'allowed':claims['allowed'],'activation_sha256':digest(content)})
    return _public(row,_receipts(conn,row['id']))


def _effective_native_activation(row, receipts, recipe_digest):
    try:
        authority,authority_sha=_native_activation_authority();matching=[]
        for receipt in receipts:
            if receipt['kind']!='native_activation'or receipt['source']!='native_controller':continue
            try:claims=_native_activation_decision(row,receipt['content'].get('authorization'),authority)
            except (OSError,ValueError,KeyError,TypeError,StopIteration):continue
            if recipe_digest in claims['recipe_digests']: matching.append((claims['epoch'],claims,receipt))
        if matching:
            latest=max(item[0]for item in matching)
            selected=[item for item in matching if item[0]==latest]
            # Do not choose between conflicting authentic decisions at one epoch.
            if len({digest(item[1])for item in selected})!=1:
                raise ValueError('ACTIVATION_EPOCH_EQUIVOCATION')
            _,claims,receipt=selected[0]
            if not claims['allowed']:raise ValueError('ACTIVATION_REJECTED')
            if (receipt.get('content_sha256')!=digest(receipt['content'])
                or receipt['content'].get('authority_sha256')!=authority_sha
                or receipt['content'].get('status')!='verified'):
                raise ValueError('ACTIVATION_SELECTED_RECEIPT_CHANGED')
            _verify_native_activation(row,receipts,receipt['content']['authorization'],authority)
            return receipt
    except (OSError,ValueError,KeyError,TypeError,StopIteration):pass
    fail(409,'model_lab_campaign_unqualified','No matching trusted activation covers this recipe and current qualified runtime. Resource probes do not open admission.')


def register_camera_diagnostic_from_file(conn, campaign_id, report_path, *, workspace_id, operator_id):
    """Record an actually failed scorer qualification, never promote it."""
    from ml.ltx_lab import kubric_evaluation as scorer
    from ml.ltx_lab import spec
    row = _operator_campaign(conn, campaign_id, workspace_id, operator_id)
    imported = next((r['content'] for r in _receipts(conn, row['id']) if r['kind'] == 'dataset_import'), None)
    if not imported: fail(409, 'model_lab_import_required', 'Register the verified dataset before its diagnostic.')
    report, report_sha = _private_record(report_path)
    if (report.get('schema_version') != scorer.METHOD or report.get('method_id') != scorer.METHOD
        or report.get('dataset_manifest_digest') != imported['manifest_digest']
        or report.get('evaluator_source_sha256') != spec.file_sha(Path(scorer.__file__))
        or report.get('policy') != scorer.POLICY or report.get('policy_digest') != scorer.digest(scorer.POLICY)
        or report.get('report_digest') != scorer.digest({k:v for k,v in report.items() if k != 'report_digest'})
        or report.get('partial_run') is not False or report.get('source_split') != 'validation_only'
        or report.get('test_records_used') != 0 or report.get('physical_gpu_use') != []
        or report.get('qualification', {}).get('qualified') is not False):
        fail(409, 'model_lab_diagnostic_unverified', 'Only the matching completed, failed camera diagnostic can be registered here.')
    assessment = report.get('assessment', {}).get('assessment', {})
    scores = {}
    for kind in ('known_intrinsics', 'assumed_intrinsics'):
        item = assessment.get(kind, {})
        if (type(item.get('n_scene_groups')) is not int or item['n_scene_groups'] < 2
            or any(type(item.get(key)) not in {int,float} or not math.isfinite(item[key]) or not 0 <= item[key] <= 1
                   for key in ('coverage','pose_success','type_direction_accuracy'))):
            fail(409, 'model_lab_diagnostic_unverified', 'The completed diagnostic lacks independent scene-level assessment.')
        scores[kind] = {key:item[key] for key in ('n_scene_groups','coverage','pose_success','type_direction_accuracy')}
    content = {'status':'blocked', 'dataset_digest':imported['manifest_digest'],
        'diagnostic_sha256':report_sha, 'method_id':scorer.METHOD,
        'evaluator_source_sha256':report['evaluator_source_sha256'], 'assessment':scores,
        'qualified':False, 'test_records_used':0,
        'reason':'The automatic camera scorer failed qualification (about 35% type/direction accuracy). Independent camera/caption review or a better qualified scorer is required before freezing the benchmark.'}
    if _private_record(report_path)[1] != report_sha: fail(409, 'model_lab_diagnostic_changed', 'The diagnostic changed during registration.')
    slot = 'camera-diagnostic:' + report_sha
    prior = conn.execute("SELECT content_sha256 FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='metric_qualification' AND slot=%s", (row['id'],slot)).fetchone()
    if prior:
        if prior['content_sha256'] != digest(content): fail(409, 'model_lab_diagnostic_changed', 'This immutable diagnostic already has another identity.')
    else:
        conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,'metric_qualification',%s,'verifier',%s,%s)",
            (uid('curriculum_receipt'),row['id'],slot,jsonb(content),digest(content)))
        audit(conn,workspace_id,operator_id,'model_lab.camera_diagnostic_failed',row['id'],{'diagnostic_sha256':report_sha})
    return _public(row,_receipts(conn,row['id']))
