"""Default-off staff BFF for preapproved IDs, never browser-supplied key paths."""
import os
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from . import asset_key_cutover as cutover
from . import config, crypto, key_migration as km, object_store, operations
from .db import transaction
from .errors import fail

router = APIRouter(prefix='/v1/admin/asset-key-cutovers')


class Phase(BaseModel):
    model_config = ConfigDict(extra='forbid')
    phase: Literal['prepared', 'cutover', 'rolled_back']


def enabled(): return os.getenv('TULSHE_ASSET_KEY_CUTOVER_ENABLED') == '1'


def _load_reader(spec):
    need = km.need
    need(type(spec) is dict and spec.get('backend') in {'local', 'aws-kms'}, 'reader_config_invalid')
    if spec['backend'] == 'local':
        need(set(spec) == {'backend', 'file'}, 'reader_config_invalid')
        return crypto.Keyring(km.absolute(spec['file']))
    need(set(spec) == {'backend', 'file', 'region', 'key_arn', 'environment'}, 'reader_config_invalid')
    from .kms_keyring import KMSKeyring
    return KMSKeyring(km.absolute(spec['file']), region=spec['region'],
                      key_arn=spec['key_arn'], environment=spec['environment'])


def configured(operation_id):
    """Server-owned registry; private bytes/identity are checked after use too."""
    if not enabled(): fail(404, 'not_found', 'This staff operation is unavailable.')
    km.need(km.identifier(operation_id), 'operation_id_invalid')
    path = km.absolute(os.environ.get('TULSHE_ASSET_KEY_CUTOVER_REGISTRY', ''))
    raw, pin = cutover._private_path(path, km.MAX_PROFILE)
    value = km.strict(raw)
    km.need(type(value) is dict and set(value) == {'schema_version', 'operations'}
            and value['schema_version'] == 'asset-key-cutover-registry-v1'
            and type(value['operations']) is dict and 1 <= len(value['operations']) <= 16,
            'registry_invalid')
    row = value['operations'].get(operation_id)
    km.need(type(row) is dict and {'profile', 'profile_sha256', 'readers'} <= set(row)
            <= {'profile', 'profile_sha256', 'readers', 'rollback_permit'}
            and type(row['readers']) is dict and set(row['readers']) == {'source', 'target'},
            'operation_not_preapproved')
    # Serving authority is the actual server configuration, not an arbitrary
    # registry override. Its exact file must match the private approved profile.
    km.need(crypto.enabled() and not object_store.enabled(),
            'encrypted_local_serving_required')
    serving = crypto.configured()
    readers = {name: _load_reader(spec) for name, spec in row['readers'].items()}
    readers['serving'] = serving
    permit = None
    if 'rollback_permit' in row:
        spec = row['rollback_permit']
        km.need(type(spec) is dict and set(spec) == {'file', 'sha256'}, 'rollback_permit_config_invalid')
        permit = cutover.RollbackPermit(spec['file'], spec['sha256'])
    approval = cutover.Approval(row['profile'], row['profile_sha256'], readers=readers, rollback_permit=permit)
    km.need(approval.value['operation_id'] == operation_id and approval.root == config.DATA_ROOT / 'objects',
            'configured_serving_scope_changed')
    def guard():
        _, fresh = cutover._private_path(path, km.MAX_PROFILE)
        km.need(fresh == pin, 'registry_changed')
        current = crypto.configured()
        km.need(km.absolute(current.path) == km.absolute(serving.path) and crypto.enabled(),
                'configured_serving_scope_changed')
        from . import object_store
        km.need(not object_store.enabled() and approval.root == config.DATA_ROOT / 'objects',
                'configured_serving_scope_changed')
        if permit is not None: permit.guard()
    return approval, guard


def _session(conn, request, operator, token_hash):
    current = operations.staff_operator(conn, request)
    km.need(current['user_id'] == operator and current['token_hash'] == token_hash,
            'operator_session_changed')
    # Standard auth/step-up uses transaction now(); these wall-clock checks and
    # locks protect a long AES/KMS read until final commit.
    row = conn.execute('SELECT 1 FROM users u JOIN sessions s ON s.user_id=u.id '
        'JOIN session_stepups p ON p.token_hash=s.token_hash WHERE u.id=%s '
        'AND u.is_staff=true AND u.deleted_at IS NULL AND s.token_hash=%s '
        'AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp() '
        'AND p.expires_at>clock_timestamp() FOR SHARE OF u,s,p', (operator, token_hash)).fetchone()
    km.need(row, 'operator_session_expired')


def _request_key(value):
    try:
        key = UUID(value)
        km.need(str(key) == value and key.version == 4, 'idempotency_key_required')
        return value
    except (ValueError, TypeError, AttributeError):
        raise km.MigrationError('idempotency_key_required') from None


def _reserve_request(conn, approval, phase, operator, key):
    expected = {'request_key': key, 'operation_id': approval.value['operation_id'],
        'phase': phase, 'operator_id': operator, 'profile_sha256': approval.profile_sha256,
        'authorization_sha256': approval.rollback_permit.sha256 if approval.rollback_permit else approval.profile_sha256}
    # Workspace/asset locks held by transition serialize same-operation requests.
    # The unique key/phase indexes additionally fence conflicting operations.
    conn.execute('INSERT INTO asset_key_cutover_requests(request_key,operation_id,phase,operator_id,profile_sha256,authorization_sha256) '
                 'VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING', tuple(expected.values()))
    rows = conn.execute('SELECT request_key::text,operation_id,phase,operator_id,profile_sha256,authorization_sha256 '
        'FROM asset_key_cutover_requests WHERE request_key=%s OR (operation_id=%s AND phase=%s)',
        (key, approval.value['operation_id'], phase)).fetchall()
    km.need(rows == [expected], 'idempotency_conflict')


@router.get('')
def available(request: Request):
    if not enabled(): fail(404, 'not_found', 'This staff operation is unavailable.')
    with transaction() as conn:
        user = operations.staff_operator(conn, request)
        _session(conn, request, user['user_id'], user['token_hash'])
    return {'schema_version': cutover.VERSION, 'available': True}


@router.post('/{operation_id}')
def change(operation_id: str, body: Phase, request: Request):
    if not enabled(): fail(404, 'not_found', 'This staff operation is unavailable.')
    try:
        key = _request_key(request.headers.get('idempotency-key', ''))
        with transaction() as conn:
            user = operations.staff_operator(conn, request)
            approval, guard = configured(operation_id)
            def authorize(current):
                guard(); _session(current, request, user['user_id'], user['token_hash'])
            result = cutover.transition(conn, approval, body.phase, operator_id=user['user_id'],
                                        reauthorize=authorize, request_key=key)
            _reserve_request(conn, approval, body.phase, user['user_id'], key)
            authorize(conn); approval._pins()
            # All registry/file/provider work is finished. Recheck current DB
            # leases/session and finite approval after the final bounded reads;
            # SHARE locks alone cannot prevent wall-clock expiry.
            cutover._authority(conn, approval, user['user_id'])
            _session(conn, request, user['user_id'], user['token_hash'])
            approval.deadlines()
        # Return only after the outer transaction has acknowledged commit. A
        # lost ACK is reconciled by repeating this exact ID/phase/key.
        return result
    except km.MigrationError as error:
        # Even private request logs never receive paths, contexts, raw rows,
        # low-entropy plaintext hashes, keys or provider response bodies.
        fail(409, error.code, 'The approved key operation could not be confirmed. Keep its original identity.')
    except (OSError, ValueError, KeyError):
        fail(409, 'key_cutover_unavailable', 'The approved key operation is unavailable. Keep its original identity.')


@router.get('/{operation_id}')
def status(operation_id: str, request: Request):
    if not enabled(): fail(404, 'not_found', 'This staff operation is unavailable.')
    try:
        with transaction() as conn:
            user = operations.staff_operator(conn, request)
            approval, guard = configured(operation_id)
            authority = approval.rollback_permit.value if approval.rollback_permit else approval.value
            km.need(user['user_id'] == authority['operator_id'], 'operator_not_approved')
            _session(conn, request, user['user_id'], user['token_hash']); guard()
            row = conn.execute('SELECT state,intent_sha256,intent FROM asset_key_cutovers WHERE id=%s',
                               (operation_id,)).fetchone()
            if not row:
                km.need(approval.rollback_permit is None, 'rollback_operation_missing')
                return {'schema_version': cutover.VERSION, 'operation_id': operation_id, 'state': 'not_prepared',
                                'retained_originals': True, 'retirement_ready': False, 'managed_kms_qualified': False,
                                'production_eligible': False}
            # Status is a historical sanitized ledger read, never a new AES/KMS
            # acceptance or evidence of current ciphertext/serving health.
            km.need(row['state'] in cutover.PHASES and row['intent']['profile_sha256'] == approval.profile_sha256
                    and row['intent_sha256'] == km.sha(km.packed(row['intent'])), 'operation_intent_conflict')
            result = cutover._public(approval, row['state'], recovered=False)
            result['historical_status_only'] = True
            if approval.rollback_permit is not None:
                result['rollback_request_key'] = approval.rollback_permit.value['request_key']
            return result
    except km.MigrationError as error:
        fail(409, error.code, 'The approved key operation status is unavailable.')
    except (OSError, ValueError, KeyError):
        fail(409, 'key_cutover_unavailable', 'The approved key operation status is unavailable.')
