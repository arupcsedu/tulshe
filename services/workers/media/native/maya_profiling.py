"""Private exact-job profiling control; default off, CPU parent stays Torch-free."""
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import math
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
RESULT_SCHEMA = 'maya-profile-parent-outcome-v1'
SUPERVISION = {None, 'finalization_deadline', 'native_deadline', 'cancel', 'signal', 'source-error'}
# Static producer codes only: model exception text/identifiers never enter a receipt.
STATIC_ERRORS = frozenset('''
KERNEL_PROFILE_PUBLICATION_FAILED
REQUEST_ANONYMOUS_MEMFD_REQUIRED
REQUEST_CHILD_IDENTITY
REQUEST_CUDA_DRAIN_UNCONFIRMED
REQUEST_CUPTI_UNAVAILABLE
REQUEST_DUPLICATE_ROOT
REQUEST_EMPTY_KERNEL
REQUEST_EXCLUSIVE_SCOPE
REQUEST_EXPORT_ALIAS_CHANGED
REQUEST_EXPORT_ALIAS_ENTRIES
REQUEST_EXPORT_DIRECTORY_CHANGED
REQUEST_EXPORT_LIMIT
REQUEST_EXPORT_MAIN_THREAD
REQUEST_EXPORT_MEMFD_CHANGED
REQUEST_EXPORT_PARENT_CHANGED
REQUEST_EXPORT_SIZE
REQUEST_EXPORT_TMPFS_REQUIRED
REQUEST_FINALIZATION_BUDGET
REQUEST_INTENT_FIELDS
REQUEST_INTENT_HASH
REQUEST_KERNEL_DEVICE
REQUEST_KERNEL_OUTSIDE
REQUEST_KERNEL_PHASE_CROSSING
REQUEST_MEASUREMENT_FAILED
REQUEST_MEMFD_SEALS_REQUIRED
REQUEST_MEMFD_UNAVAILABLE
REQUEST_ONE_LOGICAL_DEVICE
REQUEST_OUTER_MARKER_CLOSE_FAILED
REQUEST_PHASES_INCOMPLETE
REQUEST_PHASE_CUDA_SYNC_FAILED
REQUEST_PHASE_DRAIN_UNCONFIRMED
REQUEST_PHASE_MARKERS
REQUEST_PHASE_MARKER_CLOSE_FAILED
REQUEST_PHASE_ORDER
REQUEST_PHASE_SEQUENCE
REQUEST_PHYSICAL_DEVICE_CHANGED
REQUEST_PRIMARY_ATTEMPT_FAILED
REQUEST_PROFILER_ALREADY_ACTIVE
REQUEST_PROFILER_DRAIN_UNCONFIRMED
REQUEST_PROFILER_SETUP_FAILED
REQUEST_PROJECTED_EVENTS
REQUEST_PROJECTED_FIELDS
REQUEST_PROJECTED_JSON
REQUEST_PROJECTED_LIMIT
REQUEST_RAW_LIMIT
REQUEST_ROOT_FIELDS
REQUEST_SELECTED_EVENTS
REQUEST_SOURCE_CATEGORY
REQUEST_SOURCE_EVENTS
REQUEST_TRACE_BUDGET
REQUEST_TRACE_COMPLETE
REQUEST_TRACE_DEVICE
REQUEST_TRACE_FIELDS
REQUEST_TRACE_NUMBER
REQUEST_TRACE_PHASE
REQUEST_UUID
REQUEST_WARMUP_GENERATION_MISSING
TRACE_BINARY_SOURCE
TRACE_CATEGORY_LIMIT
TRACE_CHUNK_BOUND
TRACE_DERIVED_LIMIT
TRACE_DEVICE_MAP
TRACE_DUPLICATE_KEY
TRACE_EVENTS_MISSING
TRACE_EVENT_CATEGORY
TRACE_EVENT_FORMAT
TRACE_EXTRACTION_FAILED
TRACE_FORMAT
TRACE_NUMBER
TRACE_OUTPUT_EXISTS
TRACE_PRIVATE_DIRECTORY
TRACE_RECEIPT_PATH
TRACE_ROOT_KEYS
TRACE_SELECTED_EVENT_LIMIT
TRACE_SELECTED_FIELDS
TRACE_SOURCE_CHANGED
TRACE_SOURCE_EVENT_LIMIT
TRACE_SOURCE_FILE
TRACE_SOURCE_LIMIT
TRACE_SOURCE_OVERWRITE
TRACE_SOURCE_PATH
TRACE_TRAILING_DATA
TRACE_UTF8
TRACE_VALUE_LIMIT
'''.split())
KERNEL_FIELDS = {'run_uuid', 'profile_sha256', 'wire_body_sha256', 'child_scope_sha256', 'child_pid',
    'child_start_ticks', 'profiler_drained', 'cuda_drained', 'measurement_sha256', 'measurement_status', 'measurement_errors'}


def technical_metadata(value, selection, policy):
    """Closed scalar projection; no finish-reason/license/other free-form text."""
    maya.need(type(value) is dict, 'KERNEL_RESULT_METADATA')
    original = selection['wire_body']; params = maya.settings(original['prompt'], original['parameters'])
    fixed = {'schema_version': '1.0.0', 'model_id': maya.MODEL, 'release_id': maya.RELEASE,
        'upstream_revision': maya.REVISION, 'capability_id': maya.CAPABILITY,
        'runtime_image_digest': original['runtime_image_digest'], 'adapter_digest': original['adapter_digest'],
        'checkpoint_digest': original['checkpoint_digest'], 'asset_approval_digest': policy['assets_sha256'],
        'wheel_manifest_sha256': policy['wheel_manifest_sha256'], 'toolchain_manifest_sha256': policy['toolchain_manifest_sha256'],
        'physical_gpu_uuid': policy['physical_gpu_uuid'], 'physical_device': 4, 'logical_cuda_device': 0,
        'mime_type': 'audio/wav', 'codec': 'pcm_s16le', 'sample_rate': 24000, 'channels': 1,
        'voice': params['voice'], 'language': 'bn', 'seed': params['seed'], 'duration_limit_seconds': params['duration_seconds'],
        'engineering_only': True, 'human_reviewed': False, 'quality_qualified': False,
        'stock_named_voice': True, 'speaker_embedding_used': False, 'reference_audio_used': False,
        'input_training_included': False, 'generation_chains': 1, 'text_completion_qualified': False,
        'engine': 'maya3-native-stock', 'synthetic': False, 'qualified': False, 'environment_profile': 'gpu-staging'}
    maya.need(all(type(value.get(key)) is type(item) and value[key] == item for key, item in fixed.items()), 'KERNEL_RESULT_METADATA')
    hashes = ('sha256', 'tokenizer_digest', 'template_digest', 'compiler_sha256')
    maya.need(all(maya.sha(value.get(key)) for key in hashes), 'KERNEL_RESULT_METADATA')
    numbers = {'size_bytes': (45, maya.MAX_BYTES), 'duration_ms': (100, params['duration_seconds'] * 1000),
               'torch_peak_allocated_bytes': (0, maya.MAX_TORCH_BYTES), 'torch_peak_reserved_bytes': (0, maya.MAX_TORCH_BYTES)}
    maya.need(all(type(value.get(key)) is int and low <= value[key] <= high for key, (low, high) in numbers.items()), 'KERNEL_RESULT_METADATA')
    seconds = value.get('completion_seconds')
    maya.need(type(seconds) in (int, float) and math.isfinite(seconds) and 0 <= seconds <= maya.EXECUTION_SECONDS, 'KERNEL_RESULT_METADATA')
    return {key: value[key] for key in (*fixed, *hashes, *numbers, 'completion_seconds')}


def _artifact_digest(path):
    path = Path(path); descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        maya.need(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and before.st_nlink == 1
                  and 44 < before.st_size <= maya.MAX_BYTES, 'KERNEL_RESULT_ARTIFACT')
        checksum = hashlib.sha256(); size = 0
        while block := stream.read(65536):
            size += len(block); maya.need(size <= maya.MAX_BYTES, 'KERNEL_RESULT_ARTIFACT'); checksum.update(block)
        after = os.fstat(stream.fileno()); linked = path.lstat()
    fields = ('st_dev', 'st_ino', 'st_uid', 'st_nlink', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    maya.need(tuple(getattr(before, k) for k in fields) == tuple(getattr(after, k) for k in fields)
              == tuple(getattr(linked, k) for k in fields) and size == before.st_size, 'KERNEL_RESULT_ARTIFACT_CHANGED')
    return {'sha256': checksum.hexdigest(), 'size_bytes': size}


def retain_result(selection, result, identity, scope, *, original_raw=None, artifact=None,
                  reaped=False, forced=False, supervision_reason=None, drain_confirmed=False):
    """Persist one technical parent observation before raw Store cleanup.

    Missing/untrusted child results remain explicitly unknown. Raw bytes are
    hashed only as source-bound provenance, not independently reconstructable
    from this intentionally smaller projection. This never changes GPU custody.
    """
    if selection is None: return None
    maya.need(type(selection) is dict and set(selection) == {'wire_body', 'wire_body_sha256', 'profile_sha256',
              'run_uuid', 'claim_id', 'root_identity'} and maya.sha(scope) and maya.sha(selection['claim_id'])
              and supervision_reason in SUPERVISION and all(type(x) is bool for x in (reaped, forced, drain_confirmed)), 'KERNEL_RESULT_SCOPE')
    expected_claim = {key: item for key, item in selection.items() if key != 'wire_body'} | {'child_scope_sha256': scope}
    claim_path = MEASUREMENT_ROOT / ('claim-' + selection['claim_id'] + '.json')
    claim_raw = private_read(claim_path)
    maya.need(list(root_identity()) == selection['root_identity'] and maya.strict_json(claim_raw) == expected_claim
              and wire_hash(selection['wire_body']) == selection['wire_body_sha256'], 'KERNEL_RESULT_CLAIM')
    policy_raw = private_read(PROFILE_FILE); policy = maya.strict_json(policy_raw)
    maya.need(sha(policy_raw) == selection['profile_sha256'] and type(policy) is dict and set(policy) == PROFILE_FIELDS
              and policy['adapter_digest'] == selection['wire_body']['adapter_digest'] == maya.source_digest(), 'KERNEL_RESULT_PROFILE')
    if identity is not None:
        maya.need(type(identity) is dict and set(identity) == {'pid', 'start_ticks'} and type(identity['pid']) is int
                  and identity['pid'] > 0 and str(int(identity['start_ticks'])) == str(identity['start_ticks'])
                  and int(identity['start_ticks']) > 0, 'KERNEL_RESULT_CHILD_IDENTITY')
    maya.need(original_raw is None or type(original_raw) is bytes and 0 < len(original_raw) <= 65536, 'KERNEL_RESULT_RAW_BOUND')
    progress = None
    progress_path = MEASUREMENT_ROOT / ('progress-' + selection['claim_id'] + '.json')
    if progress_path.exists() or progress_path.is_symlink():
        progress_raw = private_read(progress_path); observed = maya.strict_json(progress_raw)
        finalizer = maya.strict_json(private_read(MEASUREMENT_ROOT / ('finalizing-' + selection['claim_id'] + '.json')))
        fields = {'schema_version', 'stage', 'run_uuid', 'profile_sha256', 'child_scope_sha256',
                  'child_pid', 'child_start_ticks', 'intent_sha256', 'raw_size_bytes', 'export_elapsed_seconds'}
        maya.need(identity is not None and type(observed) is dict and set(observed) == fields
                  and observed['schema_version'] == 'maya-profile-export-progress-v1' and observed['stage'] == 'sealed-export'
                  and observed['run_uuid'] == selection['run_uuid'] and observed['profile_sha256'] == selection['profile_sha256']
                  and observed['child_scope_sha256'] == scope and observed['child_pid'] == identity['pid']
                  and observed['child_start_ticks'] == int(identity['start_ticks']) and maya.sha(observed['intent_sha256'])
                  and all(finalizer.get(key) == observed[key] for key in ('run_uuid', 'profile_sha256', 'child_scope_sha256',
                      'child_pid', 'child_start_ticks', 'intent_sha256'))
                  and type(observed['raw_size_bytes']) is int and 0 < observed['raw_size_bytes'] <= 512 * 1024**2
                  and type(observed['export_elapsed_seconds']) in (int, float) and math.isfinite(observed['export_elapsed_seconds'])
                  and 0 <= observed['export_elapsed_seconds'] <= maya.EXECUTION_SECONDS, 'KERNEL_RESULT_PROGRESS_SCOPE')
        progress = {'sha256': sha(progress_raw), 'value': observed}
    projection = None; artifact_value = None
    if drain_confirmed and identity is not None and original_raw is not None:
        maya.need(reaped and type(result) is dict and maya.strict_json(original_raw) == result
                  and result.get('scope_sha256') == scope and result.get('adapter_digest') == maya.source_digest()
                  and result.get('cuda_synchronized_before_exit') is True
                  and result.get('state') in {'completed', 'failed', 'cancelled'}
                  and checked_parent_result(result.get('kernel_profile'), selection, scope, identity), 'KERNEL_RESULT_VALIDATED_CHILD')
        state = result['kernel_profile']
        maya.need(set(state) == KERNEL_FIELDS and type(state['measurement_errors']) is list and len(state['measurement_errors']) <= 16
                  and len(set(state['measurement_errors'])) == len(state['measurement_errors'])
                  and all(type(code) is str and code in STATIC_ERRORS for code in state['measurement_errors']), 'KERNEL_RESULT_PROFILE_OUTCOME')
        maya.need((state['measurement_status'] == 'CAPTURED' and maya.sha(state['measurement_sha256']) and not state['measurement_errors'])
                  or (state['measurement_status'] == 'FAILED' and state['measurement_sha256'] is None), 'KERNEL_RESULT_PROFILE_OUTCOME')
        projection = {'scope_sha256': scope, 'adapter_digest': result['adapter_digest'], 'state': result['state'],
                      'cuda_synchronized_before_exit': True, 'kernel_profile': dict(state)}
        if result['state'] == 'completed':
            projected_metadata = technical_metadata(result.get('metadata'), selection, policy)
            artifact_value = _artifact_digest(artifact)
            maya.need(artifact_value == {key: projected_metadata[key] for key in ('sha256', 'size_bytes')}, 'KERNEL_RESULT_ARTIFACT_MISMATCH')
            projection['metadata'] = projected_metadata
        else:
            projection['failure_reported'] = True
    value = {'schema_version': RESULT_SCHEMA, 'claim_id': selection['claim_id'], 'claim_sha256': sha(claim_raw),
        'run_uuid': selection['run_uuid'], 'profile_sha256': selection['profile_sha256'], 'wire_body_sha256': selection['wire_body_sha256'],
        'child_scope_sha256': scope, 'adapter_digest': maya.source_digest(),
        'kind': 'validated_child_result' if projection is not None else 'parent_supervision',
        'child_identity': identity, 'reaped': reaped, 'forced': forced, 'supervision_reason': supervision_reason,
        'original_child_result_sha256': sha(original_raw) if original_raw is not None else None,
        'validated_child_result': projection, 'projection_sha256': sha(maya.packed(projection)) if projection is not None else None,
        'artifact': artifact_value, 'cuda_drain_confirmed': projection is not None,
        'export_progress': progress,
        'raw_child_bytes_retained': False, 'independent_raw_reconstruction_verified': False,
        'measurement_qualified': False, 'production_qualified': False}
    filename = 'result-' + selection['claim_id'] + '.json'
    new_file(filename, value, selection['root_identity'])
    maya.need(private_read(claim_path) == claim_raw and private_read(PROFILE_FILE) == policy_raw
              and private_read(MEASUREMENT_ROOT / filename) == maya.packed(value)
              and list(root_identity()) == selection['root_identity'], 'KERNEL_RESULT_CUSTODY_CHANGED')
    return {'sha256': sha(maya.packed(value)), 'kind': value['kind'], 'projection_sha256': value['projection_sha256']}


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
    from infra.gpu.request_profiler import FINALIZATION_SECONDS
    return (time.monotonic() if now is None else now) - value['started_monotonic'] >= FINALIZATION_SECONDS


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
        self.context = RequestProfiler(self.intent, torch_module=torch, finalizing=self.finalizing, progress=self.progress)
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

    def progress(self, stage, intent_sha256, raw_size_bytes, elapsed_seconds):
        try:
            from infra.gpu.request_kernel import MAX_RAW
            maya.need(stage == 'sealed-export' and self.intent is not None and intent_sha256 == sha(maya.packed(self.intent))
                      and type(raw_size_bytes) is int and 0 < raw_size_bytes <= MAX_RAW
                      and type(elapsed_seconds) in (int, float) and math.isfinite(elapsed_seconds)
                      and 0 <= elapsed_seconds <= maya.EXECUTION_SECONDS, 'KERNEL_PROFILE_PROGRESS_SCOPE')
            new_file('progress-' + self.selection['claim_id'] + '.json',
                {'schema_version': 'maya-profile-export-progress-v1', 'stage': stage,
                 'run_uuid': self.selection['run_uuid'], 'profile_sha256': self.selection['profile_sha256'],
                 'child_scope_sha256': self.scope, 'child_pid': self.pid, 'child_start_ticks': self.ticks,
                 'intent_sha256': intent_sha256, 'raw_size_bytes': raw_size_bytes, 'export_elapsed_seconds': elapsed_seconds},
                self.selection['root_identity'])
        except Exception:
            try: print('MAYA_PROFILE_EXPORT_PROGRESS_RETENTION_FAILED', flush=True)
            except Exception: pass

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
