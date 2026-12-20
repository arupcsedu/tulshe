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
    packet = campaign_packet_summary(row,state['dataset_manifest_digest']) if state['dataset_manifest_digest'] else None
    return {key: row[key] for key in ('id', 'request_id', 'dataset_id', 'config_sha256', 'created_at','revision','head_epoch','supersedes_campaign_id','revision_reason','is_current')} | state | {
        'dataset_counts': imported.get('splits') if imported else None,
        'review_packet': packet,
        'resource_profiles': [{key:r['content'][key] for key in ('config_digest','image_digest','executor_digest','engine_digest','trial_id','recipe_digest','matrix_digest','updates','new_updates','measurements') if key in r['content']} |
            {'physical_device':r['content'].get('device'),'native_action_id':r['content'].get('native_action_id'),'receipt_sha256':r['content_sha256']}
            for r in receipts if r['kind']=='resource_profile' and r['source']=='native_controller' and r['content'].get('status')=='verified'],
        'receipts': [{key: r[key] for key in ('kind', 'slot', 'content_sha256')} for r in receipts]}


def _dataset_root():
    return Path(os.environ.get('TULSHE_KUBRIC_DATA_ROOT', str(config.DATA_ROOT / 'datasets' / 'kubric5d')))


def review_packet(conn, request, campaign_id):
    from services.model_lab import review_packets
    _, workspace = model_lab.scope(conn, request)
    row = _find(conn, campaign_id, workspace['id'])
    try: return read_campaign_packet(conn,row)
    except (OSError, ValueError, KeyError, TypeError, BadZipFile):
        fail(404, 'model_lab_review_packet_unavailable', 'The source-review packet cannot be verified.')


def _receipts(conn, ident):
    return conn.execute('SELECT kind,slot,source,content,content_sha256 FROM model_lab_curriculum_receipts WHERE campaign_id=%s ORDER BY created_at,id', (ident,)).fetchall()


def _find(conn, ident, workspace, *, lock=True):
    row = conn.execute('SELECT c.*,h.campaign_id AS current_campaign_id,h.epoch AS current_head_epoch,p.entry AS bound_packet_entry,p.zip_sha256 AS bound_packet_sha,(SELECT max(newer.revision)FROM model_lab_campaigns newer WHERE newer.workspace_id=c.workspace_id AND newer.dataset_id=c.dataset_id)AS latest_revision FROM model_lab_campaigns c LEFT JOIN model_lab_curriculum_heads h ON h.workspace_id=c.workspace_id AND h.dataset_id=c.dataset_id LEFT JOIN model_lab_campaign_packets p ON p.campaign_id=c.id WHERE c.id=%s AND c.workspace_id=%s'+(' FOR UPDATE OF c'if lock else''), (ident, workspace)).fetchone()
    if not row: fail(404, 'model_lab_campaign_not_found', 'This campaign is unavailable in the current workspace.')
    row['is_current']=row['current_campaign_id']==row['id']and row['current_head_epoch']==row['head_epoch']and row['revision']==row['latest_revision']
    return row


def require_current(conn,row,*,lock=True):
    from .model_lab_revisions import require_current as check
    return check(conn,row,lock=lock)


def _packet_cache(row,checksum):
    if not ID.fullmatch(row['id'])or not definitions.SHA.fullmatch(str(checksum)):raise ValueError('CAMPAIGN_PACKET_SCOPE')
    return config.DATA_ROOT/'model-lab'/'campaign-review-packets'/row['id']/(checksum+'.zip')


def _read_bound_packet(row):
    from services.model_lab import review_packets
    entry=row.get('bound_packet_entry');checksum=row.get('bound_packet_sha')
    if not entry or entry.get('sha256')!=checksum:raise ValueError('CAMPAIGN_PACKET_BINDING')
    raw=review_packets._read(_packet_cache(row,checksum),review_packets.LIMIT)
    if len(raw)!=entry['size_bytes']or hashlib.sha256(raw).hexdigest()!=checksum:raise ValueError('CAMPAIGN_PACKET_CHANGED')
    return entry,raw


def campaign_packet_summary(row,dataset_digest):
    from services.model_lab import review_packets
    try:
        if row.get('bound_packet_entry'):entry,_=_read_bound_packet(row)
        else:return None
        return {**entry,'url':'/v1/model-lab/curriculum/campaigns/'+row['id']+'/review-packet'}
    except (OSError,ValueError,KeyError,TypeError,BadZipFile):return None


def read_campaign_packet(conn,row):
    from services.model_lab import review_packets
    if row.get('bound_packet_entry'):return _read_bound_packet(row)
    raise ValueError('CAMPAIGN_PACKET_UNAVAILABLE')


def pin_review_packet(conn,row,*,optional=False,_verified_packet=None):
    """Preserve the exact verified ZIP before a revision or source review."""
    from services.model_lab import review_packets
    require_current(conn,row)
    try:
        if row.get('bound_packet_entry'):entry,raw=read_campaign_packet(conn,row)
        elif _verified_packet is not None:entry,raw=_verified_packet
        else:
            imported=next(r['content']for r in _receipts(conn,row['id'])if r['kind']=='dataset_import'and r['source']=='importer'and r['content'].get('status')=='verified')
            entry,raw=review_packets.read(_dataset_root(),imported['manifest_digest'])
    except (OSError,ValueError,KeyError,TypeError,BadZipFile,StopIteration):
        if optional:return None
        fail(404,'model_lab_review_packet_unavailable','The current source-review packet cannot be preserved.')
    if row.get('bound_packet_entry'):return entry
    path=_packet_cache(row,entry['sha256']);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if path.parent.resolve()!=path.parent or path.parent.stat().st_uid!=os.getuid()or path.parent.stat().st_mode&0o077:
        fail(409,'model_lab_packet_scope','The private packet archive is unavailable.')
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    except FileExistsError:
        if hashlib.sha256(review_packets._read(path,review_packets.LIMIT)).hexdigest()!=entry['sha256']:raise ValueError('CAMPAIGN_PACKET_CHANGED')
    imported=next(r['content']for r in _receipts(conn,row['id'])if r['kind']=='dataset_import')
    conn.execute('INSERT INTO model_lab_campaign_packets(campaign_id,workspace_id,dataset_manifest_digest,packet_digest,zip_sha256,entry)VALUES(%s,%s,%s,%s,%s,%s)',
        (row['id'],row['workspace_id'],imported['manifest_digest'],entry['packet_digest'],entry['sha256'],jsonb(entry)))
    row.update(bound_packet_entry=entry,bound_packet_sha=entry['sha256'])
    return entry


def pin_review_packet_for_campaign(conn,campaign_id,*,workspace_id,operator_id,expected_packet_digest,expected_zip_sha256):
    """Explicit idempotent legacy/current packet pin; no old receipt changes."""
    row=_operator_campaign(conn,campaign_id,workspace_id,operator_id)
    from services.model_lab import review_packets
    try:
        if row.get('bound_packet_entry'):entry,raw=read_campaign_packet(conn,row)
        else:
            imported=next(r['content']for r in _receipts(conn,row['id'])if r['kind']=='dataset_import'and r['source']=='importer')
            entry,raw=review_packets.read(_dataset_root(),imported['manifest_digest'])
        if entry['packet_digest']!=expected_packet_digest or entry['sha256']!=expected_zip_sha256:
            raise ValueError('CAMPAIGN_PACKET_EXPECTED_PINS')
    except (OSError,ValueError,KeyError,TypeError,BadZipFile,StopIteration):
        fail(409,'model_lab_packet_pin_mismatch','The source packet does not match the explicit operator-approved pins.')
    existed=bool(row.get('bound_packet_entry'));entry=pin_review_packet(conn,row,_verified_packet=(entry,raw))
    if entry['packet_digest']!=expected_packet_digest or entry['sha256']!=expected_zip_sha256:
        fail(409,'model_lab_packet_pin_mismatch','The copied packet changed before its immutable binding was recorded.')
    if not existed:audit(conn,workspace_id,operator_id,'model_lab.source_packet_pinned',row['id'],{'packet_digest':entry['packet_digest'],'zip_sha256':entry['sha256']})
    return entry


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
    rows = conn.execute('WITH ranked AS(SELECT c.*,row_number()OVER(PARTITION BY dataset_id ORDER BY revision DESC)AS history_rank FROM model_lab_campaigns c WHERE workspace_id=%s) SELECT c.*,h.campaign_id AS current_campaign_id,h.epoch AS current_head_epoch,p.entry AS bound_packet_entry,p.zip_sha256 AS bound_packet_sha FROM ranked c LEFT JOIN model_lab_curriculum_heads h ON h.workspace_id=c.workspace_id AND h.dataset_id=c.dataset_id LEFT JOIN model_lab_campaign_packets p ON p.campaign_id=c.id WHERE c.history_rank<=20 OR c.id=h.campaign_id ORDER BY c.dataset_id,c.revision DESC', (workspace['id'],)).fetchall()
    history={dataset['id']:[]for dataset in definitions.DATASETS};by_dataset={}
    for row in rows:
        row['is_current']=row['current_campaign_id']==row['id']and row['current_head_epoch']==row['head_epoch']and row['history_rank']==1
        public=_public(row,_receipts(conn,row['id']))
        history[row['dataset_id']].append(public)
        if row['is_current']:by_dataset[row['dataset_id']]=public
    stages = []; predecessor_closed = True
    for index, dataset in enumerate(definitions.DATASETS):
        versions=sorted(history[dataset['id']],key=lambda r:r['revision'],reverse=True)
        campaign = by_dataset.get(dataset['id']); derived = campaign or definitions.derive([])
        invalid=bool(versions and(not campaign or campaign['revision']!=versions[0]['revision']))
        if invalid:campaign=None
        if invalid:derived={**derived,'state':'blocked'}
        locked = not predecessor_closed or invalid
        stages.append({**dataset, 'order': index + 1, 'status': 'locked' if locked else derived['state'],
            'locked': locked, 'lock_reason': 'The canonical campaign head is unavailable; archived results cannot unlock this stage.'if invalid else 'The preceding dataset must finish its complete technique matrix and release decision.' if locked else None,
            'history':versions[:20],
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
        recovered=_find(conn,prior[0]['id'],workspace['id'])
        return _public(recovered, _receipts(conn, recovered['id']))
    current = next(stage for stage in listing(conn, request)['stages'] if stage['id'] == body['dataset_id'])
    if current['locked']: fail(409, 'model_lab_dataset_locked', current['lock_reason'])
    if current['campaign']: fail(409, 'model_lab_campaign_exists', 'Recover the existing immutable campaign from the curriculum listing.')
    policy = definitions.policy(); policy['dataset_id'] = body['dataset_id']
    row = conn.execute('INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
        (uid('campaign'), workspace['id'], user['user_id'], body['dataset_id'], body['request_id'], key, expected, jsonb(policy), digest(policy))).fetchone()
    audit(conn, workspace['id'], user['user_id'], 'model_lab.campaign_created', row['id'], {'dataset_id': body['dataset_id'], 'config_sha256': row['config_sha256']})
    conn.execute('INSERT INTO model_lab_curriculum_heads(workspace_id,dataset_id,campaign_id,epoch)VALUES(%s,%s,%s,1)',(workspace['id'],row['dataset_id'],row['id']))
    return _public(_find(conn,row['id'],workspace['id']), [])


def _append_import(conn, row, manifest):
    """Only invoked after the trusted importer rechecks its private files."""
    require_current(conn,row)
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
    require_current(conn,row)
    if row['dataset_id'] != definitions.DATASETS[0]['id'] or not definitions.SHA.fullmatch(str(import_id)):
        fail(422, 'model_lab_import_invalid', 'Only a checksum-identified Kubric import is currently supported.')
    from ml.ltx_lab import kubric
    manifest = kubric.verify_import(Path(root), import_id)
    if manifest.get('import_id') != import_id: fail(409, 'model_lab_import_changed', 'The imported manifest identity changed.')
    _append_import(conn, row, manifest)
    pin_review_packet(conn,row,optional=True)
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
    require_current(conn,row)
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


def _private_record(path, *, maximum=1048576):
    """Read an operator-owned proof without following symlinks or public files."""
    if type(maximum) is not int or not 0 < maximum <= 64*1024**2:
        raise ValueError('CURRICULUM_PRIVATE_PROOF_LIMIT')
    path = Path(path).absolute()
    if path.resolve() != path: raise ValueError('CURRICULUM_PRIVATE_PROOF_PATH')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        metadata = os.fstat(descriptor)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077 or metadata.st_nlink != 1
            or not 0 < metadata.st_size <= maximum):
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
    require_current(conn,row)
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
        or type(intent.get('device')) is not int or intent['device'] not in {0,4}
        or type(proof.get('device')) is not int
        or not re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', str(intent.get('gpu_uuid', '')))
        or not ID.fullmatch(str(intent.get('native_action_id', '')))
        or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(intent.get('image_digest', '')))
        or any(not definitions.SHA.fullmatch(str(intent.get(key, ''))) for key in ('dataset_digest','config_digest','executor_digest','engine_digest'))):
        fail(409, 'model_lab_profile_unverified', 'The completed native proof must match the admitted intent, dataset, runtime and selected physical A100 0 or 4.')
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
        'device': intent['device'], 'gpu_uuid':intent['gpu_uuid'], 'native_action_id': intent['native_action_id'],
        'updates': qualification['updates'], 'measurements': {key: measurements[key] for key in ('elapsed_seconds','peak_vram_bytes')},
        'production_qualified': False, 'matrix_completed': False}
    if 'new_updates' in qualification:
        if type(qualification['new_updates']) is not int or not 0<qualification['new_updates']<=qualification['updates']:
            fail(409,'model_lab_profile_unverified','New optimizer updates must be positive and bounded by the cumulative checkpoint step.')
        content['new_updates']=qualification['new_updates']
    for key in ('recipe_digest','matrix_digest'):
        if key in intent:
            if not definitions.SHA.fullmatch(str(intent[key])): fail(409, 'model_lab_profile_unverified', 'The native recipe identity is invalid.')
            content[key] = intent[key]
    if 'trial_id' in intent:
        if not re.fullmatch(r'S\d{2}', str(intent['trial_id'])): fail(409, 'model_lab_profile_unverified', 'The native comparison identity is invalid.')
        content['trial_id'] = intent['trial_id']
    if _private_record(intent_path)[1] != intent_sha or _private_record(receipt_path)[1] != proof_sha:
        fail(409, 'model_lab_profile_changed', 'The private native proof changed during registration.')
    # Distinct fresh/resumed actions may share the exact configuration. Preserve
    # legacy config slots and their bytes; new actions receive distinct slots.
    legacy = conn.execute("SELECT * FROM model_lab_curriculum_receipts WHERE campaign_id=%s AND kind='resource_profile' AND slot=%s",(row['id'],'native-qualification:'+intent['config_digest'])).fetchone()
    if legacy and legacy['content'].get('intent_sha256')==intent_sha and legacy['content'].get('proof_sha256')==proof_sha:
        return _public(row,_receipts(conn,row['id']))
    slot = 'native-qualification:' + str(intent['device']) + ':' + intent['native_action_id']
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
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace_id,))
    from . import capacity
    capacity.lock(conn)
    row = _find(conn, campaign_id, workspace_id); receipts = _receipts(conn, row['id'])
    require_current(conn,row)
    state = definitions.derive(receipts)
    if state['closed']: fail(409, 'model_lab_campaign_closed', 'This immutable campaign has already closed.')
    # Recheck predecessors even for an already admitted campaign; public setup
    # is not a substitute for execution authority.
    index = next(i for i, dataset in enumerate(definitions.DATASETS) if dataset['id']==row['dataset_id'])
    for dataset in definitions.DATASETS[:index]:
        previous = conn.execute('SELECT h.campaign_id AS id,h.epoch,c.head_epoch,c.revision,(SELECT max(newer.revision)FROM model_lab_campaigns newer WHERE newer.workspace_id=h.workspace_id AND newer.dataset_id=h.dataset_id)AS latest_revision FROM model_lab_curriculum_heads h JOIN model_lab_campaigns c ON c.id=h.campaign_id WHERE h.workspace_id=%s AND h.dataset_id=%s', (workspace_id, dataset['id'])).fetchone()
        if not previous or previous['epoch']!=previous['head_epoch']or previous['revision']!=previous['latest_revision']or not definitions.derive(_receipts(conn, previous['id']))['closed']:
            fail(409, 'model_lab_dataset_locked', 'The preceding dataset is not closed.')
    missing = [p['id'] for p in state['prerequisites'] if p['status'] != 'completed']
    if missing: fail(409, 'model_lab_campaign_unqualified', 'Required executed prerequisites are missing: '+', '.join(missing)+'.')
    matrix = next((r['content'] for r in receipts if r['kind']=='matrix_freeze' and r['content'].get('matrix_digest')==matrix_digest), None)
    comparison=next((value for value in(matrix or{}).get('comparisons',[])if value['id']==comparison_id),None)
    if not matrix or state['dataset_manifest_digest']!=dataset_digest or matrix['dataset_digest']!=dataset_digest or not comparison:
        fail(409,'model_lab_campaign_recipe_changed','This comparison does not match the frozen dataset and matrix.')
    activation_recipe=recipe_digest
    native=comparison.get('native_config')
    if comparison['recipe_digest']!=recipe_digest:
        binding=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE campaign_id=%s AND comparison_id=%s',(campaign_id,comparison_id)).fetchone()
        if (not binding or not binding.get('execution_config')or digest(binding['execution_config'])!=binding['execution_config_sha256']
            or binding['execution_config'].get('matrix_policy_digest')!=comparison['recipe_digest']
            or binding['execution_config'].get('recipe_digest')!=recipe_digest):
            fail(409,'model_lab_campaign_recipe_changed','A validation-selected repeat requires its immutable canonical binding.')
    elif comparison_id.startswith('B-')or type(native)is dict and native.get('schema_version')=='ltx-campaign-validation-repeat-policy-v1':
        # This checks only campaign-wide runtime admission. A deferred repeat
        # cannot dispatch until reserve_native binds actual validation results
        # and rechecks the selected full recipe's own activation.
        activation_recipe=next(value['recipe_digest']for value in matrix['comparisons']if value['id']=='S00')
    activation = _effective_native_activation(row, receipts, activation_recipe)
    return {'campaign_id': row['id'], 'dataset_id': row['dataset_id'], 'dataset_digest': dataset_digest,
            'matrix_digest': matrix_digest, 'recipe_digest': recipe_digest, 'comparison_id': comparison_id,
            'native_activation_sha256': activation['content_sha256'], 'runtime': activation['content']['authorization']['manifest']['runtime']}


def native_activation_source_digest():
    """Bind admission and the reviewed execution source without starting CUDA."""
    root=Path(__file__).resolve().parents[2]
    names=['services/api/model_lab_curriculum.py','services/api/model_lab_revisions.py',
           'services/api/model_lab_cohorts.py','services/model_lab/curriculum.py',
           'services/api/model_lab_campaigns.py','services/api/model_lab_campaign_evidence.py',
           'services/model_lab/campaign_native.py','services/model_lab/campaign_worker.py',
           'services/model_lab/campaign_agents.py','services/model_lab/campaign_pairs.py',
           'services/model_lab/campaign_matrix.py','infra/gpu/planning_lane.py',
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
        or resource['physical_devices']not in([0],[4])or any(type(device)is not int for device in resource['physical_devices'])): raise ValueError('ACTIVATION_RESOURCE_ENVELOPE')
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
            or type(evidence.get('physical_device'))is not int or evidence['physical_device']not in resource['physical_devices']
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
        or claims.get('campaign_config_sha256')!=row['config_sha256']or claims.get('head_epoch')!=row['head_epoch']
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
        campaign_config_sha256=row['config_sha256'],runtime=authority['runtime'],recipe_digests=claims.get('recipe_digests'),head_epoch=row['head_epoch'])
    expected={**snapshot,'allowed':claims['allowed'],'epoch':claims['epoch'],
              'qualified_execution_profile_sha256':claims.get('qualified_execution_profile_sha256'),
              'recipe_coverage_digest':claims.get('recipe_coverage_digest')}
    if claims!=expected: raise ValueError('ACTIVATION_SNAPSHOT_CHANGED')
    runtime=authority['runtime']
    profiles=[r for r in receipts if r['kind']=='resource_profile'and r['source']=='native_controller'
        and r['content'].get('status')=='verified'and r['content'].get('dataset_digest')==snapshot['dataset_digest']
        and r['content'].get('image_digest')==runtime['runtime_image_digest']
        and type(r['content'].get('device'))is int and r['content']['device']in next(
            m['content']['execution_envelope']['physical_devices']for m in receipts if m['kind']=='matrix_freeze'and m['content'].get('matrix_digest')==snapshot['matrix_digest'])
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
