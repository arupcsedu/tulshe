"""Lab-only signed authority; does not widen the closed native profile registry."""
from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager
import fcntl
import os
import secrets
import time

from ml.native.protocol import (b64, ident, loads, public_key, encrypt_result, decrypt_result,
                                packed, digest, MAX_BYTES)
from ml.native.profiles import NativeError, require
from . import dataset, spec

FIELDS = {'schema_version', 'request_id', 'workspace_id', 'profile_id', 'operation',
          'runtime_image_digest', 'executor_digest', 'response_key', 'payload', 'authorization'}
CLAIMS = {'subject_id', 'workspace_id', 'profile_id', 'allowed', 'epoch', 'expires_at', 'request_sha256'}


def verify(envelope, key, *, check_expiry=True):
    require(type(envelope) is dict and set(envelope) == {'algorithm', 'manifest', 'signature'}
            and envelope['algorithm'] == 'Ed25519', 'POLICY_SIGNATURE')
    value = envelope['manifest']
    require(type(value) is dict and set(value) == CLAIMS, 'POLICY_CLAIMS')
    try: public_key(key).verify(b64(envelope['signature'], 64), packed(value))
    except Exception: raise NativeError('POLICY_SIGNATURE') from None
    require(all(ident(value[k]) for k in ['subject_id', 'workspace_id', 'profile_id'])
            and value['profile_id'] == spec.PROFILE_ID and type(value['allowed']) is bool
            and type(value['epoch']) is int and 1 <= value['epoch'] <= 2**53-1, 'POLICY_CLAIMS')
    require(type(value['request_sha256']) is str and len(value['request_sha256']) == 64
            and all(c in '0123456789abcdef' for c in value['request_sha256']), 'POLICY_CLAIMS')
    try:
        expires = datetime.fromisoformat(value['expires_at'].replace('Z', '+00:00'))
        require(expires.tzinfo is not None, 'POLICY_EXPIRY')
    except (ValueError, TypeError, AttributeError): raise NativeError('POLICY_EXPIRY') from None
    if check_expiry and value['allowed']:
        require(time.time() < expires.timestamp() <= time.time() + spec.MAX_SECONDS + 90, 'POLICY_EXPIRED')
    return value


class Policies:
    def __init__(self, root, key):
        self.root = Path(root); self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        require(not self.root.is_symlink(), 'POLICY_SCOPE'); self.key = public_key(key)
    def path(self, workspace, subject):
        return self.root / (digest({'workspace': workspace, 'subject': subject}) + '.json')
    @contextmanager
    def locked(self):
        fd = os.open(self.root / '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try: fcntl.flock(fd, fcntl.LOCK_EX); yield
        finally: os.close(fd)
    def apply(self, envelope):
        value = verify(envelope, self.key); path = self.path(value['workspace_id'], value['subject_id'])
        with self.locked():
            if path.exists():
                require(not path.is_symlink(), 'POLICY_SCOPE')
                old = loads(path.read_bytes(), 16384); prior = verify(old, self.key, check_expiry=False)
                require(prior['workspace_id'] == value['workspace_id'] and prior['subject_id'] == value['subject_id']
                        and prior['profile_id'] == value['profile_id'], 'POLICY_SCOPE')
                require(prior['allowed'] or not value['allowed'], 'POLICY_DENIED')
                require(value['epoch'] >= prior['epoch'] and (value['epoch'] != prior['epoch']
                        or digest(envelope) == digest(old) or prior['allowed'] and not value['allowed']), 'POLICY_EPOCH')
            temp = path.with_name(path.name + '.' + secrets.token_hex(8))
            fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(packed(envelope)); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, path)
            fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
        return value
    def check(self, claims):
        path = self.path(claims['workspace_id'], claims['subject_id'])
        require(path.is_file() and not path.is_symlink(), 'POLICY_UNAVAILABLE')
        current = verify(loads(path.read_bytes(), 16384), self.key)
        require(current['allowed'] and current == claims, 'POLICY_CHANGED')
        return True


def validate_request(body, runtime_digest, executor_digest, key):
    require(type(body) is dict and set(body) == FIELDS and body['schema_version'] == 'ltx-lab-operation-v1',
            'REQUEST_FIELDS')
    require(ident(body['request_id']) and ident(body['workspace_id']) and body['profile_id'] == spec.PROFILE_ID,
            'REQUEST_SCOPE')
    require(body['runtime_image_digest'] == runtime_digest and body['executor_digest'] == executor_digest,
            'EXECUTOR_PINS')
    require(len(b64(body['response_key'], 32)) == 32, 'RESPONSE_KEY')
    require(body['operation'] == 'train_evaluate' and type(body['payload']) is dict
            and set(body['payload']) == {'settings', 'dataset_digest', 'run_id', 'attempt_id'}, 'OPERATION')
    payload = body['payload']; spec.settings(payload['settings'])
    require(payload['dataset_digest'] == dataset.dataset_manifest()['digest']
            and ident(payload['run_id']) and ident(payload['attempt_id']), 'DATASET_SCOPE')
    checksum = digest({k: v for k, v in body.items() if k != 'authorization'})
    claims = verify(body['authorization'], key)
    require(claims['allowed'] and claims['workspace_id'] == body['workspace_id']
            and claims['profile_id'] == body['profile_id'] and claims['subject_id'] == body['request_id']
            and claims['request_sha256'] == checksum, 'POLICY_BINDING')
    return claims, checksum
