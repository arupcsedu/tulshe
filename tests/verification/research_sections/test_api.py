"""Actual PostgreSQL rollback and single-refund checks at publication boundaries."""
from copy import deepcopy
from uuid import uuid4

import pytest

from .fixtures import CORPUS


@pytest.mark.parametrize('boundary', ['producer', 'after_safety', 'after_result_write',
                                     'remove_layout_after_result_write'])
def test_invalid_layout_at_each_publication_boundary_releases_once_without_result(publication, monkeypatch, boundary):
    h = publication
    from services.api import jobs, safety, worker
    from services.research import engine
    if boundary == 'producer':
        def corrupt(*args, **kwargs):
            h.capture['producer_calls'] += 1
            result = h.original(*args, **kwargs, corpus=deepcopy(CORPUS))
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
