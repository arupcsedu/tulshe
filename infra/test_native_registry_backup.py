"""Actual CPU crypto/file custody with synthetic registry-result fixtures only."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
from pathlib import Path
import struct

import pytest
from cryptography.hazmat.primitives import serialization
from infra import native_registry_backup as custody
from ml.native import profiles, protocol
from ml.native.registry import NativeRegistry
from ml.native.test_registry import synthetic_bundle
from services.api.crypto import Keyring, create_keyring

PROFILE = 'qwen35-9b-lora'; WORKSPACE = 'synthetic-recovery-workspace'


@pytest.fixture
def world(tmp_path):
    clock = datetime.now(timezone.utc)
    root = tmp_path / 'source'; registry = NativeRegistry(root, clock=lambda: clock)
    data = registry.fixture(WORKSPACE, 'synthetic-owner', PROFILE, 'synthetic-fixture')
    recipient = tmp_path / 'recipient.json'; create_keyring(recipient)
    return {'registry': registry, 'data': data, 'clock': clock, 'ring': Keyring(recipient),
        'archive': tmp_path / 'backup.enc', 'target': tmp_path / 'restored'}


def snapshot(world): return {str(path.relative_to(world['registry'].root)): custody.checksum(path) for path in world['registry'].root.rglob('*') if path.is_file()}


def backup(world): return custody.backup(world['registry'].root, world['archive'], keyring=world['ring'], now=world['clock'])


def restore(world, saved, **changes):
    args = {'keyring': world['ring'], 'backup_id': saved['backup_id'],
        'expected_registry_key_sha256': saved['registry_public_key_sha256'], 'now': world['clock']}
    args.update(changes)
    return custody.restore(world['archive'], world['target'], **args)


def completed_native_result_fixture(world, action, steps=4, resume=None):
    """Primitive synthetic tensors test custody, never native optimization."""
    registry = world['registry']; data = world['data']
    run = registry.create_run(WORKSPACE, 'synthetic-owner', PROFILE, data['id'], action, steps, resume)
    result, bundle = synthetic_bundle(data, steps)
    manifest = protocol.loads(protocol.b64(bundle['checkpoint/manifest.json']))
    name = manifest['adapter_spec'][0]['name']; shape = manifest['adapter_spec'][0]['shape']
    header = profiles.packed({name: {'shape': shape, 'dtype': 'F32', 'data_offsets': [0, 16]}})
    raw = struct.pack('<Q', len(header)) + header + b'\0' * 16
    adapter = {'schema_version': '1.0.0', 'format': 'named-lora-parameters-v1', 'config': manifest['config'],
        'adapter_file': 'adapter_model.safetensors', 'adapter_sha256': hashlib.sha256(raw).hexdigest(),
        'checkpoint_digest': manifest['checkpoint_digest'], 'tensors': {name: {'shape': shape, 'dtype': 'F32'}},
        'quality_qualified': False, 'production_eligible': False}
    bundle['adapter/adapter_model.safetensors'] = base64.b64encode(raw).decode()
    bundle['adapter/adapter.json'] = base64.b64encode(profiles.packed(adapter)).decode()
    result['metrics']['adapter_sha256'] = adapter['adapter_sha256']
    # The production geometry reader is deliberately not called for the tiny
    # metadata fixture. Custody still parses complete primitive state itself.
    original = registry._validate_artifacts
    registry._validate_artifacts = lambda workspace, row, flat: (manifest, adapter, steps)
    try: return registry.save_training(WORKSPACE, run['id'], result, bundle)
    finally: registry._validate_artifacts = original


def ready_fixture_release(world):
    registry = world['registry']; full = completed_native_result_fixture(world, 'synthetic-full')
    partial = completed_native_result_fixture(world, 'synthetic-partial', 2)
    resumed = completed_native_result_fixture(world, 'synthetic-resume', 4, partial['id'])
    registry.evaluate(WORKSPACE, resumed['id'], 'synthetic-evaluation')
    registry.save_evaluation(WORKSPACE, resumed['id'], {'before': {'loss': 1.}, 'after': {'loss': .9},
        'independently_recomputed': True, 'dataset_digest': world['data']['dataset_digest'], 'adapter_sha256': resumed['adapter_sha256']})
    release = registry.register(WORKSPACE, resumed['id'], 'synthetic-register')
    registry.deploy(WORKSPACE, release['id'], 'synthetic-deploy')
    registry.save_deployment(WORKSPACE, release['id'], {'actual_inference': True, 'adapter_sha256': release['adapter_sha256'],
        'result_digest': 'a' * 64, 'executor_digest': 'b' * 64, 'runtime_image_digest': 'sha256:' + 'c' * 64})
    return release


def test_actual_encrypted_roundtrip_preserves_source_and_requires_fresh_serving_authority(world):
    release = ready_fixture_release(world); registry = world['registry']
    registry.authorize(WORKSPACE, 'synthetic-old-job', 'd' * 64, profile_id=PROFILE, release_id=release['id'])
    before = snapshot(world); saved = backup(world); assert snapshot(world) == before
    assert b'The original project marker' not in world['archive'].read_bytes()
    result = restore(world, saved); assert result['admission_paused'] and result['serving_enabled'] is False
    recovered = NativeRegistry(world['target'], clock=lambda: world['clock'])
    status = recovered.status(WORKSPACE); assert status['paused'] is True
    item = recovered.release(WORKSPACE, release['id'], allow_retired=True)
    assert item['serve_enabled'] is False and item['retired'] is True and item['deployment_action_id'] is None
    with pytest.raises(ValueError): recovered.adapter_bundle(WORKSPACE, release['id'])
    with recovered.locked(): state = recovered._state(WORKSPACE)
    denied = state['policies']['synthetic-old-job']['envelope']
    assert protocol.verify_authorization(denied, recovered.authorization_key(), check_expiry=False)['allowed'] is False
    assert recovered.dataset_payload(WORKSPACE, world['data']['id'])['dataset']['dataset_digest'] == world['data']['dataset_digest']
    assert recovered.authorization_key() == registry.authorization_key()
    assert snapshot(world) == before and result['managed_kms_qualified'] is result['production_eligible'] is False


def test_withdrawn_source_deny_and_payload_erasure_survive_restore(world):
    registry = world['registry']; release = ready_fixture_release(world)
    registry.authorize(WORKSPACE, 'synthetic-retired-job', 'd' * 64, profile_id=PROFILE, release_id=release['id'])
    withdrawal = registry.withdraw(WORKSPACE, world['data']['id']); original_deny = withdrawal['policies'][0]
    saved = backup(world); restore(world, saved); recovered = NativeRegistry(world['target'])
    assert recovered.release(WORKSPACE, release['id'], allow_retired=True)['retired'] is True
    with recovered.locked(): state = recovered._state(WORKSPACE)
    assert state['policies']['synthetic-retired-job']['envelope'] == original_deny
    assert not list((world['target'] / 'encrypted').glob('*.bin'))


def test_restore_after_expiry_never_recovers_payload_or_serving_rights(world):
    ready_fixture_release(world); registry = world['registry']
    registry.authorize(WORKSPACE, 'synthetic-expiring-job', 'e' * 64, profile_id=PROFILE, dataset_id=world['data']['id'])
    saved = backup(world); result = restore(world, saved, now=world['clock'] + timedelta(days=2))
    assert result['expired_sources_retired'] == 1
    recovered = NativeRegistry(world['target']); status = recovered.status(WORKSPACE)
    assert status['datasets'][0]['revoked'] and all(row['retired'] and not row['serve_enabled'] for row in status['releases'])
    assert not list((world['target'] / 'encrypted').glob('*.bin'))


def test_expired_source_ciphertexts_are_omitted_without_mutating_original(world):
    before = snapshot(world)
    saved = custody.backup(world['registry'].root, world['archive'], keyring=world['ring'], now=world['clock'] + timedelta(days=2))
    assert saved['omitted_inactive_payload_files'] == 1 and snapshot(world) == before


@pytest.mark.parametrize('change', ['archive_byte', 'recipient', 'backup_id', 'registry_identity'])
def test_wrong_recipient_identity_or_modified_archive_never_publishes_target(world, tmp_path, change):
    saved = backup(world); kwargs = {}
    if change == 'archive_byte':
        raw = world['archive'].read_bytes(); world['archive'].write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    elif change == 'recipient':
        other = tmp_path / 'other-recipient.json'; create_keyring(other); kwargs['keyring'] = Keyring(other)
    elif change == 'backup_id': kwargs['backup_id'] = 'f' * 32
    else: kwargs['expected_registry_key_sha256'] = 'f' * 64
    with pytest.raises(ValueError): restore(world, saved, **kwargs)
    assert not world['target'].exists()


@pytest.mark.parametrize('change', ['symlink', 'hardlink', 'unknown_file', 'unknown_ciphertext', 'bad_signature', 'bad_ciphertext'])
def test_unapproved_or_corrupt_source_is_not_backed_up(world, tmp_path, change):
    root = world['registry'].root
    if change == 'symlink':
        (root / 'control.json').unlink(); (root / 'control.json').symlink_to(tmp_path / 'foreign.json')
    elif change == 'hardlink':
        import os
        os.link(root / 'encryption-key', tmp_path / 'aliased-key')
    elif change == 'unknown_file': (root / 'model-weights.bin').write_bytes(b'forbidden')
    elif change == 'unknown_ciphertext': (root / 'encrypted' / ('a' * 64 + '.bin')).write_bytes(b'unindexed')
    elif change == 'bad_signature':
        path = next((root / 'namespaces').glob('*.json')); value = json.loads(path.read_bytes()); value['manifest']['version'] = 2; path.write_bytes(profiles.packed(value))
    else:
        path = next((root / 'encrypted').glob('*.bin')); raw = path.read_bytes(); path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    for path in root.rglob('*'):
        if path.is_file() and not path.is_symlink(): path.chmod(0o600)
    with pytest.raises(ValueError): backup(world)
    assert not world['archive'].exists()


def test_nonempty_restore_and_existing_archive_are_never_overwritten(world):
    saved = backup(world); original = custody.checksum(world['archive'])
    with pytest.raises(ValueError): backup(world)
    assert custody.checksum(world['archive']) == original
    world['target'].mkdir(mode=0o700); marker = world['target'] / 'foreign'; marker.write_text('preserve')
    with pytest.raises(ValueError): restore(world, saved)
    assert marker.read_text() == 'preserve'


def test_backup_requires_room_for_plain_and_sealed_archives(world, monkeypatch):
    from types import SimpleNamespace
    source = custody.validate(world['registry'].root, world['clock'])
    total = sum(row['bytes'] for row in source['selected'].values())
    ident = '1' * 32
    manifest = {'schema_version': '1.0.0', 'backup_id': ident, 'created_at': world['clock'].isoformat(),
        'files': [{'path': name, **row} for name, row in sorted(source['selected'].items())], 'total_bytes': total,
        'source_inventory_sha256': profiles.digest(source['files']),
        'registry_public_key_sha256': custody.checksum(world['registry'].root / 'public-key.pem'),
        'earliest_source_expiry': source['earliest_expiry']}
    header_bytes = len(profiles.packed(custody.envelope(manifest, source['key'])))
    # Enough for the old single-copy estimate, insufficient for both copies.
    monkeypatch.setattr(custody.os, 'statvfs', lambda _: SimpleNamespace(f_bavail=total + header_bytes + 65536 + 1, f_frsize=1))
    before = snapshot(world)
    with pytest.raises(custody.RecoveryError, match='scratch_capacity'):
        custody.backup(world['registry'].root, world['archive'], keyring=world['ring'], backup_id=ident, now=world['clock'])
    assert not world['archive'].exists() and snapshot(world) == before


def test_restore_syncs_populated_directories_before_atomic_publication(world, monkeypatch):
    saved = backup(world); synced = []; original_sync = custody.fsync_dir; original_rename = custody.os.rename
    def sync(path):
        synced.append(Path(path)); original_sync(path)
    def rename(source, target, *args, **kwargs):
        source = Path(source)
        if source.name.startswith('.native-recovery-'):
            for path in source.rglob('*'):
                if path.is_dir(): assert path in synced
            assert source in synced and synced[-1] == source
        return original_rename(source, target, *args, **kwargs)
    monkeypatch.setattr(custody, 'fsync_dir', sync); monkeypatch.setattr(custody.os, 'rename', rename)
    restore(world, saved)
    assert {'namespaces', 'encrypted'} <= {path.name for path in synced}
