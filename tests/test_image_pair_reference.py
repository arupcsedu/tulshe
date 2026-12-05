"""Two-reference source/custody contracts; inert pipeline only, no CUDA/model."""
import base64
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import threading
from types import SimpleNamespace

from PIL import Image
import pytest

from services.workers.image import reference as single
from services.workers.image.registry import MODELS
from services.workers.image.validation import ImageError

SOURCE = Path(__file__).resolve().parents[1] / 'services/workers/image/pair_reference.py'
spec = importlib.util.spec_from_file_location('services.workers.image.pair_reference_test', SOURCE)
pair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pair)


@pytest.fixture
def fixture(tmp_path):
    refs, local = [], []
    for index, color in enumerate(((30, 70, 110), (200, 90, 10))):
        path = tmp_path / ('reference-' + str(index) + '.png')
        Image.new('RGB', (64, 64), color).save(path)
        path.chmod(0o600)
        raw = path.read_bytes()
        ref = {'asset_id': 'asset_pair_' + str(index), 'workspace_id': 'workspace_pair',
               'project_id': 'project_pair', 'sha256': hashlib.sha256(raw).hexdigest(),
               'mime_type': 'image/png', 'size_bytes': len(raw), 'width': 64, 'height': 64,
               'expires_at': (datetime.now(timezone.utc) + timedelta(hours=1 + index)).isoformat()}
        refs.append(ref)
        local.append(single.TransportReference(ref['asset_id'], ref['workspace_id'], path, ref['mime_type'], ref['sha256']))
    return {'refs': {'references': refs}, 'local': tuple(local), 'workspace': 'workspace_pair', 'root': tmp_path}


def error(code, call):
    with pytest.raises(ImageError) as caught:
        call()
    assert caught.value.code == code


def test_two_references_preserve_order_identity_and_original_bytes(fixture):
    refs = fixture['refs']
    result = pair.validate_refs(refs, fixture['workspace'])
    assert [ref['asset_id'] for ref in result] == ['asset_pair_0', 'asset_pair_1']
    assert pair.local_bytes(fixture['local'], refs, fixture['workspace']) == tuple(v.path.read_bytes() for v in fixture['local'])
    reversed_refs = {'references': list(reversed(refs['references']))}
    assert pair.manifest(refs, fixture['workspace'])['source_assets'] != pair.manifest(reversed_refs, fixture['workspace'])['source_assets']


@pytest.mark.parametrize('shape', [None, [], {}, {'reference': {}}, {'references': []}, {'references': [{}]},
                                   {'references': [{}, {}, {}]}, {'references': (), 'mask': 'ignored'}])
def test_requires_exact_distinct_pair_shape(fixture, shape):
    error('REFERENCE_REQUIRED', lambda: pair.validate_refs(shape, fixture['workspace']))


@pytest.mark.parametrize('key,value,code', [
    ('workspace_id', 'another_workspace', 'REFERENCE_SCOPE'),
    ('project_id', 'another_project', 'REFERENCE_SCOPE'),
    ('width', 65, 'REFERENCE_DIMENSIONS'),
    ('height', True, 'REFERENCE_DIMENSIONS'),
    ('mime_type', 'image/svg+xml', 'REFERENCE_LIMIT'),
    ('expires_at', '2000-01-01T00:00:00Z', 'REFERENCE_EXPIRED'),
    ('expires_at', '2029-01-01T00:00:00', 'REFERENCE_EXPIRED'),
    ('size_bytes', pair.MAX_REFERENCE_BYTES + 1, 'REFERENCE_LIMIT'),
])
def test_source_scope_type_and_liveness_fail_closed(fixture, key, value, code):
    refs = deepcopy(fixture['refs'])
    refs['references'][1][key] = value
    error(code, lambda: pair.validate_refs(refs, fixture['workspace']))


@pytest.mark.parametrize('key', ['asset_id', 'sha256'])
def test_duplicate_reference_rejected(fixture, key):
    refs = deepcopy(fixture['refs'])
    refs['references'][1][key] = refs['references'][0][key]
    error('REFERENCE_DUPLICATE', lambda: pair.validate_refs(refs, fixture['workspace']))


def test_combined_pixel_limit_is_not_per_reference_only(fixture):
    refs = deepcopy(fixture['refs'])
    for ref in refs['references']:
        ref.update(width=1024, height=1024)
    error('REFERENCE_DIMENSIONS', lambda: pair.validate_refs(refs, fixture['workspace']))


def test_base64_pair_checks_both_original_hashes(fixture):
    payload = [base64.b64encode(ref.path.read_bytes()).decode() for ref in fixture['local']]
    assert pair.decode_payload(payload, fixture['refs'], fixture['workspace']) == tuple(ref.path.read_bytes() for ref in fixture['local'])
    payload[1] = payload[0]
    error('REFERENCE_INTEGRITY', lambda: pair.decode_payload(payload, fixture['refs'], fixture['workspace']))


@pytest.mark.parametrize('payload', [None, 'string', [], ['one'], ['one', 'two', 'three'], ['one', 3]])
def test_private_transport_requires_two_bounded_strings(fixture, payload):
    error('REFERENCE_LIMIT', lambda: pair.decode_payload(payload, fixture['refs'], fixture['workspace']))


def test_both_transport_handles_are_bound_to_their_frozen_order(fixture):
    error('REFERENCE_SCOPE', lambda: pair.local_bytes(tuple(reversed(fixture['local'])), fixture['refs'], fixture['workspace']))


def test_symlink_input_refused_without_following_target(fixture):
    original = fixture['local'][0]
    link = fixture['root'] / 'link.png'
    link.symlink_to(original.path)
    local = (single.TransportReference(original.asset_id, original.workspace_id, link, original.mime_type, original.sha256), fixture['local'][1])
    error('REFERENCE_PATH', lambda: pair.local_bytes(local, fixture['refs'], fixture['workspace']))


def test_partial_pixel_decode_closes_the_first_image(fixture, monkeypatch):
    first = SimpleNamespace(close=lambda: closed.append('first'))
    closed, calls = [], []
    def decode(*_args):
        calls.append(True)
        if len(calls) == 1:
            return first
        raise ImageError('REFERENCE_DECODE', 'inert decoder failure')
    monkeypatch.setattr(single, 'pixels', decode)
    error('REFERENCE_DECODE', lambda: pair.pixels(fixture['local'], fixture['refs'], fixture['workspace']).__enter__())
    assert closed == ['first'] and len(calls) == 2


def test_pair_manifest_uses_earliest_expiry_and_explicit_order(fixture):
    result = pair.manifest(fixture['refs'], fixture['workspace'])
    assert result['reference_expires_at'] == fixture['refs']['references'][0]['expires_at']
    assert [ref['position'] for ref in result['reference_inputs']] == [1, 2]
    assert result['input_training_included'] is False
    assert result['reference_count'] == 2 and result['capability_id'] != single.CAPABILITY
    pair.live_manifest(result)
    result['reference_inputs'][1]['expires_at'] = '2000-01-01T00:00:00Z'
    error('REFERENCE_EXPIRED', lambda: pair.live_manifest(result))


def health():
    model = MODELS[pair.BASE_CAPABILITY]
    return {'ready': True, 'capability_id': pair.BASE_CAPABILITY, 'model_id': model['model_id'],
            'release_id': model['release_id'], 'upstream_revision': model['revision'],
            'checkpoint_digest': model['checkpoint_digest'], 'runtime_image_digest': 'sha256:' + 'a' * 64}


def test_pair_profile_does_not_relabel_single_reference_or_mask_support():
    original = single.source_digest()
    value = pair.profile(health())
    assert value['capability_id'] == pair.CAPABILITY and value['release_id'] == pair.RELEASE
    assert value['max_reference_images'] == 2 and value['supports_masks'] is False and value['qualified'] is False
    assert single.source_digest() == original and single.profile(health())['max_reference_images'] == 1


@pytest.mark.parametrize('field', ['ready', 'model_id', 'release_id', 'upstream_revision', 'checkpoint_digest', 'capability_id'])
def test_changed_base_profile_is_not_eligible(field):
    value = health()
    value[field] = False if field == 'ready' else 'changed'
    error('IMAGE_PROFILE', lambda: pair.profile(value))


def test_installed_pipeline_source_pin_is_required(tmp_path, monkeypatch):
    cls = type('Flux2KleinPipeline', (), {'__module__': 'diffusers.pipelines.flux2.pipeline_flux2_klein'})
    pipeline = cls()
    source = tmp_path / 'pipeline.py'
    source.write_text('nonexecuted reviewed fixture\n')
    monkeypatch.setattr(pair.inspect, 'getsourcefile', lambda _: str(source))
    monkeypatch.setattr(pair, 'PIPELINE_SHA256', hashlib.sha256(source.read_bytes()).hexdigest())
    pair.verify_pipeline(pipeline)
    source.write_text('changed\n')
    error('RUNTIME_PIN_MISMATCH', lambda: pair.verify_pipeline(pipeline))
    error('IMAGE_PROFILE', lambda: pair.verify_pipeline(SimpleNamespace()))


@pytest.fixture
def generator(fixture, monkeypatch):
    observed = {'calls': 0, 'events': [], 'sources': None}
    @contextmanager
    def serial(*_args, **_kwargs):
        observed['events'].append('gpu-enter')
        try:
            yield
        finally:
            observed['events'].append('gpu-exit')
    monkeypatch.setattr(pair, 'gpu_serial', serial)
    monkeypatch.setattr(pair, 'verify_pipeline', lambda _: None)
    def pipeline(**kwargs):
        observed['calls'] += 1
        observed['sources'] = kwargs['image']
        observed['source_colors'] = [image.getpixel((0, 0)) for image in kwargs['image']]
        kwargs['callback_on_step_end'](None, 0, None, {})
        return SimpleNamespace(images=[Image.new('RGB', (kwargs['width'], kwargs['height']), (80, 100, 120))])
    value = SimpleNamespace(health=health, pipeline=pipeline, reference_edit_supported=True, lock=threading.Lock(),
                            torch=None, device='cuda:0', versions={'test-runtime': 'inert'})
    return value, observed


def run(fixture, generator, **kwargs):
    return pair.generate_pair(generator, 'Combine the first shape and the second color.',
                              {'width': 256, 'height': 256, 'num_inference_steps': 4, 'seed': 42},
                              fixture['root'] / 'output.png', references=fixture['local'],
                              conditioning_refs=fixture['refs'], workspace_id=fixture['workspace'], **kwargs)


def test_one_pipeline_call_receives_two_original_ordered_rgb_images(fixture, generator):
    value, observed = generator
    result = run(fixture, value)
    assert observed['calls'] == 1 and observed['source_colors'] == [(30, 70, 110), (200, 90, 10)]
    assert observed['events'] == ['gpu-enter', 'gpu-exit'] and not value.lock.locked()
    assert result['generation_chains'] == 1 and result['reference_count'] == 2
    assert result['kernel_gpu_seconds'] is None and result['quality_qualified'] is False
    assert result['width'] == result['height'] == 256
    assert (fixture['root'] / 'output.png').stat().st_mode & 0o077 == 0
    assert not (fixture['root'] / 'output.png.pair-quarantine.png').exists()
    for image in observed['sources']:
        with pytest.raises(ValueError):
            image.getpixel((0, 0))


def test_pipeline_failure_is_not_retried_or_replaced(fixture, generator):
    value, observed = generator
    def broken(**_kwargs):
        observed['calls'] += 1
        raise RuntimeError('inert native failure')
    value.pipeline = broken
    with pytest.raises(RuntimeError):
        run(fixture, value)
    assert observed['calls'] == 1 and observed['events'] == ['gpu-enter', 'gpu-exit']
    assert not value.lock.locked() and not (fixture['root'] / 'output.png').exists()


def test_source_change_after_model_cannot_publish(fixture, generator):
    value, observed = generator
    original = value.pipeline
    def changed(**kwargs):
        result = original(**kwargs)
        fixture['local'][1].path.write_bytes(b'changed original source')
        return result
    value.pipeline = changed
    error('REFERENCE_INTEGRITY', lambda: run(fixture, value))
    assert observed['calls'] == 1 and not value.lock.locked() and not (fixture['root'] / 'output.png').exists()


def test_expiry_after_model_cannot_publish(fixture, generator, monkeypatch):
    value, observed = generator
    expired = False
    old_live = single.live
    def check(ref):
        if expired:
            raise ImageError('REFERENCE_EXPIRED', 'inert expiry')
        old_live(ref)
    monkeypatch.setattr(single, 'live', check)
    original = value.pipeline
    def changed(**kwargs):
        nonlocal expired
        result = original(**kwargs)
        expired = True
        return result
    value.pipeline = changed
    error('REFERENCE_EXPIRED', lambda: run(fixture, value))
    assert observed['calls'] == 1 and not value.lock.locked() and not (fixture['root'] / 'output.png').exists()


def test_cancel_after_native_call_does_not_publish_or_retry(fixture, generator):
    value, observed = generator
    original = value.pipeline
    flag = False
    def changed(**kwargs):
        nonlocal flag
        result = original(**kwargs)
        flag = True
        return result
    value.pipeline = changed
    with pytest.raises(InterruptedError):
        run(fixture, value, cancelled=lambda: flag)
    assert observed['calls'] == 1 and not value.lock.locked() and not (fixture['root'] / 'output.png').exists()


def test_busy_worker_cannot_begin_a_second_native_chain(fixture, generator):
    value, observed = generator
    value.lock.acquire()
    error('IMAGE_WORKER_BUSY', lambda: run(fixture, value))
    assert observed['calls'] == 0 and value.lock.locked()
    value.lock.release()


def test_total_native_deadline_refuses_late_output_without_retry(fixture, generator):
    value, observed = generator
    clock = [0.0]
    original = value.pipeline
    def late(**kwargs):
        result = original(**kwargs)
        clock[0] = pair.EXECUTION_SECONDS
        return result
    value.pipeline = late
    error('IMAGE_DEADLINE', lambda: run(fixture, value, _clock=lambda: clock[0]))
    assert observed['calls'] == 1 and not value.lock.locked()
    assert observed['events'] == ['gpu-enter', 'gpu-exit']
    assert not (fixture['root'] / 'output.png').exists()


def test_deadline_waiting_for_gpu_cannot_start_a_native_chain(fixture, generator, monkeypatch):
    value, observed = generator
    clock = [0.0]
    @contextmanager
    def occupied(cancelled, **_kwargs):
        clock[0] = pair.EXECUTION_SECONDS
        assert cancelled() is True
        raise InterruptedError('inert shared GPU deadline')
        yield
    monkeypatch.setattr(pair, 'gpu_serial', occupied)
    error('IMAGE_DEADLINE', lambda: run(fixture, value, _clock=lambda: clock[0]))
    assert observed['calls'] == 0 and not value.lock.locked()


def test_unknown_quarantine_is_preserved_and_does_not_leak_worker_lock(fixture, generator):
    value, observed = generator
    path = fixture['root'] / 'output.png.pair-quarantine.png'
    path.write_bytes(b'unknown existing object')
    error('IMAGE_OUTPUT_SCOPE', lambda: run(fixture, value))
    assert path.read_bytes() == b'unknown existing object' and not value.lock.locked() and observed['calls'] == 0


def test_new_unknown_output_is_not_overwritten(fixture, generator):
    value, observed = generator
    original = value.pipeline
    target = fixture['root'] / 'output.png'
    def concurrent(**kwargs):
        result = original(**kwargs)
        target.write_bytes(b'unknown concurrent output')
        return result
    value.pipeline = concurrent
    with pytest.raises(FileExistsError):
        run(fixture, value)
    assert target.read_bytes() == b'unknown concurrent output' and observed['calls'] == 1 and not value.lock.locked()


def test_early_cancel_does_not_take_gpu_or_infer(fixture, generator):
    value, observed = generator
    with pytest.raises(InterruptedError):
        run(fixture, value, cancelled=lambda: True)
    assert observed['calls'] == 0 and observed['events'] == [] and not value.lock.locked()
