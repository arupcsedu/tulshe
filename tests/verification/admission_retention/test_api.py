"""Real scoped API/PG retention races; ordinary queued text, never inference."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import hashlib
import json
import threading
import time

import pytest

# Ordinary CPU text does not need two synthetic native-engine parameter lanes.
pytestmark = pytest.mark.parametrize('studio', ['vllm'], indirect=True)


def quote(h):
    response = h.client.post('/v1/quotes', json={'project_id': h.project,
        'capability_id': 'text-standard', 'input': {'prompt': 'Original retention admission fixture.'},
        'parameters': {}})
    assert response.status_code == 201, response.text
    value = response.json()
    assert value['route'] == 'fixture-vllm' and value['max_credits'] == 20
    return value


def admit(h, q, key='retention-stable-key'):
    return h.client.post('/v1/jobs', json={'quote_id': q['id']}, headers={'Idempotency-Key': key})


def step_up(h):
    response = h.client.post('/v1/auth/step-up')
    assert response.status_code == 200, response.text


def settings(h, days):
    return h.client.patch('/v1/workspaces/registered_alpha/settings', json={'retention_days': days})


def saved_quote(h, q):
    with h.db.transaction() as conn:
        return conn.execute('SELECT payload,expires_at FROM quotes WHERE id=%s', (q['id'],)).fetchone()


def snapshot(h):
    tables = ('jobs', 'job_events', 'outbox', 'job_capacity', 'inference_attempts',
              'credit_lots', 'reservations', 'journals', 'postings')
    with h.db.transaction() as conn:
        rows = {table: conn.execute('SELECT to_jsonb(t) row FROM ' + table +
            ' t ORDER BY to_jsonb(t)::text').fetchall() for table in tables}
        held = conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
    return {'sha256': hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest(),
            'counts': {name: len(value) for name, value in rows.items()}, 'held': held}


def assert_no_inference(h):
    assert not h.calls['engine'] and not h.calls['tokenizer'] and not h.calls['forbidden']
    with h.db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n'] == 0


def cancel_once(h, ident):
    first = h.client.post('/v1/jobs/' + ident + '/cancel')
    assert first.status_code == 200, first.text
    value = first.json()
    assert value['state'] == 'cancelled' and value['charged_credits'] == 0 and value['released_credits'] == 20
    before = snapshot(h)
    assert h.client.post('/v1/jobs/' + ident + '/cancel').status_code == 200
    assert snapshot(h) == before and before['held'] == 0
    assert before['counts']['jobs'] == before['counts']['outbox'] == before['counts']['job_capacity'] == 1
    with h.db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n'] == 1
    assert_no_inference(h)


def test_public_tightening_rejects_old_quote_without_any_admission_effect_and_fresh_quote_works(studio):
    h = studio
    old = quote(h)
    assert old['retention_days'] == 30
    original = saved_quote(h, old)
    step_up(h)
    changed = settings(h, 1)
    assert changed.status_code == 200 and changed.json()['retention_days'] == 1
    before = snapshot(h)
    response = admit(h, old)
    assert response.status_code == 409 and response.json()['error']['code'] == 'stale_quote', response.text
    assert snapshot(h) == before and before['held'] == 0
    assert saved_quote(h, old) == original
    fresh = quote(h)
    assert fresh['retention_days'] == 1 and fresh['id'] != old['id']
    accepted = admit(h, fresh)
    assert accepted.status_code == 202, accepted.text
    with h.db.transaction() as conn:
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s', (accepted.json()['id'],)).fetchone()['payload'] == fresh
    assert saved_quote(h, old) == original
    cancel_once(h, accepted.json()['id'])


def test_stricter_quote_survives_real_policy_relaxation_without_mutation(studio):
    h = studio
    step_up(h)
    assert settings(h, 1).status_code == 200
    q = quote(h)
    original = saved_quote(h, q)
    assert q['retention_days'] == 1
    assert settings(h, 30).status_code == 200
    accepted = admit(h, q)
    assert accepted.status_code == 202, accepted.text
    with h.db.transaction() as conn:
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s', (accepted.json()['id'],)).fetchone()['payload'] == q
    assert saved_quote(h, q) == original
    cancel_once(h, accepted.json()['id'])


@pytest.mark.parametrize('workspace_days', [None, 30, 180], ids=['default', 'equal', 'owned-wider-metadata'])
def test_current_plan_cap_and_equal_terms_remain_eligible(studio, workspace_days):
    h = studio
    # Wider-than-plan policy is a controlled persisted-metadata boundary;
    # the public settings endpoint correctly refuses saving it.
    with h.db.transaction() as conn:
        conn.execute("UPDATE workspaces SET retention_days=%s WHERE id='registered_alpha'", (workspace_days,))
    q = quote(h)
    assert q['retention_days'] == 30
    accepted = admit(h, q)
    assert accepted.status_code == 202, accepted.text
    cancel_once(h, accepted.json()['id'])


def test_original_key_recovers_before_retention_and_expiry_checks_but_conflict_stays_conflict(studio, monkeypatch):
    from services.api import jobs
    h = studio
    q = quote(h)
    original = saved_quote(h, q)
    accepted = admit(h, q)
    assert accepted.status_code == 202, accepted.text
    ident = accepted.json()['id']
    step_up(h)
    assert settings(h, 1).status_code == 200
    other = quote(h)
    before = snapshot(h)
    replay = admit(h, q)
    assert replay.status_code == 202 and replay.json()['id'] == ident
    with monkeypatch.context() as clock:
        clock.setattr(jobs, 'now', lambda: datetime.fromisoformat(q['expires_at']) + timedelta(seconds=1))
        replay = admit(h, q)
        assert replay.status_code == 202 and replay.json()['id'] == ident
        conflict = admit(h, other)
        assert conflict.status_code == 409 and conflict.json()['error']['code'] == 'idempotency_conflict'
        expired = admit(h, q, 'different-new-key')
        assert expired.status_code == 409 and expired.json()['error']['code'] == 'stale_quote'
    assert snapshot(h) == before and saved_quote(h, q) == original
    cancel_once(h, ident)


def observe(conn, state):
    conn.execute("SET LOCAL lock_timeout='5s'")
    state['pid'] = conn.execute('SELECT pg_backend_pid() pid').fetchone()['pid']
    state['started'].set()


def wait_lock(h, state):
    assert state['started'].wait(5)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with h.db.transaction() as conn:
            row = conn.execute('SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s', (state['pid'],)).fetchone()
        if row and row['wait_event_type'] == 'Lock':
            return
        time.sleep(.02)
    raise AssertionError('The exact owned request did not wait on its workspace lock')


@pytest.mark.parametrize('order', ['settings-first', 'admission-first'])
def test_actual_workspace_lock_orders_serialize_policy_with_first_admission(studio, monkeypatch, order):
    from services.api import identity, jobs, teams
    h = studio
    q = quote(h)
    original = saved_quote(h, q)
    step_up(h)
    before = snapshot(h)
    held, release = threading.Event(), threading.Event()
    state = {'started': threading.Event()}
    real_scoped, real_admin = identity.scoped, teams.admin
    real_settings_audit, real_admit_audit = teams.audit, jobs.audit
    if order == 'settings-first':
        def settings_audit(conn, *args, **kwargs):
            result = real_settings_audit(conn, *args, **kwargs)
            if len(args) >= 3 and args[2] == 'workspace.settings_changed':
                held.set()
                assert release.wait(8)
            return result
        def scoped(conn, request, *args, **kwargs):
            if kwargs.get('write') and request.url.path == '/v1/jobs':
                observe(conn, state)
            return real_scoped(conn, request, *args, **kwargs)
        monkeypatch.setattr(teams, 'audit', settings_audit)
        monkeypatch.setattr(identity, 'scoped', scoped)
    else:
        def admitted_audit(conn, *args, **kwargs):
            result = real_admit_audit(conn, *args, **kwargs)
            if len(args) >= 3 and args[2] == 'job.admitted':
                held.set()
                assert release.wait(8)
            return result
        def admin(conn, request, *args, **kwargs):
            observe(conn, state)
            return real_admin(conn, request, *args, **kwargs)
        monkeypatch.setattr(jobs, 'audit', admitted_audit)
        monkeypatch.setattr(teams, 'admin', admin)
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        first = pool.submit(settings, h, 1) if order == 'settings-first' else pool.submit(admit, h, q)
        assert held.wait(5)
        second = pool.submit(admit, h, q) if order == 'settings-first' else pool.submit(settings, h, 1)
        wait_lock(h, state)
        release.set()
        results = [first.result(timeout=12), second.result(timeout=12)]
    finally:
        release.set()
        pool.shutdown(wait=True, cancel_futures=True)
    changed, submitted = results if order == 'settings-first' else results[::-1]
    assert changed.status_code == 200, changed.text
    assert saved_quote(h, q) == original
    if order == 'settings-first':
        assert submitted.status_code == 409 and submitted.json()['error']['code'] == 'stale_quote'
        assert snapshot(h) == before
    else:
        assert submitted.status_code == 202, submitted.text
        ident = submitted.json()['id']
        with h.db.transaction() as conn:
            assert conn.execute('SELECT payload FROM jobs WHERE id=%s', (ident,)).fetchone()['payload'] == q
        replay = admit(h, q)
        assert replay.status_code == 202 and replay.json()['id'] == ident
        cancel_once(h, ident)
    assert_no_inference(h)
