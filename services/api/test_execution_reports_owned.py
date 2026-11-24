"""Durable report API/aggregation checks using only an isolated PostgreSQL schema."""
from datetime import timedelta
from decimal import Decimal
import json
import time
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from . import admin, db, execution_reports as reports, retention
from .test_admin import browser
from .test_operations import environment


def queue(browser, key='report-one', parameters=None):
    return browser['client'].post('/v1/admin/actions', json={'kind': reports.KIND, 'parameters': parameters or {}},
                                  headers={**browser['headers']('operator'), 'Idempotency-Key': key})


def seed(browser, ident='one', *, state='completed', attempts=1, device=0, begin=180, end=120,
         rate='36', ordinal=1, job=None, pool='gpu-text', anomaly=False, closed=True):
    ident = 'lease_' + ident
    job = job or 'job_' + ident
    at = db.now()
    with db.transaction() as conn:
        if not conn.execute('SELECT 1 FROM jobs WHERE id=%s', (job,)).fetchone():
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('report_project','workspaceA','Synthetic') ON CONFLICT DO NOTHING")
            conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,'workspaceA','owner','report_project','{}',now()+interval '1 hour')", ('quote_' + job,))
            conn.execute("""INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits)
                VALUES(%s,'workspaceA','owner','report_project',%s,%s,'synthetic','{}',%s,'released',0)""", (job, 'quote_' + job, job, state))
            conn.execute("INSERT INTO outbox(job_id,task_queue,attempts,done) VALUES(%s,'interactive',%s,%s)", (job, attempts, state in {'completed', 'partial', 'failed', 'cancelled'}))
        values = {'id': ident, 'job_id': job, 'workspace_id': 'workspaceA', 'claim_ordinal': ordinal,
                  'lease_token_sha256': db.digest(ident), 'route': 'native-vllm', 'capability_id': 'text-standard',
                  'model_id': 'synthetic-model', 'release_id': 'synthetic-release', 'pins_sha256': 'a' * 64,
                  'task_queue': 'interactive', 'pool_id': pool, 'gpu_policy_profile': 'two-a100',
                  'physical_device': device, 'placement_status': 'known' if device is not None else 'cpu',
                  'claimed_at': at - timedelta(seconds=begin), 'last_confirmed_at': at - timedelta(seconds=begin),
                  'last_expires_at': at - timedelta(seconds=end) if not closed else at + timedelta(seconds=120),
                  'closed_at': at - timedelta(seconds=end) if closed else None,
                  'effective_end_at': at - timedelta(seconds=end) if closed else None,
                  'close_reason': state if closed and state in {'completed', 'partial', 'failed', 'cancelled'} else 'safety_hold' if closed else None,
                  'clock_anomaly': anomaly, 'rate_status': 'configured' if rate is not None and device is not None else 'not_applicable' if device is None else 'missing',
                  'rate_profile_id': 'synthetic-rates' if rate is not None and device is not None else None,
                  'rate_profile_version': '1' if rate is not None and device is not None else None,
                  'rate_profile_sha256': 'b' * 64 if rate is not None and device is not None else None,
                  'rate_currency': 'USD' if rate is not None and device is not None else None,
                  'hourly_usd': rate if device is not None else None}
        conn.execute('INSERT INTO execution_leases(' + ','.join(values) + ') VALUES(' + ','.join(['%s'] * len(values)) + ')', tuple(values.values()))
    return job


def complete(browser, key='report-one', parameters=None):
    response = queue(browser, key, parameters)
    assert response.status_code == 202, response.text
    ident = response.json()['id']
    assert admin.run_once() is True
    status = browser['client'].get('/v1/admin/actions/' + ident, headers=browser['headers']('operator'))
    assert status.json()['state'] == 'completed', status.text
    return ident


def page(browser, ident, query=''):
    return browser['client'].get('/v1/admin/actions/' + ident + '/execution-report' + query, headers=browser['headers']('operator'))


@pytest.mark.parametrize('parameters', [{'lookback_hours': True}, {'lookback_hours': 0}, {'lookback_hours': 169},
    {'lookback_hours': 1.0}, {'lookback_hours': '24'}, {'workspace_id': None}, {'pool_id': '../private'}, {'as_of': 'yesterday'}])
def test_report_strict_parameters_rejected_before_action(browser, parameters):
    assert queue(browser, parameters=parameters).status_code == 422
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n'] == 0


def test_empty_report_durable_replay_export_and_compact_action(browser, monkeypatch):
    monkeypatch.setattr('ml.pretrained_registry.configured', Mock(side_effect=AssertionError('No training registry')))
    ident = complete(browser)
    first = page(browser, ident).json()
    assert first['items'] == [] and first['summary']['native_kernel_seconds'] is None
    assert first['summary']['actual_fiat_usd'] is None and first['summary']['estimate_status'] == 'not_applicable'
    assert queue(browser).json()['id'] == ident
    exported = browser['client'].get('/v1/admin/actions/' + ident + '/execution-report/export', headers=browser['headers']('operator')).json()
    assert exported == {k: v for k, v in first.items() if k != 'next_cursor'}
    status = browser['client'].get('/v1/admin/actions/' + ident, headers=browser['headers']('operator')).json()
    assert 'items' not in status['result'] and status['result']['snapshot_id'] == first['snapshot_id']


def test_union_includes_failed_cancelled_and_distinct_completed_denominator(browser):
    job = seed(browser, 'one', attempts=2, begin=180, end=120)
    seed(browser, 'two', job=job, ordinal=2, begin=160, end=100)
    seed(browser, 'failed', state='failed', begin=170, end=110)
    seed(browser, 'cancelled', state='cancelled', device=4, begin=180, end=120)
    result = page(browser, complete(browser)).json()
    summary = result['summary']
    assert summary['lease_count'] == 4 and summary['recorded_job_count'] == 3
    assert summary['completed_job_count'] == 1 and summary['failed_job_count'] == summary['cancelled_job_count'] == 1
    assert 139 < summary['allocation_seconds'] < 141  # GPU0 union80s + GPU4 union60s.
    assert Decimal('1.39') < Decimal(summary['estimated_usd']) < Decimal('1.41')
    assert summary['estimated_usd_per_completed_job'] == summary['estimated_usd']
    assert {i['job_state'] for i in result['items']} == {'completed', 'failed', 'cancelled'}


@pytest.mark.parametrize('kind', ['missing', 'mixed', 'anomaly', 'history'])
def test_incomplete_rate_or_history_has_no_estimate(browser, kind):
    seed(browser, 'one', rate=None if kind == 'missing' else '36', anomaly=kind == 'anomaly', attempts=2 if kind == 'history' else 1)
    if kind == 'mixed':
        seed(browser, 'two', rate='72')
    summary = page(browser, complete(browser)).json()['summary']
    assert summary['estimate_status'] == 'unavailable'
    assert summary['estimated_usd'] is summary['estimated_usd_per_completed_job'] is None
    assert summary['missing_history_job_count'] == (1 if kind == 'history' else 0)


def test_paging_cohort_immutable_and_cursor_action_reader_scope_tamper_fenced(browser):
    for name in ('one', 'two', 'three'):
        seed(browser, name)
    ident = complete(browser)
    first = page(browser, ident, '?limit=1').json()
    cursor = first['next_cursor']
    seed(browser, 'later')
    second = page(browser, ident, '?limit=2&cursor=' + cursor).json()
    assert len(second['items']) == 2 and second['next_cursor'] is None
    assert first['snapshot_id'] == second['snapshot_id'] and first['summary'] == second['summary']
    assert len({i['id'] for i in first['items'] + second['items']}) == 3
    assert page(browser, ident, '?cursor=' + cursor[:-1] + ('0' if cursor[-1] != '0' else '1')).status_code == 400
    other = complete(browser, 'other-action')
    assert page(browser, other, '?cursor=' + cursor).status_code == 400
    with db.transaction() as conn:
        conn.execute("UPDATE users SET is_staff=true WHERE id='other'")
    assert browser['client'].get('/v1/admin/actions/' + ident + '/execution-report?cursor=' + cursor, headers=browser['headers']('other')).status_code == 400


def test_queued_and_running_cancellation_publish_no_snapshot(browser, monkeypatch):
    ident = queue(browser).json()['id']
    assert browser['client'].post('/v1/admin/actions/' + ident + '/cancel', headers=browser['headers']('operator')).json()['state'] == 'cancelled'
    assert admin.run_once() is False
    original = reports.capture
    ident = queue(browser, 'running-cancel').json()['id']
    def capture(p):
        value = original(p)
        assert browser['client'].post('/v1/admin/actions/' + ident + '/cancel', headers=browser['headers']('operator')).status_code == 200
        return value
    monkeypatch.setattr(reports, 'capture', capture)
    assert admin.run_once() is True
    with db.transaction() as conn:
        row = conn.execute('SELECT state,result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert row == {'state': 'cancelled', 'result': None}


@pytest.mark.parametrize('withdraw', ['role', 'session', 'stepup'])
def test_authority_withdrawal_after_capture_discards_snapshot(browser, monkeypatch, withdraw):
    original = reports.capture
    def capture(p):
        value = original(p)
        with db.transaction() as conn:
            if withdraw == 'role':
                conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
            elif withdraw == 'session':
                conn.execute("UPDATE sessions SET revoked_at=now() WHERE user_id='operator'")
            else:
                conn.execute('UPDATE session_stepups SET expires_at=now()')
        return value
    monkeypatch.setattr(reports, 'capture', capture)
    ident = queue(browser).json()['id']; assert admin.run_once() is True
    with db.transaction() as conn:
        result = conn.execute('SELECT state,error_code,result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert result == {'state': 'failed', 'error_code': 'authorization_changed', 'result': None}


@pytest.mark.parametrize('bound', ['MAX_ROWS', 'MAX_BYTES', 'MAX_ROW_BYTES'])
def test_capture_overflow_is_failure_not_partial(browser, monkeypatch, bound):
    seed(browser, 'one'); seed(browser, 'two')
    ident = queue(browser).json()['id']
    monkeypatch.setattr(reports, bound, 1)
    assert admin.run_once() is True
    with db.transaction() as conn:
        row = conn.execute('SELECT state,error_code,result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert row == {'state': 'failed', 'error_code': 'report_overflow', 'result': None}


def test_retained_budget_and_expiry_keep_tombstone_and_never_recapture(browser, monkeypatch):
    monkeypatch.setattr(reports, 'TTL_SECONDS', 1)
    monkeypatch.setattr(reports, 'MAX_RETAINED', 1)
    ident = complete(browser)
    assert queue(browser, 'second').status_code == 429
    time.sleep(1.05)
    assert page(browser, ident).status_code == 410
    with db.transaction() as conn:
        assert reports.expire(conn) == 1
        row = conn.execute('SELECT result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert 'items' not in row['result'] and row['result']['descriptor']['expired'] is True
    assert queue(browser).json()['id'] == ident and queue(browser).json()['result']['expired'] is True
    assert queue(browser, 'second').status_code == 202


def test_current_reader_fresh_stepup_and_role_required_for_every_page_export(browser):
    ident = complete(browser)
    path = '/v1/admin/actions/' + ident + '/execution-report'
    assert browser['client'].get(path, headers=browser['headers']()).status_code == 403
    with db.transaction() as conn:
        conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
    for suffix in ('', '/export'):
        assert browser['client'].get(path + suffix, headers=browser['headers']('operator')).status_code == 403


def test_rr_ro_query_snapshot_does_not_observe_concurrent_commit(browser, monkeypatch):
    seed(browser, 'one')
    original = reports.summarize
    observed = []
    def summarize(items, jobs):
        # Both queries have already run; a later producer write cannot affect snapshot bytes.
        seed(browser, 'later')
        observed.append([item['id'] for item in items])
        return original(items, jobs)
    monkeypatch.setattr(reports, 'summarize', summarize)
    result = reports.capture({})
    assert result['row_count'] == 1 and observed == [['lease_one']]


def test_invalid_capture_fields_and_secret_are_never_published(browser, monkeypatch):
    original = reports.capture
    def capture(p):
        value = original(p)
        value['summary']['private_token'] = 'must-not-escape'
        value['snapshot_id'] = db.digest({k: v for k, v in value.items() if k != 'snapshot_id'})
        return value
    monkeypatch.setattr(reports, 'capture', capture)
    ident = queue(browser).json()['id']; assert admin.run_once() is True
    with db.transaction() as conn:
        assert conn.execute('SELECT result FROM admin_actions WHERE id=%s', (ident,)).fetchone()['result'] is None
    assert 'must-not-escape' not in page(browser, ident).text


@pytest.mark.parametrize('model', ['Qwen/Qwen3.8-27B', 'HuggingFaceTB/SmolLM2-135M'])
def test_real_repository_model_id_and_cpu_interval_are_accepted(browser, model):
    job = seed(browser, 'cpu-real-model', device=None)
    # Identity is immutable after insert. Replace the fixture using a fresh source row.
    with db.transaction() as conn:
        values = conn.execute('SELECT * FROM execution_leases WHERE job_id=%s', (job,)).fetchone()
        values.update(id='lease_real_repository', lease_token_sha256='c' * 64, claim_ordinal=2, model_id=model)
        conn.execute('INSERT INTO execution_leases(' + ','.join(values) + ') VALUES(' + ','.join(['%s'] * len(values)) + ')', tuple(values.values()))
        conn.execute('UPDATE outbox SET attempts=2 WHERE job_id=%s', (job,))
    value = page(browser, complete(browser)).json()
    assert any(item['model_id'] == model and item['allocation_seconds'] == 60 for item in value['items'])
    assert value['summary']['allocation_seconds'] == 0 and value['summary']['devices'] == []


def test_query_timeout_has_bounded_failure_and_can_persist_failed_action(browser, monkeypatch):
    from contextlib import contextmanager
    original = reports.transaction
    @contextmanager
    def transaction():
        with original() as conn:
            class Proxy:
                def execute(self, query, *args, **kwargs):
                    if 'WITH selected AS' in query:
                        conn.execute('SELECT pg_sleep(0.1)')
                    return conn.execute(query, *args, **kwargs)
            yield Proxy()
    monkeypatch.setattr(reports, 'transaction', transaction)
    ident = queue(browser).json()['id']
    monkeypatch.setattr(reports, 'QUERY_TIMEOUT_MS', 10)
    assert admin.run_once() is True
    with db.transaction() as conn:
        row = conn.execute('SELECT state,error_code,result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert row == {'state': 'failed', 'error_code': 'report_query_timeout', 'result': None}


def test_rr_ro_capture_retains_same_job_state_across_concurrent_query_boundary(browser, monkeypatch):
    from contextlib import contextmanager
    seed(browser, 'one')
    original = reports.transaction
    observed = []
    @contextmanager
    def transaction():
        with original() as conn:
            class Proxy:
                def execute(self, query, *args, **kwargs):
                    result = conn.execute(query, *args, **kwargs)
                    if 'WITH selected AS' in query:
                        observed.extend([conn.execute('SHOW transaction_isolation').fetchone()['transaction_isolation'],
                                         conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']])
                        seed(browser, 'later')
                        with db.transaction() as writer:
                            writer.execute("UPDATE jobs SET state='failed' WHERE id='job_lease_one'")
                    return result
            yield Proxy()
    monkeypatch.setattr(reports, 'transaction', transaction)
    value = reports.capture({})
    assert observed == ['repeatable read', 'on']
    assert value['row_count'] == value['summary']['completed_job_count'] == 1
    assert value['items'][0]['job_state'] == 'completed' and value['summary']['failed_job_count'] == 0


def test_retention_cleanup_erases_only_expired_report_bytes(browser, monkeypatch):
    monkeypatch.setattr(reports, 'TTL_SECONDS', 1)
    ident = complete(browser)
    time.sleep(1.05)
    assert retention.cleanup()['execution_reports'] == 1
    assert retention.cleanup()['execution_reports'] == 0
    assert page(browser, ident).status_code == 410
    assert queue(browser).json()['id'] == ident


def test_publish_budget_failure_discards_fresh_snapshot(browser, monkeypatch):
    original = reports.capture
    def capture(p):
        value = original(p)
        monkeypatch.setattr(reports, 'MAX_RETAINED_BYTES', 1)
        return value
    monkeypatch.setattr(reports, 'capture', capture)
    ident = queue(browser).json()['id']; assert admin.run_once() is True
    with db.transaction() as conn:
        row = conn.execute('SELECT state,error_code,result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
        assert row == {'state': 'failed', 'error_code': 'report_budget_exceeded', 'result': None}


@pytest.mark.parametrize('suffix', ['', '/export'])
@pytest.mark.parametrize('withdraw', ['role', 'session', 'stepup'])
def test_final_reader_authority_after_delayed_snapshot_read(browser, monkeypatch, suffix, withdraw):
    ident = complete(browser)
    original = reports._read
    def read(conn, action):
        result = original(conn, action)
        with db.transaction() as writer:
            if withdraw == 'role':
                writer.execute("UPDATE users SET is_staff=false WHERE id='operator'")
            elif withdraw == 'session':
                writer.execute("UPDATE sessions SET revoked_at=now() WHERE user_id='operator'")
            else:
                writer.execute('UPDATE session_stepups SET expires_at=now()')
        return result
    monkeypatch.setattr(reports, '_read', read)
    response = browser['client'].get('/v1/admin/actions/' + ident + '/execution-report' + suffix, headers=browser['headers']('operator'))
    assert response.status_code == 403 and response.json()['detail']['code'] == 'authorization_changed'
    assert 'snapshot_id' not in response.text


def test_recent_legacy_completion_counts_missing_history_despite_old_creation(browser):
    job = seed(browser, 'legacy-completed')
    # Build an authentic legacy job with no receipt, rather than delete immutable receipts.
    with db.transaction() as conn:
        original = conn.execute('SELECT * FROM jobs WHERE id=%s', (job,)).fetchone()
        keys = ['id','workspace_id','user_id','project_id','quote_id','idempotency_key','request_hash','payload','state','charge_state','max_credits','created_at']
        values = {key: original[key] for key in keys}
        values.update(id='job_legacy_no_receipt', idempotency_key='job_legacy_no_receipt', created_at=db.now() - timedelta(days=2))
        values['payload'] = db.jsonb(values['payload'])
        conn.execute('INSERT INTO jobs(' + ','.join(values) + ') VALUES(' + ','.join(['%s'] * len(values)) + ')', tuple(values.values()))
        conn.execute("INSERT INTO outbox(job_id,task_queue,attempts,done) VALUES('job_legacy_no_receipt','interactive',1,true)")
    summary = page(browser, complete(browser)).json()['summary']
    assert summary['missing_history_job_count'] == 1 and summary['completed_job_count'] == 2
    assert summary['estimated_usd'] is None and summary['estimate_status'] == 'unavailable'


def test_capture_clock_before_last_confirmation_never_qualifies_duration(browser):
    seed(browser, 'clock-backwards', closed=False, begin=180, end=-120)
    with db.transaction() as conn:
        conn.execute("UPDATE execution_leases SET last_confirmed_at=clock_timestamp()+interval '10 seconds' WHERE id='lease_clock-backwards'")
    summary = page(browser, complete(browser)).json()['summary']
    assert summary['anomalous_lease_count'] == 1 and summary['estimated_usd'] is None


def test_open_expired_lease_clamps_to_recorded_deadline(browser):
    seed(browser, 'open-expired', closed=False, begin=180, end=120)
    result = page(browser, complete(browser)).json()
    assert result['items'][0]['allocation_seconds'] == 60
    assert result['summary']['expired_lease_count'] == result['summary']['open_lease_count'] == 1


def test_item_schema_rejects_unexpected_fields_even_with_recomputed_snapshot_digest(browser):
    seed(browser, 'one')
    value = reports.capture({})
    value['items'][0]['raw_token'] = 'must-not-escape'
    value['snapshot_id'] = db.digest({k: v for k, v in value.items() if k != 'snapshot_id'})
    with pytest.raises(ValueError):
        reports.validate_snapshot(value)



def test_missing_outbox_is_unknown_history_never_known_zero_occupancy(browser):
    job = seed(browser, 'missing-outbox')
    # A damaged/legacy cohort has no dispatcher receipt; do not invent attempts=0.
    with db.transaction() as conn:
        conn.execute('DELETE FROM outbox WHERE job_id=%s', (job,))
    summary = page(browser, complete(browser)).json()['summary']
    assert summary['missing_history_job_count'] == 1
    assert summary['never_dispatched_job_count'] == 0
    assert summary['estimate_status'] == 'unavailable' and summary['estimated_usd'] is None
