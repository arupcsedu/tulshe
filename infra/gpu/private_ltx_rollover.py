"""Once-only retirement of an exact stopped optional private LTX cell.

This operator tool never starts, stops, deletes or signals a container. It keeps
the old container and all profile files. A new installer may subsequently stage
a separately reviewed revision. GPU0 remains the default; GPU4 requires an
explicit device selection. Importing the module has no runtime effects.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from infra.gpu import two_a100 as ctl

SCHEMA = 'tulshe-private-ltx-rollover-v1'
KEY = 'private-ltx-eval-gpu0'
DEVICE = 0
SHA = re.compile(r'^[0-9a-f]{64}$')
UUID = re.compile(r'^GPU-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
OWNER_ERROR = 'A different maintenance owner replaced this marker; retain it.'


class StatusOnly(RuntimeError):
    status_only = True


def require(value, code):
    if not value:
        raise ValueError(code)


def selected_key(device=DEVICE):
    require(type(device) is int and device in {0, 4}, 'ROLLOVER_DEVICE')
    return KEY if device == 0 else 'private-ltx-eval'


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def inspect_identity(row):
    """Docker may reorder Mounts between identical inspections.

    Only that documented unordered list is canonicalized; State, names,
    configuration and every mount property remain part of the comparison.
    """
    require(type(row) is dict and type(row.get('Mounts')) is list,
            'ROLLOVER_INSPECTION')
    value = deepcopy(row)
    require(all(type(item) is dict for item in value['Mounts']), 'ROLLOVER_INSPECTION')
    value['Mounts'] = sorted(value['Mounts'], key=packed)
    return value


def path(value):
    value = Path(value)
    require(value.is_absolute() and value.resolve() == value
            and not any(p.is_symlink() for p in [value, *value.parents]), 'ROLLOVER_PATH')
    return value


def private_directory(value):
    value = path(value)
    info = value.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, 'ROLLOVER_PRIVATE_DIRECTORY')
    return value


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_uid, info.st_mode, info.st_nlink)


def read(value, limit=4 * 1024**2):
    value = path(value)
    descriptor = os.open(value, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                and not before.st_mode & 0o077 and before.st_nlink == 1
                and 0 < before.st_size <= limit, 'ROLLOVER_PRIVATE_FILE')
        raw = stream.read(limit + 1)
        require(identity(before) == identity(os.fstat(stream.fileno()))
                == identity(value.lstat()) and len(raw) == before.st_size, 'ROLLOVER_FILE_CHANGED')
    return raw


def fsync_directory(value):
    descriptor = os.open(value, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write(value, content):
    private_directory(value.parent)
    descriptor = os.open(value, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    fsync_directory(value.parent)


def sources():
    return {name: digest((Path(__file__).resolve().parents[2] / name).read_bytes()) for name in
            ('infra/gpu/private_ltx_rollover.py', 'infra/gpu/two_a100.py')}


def deployment(root):
    root = path(root)
    require((root / '.data/two-a100/applied.json').is_file(), 'ROLLOVER_DEPLOYMENT')
    ctl.ROOT = root
    ctl.STATE = root / '.data/two-a100'
    ctl.LAYOUT = root / 'infra/gpu/two-a100.json'
    # Admission/idle use the same deployment DB and data-root as the operator.
    runtime = root / '.data/runtime-env.json'
    settings = json.loads(read(runtime))
    require(type(settings) is dict and all(type(k) is str and type(v) in {str, int, bool, float}
                                         for k, v in settings.items()), 'ROLLOVER_RUNTIME_ENV')
    os.environ.update({key: str(value) for key, value in settings.items()})
    os.environ['TULSHE_DATA_ROOT'] = str(root / '.data')
    return root


def operation_directory(expected):
    require(type(expected) is str and SHA.fullmatch(expected), 'ROLLOVER_EXPECTED_RECORD_SHA256')
    # Authority-derived namespace cannot be bypassed by choosing a fresh name.
    return ctl.STATE / 'private-ltx-rollovers' / expected


def snapshot(docker, expected, *, device=DEVICE):
    key = selected_key(device)
    operation_directory(expected)
    original = read(ctl.STATE / 'applied.json')
    value = json.loads(original)
    require(value.get('profile') == ctl.DEFAULT_PROFILE and type(value.get('cells')) is dict
            and set(ctl.BASE_CELLS) <= set(value['cells']) <= set(ctl.CELLS), 'ROLLOVER_APPLIED')
    record = value['cells'].get(key)
    require(type(record) is dict and digest(packed(record)) == expected
            and type(record.get('assigned_device')) is int and record['assigned_device'] == device,
            'ROLLOVER_RECORD_CHANGED')
    require(type(record.get('id')) is str and SHA.fullmatch(record['id']), 'ROLLOVER_CONTAINER_ID')
    require(key in ctl.OPTIONAL_CELLS and ctl.CELLS[key].device == device, 'ROLLOVER_OPTIONAL_PROFILE')
    row = docker.inspect(ctl.CELLS[key].name)
    ctl.attest_clone(key, row, record)
    require(row['Name'] == '/' + ctl.CELLS[key].name, 'ROLLOVER_CANONICAL_NAME')
    cold(row, device=device)
    retired = ctl.CELLS[key].name + '-retired-' + expected[:16]
    require(docker.inspect(retired) is None, 'ROLLOVER_RETIRED_NAME_OCCUPIED')
    return original, value, record, row, retired


def cold(row, *, device=DEVICE):
    selected_key(device)
    state = row.get('State', {})
    require(state.get('Running') is False and state.get('Paused', False) is False
            and state.get('Restarting', False) is False and state.get('Dead', False) is False
            and type(state.get('Pid', 0)) is int and state.get('Pid', 0) == 0,
            'ROLLOVER_OWNED_GPU' + str(device) + '_NOT_COLD')


def all_cold(docker, value, *, device=DEVICE):
    selected_key(device)
    # Inspect only the selected device. An unregistered owned name also blocks.
    for key, cell in ctl.CELLS.items():
        if cell.device != device:
            continue
        row = docker.inspect(cell.name)
        record = value['cells'].get(key)
        require((row is None) == (record is None), 'ROLLOVER_UNREGISTERED_GPU' + str(device) + '_CELL')
        if row is not None:
            ctl.attest_clone(key, row, record)
            cold(row, device=device)


@contextmanager
def device_lock(*, device=DEVICE):
    selected_key(device)
    value = ctl.STATE / 'devices' / str(device) / ('gpu' + str(device) + '.lock')
    private_directory(value.parent)
    descriptor = os.open(value, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077 and info.st_nlink == 1, 'ROLLOVER_DEVICE_LOCK')
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(identity(info) == identity(value.lstat()), 'ROLLOVER_DEVICE_LOCK_CHANGED')
        yield
    finally:
        os.close(descriptor)


def live_checks(docker, value, uuid, *, device=DEVICE):
    selected_key(device)
    from infra.gpu.ltx_campaign_probe import verify_physical_uuid
    ctl.assert_fault_controls_clear(ctl.STATE / 'devices' / str(device))
    ctl.idle(device)
    all_cold(docker, value, device=device)
    verify_physical_uuid(device, uuid)
    ctl.drained(device)


class Marker:
    """Retain admission through all effects, even if fault persistence fails."""
    def __init__(self, *, device=DEVICE):
        selected_key(device)
        self.path = ctl.STATE / 'maintenance' / (str(device) + '.json')
        self.raw = read(self.path)
        value = json.loads(self.raw)
        require(type(value) is dict and type(value.get('owner')) is str
                and re.fullmatch(r'[0-9a-f]{32}', value['owner']) and value.get('device') == device
                and type(value.get('device')) is int and value.get('profile') == ctl.DEFAULT_PROFILE,
                'ROLLOVER_MAINTENANCE_OWNER')
        self.before = identity(self.path.lstat())
        self.armed = False

    def arm(self):
        require(read(self.path) == self.raw and identity(self.path.lstat()) == self.before,
                'ROLLOVER_MAINTENANCE_CHANGED')
        descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        try:
            require(identity(os.fstat(descriptor)) == self.before, 'ROLLOVER_MAINTENANCE_CHANGED')
            # Mark armed before write: partial append is also status-only.
            self.armed = True
            os.write(descriptor, b'\n')
            os.fsync(descriptor)
            self.after = identity(os.fstat(descriptor))
        finally:
            os.close(descriptor)
        fsync_directory(self.path.parent)
        self.check()

    def check(self):
        require(read(self.path) == self.raw + b'\n'
                and identity(self.path.lstat()) == self.after, 'ROLLOVER_MAINTENANCE_CHANGED')

    def release(self):
        self.check()
        self.path.unlink()
        fsync_directory(self.path.parent)

    def retain_if_absent(self):
        # Only recreate our own exact owner if release was acknowledged poorly.
        # A replacement owner is never altered.
        if not self.path.exists() and not self.path.is_symlink():
            write(self.path, self.raw + b'\n')


def replace_applied(original, replacement, directory):
    target = ctl.STATE / 'applied.json'
    require(read(target) == original, 'ROLLOVER_APPLIED_CHANGED')
    temporary = ctl.STATE / ('applied.rollover-' + directory.name + '.tmp')
    write(temporary, replacement)
    require(read(target) == original, 'ROLLOVER_APPLIED_CHANGED')
    os.replace(temporary, target)
    fsync_directory(ctl.STATE)
    require(read(target) == replacement, 'ROLLOVER_PUBLICATION_UNCONFIRMED')


def retire(docker, *, expected_record_sha256, gpu_uuid, device=DEVICE):
    """Retire once; any existing namespace requires operator status inspection."""
    key = selected_key(device)
    require(type(gpu_uuid) is str and UUID.fullmatch(gpu_uuid), 'ROLLOVER_GPU_UUID')
    directory = operation_directory(expected_record_sha256)
    if directory.exists() or directory.is_symlink():
        raise StatusOnly('ROLLOVER_ORIGINAL_NAMESPACE_EXISTS')
    marker = None
    claimed = False
    receipt = None
    with ctl.exclusive(), device_lock(device=device):
        original, value, record, row, retired = snapshot(docker, expected_record_sha256, device=device)
        pins = sources()
        failure = None
        try:
            try:
                with ctl.admission_maintenance(device):
                    marker = Marker(device=device)
                    try:
                        live_checks(docker, value, gpu_uuid, device=device)
                        marker.arm()
                        if not directory.parent.exists():
                            directory.parent.mkdir(mode=0o700)
                            fsync_directory(directory.parent.parent)
                        private_directory(directory.parent)
                        directory.mkdir(mode=0o700)
                        claimed = True
                        fsync_directory(directory.parent)
                        write(directory / 'original-applied.json', original)
                        intent = {'schema_version': SCHEMA + '-intent', 'device': device,
                            'gpu_uuid': gpu_uuid, 'profile': key, 'record': record,
                            'expected_record_sha256': expected_record_sha256,
                            'original_applied_sha256': digest(original), 'container_id': row['Id'],
                            'container_fingerprint': ctl.fingerprint(row), 'container_state': row['State'],
                            'canonical_name': ctl.CELLS[key].name, 'retired_name': retired,
                            'sources': pins, 'model_starts': 0, 'model_stops': 0}
                        write(directory / 'intent.json', packed(intent))
                        # Last checks precede the durable rename-sent record.
                        require(sources() == pins, 'ROLLOVER_SOURCE_CHANGED')
                        current = snapshot(docker, expected_record_sha256, device=device)
                        require(current[0] == original and inspect_identity(current[3]) == inspect_identity(row),
                                'ROLLOVER_SNAPSHOT_CHANGED')
                        live_checks(docker, value, gpu_uuid, device=device)
                        marker.check()
                        write(directory / 'rename-sent.json', packed({'container_id': row['Id'],
                              'retired_name': retired, 'intent_sha256': digest(packed(intent))}))
                        docker.rename(row['Id'], retired)
                        observed = docker.inspect(row['Id'])
                        require(observed and observed['Name'] == '/' + retired
                                and ctl.fingerprint(observed) == ctl.fingerprint(row)
                                and observed['State'] == row['State']
                                and docker.inspect(ctl.CELLS[key].name) is None,
                                'ROLLOVER_RENAME_UNCONFIRMED')
                        write(directory / 'renamed.json', packed({'container_id': row['Id'], 'retired_name': retired}))
                        updated = deepcopy(value)
                        del updated['cells'][key]
                        replacement = packed(updated) + b'\n'
                        require(sources() == pins, 'ROLLOVER_SOURCE_CHANGED')
                        replace_applied(original, replacement, directory)
                        ctl.idle(device)
                        all_cold(docker, updated, device=device)
                        ctl.drained(device)
                        marker.check()
                        receipt = {'schema_version': SCHEMA + '-receipt', 'status': 'completed',
                            'device': device, 'gpu_uuid': gpu_uuid, 'profile': key,
                            'expected_record_sha256': expected_record_sha256,
                            'original_applied_sha256': digest(original), 'applied_sha256': digest(replacement),
                            'intent_sha256': digest(packed(intent)), 'container_id': row['Id'],
                            'retired_name': retired, 'removed_keys': [key], 'other_records_unchanged': True,
                            'original_container_retained': True, 'original_profiles_retained': True,
                            'physical_drain_verified': True, 'model_starts': 0, 'model_stops': 0,
                            'container_removals': 0, 'gpu' + str(4 if device == 0 else 0) + '_mutations': 0,
                            'sources': pins}
                        write(directory / 'receipt.json', packed(receipt))
                    except BaseException as error:
                        failure = error
                        raise
            except RuntimeError as error:
                if marker is None or not marker.armed or str(error) != OWNER_ERROR:
                    raise
                if failure is not None:
                    raise failure
                marker.check()
            # Controller lock remains held. The committed receipt and current
            # state must still agree before the exact padded marker is released.
            require(receipt is not None and read(directory / 'receipt.json') == packed(receipt),
                    'ROLLOVER_RECEIPT_CHANGED')
            require(read(ctl.STATE / 'applied.json') == replacement and sources() == pins,
                    'ROLLOVER_FINAL_STATE_CHANGED')
            observed = docker.inspect(row['Id'])
            require(observed and observed['Name'] == '/' + retired
                    and ctl.fingerprint(observed) == ctl.fingerprint(row)
                    and observed['State'] == row['State'], 'ROLLOVER_FINAL_CONTAINER_CHANGED')
            live_checks(docker, updated, gpu_uuid, device=device)
            marker.release()
            return {**receipt, 'receipt_path': str(directory / 'receipt.json'),
                    'receipt_sha256': digest(packed(receipt)), 'status_only': False}
        except BaseException as error:
            if claimed or marker is not None and marker.armed:
                # Never clear an existing fault. The padded owned marker remains
                # even if this write fails; after a failed release recreate only
                # an absent marker, never replace a different owner.
                try:
                    ctl.fence_controller(device, {'reason': 'private_ltx_rollover_uncertain',
                        'device': device, 'expected_record_sha256': expected_record_sha256,
                        'journal': str(directory), 'status_only': True})
                except BaseException:
                    pass
                try:
                    marker.retain_if_absent()
                except BaseException:
                    pass
                raise StatusOnly('ROLLOVER_UNCERTAIN_INSPECT_ORIGINAL_JOURNAL') from error
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deployment-root', type=Path, required=True)
    parser.add_argument('--expected-record-sha256', required=True)
    parser.add_argument('--gpu-uuid', required=True)
    parser.add_argument('--device', type=int, choices=[0, 4], default=DEVICE)
    args = parser.parse_args()
    deployment(args.deployment_root)
    docker = ctl.Docker()
    try:
        print(json.dumps(retire(docker, expected_record_sha256=args.expected_record_sha256,
                                gpu_uuid=args.gpu_uuid, device=args.device), sort_keys=True))
    finally:
        docker.client.close()


if __name__ == '__main__':
    main()
