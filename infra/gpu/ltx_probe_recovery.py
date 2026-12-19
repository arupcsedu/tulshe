"""Operator-only, once-only restoration of the failed S07 preparation's Story cell.

Importing this module performs no deployment, GPU, Docker or database calls.
The SHA-pinned private plan grants restoration only; it never grants native work.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

SCHEMA = 'tulshe-ltx-probe-recovery'
SOURCE_ROOT = Path(__file__).resolve().parents[2]
ACTION = 'kprobe_15c19383ccfc01d91f3d308d8a744524'
GPU_UUID = 'GPU-65be4c86-ba09-d1e9-808c-982249492645'
PROFILE = 'story-ltx'
ORIGINAL_FILES = frozenset({'inputs/intent.json', 'host-failure.json',
                            'custody-intent.json', 'dataset-input-cleanup.json'})
REQUIRED_SOURCES = frozenset({'infra/gpu/ltx_probe_recovery.py', 'infra/gpu/two_a100.py'})
SHA = re.compile(r'^[0-9a-f]{64}$')
ATTEMPT = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$')
MAINTENANCE_OWNER_ERROR = 'A different maintenance owner replaced this marker; retain it.'
FAULT = {'reason': 'kubric_probe_cuda_or_restore_unconfirmed',
         'native_action_id': ACTION, 'container_id': None}


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def require(condition, code):
    if not condition:
        raise ValueError(code)


def _path(value):
    require(isinstance(value, str) and '\x00' not in value, 'RECOVERY_PATH')
    path = Path(value)
    require(path.is_absolute() and str(path) == value and '..' not in path.parts,
            'RECOVERY_PATH')
    require(not any(part.is_symlink() for part in [path, *path.parents]), 'RECOVERY_PATH_LINK')
    return path


def _directory(path):
    path = _path(str(path))
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, 'RECOVERY_PRIVATE_DIRECTORY')
    return path


def _bytes(path, *, private=True, limit=1024 * 1024):
    path = _path(str(path))
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                and 0 < before.st_size <= limit, 'RECOVERY_REGULAR_FILE')
        if private:
            require(before.st_uid == os.getuid() and not before.st_mode & 0o077,
                    'RECOVERY_PRIVATE_FILE')
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        linked = path.lstat()
    identity = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                             info.st_uid, info.st_mode, info.st_nlink)
    require(identity(before) == identity(after) == identity(linked)
            and len(raw) == before.st_size, 'RECOVERY_FILE_CHANGED')
    return raw


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(path):
    return json.loads(_bytes(path))


def _fsync_dir(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _mkdir(path):
    _directory(path.parent)
    path.mkdir(mode=0o700)
    _fsync_dir(path.parent)
    return _directory(path)


def _write(path, value):
    _directory(path.parent)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(packed(value))
        stream.flush()
        os.fsync(stream.fileno())
    _fsync_dir(path.parent)


def _sources(plan):
    sources = plan.get('sources')
    require(isinstance(sources, dict) and REQUIRED_SOURCES <= set(sources)
            and len(sources) <= 128, 'RECOVERY_SOURCES')
    for name, expected in sources.items():
        require(isinstance(name, str) and name.endswith('.py') and not name.startswith('.')
                and not Path(name).is_absolute() and '..' not in Path(name).parts
                and str(Path(name)) == name and isinstance(expected, str)
                and SHA.fullmatch(expected), 'RECOVERY_SOURCE_ENTRY')
        require(_sha(_bytes(SOURCE_ROOT / name, private=False, limit=4 * 1024**2)) == expected,
                'RECOVERY_SOURCE_CHANGED')


def _original(plan):
    original = _directory(plan['original_operation_dir'])
    files = plan['original_files']
    require(isinstance(files, dict) and set(files) == ORIGINAL_FILES, 'RECOVERY_ORIGINAL_FILES')
    values = {}
    for name, expected in files.items():
        require(isinstance(expected, str) and SHA.fullmatch(expected), 'RECOVERY_ORIGINAL_SHA')
        raw = _bytes(original / name)
        require(_sha(raw) == expected, 'RECOVERY_ORIGINAL_CHANGED')
        values[name] = json.loads(raw)
    intent, failure, custody, cleanup = (values[name] for name in
        ('inputs/intent.json', 'host-failure.json', 'custody-intent.json', 'dataset-input-cleanup.json'))
    intent_sha = files['inputs/intent.json']
    require(intent.get('native_action_id') == ACTION and intent.get('device') == 4
            and type(intent.get('device')) is int and intent.get('gpu_uuid') == GPU_UUID
            and intent.get('qualification_only') is True, 'RECOVERY_ORIGINAL_INTENT')
    require(failure.get('native_action_id') == ACTION and failure.get('intent_sha256') == intent_sha
            and failure.get('start_sent') is False and failure.get('container_id') is None
            and failure.get('error_code') == 'PROBE_PREPARATION_DRAIN_UNCONFIRMED'
            and failure.get('stage') == 'preparation_drain_wait'
            and failure.get('peer_eviction_sent') is True
            and failure.get('prior_drain_confirmed') is False
            and failure.get('prior_profile_restored') is False, 'RECOVERY_ORIGINAL_FAILURE')
    require(custody.get('native_action_id') == ACTION and custody.get('intent_sha256') == intent_sha
            and custody.get('prior_profile') == PROFILE
            and custody.get('prior_record') == plan['prior_record']
            and custody.get('container_name') == 'tulshe-kubric-probe-' + ACTION[-16:],
            'RECOVERY_ORIGINAL_CUSTODY')
    require(cleanup.get('snapshot_removed') is True, 'RECOVERY_INPUTS_NOT_REMOVED')
    require(not os.path.lexists(original / 'container.json'), 'RECOVERY_ORIGINAL_CONTAINER_RECORD')
    output = _directory(original / 'output')
    require(not any(output.iterdir()), 'RECOVERY_ORIGINAL_OUTPUTS')
    return custody


def validate_plan(path, expectedSHA):
    """Read only. The expected SHA must be supplied independently of the file."""
    require(isinstance(expectedSHA, str) and SHA.fullmatch(expectedSHA), 'RECOVERY_EXTERNAL_SHA')
    path = _path(str(path))
    _directory(path.parent)
    raw = _bytes(path)
    require(_sha(raw) == expectedSHA, 'RECOVERY_PLAN_SHA')
    plan = json.loads(raw)
    fields = {'schema_version', 'deployment_root', 'original_operation_dir', 'recovery_root',
              'legacy_reconciliation_root', 'native_action_id', 'device', 'gpu_uuid', 'prior_profile',
              'prior_record', 'original_files', 'fault_bytes_hex', 'fault_sha256', 'sources'}
    require(isinstance(plan, dict) and set(plan) == fields, 'RECOVERY_PLAN_FIELDS')
    require(plan['schema_version'] == SCHEMA + '-plan-v1' and plan['native_action_id'] == ACTION
            and type(plan['device']) is int and plan['device'] == 4
            and plan['gpu_uuid'] == GPU_UUID and plan['prior_profile'] == PROFILE,
            'RECOVERY_AUTHORIZED_CASE_ONLY')
    root = _path(plan['deployment_root'])
    require(root.is_dir() and (root / '.data/two-a100/applied.json').is_file(), 'RECOVERY_DEPLOYMENT')
    original = _directory(plan['original_operation_dir'])
    legacy = _directory(plan['legacy_reconciliation_root'])
    recovery = _path(plan['recovery_root'])
    require(legacy == original.parent.parent
            and recovery == legacy / ('original-profile-recovery-' + ACTION[-16:]),
            'RECOVERY_NAMESPACE')
    if recovery.exists():
        _directory(recovery)
    else:
        _directory(recovery.parent)
    record = plan['prior_record']
    require(isinstance(record, dict) and type(record.get('assigned_device')) is int
            and record['assigned_device'] == 4 and SHA.fullmatch(str(record.get('id', '')))
            and SHA.fullmatch(str(record.get('fingerprint', '')))
            and re.fullmatch(r'sha256:[0-9a-f]{64}', str(record.get('image', ''))),
            'RECOVERY_PRIOR_RECORD')
    expected_fault = packed(FAULT) + b'\n'
    require(plan['fault_bytes_hex'] == expected_fault.hex()
            and plan['fault_sha256'] == _sha(expected_fault), 'RECOVERY_FAULT_PIN')
    _sources(plan)
    _original(plan)
    return {**plan, '_plan_path': str(path), '_plan_sha256': expectedSHA}


def _validated(plan):
    require(isinstance(plan, dict), 'RECOVERY_PLAN_REQUIRED')
    current = validate_plan(plan.get('_plan_path'), plan.get('_plan_sha256'))
    require(current == plan, 'RECOVERY_PLAN_OBJECT_CHANGED')
    return current


def _deployment(plan):
    """Configure the authorized deployment independently of this checkout's .data."""
    root = Path(plan['deployment_root'])
    settings = _json(root / '.data/runtime-env.json')
    require(isinstance(settings, dict), 'RECOVERY_RUNTIME_CONFIGURATION')
    os.environ.update({key: str(value) for key, value in settings.items()})
    os.environ['TULSHE_DATA_ROOT'] = str(root / '.data')
    from infra.gpu import two_a100 as gpu
    require(Path(gpu.__file__).resolve() == SOURCE_ROOT / 'infra/gpu/two_a100.py',
            'RECOVERY_IMPORTED_SOURCE')
    gpu.ROOT = root
    gpu.STATE = root / '.data/two-a100'
    gpu.LAYOUT = root / 'infra/gpu/two-a100.json'
    return gpu


def _physical_contexts():
    raw = subprocess.check_output(['nvidia-smi', '-i', '4', '--query-compute-apps=pid',
        '--format=csv,noheader,nounits'], text=True, stderr=subprocess.PIPE, timeout=10)
    require(len(raw) <= 65536, 'RECOVERY_CONTEXT_OUTPUT')
    values = [] if not raw.strip() else [line.strip() for line in raw.splitlines()]
    require(all(value.isdecimal() and 0 < int(value) <= 2147483647 for value in values),
            'RECOVERY_CONTEXT_PARSE')
    return [int(value) for value in values]


def _uuid():
    return subprocess.check_output(['nvidia-smi', '-i', '4', '--query-gpu=uuid',
        '--format=csv,noheader'], text=True, stderr=subprocess.PIPE, timeout=10).strip()


def _driver_absent(original):
    # This is only an additional own-namespace check, never physical clearance.
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            args = (proc / 'cmdline').read_bytes().split(b'\0')
        except (OSError, ProcessLookupError):
            continue
        require(not (b'infra.gpu.ltx_campaign_probe' in args and str(original).encode() in args),
                'RECOVERY_ORIGINAL_DRIVER_LIVE')


def _fault(plan):
    return Path(plan['deployment_root']) / '.data/two-a100/devices/4/controller.poison'


def _ledger(plan):
    root = Path(plan['recovery_root'])
    legacy = Path(plan['legacy_reconciliation_root'])
    if any(os.path.lexists(legacy / ('s07-reconciliation-' + kind + '.json'))
           for kind in ('intent', 'receipt', 'failed')):
        return 'legacy_status_only'
    if any(os.path.lexists(root / name) for name in ('restore-failure-intent.json', 'restore-failure.json')):
        return 'status_only'
    if os.path.lexists(root / 'restore-receipt.json'):
        return 'receipt'
    if os.path.lexists(root / 'restore-intent.json'):
        return 'status_only'
    if root.exists():
        # Even a crash after mkdir, before either intent is fully durable, keeps
        # the original namespace status-only. A new watch name cannot bypass it.
        if any(child.name != 'attempts' for child in root.iterdir()):
            return 'status_only'
        attempts = root / 'attempts'
        if os.path.lexists(attempts):
            _directory(attempts)
            if any(attempts.iterdir()):
                return 'status_only'
    return 'unused'


def _result(status, **extra):
    return {'schema_version': SCHEMA + '-status-v1', 'status': status,
            'native_action_id': ACTION, 'new_training_requests': 0,
            'original_profile_restored': status == 'already_restored', **extra}


def _prior(plan, gpu, docker):
    deployed = gpu.applied(docker)
    require(deployed['cells'][PROFILE] == plan['prior_record'], 'RECOVERY_PRIOR_CHANGED')
    row = docker.inspect(plan['prior_record']['id'])
    gpu.attest_clone(PROFILE, row, plan['prior_record'])
    require(gpu.fingerprint(row) == plan['prior_record']['fingerprint'], 'RECOVERY_PRIOR_FINGERPRINT')
    return deployed, row


def _completed(plan, gpu, docker, maintenance=None):
    root = Path(plan['recovery_root'])
    intent = _json(root / 'restore-intent.json')
    receipt = _json(root / 'restore-receipt.json')
    require({child.name for child in root.iterdir()} ==
            {'attempts', 'restore-intent.json', 'restore-receipt.json'}, 'RECOVERY_EXTRA_CUSTODY')
    require(intent.get('schema_version') == SCHEMA + '-intent-v1'
            and intent.get('plan_sha256') == plan['_plan_sha256']
            and intent.get('native_action_id') == ACTION
            and intent.get('prior_record') == plan['prior_record']
            and intent.get('original_files') == plan['original_files']
            and intent.get('fault_sha256') == plan['fault_sha256']
            and intent.get('physical_gpu4_drained_before_restore') is True
            and type(intent.get('new_training_requests')) is int
            and intent.get('new_training_requests') == 0, 'RECOVERY_RESTORE_INTENT')
    require(receipt.get('schema_version') == SCHEMA + '-receipt-v1'
            and receipt.get('status') == 'restored' and receipt.get('plan_sha256') == plan['_plan_sha256']
            and receipt.get('restore_intent_sha256') == _sha(_bytes(root / 'restore-intent.json'))
            and receipt.get('native_action_id') == ACTION
            and receipt.get('prior_record') == plan['prior_record']
            and type(receipt.get('new_training_requests')) is int
            and receipt.get('new_training_requests') == 0
            and type(receipt.get('original_optimizer_updates')) is int
            and receipt.get('original_optimizer_updates') == 0
            and all(receipt.get(flag) is True for flag in ('original_profile_restored',
                'no_training_retry', 'no_foreign_signals', 'no_device_reset')), 'RECOVERY_RESTORE_RECEIPT')
    attempt = _path(intent['attempt_dir'])
    require(attempt.parent == root / 'attempts', 'RECOVERY_ATTEMPT_SCOPE')
    require({child.name for child in (root / 'attempts').iterdir()} == {attempt.name}
            and {child.name for child in _directory(attempt).iterdir()} == {'intent.json', 'receipt.json'},
            'RECOVERY_EXTRA_ATTEMPT')
    require(_json(attempt / 'intent.json') == intent, 'RECOVERY_ATTEMPT_INTENT')
    require(receipt.get('attempt_receipt_sha256') == _sha(_bytes(attempt / 'receipt.json')),
            'RECOVERY_ATTEMPT_RECEIPT')
    require({key: value for key, value in receipt.items() if key != 'attempt_receipt_sha256'}
            == _json(attempt / 'receipt.json'), 'RECOVERY_RECEIPT_DISAGREEMENT')
    require(not os.path.lexists(_fault(plan)), 'RECOVERY_RESTORED_BUT_FENCED')
    maintenance_path = Path(plan['deployment_root']) / '.data/two-a100/maintenance/4.json'
    if maintenance is None:
        require(not os.path.lexists(maintenance_path), 'RECOVERY_RESTORED_BUT_MAINTENANCE')
    else:
        require(maintenance.path == maintenance_path
                and _bytes(maintenance_path) == maintenance.raw + (b'\n' if maintenance.armed else b''),
                'RECOVERY_MAINTENANCE_CHANGED')
    gpu.assert_activation_faults_clear(4)
    require(_uuid() == GPU_UUID, 'RECOVERY_PHYSICAL_UUID')
    deployed, row = _prior(plan, gpu, docker)
    require(row['State']['Running'] is True, 'RECOVERY_RESTORED_NOT_RUNNING')
    require(all(key == PROFILE or gpu.CELLS[key].device != 4
                or docker.inspect(record['id'])['State']['Running'] is False
                for key, record in deployed['cells'].items()), 'RECOVERY_RESTORED_OTHER_OWNED_RUNNING')
    return _result('already_restored', restore_receipt_sha256=_sha(_bytes(root / 'restore-receipt.json')))


def _preflight(plan, gpu, docker):
    _validated(plan)
    custody = _original(plan)
    require(_bytes(_fault(plan)) == bytes.fromhex(plan['fault_bytes_hex']), 'RECOVERY_FAULT_CHANGED')
    rows = docker.call('GET', '/containers/json', params={'all': 'true'})
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), 'RECOVERY_INVENTORY')
    require(not any((row.get('Labels') or {}).get('com.tulshe.ltx-campaign-probe') == ACTION
                    for row in rows), 'RECOVERY_ORIGINAL_CONTAINER_LABEL')
    require(docker.inspect(custody['container_name']) is None, 'RECOVERY_ORIGINAL_CONTAINER_NAME')
    _driver_absent(Path(plan['original_operation_dir']))
    deployed, prior = _prior(plan, gpu, docker)
    require(prior['State']['Running'] is False, 'RECOVERY_PRIOR_ALREADY_RUNNING_UNATTESTED')
    for key, record in deployed['cells'].items():
        if gpu.CELLS[key].device == 4:
            require(docker.inspect(record['id'])['State']['Running'] is False,
                    'RECOVERY_OWNED_GPU4_RUNNING')
    if gpu.foreign_allocations(docker, 4, {record['id'] for record in deployed['cells'].values()}):
        return _result('blocked_foreign', blocker='foreign_docker_allocation'), deployed
    require(_uuid() == GPU_UUID, 'RECOVERY_PHYSICAL_UUID')
    contexts = _physical_contexts()
    if contexts:
        return _result('blocked_foreign', blocker='physical_compute_contexts',
                       physical_context_count=len(contexts)), deployed
    gpu.drained(4)
    require(gpu.hardware(4) >= 73728, 'RECOVERY_FREE_MEMORY')
    return _result('ready', physical_gpu4_drained=True), deployed


def check(plan):
    """Read-only live observation; ready is advisory and grants no admission."""
    plan = _validated(plan)
    ledger = _ledger(plan)
    if ledger in {'legacy_status_only', 'status_only'}:
        return _result('status_only', blocker=ledger)
    gpu = _deployment(plan)
    docker = gpu.Docker()
    try:
        if ledger == 'receipt':
            return _completed(plan, gpu, docker)
        return _preflight(plan, gpu, docker)[0]
    except Exception as error:
        return _result('blocked', error_code=str(error) if isinstance(error, ValueError)
                       and str(error).startswith('RECOVERY_') else type(error).__name__)
    finally:
        docker.client.close()


def _remove_exact_fault(plan):
    fault = _fault(plan)
    _directory(fault.parent)
    expected = bytes.fromhex(plan['fault_bytes_hex'])
    before = fault.lstat()
    require(_bytes(fault) == expected, 'RECOVERY_FAULT_CHANGED')
    descriptor = os.open(fault.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        linked = os.stat(fault.name, dir_fd=descriptor, follow_symlinks=False)
        require((before.st_dev, before.st_ino, before.st_mtime_ns) ==
                (linked.st_dev, linked.st_ino, linked.st_mtime_ns), 'RECOVERY_FAULT_RACE')
        os.unlink(fault.name, dir_fd=descriptor)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _refence(gpu, plan, root, attempt, error):
    # Record post-intent uncertainty before fault handling. In particular, a
    # previously committed success receipt cannot hide a later cleanup failure.
    pending = {'schema_version': SCHEMA + '-failure-intent-v1', 'native_action_id': ACTION,
               'plan_sha256': plan['_plan_sha256'], 'error_class': type(error).__name__,
               'status_only': True, 'new_training_requests': 0}
    pending_error = None
    if not os.path.lexists(root / 'restore-failure-intent.json'):
        try:
            _write(root / 'restore-failure-intent.json', pending)
        except BaseException as failure:
            pending_error = failure
    # The existing controller never replaces another fault or its evidence.
    gpu.fence_controller(4, FAULT)
    fault = _fault(plan)
    fault_raw = _bytes(fault)
    descriptor = os.open(fault, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_dir(fault.parent)
    require(_bytes(fault) == fault_raw, 'RECOVERY_REFENCE_CHANGED')
    evidence = {'schema_version': SCHEMA + '-failure-v1', 'native_action_id': ACTION,
                'plan_sha256': plan['_plan_sha256'], 'error_class': type(error).__name__,
                'durable_fault_sha256': _sha(fault_raw),
                'durable_fault_is_original': fault_raw == bytes.fromhex(plan['fault_bytes_hex']),
                'status_only': True, 'new_training_requests': 0, 'no_training_retry': True}
    for path in (root / 'restore-failure.json', attempt / 'failure.json'):
        if not os.path.lexists(path):
            _write(path, evidence)
    if pending_error is not None:
        raise pending_error


class _MaintenanceCustody:
    """Keep admission closed if both restoration and durable re-fencing fail.

    The controller removes only its exact original marker bytes. Arm our own
    marker before fault removal and never truncate it back to the old bytes.
    Only final committed success can unlink this exact owned marker explicitly.
    """
    def __init__(self, plan):
        self.path = Path(plan['deployment_root']) / '.data/two-a100/maintenance/4.json'
        self.raw = _bytes(self.path)
        info = self.path.lstat()
        self.identity = (info.st_dev, info.st_ino)
        marker = json.loads(self.raw)
        require(isinstance(marker, dict) and type(marker.get('device')) is int
                and marker['device'] == 4 and re.fullmatch(r'[0-9a-f]{32}', str(marker.get('owner', ''))),
                'RECOVERY_MAINTENANCE_OWNER')
        self.armed = False

    @contextmanager
    def owned(self, allowed):
        descriptor = os.open(self.path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077 and info.st_nlink == 1
                    and (info.st_dev, info.st_ino) == self.identity,
                    'RECOVERY_MAINTENANCE_CHANGED')
            actual = os.read(descriptor, 1024**2 + 1)
            linked = self.path.lstat()
            require(actual in allowed and (linked.st_dev, linked.st_ino) == self.identity,
                    'RECOVERY_MAINTENANCE_CHANGED')
            yield descriptor
            linked = self.path.lstat()
            require((linked.st_dev, linked.st_ino) == self.identity, 'RECOVERY_MAINTENANCE_CHANGED')
        finally:
            os.close(descriptor)

    def arm(self):
        self.armed = True
        with self.owned((self.raw, self.raw + b'\n')) as descriptor:
            if os.fstat(descriptor).st_size == len(self.raw):
                os.lseek(descriptor, 0, os.SEEK_END)
                require(os.write(descriptor, b'\n') == 1, 'RECOVERY_MAINTENANCE_WRITE')
            os.fsync(descriptor)
        _fsync_dir(self.path.parent)
        require(_bytes(self.path) == self.raw + b'\n', 'RECOVERY_MAINTENANCE_CHANGED')

    def padded(self):
        with self.owned((self.raw + b'\n',)):
            return True

    def release_completed(self):
        before = self.path.lstat()
        require(self.armed and self.padded(), 'RECOVERY_MAINTENANCE_NOT_ARMED')
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            linked = os.stat(self.path.name, dir_fd=directory, follow_symlinks=False)
            require((linked.st_dev, linked.st_ino) == self.identity
                    and (linked.st_dev, linked.st_ino, linked.st_size, linked.st_mtime_ns) ==
                    (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns),
                    'RECOVERY_MAINTENANCE_CHANGED')
            os.unlink(self.path.name, dir_fd=directory)
            os.fsync(directory)
        finally:
            os.close(directory)
        self.armed = False

    def retain_if_absent(self):
        # Final unlink acknowledgement can fail after the entry disappeared.
        # Never replace another marker; recreate only our owner when absent.
        if self.armed and not os.path.lexists(self.path):
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(self.raw + b'\n')
                stream.flush()
                os.fsync(stream.fileno())
            _fsync_dir(self.path.parent)
            info = self.path.lstat()
            self.identity = (info.st_dev, info.st_ino)


@contextmanager
def _retained_maintenance(gpu, plan, root, attempt, started, state):
    manager = gpu.admission_maintenance(4)
    manager.__enter__()
    custody = None
    failure = None
    try:
        custody = _MaintenanceCustody(plan)
        yield custody
    except BaseException as error:
        failure = error
        if started():
            try:
                _refence(gpu, plan, root, attempt, error)
                state['fenced'] = True
            except BaseException as refence_error:
                failure = refence_error
    finally:
        try:
            manager.__exit__(type(failure) if failure else None, failure,
                             failure.__traceback__ if failure else None)
        except BaseException as cleanup_error:
            expected = (isinstance(cleanup_error, RuntimeError)
                        and str(cleanup_error) == MAINTENANCE_OWNER_ERROR
                        and custody is not None and custody.armed)
            if expected:
                try:
                    custody.padded()
                except BaseException:
                    expected = False
            if not expected:
                failure = cleanup_error
    if failure is not None:
        raise failure


def reconcile(plan, attempt_dir):
    """One restore only, using a fresh attempt directory. Never run native work.

    Any unresolved durable restoration intent is status-only across all windows.
    A blocked readiness check does not create an attempt or consume the intent.
    """
    plan = _validated(plan)
    root = Path(plan['recovery_root'])
    attempt = _path(str(attempt_dir))
    require(attempt.parent == root / 'attempts' and ATTEMPT.fullmatch(attempt.name),
            'RECOVERY_ATTEMPT_SCOPE')
    require(not os.path.lexists(attempt), 'RECOVERY_ATTEMPT_EXISTS')
    ledger = _ledger(plan)
    if ledger in {'status_only', 'legacy_status_only'}:
        return _result('status_only', blocker=ledger)
    if ledger == 'receipt':
        return check(plan)
    gpu = _deployment(plan)
    docker = gpu.Docker()
    intent_started = False
    state = {'fenced': False}
    maintenance = None
    try:
        with gpu.exclusive():
            try:
                with _retained_maintenance(gpu, plan, root, attempt,
                        lambda: intent_started, state) as maintenance:
                    _validated(plan)
                    ledger = _ledger(plan)
                    if ledger in {'status_only', 'legacy_status_only'}:
                        return _result('status_only', blocker=ledger)
                    if ledger == 'receipt':
                        return _completed(plan, gpu, docker, maintenance)
                    readiness, deployed = _preflight(plan, gpu, docker)
                    if readiness['status'] != 'ready':
                        return readiness
                    if not root.exists():
                        _mkdir(root)
                    attempts = root / 'attempts'
                    if not attempts.exists():
                        _mkdir(attempts)
                    _mkdir(attempt)
                    intent = {'schema_version': SCHEMA + '-intent-v1', 'native_action_id': ACTION,
                              'plan_sha256': plan['_plan_sha256'], 'original_files': plan['original_files'],
                              'fault_sha256': plan['fault_sha256'], 'prior_record': plan['prior_record'],
                              'attempt_dir': str(attempt), 'new_training_requests': 0,
                              'physical_gpu4_drained_before_restore': True}
                    _write(attempt / 'intent.json', intent)
                    # From here through maintenance exit every error must re-fence.
                    intent_started = True
                    _write(root / 'restore-intent.json', intent)
                    maintenance.arm()
                    readiness, deployed = _preflight(plan, gpu, docker)
                    require(readiness['status'] == 'ready', 'RECOVERY_PHYSICAL_RACE')
                    _remove_exact_fault(plan)
                    gpu.activate_owned(docker, PROFILE, deployed)
                    _, restored = _prior(plan, gpu, docker)
                    require(restored['State']['Running'] is True and not os.path.lexists(_fault(plan)),
                            'RECOVERY_RESTORE_UNCONFIRMED')
                    receipt = {'schema_version': SCHEMA + '-receipt-v1', 'status': 'restored',
                               'native_action_id': ACTION, 'plan_sha256': plan['_plan_sha256'],
                               'restore_intent_sha256': _sha(_bytes(root / 'restore-intent.json')),
                               'prior_record': plan['prior_record'], 'original_profile_restored': True,
                               'original_optimizer_updates': 0, 'new_training_requests': 0,
                               'no_training_retry': True, 'no_foreign_signals': True, 'no_device_reset': True}
                    _write(attempt / 'receipt.json', receipt)
                    receipt = {**receipt, 'attempt_receipt_sha256': _sha(_bytes(attempt / 'receipt.json'))}
                    _write(root / 'restore-receipt.json', receipt)
                # The underlying context intentionally retained our padded
                # marker. Only verified completed success can remove it here.
                _validated(plan)
                _completed(plan, gpu, docker, maintenance)
                maintenance.release_completed()
                return receipt
            except BaseException as error:
                if intent_started:
                    try:
                        if not state['fenced']:
                            _refence(gpu, plan, root, attempt, error)
                    finally:
                        if maintenance is not None:
                            maintenance.retain_if_absent()
                raise
    finally:
        docker.client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'restore-once'])
    parser.add_argument('--plan', required=True)
    parser.add_argument('--expected-plan-sha256', required=True)
    parser.add_argument('--attempt-dir')
    args = parser.parse_args(argv)
    if args.action == 'restore-once' and not args.attempt_dir:
        parser.error('restore-once requires a new private --attempt-dir')
    if args.action == 'check' and args.attempt_dir:
        parser.error('check does not create an attempt')
    plan = validate_plan(args.plan, args.expected_plan_sha256)
    result = check(plan) if args.action == 'check' else reconcile(plan, args.attempt_dir)
    print(json.dumps(result, sort_keys=True))
    return 0 if result['status'] in {'ready', 'already_restored', 'restored'} else 2


if __name__ == '__main__':
    raise SystemExit(main())
