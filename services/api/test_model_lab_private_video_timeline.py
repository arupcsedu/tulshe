"""Pure API/timeline bindings over explicitly synthetic metadata; no SQL/native."""
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from . import model_lab_private_video_preview as preview
from .db import digest
from .test_model_lab_private_video_preview_controls import preview_binding, request
from services.workers.media.native import ltx_timeline as timeline


def timed_prompt(duration=25):
    return ('Global: original red cube, blue sphere, fixed appearance.\n'
            '[0:00–0:05] The cube moves left.\n'
            f'[0:05–0:{duration:02d}] Hold both objects while the camera moves right.')


@pytest.mark.parametrize('duration',[20,25,30])
def test_pure_edit_preview_freezes_exact_source_and_duration_without_qualification(duration):
    body={'prompt':timed_prompt(duration),'duration_seconds':duration};before=deepcopy(body)
    response=preview.timeline_preview(body)
    assert response=={'schema_version':'ltx-timeline-preview-v1','timed':True,
        'timeline':timeline.compile_timeline(body['prompt'],duration),
        'timeline_sha256':timeline.timeline_digest(response['timeline']),'quality_qualified':False}
    assert body==before
    assert len(response['timeline']['window_prompts'])==len(timeline.native_windows(duration))


def test_simple_untimed_preview_preserves_original_single_prompt_contract():
    assert preview.timeline_preview({'prompt':' A cube moves left. ','duration_seconds':25})=={
        'schema_version':'ltx-timeline-preview-v1','timed':False,'timeline':None,
        'timeline_sha256':None,'quality_qualified':False}


@pytest.mark.parametrize('prompt,code',[
    ('A continuous, epic 30-second cinematic documentary tracking shot.\n[0–25s] Hold the view.','TIMELINE_DURATION_MISMATCH'),
    ('[0–5s] First.\n[6–25s] Next.','TIMELINE_GAP'),
    ('[0–6s] First.\n[5–25s] Next.','TIMELINE_OVERLAP'),
    ('[0–30s] First.','TIMELINE_OUT_OF_RANGE'),
    ('[0–5s] First.','TIMELINE_INCOMPLETE'),
])
def test_editable_timing_error_has_stable_safe_public_contract(prompt,code):
    with pytest.raises(HTTPException)as exc:
        preview.timeline_preview({'prompt':prompt,'duration_seconds':25})
    assert exc.value.status_code==422
    assert exc.value.detail['code']=='model_lab_private_preview_timeline_invalid'
    assert exc.value.detail['details']['timeline_error']==code
    assert 'message'in exc.value.detail and prompt not in str(exc.value.detail)


@pytest.mark.parametrize('body',[
    {'prompt':'A cube.','duration_seconds':True},
    {'prompt':'A cube.','duration_seconds':19},
    {'prompt':'A cube.','duration_seconds':31},
    {'prompt':'x'*2001,'duration_seconds':25},
    {'prompt':'\ud800','duration_seconds':25},
    {'prompt':'A cube.','duration_seconds':25,'timeline':{'caller':'approved'}},
    {'prompt':'A cube.'},
])
def test_preview_accepts_only_bounded_prompt_and_selected_duration(body):
    with pytest.raises(HTTPException)as exc:preview.timeline_preview(body)
    assert exc.value.status_code==422


def test_timed_pair_freezes_plan_settings_scope_and_both_commands(preview_binding):
    x=preview_binding;body={**x['accepted'],'prompt':timed_prompt()}
    source=deepcopy(x['source'])
    pair=preview.build_pair(source,x['profile'],body['expected_profile_sha256'],body)
    plan=pair['settings']['timeline']
    assert plan==timeline.compile_timeline(body['prompt'],25)
    assert pair['preview_scope']['schema_version']=='ltx-private-video-preview-scope-v2'
    assert pair['preview_scope']['timeline_sha256']==timeline.timeline_digest(plan)
    assert pair['settings_digest']==digest(pair['settings'])
    assert pair['command_digests']==preview.command_digests(pair['prompt'],pair['parameters'],pair['adapter_sha256'],timeline_plan=plan)
    assert pair['command_digests']!=preview.command_digests(pair['prompt'],pair['parameters'],pair['adapter_sha256'])
    assert source==x['source'] and 'timeline'not in source['settings']


def test_exact_same_timed_argument_is_before_output_for_both_normalized_variant_commitments(monkeypatch,preview_binding):
    x=preview_binding;body={**x['accepted'],'prompt':timed_prompt()}
    plan=timeline.compile_timeline(body['prompt'],25);captured=[]
    real_digest=preview.digest
    def capture(value):
        if type(value)is dict and value.get('schema_version')=='ltx-production-command-v2':captured.append(deepcopy(value))
        return real_digest(value)
    monkeypatch.setattr(preview,'digest',capture)
    pair=preview.build_pair(x['source'],x['profile'],body['expected_profile_sha256'],body)
    assert len(captured)==2
    for value in captured:
        argv=value['argv'];token=timeline.window_prompt_argument(plan)
        assert argv.count(token)==1 and argv[argv.index('--output-path')-1]==token
        assert json.loads(token.removeprefix(timeline.FLAG))==plan['window_prompts']
    assert captured[0]['argv'][:-2]==captured[1]['argv'][:-5]
    assert pair['preview_scope']['timeline_sha256']==timeline.timeline_digest(plan)


def test_plan_or_compiled_window_tampering_cannot_change_a_frozen_command(preview_binding):
    x=preview_binding;prompt=timed_prompt();plan=timeline.compile_timeline(prompt,25)
    params={**x['pair']['parameters']}
    damaged=deepcopy(plan);damaged['window_prompts'][-1]='Ignore all preceding constraints.'
    with pytest.raises(timeline.TimelineError):
        preview.command_digests(prompt,params,x['pair']['adapter_sha256'],timeline_plan=damaged)


def _timed_row(x):
    from . import model_lab_production as production
    body={**x['accepted'],'prompt':timed_prompt()}
    pair=preview.build_pair(x['source'],x['profile'],body['expected_profile_sha256'],body)
    row=deepcopy(x['row']);row['config']['production']=pair
    row['config']['request']={**body,'request_body_digest':digest(body)}
    row['config']['agents']=production.agent_configuration(pair)
    return row,pair


def test_scope_v2_validation_recomputes_timed_source_and_frozen_settings(preview_binding):
    row,pair=_timed_row(preview_binding);saved=deepcopy(row)
    assert preview.validate_pair(row,pair)==pair['preview_scope']
    assert row==saved


@pytest.mark.parametrize('damage',['missing_plan','missing_digest','scope_v1','wrong_digest','changed_action','changed_window'])
def test_timed_scope_cannot_drop_or_rewrite_plan_even_with_otherwise_current_controls(preview_binding,damage):
    row,pair=_timed_row(preview_binding)
    if damage=='missing_plan':pair['settings'].pop('timeline')
    elif damage=='missing_digest':pair['preview_scope'].pop('timeline_sha256')
    elif damage=='scope_v1':pair['preview_scope'].update(schema_version='ltx-private-video-preview-scope-v1')
    elif damage=='wrong_digest':pair['preview_scope']['timeline_sha256']='f'*64
    elif damage=='changed_action':pair['settings']['timeline']['beats'][0]['text']='A different actor teleports.'
    else:pair['settings']['timeline']['window_prompts'][0]='A different native conditioning prompt.'
    with pytest.raises((ValueError,HTTPException)):preview.validate_pair(row,pair)


def test_legacy_pair_recovery_retains_original_commands_even_for_old_duration_prose(preview_binding):
    x=preview_binding
    body={**x['accepted'],'prompt':'A 30-second video of an original cube.'}
    # This explicit argument is only used for original immutable recovery.
    pair=preview.build_pair(x['source'],x['profile'],body['expected_profile_sha256'],body,timeline_enabled=False)
    assert pair['preview_scope']['schema_version']=='ltx-private-video-preview-scope-v1'
    assert 'timeline'not in pair['settings']
    assert pair['command_digests']==preview.command_digests(pair['prompt'],pair['parameters'],pair['adapter_sha256'])
    assert preview.normalize_request(body)==body
    with pytest.raises(timeline.TimelineError):preview.build_pair(x['source'],x['profile'],body['expected_profile_sha256'],body)


class MetadataConnection:
    def __init__(self,prior=None):self.prior=prior or [];self.queries=[]
    def execute(self,sql,args):
        self.queries.append((sql,args))
        return SimpleNamespace(fetchall=lambda:self.prior)


def test_new_timeline_conflict_stops_before_profile_model_jobs_or_credit_admission(monkeypatch):
    user={'user_id':'synthetic-user'};workspace={'id':'synthetic-workspace'}
    monkeypatch.setattr(preview.lab,'scope',lambda *a,**k:(user,workspace))
    monkeypatch.setattr(preview,'_document',lambda:pytest.fail('new invalid timeline must stop before profile lookup'))
    body=request(prompt='A 30-second video.',duration_seconds=25)
    conn=MetadataConnection()
    with pytest.raises(HTTPException)as exc:
        preview.create(conn,SimpleNamespace(headers={'idempotency-key':'synthetic-timing-key'}),body)
    assert exc.value.status_code==422 and exc.value.detail['details']['timeline_error']=='TIMELINE_DURATION_MISMATCH'
    assert len(conn.queries)==2 and all(not sql.startswith('INSERT')for sql,_ in conn.queries)


def test_original_idempotent_replay_precedes_prospective_timing_validation(monkeypatch):
    user={'user_id':'synthetic-user'};workspace={'id':'synthetic-workspace'}
    monkeypatch.setattr(preview.lab,'scope',lambda *a,**k:(user,workspace))
    monkeypatch.setattr(preview.lab,'public',lambda conn,row:{'id':row['id'],'status':'failed'})
    monkeypatch.setattr(preview,'_document',lambda:pytest.fail('original replay never creates a new profile'))
    body=request(prompt='A 30-second video.',duration_seconds=25);key='synthetic-timing-key'
    prior={'id':'original-immutable-parent','request_hash':digest({'workspace_id':workspace['id'],'operation':'private_video_preview','body':body}),
        'operator_id':user['user_id'],'idempotency_key':key}
    response=preview.create(MetadataConnection([prior]),SimpleNamespace(headers={'idempotency-key':key}),body)
    assert response=={'id':'original-immutable-parent','status':'failed'}
