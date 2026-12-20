"""CPU fault controls: no Docker daemon, DB, hardware or model is accessed."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os

import pytest

from infra.gpu import private_ltx_rollover as tool, two_a100 as ctl
from infra.gpu.test_two_a100 import world

GPU = 'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'


@pytest.fixture
def cell(world, monkeypatch):
    w = world
    ctl.apply(w['docker'])
    body = ctl.creation_body(tool.KEY, w['rows']['wan'])
    ident = w['docker'].create(ctl.CELLS[tool.KEY].name, body)
    record = {'id': ident, 'image': body['Image'], 'original_id': w['rows']['wan']['Id'],
              'original_name': ctl.CELLS['wan'].name, 'assigned_device': 0,
              'fingerprint': ctl.fingerprint(w['docker'].inspect(ident))}
    applied = json.loads((ctl.STATE / 'applied.json').read_bytes())
    applied['cells'][tool.KEY] = record
    ctl.private(ctl.STATE / 'applied.json', applied)
    # Base fixture intentionally uses open shared parents, like the real app.
    # Only the controller's private GPU0 lock directory must be private.
    (ctl.STATE / 'devices/0').chmod(0o700)
    w['record'] = record
    w['expected'] = tool.digest(tool.packed(record))
    w['original'] = (ctl.STATE / 'applied.json').read_bytes()
    w['events'] = []
    w['docker'].operations.clear()
    w['rows_before'] = deepcopy(w['docker'].rows)
    monkeypatch.setattr(ctl, 'idle', lambda device: w['events'].append(('idle', device)))
    monkeypatch.setattr(ctl, 'drained', lambda device: w['events'].append(('drain', device)))
    from infra.gpu import ltx_campaign_probe as probe
    monkeypatch.setattr(probe, 'verify_physical_uuid', lambda device, uuid: w['events'].append(('uuid', device, uuid)))

    @contextmanager
    def maintenance(device):
        assert device == 0
        parent = ctl.STATE / 'maintenance'
        parent.mkdir(exist_ok=True, mode=0o700)
        path = parent / '0.json'
        raw = tool.packed({'owner': 'a' * 32, 'device': 0, 'profile': ctl.DEFAULT_PROFILE})
        tool.write(path, raw)
        try:
            yield
        finally:
            ctl.require(path.read_bytes() == raw, tool.OWNER_ERROR)
            path.unlink()

    monkeypatch.setattr(ctl, 'admission_maintenance', maintenance)
    return w


def run(w, **kwargs):
    return tool.retire(w['docker'], expected_record_sha256=w['expected'], gpu_uuid=GPU, **kwargs)


def journal(w):
    return tool.operation_directory(w['expected'])


def retained(w):
    assert (ctl.STATE / 'maintenance/0.json').is_file()
    assert (ctl.STATE / 'devices/0/controller.poison').is_file()
    assert not any(op[0] in {'start', 'stop', 'remove', 'create'} for op in w['docker'].operations)


def test_success_removes_only_optional0_record_and_retains_every_original(cell):
    w = cell
    result = run(w)
    expected = json.loads(w['original'])
    del expected['cells'][tool.KEY]
    assert json.loads((ctl.STATE / 'applied.json').read_bytes()) == expected
    assert len(w['docker'].rows) == len(w['rows_before'])
    for ident, row in w['rows_before'].items():
        observed = w['docker'].rows[ident]
        if ident == w['record']['id']:
            assert observed == {**row, 'Name': '/' + result['retired_name']}
        else:
            assert observed == row
    assert w['docker'].operations == [('rename', w['record']['id'], result['retired_name'])]
    assert result['model_starts'] == result['model_stops'] == result['container_removals'] == result['gpu4_mutations'] == 0
    assert result['physical_drain_verified'] is True
    assert not (ctl.STATE / 'maintenance/0.json').exists()
    assert not (ctl.STATE / 'devices/0/controller.poison').exists()
    assert (journal(w) / 'original-applied.json').read_bytes() == w['original']
    assert set(p.name for p in journal(w).iterdir()) == {
        'original-applied.json', 'intent.json', 'rename-sent.json', 'renamed.json', 'receipt.json'}
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in journal(w).iterdir())
    assert all(event[1] == 0 for event in w['events'])


def test_durable_intent_and_rename_sent_exist_before_only_docker_mutation(cell, monkeypatch):
    w = cell
    original = w['docker'].rename
    def rename(ident, name):
        intent = json.loads(tool.read(journal(w) / 'intent.json'))
        sent = json.loads(tool.read(journal(w) / 'rename-sent.json'))
        assert sent['intent_sha256'] == tool.digest(tool.packed(intent))
        assert tool.read(journal(w) / 'original-applied.json') == w['original']
        assert (ctl.STATE / 'maintenance/0.json').read_bytes().endswith(b'\n')
        original(ident, name)
    monkeypatch.setattr(w['docker'], 'rename', rename)
    run(w)


@pytest.mark.parametrize('damage', ['wrong-sha', 'record-device', 'running', 'paused', 'pid', 'image', 'fingerprint', 'canonical'])
def test_changed_identity_or_not_cold_blocks_before_namespace_or_rename(cell, damage):
    w = cell
    row = w['docker'].rows[w['record']['id']]
    if damage == 'wrong-sha':
        w['expected'] = 'f' * 64
    elif damage == 'record-device':
        value = json.loads(w['original']); value['cells'][tool.KEY]['assigned_device'] = 4
        ctl.private(ctl.STATE / 'applied.json', value)
    elif damage == 'running': row['State']['Running'] = True
    elif damage == 'paused': row['State']['Paused'] = True
    elif damage == 'pid': row['State']['Pid'] = 123
    elif damage == 'image': row['Image'] = 'sha256:' + 'f' * 64
    elif damage == 'fingerprint': row['Config']['User'] = '1002:1002'
    else: row['Name'] = '/changed'
    with pytest.raises((ValueError, RuntimeError)):
        run(w)
    assert w['docker'].operations == []
    assert not journal(w).exists()


@pytest.mark.parametrize('kind', ['file', 'empty-directory', 'partial-intent', 'success'])
def test_any_original_namespace_is_status_only_never_replayed(cell, kind):
    w = cell
    if kind == 'success':
        run(w)
        w['docker'].operations.clear()
    else:
        journal(w).parent.mkdir(mode=0o700)
        if kind == 'file': journal(w).write_bytes(b'old')
        else:
            journal(w).mkdir(mode=0o700)
            if kind == 'partial-intent': (journal(w) / 'intent.json').write_bytes(b'{')
    with pytest.raises(tool.StatusOnly, match='ORIGINAL_NAMESPACE_EXISTS'):
        run(w)
    assert w['docker'].operations == []


@pytest.mark.parametrize('failure', ['idle', 'drain', 'uuid', 'owned-warm', 'unknown-owned', 'gpu0-fault'])
def test_preflight_rejection_keeps_original_and_does_not_fence_or_claim(cell, monkeypatch, failure):
    w = cell
    if failure in {'idle', 'drain'}:
        monkeypatch.setattr(ctl, 'drained' if failure == 'drain' else 'idle',
                            lambda *_: (_ for _ in ()).throw(RuntimeError('blocked')))
    elif failure == 'uuid':
        from infra.gpu import ltx_campaign_probe
        monkeypatch.setattr(ltx_campaign_probe, 'verify_physical_uuid', lambda *_: (_ for _ in ()).throw(ValueError('uuid')))
    elif failure == 'owned-warm':
        value = json.loads(w['original']); w['docker'].rows[value['cells']['research']['id']]['State']['Running'] = True
    elif failure == 'unknown-owned':
        row = deepcopy(w['docker'].rows[w['record']['id']]);row['Id'] = 'e' * 64
        row['Name'] = '/' + ctl.CELLS['zimage'].name; w['docker'].rows[row['Id']] = row
    else:
        ctl.fence_controller(0, {'reason': 'existing'})
    with pytest.raises((ValueError, RuntimeError)):
        run(w)
    assert w['docker'].operations == []
    assert (ctl.STATE / 'applied.json').read_bytes() == w['original']
    assert not journal(w).exists()
    assert not (ctl.STATE / 'maintenance/0.json').exists()


@pytest.mark.parametrize('where', ['before', 'after'])
def test_lost_rename_ack_retains_container_files_applied_and_admission(cell, where):
    w = cell
    w['docker'].fail_rename = (1, where)
    with pytest.raises(tool.StatusOnly): run(w)
    assert (ctl.STATE / 'applied.json').read_bytes() == w['original']
    assert (journal(w) / 'rename-sent.json').is_file()
    assert not (journal(w) / 'receipt.json').exists()
    assert w['record']['id'] in w['docker'].rows
    retained(w)
    with pytest.raises(tool.StatusOnly, match='ORIGINAL_NAMESPACE_EXISTS'): run(w)
    assert len(w['docker'].operations) == 1


@pytest.mark.parametrize('point', ['journal', 'applied-cas', 'replace-before', 'replace-after', 'receipt', 'final-drain', 'release'])
def test_post_intent_failures_always_retain_admission_without_rollback(cell, monkeypatch, point):
    w = cell
    if point in {'journal', 'receipt'}:
        original = tool.write
        def write(path, content):
            if path.name == ('intent.json' if point == 'journal' else 'receipt.json'):
                raise OSError('synthetic durability failure')
            return original(path, content)
        monkeypatch.setattr(tool, 'write', write)
    elif point == 'applied-cas':
        original = w['docker'].rename
        def rename(ident, name):
            original(ident, name)
            changed = json.loads(w['original']);changed['unrelated'] = 'concurrent'
            ctl.private(ctl.STATE / 'applied.json', changed)
        monkeypatch.setattr(w['docker'], 'rename', rename)
    elif point.startswith('replace-'):
        original = tool.os.replace
        def replace(source, target):
            if point == 'replace-after': original(source, target)
            raise OSError('lost replace ack')
        monkeypatch.setattr(tool.os, 'replace', replace)
    elif point == 'final-drain':
        count = [0]
        def drain(device):
            count[0] += 1
            if count[0] >= 3: raise RuntimeError('foreign context race')
        monkeypatch.setattr(ctl, 'drained', drain)
    else:
        def release(self):
            self.path.unlink()
            raise OSError('lost directory fsync ack')
        monkeypatch.setattr(tool.Marker, 'release', release)
    with pytest.raises(tool.StatusOnly): run(w)
    retained(w)
    assert (journal(w) / 'original-applied.json').read_bytes() == w['original']
    assert w['record']['id'] in w['docker'].rows
    assert not any(op[0] != 'rename' for op in w['docker'].operations)


def test_failed_fault_write_still_retains_original_maintenance_marker(cell, monkeypatch):
    w = cell
    w['docker'].fail_rename = (1, 'after')
    monkeypatch.setattr(ctl, 'fence_controller', lambda *_: (_ for _ in ()).throw(OSError('fault fsync failed')))
    with pytest.raises(tool.StatusOnly): run(w)
    assert (ctl.STATE / 'maintenance/0.json').read_bytes().endswith(b'\n')
    assert not (ctl.STATE / 'devices/0/controller.poison').exists()


def test_existing_gpu4_fault_and_all_gpu4_state_are_untouched(cell):
    w = cell
    ctl.fence_controller(4, {'reason': 'original GPU4 fault'})
    before = (ctl.STATE / 'devices/4/controller.poison').read_bytes()
    run(w)
    assert (ctl.STATE / 'devices/4/controller.poison').read_bytes() == before


def test_source_change_after_intent_blocks_rename_and_retains_evidence(cell, monkeypatch):
    w = cell; calls = [0]
    def sources():
        calls[0] += 1
        return {'helper': 'a' * 64 if calls[0] == 1 else 'b' * 64}
    monkeypatch.setattr(tool, 'sources', sources)
    with pytest.raises(tool.StatusOnly): run(w)
    assert w['docker'].operations == []
    retained(w)


@pytest.mark.parametrize('kind', ['fifo', 'symlink', 'hardlink'])
def test_fifo_symlink_or_hardlinked_applied_is_rejected_without_blocking(cell, tmp_path, kind):
    w = cell
    target = ctl.STATE / 'applied.json'; target.unlink()
    if kind == 'fifo': os.mkfifo(target, 0o600)
    else:
        other = tmp_path / 'other.json'; other.write_bytes(w['original']); other.chmod(0o600)
        if kind == 'symlink': target.symlink_to(other)
        else: os.link(other, target)
    with pytest.raises(ValueError, match='PRIVATE_FILE|ROLLOVER_PATH'): run(w)
    assert w['docker'].operations == []


def test_replaced_maintenance_owner_is_never_unlinked_or_overwritten(cell, monkeypatch):
    w = cell
    original = tool.replace_applied
    replacement = tool.packed({'owner': 'b' * 32, 'device': 0, 'profile': ctl.DEFAULT_PROFILE})
    def publish(*args):
        original(*args)
        marker = ctl.STATE / 'maintenance/0.json'
        marker.unlink(); tool.write(marker, replacement)
    monkeypatch.setattr(tool, 'replace_applied', publish)
    with pytest.raises(tool.StatusOnly): run(w)
    assert (ctl.STATE / 'maintenance/0.json').read_bytes() == replacement
    retained(w)


def test_existing_gpu0_fault_is_preserved_if_added_after_intent(cell, monkeypatch):
    w = cell
    original = w['docker'].rename
    def rename(*args):
        original(*args)
        ctl.fence_controller(0, {'reason': 'independent original fault'})
    monkeypatch.setattr(w['docker'], 'rename', rename)
    with pytest.raises(tool.StatusOnly): run(w)
    assert json.loads((ctl.STATE / 'devices/0/controller.poison').read_bytes()) == {'reason': 'independent original fault'}
    retained(w)


def test_gpu_mutex_owned_elsewhere_blocks_before_admission_or_journal(cell):
    import fcntl
    w = cell
    descriptor = os.open(ctl.STATE / 'devices/0/gpu0.lock', os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError): run(w)
    finally:
        os.close(descriptor)
    assert w['docker'].operations == []
    assert not journal(w).exists()
    assert not (ctl.STATE / 'maintenance/0.json').exists()


@pytest.mark.parametrize('expected', [None, True, '', 'z' * 64, 'a' * 63, '../unsafe'])
def test_expected_record_sha_is_strict(expected):
    with pytest.raises(ValueError, match='EXPECTED_RECORD_SHA256'):
        tool.operation_directory(expected)
