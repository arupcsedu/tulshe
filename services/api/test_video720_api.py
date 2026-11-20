"""Real PostgreSQL custody with synthetic CPU video and native stub; no model/GPU."""
from copy import deepcopy
from pathlib import Path

from fastapi import HTTPException
import pytest

from .test_operations import environment
from . import billing, capacity, config, db, jobs, video720, runtime_cleanup, safety, worker
from services.workers.media.native import video720 as native, video720_client
from services.workers.media.native.validation import MediaError


def video_bytes(path):
    import subprocess
    from services.workers.media.native.conditioned import codec_binary
    subprocess.run([codec_binary('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                    'color=c=blue:s=1280x720:r=24:d=6', '-f', 'lavfi', '-i',
                    'sine=frequency=440:sample_rate=44100:duration=5.041666667',
                    '-c:v', 'libx264', '-threads', '2', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
                    '-frames:v', '121', '-c:a', 'aac', '-ac', '2', '-y', str(path)], check=True, timeout=20)


@pytest.fixture
def video_world(environment, monkeypatch):
    state = {'calls': 0, 'kind': 'success', 'purges': [], 'acknowledged': False}
    health = {'ready': True, 'runtime_image_digest': 'sha256:' + 'b' * 64}
    monkeypatch.setenv('TULSHE_VIDEO_720_ENABLED', '1')
    monkeypatch.setattr(native, 'status', lambda: deepcopy(health))
    monkeypatch.setattr(safety, 'scan', lambda *a, **k:
                        safety.Decision('allow', 'synthetic', 'policy-v1', 'scanner-v1', True))

    def generate(prompt, parameters, output_path, **kwargs):
        state['calls'] += 1
        state['submission'] = {'prompt': prompt, 'parameters': parameters, **kwargs}
        if state['kind'] == 'unknown':
            raise MediaError('ATTEMPT_UNKNOWN', 'Synthetic lost terminal receipt.')
        if state['kind'] == 'cancelled':
            with db.transaction() as conn:
                conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s', (kwargs['job_id'],))
            raise InterruptedError('Synthetic running cancellation.')
        path = Path(output_path); path.parent.mkdir(parents=True, exist_ok=True)
        video_bytes(path)
        metadata = native.validate_video(path)
        metadata.update(model_id=native.MODEL, release_id=native.RELEASE,
                        checkpoint_digest=native.CHECKPOINT, upstream_revision=native.REVISION,
                        runtime_image_digest=health['runtime_image_digest'], adapter_digest=native.source_digest(),
                        duration_limit_seconds=5, num_inference_steps=10, sr_evaluations=12,
                        sr_steps_per_tile=2, sr_tiles=6, native_720_generation=False,
                        input_training_included=False, synthetic=False, qualified=False,
                        component_pins=deepcopy(native.COMPONENT_PINS))
        if state['kind'] == 'short':
            metadata['frame_count'] = 120
        if state['kind'] == 'wrong_pin':
            metadata['adapter_digest'] = '0' * 64
        if state['kind'] == 'wrong_component':
            metadata['component_pins']['sr']['checkpoint_digest'] = '0' * 64
        if state['kind'] == 'missing_component':
            metadata.pop('component_pins')
        return metadata

    def purge(job_id, workspace_id):
        state['purges'].append((job_id, workspace_id))
        return state['acknowledged']

    monkeypatch.setattr(video720_client, 'generate_video720', generate)
    monkeypatch.setattr(video720_client, 'purge_video720', purge)
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('video-project','workspaceA','Synthetic video')")
        billing.grant(conn, 'workspaceA', 'allowance', 500, 'video720-test')

    def quote(**changes):
        body = {'project_id': 'video-project', 'capability_id': native.CAPABILITY,
                'mode_group': 'video', 'task_type': 'video', 'selection': 'explicit',
                'input': {'prompt': 'An original synthetic blue scene.'},
                'parameters': {'duration_seconds': 5, 'num_inference_steps': 10, 'sr_steps': 2, 'width': 1280, 'height': 720, 'seed': 42}}
        body.update(changes)
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {'user_id': 'owner'}, body)

    def admit(q):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn, workspace, {'user_id': 'owner'}, q['id'], 'video-' + q['id'])

    return {**environment, 'state': state, 'health': health, 'quote': quote, 'admit': admit}


def test_profile_defaults_off_and_fixed_quote_uses_allowance(video_world, monkeypatch):
    monkeypatch.delenv('TULSHE_VIDEO_720_ENABLED')
    assert native.capabilities('creator', 30) == []
    blocked = native.capabilities('creator', 30, include_disabled=True, health={})[0]
    assert blocked['available'] is False and blocked['auto_eligible'] is False
    monkeypatch.setenv('TULSHE_VIDEO_720_ENABLED', '1')
    q = video_world['quote']()
    assert q['max_credits'] == 225 and q['funding_source'] == 'allowance'
    assert q['price_version'] == config.PRICE_VERSION == 'price_2026_11_v5'
    assert q['adapter_digest'] == native.source_digest() and q['retention_days'] == 30
    requirement = capacity.requirements(q)
    assert requirement['pool_id'] == 'gpu-media' and requirement['estimated_gpu_millis'] == 900000
    assert requirement['context_tokens'] == 0 and video_world['state']['calls'] == 0


@pytest.mark.parametrize('change,code', [
    ({'input': {'prompt': 'Original score', 'asset_ids': ['foreign']}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'Original score', 'reference_asset_id': 'image'}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'Original score', 'master_asset_id': 'master'}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'Original score', 'performer_consent': {'accepted': True}}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'বাংলা'}}, 'invalid_input'),
    ({'input': {'prompt': 'Original score', 'lyrics': 'text'}}, 'unsupported_conditioning'),
    ({'parameters': {'duration_seconds': 6}}, 'unsupported_preset'),
    ({'parameters': {'num_inference_steps': 9}}, 'unsupported_preset'),
    ({'parameters': {'seed': True}}, 'unsupported_preset'),
    ({'parameters': {'sr_steps': 3}}, 'unsupported_preset'),
    ({'parameters': {'unadvertised_option': True}}, 'unsupported_option'),
])
def test_unsupported_video_inputs_never_hold_or_dispatch(video_world, change, code):
    with pytest.raises(HTTPException) as error:
        video_world['quote'](**change)
    assert error.value.detail['code'] == code
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0
    assert video_world['state']['calls'] == 0


def test_free_plan_and_changed_runtime_pins_reject_without_hold(video_world):
    with db.transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='free' WHERE id='workspaceA'")
    with pytest.raises(HTTPException):
        video_world['quote']()
    with db.transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='creator' WHERE id='workspaceA'")
    q = video_world['quote']()
    video_world['health']['runtime_image_digest'] = 'sha256:' + 'c' * 64
    with pytest.raises(HTTPException) as error:
        video_world['admit'](q)
    assert error.value.detail['code'] == 'release_withdrawn'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0


def test_complete_cpu_mp4_canonical_publication_and_pending_purge(video_world):
    q = video_world['quote'](); job = video_world['admit'](q)
    assert video_world['admit'](q)['id'] == job['id']
    worker.execute(worker.claim(job_id=job['id']))
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == 'completed' and row['charged_credits'] == 225, row['error']
        manifest = row['result']['assets'][0]
        assert manifest['duration_ms'] == 5042 and manifest['num_inference_steps'] == 10
        assert manifest['adapter_digest'] == q['adapter_digest'] and manifest['size_bytes'] <= native.MAX_BYTES
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM assets').fetchone()['n'] == 1
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
    assert video_world['state']['calls'] == 1
    assert runtime_cleanup.cleanup() == 0
    video_world['state']['acknowledged'] = True
    assert runtime_cleanup.cleanup() == 1 and runtime_cleanup.cleanup() == 0
    assert video_world['state']['purges'] == [(job['id'], 'workspaceA')] * 2


def test_unknown_attempt_cannot_be_redispatched_after_lease_failover(video_world):
    q = video_world['quote'](); job = video_world['admit'](q)
    claimed = worker.claim(job_id=job['id']); video_world['state']['kind'] = 'unknown'
    with pytest.raises(MediaError) as original:
        video720.generate(claimed, video_world['tmp'] / 'unknown.mp4', cancelled=lambda: False)
    assert original.value.code == 'ATTEMPT_UNKNOWN'
    with pytest.raises(MediaError) as duplicate:
        video720.generate(claimed, video_world['tmp'] / 'replay.mp4', cancelled=lambda: False)
    assert duplicate.value.code == 'ATTEMPT_EXISTS' and video_world['state']['calls'] == 1
    worker.execute(claimed)
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == 'failed' and row['charged_credits'] == 0
        assert row['error']['details']['reason_code'] == 'ATTEMPT_EXISTS'


@pytest.mark.parametrize('kind,terminal', [('cancelled', 'cancelled'), ('short', 'failed'), ('wrong_pin', 'failed'),
                                          ('wrong_component', 'failed'), ('missing_component', 'failed')])
def test_cancelled_short_or_changed_output_never_publishes_or_charges(video_world, kind, terminal):
    q = video_world['quote'](); job = video_world['admit'](q)
    video_world['state']['kind'] = kind
    worker.execute(worker.claim(job_id=job['id']))
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == terminal and row['charged_credits'] == 0
        assert conn.execute('SELECT count(*) n FROM assets').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM runtime_purges').fetchone()['n'] == 1
    assert video_world['state']['calls'] == 1


def test_superseded_lease_has_no_intent_or_submission(video_world):
    q = video_world['quote'](); job = video_world['admit'](q); claimed = worker.claim(job_id=job['id'])
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_token='new-owner' WHERE job_id=%s", (job['id'],))
    with pytest.raises(worker.LeaseLost):
        video720.generate(claimed, video_world['tmp'] / 'superseded.mp4', cancelled=lambda: False)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n'] == 0
    assert video_world['state']['calls'] == 0


def test_changed_component_and_execution_limits_reject_admission_without_hold(video_world):
    from unittest.mock import patch
    q = video_world['quote']()
    from . import catalog
    original = catalog.capabilities

    def changed(*args, **kwargs):
        value = original(*args, **kwargs)
        for cap in value['capabilities']:
            if cap['id'] == native.CAPABILITY:
                cap['limits'] = {**cap['limits'], 'max_execution_seconds': 901}
        return value

    # jobs holds the catalog function reference imported at module scope.
    with patch.object(jobs, 'capabilities', changed), pytest.raises(HTTPException) as error:
        video_world['admit'](q)
    assert error.value.detail['code'] == 'release_withdrawn'
    assert video_world['state']['calls'] == 0
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0


@pytest.mark.asyncio
async def test_upscaled_temporal_has_900_second_bound_and_no_inference_retry(monkeypatch):
    from services.worker_control import temporal_worker as temporal
    calls = []
    async def activity(*args, **kwargs):
        calls.append((args, kwargs)); return 'completed'
    monkeypatch.setattr(temporal.workflow, 'execute_activity', activity)
    assert temporal.execution_options({'route': native.ROUTE}) == (900, True)
    assert await temporal.TulsheJob().run('synthetic-video720', 900, True) == 'completed'
    assert len(calls) == 1
    args, options = calls[0]
    assert args == ('execute_existing_job',) and options['args'] == ['synthetic-video720', True]
    assert options['start_to_close_timeout'].total_seconds() == 960
    assert options['schedule_to_close_timeout'].total_seconds() == 1200
    assert options['retry_policy'].maximum_attempts == 1
