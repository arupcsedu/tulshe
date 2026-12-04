"""Bounded encrypted custody for the separate native-training registry.

No database, worker, network, model, GPU or cloud interface is invoked. A restore
preserves source identity and DENY history, but never restores serving authority.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import argparse
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import struct
import tempfile
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from ml.native import profiles, protocol
from services.api.crypto import Keyring, encrypt_file, decrypt_file

MAGIC = b'TULSHENR1'
MAX_BYTES = 512 * 1024**2
MAX_FILE = protocol.MAX_BYTES + 28
MAX_INDEX = 8 * 1024**2
MAX_FILES = 4096
ROOT_FILES = {'signing-key.pem', 'public-key.pem', 'encryption-key', 'control.json'}
HEX = re.compile(r'[a-f0-9]{64}')


class RecoveryError(ValueError):
    def __init__(self, code): self.code = code; super().__init__('Native registry custody rejected: ' + code)


def require(value, code):
    if not value: raise RecoveryError(code)


def checksum(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()


def instant(value=None):
    value = value or datetime.now(timezone.utc)
    require(isinstance(value, datetime) and value.tzinfo is not None, 'clock')
    return value.astimezone(timezone.utc)


def expiry(value):
    try: result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (ValueError, TypeError, AttributeError): raise RecoveryError('expiry') from None
    require(result.tzinfo is not None, 'expiry'); return result


def directory(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and path.is_dir() and not path.is_symlink() and
        path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077, 'directory')
    return path


def regular(path, maximum=MAX_FILE):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not path.is_symlink() and info.st_nlink == 1 and
        info.st_uid == os.getuid() and not info.st_mode & 0o077 and 0 <= info.st_size <= maximum, 'file')
    return info


def read(path, maximum=MAX_INDEX):
    regular(path, maximum); return protocol.loads(path.read_bytes(), maximum)


def approved(name):
    return name in ROOT_FILES or re.fullmatch(r'(?:namespaces/[a-f0-9]{64}\.json|encrypted/[a-f0-9]{64}\.bin)', name) is not None


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())


@contextmanager
def scratch():
    parent = Path('/dev/shm/tulshe-native-registry-recovery')
    parent.mkdir(mode=0o700, exist_ok=True); directory(parent)
    with tempfile.TemporaryDirectory(prefix='custody-', dir=parent) as temporary:
        root = Path(temporary); root.chmod(0o700); yield root


@contextmanager
def source_lock(root):
    path = root / 'registry.lock'; before = regular(path, 4096)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        require((os.fstat(fd).st_dev, os.fstat(fd).st_ino) == (before.st_dev, before.st_ino), 'lock_changed')
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        yield
        require((path.stat().st_dev, path.stat().st_ino) == (before.st_dev, before.st_ino), 'lock_changed')
    except BlockingIOError: raise RecoveryError('registry_busy') from None
    finally: os.close(fd)


def envelope(value, key):
    return {'algorithm': 'Ed25519', 'manifest': value, 'signature': base64.b64encode(key.sign(profiles.packed(value))).decode()}


def verified(value, public):
    require(type(value) is dict and set(value) == {'algorithm', 'manifest', 'signature'} and value['algorithm'] == 'Ed25519', 'signature')
    try: public.verify(protocol.b64(value['signature'], 64), profiles.packed(value['manifest']))
    except Exception: raise RecoveryError('signature') from None
    return value['manifest']


def inventory(root):
    result = {}
    for path in sorted(root.iterdir()):
        require(not path.is_symlink(), 'symlink')
        if path.name == 'registry.lock': regular(path, 4096); continue
        if path.name in {'namespaces', 'encrypted'}:
            directory(path)
            children = list(path.iterdir())
        else: children = [path]
        for child in children:
            name = child.relative_to(root).as_posix(); require(approved(name), 'unapproved_path')
            regular(child, 4096 if name in {'signing-key.pem', 'public-key.pem', 'encryption-key'} else MAX_INDEX if name.endswith('.json') else MAX_FILE)
            result[name] = {'bytes': child.stat().st_size, 'sha256': checksum(child)}
            require(len(result) <= MAX_FILES and sum(row['bytes'] for row in result.values()) <= MAX_BYTES, 'archive_limit')
    require(ROOT_FILES <= set(result), 'keys_or_control_missing'); return result


def validate(root, when):
    """Authenticate source metadata and every indexed active ciphertext."""
    files = inventory(root)
    try:
        key = serialization.load_pem_private_key((root / 'signing-key.pem').read_bytes(), None)
        public = serialization.load_pem_public_key((root / 'public-key.pem').read_bytes())
    except (ValueError, TypeError): raise RecoveryError('key') from None
    require(isinstance(key, Ed25519PrivateKey) and isinstance(public, Ed25519PublicKey) and key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw) ==
        public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw), 'key')
    aes = (root / 'encryption-key').read_bytes(); require(len(aes) == 32, 'key')
    control = verified(read(root / 'control.json'), public)
    require(type(control) is dict and set(control) in ({'version', 'paused', 'actions'}, {'version', 'paused', 'actions', 'recovery'}) and
        control['version'] == 1 and type(control['paused']) is bool and type(control['actions']) is dict, 'control')
    if 'recovery' in control:
        item = control['recovery']
        require(type(item) is dict and set(item) == {'backup_id', 'restored_at', 'source_inventory_sha256', 'serving_enabled', 'requires_fresh_authority'} and
            re.fullmatch('[a-f0-9]{32}', str(item['backup_id'])) and HEX.fullmatch(str(item['source_inventory_sha256'])) and
            item['serving_enabled'] is False and item['requires_fresh_authority'] is True, 'recovery_control')
        expiry(item['restored_at'])
    for ident, action in control['actions'].items():
        require(protocol.ident(ident) and type(action) is dict and set(action) == {'workspace_namespace', 'kind', 'digest', 'id'} and
            protocol.ident(action['workspace_namespace']) and protocol.ident(action['id']) and
            action['kind'] in {'fixture', 'train', 'evaluate', 'register', 'deploy'} and HEX.fullmatch(str(action['digest'])), 'action')
    states = {}; blobs = {}; inactive = set(); expiries = []
    for name in files:
        if not name.startswith('namespaces/'): continue
        state = verified(read(root / name), public); workspace = state.get('workspace_namespace')
        require(type(state) is dict and set(state) == {'version', 'workspace_namespace', 'datasets', 'runs', 'releases', 'policies'} and
            state['version'] == 1 and protocol.ident(workspace) and
            name == 'namespaces/' + profiles.digest({'workspace': workspace}) + '.json' and workspace not in states and
            all(type(state[field]) is dict for field in ('datasets', 'runs', 'releases', 'policies')), 'namespace')
        states[workspace] = state
        def entity(kind, ident):
            row = state[kind].get(ident)
            require(type(row) is dict and row.get('id') == ident and row.get('workspace_namespace') == workspace and
                protocol.ident(ident) and protocol.ident(row.get('owner_id')) and row.get('profile_id') in profiles.PROFILES, 'entity_scope')
            return row
        def blob(kind, ident, row, active):
            name = 'encrypted/' + profiles.digest({'workspace': workspace, 'kind': kind, 'id': ident}) + '.bin'
            require(name not in blobs and name not in inactive, 'blob_alias')
            if not active: inactive.add(name); return
            require(name in files and files[name]['sha256'] == row.get('bundle_sha256'), 'blob_missing_or_changed')
            raw = (root / name).read_bytes()
            try: clear = AESGCM(aes).decrypt(raw[:12], raw[12:], profiles.packed({'workspace': workspace, 'kind': kind, 'id': ident}))
            except Exception: raise RecoveryError('ciphertext') from None
            value = protocol.loads(clear); blobs[name] = {'workspace': workspace, 'dataset_id': row['id'] if kind == 'dataset' else row['dataset_id']}
            if kind == 'dataset':
                require(type(value) is dict and set(value) == {'dataset', 'objects'} and type(value['dataset']) is dict and type(value['objects']) is dict, 'dataset')
                data = value['dataset']
                require(data.get('dataset_id') == ident and data.get('workspace_namespace') == workspace and
                    data.get('dataset_digest') == row['dataset_digest'] == profiles.dataset_digest(data) and
                    data.get('rights_approved') is True and data.get('production_data') is False and
                    data.get('license') == 'CC0-1.0' and data.get('purpose') == 'training', 'dataset_rights')
                expected = protocol._dataset_objects(data)
                require(set(value['objects']) == set(expected) and all(hashlib.sha256(protocol.b64(value['objects'][path])).hexdigest() == digest for path, digest in expected.items()), 'dataset_objects')
            else:
                require(type(value) is dict and set(value) == {'manifest.json', 'state.safetensors', 'adapter.json', 'adapter_model.safetensors'}, 'run_bundle')
                decoded = {key: protocol.b64(item) for key, item in value.items()}
                manifest = protocol.loads(decoded['manifest.json']); adapter = protocol.loads(decoded['adapter.json']); config = manifest.get('config', {})
                from ml.native.registry import _full_state_manifest, _tensor_header
                _full_state_manifest(manifest); _tensor_header(decoded['state.safetensors'], manifest['tensor_specs'])
                expected_adapter = {item['name']: {'shape': item['shape'], 'dtype': item['dtype']} for item in manifest['adapter_spec']}
                _tensor_header(decoded['adapter_model.safetensors'], expected_adapter)
                require(config.get('workspace_namespace') == workspace and config.get('id') == row['profile_id'] and
                    config.get('dataset_digest') == row['dataset_digest'] and manifest.get('checkpoint_digest') == row.get('checkpoint_digest') and
                    manifest.get('checkpoint_digest') == profiles.digest({key: item for key, item in manifest.items() if key != 'checkpoint_digest'}) and
                    manifest.get('tensor_sha256') == row.get('tensor_sha256') == hashlib.sha256(decoded['state.safetensors']).hexdigest() and
                    adapter.get('config') == config and adapter.get('checkpoint_digest') == row.get('checkpoint_digest') and
                    adapter.get('adapter_sha256') == row.get('adapter_sha256') == hashlib.sha256(decoded['adapter_model.safetensors']).hexdigest(), 'run_artifact_binding')
        active_sources = {}
        for ident in state['datasets']:
            row = entity('datasets', ident)
            require(row.get('dataset_id') == ident and type(row.get('revoked')) is bool and HEX.fullmatch(str(row.get('dataset_digest'))), 'dataset')
            active = not row['revoked'] and expiry(row['retain_until']) > when; active_sources[ident] = active
            if active: expiries.append(expiry(row['retain_until']))
            blob('dataset', ident, row, active)
        for ident in state['runs']:
            row = entity('runs', ident); source = entity('datasets', row.get('dataset_id'))
            require(row.get('run_id') == ident and all(row.get(field) == source[field] for field in ('owner_id', 'profile_id', 'dataset_digest')) and
                row.get('retain_until') == source['retain_until'] and
                type(row.get('steps')) is int and 1 <= row['steps'] <= 4 and type(row.get('total_steps')) is int and
                0 <= row['total_steps'] <= row['steps'], 'run')
            if row.get('resume_run_id'):
                prior = entity('runs', row['resume_run_id'])
                require(all(row.get(field) == prior.get(field) for field in ('owner_id', 'profile_id', 'dataset_id', 'dataset_digest')), 'resume_source')
            if row.get('bundle_sha256'): blob('run', ident, row, active_sources[source['id']])
        for ident in state['releases']:
            row = entity('releases', ident); source = entity('datasets', row.get('dataset_id')); run = entity('runs', row.get('run_id'))
            require(row.get('release_id') == ident and all(row.get(field) == run.get(field) for field in
                ('owner_id', 'profile_id', 'dataset_id', 'dataset_digest', 'adapter_sha256', 'checkpoint_digest')) and
                row.get('retain_until') == source['retain_until'] and run.get('bundle_sha256') and
                type(row.get('retired')) is bool and type(row.get('serve_enabled')) is bool and
                (not row['retired'] or row['serve_enabled'] is False), 'release')
        for subject, policy in state['policies'].items():
            require(protocol.ident(subject) and type(policy) is dict and set(policy) == {'profile_id', 'dataset_id', 'release_id', 'envelope'}, 'policy')
            claims = protocol.verify_authorization(policy['envelope'], public, check_expiry=False); source = entity('datasets', policy['dataset_id'])
            require(claims['workspace_id'] == workspace and claims['subject_id'] == subject and claims['profile_id'] == policy['profile_id'] == source['profile_id'] and
                (policy['release_id'] is None or policy['release_id'] in state['releases'] and state['releases'][policy['release_id']]['dataset_id'] == source['id']), 'policy_scope')
    actual_blobs = {name for name in files if name.startswith('encrypted/')}
    require(actual_blobs <= set(blobs) | inactive, 'unindexed_blob')
    selected = {name: row for name, row in files.items() if name not in inactive}
    return {'key': key, 'public': public, 'control': control, 'states': states, 'files': files, 'selected': selected,
        'blobs': blobs, 'inactive': inactive, 'earliest_expiry': min(expiries).isoformat() if expiries else None}


def backup(root, destination, *, keyring, backup_id=None, now=None):
    root = directory(root); destination = Path(destination); when = instant(now)
    require(destination.is_absolute() and destination.parent.resolve() == destination.parent and not destination.exists() and
        not destination.is_symlink() and not destination.is_relative_to(root), 'destination')
    regular(Path(keyring.path), 32768); require(not Path(keyring.path).resolve().is_relative_to(root), 'recipient_key_must_be_separate')
    keyring.read(); ident = backup_id or secrets.token_hex(16); require(re.fullmatch('[a-f0-9]{32}', ident), 'backup_id')
    with scratch() as work, source_lock(root):
        source = validate(root, when); entries = [{'path': name, **row} for name, row in sorted(source['selected'].items())]
        total = sum(row['bytes'] for row in entries)
        manifest = {'schema_version': '1.0.0', 'backup_id': ident, 'created_at': when.isoformat(), 'files': entries,
            'total_bytes': total, 'source_inventory_sha256': profiles.digest(source['files']),
            'registry_public_key_sha256': checksum(root / 'public-key.pem'), 'earliest_source_expiry': source['earliest_expiry']}
        header = profiles.packed(envelope(manifest, source['key'])); require(len(header) <= MAX_INDEX, 'archive_limit')
        plain_bytes = total + len(header) + len(MAGIC) + 4
        # Plain archive and its sealed copy coexist until exclusive publication.
        # Include chunk tags/lengths, the encryption header and bounded slack.
        scratch_bytes = 2 * plain_bytes + (plain_bytes // 65536 + 2) * 20 + 4096 + 65536
        capacity = os.statvfs(work)
        require(capacity.f_bavail * capacity.f_frsize >= scratch_bytes, 'scratch_capacity')
        plain = work / 'native-custody.bin'
        with plain.open('xb') as output:
            output.write(MAGIC + struct.pack('>I', len(header)) + header)
            for entry in entries:
                path = root / entry['path']; before = regular(path); fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, 'rb') as stream:
                    require((os.fstat(stream.fileno()).st_dev, os.fstat(stream.fileno()).st_ino) == (before.st_dev, before.st_ino), 'source_changed')
                    shutil.copyfileobj(stream, output, 65536)
        require(inventory(root) == source['files'], 'source_changed')
        sealed = work / 'sealed.enc'; encrypted = encrypt_file(plain, sealed, context='native-registry-custody:' + ident, keyring=keyring)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, 'wb') as output, sealed.open('rb') as incoming:
                shutil.copyfileobj(incoming, output, 65536); output.flush(); os.fsync(output.fileno())
            fsync_dir(destination.parent)
        except BaseException: destination.unlink(missing_ok=True); raise
        return {'status': 'PASS', 'backup_id': ident, 'registry_public_key_sha256': manifest['registry_public_key_sha256'],
            'source_inventory_sha256': manifest['source_inventory_sha256'], 'ciphertext_sha256': encrypted['ciphertext_sha256'],
            'entries': len(entries), 'source_bytes': total, 'omitted_inactive_payload_files': len(set(source['files']) & source['inactive']),
            'earliest_source_expiry': source['earliest_expiry'], 'source_modified': False, 'plaintext_archive_on_disk': False,
            'managed_kms_qualified': False, 'production_eligible': False}


def empty_target(path):
    path = Path(path)
    require(path.is_absolute() and path.parent.resolve() == path.parent and not path.is_symlink() and
        (not path.exists() or directory(path) == path and not any(path.iterdir())), 'restore_target')
    require(path.parent.is_dir() and path.parent.stat().st_uid == os.getuid() and not path.parent.stat().st_mode & 0o077, 'restore_parent')
    return path


def restore(source, target, *, keyring, backup_id, expected_registry_key_sha256, now=None):
    target = empty_target(target); source = Path(source); regular(source, MAX_BYTES + 16 * 1024**2)
    require(re.fullmatch('[a-f0-9]{32}', backup_id) and HEX.fullmatch(str(expected_registry_key_sha256)), 'restore_identity')
    regular(Path(keyring.path), 32768); when = instant(now)
    with scratch() as work:
        plain = work / 'native-custody.bin'; decrypt_file(source, plain, context='native-registry-custody:' + backup_id, keyring=keyring, max_bytes=MAX_BYTES + MAX_INDEX + 32)
        unpacked = work / 'registry'; unpacked.mkdir(mode=0o700)
        with plain.open('rb') as stream:
            require(stream.read(len(MAGIC)) == MAGIC, 'archive_format'); raw_length = stream.read(4); require(len(raw_length) == 4, 'archive_format')
            length = struct.unpack('>I', raw_length)[0]; require(0 < length <= MAX_INDEX, 'archive_limit')
            signed = protocol.loads(stream.read(length), MAX_INDEX); manifest = signed.get('manifest', {})
            require(manifest.get('schema_version') == '1.0.0' and manifest.get('backup_id') == backup_id and
                manifest.get('registry_public_key_sha256') == expected_registry_key_sha256 and
                type(manifest.get('files')) is list and 4 <= len(manifest['files']) <= MAX_FILES and
                type(manifest.get('total_bytes')) is int and 0 <= manifest['total_bytes'] <= MAX_BYTES, 'archive_manifest')
            names = set(); total = 0
            for entry in manifest['files']:
                require(type(entry) is dict and set(entry) == {'path', 'bytes', 'sha256'} and type(entry['path']) is str and
                    approved(entry['path']) and entry['path'] not in names and type(entry['bytes']) is int and
                    0 <= entry['bytes'] <= MAX_FILE and HEX.fullmatch(str(entry['sha256'])), 'archive_entry')
                names.add(entry['path']); total += entry['bytes']; require(total <= MAX_BYTES, 'archive_limit')
                path = unpacked / entry['path']; path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                remaining = entry['bytes']; hasher = hashlib.sha256()
                with path.open('xb') as output:
                    while remaining:
                        data = stream.read(min(65536, remaining)); require(data, 'archive_truncated'); remaining -= len(data); output.write(data); hasher.update(data)
                path.chmod(0o600); require(hasher.hexdigest() == entry['sha256'], 'archive_hash')
            require(total == manifest['total_bytes'] and ROOT_FILES <= names and not stream.read(1), 'archive_closure')
        require(checksum(unpacked / 'public-key.pem') == expected_registry_key_sha256, 'registry_identity')
        public = serialization.load_pem_public_key((unpacked / 'public-key.pem').read_bytes()); verified(signed, public)
        restored = validate(unpacked, when); key = restored['key']; expired = 0; denied = 0
        # The archive's active payloads may have expired since backup. They are
        # never republished into the recovered root.
        for workspace, state in restored['states'].items():
            inactive_ids = set()
            for ident, row in state['datasets'].items():
                if row['revoked'] or expiry(row['retain_until']) <= when:
                    inactive_ids.add(ident); expired += int(not row['revoked'])
                    row.update(revoked=True, state=row['state'] if row['revoked'] else 'expired', payload_purge_pending=False)
            for row in state['runs'].values():
                if row['dataset_id'] in inactive_ids: row['withdrawn'] = True
            for row in state['releases'].values():
                # A backup cannot know later revocations. No restored release
                # is eligible for an ordinary canary or serving authorization.
                row.update(serve_enabled=False, retired=True, state='retired', deployment_action_id=None, deployment_receipt=None)
            for policy in state['policies'].values():
                claims = policy['envelope']['manifest']
                if claims['allowed']:
                    policy['envelope'] = envelope({**claims, 'allowed': False, 'epoch': claims['epoch'] + 1}, key); denied += 1
            name = 'namespaces/' + profiles.digest({'workspace': workspace}) + '.json'
            (unpacked / name).write_bytes(profiles.packed(envelope(state, key)) + b'\n')
        for name in restored['inactive']: (unpacked / name).unlink(missing_ok=True)
        control = restored['control']; control['paused'] = True
        control['recovery'] = {'backup_id': backup_id, 'restored_at': when.isoformat(), 'source_inventory_sha256': manifest['source_inventory_sha256'],
            'serving_enabled': False, 'requires_fresh_authority': True}
        (unpacked / 'control.json').write_bytes(profiles.packed(envelope(control, key)) + b'\n')
        validate(unpacked, when)
        pending = Path(tempfile.mkdtemp(prefix='.native-recovery-', dir=target.parent)); pending.chmod(0o700)
        try:
            for path in sorted(unpacked.rglob('*')):
                if path.is_file(): write_new(pending / path.relative_to(unpacked), path.read_bytes())
            write_new(pending / 'registry.lock', b''); validate(pending, when)
            for folder in sorted((path for path in pending.rglob('*') if path.is_dir()), key=lambda path: len(path.parts), reverse=True):
                fsync_dir(folder)
            fsync_dir(pending)
            empty_target(target); os.rename(pending, target); fsync_dir(target.parent)
        finally:
            if pending.exists(): shutil.rmtree(pending)
        return {'status': 'PASS', 'backup_id': backup_id, 'registry_public_key_sha256': expected_registry_key_sha256,
            'source_inventory_sha256': manifest['source_inventory_sha256'], 'namespaces': len(restored['states']),
            'expired_sources_retired': expired, 'prior_allowed_subjects_denied': denied, 'admission_paused': True,
            'serving_enabled': False, 'requires_fresh_authority': True, 'source_modified': False,
            'plaintext_archive_on_disk': False, 'managed_kms_qualified': False, 'production_eligible': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('operation', choices=['backup', 'restore'])
    parser.add_argument('--registry', required=True, type=Path); parser.add_argument('--archive', required=True, type=Path)
    parser.add_argument('--keyring', required=True, type=Path); parser.add_argument('--backup-id'); parser.add_argument('--registry-key-sha256')
    args = parser.parse_args(); os.umask(0o077); ring = Keyring(args.keyring)
    try:
        if args.operation == 'backup': result = backup(args.registry, args.archive, keyring=ring, backup_id=args.backup_id)
        else: result = restore(args.archive, args.registry, keyring=ring, backup_id=args.backup_id or '', expected_registry_key_sha256=args.registry_key_sha256)
    except Exception as error:
        print(json.dumps({'status': 'FAIL', 'code': error.code if isinstance(error, RecoveryError) else 'custody_unavailable_or_invalid', 'production_eligible': False})); return 1
    print(json.dumps(result, sort_keys=True)); return 0


if __name__ == '__main__': raise SystemExit(main())
