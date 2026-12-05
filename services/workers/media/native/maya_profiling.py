"""Private exact-job profiling control; default off, CPU parent stays Torch-free."""
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import time
import uuid

from . import maya

FLAG = 'TULSHE_MAYA_KERNEL_PROFILE_ENABLED'
PROFILE_FILE = Path('/run/maya-kernel-profile.json')
MEASUREMENT_ROOT = Path('/runtime/measurements')
SCHEMA = 'maya-exclusive-kernel-profile-v1'
PROFILE_FIELDS = {'schema_version', 'approved', 'expires_at', 'campaign_sha256', 'job_sha256',
    'request_sha256', 'workspace_sha256', 'wire_body_sha256', 'runtime_image_digest', 'adapter_digest',
    'wheel_manifest_sha256', 'toolchain_manifest_sha256', 'assets_sha256', 'physical_gpu_uuid', 'physical_device'}
WIRE_FIELDS = {'schema_version', 'request_id', 'workspace_id', 'job_id', 'capability_id', 'model_id',
    'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest', 'prompt', 'parameters'}


def sha(raw): return hashlib.sha256(raw).hexdigest()
def identifier(value): return sha(value.encode())
def wire_hash(body): return sha(json.dumps(body, sort_keys=True, separators=(',', ':')).encode())
def epoch(info): return info.st_dev, info.st_ino, info.st_uid, stat.S_IMODE(info.st_mode)


def private_read(path, maximum=65536):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as incoming:
        before = os.fstat(incoming.fileno())
        maya.need(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and stat.S_IMODE(before.st_mode) == 0o600
                  and before.st_nlink == 1 and 0 < before.st_size <= maximum, 'KERNEL_PROFILE_PRIVATE_FILE')
        raw = incoming.read(maximum + 1); after = os.fstat(incoming.fileno()); linked = path.lstat()
        maya.need((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                  == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                  == (linked.st_dev, linked.st_ino, linked.st_size, linked.st_mtime_ns, linked.st_ctime_ns)
                  and len(raw) == before.st_size, 'KERNEL_PROFILE_FILE_CHANGED')
        return raw


def root_identity():
    path = MEASUREMENT_ROOT
    maya.need(path.is_absolute() and path.resolve() == path, 'KERNEL_PROFILE_ROOT')
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        maya.need(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, 'KERNEL_PROFILE_ROOT')
        return epoch(info)
    finally: os.close(fd)


def new_file(name, value, expected_root):
    maya.need(root_identity() == tuple(expected_root), 'KERNEL_PROFILE_ROOT_CHANGED')
    root = os.open(MEASUREMENT_ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        maya.need(epoch(os.fstat(root)) == tuple(expected_root), 'KERNEL_PROFILE_ROOT_CHANGED')
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=root)
        with os.fdopen(fd, 'wb') as outgoing:
            outgoing.write(maya.packed(value)); outgoing.flush(); os.fsync(outgoing.fileno())
        os.fsync(root)
        maya.need(root_identity() == tuple(expected_root), 'KERNEL_PROFILE_ROOT_CHANGED')
    finally: os.close(root)


def profile():
    raw = private_read(PROFILE_FILE); value = maya.strict_json(raw)
    maya.need(type(value) is dict and set(value) == PROFILE_FIELDS and value['schema_version'] == SCHEMA
              and value['approved'] is True and type(value['physical_device']) is int and value['physical_device'] == 4,
              'KERNEL_PROFILE_APPROVAL')
    hashes = ('campaign_sha256', 'job_sha256', 'request_sha256', 'workspace_sha256', 'wire_body_sha256',
              'adapter_digest', 'wheel_manifest_sha256', 'toolchain_manifest_sha256', 'assets_sha256')
    maya.need(all(maya.sha(value[key]) for key in hashes), 'KERNEL_PROFILE_PINS')
    maya.need(type(value['runtime_image_digest']) is str and value['runtime_image_digest'].startswith('sha256:')
              and maya.sha(value['runtime_image_digest'][7:]), 'KERNEL_PROFILE_PINS')
    from infra.gpu.attribution import gpu_uuid
    maya.need(gpu_uuid(value['physical_gpu_uuid']) == value['physical_gpu_uuid'], 'KERNEL_PROFILE_DEVICE')
    try:
        expires = datetime.fromisoformat(value['expires_at'])
        remaining = (expires - datetime.now(timezone.utc)).total_seconds()
        maya.need(expires.utcoffset().total_seconds() == 0 and 0 < remaining <= 86400, 'KERNEL_PROFILE_EXPIRED')
    except (ValueError, TypeError, AttributeError): maya.need(False, 'KERNEL_PROFILE_EXPIRED')
    return value, sha(raw)


def select(body, gpu_uuid, runtime_digest, pins, toolchain):
    flag = os.getenv(FLAG, '')
    if flag in ('', '0'): return None
    maya.need(flag == '1', 'KERNEL_PROFILE_OPT_IN')
    value, checksum = profile()
    maya.need(set(body) == WIRE_FIELDS and value['job_sha256'] == identifier(body['job_id'])
              and value['request_sha256'] == identifier(body['request_id'])
              and value['workspace_sha256'] == identifier(body['workspace_id'])
              and value['wire_body_sha256'] == wire_hash(body), 'KERNEL_PROFILE_JOB_SCOPE')
    maya.need(value['physical_gpu_uuid'] == gpu_uuid and value['runtime_image_digest'] == runtime_digest == body['runtime_image_digest']
              and value['adapter_digest'] == body['adapter_digest'] == maya.source_digest()
              and value['wheel_manifest_sha256'] == maya.WHEEL_SHA256
              and value['toolchain_manifest_sha256'] == toolchain['system_manifest_sha256']
              and value['assets_sha256'] == pins['asset_approval_digest'], 'KERNEL_PROFILE_RELEASE_SCOPE')
    claim_id = sha(maya.packed({'campaign': value['campaign_sha256'], 'job': value['job_sha256']}))
    return {'wire_body': body, 'wire_body_sha256': value['wire_body_sha256'], 'profile_sha256': checksum,
            'run_uuid': str(uuid.uuid4()), 'claim_id': claim_id, 'root_identity': list(root_identity())}


def claim(selection, payload):
    if selection is None: return
    new_file('claim-' + selection['claim_id'] + '.json',
             {key: value for key, value in selection.items() if key != 'wire_body'} | {'child_scope_sha256': sha(payload)},
             selection['root_identity'])


def finalization_expired(selection, scope, identity, now=None):
    if selection is None: return False
    path = MEASUREMENT_ROOT / ('finalizing-' + selection['claim_id'] + '.json')
    try: value = maya.strict_json(private_read(path))
    except FileNotFoundError: return False
    expected = {'run_uuid': selection['run_uuid'], 'profile_sha256': selection['profile_sha256'],
                'child_scope_sha256': scope, 'child_pid': identity['pid'], 'child_start_ticks': int(identity['start_ticks'])}
    maya.need(type(value) is dict and set(value) == set(expected) | {'started_monotonic', 'intent_sha256'}
              and all(value[key] == item for key, item in expected.items()) and maya.sha(value['intent_sha256'])
              and type(value['started_monotonic']) in (int, float)
              and 0 <= value['started_monotonic'] <= (time.monotonic() if now is None else now), 'KERNEL_PROFILE_FINALIZER_SCOPE')
    return (time.monotonic() if now is None else now) - value['started_monotonic'] >= 30


def checked_parent_result(value, selection, scope, identity):
    if selection is None: return True
    expected = {'run_uuid': selection['run_uuid'], 'profile_sha256': selection['profile_sha256'],
                'wire_body_sha256': selection['wire_body_sha256'], 'child_scope_sha256': scope,
                'child_pid': identity['pid'], 'child_start_ticks': int(identity['start_ticks']),
                'profiler_drained': True, 'cuda_drained': True}
    return type(value) is dict and all(type(value.get(key)) is type(item) and value[key] == item for key, item in expected.items())


class Session:
    def __init__(self, body, raw, selection):
        maya.need(type(selection) is dict and set(selection) == {'wire_body', 'wire_body_sha256', 'profile_sha256',
                  'run_uuid', 'claim_id', 'root_identity'}, 'KERNEL_PROFILE_CHILD_FIELDS')
        value, checksum = profile(); original = selection['wire_body']
        maya.need(os.getenv(FLAG) == '1' and checksum == selection['profile_sha256']
                  and set(original) == WIRE_FIELDS and wire_hash(original) == selection['wire_body_sha256'] == value['wire_body_sha256']
                  and all(body.get(key) == item for key, item in original.items())
                  and set(body) == WIRE_FIELDS | {'tokenizer_digest', 'template_digest', 'asset_approval_digest', 'wheel_manifest_sha256'},
                  'KERNEL_PROFILE_CHILD_SCOPE')
        maya.need(value['job_sha256'] == identifier(original['job_id']) and value['request_sha256'] == identifier(original['request_id'])
                  and value['workspace_sha256'] == identifier(original['workspace_id'])
                  and selection['claim_id'] == sha(maya.packed({'campaign': value['campaign_sha256'], 'job': value['job_sha256']}))
                  and str(uuid.UUID(selection['run_uuid'])) == selection['run_uuid']
                  and list(root_identity()) == selection['root_identity'], 'KERNEL_PROFILE_CHILD_SCOPE')
        scope = sha(raw); recorded = maya.strict_json(private_read(MEASUREMENT_ROOT / ('claim-' + selection['claim_id'] + '.json')))
        maya.need(recorded == {key: item for key, item in selection.items() if key != 'wire_body'} | {'child_scope_sha256': scope},
                  'KERNEL_PROFILE_CLAIM_CHANGED')
        self.body = body; self.selection = selection; self.profile = value; self.scope = scope; self.context = None
        self.pid = os.getpid(); self.ticks = int(Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19])
        self.measurement_sha256 = None; self.errors = []; self.intent = None

    def start(self, torch, pins, toolchain):
        from infra.gpu.request_profiler import RequestProfiler
        from infra.gpu.request_kernel import SCHEMA as intent_schema
        value = self.profile
        maya.need(profile()[1] == self.selection['profile_sha256'] and value['runtime_image_digest'] == self.body['runtime_image_digest']
                  and value['adapter_digest'] == self.body['adapter_digest'] == maya.source_digest()
                  and value['assets_sha256'] == pins['asset_approval_digest'] and value['wheel_manifest_sha256'] == maya.WHEEL_SHA256
                  and value['toolchain_manifest_sha256'] == toolchain['system_manifest_sha256'], 'KERNEL_PROFILE_RELEASE_SCOPE')
        self.intent = {'schema_version': intent_schema, 'campaign_sha256': value['campaign_sha256'],
            'job_sha256': value['job_sha256'], 'request_sha256': value['request_sha256'], 'workspace_sha256': value['workspace_sha256'],
            'wire_body_sha256': value['wire_body_sha256'], 'child_scope_sha256': self.scope,
            'runtime_image_sha256': self.body['runtime_image_digest'][7:], 'adapter_sha256': value['adapter_digest'],
            'wheel_manifest_sha256': value['wheel_manifest_sha256'], 'toolchain_manifest_sha256': value['toolchain_manifest_sha256'],
            'assets_sha256': value['assets_sha256'], 'profile_sha256': self.selection['profile_sha256'],
            'physical_gpu_uuid': value['physical_gpu_uuid'], 'physical_device': 4, 'logical_device': 0,
            'child_run_uuid': self.selection['run_uuid'], 'child_pid': self.pid, 'child_start_ticks': self.ticks,
            'host_clock_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'exclusive_one_shot': True, 'expected_child_launches': 1}
        self.context = RequestProfiler(self.intent, torch_module=torch, finalizing=self.finalizing)
        self.context.__enter__()

    def phase(self, name):
        # Cleanup must still run after an earlier model failure. Missing phases
        # cause null measurement; they must never prevent Engine.close itself.
        if self.context is None or (name == 'teardown' and self.context.next_phase != 3): return nullcontext()
        return self.context.phase(name)

    def finalizing(self, stage, intent_sha256):
        maya.need(stage == 'projecting-recorded-kernels', 'KERNEL_PROFILE_FINALIZER_SCOPE')
        new_file('finalizing-' + self.selection['claim_id'] + '.json',
            {'run_uuid': self.selection['run_uuid'], 'profile_sha256': self.selection['profile_sha256'],
             'child_scope_sha256': self.scope, 'child_pid': self.pid, 'child_start_ticks': self.ticks,
             'started_monotonic': time.monotonic(), 'intent_sha256': intent_sha256}, self.selection['root_identity'])

    def finish(self, primary):
        if self.context is None: return
        self.context.__exit__(*primary)
        if self.context.measurement is not None:
            from infra.gpu.request_kernel import publish
            try:
                maya.need(list(root_identity()) == self.selection['root_identity'], 'KERNEL_PROFILE_ROOT_CHANGED')
                self.measurement_sha256 = publish(MEASUREMENT_ROOT / ('capture-' + self.selection['claim_id']),
                    self.intent, self.context.projected, self.context.measurement)
            except Exception: self.errors.append('KERNEL_PROFILE_PUBLICATION_FAILED')

    def result(self):
        context = self.context
        return {'run_uuid': self.selection['run_uuid'], 'profile_sha256': self.selection['profile_sha256'],
                'wire_body_sha256': self.selection['wire_body_sha256'], 'child_scope_sha256': self.scope,
                'child_pid': self.pid, 'child_start_ticks': self.ticks,
                'profiler_drained': bool(context is not None and context.profiler_drained),
                'cuda_drained': bool(context is not None and context.cuda_drained),
                'measurement_sha256': self.measurement_sha256, 'measurement_status':
                    'CAPTURED' if self.measurement_sha256 else 'FAILED',
                'measurement_errors': self.errors + ([] if context is None else context.errors)}
