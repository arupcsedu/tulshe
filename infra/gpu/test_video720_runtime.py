"""CPU-only controller safety checks; Docker/model/GPU calls are fake."""
from contextlib import nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import video720_runtime as runtime

UUID = 'GPU-65be4c86-ba09-d1e9-808c-982249492645'
IMAGE = 'sha256:' + 'a' * 64


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / 'project'; root.mkdir()
    state = root / '.data/video720-runtime'; state.mkdir(parents=True)
    lock = root / '.data/media-gpu4/gpu4.lock'; lock.parent.mkdir(); lock.touch()
    (root / '.data/runtime-env.json').write_text('{}')
    source = root / 'services/example.py'; source.parent.mkdir(); source.write_text('original = True\n')
    p = SimpleNamespace(SOURCE_FILES=['services/example.py'], source_digest=lambda: 'b' * 64,
        MODEL='base-model', REVISION='c' * 40, BASE_CHECKPOINT='d' * 64,
        SR_MODEL='sr-model', SR_REVISION='e' * 40, SR_CHECKPOINT='f' * 64,
        CHECKPOINT='1' * 64, RELEASE='release720', CAPABILITY='video720', EXECUTION_SECONDS=900,
        COMPONENT_PINS={'base': 'pinned', 'sr': 'pinned'}, ROUTE='native-kandinsky-video-720')
    inv = {name: {'id': name, 'image': 'pinned', 'configuration_sha256': 'same'} for name in runtime.CANONICAL}
    monkeypatch.setattr(runtime, 'ROOT', root); monkeypatch.setattr(runtime, 'STATE', state)
    monkeypatch.setattr(runtime, 'DEVICE_LOCK', lock); monkeypatch.setattr(runtime, 'profile', lambda: p)
    monkeypatch.setattr(runtime, 'maintenance', nullcontext); monkeypatch.setattr(runtime, 'idle', lambda: None)
    monkeypatch.setattr(runtime, 'inventory', lambda: deepcopy(inv))
    monkeypatch.setattr(runtime, 'snapshots', lambda: (Path('/immutable/base'), Path('/immutable/sr')))
    receipt = {'source_sha256': runtime.source_files(), 'adapter_digest': p.source_digest(),
               'canonical_cells': inv, 'cpu_import': {'cpu_import_ready': True,
               'adapter_digest': p.source_digest(), 'model_loads': 0, 'gpu_calls': 0}, 'image_digest': IMAGE}
    runtime.private(state / 'build.json', receipt)
    return root, state, lock, p, receipt


def forbid(*_args, **_kwargs):
    pytest.fail('Rejected CPU preflight reached Docker or GPU command')


def test_unconfirmed_start_fails_before_any_state_access(monkeypatch):
    monkeypatch.setattr(runtime, 'idle', forbid)
    with pytest.raises(ValueError, match='maintenance'): runtime.start(maintenance_confirmed=False)


@pytest.mark.parametrize('reason', ['busy', 'poison', 'stale-source', 'stale-inventory', 'existing-cell', 'low-headroom'])
def test_rejected_start_does_not_mutate_docker_or_clear_fence(world, monkeypatch, reason):
    root, state, lock, p, receipt = world
    monkeypatch.setattr(runtime, 'command', forbid)
    monkeypatch.setattr(runtime, 'inspect', lambda _name: {'Id': 'existing'} if reason == 'existing-cell' else None)
    monkeypatch.setattr(runtime, 'free_mib', lambda: 33 * 1024)
    if reason == 'busy': monkeypatch.setattr(runtime, 'idle', lambda: (_ for _ in ()).throw(ValueError('busy')))
    elif reason == 'poison': Path(str(lock) + '.poison').write_text('retain-fault')
    elif reason == 'stale-source': (root / p.SOURCE_FILES[0]).write_text('changed = True\n')
    elif reason == 'stale-inventory': receipt['canonical_cells'] = {}; runtime.private(state / 'build.json', receipt)
    with pytest.raises(ValueError): runtime.start(maintenance_confirmed=True)
    if reason == 'poison': assert Path(str(lock) + '.poison').read_text() == 'retain-fault'


@pytest.mark.parametrize('name', ['/absolute.py', '../outside.py', 'services/symlink.py'])
def test_source_context_cannot_copy_outside_or_symlink(world, monkeypatch, name):
    root, _state, _lock, p, _receipt = world
    if name.endswith('symlink.py'): (root / name).symlink_to(root / 'services/example.py')
    p.SOURCE_FILES = [name]
    with pytest.raises(ValueError, match='regular'): runtime.source_files()


def test_source_only_build_is_cpu_offline_and_readable_under_restrictive_umask(world, monkeypatch):
    root, state, _lock, p, _receipt = world
    calls = []
    def command(args, *, timeout=30):
        calls.append(args)
        if args[:2] == ['docker', 'build']:
            assert '--network' in args and args[args.index('--network') + 1] == 'none' and '--pull=false' in args
            assert (state / 'source/services/example.py').stat().st_mode & 0o777 == 0o644
            assert (state / 'source/services').stat().st_mode & 0o777 == 0o755
            return SimpleNamespace(stdout='', stderr='')
        if args[:3] == ['docker', 'image', 'inspect']: return SimpleNamespace(stdout=IMAGE + '\n')
        assert args[:3] == ['docker', 'run', '--rm']
        assert '--gpus' not in args and args[args.index('--runtime') + 1] == 'runc'
        assert args[args.index('--network') + 1] == 'none' and 'NVIDIA_VISIBLE_DEVICES=void' in args
        return SimpleNamespace(stdout=json.dumps({'cpu_import_ready': True, 'adapter_digest': p.source_digest(), 'model_loads': 0, 'gpu_calls': 0}))
    monkeypatch.setattr(runtime, 'command', command)
    old_mask = os.umask(0o077)
    try: result = runtime.build()
    finally: os.umask(old_mask)
    assert result['source_only'] and result['public_enabled'] is False
    assert result['resident_model_loads'] == result['model_generation_calls'] == 0 and len(calls) == 3


def test_launch_has_exact_gpu4_scoped_mounts_and_no_public_flag_or_port(world):
    _root, _state, _lock, _p, _receipt = world
    args = runtime.launch_args(IMAGE, Path('/immutable/base'), Path('/immutable/sr'), Path('/private/token'), UUID)
    assert args[args.index('--gpus') + 1] == 'device=4'
    assert '--publish' not in args and '-p' not in args and '--privileged' not in args
    assert 'TULSHE_VIDEO_720_GPU_UUID=' + UUID in args
    assert 'PYTORCH_ALLOC_CONF=expandable_segments:True' in args and 'TORCHINDUCTOR_AUTOTUNE_IN_SUBPROC=0' in args
    assert not any(arg.startswith('TULSHE_VIDEO_720_ENABLED=') for arg in args)
    mounts = [args[index + 1] for index, value in enumerate(args) if value == '--mount']
    assert len(mounts) == 6 and sum(value.endswith(',readonly') for value in mounts) == 4
    assert 'services.workers.media.native.video720_server' in args


def row(world):
    root, state, lock, p, _receipt = world; cache = Path('/raid/arup/.cache/tulshe-models')
    return {'Id': '2' * 64, 'Name': '/' + runtime.NAME, 'Image': IMAGE,
        'Config': {'User': f'{os.getuid()}:{os.getgid()}', 'Labels': {runtime.LABEL: 'true'}, 'Env': ['PYTORCH_ALLOC_CONF=expandable_segments:True']},
        'HostConfig': {'NetworkMode': runtime.NETWORK, 'ReadonlyRootfs': True, 'Privileged': False,
            'PortBindings': {}, 'Devices': [], 'DeviceRequests': [{'DeviceIDs': ['4']}],
            'CapDrop': ['ALL'], 'SecurityOpt': ['no-new-privileges']},
        'Mounts': [{'Type': 'bind', 'Source': str(source), 'Destination': target, 'RW': writable} for source, target, writable in [
            (cache / 'Kandinsky-6.0-Lite-distill-5s-Diffusers' / p.REVISION, '/models/base', False),
            (cache / 'Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers' / p.SR_REVISION, '/models/sr', False),
            (state / 'cell', '/runtime', True), (lock.parent, '/shared', True),
            (root / '.data/conditioned-runtime/broker', '/broker', False), (state / 'service.token', '/run/cell.token', False)]]}


@pytest.mark.parametrize('mutation', ['image', 'name', 'gpu3', 'state-root', 'model-writable', 'published-port', 'root-user', 'allocator', 'extra-mount'])
def test_cleanup_attestation_never_claims_foreign_or_unsafe_cells(world, mutation):
    value = row(world); assert runtime.attest(value, IMAGE)
    if mutation == 'image': value['Image'] = 'sha256:' + '0' * 64
    elif mutation == 'name': value['Name'] = '/some-other-cell'
    elif mutation == 'gpu3': value['HostConfig']['DeviceRequests'][0]['DeviceIDs'] = ['3']
    elif mutation == 'state-root': value['Mounts'][2]['Source'] = '/another/state'
    elif mutation == 'model-writable': value['Mounts'][0]['RW'] = True
    elif mutation == 'published-port': value['HostConfig']['PortBindings'] = {'18112/tcp': [{'HostPort': '18112'}]}
    elif mutation == 'root-user': value['Config']['User'] = '0:0'
    elif mutation == 'allocator': value['Config']['Env'] = ['PYTORCH_ALLOC_CONF=backend:cudaMallocAsync']
    else: value['Mounts'].append({'Type': 'bind', 'Source': '/tmp', 'Destination': '/extra', 'RW': True})
    assert runtime.attest(value, IMAGE) is False


@pytest.mark.parametrize('outcome', ['ready', 'lost-run-ack', 'resident-models', 'not-created'])
def test_start_publishes_only_empty_model_health_and_cleans_only_its_failed_candidate(world, monkeypatch, outcome):
    root, state, _lock, p, _receipt = world
    broker = root / '.data/conditioned-runtime/broker'; broker.mkdir(parents=True)
    (broker / 'token').write_text('synthetic-decoder-token')
    monkeypatch.setattr(Path, 'is_socket', lambda path: path == broker / 'broker.sock')
    cell = {'value': None}; calls = []; network = {'Id': '3' * 64, 'Name': runtime.NETWORK,
        'Internal': True, 'Labels': {runtime.LABEL: 'true'}, 'Containers': {}}
    monkeypatch.setattr(runtime, 'free_mib', lambda: 35 * 1024)
    monkeypatch.setattr(runtime, 'inspect', lambda _name: deepcopy(cell['value']))
    monkeypatch.setattr(runtime, 'proxy', lambda _row: calls.append('proxy'))
    monkeypatch.setattr(runtime, 'stop_proxy', lambda: calls.append('proxy-stop'))
    def subprocess_run(args, **_kwargs):
        assert args[:3] == ['docker', 'network', 'inspect']
        return SimpleNamespace(returncode=0 if args[-1] == network['Id'] else 1, stdout=json.dumps([network]), stderr='network not found')
    monkeypatch.setattr(runtime.subprocess, 'run', subprocess_run)
    def command(args, *, timeout=30):
        calls.append(args)
        if args[0] == 'nvidia-smi': return SimpleNamespace(stdout=UUID)
        if args[:3] == ['docker', 'network', 'create']: return SimpleNamespace(stdout=network['Id'])
        if args[:3] == ['docker', 'network', 'inspect']: return SimpleNamespace(stdout=json.dumps([network]))
        if args[:3] == ['docker', 'run', '-d']:
            if outcome == 'not-created': raise TimeoutError('Synthetic Docker failure before creation')
            cell['value'] = row(world); cell['value']['State'] = {'Running': True}
            if outcome == 'lost-run-ack': raise TimeoutError('Synthetic lost acknowledgment')
            return SimpleNamespace(stdout=cell['value']['Id'])
        if args[:3] == ['docker', 'rm', '-f']:
            assert args[-1] == cell['value']['Id']; cell['value'] = None; return SimpleNamespace(stdout='')
        if args[:3] == ['docker', 'network', 'rm']:
            assert args[-1] == network['Id']; return SimpleNamespace(stdout='')
        raise AssertionError(args)
    monkeypatch.setattr(runtime, 'command', command)
    health = {**runtime.expected_health(IMAGE), 'ready': True, 'capability_id': p.CAPABILITY,
        'component_pins': p.COMPONENT_PINS, 'sr_model_id': p.SR_MODEL, 'sr_revision': p.SR_REVISION,
        'sr_checkpoint_digest': p.SR_CHECKPOINT, 'models_loaded': outcome == 'resident-models',
        'resident_model_loads': 0, 'qualified': False, 'native_720_generation': False}
    class Client:
        def __init__(self, **kwargs): assert kwargs['trust_env'] is False and kwargs['follow_redirects'] is False
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url):
            assert url == 'http://127.0.0.1:18112/healthz'
            return SimpleNamespace(status_code=200, json=lambda: health)
    monkeypatch.setattr(runtime.httpx, 'Client', Client)
    if outcome == 'ready':
        result = runtime.start(maintenance_confirmed=True)
        assert result['existing_eleven_unchanged'] and result['resident_model_loads'] == 0
        assert (state / 'runtime.json').is_file() and cell['value'] is not None
    else:
        with pytest.raises((TimeoutError, ValueError)): runtime.start(maintenance_confirmed=True)
        assert cell['value'] is None and 'proxy-stop' in calls
        assert not (state / 'runtime.json').exists()
        failed = json.loads((state / 'startup-failure.json').read_text())
        assert failed['owned_cell_absent'] is True
        assert any(isinstance(call, list) and call[:3] == ['docker', 'network', 'rm'] for call in calls)
    assert sum(isinstance(call, list) and call[:3] == ['docker', 'run', '-d'] for call in calls) == 1
