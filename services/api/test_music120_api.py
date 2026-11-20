"""Real PostgreSQL quote/lease/ledger custody; synthetic CPU audio and native stub.

These tests exercise no model or GPU. Native 120-second execution is a separate
qualification packet, and the profile remains disabled unless explicitly enabled.
"""
from copy import deepcopy
import io
from pathlib import Path
import wave

from fastapi import HTTPException
import pytest

from .test_operations import environment
from . import billing, capacity, config, db, jobs, music120, runtime_cleanup, safety, worker
from services.workers.media.native import music120 as native, music120_client
from services.workers.media.native.validation import MediaError


def audio_bytes(seconds):
    output = io.BytesIO()
    with wave.open(output, 'wb') as stream:
        stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(b'\x00\x10\x00\xf0' * (48000 * seconds))
    return output.getvalue()


@pytest.fixture
def music_world(environment, monkeypatch):
    state = {'calls': 0, 'kind': 'success', 'purges': [], 'acknowledged': False}
    health = {'ready': True, 'runtime_image_digest': 'sha256:' + 'b' * 64}
    monkeypatch.setenv('TULSHE_MUSIC_120_ENABLED', '1')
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
        data = audio_bytes(1 if state['kind'] == 'short' else 120)
        path = Path(output_path); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        from services.workers.media.native.music import validate_music
        metadata = validate_music(data, duration_seconds=120)
        metadata.update(model_id=native.MODEL, release_id=native.RELEASE,
                        checkpoint_digest=native.CHECKPOINT, upstream_revision=native.REVISION,
                        runtime_image_digest=health['runtime_image_digest'], adapter_digest=native.source_digest(),
                        duration_limit_seconds=120, num_inference_steps=8, synthetic=False, qualified=False)
        if state['kind'] == 'wrong_pin':
            metadata['adapter_digest'] = '0' * 64
        return metadata

    def purge(job_id, workspace_id):
        state['purges'].append((job_id, workspace_id))
        return state['acknowledged']

    monkeypatch.setattr(music120_client, 'generate_song120', generate)
    monkeypatch.setattr(music120_client, 'purge_music120', purge)
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('music-project','workspaceA','Synthetic music')")
        billing.grant(conn, 'workspaceA', 'allowance', 500, 'music120-test')

    def quote(**changes):
        body = {'project_id': 'music-project', 'capability_id': native.CAPABILITY,
                'mode_group': 'music', 'task_type': 'song', 'selection': 'explicit',
                'input': {'prompt': 'An original synthetic piano study.', 'lyrics': '', 'style': 'Instrumental'},
                'parameters': {'duration_seconds': 120, 'inference_steps': 8}}
        body.update(changes)
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {'user_id': 'owner'}, body)

    def admit(q):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn, workspace, {'user_id': 'owner'}, q['id'], 'music-' + q['id'])

    return {**environment, 'state': state, 'health': health, 'quote': quote, 'admit': admit}


def test_profile_defaults_off_and_fixed_quote_uses_allowance(music_world, monkeypatch):
    monkeypatch.delenv('TULSHE_MUSIC_120_ENABLED')
    assert native.capabilities('creator', 30) == []
    blocked = native.capabilities('creator', 30, include_disabled=True, health={})[0]
    assert blocked['available'] is False and blocked['auto_eligible'] is False
    monkeypatch.setenv('TULSHE_MUSIC_120_ENABLED', '1')
    q = music_world['quote']()
    assert q['max_credits'] == 100 and q['funding_source'] == 'allowance'
    assert q['price_version'] == config.PRICE_VERSION == 'price_2026_11_v4'
    assert q['adapter_digest'] == native.source_digest() and q['retention_days'] == 30
    requirement = capacity.requirements(q)
    assert requirement['pool_id'] == 'gpu-media' and requirement['estimated_gpu_millis'] == 600000
    assert requirement['context_tokens'] == 0 and music_world['state']['calls'] == 0


@pytest.mark.parametrize('change,code', [
    ({'input': {'prompt': 'Original score', 'asset_ids': ['foreign']}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'Original score', 'reference_asset_id': 'image'}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'Original score', 'master_asset_id': 'master'}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'Original score', 'performer_consent': {'accepted': True}}}, 'unsupported_conditioning'),
    ({'input': {'prompt': 'বাংলা'}}, 'unsupported_language'),
    ({'input': {'prompt': 'Original score', 'lyrics': 'é'}}, 'unsupported_language'),
    ({'parameters': {'duration_seconds': 119}}, 'invalid_limit'),
    ({'parameters': {'inference_steps': 9}}, 'invalid_limit'),
    ({'parameters': {'seed': True}}, 'invalid_limit'),
    ({'parameters': {'language': 'bn'}}, 'unsupported_language'),
    ({'parameters': {'unadvertised_option': True}}, 'unsupported_option'),
])
def test_unsupported_music_inputs_never_hold_or_dispatch(music_world, change, code):
    with pytest.raises(HTTPException) as error:
        music_world['quote'](**change)
    assert error.value.detail['code'] == code
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0
    assert music_world['state']['calls'] == 0


def test_free_plan_and_changed_runtime_pins_reject_without_hold(music_world):
    with db.transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='free' WHERE id='workspaceA'")
    with pytest.raises(HTTPException):
        music_world['quote']()
    with db.transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='creator' WHERE id='workspaceA'")
    q = music_world['quote']()
    music_world['health']['runtime_image_digest'] = 'sha256:' + 'c' * 64
    with pytest.raises(HTTPException) as error:
        music_world['admit'](q)
    assert error.value.detail['code'] == 'release_withdrawn'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0


def test_complete_cpu_wav_canonical_publication_and_pending_purge(music_world):
    q = music_world['quote'](); job = music_world['admit'](q)
    assert music_world['admit'](q)['id'] == job['id']
    worker.execute(worker.claim(job_id=job['id']))
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == 'completed' and row['charged_credits'] == 100
        manifest = row['result']['assets'][0]
        assert manifest['duration_ms'] == 120000 and manifest['num_inference_steps'] == 8
        assert manifest['adapter_digest'] == q['adapter_digest'] and manifest['size_bytes'] == native.MAX_BYTES
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM assets').fetchone()['n'] == 1
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
    assert music_world['state']['calls'] == 1
    assert runtime_cleanup.cleanup() == 0
    music_world['state']['acknowledged'] = True
    assert runtime_cleanup.cleanup() == 1 and runtime_cleanup.cleanup() == 0
    assert music_world['state']['purges'] == [(job['id'], 'workspaceA')] * 2


def test_unknown_attempt_cannot_be_redispatched_after_lease_failover(music_world):
    q = music_world['quote'](); job = music_world['admit'](q)
    claimed = worker.claim(job_id=job['id']); music_world['state']['kind'] = 'unknown'
    with pytest.raises(MediaError) as original:
        music120.generate(claimed, music_world['tmp'] / 'unknown.wav', cancelled=lambda: False)
    assert original.value.code == 'ATTEMPT_UNKNOWN'
    with pytest.raises(MediaError) as duplicate:
        music120.generate(claimed, music_world['tmp'] / 'replay.wav', cancelled=lambda: False)
    assert duplicate.value.code == 'ATTEMPT_EXISTS' and music_world['state']['calls'] == 1
    worker.execute(claimed)
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == 'failed' and row['charged_credits'] == 0
        assert row['error']['details']['reason_code'] == 'ATTEMPT_EXISTS'


@pytest.mark.parametrize('kind,terminal', [('cancelled', 'cancelled'), ('short', 'failed'), ('wrong_pin', 'failed')])
def test_cancelled_short_or_changed_output_never_publishes_or_charges(music_world, kind, terminal):
    q = music_world['quote'](); job = music_world['admit'](q)
    music_world['state']['kind'] = kind
    worker.execute(worker.claim(job_id=job['id']))
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == terminal and row['charged_credits'] == 0
        assert conn.execute('SELECT count(*) n FROM assets').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM runtime_purges').fetchone()['n'] == 1
    assert music_world['state']['calls'] == 1


def test_superseded_lease_has_no_intent_or_submission(music_world):
    q = music_world['quote'](); job = music_world['admit'](q); claimed = worker.claim(job_id=job['id'])
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_token='new-owner' WHERE job_id=%s", (job['id'],))
    with pytest.raises(worker.LeaseLost):
        music120.generate(claimed, music_world['tmp'] / 'superseded.wav', cancelled=lambda: False)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n'] == 0
    assert music_world['state']['calls'] == 0
