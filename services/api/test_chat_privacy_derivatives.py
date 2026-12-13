"""Synthetic chat privacy regressions over disposable owned CPU PostgreSQL.

Only the in-process web app and the explicitly owned test schema are used.
Reports, responses and artifact metadata are fixtures: no worker, renderer,
provider, model, main database or GPU is contacted.
"""
import json
from pathlib import Path
import tempfile

import pytest

from . import billing, chat_jobs, data_export, db, jobs, retention, rights, safety, worker
from .test_operations import environment
from .test_chats_owned import world, owned_boundary, new, turn
from .test_chat_jobs_owned import studio, first_response, request, quoted, admit, complete


ANCESTOR = 'PRIVATE_SYNTHETIC_ANCESTOR_RESPONSE_73f9'
DESCENDANT = 'PRIVATE_SYNTHETIC_DESCENDANT_RESPONSE_d42c'


def descendant(studio):
    chat, _message, source_quote, source = first_response(studio, answer=ANCESTOR)
    follow = turn(studio, chat, prompt='Summarize the earlier response.', key='privacy-followup-message')
    assert follow.status_code == 201, follow.text
    body = request(chat, follow.json()['turn'])
    quote = quoted(studio, body)
    assert ANCESTOR in quote['input']['prompt']
    response = admit(studio, quote, 'privacy-descendant-admission')
    assert response.status_code == 202, response.text
    result = complete(studio, response.json(), DESCENDANT)
    with db.transaction() as conn:
        jobs.emit(conn, result['id'], 'token', {'text': DESCENDANT})
    return chat, source_quote, source, quote, result, body


def withdrawal(monkeypatch, source_quote, *, state=None):
    original = rights.withdrawn
    switch = state if state is not None else {'revoked': True}
    monkeypatch.setattr(rights, 'withdrawn', lambda conn, quote:
                        (switch['revoked'] and quote.get('id') == source_quote['id'])
                        or original(conn, quote))
    return switch


def financial_state():
    with db.transaction() as conn:
        return {
            'quotes': conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'],
            'jobs': conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'],
            'journals': conn.execute('SELECT count(*) n FROM journals').fetchone()['n'],
            'wallet': billing.credits(conn, 'workspaceA', 'creator'),
        }


def test_withdrawn_ancestor_blocks_reusable_draft_and_repeat_quote_without_new_charge(studio, monkeypatch):
    _chat, source_quote, _source, _quote, result, body = descendant(studio)
    before = financial_state()
    withdrawal(monkeypatch, source_quote)
    visible = studio['client'].get('/v1/jobs/' + result['id'])
    assert visible.status_code == 200
    assert visible.json()['error']['code'] == 'chat_context_unavailable'
    assert visible.json()['result'] is None and visible.json()['output_text'] == ''
    draft = studio['client'].get('/v1/jobs/' + result['id'] + '/draft')
    assert draft.status_code == 409, draft.text
    assert draft.json()['error']['code'] == 'chat_context_unavailable'
    recovered = studio['client'].post('/v1/quotes', json=body)
    assert recovered.status_code == 409, recovered.text
    assert recovered.json()['error']['code'] == 'chat_context_unavailable'
    assert ANCESTOR not in draft.text + recovered.text
    assert DESCENDANT not in draft.text + recovered.text
    assert financial_state() == before


def test_repeat_quote_does_not_return_accepted_input_after_its_own_retention(studio):
    chat, message, _quote, source = first_response(studio, prompt='PRIVATE_EXPIRED_ORIGINAL_PROMPT_ef29')
    before = financial_state()
    with db.transaction() as conn:
        conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s", (source['id'],))
    response = studio['client'].post('/v1/quotes', json=request(chat, message))
    assert response.status_code == 410, response.text
    assert response.json()['error']['code'] == 'chat_quote_unavailable'
    assert message['prompt'] not in response.text
    assert financial_state() == before


def test_portability_redacts_compiled_inputs_outputs_and_stream_events_when_context_withdraws(studio, monkeypatch):
    _chat, source_quote, _source, _quote, result, _body = descendant(studio)
    withdrawal(monkeypatch, source_quote)
    with db.transaction() as conn:
        content, artifacts = data_export.snapshot(conn,
            {'user_id': 'owner', 'email': 'owner@example.test', 'name': 'owner'}, workspace_id='workspaceA')
    current = next(item for item in content['jobs'] if item['id'] == result['id'])
    assert current['error']['code'] == 'chat_context_unavailable'
    assert current['input'] is None and current['result'] is None and current['output_text'] == ''
    assert not any(item['job_id'] == result['id'] for item in content['job_events'])
    exported = json.dumps(content, default=str)
    assert ANCESTOR not in exported and DESCENDANT not in exported
    assert artifacts == []


def test_archive_rechecks_context_withdrawal_after_snapshot_before_delivery(studio, monkeypatch):
    _chat, source_quote, _source, _quote, _result, _body = descendant(studio)
    before = financial_state()
    switch = withdrawal(monkeypatch, source_quote, state={'revoked': False})
    original_snapshot = data_export.snapshot
    def revoke_after_snapshot(*args, **kwargs):
        content, artifacts = original_snapshot(*args, **kwargs)
        assert ANCESTOR in json.dumps(content, default=str)
        switch['revoked'] = True
        return content, artifacts
    monkeypatch.setattr(data_export, 'snapshot', revoke_after_snapshot)
    with tempfile.TemporaryDirectory(prefix='owned-chat-privacy-export-', dir='/dev/shm') as memory:
        monkeypatch.setenv('TULSHE_PLAINTEXT_TMPDIR', memory)
        response = studio['client'].get('/v1/account/export/archive?workspace_id=workspaceA')
        assert response.status_code == 409, response.text
        assert response.json()['error']['code'] == 'chat_context_unavailable'
        assert ANCESTOR not in response.text and DESCENDANT not in response.text
        assert list(Path(memory).iterdir()) == []
    assert financial_state() == before


@pytest.mark.parametrize('cause', ['withdrawn', 'expired'])
@pytest.mark.parametrize('completed', [False, True], ids=['pending-refunded', 'completed-masked'])
def test_draft_derivative_inherits_flat_ancestor_context_after_admission(studio, monkeypatch, cause, completed):
    chat, source_quote, source, parent_quote, parent, _body = descendant(studio)
    draft = studio['client'].get('/v1/jobs/' + parent['id'] + '/draft')
    assert draft.status_code == 200, draft.text
    value = draft.json()
    body = {key: value[key] for key in ('project_id', 'capability_id', 'input', 'parameters', 'parent_job_id')}
    assert ANCESTOR in body['input']['prompt']
    quote = quoted(studio, body)
    assert 'chat' not in quote
    assert quote['private_chat_ids'] == [chat['id']]
    assert {source['id'], parent['id']} <= set(quote['private_source_job_ids'])
    assert quote['chat_context_expires_at'] <= parent_quote['chat_context_expires_at']
    response = admit(studio, quote, 'privacy-detached-draft-admission')
    assert response.status_code == 202, response.text
    ident = response.json()['id']
    owned_job = None
    if completed:
        complete(studio, response.json(), 'PRIVATE_DRAFT_DERIVATIVE_RESULT_c308')
    else:
        with db.transaction() as conn:
            owned_job = dict(jobs.internal_job(conn, 'workspaceA', ident))
        owned_job.update(_hold_text=True, _held_chunks=[])
        assert worker.cancelled(ident) is False
        assert worker._token(ident, 'A held synthetic derivative token.', job=owned_job) is True
    before = financial_state()
    if cause == 'withdrawn':
        withdrawal(monkeypatch, source_quote)
    else:
        with db.transaction() as conn:
            conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s", (source['id'],))
    visible = studio['client'].get('/v1/jobs/' + ident)
    assert visible.status_code == 200, visible.text
    assert visible.json()['error']['code'] == 'chat_context_unavailable'
    assert visible.json()['result'] is None and visible.json()['output_text'] == ''
    assert ANCESTOR not in visible.text and 'PRIVATE_DRAFT_DERIVATIVE_RESULT_c308' not in visible.text
    assert financial_state() == before
    if completed:
        with db.transaction() as conn:
            assert jobs.internal_job(conn, 'workspaceA', ident)['charged_credits'] == 20
    else:
        assert worker.cancelled(ident) is True
        assert worker._token(ident, 'LATE_DERIVATIVE_TOKEN_MUST_NOT_PUBLISH', job=owned_job) is False
        assert owned_job['_held_chunks'] == []
        with db.transaction() as conn:
            worker._finish(conn, owned_job, {'text': 'LATE_DERIVATIVE_RESULT_MUST_NOT_PUBLISH',
                                            'provenance': {'synthetic': True}})
        with db.transaction() as conn:
            final = jobs.internal_job(conn, 'workspaceA', ident)
            assert final['state'] == 'cancelled'
            assert final['charged_credits'] == 0 and final['released_credits'] == 20
            assert final['output_text'] == '' and final['result'] is None
            assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN ('token','result')",
                                (ident,)).fetchone()['n'] == 0
            wallet = billing.credits(conn, 'workspaceA', 'creator')
            assert wallet['held_credits'] == 0 and wallet['available_credits'] == 9960


@pytest.mark.parametrize('boundary', ['output-scanner', 'post-settlement'])
def test_late_ancestor_withdrawal_rolls_back_publication_and_charge_then_refunds_once(studio, monkeypatch, boundary):
    _chat, source_quote, _source, _parent_quote, parent, _body = descendant(studio)
    response = studio['client'].get('/v1/jobs/' + parent['id'] + '/draft')
    assert response.status_code == 200, response.text
    draft = response.json()
    quote = quoted(studio, {key: draft[key] for key in ('project_id', 'capability_id', 'input', 'parameters', 'parent_job_id')})
    response = admit(studio, quote, 'privacy-racing-draft-admission')
    assert response.status_code == 202, response.text
    ident = response.json()['id']
    with db.transaction() as conn:
        owned_job = dict(jobs.internal_job(conn, 'workspaceA', ident))
    owned_job.update(_hold_text=True, _held_chunks=[])
    assert worker._token(ident, 'Synthetic held text before the race.', job=owned_job) is True
    switch = withdrawal(monkeypatch, source_quote, state={'revoked': False})
    crossed = []
    if boundary == 'output-scanner':
        original_check = safety.check_output
        def revoke_after_scanner(*args, **kwargs):
            decision = original_check(*args, **kwargs)
            crossed.append('scanner-return')
            switch['revoked'] = True
            return decision
        monkeypatch.setattr(safety, 'check_output', revoke_after_scanner)
    else:
        original_settle = billing.settle
        def revoke_after_settlement(conn, job, charged):
            value = original_settle(conn, job, charged)
            if job['id'] == ident and charged > 0:
                crossed.append('settlement-return')
                switch['revoked'] = True
            return value
        monkeypatch.setattr(billing, 'settle', revoke_after_settlement)
    with db.transaction() as conn:
        worker._finish(conn, owned_job, {'text': 'LATE_PRIVATE_RESPONSE_MUST_NOT_PUBLISH_81c2',
                                        'provenance': {'synthetic': True}})
    assert crossed == [('scanner-return' if boundary == 'output-scanner' else 'settlement-return')]
    with db.transaction() as conn:
        final = jobs.internal_job(conn, 'workspaceA', ident)
        assert final['state'] == 'cancelled'
        assert final['charged_credits'] == 0 and final['released_credits'] == 20
        assert final['output_text'] == '' and final['result'] is None
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN ('token','result')",
                            (ident,)).fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM journals WHERE job_id=%s', (ident,)).fetchone()['n'] == 2
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['held_credits'] == 0 and wallet['available_credits'] == 9960
    before_replay = financial_state()
    with db.transaction() as conn:
        worker._finish(conn, owned_job, {'text': 'A stale publication retry.', 'provenance': {'synthetic': True}})
    assert financial_state() == before_replay


def synthetic_report(studio, *, private):
    chat = new(studio)
    message = turn(studio, chat, prompt='Review the explicitly synthetic observatory fixture.',
                   mode='research', capability_id='research-brief').json()['turn']
    body = request(chat, message, capability_id='research-brief', mode='research')
    if not private:
        body.pop('chat_id');body.pop('chat_turn_id')
    source_quote = quoted(studio, body)
    response = admit(studio, source_quote, 'privacy-report-source-admission')
    assert response.status_code == 202, response.text
    source = response.json()
    report_path = Path(__file__).resolve().parents[2] / 'contracts/fixtures/report.json'
    report = json.loads(report_path.read_text())
    with db.transaction() as conn:
        jobs.terminal(conn, 'workspaceA', source['id'], 'completed', 80,
                      result={'report': report, 'provenance': {'synthetic': True, 'engine': 'privacy-report-fixture'}})
    return chat, source


def synthetic_pdf_metadata(studio, chat, job):
    ident = 'asset_privacy_pdf_' + job['id']
    with db.transaction() as conn:
        conn.execute("""INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,
            size_bytes,checksum,object_key,metadata,expires_at)
            VALUES(%s,'workspaceA',%s,'ready','Synthetic metadata-only fixture.pdf',
                'application/pdf',0,%s,%s,%s,now()+interval '1 day')""",
            (ident, chat['project_id'], 'a' * 64, 'synthetic-metadata/' + ident,
             db.jsonb({'manifest': {'job_id': job['id']}})))
    return ident


@pytest.mark.parametrize('cause', ['expired', 'withdrawn'])
def test_private_report_export_and_original_or_copied_assets_follow_source_eligibility(studio, monkeypatch, cause):
    chat, source = synthetic_report(studio, private=True)
    with db.transaction() as conn:
        conn.execute("UPDATE jobs SET created_at=now()-interval '29 days 23 hours' WHERE id=%s", (source['id'],))
        expected_deadline = chat_jobs.deadline(jobs.internal_job(conn, 'workspaceA', source['id'])).isoformat()
    response = studio['client'].post('/v1/projects/' + chat['project_id'] + '/exports/quote',
                                     json={'format': 'pdf', 'report_job_id': source['id']})
    assert response.status_code == 201, response.text
    quote = response.json()
    assert quote['private_chat_ids'] == [chat['id']] and 'chat' not in quote
    assert source['id'] in quote['private_source_job_ids']
    assert quote['chat_context_expires_at'] == expected_deadline
    response = admit(studio, quote, 'privacy-expiring-report-export')
    assert response.status_code == 202, response.text
    ident = response.json()['id']
    with db.transaction() as conn:
        jobs.terminal(conn, 'workspaceA', ident, 'completed', 5,
                      result={'assets': [], 'provenance': {'synthetic': True, 'engine': 'metadata-only-pdf-fixture'}})
    asset_id = synthetic_pdf_metadata(studio, chat, response.json())
    copy_id = asset_id + '_copy'
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceB','owner','editor')")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('private_pdf_copy_project','workspaceB','Owned synthetic copy')")
        conn.execute("""INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,
            size_bytes,checksum,object_key,metadata,expires_at)
            SELECT %s,'workspaceB','private_pdf_copy_project',status,filename,mime_type,
                size_bytes,checksum,%s,metadata,expires_at FROM assets WHERE id=%s""",
            (copy_id, 'synthetic-metadata/' + copy_id, asset_id))
    copy_headers = studio['headers']('owner', 'workspaceB')
    assert studio['client'].get('/v1/assets/' + asset_id).status_code == 200
    copied = studio['client'].get('/v1/assets/' + copy_id, headers=copy_headers)
    assert copied.status_code == 200, copied.text
    before = financial_state()
    if cause == 'expired':
        with db.transaction() as conn:
            conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s", (source['id'],))
    else:
        withdrawal(monkeypatch, {'id': source['quote_id']})
    visible = studio['client'].get('/v1/jobs/' + ident)
    assert visible.status_code == 200, visible.text
    assert visible.json()['error']['code'] == 'chat_context_unavailable'
    assert visible.json()['result'] is None and visible.json()['output_text'] == ''
    for current, headers in ((asset_id, studio['headers']()), (copy_id, copy_headers)):
        for suffix in ('', '/download', '/manifest'):
            unavailable = studio['client'].get('/v1/assets/' + current + suffix, headers=headers)
            assert unavailable.status_code == 409, unavailable.text
            assert unavailable.json()['error']['code'] == 'chat_context_unavailable'
    assert financial_state() == before


@pytest.mark.parametrize('private', [True, False], ids=['private-chat-report', 'legacy-shared-report'])
def test_report_pdf_derivative_automatically_preserves_source_privacy_without_reusing_chat_turn(studio, private):
    chat, source = synthetic_report(studio, private=private)
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','editor')")
    response = studio['client'].post('/v1/projects/' + chat['project_id'] + '/exports/quote',
                                     json={'format': 'pdf', 'report_job_id': source['id']})
    assert response.status_code == 201, response.text
    quote = response.json()
    assert 'chat' not in quote  # The source turn retains its original canonical job.
    if private:
        assert quote['private_chat_ids'] == [chat['id']]
    else:
        assert 'private_chat_ids' not in quote
    admitted = admit(studio, quote, 'privacy-pdf-export-admission')
    assert admitted.status_code == 202, admitted.text
    exported = admitted.json()
    with db.transaction() as conn:
        jobs.terminal(conn, 'workspaceA', exported['id'], 'completed', 5,
                      result={'assets': [], 'provenance': {'synthetic': True, 'engine': 'metadata-only-pdf-fixture'}})
    asset_id = synthetic_pdf_metadata(studio, chat, exported)
    pending_quote = None
    if private:
        pending = studio['client'].post('/v1/projects/' + chat['project_id'] + '/exports/quote',
                                        json={'format': 'pdf', 'report_job_id': source['id']})
        assert pending.status_code == 201, pending.text
        pending_quote = pending.json()
        assert pending_quote['id'] != quote['id']
    before = financial_state()
    peer_headers = studio['headers']('other', 'workspaceA')
    assert studio['client'].get('/v1/jobs/' + exported['id']).status_code == 200
    assert studio['client'].get('/v1/assets/' + asset_id).status_code == 200
    for path in ('/v1/jobs/' + exported['id'], '/v1/assets/' + asset_id):
        peer = studio['client'].get(path, headers=peer_headers)
        assert peer.status_code == (404 if private else 200), peer.text
    peer_jobs = studio['client'].get('/v1/jobs?project_id=' + chat['project_id'], headers=peer_headers)
    assert peer_jobs.status_code == 200, peer_jobs.text
    assert (exported['id'] in {item['id'] for item in peer_jobs.json()['items']}) is (not private)
    if private:
        for suffix in ('/download', '/manifest'):
            peer = studio['client'].get('/v1/assets/' + asset_id + suffix, headers=peer_headers)
            assert peer.status_code == 404, peer.text
        assert studio['client'].delete('/v1/chats/' + chat['id']).status_code == 200
        assert studio['client'].get('/v1/jobs/' + exported['id']).status_code == 404
        assert studio['client'].get('/v1/assets/' + asset_id).status_code == 404
        retention.cleanup()
        with db.transaction() as conn:
            erased = conn.execute('SELECT * FROM jobs WHERE id=%s', (exported['id'],)).fetchone()
            assert erased['payload']['content_removed'] is True
            assert erased['payload']['input'] == {'prompt': '', 'asset_ids': []}
            assert erased['result'] is None and erased['output_text'] == ''
            assert erased['charged_credits'] == 5
            assert erased['payload']['route'] == quote['route'] == 'editor-export'
            assert erased['payload']['price_version'] == quote['price_version']
            assert erased['payload']['private_chat_ids'] == [chat['id']]
            for quote_id in (quote['id'], pending_quote['id']):
                erased_quote = conn.execute('SELECT payload FROM quotes WHERE id=%s', (quote_id,)).fetchone()['payload']
                assert erased_quote['content_removed'] is True
                assert erased_quote['input'] == {'prompt': '', 'asset_ids': []}
                assert erased_quote['max_credits'] == 5 and erased_quote['route'] == 'editor-export'
            assert conn.execute('SELECT count(*) n FROM job_events WHERE job_id=%s', (exported['id'],)).fetchone()['n'] == 0
    assert financial_state() == before
