"""Synthetic bounded CPU tests; no torch import, GPU, web, SQL or cloud call."""
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import resource
import signal
import shutil
import stat
import sys
import tempfile
import threading
from types import SimpleNamespace

import pytest

BASE = Path(__file__).resolve().parents[1]
for name in ('request_kernel', 'request_profiler'):
    spec = importlib.util.spec_from_file_location('infra.gpu.' + name, BASE / 'infra/gpu' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
kernel = sys.modules['infra.gpu.request_kernel']; producer = sys.modules['infra.gpu.request_profiler']
UUID = 'GPU-00000000-0000-0000-0000-000000000004'
SECRET = 'PRIVATE_PROMPT_SHAPE_STACK_INPUT_MUST_NOT_SURVIVE'


@pytest.fixture
def scope(monkeypatch):
    monkeypatch.setattr(producer, '_LOCK', threading.Lock())
    return {**{key: hashlib.sha256(key.encode()).hexdigest() for key in kernel.HASH_FIELDS},
            'schema_version': kernel.SCHEMA, 'physical_gpu_uuid': UUID, 'physical_device': 4, 'logical_device': 0,
            'child_run_uuid': '00000000-0000-0000-0000-000000000123', 'host_clock_id': '00000000-0000-0000-0000-000000000456',
            'child_pid': 123, 'child_start_ticks': 456, 'exclusive_one_shot': True, 'expected_child_launches': 1}


def trace(scope):
    names = kernel.marker_names(scope)
    events = [{'cat': 'user_annotation', 'name': names[key], 'ph': 'X', 'ts': start, 'dur': duration,
               'args': {'input': SECRET}, 'stack': SECRET}
              for key, start, duration in [('outer', 0, 1000), ('load', 10, 80), ('warmup', 100, 200),
                                            ('generation', 300, 400), ('teardown', 700, 100)]]
    events += [{'cat': 'kernel', 'name': SECRET, 'ph': 'X', 'ts': start, 'dur': duration,
                'args': {'device': 0, 'shape': [SECRET], 'stack': SECRET, 'input': SECRET}, 'stack': SECRET}
               for start, duration in [(120, 100), (180, 100), (320, 100), (350, 100)]]
    events += [{'cat': 'cpu_op', 'name': SECRET, 'ph': 'X', 'ts': 0, 'dur': 1000, 'args': {'input': SECRET}},
               {'cat': 'gpu_memcpy', 'name': SECRET, 'ph': 'X', 'ts': 0, 'dur': 1000, 'args': {'device': 1}}]
    return {'traceEvents': events, SECRET: {'shape': [SECRET], 'stack': SECRET}}


def raw(scope): return json.dumps(trace(scope), separators=(',', ':')).encode()
def capture(scope, data=None, **kwargs): return kernel.capture_projection(io.BytesIO(raw(scope) if data is None else data), scope, **kwargs)


def test_union_counts_overlap_once_and_excludes_copy_cpu_idle(scope):
    projected, result = capture(scope)
    assert result['recorded_kernel_union_seconds'] == pytest.approx(.00029)
    assert result['recorded_kernel_duration_sum_seconds'] == pytest.approx(.0004)
    assert result['phases']['warmup']['recorded_kernel_union_seconds'] == pytest.approx(.00016)
    assert result['phases']['generation']['recorded_kernel_union_seconds'] == pytest.approx(.00013)
    assert result['phases']['load']['kernel_events'] == result['phases']['teardown']['kernel_events'] == 0
    assert result['kernel_events'] == 4 and result['selected_event_count'] == 9
    assert result['raw_sha256'] == hashlib.sha256(raw(scope)).hexdigest()
    assert result['projected_sha256'] == hashlib.sha256(projected).hexdigest()
    assert result['coverage'] == 'recorded_observations_only'
    assert not any(result[key] for key in ('raw_trace_persisted', 'lossless_capture_verified',
        'cuda_graph_replay_coverage_independently_verified', 'independent_web_and_child_custody_verified',
        'batched_request_attribution', 'actual_operating_cost_verified', 'production_qualified'))


@pytest.mark.parametrize('chunk', [1, 7, 65536])
def test_exact_numeric_tokens_and_privacy_projection_across_stream_boundaries(scope, chunk):
    original = raw(scope).replace(b'"ts":120,', b'"ts":120.12500000000000000001,')
    projected, result = capture(scope, original, chunk_size=chunk)
    assert b'120.12500000000000000001' in projected
    assert SECRET.encode() not in projected and SECRET not in json.dumps(result)
    assert 'name' not in next(row for row in json.loads(projected)['traceEvents'] if row['cat'] == 'kernel')


@pytest.mark.parametrize('change', ['foreign-device', 'boolean-device', 'outside', 'crossing', 'gap', 'negative', 'zero',
                                    'missing-warmup', 'missing-generation', 'duplicate-outer', 'missing-phase', 'overlap-phase', 'wrong-scope'])
def test_invalid_or_incomplete_coverage_never_becomes_zero_or_success(scope, change):
    source = trace(scope); events = source['traceEvents']; names = kernel.marker_names(scope)
    if change == 'foreign-device': events[5]['args']['device'] = 1
    elif change == 'boolean-device': events[5]['args']['device'] = False
    elif change == 'outside': events[5]['ts'] = 2000
    elif change == 'crossing': events[5].update(ts=250, dur=100)
    elif change == 'gap': events[5].update(ts=95, dur=1)
    elif change == 'negative': events[5]['dur'] = -1
    elif change == 'zero': events[5]['dur'] = 0
    elif change == 'missing-warmup': source['traceEvents'] = [row for row in events if not (row['cat'] == 'kernel' and row['ts'] < 300)]
    elif change == 'missing-generation': source['traceEvents'] = [row for row in events if not (row['cat'] == 'kernel' and row['ts'] >= 300)]
    elif change == 'duplicate-outer': events.append(copy.deepcopy(events[0]))
    elif change == 'missing-phase': source['traceEvents'] = [row for row in events if row.get('name') != names['teardown']]
    elif change == 'overlap-phase': events[3]['ts'] = 299
    else: scope = dict(scope, wire_body_sha256='a' * 64)
    with pytest.raises(kernel.RequestKernelError): capture(scope, json.dumps(source).encode())


@pytest.mark.parametrize('data', [b'{}', b'{"traceEvents":[],"traceEvents":[]}', b'{"traceEvents":[{"cat":"cpu","x":1,"x":2}]}',
                                  b'{"traceEvents":[]}extra', b'{"traceEvents":[NaN]}', b'{"traceEvents":[]}\xff'])
def test_full_source_validation_includes_omitted_fields_and_trailing_data(scope, data):
    with pytest.raises(kernel.RequestKernelError): capture(scope, data, chunk_size=1)


@pytest.mark.parametrize('field,value', [('wire_body_sha256', 'unknown'), ('child_scope_sha256', 'A' * 64),
    ('physical_device', 0), ('logical_device', 4), ('expected_child_launches', 2), ('exclusive_one_shot', False),
    ('child_pid', True), ('child_start_ticks', 0), ('child_run_uuid', 'unknown'), ('physical_gpu_uuid', 'GPU-4')])
def test_closed_opaque_binding_rejects_invalid_scope(scope, field, value):
    scope[field] = value
    with pytest.raises(kernel.RequestKernelError): kernel.intent(scope)


def test_intent_does_not_accept_prompt_output_shape_stack_or_extra_fields(scope):
    for key in ('prompt', 'output', 'shape', 'stack', 'context'):
        with pytest.raises(kernel.RequestKernelError): kernel.intent(dict(scope, **{key: SECRET}))


@pytest.mark.parametrize('bound', ['raw', 'projected', 'events', 'selected', 'value'])
def test_static_bounds_fail_closed(scope, monkeypatch, bound):
    if bound == 'raw': monkeypatch.setattr(kernel, 'MAX_RAW', len(raw(scope)) - 1)
    elif bound == 'projected': monkeypatch.setattr(kernel, 'MAX_PROJECTED', 10)
    elif bound == 'events': monkeypatch.setattr(kernel, 'MAX_EVENTS', 3)
    elif bound == 'selected': monkeypatch.setattr(kernel, 'MAX_SELECTED', 3)
    else: monkeypatch.setattr(kernel.extract, 'MAX_EVENT', 100)
    with pytest.raises(kernel.RequestKernelError): capture(scope)


def test_private_evidence_contains_only_projected_trace_and_closed_receipts(scope, tmp_path):
    tmp_path.chmod(0o700); projected, report = capture(scope); output = tmp_path / 'measurement'
    receipt_sha = kernel.publish(output, scope, projected, report)
    assert receipt_sha == hashlib.sha256((output / 'measurement.json').read_bytes()).hexdigest()
    assert set(p.name for p in output.iterdir()) == {'intent.json', 'projected.json', 'measurement.json'}
    for path in output.iterdir():
        assert path.stat().st_mode & 0o777 == 0o600 and SECRET.encode() not in path.read_bytes()
    with pytest.raises(FileExistsError): kernel.publish(output, scope, projected, report)


@pytest.mark.parametrize('change', ['directory', 'symlink', 'mode', 'file', 'unknown'])
def test_measurement_publication_custody_change_preserves_unknowns_and_refuses_success(scope, tmp_path, change):
    tmp_path.chmod(0o700); projected, report = capture(scope); output = tmp_path / 'measurement'; moved = tmp_path / 'original'
    def mutate(stage, name):
        if stage != 'after_write' or name != 'projected.json': return
        if change in ('directory', 'symlink'):
            output.rename(moved)
            if change == 'symlink': output.symlink_to(moved)
            else: output.mkdir(mode=0o700); (output / 'unknown').write_bytes(b'preserve')
        elif change == 'mode': output.chmod(0o755)
        elif change == 'file': (output / 'projected.json').write_bytes(b'preserve-mutated')
        else: (output / 'unknown').write_bytes(b'preserve-unknown')
    with pytest.raises((kernel.RequestKernelError, OSError)): kernel.publish(output, scope, projected, report, hook=mutate)
    if change == 'directory': assert (output / 'unknown').read_bytes() == b'preserve'
    elif change == 'file': assert (output / 'projected.json').read_bytes() == b'preserve-mutated'
    elif change == 'unknown': assert (output / 'unknown').read_bytes() == b'preserve-unknown'


@pytest.mark.parametrize('change', ['body', 'metric', 'extra', 'policy', 'drain'])
def test_report_cannot_introduce_unbound_metrics_secrets_or_false_drain(scope, tmp_path, change):
    tmp_path.chmod(0o700); projected, report = capture(scope)
    if change == 'body': scope['wire_body_sha256'] = 'a' * 64
    elif change == 'metric': report['recorded_kernel_union_seconds'] = 999
    elif change == 'extra': report['prompt'] = SECRET
    elif change == 'policy': report['projection_policy'] = SECRET
    else: report.update(profiler_drained=False, cuda_drained=True, profiled_elapsed_seconds=1)
    with pytest.raises(kernel.RequestKernelError): kernel.publish(tmp_path / 'measurement', scope, projected, report)
    assert list(tmp_path.iterdir()) == []


class Marker:
    def __init__(self, torch, name): self.torch = torch; self.name = name
    def __enter__(self): self.torch.tick += 1; self.start = self.torch.tick; return self
    def __exit__(self, *_):
        self.torch.tick += 1
        self.torch.events.append({'cat': 'user_annotation', 'name': self.name, 'ph': 'X',
                                 'ts': self.start, 'dur': self.torch.tick - self.start, 'args': {'input': SECRET}})


class FakeProfile:
    def __init__(self, torch): self.torch = torch
    def __enter__(self):
        self.torch.starts += 1
        if self.torch.enter_failure: raise RuntimeError(SECRET)
        return self
    def __exit__(self, *_):
        self.torch.stops += 1
        if self.torch.stop_failure: raise RuntimeError(SECRET)
    def export_chrome_trace(self, path):
        # Mirror the actual pinned Kineto logger: .tmp open, close, rename.
        assert path.startswith('/proc/' + str(os.getpid()) + '/fd/') and path.endswith('/trace')
        self.torch.exports += 1
        if self.torch.export_failure: raise RuntimeError(SECRET)
        if self.torch.export_interrupt: raise KeyboardInterrupt()
        with open(path + '.tmp', 'wb') as output:
            output.write(json.dumps({'traceEvents': self.torch.events, SECRET: SECRET}).encode())
        try: os.remove(path)
        except FileNotFoundError: pass
        os.rename(path + '.tmp', path)


class FakeTorch:
    def __init__(self):
        self.tick = self.starts = self.stops = self.exports = self.syncs = 0; self.events = []; self.kwargs = None
        self.enter_failure = self.stop_failure = self.export_failure = self.export_interrupt = False
        self.sync_failure = False; self.cupti = True; self.device_uuid = UUID; self.device_count = 1
        self.cuda = SimpleNamespace(synchronize=self.sync, device_count=lambda: self.device_count,
            get_device_properties=lambda _: SimpleNamespace(uuid=self.device_uuid))
        self.profiler = SimpleNamespace(ProfilerActivity=SimpleNamespace(CPU='CPU', CUDA='CUDA'),
            supported_activities=lambda: ['CPU', 'CUDA'] if self.cupti else ['CPU'],
            profile=self.profile, record_function=lambda name: Marker(self, name))
    def sync(self, device):
        assert device == 0; self.syncs += 1
        if self.sync_failure: raise RuntimeError(SECRET)
    def profile(self, **kwargs): self.kwargs = kwargs; return FakeProfile(self)
    def work(self):
        self.events.append({'cat': 'kernel', 'ph': 'X', 'name': SECRET, 'ts': self.tick + 1,
                            'dur': 2, 'args': {'device': 0, 'shape': SECRET}}); self.tick += 4


def measured(scope, torch, **kwargs):
    with producer.RequestProfiler(scope, torch_module=torch, **kwargs) as measured:
        for phase in kernel.PHASES:
            with measured.phase(phase):
                if phase in ('warmup', 'generation'): torch.work()
    return measured


def test_fake_torch_capture_has_explicit_known_drain_and_no_shape_stack_memory_recording(scope):
    torch = FakeTorch(); result = measured(scope, torch)
    assert result.result['status'] == 'CAPTURED' and not result.result['device_fence_must_remain']
    assert result.profiler_drained and result.cuda_drained and torch.starts == torch.stops == torch.exports == 1
    assert torch.kwargs == dict(activities=['CPU', 'CUDA'], record_shapes=False, profile_memory=False,
                               with_stack=False, with_flops=False, with_modules=False)
    assert SECRET.encode() not in result.projected and SECRET not in json.dumps(result.measurement)
    assert result.measurement['recorded_kernel_union_seconds'] > 0
    assert producer._LOCK.acquire(blocking=False); producer._LOCK.release()


@pytest.mark.parametrize('failure', ['cupti', 'device', 'multiple-devices', 'enter'])
def test_setup_failure_precedes_model_body_and_never_claims_capture(scope, failure):
    torch = FakeTorch()
    if failure == 'cupti': torch.cupti = False
    elif failure == 'device': torch.device_uuid = UUID[:-1] + '5'
    elif failure == 'multiple-devices': torch.device_count = 2
    else: torch.enter_failure = True
    context = producer.RequestProfiler(scope, torch_module=torch)
    with pytest.raises(kernel.RequestKernelError, match='REQUEST_PROFILER_SETUP_FAILED'):
        with context: raise AssertionError('Model must not start')
    assert context.result['status'] == 'SETUP_FAILED' and context.measurement is None and torch.exports == 0
    if failure in ('cupti', 'device', 'multiple-devices'): assert torch.syncs == 0


def test_primary_model_error_is_preserved_when_profiler_stop_and_cuda_drain_fail(scope):
    torch = FakeTorch(); context = producer.RequestProfiler(scope, torch_module=torch)
    original = RuntimeError('original-model-error')
    with pytest.raises(RuntimeError) as error:
        with context:
            with context.phase('load'):
                torch.stop_failure = torch.sync_failure = True
                raise original
    assert error.value is original and not context.profiler_drained and not context.cuda_drained
    assert context.result['device_fence_must_remain'] and context.measurement is None and torch.exports == 0
    assert not producer._LOCK.acquire(blocking=False)


def test_export_failure_after_known_drain_does_not_replace_successful_primary_artifact(scope):
    torch = FakeTorch(); torch.export_failure = True; result = measured(scope, torch)
    assert result.result['status'] == 'FAILED' and not result.result['device_fence_must_remain']
    assert result.measurement is result.projected is None
    assert SECRET not in json.dumps(result.result) and result.result['recorded_kernel_union_seconds'] is None


def test_interrupt_during_export_is_not_swallowed(scope):
    torch = FakeTorch(); torch.export_interrupt = True
    with pytest.raises(KeyboardInterrupt): measured(scope, torch)
    assert producer._LOCK.acquire(blocking=False); producer._LOCK.release()


def test_missing_phases_fail_measurement_without_synthetic_zero(scope):
    torch = FakeTorch()
    with producer.RequestProfiler(scope, torch_module=torch) as context:
        with context.phase('load'): pass
    assert context.measurement is None and context.result['recorded_kernel_union_seconds'] is None
    assert 'REQUEST_PHASES_INCOMPLETE' in context.result['errors']


def test_phase_order_is_strict_and_cannot_nest(scope):
    torch = FakeTorch()
    with producer.RequestProfiler(scope, torch_module=torch) as context:
        with pytest.raises(kernel.RequestKernelError):
            with context.phase('generation'): pass
        with context.phase('load'):
            with pytest.raises(kernel.RequestKernelError):
                with context.phase('warmup'): pass


def test_memfd_is_sealed_and_never_creates_a_raw_disk_file(scope, tmp_path):
    torch = FakeTorch(); torch.events = trace(scope)['traceEvents']
    before = set(tmp_path.iterdir()); limits = resource.getrlimit(resource.RLIMIT_FSIZE); handler = signal.getsignal(signal.SIGXFSZ)
    descriptor = producer.anonymous_export(FakeProfile(torch))
    try:
        with pytest.raises(OSError): os.write(descriptor, b'extra')
        with os.fdopen(os.dup(descriptor), 'rb') as incoming: assert json.load(incoming)['traceEvents'] == torch.events
    finally: os.close(descriptor)
    assert set(tmp_path.iterdir()) == before
    assert resource.getrlimit(resource.RLIMIT_FSIZE) == limits and signal.getsignal(signal.SIGXFSZ) == handler


def test_real_linux_memfd_fallback_without_python_wrappers(scope, monkeypatch, tmp_path):
    monkeypatch.delattr(os, 'memfd_create')
    for name in ('F_ADD_SEALS', 'F_GET_SEALS', 'F_SEAL_SEAL', 'F_SEAL_SHRINK', 'F_SEAL_GROW', 'F_SEAL_WRITE'):
        monkeypatch.delattr(producer.fcntl, name)
    torch = FakeTorch(); torch.events = trace(scope)['traceEvents']
    before = set(tmp_path.iterdir())
    descriptor = producer.anonymous_export(FakeProfile(torch))
    try:
        assert os.fstat(descriptor).st_nlink == 0
        assert producer.fcntl.fcntl(descriptor, 1034) == 15
        assert producer.fcntl.fcntl(descriptor, producer.fcntl.F_GETFD) & producer.fcntl.FD_CLOEXEC
        with pytest.raises(OSError): os.write(descriptor, b'extra')
        with pytest.raises(OSError): os.ftruncate(descriptor, 1)
        with os.fdopen(os.dup(descriptor), 'rb') as incoming:
            assert json.load(incoming)['traceEvents'] == torch.events
    finally: os.close(descriptor)
    assert set(tmp_path.iterdir()) == before


def test_no_named_file_fallback_if_libc_memfd_is_missing(scope, monkeypatch):
    monkeypatch.delattr(os, 'memfd_create')
    monkeypatch.setattr(producer.ctypes, 'CDLL', lambda *a, **k: SimpleNamespace())
    before = len(list(Path('/proc/self/fd').iterdir()))
    with pytest.raises(kernel.RequestKernelError, match='REQUEST_MEMFD_UNAVAILABLE'):
        producer.anonymous_export(FakeProfile(FakeTorch()))
    assert len(list(Path('/proc/self/fd').iterdir())) == before


def test_memfd_fallback_requires_linux(scope, monkeypatch):
    monkeypatch.setattr(producer.sys, 'platform', 'darwin')
    with pytest.raises(kernel.RequestKernelError, match='REQUEST_MEMFD_UNAVAILABLE'):
        producer.anonymous_export(FakeProfile(FakeTorch()))


def test_memfd_limit_failure_restores_child_limits_and_closes_anonymous_object(scope, monkeypatch):
    torch = FakeTorch(); torch.events = trace(scope)['traceEvents']; monkeypatch.setattr(kernel, 'MAX_RAW', 128)
    limits = resource.getrlimit(resource.RLIMIT_FSIZE); handler = signal.getsignal(signal.SIGXFSZ)
    before = len(list(Path('/proc/self/fd').iterdir()))
    with pytest.raises((OSError, kernel.RequestKernelError)): producer.anonymous_export(FakeProfile(torch))
    assert len(list(Path('/proc/self/fd').iterdir())) == before
    assert resource.getrlimit(resource.RLIMIT_FSIZE) == limits and signal.getsignal(signal.SIGXFSZ) == handler


def test_finalization_time_limit_and_marker_are_bound_without_extending_native_budget(scope):
    torch = FakeTorch(); times = iter([0, 0, 121, 121]); seen = []
    context = measured(scope, torch, clock=lambda: next(times), finalizing=lambda *args: seen.append(args))
    assert seen == [('projecting-recorded-kernels', kernel.digest(kernel.packed(scope)))]
    assert context.measurement is None and 'REQUEST_FINALIZATION_BUDGET' in context.result['errors']


def test_export_restoration_failure_closes_memfd_instead_of_leaking_raw_data(scope, monkeypatch):
    torch = FakeTorch(); torch.events = trace(scope)['traceEvents']; original = resource.setrlimit; calls = 0
    def fail_restore(which, limits):
        nonlocal calls
        calls += 1
        original(which, limits)
        if calls == 2: raise RuntimeError('simulated-post-restore-failure')
    monkeypatch.setattr(resource, 'setrlimit', fail_restore)
    before = len(list(Path('/proc/self/fd').iterdir()))
    with pytest.raises(RuntimeError): producer.anonymous_export(FakeProfile(torch))
    assert len(list(Path('/proc/self/fd').iterdir())) == before


def test_sealed_export_progress_callback_contains_only_opaque_scope_size_and_elapsed(scope):
    torch=FakeTorch();seen=[];context=measured(scope,torch,progress=lambda *args:seen.append(args))
    assert context.result['status']=='CAPTURED'and len(seen)==1
    stage,intent_sha,size,elapsed=seen[0]
    assert stage=='sealed-export'and intent_sha==kernel.digest(kernel.packed(scope))
    assert type(size)is int and size>0 and type(elapsed)is float and elapsed>=0
    assert SECRET not in json.dumps(seen)


@pytest.fixture
def alias_root(monkeypatch):
    # A newly owned namespace on real tmpfs; no existing runtime data is read.
    owned = Path(tempfile.mkdtemp(prefix='tulshe-bridge-test-', dir='/dev/shm'))
    parent = owned / 'parent'; parent.mkdir(mode=0o700); parent.chmod(0o1777)
    monkeypatch.setattr(producer, '_TMPFS_ROOT', str(parent))
    try: yield parent
    finally: shutil.rmtree(owned)


def kineto_write(path, payload=b'{"traceEvents":[]}'):
    with open(path + '.tmp', 'wb') as outgoing: outgoing.write(payload)
    try: os.remove(path)
    except FileNotFoundError: pass
    os.rename(path + '.tmp', path)


def exported(function):
    return producer.anonymous_export(SimpleNamespace(export_chrome_trace=function))


def test_alias_bridge_has_only_owned_symlink_and_exact_final_rename(alias_root):
    observed = []
    def write(path):
        directory = Path(path).parent
        before = os.stat(str(directory / 'trace.tmp'), follow_symlinks=False)
        target = os.readlink(directory / 'trace.tmp')
        assert stat.S_ISLNK(before.st_mode) and before.st_uid == os.geteuid() and before.st_nlink == 1
        assert target.startswith('/proc/' + str(os.getpid()) + '/fd/')
        assert set(os.listdir(directory)) == {'trace.tmp'}
        assert os.stat(target).st_nlink == 0
        kineto_write(path)
        after = os.stat(str(directory / 'trace'), follow_symlinks=False)
        assert producer._identity(before) == producer._identity(after)
        assert os.readlink(directory / 'trace') == target
        assert set(os.listdir(directory)) == {'trace'}
        observed.append((before.st_ino, target))
    descriptor = exported(write)
    try:
        assert os.read(descriptor, 100) == b'{"traceEvents":[]}'
        assert producer.fcntl.fcntl(descriptor, 1034) == 15
        assert producer.fcntl.fcntl(descriptor, producer.fcntl.F_GETFD) & producer.fcntl.FD_CLOEXEC
    finally: os.close(descriptor)
    assert len(observed) == 1 and list(alias_root.iterdir()) == []


@pytest.mark.parametrize('stage', ['before-write', 'after-write', 'after-rename'])
def test_exporter_failure_preserves_primary_closes_memfd_and_cleans_exact_alias(alias_root, stage):
    primary = RuntimeError('original-export-error')
    before = len(list(Path('/proc/self/fd').iterdir()))
    def write(path):
        if stage == 'before-write': raise primary
        with open(path + '.tmp', 'wb') as outgoing: outgoing.write(b'partial-private-raw')
        if stage == 'after-rename': os.rename(path + '.tmp', path)
        raise primary
    with pytest.raises(RuntimeError) as error: exported(write)
    assert error.value is primary
    assert list(alias_root.iterdir()) == []
    assert len(list(Path('/proc/self/fd').iterdir())) == before


def test_missing_kineto_final_rename_is_not_accepted(alias_root):
    def write(path):
        with open(path + '.tmp', 'wb') as outgoing: outgoing.write(b'raw')
    with pytest.raises(kernel.RequestKernelError, match='REQUEST_EXPORT_ALIAS_ENTRIES'): exported(write)
    assert list(alias_root.iterdir()) == []


@pytest.mark.parametrize('change', ['target', 'regular', 'hardlink', 'unknown', 'subdirectory', 'deleted',
                                  'directory-mode', 'directory-replaced', 'directory-symlink',
                                  'parent-mode', 'parent-replaced', 'parent-symlink', 'cloexec', 'seals'])
def test_alias_mutation_never_succeeds_or_deletes_unknowns(alias_root, change):
    kept = []; before = len(list(Path('/proc/self/fd').iterdir()))
    def write(path):
        kineto_write(path)
        directory = Path(os.readlink(Path(path).parent))
        final = directory / 'trace'
        if change in ('target', 'regular'):
            final.unlink()
            if change == 'target': final.symlink_to('/proc/' + str(os.getpid()) + '/fd/999999')
            else: final.write_bytes(b'preserve-foreign-regular')
            kept.append(final)
        elif change == 'hardlink':
            os.link(final, directory / 'unknown', follow_symlinks=False); kept.extend([final, directory / 'unknown'])
        elif change == 'unknown':
            (directory / 'unknown').write_bytes(b'preserve-unknown'); kept.append(directory / 'unknown')
        elif change == 'subdirectory':
            (directory / 'unknown').mkdir(); kept.append(directory / 'unknown')
        elif change == 'deleted': final.unlink()
        elif change == 'directory-mode': directory.chmod(0o755); kept.append(final)
        elif change in ('directory-replaced', 'directory-symlink'):
            moved = directory.with_name(directory.name + '-moved'); directory.rename(moved)
            if change == 'directory-replaced': directory.mkdir(mode=0o700)
            else: directory.symlink_to(moved)
            kept.append(moved / 'trace')
        elif change == 'parent-mode': alias_root.chmod(0o755); kept.append(final)
        elif change in ('parent-replaced', 'parent-symlink'):
            moved = alias_root.with_name('moved-parent'); alias_root.rename(moved)
            if change == 'parent-replaced': alias_root.mkdir(mode=0o1777)
            else: alias_root.symlink_to(moved)
            kept.append(moved / directory.name / 'trace')
        else:
            raw_descriptor = int(os.readlink(final).rsplit('/', 1)[1])
            if change == 'cloexec': producer.fcntl.fcntl(raw_descriptor, producer.fcntl.F_SETFD, 0)
            else: producer.fcntl.fcntl(raw_descriptor, 1033, 8)
    with pytest.raises((kernel.RequestKernelError, OSError)): exported(write)
    assert all(os.path.lexists(p) for p in kept)
    if change == 'regular': assert kept[0].read_bytes() == b'preserve-foreign-regular'
    if change == 'unknown': assert kept[0].read_bytes() == b'preserve-unknown'
    assert len(list(Path('/proc/self/fd').iterdir())) == before


@pytest.mark.parametrize('change', ['alias', 'destination', 'directory-mode'])
def test_prevalidated_alias_is_rechecked_immediately_before_export(alias_root, monkeypatch, change):
    original = producer._ExportAlias; invoked = []
    class Changed(original):
        def __init__(self, descriptor):
            super().__init__(descriptor)
            if change == 'alias':
                os.unlink('trace.tmp', dir_fd=self.directory)
                os.symlink('/proc/' + str(os.getpid()) + '/fd/999999', 'trace.tmp', dir_fd=self.directory)
            elif change == 'destination':
                fd = os.open('trace', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=self.directory)
                os.write(fd, b'preserve-destination'); os.close(fd)
            else: os.fchmod(self.directory, 0o755)
    monkeypatch.setattr(producer, '_ExportAlias', Changed)
    with pytest.raises((kernel.RequestKernelError, OSError)): exported(lambda path: invoked.append(path))
    assert invoked == []
    if change == 'destination':
        assert next(alias_root.iterdir()).joinpath('trace').read_bytes() == b'preserve-destination'


def test_tmpfs_is_verified_before_any_alias_or_export(alias_root, monkeypatch):
    called = []; before = len(list(Path('/proc/self/fd').iterdir()))
    def deny(_): raise kernel.RequestKernelError('REQUEST_EXPORT_TMPFS_REQUIRED')
    monkeypatch.setattr(producer, '_tmpfs', deny)
    with pytest.raises(kernel.RequestKernelError, match='REQUEST_EXPORT_TMPFS_REQUIRED'):
        exported(lambda path: called.append(path))
    assert called == [] and list(alias_root.iterdir()) == []
    assert len(list(Path('/proc/self/fd').iterdir())) == before


def test_actual_non_tmpfs_parent_is_refused_without_regular_file_fallback(tmp_path, monkeypatch):
    tmp_path.chmod(0o1777); monkeypatch.setattr(producer, '_TMPFS_ROOT', str(tmp_path)); called = []
    with pytest.raises(kernel.RequestKernelError, match='REQUEST_EXPORT_TMPFS_REQUIRED'):
        exported(lambda path: called.append(path))
    assert called == [] and list(tmp_path.iterdir()) == []


def test_exclusive_directory_collision_preserves_existing_namespace(alias_root, monkeypatch):
    monkeypatch.setattr(producer.secrets, 'token_hex', lambda _: '0' * 32)
    foreign = alias_root / ('tulshe-kernel-export-' + '0' * 32)
    foreign.mkdir(mode=0o700); (foreign / 'unknown').write_bytes(b'preserve')
    with pytest.raises(FileExistsError): exported(lambda _: pytest.fail('export must not run'))
    assert (foreign / 'unknown').read_bytes() == b'preserve'


def test_cleanup_failure_cannot_publish_descriptor_or_replace_export_error(alias_root, monkeypatch):
    unlink = producer.os.unlink
    def fail_owned(path, *args, **kwargs):
        if path in ('trace', 'trace.tmp') and kwargs.get('dir_fd') is not None:
            raise OSError('simulated-owned-alias-unlink-failure')
        return unlink(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(producer.os, 'unlink', fail_owned)
        with pytest.raises(OSError): exported(kineto_write)
        def failed(path):
            kineto_write(path)
            raise RuntimeError('primary-export')
        with pytest.raises(RuntimeError, match='primary-export'): exported(failed)
        assert len(list(alias_root.iterdir())) == 2
