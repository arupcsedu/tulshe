"""Pure admission/custody contracts; no DB, worker process or GPU is started."""
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch

from fastapi import HTTPException
import pytest

from . import video_hd, worker
from services.workers.media.native import video_hd as native, video_hd_client
from services.workers.media.native.validation import MediaError


@pytest.fixture
def world():
    p = native.profile(native.CAPABILITY_720)
    cap = next(c for c in native.capabilities('creator', 30, health={}, include_disabled=True) if c['id'] == native.CAPABILITY_720)
    cap['runtime_image_digest'] = 'sha256:' + 'b' * 64
    quote = {'route': native.ROUTE, 'capability_id': native.CAPABILITY_720, 'mode': 'video',
        'environment_profile': 'gpu-staging', 'model_id': native.MODEL, 'release_id': p['release_id'],
        'checkpoint_digest': native.CHECKPOINT, 'runtime_image_digest': cap['runtime_image_digest'],
        'adapter_digest': native.source_digest(), 'limits': deepcopy(cap['limits']),
        'input': {'prompt': 'A mountain lake.'}, 'parameters': {}, 'input_digest': 'c' * 64}
    job = {'id': 'hd-job', 'workspace_id': 'hd-workspace', '_lease_token': 'lease', 'payload': quote}
    metadata = {key: quote[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest')}
    metadata.update(capability_id=native.CAPABILITY_720, upstream_revision=native.REVISION,
        duration_limit_seconds=5, num_inference_steps=10, base_transformer_evaluations=10,
        sr_transformer_evaluations=0, generation_chains=1, audio_present=True,
        input_training_included=False, synthetic=False, qualified=False, final_resize='none',
        cuda_synchronized_before_release=True, **native.geometry(native.CAPABILITY_720),
        raw_generated_frames={'shape': [121, 720, 1280, 3], 'dtype': 'float32', 'sha256': 'a' * 64},
        final_frames={'shape': [121, 720, 1280, 3], 'dtype': 'uint8', 'sha256': 'd' * 64},
        child_execution={'reaped': True, 'cuda_synchronized_before_exit': True, 'forced': False},
        torch_peak_allocated_bytes=20 * 1024**3, torch_peak_reserved_bytes=25 * 1024**3)
    return {'cap': cap, 'quote': quote, 'job': job, 'metadata': metadata}


@pytest.mark.parametrize('inputs,parameters,capability,code', [
    ({'prompt': 'A lake.', 'asset_ids': ['image']}, {}, native.CAPABILITY_720, 'unsupported_conditioning'),
    ({'prompt': 'A lake.', 'reference_asset_id': 'image'}, {}, native.CAPABILITY_720, 'unsupported_conditioning'),
    ({'prompt': 'A lake.', 'asset_ids': None}, {}, native.CAPABILITY_720, 'unsupported_conditioning'),
    ({'prompt': 'A lake.'}, {'duration_seconds': 6}, native.CAPABILITY_720, 'unsupported_preset'),
    ({'prompt': 'A lake.'}, {'height': 1088}, native.CAPABILITY_1080, 'unsupported_preset'),
    ({'prompt': 'A lake.'}, {'sr_steps': 2}, native.CAPABILITY_720, 'unsupported_option'),
    ({'prompt': 'A lake.'}, {'seed': True}, native.CAPABILITY_720, 'unsupported_preset'),
    ({'prompt': 'A lake.'}, {}, 'unknown', 'unsupported_capability'),
])
def test_invalid_quote_is_rejected_before_dispatch(inputs, parameters, capability, code):
    with pytest.raises(HTTPException) as caught:
        video_hd.validate_inputs(inputs, parameters, capability)
    assert caught.value.detail['code'] == code


def test_quote_hook_preserves_fixed_output_geometry(world):
    body = {'input': {'prompt': 'A lake.'}, 'parameters': {}}
    cap = {**world['cap'], 'id': native.CAPABILITY_1080}
    fixed = video_hd.validate_quote(None, 'hd-workspace', body, cap)
    assert fixed['width'] == 1920 and fixed['height'] == 1080 and fixed['duration_seconds'] == 5


def test_admission_requires_original_runtime_and_geometry(world):
    video_hd.validate_admission(world['quote'], world['cap'])
    for changed in [
        {**world['cap'], 'runtime_image_digest': 'sha256:' + 'e' * 64},
        {**world['cap'], 'limits': {**world['cap']['limits'], 'raw_generated_geometry': [768, 432]}},
        {**world['cap'], 'id': native.CAPABILITY_1080},
    ]:
        with pytest.raises(HTTPException) as caught:
            video_hd.validate_admission(world['quote'], changed)
        assert caught.value.detail['code'] == 'release_withdrawn'


@pytest.mark.parametrize('change', [
    {'native_generation': False}, {'sr_transformer_evaluations': 12}, {'sr_evaluations': 12},
    {'base_transformer_evaluations': 9}, {'generation_chains': 2}, {'frame_count': 120},
    {'raw_generated_geometry': [768, 432]}, {'final_resize': 'Lanczos'},
    {'crop_pixels': {'top': 1, 'bottom': 1, 'left': 0, 'right': 0}},
    {'cuda_synchronized_before_release': False}, {'synthetic': True},
    {'torch_peak_reserved_bytes': native.MAX_TORCH_BYTES + 1},
    {'raw_generated_frames': {'shape': [121, 432, 768, 3], 'dtype': 'float32', 'sha256': 'a' * 64}},
    {'child_execution': {'reaped': True, 'cuda_synchronized_before_exit': False, 'forced': False}},
])
def test_unproven_generation_or_cuda_drain_cannot_publish(world, change):
    with pytest.raises(MediaError) as caught:
        video_hd._validate_manifest({**world['metadata'], **change}, world['quote'])
    assert caught.value.code == 'MANIFEST_MISMATCH'


def test_exact_native_receipt_accepted(world):
    assert video_hd._validate_manifest(world['metadata'], world['quote']) is world['metadata']


class FakeConnection:
    def __init__(self): self.intents = []; self.inserted = None
    def execute(self, statement, values):
        if statement.startswith('INSERT INTO inference_attempts'):
            if self.intents: self.inserted = None
            else:
                self.intents.append(values); self.inserted = {'job_id': values[0]}
        return self
    def fetchone(self): return self.inserted


@contextmanager
def connection(fake):
    yield fake


def test_unknown_original_attempt_records_one_intent_and_never_replays(world):
    fake = FakeConnection(); calls = []
    def generate(*args, **kwargs):
        calls.append(kwargs); raise MediaError('ATTEMPT_UNKNOWN', 'Lost original receipt')
    with patch.object(video_hd.db, 'transaction', side_effect=lambda: connection(fake)), \
         patch.object(video_hd.jobs, 'internal_job', return_value={'cancel_requested': False, 'state': 'running'}), \
         patch.object(worker, '_owns', return_value=True), patch.object(video_hd_client, 'generate_video_hd', side_effect=generate):
        with pytest.raises(MediaError) as first:
            video_hd.generate(world['job'], '/unused.mp4', cancelled=lambda: False)
        assert first.value.code == 'ATTEMPT_UNKNOWN'
        with pytest.raises(MediaError) as second:
            video_hd.generate(world['job'], '/unused.mp4', cancelled=lambda: False)
        assert second.value.code == 'ATTEMPT_EXISTS'
    assert len(calls) == len(fake.intents) == 1
    assert calls[0]['capability_id'] == native.CAPABILITY_720


def test_superseded_lease_records_no_intent_or_inference(world):
    fake = FakeConnection()
    with patch.object(video_hd.db, 'transaction', side_effect=lambda: connection(fake)), \
         patch.object(video_hd.jobs, 'internal_job', return_value={'cancel_requested': False, 'state': 'running'}), \
         patch.object(worker, '_owns', return_value=False), patch.object(video_hd_client, 'generate_video_hd') as dispatch:
        with pytest.raises(worker.LeaseLost):
            video_hd.generate(world['job'], '/unused.mp4', cancelled=lambda: False)
    assert not fake.intents and not dispatch.called


def test_changed_execution_limits_record_no_intent_or_inference(world):
    world['quote']['limits']['max_execution_seconds'] = 901
    with patch.object(video_hd.db, 'transaction') as transaction, patch.object(video_hd_client, 'generate_video_hd') as dispatch:
        with pytest.raises(MediaError) as caught:
            video_hd.generate(world['job'], '/unused.mp4', cancelled=lambda: False)
    assert caught.value.code == 'RELEASE_MISMATCH'
    assert not transaction.called and not dispatch.called


def test_purge_uses_original_profile_even_after_admission_withdrawal(monkeypatch):
    monkeypatch.delenv('TULSHE_VIDEO_HD_1080_ENABLED', raising=False)
    with patch.object(video_hd_client, 'purge_video_hd', return_value=True) as purge:
        assert video_hd.purge('job', 'workspace', capability_id=native.CAPABILITY_1080) is True
    purge.assert_called_once_with('job', 'workspace', capability_id=native.CAPABILITY_1080)
