"""Explicit local-only LUKS2 PostgreSQL cold-reopen qualification drill.

Default invocation prints a plan. Importing and planning create no resources.
--execute-local owns one fresh nonce directory/image/container/network; it never
changes an existing database, host mount, foreign loop, or NVIDIA workload.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

BASE_IMAGE = 'sha256:d741b376874687de90374fd34f55c6b2760e8f7bd7e4ae5cd47f50757fc08cf8'
BASE_ALPINE = '3.22.2'
POSTGRES_UID = POSTGRES_GID = 70
LABEL = 'com.tulshe.encrypted-pg-drill'
BACKING_BYTES = 768 * 1024**2
PACKAGES = ('cryptsetup', 'e2fsprogs', 'losetup', 'findmnt', 'mount', 'umount', 'openssl', 'device-mapper', 'python3', 'su-exec', 'coreutils')
REQUIRED_COMMANDS = ('cryptsetup', 'mkfs.ext4', 'losetup', 'findmnt', 'mount', 'umount', 'openssl', 'dmsetup', 'python3', 'su-exec', 'sync')
CAPABILITIES = ('SYS_ADMIN', 'MKNOD')
LOAD_CLIENTS = 4
LOAD_OPERATIONS_PER_CLIENT = 8
LOAD_READY_SECONDS = 60
LOAD_HOLD_SECONDS = 150
DEFAULT_DM_MAJOR = 253  # Backward-compatible attestation of earlier attempt configs.


def device_rules(major):
    require(type(major) is int and 1 <= major <= 4095 and major != 7, 'DEVICE_MAPPER_MAJOR')
    return ('b 7:* rwm', 'b ' + str(major) + ':* rwm')


DEVICE_RULES = ('b 7:* rwm', 'b 253:* rwm')


class DrillError(ValueError):
    def __init__(self, code): self.code = code; super().__init__(code)


class KernelUnavailable(DrillError):
    pass


def require(value, code):
    if not value: raise DrillError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value): return hashlib.sha256(packed(value)).hexdigest()


def file_sha(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()


def nonce_ok(value): return type(value) is str and re.fullmatch('[a-f0-9]{24}', value) is not None


def device_mapper_major(text):
    require(type(text) is str and len(text) <= 65536 and text.count('Block devices:') == 1, 'PROC_DEVICES')
    rows = re.findall(r'^\s*([0-9]+)\s+device-mapper\s*$', text.split('Block devices:', 1)[1], re.M)
    require(len(rows) == 1, 'DEVICE_MAPPER_UNAVAILABLE')
    major = int(rows[0]); device_rules(major); return major


def new_file(path, data, mode=0o600):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'wb') as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())


def atomic(path, value):
    path = Path(path); temporary = path.with_name(path.name + '.' + secrets.token_hex(6))
    try:
        new_file(temporary, packed(value) + b'\n')
        if os.geteuid() == 0: os.chown(temporary, path.parent.stat().st_uid, path.parent.stat().st_gid)
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally: temporary.unlink(missing_ok=True)


def private_directory(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and path.is_dir() and not path.is_symlink() and
            path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077, 'PRIVATE_DIRECTORY')
    return path


def backing_file(path):
    path = Path(path); info = path.lstat()
    require(path.is_absolute() and path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
            info.st_size == BACKING_BYTES and not info.st_mode & 0o077, 'BACKING_IDENTITY')
    return info


def validate_base(alpine, uid, gid, version):
    require((alpine, str(uid), str(gid), version.strip()) ==
            (BASE_ALPINE, str(POSTGRES_UID), str(POSTGRES_GID), 'postgres (PostgreSQL) 17.6'), 'BASE_RUNTIME_CONTRACT')


def initdb_args():
    return ['initdb', '-D', '/encrypted/data', '--encoding=UTF8', '--locale=C',
            '--auth-host=scram-sha-256', '--auth-local=peer', '--pwfile=/encrypted/password', '--no-instructions']


def validate_sql_encoding_version(encoding, version):
    require(type(encoding) is str and encoding == 'UTF8', 'POSTGRES_ENCODING')
    require(type(version) is str and version == '170006', 'POSTGRES_VERSION')


def tool_dockerfile(nonce='0' * 24):
    require(nonce_ok(nonce), 'NONCE')
    return ('FROM ' + BASE_IMAGE + '\nLABEL ' + LABEL + '=' + nonce + '\nUSER root\n'
            'RUN test "$(cat /etc/alpine-release)" = "' + BASE_ALPINE + '" && '
            'test "$(id -u postgres)" = "' + str(POSTGRES_UID) + '" && '
            'test "$(id -g postgres)" = "' + str(POSTGRES_GID) + '" && '
            'apk add --no-cache ' + ' '.join(PACKAGES) +
            ' && apk info -v > /tulshe-tool-packages.txt && for command in ' + ' '.join(REQUIRED_COMMANDS) +
            '; do command -v "$command" >/dev/null || exit 1; done && mkdir -p /encrypted\n')


def build_args(nonce, tag, context):
    require(nonce_ok(nonce) and tag == 'tulshe-luks-pg-' + nonce + '-tools', 'BUILD_SCOPE')
    return ['build', '--pull=false', '--force-rm', '--label', LABEL + '=' + nonce, '--tag', tag, str(context)]


def plan(*, allow_local_mount_profile=False, crash_load=False):
    require(type(crash_load) is bool, 'CRASH_FLAG')
    result = {'schema_version': '1.0.0', 'status': 'PLAN_ONLY', 'base_image_id': BASE_IMAGE,
        'postgres_version_required': '17.6', 'base_alpine_required': BASE_ALPINE, 'postgres_uid': POSTGRES_UID,
        'postgres_gid': POSTGRES_GID, 'backing_bytes': BACKING_BYTES, 'format': 'LUKS2',
        'filesystem': 'ext4', 'tls': 'TLSv1.3 verify-full with fresh local CA and localhost/IP SAN',
        'packages': list(PACKAGES), 'cap_add': list(CAPABILITIES),
        'device_cgroup_rules': ['b 7:* rwm', 'b <exact device-mapper block major from /proc/devices>:* rwm'],
        'local_mount_profile_requested': allow_local_mount_profile,
        'apparmor_policy': 'explicit local-container apparmor=unconfined' if allow_local_mount_profile else 'Docker default profile',
        'kernel_volume_key_transport': 'cryptsetup --disable-keyring; direct dm-crypt table; LUKS2 unchanged',
        'privileged': False, 'gpu_devices': [], 'host_namespace_sharing': False,
        'steps': ['inspect pinned local base image and required existing kernel device nodes',
            'build nonce tool image from official distribution package repositories; save package versions/image SHA',
            'create fresh private 768MiB backing file and distinct 64-byte LUKS keys',
            'start one labeled container on own bridge with one host-loopback PostgreSQL port',
            'allocate loop using losetup --find --show; attest exact backing before LUKS2 format/open/mkfs',
            'mount ext4 only inside container; PGDATA/WAL/log/server-key on encrypted mount; PostgreSQL UID70/GID70',
            'host verify-full TLS1.3 checks synthetic rows, balanced ledger, system identifier and negative TLS cases',
            'clean stop; unmount; close mapper; detach loop; retain cold-close evidence',
            'reattach same file; wrong key must fail; correct key opens same LUKS UUID without reinitialization',
            'host verifies same SQL SHA/system identifier over verify-full TLS after cold reopen',
            'stop/unmount/close/detach only attested own resources; compare foreign loop inventory; remove stopped owned cell/network'],
        'kernel_unavailable': 'BLOCKED; no modprobe, host device creation, privileged retry or automatic security-profile changes',
        'main_database_touched': False, 'managed_kms_qualified': False, 'cloud_storage_qualified': False,
        'production_eligible': False}
    if crash_load:
        result.update(crash_load_requested=True, crash_load_clients=LOAD_CLIENTS,
            crash_load_operations=LOAD_CLIENTS*LOAD_OPERATIONS_PER_CLIENT,
            crash_scope='one deliberate UID70 pg_ctl immediate stop and same-PGDATA WAL restart; no OS/power/storage failure or managed deployment qualification')
        result['steps'].insert(6, 'before clean cold-close: bounded4-client synthetic idempotent load, durable stop/restart intents, immediate PG-only stop, exact stopped proof, one restart and independent committed-prefix/WAL/TLS/rollback checks')
    return result


def container_args(*, folder, nonce, image, network, port, dm_major=DEFAULT_DM_MAJOR, allow_local_mount_profile=False, crash_load=False):
    require(type(crash_load) is bool, 'CRASH_FLAG')
    require(nonce_ok(nonce) and re.fullmatch('sha256:[a-f0-9]{64}', image) and type(port) is int and 1024 <= port <= 65535, 'CONTAINER_INPUT')
    require(type(network) is str and network == 'tulshe-luks-pg-' + nonce + '-net', 'NETWORK_SCOPE')
    folder = Path(folder); require(folder.is_absolute(), 'CONTAINER_INPUT')
    require(type(allow_local_mount_profile) is bool, 'MOUNT_PROFILE_FLAG')
    args = ['create', '--pull', 'never', '--name', 'tulshe-luks-pg-' + nonce, '--label', LABEL + '=' + nonce,
        '--network', network, '--cpus', '1', '--memory', '1g', '--memory-swap', '1g', '--pids-limit', '128',
        '--read-only', '--shm-size', '128m', '--tmpfs', '/tmp:rw,nosuid,nodev,size=128m', '--tmpfs', '/run:rw,nosuid,nodev,size=16m',
        '--tmpfs', '/var/lib/postgresql/data:rw,nosuid,nodev,size=1m',
        '--security-opt', 'no-new-privileges', '--env', 'LC_ALL=C', '--env', 'PYTHONDONTWRITEBYTECODE=1',
        '--mount', 'type=bind,src=' + str(folder) + ',dst=/custody,bind-propagation=rprivate',
        '--mount', 'type=bind,src=' + str(Path(__file__).resolve()) + ',dst=/drill.py,readonly',
        '--device', '/dev/loop-control:/dev/loop-control:rwm', '--device', '/dev/mapper/control:/dev/mapper/control:rwm',
        '-p', '127.0.0.1:' + str(port) + ':5432']
    for capability in CAPABILITIES: args += ['--cap-add', capability]
    for rule in device_rules(dm_major): args += ['--device-cgroup-rule', rule]
    if allow_local_mount_profile: args += ['--security-opt', 'apparmor=unconfined']
    args += ['--entrypoint', 'python3', image, '/drill.py', '--inner', '--nonce', nonce, '--expected-dm-major', str(dm_major)]
    if allow_local_mount_profile: args += ['--allow-local-mount-profile']
    if crash_load: args += ['--crash-load']
    return args


def owned_container(row, *, nonce, cid, image, folder, network_id, port, dm_major=DEFAULT_DM_MAJOR, allow_local_mount_profile=False):
    require(type(row) is dict and row.get('Id') == cid and row.get('Name') == '/tulshe-luks-pg-' + nonce and
            row.get('Image') == image and row.get('Config', {}).get('Labels', {}).get(LABEL) == nonce, 'CONTAINER_IDENTITY')
    config = row.get('HostConfig', {})
    cap_add = config.get('CapAdd') or []
    require(type(cap_add) is list and all(type(value) is str for value in cap_add), 'CONTAINER_PRIVILEGES')
    normalized_caps = {value[4:] if value.startswith('CAP_') else value for value in cap_add}
    require(config.get('Privileged') is False and config.get('PidMode', '') in {'', 'private'} and config.get('IpcMode', '') == 'private' and
            not config.get('DeviceRequests') and normalized_caps == set(CAPABILITIES) and
            set(config.get('DeviceCgroupRules') or []) == set(device_rules(dm_major)), 'CONTAINER_PRIVILEGES')
    security = config.get('SecurityOpt') or []
    require(type(security) is list and all(type(value) is str for value in security), 'CONTAINER_SECURITY_PROFILE')
    security = {'no-new-privileges' if value == 'no-new-privileges:true' else value for value in security}
    expected_security = {'no-new-privileges'} | ({'apparmor=unconfined'} if allow_local_mount_profile else set())
    require(security == expected_security, 'CONTAINER_SECURITY_PROFILE')
    require(row.get('AppArmorProfile', '') == 'unconfined' if allow_local_mount_profile else row.get('AppArmorProfile', '') in {'', 'docker-default'}, 'CONTAINER_APPARMOR_PROFILE')
    require(any(m.get('Type') == 'bind' and m.get('Source') == str(folder) and m.get('Destination') == '/custody' and
                m.get('RW') is True and m.get('Propagation') == 'rprivate' for m in row.get('Mounts', [])), 'CUSTODY_BINDING')
    require(not any(m.get('Type') == 'volume' for m in row.get('Mounts', [])), 'UNOWNED_VOLUME')
    network = row.get('NetworkSettings', {}).get('Networks', {})
    require(config.get('NetworkMode') == 'tulshe-luks-pg-' + nonce + '-net' and len(network) == 1 and
            next(iter(network.values())).get('NetworkID') in {network_id, ''}, 'NETWORK_IDENTITY')
    if row.get('State', {}).get('Running'):
        require(next(iter(network.values())).get('NetworkID') == network_id, 'NETWORK_IDENTITY')
        require(row['NetworkSettings']['Ports'].get('5432/tcp') == [{'HostIp': '127.0.0.1', 'HostPort': str(port)}], 'LOOPBACK_ONLY')


def loop_association(loop, listing):
    require(type(loop) is str and re.fullmatch('/dev/loop[0-9]{1,5}', loop), 'LOOP_SCOPE')
    require(type(listing) is dict and type(listing.get('loopdevices')) is list and
            len(listing['loopdevices']) == 1 and listing['loopdevices'][0].get('name') == loop, 'LOOP_BACKING_CHANGED')
    return loop


def mapper_association(name, loop, status_text):
    require(re.fullmatch('tulshe-pg-[a-f0-9]{24}', name) and re.search(r'^\s*device:\s*' + re.escape(loop) + r'\s*$', status_text, re.M), 'MAPPER_BACKING_CHANGED')
    require(re.search(r'^\s*type:\s*LUKS2\s*$', status_text, re.M), 'MAPPER_FORMAT')


def canary_digest(marker, rows):
    require(type(marker) is str and re.fullmatch('drill-[a-f0-9]{24}', marker) and rows == [(1, 100), (2, -30), (3, -70)], 'SQL_CANARY')
    require(sum(row[1] for row in rows) == 0, 'LEDGER_UNBALANCED')
    return digest({'marker': marker, 'ledger': rows})


def workload_operations(nonce):
    require(nonce_ok(nonce), 'NONCE')
    return [(f'load-{nonce}-{client}-{ordinal}', digest({'nonce': nonce, 'client': client, 'ordinal': ordinal}),
             client * LOAD_OPERATIONS_PER_CLIENT + ordinal + 1)
            for client in range(LOAD_CLIENTS) for ordinal in range(LOAD_OPERATIONS_PER_CLIENT)]


def workload_digest(nonce, operations, postings, pending):
    expected = workload_operations(nonce)
    require(operations == [(key, sha) for key, sha, amount in sorted(expected)], 'CRASH_LOAD_OPERATIONS')
    require(postings == sorted((key, ordinal, amount * sign) for key, sha, amount in expected
        for ordinal, sign in ((1, 1), (2, -1))), 'CRASH_LOAD_LEDGER')
    require(pending == [], 'CRASH_UNCOMMITTED_VISIBLE')
    return digest({'operations': operations, 'postings': postings, 'pending': pending})


def process_identity(pid, proc=Path('/proc')):
    require(type(pid) is int and 1 <= pid <= 2**31-1, 'PROCESS_IDENTITY')
    text = (proc / str(pid) / 'stat').read_text()
    after = text.rsplit(')', 1)[-1].split()
    require(text.startswith(str(pid) + ' (') and len(after) >= 20 and after[0] not in {'Z', 'X'}
            and after[19].isdigit(), 'PROCESS_IDENTITY')
    return {'pid': pid, 'start_ticks': int(after[19])}


def reap_stopped_postgres(original, proc=None):
    """Reap only the recorded stopped postmaster adopted by this supervisor."""
    require(type(original) is dict and all(type(original.get(k)) is int and original[k] > 0
        for k in ('pid', 'start_ticks')), 'CRASH_POSTMASTER_IDENTITY')
    if proc is None: proc = Path('/proc')
    pid = original['pid']; path = proc / str(pid) / 'stat'
    try: text = path.read_text()
    except FileNotFoundError: return False
    fields = text.rsplit(')', 1)[-1].split()
    require(text.startswith(str(pid) + ' (') and len(fields) >= 20
        and fields[0] == 'Z' and fields[1] == str(os.getpid())
        and fields[19] == str(original['start_ticks']), 'CRASH_POSTMASTER_NOT_REAPABLE')
    # pg_ctl has already acknowledged stop. A zombie still has a /proc entry
    # until PID1 (this Python supervisor) collects its exact adopted child.
    reaped, _status = os.waitpid(pid, os.WNOHANG)
    require(reaped == pid and not path.exists(), 'CRASH_POSTMASTER_REAP_UNCONFIRMED')
    return True


def crash_file(path, value):
    """No-replace durable intent/result. Failed/unknown prepared bytes survive."""
    path = Path(path); parent = path.parent; before = parent.lstat(); payload = packed(value)+b'\n'
    require(len(payload) <= 32768, 'CRASH_RECORD_BOUND')
    require(parent.resolve() == parent and stat.S_ISDIR(before.st_mode)
        and stat.S_IMODE(before.st_mode) == 0o700, 'CRASH_PRIVATE_DIRECTORY')
    directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    seal = lambda s: (s.st_dev, s.st_ino, s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode))
    try:
        require(seal(os.fstat(directory)) == seal(before), 'CRASH_DIRECTORY_CHANGED')
        fd = os.open(path.name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        with os.fdopen(fd, 'w+b') as stream:
            if os.geteuid() == 0: os.fchown(stream.fileno(), before.st_uid, before.st_gid)
            stream.write(payload); stream.flush(); os.fsync(stream.fileno()); created=os.fstat(stream.fileno())
            require(seal(parent.lstat()) == seal(os.fstat(directory)) == seal(before), 'CRASH_DIRECTORY_CHANGED')
            os.fsync(directory)
            linked=os.stat(path.name,dir_fd=directory,follow_symlinks=False)
            require(stat.S_ISREG(linked.st_mode) and linked.st_nlink == 1 and linked.st_uid == before.st_uid
                and stat.S_IMODE(linked.st_mode) == 0o600
                and (linked.st_dev,linked.st_ino,linked.st_size)==(created.st_dev,created.st_ino,len(payload)), 'CRASH_RECORD_CHANGED')
            stream.seek(0);require(stream.read(32769)==payload,'CRASH_RECORD_CHANGED')
            require(seal(parent.lstat()) == seal(before), 'CRASH_DIRECTORY_CHANGED')
    finally: os.close(directory)


def loop_inventory(sys_block=Path('/sys/block')):
    """Read mapped kernel-loop metadata without opening any backing/device."""
    paths = sorted(Path(sys_block).glob('loop[0-9]*')); require(len(paths) <= 8192, 'LOOP_INVENTORY_BOUND')
    rows = []
    for path in paths:
        require(re.fullmatch('loop[0-9]{1,8}', path.name), 'LOOP_INVENTORY_NAME')
        metadata = path / 'loop'
        if not metadata.is_dir(): continue
        try:
            backing = (metadata / 'backing_file').read_text().rstrip('\n')
            if not backing: continue
            values = {key: (metadata / key).read_text().strip() for key in ('offset', 'sizelimit')}
            device = (path / 'dev').read_text().strip()
        except OSError: raise DrillError('LOOP_INVENTORY_CHANGED') from None
        require(len(backing) <= 4096 and re.fullmatch('7:[0-9]{1,8}', device) and
                all(re.fullmatch('[0-9]{1,20}', value) for value in values.values()), 'LOOP_INVENTORY_METADATA')
        rows.append({'name': '/dev/' + path.name, 'back-file': backing, 'dev': device, **values})
    return rows


class Inner:
    def __init__(self, nonce, expected_dm_major, *, allow_local_mount_profile=False, crash_load=False):
        require(nonce_ok(nonce), 'NONCE'); self.nonce = nonce; self.root = Path('/custody'); self.file = self.root / 'volume.img'
        self.mapper = 'tulshe-pg-' + nonce; self.loop = None; self.mapped = False; self.mounted = False; self.pg = False
        device_rules(expected_dm_major); self.dm_major = expected_dm_major
        require(type(crash_load) is bool, 'CRASH_FLAG'); self.crash_load = crash_load; self.crash_unknown = False
        self.receipt = {'schema_version': '1.0.0', 'status': 'STARTING', 'nonce': nonce, 'cleanup_complete': False,
            'main_database_touched': False, 'production_eligible': False, 'device_mapper_major': expected_dm_major,
            'local_mount_profile_requested': allow_local_mount_profile, 'kernel_keyring_used': False,
            'kernel_volume_key_transport': 'direct-dmcrypt-table-disable-keyring'}
        self.log = (self.root / 'commands-private.log').open('x', encoding='utf-8'); os.chmod(self.log.name, 0o600)
        os.chown(self.log.name, self.root.stat().st_uid, self.root.stat().st_gid)

    def record(self, status=None):
        if status: self.receipt['status'] = status
        self.receipt['owned_resources'] = {'loop': self.loop, 'mapper_open': self.mapped, 'mounted': self.mounted, 'postgres_running': self.pg}
        atomic(self.root / 'inner.json', self.receipt)

    def run(self, args, *, accepted=(0,), timeout=60, env=None):
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
        self.log.write(json.dumps({'command': args, 'returncode': result.returncode}) + '\n' + result.stdout + result.stderr + '\n'); self.log.flush()
        if result.returncode not in accepted and args[0] in {'losetup', 'cryptsetup', 'mount'} and any(message in result.stderr.lower() for message in
                ('operation not permitted', 'permission denied', 'cannot initialize device-mapper', 'cannot communicate with device-mapper', 'no such device')):
            raise KernelUnavailable('KERNEL_PERMISSION_OR_DEVICE_UNAVAILABLE')
        require(result.returncode in accepted, 'COMMAND_' + Path(args[0]).name.upper().replace('-', '_'))
        return result

    def loop_inventory(self):
        return loop_inventory()

    def loop_guard(self):
        backing_file(self.file)
        value = json.loads(self.run(['losetup', '--json', '--associated', str(self.file), '--output', 'NAME,BACK-FILE']).stdout)
        return loop_association(self.loop, value)

    def mapper_guard(self):
        self.loop_guard()
        mapper_association(self.mapper, self.loop, self.run(['cryptsetup', 'status', self.mapper]).stdout)
        require(self.run(['cryptsetup', 'luksUUID', self.loop]).stdout.strip() == self.receipt['luks_uuid'], 'LUKS_UUID_CHANGED')
        info = os.stat('/dev/mapper/' + self.mapper)
        require(stat.S_ISBLK(info.st_mode) and os.major(info.st_rdev) == self.dm_major, 'MAPPER_DEVICE_MAJOR_CHANGED')

    def attach(self):
        require(self.loop is None and not self.mapped and not self.mounted, 'LOOP_STATE')
        # Device nodes exist only in this private /dev mount. losetup itself
        # selects/attaches a free kernel loop; foreign loops are never detached.
        self.prepare_loop_nodes()
        try: result = self.run(['losetup', '--find', '--show', str(self.file)])
        except BaseException:
            # Reconcile a lost local acknowledgement by the exact owned file,
            # never by a remembered/free loop number or detach-all operation.
            value = json.loads(self.run(['losetup', '--json', '--associated', str(self.file), '--output', 'NAME,BACK-FILE']).stdout)
            rows = value.get('loopdevices')
            if type(rows) is list and len(rows) == 1:
                self.loop = loop_association(rows[0].get('name'), value); self.record()
            raise
        self.loop = result.stdout.strip(); self.record(); self.loop_guard()

    def prepare_loop_nodes(self):
        for index in range(512):
            path = Path('/dev/loop' + str(index))
            if not path.exists(): os.mknod(path, stat.S_IFBLK | 0o600, os.makedev(7, index))

    def open(self):
        self.loop_guard(); require(not Path('/dev/mapper/' + self.mapper).exists(), 'MAPPER_EXISTS')
        try: self.run(['cryptsetup', 'open', '--type', 'luks2', '--disable-keyring', '--key-file', '/custody/luks.key', self.loop, self.mapper])
        except BaseException:
            if Path('/dev/mapper/' + self.mapper).exists():
                self.mapper_guard(); self.mapped = True; self.record()
            raise
        self.mapped = True; self.record(); self.mapper_guard()

    def mount(self):
        self.mapper_guard()
        try: self.run(['mount', '-t', 'ext4', '-o', 'nosuid,nodev,noexec', '/dev/mapper/' + self.mapper, '/encrypted'])
        except BaseException:
            observed = self.run(['findmnt', '--noheadings', '--mountpoint', '/encrypted', '--output', 'SOURCE,FSTYPE'], accepted=(0, 1))
            if observed.returncode == 0:
                self.mount_guard(); self.mounted = True; self.record()
            raise
        self.mounted = True; self.record()

    def mount_guard(self):
        self.mapper_guard()
        text = self.run(['findmnt', '--noheadings', '--mountpoint', '/encrypted', '--output', 'SOURCE,FSTYPE']).stdout.split()
        require(len(text) == 2 and text[1] == 'ext4' and os.stat(text[0]).st_rdev == os.stat('/dev/mapper/' + self.mapper).st_rdev, 'MOUNT_CHANGED')

    def pg_command(self, args, timeout=60):
        self.mount_guard(); return self.run(['su-exec', 'postgres', *args], timeout=timeout)

    def start_pg(self):
        try: self.pg_command(['pg_ctl', '-D', '/encrypted/data', '-l', '/encrypted/postgres.log', '-w', '-t', '45', 'start'])
        except BaseException:
            if Path('/encrypted/data/postmaster.pid').is_file(): self.pg = True; self.record()
            raise
        self.pg = True; self.record()

    def cluster_control(self):
        text = self.pg_command(['pg_controldata', '/encrypted/data']).stdout
        require(type(text) is str and len(text) <= 32768, 'CRASH_CONTROL_DATA')
        system = re.findall(r'^Database system identifier:\s+([0-9]+)\s*$', text, re.M)
        state = re.findall(r'^Database cluster state:\s+([a-z ]+)\s*$', text, re.M)
        require(len(system) == len(state) == 1, 'CRASH_CONTROL_DATA')
        return {'system_identifier_sha256': hashlib.sha256(system[0].encode()).hexdigest(), 'state': state[0].strip()}

    def postgres_identity(self):
        self.mount_guard(); path = Path('/encrypted/data/postmaster.pid')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_uid == POSTGRES_UID
                and before.st_nlink == 1 and 0 < before.st_size <= 4096, 'CRASH_POSTMASTER_FILE')
            lines = stream.read(4097).decode('ascii').splitlines()
            require(len(lines) >= 3 and lines[0].isdigit() and lines[1] == '/encrypted/data'
                and lines[2].isdigit(), 'CRASH_POSTMASTER_FILE')
            pid = int(lines[0]); identity = process_identity(pid)
            status = Path('/proc', str(pid), 'status').read_text()
            require(re.search(r'^Uid:\s+' + (str(POSTGRES_UID) + r'\s+') * 3 + str(POSTGRES_UID) + r'\s*$', status, re.M)
                and re.search(r'^Gid:\s+' + (str(POSTGRES_GID) + r'\s+') * 3 + str(POSTGRES_GID) + r'\s*$', status, re.M), 'CRASH_POSTMASTER_OWNER')
            require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
                (path.lstat().st_dev, path.lstat().st_ino, path.stat().st_size, path.stat().st_mtime_ns)
                and process_identity(pid) == identity, 'CRASH_POSTMASTER_CHANGED')
        return {**identity, 'postmaster_started_unix': int(lines[2])}

    def crash_restart(self, first, load):
        """One deliberate PostgreSQL immediate stop. Unknown ACK never replays."""
        require(self.crash_load and self.pg and self.mounted and not self.crash_unknown, 'CRASH_STATE')
        require(load.get('schema_version') == 'encrypted-pg-crash-load-v1' and load.get('nonce') == self.nonce
            and load.get('verified') is True and load.get('clients') == LOAD_CLIENTS
            and load.get('operations') == LOAD_CLIENTS * LOAD_OPERATIONS_PER_CLIENT
            and load.get('sql_sha256') == first['sql_sha256']
            and load.get('system_identifier_sha256') == first['system_identifier_sha256'], 'CRASH_HOST_SCOPE')
        pending = load.get('pending_backend_pid'); pending_until = load.get('pending_hold_deadline_unix_ms')
        require(type(pending) is int and pending > 0 and type(pending_until) is int
            and pending_until > int(time.time()*1000)+90000, 'CRASH_PENDING_DEADLINE')
        host = load.get('container')
        require(type(host) is dict and set(host) == {'id', 'process'}
            and re.fullmatch('[a-f0-9]{64}', str(host['id']))
            and host['id'].startswith(socket.gethostname())
            and type(host['process']) is dict and set(host['process']) == {'pid', 'start_ticks'}
            and all(type(host['process'][k]) is int and host['process'][k] > 0 for k in host['process']), 'CRASH_CONTAINER_IDENTITY')
        self.mount_guard(); directory = Path('/encrypted/data').lstat()
        require(stat.S_ISDIR(directory.st_mode) and directory.st_uid == POSTGRES_UID
            and stat.S_IMODE(directory.st_mode) == 0o700, 'CRASH_PGDATA_IDENTITY')
        data = {'device': directory.st_dev, 'inode': directory.st_ino, 'uid': directory.st_uid,
            'mode': stat.S_IMODE(directory.st_mode)}
        control = self.cluster_control(); original = self.postgres_identity()
        require(control['system_identifier_sha256'] == first['system_identifier_sha256']
            and control['state'] == 'in production', 'CRASH_CLUSTER_CHANGED')
        log = Path('/encrypted/postgres.log'); info = log.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == POSTGRES_UID and info.st_nlink == 1, 'CRASH_LOG_IDENTITY')
        intent = {'schema_version': 'encrypted-pg-immediate-stop-intent-v1', 'nonce': self.nonce,
            'container': host, 'inner_process': process_identity(os.getpid()), 'postgres': original,
            'pgdata': data, 'system_identifier_sha256': control['system_identifier_sha256'],
            'luks_uuid': self.receipt['luks_uuid'], 'host_load_sha256': digest(load),
            'command': ['pg_ctl', '-D', '/encrypted/data', '-w', '-t', '45', '-m', 'immediate', 'stop']}
        crash_file(self.root / 'crash-stop.intent.json', intent)
        # From this point only authoritative acknowledgements permit progress.
        # Any error preserves the intent/owned resources for explicit review.
        self.crash_unknown = True; self.receipt['crash_outcome_unknown'] = True; self.record('CRASH_STOP_INTENT')
        require(self.postgres_identity() == original and self.cluster_control() == control, 'CRASH_PRESTOP_CHANGED')
        observed = self.pg_command(['psql', '-X', '-h', '/encrypted/socket', '-d', 'postgres', '-At', '-v', 'ON_ERROR_STOP=1',
            '-c', "SELECT pid,state,xact_start IS NOT NULL FROM pg_stat_activity WHERE pid=" + str(pending)
                + " AND usename='postgres' AND datname='postgres' AND application_name='tulshe-owned-crash-load'"]).stdout.strip()
        require(observed == str(pending)+'|idle in transaction|t'
            and pending_until > int(time.time()*1000)+90000, 'CRASH_PENDING_NOT_ACTIVE')
        self.pg_command(intent['command'])
        self.mount_guard()
        stopped = self.run(['su-exec', 'postgres', 'pg_ctl', '-D', '/encrypted/data', 'status'],
            accepted=(0, 3), timeout=10)
        self.mount_guard()
        require(stopped.returncode == 3 and not Path('/encrypted/data/postmaster.pid').exists(), 'CRASH_STOP_UNCONFIRMED')
        reaped = reap_stopped_postgres(original)
        require(not Path('/proc', str(original['pid'])).exists(), 'CRASH_STOP_UNCONFIRMED')
        after_stop = self.cluster_control()
        require(after_stop == control, 'CRASH_UNCLEAN_CONTROL_CHANGED')
        crash_file(self.root / 'crash-stop.result.json', {'schema_version': 'encrypted-pg-immediate-stop-result-v1',
            'intent_sha256': digest(intent), 'stopped': True, 'original_postgres_gone': True,
            'original_postgres_reaped': reaped, 'control': after_stop})
        self.pg = False; self.record('CRASH_STOPPED')
        restart = {'schema_version': 'encrypted-pg-restart-intent-v1', 'stop_intent_sha256': digest(intent),
            'stop_result_sha256': file_sha(self.root / 'crash-stop.result.json'), 'pgdata': data,
            'system_identifier_sha256': control['system_identifier_sha256']}
        crash_file(self.root / 'crash-restart.intent.json', restart)
        # Recheck the stopped state immediately before the one original start.
        self.mount_guard(); current = Path('/encrypted/data').lstat()
        require(data == {'device': current.st_dev, 'inode': current.st_ino, 'uid': current.st_uid,
            'mode': stat.S_IMODE(current.st_mode)} and not Path('/encrypted/data/postmaster.pid').exists(), 'CRASH_PRESTART_CHANGED')
        self.start_pg(); restored = self.postgres_identity(); new_control = self.cluster_control()
        require(restored['pid'] != original['pid'] and new_control == control, 'CRASH_RESTART_IDENTITY')
        linked = log.lstat(); require((linked.st_dev, linked.st_ino) == (info.st_dev, info.st_ino)
            and 0 < linked.st_size - info.st_size <= 1024**2, 'CRASH_RECOVERY_LOG')
        with log.open('rb') as stream: stream.seek(info.st_size); recovery = stream.read(1024**2+1)
        require(b'automatic recovery in progress' in recovery
            and (b'redo starts at' in recovery or b'redo is not required' in recovery), 'CRASH_WAL_RECOVERY_MISSING')
        result = {'schema_version': 'encrypted-pg-restart-result-v1', 'restart_intent_sha256': digest(restart),
            'postgres': restored, 'control': new_control, 'wal_recovery_log_sha256': hashlib.sha256(recovery).hexdigest(),
            'automatic_wal_recovery_observed': True, 'same_pgdata': True, 'same_system_identifier': True}
        crash_file(self.root / 'crash-restart.result.json', result)
        self.receipt.update(crash_outcome_unknown=False, crash_load_clients=LOAD_CLIENTS,
            crash_load_operations=LOAD_CLIENTS*LOAD_OPERATIONS_PER_CLIENT, automatic_wal_recovery_observed=True)
        self.record('CRASH_RESTORED_TLS'); self.crash_unknown = False

    def close_storage(self):
        require(not getattr(self, 'crash_unknown', False), 'CRASH_RECONCILIATION_REQUIRED')
        if self.pg:
            self.pg_command(['pg_ctl', '-D', '/encrypted/data', '-w', '-t', '45', '-m', 'fast', 'stop']); self.pg = False; self.record()
        if self.mounted:
            self.mount_guard(); self.run(['sync', '-f', '/encrypted/data']); self.run(['umount', '/encrypted']); self.mounted = False; self.record()
        if self.mapped:
            self.mapper_guard(); self.run(['cryptsetup', 'close', self.mapper]); self.mapped = False; self.record()
            require(not Path('/dev/mapper/' + self.mapper).exists(), 'MAPPER_NOT_CLOSED')
        if self.loop:
            self.loop_guard(); self.run(['losetup', '--detach', self.loop]); self.loop = None; self.record()
            value = json.loads(self.run(['losetup', '--json', '--associated', str(self.file), '--output', 'NAME']).stdout)
            require(value.get('loopdevices') == [], 'LOOP_NOT_DETACHED')

    def wait(self, phase):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if (self.root / 'abort').exists(): raise DrillError('HOST_ABORT')
            path = self.root / (phase + '.json')
            if path.exists():
                value = json.loads(path.read_text()); require(value.get('nonce') == self.nonce and value.get('verified') is True, 'HOST_PHASE')
                return value
            time.sleep(.1)
        raise DrillError('HOST_PHASE_TIMEOUT')

    def initialize_pg(self):
        self.mount_guard(); require(self.run(['id', '-u', 'postgres']).stdout.strip() == str(POSTGRES_UID), 'POSTGRES_UID')
        require(self.run(['id', '-g', 'postgres']).stdout.strip() == str(POSTGRES_GID), 'POSTGRES_GID')
        for name in ('data', 'tls', 'socket'):
            path = Path('/encrypted') / name; path.mkdir(mode=0o700); os.chown(path, POSTGRES_UID, POSTGRES_GID)
        os.chown('/encrypted', POSTGRES_UID, POSTGRES_GID)
        password = (self.root / 'postgres-password').read_bytes()
        new_file(Path('/encrypted/password'), password); os.chown('/encrypted/password', POSTGRES_UID, POSTGRES_GID)
        self.pg_command(initdb_args())
        Path('/encrypted/password').unlink()
        self.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-out', '/custody/ca.key'])
        self.run(['openssl', 'req', '-x509', '-new', '-key', '/custody/ca.key', '-subj', '/CN=Tulshe-owned-' + self.nonce, '-days', '1', '-out', '/custody/ca.crt'])
        self.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-out', '/encrypted/tls/server.key'])
        self.run(['openssl', 'req', '-new', '-key', '/encrypted/tls/server.key', '-subj', '/CN=localhost', '-out', '/custody/server.csr'])
        new_file(self.root / 'server.ext', b'subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n')
        self.run(['openssl', 'x509', '-req', '-in', '/custody/server.csr', '-CA', '/custody/ca.crt', '-CAkey', '/custody/ca.key', '-CAcreateserial', '-days', '1', '-extfile', '/custody/server.ext', '-out', '/encrypted/tls/server.crt'])
        for path in Path('/encrypted/tls').iterdir(): path.chmod(0o600); os.chown(path, POSTGRES_UID, POSTGRES_GID)
        # A second unrelated CA establishes a real verify-full rejection case.
        self.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=Unrelated-drill-CA', '-days', '1', '-keyout', '/custody/wrong-ca.key', '-out', '/custody/wrong-ca.crt'])
        for path in self.root.iterdir():
            if path.is_file() and not path.is_symlink():
                path.chmod(0o600); os.chown(path, self.root.stat().st_uid, self.root.stat().st_gid)
        config = "\nlisten_addresses='*'\nport=5432\nssl=on\nssl_min_protocol_version='TLSv1.3'\nssl_max_protocol_version='TLSv1.3'\nssl_cert_file='/encrypted/tls/server.crt'\nssl_key_file='/encrypted/tls/server.key'\nmax_connections=8\nshared_buffers='32MB'\nunix_socket_directories='/encrypted/socket'\nlogging_collector=off\n"
        with Path('/encrypted/data/postgresql.conf').open('a') as stream: stream.write(config)
        Path('/encrypted/data/pg_hba.conf').write_text('local all all peer\nhostssl all all 0.0.0.0/0 scram-sha-256\nhostnossl all all 0.0.0.0/0 reject\n')
        self.start_pg()

    def perform(self):
        require(device_mapper_major(Path('/proc/devices').read_text()) == self.dm_major, 'HOST_DEVICE_MAPPER_CHANGED')
        validate_base(Path('/etc/alpine-release').read_text().strip(), self.run(['id', '-u', 'postgres']).stdout.strip(),
                      self.run(['id', '-g', 'postgres']).stdout.strip(), self.run(['postgres', '--version']).stdout)
        self.receipt['tool_packages_sha256'] = file_sha('/tulshe-tool-packages.txt')
        self.receipt['tool_packages'] = Path('/tulshe-tool-packages.txt').read_text().splitlines()
        self.receipt['foreign_loops_before_sha256'] = digest(self.loop_inventory())
        before = self.loop_inventory(); backing_file(self.file)
        require(not Path('/dev/mapper/' + self.mapper).exists(), 'MAPPER_EXISTS')
        try:
            try: self.attach()
            except (OSError, DrillError) as error: raise KernelUnavailable('LOOP_KERNEL_UNAVAILABLE') from error
            self.loop_guard()
            require(self.run(['cryptsetup', 'isLuks', self.loop], accepted=(0, 1)).returncode == 1, 'BACKING_ALREADY_FORMATTED')
            self.run(['cryptsetup', 'luksFormat', '--batch-mode', '--type', 'luks2', '--cipher', 'aes-xts-plain64', '--key-size', '512',
                '--pbkdf', 'argon2id', '--pbkdf-memory', '65536', '--pbkdf-parallel', '1', '--iter-time', '100', '--key-file', '/custody/luks.key', self.loop])
            self.receipt['luks_uuid'] = self.run(['cryptsetup', 'luksUUID', self.loop]).stdout.strip()
            metadata = json.loads(self.run(['cryptsetup', 'luksDump', '--dump-json-metadata', self.loop]).stdout)
            require(metadata['segments']['0']['encryption'] == 'aes-xts-plain64' and metadata['keyslots']['0']['kdf']['type'] == 'argon2id', 'LUKS_FORMAT')
            self.receipt['luks_metadata_sha256'] = digest(metadata)
            try: self.open()
            except (OSError, DrillError) as error: raise KernelUnavailable('DEVICE_MAPPER_KERNEL_UNAVAILABLE') from error
            self.mapper_guard(); self.run(['mkfs.ext4', '-q', '-m', '0', '-L', 'tulshe-' + self.nonce[:12], '/dev/mapper/' + self.mapper])
            self.mount(); self.initialize_pg(); self.record('READY_TLS'); first = self.wait('first-verified')
            require(first.get('database_encoding') == 'UTF8', 'POSTGRES_ENCODING')
            self.receipt['postgres_encoding'] = 'UTF8'
            self.receipt['first_sql_digest'] = first['sql_sha256']; self.receipt['first_system_identifier_sha256'] = first['system_identifier_sha256']
            if self.crash_load:
                self.record('READY_CRASH_LOAD'); load = self.wait('crash-load-verified')
                self.crash_restart(first, load)
                recovered = self.wait('crash-restored-verified')
                require(recovered.get('ledger_sha256') == load['ledger_sha256']
                    and recovered.get('sql_sha256') == first['sql_sha256']
                    and recovered.get('system_identifier_sha256') == first['system_identifier_sha256']
                    and recovered.get('uncommitted_absent') is True
                    and recovered.get('original_backend_disconnected') is True, 'CRASH_SQL_CHANGED')
                self.receipt.update(crash_load_requested=True, crash_recovery_verified=True,
                    crash_load_ledger_sha256=load['ledger_sha256'], crash_uncommitted_absent=True, crash_load_no_replay=True)
            self.close_storage(); self.receipt['cold_closed_and_detached'] = True; self.record('COLD_CLOSED')
            # Reattach does not format or initialize the retained storage.
            self.attach(); self.loop_guard()
            wrong = self.run(['cryptsetup', 'open', '--type', 'luks2', '--test-passphrase', '--key-file', '/custody/wrong.key', self.loop], accepted=(0, 2))
            require(wrong.returncode == 2 and not Path('/dev/mapper/' + self.mapper).exists(), 'WRONG_KEY_ACCEPTED')
            self.receipt['wrong_key_rejected'] = True; self.open(); self.mount(); self.start_pg(); self.record('RESTORED_TLS')
            second = self.wait('restored-verified')
            require(second.get('database_encoding') == 'UTF8', 'POSTGRES_ENCODING')
            require(first['sql_sha256'] == second['sql_sha256'] and first['system_identifier_sha256'] == second['system_identifier_sha256'], 'COLD_SQL_CHANGED')
            if self.crash_load:
                require(second.get('ledger_sha256') == self.receipt['crash_load_ledger_sha256']
                    and second.get('uncommitted_absent') is True, 'CRASH_LOAD_COLD_CHANGED')
                self.receipt['crash_load_survived_cold_reopen'] = True
            self.receipt.update(cold_restore_sql_verified=True, tls13_verify_full=True, pgdata_and_wal_on_luks=True)
            self.record('VERIFIED')
        except BaseException as error:
            self.receipt['primary_error_code'] = error.code if isinstance(error, DrillError) else type(error).__name__
            raise
        finally:
            try:
                self.close_storage()
                after = self.loop_inventory(); require(after == before, 'FOREIGN_LOOP_INVENTORY_CHANGED')
                self.receipt['foreign_loops_preserved'] = True
                self.receipt['cleanup_complete'] = True
            finally: self.record()
        require(self.receipt.get('cold_restore_sql_verified') and self.receipt['cleanup_complete'], 'DRILL_INCOMPLETE')
        self.receipt['ciphertext_sha256'] = file_sha(self.file)
        marker = ('drill-' + self.nonce).encode(); seen = False; tail = b''
        with self.file.open('rb') as stream:
            for block in iter(lambda: stream.read(1024**2), b''):
                if marker in tail + block: seen = True; break
                tail = block[-len(marker):]
        require(not seen, 'PLAINTEXT_CANARY_ON_BACKING')
        self.receipt['plaintext_canary_absent_from_backing'] = True
        self.record('PASS')


def inner_main(nonce, expected_dm_major, *, allow_local_mount_profile=False, crash_load=False):
    os.umask(0o077); worker = Inner(nonce, expected_dm_major, allow_local_mount_profile=allow_local_mount_profile, crash_load=crash_load)
    def interrupted(_signal, _frame): raise DrillError('INTERRUPTED')
    signal.signal(signal.SIGTERM, interrupted)
    try: worker.perform(); return 0
    except BaseException as error:
        worker.receipt['error_code'] = error.code if isinstance(error, DrillError) else type(error).__name__
        worker.record('BLOCKED' if isinstance(error, KernelUnavailable) else 'FAIL')
        return 2 if isinstance(error, KernelUnavailable) else 1
    finally: worker.log.close()


def docker(args, *, timeout=60, accepted=(0,), log=None):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout)
    if log:
        with Path(log).open('a') as stream: stream.write(json.dumps({'docker_operation': args[0], 'returncode': result.returncode}) + '\n' + result.stdout + result.stderr + '\n')
    require(result.returncode in accepted, 'DOCKER_' + args[0].upper())
    return result.stdout.strip()


def inspect(kind, ident):
    result = subprocess.run(['docker', kind, 'inspect', ident], capture_output=True, text=True, timeout=15)
    if result.returncode:
        if 'no such' in result.stderr.lower() or 'not found' in result.stderr.lower(): return None
        raise DrillError('DOCKER_INSPECT')
    return json.loads(result.stdout)[0]


def host_sql(folder, port, nonce, *, initialize):
    import psycopg
    args = {'host': '127.0.0.1', 'port': port, 'user': 'postgres', 'dbname': 'postgres',
        'password': (folder / 'postgres-password').read_text().strip(), 'connect_timeout': 5,
        'sslmode': 'verify-full', 'sslrootcert': str(folder / 'ca.crt'),
        'ssl_min_protocol_version': 'TLSv1.3', 'ssl_max_protocol_version': 'TLSv1.3'}
    marker = 'drill-' + nonce
    with psycopg.connect(**args) as conn:
        encoding = conn.execute('SHOW server_encoding').fetchone()[0]
        version = conn.execute('SHOW server_version_num').fetchone()[0]
        validate_sql_encoding_version(encoding, version)
        ssl = conn.execute('SELECT ssl,version,cipher,bits FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()
        require(ssl[0] is True and ssl[1] == 'TLSv1.3' and ssl[3] >= 128, 'TLS13_REQUIRED')
        path = conn.execute('SHOW data_directory').fetchone()[0]; require(path == '/encrypted/data', 'PGDATA_ON_LUKS')
        if initialize:
            conn.execute('CREATE TABLE drill_canary(marker text PRIMARY KEY)'); conn.execute('INSERT INTO drill_canary VALUES (%s)', (marker,))
            conn.execute('CREATE TABLE drill_ledger(id integer PRIMARY KEY,amount bigint NOT NULL)')
            conn.execute('INSERT INTO drill_ledger VALUES (1,100),(2,-30),(3,-70)')
        rows = conn.execute('SELECT id,amount FROM drill_ledger ORDER BY id').fetchall()
        require(conn.execute('SELECT marker FROM drill_canary').fetchall() == [(marker,)], 'SQL_CANARY')
        system = conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0]
        sql_sha = canary_digest(marker, rows)
    failures = {}
    for label, override in [('wrong_ca', {'sslrootcert': str(folder / 'wrong-ca.crt')}),
            ('hostname_mismatch', {'host': 'does-not-match.invalid', 'hostaddr': '127.0.0.1'}),
            ('plaintext_denied', {'sslmode': 'disable'})]:
        try:
            with psycopg.connect(**(args | override)): pass
        except psycopg.OperationalError: failures[label] = True
        else: raise DrillError('TLS_NEGATIVE_ACCEPTED')
    return {'nonce': nonce, 'verified': True, 'sql_sha256': sql_sha, 'system_identifier_sha256': hashlib.sha256(system.encode()).hexdigest(),
            'tls_version': ssl[1], 'cipher': ssl[2], 'bits': ssl[3], 'negative_tls_cases': failures, 'postgres_version': '17.6',
            'database_encoding': encoding}


def load_connection_args(folder, port):
    require(type(port) is int and 1024 <= port <= 65535 and port != 55432, 'CRASH_LOOPBACK_PORT')
    return {'host': '127.0.0.1', 'port': port, 'user': 'postgres', 'dbname': 'postgres',
        'password': (folder / 'postgres-password').read_text().strip(), 'connect_timeout': 5,
        'sslmode': 'verify-full', 'sslrootcert': str(folder / 'ca.crt'),
        'ssl_min_protocol_version': 'TLSv1.3', 'ssl_max_protocol_version': 'TLSv1.3',
        'application_name': 'tulshe-owned-crash-load', 'autocommit': True}


def validate_load_connection(conn):
    conn.execute("SET statement_timeout='5s'"); conn.execute("SET lock_timeout='2s'")
    conn.execute("SET idle_in_transaction_session_timeout='180s'")
    values = conn.execute("SELECT current_setting('data_directory'),current_setting('max_connections'),"
        "current_setting('fsync'),current_setting('synchronous_commit'),current_setting('full_page_writes'),"
        "current_setting('server_encoding'),current_setting('server_version_num')").fetchone()
    require(values == ('/encrypted/data', '8', 'on', 'on', 'on', 'UTF8', '170006'), 'CRASH_DURABILITY_SETTINGS')
    ssl = conn.execute('SELECT ssl,version,bits FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()
    require(ssl[0] is True and ssl[1] == 'TLSv1.3' and ssl[2] >= 128, 'CRASH_TLS13_REQUIRED')


def load_operation(conn, operation):
    key, request_hash, amount = operation
    with conn.transaction():
        inserted = conn.execute('INSERT INTO drill_load_operations(id,request_hash) VALUES(%s,%s) '
            'ON CONFLICT(id) DO NOTHING RETURNING id', (key, request_hash)).fetchone()
        old = conn.execute('SELECT request_hash FROM drill_load_operations WHERE id=%s FOR UPDATE', (key,)).fetchone()
        require(old == (request_hash,), 'CRASH_IDEMPOTENCY_CONFLICT')
        if inserted:
            conn.execute('INSERT INTO drill_load_postings(operation_id,ordinal,amount) VALUES(%s,1,%s),(%s,2,%s)',
                (key, amount, key, -amount))
        require(conn.execute('SELECT ordinal,amount FROM drill_load_postings WHERE operation_id=%s ORDER BY ordinal',
            (key,)).fetchall() == [(1, amount), (2, -amount)], 'CRASH_IDEMPOTENCY_LEDGER')
    return bool(inserted)


def load_snapshot(folder, port, nonce):
    import psycopg
    with psycopg.connect(**load_connection_args(folder, port)) as conn:
        validate_load_connection(conn)
        operations = conn.execute('SELECT id,request_hash FROM drill_load_operations ORDER BY id').fetchall()
        postings = conn.execute('SELECT operation_id,ordinal,amount FROM drill_load_postings ORDER BY operation_id,ordinal').fetchall()
        pending = conn.execute('SELECT id FROM drill_uncommitted ORDER BY id').fetchall()
        sha = workload_digest(nonce, operations, postings, pending)
        system = conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0]
        lsn = conn.execute('SELECT pg_current_wal_flush_lsn()::text').fetchone()[0]
        require(type(lsn) is str and re.fullmatch('[0-9A-F]+/[0-9A-F]+', lsn), 'CRASH_WAL_LSN')
    return {'ledger_sha256': sha, 'system_identifier_sha256': hashlib.sha256(system.encode()).hexdigest(),
        'flushed_wal_lsn': lsn, 'operations': len(operations), 'postings': len(postings), 'uncommitted_absent': True}


class CrashLoad:
    """At most4 concurrent connections; one uncommitted backend survives until crash."""
    def __init__(self, folder, port, nonce):
        import psycopg
        self.folder, self.port, self.nonce = folder, port, nonce
        self.args = load_connection_args(folder, port); self.connect = psycopg.connect
        self.ready_events = [Event() for _ in range(LOAD_CLIENTS)]
        self.release = Event(); self.abort = Event(); self.pending_backend_pid = None
        self.pool = None; self.futures = []; self.pending_hold_deadline_unix_ms = None
        with self.connect(**self.args) as conn:
            validate_load_connection(conn)
            with conn.transaction():
                conn.execute('CREATE TABLE drill_load_operations(id text PRIMARY KEY,request_hash text NOT NULL)')
                conn.execute('CREATE TABLE drill_load_postings(operation_id text REFERENCES drill_load_operations(id),'
                    'ordinal smallint CHECK(ordinal IN (1,2)),amount bigint NOT NULL,PRIMARY KEY(operation_id,ordinal))')
                conn.execute('CREATE TABLE drill_uncommitted(id text PRIMARY KEY)')
        self.pool = ThreadPoolExecutor(max_workers=LOAD_CLIENTS)
        try:
            for client in range(LOAD_CLIENTS): self.futures.append(self.pool.submit(self.worker, client))
        except BaseException:
            self.close(); raise

    def worker(self, client):
        import psycopg
        conn = self.connect(**self.args)
        try:
            validate_load_connection(conn)
            ops = workload_operations(self.nonce)[client*LOAD_OPERATIONS_PER_CLIENT:(client+1)*LOAD_OPERATIONS_PER_CLIENT]
            for operation in ops:
                require(not self.abort.is_set(), 'CRASH_LOAD_ABORTED')
                require(load_operation(conn, operation) is True, 'CRASH_ORIGINAL_NOT_INSERTED')
                require(load_operation(conn, operation) is False, 'CRASH_DUPLICATE_INSERTED')
            if client != LOAD_CLIENTS-1:
                self.ready_events[client].set(); return {'committed_operations': len(ops), 'idempotent_retries': len(ops)}
            # Explicit BEGIN, never an auto-committing context: success/failure
            # teardown can only roll this sentinel back, never commit it.
            conn.execute('BEGIN')
            conn.execute('INSERT INTO drill_uncommitted VALUES(%s)', ('uncommitted-' + self.nonce,))
            self.pending_backend_pid = conn.execute('SELECT pg_backend_pid()').fetchone()[0]
            self.pending_hold_deadline_unix_ms = int(time.time()*1000)+LOAD_HOLD_SECONDS*1000
            self.ready_events[client].set()
            require(self.release.wait(LOAD_HOLD_SECONDS), 'CRASH_PENDING_WAIT_TIMEOUT')
            try: conn.execute('SELECT 1')
            except psycopg.OperationalError:
                return {'committed_operations': len(ops), 'idempotent_retries': len(ops), 'original_backend_disconnected': True}
            raise DrillError('CRASH_PENDING_BACKEND_NOT_DISCONNECTED')
        finally:
            try: conn.rollback()
            except psycopg.Error: pass
            conn.close()

    def prepared(self):
        deadline = time.monotonic()+LOAD_READY_SECONDS
        while time.monotonic() < deadline:
            for future in self.futures:
                if future.done() and future.exception() is not None: future.result()
            if all(event.is_set() for event in self.ready_events) and all(f.done() for f in self.futures[:-1]):
                require(type(self.pending_backend_pid) is int and self.pending_backend_pid > 0, 'CRASH_PENDING_BACKEND')
                return load_snapshot(self.folder, self.port, self.nonce)
            time.sleep(.05)
        raise DrillError('CRASH_LOAD_READY_TIMEOUT')

    def disconnected(self):
        self.release.set()
        results = [future.result(timeout=10) for future in self.futures]
        require(sum(r['committed_operations'] for r in results) == LOAD_CLIENTS*LOAD_OPERATIONS_PER_CLIENT
            and sum(r['idempotent_retries'] for r in results) == LOAD_CLIENTS*LOAD_OPERATIONS_PER_CLIENT
            and results[-1].get('original_backend_disconnected') is True, 'CRASH_LOAD_COMPLETION')

    def close(self):
        self.abort.set(); self.release.set()
        if self.pool: self.pool.shutdown(wait=True, cancel_futures=True)


def await_state(folder, cid, expected, *, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        path = folder / 'inner.json'
        if path.exists():
            value = json.loads(path.read_bytes())
            if value.get('status') == expected: return value
            if value.get('status') in {'FAIL', 'BLOCKED'}: raise DrillError('INNER_' + value['status'])
        row = inspect('container', cid)
        require(row and row['State']['Running'], 'CONTAINER_EXITED')
        time.sleep(.2)
    raise DrillError('PHASE_TIMEOUT')


def public_receipt(private):
    fields = {'schema_version', 'status', 'error_code', 'base_image_id', 'tool_image_id', 'source_sha256', 'cold_restore_sql_verified',
        'tls13_verify_full', 'pgdata_and_wal_on_luks', 'wrong_key_rejected', 'cold_closed_and_detached', 'plaintext_canary_absent_from_backing',
        'foreign_loops_preserved', 'cleanup_complete', 'container_removed', 'network_removed', 'ciphertext_sha256',
        'luks_metadata_sha256', 'first_sql_digest', 'first_system_identifier_sha256', 'main_database_touched',
        'managed_kms_qualified', 'cloud_storage_qualified', 'production_eligible', 'device_mapper_major',
        'local_mount_profile_requested', 'kernel_keyring_used', 'kernel_volume_key_transport', 'postgres_encoding',
        'crash_load_requested', 'crash_recovery_verified', 'crash_load_clients', 'crash_load_operations',
        'crash_load_ledger_sha256', 'crash_uncommitted_absent', 'crash_load_no_replay', 'crash_load_survived_cold_reopen',
        'automatic_wal_recovery_observed', 'crash_outcome_unknown'}
    result = {key: private[key] for key in fields if key in private}
    boolean_fields = fields - {'schema_version', 'status', 'error_code', 'base_image_id', 'tool_image_id', 'source_sha256',
        'ciphertext_sha256', 'luks_metadata_sha256', 'first_sql_digest', 'first_system_identifier_sha256', 'device_mapper_major', 'kernel_volume_key_transport', 'postgres_encoding',
        'crash_load_clients', 'crash_load_operations', 'crash_load_ledger_sha256'}
    require(all(type(result[key]) is bool for key in boolean_fields & set(result)), 'PUBLIC_SCALAR')
    require(result.get('schema_version') == '1.0.0' and result.get('status') in {'PASS', 'FAIL', 'BLOCKED'}, 'PUBLIC_SCALAR')
    for key in ('source_sha256', 'ciphertext_sha256', 'luks_metadata_sha256', 'first_sql_digest', 'first_system_identifier_sha256', 'crash_load_ledger_sha256'):
        require(key not in result or type(result[key]) is str and re.fullmatch('[a-f0-9]{64}', result[key]), 'PUBLIC_SCALAR')
    for key in ('base_image_id', 'tool_image_id'):
        require(key not in result or type(result[key]) is str and re.fullmatch('sha256:[a-f0-9]{64}', result[key]), 'PUBLIC_SCALAR')
    require('error_code' not in result or type(result['error_code']) is str and re.fullmatch('[A-Z][A-Za-z0-9_]{0,95}', result['error_code']), 'PUBLIC_SCALAR')
    if 'device_mapper_major' in result: device_rules(result['device_mapper_major'])
    require('kernel_volume_key_transport' not in result or result['kernel_volume_key_transport'] == 'direct-dmcrypt-table-disable-keyring', 'PUBLIC_SCALAR')
    require('postgres_encoding' not in result or result['postgres_encoding'] == 'UTF8', 'PUBLIC_SCALAR')
    for key, expected in (('crash_load_clients', LOAD_CLIENTS), ('crash_load_operations', LOAD_CLIENTS*LOAD_OPERATIONS_PER_CLIENT)):
        require(key not in result or type(result[key]) is int and result[key] == expected, 'PUBLIC_SCALAR')
    result['scope'] = 'one local owned LUKS2 filesystem with PostgreSQL17.6 cold reopen and TLS1.3 verify-full; no cloud or managed-KMS qualification'
    if result.get('crash_load_requested'):
        result['scope'] += '; bounded synthetic load and one PostgreSQL immediate-stop WAL recovery, not OS/power/storage-failure or fleet qualification'
    return result


def finish_owned(folder, receipt, *, nonce, name, network, image, cid, nid, port, network_requested, container_requested,
                 dm_major=DEFAULT_DM_MAJOR, allow_local_mount_profile=False):
    """Reconcile exact own acknowledgements and remove only confirmed resources."""
    if nid is None and network_requested:
        row = inspect('network', network)
        if row:
            require(row['Name'] == network and row['Labels'].get(LABEL) == nonce, 'NETWORK_CLEANUP_IDENTITY')
            nid = row['Id']
    if cid is None and container_requested:
        row = inspect('container', name)
        if row:
            cid = row['Id']
            owned_container(row, nonce=nonce, cid=cid, image=image, folder=folder, network_id=nid, port=port,
                            dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
    if cid:
        atomic(folder / 'abort', {'nonce': nonce})
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            row = inspect('container', cid)
            if not row or not row['State']['Running']: break
            time.sleep(.25)
        row = inspect('container', cid)
        inner_path = folder / 'inner.json'
        if inner_path.exists():
            inner = json.loads(inner_path.read_bytes()); receipt.update({key: value for key, value in inner.items() if key not in {'status', 'error_code'}})
        if row:
            owned_container(row, nonce=nonce, cid=cid, image=image, folder=folder, network_id=nid, port=port,
                            dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
            safe = receipt.get('crash_outcome_unknown', False) is False and (
                receipt.get('cleanup_complete') is True or row['State'].get('Status') == 'created')
            if not row['State']['Running'] and safe:
                docker(['rm', cid]); receipt['container_removed'] = inspect('container', cid) is None
        else: receipt['container_removed'] = True
    else: receipt['container_removed'] = True
    if nid and receipt['container_removed']:
        row = inspect('network', nid)
        require(row and row['Id'] == nid and row['Name'] == network and row['Labels'].get(LABEL) == nonce and not row.get('Containers'), 'NETWORK_CLEANUP_IDENTITY')
        docker(['network', 'rm', nid]); receipt['network_removed'] = inspect('network', nid) is None
    elif not nid: receipt['network_removed'] = True


def execute(folder, *, allow_local_mount_profile=False, crash_load=False):
    require(type(crash_load) is bool, 'CRASH_FLAG')
    os.umask(0o077); folder = Path(folder)
    require(folder.is_absolute() and folder.parent.resolve() == folder.parent and folder.parent.is_dir() and not folder.exists(), 'NEW_CUSTODY_DIRECTORY')
    folder.mkdir(mode=0o700); private_directory(folder)
    nonce = secrets.token_hex(12); name = 'tulshe-luks-pg-' + nonce; network = name + '-net'; tag = name + '-tools'
    receipt = {'schema_version': '1.0.0', 'status': 'FAIL', 'nonce': nonce, 'base_image_id': BASE_IMAGE,
        'source_sha256': file_sha(Path(__file__)), 'main_database_touched': False, 'managed_kms_qualified': False,
        'cloud_storage_qualified': False, 'production_eligible': False, 'cleanup_complete': False,
        'container_removed': False, 'network_removed': False, 'local_mount_profile_requested': allow_local_mount_profile}
    if crash_load: receipt['crash_load_requested'] = True
    atomic(folder / 'custody.json', receipt); cid = nid = image = None; port = None; load_worker = None
    network_requested = container_requested = False
    dm_major = DEFAULT_DM_MAJOR
    try:
        for path in ('/dev/loop-control', '/dev/mapper/control'):
            try: require(stat.S_ISCHR(Path(path).stat().st_mode), 'KERNEL_CONTROL_DEVICE')
            except (OSError, DrillError): raise KernelUnavailable('REQUIRED_KERNEL_DEVICE_UNAVAILABLE') from None
        try: dm_major = device_mapper_major(Path('/proc/devices').read_text())
        except (OSError, DrillError): raise KernelUnavailable('DEVICE_MAPPER_UNAVAILABLE') from None
        receipt['device_mapper_major'] = dm_major
        require(inspect('image', BASE_IMAGE)['Id'] == BASE_IMAGE, 'BASE_IMAGE')
        require(inspect('container', name) is None and inspect('network', network) is None and inspect('image', tag) is None, 'NONCE_COLLISION')
        context = folder / 'build'; context.mkdir(mode=0o700); new_file(context / 'Dockerfile', tool_dockerfile(nonce).encode())
        log = folder / 'docker-private.log'; new_file(log, b'')
        docker(build_args(nonce, tag, context), timeout=600, log=log)
        image = inspect('image', tag)['Id']; require(re.fullmatch('sha256:[a-f0-9]{64}', image), 'TOOL_IMAGE')
        receipt['tool_image_id'] = image
        fd = os.open(folder / 'volume.img', os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try: os.ftruncate(fd, BACKING_BYTES); os.fsync(fd)
        finally: os.close(fd)
        for filename in ('luks.key', 'wrong.key'): new_file(folder / filename, secrets.token_bytes(64))
        new_file(folder / 'postgres-password', secrets.token_hex(32).encode() + b'\n')
        with socket.socket() as sock: sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        network_requested = True
        nid = docker(['network', 'create', '--driver', 'bridge', '--label', LABEL + '=' + nonce, network], log=log)
        receipt.update(network_id=nid, network_name=network, loopback_port=port); atomic(folder / 'custody.json', receipt)
        container_requested = True
        cid = docker(container_args(folder=folder, nonce=nonce, image=image, network=network, port=port,
                                   dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile, crash_load=crash_load), log=log)
        receipt.update(container_id=cid, container_name=name); atomic(folder / 'custody.json', receipt)
        owned_container(inspect('container', cid), nonce=nonce, cid=cid, image=image, folder=folder, network_id=nid, port=port,
                        dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
        docker(['start', cid], log=log)
        owned_container(inspect('container', cid), nonce=nonce, cid=cid, image=image, folder=folder, network_id=nid, port=port,
                        dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
        await_state(folder, cid, 'READY_TLS')
        first = host_sql(folder, port, nonce, initialize=True); atomic(folder / 'first-verified.json', first)
        if crash_load:
            await_state(folder, cid, 'READY_CRASH_LOAD')
            owned = inspect('container', cid)
            owned_container(owned, nonce=nonce, cid=cid, image=image, folder=folder, network_id=nid, port=port,
                dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
            process = process_identity(owned['State']['Pid']); container = {'id': cid, 'process': process}
            load_worker = CrashLoad(folder, port, nonce); loaded = load_worker.prepared()
            require(loaded['system_identifier_sha256'] == first['system_identifier_sha256'], 'CRASH_LOAD_CLUSTER_CHANGED')
            load = {**loaded, 'schema_version': 'encrypted-pg-crash-load-v1', 'nonce': nonce, 'verified': True,
                'clients': LOAD_CLIENTS, 'container': container, 'sql_sha256': first['sql_sha256'],
                'pending_backend_pid': load_worker.pending_backend_pid, 'pending_hold_deadline_unix_ms': load_worker.pending_hold_deadline_unix_ms,
                'durable_idempotent_retries': LOAD_CLIENTS*LOAD_OPERATIONS_PER_CLIENT}
            crash_file(folder / 'crash-load-verified.json', load)
            await_state(folder, cid, 'CRASH_RESTORED_TLS')
            load_worker.disconnected(); recovered = load_snapshot(folder, port, nonce)
            check = host_sql(folder, port, nonce, initialize=False)
            require(check['sql_sha256'] == first['sql_sha256'] and check['system_identifier_sha256'] == first['system_identifier_sha256']
                and recovered['ledger_sha256'] == loaded['ledger_sha256'], 'CRASH_RESTORE_MISMATCH')
            owned = inspect('container', cid)
            owned_container(owned, nonce=nonce, cid=cid, image=image, folder=folder, network_id=nid, port=port,
                dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
            require(process_identity(owned['State']['Pid']) == process, 'CRASH_CONTAINER_RESTARTED')
            crash_file(folder / 'crash-restored-verified.json', {**check, **recovered, 'original_backend_disconnected': True})
        await_state(folder, cid, 'RESTORED_TLS')
        restored = host_sql(folder, port, nonce, initialize=False); require(first['sql_sha256'] == restored['sql_sha256'] and
            first['system_identifier_sha256'] == restored['system_identifier_sha256'], 'COLD_RESTORE_MISMATCH')
        if crash_load:
            final_load = load_snapshot(folder, port, nonce)
            require(final_load['ledger_sha256'] == loaded['ledger_sha256']
                and final_load['system_identifier_sha256'] == first['system_identifier_sha256'], 'CRASH_LOAD_COLD_MISMATCH')
            restored.update(final_load)
        atomic(folder / 'restored-verified.json', restored)
        await_state(folder, cid, 'PASS'); receipt.update(json.loads((folder / 'inner.json').read_bytes())); receipt['status'] = 'PASS'
    except BaseException as error:
        receipt['error_code'] = error.code if isinstance(error, DrillError) else type(error).__name__
        receipt['status'] = 'BLOCKED' if isinstance(error, KernelUnavailable) or receipt['error_code'] == 'INNER_BLOCKED' else 'FAIL'
    finally:
        if load_worker is not None:
            try: load_worker.close()
            except BaseException: receipt.update(status='FAIL', error_code='CRASH_CLIENT_CLEANUP_UNCONFIRMED')
        # Ask the owned inner state machine to unwind; never force-kill an
        # unknown process, detach-all, close an unverified mapper or delete data.
        try:
            finish_owned(folder, receipt, nonce=nonce, name=name, network=network, image=image, cid=cid, nid=nid, port=port,
                         network_requested=network_requested, container_requested=container_requested,
                         dm_major=dm_major, allow_local_mount_profile=allow_local_mount_profile)
        except BaseException as error:
            receipt.update(status='FAIL', error_code=error.code if isinstance(error, DrillError) else 'CLEANUP_UNCONFIRMED')
        if receipt['status'] == 'PASS' and not (receipt['cleanup_complete'] and receipt['container_removed'] and receipt['network_removed']):
            receipt.update(status='FAIL', error_code='CUSTODY_CLEANUP_INCOMPLETE')
        receipt['finished_at'] = datetime.now(timezone.utc).isoformat(); atomic(folder / 'custody.json', receipt)
        atomic(folder / 'public-summary.json', public_receipt(receipt))
    return public_receipt(receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--execute-local', action='store_true'); parser.add_argument('--folder', type=Path)
    parser.add_argument('--allow-local-mount-profile', action='store_true', help='Explicitly request apparmor=unconfined only for this owned nonprivileged local drill container; never an automatic retry')
    parser.add_argument('--crash-load', action='store_true', help='Explicitly add one bounded4-client synthetic workload and one journalled PostgreSQL immediate stop/WAL restart before the clean cold-reopen drill')
    parser.add_argument('--inner', action='store_true', help=argparse.SUPPRESS); parser.add_argument('--nonce', help=argparse.SUPPRESS)
    parser.add_argument('--expected-dm-major', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inner: return inner_main(args.nonce, args.expected_dm_major, allow_local_mount_profile=args.allow_local_mount_profile, crash_load=args.crash_load)
    if not args.execute_local: print(json.dumps(plan(allow_local_mount_profile=args.allow_local_mount_profile, crash_load=args.crash_load), indent=2)); return 0
    require(args.folder is not None, 'EXPLICIT_PRIVATE_FOLDER_REQUIRED')
    result = execute(args.folder, allow_local_mount_profile=args.allow_local_mount_profile, crash_load=args.crash_load); print(json.dumps(result, sort_keys=True)); return 0 if result['status'] == 'PASS' else 2 if result['status'] == 'BLOCKED' else 1


if __name__ == '__main__': raise SystemExit(main())
