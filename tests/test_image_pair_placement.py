"""Pure fake-device tests; no real Torch/Diffusers/model/GPU imports or work."""
import importlib.abc
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest
from services.workers.image.validation import ImageError

SOURCE = Path(__file__).resolve().parents[1] / 'services/workers/image/pair_loader.py'
spec = importlib.util.spec_from_file_location('services.workers.image.pair_loader_placement_candidate', SOURCE)
loader = importlib.util.module_from_spec(spec); spec.loader.exec_module(loader)


class FakeDevice:
    def __init__(self, value):
        self.type, _, index = value.partition(':'); self.index = int(index) if index else None
    def __str__(self): return self.type + (':' + str(self.index) if self.index is not None else '')
    def __enter__(self): return self
    def __exit__(self, *_): pass


class FakeTensor:
    def __init__(self, device): self.device = FakeDevice(device)


class FakeModule:
    def __init__(self, parameters=(), buffers=()):
        self.p = list(parameters); self.b = list(buffers)
    def named_parameters(self, *, recurse, remove_duplicate):
        assert recurse is True and remove_duplicate is False
        return iter(('parameter.' + str(i), value) for i, value in enumerate(self.p))
    def named_buffers(self, *, recurse, remove_duplicate):
        assert recurse is True and remove_duplicate is False
        return iter(('buffer.' + str(i), value) for i, value in enumerate(self.b))


def fake_torch():
    return SimpleNamespace(nn=SimpleNamespace(Module=FakeModule), Tensor=FakeTensor)


def pipeline(devices=('cpu', 'cpu', 'cpu')):
    first, second, buffer = (FakeTensor(value) for value in devices)
    return SimpleNamespace(components={'transformer': FakeModule([first]), 'text_encoder': FakeModule([second], [buffer]),
                                      'empty_module': FakeModule(), 'scheduler': object(), 'tokenizer': None})


@pytest.mark.parametrize('expected', ['cpu', 'cuda:0'])
def test_every_module_parameter_and_buffer_has_requested_actual_device(expected):
    result = loader.tensor_placement(pipeline((expected,) * 3), fake_torch(), expected)
    assert result == {'device': expected, 'module_components': 3, 'parameter_tensors': 2, 'buffer_tensors': 1}


@pytest.mark.parametrize('expected,bad', [('cpu', 'cuda:0'), ('cpu', 'meta'), ('cpu', 'cuda:4'),
                                         ('cuda:0', 'cpu'), ('cuda:0', 'meta'), ('cuda:0', 'cuda:4'), ('cuda:0', 'cuda')])
@pytest.mark.parametrize('position', [0, 1, 2])
def test_wrong_meta_or_mixed_parameter_and_buffer_cannot_hide_behind_first_device(expected, bad, position):
    devices = [expected] * 3; devices[position] = bad
    value = pipeline(devices); value.device = FakeDevice(expected)  # Deliberately misleading first-component property.
    with pytest.raises(ImageError) as caught: loader.tensor_placement(value, fake_torch(), expected)
    assert caught.value.code == 'PAIR_TENSOR_DEVICE'


@pytest.mark.parametrize('components', [{}, {'scheduler': object()}, {'empty': FakeModule()}, {'bad': FakeModule([object()])}])
def test_positive_closed_actual_tensor_inventory_required(components):
    with pytest.raises(ImageError) as caught:
        loader.tensor_placement(SimpleNamespace(components=components), fake_torch(), 'cpu')
    assert caught.value.code == 'PAIR_TENSOR_INVENTORY'


def test_no_nonzero_cuda_index_alias_or_unsupported_expected_device():
    with pytest.raises(ImageError): loader.tensor_placement(pipeline(), fake_torch(), 'cuda:4')


class FakeImports(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, exports, marker, events, cuda):
        self.exports, self.marker, self.events, self.cuda = exports, marker, events, cuda
    def find_spec(self, name, path=None, target=None):
        if name in self.exports: return importlib.machinery.ModuleSpec(name, self)
    def create_module(self, spec): return None
    def exec_module(self, module):
        assert self.marker.is_file(), 'Import must already have the real private CPU test fence'
        self.events.append('import:' + module.__name__)
        self.cuda.initialized = True  # Explicit fake import side effect, never a real CUDA flag.
        module.__dict__.update(self.exports[module.__name__])


@pytest.fixture
def virtual_runtime(tmp_path, monkeypatch):
    assert 'torch' not in sys.modules and 'diffusers' not in sys.modules
    device = tmp_path / 'device'; device.mkdir(mode=0o700)
    physical = loader.DeviceCustody(device / 'gpu0.lock'); marker = device / 'gpu0.lock.poison'
    events, built = [], []; snapshot = {'explicit_cpu_integrity_fixture': True}
    value = pipeline(); value.device = FakeDevice('cpu')
    cuda = SimpleNamespace(initialized=False)
    def sync(device):
        assert device == 'cuda:0' and marker.is_file()
        events.append('synthetic-cpu-sync')
    cuda.synchronize = sync
    cuda.is_initialized = lambda: cuda.initialized
    def transfer(device):
        assert marker.is_file() and device == 'cuda:0'
        events.append('virtual-to-cuda0')
        for component in value.components.values():
            if isinstance(component, FakeModule):
                for tensor in component.p + component.b: tensor.device = FakeDevice(device)
        value.device = FakeDevice(device)
        return value
    value.to = transfer; value.set_progress_bar_config = lambda **kwargs: events.append('progress-disabled')
    def pretrained(path, **kwargs):
        assert marker.is_file() and cuda.initialized is True
        assert kwargs == {'torch_dtype': 'fake-bfloat16', 'local_files_only': True, 'use_safetensors': True, 'device_map': None}
        events.append('genuine-loader-entry-emulated-on-cpu'); return value
    torch_exports = {'nn': SimpleNamespace(Module=FakeModule), 'Tensor': FakeTensor, 'device': FakeDevice,
                     'cuda': cuda, 'bfloat16': 'fake-bfloat16', 'set_num_threads': lambda _: None,
                     'set_num_interop_threads': lambda _: None}
    imports = FakeImports({'torch': torch_exports, 'diffusers': {'Flux2KleinPipeline': SimpleNamespace(from_pretrained=pretrained)}}, marker, events, cuda)
    monkeypatch.setattr(sys, 'meta_path', [imports, *sys.meta_path])
    monkeypatch.setattr(loader, 'authenticated_snapshot', lambda path: (Path(path), snapshot))
    monkeypatch.setattr(loader.pair, 'verify_pipeline', lambda *_: None)
    monkeypatch.setattr(loader.importlib.metadata, 'version', lambda name: '0.37.0')
    def adapter(path, **kwargs):
        assert not marker.exists(), 'Legacy adapter must be constructed between the two real custody contexts'
        assert kwargs['pipeline'] is value and str(value.device) == 'cpu'
        result = SimpleNamespace(snapshot=snapshot, reference_edit_supported=True, pipeline=value)
        built.append(result); return result
    monkeypatch.setattr(loader, 'NativeImageGenerator', adapter)
    try:
        yield SimpleNamespace(physical=physical, marker=marker, events=events, pipeline=value, cuda=cuda,
                              built=built, path=tmp_path, imports=imports)
    finally:
        sys.modules.pop('torch', None); sys.modules.pop('diffusers', None)


def run(runtime):
    return loader.load_pair_generator(runtime.path, runtime_image_digest='sha256:' + 'a' * 64, custody=runtime.physical)


def test_fenced_import_initialized_cuda_does_not_reject_all_cpu_model(virtual_runtime):
    runtime = virtual_runtime
    result = run(runtime)
    assert runtime.cuda.initialized is True and not runtime.marker.exists() and runtime.physical.ready()
    assert result.pair_tensor_placement == {
        'preload': {'device': 'cpu', 'module_components': 3, 'parameter_tensors': 2, 'buffer_tensors': 1},
        'cuda': {'device': 'cuda:0', 'module_components': 3, 'parameter_tensors': 2, 'buffer_tensors': 1}}
    assert runtime.events == ['import:torch', 'import:diffusers', 'genuine-loader-entry-emulated-on-cpu',
                              'synthetic-cpu-sync', 'virtual-to-cuda0', 'progress-disabled', 'synthetic-cpu-sync']


@pytest.mark.parametrize('bad', ['meta', 'cuda:0', 'cuda:4'])
def test_wrong_preload_actual_device_stops_before_adapter_or_transfer(virtual_runtime, bad):
    runtime = virtual_runtime; runtime.pipeline.components['text_encoder'].b[0].device = FakeDevice(bad)
    with pytest.raises(ImageError) as caught: run(runtime)
    assert caught.value.code == 'PAIR_TENSOR_DEVICE' and not runtime.built
    assert 'virtual-to-cuda0' not in runtime.events and runtime.events.count('synthetic-cpu-sync') == 1
    assert not runtime.marker.exists()  # Synthetic CPU sync returned; no real CUDA claim.


@pytest.mark.parametrize('bad', ['meta', 'cpu', 'cuda:4'])
def test_wrong_post_transfer_parameter_or_buffer_prevents_healthy_generator(virtual_runtime, bad):
    runtime = virtual_runtime; transfer = runtime.pipeline.to
    def mixed(device):
        transfer(device)
        runtime.pipeline.components['text_encoder'].b[0].device = FakeDevice(bad)
        return runtime.pipeline
    runtime.pipeline.to = mixed
    with pytest.raises(ImageError) as caught: run(runtime)
    assert caught.value.code == 'PAIR_TENSOR_DEVICE'
    assert len(runtime.built) == 1 and runtime.events.count('synthetic-cpu-sync') == 2
    assert not runtime.marker.exists()


def test_real_source_contains_no_cuda_initialized_reset_or_rejection():
    source = SOURCE.read_text()
    assert 'cuda.is_initialized' not in source and '_initialized' not in source
    assert "with torch.device('cpu')" in source and 'device_map=None' in source
    assert "cpu_inventory = tensor_placement(pipeline, torch, 'cpu')" in source
    assert 'cuda_inventory = tensor_placement(pipeline, torch, device)' in source
    assert source.count('synchronize=lambda: torch.cuda.synchronize(device)') == 2
