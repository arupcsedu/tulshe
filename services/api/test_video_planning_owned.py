"""Owned disposable-PostgreSQL fixtures only; no live sources, models or GPUs.

Root must invoke this module through tests.verification.owned_postgres. The
autouse boundary rejects the application default before the imported schema
fixture can connect. Ordinary quote/admission/ledger operations use explicitly
synthetic text/video capabilities. Structured model outputs are test values.
"""
from copy import deepcopy
from datetime import timedelta, datetime
import json
import os
from types import SimpleNamespace
import hashlib,io
from PIL import Image

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
import pytest

from .test_operations import environment
from . import assets, billing, config, db, jobs, notifications, retention, routing, safety
from . import video_planning as planning
from .video_planning_api import router
from services.research import video_grounding
from services.research.test_video_grounding import fixture_grounding_packet

ORIGINAL = 'Create a video of D-Day fighting at Omaha Beach. No modern vehicles.'


@pytest.fixture(autouse=True)
def _owned_database_boundary():
    supplied = os.getenv('DATABASE_URL')
    if not supplied:
        pytest.skip('Run only through the explicit owned_postgres wrapper.')
    given = conninfo_to_dict(supplied)
    configured = conninfo_to_dict(config.DATABASE_URL)
    for value in (given, configured):
        assert value.get('host') == '127.0.0.1'
        assert value.get('port') not in {None, '', '55432', '5432'}
        assert value.get('user') == value.get('dbname') == 'cpu_qa'
    assert given == configured, 'Set owned DATABASE_URL before importing app/test modules.'


def _capability(ident, mode, route, price, limits):
    return {'id': ident, 'model_id': ident, 'name': 'Explicit synthetic planning fixture',
        'label': 'Explicit synthetic planning fixture', 'mode': mode, 'route': route,
        'release_id': 'video-planning-owned-fixture-v1', 'price_credits': price,
        'available': True, 'readiness': 'dev_ready', 'qualified': False,
        'environment_profile': 'cpu-dev', 'limits': limits if mode=='text' else{**limits,'resolution':'480p'},
        'parameters': {'max_output_tokens': {'type': 'integer', 'minimum': 1, 'maximum': 2000, 'default': 512}}
            if mode == 'text' else {'duration_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 30, 'default': 1}},
        'languages': ['en'], 'inputs': ['text'], 'outputs': ['text' if mode == 'text' else 'video'],
        'external': False, 'paid_only': False, 'retention_days': 30,
        'cancel_terms': routing.CANCEL_TERMS, 'partial_terms': routing.PARTIAL_TERMS}


@pytest.fixture
def world(environment, monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')
    monkeypatch.setenv('TULSHE_MODEL_PREPARATION_ENABLED', '0')
    monkeypatch.setattr(planning, 'TEXT_CAPABILITY', 'text-standard')
    monkeypatch.setattr(planning, 'TEXT_ROUTES', {'fixture-vllm'})
    monkeypatch.setattr(safety, 'scan', lambda *_a, **_k: safety.Decision('allow', 'synthetic_fixture', 'policy-v1', 'scanner-v1', True))
    monkeypatch.setattr(notifications, 'service', lambda: SimpleNamespace(enqueue_job_state=lambda *_a, **_k: None))
    capabilities = [
        _capability('text-standard', 'text', 'fixture-vllm', 20, {'max_input_tokens': 32000, 'max_output_tokens': 2000}),
        _capability('video-wan22', 'video', 'native-codec-fixture', 225, {'max_duration_seconds': 30}),
        _capability('video-ltx25', 'video', 'native-codec-fixture', 225, {'max_duration_seconds': 30}),
    ]
    def feed(*_a, **_kw):
        return {'schema_version': '1.0.0', 'price_version': config.PRICE_VERSION,
            'environment_profile': 'cpu-dev', 'deployment_profile': 'two-a100',
            'capabilities': deepcopy(capabilities), 'routing': routing.preview(capabilities)}
    monkeypatch.setattr(jobs, 'capabilities', feed)
    packet = fixture_grounding_packet()
    captures = []
    def capture(context, **_kw):
        captures.append(deepcopy(context))
        return deepcopy(packet)
    monkeypatch.setattr(video_grounding, 'ground_context', capture)
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('planning_project','workspaceA','Planning fixture'),('foreign_project','workspaceB','Foreign fixture')")
        billing.grant(conn, 'workspaceA', 'allowance', 10000, 'planning-owned-fixture')
        image=io.BytesIO();Image.new('RGB',(64,64),'navy').save(image,format='PNG');raw=image.getvalue()
        for ident, workspace, project in [('imageA', 'workspaceA', 'planning_project'), ('imageB', 'workspaceB', 'foreign_project')]:
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready','synthetic.png','image/png',%s,%s,%s,%s,now()+interval '1 day')", (ident, workspace, project, len(raw), hashlib.sha256(raw).hexdigest(), workspace+'/'+ident, db.jsonb({'width':64,'height':64,'full_decode':True})))
            target=assets.path_for({'object_key':workspace+'/'+ident});target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
        initial = billing.credits(conn, 'workspaceA', 'creator')['available_credits']
    app = FastAPI();app.include_router(router)
    client = TestClient(app)
    yield {**environment, 'client': client, 'packet': packet, 'captures': captures,
           'initial': initial, 'monkeypatch': monkeypatch}
    client.close()


def request(**changes):
    return {'prompt': ORIGINAL, 'capability_id': 'video-wan22', 'project_id': 'planning_project',
            'parameters': {'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 1}, 'master_offset_ms': 0, **changes}


def create(env, *, body=None, key='planning-original-key'):
    return env['client'].post('/v1/video-plans', headers={**env['headers'](), 'Idempotency-Key': key}, json=body or request())


def status(env, ident):
    response = env['client'].get('/v1/video-plans/'+ident, headers=env['headers']())
    assert response.status_code == 200, response.text
    return response.json()


def row(ident):
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM video_prompt_plans WHERE id=%s', (ident,)).fetchone()


def counts(ident):
    with db.transaction() as conn:
        return {'stages': conn.execute('SELECT count(*) n FROM video_prompt_plan_stages WHERE plan_id=%s', (ident,)).fetchone()['n'],
                'jobs': conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'],
                'quotes': conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']}


def output(env, ident, stage, verdict='pass'):
    payload = row(ident)['payload']
    if stage == 'context':
        return {'kind': 'factual', 'entities': ['D-Day', 'Omaha Beach'], 'research_queries': ['D-Day Omaha Beach landings'],
            'user_constraints': ['No modern vehicles'], 'explicit_alternate_history': False, 'uncertainties': []}
    if stage in {'planner', 'repair'}:
        fact = payload['grounding']['facts'][0]['id']
        return {'selected_fact_ids': [fact], 'creative_choices': [{'id': 'camera_1', 'text': 'Proposed low tracking camera.'}],
            'scenes': [{'index': 0, 'duration_seconds': 1,
                'description': 'American infantry fights through the surf toward Omaha Beach in 1944. A low camera follows the group.',
                'fact_ids': [fact], 'creative_choice_ids': ['camera_1']}], 'corrections': [], 'unresolved_questions': []}
    return {'verdict': verdict, 'issues': [] if verdict == 'pass' else
        [{'code': 'incoherent_scene', 'message': 'Use one consistent camera direction.', 'scene_index': 0}],
        'checked_fact_ids': [fact['id'] for fact in payload['proposal']['verified_facts']]}


def finish_stage(env, ident, stage, *, verdict='pass', malformed=None):
    """Admit a real fixture job, then supply synthetic output and settle once."""
    assert planning._advance(ident) is True
    with db.transaction() as conn:
        saved = conn.execute('SELECT job_id FROM video_prompt_plan_stages WHERE plan_id=%s AND stage=%s', (ident, stage)).fetchone()
        assert saved
        job = conn.execute('SELECT * FROM jobs WHERE id=%s', (saved['job_id'],)).fetchone()
        assert job['state'] == 'queued' and job['payload']['route'] == 'fixture-vllm'
        assert job['payload']['retention_days'] == 1
    original_counts = counts(ident)
    assert planning._advance(ident) is False
    assert counts(ident) == original_counts  # A poll never repeats the model admission.
    text = malformed if malformed is not None else json.dumps(output(env, ident, stage, verdict))
    with db.transaction() as conn:
        conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s', (text, job['id']))
        jobs.terminal(conn, 'workspaceA', job['id'], 'completed', 20,
            result={'text': text, 'provenance': {'synthetic': True, 'engine': 'owned-planning-output-fixture'}})
    assert planning._advance(ident) is True
    return job


def ready(env, *, repair=False, body=None):
    created = create(env, body=body);assert created.status_code == 202, created.text
    ident = created.json()['id']
    finish_stage(env, ident, 'context')
    assert planning._advance(ident) is True  # One bounded source capture, no model admission.
    assert len(env['captures']) == 1
    finish_stage(env, ident, 'planner')
    finish_stage(env, ident, 'critic', verdict='revise' if repair else 'pass')
    if repair:
        finish_stage(env, ident, 'repair')
        finish_stage(env, ident, 'finalcritic')
    value = status(env, ident)
    assert value['state'] == 'ready' and value['approved_prompt'] is None
    assert value['budget']['model_calls_used'] == (5 if repair else 3)
    return value


def approve(env, value, prompt=None):
    return env['client'].post('/v1/video-plans/'+value['id']+'/approve', headers=env['headers'](),
        json={'prompt': prompt if prompt is not None else value['proposal']['compiled_prompt'], 'draft_sha256': value['draft_sha256']})


def quote_body(value):
    return {'project_id': value['project_id'], 'capability_id': value['capability_id'],
        'input': {'prompt': value['approved_prompt'], 'asset_ids': []}, 'parameters': {'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 1},
        'mode_group': 'video', 'task_type': 'video', 'difficulty': 'standard', 'selection': 'explicit',
        'video_plan_id': value['id'], 'video_approval_id': value['approval_id']}


def quote(body):
    with db.transaction() as conn:
        workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        return jobs.quote(conn, workspace, {'user_id': 'owner'}, body)


def test_owned_create_is_idempotent_scoped_and_reserves_no_video_credits(world):
    assert world['client'].post('/v1/video-plans', json=request()).status_code == 401
    first = create(world);assert first.status_code == 202, first.text
    value = first.json();assert value['state'] == 'queued'
    assert create(world).json()['id'] == value['id']
    assert create(world, body=request(prompt=ORIGINAL+' Show the surf.')).status_code == 409
    foreign = world['headers']('other', 'workspaceB')
    assert world['client'].get('/v1/video-plans/'+value['id'], headers=foreign).status_code == 404
    assert world['client'].post('/v1/video-plans/'+value['id']+'/approve', headers=foreign,
        json={'prompt': 'Copied', 'draft_sha256': value['draft_sha256']}).status_code == 404
    assert counts(value['id']) == {'stages': 0, 'jobs': 0, 'quotes': 0}
    with db.transaction() as conn:
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 0


def test_owned_source_scope_and_per_user_active_plan_bound(world):
    assert create(world, body=request(reference_asset_id='imageB')).status_code == 422
    first = create(world, body=request(reference_asset_id='imageA'))
    assert first.status_code == 202
    assert create(world, key='second-original-key').status_code == 202
    assert create(world, key='third-original-key').status_code == 409
    assert world['captures'] == []


def test_owned_planner_critic_ready_has_no_video_until_explicit_approval(world):
    value = ready(world)
    assert value['proposal']['requires_user_approval'] is True and value['quality_qualified'] is False
    assert value['critic']['verdict'] == 'pass'
    assert value['budget']['charged_credits'] == 60 and value['budget']['reserved_credits'] == 0
    with pytest.raises(HTTPException) as failure:
        quote({**quote_body(value), 'input': {'prompt': value['proposal']['compiled_prompt'], 'asset_ids': []}})
    assert failure.value.status_code == 422
    approved = approve(world, value);assert approved.status_code == 200, approved.text
    accepted = approved.json();assert accepted['state'] == 'approved'
    assert accepted['approved_prompt'] == value['proposal']['compiled_prompt']
    assert counts(value['id']) == {'stages': 3, 'jobs': 3, 'quotes': 3}


def test_owned_auto_video_task_without_mode_group_cannot_bypass_plan_approval(world):
    body = {'project_id': 'planning_project', 'capability_id': 'auto',
        'input': {'prompt': 'American infantry fights and moves toward the beach.', 'asset_ids': []},
        'parameters': {'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 1}, 'task_type': 'video', 'difficulty': 'standard', 'selection': 'auto'}
    # routing.resolve infers the video group from task_type even without the
    # optional mode_group field. That spelling must retain the approval gate.
    with pytest.raises(HTTPException) as failure:
        quote(body)
    assert failure.value.status_code == 422
    assert failure.value.detail['code'] == 'video_plan_required'
    with db.transaction() as conn:
        for name in ('video_prompt_plans', 'video_prompt_plan_stages', 'quotes', 'jobs'):
            assert conn.execute('SELECT count(*) n FROM '+name).fetchone()['n'] == 0
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 0
        assert billing.credits(conn, 'workspaceA', 'creator')['available_credits'] == world['initial']
    assert world['captures'] == []


def test_owned_approved_quote_and_job_recovery_preserve_exact_input_and_one_charge(world):
    value = ready(world);response = approve(world, value);assert response.status_code == 200
    accepted = response.json();body = quote_body(accepted)
    q = quote(body);assert quote(body)['id'] == q['id']
    assert q['input']['prompt'] == accepted['approved_prompt']
    assert q['video_planning']['original_prompt'] == ORIGINAL
    with db.transaction() as conn:
        workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        first = jobs.admit(conn, workspace, {'user_id': 'owner'}, q['id'], 'one-video-admission-key')
    with db.transaction() as conn:
        workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        assert jobs.admit(conn, workspace, {'user_id': 'owner'}, q['id'], 'one-video-admission-key')['id'] == first['id']
        assert jobs.admit(conn, workspace, {'user_id': 'owner'}, q['id'], 'different-ack-recovery-key')['id'] == first['id']
        jobs.terminal(conn, 'workspaceA', first['id'], 'completed', 225,
            result={'text': 'Synthetic video acceptance fixture; no media was generated.', 'provenance': {'synthetic': True}})
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['available_credits'] == world['initial'] - 60 - 225 and wallet['held_credits'] == 0
        assert conn.execute('SELECT count(*) n FROM jobs WHERE quote_id=%s', (q['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM journals WHERE job_id=%s', (first['id'],)).fetchone()['n'] == 2
    assert counts(value['id']) == {'stages': 3, 'jobs': 4, 'quotes': 4}


def test_owned_one_repair_plus_one_explicit_edit_critic_is_bounded_to_six_passes(world):
    value = ready(world, repair=True)
    edited = value['proposal']['compiled_prompt']+' Use a muted documentary palette.'
    response = approve(world, value, edited);assert response.status_code == 200, response.text
    assert response.json()['state'] == 'critiquing'
    assert approve(world, value, edited).status_code == 200  # Same explicit intent is recovered.
    assert approve(world, value, edited+' Another change.').status_code == 409
    finish_stage(world, value['id'], 'approval_critic')
    final = status(world, value['id'])
    assert final['state'] == 'approved' and final['approved_prompt'] == edited
    assert final['budget']['model_calls_used'] == 6
    assert final['budget']['charged_credits'] == 120 and final['budget']['reserved_credits'] == 0
    assert planning._advance(value['id']) is False
    assert counts(value['id']) == {'stages': 6, 'jobs': 6, 'quotes': 6}


def test_owned_final_critic_failure_blocks_without_a_second_repair(world):
    created = create(world);assert created.status_code == 202;ident = created.json()['id']
    finish_stage(world, ident, 'context');assert planning._advance(ident)
    finish_stage(world, ident, 'planner');finish_stage(world, ident, 'critic', verdict='revise')
    finish_stage(world, ident, 'repair');finish_stage(world, ident, 'finalcritic', verdict='revise')
    value = status(world, ident)
    assert value['state'] == 'blocked' and value['budget']['model_calls_used'] == 5
    assert planning._advance(ident) is False
    assert value['approved_prompt'] is None


def test_owned_repair_publishes_no_stale_critic_when_captured_fact_selection_changes(world):
    created = create(world);assert created.status_code == 202;ident = created.json()['id']
    finish_stage(world, ident, 'context');assert planning._advance(ident)
    finish_stage(world, ident, 'planner');finish_stage(world, ident, 'critic', verdict='revise')
    previous = status(world, ident);old_fact = previous['proposal']['verified_facts'][0]['id']
    replacement = next(f['id'] for f in row(ident)['payload']['grounding']['facts'] if f['id'] != old_fact and '1944' in f['quote'])
    revised = output(world, ident, 'repair')
    revised['selected_fact_ids'] = [replacement];revised['scenes'][0]['fact_ids'] = [replacement]
    finish_stage(world, ident, 'repair', malformed=json.dumps(revised))
    pending = status(world, ident)
    assert pending['state'] == 'critiquing' and pending['critic'] is None
    assert [f['id'] for f in pending['proposal']['verified_facts']] == [replacement]
    with db.transaction() as conn:
        stored = conn.execute("SELECT j.output_text FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s AND s.stage='critic'", (ident,)).fetchone()
        assert json.loads(stored['output_text'])['checked_fact_ids'] == [old_fact]
    finish_stage(world, ident, 'finalcritic')
    checked = status(world, ident);assert checked['state'] == 'ready'
    edited = checked['proposal']['compiled_prompt']+' Keep consistent lighting.'
    assert approve(world, checked, edited).status_code == 200
    finish_stage(world, ident, 'approval_critic')
    final = status(world, ident)
    assert final['state'] == 'approved' and final['approved_prompt'] == edited
    assert final['budget']['model_calls_used'] == 6 and counts(ident)['jobs'] == 6


def test_owned_stale_draft_source_and_duration_changes_cannot_reuse_approval(world):
    value = ready(world)
    response = world['client'].post('/v1/video-plans/'+value['id']+'/approve', headers=world['headers'](),
        json={'prompt': value['proposal']['compiled_prompt'], 'draft_sha256': 'f' * 64})
    assert response.status_code == 409
    accepted = approve(world, value).json();body = quote_body(accepted)
    for changed in [dict(body, parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 2}),
                    dict(body, parameters={'resolution':'720p','aspect_ratio':'16:9','duration_seconds': 1}),
                    dict(body, parameters={'resolution':'480p','aspect_ratio':'9:16','duration_seconds': 1}),
                    dict(body, capability_id='video-ltx25'),
                    dict(body, input={**body['input'], 'reference_asset_id': 'imageA'}),
                    dict(body, input={**body['input'], 'prompt': body['input']['prompt']+' Another scene.'})]:
        with pytest.raises(HTTPException) as failure:
            quote(changed)
        assert failure.value.status_code == 409
    assert counts(value['id'])['quotes'] == 3


def test_owned_failed_model_output_and_lost_source_capture_never_repeat_inference(world):
    created = create(world);assert created.status_code == 202;ident = created.json()['id']
    finish_stage(world, ident, 'context', malformed='not JSON')
    assert status(world, ident)['state'] == 'blocked'
    before = counts(ident);assert planning._advance(ident) is False;assert counts(ident) == before
    second = create(world, key='source-uncertainty-key').json();other = second['id']
    finish_stage(world, other, 'context')
    with db.transaction() as conn:
        value = conn.execute('SELECT payload FROM video_prompt_plans WHERE id=%s', (other,)).fetchone()['payload']
        value['research_claim'] = {'token': 'original-capture-token', 'at': 1}
        conn.execute('UPDATE video_prompt_plans SET payload=%s WHERE id=%s', (db.jsonb(value), other))
    assert planning._advance(other) is False
    assert status(world, other)['state'] == 'uncertain'
    assert world['captures'] == []


def test_owned_expiry_erases_plan_evidence_and_normal_retention_erases_stage_copies(world, monkeypatch):
    # Exercise genuine expired-quote erasure. Do not disable the immutable
    # accepted-quote trigger merely because the fixture ages job timestamps.
    historical_clock = db.now() - timedelta(days=2)
    monkeypatch.setattr(jobs, 'now', lambda: historical_clock)
    value = ready(world);ident = value['id']
    with db.transaction() as conn:
        conn.execute("UPDATE video_prompt_plans SET expires_at=now()-interval '1 second' WHERE id=%s", (ident,))
        assert planning.erase_expired(conn) == 1
        stored = conn.execute('SELECT payload,state FROM video_prompt_plans WHERE id=%s', (ident,)).fetchone()
        assert stored['state'] == 'expired' and stored['payload']['content_removed'] is True
        assert stored['payload']['proposal'] is None and 'grounding' not in stored['payload']
        assert ORIGINAL not in json.dumps(stored['payload'])
        conn.execute("UPDATE jobs SET created_at=now()-interval '2 days'")
    assert approve(world, value).status_code == 409
    result = retention.cleanup();assert result['jobs'] == 3
    with db.transaction() as conn:
        for job in conn.execute('SELECT payload,output_text,result FROM jobs').fetchall():
            assert job['payload']['content_removed'] is True and job['payload']['input']['prompt'] == ''
            assert job['output_text'] == '' and job['result'] is None
        assert conn.execute('SELECT count(*) n FROM journals').fetchone()['n'] == 7  # One fixture grant plus3reserve/settle pairs.


@pytest.mark.parametrize('expiration', ['plan_ttl', 'source_expired', 'source_invalid'])
def test_owned_expired_plan_read_and_idempotent_create_redact_before_cleanup(world, expiration):
    """Access expiry holds even when the physical erasure worker has not run."""
    value = ready(world);accepted = approve(world, value)
    assert accepted.status_code == 200 and accepted.json()['state'] == 'approved'
    original_approved = accepted.json()['approved_prompt']
    ident = value['id'];original_counts = counts(ident)
    with db.transaction() as conn:
        if expiration == 'plan_ttl':
            conn.execute("UPDATE video_prompt_plans SET expires_at=now()-interval '1 second' WHERE id=%s", (ident,))
        else:
            payload = conn.execute('SELECT payload FROM video_prompt_plans WHERE id=%s', (ident,)).fetchone()['payload']
            source = payload['grounding']['sources'][0]
            if expiration == 'source_expired':
                source['captured_at'] = (db.now() - timedelta(days=8)).isoformat()
                source['expires_at'] = (db.now() - timedelta(days=1)).isoformat()
            else:
                source['expires_at'] = 'invalid-retention-deadline'
            payload['grounding']['evidence_sha256'] = video_grounding.digest({
                key: item for key, item in payload['grounding'].items() if key != 'evidence_sha256'})
            conn.execute('UPDATE video_prompt_plans SET payload=%s WHERE id=%s', (db.jsonb(payload), ident))
        retained = conn.execute('SELECT payload FROM video_prompt_plans WHERE id=%s', (ident,)).fetchone()['payload']
        assert retained['request']['prompt'] == ORIGINAL and retained['proposal'] is not None
        assert retained['approved_prompt'] == original_approved

    def assert_redacted(public):
        assert public['state'] == 'expired'
        assert public['original_prompt'] == '[Expired video draft]'
        assert public['proposal'] is public['critic'] is None and public['stages'] == []
        assert public['approved_prompt'] is public['approval_id'] is public['approved_at'] is None
        assert public['error']['code'] == 'video_plan_expired'
        assert public['id'] == ident and public['draft_sha256'] == value['draft_sha256']
        assert public['budget']['model_calls_used'] == 3 and public['budget']['charged_credits'] == 60
        serialized = json.dumps(public)
        assert ORIGINAL not in serialized and original_approved not in serialized
        for fact in value['proposal']['verified_facts']:
            assert fact['quote'] not in serialized

    assert_redacted(status(world, ident))
    recovered = create(world)
    assert recovered.status_code == 202
    assert_redacted(recovered.json())
    assert counts(ident) == original_counts
    # The preceding HTTP checks did not invoke or rely on physical erasure.
    assert row(ident)['payload']['proposal'] is not None
    with db.transaction() as conn:
        conn.execute("UPDATE video_prompt_plans SET expires_at=now()-interval '1 second' WHERE id=%s", (ident,))
        assert planning.erase_expired(conn) == 1
    assert row(ident)['payload']['content_removed'] is True
    assert_redacted(status(world, ident))
    assert_redacted(create(world).json())
    assert counts(ident) == original_counts


def test_owned_cancel_closes_queued_stage_without_generating_video(world):
    created = create(world);assert created.status_code == 202;value = created.json();ident = value['id']
    assert planning._advance(ident) is True
    response = world['client'].post('/v1/video-plans/'+ident+'/cancel', headers=world['headers']())
    assert response.status_code == 200 and response.json()['state'] == 'cancelled'
    assert planning._advance(ident) is False
    with db.transaction() as conn:
        job = conn.execute('SELECT state,charged_credits,released_credits FROM jobs').fetchone()
        assert job == {'state': 'cancelled', 'charged_credits': 0, 'released_credits': 20}
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 0
    assert world['captures'] == []


def test_owned_expiry_cancels_queued_stage_and_refunds_once_without_future_work(world):
    created = create(world);assert created.status_code == 202
    ident = created.json()['id'];assert planning._advance(ident) is True
    with db.transaction() as conn:
        stage = conn.execute('SELECT job_id FROM video_prompt_plan_stages WHERE plan_id=%s', (ident,)).fetchone()
        job_id = stage['job_id']
        assert conn.execute('SELECT state,charge_state FROM jobs WHERE id=%s', (job_id,)).fetchone() == {
            'state': 'queued', 'charge_state': 'reserved'}
        assert billing.credits(conn, 'workspaceA', 'creator')['held_credits'] == 20
        conn.execute("UPDATE video_prompt_plans SET expires_at=now()-interval '1 second' WHERE id=%s", (ident,))
        assert planning.erase_expired(conn) == 1
        assert planning.erase_expired(conn) == 0  # The same expiry cannot refund twice.
        job = conn.execute('SELECT state,charge_state,charged_credits,released_credits,cancel_requested FROM jobs WHERE id=%s', (job_id,)).fetchone()
        assert job == {'state': 'cancelled', 'charge_state': 'released', 'charged_credits': 0,
                       'released_credits': 20, 'cancel_requested': True}
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['held_credits'] == 0 and wallet['available_credits'] == world['initial']
        journals = conn.execute('SELECT kind FROM journals WHERE job_id=%s ORDER BY kind', (job_id,)).fetchall()
        assert len(journals) == 2 and {entry['kind'] for entry in journals} == {'reserve', 'release'}
        assert conn.execute('SELECT done FROM outbox WHERE job_id=%s', (job_id,)).fetchone()['done'] is True
    assert row(ident)['payload']['content_removed'] is True
    assert status(world, ident)['state'] == 'expired'
    before = counts(ident)
    assert planning._advance(ident) is False and counts(ident) == before == {'stages': 1, 'jobs': 1, 'quotes': 1}
    assert world['captures'] == []


def _admitted_retention_case(world, *, retention_days=None):
    value = ready(world)
    accepted = approve(world, value).json()
    if retention_days is not None:
        with db.transaction() as conn:
            conn.execute("UPDATE workspaces SET retention_days=%s WHERE id='workspaceA'", (retention_days,))
    body = quote_body(accepted);q = quote(body)
    with db.transaction() as conn:
        workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        job = jobs.admit(conn, workspace, {'user_id': 'owner'}, q['id'], 'retained-video-admission')
    return accepted, q, job, body


def _after_approval_deadline(monkeypatch, ident):
    instant = row(ident)['expires_at'] + timedelta(seconds=1)
    monkeypatch.setattr(planning, 'now', lambda: instant)
    monkeypatch.setattr(retention, 'now', lambda: instant)
    return instant


def test_owned_approved_admitted_plan_outlives_draft_ttl_without_renewing_approval(world, monkeypatch):
    accepted, q, job, body = _admitted_retention_case(world)
    ident = accepted['id'];before = counts(ident);deadline = row(ident)['expires_at']
    _after_approval_deadline(monkeypatch, ident)
    for phase in ('processing', 'completed'):
        with db.transaction() as conn:
            if phase == 'processing':
                conn.execute("UPDATE jobs SET state='processing' WHERE id=%s", (job['id'],))
            else:
                jobs.terminal(conn, 'workspaceA', job['id'], 'completed', 225,
                    result={'text': 'Synthetic retained video fixture; no media generated.', 'provenance': {'synthetic': True}})
            assert planning.erase_expired(conn) == 0
        public = status(world, ident)
        assert public['state'] == 'approved' and public['proposal'] == accepted['proposal']
        assert public['approved_prompt'] == accepted['approved_prompt']
        assert public['expires_at'] == deadline.isoformat() and deadline <= planning.now()
        assert row(ident)['expires_at'] == deadline and not row(ident)['payload'].get('content_removed')
    assert approve(world, accepted).status_code == 409
    with db.transaction() as conn:
        workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        with pytest.raises(HTTPException) as rejected:
            planning.assert_for_quote(conn, workspace, {'user_id': 'owner'}, body)
        assert rejected.value.detail['code'] == 'video_plan_not_approved'
    with pytest.raises(HTTPException):
        quote(body)
    recovered = create(world)
    assert recovered.status_code == 202 and recovered.json()['proposal'] == accepted['proposal']
    assert counts(ident) == before


def test_owned_quote_without_admitted_video_does_not_extend_plan_content(world, monkeypatch):
    accepted = approve(world, ready(world)).json();q = quote(quote_body(accepted))
    _after_approval_deadline(monkeypatch, accepted['id'])
    assert status(world, accepted['id'])['state'] == 'expired'
    with db.transaction() as conn:
        assert planning.erase_expired(conn) == 1
        assert conn.execute('SELECT count(*) n FROM jobs WHERE quote_id=%s', (q['id'],)).fetchone()['n'] == 0
    assert row(accepted['id'])['payload']['content_removed'] is True


def test_owned_admitted_job_retention_deadline_still_erases_approved_plan(world, monkeypatch):
    accepted, _q, job, _body = _admitted_retention_case(world, retention_days=1)
    with db.transaction() as conn:
        stored = conn.execute('SELECT * FROM jobs WHERE id=%s', (job['id'],)).fetchone()
    assert stored['payload']['retention_days'] == 1
    instant = stored['created_at'] + timedelta(days=1, seconds=1)
    assert min(datetime.fromisoformat(source['expires_at']) for source in row(accepted['id'])['payload']['grounding']['sources']) > instant
    monkeypatch.setattr(planning, 'now', lambda: instant);monkeypatch.setattr(retention, 'now', lambda: instant)
    assert status(world, accepted['id'])['state'] == 'expired'
    with db.transaction() as conn:
        assert planning.erase_expired(conn) == 1
    assert row(accepted['id'])['payload']['content_removed'] is True


def test_owned_evidence_expiry_wins_over_fresh_admitted_job_retention(world, monkeypatch):
    accepted, _q, job, _body = _admitted_retention_case(world)
    packet = row(accepted['id'])['payload']['grounding']
    instant = min(datetime.fromisoformat(source['expires_at']) for source in packet['sources']) + timedelta(seconds=1)
    monkeypatch.setattr(planning, 'now', lambda: instant);monkeypatch.setattr(retention, 'now', lambda: instant)
    with db.transaction() as conn:
        stored = conn.execute('SELECT * FROM jobs WHERE id=%s', (job['id'],)).fetchone()
        assert not retention.expired(stored)
        assert planning.erase_expired(conn) == 1
    assert status(world, accepted['id'])['proposal'] is None
    assert row(accepted['id'])['payload']['content_removed'] is True


@pytest.mark.parametrize('changed', ['approval_id', 'approved_prompt', 'proposal_hash', 'settings', 'job_content_removed', 'failed_plan'])
def test_owned_retained_plan_requires_exact_approval_and_unremoved_job(world, monkeypatch, changed):
    accepted, _q, job, _body = _admitted_retention_case(world)
    ident = accepted['id'];_after_approval_deadline(monkeypatch, ident)
    with db.transaction() as conn:
        stored = conn.execute('SELECT * FROM video_prompt_plans WHERE id=%s', (ident,)).fetchone()
        payload = deepcopy(stored['payload'])
        if changed == 'job_content_removed':
            current = conn.execute('SELECT payload FROM jobs WHERE id=%s', (job['id'],)).fetchone()['payload']
            conn.execute('UPDATE jobs SET payload=%s WHERE id=%s', (db.jsonb(retention.erased_payload(current)), job['id']))
        elif changed == 'failed_plan':
            conn.execute("UPDATE video_prompt_plans SET state='failed' WHERE id=%s", (ident,))
        else:
            if changed == 'proposal_hash':payload['proposal']['proposal_sha256'] = 'f'*64
            elif changed == 'settings':payload['settings']['duration_seconds'] = 2
            else:payload[changed] = 'changed'
            conn.execute('UPDATE video_prompt_plans SET payload=%s WHERE id=%s', (db.jsonb(payload), ident))
        assert planning.erase_expired(conn) == 1
    assert row(ident)['payload']['content_removed'] is True
    assert status(world, ident)['state'] == 'expired'


@pytest.mark.parametrize('removed', ['project_archive', 'project_delete', 'account_delete', 'membership'])
def test_owned_admitted_plan_retention_does_not_extend_removed_private_access(world, monkeypatch, removed):
    accepted, _q, _job, _body = _admitted_retention_case(world)
    ident = accepted['id'];_after_approval_deadline(monkeypatch, ident)
    with db.transaction() as conn:
        if removed == 'project_archive':conn.execute("UPDATE projects SET is_archived=true WHERE id='planning_project'")
        elif removed == 'project_delete':conn.execute("UPDATE projects SET archived=true WHERE id='planning_project'")
        elif removed == 'account_delete':conn.execute("UPDATE users SET deleted_at=now() WHERE id='owner'")
        else:conn.execute("DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='owner'")
        assert planning.erase_expired(conn) == 1
    assert row(ident)['payload']['content_removed'] is True


def test_owned_retention_scan_rotates_past_kept_drafts_to_erase_later_expired_content(world):
    # Pure maintenance fixtures: no planner/model admissions, jobs or charges.
    value = create(world).json();stored = row(value['id'])
    with db.transaction() as conn:
        conn.execute("UPDATE video_prompt_plans SET expires_at=now()+interval '1 hour',updated_at=now()-interval '1 day' WHERE id=%s", (value['id'],))
        for index in range(10):
            conn.execute('INSERT INTO video_prompt_plans(id,workspace_id,user_id,project_id,idempotency_key,request_hash,state,payload,expires_at,updated_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now()+interval \'1 hour\',now()-interval \'1 day\')',
                ('maintenance_'+str(index),stored['workspace_id'],stored['user_id'],stored['project_id'],'maintenance_'+str(index),stored['request_hash'],'queued',db.jsonb(stored['payload'])))
        conn.execute('INSERT INTO video_prompt_plans(id,workspace_id,user_id,project_id,idempotency_key,request_hash,state,payload,expires_at,updated_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now()-interval \'1 second\',now())',
            ('maintenance_expired',stored['workspace_id'],stored['user_id'],stored['project_id'],'maintenance_expired',stored['request_hash'],'blocked',db.jsonb(stored['payload'])))
        assert planning.erase_expired(conn) == 0
        assert planning.erase_expired(conn) == 1
        assert conn.execute("SELECT payload->>'content_removed' removed FROM video_prompt_plans WHERE id='maintenance_expired'").fetchone()['removed'] == 'true'
    assert counts(value['id']) == {'stages': 0, 'jobs': 0, 'quotes': 0}
