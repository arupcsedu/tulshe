"""Scoped file/crypto contracts with explicitly synthetic native-result fixtures."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random
import struct

import pytest
from . import registry as store, profiles, protocol
from .profiles import NativeError

PROFILE = 'qwen35-9b-lora'


@pytest.fixture
def world(tmp_path):
    clock = {'now': datetime.now(timezone.utc)}
    registry = store.NativeRegistry(tmp_path / 'registry', clock=lambda: clock['now'])
    data = registry.fixture('workspace-one', 'owner-one', PROFILE, 'fixture-one')
    return registry, data, clock


def _encoded(raw): return base64.b64encode(raw).decode()


def synthetic_bundle(data, total=4, *, altered_rng=False):
    """Synthetic primitive state, never evidence of a native optimizer run."""
    p = profiles.profile(PROFILE)
    cfg = {'id': PROFILE, 'model_id': p['model_id'], 'revision': p['revision'],
        'base_checkpoint_digest': p['checkpoint_digest'], 'dataset_digest': data['dataset_digest'],
        'workspace_namespace': data['workspace_namespace'], 'rank': 2, 'tokenizer_digest': p['checkpoint_digest'],
        'template_digest': 'a' * 64, 'kernel_profile_digest': 'b' * 64, 'runtime_image_digest': 'sha256:' + 'c' * 64}
    header = {}; tensor_specs = {}; blocks = []
    def add(name, shape, wire, dtype, raw):
        start = sum(map(len, blocks)); blocks.append(raw)
        header[name] = {'shape': shape, 'dtype': wire, 'data_offsets': [start, start + len(raw)]}
        tensor_specs[name] = {'shape': shape, 'dtype': dtype}
    add('adapter.0', [2, 2], 'F32', 'torch.float32', b'\0' * 16)
    for key in ('exp_avg', 'exp_avg_sq'): add('optimizer.0.' + key, [2, 2], 'F32', 'torch.float32', b'\0' * 16)
    add('optimizer.0.step', [], 'F32', 'torch.float32', struct.pack('<f', total))
    for key in ('rng.cpu', 'rng.cuda.0', 'rng.owned.0'): add(key, [16], 'U8', 'torch.uint8', bytes([99 if altered_rng else total]) * 16)
    add('rng.numpy', [624], 'I64', 'torch.int64', b'\0' * (624 * 8))
    encoded = json.dumps(header).encode(); tensor = struct.pack('<Q', len(encoded)) + encoded + b''.join(blocks)
    adapter = b'explicit-synthetic-adapter-for-registry-contract'
    m = {'schema_version': '1.0.0', 'config': cfg, 'config_digest': profiles.digest(cfg),
        'tensor_file': 'state.safetensors', 'tensor_bytes': len(tensor), 'tensor_sha256': hashlib.sha256(tensor).hexdigest(),
        'tensor_specs': tensor_specs, 'adapter_spec': [{'name': 'model.lora_A.default.weight', 'tensor': 'adapter.0', 'shape': [2, 2], 'dtype': 'torch.float32'}],
        'optimizer': {'class': 'AdamW', 'groups': [{'names': ['model.lora_A.default.weight'], 'options': {'amsgrad': False, 'lr': .0001}}],
            'states': {'model.lora_A.default.weight': {key: 'optimizer.0.' + key for key in ('step', 'exp_avg', 'exp_avg_sq')}}},
        'scheduler': {'class': 'LambdaLR', 'state': {'last_epoch': total, '_step_count': total + 1, 'lr_lambdas': [None]}},
        'rng': {'python': json.loads(json.dumps(random.Random(42).getstate())), 'cuda_devices': 1,
            'owned': {'sampler': {'device': 'cpu', 'tensor': 'rng.owned.0'}},
            'numpy': {'algorithm': 'MT19937', 'position': 624, 'has_gauss': 0, 'cached_gaussian': 0.}},
        'sampler_state': {'permutation': [0, 1], 'cursor': total % 2, 'epoch': total // 2, 'global_step': total, 'accumulation_steps': 0}}
    m['checkpoint_digest'] = profiles.digest(m)
    a = {'config': cfg, 'checkpoint_digest': m['checkpoint_digest'], 'adapter_sha256': hashlib.sha256(adapter).hexdigest()}
    flat = {'manifest.json': _encoded(profiles.packed(m)), 'state.safetensors': _encoded(tensor),
        'adapter.json': _encoded(profiles.packed(a)), 'adapter_model.safetensors': _encoded(adapter)}
    bundle = {('checkpoint/' if key in {'manifest.json', 'state.safetensors'} else 'adapter/') + key: value for key, value in flat.items()}
    metrics = {'state': 'completed', 'total_steps': total, 'steps': total, 'dataset_digest': data['dataset_digest'],
        'adapter_sha256': a['adapter_sha256'], 'checkpoint_digest': m['checkpoint_digest'], 'tensor_sha256': m['tensor_sha256'],
        'full_state_resume_supported': True, 'before': {'loss': 1., 'sequences': 1}, 'after': {'loss': .9, 'sequences': 1},
        'private_unapproved_field': 'This must never persist in metadata.'}
    return {'metrics': metrics}, bundle


def fake_native_validation(monkeypatch, registry):
    def validate(workspace, run, bundle):
        m = protocol.loads(protocol.b64(bundle['manifest.json'])); a = protocol.loads(protocol.b64(bundle['adapter.json']))
        assert m['config']['workspace_namespace'] == workspace and m['config']['dataset_digest'] == run['dataset_digest']
        return m, a, m['sampler_state']['global_step']
    monkeypatch.setattr(registry, '_validate_artifacts', validate)


def complete(registry, data, action, total=4, resume=None, *, altered_rng=False):
    run = registry.create_run(data['workspace_namespace'], 'owner-one', PROFILE, data['id'], action, total, resume)
    result, bundle = synthetic_bundle(data, total, altered_rng=altered_rng)
    return registry.save_training(data['workspace_namespace'], run['id'], result, bundle)


def evaluated(registry, data, run, action='evaluation-one'):
    registry.evaluate(data['workspace_namespace'], run['id'], action)
    return registry.save_evaluation(data['workspace_namespace'], run['id'], {'before': {'loss': 1., 'sequences': 1},
        'after': {'loss': .9, 'sequences': 1}, 'dataset_digest': data['dataset_digest'],
        'adapter_sha256': run['adapter_sha256'], 'independently_recomputed': True})


def qualified_release(world, monkeypatch):
    registry, data, _ = world; fake_native_validation(monkeypatch, registry)
    full = complete(registry, data, 'full-four')
    split = complete(registry, data, 'split-one', 1)
    resumed = complete(registry, data, 'resume-to-four', 4, split['id'])
    evaluated(registry, data, resumed)
    release = registry.register(data['workspace_namespace'], resumed['id'], 'registration-one')
    return registry, data, full, resumed, release


def test_fixture_payload_encrypted_status_sanitized_and_cross_workspace_denied(world):
    registry, data, _ = world
    payload = registry.dataset_payload('workspace-one', data['id'])
    assert payload['dataset']['dataset_digest'] == data['dataset_digest']
    assert payload['dataset']['workspace_namespace'] == 'workspace-one'
    assert 'root' not in payload['dataset'] and payload['objects'] == {}
    public = registry.status('workspace-one')
    assert 'bundle_sha256' not in json.dumps(public) and 'original studio color' not in json.dumps(public)
    for path in registry.root.rglob('*'):
        if path.is_file():
            assert path.stat().st_mode & 0o077 == 0
            assert b'The original studio color is amber.' not in path.read_bytes()
    with pytest.raises(NativeError): registry.dataset_payload('workspace-two', data['id'])
    assert registry.fixture('workspace-one', 'owner-one', PROFILE, 'fixture-one')['id'] == data['id']
    with pytest.raises(NativeError): registry.fixture('workspace-two', 'owner-one', PROFILE, 'fixture-one')


def test_signed_metadata_and_cipher_tamper_are_rejected(world):
    registry, data, _ = world
    path = registry._blob_path('workspace-one', 'dataset', data['id']); raw = path.read_bytes()
    path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(NativeError): registry.dataset_payload('workspace-one', data['id'])
    state_path = registry._state_path('workspace-one'); envelope = json.loads(state_path.read_text())
    envelope['manifest']['datasets'][data['id']]['owner_id'] = 'changed'
    state_path.write_text(json.dumps(envelope))
    with pytest.raises(NativeError): registry.status('workspace-one')


def test_cannot_register_training_without_full_resume_and_independent_eval(world, monkeypatch):
    registry, data, _ = world; fake_native_validation(monkeypatch, registry)
    full = complete(registry, data, 'full-four')
    with pytest.raises(NativeError): registry.register('workspace-one', full['id'], 'register-without-eval')
    evaluated(registry, data, full)
    with pytest.raises(NativeError) as caught: registry.register('workspace-one', full['id'], 'register-without-resume')
    assert caught.value.code == 'RESUME_QUALIFICATION_REQUIRED'


def test_resume_proof_gates_registration_then_native_inference_gates_deployment(world, monkeypatch):
    registry, data, full, resumed, release = qualified_release(world, monkeypatch)
    assert release['resume_qualification']['passed'] is True and not release['serve_enabled']
    assert registry.run('workspace-one', full['id'])['resume_qualification']['run_id'] == resumed['id']
    assert set(registry.adapter_bundle('workspace-one', release['id'])) == {'adapter.json', 'adapter_model.safetensors'}
    assert set(registry.checkpoint_bundle('workspace-one', resumed['id'])) == {'manifest.json', 'state.safetensors'}
    registry.deploy('workspace-one', release['id'], 'deploy-one')
    with pytest.raises(NativeError): registry.save_deployment('workspace-one', release['id'], {'actual_inference': False})
    receipt = {'actual_inference': True, 'adapter_sha256': release['adapter_sha256'], 'result_digest': 'd' * 64,
        'executor_digest': 'e' * 64, 'runtime_image_digest': 'sha256:' + 'f' * 64, 'production_eligible': False}
    ready = registry.save_deployment('workspace-one', release['id'], receipt)
    assert ready['serve_enabled'] and ready['production_eligible'] is False
    assert ready['namespace'] == 'workspace-one' and 'bundle_sha256' not in ready


def test_changed_rng_optimizer_state_cannot_qualify_resume(world, monkeypatch):
    registry, data, _ = world; fake_native_validation(monkeypatch, registry)
    full = complete(registry, data, 'full-four')
    split = complete(registry, data, 'split-one', 1)
    resumed = complete(registry, data, 'resume-to-four', 4, split['id'], altered_rng=True)
    with pytest.raises(NativeError): registry.qualify_resume('workspace-one', resumed['id'], full['id'])


def test_initial_zero_step_checkpoint_is_not_optimizer_resume_qualification(world, monkeypatch):
    registry, data, _ = world; fake_native_validation(monkeypatch, registry)
    full = complete(registry, data, 'full-four')
    interrupted = registry.create_run('workspace-one', 'owner-one', PROFILE, data['id'], 'cancelled-before-first-step', 2)
    result, bundle = synthetic_bundle(data, 0); result['metrics']['state'] = 'cancelled'
    zero = registry.save_training('workspace-one', interrupted['id'], result, bundle)
    resumed = complete(registry, data, 'resume-zero-to-four', 4, zero['id'])
    with pytest.raises(NativeError) as caught: registry.qualify_resume('workspace-one', resumed['id'], full['id'])
    assert caught.value.code == 'RESUME_OPTIMIZER_PROGRESS_REQUIRED'


def test_inference_authorization_is_scoped_idempotent_and_withdrawal_is_selective(world, monkeypatch):
    registry, data, _, _, release = qualified_release(world, monkeypatch)
    other = registry.fixture('workspace-one', 'owner-one', PROFILE, 'fixture-other')
    a = registry.authorize('workspace-one', 'job-one', 'a' * 64, profile_id=PROFILE, release_id=release['id'])
    assert protocol.verify_authorization(a, registry.authorization_key())['allowed'] is True
    assert registry.authorize('workspace-one', 'job-one', 'a' * 64, profile_id=PROFILE, release_id=release['id']) == a
    b = registry.authorize('workspace-one', 'job-other', 'b' * 64, profile_id=PROFILE, dataset_id=other['id'])
    result = registry.withdraw('workspace-one', data['id'])
    assert len(result['policies']) == 1 and result['policies'][0]['manifest']['subject_id'] == 'job-one'
    assert result['policies'][0]['manifest']['allowed'] is False
    with pytest.raises(NativeError): registry.adapter_bundle('workspace-one', release['id'])
    with pytest.raises(NativeError): registry.authorize('workspace-one', 'job-one', 'a' * 64, profile_id=PROFILE, release_id=release['id'])
    assert registry.dataset_payload('workspace-one', other['id']) and b['manifest']['allowed']
    assert registry.release('workspace-one', release['id'], allow_retired=True)['retired']


def test_pause_blocks_new_training_without_revoking_accepted_authorizations(world, monkeypatch):
    registry, data, _, _, release = qualified_release(world, monkeypatch)
    registry.authorize('workspace-one', 'train-active', 'a' * 64, profile_id=PROFILE, dataset_id=data['id'])
    registry.authorize('workspace-one', 'infer-active', 'b' * 64, profile_id=PROFILE, release_id=release['id'])
    result = registry.pause(True)
    assert result['policies'] == []
    with registry.locked():
        current = registry._state('workspace-one')['policies']
    assert current['train-active']['envelope']['manifest']['allowed'] is True
    assert current['infer-active']['envelope']['manifest']['allowed'] is True
    with pytest.raises(NativeError): registry.authorize('workspace-one', 'new-training', 'c' * 64, profile_id=PROFILE, dataset_id=data['id'])
    with pytest.raises(NativeError): registry.create_run('workspace-one', 'owner-one', PROFILE, data['id'], 'blocked', 4)
    registry.pause(False)
    assert registry.create_run('workspace-one', 'owner-one', PROFILE, data['id'], 'new-action', 2)['state'] == 'created'


def test_expired_source_blocks_new_authority_and_resume(world, monkeypatch):
    registry, data, clock = world; fake_native_validation(monkeypatch, registry)
    split = complete(registry, data, 'one-step', 1)
    assert split['can_resume'] and split['checkpoint_id']
    clock['now'] += timedelta(days=2)
    assert registry.run('workspace-one', split['id'])['can_resume'] is False
    with pytest.raises(NativeError): registry.dataset_payload('workspace-one', data['id'])
    with pytest.raises(NativeError): registry.create_run('workspace-one', 'owner-one', PROFILE, data['id'], 'too-late', 4, split['id'])
    assert registry.reconcile('workspace-one')['expired_dataset_ids'] == [data['id']]
    assert not registry._blob_path('workspace-one', 'dataset', data['id']).exists()
    assert not registry._blob_path('workspace-one', 'run', split['id']).exists()


def test_extra_artifact_alias_or_nonfinite_metrics_never_commit(world, monkeypatch):
    registry, data, _ = world; fake_native_validation(monkeypatch, registry)
    run = registry.create_run('workspace-one', 'owner-one', PROFILE, data['id'], 'new-run', 4)
    result, bundle = synthetic_bundle(data)
    with pytest.raises(NativeError): registry.save_training('workspace-one', run['id'], result, {**bundle, 'adapter.json': 'alias'})
    result['metrics']['before']['loss'] = float('nan')
    with pytest.raises(NativeError): registry.save_training('workspace-one', run['id'], result, bundle)
    assert registry.run('workspace-one', run['id'])['state'] == 'created'


def test_primitive_checkpoint_scanner_rejects_nonfinite_and_trailing_bytes():
    header = {'adapter.0': {'shape': [1], 'dtype': 'F32', 'data_offsets': [0, 4]}}
    encoded = json.dumps(header).encode(); prefix = struct.pack('<Q', len(encoded)) + encoded
    expected = {'adapter.0': {'shape': [1], 'dtype': 'torch.float32'}}
    store._tensor_header(prefix + struct.pack('<f', 1.), expected)
    for raw in [prefix + struct.pack('<f', float('nan')), prefix + struct.pack('<f', 1.) + b'overflow']:
        with pytest.raises(NativeError): store._tensor_header(raw, expected)


def test_full_state_schema_rejects_missing_or_aliased_optimizer_rng_and_scheduler(world):
    _, data, _ = world
    _, bundle = synthetic_bundle(data)
    manifest = protocol.loads(protocol.b64(bundle['checkpoint/manifest.json']))
    store._full_state_manifest(manifest)
    variants = []
    for key in ('optimizer', 'scheduler', 'rng', 'adapter_spec', 'config_digest'):
        damaged = deepcopy(manifest); damaged.pop(key); variants.append(damaged)
    damaged = deepcopy(manifest); damaged['optimizer']['states']['model.lora_A.default.weight'] = {}; variants.append(damaged)
    damaged = deepcopy(manifest); damaged['rng']['owned'] = {}; variants.append(damaged)
    damaged = deepcopy(manifest); damaged['scheduler']['state']['last_epoch'] = 3; variants.append(damaged)
    damaged = deepcopy(manifest); damaged['tensor_specs']['unbound.extra'] = {'shape': [1], 'dtype': 'torch.float32'}; variants.append(damaged)
    for damaged in variants:
        with pytest.raises(NativeError): store._full_state_manifest(damaged)


def test_actual_artifact_validation_rejects_corrupt_tensor_before_any_model_import(world, monkeypatch):
    registry, data, _ = world
    run = registry.create_run('workspace-one', 'owner-one', PROFILE, data['id'], 'new-run', 4)
    result, bundle = synthetic_bundle(data)
    bundle['checkpoint/state.safetensors'] = _encoded(b'corrupt-synthetic-checkpoint')
    monkeypatch.setattr(store.importlib, 'import_module', lambda *_: pytest.fail('A corrupt checkpoint reached plugin import'))
    with pytest.raises(NativeError): registry.save_training('workspace-one', run['id'], result, bundle)
    assert registry.run('workspace-one', run['id'])['state'] == 'created'


def test_authorization_never_outlives_source_retention(world):
    registry, data, clock = world
    clock['now'] = datetime.fromisoformat(data['retain_until']) - timedelta(seconds=30)
    envelope = registry.authorize('workspace-one', 'bounded-job', 'a' * 64, profile_id=PROFILE,
        dataset_id=data['id'], ttl_seconds=900)
    assert envelope['manifest']['expires_at'] == data['retain_until']


def test_reconcile_finishes_interrupted_retirement_and_resends_durable_deny(world, monkeypatch):
    registry, data, _ = world
    registry.authorize('workspace-one', 'active-before-withdrawal', 'd' * 64,
        profile_id=PROFILE, dataset_id=data['id'])
    target = registry._blob_path('workspace-one', 'dataset', data['id'])
    original = Path.unlink
    def interrupted(path, *args, **kwargs):
        if path == target: raise OSError('Simulated process interruption at ciphertext erasure')
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', interrupted)
        with pytest.raises(OSError): registry.withdraw('workspace-one', data['id'])
    assert target.exists()
    retired = registry.dataset('workspace-one', data['id'])
    assert retired['revoked'] and retired['payload_purge_pending']
    with pytest.raises(NativeError): registry.dataset_payload('workspace-one', data['id'])
    receipt = registry.reconcile('workspace-one')
    assert not target.exists() and registry.dataset('workspace-one', data['id'])['payload_purge_pending'] is False
    assert receipt['policies'][0]['manifest']['allowed'] is False
    assert registry.reconcile('workspace-one')['policies'] == receipt['policies']
