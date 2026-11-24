"""CPU-only rejection proofs for managed legacy Docker launch surfaces."""
from copy import deepcopy
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import launch_policy as policy
from services.workers.gpu_policy import GPUProfileError

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def two_a100_default(monkeypatch):
    monkeypatch.delenv('TULSHE_GPU_PROFILE', raising=False)


def row(*devices, runtime='runc', visible=None):
    requests = [{'Driver': 'nvidia', 'DeviceIDs': [str(value) for value in devices],
                 'Count': 0, 'Capabilities': [['gpu']]}] if devices else []
    return {'HostConfig': {'Runtime': runtime, 'DeviceRequests': requests, 'Devices': [], 'Privileged': False},
            'Config': {'Env': [] if visible is None else ['NVIDIA_VISIBLE_DEVICES=' + visible]}}


@pytest.mark.parametrize('argv', [
    ['docker', 'run', '--gpus', 'device=0', 'pinned-image'],
    ['docker', 'create', '--gpus=device=4', 'pinned-image'],
    ['docker', 'container', 'run', '--gpus', 'device=0,4', 'pinned-image'],
    ['docker', '--context', 'local', 'run', '--gpus', 'device=4', 'pinned-image'],
    ['docker', 'run', '--runtime', 'runc', '-e', 'NVIDIA_VISIBLE_DEVICES=void', 'cpu-image'],
    ['docker', 'run', '--runtime=nvidia', '-e', 'NVIDIA_VISIBLE_DEVICES=none', 'cpu-image'],
    ['docker', 'build', '--network', 'none', '.'],
    ['docker', 'network', 'create', '--internal', 'owned-network'],
    ['docker', 'rm', '-f', 'old-gpu2'],
    ['nvidia-smi', '-i', '2', '--query-gpu=memory.free'],
])
def test_explicit_allowed_devices_and_cpu_cleanup_need_no_gpu_or_docker(argv, monkeypatch):
    monkeypatch.setattr(policy.subprocess, 'run', lambda *_a, **_k: pytest.fail('A no-start policy check used Docker'))
    policy.guard_docker(argv)


@pytest.mark.parametrize('gpu', ['device=1', 'device=2', 'device=3', 'device=5', 'device=0,2',
                                 'all', '2', 'count=2', 'device=GPU-1234', 'device=0,0', 'device='])
def test_broad_unknown_and_excluded_device_launches_are_rejected_without_hardware(gpu, monkeypatch):
    monkeypatch.setattr(policy.subprocess, 'run', lambda *_a, **_k: pytest.fail('Rejected launch touched Docker'))
    with pytest.raises(GPUProfileError):
        policy.guard_docker(['docker', 'run', '--gpus', gpu, 'image'])


@pytest.mark.parametrize('argv', [
    ['docker', 'run', '--runtime=nvidia', 'image'],
    ['docker', 'create', '--runtime', 'nvidia', '-e', 'NVIDIA_VISIBLE_DEVICES=all', 'image'],
    ['docker', 'run', '--privileged', 'image'],
    ['docker', 'run', '--device', '/dev/nvidia2', 'image'],
    ['docker', 'run', '--device=/dev/nvidia0:/dev/nvidia0', 'image'],
])
def test_implicit_runtime_and_direct_device_bypasses_are_rejected(argv):
    with pytest.raises(GPUProfileError):
        policy.guard_docker(argv)


@pytest.mark.parametrize('device', [1, 2, 3, 5, True, 0.0, '0'])
def test_integer_physical_allowlist_rejection_points_to_current_controller(device):
    with pytest.raises(GPUProfileError, match='two_a100'):
        policy.require_device(device)


def test_historical_four_device_profile_is_an_explicit_fixture_choice(monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'legacy-four-a100')
    policy.guard_docker(['docker', 'run', '--gpus', 'device=1,2', 'historic-fixture'])
    with pytest.raises(GPUProfileError):
        policy.guard_docker(['docker', 'run', '--gpus', 'device=3', 'historic-fixture'])


def test_start_checks_every_rollback_assignment_before_the_caller_can_start_anything():
    cells = {'allowed': row(0), 'stopped-rollback': row(2)}; inspected = []
    def inspect(ident):
        inspected.append(ident); return cells[ident]
    with pytest.raises(GPUProfileError):
        policy.guard_docker(['docker', 'start', 'allowed', 'stopped-rollback'], inspect_container=inspect)
    assert inspected == ['allowed', 'stopped-rollback']


@pytest.mark.parametrize('args', [
    ['docker', 'start', 'media'], ['docker', 'container', 'start', '--attach', 'media'],
    ['docker', 'start', '--', 'media'],
])
def test_start_of_an_explicit_gpu4_container_is_cpu_testable(args):
    inspected = []
    policy.guard_docker(args, inspect_container=lambda ident: inspected.append(ident) or row(4))
    assert inspected == ['media']


@pytest.mark.parametrize('invalid', [
    {}, {'HostConfig': []},
    {'HostConfig': {'DeviceRequests': [{'Count': -1, 'DeviceIDs': []}]}},
    {'HostConfig': {'DeviceRequests': [{'Count': -1, 'DeviceIDs': ['0']}]}},
    {'HostConfig': {'DeviceRequests': [{'DeviceIDs': ['GPU-1234']}]}},
    {'HostConfig': {'Runtime': 'nvidia'}, 'Config': {'Env': ['NVIDIA_VISIBLE_DEVICES=all']}},
    {'HostConfig': {'Privileged': True}},
    {'HostConfig': {'Devices': [{'PathOnHost': '/dev/nvidia1'}]}},
])
def test_start_rejects_unverifiable_or_broad_historical_hardware(invalid):
    with pytest.raises(GPUProfileError):
        policy.guard_docker(['docker', 'start', 'candidate'], inspect_container=lambda _: invalid)


def test_cpu_only_container_start_is_still_available():
    policy.guard_docker(['docker', 'start', 'tokenizer'], inspect_container=lambda _: row())


def test_default_image_and_cache_maintenance_fail_before_files_or_device_queries(tmp_path, monkeypatch):
    from infra.gpu import image_runtime, qualify_cache
    state = tmp_path / 'no-runtime-mutations'
    monkeypatch.setattr(image_runtime, 'STATE', state)
    monkeypatch.setattr(image_runtime, 'command', lambda *_a, **_k: pytest.fail('Excluded image launch touched Docker'))
    monkeypatch.setattr(qualify_cache, 'assert_empty_device', lambda *_a: pytest.fail('Excluded cache launch queried hardware'))
    with pytest.raises(GPUProfileError):
        image_runtime.launch()
    with pytest.raises(GPUProfileError):
        qualify_cache.launch('vllm', 'cache-test', 'workspace', 18320, gpu=1)
    assert not state.exists()


@pytest.mark.parametrize('module_name', ['qualify_fp8_recovery', 'qualify_fp8_stacks'])
def test_old_gpu2_diagnostics_refuse_before_creating_an_output_directory(tmp_path, module_name):
    module = __import__('infra.gpu.' + module_name, fromlist=['main'])
    output = tmp_path / module_name
    with pytest.raises(GPUProfileError):
        module.main(['--run', '--output-directory', str(output)])
    assert not output.exists()


@pytest.mark.parametrize('module_name,function,argument_style', [
    ('infra.gpu.image_runtime', 'command', 'full'),
    ('infra.gpu.qualify_cache', 'run', 'full'),
    ('infra.gpu.qualify_fp8_recovery', 'command', 'full'),
    ('infra.gpu.qualify_video_sr', 'command', 'full'),
    ('infra.gpu.music120_runtime', 'command', 'full'),
    ('infra.gpu.video720_runtime', 'command', 'full'),
    ('infra.gpu.resident_hardening', 'docker', 'without-docker'),
    ('tests.verification.runtime_recovery.recover', 'docker', 'varargs'),
])
def test_real_control_wrappers_reject_gpu1_before_their_subprocess_call(module_name, function, argument_style, monkeypatch):
    module = __import__(module_name, fromlist=[function]); command = getattr(module, function)
    monkeypatch.setattr(module.subprocess, 'run', lambda *_a, **_k: pytest.fail('Disallowed launch reached subprocess'))
    args = ['run', '--gpus', 'device=1', 'historic-image']
    with pytest.raises(GPUProfileError):
        if argument_style == 'full': command(['docker', *args])
        elif argument_style == 'without-docker': command(args)
        else: command(*args)


def test_recovery_and_hardening_start_wrappers_inspect_disallowed_stopped_cells(monkeypatch):
    from infra.gpu import resident_hardening
    from tests.verification.runtime_recovery import recover
    monkeypatch.setattr(policy, '_inspect', lambda _: row(2))
    monkeypatch.setattr(policy.subprocess, 'run', lambda *_a, **_k: pytest.fail('Excluded rollback was started'))
    with pytest.raises(GPUProfileError): resident_hardening.docker(['start', 'owned-old-gpu2'])
    with pytest.raises(GPUProfileError): recover.docker('start', 'owned-old-gpu2')


def test_compose_examples_cannot_reenable_a_third_gpu_through_environment():
    for name in ['compose.vllm.yaml', 'compose.sglang.yaml']:
        source = (ROOT / 'infra/gpu' / name).read_text()
        assert "device_ids: ['0']" in source
        assert 'GPU_INDEX' not in source
