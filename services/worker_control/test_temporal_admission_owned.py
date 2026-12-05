"""Owned-PG admission/relay transactions with explicit CPU-only boundaries.

The imported guard refuses the main/default database before collection. Only the
catalog/quote authority and scanner decision are injected; admission, journal and
capacity transactions, local claim exclusion and relay SQL remain real. These
fixtures do not attest a release, contact Temporal, run a model, touch CUDA, or
qualify production moderation. Root supplies/runs its disposable PostgreSQL.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from types import SimpleNamespace

from fastapi import HTTPException
import pytest
from temporalio.exceptions import WorkflowAlreadyStartedError

from services.api.test_maya_publication_owned import environment
from services.api import billing, capacity, db, jobs, native_temporal as routing, safety, worker
from services.workers import text_registry
from services.worker_control import temporal_worker as temporal


@pytest.fixture
def studio(environment, monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')
    monkeypatch.setenv(routing.ENABLED_ENV, '1')
    monkeypatch.setenv(routing.PROFILES_ENV, json.dumps([routing.TEXT_PROFILE]))
    monkeypatch.setattr(text_registry, 'status', lambda: {})
    cap = text_registry.capability(30)
    cap.update(available=True, readiness='dev_ready', checkpoint_digest='a' * 64,
               runtime_image_digest='sha256:' + 'b' * 64, tokenizer_digest='c' * 64,
               template_digest='d' * 64, upstream_revision='c202236235762e1c871ad0ccb60c8ee5ba337b9a')
    state = SimpleNamespace(environment=environment, cap=cap)
    def validate(conn, workspace, body, *, with_routing=False, **kwargs):
        selected = deepcopy(state.cap)
        return (selected, {'fixture': 'owned-admission-only'}) if with_routing else selected
    monkeypatch.setattr(jobs, 'validate_quote', validate)
    monkeypatch.setattr(safety, 'check_input', lambda *_a, **_kw:
                        safety.Decision('allow', 'allowed', 'policy-v1', 'scanner-v1', True))
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('temporal-project','workspaceA','Owned temporal admission fixture')")
        billing.grant(conn, 'workspaceA', 'allowance', 1000, 'owned-temporal-synthetic-funding')
    state.body = {'project_id': 'temporal-project', 'capability_id': cap['id'],
                  'input': {'prompt': 'A short owned admission control.', 'asset_ids': []},
                  'parameters': {'max_output_tokens': 32}}
    def make_quote():
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {'user_id': 'owner'}, deepcopy(state.body))
    def admit(quote, key=None):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn, workspace, {'user_id': 'owner'}, quote['id'], key or 'owned-' + quote['id'])
    state.quote, state.admit = make_quote, admit
    return state


def facts():
    with db.transaction() as conn:
        return {
            'jobs': conn.execute('SELECT id FROM jobs ORDER BY id').fetchall(),
            'outbox': conn.execute('SELECT job_id,workflow_id,dispatched_at FROM outbox ORDER BY job_id').fetchall(),
            'lots': conn.execute('SELECT id,available,held FROM credit_lots ORDER BY id').fetchall(),
            'journals': conn.execute('SELECT id,operation_id FROM journals ORDER BY id').fetchall(),
            'reservations': conn.execute('SELECT * FROM reservations ORDER BY job_id,lot_id').fetchall(),
            'capacity': conn.execute('SELECT job_id FROM job_capacity ORDER BY job_id').fetchall(),
        }


def outbox(job_id):
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM outbox WHERE job_id=%s', (job_id,)).fetchone()


def test_owned_atomic_native_outbox_precedes_ack_and_blocks_ordinary_claim(studio):
    quote = studio.quote()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            job = jobs.admit(conn, workspace, {'user_id': 'owner'}, quote['id'], 'owned-atomic-admission')
            pending = conn.execute('SELECT * FROM outbox WHERE job_id=%s', (job['id'],)).fetchone()
            assert pending['workflow_id'] == 'tulshe-' + job['id'] and pending['dispatched_at'] is None
            assert pool.submit(worker.claim, 'interactive').result(timeout=5) is None
    assert worker.claim('interactive') is None
    assert outbox(job['id'])['attempts'] == 0
    accepted = worker.claim('interactive', job['id'])
    assert accepted['id'] == job['id'] and accepted['_lease_token']
    assert worker.claim('interactive', job['id']) is None


def test_owned_default_off_keeps_native_local_claim_behavior(studio, monkeypatch):
    monkeypatch.delenv(routing.ENABLED_ENV, raising=False)
    monkeypatch.setenv(routing.PROFILES_ENV, 'ignored inactive policy')
    job = studio.admit(studio.quote())
    assert outbox(job['id'])['workflow_id'] is None
    assert worker.claim('interactive')['id'] == job['id']


@pytest.mark.parametrize('bad', ['flag', 'list', 'unknown-profile'])
def test_owned_invalid_config_creates_no_job_hold_outbox_or_capacity(studio, monkeypatch, bad):
    quote = studio.quote()
    before = facts()
    if bad == 'flag': monkeypatch.setenv(routing.ENABLED_ENV, 'true')
    elif bad == 'list': monkeypatch.setenv(routing.PROFILES_ENV, 'not json')
    else: monkeypatch.setenv(routing.PROFILES_ENV, '["native-vllm-text"]')
    with pytest.raises(HTTPException) as error: studio.admit(quote)
    assert error.value.status_code == 503 and error.value.detail['code'] == 'native_temporal_unavailable'
    assert facts() == before


@pytest.mark.parametrize('change', ['withdraw', 'enable', 'queue'])
def test_owned_changed_policy_after_capacity_wait_has_no_hold(studio, monkeypatch, change):
    if change == 'enable': monkeypatch.setenv(routing.ENABLED_ENV, '0')
    quote = studio.quote()
    before = facts()
    original = capacity.check
    def check(conn, payload):
        resource, policy = original(conn, payload)
        if change == 'withdraw': monkeypatch.setenv(routing.ENABLED_ENV, '0')
        elif change == 'enable': monkeypatch.setenv(routing.ENABLED_ENV, '1')
        else: resource = {**resource, 'task_queue': 'provider'}
        return resource, policy
    monkeypatch.setattr(capacity, 'check', check)
    with pytest.raises(HTTPException) as error: studio.admit(quote)
    assert error.value.status_code == 503
    assert facts() == before


def test_owned_same_key_concurrency_and_recovery_ignore_withdrawn_new_admission_config(studio, monkeypatch):
    quote = studio.quote()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: studio.admit(quote, 'owned-race'), range(2)))
    assert results[0]['id'] == results[1]['id']
    before = facts()
    assert len(before['jobs']) == 1 and len(before['outbox']) == 1
    monkeypatch.setenv(routing.ENABLED_ENV, 'invalid')
    monkeypatch.setenv(routing.PROFILES_ENV, 'withdrawn')
    assert studio.admit(quote, 'owned-race')['id'] == results[0]['id']
    assert facts() == before


@pytest.mark.asyncio
async def test_owned_selective_relay_skips_local_job_then_preserves_uncertain_workflow_id(studio, monkeypatch):
    # Both jobs use the same current quote authority. The first was admitted
    # while the new dispatch flag was off and must remain a local job.
    monkeypatch.setenv(routing.ENABLED_ENV, '0')
    local = studio.admit(studio.quote())
    monkeypatch.setenv(routing.ENABLED_ENV, '1')
    native = studio.admit(studio.quote())
    calls = []
    class Client:
        async def start_workflow(self, _run, **options):
            calls.append(options)
            marker = outbox(native['id'])
            assert marker['workflow_id'] == options['id'] and marker['dispatched_at'] is None
            if len(calls) == 1: raise ConnectionError('Injected lost start acknowledgement')
            raise WorkflowAlreadyStartedError(options['id'], 'TulsheJob')
    with pytest.raises(ConnectionError): await temporal.relay_once(Client(), preassigned_only=True)
    assert outbox(native['id'])['dispatched_at'] is None
    assert outbox(local['id'])['workflow_id'] is None
    monkeypatch.setenv(routing.ENABLED_ENV, '0')
    monkeypatch.setenv(routing.PROFILES_ENV, 'withdrawn')
    assert await temporal.relay_once(Client(), preassigned_only=True)
    assert not await temporal.relay_once(Client(), preassigned_only=True)
    assert calls[0] == calls[1] and calls[0]['id'] == 'tulshe-' + native['id']
    assert calls[0]['args'] == [native['id'], 600, True]
    assert outbox(native['id'])['dispatched_at'] is not None
    assert outbox(local['id'])['workflow_id'] is None and outbox(local['id'])['dispatched_at'] is None
    assert worker.claim('interactive')['id'] == local['id']


@pytest.mark.asyncio
async def test_owned_preassigned_relay_refuses_foreign_workflow_marker(studio):
    job = studio.admit(studio.quote())
    with db.transaction() as conn:
        conn.execute('UPDATE outbox SET workflow_id=%s WHERE job_id=%s', ('foreign-control-workflow', job['id']))
    class Client:
        async def start_workflow(self, *_args, **_kwargs): pytest.fail('Foreign workflow marker was stolen')
    assert not await temporal.relay_once(Client(), preassigned_only=True)
    assert outbox(job['id'])['workflow_id'] == 'foreign-control-workflow'


def test_owned_native720_admission_binds_long_media_without_admitting_crop_variant(studio, monkeypatch):
    from services.workers.media.native import video_hd
    monkeypatch.setenv(routing.PROFILES_ENV, json.dumps([routing.VIDEO_PROFILE]))
    cap = video_hd.capabilities('creator', 30, health={}, include_disabled=True)[0]
    cap.update(available=True, readiness='dev_ready', runtime_image_digest='sha256:' + 'e' * 64)
    studio.cap = cap
    studio.body['capability_id'] = cap['id']
    studio.body['parameters'] = video_hd.settings(studio.body['input']['prompt'])
    job = studio.admit(studio.quote())
    marker = outbox(job['id'])
    assert marker['task_queue'] == 'long-media' and marker['workflow_id'] == 'tulshe-' + job['id']
    assert worker.claim('long-media') is None
    assert worker.claim('long-media', job['id'])['id'] == job['id']


@pytest.mark.asyncio
@pytest.mark.parametrize('legacy', ['unsupported', 'malformed', 'wrong-queue'])
async def test_owned_selective_relay_skips_unsupported_legacy_marker_before_qualified(studio, monkeypatch, legacy):
    monkeypatch.setenv(routing.ENABLED_ENV, '0')
    older = studio.admit(studio.quote())
    monkeypatch.setenv(routing.ENABLED_ENV, '1')
    later = studio.admit(studio.quote())
    with db.transaction() as conn:
        conn.execute('UPDATE outbox SET workflow_id=%s WHERE job_id=%s', ('tulshe-' + older['id'], older['id']))
        if legacy == 'unsupported':
            conn.execute("UPDATE jobs SET payload=jsonb_set(payload,'{parameters}',%s) WHERE id=%s", (db.jsonb({'tool_preset': 'unqualified-legacy-mode'}), older['id']))
        elif legacy == 'malformed':
            conn.execute('UPDATE jobs SET payload=%s WHERE id=%s', (db.jsonb('malformed legacy payload'), older['id']))
        else:
            conn.execute("UPDATE outbox SET task_queue='provider' WHERE job_id=%s", (older['id'],))
    monkeypatch.setenv(routing.ENABLED_ENV, '0')
    monkeypatch.setenv(routing.PROFILES_ENV, 'withdrawn')
    calls = []
    class Client:
        async def start_workflow(self, _run, **options): calls.append(options)
    assert await temporal.relay_once(Client(), preassigned_only=True)
    assert not await temporal.relay_once(Client(), preassigned_only=True)
    assert len(calls) == 1 and calls[0]['id'] == 'tulshe-' + later['id']
    assert outbox(older['id'])['dispatched_at'] is None
    assert outbox(older['id'])['workflow_id'] == 'tulshe-' + older['id']
