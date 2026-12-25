"""Inert CPU API/constructor checks; no DB, GPUs, models or real approvals."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from . import model_lab_private_video_preview as preview, model_lab_production as production
from . import model_lab_production_jobs as media
from .db import digest,now
from .test_model_lab_private_video_preview_controls import preview_binding,request
from .test_model_lab_private_video_timeline import timed_prompt
from services.model_lab import production_orchestrator as orchestrator

UUID='GPU-12345678-1234-1234-1234-123456789abc'


def source4(x):
    source=deepcopy(x['source']);source['runtime'].update(physical_device=4,gpu_uuid=UUID)
    return source


def timed4(x):
    body={**x['accepted'],'prompt':timed_prompt()}
    source=source4(x);source['base']=production.lab.base_pins()
    pair=preview.build_pair(source,x['profile'],body['expected_profile_sha256'],body)
    row=deepcopy(x['row']);row['config'].update(production=pair,runtime=deepcopy(pair['runtime']),
        request={**body,'request_body_digest':digest(body)},agents=production.agent_configuration(pair),
        base=production.lab.base_pins(),agent_capability_id='text-qwen35-9b')
    row['config']['private_video_preview']['source_pair_identity_sha256']=digest(source)
    # Real admission owns this exact policy; the fixture claims no SQL grant.
    row['config']['policy']={'purpose':'noncommercial_research','production_eligible':False,
        'quality_qualified':False,'release_qualified':False,'devices':[4],'agent_call_limit':9}
    row['config']['parameters']=deepcopy(pair['budgets'])
    return row,pair


def test_explicit_gpu4_timed_pair_preserves_controls_and_uses_real_gpu_media_routing(preview_binding):
    row,pair=timed4(preview_binding);saved=deepcopy(row)
    assert preview.validate_pair(row,pair)['schema_version']=='ltx-private-video-preview-scope-v2'
    assert pair['runtime']['physical_device']==4 and pair['runtime']['gpu_uuid']==UUID
    assert pair['budgets']['max_credits']==630 and pair['quality_qualified']is False
    for variant in ['baseline','candidate']:
        cap=media._cap(row,pair,variant)
        assert cap['resource_pool_id']=='gpu-media'
        assert cap['runtime_image_digest']==pair['runtime']['runtime_image_digest']
    assert media._device_metadata(pair)['physical_device']==4
    assert media._device_metadata(pair)['physical_uuid']==UUID
    assert all(orchestrator.preflight(row['config'])['executed_checks'].values())
    assert row==saved


def test_gpu4_source_admission_requires_full_identity_and_registered_source_path(preview_binding,monkeypatch):
    x=preview_binding;source=source4(x);document={'agent_capability_id':'text-qwen35-9b',
        'approved_pairs':[{'id':x['profile']['source_approved_pair_id'],'workspace_id':source['workspace_id']}]}
    calls=[]
    monkeypatch.setattr(production,'_document',lambda:(document,'a'*64,'b'*64))
    monkeypatch.setattr(production,'_resolved_pair',lambda conn,p,d,lock:(calls.append(('resolved',lock))or source))
    monkeypatch.setattr(production,'_registered_pair',lambda conn,p:calls.append(('registered',digest(p))))
    assert preview._source(object(),x['profile'],lock=True)[0]==source
    assert calls[0]==('resolved',True)and calls[1][0]=='registered'


@pytest.mark.parametrize('damage',['legacy_default','no_uuid','bad_uuid','boolean_device','other_device','partial_identity'])
def test_gpu4_cannot_be_selected_via_legacy_default_partial_identity_or_invalid_uuid(preview_binding,damage):
    x=preview_binding;source=source4(x)
    if damage=='legacy_default':
        source['runtime'].pop('physical_device');source['runtime'].pop('gpu_uuid')
    elif damage=='no_uuid':source['runtime'].pop('gpu_uuid')
    elif damage=='bad_uuid':source['runtime']['gpu_uuid']='GPU4'
    elif damage=='boolean_device':source['runtime']['physical_device']=True
    elif damage=='other_device':source['runtime']['physical_device']=2
    else:source['runtime'].pop('physical_device')
    with pytest.raises(ValueError):preview.build_pair(source,x['profile'],x['accepted']['expected_profile_sha256'],
        {**x['accepted'],'prompt':timed_prompt()})


def test_explicit_gpu4_keeps_the_same_untimed_prompt_behavior_and_gpu0_history_stays_unchanged(preview_binding):
    x=preview_binding
    source=source4(x)
    pair=preview.build_pair(source,x['profile'],x['accepted']['expected_profile_sha256'],x['accepted'])
    row=deepcopy(x['row']);row['config'].update(production=pair,runtime=deepcopy(pair['runtime']),agents=production.agent_configuration(pair))
    row['config']['private_video_preview']['source_pair_identity_sha256']=digest(source)
    assert preview.validate_pair(row,pair)['schema_version']=='ltx-private-video-preview-scope-v1'
    assert 'timeline'not in pair['settings']and pair['runtime']['physical_device']==4
    assert pair['command_digests']==x['pair']['command_digests']  # Device identity is separately frozen; controls match.
    old=deepcopy(x['pair']);assert old['runtime']['physical_device']==0
    assert preview.validate_pair(x['row'],old)['schema_version']=='ltx-private-video-preview-scope-v1'
    assert preview.build_pair(x['source'],x['profile'],x['accepted']['expected_profile_sha256'],x['accepted'])==old


def test_gpu0_policy_cannot_silently_authorize_a_gpu4_media_pair(preview_binding):
    row,pair=timed4(preview_binding);row['config']['policy']['devices']=[0]
    with pytest.raises(orchestrator.AgentFailure,match='PREFLIGHT_FAILED'):orchestrator.preflight(row['config'])


def test_browser_cannot_override_source_device_even_for_timed_prompts():
    body=request(prompt=timed_prompt());body['physical_device']=4
    with pytest.raises(ValueError,match='PRIVATE_PREVIEW_REQUEST'):preview.normalize_request(body)


def test_installed_qwen_planner_preflight_remains_on_gpu0(preview_binding,monkeypatch):
    from . import model_preparation
    calls=[]
    profile={'physical_device':0,'model_id':'synthetic-installed-Qwen9B'}
    monkeypatch.setattr(model_preparation,'resolve',lambda conn,workspace,capability:(calls.append(capability)or(profile,'a'*64)))
    value=production.planning_preflight(object(),{'id':'synthetic-workspace'},'text-qwen35-9b')
    assert value['capability_id']=='text-qwen35-9b'and calls==['text-qwen35-9b']
    profile['physical_device']=4
    with pytest.raises(ValueError,match='PRODUCTION_PLANNER_DEVICE'):
        production.planning_preflight(object(),{'id':'synthetic-workspace'},'text-qwen35-9b')


def test_actual_admission_constructor_freezes_selected_gpu4_policy_without_rerouting_planner(preview_binding,monkeypatch):
    """Real config constructor; only external identity/safety/SQL seams are inert."""
    from . import admin,operations,safety
    row,pair=timed4(preview_binding);body={k:v for k,v in row['config']['request'].items()if k!='request_body_digest'}
    calls=[];captured={}
    monkeypatch.setattr(preview,'assert_decision_profiles',lambda value:value)
    monkeypatch.setattr(production,'planning_preflight',lambda conn,workspace,capability:calls.append(capability))
    monkeypatch.setattr(production,'_check_affordability',lambda *a:None)
    monkeypatch.setattr(admin,'private_workspace_owner',lambda *a:'synthetic-owner')
    monkeypatch.setattr(operations,'assert_route',lambda *a:None)
    monkeypatch.setattr(safety,'check_input',lambda *a:SimpleNamespace(status='allow'))
    class Captured(Exception):pass
    def record(conn,actual):captured.update(actual['config']);raise Captured
    monkeypatch.setattr(preview,'record',record)
    class Conn:
        def execute(self,sql,args=()):
            if sql.startswith('SELECT expires_at FROM session_stepups'):
                return SimpleNamespace(fetchone=lambda:{'expires_at':now()+timedelta(hours=6)})
            if sql.startswith('INSERT INTO projects'):return SimpleNamespace()
            if sql.startswith('INSERT INTO model_lab_experiments'):
                configuration=args[8].obj
                return SimpleNamespace(fetchone=lambda:{'config':configuration})
            if sql.startswith('INSERT INTO model_lab_production_evaluations'):return SimpleNamespace()
            pytest.fail('Unexpected inert SQL seam: '+sql)
    with pytest.raises(Captured):
        production.admit_pair(Conn(),{'user_id':'synthetic-user','token_hash':'synthetic-session'},
            {'id':pair['workspace_id'],'plan':'free','retention_days':1},body,'synthetic-key','c'*64,pair,'d'*64,'e'*64,
            {'agent_capability_id':'text-qwen35-9b'},preview_marker=row['config']['private_video_preview'],
            preview_decision_profiles={'explicit':'synthetic-qualified-metadata-seam'})
    assert captured['policy']['devices']==[4]
    assert captured['runtime']==pair['runtime']and captured['production']['runtime']['gpu_uuid']==UUID
    assert captured['agent_capability_id']=='text-qwen35-9b'and calls==['text-qwen35-9b']
