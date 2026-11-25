"""Actual upload API, decoder and PostgreSQL policy-order proofs; zero jobs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import threading
import time

import pytest

from tests.verification.workspace_documents.fixtures import original


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def financial(h):
    with h.db.transaction() as conn:
        rows = {name: conn.execute('SELECT * FROM ' + name + ' ORDER BY id').fetchall()
                for name in ['credit_lots', 'journals', 'postings']}
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n'] == 0
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def reserve(h, multipart=False):
    value = original('b')
    return h.client.post('/v1/assets/uploads', json={'project_id': h.project,
        'filename': value['filename'], 'mime_type': 'text/plain',
        'size_bytes': value['size_bytes'], 'sha256': value['sha256'], 'multipart': multipart})


def step_up(h):
    response = h.client.post('/v1/auth/step-up')
    assert response.status_code == 200, response.text


def settings(h, days):
    return h.client.patch('/v1/workspaces/sections_alpha/settings', json={'retention_days': days})


def write_bytes(h, reserved, multipart):
    ident = reserved['asset']['id']
    if multipart:
        signed = h.client.post('/v1/assets/' + ident + '/parts/1/url')
        assert signed.status_code == 200, signed.text
        link = signed.json()
        assert reserved['multipart']['total_parts'] == 1
        response = h.client.put(link['url'], content=original('b')['bytes'], headers=link['headers'])
    else:
        response = h.client.put(reserved['upload_url'], content=original('b')['bytes'], headers=reserved['headers'])
    assert response.status_code == 200, response.text


@pytest.mark.parametrize('multipart', [False, True], ids=['ordinary', 'multipart'])
@pytest.mark.parametrize('override,days', [(None, 30), (1, 1), (180, 30)])
def test_new_public_upload_uses_workspace_cap_without_extending_plan(studio, multipart, override, days):
    h = studio
    before = financial(h)
    with h.db.transaction() as conn:
        conn.execute("UPDATE workspaces SET retention_days=%s WHERE id='sections_alpha'", (override,))
    started = datetime.now(timezone.utc)
    response = reserve(h, multipart)
    finished = datetime.now(timezone.utc)
    assert response.status_code == 201, response.text
    value = response.json()
    deadline = instant(value['asset']['expires_at'])
    assert started + timedelta(days=days) <= deadline <= finished + timedelta(days=days)
    # The response's other expiry is an upload/session deadline, not retention.
    assert instant(value['expires_at']) <= finished + timedelta(hours=24, seconds=1)
    assert financial(h) == before


def test_real_step_up_and_settings_cap_both_new_upload_transports(studio):
    h = studio
    before = financial(h)
    assert settings(h, 1).status_code == 403
    step_up(h)
    changed = settings(h, 1)
    assert changed.status_code == 200 and changed.json()['retention_days'] == 1
    for multipart in [False, True]:
        start = datetime.now(timezone.utc)
        response = reserve(h, multipart)
        assert response.status_code == 201, response.text
        assert start + timedelta(days=1) <= instant(response.json()['asset']['expires_at']) <= datetime.now(timezone.utc) + timedelta(days=1)
    assert financial(h) == before


@pytest.mark.parametrize('multipart', [False, True], ids=['ordinary', 'multipart'])
def test_real_decoder_completion_replay_and_relaxation_never_extend_tightened_expiry(studio, offline_decoder_custody, multipart):
    h = studio
    before, invocations = financial(h), len(offline_decoder_custody)
    step_up(h)
    response = reserve(h, multipart)
    assert response.status_code == 201, response.text
    reserved = response.json()
    ident, original_expiry = reserved['asset']['id'], instant(reserved['asset']['expires_at'])
    changed = settings(h, 1)
    assert changed.status_code == 200, changed.text
    with h.db.transaction() as conn:
        accepted_expiry = conn.execute('SELECT expires_at FROM assets WHERE id=%s', (ident,)).fetchone()['expires_at']
    assert accepted_expiry < original_expiry
    write_bytes(h, reserved, multipart)
    completed = h.client.post('/v1/assets/' + ident + '/complete')
    assert completed.status_code == 200, completed.text
    assert completed.json()['state'] == 'ready'
    assert instant(completed.json()['expires_at']) == accepted_expiry
    assert len(offline_decoder_custody) == invocations + 1
    relaxed = settings(h, 30)
    assert relaxed.status_code == 200, relaxed.text
    replay = h.client.post('/v1/assets/' + ident + '/complete')
    assert replay.status_code == 200 and replay.json()['state'] == 'ready'
    assert instant(replay.json()['expires_at']) == accepted_expiry
    assert len(offline_decoder_custody) == invocations + 1
    link = h.client.get('/v1/assets/' + ident + '/download')
    assert link.status_code == 200, link.text
    assert h.client.get(link.json()['url']).content == original('b')['bytes']
    assert financial(h) == before


def observe_connection(conn, state, name):
    conn.execute("SET LOCAL lock_timeout='5s'")
    conn.execute("SELECT set_config('application_name',%s,true)", ('upload-retention-' + name,))
    row = conn.execute('SELECT pg_backend_pid() pid, transaction_timestamp() started').fetchone()
    state.update(pid=row['pid'], transaction_started=row['started'])
    state['started'].set()


def wait_lock(h, state):
    assert state['started'].wait(5), 'The exact owned request did not reach its connection'
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with h.db.transaction() as conn:
            row = conn.execute('SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s', (state['pid'],)).fetchone()
        if row and row['wait_event_type'] == 'Lock':
            return
        time.sleep(.02)
    raise AssertionError('The real request was not observed waiting for its workspace row lock')


@pytest.mark.parametrize('order', ['settings-first', 'reservation-first'])
def test_both_actual_workspace_lock_orders_preserve_shorter_policy(studio, monkeypatch, order):
    h = studio
    from services.api import assets, identity, teams
    before = financial(h)
    step_up(h)
    held, release = threading.Event(), threading.Event()
    state = {'started': threading.Event()}
    real_reserve, real_audit, real_admin, real_scoped = assets.reserve_upload, teams.audit, teams.admin, identity.scoped
    if order == 'settings-first':
        def audit(conn, *args, **kwargs):
            value = real_audit(conn, *args, **kwargs)
            if len(args) >= 3 and args[2] == 'workspace.settings_changed':
                held.set()
                assert release.wait(8), 'Bounded real settings transaction release expired'
            return value
        def scoped(conn, request, *args, **kwargs):
            if kwargs.get('write') and request.url.path == '/v1/assets/uploads':
                observe_connection(conn, state, 'ordinary-waiter')
            return real_scoped(conn, request, *args, **kwargs)
        monkeypatch.setattr(teams, 'audit', audit)
        monkeypatch.setattr(identity, 'scoped', scoped)
    else:
        def held_reserve(*args, **kwargs):
            value = real_reserve(*args, **kwargs)
            held.set()
            assert release.wait(8), 'Bounded real reservation transaction release expired'
            return value
        def admin(conn, request, *args, **kwargs):
            observe_connection(conn, state, 'settings-waiter')
            return real_admin(conn, request, *args, **kwargs)
        monkeypatch.setattr(assets, 'reserve_upload', held_reserve)
        monkeypatch.setattr(teams, 'admin', admin)
    pool = ThreadPoolExecutor(max_workers=2)
    futures = []
    try:
        if order == 'settings-first':
            futures.append(pool.submit(settings, h, 1))
            assert held.wait(5)
            futures.append(pool.submit(reserve, h, False))
        else:
            futures.append(pool.submit(reserve, h, True))
            assert held.wait(5)
            futures.append(pool.submit(settings, h, 1))
        wait_lock(h, state)
        release.set()
        responses = [future.result(timeout=12) for future in futures]
    finally:
        release.set()
        pool.shutdown(wait=True, cancel_futures=True)
    settings_response = responses[0 if order == 'settings-first' else 1]
    upload_response = responses[1 if order == 'settings-first' else 0]
    assert settings_response.status_code == 200, settings_response.text
    assert upload_response.status_code == 201, upload_response.text
    value = upload_response.json()['asset']
    with h.db.transaction() as conn:
        expiry = conn.execute('SELECT expires_at FROM assets WHERE id=%s', (value['id'],)).fetchone()['expires_at']
    if order == 'settings-first':
        assert expiry == instant(value['expires_at'])
        assert expiry < datetime.now(timezone.utc) + timedelta(days=1, seconds=1)
    else:
        assert expiry == state['transaction_started'] + timedelta(days=1)
        assert expiry < instant(value['expires_at'])
    assert financial(h) == before
