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
