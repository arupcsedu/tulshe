"""CPU-only integrity guards for the private SR qualification packet."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from infra.gpu import qualify_video_sr as host
from infra.gpu import qualify_video_sr_worker as worker


def request():
    return host.new_request('a' * 16, 'GPU-65be4c86-ba09-d1e9-808c-982249492645')


@pytest.mark.parametrize('value', ['GPU-65be4c86-ba09-d1e9-808c-982249492645', '65be4c86-ba09-d1e9-808c-982249492645'])
def test_torch_uuid_prefix_variants_preserve_exact_physical_identity(value):
    assert worker.physical_uuid(SimpleNamespace(uuid=value)) == 'GPU-65be4c86-ba09-d1e9-808c-982249492645'


@pytest.mark.parametrize('change', [
    {'maximum_torch_bytes': 29 * 1024 ** 3},
    {'minimum_live_free_bytes': 1024 ** 3},
    {'maximum_seconds': 901},
    {'sr_steps': 4},
    {'base_width': 1280, 'base_height': 720},
    {'frames': 145},
    {'seed': True},
    {'worker_sha256': '0' * 64},
    {'experiment_profile': 'original-or-unapproved'},
    {'allocator_conf': 'backend:cudaMallocAsync'},
    {'cuda_graphs': True},
    {'unreviewed_parameter': True},
])
def test_fixed_qualification_rejects_relaxed_limits_or_changed_source(change):
    value = request(); value.update(change)
    with pytest.raises(RuntimeError):
        worker.validate_request(value)


def test_cpu_launch_exposes_no_gpu_network_project_or_keys(tmp_path):
    args = host.cpu_launch(tmp_path, 'tulshe-video-sr-cpu-' + 'a' * 16)
    assert '--gpus' not in args and args[args.index('--runtime') + 1] == 'runc'
    assert args[args.index('--network') + 1] == 'none' and worker.IMAGE in args
    assert args[args.index('--memory') + 1] == '96g' and args[args.index('--cpus') + 1] == '8'
    mounts = [args[i + 1] for i, item in enumerate(args) if item == '--mount']
    assert len(mounts) == 5 and sum('readonly' in item for item in mounts) == 4
    assert not any('/workspace' in item or 'token' in item or 'keys' in item or 'docker.sock' in item for item in mounts)
    assert args[-2:] == ['--phase', 'cpu']
    assert 'PYTORCH_ALLOC_CONF=expandable_segments:True' in args


def test_snapshot_rejects_escape_or_symlink_before_component_load(tmp_path):
    folder = tmp_path / 'snapshot'; folder.mkdir()
    outside = tmp_path / 'outside'; outside.write_bytes(b'not model weights')
    for name in ['../outside', 'link']:
        if name == 'link':
            (folder / name).symlink_to(outside)
        rows = [{'path': name, 'size_bytes': outside.stat().st_size, 'sha256': hashlib.sha256(outside.read_bytes()).hexdigest()}]
        digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        (folder / 'snapshot-manifest.json').write_text(json.dumps(
            {'model_id': 'synthetic', 'upstream_revision': 'synthetic', 'checkpoint_digest': digest, 'files': rows}))
        with pytest.raises(RuntimeError, match='CHECKPOINT_FILE'):
            worker.snapshot(folder, 'synthetic', 'synthetic', digest)


@pytest.mark.parametrize('problem', ['missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs'])
def test_sr_component_cannot_silently_load_random_or_mismatched_weights(monkeypatch, problem):
    module = SimpleNamespace()
    class Component:
        @staticmethod
        def from_pretrained(*_a, **_kw):
            return object(), {problem: ['synthetic_incompatible_tensor']}
    for name in ['Kandinsky6SRTransformer3DModel', 'Kandinsky6SRVAE', 'Kandinsky6SRLatentUpscalerBank']:
        setattr(module, name, Component)
    module.Kandinsky6SRPipeline = object; module.PiflowScheduler = object
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(bfloat16='bfloat16'))
    monkeypatch.setitem(sys.modules, 'diffusers', module)
    with pytest.raises(worker.CompatibilityError) as error:
        worker.load_sr(Path('/nonexistent-but-stubbed'))
    assert error.value.details['counts'][problem] == 1
    assert error.value.details['samples'][problem] == ['synthetic_incompatible_tensor']


def test_host_hashes_tensor_bytes_even_when_manifest_size_is_unchanged(tmp_path):
    data = tmp_path / 'weights.safetensors'; data.write_bytes(b'AAAA')
    rows = [{'path': data.name, 'size_bytes': 4, 'sha256': hashlib.sha256(data.read_bytes()).hexdigest()}]
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    (tmp_path / 'snapshot-manifest.json').write_text(json.dumps(
        {'model_id': 'synthetic', 'upstream_revision': 'synthetic', 'checkpoint_digest': digest, 'files': rows}))
    data.write_bytes(b'BBBB')
    with pytest.raises(RuntimeError, match='CHECKPOINT_BYTES_CHANGED'):
        host.verify_snapshot(tmp_path, 'synthetic', 'synthetic', digest)


def test_effective_allocator_gate_rejects_silent_unsupported_setting(monkeypatch):
    monkeypatch.setattr(worker, 'allocator_configuration', lambda *_args: {'backend': 'native'})
    for settings in ({}, {'expandable_segments': False}, {'expandable_segments': 'True'}):
        monkeypatch.setattr(worker, 'allocator_diagnostics', lambda *_args: {
            'backend': 'native', 'cuda_graphs': False, 'allocator_settings': settings})
        with pytest.raises(RuntimeError, match='EXPANDABLE_ALLOCATOR_NOT_EFFECTIVE'):
            worker.require_effective_allocator(object())


def test_failure_allocator_diagnostics_capture_stats_without_addresses_or_tensor_work(monkeypatch):
    cuda = SimpleNamespace(is_initialized=lambda: True,
        memory_stats=lambda: {'allocated_bytes.all.current': 17, 'reserved_bytes.all.current': 27,
                             'inactive_split_bytes.all.current': 10, 'num_ooms': 1,
                             'private_or_unrelated_key': 123},
        memory=SimpleNamespace(get_allocator_backend=lambda: 'native', _snapshot=lambda: {
            'allocator_settings': {'expandable_segments': True, 'PYTORCH_CUDA_ALLOC_CONF': 'expandable_segments:True'},
            'segments': [{'address': 'never export', 'is_expandable': True}]}))
    torch = SimpleNamespace(cuda=cuda, _inductor=SimpleNamespace(config=SimpleNamespace(triton=SimpleNamespace(cudagraphs=False))))
    value = worker.allocator_diagnostics(torch)
    assert value['statistics'] == {'allocated_bytes.all.current': 17, 'reserved_bytes.all.current': 27,
                                   'inactive_split_bytes.all.current': 10, 'num_ooms': 1}
    assert value['expandable_segment_count'] == value['segment_count'] == 1
    assert value['allocator_settings']['expandable_segments'] is True
    assert 'address' not in json.dumps(value) and 'private_or_unrelated_key' not in json.dumps(value)


def test_allocator_diagnostics_never_initialize_cuda_on_cpu_or_mask_primary_failure():
    cuda = SimpleNamespace(is_initialized=lambda: False)
    assert worker.allocator_diagnostics(SimpleNamespace(cuda=cuda))['cuda_initialized'] is False
    cuda.is_initialized = lambda: True
    value = worker.allocator_diagnostics(SimpleNamespace(cuda=cuda))
    assert value['diagnostic_error_class'] == 'AttributeError'


def test_followup_lineage_refuses_changed_original_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr(host, 'ORIGINAL_DIRECTORY', tmp_path)
    for name in host.ORIGINAL_HASHES:
        (tmp_path / name).write_text('synthetic changed original')
    with pytest.raises(RuntimeError, match='ORIGINAL_EXPERIMENT_CHANGED'):
        host.source_lineage(tmp_path)


@pytest.mark.parametrize('change', [
    {'backend': 'cudaMallocAsync'}, {'environment': ''}, {'cuda_graphs': 0},
    {'cuda_graphs': True}, {'effective_settings': {}},
    {'effective_settings': {'expandable_segments': 'True'}},
])
def test_host_never_promotes_missing_or_wrong_effective_allocator_evidence(change):
    value = {'environment': 'expandable_segments:True', 'backend': 'native', 'cuda_graphs': False,
             'effective_settings': {'expandable_segments': True}}
    value.update(change)
    assert not host.allocator_receipt_valid({'allocator_configuration': value}, effective=True)
