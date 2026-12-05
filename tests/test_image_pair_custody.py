"""CPU-only pair custody contracts and owned subprocess shutdown proofs."""
import ast
from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from services.workers.image import pair_custody as custody
from services.workers.image import pair_server as server
from services.workers.image.validation import ImageError


def available(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: return False
        fcntl.flock(fd, fcntl.LOCK_UN); return True
    finally: os.close(fd)


@pytest.fixture
def device(tmp_path):
    folder = tmp_path / 'device'; folder.mkdir(mode=0o700)
    value = custody.DeviceCustody(folder / 'gpu0.lock')
    return value, folder / 'gpu0.lock.poison'


@pytest.mark.parametrize('phase', ['model-preload', 'model-load', 'inference'])
def test_marker_is_durable_before_yield_and_removed_only_after_sync_holding_real_lock(device, phase):
    value, marker = device; events = []
    def sync():
        assert marker.is_file() and not available(value.path)
        events.append('synthetic-cpu-sync')
    with value.serial(cancelled=lambda: False, synchronize=sync, attempt_id='fixture', phase=phase):
        data = json.loads(marker.read_bytes())
        assert data['phase'] == phase and data['error_class'] == 'PairCudaDrainUnconfirmed' and data['owner_process']['pid'] == os.getpid()
        assert data['attempt_sha256'] == hashlib.sha256(b'fixture').hexdigest()
        assert marker.stat().st_nlink == 1 and stat.S_IMODE(marker.stat().st_mode) == 0o600
        assert not available(value.path) and not value.safe_to_exit()
        events.append('cpu-only-work')
    assert events == ['cpu-only-work', 'synthetic-cpu-sync']
    assert not marker.exists() and available(value.path) and value.safe_to_exit()


@pytest.mark.parametrize('kind', ['regular', 'symlink', 'directory'])
def test_foreign_fence_is_preserved_without_yield_or_sync(device, tmp_path, kind):
    value, marker = device; calls = []
    if kind == 'regular': marker.write_bytes(b'foreign-private-fence'); marker.chmod(0o600)
    elif kind == 'directory': marker.mkdir(mode=0o700)
    else:
        target = tmp_path / 'foreign'; target.write_bytes(b'foreign-private-fence'); marker.symlink_to(target)
    before = marker.lstat()
    with pytest.raises(ImageError):
        with value.serial(cancelled=lambda: False, synchronize=lambda: calls.append('sync')):
            calls.append('work')
    after = marker.lstat()
    assert (before.st_dev, before.st_ino, before.st_mode) == (after.st_dev, after.st_ino, after.st_mode)
    assert not calls


@pytest.mark.parametrize('stage', ['file', 'directory'])
def test_initial_fsync_failure_cannot_yield_any_cuda_work(device, monkeypatch, stage):
    value, marker = device; real = custody.os.fsync; calls = []
    def failed(fd):
        directory = stat.S_ISDIR(os.fstat(fd).st_mode)
        if directory == (stage == 'directory'): raise OSError('Explicit CPU fixture fsync failure')
        return real(fd)
    monkeypatch.setattr(custody.os, 'fsync', failed)
    with pytest.raises(OSError):
        with value.serial(cancelled=lambda: False, synchronize=lambda: calls.append('sync')):
            calls.append('work')
    assert not calls and marker.exists() and available(value.path)


def test_sync_failure_leaves_exact_durable_fence_and_primary_model_error(device):
    value, marker = device
    original = ImageError('ORIGINAL_CPU_FIXTURE_FAILURE', 'Explicit CPU model error')
    def fail(): raise OSError('Explicit CPU sync failure')
    with pytest.raises(ImageError) as caught:
        with value.serial(cancelled=lambda: False, synchronize=fail):
            original_bytes = marker.read_bytes()
            raise original
    assert caught.value is original and caught.value.code == 'ORIGINAL_CPU_FIXTURE_FAILURE'
    assert any('PAIR_CUDA_CUSTODY_CLEANUP_FAILED' in note for note in caught.value.__notes__)
    assert marker.read_bytes() == original_bytes and available(value.path) and not value.ready()
    assert value.safe_to_exit()  # durable poison, not a CUDA-drained claim


def test_cleanup_directory_fsync_failure_recreates_unknown_fence_before_unlock(device, monkeypatch):
    value, marker = device; real = custody.os.fsync; failed = [False]
    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode) and not marker.exists() and not failed[0]:
            assert not available(value.path)
            failed[0] = True
            raise OSError('Explicit owned CPU post-unlink directory fsync failure')
        return real(fd)
    monkeypatch.setattr(custody.os, 'fsync', fsync)
    with pytest.raises(ImageError):
        with value.serial(cancelled=lambda: False, synchronize=lambda: None): pass
    assert failed[0] and marker.is_file() and json.loads(marker.read_bytes())['phase'] == 'cleanup-unknown'
    assert available(value.path) and value.safe_to_exit() and not value.ready()


@pytest.mark.parametrize('change', ['bytes', 'mode', 'symlink', 'inode', 'hardlink'])
def test_changed_marker_is_not_removed_or_adopted_after_sync(device, tmp_path, change):
    value, marker = device
    with pytest.raises(ImageError):
        with value.serial(cancelled=lambda: False, synchronize=lambda: None):
            if change == 'bytes': marker.write_bytes(b'foreign bytes')
            elif change == 'mode': marker.chmod(0o640)
            elif change == 'hardlink': os.link(marker, tmp_path / 'marker-alias')
            else:
                marker.rename(tmp_path / 'original-owned-marker')
                if change == 'symlink': marker.symlink_to(tmp_path / 'original-owned-marker')
                else: marker.write_bytes(b'foreign replacement'); marker.chmod(0o600)
            observed = marker.lstat()
    assert (marker.lstat().st_dev, marker.lstat().st_ino, marker.lstat().st_mode) == (observed.st_dev, observed.st_ino, observed.st_mode)
    assert not value.safe_to_exit() and not value.ready() and value.retained


@pytest.mark.parametrize('change', ['directory-rename', 'directory-mode', 'lock-rename', 'lock-mode'])
def test_directory_and_lock_detachment_cannot_grant_normal_owner_release(device, tmp_path, change):
    value, marker = device
    with pytest.raises(ImageError):
        with value.serial(cancelled=lambda: False, synchronize=lambda: None):
            if change == 'directory-rename':
                value.parent.rename(tmp_path / 'detached-device'); value.parent.mkdir(mode=0o700)
            elif change == 'directory-mode': value.parent.chmod(0o750)
            elif change == 'lock-rename':
                value.path.rename(tmp_path / 'detached-lock'); value.path.write_bytes(b''); value.path.chmod(0o600)
            else: value.path.chmod(0o640)
    assert value.retained and not value.safe_to_exit() and not value.ready()


def wait_file(path, process, timeout=8):
    until = time.monotonic() + timeout
    while not path.exists():
        assert process.poll() is None, 'Owned CPU child exited before its durable observation'
        assert time.monotonic() < until, 'Owned CPU fixture observation deadline'
        time.sleep(.01)
    return json.loads(path.read_bytes())


@pytest.mark.parametrize('mode', ['cooperative', 'blocked', 'failed-persistence', 'killed'])
def test_owned_cpu_subprocess_shutdown_and_orphan_proof(tmp_path, mode):
    root = tmp_path / mode; root.mkdir(mode=0o700)
    child = Path(__file__).with_name('pair_shutdown_child.py')
    command = [sys.executable, str(child), '--root', str(root), '--mode', mode]
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void'}
    with (root / 'private-stdout.log').open('xb') as stdout, (root / 'private-stderr.log').open('xb') as stderr:
        process = subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1], env=env,
                                   stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
        try:
            observed = wait_file(root / 'entered.json', process)
            assert observed['cpu_only'] and observed['cuda_started'] is False and observed['daemon'] is False
            marker = root / 'device/gpu0.lock.poison'; mutex = root / 'device/gpu0.lock'; owner = root / 'store/.owner.lock'
            assert not available(owner)
            if mode == 'killed':
                before = marker.read_bytes(); record = json.loads(before)
                assert record['owner_process']['pid'] == process.pid and not available(mutex)
                state_file = next((root / 'store').glob('*/state.json')); original = state_file.read_bytes()
                process.kill(); assert process.wait(timeout=5) < 0
                assert available(mutex) and available(owner) and marker.read_bytes() == before
                next_custody = custody.DeviceCustody(mutex)
                assert not next_custody.ready()
                with pytest.raises(ImageError): server.Store(root / 'store', SimpleNamespace(pair_custody=next_custody))
                assert state_file.read_bytes() == original and json.loads(original)['state'] == 'processing'
                calls = []
                with pytest.raises(ImageError):
                    with next_custody.serial(cancelled=lambda: False, synchronize=lambda: calls.append('sync')):
                        calls.append('replay')
                assert not calls and marker.read_bytes() == before
                return
            (root / 'begin-shutdown').touch(mode=0o600)
            wait_file(root / 'shutdown-started.json', process)
            if mode != 'cooperative':
                time.sleep(3.25)
                assert process.poll() is None and not (root / 'finished.json').exists() and not available(owner)
                assert not (root / 'synthetic-cpu-sync.json').exists()
                if mode == 'blocked': assert marker.is_file() and not available(mutex)
                else: assert not marker.exists()
                (root / 'release').touch(mode=0o600)
            assert process.wait(timeout=8) == 0
            result = json.loads((root / 'finished.json').read_bytes())
            assert result['cpu_only'] and not result['cuda_synchronization_claim'] and result['owner_closed']
            assert result['active'] == result['tracked_threads'] == 0 and result['cancel_delivered']
            assert available(owner) and not marker.exists()
            assert result['synthetic_cpu_sync'] is (mode != 'failed-persistence')
        finally:
            if process.poll() is None:
                process.kill(); process.wait(timeout=5)


def test_late_prevalidated_post_cannot_create_state_or_worker_after_close(tmp_path, monkeypatch):
    app = server.create_app(SimpleNamespace(), tmp_path / 'store', 'cpu-private-token-' + 'x' * 40)
    store = app.state.store; validated, release = threading.Event(), threading.Event(); errors = []
    def validate(_body, _workspace):
        validated.set(); assert release.wait(3); return 'a' * 64
    monkeypatch.setattr(store, 'validate', validate)
    body = {'request_id': 'late-cpu-original', 'job_id': 'late-cpu-original', 'workspace_id': 'cpu-workspace'}
    def submit():
        try: store.submit(body, body['workspace_id'])
        except ImageError as error: errors.append(error.code)
    thread = threading.Thread(target=submit); thread.start(); assert validated.wait(3)
    store.shutdown(grace_seconds=.01); server.close_owned(app.state.owner, store=store)
    release.set(); thread.join(3)
    assert errors == ['PAIR_WORKER_CLOSING'] and not thread.is_alive()
    assert not store.folder(body['request_id']).exists() and not store.workers and not store.active
    assert app.state.owner.closed


def test_real_pipeline_loader_has_no_stub_monkeypatch_or_cuda_before_custody():
    source = Path(server.__file__).with_name('pair_loader.py').read_text(); module = ast.parse(source)
    assert 'load_pair_generator' in source and 'authenticated_snapshot(model_path)' in source
    assert 'local_files_only=True' in source and 'use_safetensors=True' in source and "with torch.device('cpu')" in source
    assert source.index('authenticated_snapshot(model_path)', source.index('def load_pair_generator')) < source.index('from_pretrained(path')
    assert source.index('with custody.serial') < source.index('import torch', source.index('def load_pair_generator')) < source.index('from_pretrained(path')
    assert source.index('pipeline=pipeline, torch_module=torch') < source.rindex('with custody.serial') < source.index('pipeline.to(device)')
    assert 'torch.cuda.synchronize(device)' in source and 'pair.verify_pipeline(pipeline)' in source
    assert not any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Attribute) and target.attr in {'gpu_serial', 'device_fenced', 'from_pretrained'} for target in node.targets) for node in ast.walk(module))


@pytest.mark.parametrize('change', ['valid', 'wrong-model', 'wrong-revision', 'gated', 'wrong-manifest-digest', 'wrong-file', 'symlink', 'traversal', 'duplicate'])
def test_preload_authenticates_snapshot_and_each_cpu_file_before_import(tmp_path, monkeypatch, change):
    from services.workers.image import pair_loader as loader
    path = tmp_path / 'model'; path.mkdir(mode=0o700)
    weight = path / 'weights.safetensors'; weight.write_bytes(b'Explicit CPU integrity vector, no model weights')
    rows = [{'file': weight.name, 'sha256': hashlib.sha256(weight.read_bytes()).hexdigest()}]
    if change == 'duplicate': rows += rows
    if change == 'traversal': rows[0]['file'] = '../outside'
    checksum = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    model = {'model_id': 'cpu-fixture', 'revision': 'cpu-fixture-revision', 'checkpoint_digest': checksum}
    monkeypatch.setitem(loader.MODELS, loader.pair.BASE_CAPABILITY, model)
    value = {'model_id': model['model_id'], 'upstream_revision': model['revision'], 'checkpoint_digest': checksum, 'gated': False, 'files': rows}
    if change == 'wrong-model': value['model_id'] = 'other'
    if change == 'wrong-revision': value['upstream_revision'] = 'other'
    if change == 'gated': value['gated'] = True
    if change == 'wrong-manifest-digest': value['checkpoint_digest'] = '0' * 64
    if change == 'wrong-file': weight.write_bytes(b'Changed CPU bytes')
    if change == 'symlink':
        weight.rename(path / 'original'); weight.symlink_to(path / 'original')
    (path / 'tulshe-snapshot.json').write_text(json.dumps(value))
    if change == 'valid': assert loader.authenticated_snapshot(path) == (path, value)
    else:
        with pytest.raises(ImageError): loader.authenticated_snapshot(path)
    assert 'torch' not in sys.modules and 'diffusers' not in sys.modules


def test_store_keeps_primary_model_error_and_cannot_publish_after_sync_failure(tmp_path, monkeypatch):
    device = tmp_path / 'device'; device.mkdir(mode=0o700)
    physical = custody.DeviceCustody(device / 'gpu0.lock')
    refs = ({'asset_id': 'cpu-source-A', 'mime_type': 'image/png', 'sha256': 'a' * 64},
            {'asset_id': 'cpu-source-B', 'mime_type': 'image/png', 'sha256': 'b' * 64})
    monkeypatch.setattr(server.Store, 'validate', lambda *_: 'a' * 64)
    monkeypatch.setattr(server.pair, 'decode_payload', lambda *_: (b'CPU A', b'CPU B'))
    monkeypatch.setattr(server.pair, 'validate_refs', lambda *_: refs)
    calls = []
    def failed_sync(): raise OSError('Explicit CPU fixture synchronization failure')
    def model(_generator, _prompt, _parameters, output, **_kwargs):
        with physical.serial(cancelled=lambda: False, synchronize=failed_sync):
            calls.append('cpu-only-model')
            output.write_bytes(b'CPU-only output must never be published')
            raise ImageError('ORIGINAL_MODEL_FAILURE', 'Explicit CPU-only model failure')
    monkeypatch.setattr(server.pair, 'generate_pair', model)
    app = server.create_app(SimpleNamespace(pair_custody=physical), tmp_path / 'store', 'private-cpu-token-' + 'x' * 40)
    body = {'request_id': 'original-cpu-failure', 'job_id': 'original-cpu-failure', 'workspace_id': 'cpu-workspace',
            'prompt': 'CPU fixture only', 'parameters': {}, 'conditioning_refs': {'references': refs}, 'references_base64': []}
    app.state.store.submit(body, body['workspace_id'])
    for thread in list(app.state.store.workers.values()):
        thread.join(timeout=3)
        assert not thread.is_alive()
    app.state.store.shutdown(grace_seconds=.1)
    state = app.state.store.scoped(body['request_id'], body['workspace_id'])
    assert calls == ['cpu-only-model'] and state['state'] == 'failed' and state['error']['code'] == 'ORIGINAL_MODEL_FAILURE'
    assert not (app.state.store.folder(body['request_id']) / 'image.png').exists()
    assert not list(app.state.store.folder(body['request_id']).glob('pair-reference-*'))
    assert (device / 'gpu0.lock.poison').exists() and physical.safe_to_exit() and not physical.ready()
    server.close_owned(app.state.owner, store=app.state.store, custody=physical)
    assert app.state.owner.closed


def test_faulted_custody_blocks_health_and_late_validated_new_admission(tmp_path, monkeypatch):
    device = tmp_path / 'device'; device.mkdir(mode=0o700)
    physical = custody.DeviceCustody(device / 'gpu0.lock')
    app = server.create_app(SimpleNamespace(pair_custody=physical), tmp_path / 'store', 'private-cpu-token-' + 'x' * 40)
    monkeypatch.setattr(app.state.store, 'validate', lambda *_: 'a' * 64)
    physical.faulted = True
    with pytest.raises(ImageError) as status: app.state.store.health()
    assert status.value.code == 'GPU_DEVICE_FENCED'
    body = {'request_id': 'late-faulted-cpu', 'job_id': 'late-faulted-cpu', 'workspace_id': 'cpu-workspace'}
    with pytest.raises(ImageError) as submit: app.state.store.submit(body, body['workspace_id'])
    assert submit.value.code == 'GPU_DEVICE_FENCED'
    assert not app.state.store.folder(body['request_id']).exists() and not app.state.store.workers
    server.close_owned(app.state.owner, store=app.state.store, custody=physical)


def legacy_cpu_health(marker):
    from services.workers.image.registry import MODELS
    model = MODELS[server.pair.BASE_CAPABILITY]
    return {'ready': not marker.exists(), 'device_fenced': marker.exists(),
            'capability_id': server.pair.BASE_CAPABILITY, 'model_id': model['model_id'],
            'release_id': model['release_id'], 'upstream_revision': model['revision'],
            'checkpoint_digest': model['checkpoint_digest'], 'runtime_image_digest': 'sha256:' + 'c' * 64,
            'runtime_versions': {'fixture': 'CPU-only'}}


def test_valid_owned_busy_health_and_original_status_do_not_readmit_cuda(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    device = tmp_path / 'device'; device.mkdir(mode=0o700)
    physical = custody.DeviceCustody(device / 'gpu0.lock'); marker = device / 'gpu0.lock.poison'
    monkeypatch.setattr(server.pair, 'verify_pipeline', lambda *_: None)
    refs = ({'asset_id': 'cpu-source-A', 'mime_type': 'image/png', 'sha256': 'a' * 64},
            {'asset_id': 'cpu-source-B', 'mime_type': 'image/png', 'sha256': 'b' * 64})
    monkeypatch.setattr(server.pair, 'decode_payload', lambda *_: (b'CPU A', b'CPU B'))
    monkeypatch.setattr(server.pair, 'validate_refs', lambda *_: refs)
    entered, release = threading.Event(), threading.Event(); calls = []
    def cpu_model(_generator, _prompt, _parameters, _output, *, cancelled, attempt_id, **_kwargs):
        with physical.serial(cancelled=cancelled, synchronize=lambda: None, attempt_id=attempt_id):
            calls.append('CPU-only original invocation'); entered.set(); assert release.wait(5)
            raise InterruptedError('Explicit CPU-only fixture return')
    monkeypatch.setattr(server.pair, 'generate_pair', cpu_model)
    generator = SimpleNamespace(pair_custody=physical, pipeline=object(), health=lambda: legacy_cpu_health(marker))
    token = 'private-cpu-token-' + 'x' * 40
    app = server.create_app(generator, tmp_path / 'store', token)
    headers = {'Authorization': 'Bearer ' + token, 'X-Workspace-ID': 'cpu-workspace'}
    with TestClient(app) as http:
        profile = http.get('/healthz', headers=headers).json()
        assert profile['ready'] and profile['busy'] is False and profile['device_custody'] == 'idle'
        body = {'schema_version': '1.0.0', 'request_id': 'busy-original', 'job_id': 'busy-original',
                'workspace_id': 'cpu-workspace', 'capability_id': server.pair.CAPABILITY,
                **{key: profile[key] for key in server.PINS}, 'prompt': 'CPU-only queue contract',
                'parameters': {'width': 256, 'height': 256, 'num_inference_steps': 4, 'seed': 42},
                'conditioning_refs': {'references': refs}, 'references_base64': ['inert', 'inert']}
        try:
            assert http.post('/v1/images/generate', json=body, headers=headers).status_code == 202
            assert entered.wait(3)
            active = http.get('/healthz', headers=headers)
            assert active.status_code == 200 and active.json()['ready'] is True and active.json()['busy'] is True
            assert active.json()['device_custody'] == 'owned-active' and not physical.ready()
            duplicate = http.post('/v1/images/generate', json=body, headers=headers)
            assert duplicate.status_code == 202 and duplicate.json()['request_id'] == body['request_id']
            assert duplicate.json()['state'] == 'processing' and len(calls) == 1
            other = {**body, 'request_id': 'other-original', 'job_id': 'other-original'}
            refused = http.post('/v1/images/generate', json=other, headers=headers)
            assert refused.status_code == 429 and refused.json()['error']['code'] == 'IMAGE_WORKER_BUSY'
            assert not app.state.store.folder(other['request_id']).exists() and len(calls) == 1
        finally:
            release.set()
    assert not marker.exists() and app.state.owner.closed


@pytest.mark.parametrize('case', ['orphan', 'closing', 'sync-fault', 'foreign-active', 'changed-during-health', 'unrelated-unready', 'wrong-ready', 'wrong-model', 'idle-changed-during-health'])
def test_operational_health_never_adopts_unknown_or_other_unready_conditions(tmp_path, monkeypatch, case):
    from fastapi.testclient import TestClient
    device = tmp_path / 'device'; device.mkdir(mode=0o700)
    physical = custody.DeviceCustody(device / 'gpu0.lock'); marker = device / 'gpu0.lock.poison'
    monkeypatch.setattr(server.pair, 'verify_pipeline', lambda *_: None)
    generator = SimpleNamespace(pair_custody=physical, pipeline=object(), health=lambda: legacy_cpu_health(marker))
    token = 'private-cpu-token-' + 'x' * 40
    app = server.create_app(generator, tmp_path / 'store', token)
    headers = {'Authorization': 'Bearer ' + token, 'X-Workspace-ID': 'cpu-workspace'}
    http = TestClient(app)  # No lifespan worker exists in these explicit CPU observer fixtures.
    try:
        if case == 'orphan':
            marker.write_bytes(b'foreign orphan fence'); marker.chmod(0o600)
            before = marker.read_bytes()
            assert http.get('/healthz', headers=headers).status_code == 503
            assert marker.read_bytes() == before
        elif case == 'closing':
            app.state.store.close_admission()
            assert http.get('/healthz', headers=headers).status_code == 503
        elif case == 'idle-changed-during-health':
            def changed_idle():
                value = legacy_cpu_health(marker)
                marker.write_bytes(b'foreign fence after idle health read'); marker.chmod(0o600)
                return value
            generator.health = changed_idle
            assert http.get('/healthz', headers=headers).status_code == 503 and marker.exists()
        elif case == 'sync-fault':
            def bad_sync(): raise OSError('Explicit CPU sync fault')
            with pytest.raises(ImageError):
                with physical.serial(cancelled=lambda: False, synchronize=bad_sync): pass
            assert marker.is_file() and http.get('/healthz', headers=headers).status_code == 503
        else:
            expected_cleanup = pytest.raises(ImageError) if case in {'foreign-active', 'changed-during-health'} else nullcontext()
            with expected_cleanup:
                with physical.serial(cancelled=lambda: False, synchronize=lambda: None):
                    if case == 'foreign-active': marker.write_bytes(b'foreign changed active fence')
                    elif case == 'changed-during-health':
                        def changed():
                            value = legacy_cpu_health(marker)
                            marker.write_bytes(b'foreign replacement during the legacy health read')
                            return value
                        generator.health = changed
                    elif case == 'wrong-ready':
                        generator.health = lambda: {**legacy_cpu_health(marker), 'ready': True}
                    elif case == 'wrong-model':
                        generator.health = lambda: {**legacy_cpu_health(marker), 'model_id': 'unreviewed-cpu-fixture'}
                    else:
                        generator.health = lambda: {**legacy_cpu_health(marker), 'device_fenced': False}
                    response = http.get('/healthz', headers=headers)
                    assert response.status_code == 503 and response.json()['error']['code'] == 'GPU_DEVICE_FENCED'
            assert not physical.ready()
    finally:
        http.close()
        if physical.safe_to_exit(): server.close_owned(app.state.owner, store=app.state.store, custody=physical)
        # Unknown private fixture descriptors/fences remain, just like production
        # custody. These are CPU-only files and never canonical GPU locks.
