"""Explicit copy-only application-key migration; no SQL or deployment switch.

Only an exact approved private inventory is admitted. Original ciphertext and
keyrings remain untouched. Plaintext exists only in bounded process memory.
Authentic KMS access/qualification is separate from injected-client tests.
"""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import stat
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from . import crypto, kms_keyring as kms

VERSION = 'application-key-migration-v1'
MAX_PROFILE = 512 * 1024
MAX_OBJECT = 64 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_RECORD = 1024**2
MAX_ENTRIES = 64
MAX_JOURNAL = 16 * 1024**2
FIELDS = {'schema_version', 'approved', 'migration_id', 'expires_at', 'source_quiescent',
          'source_root', 'source_keyring_file', 'source_keyring_sha256', 'target',
          'destination', 'max_object_bytes', 'max_total_bytes', 'max_kms_sdk_calls', 'entries'}
TARGET_FIELDS = {'file', 'sha256', 'region', 'key_arn', 'environment'}
NOFOLLOW = os.O_NOFOLLOW


class MigrationError(ValueError):
    def __init__(self, code): self.code = code; super().__init__(code)


def need(value, code):
    if not value: raise MigrationError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode()


def sha(raw): return hashlib.sha256(raw).hexdigest()
def hash_value(value): return type(value) is str and re.fullmatch('[a-f0-9]{64}', value)
def identifier(value): return type(value) is str and re.fullmatch('[A-Za-z0-9_-]{1,64}', value)


def strict(raw):
    def pairs(rows):
        result = {}
        for key, value in rows:
            need(key not in result, 'duplicate_json_key'); result[key] = value
        return result
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(MigrationError('nonfinite_json')))
    except (ValueError, UnicodeError, RecursionError): raise MigrationError('invalid_json') from None


def date(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        need(result.tzinfo is not None and result.utcoffset() == timedelta(0), 'utc_required')
        return result
    except (ValueError, TypeError, AttributeError): raise MigrationError('utc_required') from None


def now(): return datetime.now(timezone.utc)


def absolute(path):
    need(type(path) in (str, Path) or isinstance(path, Path), 'absolute_path_required')
    p = Path(path)
    need(p.is_absolute() and '..' not in p.parts, 'absolute_path_required')
    return p


def directory(path, *, private=False):
    path = absolute(path); fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        info = os.fstat(fd)
        need(not private or (info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700),
             'private_directory_required')
        return fd
    except BaseException: os.close(fd); raise


def fingerprint(info):
    return {'dev': info.st_dev, 'ino': info.st_ino, 'uid': info.st_uid,
            'mode': stat.S_IMODE(info.st_mode), 'size': info.st_size,
            'mtime_ns': info.st_mtime_ns, 'ctime_ns': info.st_ctime_ns, 'nlink': info.st_nlink}


def read_at(parent, name, maximum, *, links=1):
    fd = os.open(name, os.O_RDONLY | NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        before = os.fstat(fd)
        need(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
             and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink in (links if isinstance(links, tuple) else (links,))
             and 0 <= before.st_size <= maximum, 'private_file_required')
        chunks = []; length = 0
        while True:
            block = os.read(fd, min(1024**2, maximum + 1 - length))
            if not block: break
            chunks.append(block); length += len(block)
            need(length <= maximum, 'file_bound')
        after = os.fstat(fd)
        need(fingerprint(before) == fingerprint(after), 'file_changed')
        raw = b''.join(chunks); result = fingerprint(after); result['sha256'] = sha(raw)
        return raw, result
    finally: os.close(fd)


def read(path, maximum=MAX_PROFILE):
    path = absolute(path); fd = directory(path.parent)
    try: return read_at(fd, path.name, maximum)
    finally: os.close(fd)


def relative(value):
    p = PurePosixPath(value) if type(value) is str else None
    need(p is not None and value and not p.is_absolute() and '..' not in p.parts
         and '\\' not in value and str(p) == value and len(p.parts) <= 16
         and all(part not in {'', '.'} and len(part) <= 200 for part in p.parts), 'relative_path_required')
    return value


def new_at(parent, name, raw):
    fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | NOFOLLOW, 0o600, dir_fd=parent)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    os.fsync(parent)


def profile(path):
    raw, info = read(path); value = strict(raw)
    need(type(value) is dict and set(value) == FIELDS and value['schema_version'] == VERSION
         and value['approved'] is True and value['source_quiescent'] is True
         and identifier(value['migration_id']), 'approved_profile_required')
    expiry = date(value['expires_at'])
    need(now() < expiry <= now() + timedelta(hours=24), 'approval_expired_or_unbounded')
    for field in ('source_root', 'source_keyring_file', 'destination'): absolute(value[field])
    target = value['target']
    need(type(target) is dict and set(target) == TARGET_FIELDS and hash_value(target['sha256']), 'target_profile')
    absolute(target['file']); kms.pins(target['region'], target['key_arn'], target['environment'])
    need(hash_value(value['source_keyring_sha256']) and type(value['max_object_bytes']) is int
         and 1 <= value['max_object_bytes'] <= MAX_OBJECT and type(value['max_total_bytes']) is int
         and value['max_object_bytes'] <= value['max_total_bytes'] <= MAX_TOTAL
         and type(value['max_kms_sdk_calls']) is int and 4 <= value['max_kms_sdk_calls'] <= 256, 'profile_limits')
    rows = value['entries']
    need(type(rows) is list and 1 <= len(rows) <= MAX_ENTRIES, 'inventory_limits')
    paths = set()
    for row in rows:
        need(type(row) is dict and set(row) == {'path', 'kind', 'context', 'sha256'}
             and row['kind'] in {'envelope', 'sealed-json'} and hash_value(row['sha256']), 'inventory_entry')
        relative(row['path']); need(row['path'] not in paths, 'duplicate_inventory_path'); paths.add(row['path'])
        crypto._context(row['context'])
    src, dst = Path(value['source_root']), Path(value['destination'])
    need(src != dst and not dst.is_relative_to(src) and not src.is_relative_to(dst), 'separate_destination_required')
    need(not Path(value['source_keyring_file']).is_relative_to(src)
         and not Path(target['file']).is_relative_to(src), 'keyring_inside_inventory')
    return value, info


def check_approval(path, expected):
    value, info = profile(path)
    need(info == expected, 'approval_changed')
    return value


def inventory(value):
    root = Path(value['source_root']); fd = directory(root, private=True)
    result = {}; directories = {}; total = 0; nodes = 0; root_info = fingerprint(os.fstat(fd))
    def walk(current, prefix, depth):
        nonlocal total, nodes
        need(depth <= 16, 'inventory_depth')
        for row in sorted(os.scandir(current), key=lambda x: x.name):
            name = prefix + '/' + row.name if prefix else row.name; relative(name)
            nodes += 1; need(nodes <= 2048, 'inventory_node_bound')
            info = row.stat(follow_symlinks=False)
            need(info.st_uid == os.getuid() and info.st_dev == root_info['dev'], 'inventory_custody')
            if stat.S_ISDIR(info.st_mode):
                need(stat.S_IMODE(info.st_mode) == 0o700, 'private_directory_required'); directories[name] = fingerprint(info)
                child = os.open(row.name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=current)
                try: walk(child, name, depth + 1)
                finally: os.close(child)
            else:
                need(stat.S_ISREG(info.st_mode) and len(result) < MAX_ENTRIES, 'closed_inventory_required')
                _, pin = read_at(current, row.name, value['max_object_bytes']); result[name] = pin
                total += pin['size']; need(total <= value['max_total_bytes'], 'total_byte_bound')
    try: walk(fd, '', 0)
    finally: os.close(fd)
    expected = {row['path']: row['sha256'] for row in value['entries']}
    need(set(result) == set(expected) and all(result[n]['sha256'] == h for n, h in expected.items()),
         'closed_inventory_changed')
    return {'root': root_info, 'directories': directories, 'files': result, 'bytes': total}


def local_keys(path, expected):
    raw, info = read(path)
    need(info['sha256'] == expected, 'source_keyring_changed'); value = strict(raw)
    need(type(value) is dict and set(value) == {'version', 'active', 'keys'}
         and type(value['version']) is int and value['version'] == 1 and type(value['keys']) is dict
         and 1 <= len(value['keys']) <= 32 and value['active'] in value['keys'], 'source_keyring_invalid')
    keys = {}
    for name, encoded in value['keys'].items():
        need(identifier(name), 'source_key_identifier')
        try: clear = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError): raise MigrationError('source_keyring_invalid') from None
        need(len(clear) == 32 and base64.b64encode(clear).decode() == encoded, 'source_keyring_invalid'); keys[name] = clear
    return value['active'], keys, info


def decode(raw, kind, context, keys, limit):
    """Authenticate the entire input before returning bounded in-memory plaintext."""
    if kind == 'sealed-json':
        value = strict(raw)
        need(type(value) is dict and set(value) == {'version', 'key_id', 'nonce', 'ciphertext'}
             and type(value['version']) is int and value['version'] == 1
             and value['key_id'] in keys, 'sealed_record_invalid')
        try:
            nonce = base64.b64decode(value['nonce'], validate=True)
            encrypted = base64.b64decode(value['ciphertext'], validate=True)
            need(len(nonce) == 12 and 16 <= len(encrypted) <= min(limit, MAX_RECORD) + 16, 'sealed_record_bound')
            clear = AESGCM(keys[value['key_id']]).decrypt(nonce, encrypted, crypto._context(context).encode())
            strict(clear)
            return clear, value['key_id']
        except MigrationError: raise
        except Exception: raise MigrationError('source_authentication_failed') from None
    incoming = io.BytesIO(raw)
    need(incoming.read(8) == crypto.MAGIC, 'envelope_format')
    length_raw = incoming.read(4); need(len(length_raw) == 4, 'envelope_truncated')
    length = struct.unpack('>I', length_raw)[0]; need(1 <= length <= crypto.MAX_HEADER, 'envelope_header_bound')
    header_raw = incoming.read(length); header = strict(header_raw)
    need(type(header) is dict and set(header) == {'version', 'algorithm', 'key_id', 'context_sha256',
         'plaintext_size', 'plaintext_sha256', 'chunk_size', 'nonce_prefix'} and type(header['version']) is int
         and header['version'] == 1 and header['algorithm'] == 'AES-256-GCM-chunked-v1'
         and header['chunk_size'] == crypto.CHUNK and header['context_sha256'] == crypto._context(context)
         and type(header['plaintext_size']) is int and 0 <= header['plaintext_size'] <= limit
         and hash_value(header['plaintext_sha256']) and header['key_id'] in keys, 'envelope_header_invalid')
    try: nonce = base64.b64decode(header['nonce_prefix'], validate=True)
    except (ValueError, TypeError): raise MigrationError('envelope_header_invalid') from None
    need(len(nonce) == 8, 'envelope_nonce'); cipher = AESGCM(keys[header['key_id']]); aad = hashlib.sha256(header_raw).digest()
    clear = bytearray(); counter = 0
    while True:
        frame = incoming.read(4); need(len(frame) == 4, 'envelope_truncated')
        size = struct.unpack('>I', frame)[0]; need(16 <= size <= crypto.CHUNK + 16, 'envelope_frame_bound')
        data = incoming.read(size); need(len(data) == size, 'envelope_truncated')
        try: part = cipher.decrypt(nonce + struct.pack('>I', counter), data, aad + struct.pack('>I', counter))
        except Exception: raise MigrationError('source_authentication_failed') from None
        if not part:
            need(len(clear) == header['plaintext_size'] and sha(clear) == header['plaintext_sha256']
                 and not incoming.read(1), 'envelope_final_authentication'); return bytes(clear), header['key_id']
        clear.extend(part); counter += 1
        need(len(clear) <= header['plaintext_size'] and counter < 2**32 - 1, 'plaintext_bound')


def encode(clear, kind, context, active, key):
    if kind == 'sealed-json':
        nonce = secrets.token_bytes(12)
        return packed({'version': 1, 'key_id': active, 'nonce': base64.b64encode(nonce).decode(),
                       'ciphertext': base64.b64encode(AESGCM(key).encrypt(nonce, clear, crypto._context(context).encode())).decode()}) + b'\n'
    header = {'version': 1, 'algorithm': 'AES-256-GCM-chunked-v1', 'key_id': active,
              'context_sha256': crypto._context(context), 'plaintext_size': len(clear),
              'plaintext_sha256': sha(clear), 'chunk_size': crypto.CHUNK,
              'nonce_prefix': base64.b64encode(secrets.token_bytes(8)).decode()}
    body = packed(header); aad = hashlib.sha256(body).digest(); nonce = base64.b64decode(header['nonce_prefix'])
    result = io.BytesIO(); result.write(crypto.MAGIC + struct.pack('>I', len(body)) + body); cipher = AESGCM(key)
    for counter, offset in enumerate(range(0, len(clear), crypto.CHUNK)):
        part = cipher.encrypt(nonce + struct.pack('>I', counter), clear[offset:offset + crypto.CHUNK], aad + struct.pack('>I', counter))
        result.write(struct.pack('>I', len(part)) + part)
    counter = (len(clear) + crypto.CHUNK - 1) // crypto.CHUNK
    final = cipher.encrypt(nonce + struct.pack('>I', counter), b'', aad + struct.pack('>I', counter))
    result.write(struct.pack('>I', len(final)) + final); return result.getvalue()


class Journal:
    def __init__(self, parent, *, create):
        self.parent = parent; self.fd = os.open('journal.ndjson', os.O_RDWR | os.O_APPEND | NOFOLLOW |
                                              (os.O_CREAT | os.O_EXCL if create else 0), 0o600, dir_fd=parent)
        try:
            info = os.fstat(self.fd)
            need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600
                 and info.st_nlink == 1 and info.st_size <= MAX_JOURNAL, 'journal_custody')
            self.identity = (info.st_dev, info.st_ino); self.events = []; self.previous = '0' * 64
            os.lseek(self.fd, 0, os.SEEK_SET); raw = os.read(self.fd, MAX_JOURNAL + 1)
            need(len(raw) <= MAX_JOURNAL and (not raw or raw.endswith(b'\n')), 'journal_incomplete')
            for line in raw.splitlines():
                value = strict(line)
                need(type(value) is dict and set(value) == {'sequence', 'previous_sha256', 'event'}
                     and value['sequence'] == len(self.events) + 1 and value['previous_sha256'] == self.previous
                     and type(value['event']) is dict, 'journal_chain_invalid')
                self.events.append(value['event']); self.previous = sha(line)
            self.size = len(raw); self.checksum = hashlib.sha256(raw); self.check()
        except BaseException:
            os.close(self.fd); raise

    def check(self):
        info = os.stat('journal.ndjson', dir_fd=self.parent, follow_symlinks=False)
        need((info.st_dev, info.st_ino) == self.identity and stat.S_ISREG(info.st_mode)
             and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600, 'journal_replaced')
        raw, _ = read_at(self.parent, 'journal.ndjson', MAX_JOURNAL)
        need(len(raw) == self.size and sha(raw) == self.checksum.hexdigest(), 'journal_changed')

    def append(self, event):
        self.check(); raw = packed({'sequence': len(self.events) + 1, 'previous_sha256': self.previous, 'event': event})
        need(os.fstat(self.fd).st_size + len(raw) + 1 <= MAX_JOURNAL, 'journal_bound')
        line = raw + b'\n'; remaining = memoryview(line)
        while remaining:
            count = os.write(self.fd, remaining); need(count > 0, 'journal_write_failed'); remaining = remaining[count:]
        os.fsync(self.fd); self.size += len(line); self.checksum.update(line); self.check(); self.events.append(event); self.previous = sha(raw)

    def close(self): os.close(self.fd)


class BudgetKMS:
    def __init__(self, client, journal, ceiling, guard):
        self.client = client; self.journal = journal; self.ceiling = ceiling; self.guard = guard
        self.used = sum(event.get('type') == 'kms-read-sdk-intent' for event in journal.events)
    def __getattr__(self, method):
        need(method in {'describe_key', 'decrypt'}, 'kms_operation_forbidden')
        def call(**kwargs):
            self.guard(); need(self.used < self.ceiling, 'kms_sdk_call_budget_exhausted'); self.used += 1
            self.journal.append({'type': 'kms-read-sdk-intent', 'ordinal': self.used, 'method': method})
            return getattr(self.client, method)(**kwargs)
        return call


def target_keys(value, provider):
    target = value['target']; raw, pin = read(target['file'])
    need(pin['sha256'] == target['sha256'], 'target_keyring_changed')
    metadata = kms.read_metadata(target['file'], target['region'], target['key_arn'], target['environment'])
    need(metadata == strict(raw), 'target_keyring_changed')
    ring = kms.KMSKeyring(target['file'], region=target['region'], key_arn=target['key_arn'],
                          environment=target['environment'], client=provider)
    ring.describe(); keys = {}
    for key_id, encoded in metadata['keys'].items():
        response = provider.decrypt(KeyId=target['key_arn'], CiphertextBlob=base64.b64decode(encoded, validate=True),
                                    EncryptionContext=kms.context(target['environment'], key_id), EncryptionAlgorithm='SYMMETRIC_DEFAULT')
        need(response.get('KeyId') == target['key_arn'] and response.get('EncryptionAlgorithm') == 'SYMMETRIC_DEFAULT'
             and type(response.get('Plaintext')) is bytes and len(response['Plaintext']) == 32, 'target_authentication_failed')
        keys[key_id] = response['Plaintext']
    need(read(target['file'])[1] == pin, 'target_keyring_changed')
    return metadata['active'], keys, pin


def same_file(current, expected):
    return all(current[k] == expected[k] for k in ('dev', 'ino', 'uid', 'mode', 'size', 'mtime_ns', 'sha256'))


def migrate(profile_path, *, resume=False, client=None, hook=lambda *_: None):
    """Original operation or explicit reconciliation; no original is overwritten."""
    need(os.getenv('TULSHE_KEY_MIGRATION_ENABLED') == '1', 'explicit_migration_opt_in_required')
    profile_path = absolute(profile_path); value, approval_pin = profile(profile_path)
    source_pin = inventory(value); _, old_keys, old_ring_pin = local_keys(value['source_keyring_file'], value['source_keyring_sha256'])
    target_raw, target_pin = read(value['target']['file']); need(target_pin['sha256'] == value['target']['sha256'], 'target_keyring_changed')
    target_metadata = kms.read_metadata(value['target']['file'], value['target']['region'], value['target']['key_arn'], value['target']['environment'])
    need(not set(old_keys) & set(target_metadata['keys']), 'key_identifier_collision')
    need(target_metadata == strict(target_raw) and (len(value['entries']) + 2) * (len(target_metadata['keys']) + 1) <= value['max_kms_sdk_calls'], 'insufficient_kms_read_budget')
    destination = Path(value['destination']); parent = directory(destination.parent, private=True)
    rootfd = lockfd = objects = journal = None
    bundle_identity = objects_identity = lock_identity = None
    parent_identity = {key: fingerprint(os.fstat(parent))[key] for key in ('dev', 'ino', 'uid', 'mode')}
    def directory_identity(info):
        need(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
             and stat.S_IMODE(info.st_mode) == 0o700, 'private_directory_required')
        return {key: fingerprint(info)[key] for key in ('dev', 'ino', 'uid', 'mode')}
    def guard():
        if rootfd is not None:
            current_parent = directory(destination.parent, private=True)
            try: need(directory_identity(os.fstat(current_parent)) == parent_identity, 'destination_parent_changed')
            finally: os.close(current_parent)
            current = directory(destination, private=True)
            try:
                need(directory_identity(os.fstat(current)) == directory_identity(os.fstat(rootfd)) == bundle_identity,
                     'destination_directory_changed')
            finally: os.close(current)
        if lock_identity is not None:
            info = os.stat('.lock', dir_fd=rootfd, follow_symlinks=False)
            need(stat.S_ISREG(info.st_mode) and fingerprint(info) == lock_identity,
                 'migration_lock_changed')
        if objects is not None:
            try:
                linked = os.stat('objects', dir_fd=rootfd, follow_symlinks=False)
                opened = os.fstat(objects)
                need(directory_identity(linked) == directory_identity(opened) == objects_identity
                     and opened.st_dev == os.fstat(rootfd).st_dev, 'objects_directory_changed')
                current_objects = directory(destination / 'objects', private=True)
                try: need(directory_identity(os.fstat(current_objects)) == objects_identity, 'objects_directory_changed')
                finally: os.close(current_objects)
            except (OSError, MigrationError):
                raise MigrationError('objects_directory_changed') from None
        check_approval(profile_path, approval_pin)
        need(local_keys(value['source_keyring_file'], value['source_keyring_sha256'])[2] == old_ring_pin, 'source_keyring_changed')
        need(read(value['target']['file'])[1] == target_pin, 'target_keyring_changed')
    try:
        if not resume: os.mkdir(destination.name, mode=0o700, dir_fd=parent); os.fsync(parent)
        rootfd = directory(destination, private=True)
        bundle_identity = directory_identity(os.fstat(rootfd))
        need(directory_identity(os.stat(destination.name, dir_fd=parent, follow_symlinks=False)) == bundle_identity,
             'destination_directory_changed')
        lockfd = os.open('.lock', os.O_RDWR | NOFOLLOW | (os.O_CREAT | os.O_EXCL if not resume else 0), 0o600, dir_fd=rootfd)
        lock_info = os.fstat(lockfd)
        need(stat.S_ISREG(lock_info.st_mode) and lock_info.st_uid == os.getuid()
             and stat.S_IMODE(lock_info.st_mode) == 0o600 and lock_info.st_nlink == 1
             and lock_info.st_size == 0, 'migration_lock_invalid')
        lock_identity = fingerprint(lock_info)
        try: fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise MigrationError('migration_already_running') from None
        if not resume: os.mkdir('objects', mode=0o700, dir_fd=rootfd)
        objects = os.open('objects', os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=rootfd)
        objects_identity = directory_identity(os.fstat(objects))
        guard()
        if not resume:
            intent = {'schema_version': VERSION, 'profile_sha256': approval_pin['sha256'], 'source_inventory': source_pin,
                      'source_keyring': old_ring_pin, 'target_keyring': target_pin,
                      'bundle_directory': bundle_identity, 'objects_directory': objects_identity,
                      'lock_file': lock_identity, 'created_at': now().isoformat()}
            need(len(packed(intent)) + 1 <= MAX_PROFILE, 'intent_bound')
            new_at(rootfd, 'intent.json', packed(intent) + b'\n')
        intent_raw, _ = read_at(rootfd, 'intent.json', MAX_PROFILE); intent = strict(intent_raw)
        need(intent['schema_version'] == VERSION and intent['profile_sha256'] == approval_pin['sha256']
             and intent['source_inventory'] == source_pin and intent['source_keyring'] == old_ring_pin
             and intent['target_keyring'] == target_pin, 'original_intent_changed')
        need(intent.get('bundle_directory') == bundle_identity
             and intent.get('objects_directory') == objects_identity and intent.get('lock_file') == lock_identity,
             'original_destination_custody_changed')
        guard()
        journal = Journal(rootfd, create=not resume)
        if not resume: journal.append({'type': 'migration-intent', 'intent_sha256': sha(intent_raw)})
        need(journal.events and journal.events[0] == {'type': 'migration-intent', 'intent_sha256': sha(intent_raw)}, 'journal_intent_mismatch')
        guard()
        actual = client if client is not None else kms.client_for(value['target']['region'])
        provider = BudgetKMS(actual, journal, value['max_kms_sdk_calls'], guard)
        active, keys, _ = target_keys(value, provider)
        need(not set(keys) & set(old_keys), 'key_identifier_collision')
        need(all(keys[active] != old for old in old_keys.values()), 'target_reuses_original_key_material')
        key_hashes = {name: sha(key) for name, key in keys.items()}
        auth = [e for e in journal.events if e.get('type') == 'target-authenticated']
        if auth: need(auth == [{'type': 'target-authenticated', 'active': active, 'key_sha256': key_hashes}], 'target_key_material_changed')
        else: journal.append({'type': 'target-authenticated', 'active': active, 'key_sha256': key_hashes})
        receipts = []
        for entry in value['entries']:
            guard(); need(inventory(value) == source_pin, 'source_inventory_changed')
            source_raw, pin = read(Path(value['source_root']) / entry['path'], value['max_object_bytes'])
            need(pin == source_pin['files'][entry['path']], 'source_changed')
            clear, source_key = decode(source_raw, entry['kind'], entry['context'], old_keys, value['max_object_bytes'])
            name = sha(entry['path'].encode()) + ('.enc' if entry['kind'] == 'envelope' else '.json')
            existing = [e for e in journal.events if e.get('type') == 'object-complete' and e.get('name') == name]
            prepared = [e for e in journal.events if e.get('type') == 'object-prepared' and e.get('name') == name]
            started = [e for e in journal.events if e.get('type') == 'object-intent' and e.get('name') == name]
            need(len(existing) <= 1 and len(prepared) <= 1 and len(started) <= 1, 'duplicate_object_state')
            if existing:
                need(prepared and existing[0]['receipt'] == prepared[0]['receipt'], 'completed_receipt_mismatch')
                out_raw, out_pin = read_at(objects, name, value['max_object_bytes'] + MAX_PROFILE)
                need(same_file(out_pin, prepared[0]['output_pin']), 'completed_output_changed')
                opened, output_key = decode(out_raw, entry['kind'], entry['context'], keys, value['max_object_bytes'])
                need(opened == clear and output_key == active, 'completed_plaintext_changed'); receipts.append(existing[0]['receipt']); continue
            if started and not prepared: raise MigrationError('partial_output_requires_reconciliation')
            if not prepared:
                fresh_active, fresh_keys, _ = target_keys(value, provider)
                need(fresh_active == active and {n: sha(k) for n, k in fresh_keys.items()} == key_hashes, 'target_key_material_changed')
                output = encode(clear, entry['kind'], entry['context'], active, keys[active])
                need(decode(output, entry['kind'], entry['context'], keys, value['max_object_bytes'])[0] == clear, 'reencryption_self_check')
                temporary = '.partial-' + name + '-' + secrets.token_hex(12)
                journal.append({'type': 'object-intent', 'name': name, 'temporary': temporary, 'source_sha256': entry['sha256']})
                hook('before_write', name); guard(); new_at(objects, temporary, output); hook('after_write', name); guard()
                _, output_pin = read_at(objects, temporary, value['max_object_bytes'] + MAX_PROFILE)
                receipt = {'path': entry['path'], 'kind': entry['kind'], 'context_sha256': crypto._context(entry['context']),
                           'source_ciphertext_sha256': entry['sha256'], 'destination_ciphertext_sha256': sha(output),
                           'plaintext_sha256': sha(clear), 'plaintext_size': len(clear), 'source_key_id': source_key,
                           'target_key_id': active, 'output': name}
                prepared_event = {'type': 'object-prepared', 'name': name, 'temporary': temporary,
                                  'output_pin': output_pin, 'receipt': receipt}
                guard(); journal.append(prepared_event); prepared = [prepared_event]; hook('after_prepared', name)
            event = prepared[0]; temporary = event['temporary']; receipt = event['receipt']
            need(receipt['path'] == entry['path'] and receipt['source_ciphertext_sha256'] == entry['sha256']
                 and receipt['plaintext_sha256'] == sha(clear) and receipt['target_key_id'] == active, 'prepared_scope_changed')
            try: out_raw, out_pin = read_at(objects, name, value['max_object_bytes'] + MAX_PROFILE, links=(1, 2))
            except FileNotFoundError:
                temp_raw, temp_pin = read_at(objects, temporary, value['max_object_bytes'] + MAX_PROFILE)
                need(same_file(temp_pin, event['output_pin']), 'prepared_output_changed')
                guard(); os.link(temporary, name, src_dir_fd=objects, dst_dir_fd=objects, follow_symlinks=False); os.fsync(objects); hook('after_link', name); guard()
                out_raw, out_pin = read_at(objects, name, value['max_object_bytes'] + MAX_PROFILE, links=2)
            need(same_file(out_pin, event['output_pin']) and decode(out_raw, entry['kind'], entry['context'], keys, value['max_object_bytes'])[0] == clear, 'published_output_changed')
            try:
                _, temp_pin = read_at(objects, temporary, value['max_object_bytes'] + MAX_PROFILE, links=2)
                need(same_file(temp_pin, event['output_pin']), 'temporary_output_changed'); guard(); os.unlink(temporary, dir_fd=objects); os.fsync(objects); guard()
            except FileNotFoundError: need(out_pin['nlink'] == 1, 'unknown_output_links')
            guard(); need(inventory(value) == source_pin, 'source_inventory_changed')
            journal.append({'type': 'object-complete', 'name': name, 'receipt': receipt}); receipts.append(receipt); hook('after_complete', name); guard()
        guard(); need(inventory(value) == source_pin, 'source_inventory_changed')
        fresh_active, fresh_keys, _ = target_keys(value, provider)
        need(fresh_active == active and {n: sha(k) for n, k in fresh_keys.items()} == key_hashes, 'target_key_material_changed')
        guard()
        need(set(os.listdir(objects)) == {r['output'] for r in receipts}, 'unrecognized_destination_entry')
        need(set(os.listdir(rootfd)) <= {'.lock', 'objects', 'intent.json', 'journal.ndjson', 'receipt.json'}, 'unrecognized_bundle_entry')
        planned = [e for e in journal.events if e.get('type') == 'ready-to-seal']; need(len(planned) <= 1, 'duplicate_seal_intent')
        if planned: result = planned[0]['receipt']
        else:
            result = {'schema_version': VERSION, 'migration_id': value['migration_id'], 'profile_sha256': approval_pin['sha256'],
                      'source_inventory_sha256': sha(packed(source_pin)), 'objects': receipts,
                      'destination_inventory_sha256': sha(packed({r['output']: r['destination_ciphertext_sha256'] for r in receipts})),
                      'source_keys_must_be_retained': sorted({r['source_key_id'] for r in receipts}),
                      'source_ciphertexts_retained': True, 'source_keys_retained': True, 'plaintext_written': False,
                      'deployment_switched': False, 'global_no_references_verified': False, 'retirement_ready': False,
                      'managed_kms_qualified': False, 'production_eligible': False,
                      'kms_read_sdk_calls_consumed_at_seal_plan': provider.used, 'sealed_at': now().isoformat()}
            journal.append({'type': 'ready-to-seal', 'receipt': result}); hook('before_seal', '')
        guard()
        expected_receipt = packed(result) + b'\n'
        try: old_receipt, _ = read_at(rootfd, 'receipt.json', MAX_PROFILE)
        except FileNotFoundError: guard(); new_at(rootfd, 'receipt.json', expected_receipt); hook('after_seal', '')
        else: need(old_receipt == expected_receipt, 'seal_receipt_changed')
        guard()
        completed = [e for e in journal.events if e.get('type') == 'migration-complete']
        expected = {'type': 'migration-complete', 'receipt_sha256': sha(expected_receipt)}
        need(not completed or completed == [expected], 'seal_journal_changed')
        if not completed: journal.append(expected)
        guard()
        return {'status': 'COPIED_AND_VERIFIED', 'objects': len(receipts), 'receipt_sha256': sha(expected_receipt),
                'kms_read_sdk_calls_consumed': provider.used, 'source_overwritten': False, 'plaintext_written': False,
                'deployment_switched': False, 'retirement_ready': False, 'managed_kms_qualified': False, 'production_eligible': False}
    except MigrationError: raise
    except Exception: raise MigrationError('migration_unavailable_or_invalid') from None
    finally:
        if journal is not None: journal.close()
        for fd in (objects, lockfd, rootfd, parent):
            if fd is not None: os.close(fd)


def plan(profile_path):
    """Network-free source-authentication plan; no destination or key mutation."""
    value, approval = profile(profile_path); snapshot = inventory(value)
    _, keys, source_ring_pin = local_keys(value['source_keyring_file'], value['source_keyring_sha256'])
    raw, target_pin = read(value['target']['file'])
    need(target_pin['sha256'] == value['target']['sha256'], 'target_keyring_changed')
    target = kms.read_metadata(value['target']['file'], value['target']['region'], value['target']['key_arn'], value['target']['environment'])
    need(target == strict(raw) and not set(keys) & set(target['keys']), 'target_profile')
    calls = (len(value['entries']) + 2) * (len(target['keys']) + 1)
    need(calls <= value['max_kms_sdk_calls'], 'insufficient_kms_read_budget')
    for entry in value['entries']:
        source_raw, pin = read(Path(value['source_root']) / entry['path'], value['max_object_bytes'])
        need(pin == snapshot['files'][entry['path']], 'source_changed')
        decode(source_raw, entry['kind'], entry['context'], keys, value['max_object_bytes'])
    check_approval(profile_path, approval)
    need(inventory(value) == snapshot and local_keys(value['source_keyring_file'], value['source_keyring_sha256'])[2] == source_ring_pin
         and read(value['target']['file'])[1] == target_pin, 'plan_inputs_changed')
    return {'status': 'PLANNED', 'objects': len(value['entries']), 'ciphertext_bytes': snapshot['bytes'],
            'source_inventory_sha256': sha(packed(snapshot)), 'source_plaintext_authenticated': True,
            'target_kms_authentication_pending': True, 'minimum_new_run_kms_read_sdk_calls': calls,
            'destination_created': False, 'plaintext_written': False, 'deployment_switched': False,
            'retirement_ready': False, 'managed_kms_qualified': False, 'production_eligible': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('operation', choices=['plan', 'migrate', 'resume'])
    parser.add_argument('--profile', required=True); args = parser.parse_args(); os.umask(0o077)
    try: result = plan(args.profile) if args.operation == 'plan' else migrate(args.profile, resume=args.operation == 'resume')
    except Exception as error:
        print(json.dumps({'status': 'BLOCKED', 'code': error.code if isinstance(error, MigrationError) else 'migration_unavailable_or_invalid',
                          'source_overwritten': False, 'deployment_switched': False, 'retirement_ready': False})); return 2
    print(json.dumps(result, sort_keys=True)); return 0


if __name__ == '__main__': raise SystemExit(main())
