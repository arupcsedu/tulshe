"""Bounded, privacy-minimal measurement of one exclusive child request.

No GPU, model, network, process, database or runtime lifecycle is invoked here.
Only the declared opaque request/phase markers and CUDA interval/device tokens
survive projection. Independent web, child-reap and device custody remain external.
"""
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import uuid

from . import kernel_extract as extract
from .attribution import gpu_uuid, union_seconds

SCHEMA = 'exclusive-request-recorded-kernels-v1'
PHASES = ('load', 'warmup', 'generation', 'teardown')
MAX_RAW = 512 * 1024**2
MAX_PROJECTED = 64 * 1024**2
MAX_EVENTS = 2000000
MAX_SELECTED = 500000
MAX_SECONDS = 900
PROJECTION_POLICY = 'Only exact declared request/phase markers and kernel cat/ph/ts/dur/device JSON tokens; names/other args/shapes/stacks/CPU operators/root metadata omitted.'
REPORT_FIELDS = frozenset(('schema_version', 'intent_sha256', 'raw_sha256', 'raw_size_bytes', 'source_event_count',
    'selected_event_count', 'full_source_scanned', 'projected_sha256', 'projected_size_bytes', 'projected_is_raw_trace',
    'raw_trace_persisted', 'projection_policy', 'physical_gpu_uuid', 'logical_device', 'recorded_kernel_union_seconds',
    'recorded_kernel_duration_sum_seconds', 'kernel_events', 'phases', 'measured_span_seconds', 'measurement_method',
    'coverage', 'lossless_capture_verified', 'cuda_graph_replay_coverage_independently_verified',
    'independent_web_and_child_custody_verified', 'batched_request_attribution', 'actual_operating_cost_verified',
    'production_qualified'))
PRODUCER_FIELDS = frozenset(('profiler_drained', 'cuda_drained', 'profiled_elapsed_seconds'))
HASH_FIELDS = frozenset(('campaign_sha256', 'job_sha256', 'request_sha256', 'workspace_sha256',
    'wire_body_sha256', 'child_scope_sha256', 'runtime_image_sha256', 'adapter_sha256',
    'wheel_manifest_sha256', 'toolchain_manifest_sha256', 'assets_sha256', 'profile_sha256'))
INTENT_FIELDS = HASH_FIELDS | {'schema_version', 'physical_gpu_uuid', 'physical_device', 'logical_device', 'child_run_uuid',
    'child_pid', 'child_start_ticks', 'host_clock_id', 'exclusive_one_shot', 'expected_child_launches'}


class RequestKernelError(ValueError): pass


def need(value, code):
    if not value: raise RequestKernelError(code)


def packed(value): return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
def digest(raw): return hashlib.sha256(raw).hexdigest()


def intent(value):
    need(type(value) is dict and set(value) == INTENT_FIELDS and value['schema_version'] == SCHEMA, 'REQUEST_INTENT_FIELDS')
    need(all(type(value[k]) is str and re.fullmatch('[0-9a-f]{64}', value[k]) for k in HASH_FIELDS), 'REQUEST_INTENT_HASH')
    need(value['physical_device'] == 4 and type(value['physical_device']) is int
         and value['logical_device'] == 0 and type(value['logical_device']) is int
         and value['exclusive_one_shot'] is True and value['expected_child_launches'] == 1
         and type(value['expected_child_launches']) is int, 'REQUEST_EXCLUSIVE_SCOPE')
    need(all(type(value[k]) is int and value[k] > 0 for k in ('child_pid', 'child_start_ticks')), 'REQUEST_CHILD_IDENTITY')
    try:
        gpu_uuid(value['physical_gpu_uuid'])
        need(all(type(value[k]) is str and str(uuid.UUID(value[k])) == value[k]
                 for k in ('child_run_uuid', 'host_clock_id')), 'REQUEST_UUID')
    except (ValueError, TypeError, AttributeError): raise RequestKernelError('REQUEST_UUID') from None
    return json.loads(packed(value))


def marker_names(value):
    scope = digest(packed(intent(value))); outer = 'tulshe.request.' + scope
    return {'outer': outer, **{phase: outer + '.phase.' + phase for phase in PHASES}}


def project(event, raw, names):
    category = event.get('cat')
    if category != 'kernel' and not (category == 'user_annotation' and event.get('name') in names): return None
    fields = extract.object_tokens(raw); selected = ['cat', 'ph', 'ts', 'dur']
    if category == 'user_annotation': selected.insert(1, 'name')
    need(all(name in fields for name in selected), 'REQUEST_TRACE_FIELDS')
    result = ['"' + name + '":' + fields[name] for name in selected]
    if category == 'kernel':
        need(type(event.get('args')) is dict and 'device' in event['args'], 'REQUEST_TRACE_DEVICE')
        args = extract.object_tokens(fields['args'])
        result.append('"args":{"device":' + args['device'] + '}')
    return '{' + ','.join(result) + '}'


def scan(stream, output, value, *, chunk_size=extract.CHUNK):
    """Validate and hash the complete raw stream without retaining raw events."""
    names = set(marker_names(value).values()); reader = extract.Reader(stream, chunk_size=chunk_size)
    events = selected = written = 0; root_keys = set()
    def write(raw):
        nonlocal written
        written += len(raw); need(written <= MAX_PROJECTED, 'REQUEST_PROJECTED_LIMIT'); output.write(raw)
    write(b'{"traceEvents":['); reader.char('{'); reader.whitespace()
    if reader.peek() != '}':
        while True:
            key, _ = reader.value()
            need(type(key) is str and len(key.encode()) <= 1024 and len(root_keys) < 256, 'REQUEST_ROOT_FIELDS')
            need(key not in root_keys, 'REQUEST_DUPLICATE_ROOT'); root_keys.add(key); reader.char(':')
            if key == 'traceEvents':
                reader.char('['); reader.whitespace()
                if reader.peek() != ']':
                    while True:
                        event, raw = reader.value(); events += 1
                        need(events <= MAX_EVENTS and type(event) is dict, 'REQUEST_SOURCE_EVENTS')
                        category = event.get('cat', '<missing>')
                        need(type(category) is str and 0 < len(category) <= 256
                             and all(32 <= ord(char) < 127 for char in category), 'REQUEST_SOURCE_CATEGORY')
                        selection = project(event, raw, names)
                        if selection is not None:
                            need(selected < MAX_SELECTED, 'REQUEST_SELECTED_EVENTS')
                            if selected: write(b',')
                            write(selection.encode()); selected += 1
                        reader.whitespace()
                        if reader.peek() == ']': break
                        reader.char(',')
                reader.char(']')
            else: reader.value()
            reader.whitespace()
            if reader.peek() == '}': break
            reader.char(',')
    reader.char('}'); reader.whitespace()
    need(reader.peek() == '' and reader.eof and 'traceEvents' in root_keys, 'REQUEST_TRACE_COMPLETE')
    need(reader.bytes <= MAX_RAW, 'REQUEST_RAW_LIMIT'); write(b']}\n')
    return {'raw_sha256': reader.hasher.hexdigest(), 'raw_size_bytes': reader.bytes,
            'source_event_count': events, 'selected_event_count': selected, 'full_source_scanned': True}


def number(value):
    need(type(value) in (int, Decimal) and type(value) is not bool, 'REQUEST_TRACE_NUMBER')
    value = Decimal(value); need(value.is_finite() and 0 <= value <= Decimal('1e18'), 'REQUEST_TRACE_NUMBER'); return value


def interval(event):
    need(event.get('ph') == 'X', 'REQUEST_TRACE_PHASE')
    start, duration = number(event.get('ts')), number(event.get('dur'))
    return start, start + duration


def summarize(raw, value):
    """Recompute observed interval unions; overlapping streams count once."""
    value = intent(value); names = marker_names(value)
    need(type(raw) is bytes and 0 < len(raw) <= MAX_PROJECTED, 'REQUEST_PROJECTED_LIMIT')
    try: trace = json.loads(raw, object_pairs_hook=extract.unique, parse_float=Decimal, parse_constant=extract.constant)
    except (ValueError, RecursionError): raise RequestKernelError('REQUEST_PROJECTED_JSON') from None
    need(type(trace) is dict and set(trace) == {'traceEvents'} and type(trace['traceEvents']) is list
         and 0 < len(trace['traceEvents']) <= MAX_SELECTED, 'REQUEST_PROJECTED_EVENTS')
    spans = {}; kernels = []
    for event in trace['traceEvents']:
        need(type(event) is dict, 'REQUEST_PROJECTED_FIELDS')
        if event.get('cat') == 'kernel':
            need(set(event) == {'cat', 'ph', 'ts', 'dur', 'args'} and type(event['args']) is dict
                 and set(event['args']) == {'device'} and type(event['args']['device']) is int
                 and event['args']['device'] == 0, 'REQUEST_KERNEL_DEVICE')
            start, end = interval(event); need(end > start, 'REQUEST_EMPTY_KERNEL'); kernels.append((start, end))
        else:
            need(set(event) == {'cat', 'name', 'ph', 'ts', 'dur'} and event['cat'] == 'user_annotation'
                 and event['name'] in names.values() and event['name'] not in spans, 'REQUEST_PHASE_MARKERS')
            spans[event['name']] = interval(event)
    need(set(spans) == set(names.values()), 'REQUEST_PHASE_MARKERS')
    begin, finish = spans[names['outer']]
    need(0 < finish - begin <= MAX_SECONDS * 1000000, 'REQUEST_TRACE_BUDGET')
    previous = begin; phase_intervals = {}
    for phase in PHASES:
        start, end = spans[names[phase]]
        need(previous <= start <= end <= finish, 'REQUEST_PHASE_ORDER'); previous = end; phase_intervals[phase] = []
    for start, end in kernels:
        need(begin <= start < end <= finish, 'REQUEST_KERNEL_OUTSIDE')
        matches = [phase for phase in PHASES if spans[names[phase]][0] <= start < end <= spans[names[phase]][1]]
        need(len(matches) == 1, 'REQUEST_KERNEL_PHASE_CROSSING')
        phase_intervals[matches[0]].append(((start - begin) / 1000000, (end - begin) / 1000000))
    need(phase_intervals['warmup'] and phase_intervals['generation'], 'REQUEST_WARMUP_GENERATION_MISSING')
    phases = {phase: {'kernel_events': len(rows), 'recorded_kernel_union_seconds': union_seconds(rows),
                     'recorded_kernel_duration_sum_seconds': float(sum((end - start for start, end in rows), Decimal(0)))}
              for phase, rows in phase_intervals.items()}
    all_intervals = [row for rows in phase_intervals.values() for row in rows]
    return {'physical_gpu_uuid': value['physical_gpu_uuid'], 'logical_device': 0,
            'recorded_kernel_union_seconds': union_seconds(all_intervals),
            'recorded_kernel_duration_sum_seconds': float(sum((end - start for start, end in all_intervals), Decimal(0))),
            'kernel_events': len(kernels), 'phases': phases,
            'measured_span_seconds': float((finish - begin) / 1000000),
            'measurement_method': 'Observed CUPTI/Kineto CUDA kernel interval union on one exclusive child device; memory copies, CPU work and idle time excluded.',
            'coverage': 'recorded_observations_only', 'lossless_capture_verified': False,
            'cuda_graph_replay_coverage_independently_verified': False,
            'independent_web_and_child_custody_verified': False, 'batched_request_attribution': False,
            'actual_operating_cost_verified': False, 'production_qualified': False}


def capture_projection(stream, value, *, chunk_size=extract.CHUNK):
    output = io.BytesIO()
    try: provenance = scan(stream, output, value, chunk_size=chunk_size)
    except extract.ExtractionError as error: raise RequestKernelError(str(error)) from None
    raw = output.getvalue(); metrics = summarize(raw, value)
    return raw, {'schema_version': SCHEMA, 'intent_sha256': digest(packed(intent(value))), **provenance,
                 'projected_sha256': digest(raw), 'projected_size_bytes': len(raw),
                 'projected_is_raw_trace': False, 'raw_trace_persisted': False,
                 'projection_policy': PROJECTION_POLICY,
                 **metrics}


def private_directory(path):
    path = Path(path)
    need(path.is_absolute() and path.resolve() == path, 'MEASUREMENT_DIRECTORY_PATH')
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        need(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
             'MEASUREMENT_DIRECTORY_PRIVATE')
        return descriptor
    except BaseException: os.close(descriptor); raise


def publish(path, value, projected, report, *, hook=lambda *_: None):
    """Exclusive new private projected evidence only; no raw trace or overwrite."""
    value = intent(value)
    need(type(report) is dict and (set(report) == REPORT_FIELDS or set(report) == REPORT_FIELDS | PRODUCER_FIELDS), 'MEASUREMENT_REPORT_FIELDS')
    need(report['schema_version'] == SCHEMA and report['projection_policy'] == PROJECTION_POLICY
         and report['full_source_scanned'] is True and report['projected_is_raw_trace'] is False
         and report['raw_trace_persisted'] is False, 'MEASUREMENT_REPORT_POLICY')
    need(type(report['raw_sha256']) is str and re.fullmatch('[0-9a-f]{64}', report['raw_sha256'])
         and type(report['raw_size_bytes']) is int and 0 < report['raw_size_bytes'] <= MAX_RAW
         and type(report['source_event_count']) is int and type(report['selected_event_count']) is int
         and 0 < report['selected_event_count'] <= report['source_event_count'] <= MAX_EVENTS
         and report['selected_event_count'] <= MAX_SELECTED, 'MEASUREMENT_PROVENANCE')
    if PRODUCER_FIELDS <= report.keys():
        need(report['profiler_drained'] is True and report['cuda_drained'] is True
             and type(report['profiled_elapsed_seconds']) in (int, float)
             and 0 <= report['profiled_elapsed_seconds'] <= MAX_SECONDS, 'MEASUREMENT_DRAIN')
    need(report['intent_sha256'] == digest(packed(value))
        and report['projected_sha256'] == digest(projected) and report['projected_size_bytes'] == len(projected), 'MEASUREMENT_BINDING')
    need(all(report.get(key) == item for key, item in summarize(projected, value).items()), 'MEASUREMENT_METRICS')
    path = Path(path); parent = private_directory(path.parent); descriptor = None
    def identity(info): return info.st_dev, info.st_ino, info.st_uid, stat.S_IMODE(info.st_mode)
    def guard():
        current = private_directory(path)
        try: need(identity(os.fstat(current)) == identity(os.fstat(descriptor)) == original, 'MEASUREMENT_DIRECTORY_CHANGED')
        finally: os.close(current)
        need(identity(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) == original, 'MEASUREMENT_DIRECTORY_CHANGED')
    try:
        os.mkdir(path.name, mode=0o700, dir_fd=parent); os.fsync(parent)
        descriptor = private_directory(path); original = identity(os.fstat(descriptor)); guard()
        records = (('intent.json', packed(value) + b'\n'), ('projected.json', projected), ('measurement.json', packed(report) + b'\n'))
        for name, raw in records:
            hook('before_write', name); guard()
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=descriptor)
            with os.fdopen(fd, 'wb') as outgoing: outgoing.write(raw); outgoing.flush(); os.fsync(outgoing.fileno())
            hook('after_write', name); guard()
        need(set(os.listdir(descriptor)) == {'intent.json', 'projected.json', 'measurement.json'}, 'MEASUREMENT_UNKNOWN_ENTRY')
        for name, expected in records:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
            with os.fdopen(fd, 'rb') as incoming:
                info = os.fstat(incoming.fileno())
                need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600
                     and info.st_nlink == 1 and info.st_size == len(expected)
                     and incoming.read(len(expected) + 1) == expected, 'MEASUREMENT_OUTPUT_CHANGED')
        os.fsync(descriptor); guard()
        return digest(packed(report) + b'\n')
    finally:
        if descriptor is not None: os.close(descriptor)
        os.close(parent)
