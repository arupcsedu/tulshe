"""Fake-Docker stopped-cell staging tests; never contacts a Docker socket."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat

import pytest

from infra.gpu import maya as stage
from services.workers.media.native import maya


IMAGE = 'sha256:' + 'a' * 64  # Synthetic local-image identity, not qualification.


@pytest.fixture
def template(tmp_path, monkeypatch):
    root = tmp_path / 'owned'
    root.mkdir(mode=0o700)
    monkeypatch.setattr(stage, 'DIRECTORY', root)
    token = root / 'token'
    token.write_text('test-token-not-used-with-real-services-1234567890')
    token.chmod(0o600)
    row = {'Id': 'b' * 64, 'Image': 'sha256:' + 'c' * 64,
           'Config': {'User': f'{os.getuid()}:{os.getgid()}', 'Env': [
               'TULSHE_VIDEO_720_GPU_UUID=GPU-12345678-1234-1234-1234-123456789abc',
               'TULSHE_CELL_TOKEN_FILE=/run/cell.token'], 'Labels': {}, 'Cmd': ['old'],
               'Entrypoint': ['/usr/bin/python'], 'WorkingDir': '/opt/tulshe'},
           'Mounts': [{'Destination': '/broker', 'Source': str(root / 'broker'), 'RW': False},
                      {'Destination': '/run/cell.token', 'Source': str(token), 'RW': False}],
           'HostConfig': {'NetworkMode': 'tulshe-private', 'ReadonlyRootfs': True,
                          'CapDrop': ['ALL'], 'PortBindings': {}, 'Privileged': False,
                          'Mounts': [{'Type': 'bind', 'Target': '/shared', 'Source': 'old'}]},
           'NetworkSettings': {'Networks': {'tulshe-private': {}}}}
    return row


def image_metadata():
    return {'Id': IMAGE, 'Config': {'Env': ['PATH=/opt/conda/bin:/usr/bin', 'NVIDIA_VISIBLE_DEVICES=all'],
        'Labels': {'com.tulshe.maya.source_digest': maya.source_digest(),
                   'com.tulshe.maya.packages_image': maya.PACKAGE_IMAGE,
                   'com.tulshe.maya.wheel_manifest_sha256': maya.WHEEL_SHA256}}}


def test_new_body_keeps_image_interpreter_labels_isolation_and_physical4(template, tmp_path):
    roots = {name: tmp_path / name for name in ('model', 'mimi', 'code')}
    image = image_metadata()
    body, token, approval = stage.cell_body(template, IMAGE, image, roots, 'd' * 32)
    assert body['Image'] == IMAGE
    assert body['Entrypoint'] == ['python']
    assert body['Cmd'] == ['-m', 'services.workers.media.native.maya_server', '--root', '/runtime/attempts', '--port', '18117']
    assert all(body['Labels'][k] == v for k, v in image['Config']['Labels'].items())
    assert body['Labels'][stage.LABEL] == 'd' * 32
    env = dict(item.split('=', 1) for item in body['Env'])
    assert env['PATH'].startswith('/opt/conda/bin')
    assert env['NVIDIA_VISIBLE_DEVICES'] == '4' and env['CUDA_VISIBLE_DEVICES'] == '0'
    assert env['TULSHE_MEDIA_GPU_LOCK'] == '/shared/gpu4.lock'
    assert env['HF_HUB_OFFLINE'] == env['TRANSFORMERS_OFFLINE'] == '1'
    assert env['MAYA3_BACKBONE_FROM_CONFIG'] == '1'
    assert env['OMP_NUM_THREADS'] == env['OPENBLAS_NUM_THREADS'] == '1'
    host = body['HostConfig']
    assert host['DeviceRequests'][0]['DeviceIDs'] == ['4']
    assert host['ReadonlyRootfs'] is True and host['Privileged'] is False and 'ALL' in host['CapDrop']
    assert host['Memory'] == host['MemorySwap'] == 64 * 1024**3 and host['PidsLimit'] == 512
    assert not host['PortBindings'] and host['RestartPolicy']['Name'] == 'no' and not host['AutoRemove']
    mounts = {m['Target']: m for m in host['Mounts']}
    assert set(mounts) == {'/runtime', '/shared', '/broker', '/run/cell.token', '/run/maya-assets.json',
                           '/models/model', '/models/mimi', '/models/code'}
    assert all(mounts['/models/' + name]['ReadOnly'] for name in roots)
    assert mounts['/broker']['ReadOnly'] and mounts['/run/cell.token']['ReadOnly']
    assert not mounts['/runtime']['ReadOnly'] and not mounts['/shared']['ReadOnly']
    cfg = stage.configuration(IMAGE, token, approval, maya.WHEEL_SHA256)
    assert cfg['enabled'] is False and cfg['base_url'] == 'http://127.0.0.1:18117'


@pytest.mark.parametrize('mutation', ['broker_rw', 'token_rw', 'root_user', 'uuid_missing'])
def test_unsafe_template_refused_before_staging(template, tmp_path, mutation):
    row = deepcopy(template)
    if mutation == 'broker_rw':
        row['Mounts'][0]['RW'] = True
    elif mutation == 'token_rw':
        row['Mounts'][1]['RW'] = True
    elif mutation == 'root_user':
        row['Config']['User'] = '0:0'
    else:
        row['Config']['Env'] = [item for item in row['Config']['Env'] if not item.startswith('TULSHE_VIDEO_720_GPU_UUID=')]
    with pytest.raises(RuntimeError):
        stage.cell_body(row, IMAGE, image_metadata(), {k: tmp_path / k for k in ('model', 'mimi', 'code')}, 'd' * 32)


class ReadOnlyFakeDocker:
    def __init__(self, metadata=None):
        self.metadata = image_metadata() if metadata is None else metadata
        self.calls = []

    def call(self, method, path):
        self.calls.append((method, path))
        assert method == 'GET' and path == '/images/' + IMAGE + '/json'
        return self.metadata

    def create(self, *_):
        pytest.fail('An invalid source/image approval must not create a container')


@pytest.fixture
def missing_profile(monkeypatch):
    monkeypatch.setattr(stage.ctl, 'exclusive', nullcontext)
    monkeypatch.setattr(stage, 'plan', lambda _: {'already_installed': False})


@pytest.mark.parametrize('image,wheel', [(None, maya.WHEEL_SHA256), ('latest', maya.WHEEL_SHA256),
    ('sha256:' + '0' * 64, maya.WHEEL_SHA256), (IMAGE, 'f' * 64)])
def test_unknown_runtime_or_wheel_has_zero_docker_calls(missing_profile, image, wheel):
    docker = ReadOnlyFakeDocker()
    with pytest.raises(RuntimeError, match='immutable runtime'):
        stage.stage(docker, image, {}, wheel)
    assert docker.calls == []


@pytest.mark.parametrize('label', ['com.tulshe.maya.source_digest', 'com.tulshe.maya.packages_image',
                                   'com.tulshe.maya.wheel_manifest_sha256'])
def test_relabelled_image_rejected_before_snapshot_or_creation(missing_profile, label, monkeypatch):
    metadata = image_metadata()
    metadata['Config']['Labels'][label] = 'unapproved'
    docker = ReadOnlyFakeDocker(metadata)
    monkeypatch.setattr(maya, 'verify_assets', lambda *_: pytest.fail('Do not read assets after image refusal'))
    with pytest.raises(RuntimeError, match='closed-source local runtime'):
        stage.stage(docker, IMAGE, {}, maya.WHEEL_SHA256)
    assert len(docker.calls) == 1


def test_already_attested_installed_profile_is_not_upgraded(monkeypatch):
    monkeypatch.setattr(stage.ctl, 'exclusive', nullcontext)
    expected = {'already_installed': True, 'generation_calls': 0, 'model_starts': 0}
    monkeypatch.setattr(stage, 'plan', lambda _: expected)
    docker = ReadOnlyFakeDocker()
    assert stage.stage(docker, 'unapproved-does-not-upgrade', {}, 'unapproved') is expected
    assert docker.calls == []


@pytest.mark.parametrize('seconds', [None, 0, 600, 899, 901, True, '900'])
def test_temporal_rejects_unreviewed_maya_budget(seconds):
    from services.worker_control.temporal_worker import execution_options
    payload = {'route': maya.ROUTE, 'capability_id': maya.CAPABILITY, 'mode': 'speech',
               'environment_profile': 'gpu-staging', 'limits': {'max_execution_seconds': seconds}}
    with pytest.raises(ValueError):
        execution_options(payload)


def test_temporal_carries_exact_900_seconds_and_never_retries_native():
    from services.worker_control.temporal_worker import execution_options
    payload = {'route': maya.ROUTE, 'capability_id': maya.CAPABILITY, 'mode': 'speech',
               'environment_profile': 'gpu-staging', 'limits': {'max_execution_seconds': 900}}
    assert execution_options(payload) == (900, True)
    for field in ('capability_id', 'mode', 'environment_profile'):
        altered = {**payload, field: 'other'}
        with pytest.raises(ValueError):
            execution_options(altered)


def test_closed_context_is_new_exact_source_only_without_model_or_docker(tmp_path):
    destination = tmp_path / 'source-context'
    result = stage.source_context(destination)
    assert result['source_digest'] == maya.source_digest()
    actual = {str(path.relative_to(destination)) for path in destination.rglob('*') if path.is_file()}
    assert actual == set(maya.SOURCE_FILES)
    assert all(not path.stat().st_mode & 0o077 for path in destination.rglob('*'))
    assert result['packages_image_digest'] == maya.PACKAGE_IMAGE
    assert result['model_starts'] == result['generation_calls'] == 0
    with pytest.raises(RuntimeError):
        stage.source_context(destination)


def test_image_public_code_is_nonroot_readable_while_host_context_stays_private(tmp_path):
    """Execute the actual Dockerfile permission instruction on a fake COPY tree."""
    context = tmp_path / 'private-context'
    stage.source_context(context)
    image_root = tmp_path / 'image' / 'opt' / 'tulshe'
    image_root.mkdir(parents=True, mode=0o700)
    shutil.copytree(context / 'services', image_root / 'services')
    shutil.copytree(context / 'infra', image_root / 'infra')
    before = {str(p.relative_to(image_root)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in image_root.rglob('*') if p.is_file()}
    dockerfile = (maya.ROOT / 'services/workers/media/native/Dockerfile.maya').read_text()
    instructions = [json.loads(line[4:]) for line in dockerfile.splitlines() if line.startswith('RUN [')]
    permission_step, = [argv for argv in instructions if argv[:2] == ['python', '-c'] and '.chmod(' in argv[2]]
    script = permission_step[2]
    assert script.count("'/opt/tulshe'") == 1
    script = script.replace("'/opt/tulshe'", repr(str(image_root)), 1)
    exec(compile(script, 'Dockerfile.maya-public-code-permissions', 'exec'), {})
    assert stat.S_IMODE(image_root.stat().st_mode) == 0o755
    for path in image_root.rglob('*'):
        assert stat.S_IMODE(path.stat().st_mode) == (0o755 if path.is_dir() else 0o644)
    after = {str(p.relative_to(image_root)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in image_root.rglob('*') if p.is_file()}
    assert before == after
    assert all(not path.stat().st_mode & 0o077 for path in context.rglob('*'))
    assert not context.stat().st_mode & 0o077
