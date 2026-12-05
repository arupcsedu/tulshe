"""Offline source/control integration checks; no Torch/GPU/process launch."""
import ast
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import pytest
from services.workers.media.native import maya
from services.workers.media.native.validation import MediaError

BASE = Path(__file__).resolve().parents[1]; HELPER = BASE.parent
for name in ('request_kernel', 'request_profiler'):
    if 'infra.gpu.' + name not in sys.modules:
        spec = importlib.util.spec_from_file_location('infra.gpu.' + name, HELPER / 'infra/gpu' / (name + '.py'))
        module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
spec = importlib.util.spec_from_file_location('services.workers.media.native.maya_profiling',
    BASE / 'services/workers/media/native/maya_profiling.py')
control = importlib.util.module_from_spec(spec); sys.modules[spec.name] = control; spec.loader.exec_module(control)
producer = sys.modules['infra.gpu.request_profiler']
UUID = 'GPU-00000000-0000-0000-0000-000000000004'
SOURCE = hashlib.sha256(b'source-fixture').hexdigest()
IMAGE = 'sha256:' + hashlib.sha256(b'image-fixture').hexdigest()


def private(path, value): path.write_bytes(value); path.chmod(0o600)


@pytest.fixture
def world(tmp_path, monkeypatch):
    tmp_path.chmod(0o700); measurements = tmp_path / 'measurements'; measurements.mkdir(mode=0o700)
    monkeypatch.setattr(control, 'MEASUREMENT_ROOT', measurements); monkeypatch.setattr(control, 'PROFILE_FILE', tmp_path / 'profile.json')
    monkeypatch.setattr(maya, 'source_digest', lambda: SOURCE); monkeypatch.setenv(control.FLAG, '1')
    monkeypatch.setattr(producer, '_LOCK', threading.Lock())
    pins = {'checkpoint_digest': hashlib.sha256(b'checkpoint').hexdigest(),
            'tokenizer_digest': hashlib.sha256(b'tokenizer').hexdigest(), 'template_digest': hashlib.sha256(b'template').hexdigest(),
            'asset_approval_digest': hashlib.sha256(b'assets').hexdigest()}
    toolchain = {'system_manifest_sha256': hashlib.sha256(b'toolchain').hexdigest()}
    body = {'schema_version': '1.0.0', 'request_id': 'original-web-request', 'job_id': 'original-web-job',
        'workspace_id': 'original-workspace', 'capability_id': maya.CAPABILITY, 'model_id': maya.MODEL,
        'release_id': maya.RELEASE, 'checkpoint_digest': pins['checkpoint_digest'], 'runtime_image_digest': IMAGE,
        'adapter_digest': SOURCE, 'prompt': '\u09ac\u09be\u0982\u09b2\u09be \u09ac\u09b2\u09c1\u09a8', 'parameters': {'voice': 'Ahana', 'duration_seconds': 3}}
    profile = {'schema_version': control.SCHEMA, 'approved': True,
        'expires_at': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        'campaign_sha256': hashlib.sha256(b'campaign').hexdigest(),
        **{key + '_sha256': control.identifier(body[key + '_id']) for key in ('job', 'request', 'workspace')},
        'wire_body_sha256': control.wire_hash(body), 'runtime_image_digest': IMAGE, 'adapter_digest': SOURCE,
        'wheel_manifest_sha256': maya.WHEEL_SHA256, 'toolchain_manifest_sha256': toolchain['system_manifest_sha256'],
        'assets_sha256': pins['asset_approval_digest'], 'physical_gpu_uuid': UUID, 'physical_device': 4}
    private(control.PROFILE_FILE, maya.packed(profile))
    return dict(body=body, pins=pins, toolchain=toolchain, profile=profile, root=tmp_path)


def selected(world): return control.select(world['body'], UUID, IMAGE, world['pins'], world['toolchain'])
def envelope(world, selection):
    body = {**world['body'], **world['pins'], 'wheel_manifest_sha256': maya.WHEEL_SHA256}
    return body, maya.packed({'body': body, 'gpu_uuid': UUID, 'profiling': selection})


def test_default_off_does_not_read_policy_claim_or_import_torch(world, monkeypatch):
    monkeypatch.delenv(control.FLAG); control.PROFILE_FILE.unlink(); before = 'torch' in sys.modules
    assert selected(world) is None; control.claim(None, b'not-used')
    assert list(control.MEASUREMENT_ROOT.iterdir()) == [] and ('torch' in sys.modules) == before


@pytest.mark.parametrize('change', ['job', 'request', 'workspace', 'prompt', 'image', 'adapter', 'assets', 'gpu',
                                    'unapproved', 'expired', 'public-policy', 'extra-policy', 'invalid-flag'])
def test_enabled_policy_is_exact_one_original_job_and_release(world, monkeypatch, change):
    body, value = world['body'], world['profile']
    if change in ('job', 'request', 'workspace'): body[change + '_id'] += '-different'
    elif change == 'prompt': body['prompt'] += 'x'
    elif change == 'image': value['runtime_image_digest'] = 'sha256:' + 'a' * 64
    elif change == 'adapter': value['adapter_digest'] = 'a' * 64
    elif change == 'assets': value['assets_sha256'] = 'a' * 64
    elif change == 'gpu': value['physical_gpu_uuid'] = UUID[:-1] + '5'
    elif change == 'unapproved': value['approved'] = False
    elif change == 'expired': value['expires_at'] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    elif change == 'extra-policy': value['prompt'] = 'must-not-be-an-input'
    elif change == 'invalid-flag': monkeypatch.setenv(control.FLAG, 'yes')
    private(control.PROFILE_FILE, maya.packed(value))
    if change == 'public-policy': control.PROFILE_FILE.chmod(0o644)
    with pytest.raises((MediaError, ValueError)): selected(world)
    assert list(control.MEASUREMENT_ROOT.iterdir()) == []


def test_wire_ascii_hash_and_full_utf8_child_scope_are_distinct_and_bound(world):
    selection = selected(world); body, raw = envelope(world, selection); control.claim(selection, raw)
    session = control.Session(body, raw, selection)
    assert selection['wire_body_sha256'] == hashlib.sha256(json.dumps(world['body'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert selection['wire_body_sha256'] != hashlib.sha256(maya.packed(world['body'])).hexdigest()
    assert session.scope == hashlib.sha256(raw).hexdigest() != selection['wire_body_sha256']
    claim = control.MEASUREMENT_ROOT / ('claim-' + selection['claim_id'] + '.json')
    assert world['body']['prompt'].encode() not in claim.read_bytes() and b'wire_body"' not in claim.read_bytes()
    before = claim.read_bytes()
    with pytest.raises(FileExistsError): control.claim(selection, raw)
    assert claim.read_bytes() == before


@pytest.mark.parametrize('change', ['wire', 'body', 'profile', 'run', 'claim', 'root'])
def test_child_reauthenticates_original_policy_claim_and_both_scopes(world, change):
    selection = selected(world); body, raw = envelope(world, selection); control.claim(selection, raw)
    if change == 'wire': selection['wire_body']['prompt'] += 'x'
    elif change == 'body': body['prompt'] += 'x'
    elif change == 'profile': world['profile']['approved'] = False; private(control.PROFILE_FILE, maya.packed(world['profile']))
    elif change == 'run': selection['run_uuid'] = 'unknown'
    elif change == 'claim': raw += b' '
    else:
        control.MEASUREMENT_ROOT.rename(world['root'] / 'original-measurements'); control.MEASUREMENT_ROOT.mkdir(mode=0o700)
    with pytest.raises((MediaError, ValueError, OSError)): control.Session(body, raw, selection)


def test_parent_requires_same_request_scope_real_child_identity_and_known_both_drains(world):
    selection = selected(world); body, raw = envelope(world, selection); scope = control.sha(raw)
    identity = {'pid': 123, 'start_ticks': '456'}
    result = {'run_uuid': selection['run_uuid'], 'profile_sha256': selection['profile_sha256'],
        'wire_body_sha256': selection['wire_body_sha256'], 'child_scope_sha256': scope,
        'child_pid': 123, 'child_start_ticks': 456, 'profiler_drained': True, 'cuda_drained': True}
    assert control.checked_parent_result(result, selection, scope, identity)
    for key, value in [('run_uuid', 'changed'), ('child_scope_sha256', 'a' * 64), ('wire_body_sha256', 'b' * 64),
                       ('child_pid', 124), ('child_start_ticks', 457), ('profiler_drained', False), ('cuda_drained', False)]:
        assert not control.checked_parent_result(dict(result, **{key: value}), selection, scope, identity)


def test_finalization_marker_is_child_scope_bound_and_uses_fixed_thirty_seconds(world):
    selection = selected(world); _, raw = envelope(world, selection); scope = control.sha(raw)
    identity = {'pid': 123, 'start_ticks': '456'}
    assert not control.finalization_expired(selection, scope, identity, now=100)
    marker = {'run_uuid': selection['run_uuid'], 'profile_sha256': selection['profile_sha256'],
        'child_scope_sha256': scope, 'child_pid': 123, 'child_start_ticks': 456,
        'started_monotonic': 100, 'intent_sha256': 'a' * 64}
    control.new_file('finalizing-' + selection['claim_id'] + '.json', marker, selection['root_identity'])
    assert not control.finalization_expired(selection, scope, identity, now=129.9)
    assert control.finalization_expired(selection, scope, identity, now=130)
    with pytest.raises(MediaError): control.finalization_expired(selection, 'b' * 64, identity, now=130)


class Marker:
    def __init__(self, owner, name): self.owner, self.name = owner, name
    def __enter__(self): self.owner.tick += 1; self.start = self.owner.tick
    def __exit__(self, *_):
        self.owner.tick += 1; self.owner.events.append({'cat': 'user_annotation', 'name': self.name,
            'ph': 'X', 'ts': self.start, 'dur': self.owner.tick - self.start})


class FakeTorch:
    def __init__(self):
        self.events = []; self.tick = 0
        self.cuda = SimpleNamespace(synchronize=lambda _: None, device_count=lambda: 1,
            get_device_properties=lambda _: SimpleNamespace(uuid=UUID))
        self.profiler = SimpleNamespace(ProfilerActivity=SimpleNamespace(CPU='CPU', CUDA='CUDA'),
            supported_activities=lambda: ['CPU', 'CUDA'], profile=lambda **_: self,
            record_function=lambda name: Marker(self, name))
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def export_chrome_trace(self, path):
        assert path.startswith('/proc/' + str(os.getpid()) + '/fd/') and path.endswith('/trace')
        Path(path + '.tmp').write_text(json.dumps({'traceEvents': self.events}))
        try: os.remove(path)
        except FileNotFoundError: pass
        os.rename(path + '.tmp', path)
    def work(self):
        self.events.append({'cat': 'kernel', 'ph': 'X', 'ts': self.tick + 1, 'dur': 2, 'args': {'device': 0}}); self.tick += 4


def test_child_session_publishes_separate_private_evidence_before_known_drain_result(world):
    selection = selected(world); body, raw = envelope(world, selection); control.claim(selection, raw)
    session = control.Session(body, raw, selection); torch = FakeTorch(); session.start(torch, world['pins'], world['toolchain'])
    for phase in ('load', 'warmup', 'generation', 'teardown'):
        with session.phase(phase):
            if phase in ('warmup', 'generation'): torch.work()
    session.finish((None, None, None)); result = session.result()
    assert result['measurement_status'] == 'CAPTURED' and result['profiler_drained'] and result['cuda_drained']
    capture = control.MEASUREMENT_ROOT / ('capture-' + selection['claim_id'])
    assert result['measurement_sha256'] == hashlib.sha256((capture / 'measurement.json').read_bytes()).hexdigest()
    assert control.checked_parent_result(result, selection, session.scope, {'pid': session.pid, 'start_ticks': str(session.ticks)})
    for path in control.MEASUREMENT_ROOT.rglob('*'):
        if path.is_file(): assert world['body']['prompt'].encode() not in path.read_bytes() and b'"prompt"' not in path.read_bytes()


def test_incomplete_model_phase_does_not_prevent_engine_teardown_or_invent_measurement(world):
    selection = selected(world); body, raw = envelope(world, selection); control.claim(selection, raw)
    session = control.Session(body, raw, selection); session.start(FakeTorch(), world['pins'], world['toolchain'])
    with session.phase('load'): pass
    closed = False
    with session.phase('teardown'): closed = True
    original = RuntimeError('model-error'); session.finish((RuntimeError, original, None))
    assert closed and session.result()['measurement_status'] == 'FAILED'
    assert session.result()['profiler_drained'] and session.result()['cuda_drained']


def test_instrumented_source_keeps_default_envelope_and_adds_phase_custody_without_client_post_changes():
    source = (BASE / 'services/workers/media/native/maya_engine.py').read_text(); tree = ast.parse(source)
    assert "envelope = {'body': request, 'gpu_uuid': uuid}" in source and "if selection is not None:" in source
    assert all("phase('" + phase + "')" in source for phase in ('load', 'warmup', 'generation', 'teardown'))
    assert 'maya_profiling.checked_parent_result(' in source and 'maya_profiling.finalization_expired(' in source
    assert "result['kernel_profile']['profiler_drained'] and result['kernel_profile']['cuda_drained']" in source
    assert not any(isinstance(node, (ast.Import, ast.ImportFrom)) and getattr(node, 'module', '') == 'torch'
        for node in tree.body)
    closure = (BASE / 'services/workers/media/native/maya.py').read_text()
    docker = (BASE / 'services/workers/media/native/Dockerfile.maya').read_text()
    for name in ('maya_profiling.py', 'infra/gpu/attribution.py', 'infra/gpu/kernel_extract.py',
                 'infra/gpu/request_kernel.py', 'infra/gpu/request_profiler.py'):
        assert name in closure
        if name.startswith('infra/'): assert name in docker


@pytest.mark.parametrize('model_failure,close_failure,boundary_failure', [
    (False, False, None), (True, False, None), (True, True, None),
    (False, False, 'entry'), (True, False, 'entry'), (False, False, 'exit'), (True, False, 'exit'),
    (False, False, 'creation'), (False, False, 'entry-keyboard'), (False, False, 'exit-keyboard'),
    (False, False, 'entry-system'), (False, False, 'exit-system'),
    (True, False, 'entry-keyboard'), (True, False, 'exit-system')])
def test_actual_generate_phase_scopes_engine_cleanup_and_primary_error_preservation(world, monkeypatch, model_failure, close_failure, boundary_failure):
    """Execute the patched orchestration with an inert fake engine, not CUDA."""
    spec = importlib.util.spec_from_file_location('services.workers.media.native._profile_candidate_engine',
        BASE / 'services/workers/media/native/maya_engine.py')
    engine_module = importlib.util.module_from_spec(spec); spec.loader.exec_module(engine_module)
    torch = FakeTorch(); torch.__version__ = '2.8.0+cu128'; torch.version = SimpleNamespace(cuda='12.8')
    torch.set_num_threads = torch.set_num_interop_threads = lambda *_: None
    torch.cuda.get_device_capability = lambda _: (8, 0)
    torch.cuda.get_device_properties = lambda _: SimpleNamespace(uuid=UUID, name='A100 fixture', total_memory=40 * 1024**3)
    torch.cuda.mem_get_info = lambda _: (20 * 1024**3, 40 * 1024**3)
    torch.cuda.set_per_process_memory_fraction = lambda *_: None
    torch.cuda.reset_peak_memory_stats = lambda: None
    torch.cuda.max_memory_allocated = torch.cuda.max_memory_reserved = lambda: 1234
    monkeypatch.setitem(sys.modules, 'torch', torch)
    class Audio:
        dtype = 'inert-int16'; ndim = 1; size = 2400
        def astype(self, *_args, **_kwargs): return self
        def tobytes(self): return b'\x80\0' * self.size
    monkeypatch.setitem(sys.modules, 'numpy', SimpleNamespace(int16='inert-int16', asarray=lambda value: value))
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace())
    monkeypatch.setenv('HF_HUB_OFFLINE', '1'); monkeypatch.setenv('TRANSFORMERS_OFFLINE', '1')
    monkeypatch.setattr(maya, 'WHEEL_SHA256', hashlib.sha256(b'wheel-fixture').hexdigest())
    monkeypatch.setattr(maya, 'runtime_toolchain', lambda: {'compiler_path': '/inert/gcc', 'system_manifest_sha256': 'a' * 64, 'compiler_sha256': 'b' * 64})
    monkeypatch.setattr(maya, 'read_private', lambda *_: b'{"model":{"files":[{"path":"weights.safetensors"}]}}')
    monkeypatch.setattr(maya, 'verify_assets', lambda *_: world['pins'])
    monkeypatch.setattr(maya, 'stock_voice_records', lambda *_: None)
    original_read = Path.read_bytes
    def read(path):
        if str(path) == '/opt/maya-wheel-manifest.json': return b'wheel-fixture'
        if str(path).endswith('model.safetensors.index.json'): return b'{"weight_map":{"x":"weights.safetensors"}}'
        if str(path).startswith('/models/'): return b'{}'
        return original_read(path)
    monkeypatch.setattr(Path, 'read_bytes', read)
    original = RuntimeError('original-engine-submit-error'); state = {'closed': False, 'cancelled': False, 'threaded': False}
    class Engine:
        def __init__(self, *_args, **_kwargs):
            self._thread = None; self.failed = None
            self.registry = SimpleNamespace(add=lambda *_a, **_k: None, get=lambda _: None)
        def submit(self, *_args, on_event, **_kwargs):
            if model_failure: raise original
            def produce():
                state['threaded'] = threading.current_thread() is not threading.main_thread()
                on_event('audio', Audio()); on_event('end', {'reason': 'fixture-complete'})
            self._thread = threading.Thread(target=produce); self._thread.start(); self._thread.join()
            return SimpleNamespace(cancel=lambda: state.update(cancelled=True))
        def close(self):
            state['closed'] = True
            if close_failure: raise RuntimeError('secondary-close-error')
    class TTS:
        def __init__(self, *_a, **_k): self._ecapa = None
        def _prep_text(self, value, *_a): return value
    monkeypatch.setitem(sys.modules, 'maya3.api', SimpleNamespace(Maya3TTS=TTS))
    monkeypatch.setitem(sys.modules, 'maya3.engine', SimpleNamespace(Engine=Engine, EngineConfig=lambda **k: k))
    monkeypatch.setitem(sys.modules, 'maya3.prompt', SimpleNamespace(Voice=lambda *_a, **_k: None, NamedSpeakerBuilder=lambda: None))
    phases = []; finished = []
    boundary_error = KeyboardInterrupt() if boundary_failure and boundary_failure.endswith('-keyboard') else (
        SystemExit(7) if boundary_failure and boundary_failure.endswith('-system') else RuntimeError('optional-profiling-boundary-failure'))
    class RecordingSession:
        def start(self, *_): phases.append('start')
        def phase(self, value):
            if value == 'teardown' and boundary_failure == 'creation': raise boundary_error
            @contextmanager
            def marker():
                phases.append(value)
                if value == 'teardown' and boundary_failure and boundary_failure.startswith('entry'): raise boundary_error
                try: yield
                finally:
                    if value == 'teardown' and boundary_failure and boundary_failure.startswith('exit'): raise boundary_error
            return marker()
        def finish(self, primary): finished.append(primary)
    body = {**world['body'], **world['pins'], 'wheel_manifest_sha256': maya.WHEEL_SHA256}
    output = world['root'] / 'inert-engine.wav'
    if model_failure:
        with pytest.raises(RuntimeError) as observed:
            engine_module._generate(body, output, UUID, lambda: False, profiling=RecordingSession())
        assert observed.value is original and finished[0][1] is original
        assert not output.exists()
    elif isinstance(boundary_error, (KeyboardInterrupt, SystemExit)):
        with pytest.raises(type(boundary_error)) as observed:
            engine_module._generate(body, output, UUID, lambda: False, profiling=RecordingSession())
        assert observed.value is boundary_error and finished[0][1] is boundary_error
        assert state['cancelled']
    else:
        result = engine_module._generate(body, output, UUID, lambda: False, profiling=RecordingSession())
        assert result['generation_chains'] == 1 and output.is_file() and state['threaded'] and state['cancelled']
        if boundary_failure: assert finished[0][1] is boundary_error
        else: assert finished == [(None, None, None)]
    expected_phases = ['start', 'load', 'warmup', 'generation'] + ([] if boundary_failure == 'creation' else ['teardown'])
    assert phases == expected_phases and state['closed']
    assert engine_module.ENGINE_DRAINED is (not close_failure)


@pytest.mark.parametrize('boundary_failure', ['persistent-sync', 'marker-entry'])
def test_real_session_teardown_boundary_failure_is_null_and_unknown_sync_remains_fenced(world, boundary_failure):
    selection = selected(world); body, raw = envelope(world, selection); control.claim(selection, raw)
    session = control.Session(body, raw, selection); torch = FakeTorch(); session.start(torch, world['pins'], world['toolchain'])
    for phase in ('load', 'warmup', 'generation'):
        with session.phase(phase):
            if phase in ('warmup', 'generation'): torch.work()
    def fail(*_): raise RuntimeError('inert-teardown-boundary-failure')
    if boundary_failure == 'persistent-sync': torch.cuda.synchronize = fail
    else:
        original = torch.profiler.record_function
        torch.profiler.record_function = lambda name: fail() if name.endswith('.phase.teardown') else original(name)
    with pytest.raises(RuntimeError) as failure:
        with session.phase('teardown'): raise AssertionError('Optional scope did not enter')
    session.finish((RuntimeError, failure.value, None))
    result = session.result()
    assert result['measurement_status'] == 'FAILED' and result['measurement_sha256'] is None
    assert session.context.measurement is None and session.context.result['recorded_kernel_union_seconds'] is None
    assert result['profiler_drained'] is True
    assert result['cuda_drained'] is (boundary_failure != 'persistent-sync')
    assert session.context.result['device_fence_must_remain'] is (boundary_failure == 'persistent-sync')
