"""CPU contracts only; genuine model execution is qualified in isolated GPU cells."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import random
import struct
import sys
from types import SimpleNamespace

import pytest
from . import ace, flux, checkpoint, profiles


def _cached_fixture(directory, names=('one.pt', 'two.pt')):
    directory.mkdir(parents=True)
    for name in names: (directory / name).write_bytes(b'explicit fake cached tensor for path-only test')
    ace.write_json(directory / 'manifest.json', {'samples': list(names), 'num_samples': len(names)})
    return [str(directory / name) for name in names]


@pytest.fixture
def fake_cached_upstream(monkeypatch):
    state = {'root': '/original-owned-app-root', 'calls': []}
    def set_root(value): state['root'] = value
    class Dataset:
        def __init__(self, directory):
            assert state['root'] == directory
            self.valid_paths = [str(Path(directory) / name) for name in json.loads((Path(directory) / 'manifest.json').read_text())['samples']]
            state['calls'].append('constructor')
        def __len__(self): return len(self.valid_paths)
        def __getitem__(self, index):
            assert state['root'] == str(Path(self.valid_paths[index]).parent)
            state['calls'].append(index); return {'path': self.valid_paths[index]}
    def collate(values):
        assert state['root'] == str(Path(values[0]['path']).parent)
        state['calls'].append('collate'); return values
    monkeypatch.setitem(sys.modules, 'acestep.training.data_module', SimpleNamespace(PreprocessedTensorDataset=Dataset, collate_preprocessed_batch=collate))
    monkeypatch.setitem(sys.modules, 'acestep.training.path_safety', SimpleNamespace(get_safe_root=lambda: state['root'], set_safe_root=set_root))
    return state


def test_cached_split_scopes_upstream_root_during_all_loading_and_restores_it(tmp_path, fake_cached_upstream):
    directory = tmp_path / 'owned' / 'train'; paths = _cached_fixture(directory)
    batches = ace.cached_batches(directory, paths, expected_count=2)
    assert len(batches) == 2 and fake_cached_upstream['root'] == '/original-owned-app-root'
    assert fake_cached_upstream['calls'] == ['constructor', 0, 'collate', 1, 'collate']
    with pytest.raises(InterruptedError):
        ace.cached_batches(directory, paths, expected_count=2, guard=lambda: (_ for _ in ()).throw(InterruptedError()))
    assert fake_cached_upstream['root'] == '/original-owned-app-root'


@pytest.mark.parametrize('corruption', ['symlink', 'manifest_escape', 'manifest_count', 'extra_file', 'missing_file', 'directory_symlink'])
def test_cached_split_rejects_nonlocal_or_incomplete_file_closure_before_loading(tmp_path, fake_cached_upstream, corruption):
    directory = tmp_path / 'owned' / 'train'; paths = _cached_fixture(directory)
    if corruption == 'symlink':
        outside = tmp_path / 'foreign.pt'; outside.write_bytes(b'foreign')
        Path(paths[0]).unlink(); Path(paths[0]).symlink_to(outside)
    elif corruption == 'manifest_escape': ace.write_json(directory / 'manifest.json', {'samples': ['../one.pt', 'two.pt'], 'num_samples': 2})
    elif corruption == 'manifest_count': ace.write_json(directory / 'manifest.json', {'samples': ['one.pt', 'two.pt'], 'num_samples': 1})
    elif corruption == 'extra_file': (directory / 'foreign.pt').write_bytes(b'extra')
    elif corruption == 'missing_file': Path(paths[0]).unlink()
    else:
        link = tmp_path / 'alias'; link.symlink_to(directory, target_is_directory=True); directory = link
        paths = [str(link / Path(file).name) for file in paths]
    with pytest.raises(ace.NativeTrainingError): ace.cached_batches(directory, paths, expected_count=2)
    assert fake_cached_upstream['root'] == '/original-owned-app-root' and fake_cached_upstream['calls'] == []


def test_actual_upstream_cached_dataset_roundtrip_outside_app_cwd_on_cpu(tmp_path, monkeypatch):
    """Root also runs this inside the pinned ACE image; no model/CUDA is loaded."""
    torch = pytest.importorskip('torch')
    pytest.importorskip('acestep.training.data_module')
    from acestep.training.path_safety import get_safe_root, set_safe_root
    app = tmp_path / 'app'; app.mkdir(); monkeypatch.chdir(app)
    directory = tmp_path / 'owned-scratch' / 'tensors' / 'train'; directory.mkdir(parents=True)
    paths = []
    for index in range(2):
        path = directory / ('original-' + str(index) + '.pt')
        torch.save({'target_latents': torch.full((3, 64), float(index)), 'attention_mask': torch.ones(3),
            'encoder_hidden_states': torch.full((2, 8), float(index + 1)), 'encoder_attention_mask': torch.ones(2),
            'context_latents': torch.full((3, 65), float(index + 2)), 'metadata': {'original_cpu_fixture': index}}, path)
        paths.append(str(path))
    ace.write_json(directory / 'manifest.json', {'samples': [Path(value).name for value in paths], 'num_samples': 2})
    previous = get_safe_root(); set_safe_root(str(app))
    try:
        batches = ace.cached_batches(directory, paths, expected_count=2)
        assert get_safe_root() == str(app) and len(batches) == 2
        for index, batch in enumerate(batches):
            assert tuple(batch['target_latents'].shape) == (1, 3, 64)
            assert torch.equal(batch['target_latents'], torch.full((1, 3, 64), float(index)))
            assert batch['metadata'] == [{'original_cpu_fixture': index}]
            assert all(value.device.type == 'cpu' for value in batch.values() if torch.is_tensor(value))
    finally: set_safe_root(previous)


@pytest.mark.parametrize('plugin', [ace, flux])
def test_original_fixture_is_reproducible_disjoint_and_root_independent(tmp_path, plugin):
    a = plugin.make_fixture(tmp_path / 'one'); b = plugin.make_fixture(tmp_path / 'two')
    assert ace.validate_dataset(a, plugin.SPEC['kind']) == a['rows']
    assert len({row['sha256'] for row in a['rows']}) == 3
    assert [row['split'] for row in a['rows']] == ['train', 'train', 'eval']
    assert ace.dataset_digest(a) == ace.dataset_digest(b) == profiles.dataset_digest(a)
    assert a['production_data'] is False and a['rights_approved'] is True
    assert all((Path(a['root']) / row['path']).stat().st_mode & 0o777 == 0o600 for row in a['rows'])
    a.update(dataset_digest='transport-field', objects=[{'ciphertext': 'transport-only'}])
    assert ace.dataset_digest(a) == ace.dataset_digest(b)


@pytest.mark.parametrize('change', [
    lambda d: d.update(production_data=True), lambda d: d.update(rights_approved=False),
    lambda d: d.update(license='unapproved'), lambda d: d['rows'][0].update(consent_required=True),
    lambda d: d['rows'][0].update(synthetic=False), lambda d: d['rows'][0].update(path='../foreign.wav'),
    lambda d: d['rows'][0].update(sha256='0' * 64),
    lambda d: d['rows'][2].update(path=d['rows'][0]['path'], sha256=d['rows'][0]['sha256']),
])
def test_denied_or_corrupt_training_data_never_initializes_gpu(tmp_path, monkeypatch, change):
    data = ace.make_fixture(tmp_path / 'data'); change(data)
    monkeypatch.setattr(ace, 'seed_runtime', lambda *_: pytest.fail('GPU initialization before data admission'))
    with pytest.raises(ace.NativeTrainingError): ace.train('/unused', tmp_path / 'work', dataset=data)


@pytest.mark.parametrize('plugin', [ace, flux])
@pytest.mark.parametrize('change', [{'steps': 5}, {'steps': True}, {'rank': 3}, {'seed': -1}, {'max_wall_seconds': 601}])
def test_budget_denial_precedes_runtime_or_model_import(tmp_path, monkeypatch, plugin, change):
    data = plugin.make_fixture(tmp_path / 'data')
    monkeypatch.setattr(ace, 'seed_runtime', lambda *_: pytest.fail('GPU initialized'))
    with pytest.raises(ace.NativeTrainingError) as caught:
        plugin.train('/unused', tmp_path / 'work', dataset=data, **change)
    assert caught.value.code == 'TRAINING_BUDGET'


class Scalar:
    def __init__(self, value): self.value = float(value)
    def detach(self): return self
    def float(self): return self
    def cpu(self): return self
    def clone(self): return Scalar(self.value)
    def square(self): return Scalar(self.value**2)
    def sum(self): return self
    def item(self): return self.value
    def numel(self): return 1
    def __sub__(self, other): return Scalar(self.value - other.value)


class Parameter(Scalar):
    requires_grad = True
    def __init__(self, value): super().__init__(value); self.grad = None


class Model:
    training = False
    def __init__(self, parameter): self.parameter = parameter
    def named_parameters(self): return [('reviewed.lora_B', self.parameter)]
    def train(self, value=True): self.training = value


class Generator:
    def __init__(self, device): self.rng = random.Random()
    def manual_seed(self, value): self.rng.seed(value); return self


class Optimizer:
    def __init__(self, parameters, **kwargs): self.params = parameters; self.steps = 0
    def zero_grad(self, **kwargs):
        for parameter in self.params: parameter.grad = None
    def step(self):
        for parameter in self.params: parameter.value -= .1 * parameter.grad
        self.steps += 1


@pytest.fixture
def loop_world(tmp_path, monkeypatch):
    data = ace.make_fixture(tmp_path / 'data'); snapshots = {}; calls = []; commits = []
    monkeypatch.setenv('TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST', 'sha256:' + 'b' * 64)
    def permutation(n, generator):
        order = list(range(n)); generator.rng.shuffle(order)
        return SimpleNamespace(tolist=lambda: order)
    fake = SimpleNamespace(Generator=Generator, randperm=permutation,
        optim=SimpleNamespace(AdamW=Optimizer, lr_scheduler=SimpleNamespace(
            LambdaLR=lambda *a, **k: SimpleNamespace(step=lambda: None))),
        nn=SimpleNamespace(utils=SimpleNamespace(clip_grad_norm_=lambda *a: None)),
        cuda=SimpleNamespace(max_memory_allocated=lambda: 0),
        isfinite=lambda *_: SimpleNamespace(all=lambda: True))
    monkeypatch.setattr(ace, 'seed_runtime', lambda _: fake)
    monkeypatch.setattr(ace, 'tensor_digest', lambda _: 'c' * 64)
    monkeypatch.setattr(ace, 'heldout', lambda bundle: {'loss': bundle['model'].parameter.value**2, 'sequences': 1})
    def loader(*args, **kwargs):
        parameter = Parameter(1.)
        def loss(batch):
            calls.append(batch['index'])
            value = Scalar((parameter.value - batch['target'])**2)
            value.backward = lambda: setattr(parameter, 'grad', 2 * (parameter.value - batch['target']))
            return value
        return {'model': Model(parameter), 'adapters': {'reviewed.lora_B': parameter}, 'loss': loss,
            'batches': {'train': [{'index': 0, 'target': 2.}, {'index': 1, 'target': 3.}], 'eval': [{'index': 99}]}}
    def save(path, **kwargs):
        path = Path(path); path.mkdir(parents=True, exist_ok=True)
        state = deepcopy(kwargs['sampler_state']); commits.append(state['global_step'])
        snapshots[str(path)] = (kwargs['adapter_params']['reviewed.lora_B'].value,
            kwargs['optimizer'].steps, state, kwargs['extra_rng_generators']['sampler'].rng.getstate(), deepcopy(kwargs['config']))
        return {'checkpoint_path': str(path), 'manifest_path': str(path / 'manifest.json'),
            'checkpoint_digest': 'd' * 64, 'tensor_sha256': 'e' * 64, 'global_step': state['global_step']}
    def restore(path, **kwargs):
        path = str(Path(path).parent if Path(path).name == 'manifest.json' else path)
        value, steps, state, rng, config = snapshots[path]
        assert kwargs['config'] == config
        kwargs['adapter_params']['reviewed.lora_B'].value = value; kwargs['optimizer'].steps = steps
        kwargs['extra_rng_generators']['sampler'].rng.setstate(rng)
        return deepcopy(state)
    monkeypatch.setattr(checkpoint, 'save', save); monkeypatch.setattr(checkpoint, 'restore', restore)
    def export(work, bundle, config, checkpoint):
        return Path(work) / 'adapter', {'adapter_sha256': hashlib.sha256(str(bundle['model'].parameter.value).encode()).hexdigest()}
    monkeypatch.setattr(ace, 'export_adapter', export)
    return SimpleNamespace(data=data, loader=loader, calls=calls, commits=commits)


def test_actual_loop_resumes_mid_epoch_to_target_step_without_repeating_or_using_holdout(tmp_path, loop_world):
    w = loop_world
    full = ace.train_loop(ace.SPEC, w.loader, '/unused', tmp_path / 'full', dataset=w.data, steps=4)
    full_trace = list(w.calls); w.calls.clear()
    first = ace.train_loop(ace.SPEC, w.loader, '/unused', tmp_path / 'first', dataset=w.data, steps=1)
    resumed = ace.train_loop(ace.SPEC, w.loader, '/unused', tmp_path / 'resumed', dataset=w.data,
        steps=4, resume_path=first['checkpoint_path'])
    assert full['metrics']['after'] == resumed['metrics']['after']
    assert full['metrics']['adapter_sha256'] == resumed['metrics']['adapter_sha256']
    assert full_trace == w.calls and len(full_trace) == 4 and 99 not in full_trace
    assert resumed['metrics']['steps'] == 3 and resumed['total_steps'] == 4
    assert first['checkpoint_path'].endswith('/manifest.json')


def test_cancel_during_update_restores_previous_complete_checkpoint(tmp_path, loop_world):
    w = loop_world
    result = ace.train_loop(ace.SPEC, w.loader, '/unused', tmp_path / 'cancel', dataset=w.data,
        steps=4, cancelled=lambda: len(w.calls) >= 1)
    assert result['state'] == 'cancelled' and result['total_steps'] == 0
    assert len(w.calls) == 1 and result['metrics']['history'] == []


def test_cancel_after_commit_keeps_exact_resumable_boundary(tmp_path, loop_world):
    w = loop_world
    result = ace.train_loop(ace.SPEC, w.loader, '/unused', tmp_path / 'committed', dataset=w.data,
        steps=4, cancelled=lambda: 1 in w.commits)
    assert result['state'] == 'cancelled' and result['total_steps'] == 1
    assert len(w.calls) == 1 and result['metrics']['history'][0]['step'] == 1


def test_adapter_manifest_wrong_base_or_tampered_bytes_denied_before_gpu(tmp_path, monkeypatch):
    folder = tmp_path / 'adapter'; folder.mkdir()
    raw = b'not-a-valid-adapter'; (folder / 'adapter_model.safetensors').write_bytes(raw)
    value = {'schema_version': '1.0.0', 'format': 'named-lora-parameters-v1',
        'config': {**ace.SPEC, 'rank': 2, 'model_id': flux.MODEL}, 'adapter_file': 'adapter_model.safetensors'}
    ace.write_json(folder / 'adapter.json', value)
    monkeypatch.setenv('TULSHE_DECODE_MODE', 'broker')
    monkeypatch.setattr(ace, 'seed_runtime', lambda *_: pytest.fail('GPU initialized for a rejected adapter'))
    with pytest.raises(ace.NativeTrainingError) as caught:
        ace.infer('/unused', folder, 'An original melody.', {}, tmp_path / 'output.wav')
    assert caught.value.code == 'ADAPTER_BASE_MISMATCH'


@pytest.mark.parametrize('plugin,parameters', [(ace, {'duration_seconds': 60}), (flux, {'reference_image': 'file'}),
    (flux, {'width': 512}), (ace, {'num_inference_steps': 4})])
def test_inference_rejects_unadvertised_parameters_before_model_load(tmp_path, monkeypatch, plugin, parameters):
    monkeypatch.setattr(ace, 'seed_runtime', lambda *_: pytest.fail('GPU initialized'))
    with pytest.raises(ace.NativeTrainingError) as caught:
        plugin.infer('/unused', tmp_path / 'adapter', 'A bounded prompt.', parameters, tmp_path / 'output')
    assert caught.value.code == 'INFERENCE_PRESET'


def test_primitive_adapter_binding_rejects_corruption_before_tensor_library(tmp_path):
    folder = tmp_path / 'bound'; folder.mkdir()
    header = {'reviewed.lora_B': {'dtype': 'F32', 'shape': [2, 2], 'data_offsets': [0, 16]}}
    encoded = json.dumps(header).encode(); raw = struct.pack('<Q', len(encoded)) + encoded + b'\0' * 16
    file = folder / 'adapter_model.safetensors'; file.write_bytes(raw)
    config = {**ace.SPEC, 'rank': 2, 'dataset_digest': 'a' * 64, 'tokenizer_digest': ace.BASE_DIGEST,
        'template_digest': 'b' * 64, 'kernel_profile_digest': 'c' * 64, 'runtime_image_digest': 'sha256:' + 'd' * 64}
    manifest = {'schema_version': '1.0.0', 'format': 'named-lora-parameters-v1', 'config': config,
        'adapter_file': file.name, 'adapter_sha256': ace.sha(file), 'checkpoint_digest': 'e' * 64,
        'tensors': {'reviewed.lora_B': {'shape': [2, 2], 'dtype': 'F32'}}}
    ace.write_json(folder / 'adapter.json', manifest)
    assert ace.read_adapter(folder, ace.SPEC)[1] == file
    file.write_bytes(raw[:-1] + b'x')
    with pytest.raises(ace.NativeTrainingError) as caught: ace.read_adapter(folder, ace.SPEC)
    assert caught.value.code == 'ADAPTER_INTEGRITY'
    file.write_bytes(raw + b'\0' * 4); manifest['adapter_sha256'] = ace.sha(file)
    ace.write_json(folder / 'adapter.json', manifest)
    with pytest.raises(ace.NativeTrainingError) as caught: ace.read_adapter(folder, ace.SPEC)
    assert caught.value.code == 'ADAPTER_OFFSETS'


@pytest.fixture
def ace_inference_world(tmp_path, monkeypatch):
    """Mock model/generation only; real PCM validation and strict worker packing."""
    import wave
    from . import worker, protocol
    from services.workers.media.native import music
    from services.asset_processing import client as decode
    state = SimpleNamespace(failure=None, paths=[], probes=[], removed=[], cancelled=False)
    class Hookable:
        def __init__(self, name): self.name = name; self.callbacks = []
        def register_forward_pre_hook(self, callback):
            self.callbacks.append(callback)
            def remove(): self.callbacks.remove(callback); state.removed.append(self.name)
            return SimpleNamespace(remove=remove)
        def fire(self):
            for callback in list(self.callbacks): callback(self, ())
        def set_adapter(self, name): assert name == 'default'
        def enable_adapter_layers(self): pass
    class InferenceModel:
        def __init__(self): self.decoder = Hookable('decoder'); self.lora = Hookable('lora')
        def eval(self): return self
        def requires_grad_(self, value): assert value is False; return self
        def named_modules(self): return [('decoder.layer.q_proj.lora_B.default', self.lora)]
    model = InferenceModel(); handler = SimpleNamespace(model=model)
    manifest = {'adapter_sha256': 'a' * 64, 'config': {'dataset_digest': 'b' * 64}}
    monkeypatch.setenv('TULSHE_DECODE_MODE', 'broker')
    monkeypatch.setattr(ace, 'seed_runtime', lambda _: None)
    monkeypatch.setattr(ace, 'read_adapter', lambda *_: (manifest, tmp_path / 'unused-adapter'))
    monkeypatch.setattr(ace, 'apply_adapter', lambda *_: manifest)
    def loader(_base, path, **kwargs):
        path = Path(path); (path / 'overlay').mkdir(parents=True); (path / 'overlay' / 'model.py').write_text('# synthetic overlay')
        state.paths.append(path); return {'handler': handler}
    monkeypatch.setattr(ace, '_bundle', loader)
    def generate(_handler, _unused, params, config, *, save_dir):
        directory = Path(save_dir); directory.mkdir(parents=True); state.paths.append(directory)
        (directory / 'generation-sidecar.json').write_text('{"explicit_synthetic_test":true}')
        model.decoder.fire(); model.lora.fire()
        if state.failure == 'generation': raise RuntimeError('Synthetic generation failure after sidecars')
        output = directory / 'generated.wav'
        if state.failure == 'invalid-wav': output.write_bytes(b'explicit-invalid-wav-fixture')
        else:
            with wave.open(str(output), 'wb') as stream:
                stream.setnchannels(2); stream.setsampwidth(2); stream.setframerate(48000)
                stream.writeframes(struct.pack('<hh', 1000, -1000) * (48000 * 10))
        if state.failure == 'cancelled': state.cancelled = True
        assert params.duration == 10 and params.inference_steps == 8 and config.audio_format == 'wav'
        return SimpleNamespace(success=True, audios=[{'path': str(output)}])
    monkeypatch.setitem(sys.modules, 'acestep.inference', SimpleNamespace(
        GenerationParams=lambda **kwargs: SimpleNamespace(**kwargs), GenerationConfig=lambda **kwargs: SimpleNamespace(**kwargs), generate_music=generate))
    def probe(path, **kwargs):
        state.probes.append(Path(path))
        actual = music.validate_music(Path(path).read_bytes(), duration_seconds=10)
        assert actual['duration_ms'] == 10000 and kwargs['max_tracks'] == 1
        if state.failure == 'broker': raise decode.SandboxError('synthetic_broker_failure')
        return {'_sandbox': {'full_decode': True, 'test_fake_broker': True}}
    monkeypatch.setattr(decode, 'probe', probe)
    import base64
    payload = {'adapter_bundle': {'adapter.json': base64.b64encode(b'{}').decode(),
        'adapter_model.safetensors': base64.b64encode(b'explicit-mocked-adapter-not-native-weights').decode()},
        'prompt': 'An original synthetic fixture tone.', 'parameters': {'duration_seconds': 10, 'num_inference_steps': 8, 'seed': 42}}
    work = tmp_path / 'owned-worker'; work.mkdir(mode=0o700)
    def dispatch(): return worker._dispatch(ace, '/unused-pinned-base', work, 'infer', payload, lambda: state.cancelled)
    return SimpleNamespace(state=state, work=work, dispatch=dispatch, model=model, protocol=protocol)


def test_ace_inference_exports_only_validated_wav_and_cleans_all_temporary_sidecars(ace_inference_world):
    w = ace_inference_world; packet = w.dispatch(); output = w.work / 'exports' / 'output.wav'
    assert set(packet['bundle']) == {'output.wav'}
    assert {path.name for path in output.parent.iterdir()} == {'output.wav'}
    assert packet['result']['sha256'] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert packet['result']['size_bytes'] == output.stat().st_size
    assert packet['result']['adapter_forward_calls'] == 1 and packet['result']['decode_sandbox']['full_decode'] is True
    assert packet['result']['duration_ms'] == 10000 and packet['result']['sample_rate'] == 48000 and packet['result']['channels'] == 2
    assert w.protocol.pack_directory(output.parent, allowed={'output.wav'}) == packet['bundle']
    assert output.stat().st_mode & 0o777 == 0o600
    assert len(w.state.paths) == 2 and all(not path.exists() for path in w.state.paths)
    assert all(path.parent.parent == w.work and not path.is_relative_to(output.parent) for path in w.state.paths)
    assert all(not path.exists() for path in w.state.probes) and not list(w.work.glob('ace-infer-*'))
    assert sorted(w.state.removed) == ['decoder', 'lora'] and not w.model.decoder.callbacks and not w.model.lora.callbacks


@pytest.mark.parametrize('failure', ['generation', 'broker', 'invalid-wav', 'cancelled'])
def test_ace_inference_failure_cleans_overlay_and_generation_sidecars_without_exporting(ace_inference_world, failure):
    w = ace_inference_world; w.state.failure = failure
    with pytest.raises((RuntimeError, ValueError, InterruptedError)): w.dispatch()
    assert list((w.work / 'exports').iterdir()) == []
    assert w.state.paths and all(not path.exists() for path in w.state.paths)
    assert not list(w.work.glob('ace-infer-*'))
    assert sorted(w.state.removed) == ['decoder', 'lora'] and not w.model.decoder.callbacks and not w.model.lora.callbacks
