"""Independent CPU-only SR guard adversaries; no Docker or model invocation."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from infra.gpu import qualify_video_sr_worker as worker


UUID = 'GPU-65be4c86-ba09-d1e9-808c-982249492645'


def request():
    return {**deepcopy(worker.FIXED), 'run_id': 'a' * 16, 'gpu_uuid': UUID,
            'worker_sha256': hashlib.sha256(Path(worker.__file__).read_bytes()).hexdigest()}


@pytest.mark.parametrize('change', [
    {'maximum_seconds': 901}, {'maximum_torch_bytes': 29 * 1024 ** 3},
    {'minimum_live_free_bytes': 0}, {'base_width': 1280}, {'base_height': 720},
    {'frames': 120}, {'fps': 30}, {'base_steps': 9}, {'sr_steps': 1}, {'sr_scale': 4},
    {'tile_batch_size': 2}, {'output_width': 1920}, {'output_height': 1080},
    {'seed': 0}, {'prompt': 'Unreviewed alternate prompt'},
    {'runtime_image_digest': 'sha256:' + '0' * 64},
    {'sr_checkpoint_digest': '0' * 64}, {'base_checkpoint_digest': '0' * 64},
    {'run_id': '../unsafe'}, {'gpu_uuid': 'GPU-wrong'}, {'worker_sha256': '0' * 64},
    {'base_steps': 10.0}, {'maximum_seconds': True}, {'unexpected': 'field'},
])
def test_unapproved_profile_identity_bounds_or_types_fail_before_import(change):
    value = request(); value.update(change)
    with pytest.raises(RuntimeError):
        worker.validate_request(value)


def test_exact_profile_is_accepted_without_torch_or_model_import():
    value = request()
    assert worker.validate_request(value) == value


@pytest.mark.parametrize('kind', ['missing', 'truncated', 'outside', 'symlink', 'changed-pin'])
def test_worker_snapshot_recheck_refuses_missing_escaping_or_changed_identity(tmp_path, kind):
    folder = tmp_path / 'snapshot'; folder.mkdir()
    path = folder / 'tensor.safetensors'; path.write_bytes(b'known-by-host-hash')
    row = {'path': path.name, 'size_bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    if kind == 'missing': path.unlink()
    elif kind == 'truncated': path.write_bytes(b'x')
    elif kind in {'outside', 'symlink'}:
        external = tmp_path / 'external'; external.write_bytes(b'known-by-host-hash')
        if kind == 'outside': row['path'] = '../external'
        else: path.unlink(); path.symlink_to(external)
    digest = hashlib.sha256(json.dumps([row], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    manifest = {'model_id': worker.SR_MODEL, 'upstream_revision': worker.SR_REVISION,
                'checkpoint_digest': digest, 'files': [row]}
    (folder / 'snapshot-manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(RuntimeError):
        worker.snapshot(folder, worker.SR_MODEL, worker.SR_REVISION, '0' * 64 if kind == 'changed-pin' else digest)


def fake_components(monkeypatch, problem=None):
    torch = ModuleType('torch'); torch.bfloat16 = object()
    diffusers = ModuleType('diffusers')
    loaded = []
    class Component:
        @classmethod
        def from_pretrained(cls, folder, **kwargs):
            assert kwargs == {'torch_dtype': torch.bfloat16, 'local_files_only': True, 'output_loading_info': True}
            name = Path(folder).name; loaded.append(name)
            info = {key: [] for key in ('missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs')}
            if problem and problem[0] == name: info[problem[1]] = ['independent-incompatible-parameter']
            model = SimpleNamespace(config={'declared': name}, parameters=lambda: [SimpleNamespace(numel=lambda: 2, element_size=lambda: 2)])
            return model, info
    class Scheduler:
        config = SimpleNamespace(nfe=2, shift=3.5)
        @classmethod
        def from_pretrained(cls, folder, **kwargs):
            assert kwargs == {'local_files_only': True}; return cls()
        def set_timesteps(self, count, device):
            assert count == 2 and device == 'cpu'; self.timesteps = [1, 0]
    class Pipe:
        def __init__(self, **kwargs):
            self.vae_scale_factor_spatial = 16; self.vae_scale_factor_temporal = 4
            self.transformer_tile_sizes = ((512, 512), (512, 768), (768, 512))
    for name in ('Kandinsky6SRTransformer3DModel', 'Kandinsky6SRVAE', 'Kandinsky6SRLatentUpscalerBank'):
        setattr(diffusers, name, Component)
    diffusers.Kandinsky6SRPipeline = Pipe; diffusers.PiflowScheduler = Scheduler
    monkeypatch.setitem(sys.modules, 'torch', torch); monkeypatch.setitem(sys.modules, 'diffusers', diffusers)
    return loaded, Scheduler, Pipe


@pytest.mark.parametrize('component', ['transformer', 'vae', 'latent_upscaler'])
@pytest.mark.parametrize('problem', ['missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs'])
def test_sr_loader_never_accepts_random_missing_or_mismatched_parameters(monkeypatch, component, problem):
    fake_components(monkeypatch, (component, problem))
    with pytest.raises(RuntimeError, match='SR_COMPONENT_KEYS_'):
        worker.load_sr('/independent-empty-model')


def test_strict_cpu_loader_accepts_only_full_components_and_two_evaluation_scheduler(monkeypatch):
    loaded, _scheduler, _pipe = fake_components(monkeypatch)
    _pipeline, info = worker.load_sr('/independent-empty-model')
    assert loaded == ['transformer', 'vae', 'latent_upscaler']
    assert info['scheduler']['evaluations'] == 2


@pytest.mark.parametrize('mutation', ['nfe', 'shift'])
def test_sr_scheduler_profile_cannot_silently_change(monkeypatch, mutation):
    _loaded, scheduler, _pipe = fake_components(monkeypatch)
    scheduler.config = SimpleNamespace(nfe=4 if mutation == 'nfe' else 2, shift=1.0 if mutation == 'shift' else 3.5)
    with pytest.raises(RuntimeError, match='SR_SCHEDULER_CHANGED'):
        worker.load_sr('/independent-empty-model')


@pytest.mark.parametrize('failure', ['device-count', 'uuid', 'device-type', 'headroom', 'reserved-cap', 'base-load'])
def test_gpu_admission_failure_releases_serial_scope_without_inference(monkeypatch, failure):
    from services.workers import gpu_device
    calls = {'serial_enter': 0, 'serial_exit': 0, 'base_load': 0, 'fraction': None}
    @contextmanager
    def serial(path, *, timeout, synchronize=None):
        assert path == '/shared/gpu4.lock' and timeout == 3
        assert callable(synchronize)
        calls['serial_enter'] += 1
        try: yield
        finally: calls['serial_exit'] += 1
    monkeypatch.setattr(gpu_device, 'serial', serial)
    monkeypatch.setattr(worker, 'require_effective_allocator', lambda _torch=None: {'independent_fake_allocator': True})
    torch = ModuleType('torch'); torch.bfloat16 = object()
    props = SimpleNamespace(uuid='GPU-' + '0' * 36 if failure == 'uuid' else UUID,
                            name='Other device' if failure == 'device-type' else 'NVIDIA A100-SXM4-80GB', total_memory=80 * 1024 ** 3)
    def fraction(value, *, device): calls['fraction'] = (value, device)
    torch.cuda = SimpleNamespace(device_count=lambda: 2 if failure == 'device-count' else 1,
        get_device_properties=lambda _i: props, set_per_process_memory_fraction=fraction,
        reset_peak_memory_stats=lambda: None,
        mem_get_info=lambda: (1024 ** 3 if failure == 'headroom' else 35 * 1024 ** 3, props.total_memory),
        memory_reserved=lambda: 29 * 1024 ** 3 if failure == 'reserved-cap' else 0,
        memory_allocated=lambda: 0)
    class Base:
        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            calls['base_load'] += 1
            raise RuntimeError('SYNTHETIC_BASE_LOAD_FAILURE')
    diffusers = ModuleType('diffusers'); diffusers.Kandinsky6TI2VAPipeline = Base
    utils = ModuleType('diffusers.utils'); utils.encode_video = Mock(side_effect=AssertionError('Encoding/inference must not run'))
    monkeypatch.setitem(sys.modules, 'torch', torch); monkeypatch.setitem(sys.modules, 'diffusers', diffusers)
    monkeypatch.setitem(sys.modules, 'diffusers.utils', utils)
    monkeypatch.setitem(sys.modules, 'numpy', ModuleType('numpy'))
    with pytest.raises(RuntimeError):
        worker.generate(request())
    assert calls['serial_enter'] == calls['serial_exit'] == 1
    assert calls['base_load'] == (1 if failure == 'base-load' else 0)
    if failure not in {'device-count', 'uuid', 'device-type'}:
        assert calls['fraction'] == (28 / 80, 0)
    utils.encode_video.assert_not_called()


@pytest.mark.parametrize('previous_suppression', [True, False])
def test_uncompiled_sr_attention_aborts_before_dense_fallback(previous_suppression):
    torch = SimpleNamespace(_dynamo=SimpleNamespace(config=SimpleNamespace(suppress_errors=previous_suppression)))
    old_warning = Mock()
    module = SimpleNamespace(_warn_uncompiled_flex_attention=old_warning)
    worker.install_compile_guard(torch_module=torch, module=module)
    assert torch._dynamo.config.suppress_errors is False
    for _attempt in range(2):
        with pytest.raises(RuntimeError, match='SR_DENSE_EAGER_FORBIDDEN'):
            module._warn_uncompiled_flex_attention()
    old_warning.assert_not_called()


@pytest.mark.parametrize('failure', ['visible-device', 'initialized-before-load', 'initialized-by-load', 'initialized-by-configuration'])
def test_cpu_compatibility_never_accepts_visible_or_initialized_cuda(monkeypatch, failure):
    states = iter([failure == 'initialized-before-load', failure == 'initialized-by-load', failure == 'initialized-by-configuration'])
    torch = ModuleType('torch'); torch.cuda = SimpleNamespace(is_initialized=lambda: next(states))
    monkeypatch.setitem(sys.modules, 'torch', torch)
    real_path = Path
    monkeypatch.setattr(worker, 'Path', lambda value: SimpleNamespace(exists=lambda: failure == 'visible-device') if value == '/dev/nvidia0' else real_path(value))
    loader = Mock(return_value=(object(), {})); monkeypatch.setattr(worker, 'load_sr', loader)
    monkeypatch.setattr(worker, 'allocator_configuration', lambda: {'independent_fake_configuration': True})
    with pytest.raises(RuntimeError, match='CPU_GATE_'):
        worker.cpu_gate(request())
    assert loader.call_count == (1 if failure in {'initialized-by-load', 'initialized-by-configuration'} else 0)


@pytest.mark.parametrize('channels', [1, 2])
def test_video_encoder_receives_torch_audio_preserving_original_channel_samples(monkeypatch, tmp_path, channels):
    values = [0.125, -0.25, 0.5] if channels == 1 else [[0.125, -0.25], [0.25, -0.5]]
    class TorchAudio:
        def __init__(self, data, ndim): self.data = data; self.ndim = ndim
        def float(self): return self
        def __getitem__(self, key):
            assert key is None
            return TorchAudio([self.data], self.ndim + 1)
    numpy = ModuleType('numpy'); numpy.ascontiguousarray = lambda audio: audio
    torch = ModuleType('torch'); torch.from_numpy = lambda audio: TorchAudio(audio, 1 if channels == 1 else 2)
    utils = ModuleType('diffusers.utils'); calls = []
    def encode(frames, **kwargs):
        assert isinstance(kwargs['audio'], TorchAudio)
        assert kwargs['audio'].ndim == 2
        assert kwargs['audio'].data == ([values] if channels == 1 else values)
        assert kwargs['fps'] == 24 and kwargs['audio_sample_rate'] == 44100
        calls.append(frames)
    utils.encode_video = encode
    monkeypatch.setitem(sys.modules, 'numpy', numpy); monkeypatch.setitem(sys.modules, 'torch', torch)
    monkeypatch.setitem(sys.modules, 'diffusers.utils', utils)
    frames = object(); worker.encode_generated_video(frames, values, 44100, tmp_path / 'output.mp4')
    assert calls == [frames]
