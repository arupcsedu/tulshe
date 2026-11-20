"""CPU-only allocator experiment binding tests; no CUDA/model/container calls."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from infra.gpu import qualify_video_sr as host
from infra.gpu import qualify_video_sr_worker as worker


CONF = 'expandable_segments:True'
PROFILE = 'base-sr-upscaled720-native-expandable-v1'


def request():
    return {**deepcopy(worker.FIXED), 'run_id': 'a' * 16,
            'gpu_uuid': 'GPU-65be4c86-ba09-d1e9-808c-982249492645',
            'worker_sha256': hashlib.sha256(Path(worker.__file__).read_bytes()).hexdigest()}


@pytest.mark.parametrize('mutation', [
    {'experiment_profile': 'old-profile'}, {'allocator_conf': ''},
    {'allocator_conf': 'expandable_segments:False'},
    {'allocator_conf': 'expandable_segments:True,max_split_size_mb:512'},
    {'allocator_conf': 'backend:cudaMallocAsync'}, {'cuda_graphs': True}, {'cuda_graphs': 0},
])
def test_allocator_mode_cannot_be_changed_or_omitted_from_accepted_request(mutation):
    exact = request()
    assert exact['experiment_profile'] == PROFILE and exact['allocator_conf'] == CONF and exact['cuda_graphs'] is False
    worker.validate_request(exact)
    exact.update(mutation)
    with pytest.raises(RuntimeError): worker.validate_request(exact)


def fake_torch(backend='native', graphs=True):
    query = Mock(return_value=backend)
    return SimpleNamespace(
        cuda=SimpleNamespace(memory=SimpleNamespace(get_allocator_backend=query),
                             get_allocator_backend=query, is_initialized=lambda: False,
                             init=Mock(side_effect=AssertionError('CPU configuration check must not initialize CUDA'))),
        _inductor=SimpleNamespace(config=SimpleNamespace(triton=SimpleNamespace(cudagraphs=graphs))),
        _dynamo=SimpleNamespace(config=SimpleNamespace(disable=False, suppress_errors=False)),
    )


def test_allocator_configuration_pins_native_and_graphs_off_without_disabling_compile(monkeypatch):
    monkeypatch.setenv('PYTORCH_ALLOC_CONF', CONF); monkeypatch.delenv('PYTORCH_CUDA_ALLOC_CONF', raising=False)
    torch = fake_torch()
    worker.allocator_configuration(torch_module=torch)
    assert torch._inductor.config.triton.cudagraphs is False
    assert torch._dynamo.config.disable is False and torch._dynamo.config.suppress_errors is False
    torch.cuda.init.assert_not_called()


@pytest.mark.parametrize('conf', ['', 'expandable_segments:False', 'backend:cudaMallocAsync', CONF + ',max_split_size_mb:512'])
def test_allocator_runtime_environment_must_equal_the_declared_single_change(monkeypatch, conf):
    monkeypatch.setenv('PYTORCH_ALLOC_CONF', conf); monkeypatch.delenv('PYTORCH_CUDA_ALLOC_CONF', raising=False)
    with pytest.raises(RuntimeError): worker.allocator_configuration(torch_module=fake_torch())


def test_allocator_backend_cannot_silently_be_async(monkeypatch):
    monkeypatch.setenv('PYTORCH_ALLOC_CONF', CONF); monkeypatch.delenv('PYTORCH_CUDA_ALLOC_CONF', raising=False)
    with pytest.raises(RuntimeError): worker.allocator_configuration(torch_module=fake_torch('cudaMallocAsync'))


@pytest.mark.parametrize('phase', ['cpu', 'gpu'])
def test_both_runtime_phases_bind_exact_allocator_environment(tmp_path, phase):
    name = 'tulshe-video-sr-' + phase + '-' + 'b' * 16
    args = host.cpu_launch(tmp_path, name) if phase == 'cpu' else host.gpu_launch(tmp_path, name)
    env = [args[index + 1] for index, arg in enumerate(args) if arg == '-e']
    assert env.count('PYTORCH_ALLOC_CONF=' + CONF) == 1
    assert not any(value.startswith('PYTORCH_CUDA_ALLOC_CONF=') for value in env)


@pytest.mark.parametrize('missing', ['experiment_profile', 'allocator_conf', 'cuda_graphs'])
def test_legacy_or_partially_bound_request_cannot_select_new_allocator(missing):
    value = request(); value.pop(missing)
    with pytest.raises(RuntimeError, match='REQUEST_FIELDS'): worker.validate_request(value)


def initialized_torch(settings=None):
    torch = fake_torch()
    torch.cuda.is_initialized = lambda: True
    torch.cuda.memory_stats = Mock(return_value={'allocated_bytes.all.current': 123,
        'reserved_bytes.all.peak': 456, 'inactive_split_bytes.all.current': 333,
        'num_alloc_retries': 2, 'num_ooms': 1, 'private-prompt': 'must-not-publish'})
    torch.cuda.memory._snapshot = Mock(return_value={'allocator_settings': settings if settings is not None else {
        'PYTORCH_CUDA_ALLOC_CONF': CONF, 'expandable_segments': True,
        'raw_address': '0x-secret-pointer'}, 'segments': [
            {'is_expandable': True, 'address': '0x-secret-pointer'}, {'is_expandable': False}]})
    return torch


def test_failure_diagnostics_are_bounded_counters_without_raw_addresses_or_payloads(monkeypatch):
    monkeypatch.setenv('PYTORCH_ALLOC_CONF', CONF)
    result = worker.allocator_diagnostics(torch_module=initialized_torch())
    assert result['statistics']['allocated_bytes.all.current'] == 123
    assert result['statistics']['inactive_split_bytes.all.current'] == 333
    assert result['segment_count'] == 2 and result['expandable_segment_count'] == 1
    encoded = json.dumps(result)
    assert '0x-secret-pointer' not in encoded and 'must-not-publish' not in encoded and 'private-prompt' not in encoded


def test_failure_diagnostics_do_not_initialize_cuda_when_it_was_never_loaded():
    torch = fake_torch()
    torch.cuda.memory_stats = Mock(side_effect=AssertionError('No CUDA queries before initialization'))
    torch.cuda.memory._snapshot = Mock(side_effect=AssertionError('No snapshots before initialization'))
    result = worker.allocator_diagnostics(torch_module=torch)
    assert result['cuda_initialized'] is False
    torch.cuda.init.assert_not_called(); torch.cuda.memory_stats.assert_not_called(); torch.cuda.memory._snapshot.assert_not_called()


def test_diagnostic_failure_cannot_mask_original_inference_failure():
    torch = initialized_torch(); torch.cuda.memory_stats.side_effect = RuntimeError('Synthetic counter read failure')
    result = worker.allocator_diagnostics(torch_module=torch)
    assert result['diagnostic_error_class'] == 'RuntimeError'
    assert result['cuda_initialized'] is True


@pytest.mark.parametrize('effective', [False, 'True', None])
def test_silently_ignored_allocator_setting_cannot_reach_model_loading(monkeypatch, effective):
    monkeypatch.setenv('PYTORCH_ALLOC_CONF', CONF); monkeypatch.delenv('PYTORCH_CUDA_ALLOC_CONF', raising=False)
    settings = {} if effective is None else {'expandable_segments': effective}
    with pytest.raises(RuntimeError, match='EXPANDABLE_ALLOCATOR_NOT_EFFECTIVE'):
        worker.require_effective_allocator(torch_module=initialized_torch(settings))


def test_effective_allocator_requires_actual_native_parsed_boolean(monkeypatch):
    monkeypatch.setenv('PYTORCH_ALLOC_CONF', CONF); monkeypatch.delenv('PYTORCH_CUDA_ALLOC_CONF', raising=False)
    result = worker.require_effective_allocator(torch_module=initialized_torch({'expandable_segments': True}))
    assert result['backend'] == 'native' and result['cuda_graphs'] is False
    assert result['effective_settings']['expandable_segments'] is True
