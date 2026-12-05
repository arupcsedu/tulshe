"""Explicit one-asset local key cutover; no key provisioning or file mutation.

The caller owns a database transaction and its commit acknowledgment. A replay
must use the same private approval, exact files, and ledger intent. No success
returned here is a managed-KMS, complete-inventory, or key-retirement claim.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import hmac
import io
import os
from pathlib import Path
import re
import stat
import struct
from uuid import UUID

from . import key_migration as km
from .db import jsonb

VERSION = 'local-asset-key-cutover-v1'
ROW_FIELDS = {'id', 'workspace_id', 'project_id', 'status', 'filename', 'mime_type',
              'size_bytes', 'checksum', 'object_key', 'metadata', 'expires_at', 'created_at'}
MAX_ROW = 1024 * 1024
MAX_OBJECT = 64 * 1024 * 1024
PHASES = {'prepared', 'cutover', 'rolled_back'}
PROFILE_FIELDS = {'schema_version', 'operation_id', 'approved', 'source_quiescent',
    'expires_at', 'operator_id', 'writer', 'object_root', 'copy_receipt', 'asset',
    'target_object_key', 'keyrings'}


def need(value, code):
    if not value: raise km.MigrationError(code)


def canonical_row(row):
    """Closed complete assets schema: new columns require an explicit review."""
    need(type(row) is dict and set(row) == ROW_FIELDS, 'asset_schema_changed')
    result = deepcopy(row)
    for name in ('created_at', 'expires_at'):
        value = result[name]
        if isinstance(value, datetime):
            need(value.tzinfo is not None, 'asset_time_invalid')
            value = value.astimezone(timezone.utc).isoformat()
        result[name] = km.date(value).isoformat()
    need(type(result['metadata']) is dict and len(km.packed(result)) <= MAX_ROW,
         'asset_row_bound')
    return result


def row_hash(row): return km.sha(km.packed(canonical_row(row)))


def envelope_digest(raw, keys, context):
    """Authenticate every frame, retaining at most one plaintext chunk.

    Ciphertext has a fixed 64MiB object bound; plaintext is never assembled,
    written, returned or logged. Final authenticated length and SHA are required.
    """
    incoming = io.BytesIO(raw)
    need(incoming.read(8) == km.crypto.MAGIC, 'envelope_format')
    length = incoming.read(4); need(len(length) == 4, 'envelope_truncated')
    length = struct.unpack('>I', length)[0]
    need(1 <= length <= km.crypto.MAX_HEADER, 'envelope_header_bound')
    header_raw = incoming.read(length); header = km.strict(header_raw)
    fields = {'version', 'algorithm', 'key_id', 'context_sha256', 'plaintext_size',
              'plaintext_sha256', 'chunk_size', 'nonce_prefix'}
    need(type(header) is dict and set(header) == fields and type(header['version']) is int
         and header['version'] == 1 and header['algorithm'] == 'AES-256-GCM-chunked-v1'
         and type(header['chunk_size']) is int and header['chunk_size'] == km.crypto.CHUNK
         and header['context_sha256'] == km.crypto._context(context)
         and type(header['plaintext_size']) is int and 0 < header['plaintext_size'] <= MAX_OBJECT
         and km.hash_value(header['plaintext_sha256']) and header['key_id'] in keys,
         'envelope_header_invalid')
    try: nonce = base64.b64decode(header['nonce_prefix'], validate=True)
    except (ValueError, TypeError): raise km.MigrationError('envelope_nonce') from None
    need(len(nonce) == 8, 'envelope_nonce')
    cipher = km.AESGCM(keys[header['key_id']]); aad = hashlib.sha256(header_raw).digest()
    digest = hashlib.sha256(); size = 0; counter = 0
    while True:
        frame = incoming.read(4); need(len(frame) == 4, 'envelope_truncated')
        length = struct.unpack('>I', frame)[0]
        need(16 <= length <= km.crypto.CHUNK + 16, 'envelope_frame_bound')
        sealed = incoming.read(length); need(len(sealed) == length, 'envelope_truncated')
        try: clear = cipher.decrypt(nonce + struct.pack('>I', counter), sealed,
                                    aad + struct.pack('>I', counter))
        except Exception: raise km.MigrationError('envelope_authentication_failed') from None
        if not clear:
            need(size == header['plaintext_size'] and digest.hexdigest() == header['plaintext_sha256']
                 and not incoming.read(1), 'envelope_final_authentication')
            return {'key_id': header['key_id'], 'size': size, 'sha256': digest.hexdigest()}
        digest.update(clear); size += len(clear); counter += 1
        need(size <= header['plaintext_size'] and counter < 2**32 - 1, 'plaintext_bound')


def _dir_pin(fd):
    info = os.fstat(fd)
    return {'dev': info.st_dev, 'ino': info.st_ino, 'uid': info.st_uid,
            'mode': stat.S_IMODE(info.st_mode)}


def _private_path(path, maximum):
    """Nofollow all parents and bind each private directory plus exact file."""
    path = km.absolute(path)
    chain = []
    # Ancestors outside the explicit object/profile parent may be shared. Bind
    # their identities, but require private mode only on the immediate parent.
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        chain.append(_dir_pin(fd))
        for part in path.parent.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child; chain.append(_dir_pin(fd))
        info = os.fstat(fd)
        need(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
             'private_parent_required')
        raw, pin = km.read_at(fd, path.name, maximum)
        # Reopen the path immediately after reading; a detached descriptor must
        # never be accepted as the declared canonical file.
        check = km.directory(path.parent, private=True)
        try: need(_dir_pin(check) == chain[-1], 'file_parent_replaced')
        finally: os.close(check)
        current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        need(km.fingerprint(current) == {k: v for k, v in pin.items() if k != 'sha256'},
             'file_path_replaced')
        return raw, {'parents': chain, 'file': pin}
    finally: os.close(fd)


class RollbackPermit:
    """Fresh private rollback authority; never rewrites the historical approval."""
    FIELDS = {'schema_version', 'approved', 'source_quiescent', 'operation_id',
              'original_profile_sha256', 'intent_sha256', 'operator_id', 'writer',
              'expires_at', 'request_key'}

    def __init__(self, path, expected_sha256, *, clock=km.now):
        self.path = km.absolute(path); self.clock = clock
        raw, self.pin = _private_path(path, MAX_ROW); self.sha256 = km.sha(raw)
        need(km.hash_value(expected_sha256) and self.sha256 == expected_sha256, 'rollback_permit_changed')
        p = self.value = km.strict(raw)
        need(type(p) is dict and set(p) == self.FIELDS
             and p['schema_version'] == 'local-asset-key-rollback-permit-v1'
             and p['approved'] is True and p['source_quiescent'] is True
             and km.identifier(p['operation_id']) and km.identifier(p['operator_id'])
             and km.hash_value(p['original_profile_sha256']) and km.hash_value(p['intent_sha256']),
             'rollback_permit_invalid')
        w = p['writer']
        need(type(w) is dict and set(w) == {'cell', 'epoch'} and type(w['cell']) is str
             and re.fullmatch('[A-Za-z0-9_.-]{1,80}', w['cell']) and type(w['epoch']) is int
             and w['epoch'] > 0, 'rollback_writer_invalid')
        try:
            key = UUID(p['request_key'])
            need(str(key) == p['request_key'] and key.version == 4, 'rollback_request_key_invalid')
        except (ValueError, TypeError, AttributeError):
            raise km.MigrationError('rollback_request_key_invalid') from None
        self.guard()

    def guard(self):
        raw, fresh = _private_path(self.path, MAX_ROW)
        need(fresh == self.pin and km.sha(raw) == self.sha256, 'rollback_permit_changed')
        self.deadline()

    def deadline(self):
        """File-free final wall-clock check after all potentially slow I/O."""
        current = self.clock(); expiry = km.date(self.value['expires_at'])
        need(current < expiry <= current + timedelta(hours=24), 'rollback_permit_expired')


class Approval:
    """An already approved private plan and already configured key readers.

    Readers are supplied by the *server/operator*, never request data. Each
    exposes .path and .read(). The serving reader must already resolve both old
    and new data keys; this primitive never changes runtime key configuration.
    """
    def __init__(self, path, expected_sha256, *, readers, clock=km.now, rollback_permit=None):
        self.path = km.absolute(path); self.clock = clock; self.readers = readers
        self.rollback_permit = rollback_permit
        raw, self.profile_pin = _private_path(self.path, MAX_ROW)
        need(km.hash_value(expected_sha256) and km.sha(raw) == expected_sha256,
             'approval_digest_changed')
        self.profile_sha256 = expected_sha256; self.value = km.strict(raw)
        p = self.value
        need(type(p) is dict and set(p) == PROFILE_FIELDS and p['schema_version'] == VERSION
             and p['approved'] is True and p['source_quiescent'] is True,
             'closed_approval_required')
        need(km.identifier(p['operation_id']) and km.identifier(p['operator_id']), 'approval_identity')
        if rollback_permit is not None:
            need(isinstance(rollback_permit, RollbackPermit)
                 and rollback_permit.value['operation_id'] == p['operation_id']
                 and rollback_permit.value['original_profile_sha256'] == expected_sha256,
                 'rollback_original_approval_mismatch')
        w = p['writer']
        need(type(w) is dict and set(w) == {'cell', 'epoch'} and type(w['cell']) is str
             and re.fullmatch('[A-Za-z0-9_.-]{1,80}', w['cell']) and type(w['epoch']) is int
             and w['epoch'] > 0, 'writer_identity_required')
        self.old = canonical_row(p['asset'])
        need(km.identifier(self.old['id']) and km.identifier(self.old['workspace_id'])
             and self.old['status'] == 'ready' and type(self.old['size_bytes']) is int
             and 0 < self.old['size_bytes'] <= MAX_OBJECT and km.hash_value(self.old['checksum'])
             and self.old['metadata'].get('storage_backend') == 'local', 'local_ready_asset_required')
        need(self.old['metadata'].get('previous_object_keys', []) == [], 'legacy_rekey_cleanup_pending')
        km.relative(self.old['object_key']); km.relative(p['target_object_key'])
        need(self.old['object_key'] != p['target_object_key'], 'distinct_target_required')
        self.root = km.absolute(p['object_root'])
        rootfd = km.directory(self.root, private=True)
        try: self.root_pin = _dir_pin(rootfd)
        finally: os.close(rootfd)
        self.source = self.root / self.old['object_key']
        self.target = self.root / p['target_object_key']
        need(type(p['copy_receipt']) is dict and set(p['copy_receipt']) == {'file', 'sha256', 'output'}
             and km.hash_value(p['copy_receipt']['sha256']) and km.relative(p['copy_receipt']['output'])
             and '/' not in p['copy_receipt']['output'], 'copy_receipt_identity')
        receipt_path = km.absolute(p['copy_receipt']['file'])
        need(receipt_path.parent / 'objects' / p['copy_receipt']['output'] == self.target,
             'target_not_original_copy_output')
        need(type(p['keyrings']) is dict and set(p['keyrings']) == {'source', 'target', 'serving'}
             and set(readers) == set(p['keyrings']), 'keyring_bindings_required')
        for name, spec in p['keyrings'].items():
            need(type(spec) is dict and set(spec) == {'file', 'sha256'} and km.hash_value(spec['sha256'])
                 and km.absolute(spec['file']) == km.absolute(readers[name].path), 'keyring_binding_changed')
        self.evidence = None; self.new = None
        self._valid_time()

    def _valid_time(self):
        if self.rollback_permit is not None: self.rollback_permit.guard()
        self.deadlines()

    def deadlines(self):
        """File-free final approval/asset deadline checks; no provider work."""
        expiry = km.date(self.value['expires_at']); current = self.clock()
        if self.rollback_permit is None:
            need(current < expiry <= current + timedelta(hours=24), 'approval_expired_or_unbounded')
        else:
            # An expired original approval stays historical evidence only. The
            # separate current permit authorizes exclusively rollback below.
            self.rollback_permit.deadline()
        need(km.date(self.old['expires_at']) > current, 'asset_expired')

    def _ring(self, name):
        spec = self.value['keyrings'][name]
        raw, before = _private_path(spec['file'], km.MAX_PROFILE)
        need(km.sha(raw) == spec['sha256'], 'keyring_bytes_changed')
        active, keys = self.readers[name].read()
        need(type(keys) is dict and 1 <= len(keys) <= 32 and active in keys and all(
             km.identifier(k) and type(v) is bytes and len(v) == 32 for k, v in keys.items()),
             'keyring_material_invalid')
        _, after = _private_path(spec['file'], km.MAX_PROFILE)
        need(before == after, 'keyring_file_replaced')
        return active, keys, before

    def authenticate(self):
        """Fully authenticate bounded ciphertext in memory; never emit plaintext."""
        self._valid_time()
        raw, profile_pin = _private_path(self.path, MAX_ROW)
        need(profile_pin == self.profile_pin and km.sha(raw) == self.profile_sha256,
             'approval_changed')
        fd = km.directory(self.root, private=True)
        try: need(_dir_pin(fd) == self.root_pin, 'object_root_replaced')
        finally: os.close(fd)
        receipt_raw, receipt_pin = _private_path(self.value['copy_receipt']['file'], MAX_ROW)
        need(km.sha(receipt_raw) == self.value['copy_receipt']['sha256'], 'copy_receipt_changed')
        receipt = km.strict(receipt_raw)
        need(type(receipt) is dict and type(receipt.get('objects')) is list
             and 1 <= len(receipt['objects']) <= 64 and receipt.get('source_ciphertexts_retained') is True
             and receipt.get('source_keys_retained') is True and receipt.get('retirement_ready') is False,
             'copy_receipt_invalid')
        entries = [x for x in receipt['objects'] if type(x) is dict
                   and x.get('output') == self.value['copy_receipt']['output']]
        need(len(entries) == 1, 'copy_entry_not_unique'); entry = entries[0]
        context = 'artifact:' + self.old['workspace_id'] + ':' + self.old['id']
        need(entry.get('kind') == 'envelope' and entry.get('context_sha256') == km.crypto._context(context),
             'authoritative_context_mismatch')
        old_raw, old_pin = _private_path(self.source, MAX_OBJECT + km.MAX_PROFILE)
        new_raw, new_pin = _private_path(self.target, MAX_OBJECT + km.MAX_PROFILE)
        need(km.sha(old_raw) == entry.get('source_ciphertext_sha256')
             and km.sha(new_raw) == entry.get('destination_ciphertext_sha256'), 'copy_ciphertext_changed')
        source_active, source_keys, source_ring = self._ring('source')
        target_active, target_keys, target_ring = self._ring('target')
        serving_active, serving_keys, serving_ring = self._ring('serving')
        old_clear = envelope_digest(old_raw, source_keys, context)
        new_clear = envelope_digest(new_raw, target_keys, context)
        old_key, new_key = old_clear['key_id'], new_clear['key_id']
        need(old_key == entry.get('source_key_id') and new_key == entry.get('target_key_id')
             and new_key == target_active and old_key != new_key, 'copy_key_identity_changed')
        need(serving_active == new_key and old_key in serving_keys and new_key in serving_keys
             and hmac.compare_digest(serving_keys[old_key], source_keys[old_key])
             and hmac.compare_digest(serving_keys[new_key], target_keys[new_key]), 'serving_keys_not_ready')
        need(old_clear['size'] == new_clear['size'] == self.old['size_bytes']
             and old_clear['sha256'] == new_clear['sha256'] == self.old['checksum'] == entry.get('plaintext_sha256')
             and entry.get('plaintext_size') == old_clear['size'], 'copy_plaintext_mismatch')
        old_encryption = {'algorithm': 'AES-256-GCM-chunked-v1', 'key_id': old_key,
            'plaintext_size': old_clear['size'], 'plaintext_sha256': old_clear['sha256'],
            'ciphertext_size': len(old_raw), 'ciphertext_sha256': km.sha(old_raw)}
        need(self.old['metadata'].get('encryption') == old_encryption, 'source_metadata_mismatch')
        new = deepcopy(self.old); new['object_key'] = self.value['target_object_key']
        new['metadata']['encryption'] = {**old_encryption, 'key_id': new_key,
            'ciphertext_size': len(new_raw), 'ciphertext_sha256': km.sha(new_raw)}
        evidence = {'profile': profile_pin, 'object_root': self.root_pin, 'source': old_pin,
            'target': new_pin, 'copy_receipt': receipt_pin,
            'keyrings': {'source': source_ring, 'target': target_ring, 'serving': serving_ring}}
        # Full path checks after all decrypt/provider work catch namespace changes
        # during authentication; the same evidence is rechecked at SQL boundaries.
        self._pins(evidence)
        if self.evidence is not None: need(evidence == self.evidence and new == self.new, 'frozen_evidence_changed')
        self.evidence = evidence; self.new = new
        return evidence

    def _pins(self, evidence=None):
        evidence = evidence or self.evidence
        need(evidence is not None, 'authentication_required'); self._valid_time()
        rootfd = km.directory(self.root, private=True)
        try: need(_dir_pin(rootfd) == evidence['object_root'], 'object_root_replaced')
        finally: os.close(rootfd)
        checks = [(self.path, MAX_ROW, evidence['profile']),
                  (self.source, MAX_OBJECT + km.MAX_PROFILE, evidence['source']),
                  (self.target, MAX_OBJECT + km.MAX_PROFILE, evidence['target']),
                  (self.value['copy_receipt']['file'], MAX_ROW, evidence['copy_receipt'])]
        checks += [(self.value['keyrings'][name]['file'], km.MAX_PROFILE, pin)
                   for name, pin in evidence['keyrings'].items()]
        for path, limit, expected in checks:
            _, actual = _private_path(path, limit); need(actual == expected, 'frozen_file_changed')

    def intent(self):
        need(self.evidence is not None, 'authentication_required')
        return {'schema_version': VERSION, 'profile_sha256': self.profile_sha256,
            'operation_id': self.value['operation_id'], 'operator_id': self.value['operator_id'],
            'writer': self.value['writer'], 'old_row': self.old, 'new_row': self.new,
            'evidence': self.evidence, 'source_ciphertexts_retained': True,
            'source_keys_retained': True, 'global_no_references_verified': False,
            'retirement_ready': False, 'managed_kms_qualified': False, 'production_eligible': False}


def _staff(conn, approval, operator):
    p = approval.rollback_permit.value if approval.rollback_permit is not None else approval.value
    need(operator == p['operator_id'], 'operator_not_approved')
    need(conn.execute('SELECT id FROM users WHERE id=%s AND is_staff=true '
                      'AND deleted_at IS NULL FOR SHARE', (operator,)).fetchone(), 'operator_revoked')


def _authority(conn, approval, operator):
    p = approval.rollback_permit.value if approval.rollback_permit is not None else approval.value
    w = p['writer']
    # Mandatory regardless of optional application environment flags. FOR SHARE
    # prevents epoch promotion until this transaction ends; wall-clock lease is
    # checked again immediately before the compare-and-swap.
    fence = conn.execute('SELECT active_cell,epoch,lease_until>clock_timestamp() valid '
                         'FROM operations_writer_fence WHERE id=1 FOR SHARE').fetchone()
    need(fence and fence['active_cell'] == w['cell'] and fence['epoch'] == w['epoch']
         and fence['valid'] is True, 'writer_fenced')
    _staff(conn, approval, operator)


def _audit_id(operation, phase): return 'keycutover_' + km.sha((operation + ':' + phase).encode())


def _audit_value(approval, phase):
    intent = approval.intent()
    result = {'operation_id': intent['operation_id'], 'intent_sha256': km.sha(km.packed(intent)),
        'phase': phase, 'old_row_sha256': row_hash(intent['old_row']),
        'new_row_sha256': row_hash(intent['new_row']), 'writer': intent['writer'],
        'retirement_ready': False, 'managed_kms_qualified': False}
    if phase == 'rolled_back':
        permit = approval.rollback_permit
        result['rollback_authorization_sha256'] = permit.sha256 if permit is not None else approval.profile_sha256
        if permit is not None: result['writer'] = permit.value['writer']
    return result


def _audit(conn, approval, phase, *, insert=False):
    p = approval.value; ident = _audit_id(p['operation_id'], phase); detail = _audit_value(approval, phase)
    operator = approval.rollback_permit.value['operator_id'] if phase == 'rolled_back' and approval.rollback_permit else p['operator_id']
    if insert:
        conn.execute('INSERT INTO audit(id,workspace_id,user_id,action,resource_id,detail) '
            'VALUES(%s,%s,%s,%s,%s,%s)', (ident, approval.old['workspace_id'], operator,
            'operations.asset_key_' + phase, approval.old['id'], jsonb(detail)))
    else:
        row = conn.execute('SELECT workspace_id,user_id,action,resource_id,detail FROM audit WHERE id=%s',
                           (ident,)).fetchone()
        expected = {'workspace_id': approval.old['workspace_id'], 'user_id': operator,
                    'action': 'operations.asset_key_' + phase, 'resource_id': approval.old['id'], 'detail': detail}
        need(row == expected, 'audit_authority_changed')


def transition(conn, approval, phase, *, operator_id, safe=None, reauthorize=None, request_key=None, hook=lambda *_: None):
    """Apply within caller-owned transaction; caller must commit before reporting.

    `safe` is dependency injection for isolated tests only. Production uses the
    ordinary current rights/safety/source checks, without changing asset state.
    Hooks are likewise inert by default and only model lost ACKs/failure tests.
    """
    need(phase in PHASES, 'phase_invalid')
    if approval.rollback_permit is not None:
        need(phase == 'rolled_back', 'rollback_permit_is_not_cutover_authority')
        need(request_key == approval.rollback_permit.value['request_key'], 'rollback_request_key_changed')
    if safe is None:
        from .assets import assert_safe
        safe = assert_safe
    # Existing staff actions lock the user before taking a workspace. Hold the
    # same current staff/session authority first, then retain the financial
    # workspace-before-writer ordering below.
    _staff(conn, approval, operator_id)
    if reauthorize is not None: reauthorize(conn)
    # Existing financial callers hold workspace before operations.check_writer.
    # Use the same partial order: taking writer SHARE before workspace could
    # deadlock through a queued writer promotion and a financial workspace lock.
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (approval.old['workspace_id'],))
    _authority(conn, approval, operator_id)
    if reauthorize is not None: reauthorize(conn)
    current = conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s FOR UPDATE',
                           (approval.old['id'], approval.old['workspace_id'])).fetchone()
    need(current is not None, 'asset_missing')
    database_row = deepcopy(current)
    current = canonical_row(current)
    approval.authenticate()
    intent = approval.intent(); intent_sha = km.sha(km.packed(intent))
    if approval.rollback_permit is not None:
        need(approval.rollback_permit.value['intent_sha256'] == intent_sha, 'rollback_original_intent_mismatch')
    record = conn.execute('SELECT * FROM asset_key_cutovers WHERE id=%s FOR UPDATE',
                          (approval.value['operation_id'],)).fetchone()
    if record:
        need(record['intent_sha256'] == intent_sha and record['intent'] == intent,
             'operation_intent_conflict')
        need(record['workspace_id'] == approval.old['workspace_id'] and record['asset_id'] == approval.old['id']
             and record['operator_id'] == approval.value['operator_id'], 'ledger_authority_changed')
        need(record['state'] in PHASES, 'ledger_state_invalid')
        _audit(conn, approval, 'prepared')
        if record['state'] != 'prepared': _audit(conn, approval, 'cutover')
        if record['state'] == 'rolled_back':
            permit = approval.rollback_permit
            need(record['rollback_authorization_sha256'] == (permit.sha256 if permit else approval.profile_sha256),
                 'rollback_recovery_authority_changed')
            _audit(conn, approval, 'rolled_back')
        expected = approval.new if record['state'] == 'cutover' else approval.old
        need(current == expected, 'asset_compare_and_swap_conflict')
    else:
        need(phase == 'prepared' and current == approval.old, 'prepare_original_required')
    need(current['status'] == 'ready' and km.date(current['expires_at']) > approval.clock(),
         'asset_not_current_ready')
    safe(conn, database_row); hook('after_safety', phase)
    approval._pins(); _authority(conn, approval, operator_id)
    if reauthorize is not None: reauthorize(conn)
    fresh = conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s FOR UPDATE',
                         (approval.old['id'], approval.old['workspace_id'])).fetchone()
    need(fresh is not None and canonical_row(fresh) == current, 'asset_compare_and_swap_conflict')
    if record and record['state'] == phase:
        return _public(approval, phase, recovered=True)
    if phase == 'prepared':
        need(record is None, 'operation_already_transitioned')
        conn.execute('INSERT INTO asset_key_cutovers(id,workspace_id,asset_id,operator_id,intent_sha256,intent,state) '
                     "VALUES(%s,%s,%s,%s,%s,%s,'prepared')", (approval.value['operation_id'],
                     approval.old['workspace_id'], approval.old['id'], operator_id, intent_sha, jsonb(intent)))
    else:
        needed = 'prepared' if phase == 'cutover' else 'cutover'
        need(record and record['state'] == needed, 'transition_not_permitted')
        before = approval.old if phase == 'cutover' else approval.new
        after = approval.new if phase == 'cutover' else approval.old
        # Row locks exclude concurrent writers now; complete JSONB comparison
        # also rejects any stale/altered before-image. No status/expiry change.
        changed = conn.execute('UPDATE assets SET object_key=%s,metadata=%s WHERE id=%s '
            "AND workspace_id=%s AND to_jsonb(assets)-ARRAY['created_at','expires_at']=%s "
            'AND created_at=%s::timestamptz AND expires_at=%s::timestamptz RETURNING *',
            (after['object_key'], jsonb(after['metadata']), before['id'], before['workspace_id'],
             jsonb({k: v for k, v in before.items() if k not in {'created_at', 'expires_at'}}),
             before['created_at'], before['expires_at'])).fetchone()
        need(changed is not None and canonical_row(changed) == after, 'asset_compare_and_swap_conflict')
        rollback_hash = (approval.rollback_permit.sha256 if approval.rollback_permit else approval.profile_sha256) if phase == 'rolled_back' else None
        conn.execute('UPDATE asset_key_cutovers SET state=%s,rollback_authorization_sha256=%s,'
                     'updated_at=clock_timestamp() WHERE id=%s AND state=%s',
                     (phase, rollback_hash, approval.value['operation_id'], needed))
    _audit(conn, approval, phase, insert=True); hook('after_sql', phase)
    approval._pins(); _authority(conn, approval, operator_id)
    if reauthorize is not None: reauthorize(conn)
    final = conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s FOR UPDATE',
                         (approval.old['id'], approval.old['workspace_id'])).fetchone()
    need(final is not None and canonical_row(final) == (approval.new if phase == 'cutover' else approval.old),
         'asset_compare_and_swap_conflict')
    safe(conn, final)
    _authority(conn, approval, operator_id)
    if reauthorize is not None: reauthorize(conn)
    approval._valid_time()
    return _public(approval, phase, recovered=False)


def _public(approval, phase, *, recovered):
    return {'schema_version': VERSION, 'operation_id': approval.value['operation_id'],
        'state': phase, 'recovered_commit': recovered, 'retained_originals': True,
        'retirement_ready': False, 'managed_kms_qualified': False,
        'production_eligible': False}
