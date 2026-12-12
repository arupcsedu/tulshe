"""CPU-only per-capability stopped installations; fake Docker and tiny files."""
from copy import deepcopy
import hashlib
import json
import os

import pytest

from infra.gpu import story_video as install, two_a100 as ctl
from infra.gpu.test_advanced_media import world, files_under

SOURCE = 'a' * 64
IMAGES = {'video-ltx25': 'sha256:' + 'b' * 64, 'video-wan22': 'sha256:' + 'c' * 64}
CAPABILITIES = tuple(IMAGES)


@pytest.fixture
def story_world(world, monkeypatch):
    monkeypatch.setattr(install, 'ROOT', world.root)
    monkeypatch.setattr(install.spec, 'source_digest', lambda: SOURCE)
    manifests, weights, readiness = {}, {}, {}
    for capability in CAPABILITIES:
        actual = install.spec.manifest(capability)
        root = world.cache / capability
        root.mkdir(parents=True)
        rows = []
        for row in actual['files']:
            data = ('Synthetic tiny fixture for ' + row['path']).encode()
            target = root / row['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            rows.append({'path': row['path'], 'sha256': hashlib.sha256(data).hexdigest(), 'size_bytes': len(data)})
        rows.sort(key=lambda value: value['path'])
        manifests[capability] = {**actual, 'checkpoint_digest': install.spec.digest(rows), 'files': rows}
        (root / 'snapshot-manifest.json').write_bytes(ctl.packed(manifests[capability]))
        weights[capability] = root
    monkeypatch.setattr(install.spec, 'manifest', lambda capability: deepcopy(manifests[capability]))
    for capability in CAPABILITIES:
        p = install.spec.profile(capability)
        ready = {'schema_version': 'story-video-image-readiness-v1', 'capability_id': capability,
            'image_id': IMAGES[capability], 'base_image_id': install.builder.BASE_IDS[capability],
            'source_digest': SOURCE, 'upstream_git': p['native_source_revision'],
            'checkpoint_digest': p['checkpoint_digest'], 'cpu_package_ready': True}
        path = world.root / ('.data/ready-' + p['engine'] + '.json')
        install.new_file(path, ctl.packed(ready) + b'\n')
        readiness[capability] = path
        world.docker.images['/images/' + IMAGES[capability] + '/json'] = {'Id': IMAGES[capability], 'Config': {
            'Entrypoint': [], 'Cmd': list(install.builder.CPU_COMMAND[capability]), 'WorkingDir': '/app',
            'Env': ['PATH=/usr/bin', 'CUDA_VERSION=13.0', 'NVARCH=x86_64',
                    'HF_TOKEN=synthetic-private-value', 'AWS_SECRET_ACCESS_KEY=synthetic-private-value',
                    'TULSHE_CELL_TOKEN_FILE=/run/old-cell.token'], 'Labels': {
                'com.tulshe.story.source_digest': SOURCE,
                'com.tulshe.story.base_image': ready['base_image_id'],
                'com.tulshe.story.capability_id': capability}}}
    template = next(row for row in world.docker.rows.values() if row['Name'] == '/' + ctl.CELLS['wan'].name)
    for source, destination in [('/approved-private-broker', '/broker'),
                                ('/approved-private-decode.json', '/run/decode-runtime.json')]:
        template['HostConfig']['Mounts'].append({'Type': 'bind', 'Source': source, 'Target': destination, 'ReadOnly': True})
        template['Mounts'].append({'Type': 'bind', 'Source': source, 'Destination': destination, 'RW': False})
    template['State'].update(Running=True, Pid=4242, StartedAt='synthetic-running-wan-before')
    applied = json.loads((ctl.STATE / 'applied.json').read_text())
    applied['cells']['wan']['fingerprint'] = ctl.fingerprint(template)
    ctl.private(ctl.STATE / 'applied.json', applied)
    original_create = world.docker.create
    def docker_create_with_image_defaults(name, body):
        # Model Docker's daemon-side merge, including the lost-create-ACK path.
        try:
            return original_create(name, body)
        finally:
            row = next((row for row in world.docker.rows.values() if row['Name'] == '/' + name), None)
            if row is not None:
                requested = list(body.get('Env') or [])
                keys = {item.split('=', 1)[0] for item in requested}
                image_env = world.docker.images['/images/' + body['Image'] + '/json']['Config'].get('Env') or []
                row['Config']['Env'] = requested + [item for item in image_env if item.split('=', 1)[0] not in keys]
    monkeypatch.setattr(world.docker, 'create', docker_create_with_image_defaults)
    world.story = lambda capability: install.Installer(world.docker, capability, weights[capability], readiness[capability])
    world.weights, world.readiness, world.manifests = weights, readiness, manifests
    return world


@pytest.mark.parametrize('capability', CAPABILITIES)
def test_plan_reads_exact_pins_and_keeps_all_files_and_running_cells_unchanged(story_world, capability):
    before = files_under(story_world.root)
    old = deepcopy(story_world.docker.rows)
    installer = story_world.story(capability)
    result = installer.plan()
    assert result['capability_id'] == capability and result['physical_gpu'] == 4
    assert result['model_starts'] == result['generation_calls'] == result['build_calls'] == 0
    assert files_under(story_world.root) == before and story_world.docker.rows == old
    assert not installer.directory.exists() and not story_world.docker.operations


def test_both_instances_stage_stopped_without_cross_instance_or_old_global_changes(story_world):
    from infra.gpu import ltx25
    old_directory = ltx25.DIRECTORY
    before = deepcopy(story_world.docker.rows)
    first = story_world.story('video-ltx25')
    second = story_world.story('video-wan22')
    first.stage()
    first_files = files_under(first.directory)
    first_row = story_world.docker.inspect(ctl.CELLS[first.key].name)
    second.stage()
    assert ltx25.DIRECTORY == old_directory and first.directory != second.directory
    assert files_under(first.directory) == first_files
    assert story_world.docker.inspect(ctl.CELLS[first.key].name) == first_row
    for ident, row in before.items():
        assert story_world.docker.rows[ident] == row
    assert len(story_world.docker.operations) == 2
    for installer in (first, second):
        row = story_world.docker.inspect(ctl.CELLS[installer.key].name)
        assert row['State']['Running'] is False and ctl.device_ids(row) == [4]
        assert row['Config']['Entrypoint'] == [install.builder.PYTHONS[installer.capability_id], '-m',
                                                'services.workers.media.native.story_video_server']
        env = dict(item.split('=', 1) for item in row['Config']['Env'])
        assert env['HF_TOKEN'] == env['AWS_SECRET_ACCESS_KEY'] == env['TULSHE_CELL_TOKEN_FILE'] == ''
        assert env['CUDA_VERSION'] == '13.0' and env['NVARCH'] == 'x86_64'
        assert env['TULSHE_STORY_TOKEN_FILE'] == '/run/service.token'
        assert env['TULSHE_STORY_PHYSICAL_DEVICE'] == env['NVIDIA_VISIBLE_DEVICES'] == '4'
        assert env['TULSHE_STORY_RESOURCE_POOL_ID'] == 'gpu-media' and env['CUDA_VISIBLE_DEVICES'] == '0'
        assert env['HF_HUB_OFFLINE'] == env['TRANSFORMERS_OFFLINE'] == '1'
        assert env['TULSHE_MEDIA_GPU_LOCK'] == '/shared/gpu4.lock'
        assert env['USER'] == env['LOGNAME'] == 'tulshe-story-video'
        mounts = {mount['Destination']: mount for mount in row['Mounts']}
        assert set(mounts) == {'/models', '/runtime', '/shared', '/run/service.token', '/run/profile.json',
                               '/broker', '/run/decode-runtime.json'}
        assert mounts['/models']['Source'] == str(story_world.weights[installer.capability_id])
        assert mounts['/models']['RW'] is False and mounts['/broker']['RW'] is False
        assert mounts['/broker']['Source'] == '/approved-private-broker'
        assert mounts['/shared']['Source'] == str(ctl.STATE / 'devices/4')
        assert not any('/credentials/' in mount['Source'] for mount in mounts.values())
        host = row['HostConfig']
        assert host['Memory'] == host['MemorySwap'] == 192 * 1024**3
        assert host['NanoCpus'] == 8 * 10**9 and host['PidsLimit'] == 512
        assert host['ShmSize'] == 4 * 1024**3 and host['Tmpfs'] == {'/tmp': 'rw,nosuid,size=2g'}
        assert not host['Privileged'] and not host['PortBindings'] and host['CapDrop'] == ['ALL']
        assert host['ReadonlyRootfs'] is True and host['RestartPolicy']['Name'] == 'no'
        config = json.loads((installer.directory / 'runtime.json').read_text())
        assert set(config['targets']) == {installer.p['target']}
        assert config['targets'][installer.p['target']]['enabled'] is False
        assert json.loads((installer.directory / 'profile.json').read_text()) == install.spec.launch_profile(installer.capability_id)
        token = (installer.directory / 'service.token').read_text().strip()
        journal = json.loads(installer.journal_path.read_text())
        assert token not in json.dumps(row) and token not in json.dumps(journal)
        assert journal['phase'] == 'published'
    rows = deepcopy(story_world.docker.rows)
    first.stage()
    second.stage()
    assert story_world.docker.rows == rows and len(story_world.docker.operations) == 2


def test_shared_aggregate_config_is_outside_both_installers_ownership(story_world):
    root = story_world.root / '.data/story-video'
    root.mkdir(mode=0o700)
    aggregate = root / 'runtime.json'
    original = b'{"operator-owned":"preserve exactly"}\n'
    install.new_file(aggregate, original)
    story_world.story('video-ltx25').stage()
    story_world.story('video-wan22').stage()
    assert aggregate.read_bytes() == original


def test_docker_default_append_reconciles_original_unpublished_intent_without_recreate(story_world, monkeypatch):
    capability = 'video-ltx25'
    image = story_world.docker.images['/images/' + IMAGES[capability] + '/json']['Config']
    image['Env'] = ['PATH=/usr/bin', 'CUDA_VERSION=13.0', 'NVARCH=x86_64']
    installer = story_world.story(capability)
    monkeypatch.setattr(installer, 'attest', lambda *args: (_ for _ in ()).throw(RuntimeError('Pre-fix env comparison')))
    with pytest.raises(RuntimeError): installer.stage()
    before = json.loads(installer.journal_path.read_text())
    assert before['records'] == {} and before['phase'] == 'prepared'
    requested = before['intents'][installer.key]['body']['Env']
    assert not any(item.startswith(('CUDA_VERSION=', 'NVARCH=')) for item in requested)
    row = story_world.docker.inspect(ctl.CELLS[installer.key].name)
    assert row['Config']['Env'] == requested + ['CUDA_VERSION=13.0', 'NVARCH=x86_64']
    token = (installer.directory / 'service.token').read_bytes()
    story_world.story(capability).stage()
    after = json.loads(installer.journal_path.read_text())
    assert after['intents'] == before['intents'] and after['phase'] == 'published'
    assert (installer.directory / 'service.token').read_bytes() == token
    assert len(story_world.docker.operations) == 1


@pytest.mark.parametrize('change', ['value', 'missing', 'order', 'extra'])
def test_inherited_defaults_must_match_the_complete_exact_effective_environment(story_world, change):
    capability = 'video-wan22'
    installer = story_world.story(capability)
    story_world.docker.failure = 'after'
    with pytest.raises(TimeoutError): installer.stage()
    story_world.docker.failure = None
    row = next(row for row in story_world.docker.rows.values() if row['Name'] == '/' + ctl.CELLS[installer.key].name)
    env = row['Config']['Env']
    assert env[-2:] == ['CUDA_VERSION=13.0', 'NVARCH=x86_64']
    if change == 'value': env[-1] = 'NVARCH=other'
    elif change == 'missing': env.pop()
    elif change == 'order': env[-2:] = reversed(env[-2:])
    else: env.append('EXTRA_UNREVIEWED=value')
    before = deepcopy(story_world.docker.rows)
    with pytest.raises(RuntimeError): story_world.story(capability).stage()
    assert story_world.docker.rows == before and len(story_world.docker.operations) == 1


@pytest.mark.parametrize('key', ['HF_TOKEN', 'AWS_SECRET_ACCESS_KEY', 'DB_PASSWORD', 'REGISTRY_PASSWD',
                               'PROVIDER_CREDENTIALS', 'AUTHORIZATION', 'API_KEY', 'PRIVATE_KEY'])
def test_secret_bearing_image_defaults_are_explicitly_blanked_before_docker_merge(story_world, key):
    capability = 'video-ltx25'
    image = story_world.docker.images['/images/' + IMAGES[capability] + '/json']['Config']
    image['Env'] = [item for item in image['Env'] if item.split('=', 1)[0] != key]
    image['Env'].append(key + '=synthetic-private-secret-must-not-inherit')
    installer = story_world.story(capability)
    installer.stage()
    body = json.loads(installer.journal_path.read_text())['intents'][installer.key]['body']
    assert dict(item.split('=', 1) for item in body['Env'])[key] == ''
    row = story_world.docker.inspect(ctl.CELLS[installer.key].name)
    assert dict(item.split('=', 1) for item in row['Config']['Env'])[key] == ''
    assert 'synthetic-private-secret-must-not-inherit' not in json.dumps(row)


@pytest.mark.parametrize('capability', CAPABILITIES)
@pytest.mark.parametrize('failure', ['before', 'after'])
def test_lost_create_ack_keeps_original_intent_token_and_one_owned_stopped_cell(story_world, capability, failure):
    installer = story_world.story(capability)
    story_world.docker.failure = failure
    with pytest.raises(TimeoutError):
        installer.stage()
    old_journal = json.loads(installer.journal_path.read_text())
    token = (installer.directory / 'service.token').read_bytes()
    story_world.docker.failure = None
    story_world.story(capability).stage()
    journal = json.loads(installer.journal_path.read_text())
    assert journal['intents'] == old_journal['intents'] and journal['phase'] == 'published'
    assert (installer.directory / 'service.token').read_bytes() == token
    assert len(story_world.docker.operations) == 1


@pytest.mark.parametrize('change', ['image', 'source-label', 'base-label', 'capability-label', 'entrypoint',
                                  'command', 'workdir', 'volume', 'duplicate-env', 'source-closure'])
def test_unreviewed_image_never_creates_or_writes_private_installation(story_world, monkeypatch, change):
    capability = 'video-ltx25'
    cfg = story_world.docker.images['/images/' + IMAGES[capability] + '/json']['Config']
    if change == 'image':
        story_world.docker.images['/images/' + IMAGES[capability] + '/json']['Id'] = 'sha256:' + 'f' * 64
    elif change in {'source-label', 'base-label', 'capability-label'}:
        field = {'source-label': 'source_digest', 'base-label': 'base_image', 'capability-label': 'capability_id'}[change]
        cfg['Labels']['com.tulshe.story.' + field] = 'unreviewed'
    elif change == 'entrypoint': cfg['Entrypoint'] = ['python3']
    elif change == 'command': cfg['Cmd'] = ['unreviewed']
    elif change == 'workdir': cfg['WorkingDir'] = '/tmp'
    elif change == 'volume': cfg['Volumes'] = {'/anonymous': {}}
    elif change == 'duplicate-env': cfg['Env'].append('PATH=duplicate')
    else: monkeypatch.setattr(install.spec, 'source_digest', lambda: 'f' * 64)
    installer = story_world.story(capability)
    with pytest.raises(RuntimeError): installer.stage()
    assert not installer.directory.exists() and not story_world.docker.operations


@pytest.mark.parametrize('change', [
    {'cpu_package_ready': False}, {'cpu_package_ready': 1}, {'upstream_git': 'f' * 40},
    {'checkpoint_digest': 'f' * 64}, {'source_digest': 'invalid'}, {'image_id': 'mutable:tag'},
    {'base_image_id': 'sha256:' + 'f' * 64}, {'capability_id': 'video-wan22'}, {'extra': 'unexpected'},
])
def test_readiness_cannot_substitute_other_capability_or_base(story_world, change):
    capability = 'video-ltx25'
    path = story_world.readiness[capability]
    path.write_bytes(ctl.packed({**json.loads(path.read_text()), **change}))
    with pytest.raises(RuntimeError): story_world.story(capability)
    assert not story_world.docker.operations


@pytest.mark.parametrize('change', ['corrupt', 'truncated', 'symlink', 'hardlink', 'manifest-extra'])
def test_exact_weights_are_checked_before_any_owned_cell_creation(story_world, change):
    capability = 'video-wan22'
    root = story_world.weights[capability]
    file = root / story_world.manifests[capability]['files'][0]['path']
    if change == 'corrupt': file.write_bytes(b'x' * file.stat().st_size)
    elif change == 'truncated': file.write_bytes(b'x')
    elif change == 'symlink':
        data = file.read_bytes()
        file.unlink()
        other = file.with_suffix('.other')
        other.write_bytes(data)
        file.symlink_to(other)
    elif change == 'hardlink': os.link(file, file.with_suffix('.duplicate'))
    else:
        path = root / 'snapshot-manifest.json'
        path.write_bytes(ctl.packed({**json.loads(path.read_text()), 'extra': 'unreviewed'}))
    installer = story_world.story(capability)
    with pytest.raises((RuntimeError, OSError)): installer.stage()
    assert not installer.directory.exists() and not story_world.docker.operations


@pytest.mark.parametrize('change', ['owner', 'running', 'image', 'env', 'mount', 'device', 'memory', 'command'])
def test_resume_never_adopts_replaced_changed_or_running_cell(story_world, change):
    capability = 'video-ltx25'
    installer = story_world.story(capability)
    story_world.docker.failure = 'after'
    with pytest.raises(TimeoutError): installer.stage()
    story_world.docker.failure = None
    row = next(row for row in story_world.docker.rows.values() if row['Name'] == '/' + ctl.CELLS[installer.key].name)
    if change == 'owner': row['Config']['Labels'][install.LABEL] = 'f' * 32
    elif change == 'running': row['State']['Running'] = True
    elif change == 'image': row['Image'] = 'sha256:' + 'f' * 64
    elif change == 'env': row['Config']['Env'].append('UNREVIEWED=1')
    elif change == 'mount': row['Mounts'][0]['Source'] = '/foreign'
    elif change == 'device': row['HostConfig']['DeviceRequests'][0]['DeviceIDs'] = ['0']
    elif change == 'memory': row['HostConfig']['Memory'] += 1
    else: row['Config']['Cmd'].append('--unreviewed')
    before = deepcopy(story_world.docker.rows)
    with pytest.raises(RuntimeError): story_world.story(capability).stage()
    assert story_world.docker.rows == before and len(story_world.docker.operations) == 1


@pytest.mark.parametrize('interrupted', ['layout', 'applied'])
def test_only_known_publication_prefix_can_resume_without_second_create(story_world, monkeypatch, interrupted):
    capability = 'video-wan22'
    installer = story_world.story(capability)
    original = ctl.private
    fired = []
    def stop_once(path, value):
        target = ctl.LAYOUT if interrupted == 'layout' else ctl.STATE / 'applied.json'
        if path == target and not fired:
            fired.append(True)
            raise OSError('Synthetic publication interruption')
        return original(path, value)
    monkeypatch.setattr(ctl, 'private', stop_once)
    with pytest.raises(OSError): installer.stage()
    assert json.loads(installer.journal_path.read_text())['phase'] == 'publication_prepared'
    monkeypatch.setattr(ctl, 'private', original)
    story_world.story(capability).stage()
    assert json.loads(installer.journal_path.read_text())['phase'] == 'published'
    assert len(story_world.docker.operations) == 1


def test_external_publication_change_is_preserved_and_never_replanned(story_world, monkeypatch):
    capability = 'video-ltx25'
    installer = story_world.story(capability)
    original = ctl.private
    fired = []
    def stop_once(path, value):
        if path == ctl.LAYOUT and not fired:
            fired.append(True)
            raise OSError('Synthetic publication interruption')
        return original(path, value)
    monkeypatch.setattr(ctl, 'private', stop_once)
    with pytest.raises(OSError): installer.stage()
    monkeypatch.setattr(ctl, 'private', original)
    frozen = deepcopy(json.loads(installer.journal_path.read_text())['publication'])
    layout = json.loads(ctl.LAYOUT.read_text())
    layout['external-owner-change'] = 'preserve'
    original(ctl.LAYOUT, layout)
    layout_bytes, applied_bytes = ctl.LAYOUT.read_bytes(), (ctl.STATE / 'applied.json').read_bytes()
    with pytest.raises(RuntimeError): story_world.story(capability).stage()
    assert ctl.LAYOUT.read_bytes() == layout_bytes
    assert (ctl.STATE / 'applied.json').read_bytes() == applied_bytes
    assert json.loads(installer.journal_path.read_text())['publication'] == frozen
    assert len(story_world.docker.operations) == 1


@pytest.mark.parametrize('change', ['token', 'profile', 'runtime', 'unknown', 'readiness'])
def test_foreign_private_state_is_never_overwritten(story_world, change):
    capability = 'video-ltx25'
    installer = story_world.story(capability)
    installer.stage()
    if change == 'token': (installer.directory / 'service.token').write_bytes(b'foreign-private-token-must-be-preserved')
    elif change == 'profile':
        path = installer.directory / 'profile.json'
        path.write_bytes(ctl.packed({**json.loads(path.read_text()), 'enabled': False}))
    elif change == 'runtime':
        path = installer.directory / 'runtime.json'
        value = json.loads(path.read_text())
        value['targets'][installer.p['target']]['enabled'] = True
        path.write_bytes(ctl.packed(value))
    elif change == 'unknown': (installer.directory / 'foreign').write_bytes(b'preserve')
    else: story_world.readiness[capability].write_bytes(install.private_read(story_world.readiness[capability]) + b'\n')
    files = files_under(story_world.root)
    rows = deepcopy(story_world.docker.rows)
    with pytest.raises(RuntimeError): installer.stage()
    assert files_under(story_world.root) == files and story_world.docker.rows == rows
