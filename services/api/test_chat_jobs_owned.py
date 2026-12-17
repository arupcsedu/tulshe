"""Integrated chat quotes, admissions and history over owned CPU PostgreSQL.

All model/source outputs below are explicitly synthetic. No worker, tokenizer
service, main database, provider or GPU is called by this suite.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from . import billing, chat_jobs, chats, db, jobs, notifications, retention, rights, routing, safety, worker
from .main import app, QuoteCreate
from .test_chats_owned import world, owned_boundary, new, turn
from .test_operations import environment
from . import video_planning
from .test_video_planning_owned import finish_stage, ORIGINAL as VIDEO_ORIGINAL
from services.research import video_grounding
from services.research.test_video_grounding import fixture_grounding_packet


def capability(ident, mode, route, price=20, limits=None):
    return {'id': ident, 'model_id': ident, 'name': 'Explicit synthetic chat job fixture',
            'label': 'Explicit synthetic chat job fixture', 'mode': mode, 'route': route,
            'release_id': 'chat-jobs-fixture-v1', 'price_credits': price, 'available': True,
            'readiness': 'dev_ready', 'qualified': False, 'environment_profile': 'cpu-dev',
            'languages': ['en'], 'inputs': ['text'], 'outputs': ['text' if mode == 'text' else 'video'],
            'limits': limits or {'max_input_tokens': 8000, 'max_output_tokens': 2000, 'max_duration_seconds': 30},
            'parameters': {'max_output_tokens': {'type': 'integer', 'minimum': 1, 'maximum': 2000, 'default': 128}}
                if mode == 'text' else {},
            'external': False, 'paid_only': False, 'retention_days': 30,
            'cancel_terms': routing.CANCEL_TERMS, 'partial_terms': routing.PARTIAL_TERMS}


@pytest.fixture
def studio(world, monkeypatch):
    monkeypatch.setattr(safety, 'scan', lambda *_a, **_kw:
                        safety.Decision('allow', 'synthetic-chat-fixture', 'policy-v1', 'scanner-v1', True))
    monkeypatch.setattr(notifications, 'service', lambda: SimpleNamespace(enqueue_job_state=lambda *_a, **_kw: None))
    monkeypatch.setattr(video_planning, 'TEXT_CAPABILITY', 'text-standard')
    monkeypatch.setattr(video_planning, 'TEXT_ROUTES', {'fixture-vllm'})
    caps = [capability('text-standard', 'text', 'fixture-vllm'),
            capability('song-standard', 'song', 'native-codec-fixture', 50),
            capability('image-flux-klein', 'image', 'native-codec-fixture'),
            capability('research-brief', 'research_brief', 'fixture-sglang', 80),
            capability('video-wan22', 'video', 'native-codec-fixture', 225),
            capability('video-ltx25', 'video', 'native-codec-fixture', 225)]
    def feed(*_a, **_kw):
        return {'schema_version': '1.0.0', 'price_version': jobs.config.PRICE_VERSION,
                'environment_profile': 'cpu-dev', 'deployment_profile': 'two-a100',
                'capabilities': deepcopy(caps), 'routing': routing.preview(caps)}
    monkeypatch.setattr(jobs, 'capabilities', feed)
    captures = []
    packet = fixture_grounding_packet()
    def capture(context, **_kw):
        captures.append(context)
        return deepcopy(packet)
    monkeypatch.setattr(video_grounding, 'ground_context', capture)
    with db.transaction() as conn:
        billing.grant(conn, 'workspaceA', 'allowance', 10000, 'synthetic-chat-jobs')
    client = TestClient(app);client.headers.update(world['headers']())
    yield {**world, 'client': client, 'caps': caps, 'captures': captures}
    client.close()


def request(chat, message, *, capability_id='text-standard', mode='text', parameters=None, prompt=None):
    return {'project_id': chat['project_id'], 'capability_id': capability_id,
            'input': {'prompt': message['prompt'] if prompt is None else prompt, 'asset_ids': []},
            'parameters': parameters if parameters is not None else ({'max_output_tokens': 128} if mode == 'text' else {}),
            'mode_group': mode, 'task_type': 'song' if mode == 'music' else mode,
            'difficulty': 'standard', 'selection': 'explicit',
            'chat_id': chat['id'], 'chat_turn_id': message['id']}


def quoted(studio, body):
    response = studio['client'].post('/v1/quotes', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def admit(studio, quote, key='chat-original-admission'):
    return studio['client'].post('/v1/jobs', headers={'Idempotency-Key': key}, json={'quote_id': quote['id']})


def complete(studio, job, text='A canonical synthetic assistant response.'):
    with db.transaction() as conn:
        conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s', (text, job['id']))
        jobs.terminal(conn, 'workspaceA', job['id'], 'completed', 20,
                      result={'text': text, 'provenance': {'synthetic': True, 'engine': 'chat-owned-result-fixture'}})
    response = studio['client'].get('/v1/jobs/' + job['id'])
    assert response.status_code == 200, response.text
    return response.json()


def first_response(studio, prompt='Remember my first user message.', answer='A canonical synthetic remembered answer.'):
    chat = new(studio)
    response = turn(studio, chat, prompt=prompt)
    assert response.status_code == 201, response.text
    message = response.json()['turn']
    quote = quoted(studio, request(chat, message))
    admitted = admit(studio, quote);assert admitted.status_code == 202, admitted.text
    complete(studio, admitted.json(), answer)
    return chat, message, quote, admitted.json()


def test_quote_admission_and_different_quote_recovery_bind_one_job_and_one_charge(studio):
    chat = new(studio);message = turn(studio, chat).json()['turn'];body = request(chat, message)
    first = quoted(studio, body);second = quoted(studio, body)
    assert first['id'] != second['id']
    response = admit(studio, first);assert response.status_code == 202, response.text
    original = response.json()
    assert original['chat_id'] == chat['id'] and original['chat_turn_id'] == message['id']
    assert admit(studio, first).json()['id'] == original['id']  # Lost-ACK same-key recovery.
    assert admit(studio, second, 'different-quote-admission').json()['id'] == original['id']
    assert quoted(studio, body)['id'] == first['id']  # New quote request recovers the accepted original.
    complete(studio, original)
    assert admit(studio, second, 'third-recovery-admission').json()['id'] == original['id']
    changed = deepcopy(body);changed['parameters']['max_output_tokens'] = 64
    assert studio['client'].post('/v1/quotes', json=changed).status_code == 409
    changed = deepcopy(body);changed['input']['prompt'] = 'An altered request cannot reuse this turn.'
    assert studio['client'].post('/v1/quotes', json=changed).status_code == 409
    with db.transaction() as conn:
        assert conn.execute('SELECT job_id FROM chat_turns WHERE id=%s', (message['id'],)).fetchone()['job_id'] == original['id']
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM journals WHERE job_id=%s', (original['id'],)).fetchone()['n'] == 2
        assert billing.credits(conn, 'workspaceA', 'creator')['available_credits'] == 9980
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 0


def test_plain_text_compiles_prior_canonical_user_and_assistant_without_changing_current_request(studio):
    chat, first, first_quote, job = first_response(studio)
    second = turn(studio, chat, prompt='What did I ask before?', key='follow-up-message-key').json()['turn']
    body = request(chat, second);saved = deepcopy(body)
    q = quoted(studio, body)
    assert body == saved
    assert q['input']['prompt'].endswith('Current user message:\n' + second['prompt'])
    assert first['prompt'] in q['input']['prompt'] and 'A canonical synthetic remembered answer.' in q['input']['prompt']
    canonical = QuoteCreate(**body).model_dump(exclude_none=True)
    assert q['chat']['request_sha256'] == db.digest(canonical)
    canonical['input']['prompt'] = q['input']['prompt']
    assert q['input_digest'] == db.digest(canonical)
    assert q['chat']['context']['turn_ids'] == [first['id']]
    assert q['chat']['context']['job_ids'] == [job['id']]
    assert q['chat']['context']['sources'] == [{'job_id': job['id'], 'sha256': chat_jobs.text_hash('A canonical synthetic remembered answer.')}]
    assert q['chat_context_expires_at'] == q['chat']['context']['expires_at']
    accepted = admit(studio, q, 'context-admission');assert accepted.status_code == 202, accepted.text


def test_context_budget_drops_large_prior_blocks_without_truncating_current_input(studio):
    chat, first, _q, _job = first_response(studio, prompt='Prior ' * 900, answer='An earlier answer. ' * 200)
    current = 'Current message ' * 200
    second = turn(studio, chat, prompt=current, key='large-current-message').json()['turn']
    q = quoted(studio, request(chat, second))
    assert q['input']['prompt'] == current
    assert 'context' not in q['chat']
    too_big = turn(studio, chat, prompt='X' * 8000, key='oversized-message-key').json()['turn']
    refused = studio['client'].post('/v1/quotes', json=request(chat, too_big))
    assert refused.status_code == 422 and refused.json()['error']['code'] == 'input_limit_exceeded'


@pytest.mark.parametrize('kind', ['expired', 'withdrawn'])
def test_unavailable_assistant_is_not_copied_but_user_authored_prompt_remains(studio, monkeypatch, kind):
    marker = 'DO_NOT_RESURRECT_OLD_ASSISTANT'
    chat, first, q, job = first_response(studio, answer=marker)
    if kind == 'expired':
        with db.transaction() as conn:
            conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s", (job['id'],))
    else:
        # Existing canonical rights projection is the qualification boundary;
        # this synthetic withdrawal decision never contacts a vendor.
        original = rights.withdrawn
        monkeypatch.setattr(rights, 'withdrawn', lambda conn, cap: cap.get('id') == q['id'] or original(conn, cap))
    second = turn(studio, chat, prompt='Continue safely.', key='after-withdrawal-message').json()['turn']
    q2 = quoted(studio, request(chat, second))
    assert first['prompt'] in q2['input']['prompt'] and marker not in q2['input']['prompt']
    assert not q2['chat']['context']['job_ids']
    detail = studio['client'].get('/v1/chats/' + chat['id']).json()
    assert detail['turns'][0]['prompt'] == first['prompt']


def test_expired_context_blocks_pending_admission_and_masks_completed_descendant(studio):
    chat, _first, _q1, source = first_response(studio, answer='A source-bound remembered answer.')
    second = turn(studio, chat, prompt='Summarize that answer.', key='descendant-message').json()['turn']
    q2 = quoted(studio, request(chat, second))
    pending = turn(studio, chat, prompt='A pending dependent answer.', key='pending-dependent-message').json()['turn']
    q3 = quoted(studio, request(chat, pending))
    admitted = admit(studio, q2, 'dependent-admission');assert admitted.status_code == 202, admitted.text
    complete(studio, admitted.json(), 'A completed descendant with inherited data.')
    with db.transaction() as conn:
        conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s", (source['id'],))
    refused = admit(studio, q3, 'expired-dependent-admission')
    assert refused.status_code == 409 and refused.json()['error']['code'] == 'chat_context_unavailable'
    masked = studio['client'].get('/v1/jobs/' + admitted.json()['id']).json()
    assert masked['result'] is None and masked['output_text'] == ''
    assert masked['error']['code'] == 'chat_context_unavailable'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 2
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 0


def test_context_deadline_propagates_to_own_retention_mask(studio, monkeypatch):
    chat, _first, _q1, source = first_response(studio)
    with db.transaction() as conn:
        conn.execute('UPDATE jobs SET created_at=%s WHERE id=%s', (db.now() - timedelta(days=29, hours=23), source['id']))
        origin = jobs.get_job(conn, 'workspaceA', source['id'])
    second = turn(studio, chat, prompt='Use the still available prior answer.', key='short-deadline-message').json()['turn']
    q = quoted(studio, request(chat, second))
    assert q['chat_context_expires_at'] == chat_jobs.deadline(origin).isoformat()
    response = admit(studio, q, 'short-deadline-admission');assert response.status_code == 202, response.text
    complete(studio, response.json())
    later = db.now() + timedelta(hours=2)
    monkeypatch.setattr(retention, 'now', lambda: later)
    masked = studio['client'].get('/v1/jobs/' + response.json()['id']).json()
    assert masked['result'] is None and masked['output_text'] == ''
    assert masked['error']['code'] == 'job_content_expired'


def test_frozen_assistant_context_hash_rejects_changed_retained_bytes_before_admission(studio):
    chat, _first, _q1, source = first_response(studio)
    follow = turn(studio, chat, prompt='Use that canonical response.', key='hash-bound-followup-key').json()['turn']
    q = quoted(studio, request(chat, follow))
    with db.transaction() as conn:
        previous = conn.execute('SELECT result FROM jobs WHERE id=%s', (source['id'],)).fetchone()['result']
        conn.execute('UPDATE jobs SET output_text=%s,result=%s WHERE id=%s',
                     ('Different synthetic retained bytes.', db.jsonb({**previous, 'text': 'Different synthetic retained bytes.'}), source['id']))
    refused = admit(studio, q, 'changed-context-admission')
    assert refused.status_code == 409 and refused.json()['error']['code'] == 'chat_context_unavailable'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 1
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 0


def test_delete_chat_cancels_queued_bound_job_and_refunds_only_its_existing_hold(studio):
    chat, _first, _q1, source = first_response(studio)
    follow = turn(studio, chat, prompt='A queued follow-up.', key='queued-followup-key').json()['turn']
    q = quoted(studio, request(chat, follow))
    response = admit(studio, q, 'queued-chat-admission');assert response.status_code == 202, response.text
    with db.transaction() as conn:
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 20
    assert studio['client'].delete('/v1/chats/' + chat['id']).status_code == 200
    with db.transaction() as conn:
        cancelled = conn.execute('SELECT * FROM jobs WHERE id=%s', (response.json()['id'],)).fetchone()
        assert cancelled['state'] == 'cancelled' and cancelled['charged_credits'] == 0 and cancelled['released_credits'] == 20
        assert conn.execute('SELECT charged_credits FROM jobs WHERE id=%s', (source['id'],)).fetchone()['charged_credits'] == 20
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['held_credits'] == 0 and wallet['available_credits'] == 9980


@pytest.mark.parametrize('withdrawal', ['source_expired', 'chat_deleted'])
def test_runtime_scope_changes_after_admission_block_late_tokens_and_refund_without_publication(studio, withdrawal):
    chat, _first, _q1, source = first_response(studio)
    follow = turn(studio, chat, prompt='A response admitted before withdrawal.', key='runtime-followup-key').json()['turn']
    q = quoted(studio, request(chat, follow))
    response = admit(studio, q, 'runtime-chat-admission');assert response.status_code == 202, response.text
    ident = response.json()['id']
    with db.transaction() as conn:
        owned_job = dict(jobs.internal_job(conn, 'workspaceA', ident))
    owned_job.update(_hold_text=True, _held_chunks=[])
    assert worker.cancelled(ident) is False
    assert worker._token(ident, 'A privately held synthetic token.', job=owned_job) is True
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'", (ident,)).fetchone()['n'] == 0
        if withdrawal == 'source_expired':
            conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s", (source['id'],))
        else:
            # Authoritative scope withdrawal is checked independently of the
            # worker's cancel flag; this deliberately leaves that flag false.
            conn.execute('UPDATE chat_sessions SET deleted_at=now() WHERE id=%s', (chat['id'],))
    assert worker.cancelled(ident) is True
    assert worker._token(ident, 'THIS_LATE_TOKEN_MUST_NOT_PUBLISH', job=owned_job) is False
    assert owned_job['_held_chunks'] == []
    with db.transaction() as conn:
        worker._finish(conn, owned_job, {'text': 'THIS_LATE_RESULT_MUST_NOT_PUBLISH', 'provenance': {'synthetic': True}})
    with db.transaction() as conn:
        final = jobs.internal_job(conn, 'workspaceA', ident)
        assert final['state'] == 'cancelled' and final['charged_credits'] == 0 and final['released_credits'] == 20
        assert final['output_text'] == '' and final['result'] is None
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN ('token','result')", (ident,)).fetchone()['n'] == 0
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['held_credits'] == 0 and wallet['available_credits'] == 9980


@pytest.mark.parametrize('mode,cap', [('music', 'song-standard'), ('image', 'image-flux-klein'), ('research', 'research-brief')])
def test_multimodal_quotes_preserve_exact_prompt_without_text_history_injection(studio, mode, cap):
    chat, _first, _q1, _source = first_response(studio)
    current = 'Create a focused scene with a small boat moving through calm water.'
    response = turn(studio, chat, prompt=current, key='other-task-message-key', mode=mode, capability_id=cap)
    assert response.status_code == 201, response.text
    q = quoted(studio, request(chat, response.json()['turn'], capability_id=cap, mode=mode))
    assert q['input']['prompt'] == current and 'context' not in q['chat']


def test_approved_video_binds_original_user_turn_but_sends_only_exact_approved_prompt(studio):
    # This fixture uses bytes rather than native tokens. The binding test needs
    # room for the planning schema; other context-budget cases keep 8K.
    studio['caps'][0]['limits']={'max_input_tokens':32000,'max_output_tokens':2000}
    for cap in studio['caps']:
        if cap['mode']=='video':cap['limits']['resolution']='480p'
    parameters={'duration_seconds':1,'resolution':'480p','aspect_ratio':'16:9'}
    chat = new(studio)
    response = turn(studio, chat, prompt=VIDEO_ORIGINAL, mode='video', capability_id='video-wan22')
    assert response.status_code == 201, response.text
    message = response.json()['turn']
    plan_request = {'prompt': VIDEO_ORIGINAL, 'capability_id': 'video-wan22', 'project_id': chat['project_id'],
                    'parameters': parameters, 'chat_id': chat['id'], 'chat_turn_id': message['id']}
    planned = studio['client'].post('/v1/video-plans', headers={'Idempotency-Key': 'chat-video-original-plan'}, json=plan_request)
    assert planned.status_code == 202, planned.text
    ident = planned.json()['id']
    finish_stage(studio, ident, 'context');assert video_planning._advance(ident)
    researched = studio['client'].get('/v1/video-plans/' + ident).json()
    assert researched['state'] == 'planning', json.dumps(researched.get('error'))
    finish_stage(studio, ident, 'planner');finish_stage(studio, ident, 'critic')
    ready = studio['client'].get('/v1/video-plans/' + ident).json()
    approved_text = ready['proposal']['compiled_prompt']
    assert approved_text != VIDEO_ORIGINAL
    response = studio['client'].post('/v1/video-plans/' + ident + '/approve',
        json={'prompt': approved_text, 'draft_sha256': ready['draft_sha256']})
    assert response.status_code == 200, response.text
    approved = response.json()
    body = request(chat, message, capability_id='video-wan22', mode='video',
                   parameters=parameters, prompt=approved_text)
    body.update(video_plan_id=ident, video_approval_id=approved['approval_id'])
    q = quoted(studio, body)
    assert q['input']['prompt'] == approved_text and 'context' not in q['chat']
    assert q['chat']['prompt_sha256'] == hashlib.sha256(VIDEO_ORIGINAL.encode()).hexdigest()
    response = admit(studio, q, 'chat-video-admission');assert response.status_code == 202, response.text
    with db.transaction() as conn:
        assert conn.execute('SELECT job_id FROM chat_turns WHERE id=%s', (message['id'],)).fetchone()['job_id'] == response.json()['id']
        assert conn.execute('SELECT count(*) n FROM video_prompt_plan_stages WHERE plan_id=%s', (ident,)).fetchone()['n'] == 3


def test_chat_delete_erases_job_and_quote_content_without_mutating_route_charge_or_journals(studio):
    chat, message, quote, source = first_response(studio, prompt='Private authored message to remove.', answer='Private generated answer to remove.')
    # A shared legacy job remains outside the private-chat lifecycle.
    legacy_body = request(chat, message);legacy_body.pop('chat_id');legacy_body.pop('chat_turn_id')
    legacy_q = quoted(studio, legacy_body)
    legacy_response = admit(studio, legacy_q, 'legacy-shared-admission');assert legacy_response.status_code == 202
    complete(studio, legacy_response.json(), 'Shared legacy output remains available.')
    with db.transaction() as conn:
        before = conn.execute('SELECT * FROM jobs WHERE id=%s', (source['id'],)).fetchone()
        journals = conn.execute('SELECT * FROM journals WHERE job_id=%s ORDER BY id', (source['id'],)).fetchall()
    assert studio['client'].delete('/v1/chats/' + chat['id']).status_code == 200
    assert studio['client'].get('/v1/jobs/' + source['id']).status_code == 404
    retention.cleanup()
    with db.transaction() as conn:
        after = conn.execute('SELECT * FROM jobs WHERE id=%s', (source['id'],)).fetchone()
        erased_q = conn.execute('SELECT payload FROM quotes WHERE id=%s', (quote['id'],)).fetchone()['payload']
        assert after['payload']['input']['prompt'] == '' and after['output_text'] == '' and after['result'] is None
        assert erased_q['input']['prompt'] == ''
        assert after['payload']['route'] == before['payload']['route'] and after['charged_credits'] == before['charged_credits'] == 20
        assert conn.execute('SELECT * FROM journals WHERE job_id=%s ORDER BY id', (source['id'],)).fetchall() == journals
    legacy = studio['client'].get('/v1/jobs/' + legacy_response.json()['id']).json()
    assert legacy['result']['text'] == 'Shared legacy output remains available.'
