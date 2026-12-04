"""Pure custody/plan tests. No Docker, device, database, network or LUKS calls."""
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from infra import encrypted_postgres_drill as d

NONCE = 'a' * 24
IMAGE = 'sha256:' + 'b' * 64
CID = 'c' * 64
NID = 'd' * 64
NETWORK = 'tulshe-luks-pg-' + NONCE + '-net'


def container(folder, *, running=True):
    return {'Id': CID, 'Name': '/tulshe-luks-pg-' + NONCE, 'Image': IMAGE,
        'Config': {'Labels': {d.LABEL: NONCE}}, 'State': {'Running': running, 'Status': 'running' if running else 'exited'},
        'AppArmorProfile': 'docker-default',
        'HostConfig': {'Privileged': False, 'PidMode': '', 'IpcMode': 'private', 'DeviceRequests': None,
            'CapAdd': list(d.CAPABILITIES), 'DeviceCgroupRules': list(d.DEVICE_RULES), 'NetworkMode': NETWORK,
            'SecurityOpt': ['no-new-privileges']},
        'Mounts': [{'Type': 'bind', 'Source': str(folder), 'Destination': '/custody', 'RW': True, 'Propagation': 'rprivate'}],
        'NetworkSettings': {'Networks': {NETWORK: {'NetworkID': NID}}, 'Ports': {'5432/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '59123'}]}}}


def owned(row, folder):
    return d.owned_container(row, nonce=NONCE, cid=CID, image=IMAGE, folder=folder, network_id=NID, port=59123)


def test_plan_and_import_require_no_process_or_device_action(monkeypatch):
    def forbidden(*_a, **_kw): raise AssertionError('no runtime call in plan')
    monkeypatch.setattr(d.subprocess, 'run', forbidden)
    monkeypatch.setattr(d, 'inspect', forbidden)
    value = d.plan()
    assert value['status'] == 'PLAN_ONLY' and value['base_image_id'] == d.BASE_IMAGE
    assert value['backing_bytes'] == 768 * 1024**2 and value['gpu_devices'] == []
    assert not value['privileged'] and not value['production_eligible']


def test_exact_base_matches_existing_owned_pg_pin_and_tool_recipe_is_bounded():
    import ast
    tree = ast.parse(Path('tests/verification/owned_postgres.py').read_text())
    pin = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'IMAGE_ID' for t in node.targets))
    recipe = d.tool_dockerfile()
    assert d.BASE_IMAGE == pin and recipe.startswith('FROM ' + pin + '\n')
    assert all(package in recipe for package in d.PACKAGES) and 'apk info -v' in recipe
    assert 'curl ' not in recipe and 'pip ' not in recipe and 'modprobe' not in recipe
    assert 'apt-get' not in recipe and 'dpkg-query' not in recipe


def test_observed_pinned_alpine_base_contract_and_failed_build_cleanup_are_explicit(tmp_path):
    # Actual root read-only base probe: Alpine3.22.2, PG17.6, UID/GID70.
    d.validate_base('3.22.2', 70, 70, 'postgres (PostgreSQL) 17.6\n')
    recipe = d.tool_dockerfile(NONCE)
    assert 'LABEL ' + d.LABEL + '=' + NONCE in recipe
    assert 'su-exec' in d.PACKAGES and 'python3' in d.PACKAGES
    assert {'losetup', 'findmnt', 'mount', 'umount'} <= set(d.PACKAGES)
    assert 'util-linux' not in d.PACKAGES
    args = d.build_args(NONCE, 'tulshe-luks-pg-' + NONCE + '-tools', tmp_path)
    assert '--force-rm' in args and args[args.index('--label') + 1] == d.LABEL + '=' + NONCE
    assert '--privileged' not in args


@pytest.mark.parametrize('alpine,uid,gid,version', [('debian', 999, 999, 'postgres (PostgreSQL) 17.6'),
    ('3.22.2', 999, 70, 'postgres (PostgreSQL) 17.6'), ('3.22.2', 70, 999, 'postgres (PostgreSQL) 17.6'),
    ('3.22.2', 70, 70, 'postgres (PostgreSQL) 17.7'), ('3.23.0', 70, 70, 'postgres (PostgreSQL) 17.6')])
def test_distro_or_user_or_server_drift_fails_before_storage_mutation(alpine, uid, gid, version):
    with pytest.raises(d.DrillError, match='BASE_RUNTIME_CONTRACT'): d.validate_base(alpine, uid, gid, version)


def test_initdb_explicit_utf8_preserves_c_locale_and_strict_text_identity():
    args = d.initdb_args()
    assert '--encoding=UTF8' in args and '--locale=C' in args
    assert args[args.index('-D') + 1] == '/encrypted/data'
    d.validate_sql_encoding_version('UTF8', '170006')


@pytest.mark.parametrize('encoding,version', [('SQL_ASCII', '170006'), (b'SQL_ASCII', b'170006'),
    ('UTF8', b'170006'), (b'UTF8', '170006'), ('UTF8', '170007'), ('UTF8', 170006)])
def test_sql_ascii_bytes_or_wrong_server_version_are_never_coerced_to_acceptance(encoding, version):
    with pytest.raises(d.DrillError): d.validate_sql_encoding_version(encoding, version)


def test_container_is_cpu_only_loopback_private_namespace_without_anonymous_pg_volume(tmp_path):
    args = d.container_args(folder=tmp_path, nonce=NONCE, image=IMAGE, network=NETWORK, port=59123)
    assert '--privileged' not in args and '--gpus' not in args and '--pid' not in args and '--ipc' not in args
    assert args[args.index('-p') + 1] == '127.0.0.1:59123:5432'
    assert '/var/lib/postgresql/data:rw,nosuid,nodev,size=1m' in args
    assert 'type=bind,src=' + str(tmp_path) + ',dst=/custody,bind-propagation=rprivate' in args
    assert args[args.index('--pids-limit') + 1] == '128'
    assert args[args.index('--memory') + 1] == args[args.index('--memory-swap') + 1] == '1g'


@pytest.mark.parametrize('corruption', ['nonce', 'image', 'port', 'network'])
def test_invalid_launch_scope_rejected_before_runtime(tmp_path, corruption):
    kwargs = {'folder': tmp_path, 'nonce': NONCE, 'image': IMAGE, 'network': NETWORK, 'port': 59123}
    kwargs[corruption] = {'nonce': '../foreign', 'image': 'postgres:latest', 'port': 5432.0, 'network': 'main'}[corruption]
    with pytest.raises(d.DrillError): d.container_args(**kwargs)


@pytest.mark.parametrize('corruption', ['id', 'name', 'image', 'label', 'privileged', 'pid', 'ipc', 'gpu', 'cap', 'device', 'mount', 'propagation', 'volume', 'network', 'public'])
def test_foreign_or_broadened_container_cannot_be_claimed_for_cleanup(tmp_path, corruption):
    row = container(tmp_path)
    if corruption == 'id': row['Id'] = 'foreign'
    elif corruption == 'name': row['Name'] = '/foreign'
    elif corruption == 'image': row['Image'] = d.BASE_IMAGE
    elif corruption == 'label': row['Config']['Labels'][d.LABEL] = 'foreign'
    elif corruption == 'privileged': row['HostConfig']['Privileged'] = True
    elif corruption == 'pid': row['HostConfig']['PidMode'] = 'host'
    elif corruption == 'ipc': row['HostConfig']['IpcMode'] = 'host'
    elif corruption == 'gpu': row['HostConfig']['DeviceRequests'] = [{'Capabilities': [['gpu']]}]
    elif corruption == 'cap': row['HostConfig']['CapAdd'].append('SYS_MODULE')
    elif corruption == 'device': row['HostConfig']['DeviceCgroupRules'].append('b *:* rwm')
    elif corruption == 'mount': row['Mounts'][0]['Source'] = '/foreign'
    elif corruption == 'propagation': row['Mounts'][0]['Propagation'] = 'rshared'
    elif corruption == 'volume': row['Mounts'].append({'Type': 'volume', 'Name': 'foreign-data'})
    elif corruption == 'network': row['NetworkSettings']['Networks'][NETWORK]['NetworkID'] = 'foreign'
    else: row['NetworkSettings']['Ports']['5432/tcp'][0]['HostIp'] = '0.0.0.0'
    with pytest.raises(d.DrillError): owned(row, tmp_path)


def test_stopped_created_cell_can_be_attested_before_endpoint_assignment(tmp_path):
    row = container(tmp_path, running=False); row['NetworkSettings']['Networks'][NETWORK]['NetworkID'] = ''
    owned(row, tmp_path)


def test_docker_cap_prefix_normalization_accepts_exact_set_and_rejects_extra(tmp_path):
    row = container(tmp_path); row['HostConfig']['CapAdd'] = ['CAP_MKNOD', 'CAP_SYS_ADMIN']
    owned(row, tmp_path)
    row['HostConfig']['CapAdd'].append('CAP_SYS_MODULE')
    with pytest.raises(d.DrillError, match='CONTAINER_PRIVILEGES'): owned(row, tmp_path)


def test_observed_device_mapper_major_is_used_without_broad_device_rules(tmp_path):
    text = 'Character devices:\n 10 misc\n\nBlock devices:\n  7 loop\n252 device-mapper\n'
    assert d.device_mapper_major(text) == 252
    args = d.container_args(folder=tmp_path, nonce=NONCE, image=IMAGE, network=NETWORK, port=59123, dm_major=252)
    assert 'b 252:* rwm' in args and 'b 253:* rwm' not in args and 'b *:* rwm' not in args
    row = container(tmp_path); row['HostConfig']['DeviceCgroupRules'] = ['b 7:* rwm', 'b 252:* rwm']
    d.owned_container(row, nonce=NONCE, cid=CID, image=IMAGE, folder=tmp_path, network_id=NID, port=59123, dm_major=252)
    with pytest.raises(d.DrillError, match='CONTAINER_PRIVILEGES'): owned(row, tmp_path)


@pytest.mark.parametrize('text', ['Character devices:\n252 device-mapper\nBlock devices:\n7 loop\n',
    'Block devices:\n252 device-mapper\n253 device-mapper\n', 'Block devices:\n7 device-mapper\n',
    'Block devices:\n99999 device-mapper\n', 'unavailable'])
def test_unavailable_ambiguous_or_unbounded_mapper_major_fails_closed(text):
    with pytest.raises(d.DrillError): d.device_mapper_major(text)


def test_mount_profile_is_explicit_and_exactly_attested_without_privileged_retry(tmp_path):
    default = d.container_args(folder=tmp_path, nonce=NONCE, image=IMAGE, network=NETWORK, port=59123)
    reviewed = d.container_args(folder=tmp_path, nonce=NONCE, image=IMAGE, network=NETWORK, port=59123,
        dm_major=252, allow_local_mount_profile=True)
    assert 'apparmor=unconfined' not in default and 'apparmor=unconfined' in reviewed
    assert '--privileged' not in reviewed and '--gpus' not in reviewed and '--allow-local-mount-profile' in reviewed
    row = container(tmp_path); row['HostConfig']['SecurityOpt'] = ['no-new-privileges:true', 'apparmor=unconfined']
    row['AppArmorProfile'] = 'unconfined'; row['HostConfig']['DeviceCgroupRules'] = ['b 7:* rwm', 'b 252:* rwm']
    d.owned_container(row, nonce=NONCE, cid=CID, image=IMAGE, folder=tmp_path, network_id=NID, port=59123,
        dm_major=252, allow_local_mount_profile=True)
    with pytest.raises(d.DrillError):
        d.owned_container(row, nonce=NONCE, cid=CID, image=IMAGE, folder=tmp_path, network_id=NID, port=59123, dm_major=252)
    row['HostConfig']['Privileged'] = True
    with pytest.raises(d.DrillError, match='CONTAINER_PRIVILEGES'):
        d.owned_container(row, nonce=NONCE, cid=CID, image=IMAGE, folder=tmp_path, network_id=NID, port=59123,
            dm_major=252, allow_local_mount_profile=True)


@pytest.mark.parametrize('listing', [{'loopdevices': []}, {'loopdevices': [{'name': '/dev/loop99'}]},
    {'loopdevices': [{'name': '/dev/loop4'}, {'name': '/dev/loop5'}]}, {'loopdevices': None}])
def test_loop_reassignment_or_ambiguous_backing_prevents_destructive_action(listing):
    with pytest.raises(d.DrillError, match='LOOP_BACKING_CHANGED'): d.loop_association('/dev/loop4', listing)


def test_exact_loop_association_and_mapper_device_are_required():
    assert d.loop_association('/dev/loop44', {'loopdevices': [{'name': '/dev/loop44', 'back-file': '/custody/volume.img'}]}) == '/dev/loop44'
    d.mapper_association('tulshe-pg-' + NONCE, '/dev/loop44', 'type: LUKS2\n device: /dev/loop44\n')
    with pytest.raises(d.DrillError): d.mapper_association('tulshe-pg-' + NONCE, '/dev/loop44', 'type: LUKS2\n device: /dev/loop45\n')
    with pytest.raises(d.DrillError): d.mapper_association('foreign', '/dev/loop44', 'type: LUKS2\n device: /dev/loop44\n')


def test_kernel_loop_inventory_covers_foreign_mappings_without_any_dev_nodes(tmp_path, monkeypatch):
    def forbidden(*_args, **_kwargs): raise AssertionError('inventory must not open a device or run a process')
    monkeypatch.setattr(d.subprocess, 'run', forbidden)
    for index, backing in [(0, '/foreign/first.img'), (2, ''), (600, '/foreign/beyond-precreated-nodes.img')]:
        root = tmp_path / ('loop' + str(index)); metadata = root / 'loop'; metadata.mkdir(parents=True)
        (metadata / 'backing_file').write_text(backing + '\n')
        (metadata / 'offset').write_text('0\n'); (metadata / 'sizelimit').write_text('0\n')
        (root / 'dev').write_text('7:' + str(index) + '\n')
    rows = d.loop_inventory(tmp_path)
    assert [row['name'] for row in rows] == ['/dev/loop0', '/dev/loop600']
    assert rows[-1]['back-file'] == '/foreign/beyond-precreated-nodes.img'
    assert not list(tmp_path.glob('*.img'))


def test_kernel_loop_inventory_missing_metadata_fails_closed(tmp_path):
    metadata = tmp_path / 'loop3' / 'loop'; metadata.mkdir(parents=True)
    (metadata / 'backing_file').write_text('/foreign/image\n')
    with pytest.raises(d.DrillError, match='LOOP_INVENTORY_CHANGED'): d.loop_inventory(tmp_path)


def test_close_never_executes_mutation_when_backing_guard_fails():
    inner = object.__new__(d.Inner); inner.pg = inner.mounted = False; inner.mapped = True; inner.loop = '/dev/loop4'; calls = []
    inner.mapper_guard = lambda: (_ for _ in ()).throw(d.DrillError('MAPPER_BACKING_CHANGED'))
    inner.run = lambda *args, **kwargs: calls.append(args)
    with pytest.raises(d.DrillError, match='MAPPER_BACKING_CHANGED'): inner.close_storage()
    assert calls == [] and inner.mapped is True and inner.loop == '/dev/loop4'


def test_open_never_executes_cryptsetup_when_owned_file_guard_fails():
    inner = object.__new__(d.Inner); calls = []
    inner.loop_guard = lambda: (_ for _ in ()).throw(d.DrillError('LOOP_BACKING_CHANGED'))
    inner.run = lambda *args, **kwargs: calls.append(args)
    with pytest.raises(d.DrillError, match='LOOP_BACKING_CHANGED'): inner.open()
    assert calls == []


def test_owned_luks_open_uses_direct_key_transport_without_kernel_keyring(monkeypatch):
    inner = object.__new__(d.Inner); inner.loop = '/dev/loop44'; inner.mapper = 'tulshe-pg-' + NONCE; calls = []
    inner.loop_guard = inner.mapper_guard = inner.record = lambda: None
    inner.run = lambda args, **kwargs: calls.append(args)
    monkeypatch.setattr(d.Path, 'exists', lambda _path: False)
    inner.open()
    assert calls == [['cryptsetup', 'open', '--type', 'luks2', '--disable-keyring', '--key-file', '/custody/luks.key', '/dev/loop44', 'tulshe-pg-' + NONCE]]
    assert inner.mapped is True


def test_lost_local_loop_acknowledgement_reconciles_only_exact_owned_backing():
    inner = object.__new__(d.Inner); inner.loop = None; inner.mapped = inner.mounted = False; inner.file = Path('/custody/volume.img')
    inner.prepare_loop_nodes = lambda: None; inner.record = lambda: None; calls = []
    def run(args, **kwargs):
        calls.append(args)
        if '--find' in args: raise d.DrillError('ACK_LOST')
        return SimpleNamespace(stdout=json.dumps({'loopdevices': [{'name': '/dev/loop44'}]}))
    inner.run = run
    with pytest.raises(d.DrillError, match='ACK_LOST'): inner.attach()
    assert inner.loop == '/dev/loop44'
    assert calls == [['losetup', '--find', '--show', '/custody/volume.img'],
                     ['losetup', '--json', '--associated', '/custody/volume.img', '--output', 'NAME,BACK-FILE']]


def test_backing_file_rejects_links_or_replacement_geometry(tmp_path):
    path = tmp_path / 'volume.img'
    with path.open('xb') as stream: stream.truncate(d.BACKING_BYTES)
    path.chmod(0o600); d.backing_file(path)
    link = tmp_path / 'alias'; os.link(path, link)
    with pytest.raises(d.DrillError, match='BACKING_IDENTITY'): d.backing_file(path)
    link.unlink(); path.write_bytes(b'not the owned size')
    with pytest.raises(d.DrillError, match='BACKING_IDENTITY'): d.backing_file(path)


def test_sql_digest_requires_exact_synthetic_balanced_ledger():
    expected = d.canary_digest('drill-' + NONCE, [(1, 100), (2, -30), (3, -70)])
    assert len(expected) == 64
    with pytest.raises(d.DrillError): d.canary_digest('drill-' + NONCE, [(1, 100), (2, -30), (3, -60)])
    with pytest.raises(d.DrillError): d.canary_digest('foreign-canary', [(1, 100), (2, -30), (3, -70)])


def test_public_receipt_strips_all_private_resources_secrets_paths_and_urls():
    private = {'schema_version': '1.0.0', 'status': 'PASS', 'cleanup_complete': True, 'main_database_touched': False,
        'base_image_id': d.BASE_IMAGE, 'source_sha256': 'e' * 64, 'nonce': NONCE, 'password': 'private-password',
        'container_id': CID, 'owned_resources': {'loop': '/dev/loop44'}, 'key': 'private-key', 'dsn': 'postgresql://private',
        'tool_packages': ['private-runtime'], 'host_path': '/private/path'}
    output = json.dumps(d.public_receipt(private))
    assert 'private-' not in output and CID not in output and '/dev/' not in output and NONCE not in output
    assert d.public_receipt(private)['cleanup_complete'] is True


@pytest.mark.parametrize('key,value', [('source_sha256', 'https://private.invalid/key'), ('status', 'private text'),
    ('error_code', '/private/path'), ('cleanup_complete', 'private text'), ('tool_image_id', {'private': 'blob'})])
def test_public_receipt_does_not_copy_arbitrary_values_in_approved_fields(key, value):
    private = {'schema_version': '1.0.0', 'status': 'FAIL', key: value}
    with pytest.raises(d.DrillError, match='PUBLIC_SCALAR'): d.public_receipt(private)


def test_cleanup_refuses_foreign_container_without_remove_or_signal(monkeypatch, tmp_path):
    row = container(tmp_path, running=False); row['Config']['Labels'][d.LABEL] = 'foreign'; calls = []
    monkeypatch.setattr(d, 'inspect', lambda kind, ident: row)
    monkeypatch.setattr(d, 'docker', lambda args, **kwargs: calls.append(args))
    with pytest.raises(d.DrillError, match='CONTAINER_IDENTITY'):
        d.finish_owned(tmp_path, {}, nonce=NONCE, name='tulshe-luks-pg-' + NONCE, network=NETWORK, image=IMAGE,
            cid=CID, nid=NID, port=59123, network_requested=True, container_requested=True)
    assert calls == []


def test_cleanup_requires_confirmed_inner_cleanup_before_removing_stopped_executed_cell(monkeypatch, tmp_path):
    row = container(tmp_path, running=False); calls = []
    monkeypatch.setattr(d, 'inspect', lambda kind, ident: row)
    monkeypatch.setattr(d, 'docker', lambda args, **kwargs: calls.append(args))
    receipt = {'cleanup_complete': False, 'container_removed': False}
    d.finish_owned(tmp_path, receipt, nonce=NONCE, name='tulshe-luks-pg-' + NONCE, network=NETWORK, image=IMAGE,
        cid=CID, nid=NID, port=59123, network_requested=True, container_requested=True)
    assert calls == [] and receipt['container_removed'] is False
