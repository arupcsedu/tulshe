"""Real encrypted fixture bytes and PG/API binding; public scan is browser-tested."""
from datetime import datetime
from uuid import uuid4

import pytest

from .fixtures import original


def store(h, raw=None, *, foreign=False):
    """Insert a controlled ready encrypted negative input, without scan claims.

    Browser positives use the full public upload/actual offline decoder. These
    defensive tests deliberately reach malformed-ready and boundary conditions
    that a strict uploader may reject even earlier.
    """
    from services.api import assets
    from services.api.db import now, jsonb
    import hashlib
    raw = original('a')['bytes'] if raw is None else raw
    workspace, project = 'sections_alpha', h.project
    with h.db.transaction() as conn:
        if foreign:
            workspace, project = 'documents_foreign', 'documents_foreign_project'
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Foreign document input','creator') ON CONFLICT DO NOTHING", (workspace,))
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Foreign document input') ON CONFLICT DO NOTHING", (project, workspace))
        result = assets.reserve_upload(conn, {'id': workspace, 'plan': 'creator'},
            {'project_id': project, 'filename': original('a')['filename'], 'mime_type': 'text/plain',
             'size_bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}, 'http://127.0.0.1:1')
        row = conn.execute('SELECT * FROM assets WHERE id=%s', (result['asset']['id'],)).fetchone()
        path = assets.path_for(row)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        path.chmod(0o600)
        target, key, metadata = assets.persist_validated(row, path)
        conn.execute("UPDATE assets SET object_key=%s,metadata=%s,status='ready' WHERE id=%s", (key, jsonb(metadata), row['id']))
    return row['id']


def quote(h, ids, *, question='Original laboratory study method measured samples', **extra):
    return h.client.post('/v1/quotes', json={'project_id': h.project,
        'capability_id': 'research-documents-brief', 'input': {'prompt': question, 'asset_ids': ids},
        'parameters': {}, **extra})


def counts(h):
    with h.db.transaction() as conn:
        return {key: conn.execute(sql).fetchone()['n'] for key, sql in {
            'jobs': 'SELECT count(*) n FROM jobs', 'holds': 'SELECT COALESCE(sum(held),0) n FROM credit_lots',
            'settlements': "SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
            'model_stages': 'SELECT count(*) n FROM research_stages',
            'inference_attempts': 'SELECT count(*) n FROM inference_attempts'}.items()}


@pytest.mark.parametrize('fault', ['utf8', 'nul', 'oversize', 'aggregate', 'foreign',
                                  'expired', 'changed', 'not-ready', 'question'])
def test_bad_document_input_never_creates_hold_job_or_model_attempt(studio, fault):
    h = studio
    raw = b'\xff' if fault == 'utf8' else b'Original\x00laboratory' if fault == 'nul' else b'x' * 262145 if fault == 'oversize' else None
    ids = [store(h, raw, foreign=fault == 'foreign')]
    if fault == 'aggregate': ids = [store(h, b'Original laboratory ' + b'x' * (262144 - 20)) for _ in range(5)]
    if fault in {'expired', 'changed', 'not-ready'}:
        with h.db.transaction() as conn:
            if fault == 'expired': conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (ids[0],))
            elif fault == 'changed': conn.execute("UPDATE assets SET checksum=%s WHERE id=%s", ('0' * 64, ids[0]))
            else: conn.execute("UPDATE assets SET status='scanning' WHERE id=%s", (ids[0],))
    response = quote(h, ids, question='x' * 7873 if fault == 'question' else 'Original laboratory study')
    assert response.status_code == 422, response.text
    assert counts(h) == {'jobs': 0, 'holds': 0, 'settlements': 0, 'model_stages': 0, 'inference_attempts': 0}


def test_quote_contains_only_exact_opaque_snapshot_and_caps_source_expiry(studio):
    h = studio
    ident = store(h)
    with h.db.transaction() as conn:
        conn.execute("UPDATE assets SET expires_at=clock_timestamp()+interval '10 minutes' WHERE id=%s", (ident,))
        source = conn.execute('SELECT * FROM assets WHERE id=%s', (ident,)).fetchone()
    response = quote(h, [ident])
    assert response.status_code == 201, response.text
    q = response.json()
    assert q['route'] == 'workspace-documents-readonly' and q['research_document_pins']['pipeline_release_id'] == q['release_id']
    assert len(q['document_sources']) == 1
    snapshot = q['document_sources'][0]
    assert set(snapshot) == {'id', 'checksum', 'size_bytes', 'mime_type', 'expires_at'}
    assert snapshot['id'] == ident and snapshot['checksum'] == source['checksum']
    assert snapshot['size_bytes'] == len(original('a')['bytes']) and snapshot['mime_type'] == 'text/plain'
    assert datetime.fromisoformat(q['document_source_expires_at'].replace('Z', '+00:00')) == datetime.fromisoformat(snapshot['expires_at'].replace('Z', '+00:00'))
    assert original('a')['filename'] not in response.text and 'ORIGINAL_PRIVATE_ALPHA' not in response.text
    assert counts(h)['holds'] == counts(h)['jobs'] == 0


@pytest.mark.parametrize('change', ['expiry', 'checksum'])
def test_source_change_after_quote_rejects_admission_before_hold(studio, change):
    h = studio
    ident = store(h)
    response = quote(h, [ident])
    assert response.status_code == 201, response.text
    with h.db.transaction() as conn:
        if change == 'expiry': conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (ident,))
        else: conn.execute('UPDATE assets SET checksum=%s WHERE id=%s', ('0' * 64, ident))
    rejected = h.client.post('/v1/jobs', json={'quote_id': response.json()['id']}, headers={'Idempotency-Key': uuid4().hex})
    assert rejected.status_code in {409, 410, 422}, rejected.text
    assert counts(h) == {'jobs': 0, 'holds': 0, 'settlements': 0, 'model_stages': 0, 'inference_attempts': 0}


def test_public_caller_cannot_supply_document_authority_or_use_other_research_route(studio):
    h = studio
    ident = store(h)
    for extra in ({'document_sources': []}, {'research_document_pins': {}}, {'document_source_expires_at': '2027-01-01T00:00:00Z'}):
        assert quote(h, [ident], **extra).status_code == 422
    rejected = h.client.post('/v1/quotes', json={'project_id': h.project, 'capability_id': 'research-brief',
        'input': {'prompt': 'Original laboratory', 'asset_ids': [ident]}, 'parameters': {}})
    assert rejected.status_code == 422
    assert counts(h)['holds'] == counts(h)['jobs'] == 0


def test_source_expiry_after_actual_excerpt_capture_rejects_publication_and_refunds_once(studio, monkeypatch):
    h = studio
    from services.api import worker
    from services.research import documents
    ident = store(h)
    quoted = quote(h, [ident])
    assert quoted.status_code == 201, quoted.text
    key = uuid4().hex
    admitted = h.client.post('/v1/jobs', json={'quote_id': quoted.json()['id']},
                             headers={'Idempotency-Key': key})
    assert admitted.status_code == 202, admitted.text
    job_id = admitted.json()['id']
    real = documents.run_document_research
    captured = []
    def expire_after_capture(*args, **kwargs):
        report = real(*args, **kwargs)
        assert report['sources'] and report['claims']
        captured.append(report)
        # An independent committed source update occurs after the real local
        # engine reads bytes, before the worker's publication transaction.
        with h.db.transaction() as conn:
            conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (ident,))
        return report
    monkeypatch.setattr(documents, 'run_document_research', expire_after_capture)
    claimed = worker.claim('research', job_id)
    assert claimed and claimed['_lease_token']
    worker.execute(claimed)
    current = h.client.get('/v1/jobs/' + job_id)
    assert current.status_code == 200, current.text
    value = current.json()
    assert value['state'] == 'failed' and value['result'] is None and not value['output_text']
    assert value['charged_credits'] == 0 and value['released_credits'] == 80
    assert len(captured) == 1
    replay = h.client.post('/v1/jobs', json={'quote_id': quoted.json()['id']},
                           headers={'Idempotency-Key': key})
    assert replay.status_code == 202 and replay.json()['id'] == job_id
    assert not worker.run_once('research')
    with h.db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'", (job_id,)).fetchone()['n'] == 0
    assert counts(h) == {'jobs': 1, 'holds': 0, 'settlements': 1, 'model_stages': 0, 'inference_attempts': 0}
