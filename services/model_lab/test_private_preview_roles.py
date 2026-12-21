"""Inert role/task routing and veto controls, never a model acceptance claim."""
from copy import deepcopy

import pytest

from services.api import model_lab as lab
from services.api.db import digest
from services.api.test_model_lab_private_video_preview_controls import preview_binding
from . import roles, production_orchestrator as flow
from .agent_jobs import prompt
from .test_production_orchestrator import api, Children
from .test_orchestrator import Calls


@pytest.fixture
def preview_row(preview_binding):
    value=deepcopy(preview_binding['row']);cfg=value['config'];pair=cfg['production']
    manifest=roles.manifest(roles.PRIVATE_PREVIEW_SCOPE)
    pair.update(agent_scope=roles.PRIVATE_PREVIEW_SCOPE,agent_manifest_digest=digest(manifest),base=lab.base_pins())
    cfg.update(base=lab.base_pins(),agent_capability_id='text-qwen35-9b',parameters=deepcopy(pair['budgets']),
        agents={'scope':roles.PRIVATE_PREVIEW_SCOPE,'manifest':manifest,'digest':digest(manifest)},
        policy={'purpose':'noncommercial_research','production_eligible':False,'quality_qualified':False,
                'release_qualified':False,'devices':[0],'agent_call_limit':9})
    value['operator_id']='synthetic-operator'
    value['config_sha256']=digest(cfg)
    return value


def evidence(value):
    cfg=value['config']
    return {'experiment_id':value['id'],'config':cfg,'config_sha256':value['config_sha256'],
        'preflight':flow.preflight(cfg),'training_executed':False,'sealed_test_accessed':False,
        'primary_metric_qualified':False,'goal':'Generate the accepted private inference preview only.'}


class PreviewCalls(Calls):
    """Explicit CPU decisions; no real LLM or forced production verdict."""
    def preflight_packet(self,role,slot,packet):
        return {'method':'synthetic_cpu_preflight_only','input_tokens':1,'output_tokens':512,
                'request_sha256':digest(packet),'output_profile_sha256':'0'*64}
    def call(self,role,slot,round,packet):
        result=super().call(role,slot,round,packet)
        if result['verdict']=='accept':
            result['next_task']='execute'if slot in {'master-plan','master-execute'}or slot.startswith('develop-')else'complete'
        return result


class Lane:
    def __init__(self):self.events=[]
    def acquire(self,cycle):self.events.append(('acquire',cycle))
    def release(self):self.events.append(('release',None))
    def cleanup(self):self.events.append(('cleanup',None))


def test_new_scope_has_exact_seven_skills_and_adapter_compatibility_responsibilities():
    manifest=roles.manifest(roles.PRIVATE_PREVIEW_SCOPE)
    assert len(manifest)==7 and {r['id']for r in manifest}==set(roles.ROLE_IDS)
    assert next(r for r in manifest if r['id']=='training_developer')['label']=='Adapter compatibility developer'
    for role in manifest:
        assert role['skill_file']==f"agents/model_lab_private_preview_v1/{role['id']}/SKILL.md"
        text=roles.instructions(role['id'],roles.PRIVATE_PREVIEW_SCOPE)
        assert 'paired_private_video_inference'in text and 'private-preview-v1'in text
        assert 'revise/block'in text and 'force'in text and 'custody'in text
        assert 'quality'in text and 'release'in text and 'training'in text
    text=roles.instructions('training_developer',roles.PRIVATE_PREVIEW_SCOPE)
    assert 'ADAPTER COMPATIBILITY FOR INFERENCE'in text
    assert 'No optimizer'in text and 'no training'in text


@pytest.mark.parametrize('scope,expected',[
    (None,'c8e138a279435afe9d76581405d4c396f609926a6efc2f148ff1569025ca78d7'),
    ('campaign-v1','7a313384e97c5d2e9e234fd8f94c59c36cc37d2fe5ccda36beca7b71183c636b'),
    ('private-serving-v1','6ab9f4bacaa45fb1eaca6703e1a5eff199cd85ab0c185ed6c5e6798dfe41b673'),
    ('engineering-calibration-v1','830ce06f38f3aed90bf9ff1f39822594c992f287cb3fd2a37ac79a073e81f685'),
])
def test_historical_manifests_and_skill_bytes_keep_prechange_contract(scope,expected):
    # Frozen from f75f8ed; includes actual historical skill file SHA values,
    # labels, kinds and responsibility summaries, not a mirrored constructor.
    assert digest(roles.manifest(scope))==expected


@pytest.mark.parametrize('role,slot',flow.AGENT_SLOTS)
def test_all_nine_packets_name_actual_role_action_and_preserve_limits_and_full_digest(preview_row,role,slot):
    full=evidence(preview_row);before=deepcopy(full)
    view=flow.agent_packet(role,slot,full)
    assert full==before and view['full_packet_digest']==digest(full)
    assert view['agent_scope']==roles.PRIVATE_PREVIEW_SCOPE
    task=view['role_task']
    assert task['task_kind']=='paired_private_video_inference' and task['role_id']==role and task['slot']==slot
    assert task['training_requested']is task['optimizer_requested']is False
    assert task['requested_action'] and task['requested_decision']==view['requested_action']
    assert view['private_video_preview']==full['config']['private_video_preview']
    assert view['preview_scope']==full['config']['production']['preview_scope']
    for flag in ['production_eligible','quality_qualified','release_qualified']:
        assert view['policy'][flag]is False and task['required_scope_flags'][flag]is False
    assert view['training_executed']is view['primary_metric_qualified']is False
    assert view['pins']['adapter_sha256']==full['config']['production']['adapter_sha256']
    assert view['pins']['command_digests']==full['config']['production']['command_digests']
    assert view['parameters']==full['config']['production']['parameters']
    assert len(prompt(role,view,scope=roles.PRIVATE_PREVIEW_SCOPE).encode())<=flow.MAX_AGENT_PROMPT_BYTES


@pytest.mark.parametrize('damage',['scope_only','scientific_mix','changed_manifest','changed_digest',
    'wrong_planner','profile_request','production_eligible','quality_qualified','release_qualified'])
def test_preview_task_is_never_inferred_from_scope_alone_or_waived_controls(preview_row,damage):
    cfg=preview_row['config']
    if damage=='scope_only':cfg.pop('private_video_preview')
    elif damage=='scientific_mix':cfg['campaign_pair']={'id':'foreign-scientific-parent'}
    elif damage=='changed_manifest':cfg['agents']['manifest'][0]['skill_sha256']='0'*64
    elif damage=='changed_digest':cfg['agents']['digest']='0'*64
    elif damage=='wrong_planner':cfg['agent_capability_id']='text-qwen38-27b-64k-bf16'
    elif damage=='profile_request':cfg['private_video_preview']['request_id']='another-request'
    else:cfg['policy'][damage]=True
    preview_row['config_sha256']=digest(cfg)
    with pytest.raises(flow.AgentFailure,match='PRIVATE_PREVIEW_AGENT_SCOPE'):
        flow.preflight(cfg)
    full={'config':cfg,'config_sha256':preview_row['config_sha256'],'experiment_id':preview_row['id']}
    with pytest.raises(flow.AgentFailure,match='PRIVATE_PREVIEW_AGENT_SCOPE'):
        flow.agent_packet('master','master-plan',full)


def test_preview_nine_role_control_flow_performs_only_existing_inference(api,preview_row):
    client=PreviewCalls();children=Children();lane=Lane()
    flow.ProductionOrchestrator(preview_row,lambda:None,client=client,children=children,
                               pause=lambda _:None,lane=lane).run()
    assert len(client.log)==9 and {entry[0]for entry in client.log}==set(roles.ROLE_IDS)
    assert children.create_calls==2 and children.cancelled==[]
    assert all(packet['role_task']['task_kind']=='paired_private_video_inference'for _,_,_,packet in client.log)
    assert api[-1][0]=='finish'and api[-1][1][1]=='completed'
    assert lane.events==[('acquire','prepare'),('release',None),('acquire','verify'),('cleanup',None)]


@pytest.mark.parametrize('role',flow.DEVELOPERS)
@pytest.mark.parametrize('verdict,next_task',[('block','block'),('revise','revise'),('accept','complete')])
def test_every_preview_developer_veto_or_wrong_stage_stops_native_despite_master_accept(api,preview_row,role,verdict,next_task):
    client=PreviewCalls();original=client.call
    def decision(actual_role,slot,round,packet):
        result=original(actual_role,slot,round,packet)
        if slot=='develop-'+role:result.update(verdict=verdict,next_task=next_task)
        return result
    client.call=decision;children=Children();lane=Lane()
    flow.ProductionOrchestrator(preview_row,lambda:None,client=client,children=children,lane=lane).run()
    assert len(client.log)==5 and children.create_calls==0
    assert api[-1][0]=='finish'and api[-1][1][1]=='blocked'
    assert lane.events==[('acquire','prepare'),('cleanup',None)]
    blocked=next(entry for entry in api if entry[0]=='decide'and entry[1][1]=='block')
    assert role in blocked[1][2]


@pytest.mark.parametrize('role',flow.VERIFIERS)
@pytest.mark.parametrize('verdict,next_task',[('block','block'),('revise','revise'),('accept','execute')])
def test_every_preview_verifier_veto_or_wrong_stage_remains_binding(api,preview_row,role,verdict,next_task):
    client=PreviewCalls();original=client.call
    def decision(actual_role,slot,round,packet):
        result=original(actual_role,slot,round,packet)
        if slot=='verify-'+role:result.update(verdict=verdict,next_task=next_task)
        return result
    client.call=decision;children=Children()
    flow.ProductionOrchestrator(preview_row,lambda:None,client=client,children=children,
                               lane=Lane(),pause=lambda _:None).run()
    assert len(client.log)==9 and children.create_calls==2
    assert api[-1][0]=='finish'and api[-1][1][1]=='blocked'


def test_preview_accepting_models_cannot_override_failed_delivery_cpu_check(api,preview_row):
    children=Children();original=children.observe
    def broken(conn,row):
        result=original(conn,row)
        if 'candidate'in result['jobs']:result['jobs']['candidate'].pop('asset_id')
        return result
    children.observe=broken
    flow.ProductionOrchestrator(preview_row,lambda:None,client=PreviewCalls(),children=children,
                               lane=Lane(),pause=lambda _:None).run()
    assert api[-1][0]=='finish'and api[-1][1][1]=='blocked'
