"""Pure CPU installer transactions; all Docker, models and build tools are fake."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import advanced_media as media
from infra.gpu import two_a100 as ctl


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class FakeDocker:
    def __init__(self, rows):
        self.rows = deepcopy(rows)
        self.operations = []
        self.counter = 0
        self.failure = None
        self.before_create = lambda *_: None
        self.images = {}

    def inspect(self, ident):
        return deepcopy(self.rows.get(ident) or next(
            (row for row in self.rows.values() if row['Name'] == '/' + ident), None))

    def network(self, name):
        return {'Name': name, 'Internal': True, 'Id': digest(name)}

    def call(self, method, path, **kwargs):
        if method == 'GET' and path.startswith('/images/'):
            return deepcopy(self.images[path])
        assert method == 'GET' and path == '/containers/json'
        assert kwargs.get('params', {}).get('all') in ('true', True, 1)
        return [{'Id': ident} for ident in self.rows]

    def create(self, name, body):
        self.before_create(name, body)
        assert self.inspect(name) is None
        self.counter += 1
        ident = digest('created:' + str(self.counter))
        if self.failure == 'before':
            raise TimeoutError('synthetic create failure before acknowledgment')
        host = deepcopy(body['HostConfig'])
        mounts = [{'Type': m['Type'], 'Source': m['Source'], 'Destination': m['Target'],
                   'RW': not m.get('ReadOnly', False)} for m in host.get('Mounts') or []]
        for bind in host.get('Binds') or []:
            source, target, *mode = bind.split(':')
            mounts.append({'Type': 'bind', 'Source': source, 'Destination': target,
                           'RW': not mode or mode[0] != 'ro'})
        config = {key: deepcopy(value) for key, value in body.items()
                  if key not in {'HostConfig', 'NetworkingConfig'}}
        self.rows[ident] = {'Id': ident, 'Image': body['Image'], 'Name': '/' + name,
            'Config': config, 'HostConfig': host, 'Mounts': mounts,
            'State': {'Running': False, 'Status': 'created', 'Pid': 0,
                      'StartedAt': '0001-01-01T00:00:00Z'}, 'RestartCount': 0,
            'NetworkSettings': {'Networks': {host['NetworkMode']: {'IPAddress': ''}}}}
        self.operations.append(('create', name, deepcopy(body), ident))
        if self.failure == 'after':
            raise TimeoutError('synthetic lost create acknowledgment')
        return ident

    def start(self, *_): pytest.fail('Installer started a container')
    def stop(self, *_): pytest.fail('Installer stopped a container')
    def remove(self, *_): pytest.fail('Installer removed a container')
    def rename(self, *_): pytest.fail('Installer renamed a container')


def files_under(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / 'project'; root.mkdir()
    state = root / '.data/two-a100'
    layout = root / 'infra/gpu/two-a100.json'; layout.parent.mkdir(parents=True)
    definition = json.loads(ctl.LAYOUT.read_text())
    definition['groups'] = {str(device): [key for key, cell in ctl.BASE_CELLS.items()
                                        if cell.device == device] for device in (0, 4)}
    layout.write_text(json.dumps(definition))
    monkeypatch.setattr(media, 'ROOT', root)
    monkeypatch.setattr(media, 'INSTALL_DIR', root / '.data/advanced-media')
    monkeypatch.setattr(ctl, 'ROOT', root)
    monkeypatch.setattr(ctl, 'STATE', state)
    monkeypatch.setattr(ctl, 'LAYOUT', layout)
    def forbidden(*_args, **_kwargs): pytest.fail('CPU fixture reached a host process')
    monkeypatch.setattr(media.subprocess, 'run', forbidden)
    monkeypatch.setattr(media.subprocess, 'check_output', forbidden)
    rows = {}; records = {}
    for key, cell in ctl.BASE_CELLS.items():
        private = root / '.data/unit' / key; private.mkdir(parents=True)
        token = private / 'service.token'; token.write_text('synthetic-service-token-0123456789012345')
        token.chmod(0o600)
        mounts = [{'Type': 'bind', 'Source': str(private / 'runtime'), 'Target': '/runtime', 'ReadOnly': False},
                  {'Type': 'bind', 'Source': str(state / 'devices' / str(cell.device)), 'Target': '/shared', 'ReadOnly': False},
                  {'Type': 'bind', 'Source': '/immutable-models/' + key, 'Target': '/models', 'ReadOnly': True},
                  {'Type': 'bind', 'Source': str(token), 'Target': '/run/cell.token', 'ReadOnly': True}]
        if key == 'video720':
            mounts[2]['Target'] = '/models/base'
            mounts.append({'Type': 'bind', 'Source': '/immutable-models/sr', 'Target': '/models/sr', 'ReadOnly': True})
            mounts.append({'Type': 'bind', 'Source': '/private-decode-broker', 'Target': '/broker', 'ReadOnly': True})
        ident = digest('base:' + key); image = 'sha256:' + digest('image:' + key)
        original = digest('original:' + key)
        config = {'Image': image, 'User': f'{os.getuid()}:{os.getgid()}', 'Env': ['HF_HUB_OFFLINE=1',
                  'TULSHE_CELL_TOKEN_FILE=/run/cell.token', 'TULSHE_IMAGE_TOKEN_FILE=/run/cell.token', 'NVIDIA_VISIBLE_DEVICES=' + str(cell.device)],
                  'Cmd': ['-m', 'synthetic.runtime', '--port', str(cell.upstream)],
                  'Entrypoint': ['/usr/bin/python3'], 'WorkingDir': '/opt/tulshe',
                  'Labels': {ctl.LABEL: 'two-a100', 'com.tulshe.two-a100-profile': key,
                             'com.tulshe.two-a100-original': original}}
        if key == 'video720':
            config['Env'].append('TULSHE_VIDEO_720_GPU_UUID=GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
        host = {'ReadonlyRootfs': True, 'Privileged': False, 'CapDrop': ['ALL'], 'PortBindings': {},
                'NetworkMode': 'tulshe-unit-' + key, 'Mounts': mounts, 'Binds': None, 'Devices': [],
                'SecurityOpt': ['no-new-privileges'], 'DeviceRequests': [{'Driver': 'nvidia', 'Count': 0,
                'DeviceIDs': [str(cell.device)], 'Capabilities': [['gpu']], 'Options': {}}],
                'RestartPolicy': {'Name': 'no', 'MaximumRetryCount': 0}, 'AutoRemove': False}
        row = {'Id': ident, 'Image': image, 'Name': '/' + cell.name, 'Config': config,
               'HostConfig': host, 'Mounts': [{'Type': 'bind', 'Source': m['Source'],
               'Destination': m['Target'], 'RW': not m['ReadOnly']} for m in mounts],
               'State': {'Running': False, 'Status': 'exited', 'Pid': 0, 'StartedAt': 'unit-before'},
               'RestartCount': 0, 'NetworkSettings': {'Networks': {host['NetworkMode']: {'IPAddress': ''}}}}
        rows[ident] = row
        records[key] = {'id': ident, 'image': image, 'original_id': original,
                        'assigned_device': cell.device, 'fingerprint': ctl.fingerprint(row)}
    ctl.private(state / 'applied.json', {'profile': 'two-a100', 'cells': records,
                 'layout_sha256': hashlib.sha256(layout.read_bytes()).hexdigest(), 'retained': 'unit'})
    foreign = deepcopy(next(iter(rows.values())))
    foreign.update(Id=digest('foreign'), Name='/unrelated-running-owner')
    foreign['State']['Running'] = True; rows[foreign['Id']] = foreign
    builds = []; snapshots = []
    def build(kind, source_files, journal):
        builds.append(kind); return 'sha256:' + digest('built:' + kind)
    def verify(path, spec):
        snapshots.append(Path(path))
        return {'model_id': spec['model_id'], 'upstream_revision': spec['revision'],
                'checkpoint_digest': spec['checkpoint_digest'], 'gated': False, 'private': False,
                'license': spec['license'], 'files': []}
    real_verify = media.verify_snapshot
    monkeypatch.setattr(media, 'verify_snapshot', verify)
    monkeypatch.setattr(media, 'sources', lambda kind: {'services/unit-' + kind + '.py': digest(kind)})
    docker = FakeDocker(rows)
    return SimpleNamespace(root=root, docker=docker, builds=builds, snapshots=snapshots,
        build=build, real_verify=real_verify, cache=root.parent / 'fake-model-cache', records=records,
        installer=lambda: media.Installer(docker, cache_root=root.parent / 'fake-model-cache', build=build))


def test_plan_is_read_only_and_installed_profiles_skip_checkpoints_build_and_native_work(world):
    before = files_under(world.root); rows = deepcopy(world.docker.rows)
    result = world.installer().plan(['image-reference', 'zimage'])
    assert result['installed'] == [] and set(result['missing']) == {'image-reference', 'zimage'}
    assert result['generation_calls'] == result['model_starts'] == 0
    assert files_under(world.root) == before and world.docker.rows == rows
    assert world.docker.operations == world.builds == world.snapshots == []
    world.installer().stage(['image-reference'])
    before = files_under(world.root); world.docker.operations.clear(); world.builds.clear(); world.snapshots.clear()
    result = world.installer().stage(['image-reference'])
    assert result['already_installed'] is True and result['installed_stopped'] == []
    assert world.docker.operations == world.builds == world.snapshots == []
    assert files_under(world.root) == before


def test_only_missing_profiles_created_stopped_with_exact_mount_device_memory_and_auth(world):
    world.installer().stage(['image-reference'])
    before_rows = deepcopy(world.docker.rows)
    before_records = json.loads((ctl.STATE / 'applied.json').read_text())['cells']
    world.docker.operations.clear(); world.builds.clear()
    result = world.installer().stage(list(media.PROFILE_SPECS))
    assert set(result['records']) == set(media.PROFILE_SPECS) - {'image-reference'}
    assert len(world.docker.operations) == 3
    for key in result['installed_stopped']:
        row = world.docker.inspect(ctl.CELLS[key].name); host = row['HostConfig']
        assert not row['State']['Running'] and ctl.device_ids(row) == [ctl.CELLS[key].device]
        assert host['PortBindings'] == {} and host['ReadonlyRootfs'] is True
        assert host['RestartPolicy']['Name'] == 'no'
        mounts = {m['Destination']: m for m in row['Mounts']}
        assert all(not m['RW'] for target, m in mounts.items() if target.startswith('/models'))
        assert mounts['/runtime']['RW'] and mounts['/shared']['RW']
        assert Path(mounts['/runtime']['Source']).is_relative_to(world.root / '.data')
        assert mounts['/shared']['Source'] == str(ctl.STATE / 'devices' / str(ctl.CELLS[key].device))
        env = dict(value.split('=', 1) for value in row['Config']['Env'])
        token = next(value for name, value in env.items() if name.endswith('TOKEN_FILE'))
        assert not mounts[token]['RW']
        if key == 'zimage': assert host['Memory'] == 64 * 1024 ** 3
        assert row['Config']['Cmd'][-2:] == ['--port', str(ctl.CELLS[key].upstream)]
        assert (Path(mounts['/runtime']['Source']).stat().st_mode & 0o777) == 0o700
        if key.startswith('video-native'):
            assert env['TULSHE_DECODE_MODE'] == 'broker' and not mounts['/broker']['RW']
    for ident, row in before_rows.items(): assert world.docker.rows[ident] == row
    after = ctl.applied(world.docker)
    assert all(after['cells'][key] == record for key, record in before_records.items())
    assert after['retained'] == 'unit'
    assert after['layout_sha256'] == hashlib.sha256(ctl.LAYOUT.read_bytes()).hexdigest()
    assert all(key in ctl.layout()['groups'][str(ctl.CELLS[key].device)] for key in media.PROFILE_SPECS)


def test_unknown_canonical_name_is_never_adopted_or_overwritten(world):
    row = deepcopy(next(iter(world.docker.rows.values())))
    row.update(Id=digest('unowned'), Name='/' + ctl.CELLS['zimage'].name)
    world.docker.rows[row['Id']] = row
    before = deepcopy(world.docker.rows)
    with pytest.raises(RuntimeError): world.installer().stage(['zimage'])
    assert world.docker.rows == before and world.docker.operations == world.builds == []


def test_lost_create_ack_persists_exact_intent_and_resumes_without_duplicate(world):
    observed = []
    def before_create(name, body):
        journal = json.loads((media.INSTALL_DIR / 'stage.json').read_text())
        key = next(k for k, cell in ctl.OPTIONAL_CELLS.items() if cell.name == name)
        intent = journal['intents'][key]
        assert intent['body'] == body
        assert intent['body_sha256'] == hashlib.sha256(ctl.packed(body)).hexdigest()
        assert len(journal['owner']) == 32
        observed.append(journal['owner'])
    world.docker.before_create = before_create; world.docker.failure = 'after'
    with pytest.raises(TimeoutError): world.installer().stage(['zimage'])
    assert len(world.docker.operations) == 1
    world.docker.failure = None
    result = world.installer().stage(['zimage'])
    assert result['installed_stopped'] == ['zimage'] and len(world.docker.operations) == 1
    assert len(set(observed)) == 1
    ctl.applied(world.docker)


@pytest.mark.parametrize('mutation', ['owner', 'running', 'image', 'body'])
def test_uncertain_created_row_requires_exact_ownership_image_body_and_stopped_state(world, mutation):
    world.docker.failure = 'after'
    with pytest.raises(TimeoutError): world.installer().stage(['zimage'])
    row = world.docker.rows[world.docker.operations[-1][-1]]
    if mutation == 'owner':
        row['Config']['Labels'][media.OWNER_LABEL] = 'f' * 32
    elif mutation == 'running': row['State']['Running'] = True
    elif mutation == 'image': row['Image'] = 'sha256:' + digest('old-image')
    else: row['Config']['Cmd'].append('--unreviewed')
    world.docker.failure = None
    with pytest.raises(RuntimeError): world.installer().stage(['zimage'])
    assert len(world.docker.operations) == 1



@pytest.mark.parametrize('mutation', ['missing', 'gated', 'license', 'corrupt'])
def test_unreviewed_local_checkpoint_rejected_before_build_or_create(world, monkeypatch, mutation):
    spec = dict(media.PROFILE_SPECS['zimage'])
    path = world.installer().checkpoint('zimage')
    if mutation != 'missing':
        path.mkdir(parents=True)
        data = b'synthetic checkpoint bytes'
        (path / 'weights.safetensors').write_bytes(data)
        files = [{'file': 'weights.safetensors', 'size_bytes': len(data),
                  'sha256': hashlib.sha256(data).hexdigest()}]
        spec['checkpoint_digest'] = hashlib.sha256(ctl.packed(files)).hexdigest()
        manifest = {'model_id': spec['model_id'], 'upstream_revision': spec['revision'],
            'checkpoint_digest': spec['checkpoint_digest'], 'files': files, 'gated': False,
            'private': False, 'license': spec['license']}
        if mutation == 'gated': manifest['gated'] = True
        elif mutation == 'license': manifest['license'] = 'unreviewed-license'
        else: (path / 'weights.safetensors').write_bytes(b'x' * len(data))
        (path / 'tulshe-snapshot.json').write_text(json.dumps(manifest))
    monkeypatch.setitem(media.PROFILE_SPECS, 'zimage', spec)
    monkeypatch.setattr(media, 'verify_snapshot', world.real_verify)
    with pytest.raises(RuntimeError): world.installer().stage(['zimage'])
    assert world.docker.operations == world.builds == []


def test_offline_image_build_has_closed_context_and_no_lifecycle_command(world, monkeypatch):
    files = media.sources('image')
    for name in files:
        path = world.root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('image')
    fingerprint = media.digest(ctl.packed({'base': media.IMAGE_BASE, 'files': files}))
    image = 'sha256:' + digest('offline-image')
    tag = 'tulshe/advanced-media:' + fingerprint[:20]
    world.docker.images['/images/' + media.IMAGE_BASE + '/json'] = {'Id': media.IMAGE_BASE}
    world.docker.images['/images/' + tag + '/json'] = {'Id': image, 'Config': {'Labels': {media.OWNER_LABEL: fingerprint}}}
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        assert argv[:4] == ['docker', 'build', '--network', 'none'] and '--pull=false' in argv
        assert kwargs['check'] is True
        return SimpleNamespace(stdout='synthetic build log', stderr='')
    monkeypatch.setattr(media.subprocess, 'run', run)
    assert world.installer().build_image('image', files, {}) == image
    assert len(calls) == 1 and world.docker.operations == []
    context = Path(calls[0][-1])
    assert {str(p.relative_to(context)) for p in context.rglob('*') if p.is_file()} == set(files) | {'Dockerfile'}


def test_publication_merges_current_optional_records_and_layout_with_correct_hash(world):
    world.docker.failure = 'after'
    with pytest.raises(TimeoutError): world.installer().stage(['zimage'])
    journal_path = media.INSTALL_DIR / 'stage.json'
    journal = json.loads(journal_path.read_text())
    world.docker.failure = None
    # Another reviewed optional record appears after the failed create's journal.
    key = 'image-reference'; template = world.docker.inspect(ctl.CELLS['image'].name)
    body = ctl.creation_body(key, template)
    ident = world.docker.create(ctl.CELLS[key].name, body)
    record = {'id': ident, 'image': body['Image'], 'original_id': template['Id'],
              'assigned_device': 0, 'fingerprint': ctl.fingerprint(world.docker.inspect(ident))}
    current = ctl.applied(world.docker); current['cells'][key] = record
    current['fresh_metadata'] = 'retain-current-value'
    layout = ctl.layout(); layout['groups']['0'].append(key)
    ctl.private(ctl.STATE / 'applied.json', current); ctl.private(ctl.LAYOUT, layout)
    with ctl.exclusive():
        media.publish(world.docker, {'zimage': journal['records']['zimage']}, journal, journal_path)
    result = ctl.applied(world.docker)
    assert result['cells'][key] == record and result['fresh_metadata'] == 'retain-current-value'
    assert set(result['cells']) == set(ctl.BASE_CELLS) | {key, 'zimage'}
    assert set(ctl.layout()['groups']['0']) >= {key, 'zimage'}
    assert result['layout_sha256'] == hashlib.sha256(ctl.LAYOUT.read_bytes()).hexdigest()
