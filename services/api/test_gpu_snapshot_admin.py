"""Durable GPU observations use staff authority, PostgreSQL and CPU fakes only."""
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from . import admin, db
from .test_admin import browser
from .test_operations import environment
from services.workers import gpu_snapshot


def value(tmp_path):
    return gpu_snapshot.collect_snapshot(data_root=tmp_path,
        controller=SimpleNamespace(STATE=tmp_path/'two-a100'),
        observed_at=datetime(2026, 11, 24, tzinfo=timezone.utc))


def queue(browser, key='gpu-snapshot', parameters=None):
    return browser['client'].post('/v1/admin/actions', json={'kind': 'operations.gpu_snapshot',
        'parameters': parameters or {}}, headers={**browser['headers']('operator'), 'Idempotency-Key': key})


def test_snapshot_action_has_no_parameters_and_replays_one_durable_identity(browser):
    assert queue(browser, parameters={'device': 0}).status_code == 422
    first = queue(browser); assert first.status_code == 202
    assert queue(browser).json()['id'] == first.json()['id']
    assert browser['client'].post('/v1/admin/actions', json={'kind': 'operations.gpu_snapshot'},
        headers={**browser['headers'](), 'Idempotency-Key': 'ordinary-user'}).status_code == 403


def test_worker_publishes_sanitized_snapshot_and_overview_reads_database_only(browser, monkeypatch):
    expected = value(browser['tmp']); collect = Mock(return_value=expected)
    monkeypatch.setattr(gpu_snapshot, 'collect_snapshot', collect)
    monkeypatch.setattr('ml.pretrained_registry.configured', Mock(side_effect=AssertionError('GPU observation must not open training registry')))
    response = queue(browser); assert response.status_code == 202
    assert admin.run_once() is True
    assert collect.call_count == 1
    monkeypatch.setattr(gpu_snapshot, 'collect_snapshot', Mock(side_effect=AssertionError('Overview must not inspect runtime')))
    with db.transaction() as conn:
        latest = admin.gpu_deployment_overview(conn)
        assert latest['snapshot'] == expected and latest['latest_action']['state'] == 'completed'
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0


def test_revocation_during_collection_suppresses_result_publication(browser, monkeypatch):
    expected = value(browser['tmp'])
    def collect(**kwargs):
        with db.transaction() as conn: conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
        return expected
    monkeypatch.setattr(gpu_snapshot, 'collect_snapshot', collect)
    queued = queue(browser).json()
    assert admin.run_once() is True
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM admin_actions WHERE id=%s', (queued['id'],)).fetchone()
        assert row['state'] == 'failed' and row['error_code'] == 'authorization_changed' and row['result'] is None


def test_invalid_collector_payload_is_never_persisted_or_exposed(browser, monkeypatch):
    expected = value(browser['tmp']); expected['private_token'] = 'must-not-escape'
    monkeypatch.setattr(gpu_snapshot, 'collect_snapshot', Mock(return_value=expected))
    ident = queue(browser).json()['id']; assert admin.run_once() is True
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert row['state'] == 'failed' and row['result'] is None and row['error_code'] == 'gpu_snapshot_failed'
    result = browser['client'].get('/v1/admin/actions/' + ident, headers=browser['headers']('operator'))
    assert result.status_code == 200 and 'must-not-escape' not in result.text


def test_running_read_only_snapshot_can_be_cancelled_before_publication(browser, monkeypatch):
    expected=value(browser['tmp']);ident=queue(browser).json()['id']
    def collect(**kwargs):
        response=browser['client'].post('/v1/admin/actions/'+ident+'/cancel',headers=browser['headers']('operator'))
        assert response.status_code==200,response.text
        assert response.json()['cancel_requested'] is True
        return expected
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',collect)
    assert admin.run_once() is True
    with db.transaction() as conn:
        row=conn.execute('SELECT * FROM admin_actions WHERE id=%s',(ident,)).fetchone()
        assert row['state']=='cancelled' and row['result'] is None
