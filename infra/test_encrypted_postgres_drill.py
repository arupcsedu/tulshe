"""Pure custody/plan tests. No Docker, device, database, network or LUKS calls."""
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from contextlib import contextmanager
from threading import Barrier, RLock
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


def test_crash_load_is_separate_explicit_plan_and_container_flag(tmp_path, monkeypatch):
    def forbidden(*a, **k): raise AssertionError('plan must not execute')
    monkeypatch.setattr(d.subprocess, 'run', forbidden)
    normal = d.plan(); requested = d.plan(crash_load=True, allow_local_mount_profile=True)
    assert 'crash_load_requested' not in normal
    assert requested['crash_load_requested'] and requested['crash_load_clients'] == 4
    assert requested['crash_load_operations'] == 32 and not requested['production_eligible']
    kwargs = dict(folder=tmp_path, nonce=NONCE, image=IMAGE, network=NETWORK, port=59123)
    original = d.container_args(**kwargs)
    assert d.container_args(**kwargs, crash_load=False) == original
    assert d.container_args(**kwargs, crash_load=True) == original + ['--crash-load']
    assert d.digest(normal)=='750870b652fbd4ba642675d43688f353c543eb1512a87a7e18477b5f02e40303'
    assert d.digest(d.plan(allow_local_mount_profile=True))=='86bb1e25739dc5677d92bd7e526732ababdb6c51202597c10bda34e2ee491c2d'


@pytest.mark.parametrize('value',[None,1,'true'])
def test_invalid_non_boolean_crash_option_cannot_broaden_plan_or_launch(tmp_path,value):
    with pytest.raises(d.DrillError,match='CRASH_FLAG'): d.plan(crash_load=value)
    with pytest.raises(d.DrillError,match='CRASH_FLAG'):
        d.container_args(folder=tmp_path,nonce=NONCE,image=IMAGE,network=NETWORK,port=59123,crash_load=value)


def test_workload_requires_exact_committed_prefix_balances_and_absent_uncommitted():
    operations = d.workload_operations(NONCE)
    rows = sorted((key, sha) for key, sha, amount in operations)
    postings = sorted((key, i, amount*sign) for key, sha, amount in operations for i, sign in ((1, 1), (2, -1)))
    assert len(operations) == 32 and len(postings) == 64
    assert len(d.workload_digest(NONCE, rows, postings, [])) == 64
    for altered in (rows[:-1], rows+rows[:1], [(rows[0][0], 'f'*64)]+rows[1:]):
        with pytest.raises(d.DrillError, match='CRASH_LOAD_OPERATIONS'): d.workload_digest(NONCE, altered, postings, [])
    with pytest.raises(d.DrillError, match='CRASH_LOAD_LEDGER'): d.workload_digest(NONCE, rows, postings[:-1], [])
    with pytest.raises(d.DrillError, match='CRASH_UNCOMMITTED_VISIBLE'): d.workload_digest(NONCE, rows, postings, [('pending',)])


def test_no_replace_crash_intent_is_durable_and_unknown_bytes_preserved(tmp_path):
    tmp_path.chmod(0o700); path = tmp_path/'stop.intent.json'
    d.crash_file(path, {'nonce': NONCE}); original = path.read_bytes()
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError): d.crash_file(path, {'nonce': 'replacement'})
    assert path.read_bytes() == original


def test_crash_intent_directory_sync_failure_does_not_remove_prepared_bytes(tmp_path, monkeypatch):
    tmp_path.chmod(0o700); path = tmp_path/'stop.intent.json'; original = d.os.fsync; calls=[]
    def fail_second(fd):
        calls.append(fd)
        if len(calls) == 2: raise OSError('synthetic directory fsync failure')
        return original(fd)
    monkeypatch.setattr(d.os, 'fsync', fail_second)
    with pytest.raises(OSError): d.crash_file(path, {'nonce': NONCE})
    assert path.exists() and json.loads(path.read_bytes()) == {'nonce': NONCE}


@pytest.fixture
def crash_inner(tmp_path, monkeypatch):
    """Real own temp files, fake PostgreSQL/process/mount boundary only."""
    base = tmp_path; custody = base/'custody'; data = base/'encrypted/data'
    custody.mkdir(mode=0o700); data.mkdir(mode=0o700, parents=True)
    log = base/'encrypted/postgres.log'; log.write_bytes(b'original log\n')
    proc = base/'proc'; proc.mkdir(); (proc/'101').mkdir()
    original_path = Path
    def virtual(*parts):
        value = original_path(*parts)
        if value == original_path('/encrypted') or value.is_relative_to('/encrypted'): return base/'encrypted'/value.relative_to('/encrypted')
        if value == original_path('/proc') or value.is_relative_to('/proc'): return proc/value.relative_to('/proc')
        return value
    monkeypatch.setattr(d, 'Path', virtual)
    monkeypatch.setattr(d, 'POSTGRES_UID', os.getuid())
    monkeypatch.setattr(d.socket, 'gethostname', lambda: CID[:12])
    monkeypatch.setattr(d, 'process_identity', lambda pid: {'pid': pid, 'start_ticks': pid*100})
    worker = object.__new__(d.Inner); worker.root=custody; worker.crash_load=True; worker.crash_unknown=False
    worker.pg=worker.mounted=True; worker.mapped=True; worker.loop='/dev/loop44'
    worker.nonce=NONCE; worker.receipt={'luks_uuid':'synthetic-exact-luks'}
    state=SimpleNamespace(calls=[], started=False, stop_error=None, start_error=None,
        status=3, pending_active=True, log_recovery=True, record_error=None, on_record=None)
    worker.mount_guard=lambda: None
    control={'system_identifier_sha256':'e'*64,'state':'in production'}
    worker.cluster_control=lambda: deepcopy(control)
    worker.postgres_identity=lambda: {'pid': 102 if state.started else 101,
        'start_ticks': 10200 if state.started else 10100, 'postmaster_started_unix': 123456}
    def record(status=None):
        state.calls.append(('record',status))
        if state.on_record: state.on_record(status)
        if state.record_error == status: raise OSError('synthetic journal failure')
    worker.record=record
    def command(args, **kwargs):
        state.calls.append(tuple(args))
        if args[0]=='psql': return SimpleNamespace(stdout='999|idle in transaction|t' if state.pending_active else '',returncode=0)
        assert '-m' in args and args[args.index('-m')+1]=='immediate'
        if state.stop_error: raise state.stop_error
        (proc/'101').rmdir()
        return SimpleNamespace(stdout='',returncode=0)
    worker.pg_command=command
    def run(args, **kwargs):
        state.calls.append(tuple(args)); assert args[-1]=='status'
        return SimpleNamespace(stdout='',returncode=state.status)
    worker.run=run
    def start():
        state.calls.append(('start_pg',))
        if state.start_error: raise state.start_error
        state.started=True; worker.pg=True
        with log.open('ab') as stream:
            stream.write(b'automatic recovery in progress\nredo starts at 0/1234\n' if state.log_recovery else b'no evidence\n')
    worker.start_pg=start
    first={'sql_sha256':'f'*64,'system_identifier_sha256':'e'*64}
    load={'schema_version':'encrypted-pg-crash-load-v1','nonce':NONCE,'verified':True,
        'clients':4,'operations':32,'sql_sha256':'f'*64,'system_identifier_sha256':'e'*64,
        'pending_backend_pid':999,'pending_hold_deadline_unix_ms':int(d.time.time()*1000)+150000,
        'container':{'id':CID,'process':{'pid':5000,'start_ticks':111}}}
    return SimpleNamespace(worker=worker,state=state,first=first,load=load,custody=custody,data=data)


def test_one_crash_and_same_cluster_restart_are_journalled_before_commands(crash_inner):
    s=crash_inner; s.worker.crash_restart(s.first,s.load)
    assert not s.worker.crash_unknown and s.worker.receipt['automatic_wal_recovery_observed']
    assert [name.name for name in sorted(s.custody.iterdir())] == [
        'crash-restart.intent.json','crash-restart.result.json','crash-stop.intent.json','crash-stop.result.json']
    assert sum('-m' in c and 'immediate' in c for c in s.state.calls)==1
    assert s.state.calls.count(('start_pg',))==1
    stop=json.loads((s.custody/'crash-stop.intent.json').read_bytes())
    restart=json.loads((s.custody/'crash-restart.intent.json').read_bytes())
    assert stop['postgres']['pid']==101 and stop['container']==s.load['container']
    assert restart['stop_intent_sha256']==d.digest(stop)
    with pytest.raises(FileExistsError): s.worker.crash_restart(s.first,s.load)
    assert s.state.calls.count(('start_pg',))==1


@pytest.mark.parametrize('failure', ['stop_ack','still_running','start_ack','missing_wal','record'])
def test_unknown_stop_or_restart_preserves_fence_and_refuses_cleanup_or_replay(crash_inner,failure):
    s=crash_inner
    if failure=='stop_ack': s.state.stop_error=RuntimeError('synthetic lost acknowledgement')
    if failure=='still_running': s.state.status=0
    if failure=='start_ack': s.state.start_error=RuntimeError('synthetic lost start acknowledgement')
    if failure=='missing_wal': s.state.log_recovery=False
    if failure=='record': s.state.record_error='CRASH_STOP_INTENT'
    with pytest.raises((RuntimeError,d.DrillError,OSError)): s.worker.crash_restart(s.first,s.load)
    assert s.worker.crash_unknown and (s.custody/'crash-stop.intent.json').is_file()
    old=list(s.state.calls)
    with pytest.raises(d.DrillError,match='CRASH_RECONCILIATION_REQUIRED'): s.worker.close_storage()
    with pytest.raises(d.DrillError,match='CRASH_STATE'): s.worker.crash_restart(s.first,s.load)
    assert s.state.calls==old


def test_failed_intent_persistence_never_sends_immediate_stop(crash_inner,monkeypatch):
    s=crash_inner
    def unavailable(*args,**kwargs): raise OSError('synthetic persistence failure')
    monkeypatch.setattr(d,'crash_file',unavailable)
    with pytest.raises(OSError): s.worker.crash_restart(s.first,s.load)
    assert not s.worker.crash_unknown and not any('immediate' in c for c in s.state.calls)


def test_expired_uncommitted_barrier_never_sends_stop(crash_inner):
    s=crash_inner; s.load['pending_hold_deadline_unix_ms']=int(d.time.time()*1000)+1000
    with pytest.raises(d.DrillError,match='CRASH_PENDING_DEADLINE'): s.worker.crash_restart(s.first,s.load)
    assert not list(s.custody.iterdir())
    assert not s.state.calls


def test_pending_backend_must_still_be_an_actual_open_transaction(crash_inner):
    s=crash_inner; s.state.pending_active=False
    with pytest.raises(d.DrillError,match='CRASH_PENDING_NOT_ACTIVE'): s.worker.crash_restart(s.first,s.load)
    assert s.worker.crash_unknown and not any('immediate' in c for c in s.state.calls)


def test_pgdata_replacement_after_confirmed_stop_cannot_start(crash_inner):
    s=crash_inner
    def replace(status):
        if status=='CRASH_STOPPED': s.data.rename(s.data.with_name('retained-old-data')); s.data.mkdir(mode=0o700)
    s.state.on_record=replace
    with pytest.raises(d.DrillError,match='CRASH_PRESTART_CHANGED'): s.worker.crash_restart(s.first,s.load)
    assert s.worker.crash_unknown and not s.state.started


def test_crash_public_projection_keeps_only_bounded_scalar_scope():
    value=d.public_receipt({'schema_version':'1.0.0','status':'FAIL','crash_load_requested':True,
        'crash_outcome_unknown':True,'crash_load_clients':4,'crash_load_operations':32,
        'container':{'password':'not public'},'postgres':{'pid':123}})
    assert value['crash_outcome_unknown'] and 'not OS/power/storage-failure' in value['scope']
    assert 'container' not in value and 'postgres' not in value
    with pytest.raises(d.DrillError): d.public_receipt({'schema_version':'1.0.0','status':'FAIL','crash_load_clients':5})


class LoadSQL:
    """Transactional in-memory SQL boundary; no connect/device/process call."""
    def __init__(self):
        self.operations={}; self.postings={}; self.lock=RLock(); self.active=self.peak=0
        self.serial=1000; self.disconnected=False; self.fail_postings=False; self.insert_attempts=0
    def connect(self,**kwargs):
        assert kwargs['host']=='127.0.0.1' and kwargs['port']!=55432 and kwargs['sslmode']=='verify-full'
        with self.lock:
            self.active+=1; self.peak=max(self.peak,self.active); self.serial+=1
            return LoadConnection(self,self.serial)


class LoadCursor:
    def __init__(self,rows=()): self.rows=list(rows)
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return deepcopy(self.rows)


class LoadConnection:
    def __init__(self,store,ident): self.store=store; self.ident=ident; self.closed=False; self.pending=False
    def __enter__(self): return self
    def __exit__(self,*args): self.rollback(); self.close()
    def close(self):
        with self.store.lock:
            if not self.closed: self.store.active-=1; self.closed=True
    def rollback(self): self.pending=False
    @contextmanager
    def transaction(self):
        s=self.store
        with s.lock:
            before=deepcopy((s.operations,s.postings))
            try: yield
            except BaseException: s.operations,s.postings=before; raise
    def execute(self,query,params=()):
        s=self.store
        if query.startswith('CREATE TABLE'): return LoadCursor()
        if query.startswith('INSERT INTO drill_load_operations'):
            key,sha=params; s.insert_attempts+=1
            if key in s.operations: return LoadCursor()
            s.operations[key]=sha; return LoadCursor([(key,)])
        if query.startswith('SELECT request_hash'): return LoadCursor([(s.operations[params[0]],)])
        if query.startswith('INSERT INTO drill_load_postings'):
            if s.fail_postings: raise d.DrillError('SYNTHETIC_POSTINGS_FAILURE')
            key,amount,other,negative=params; assert key==other
            s.postings[key]=[(1,amount),(2,negative)]; return LoadCursor()
        if query.startswith('SELECT ordinal,amount'): return LoadCursor(s.postings.get(params[0],()))
        if query=='BEGIN': self.pending=True; return LoadCursor()
        if query.startswith('INSERT INTO drill_uncommitted'): assert self.pending; return LoadCursor()
        if query=='SELECT pg_backend_pid()': return LoadCursor([(self.ident,)])
        if query=='SELECT 1':
            if s.disconnected:
                import psycopg
                raise psycopg.OperationalError('synthetic original backend disconnected')
            return LoadCursor([(1,)])
        raise AssertionError('Unexpected fake SQL: '+query)


def test_load_operation_retries_once_without_double_posting_and_rolls_back_partial_failure():
    store=LoadSQL();conn=store.connect(host='127.0.0.1',port=59123,sslmode='verify-full')
    try:
        original=d.workload_operations(NONCE)[0]
        assert d.load_operation(conn,original) and not d.load_operation(conn,original)
        assert len(store.operations)==1 and store.postings[original[0]]==[(1,1),(2,-1)]
        with pytest.raises(d.DrillError,match='CRASH_IDEMPOTENCY_CONFLICT'):
            d.load_operation(conn,(original[0],'f'*64,original[2]))
        before=deepcopy((store.operations,store.postings));store.fail_postings=True
        with pytest.raises(d.DrillError,match='SYNTHETIC_POSTINGS_FAILURE'):
            d.load_operation(conn,d.workload_operations(NONCE)[1])
        assert (store.operations,store.postings)==before
    finally: conn.close()


@pytest.mark.parametrize('actual_disconnect',[True,False])
def test_real_four_threads_fake_sql_bounded_load_requires_original_backend_disconnect(tmp_path,monkeypatch,actual_disconnect):
    import psycopg
    store=LoadSQL();barrier=Barrier(4);(tmp_path/'postgres-password').write_text('synthetic-only')
    monkeypatch.setattr(psycopg,'connect',store.connect)
    def validate(conn):
        if conn.ident>1001: barrier.wait(timeout=2)
    monkeypatch.setattr(d,'validate_load_connection',validate)
    def snapshot(*args):
        with store.lock:
            operations=sorted(store.operations.items())
            postings=sorted((key,i,value)for key,rows in store.postings.items()for i,value in rows)
            return {'ledger_sha256':d.workload_digest(NONCE,operations,postings,[])}
    monkeypatch.setattr(d,'load_snapshot',snapshot)
    load=d.CrashLoad(tmp_path,59123,NONCE)
    try:
        prefix=load.prepared()
        assert len(prefix['ledger_sha256'])==64 and store.peak==4 and store.active==1
        assert len(store.operations)==32 and sum(len(x)for x in store.postings.values())==64
        assert store.insert_attempts==64 and load.pending_backend_pid>0
        store.disconnected=actual_disconnect
        if actual_disconnect: load.disconnected()
        else:
            with pytest.raises(d.DrillError,match='CRASH_PENDING_BACKEND_NOT_DISCONNECTED'): load.disconnected()
    finally: load.close()
    assert store.active==0


@pytest.mark.parametrize('index,value',[(0,'/foreign/data'),(1,'9'),(2,'off'),(3,'off'),(4,'off'),(5,'SQL_ASCII'),(6,'170007')])
def test_actual_load_durability_and_cluster_settings_are_closed_before_any_work(index,value):
    settings=['/encrypted/data','8','on','on','on','UTF8','170006'];settings[index]=value
    class Connection:
        def execute(self,q): return LoadCursor([tuple(settings)]) if q.startswith('SELECT current_setting') else LoadCursor()
    with pytest.raises(d.DrillError,match='CRASH_DURABILITY_SETTINGS'): d.validate_load_connection(Connection())


def test_process_identity_start_ticks_rejects_dead_or_malformed_process(tmp_path):
    root=tmp_path/'123';root.mkdir()
    fields=['S']+['0']*18+['456']
    (root/'stat').write_text('123 (postgres worker) '+' '.join(fields))
    assert d.process_identity(123,tmp_path)=={'pid':123,'start_ticks':456}
    fields[0]='Z';(root/'stat').write_text('123 (postgres) '+' '.join(fields))
    with pytest.raises(d.DrillError,match='PROCESS_IDENTITY'): d.process_identity(123,tmp_path)


def test_reaps_exact_recorded_stopped_postmaster_before_accepting_disappearance(tmp_path,monkeypatch):
    import os
    root=tmp_path/'123';root.mkdir();path=root/'stat'
    fields=['Z',str(os.getpid())]+['0']*17+['456']
    path.write_text('123 (postgres) '+' '.join(fields));calls=[]
    def reap(pid,flags):
        calls.append((pid,flags));path.unlink();return pid,0
    monkeypatch.setattr(d.os,'waitpid',reap)
    assert d.reap_stopped_postgres({'pid':123,'start_ticks':456},tmp_path)
    assert calls==[(123,os.WNOHANG)]
    assert not d.reap_stopped_postgres({'pid':123,'start_ticks':456},tmp_path)
    assert len(calls)==1


@pytest.mark.parametrize('state,parent,ticks',[('S',None,'456'),('Z','999999999','456'),('Z',None,'457'),('X',None,'456')])
def test_reaping_never_accepts_live_foreign_reused_or_unrecorded_process(tmp_path,monkeypatch,state,parent,ticks):
    import os
    root=tmp_path/'123';root.mkdir()
    fields=[state,parent or str(os.getpid())]+['0']*17+[ticks]
    (root/'stat').write_text('123 (postgres) '+' '.join(fields))
    def forbidden(*args):raise AssertionError('must not reap this process')
    monkeypatch.setattr(d.os,'waitpid',forbidden)
    with pytest.raises(d.DrillError,match='CRASH_POSTMASTER_NOT_REAPABLE'):
        d.reap_stopped_postgres({'pid':123,'start_ticks':456},tmp_path)


@pytest.mark.parametrize('result',[0,124,123])
def test_reaping_requires_exact_wait_ack_and_confirmed_process_disappearance(tmp_path,monkeypatch,result):
    import os
    root=tmp_path/'123';root.mkdir();path=root/'stat'
    path.write_text('123 (postgres) '+' '.join(['Z',str(os.getpid())]+['0']*17+['456']))
    monkeypatch.setattr(d.os,'waitpid',lambda *args:(result,0))
    with pytest.raises(d.DrillError,match='CRASH_POSTMASTER_REAP_UNCONFIRMED'):
        d.reap_stopped_postgres({'pid':123,'start_ticks':456},tmp_path)


def test_cleanup_fence_does_not_erase_primary_failure_diagnostic(tmp_path,monkeypatch):
    from types import SimpleNamespace
    real_path=d.Path;packages=tmp_path/'packages';packages.write_text('fixture-package\n')
    devices=tmp_path/'devices';devices.write_text('Block devices:\n253 device-mapper\n')
    def fixture_path(p,*parts):
        if str(p) in {'/tulshe-tool-packages.txt','/etc/alpine-release'}:return packages
        if str(p)=='/proc/devices':return devices
        if str(p).startswith('/dev/mapper/'):return tmp_path/'absent-mapper'
        return real_path(p,*parts)
    monkeypatch.setattr(d,'Path',fixture_path)
    monkeypatch.setattr(d,'validate_base',lambda *args:None)
    monkeypatch.setattr(d,'file_sha',lambda *args:'0'*64)
    monkeypatch.setattr(d,'backing_file',lambda *args:None)
    worker=object.__new__(d.Inner);worker.receipt={};worker.file=tmp_path/'backing';worker.mapper='tulshe-fixture'
    worker.dm_major=253
    worker.run=lambda *args,**kwargs:SimpleNamespace(stdout='fixture')
    worker.loop_inventory=lambda:[];worker.record=lambda *args:None
    def primary():raise d.DrillError('SYNTHETIC_PRIMARY_FAILURE')
    def cleanup():raise d.DrillError('CRASH_RECONCILIATION_REQUIRED')
    worker.attach=primary;worker.close_storage=cleanup
    with pytest.raises(d.DrillError,match='CRASH_RECONCILIATION_REQUIRED'):worker.perform()
    assert worker.receipt['primary_error_code']=='LOOP_KERNEL_UNAVAILABLE'


def test_unknown_crash_outcome_overrides_conflicting_cleanup_claim(monkeypatch,tmp_path):
    row=container(tmp_path,running=False);calls=[]
    monkeypatch.setattr(d,'inspect',lambda kind,ident:row)
    monkeypatch.setattr(d,'docker',lambda args,**kwargs:calls.append(args))
    receipt={'cleanup_complete':True,'crash_outcome_unknown':True,'container_removed':False}
    d.finish_owned(tmp_path,receipt,nonce=NONCE,name='tulshe-luks-pg-'+NONCE,network=NETWORK,
        image=IMAGE,cid=CID,nid=NID,port=59123,network_requested=True,container_requested=True)
    assert not calls and receipt['container_removed'] is False
