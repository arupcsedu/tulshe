"""Offline contract/security fixtures; no native or Bengali quality claim."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest

from services.workers.media.native import maya, maya_client, maya_engine, maya_custody
from services.workers.media.native.validation import MediaError
from services.api import maya as api
from infra.gpu import maya as installer


def private(path, value):
    path.write_bytes(value if isinstance(value, bytes) else maya.packed(value))
    path.chmod(0o600)
    return path


@pytest.fixture
def assets():
    return json.loads((maya.ROOT / 'services/workers/media/native/maya_assets.json').read_text())


@pytest.fixture
def configured(tmp_path, monkeypatch, assets):
    approval = private(tmp_path / 'assets.json', assets)
    token = private(tmp_path / 'token', b'test-secret-not-a-production-token-1234567890')
    cfg = installer.configuration('sha256:' + 'a' * 64, token, approval, maya.WHEEL_SHA256)
    cfg['enabled'] = True
    path = private(tmp_path / 'runtime.json', cfg)
    monkeypatch.setenv(maya.ENV + '_RUNTIME_FILE', str(path))
    return cfg, path


def health(cfg):
    return {**{k: cfg[k] for k in (*api.PIN_KEYS, 'asset_approval_digest', 'wheel_manifest_sha256')},
            'capability_id': maya.CAPABILITY, 'ready': True, 'models_loaded': False, 'qualified': False,
            'resource_pool_id': 'gpu-media', 'max_execution_seconds': maya.EXECUTION_SECONDS,
            'resident_model_loads': 0, 'languages': ['bn'], 'voices': list(maya.VOICES),
            'engineering_only': True, 'human_reviewed': False}


def metadata(cfg):
    return {**{k: cfg[k] for k in (*api.PIN_KEYS, 'asset_approval_digest')},
            'upstream_revision': maya.REVISION, 'capability_id': maya.CAPABILITY,
            'stock_named_voice': True, 'speaker_embedding_used': False, 'reference_audio_used': False,
            'input_training_included': False, 'synthetic': False, 'qualified': False,
            'engineering_only': True, 'human_reviewed': False, 'quality_qualified': False,
            'wheel_manifest_sha256': maya.WHEEL_SHA256, 'generation_chains': 1,
            'physical_device': 4, 'logical_cuda_device': 0,
            'physical_gpu_uuid': 'GPU-12345678-1234-1234-1234-123456789abc',
            'language': 'bn', 'voice': 'Ahana', 'seed': 42, 'duration_limit_seconds': 15,
            'cuda_synchronized_before_release': True,
            'child_execution': {'reaped': True, 'forced': False, 'cuda_synchronized_before_exit': True,
                                'pid': 12345, 'start_ticks': '123456'},
            'torch_peak_allocated_bytes': 1024, 'torch_peak_reserved_bytes': 2048}


@pytest.mark.parametrize('voice', maya.VOICES)
def test_named_only_bengali_settings(voice):
    assert maya.settings('আজ আকাশ পরিষ্কার।', {'voice': voice}) == {
        'voice': voice, 'language': 'bn', 'seed': 42, 'duration_seconds': 15}


@pytest.mark.parametrize('value', [None, '', ' ', 'a' * 257, 'line\nbreak', '\ud800', '<|speaker|>'])
def test_unsafe_prompt_rejected(value):
    with pytest.raises(MediaError):
        maya.settings(value)


@pytest.mark.parametrize('params', [{'voice': 'Ryan'}, {'voice': 'custom'}, {'language': 'en'},
    {'language': 'hi'}, {'duration_seconds': 0}, {'duration_seconds': 31}, {'duration_seconds': True},
    {'seed': False}, {'seed': -1}, {'seed': 2**31}, {'reference_audio': 'clip'},
    {'speaker_embedding': [0.0]}, {'lyrics': 'song'}, {'split': True}])
def test_unsupported_controls_never_reach_native(params):
    with pytest.raises(MediaError):
        maya.settings('আমাদের পরীক্ষা।', params)


def test_exact_assets_bind_all_components_without_loading_tensors(assets):
    assert maya.approved_assets(assets) is assets
    pins = maya.asset_pins(assets)
    assert all(maya.sha(v) for v in pins.values())
    assert assets['code']['revision'] == maya.CODE_REVISION
    assert len(assets['model']['files']) == 12
    assert len(assets['mimi']['files']) == 4
    assert len(assets['code']['files']) == 65


@pytest.mark.parametrize('change', ['weight', 'license', 'revision', 'tokenizer', 'unsafe', 'extra'])
def test_self_rehashed_asset_substitution_stays_rejected(assets, change):
    value = copy.deepcopy(assets)
    if change == 'weight':
        value['model']['files'][-1]['sha256'] = 'b' * 64
    elif change == 'license':
        value['mimi']['license'] = 'Apache-2.0'
    elif change == 'revision':
        value['code']['revision'] = '0' * 40
    elif change == 'tokenizer':
        value['tokenizer_digest'] = 'b' * 64
    elif change == 'unsafe':
        value['model']['files'].append({'path': '../model.pt', 'size_bytes': 1, 'sha256': 'b' * 64})
    else:
        value['approved_by_humans'] = True
    value['model']['files'].sort(key=lambda row: row['path'])
    value['model']['digest'] = maya.digest(value['model']['files'])
    with pytest.raises(MediaError):
        maya.approved_assets(value)


def test_missing_snapshot_fails_before_any_tensor_import(assets, tmp_path):
    roots = {k: tmp_path / k for k in ('model', 'mimi', 'code')}
    for path in roots.values():
        path.mkdir()
    with pytest.raises(MediaError, match='unavailable or invalid') as caught:
        maya.verify_assets(assets, roots)
    assert caught.value.code == 'CHECKPOINT_MISMATCH'


def voices():
    return {'schema': 'maya3_voices_v1', 'prompt_format': '{Name}: <text>', 'voices': [
        {'name': name, 'mode': 'named', 'prompt_prefix': '{' + name + '}: ', 'langs': ['bn']}
        for name in maya.VOICES]}


def test_only_two_reviewed_stock_names_are_registered():
    value = voices()
    value['voices'].append({'name': 'OtherVoice', 'mode': 'embedding', 'centroid': [1]})
    assert tuple(maya.stock_voice_records(value)) == maya.VOICES


@pytest.mark.parametrize('change', ['clone', 'no_bn', 'duplicate', 'template', 'missing'])
def test_stock_voice_metadata_cannot_enable_cloning(change):
    value = voices()
    if change == 'clone':
        value['voices'][0]['ecapa'] = 'somewhere'
    elif change == 'no_bn':
        value['voices'][0]['langs'] = ['en']
    elif change == 'duplicate':
        value['voices'].append(value['voices'][0])
    elif change == 'template':
        value['voices'][0]['prompt_prefix'] = '<speaker>'
    else:
        value['voices'].pop()
    with pytest.raises(MediaError):
        maya.stock_voice_records(value)


def test_private_config_and_exact_wheel_image_source_are_bound(configured):
    cfg, _ = configured
    assert maya.configuration()[0] == cfg


@pytest.mark.parametrize('field,value', [('base_url', 'http://127.0.0.1:18118'),
    ('base_url', 'http://localhost:18117'), ('capability_id', 'speech-qwen3-06b'),
    ('runtime_image_digest', 'sha256:' + '0' * 64), ('adapter_digest', 'b' * 64),
    ('wheel_manifest_sha256', 'b' * 64), ('enabled', 1), ('enabled', False),
    ('checkpoint_digest', 'b' * 64), ('max_execution_seconds', 901)])
def test_changed_approval_cannot_generate(configured, field, value):
    cfg, path = configured
    cfg[field] = value
    private(path, cfg)
    with pytest.raises(MediaError):
        maya.configuration()


def test_private_config_rejects_symlink_and_world_readable(configured, tmp_path, monkeypatch):
    _, path = configured
    path.chmod(0o644)
    with pytest.raises(MediaError):
        maya.configuration()
    path.chmod(0o600)
    link = tmp_path / 'link'
    link.symlink_to(path)
    monkeypatch.setenv(maya.ENV + '_RUNTIME_FILE', str(link))
    with pytest.raises(MediaError):
        maya.configuration()


def test_cleanup_accepts_withdrawal_but_only_exact_scoped_delete(configured):
    cfg, path = configured
    cfg.update(enabled=False, adapter_digest='b' * 64)
    private(path, cfg)
    requests = []
    def send(request):
        requests.append(request)
        return httpx.Response(200, json={'deleted': True, 'pending': False, 'request_id': 'job-original'})
    assert maya_client.purge('job-original', 'workspace-owned', _transport=httpx.MockTransport(send))
    assert len(requests) == 1
    request = requests[0]
    assert request.method == 'DELETE'
    assert str(request.url) == 'http://127.0.0.1:18117/v1/media/job-original'
    assert request.headers['x-workspace-id'] == 'workspace-owned'
    assert request.headers['authorization'].startswith('Bearer ')
    with pytest.raises(MediaError):
        maya_client.purge('../other', 'workspace-owned', _transport=httpx.MockTransport(send))
    assert len(requests) == 1


def test_ordinary_main_blocked_even_if_runtime_is_present(configured, monkeypatch):
    monkeypatch.delenv(maya.ENV + '_ENGINEERING_CANARY', raising=False)
    monkeypatch.setenv(maya.ENV + '_ENABLED', '1')
    monkeypatch.setattr(api.httpx, 'Client', lambda **_: pytest.fail('Default-off must not call HTTP'))
    cap, = api.capabilities('pro', 7)
    assert cap['available'] is False and cap['qualified'] is False
    assert 'native-speaker review' in cap['unavailable_reason']
    assert cap['languages'] == ['bn'] and cap['voices'] == list(maya.VOICES)
    assert cap['auto_eligible'] is False and 'runtime_image_digest' not in cap


def test_canary_readiness_matches_closed_health_and_stays_unqualified(configured, monkeypatch):
    cfg, _ = configured
    monkeypatch.setenv(maya.ENV + '_ENABLED', '1')
    monkeypatch.setenv(maya.ENV + '_ENGINEERING_CANARY', '1')
    native_client = httpx.Client
    response = health(cfg)
    monkeypatch.setattr(api.httpx, 'Client', lambda **kw: native_client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response)), **kw))
    cap, = api.capabilities('pro', 7)
    assert cap['available'] is True and cap['qualified'] is False
    assert cap['runtime_image_digest'] == cfg['runtime_image_digest']
    response['models_loaded'] = True
    assert api.capabilities('pro', 7)[0]['available'] is False


@pytest.mark.parametrize('field,value', [('human_reviewed', True), ('quality_qualified', True),
    ('reference_audio_used', True), ('speaker_embedding_used', True), ('stock_named_voice', False),
    ('language', 'en'), ('voice', 'Other'), ('generation_chains', 2), ('generation_chains', True),
    ('torch_peak_reserved_bytes', maya.MAX_TORCH_BYTES + 1), ('cuda_synchronized_before_release', False)])
def test_manifest_rejects_invented_authority_or_wrong_native_execution(configured, field, value):
    cfg, _ = configured
    output = metadata(cfg)
    output[field] = value
    with pytest.raises(MediaError):
        maya_client.checked_metadata(output, {k: cfg[k] for k in (*api.PIN_KEYS, 'asset_approval_digest')}, maya.settings('বাংলা।'))


@pytest.mark.parametrize('body', [{'prompt': 'বাংলা।', 'asset_ids': ['asset']},
    {'prompt': 'বাংলা।', 'reference_audio': 'file'}, {'prompt': 'বাংলা।', 'lyrics': 'song'},
    {'prompt': 'বাংলা।', 'asset_ids': None}])
def test_api_rejects_all_attachment_and_unknown_conditioning(body):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as caught:
        api.validate_inputs(body, {})
    assert caught.value.status_code == 422


def test_unknown_dispatch_is_get_recovery_without_model_replay(configured, tmp_path):
    cfg, _ = configured
    calls = []
    def send(request):
        calls.append((request.method, request.url.path))
        if request.url.path == '/healthz':
            return httpx.Response(200, json=health(cfg))
        if request.method == 'POST':
            raise httpx.ReadTimeout('synthetic lost acknowledgment')
        return httpx.Response(404, json={'error': 'unknown'})
    with pytest.raises(MediaError) as caught:
        maya_client.generate('বাংলা।', {}, tmp_path / 'unused.wav', job_id='job-original',
            workspace_id='workspace-owned', accepted=cfg, _transport=httpx.MockTransport(send), _sleep=lambda _: None)
    assert caught.value.code == 'ATTEMPT_UNKNOWN'
    assert calls == [('GET', '/healthz'), ('POST', '/v1/media/generate'), ('GET', '/v1/media/job-original')]
    assert not (tmp_path / 'unused.wav').exists()


def test_cancel_before_submit_performs_no_generation(configured, tmp_path):
    cfg, _ = configured
    calls = []
    def send(request):
        calls.append(request.method)
        return httpx.Response(200, json=health(cfg))
    with pytest.raises(InterruptedError):
        maya_client.generate('বাংলা।', {}, tmp_path / 'unused.wav', job_id='job-original',
            workspace_id='workspace-owned', accepted=cfg, cancelled=lambda: True,
            _transport=httpx.MockTransport(send))
    assert calls == []


def test_engine_parent_validation_is_cpu_only_and_closed():
    generator = maya_engine.NativeMayaGenerator.__new__(maya_engine.NativeMayaGenerator)
    assert generator.validate({'capability_id': maya.CAPABILITY, 'prompt': 'বাংলা।', 'parameters': {}})['language'] == 'bn'
    with pytest.raises(MediaError):
        generator.validate({'capability_id': maya.CAPABILITY, 'prompt': 'বাংলা।', 'parameters': {}, 'style': 'clone'})


def test_runtime_source_closure_has_no_missing_file():
    assert len(maya.SOURCE_FILES) == len(set(maya.SOURCE_FILES))
    assert all((maya.ROOT / name).is_file() for name in maya.SOURCE_FILES)
    assert maya.sha(maya.source_digest())


def test_closed_runtime_probe_imports_recipes_before_mocked_broker(tmp_path):
    """Only SOURCE_FILES exist; a fresh CPU interpreter cannot use repo fallbacks."""
    for name in maya.SOURCE_FILES:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # Private source-copy scaffolding is not shipped in the real runtime.
        target.write_bytes(b'' if name.endswith('__init__.py') else (maya.ROOT / name).read_bytes())
    script = '''
import sys
sys.path.insert(0, sys.argv[1])
from services.workers.media.native import maya_engine
from services.asset_processing import client
assert 'torch' not in sys.modules
class NoBroker(Exception): pass
def fail(*args, **kwargs): raise NoBroker()
client._broker_client=fail
try: client._execute_remote({'action':'probe'}, {})
except NoBroker: pass
else: raise AssertionError('Actual probe did not reach the isolated broker boundary')
assert 'services.asset_processing.recipes' in sys.modules
assert 'torch' not in sys.modules
print('CPU_SOURCE_CLOSURE_ONLY')
'''
    result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(tmp_path)],
                            capture_output=True, text=True, timeout=10, check=True)
    assert result.stdout.strip() == 'CPU_SOURCE_CLOSURE_ONLY'


def test_partial_engine_constructor_never_claims_confirmed_drain(tmp_path, monkeypatch, assets):
    """Run actual wrapper entry with inert Torch/Maya classes; no CUDA is imported."""
    roots = {key: tmp_path / key for key in ('model', 'mimi', 'code')}
    for directory in roots.values():
        directory.mkdir()
    (roots['model'] / 'backbone').mkdir()
    (roots['model'] / 'voices').mkdir()
    for path in (roots['model'] / 'backbone/config.json', roots['model'] / 'backbone/tokenizer_config.json',
                 roots['mimi'] / 'config.json'):
        path.write_text('{}')
    (roots['model'] / 'voices/voices.json').write_text(json.dumps(voices()))
    names = [r['path'] for r in assets['model']['files'] if r['path'].endswith('.safetensors')]
    (roots['model'] / 'model.safetensors.index.json').write_text(json.dumps({'weight_map': dict(enumerate(names))}))
    approval = private(tmp_path / 'approval.json', assets)
    wheel = tmp_path / 'wheels.json'
    wheel.write_bytes(b'unit-test-manifest-not-a-runtime-approval')
    wheel_sha = hashlib.sha256(wheel.read_bytes()).hexdigest()
    monkeypatch.setattr(maya_engine, 'ASSETS', str(approval))
    monkeypatch.setattr(maya_engine, 'ROOTS', {k: str(v) for k, v in roots.items()})
    monkeypatch.setattr(maya_engine, 'ENGINE_DRAINED', True)
    monkeypatch.setattr(maya, 'runtime_toolchain', lambda: {'compiler_path': '/synthetic/gcc', 'system_manifest_sha256': maya.SYSTEM_MANIFEST_SHA256})
    monkeypatch.setattr(maya, 'WHEEL_SHA256', wheel_sha)
    monkeypatch.setattr(maya, 'verify_assets', lambda *_: maya.asset_pins(assets))
    real_path = Path
    monkeypatch.setattr(maya_engine, 'Path', lambda value: wheel if value == '/opt/maya-wheel-manifest.json' else real_path(value))
    for name in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE'):
        monkeypatch.setenv(name, '1')
    monkeypatch.setenv('MAYA3_BACKBONE_FROM_CONFIG', '1')
    monkeypatch.delenv('CC', raising=False)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    uuid = 'GPU-12345678-1234-1234-1234-123456789abc'
    cuda = SimpleNamespace(device_count=lambda: 1, get_device_capability=lambda _: (8, 0),
        get_device_properties=lambda _: SimpleNamespace(uuid=uuid, name='A100 unit fixture', total_memory=80 * 1024**3),
        mem_get_info=lambda _: (70 * 1024**3, 80 * 1024**3),
        set_per_process_memory_fraction=lambda *_: None, reset_peak_memory_stats=lambda: None)
    fake_torch = SimpleNamespace(__version__='2.8.0+cu128', version=SimpleNamespace(cuda='12.8'),
        cuda=cuda, set_num_threads=lambda _: None, set_num_interop_threads=lambda _: None)
    monkeypatch.setitem(sys.modules, 'torch', fake_torch)
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace())
    class PartialConstruction(Exception):
        pass
    def constructor(*args, **kwargs):
        assert maya_engine.ENGINE_DRAINED is False
        raise PartialConstruction('Synthetic constructor failure after possible allocation')
    monkeypatch.setitem(sys.modules, 'maya3', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'maya3.engine', SimpleNamespace(Engine=constructor, EngineConfig=lambda **kw: kw))
    monkeypatch.setitem(sys.modules, 'maya3.api', SimpleNamespace(Maya3TTS=object))
    monkeypatch.setitem(sys.modules, 'maya3.prompt', SimpleNamespace(Voice=object, NamedSpeakerBuilder=object))
    body = {'prompt': 'বাংলা।', 'parameters': {}, 'wheel_manifest_sha256': wheel_sha, **maya.asset_pins(assets)}
    with pytest.raises(PartialConstruction):
        maya_engine._generate(body, tmp_path / 'unused.wav', uuid, lambda: False)
    assert maya_engine.ENGINE_DRAINED is False
    assert not (tmp_path / 'unused.wav').exists()


def test_unknown_child_drain_retains_owned_fence_and_blocks_later_work(tmp_path, monkeypatch):
    lock = tmp_path / 'gpu4.lock'
    real_path = Path
    monkeypatch.setattr(maya_custody, 'Path', lambda value: lock if value == '/shared/gpu4.lock' else real_path(value))
    def unconfirmed():
        raise MediaError('CHILD_CUDA_DRAIN_UNCONFIRMED', 'Synthetic unconfirmed child exit')
    with pytest.raises(MediaError) as caught:
        with maya_custody._device_custody(lambda: False, unconfirmed):
            assert lock.with_suffix('.lock.poison').exists()
    assert caught.value.code == 'CHILD_CUDA_DRAIN_UNCONFIRMED'
    poison = lock.with_suffix('.lock.poison')
    original = poison.read_bytes()
    assert json.loads(original)['error_class'] == 'ActiveMayaBengaliCustody'
    with pytest.raises(MediaError) as caught:
        with maya_custody._device_custody(lambda: False, lambda: pytest.fail('must remain fenced')):
            pytest.fail('An unconfirmed child must not admit another operation')
    assert caught.value.code == 'GPU_DEVICE_FENCED'
    assert poison.read_bytes() == original


def test_slow_trickling_original_post_has_an_absolute_bound_no_replay(configured, tmp_path):
    cfg, _ = configured
    clock = [0.0]
    calls = []
    class Trickle(httpx.SyncByteStream):
        def __iter__(self):
            clock[0] = 6.0  # No inactivity timeout is raised by this fake stream.
            yield b'{'
            yield b'"state":"queued"}'
    def send(request):
        calls.append((request.method, request.url.path))
        if request.url.path == '/healthz':
            return httpx.Response(200, json=health(cfg))
        return httpx.Response(202, stream=Trickle())
    with pytest.raises(MediaError) as caught:
        maya_client.generate('বাংলা।', {}, tmp_path / 'unused.wav', job_id='job-original',
            workspace_id='workspace-owned', accepted=cfg, _transport=httpx.MockTransport(send),
            _clock=lambda: clock[0], _sleep=lambda _: None)
    assert caught.value.code == 'ATTEMPT_UNKNOWN'
    assert calls == [('GET', '/healthz'), ('POST', '/v1/media/generate')]
    assert not (tmp_path / 'unused.wav').exists()
