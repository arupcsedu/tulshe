"""CPU tests of finite intent guards and the independent orientation oracle."""
import importlib.util
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).parent


def module(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


runner = module('main_canary')
preflight = module('normalization_preflight')


def test_paid_intent_is_not_repeated_across_completed_failed_or_uncertain_states(tmp_path):
    for index, status in enumerate(('completed', 'failed', 'uncertain')):
        folder = tmp_path / str(index)
        folder.mkdir()
        (folder / 'state.json').write_text(json.dumps({'mode': 'image-run', 'mutation_intent': True, 'status': status}))
    assert runner.prior_intent(tmp_path, 'image-run')
    assert not runner.prior_intent(tmp_path, 'video-run')


def test_unsubmitted_read_only_case_does_not_claim_paid_intent(tmp_path):
    folder = tmp_path / 'case'
    folder.mkdir()
    (folder / 'state.json').write_text(json.dumps({'mode': 'image-run', 'mutation_intent': False}))
    assert not runner.prior_intent(tmp_path, 'image-run')


def controls_state():
    return {'mode': 'video-controls', 'mutation_intent': True, 'chat_id': 'chat-original',
            'project_id': 'project-original', 'asset_id': 'asset-original', 'copy_id': 'asset-copy',
            'fixture_sha256': 'a' * 64,
            'browser_mutations': {kind: 1 for kind in ('login', 'chat', 'upload', 'part-url', 'part-put', 'complete', 'copy')}}


def test_free_controls_observation_accepts_original_acknowledged_upload_and_copy():
    assert runner.observation_allowed(controls_state())


@pytest.mark.parametrize('key', ('job_id', 'quote_id', 'plan_id', 'planning_intent', 'generation_intent'))
def test_free_controls_observation_cannot_become_a_paid_resume(key):
    assert not runner.observation_allowed({**controls_state(), key: 'unexpected'})


def test_free_controls_observation_requires_original_copy_and_exact_finite_counts():
    value = controls_state()
    value.pop('copy_id')
    assert not runner.observation_allowed(value)
    value = controls_state()
    value['browser_mutations']['copy'] = 2
    assert not runner.observation_allowed(value)
    value = controls_state()
    value['browser_mutations']['quote'] = 1
    assert not runner.observation_allowed(value)


def unsubmitted_case():
    state = {'mode': 'video-run', 'account': 'alice', 'blocked_request': 'video plan binding differs',
             'mutation_intent': True, 'planning_intent': True, 'max_total_credits': 345,
             'max_video_credits': 225, 'max_planning_credits': 120, 'generation_retries': 0,
             'chat_id': 'chat-original', 'project_id': 'project-original',
             'asset_id': 'asset-original', 'copy_id': 'asset-copy', 'fixture_sha256': 'a' * 64,
             'browser_mutations': {kind: 1 for kind in ('login', 'chat', 'upload', 'part-url', 'part-put', 'complete', 'copy', 'turn', 'plan')},
             'receipts': {'turn': {'turn': {'id': 'turn-original', 'mode': 'video', 'capability_id': 'video-ltx25', 'job_id': None}}}}
    at = datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc)
    proof = {'schema_version': 'composer-reference-unsubmitted-attestation-v1', 'observed_at': at.isoformat(),
             'state_sha256': 'b' * 64, 'chat_id': state['chat_id'], 'project_id': state['project_id'],
             'turn_id': 'turn-original', 'turn_idempotency_key': 'original-turn-key',
             'user_id': 'user_alice', 'workspace_id': 'workspace_alpha', 'source_asset_id': state['asset_id'],
             'copy_asset_id': state['copy_id'], 'source_sha256': state['fixture_sha256'],
             'plan_count': 0, 'job_count': 0, 'quote_count': 0}
    return state, proof, at


def test_unsubmitted_resume_accepts_only_exact_original_fresh_zero_admission_proof():
    state, proof, at = unsubmitted_case()
    assert runner.unsubmitted_resume_allowed(state, proof, 'b' * 64, at)
    assert not runner.unsubmitted_resume_allowed(state, proof, 'c' * 64, at)
    assert not runner.unsubmitted_resume_allowed(state, proof, 'b' * 64, at + timedelta(minutes=31))


@pytest.mark.parametrize('field', ('job_id', 'quote_id', 'plan_id', 'generation_intent', 'unsubmitted_resume_intent'))
def test_unsubmitted_resume_never_repeats_admitted_or_already_resumed_intent(field):
    state, proof, at = unsubmitted_case()
    assert not runner.unsubmitted_resume_allowed({**state, field: 'existing'}, proof, 'b' * 64, at)


@pytest.mark.parametrize('field', ('plan_count', 'job_count', 'quote_count'))
def test_unsubmitted_resume_requires_zero_canonical_admissions(field):
    state, proof, at = unsubmitted_case()
    assert not runner.unsubmitted_resume_allowed(state, {**proof, field: 1}, 'b' * 64, at)


@pytest.mark.parametrize('orientation', range(1, 9))
def test_orientation_oracle_accepts_exact_rotated_and_mirrored_fixtures(tmp_path, orientation):
    from PIL import Image, ImageOps
    source, intermediate, output = (tmp_path / name for name in ('source.jpg', 'intermediate.png', 'output.png'))
    preflight.create_fixture(source, orientation)
    with Image.open(source) as raw:
        canonical = ImageOps.exif_transpose(raw).convert('RGB')
    canonical.thumbnail((1024, 1024), Image.Resampling.BICUBIC)
    canonical.save(intermediate)
    width, height = canonical.width // 32 * 32, canonical.height // 32 * 32
    left, top = (canonical.width - width) // 2, (canonical.height - height) // 2
    canonical.crop((left, top, left + width, top + height)).save(output)
    proof = preflight.verify_pixels(source, intermediate, output)
    assert proof['grid_crop_exact_pixels']
    assert proof['orientation_rgb_mean_absolute_error'] < 4


def test_orientation_oracle_rejects_incorrect_reflection(tmp_path):
    from PIL import Image, ImageOps
    source, intermediate, output = (tmp_path / name for name in ('source.jpg', 'intermediate.png', 'output.png'))
    preflight.create_fixture(source, 2)
    with Image.open(source) as raw:
        wrong = raw.convert('RGB')
    wrong.thumbnail((1024, 1024))
    wrong.save(intermediate)
    wrong.crop((0, 0, wrong.width // 32 * 32, wrong.height // 32 * 32)).save(output)
    with pytest.raises(ValueError, match='orientation_or_pixels'):
        preflight.verify_pixels(source, intermediate, output)


def test_grid_crop_oracle_rejects_stretching(tmp_path):
    from PIL import Image, ImageOps
    source, intermediate, output = (tmp_path / name for name in ('source.jpg', 'intermediate.png', 'output.png'))
    preflight.create_fixture(source, 6)
    with Image.open(source) as raw:
        canonical = ImageOps.exif_transpose(raw).convert('RGB')
    canonical.thumbnail((1024, 1024))
    canonical.save(intermediate)
    canonical.resize((canonical.width // 32 * 32, canonical.height // 32 * 32)).save(output)
    with pytest.raises(ValueError, match='grid_crop_pixels_changed'):
        preflight.verify_pixels(source, intermediate, output)
