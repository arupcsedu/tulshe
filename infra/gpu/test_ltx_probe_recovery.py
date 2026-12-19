"""CPU-only restoration custody tests; no deployment or GPU calls are permitted."""
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import ltx_probe_recovery as recovery


def put(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else recovery.packed(value))
    path.chmod(0o600)
    return recovery._sha(path.read_bytes())


class World:
    def __init__(self, tmp_path, monkeypatch):
        self.area = tmp_path
        self.events = []
        self.contexts = []
        self.foreign = []
        self.running = False
        self.exclusive = False
        self.maintenance = False
        self.free = 73728
        self.active_error = None
        self.driver_live = False
        self.uuid = recovery.GPU_UUID
        self.deployment = tmp_path / 'deployment'
        self.q = self.deployment / '.data/qualification'
        self.original = self.q / 'resources/s07'
        self.root = self.q / ('original-profile-recovery-' + recovery.ACTION[-16:])
        self.fault = self.deployment / '.data/two-a100/devices/4/controller.poison'
        self.record = {'id': 'a' * 64, 'image': 'sha256:' + 'b' * 64,
                       'fingerprint': 'c' * 64, 'assigned_device': 4,
                       'original_id': 'd' * 64, 'original_name': 'synthetic-original'}
        self.source = tmp_path / 'source'
        for name in recovery.REQUIRED_SOURCES:
            put(self.source / name, b'# synthetic source pin, never executed\n')
        monkeypatch.setattr(recovery, 'SOURCE_ROOT', self.source)
        self.sources = {name: recovery._sha((self.source / name).read_bytes())
                        for name in recovery.REQUIRED_SOURCES}
        self.original.mkdir(parents=True, mode=0o700)
        (self.original / 'output').mkdir(mode=0o700)
        intent = {'native_action_id': recovery.ACTION, 'device': 4, 'gpu_uuid': recovery.GPU_UUID,
                  'qualification_only': True}
        intent_sha = put(self.original / 'inputs/intent.json', intent)
        self.original_files = {'inputs/intent.json': intent_sha}
        failure = {'native_action_id': recovery.ACTION, 'intent_sha256': intent_sha,
                   'start_sent': False, 'container_id': None,
                   'error_code': 'PROBE_PREPARATION_DRAIN_UNCONFIRMED',
                   'stage': 'preparation_drain_wait', 'peer_eviction_sent': True,
                   'prior_drain_confirmed': False, 'prior_profile_restored': False}
        custody = {'native_action_id': recovery.ACTION, 'intent_sha256': intent_sha,
                   'prior_profile': recovery.PROFILE, 'prior_record': self.record,
                   'container_name': 'tulshe-kubric-probe-' + recovery.ACTION[-16:]}
        for name, value in [('host-failure.json', failure), ('custody-intent.json', custody),
                            ('dataset-input-cleanup.json', {'snapshot_removed': True})]:
            self.original_files[name] = put(self.original / name, value)
        put(self.deployment / '.data/two-a100/applied.json', {})
        put(self.fault, recovery.packed(recovery.FAULT) + b'\n')
        self.q.chmod(0o700)
        self.plan_path = self.q / 'recovery-plan.json'
        self.raw_plan = {'schema_version': recovery.SCHEMA + '-plan-v1',
                         'deployment_root': str(self.deployment),
                         'original_operation_dir': str(self.original),
                         'recovery_root': str(self.root),
                         'legacy_reconciliation_root': str(self.q),
                         'native_action_id': recovery.ACTION, 'device': 4,
                         'gpu_uuid': recovery.GPU_UUID, 'prior_profile': recovery.PROFILE,
                         'prior_record': self.record, 'original_files': self.original_files,
                         'fault_bytes_hex': (recovery.packed(recovery.FAULT) + b'\n').hex(),
                         'fault_sha256': recovery._sha(self.fault.read_bytes()), 'sources': self.sources}
        self.save_plan()
        self.docker = SimpleNamespace(client=SimpleNamespace(close=lambda: self.events.append('close')),
                                      call=self.inventory, inspect=self.inspect)
        self.gpu = SimpleNamespace(Docker=lambda: self.docker, exclusive=self.lock,
            admission_maintenance=self.maintain, applied=self.applied,
            attest_clone=self.attest, fingerprint=lambda row: row['fingerprint'],
            CELLS={recovery.PROFILE: SimpleNamespace(device=4)},
            foreign_allocations=lambda *_: self.foreign,
            drained=self.drained, hardware=lambda device: self.free,
            assert_activation_faults_clear=lambda device: None,
            activate_owned=self.activate, fence_controller=self.fence)
        monkeypatch.setattr(recovery, '_deployment', lambda plan: self.gpu)
        monkeypatch.setattr(recovery, '_physical_contexts', self.physical)
        monkeypatch.setattr(recovery, '_uuid', lambda: self.uuid)
        monkeypatch.setattr(recovery, '_driver_absent', self.driver)

    def save_plan(self):
        self.pin = put(self.plan_path, self.raw_plan)
        self.plan = recovery.validate_plan(self.plan_path, self.pin)

    def attempt(self, name='window2'):
        return self.root / 'attempts' / name

    def inventory(self, method, path, **kwargs):
        assert method == 'GET'
        return []

    def inspect(self, name):
        if name == self.record['id']:
            return {'Id': self.record['id'], 'Image': self.record['image'],
                    'fingerprint': self.record['fingerprint'], 'State': {'Running': self.running}}
        return None

    def applied(self, docker):
        return {'cells': {recovery.PROFILE: self.record.copy()}}

    def attest(self, profile, row, record):
        assert profile == recovery.PROFILE and row['Id'] == record['id']
        self.events.append('attest')

    @contextmanager
    def lock(self):
        assert not self.exclusive
        self.exclusive = True
        self.events.append('locked')
        try:
            yield
        finally:
            self.events.append('unlocked')
            self.exclusive = False

    @contextmanager
    def maintain(self, device):
        assert self.exclusive and device == 4 and not self.maintenance
        self.maintenance = True
        self.events.append('maintenance')
        marker = self.deployment / '.data/two-a100/maintenance/4.json'
        raw = recovery.packed({'device': 4, 'owner': 'f' * 32, 'profile': 'synthetic'})
        put(marker, raw)
        try:
            yield
        finally:
            self.maintenance = False
            # Exact cleanup contract of two_a100.admission_maintenance.
            if marker.read_bytes() != raw:
                self.events.append('retained')
                raise RuntimeError(recovery.MAINTENANCE_OWNER_ERROR)
            marker.unlink()
            self.events.append('release')

    def physical(self):
        self.events.append('physical')
        return self.contexts.copy()

    def driver(self, original):
        assert original == self.original
        recovery.require(not self.driver_live, 'RECOVERY_ORIGINAL_DRIVER_LIVE')

    def drained(self, device):
        assert device == 4
        self.events.append('drained')
        if self.contexts:
            raise RuntimeError('physical contexts appeared')

    def activate(self, docker, profile, deployed):
        assert profile == recovery.PROFILE and self.exclusive and self.maintenance
        assert not self.fault.exists()
        self.events.append('activate')
        if self.active_error:
            raise self.active_error
        self.running = True

    def fence(self, device, value):
        assert device == 4 and value == recovery.FAULT
        self.events.append('fence')
        if not self.fault.exists():
            put(self.fault, recovery.packed(value) + b'\n')


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def exit_index(world):
    return world.events.index('retained' if 'retained' in world.events else 'release')


def test_import_has_no_runtime_side_effects(monkeypatch):
    monkeypatch.setattr(recovery.subprocess, 'check_output', lambda *_args, **_kwargs:
                        pytest.fail('import must not call runtime'))
    module_path = Path(recovery.__file__)
    spec = importlib.util.spec_from_file_location('recovery_import_only', module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.ACTION == recovery.ACTION


def test_valid_plan_and_readonly_ready_does_not_make_evidence(world):
    result = recovery.check(world.plan)
    assert result['status'] == 'ready' and result['new_training_requests'] == 0
    assert not world.root.exists() and world.fault.exists()
    assert 'activate' not in world.events and 'locked' not in world.events


def test_foreign_contexts_do_not_consume_attempt_or_clear_fault(world):
    world.contexts = [123, 124, 125]
    assert recovery.check(world.plan)['physical_context_count'] == 3
    result = recovery.reconcile(world.plan, world.attempt())
    assert result['status'] == 'blocked_foreign'
    assert not world.root.exists() and world.fault.exists()
    assert 'activate' not in world.events


def test_foreign_docker_allocation_blocks_even_when_physical_empty(world):
    world.foreign = ['foreign-worker']
    assert recovery.check(world.plan)['blocker'] == 'foreign_docker_allocation'
    assert not world.root.exists() and 'physical' not in world.events


def test_restore_once_and_later_actual_idempotent_check(world):
    old_timeout = world.q / 's07-reconciliation-blocked.json'
    old_hash = put(old_timeout, {'status': 'blocked_by_foreign_gpu4_contexts'})
    result = recovery.reconcile(world.plan, world.attempt())
    assert result['status'] == 'restored' and result['original_profile_restored'] is True
    assert result['original_optimizer_updates'] == result['new_training_requests'] == 0
    assert world.running and not world.fault.exists()
    assert world.events.index('locked') < world.events.index('maintenance') < world.events.index('activate')
    assert world.events.index('activate') < exit_index(world) < world.events.index('unlocked')
    assert recovery.check(world.plan)['status'] == 'already_restored'
    result2 = recovery.reconcile(world.plan, world.attempt('window3'))
    assert result2['status'] == 'already_restored'
    assert not world.attempt('window3').exists() and world.events.count('activate') == 1
    assert recovery._sha(old_timeout.read_bytes()) == old_hash


def test_same_attempt_cannot_be_used_again(world):
    recovery.reconcile(world.plan, world.attempt())
    with pytest.raises(ValueError, match='RECOVERY_ATTEMPT_EXISTS'):
        recovery.reconcile(world.plan, world.attempt())
    assert world.events.count('activate') == 1


@pytest.mark.parametrize('legacy', ['intent', 'receipt', 'failed'])
def test_legacy_restore_evidence_is_status_only(world, legacy):
    put(world.q / ('s07-reconciliation-' + legacy + '.json'), {})
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert recovery.reconcile(world.plan, world.attempt())['status'] == 'status_only'
    assert not world.root.exists() and 'activate' not in world.events


def test_unresolved_stable_intent_blocks_every_later_attempt(world):
    put(world.root / 'restore-intent.json', {'partial': True})
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert recovery.reconcile(world.plan, world.attempt('later'))['status'] == 'status_only'
    assert not world.attempt('later').exists() and world.fault.exists()


@pytest.mark.parametrize('partial', ['empty-directory', 'attempt-intent', 'partial-intent'])
def test_crash_in_partial_attempt_namespace_blocks_new_window(world, partial):
    prior = world.attempt('crashed-window')
    prior.mkdir(mode=0o700, parents=True)
    world.root.chmod(0o700); prior.parent.chmod(0o700)
    if partial == 'attempt-intent':
        put(prior / 'intent.json', {'plan_sha256': world.pin})
    elif partial == 'partial-intent':
        put(prior / 'intent.json', b'{')
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert recovery.reconcile(world.plan, world.attempt('new-window'))['status'] == 'status_only'
    assert not world.attempt('new-window').exists() and world.fault.exists()
    assert 'activate' not in world.events


def test_a_new_plan_cannot_move_the_stable_original_custody(world):
    world.raw_plan['recovery_root'] = str(world.q / 'fresh-namespace')
    with pytest.raises(ValueError, match='RECOVERY_NAMESPACE'):
        world.save_plan()


def test_activation_failure_refences_before_maintenance_release(world):
    world.active_error = RuntimeError('synthetic activation failure')
    with pytest.raises(RuntimeError):
        recovery.reconcile(world.plan, world.attempt())
    assert world.events.index('fence') < exit_index(world)
    assert world.fault.exists() and (world.root / 'restore-failure.json').exists()
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert recovery.reconcile(world.plan, world.attempt('another'))['status'] == 'status_only'
    assert world.events.count('activate') == 1


def test_directory_fsync_failure_after_fault_unlink_refences(world, monkeypatch):
    original = recovery.os.fsync
    def fsync(descriptor):
        if not world.fault.exists() and 'activate' not in world.events:
            raise OSError('synthetic fault-unlink fsync error')
        return original(descriptor)
    monkeypatch.setattr(recovery.os, 'fsync', fsync)
    with pytest.raises(OSError):
        recovery.reconcile(world.plan, world.attempt())
    assert world.fault.exists() and 'activate' not in world.events
    assert world.events.index('fence') < exit_index(world)


def test_stable_intent_fsync_failure_never_starts_and_is_status_only(world, monkeypatch):
    original = recovery._write
    def write(path, value):
        original(path, value)
        if path == world.root / 'restore-intent.json':
            raise OSError('synthetic durable-intent acknowledgement loss')
    monkeypatch.setattr(recovery, '_write', write)
    with pytest.raises(OSError):
        recovery.reconcile(world.plan, world.attempt())
    assert world.fault.exists() and 'activate' not in world.events
    assert recovery.check(world.plan)['status'] == 'status_only'


def test_final_receipt_write_failure_refences_running_original_and_never_restarts(world, monkeypatch):
    original = recovery._write
    def write(path, value):
        if path == world.root / 'restore-receipt.json':
            raise OSError('synthetic receipt failure')
        original(path, value)
    monkeypatch.setattr(recovery, '_write', write)
    with pytest.raises(OSError):
        recovery.reconcile(world.plan, world.attempt())
    assert world.running and world.fault.exists()
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert world.events.count('activate') == 1


def test_controller_activation_fault_is_preserved_with_exact_hash(world):
    new_fault = recovery.packed({'reason': 'activation-drain-uncertain', 'device': 4}) + b'\n'
    def failed_activation(*args):
        world.events.append('activate')
        put(world.fault, new_fault)
        raise RuntimeError('controller-created fault')
    world.gpu.activate_owned = failed_activation
    with pytest.raises(RuntimeError): recovery.reconcile(world.plan, world.attempt())
    assert world.fault.read_bytes() == new_fault
    failure = json.loads((world.root / 'restore-failure.json').read_bytes())
    assert failure['durable_fault_sha256'] == recovery._sha(new_fault)
    assert failure['durable_fault_is_original'] is False
    assert world.events.index('fence') < exit_index(world)


def test_failed_refence_keeps_armed_maintenance_and_status_only(world):
    world.active_error = RuntimeError('activation uncertainty')
    def broken_fence(*args):
        world.events.append('failed-fence')
        raise OSError('cannot recreate durable controller fault')
    world.gpu.fence_controller = broken_fence
    with pytest.raises(OSError): recovery.reconcile(world.plan, world.attempt())
    marker = world.deployment / '.data/two-a100/maintenance/4.json'
    assert marker.exists() and marker.read_bytes().endswith(b'\n')
    assert not world.fault.exists() and 'release' not in world.events
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert world.events.count('activate') == 1


def test_marker_release_failure_after_success_refences_and_is_status_only(world, monkeypatch):
    def release(custody):
        raise OSError('marker release failure after committed success')
    monkeypatch.setattr(recovery._MaintenanceCustody, 'release_completed', release)
    with pytest.raises(OSError): recovery.reconcile(world.plan, world.attempt())
    assert world.running and world.fault.exists()
    assert (world.root / 'restore-receipt.json').exists()
    assert (world.root / 'restore-failure.json').exists()
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert 'release' not in world.events


def test_marker_release_and_failed_refence_retain_original_padding(world, monkeypatch):
    def release(custody):
        raise OSError('marker release unavailable after committed receipt')
    def broken_fence(*args):
        raise OSError('durable fault creation unavailable')
    monkeypatch.setattr(recovery._MaintenanceCustody, 'release_completed', release)
    world.gpu.fence_controller = broken_fence
    with pytest.raises(OSError): recovery.reconcile(world.plan, world.attempt())
    marker = world.deployment / '.data/two-a100/maintenance/4.json'
    assert world.running and not world.fault.exists()
    assert marker.exists() and marker.read_bytes().endswith(b'\n')
    assert (world.root / 'restore-receipt.json').exists()
    assert (world.root / 'restore-failure-intent.json').exists()
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert 'release' not in world.events and world.events.count('activate') == 1


def test_final_marker_unlink_fsync_and_refence_failure_recreate_only_owned_retention(world, monkeypatch):
    marker = world.deployment / '.data/two-a100/maintenance/4.json'
    original_fsync = recovery.os.fsync
    failed = []
    def fsync(descriptor):
        if (world.root / 'restore-receipt.json').exists() and not marker.exists() and not failed:
            failed.append(True)
            raise OSError('lost final marker unlink acknowledgement')
        return original_fsync(descriptor)
    def broken_fence(*args): raise OSError('cannot recreate controller fault')
    monkeypatch.setattr(recovery.os, 'fsync', fsync)
    world.gpu.fence_controller = broken_fence
    with pytest.raises(OSError): recovery.reconcile(world.plan, world.attempt())
    assert failed and marker.exists() and marker.read_bytes().endswith(b'\n')
    assert world.running and not world.fault.exists()
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert world.events.count('activate') == 1


def test_same_inode_marker_change_between_byte_check_and_unlink_is_retained(world, monkeypatch):
    original = recovery._MaintenanceCustody.padded
    calls = []
    marker = world.deployment / '.data/two-a100/maintenance/4.json'
    changed = recovery.packed({'owner': '2' * 32, 'device': 4, 'profile': 'new-owner'})
    def padded(custody):
        result = original(custody)
        calls.append(True)
        if len(calls) == 2:
            put(marker, changed)  # write_bytes retains the inode.
        return result
    monkeypatch.setattr(recovery._MaintenanceCustody, 'padded', padded)
    with pytest.raises(ValueError): recovery.reconcile(world.plan, world.attempt())
    assert len(calls) == 2 and marker.read_bytes() == changed
    assert world.fault.exists() and recovery.check(world.plan)['status'] == 'status_only'


def test_unknown_maintenance_exit_error_is_never_treated_as_expected_retention(world):
    original = world.gpu.admission_maintenance
    @contextmanager
    def maintain(device):
        try:
            with original(device): yield
        except RuntimeError as error:
            if str(error) == recovery.MAINTENANCE_OWNER_ERROR:
                raise RuntimeError('different cleanup failure')
            raise
    world.gpu.admission_maintenance = maintain
    with pytest.raises(RuntimeError, match='different cleanup failure'):
        recovery.reconcile(world.plan, world.attempt())
    assert world.fault.exists() and recovery.check(world.plan)['status'] == 'status_only'
    assert (world.deployment / '.data/two-a100/maintenance/4.json').exists()


def test_replacement_maintenance_owner_is_never_modified(world, monkeypatch):
    original_activate = world.gpu.activate_owned
    replacement = recovery.packed({'owner': '1' * 32, 'device': 4, 'profile': 'different-owner'})
    marker = world.deployment / '.data/two-a100/maintenance/4.json'
    def activate(*args):
        original_activate(*args)
        marker.unlink()
        put(marker, replacement)
    world.gpu.activate_owned = activate
    with pytest.raises(RuntimeError): recovery.reconcile(world.plan, world.attempt())
    assert marker.read_bytes() == replacement and world.fault.exists()
    assert recovery.check(world.plan)['status'] == 'status_only'
    assert 'release' not in world.events


@pytest.mark.parametrize('changed', ['source', 'original', 'fault', 'fingerprint', 'label'])
def test_changes_after_durable_intent_fail_closed(world, monkeypatch, changed):
    original_write = recovery._write
    def write(path, value):
        original_write(path, value)
        if path == world.root / 'restore-intent.json':
            if changed == 'source': put(world.source / 'infra/gpu/two_a100.py', b'# changed\n')
            elif changed == 'original': put(world.original / 'host-failure.json', {})
            elif changed == 'fault': put(world.fault, b'new-owner-fault\n')
            elif changed == 'fingerprint': world.gpu.fingerprint = lambda row: 'e' * 64
            else:
                world.docker.call = lambda *_args, **_kwargs: [
                    {'Labels': {'com.tulshe.ltx-campaign-probe': recovery.ACTION}}]
    monkeypatch.setattr(recovery, '_write', write)
    with pytest.raises(ValueError): recovery.reconcile(world.plan, world.attempt())
    assert world.fault.exists() and 'activate' not in world.events
    assert (world.root / 'restore-failure.json').exists()
    if changed == 'fault': assert world.fault.read_bytes() == b'new-owner-fault\n'
    assert world.events.index('fence') < exit_index(world)


def test_cancellation_after_intent_refences_without_retry(world):
    world.active_error = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt): recovery.reconcile(world.plan, world.attempt())
    assert world.fault.exists() and recovery.check(world.plan)['status'] == 'status_only'
    assert world.events.index('fence') < exit_index(world)


def test_foreign_context_appearing_after_intent_keeps_fence_and_no_activation(world, monkeypatch):
    calls = []
    def physical():
        calls.append(True)
        return [] if len(calls) == 1 else [901]
    monkeypatch.setattr(recovery, '_physical_contexts', physical)
    with pytest.raises(ValueError, match='RECOVERY_PHYSICAL_RACE'):
        recovery.reconcile(world.plan, world.attempt())
    assert world.fault.exists() and 'activate' not in world.events
    assert recovery.check(world.plan)['status'] == 'status_only'


def test_strict_second_drain_rejects_race_before_any_intent(world):
    world.gpu.drained = lambda device: (_ for _ in ()).throw(RuntimeError('race'))
    with pytest.raises(RuntimeError):
        recovery.reconcile(world.plan, world.attempt())
    assert not world.root.exists() and world.fault.exists() and 'activate' not in world.events


@pytest.mark.parametrize('kind', ['source', 'original', 'plan', 'object'])
def test_changed_pin_or_proof_never_reaches_runtime(world, monkeypatch, kind):
    if kind == 'source':
        put(world.source / 'infra/gpu/two_a100.py', b'# changed source\n')
    elif kind == 'original':
        put(world.original / 'host-failure.json', {'start_sent': True})
    elif kind == 'plan':
        value = world.raw_plan.copy(); value['device'] = 0; put(world.plan_path, value)
    else:
        world.plan = {**world.plan, 'device': 0}
    monkeypatch.setattr(recovery, '_deployment', lambda plan: pytest.fail('runtime must not be reached'))
    with pytest.raises(ValueError):
        recovery.check(world.plan)
    assert world.fault.exists() and not world.root.exists()


@pytest.mark.parametrize('mutation', ['device', 'action', 'uuid', 'profile', 'fault', 'record'])
def test_even_rehashed_plan_cannot_expand_authorized_case(world, mutation):
    if mutation == 'device': world.raw_plan['device'] = 0
    elif mutation == 'action': world.raw_plan['native_action_id'] = 'other'
    elif mutation == 'uuid': world.raw_plan['gpu_uuid'] = 'GPU-other'
    elif mutation == 'profile': world.raw_plan['prior_profile'] = 'music'
    elif mutation == 'fault': world.raw_plan['fault_bytes_hex'] = b'other'.hex()
    else: world.raw_plan['prior_record'] = {**world.record, 'id': 'e' * 64}
    with pytest.raises(ValueError):
        world.save_plan()


@pytest.mark.parametrize('target', ['plan', 'fault', 'original', 'attempt-parent'])
def test_symlinks_do_not_grant_restore(world, target):
    if target == 'plan':
        moved = world.plan_path.with_suffix('.original'); world.plan_path.rename(moved)
        world.plan_path.symlink_to(moved)
        with pytest.raises(ValueError): recovery.check(world.plan)
    elif target == 'fault':
        moved = world.fault.with_suffix('.original'); world.fault.rename(moved)
        world.fault.symlink_to(moved)
        assert recovery.check(world.plan)['status'] == 'blocked'
    elif target == 'original':
        path = world.original / 'host-failure.json'; moved = path.with_suffix('.original')
        path.rename(moved); path.symlink_to(moved)
        with pytest.raises(ValueError): recovery.check(world.plan)
    else:
        world.root.mkdir(mode=0o700); (world.root / 'attempts').symlink_to(world.q, target_is_directory=True)
        with pytest.raises(ValueError): recovery.reconcile(world.plan, world.attempt())
    assert 'activate' not in world.events


@pytest.mark.parametrize('problem', ['fault', 'driver', 'uuid', 'memory', 'owned-running', 'label', 'name'])
def test_readiness_fail_closed(world, problem):
    if problem == 'fault': put(world.fault, b'changed fault')
    elif problem == 'driver': world.driver_live = True
    elif problem == 'uuid': world.uuid = 'GPU-other'
    elif problem == 'memory': world.free = 73727
    elif problem == 'owned-running': world.running = True
    elif problem == 'label':
        world.docker.call = lambda *_args, **_kwargs: [{'Labels': {'com.tulshe.ltx-campaign-probe': recovery.ACTION}}]
    else:
        original = world.docker.inspect
        world.docker.inspect = lambda name: {} if name.startswith('tulshe-kubric-probe-') else original(name)
    assert recovery.check(world.plan)['status'] == 'blocked'
    assert 'activate' not in world.events and not world.root.exists()


def test_receipt_is_not_success_when_original_is_stopped_or_fenced(world):
    recovery.reconcile(world.plan, world.attempt())
    world.running = False
    assert recovery.check(world.plan)['status'] == 'blocked'
    world.running = True
    put(world.fault, recovery.packed(recovery.FAULT) + b'\n')
    assert recovery.check(world.plan)['status'] == 'blocked'
    assert world.events.count('activate') == 1


def test_success_receipt_with_retained_maintenance_is_blocked(world):
    recovery.reconcile(world.plan, world.attempt())
    put(world.deployment / '.data/two-a100/maintenance/4.json', {'owner': 'another-owner'})
    assert recovery.check(world.plan)['status'] == 'blocked'
    assert world.events.count('activate') == 1


def test_success_receipt_with_an_extra_partial_attempt_is_not_accepted(world):
    recovery.reconcile(world.plan, world.attempt())
    world.attempt('unexplained').mkdir(mode=0o700)
    assert recovery.check(world.plan)['status'] == 'blocked'
    assert world.events.count('activate') == 1


@pytest.mark.parametrize('tamper', ['false-flags', 'attempt-mismatch', 'boolean-zero'])
def test_rehashed_receipt_must_preserve_semantics_and_agree_with_attempt(world, tamper):
    recovery.reconcile(world.plan, world.attempt())
    receipt_path = world.root / 'restore-receipt.json'
    receipt = json.loads(receipt_path.read_bytes())
    attempt_path = world.attempt() / 'receipt.json'
    if tamper == 'false-flags':
        receipt['no_training_retry'] = False
        inner = {key: value for key, value in receipt.items() if key != 'attempt_receipt_sha256'}
        put(attempt_path, inner)
    elif tamper == 'attempt-mismatch':
        inner = json.loads(attempt_path.read_bytes()); inner['original_optimizer_updates'] = 1
        put(attempt_path, inner)
    else:
        receipt['new_training_requests'] = False
    receipt['attempt_receipt_sha256'] = recovery._sha(attempt_path.read_bytes())
    put(receipt_path, receipt)
    assert recovery.check(world.plan)['status'] == 'blocked'
    assert world.events.count('activate') == 1


@pytest.mark.parametrize('text', ['123\n124\n', '\n', '  ', '123\n\n', 'N/A\n', '-1\n', '0\n', '2147483648\n'])
def test_actual_context_parser_rejects_ambiguous_outputs(monkeypatch, text):
    monkeypatch.setattr(recovery.subprocess, 'check_output', lambda *args, **kwargs: text)
    if text in {'123\n124\n', '\n', '  '}:
        assert recovery._physical_contexts() == ([123, 124] if text.startswith('123') else [])
    else:
        with pytest.raises(ValueError): recovery._physical_contexts()


def test_context_read_error_is_blocked_never_empty(world, monkeypatch):
    def broken():
        raise OSError('synthetic NVML query failure')
    monkeypatch.setattr(recovery, '_physical_contexts', broken)
    assert recovery.check(world.plan)['status'] == 'blocked'
    assert world.fault.exists() and not world.root.exists()


def test_public_or_fifo_proofs_are_rejected_without_blocking(world):
    world.plan_path.chmod(0o644)
    with pytest.raises(ValueError): recovery.validate_plan(world.plan_path, world.pin)
    world.plan_path.chmod(0o600)
    fifo = world.q / 'fifo'; os.mkfifo(fifo, 0o600)
    with pytest.raises(ValueError, match='RECOVERY_REGULAR_FILE'): recovery._bytes(fifo)


def test_no_native_command_or_device_override_is_exposed():
    with pytest.raises(SystemExit):
        recovery.main(['restore-once', '--plan', '/not-used', '--expected-plan-sha256', 'a' * 64,
                       '--gpu', '0', '--command', 'train'])
