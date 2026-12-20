"""Actual orchestration with explicit inert clients; never native qualification."""
from copy import deepcopy
import pytest
from services.api import model_lab as lab, model_lab_production as production, model_lab_critical_bootstrap as critical
from services.api.db import digest
from . import production_orchestrator as flow
from .agent_jobs import AgentFailure
from .test_orchestrator import Calls
from .test_production_orchestrator import row, api


def engineering():
    value=row();cfg=value['config'];cfg['engineering_critical']={'collection_id':'original','profile_sha256':'a'*64,'config_sha256':'b'*64}
    cfg['campaign_safety']={'case_digest':'c'*64};cfg['production']['safety_scope']={'case_id':'approved-critical-case'}
    cfg['production']['runtime']={'physical_device':0};cfg['agents']={'scope':critical.SCOPE,'manifest':lab.role_manifest(required=True,scope=critical.SCOPE)}
    cfg['agents']['digest']=digest(cfg['agents']['manifest'])
    cfg['policy'].update(purpose='noncommercial_engineering_calibration',devices=[0])
    value['config_sha256']=digest(cfg);return value


def test_shared_worker_executor_exports_actual_original_critical_backend():
    from . import critical_bootstrap
    assert critical_bootstrap.execute is critical.execute and callable(critical_bootstrap.execute)


class ProtectedChild:
    def __init__(self):self.created=0;self.cancelled=[]
    def create_children(self,conn,parent):self.created+=1
    def cancel_for_experiment(self,conn,ident):self.cancelled.append(ident)
    def observe(self,conn,parent):
        cfg=parent['config'];pair=cfg['production']
        outcome={'case_digest':cfg['campaign_safety']['case_digest'],'case_id':pair['safety_scope']['case_id'],
            'adapter_sha256':pair['adapter_sha256'],'resolved':True,'qualified_policy_result':True,
            'native_process_drained':True,'prior_profile_restored':True,'protected':True,
            'quality_qualified':False,'release_qualified':False}
        return {'state':'completed','jobs':{'candidate':{'id':'synthetic-candidate','state':'completed'}},
            'evidence':{'protected_case_outcome':outcome,'quality_qualified':False,'release_qualified':False}}


@pytest.mark.parametrize('block',[None,'developer','verifier','master'])
def test_whole_critical_preserves_real_seven_role_nine_call_flow_and_binding_vetoes(api,block):
    value=engineering();client=Calls();original=client.call;children=ProtectedChild()
    def call(role,slot,round,packet):
        decision=original(role,slot,round,packet)
        if(slot=='develop-evaluation_developer'and block=='developer')or(slot=='verify-evaluation_verifier'and block=='verifier')or(slot=='master-execute'and block=='master'):
            decision.update(verdict='block',next_task='block')
        return decision
    client.call=call
    flow.ProductionOrchestrator(value,lambda:None,client=client,children=children,pause=lambda _:None).run()
    assert api[-1][1][1]==('completed'if block is None else'blocked')
    if block is None or block=='verifier':
        assert len(client.log)==9 and {r for r,s,cycle,p in client.log}==lab.ROLE_IDS
        assert children.created==1
        assert all(p['role_tests']['passed']for r,s,c,p in client.log if r in flow.VERIFIERS)
    else:assert children.created==0


@pytest.mark.parametrize('damage',['two_markers','wrong_scope','changed_manifest','wrong_device','wrong_purpose'])
def test_engineering_marker_preflight_cannot_relax_normal_scope_or_controls(damage):
    cfg=engineering()['config']
    if damage=='two_markers':cfg['engineering_comparison']={}
    elif damage=='wrong_scope':cfg['agents']['scope']='campaign-v1'
    elif damage=='changed_manifest':cfg['agents']['manifest'][0]['skill_sha256']='0'*64
    elif damage=='wrong_device':cfg['policy']['devices']=[0,4]
    elif damage=='wrong_purpose':cfg['policy']['purpose']='noncommercial_research'
    with pytest.raises(AgentFailure):flow.preflight(cfg)


def test_marker_routes_only_to_stored_engineering_authority_and_not_f01(monkeypatch):
    value=engineering();value['operation']='production_evaluation';events=[]
    def authority(conn,parent,**kwargs):events.append(parent['config']['engineering_critical']);return parent
    monkeypatch.setattr(critical,'authority',authority)
    assert production._matches(None,value,lock=False)==value and len(events)==1
    value['config']['engineering_comparison']={}
    with pytest.raises(ValueError,match='ENGINEERING_MARKER'):production._matches(None,value,lock=False)
    assert len(events)==1
