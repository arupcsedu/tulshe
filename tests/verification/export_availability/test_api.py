"""Actual scoped export quotes; controlled ready metadata is not codec proof."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import uuid4

import pytest

from tests.verification.workspace_documents.test_api import store


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def effects(h):
    tables = ('jobs', 'job_events', 'outbox', 'job_capacity', 'inference_attempts',
              'research_stages', 'credit_lots', 'reservations', 'journals', 'postings')
    with h.db.transaction() as conn:
        rows = {name: conn.execute('SELECT to_jsonb(t) row FROM ' + name +
            ' t ORDER BY to_jsonb(t)::text').fetchall() for name in tables}
        held = conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
    assert not rows['inference_attempts'] and not rows['research_stages']
    return {'sha256': hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest(),
            'counts': {name: len(value) for name, value in rows.items()}, 'held': held}


def completed_report(h, *, documents=True, foreign=False):
    """Real offline engine/worker; controlled encrypted TXT, no scan assertion."""
    from services.api import billing, worker
    workspace, project = 'sections_alpha', h.project
    original_workspace = h.client.headers['X-Workspace-ID']
    if foreign:
        workspace, project = 'export_foreign', 'export_foreign_project'
        with h.db.transaction() as conn:
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Owned foreign-scope fixture','creator')", (workspace,))
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,'sections_owner','owner')", (workspace,))
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Owned foreign-scope fixture')", (project, workspace))
            billing.grant(conn, workspace, 'allowance', 1000, 'export-foreign-fixture')
        h.client.headers['X-Workspace-ID'] = workspace
    source_id = None
    try:
        if documents:
            assert not foreign
            source_id = store(h)
            with h.db.transaction() as conn:
                conn.execute("UPDATE assets SET expires_at=clock_timestamp()+interval '4 hours' WHERE id=%s", (source_id,))
            inputs = {'prompt': 'Original laboratory study method measured samples', 'asset_ids': [source_id]}
            capability = 'research-documents-brief'
        else:
            inputs, capability = {'prompt': 'solar power observatory'}, 'research-brief'
        response = h.client.post('/v1/quotes', json={'project_id': project,
            'capability_id': capability, 'input': inputs, 'parameters': {}})
        assert response.status_code == 201, response.text
        q = response.json()
        assert q['route'] == ('workspace-documents-readonly' if documents else 'fixture-sglang')
        admitted = h.client.post('/v1/jobs', json={'quote_id': q['id']}, headers={'Idempotency-Key': uuid4().hex})
        assert admitted.status_code == 202, admitted.text
        ident = admitted.json()['id']
        claimed = worker.claim('research', ident)
        assert claimed and claimed['_lease_token']
        worker.execute(claimed)
        with h.db.transaction() as conn:
            row = conn.execute('SELECT * FROM jobs WHERE id=%s', (ident,)).fetchone()
        assert row['state'] in {'completed', 'partial'} and row['result']['report']['claims']
        return row, source_id
    finally:
        h.client.headers['X-Workspace-ID'] = original_workspace


def quote_export(h, fmt, report_id=None, *, project=None, **extra):
    return h.client.post('/v1/projects/' + (project or h.project) + '/exports/quote',
        json={'format': fmt, **({'report_job_id': report_id} if report_id else {}), **extra})


def assert_persisted(h, response, expected):
    assert response.status_code == 201, response.text
    q = response.json()
    assert instant(q['export_source_expires_at']) == expected
    assert instant(q['expires_at']) != expected  # Separate five-minute price lifetime.
    with h.db.transaction() as conn:
        row = conn.execute('SELECT payload FROM quotes WHERE id=%s', (q['id'],)).fetchone()
    assert row['payload'] == q
    return q


@pytest.mark.parametrize('fmt', ['md', 'html', 'pdf'])
def test_document_report_quote_persists_independent_source_minimum_without_new_hold(studio, fmt):
    h = studio
    row, _ = completed_report(h)
    normal = row['created_at'] + timedelta(days=row['payload']['retention_days'])
    expected = min(normal, instant(row['payload']['document_source_expires_at']))
    before = effects(h)
    assert before['held'] == 0
    assert_persisted(h, quote_export(h, fmt, row['id']), expected)
    assert effects(h) == before


def test_non_document_report_uses_original_job_retention_boundary(studio):
    h = studio
    row, _ = completed_report(h, documents=False)
    assert 'document_source_expires_at' not in row['payload']
    expected = row['created_at'] + timedelta(days=row['payload']['retention_days'])
    before = effects(h)
    assert_persisted(h, quote_export(h, 'md', row['id']), expected)
    assert effects(h) == before


def controlled_media(h, mime, expiry, *, foreign=False):
    """Original test bytes + declared ready duration, deliberately not decoded.

    Positive public uploads and real decoding remain the separate TXT browser
    journey. These API cases qualify only quote metadata/source-scope handling.
    """
    from services.api import assets
    from services.api.db import jsonb
    workspace, project = 'sections_alpha', h.project
    raw = b'Original controlled ready media metadata fixture; not a decoded codec sample.'
    with h.db.transaction() as conn:
        if foreign:
            workspace, project = 'media_foreign', 'media_foreign_project'
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Foreign media fixture','creator') ON CONFLICT DO NOTHING", (workspace,))
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Foreign media fixture') ON CONFLICT DO NOTHING", (project, workspace))
        value = assets.reserve_upload(conn, {'id': workspace, 'plan': 'creator'},
            {'project_id': project, 'filename': 'controlled-media-metadata.' + ('wav' if mime.startswith('audio/') else 'mp4'),
             'mime_type': mime, 'size_bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}, 'http://127.0.0.1:1')
        row = conn.execute('SELECT * FROM assets WHERE id=%s', (value['asset']['id'],)).fetchone()
        path = assets.path_for(row)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        path.chmod(0o600)
        _, key, metadata = assets.persist_validated(row, path)
        metadata['manifest'] = {'duration_ms': 10000, 'test_scope': 'controlled-ready-metadata-no-decoder'}
        conn.execute("UPDATE assets SET object_key=%s,metadata=%s,status='ready',expires_at=%s WHERE id=%s", (key, jsonb(metadata), expiry, row['id']))
    return row['id']


def media_timeline(h, earliest='master'):
    base = datetime.now(timezone.utc).replace(microsecond=123456)
    clip_expiry = base + timedelta(hours=1 if earliest == 'clip' else 3)
    master_expiry = base + timedelta(hours=1 if earliest == 'master' else 4)
    first = controlled_media(h, 'video/mp4', clip_expiry)
    second = controlled_media(h, 'video/mp4', base + timedelta(hours=5))
    master = controlled_media(h, 'audio/wav', master_expiry)
    timeline = {'clips': [{'asset_id': ident, 'duration_ms': 1000} for ident in [first, second]],
        'master_asset_id': master, 'master_offset_ms': 0}
    response = h.client.put('/v1/projects/' + h.project + '/timeline', json={'base_revision': 1, 'timeline': timeline})
    assert response.status_code == 200, response.text
    return timeline, min(clip_expiry, base + timedelta(hours=5), master_expiry), first


@pytest.mark.parametrize('fmt', ['mp4', 'wav', 'mp3'])
@pytest.mark.parametrize('earliest', ['clip', 'master'])
def test_media_quote_uses_earliest_original_clip_or_master_metadata_without_decoding(studio, fmt, earliest):
    h = studio
    _, expected, _ = media_timeline(h, earliest)
    before = effects(h)
    assert before['counts']['jobs'] == before['held'] == 0
    assert_persisted(h, quote_export(h, fmt), expected)
    assert effects(h) == before


@pytest.mark.parametrize('fault', ['deleted', 'expired', 'foreign', 'different-project'])
def test_invalid_report_authority_cannot_get_export_quote(studio, fault):
    h = studio
    row, source_id = completed_report(h, documents=fault != 'foreign', foreign=fault == 'foreign')
    project = None
    if fault == 'deleted':
        assert h.client.delete('/v1/assets/' + source_id).status_code == 200
    elif fault == 'expired':
        with h.db.transaction() as conn:
            conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (source_id,))
    elif fault == 'different-project':
        response = h.client.post('/v1/projects', json={'name': 'Other own project'})
        assert response.status_code == 201
        project = response.json()['id']
    before = effects(h)
    response = quote_export(h, 'md', row['id'], project=project)
    expected = 404 if fault == 'foreign' else 422 if fault == 'different-project' else 410
    assert response.status_code == expected, response.text
    assert effects(h) == before


@pytest.mark.parametrize('fault', ['not-ready', 'deleted', 'expired', 'foreign'])
def test_invalid_media_authority_cannot_get_export_quote(studio, fault):
    h = studio
    timeline, _, ident = media_timeline(h)
    if fault == 'foreign':
        foreign = controlled_media(h, 'video/mp4', datetime.now(timezone.utc) + timedelta(hours=2), foreign=True)
        timeline['clips'][0]['asset_id'] = foreign
    elif fault == 'deleted':
        assert h.client.delete('/v1/assets/' + ident).status_code == 200
    else:
        with h.db.transaction() as conn:
            if fault == 'expired':conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (ident,))
            else:conn.execute("UPDATE assets SET status='scanning' WHERE id=%s", (ident,))
    before = effects(h)
    if fault == 'foreign':
        # Public QuoteCreate deliberately has no client timeline field. The
        # actual saved-timeline API refuses foreign references before quoting;
        # scoped quoting also cannot read the foreign source project itself.
        rejected_save = h.client.put('/v1/projects/' + h.project + '/timeline',
            json={'base_revision': 2, 'timeline': timeline})
        assert rejected_save.status_code == 422, rejected_save.text
        response = quote_export(h, 'mp4', project='media_foreign_project')
        assert response.status_code == 404, response.text
    else:
        response = quote_export(h, 'mp4')
        assert response.status_code == 422, response.text
    assert effects(h) == before


@pytest.mark.parametrize('kind', ['report', 'media'])
def test_source_withdrawn_after_quote_cannot_use_disclosed_bound_as_authority(studio, kind):
    h = studio
    if kind == 'report':
        row, source_id = completed_report(h)
        response = quote_export(h, 'md', row['id'])
    else:
        _, _, source_id = media_timeline(h)
        response = quote_export(h, 'mp4')
    assert response.status_code == 201, response.text
    q = response.json()
    assert q['export_source_expires_at']
    assert h.client.delete('/v1/assets/' + source_id).status_code == 200
    before = effects(h)
    rejected = h.client.post('/v1/jobs', json={'quote_id': q['id']}, headers={'Idempotency-Key': uuid4().hex})
    assert rejected.status_code == (410 if kind == 'report' else 422), rejected.text
    assert effects(h) == before and before['held'] == 0
    with h.db.transaction() as conn:
        assert conn.execute('SELECT payload FROM quotes WHERE id=%s', (q['id'],)).fetchone()['payload'] == q


@pytest.mark.parametrize('endpoint', ['export-create', 'quote-create'])
def test_request_cannot_inject_server_owned_source_limit(studio, endpoint):
    h = studio
    before = effects(h)
    injection = {'export_source_expires_at': '2099-01-01T00:00:00Z'}
    response = quote_export(h, 'md', **injection) if endpoint == 'export-create' else h.client.post('/v1/quotes',
        json={'project_id': h.project, 'capability_id': 'text-standard', 'input': {'prompt': 'Original injection fixture.'}, 'parameters': {}, **injection})
    assert response.status_code == 422, response.text
    assert effects(h) == before and before['held'] == 0
