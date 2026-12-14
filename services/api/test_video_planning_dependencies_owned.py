"""Planner dependency recovery in explicit owned CPU PostgreSQL only.

The preparation receipt, quote/admission, stage index and ledger are real SQL.
Capability readiness and the closed installed profile are synthetic fixtures;
no health endpoint, model, native controller, source service or GPU is called.
"""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from . import billing, config, db, jobs, model_preparation as prep
from . import video_planning as planning
from .test_operations import environment
from .test_video_planning_owned import (
    _owned_database_boundary, _capability, world, create, request as plan_request, row, status,
)


PLANNER_CAPABILITIES = ('text-qwen35-9b', 'text-qwen38-27b-64k-bf16')
RENDER_REQUEST = 'A fictional armored explorer raises a blue gauntlet toward a three-headed mechanical creature.'
SECRET = 'synthetic-private-service-token-MUST-NOT-LEAK'


@pytest.fixture(params=PLANNER_CAPABILITIES, ids=('qwen-9b', 'qwen-27b-64k'))
def dependency(world, monkeypatch, request):
    capability = request.param
    state = SimpleNamespace(available=False, live=False, live_checks=0, fail_live_on=None)
    text = _capability(capability, 'text', 'fixture-vllm', 20,
                       {'max_input_tokens': 32000, 'max_output_tokens': 2000})
    video = _capability('video-ltx25', 'video', 'native-codec-fixture', 225,
                        {'max_duration_seconds': 30})
    profile = {
        'profile_id': prep.PROFILES[capability][0], 'capability_id': capability,
        'controller_key': prep.PROFILES[capability][1], 'physical_device': 0, 'route': 'fixture-vllm',
        'pins': {'model_id': text['model_id'], 'release_id': text['release_id']},
        'cell': {'id': 'a' * 64, 'image': 'sha256:' + 'b' * 64, 'fingerprint': 'c' * 64},
    }
    def feed(*_args, **_kwargs):
        current = {**deepcopy(text), 'available': state.available,
                   'readiness': 'dev_ready' if state.available else 'blocked'}
        if not state.available:
            current.update(unavailable_code='route_unavailable', preparation={
                'available': True, 'profile_id': profile['profile_id'],
                'estimated_wait_seconds': 600, 'max_wait_seconds': 900})
        return {'schema_version': '1.0.0', 'price_version': config.PRICE_VERSION,
                'environment_profile': 'cpu-dev', 'deployment_profile': 'two-a100',
                'capabilities': [current, deepcopy(video)]}
    def live(_profile, **_kwargs):
        state.live_checks += 1
        if state.fail_live_on == state.live_checks:
            state.available = state.live = False
        return state.live
    monkeypatch.setattr(planning, 'TEXT_CAPABILITY', capability)
    monkeypatch.setattr(planning, 'TEXT_ROUTES', {'fixture-vllm'})
    monkeypatch.setattr(jobs, 'capabilities', feed)
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    monkeypatch.setattr(prep, 'resolve', lambda *_args, **_kwargs: (deepcopy(profile), 'd' * 64))
    monkeypatch.setattr(prep, 'requests_per_hour', lambda: 64)
    monkeypatch.setattr(prep, 'live', live)
    created = create(world, body=plan_request(prompt=RENDER_REQUEST, capability_id='video-ltx25'))
    assert created.status_code == 202, created.text
    yield {**world, 'state': state, 'id': created.json()['id'], 'capability_id': capability}


def financials():
    with db.transaction() as conn:
        return {**{table: conn.execute('SELECT count(*) n FROM ' + table).fetchone()['n']
                   for table in ('jobs', 'quotes', 'journals', 'postings', 'reservations',
                                 'outbox', 'video_prompt_plan_stages')},
                'wallet': billing.credits(conn, 'workspaceA', 'creator')}


def preparations():
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM model_preparations ORDER BY created_at,id').fetchall()


def ready_dependency(env):
    values = preparations()
    assert len(values) == 1
    with db.transaction() as conn:
        conn.execute("UPDATE model_preparations SET state='ready',ready_until=now()+interval '5 minutes',finished_at=now() WHERE id=%s",
                     (values[0]['id'],))
    env['state'].available = env['state'].live = True


def test_cold_hidden_planner_queues_only_one_zero_credit_dependency(dependency):
    env = dependency; before = financials()
    assert planning._advance(env['id']) is True
    values = preparations(); assert len(values) == 1
    receipt = prep.public(values[0])
    assert receipt['capability_id'] == env['capability_id'] and receipt['state'] == 'queued'
    assert receipt['generation_calls'] == receipt['credits_reserved'] == 0
    assert values[0]['physical_device'] == 0
    assert financials() == before
    visible = status(env, env['id'])
    assert visible['state'] in {'queued', 'resolving'}
    assert visible['budget']['model_calls_used'] == visible['budget']['charged_credits'] == visible['budget']['reserved_credits'] == 0
    assert any(stage['status'] in {'pending', 'running'} and
               ('load' in stage['summary'].lower() or 'prepar' in stage['summary'].lower())
               for stage in visible['stages'])


def test_pending_planner_polls_never_duplicate_preparation_or_forward(dependency):
    env = dependency; before = financials()
    planning._advance(env['id']); original = preparations()[0]
    for _ in range(4):
        planning._advance(env['id'])
        assert len(preparations()) == 1
        assert preparations()[0]['id'] == original['id']
        assert financials() == before
    assert row(env['id'])['state'] in {'queued', 'resolving'}


def test_ready_planner_admits_original_context_once_under_normal_hold(dependency):
    env = dependency; before = financials()
    planning._advance(env['id']); ready_dependency(env)
    assert planning._advance(env['id']) is True
    first = financials()
    assert first['jobs'] == before['jobs'] + 1 and first['quotes'] == before['quotes'] + 1
    assert first['journals'] == before['journals'] + 1
    assert first['wallet']['held_credits'] == 20
    assert len(preparations()) == 1
    with db.transaction() as conn:
        stages = conn.execute('SELECT s.stage,j.payload,j.state FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s',
                              (env['id'],)).fetchall()
    assert len(stages) == 1 and stages[0]['stage'] == 'context' and stages[0]['state'] == 'queued'
    assert stages[0]['payload']['capability_id'] == env['capability_id']
    assert stages[0]['payload']['retention_days'] == 1
    assert stages[0]['payload']['internal_purpose'] == 'video_prompt_plan'
    for _ in range(3):
        assert planning._advance(env['id']) is False
        assert financials() == first


@pytest.mark.parametrize('terminal', ['failed', 'expired', 'uncertain'])
def test_unusable_planner_preparation_blocks_actionably_without_charge_or_replacement(dependency, terminal):
    env = dependency; before = financials(); planning._advance(env['id'])
    preparation = preparations()[0]
    with db.transaction() as conn:
        if terminal == 'uncertain':
            conn.execute("UPDATE model_preparations SET state='preparing',started_at=now(),activation_token=%s,activation_intent=%s WHERE id=%s",
                         ('e' * 64, db.jsonb({'synthetic': True}), preparation['id']))
            conn.execute("UPDATE model_preparations SET state='uncertain',error=%s WHERE id=%s",
                         (db.jsonb({'code': 'private_detail', 'message': SECRET}), preparation['id']))
        else:
            conn.execute('UPDATE model_preparations SET state=%s,finished_at=now(),error=%s WHERE id=%s',
                         (terminal, db.jsonb({'code': 'private_detail', 'message': SECRET}), preparation['id']))
    planning._advance(env['id'])
    visible = status(env, env['id'])
    assert visible['state'] == 'blocked'
    assert visible['error']['code'] == 'video_plan_planner_unavailable'
    assert any(word in visible['error']['message'].lower() for word in ('planner', 'planning', 'model'))
    assert SECRET not in str(visible)
    assert len(preparations()) == 1 and financials() == before
    assert planning._advance(env['id']) is False
    assert len(preparations()) == 1 and financials() == before


@pytest.mark.parametrize('boundary', ['quote', 'admission'])
def test_readiness_race_defers_without_partial_quote_hold_or_duplicate_forward(dependency, boundary):
    env = dependency; before = financials()
    env['state'].available = env['state'].live = True
    env['state'].fail_live_on = 1 if boundary == 'quote' else 2
    planning.step()
    assert financials() == before
    assert len(preparations()) == 1
    assert status(env, env['id'])['state'] in {'queued', 'resolving'}
    env['state'].fail_live_on = None
    ready_dependency(env); planning._advance(env['id'])
    after = financials()
    assert after['jobs'] == before['jobs'] + 1 and after['quotes'] == before['quotes'] + 1
    assert after['wallet']['held_credits'] == 20
    assert len(preparations()) == 1
    planning._advance(env['id']); assert financials() == after


def test_typed_planner_credit_rejection_is_actionable_and_never_leaks_internal_detail(dependency, monkeypatch):
    env = dependency; before = financials()
    env['state'].available = env['state'].live = True
    def denied(*_args, **_kwargs):
        raise HTTPException(status_code=402, detail={
            'code': 'insufficient_credits', 'message': SECRET,
            'details': {'authorization': 'Bearer ' + SECRET}})
    monkeypatch.setattr(jobs, 'admit', denied)
    planning.step()
    visible = status(env, env['id'])
    assert visible['state'] == 'blocked'
    assert visible['error']['code'] != 'video_plan_coordinator_failed'
    assert 'credit' in visible['error']['message'].lower()
    assert SECRET not in str(visible) and 'Bearer' not in str(visible)
    assert financials() == before


def test_original_preparation_acceptance_remains_same_key_under_repeated_scheduler_calls(dependency, monkeypatch):
    env = dependency; original = prep.accept; calls = []
    def observed(conn, workspace, user, body, key):
        calls.append((workspace['id'], user['user_id'], deepcopy(body), key))
        return original(conn, workspace, user, body, key)
    monkeypatch.setattr(prep, 'accept', observed)
    planning._advance(env['id'])
    for _ in range(4):planning._advance(env['id'])
    assert len(calls) == 1
    assert calls[0][:3] == ('workspaceA', 'owner', {'capability_id': env['capability_id']})
    assert calls[0][3] == 'video-plan:' + env['id'] + ':planner:context'
    assert len(preparations()) == 1


def test_ready_receipt_with_persistently_cold_catalog_stops_after_bounded_health_grace(dependency, monkeypatch):
    env = dependency; before = financials(); planning._advance(env['id'])
    ready_dependency(env); env['state'].available = False
    planning._advance(env['id'])
    visible = status(env, env['id'])
    assert visible['state'] in {'queued', 'resolving'}
    assert visible['error'] is None
    original_now = planning.now
    monkeypatch.setattr(planning, 'now', lambda: original_now() + timedelta(seconds=16))
    planning._advance(env['id'])
    visible = status(env, env['id'])
    assert visible['state'] == 'blocked'
    assert visible['error']['code'] == 'video_plan_planner_unavailable'
    assert len(preparations()) == 1 and financials() == before


@pytest.mark.parametrize('code', ['model_preparation_pending', 'model_preparation_overloaded'])
def test_loader_contention_waits_without_generating_or_exposing_private_error(dependency, monkeypatch, code):
    env = dependency; before = financials(); keys = []
    def busy(_conn, _workspace, _user, _body, key):
        keys.append(key)
        raise HTTPException(status_code=409 if code.endswith('pending') else 429,
                            detail={'code': code, 'message': SECRET})
    monkeypatch.setattr(prep, 'accept', busy)
    for _ in range(3):
        planning._advance(env['id'])
        visible = status(env, env['id'])
        assert visible['state'] in {'queued', 'resolving'} and visible['error'] is None
        assert SECRET not in str(visible)
        assert preparations() == [] and financials() == before
    assert len(set(keys)) == 1 and keys[0] == 'video-plan:' + env['id'] + ':planner:context'
