"""Actual PostgreSQL rollback and single-refund checks at publication boundaries."""
from copy import deepcopy
from uuid import uuid4
import threading
import time

import pytest

from .fixtures import CORPUS


@pytest.mark.parametrize('boundary', ['producer', 'after_safety', 'after_result_write',
                                     'remove_layout_after_result_write', 'producer_strip_layout'])
def test_invalid_layout_at_each_publication_boundary_releases_once_without_result(publication, monkeypatch, boundary):
    h = publication
    from services.api import jobs, safety, worker
    from services.research import engine
    if boundary in {'producer', 'producer_strip_layout'}:
        def corrupt(*args, **kwargs):
            h.capture['producer_calls'] += 1
            result = h.original(*args, **kwargs, corpus=deepcopy(CORPUS))
            if boundary == 'producer_strip_layout':
                del result['layout_version']
                del result['sections']
            else:
                result['sections'][0]['claim_ids'] = ['unknown_claim_after_verified_producer']
            h.capture['report'] = result
            return result
        monkeypatch.setattr(engine, 'run_research', corrupt)
    elif boundary == 'after_safety':
        original = safety.check_output
        def checked(*args, **kwargs):
            decision = original(*args, **kwargs)
            h.capture['report']['sections'][0]['claim_ids'] = ['unknown_claim_after_safety']
            return decision
        monkeypatch.setattr(safety, 'check_output', checked)
    else:
        original = jobs.emit
        def emit(conn, job_id, event_type, data):
            value = original(conn, job_id, event_type, data)
            if event_type == 'result':
                h.capture['result_events_attempted'] += 1
                h.capture['result_writes_visible_inside_savepoint'] = conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (job_id,)).fetchone()['n']
                if boundary == 'remove_layout_after_result_write':
                    del data['report']['layout_version']
                    del data['report']['sections']
                else:
                    data['report']['sections'][0]['claim_ids'] = ['unknown_claim_after_actual_result_write']
            return value
        monkeypatch.setattr(jobs, 'emit', emit)
    quoted = h.client.post('/v1/quotes', json={'project_id': h.project,
        'capability_id': 'research-brief', 'input': {'prompt': 'Synthetic solar research evidence sections.'},
        'parameters': {'max_searches': 1, 'max_pages': 10}})
    assert quoted.status_code == 201, quoted.text
    key = uuid4().hex
    admitted = h.client.post('/v1/jobs', json={'quote_id': quoted.json()['id']}, headers={'Idempotency-Key': key})
    assert admitted.status_code == 202, admitted.text
    ident = admitted.json()['id']
    assert h.client.post('/v1/jobs', json={'quote_id': quoted.json()['id']}, headers={'Idempotency-Key': key}).json()['id'] == ident
    job = worker.claim('research', ident)
    assert job
    worker.execute(job)
    current = h.client.get('/v1/jobs/' + ident)
    assert current.status_code == 200, current.text
    current = current.json()
    assert current['state'] == 'failed' and current['error']['code'] == 'research_report_invalid'
    assert current['result'] is None and not current['output_text']
    assert current['charged_credits'] == 0 and current['released_credits'] == 80
    assert h.capture['producer_calls'] == 1
    with h.db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (ident,)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='state' AND data->>'state'='validating'", (ident,)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s", ('settle:' + ident,)).fetchone()['n'] == 1
        assert conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM research_stages').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n'] == 0
    if boundary in {'after_result_write', 'remove_layout_after_result_write'}:
        assert h.capture['result_events_attempted'] == h.capture['result_writes_visible_inside_savepoint'] == 1


def claimed_report(h):
    from services.api import worker
    quoted = h.client.post('/v1/quotes', json={'project_id': h.project,
        'capability_id': 'research-brief', 'input': {'prompt': 'Synthetic solar research evidence sections.'},
        'parameters': {'max_searches': 1, 'max_pages': 10}})
    assert quoted.status_code == 201, quoted.text
    admitted = h.client.post('/v1/jobs', json={'quote_id': quoted.json()['id']},
                             headers={'Idempotency-Key': uuid4().hex})
    assert admitted.status_code == 202, admitted.text
    job = worker.claim('research', admitted.json()['id'])
    assert job and job['_lease_token']
    payload = job['payload']
    report = h.original(payload['input']['prompt'], payload['mode'],
        {**payload['limits'], **payload['parameters']}, corpus=deepcopy(CORPUS))
    return job, {'report': report}


def expire_exact(h, job):
    """Separate real connection; never touch the locked workspace or job row."""
    with h.db.transaction() as conn:
        changed = conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s AND lease_token=%s AND done=false", (job['id'], job['_lease_token']))
        assert changed.rowcount == 1


def assert_unsettled(h, job):
    with h.db.transaction() as conn:
        current = conn.execute('SELECT state,result,charged_credits,released_credits FROM jobs WHERE id=%s', (job['id'],)).fetchone()
        assert current == {'state': 'processing', 'result': None, 'charged_credits': 0, 'released_credits': 0}
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (job['id'],)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='state' AND data->>'state'='validating'", (job['id'],)).fetchone()['n'] == 0
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s", ('settle:' + job['id'],)).fetchone()['n'] == 0
        assert conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n'] == 80


def reclaim_and_publish_original(h, old, result):
    from services.api import worker
    replacement = worker.claim('research', old['id'])
    assert replacement and replacement['_lease_token'] != old['_lease_token']
    with h.db.transaction() as conn:
        worker._finish(conn, replacement, deepcopy(result))
    done = h.client.get('/v1/jobs/' + old['id']).json()
    assert done['state'] == 'partial' and done['charged_credits'] == 80 and done['released_credits'] == 0
    assert done['result']['report'] == result['report']
    with h.db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (old['id'],)).fetchone()['n'] == 1
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s", ('settle:' + old['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM research_stages').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n'] == 0


@pytest.mark.parametrize('boundary', ['after_safety', 'after_result_write', 'invalid_report_refund'])
def test_expired_research_lease_cannot_publish_or_refund_and_reclaim_publishes_once(publication, monkeypatch, boundary):
    h = publication
    from services.api import jobs, research_report, safety, worker
    job, original_result = claimed_report(h)
    attempted = deepcopy(original_result)
    observed = {'expired': 0, 'result_row_visible': 0}
    def expire():
        assert observed['expired'] == 0
        expire_exact(h, job)
        observed['expired'] += 1
    with monkeypatch.context() as hooks:
        if boundary == 'after_safety':
            original = safety.check_output
            def checked(*args, **kwargs):
                decision = original(*args, **kwargs)
                expire()
                return decision
            hooks.setattr(safety, 'check_output', checked)
        elif boundary == 'after_result_write':
            original = jobs.emit
            def emit(conn, job_id, event_type, data):
                value = original(conn, job_id, event_type, data)
                if event_type == 'result':
                    observed['result_row_visible'] = conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (job_id,)).fetchone()['n']
                    expire()
                return value
            hooks.setattr(jobs, 'emit', emit)
        else:
            attempted['report']['sections'][0]['claim_ids'] = ['unknown_claim_with_expired_lease']
            original = research_report.validate_publication
            def checked(*args, **kwargs):
                expire()
                return original(*args, **kwargs)
            hooks.setattr(research_report, 'validate_publication', checked)
        with pytest.raises(worker.LeaseLost):
            with h.db.transaction() as conn:
                worker._finish(conn, job, attempted)
    assert observed['expired'] == 1
    if boundary == 'after_result_write':
        assert observed['result_row_visible'] == 1
    assert_unsettled(h, job)
    reclaim_and_publish_original(h, job, original_result)


def test_credit_lot_wait_cannot_commit_after_lease_expiry_and_reclaim_settles_once(publication, monkeypatch):
    h = publication
    from services.api import billing, worker
    job, original_result = claimed_report(h)
    with h.db.transaction() as conn:
        lots = conn.execute('SELECT lot_id FROM reservations WHERE job_id=%s', (job['id'],)).fetchall()
    assert len(lots) == 1
    observed, errors = {}, []
    entered = threading.Event()
    thread = None
    with monkeypatch.context() as hooks:
        original_settle = billing.settle
        def settle(*args, **kwargs):
            entered.set()
            return original_settle(*args, **kwargs)
        hooks.setattr(billing, 'settle', settle)
        def finish():
            try:
                with h.db.transaction() as conn:
                    conn.execute("SET LOCAL lock_timeout='6s'")
                    conn.execute("SET LOCAL statement_timeout='10s'")
                    observed['finish_pid'] = conn.execute('SELECT pg_backend_pid() AS pid').fetchone()['pid']
                    worker._finish(conn, job, deepcopy(original_result))
            except BaseException as error:
                errors.append(error)
        try:
            with h.db.transaction() as blocker:
                blocker.execute('SELECT id FROM credit_lots WHERE id=%s FOR UPDATE', (lots[0]['lot_id'],))
                blocker_pid = blocker.execute('SELECT pg_backend_pid() AS pid').fetchone()['pid']
                thread = threading.Thread(target=finish, daemon=False)
                thread.start()
                assert entered.wait(5), 'The real settlement path never reached its credit-lot wait'
                deadline = time.monotonic() + 4
                while True:
                    with h.db.transaction() as monitor:
                        row = monitor.execute('SELECT wait_event_type,pg_blocking_pids(pid) AS blockers FROM pg_stat_activity WHERE pid=%s', (observed['finish_pid'],)).fetchone()
                    if row and row['wait_event_type'] == 'Lock' and blocker_pid in row['blockers']:
                        observed['real_credit_lot_lock_wait'] = True
                        break
                    if time.monotonic() >= deadline:
                        raise AssertionError('No actual owned credit-lot lock wait was observed')
                    time.sleep(.02)
                expire_exact(h, job)
        finally:
            if thread is not None:
                thread.join(timeout=12)
                assert not thread.is_alive()
    assert observed.get('real_credit_lot_lock_wait') is True
    assert len(errors) == 1 and isinstance(errors[0], worker.LeaseLost), [type(error).__name__ for error in errors]
    assert_unsettled(h, job)
    reclaim_and_publish_original(h, job, original_result)


def test_generic_research_failure_with_expired_refund_lease_does_not_escape_poller(publication, monkeypatch):
    h = publication
    from services.api import billing, worker
    from services.research import engine
    job, original_result = claimed_report(h)
    observed = {'generation_failures': 0, 'refund_attempts': 0}
    with monkeypatch.context() as hooks:
        def failed(*args, **kwargs):
            observed['generation_failures'] += 1
            raise RuntimeError('Independent bounded synthetic producer failure')
        original_settle = billing.settle
        def settle(*args, **kwargs):
            observed['refund_attempts'] += 1
            assert observed['refund_attempts'] == 1
            expire_exact(h, job)
            return original_settle(*args, **kwargs)
        hooks.setattr(engine, 'run_research', failed)
        hooks.setattr(billing, 'settle', settle)
        # The actual worker must consume the lost refund lease and return to
        # its poller; it cannot settle, refund or reopen the stale attempt.
        worker.execute(job)
    assert observed == {'generation_failures': 1, 'refund_attempts': 1}
    assert_unsettled(h, job)
    reclaim_and_publish_original(h, job, original_result)
