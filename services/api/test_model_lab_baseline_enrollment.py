"""Baseline-only software controls; no GPU, DB, weights or qualification."""
from copy import deepcopy
import pytest
from . import model_lab_qualification_enrollment as enroll
from .test_model_lab_qualification_enrollment_independent import profile


def baseline(profile):
    p=deepcopy(profile);p['schema_version']=enroll.BASELINE_PROFILE_SCHEMA
    p['native_control']={'kind':'baseline-only','optimizer_executed':False}
    p['pair_budget']['max_credits']=405;p['limits'].update(max_credits=405,max_native_operations=1)
    return p


def test_explicit_baseline_grant_counts_one_native_and_nine_agents_without_scientific_gate(profile):
    p=baseline(profile)
    assert enroll.validate_profile(p)==p and enroll.native_variants(p)==('baseline',)
    assert enroll.validate_profile(profile)==profile and enroll.native_variants(profile)==('baseline','candidate')
    p['prompts'].append({**p['prompts'][0],'sample_id':'scn09601-cam00'})
    with pytest.raises(ValueError):enroll.validate_profile(p)
    p['limits'].update(max_credits=810,max_native_operations=2,max_storage_bytes=128*1024**2)
    assert enroll.validate_profile(p)==p


@pytest.mark.parametrize('damage',['old_schema_flag','missing_control','zero_false','optimizer','credit_short','credit_pair','native_zero','new_alias'])
def test_baseline_scope_cannot_be_inferred_or_forged_from_missing_candidate(profile,damage):
    p=baseline(profile)
    if damage=='old_schema_flag':p['schema_version']=enroll.SCHEMA+'-profile'
    elif damage=='missing_control':del p['native_control']
    elif damage=='zero_false':p['native_control']['optimizer_executed']=0
    elif damage=='optimizer':p['native_control']['optimizer_executed']=True
    elif damage=='credit_short':p['limits']['max_credits']=404
    elif damage=='credit_pair':p['pair_budget']['max_credits']=630
    elif damage=='native_zero':p['limits']['max_native_operations']=0
    elif damage=='new_alias':p['native_control']['old_pair_leg']='baseline'
    with pytest.raises(ValueError):enroll.validate_profile(p)


@pytest.fixture
def closed_baseline(profile,monkeypatch):
 from types import SimpleNamespace
 from .db import digest
 from . import model_lab_production as serving
 from services.model_lab.test_production_orchestrator import row as ordinary
 pair=ordinary()['config']['production'];pair.update(workspace_id='workspace',runtime={'physical_device':0},pair_digest='a'*64,
  command_digests={'baseline':'b'*64},baseline_authorization_handle_only=True)
 row={'id':'collection','workspace_id':'workspace','operator_id':'operator','owner_id':'owner','session_hash':'original_session',
  'profile_sha256':'c'*64,'config_sha256':'d'*64,'profile':baseline(profile),'preregistration_id':'original_protocol'}
 slot={'sample_id':'scn09600-cam00','seed':42,'prompt_sha256':pair['prompt_digest'],'settings_sha256':pair['settings_digest'],
  'case_ids':['original_baseline_case']}
 pair['campaign_scope']={'schema_version':'ltx-scientific-pair-scope-v1','run_id':row['id'],'attempt_id':row['id'],
  'campaign_pair_id':'original_pair','comparison_id':'metric-qualification','sample_id':slot['sample_id'],'seed':42,
  'matrix_digest':row['config_sha256'],'control_kind':'base-only'}
 row['config']={'inputs':{'source_pair':deepcopy(pair),'slots':[slot],'validation_manifest_digest':'e'*64}}
 cfg={'production':pair,'operation':'production_evaluation','engineering_qualification':{
  'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}}
 parent={'id':'parent','workspace_id':row['workspace_id'],'operator_id':row['operator_id'],'owner_id':row['owner_id'],
  'session_hash':row['session_hash'],'operation':'production_evaluation','config':cfg,'config_sha256':digest(cfg),'status':'completed'}
 intent={'schema_version':enroll.SCHEMA+'-pair-intent','collection_id':row['id'],'config_sha256':row['config_sha256'],'slot':slot}
 saved={'parent':{'id':parent['id'],'config_sha256':parent['config_sha256']},'children':[{'id':'original_native','variant':'baseline'}]}
 phase={'id':'phase','slot':slot['sample_id']+':42','status':'completed','pair_sha256':digest(pair),'intent':intent,
  'intent_sha256':digest(intent),'receipt':{},'receipt_sha256':digest(saved)}
 enrolled=[{'case_id':slot['case_ids'][0],'experiment_config_sha256':parent['config_sha256']}]
 class SQL:
  def execute(self,query,args=()):
   assert not any(w in query for w in ['FOR UPDATE','INSERT','UPDATE ','DELETE'])
   if query.startswith('SELECT * FROM '+enroll.TABLE):return SimpleNamespace(fetchone=lambda:deepcopy(row))
   if query.startswith('SELECT * FROM '+enroll.PAIRS):return SimpleNamespace(fetchone=lambda:deepcopy(phase))
   if query.startswith('SELECT case_id,experiment_config_sha256'):return SimpleNamespace(fetchall=lambda:deepcopy(enrolled))
   pytest.fail(query)
 current=[]
 monkeypatch.setattr(enroll,'current',lambda conn,actual,**kw:current.append(kw)or actual)
 monkeypatch.setattr(serving,'_binding',lambda *a:True)
 monkeypatch.setattr(enroll.crypto,'open_json',lambda value,*,context:deepcopy(saved)if context=='qualification-enrollment-pair:phase'else pytest.fail(context))
 return SimpleNamespace(row=row,parent=parent,phase=phase,saved=saved,enrolled=enrolled,current=current,
  capture=lambda:enroll.canonical_control_scope(SQL(),parent),qualified=lambda:enroll.canonical_qualification_scope(SQL(),parent))


def test_completed_new_baseline_scope_keeps_original_terminal_grant_and_slot(closed_baseline):
 w=closed_baseline;scope=w.capture()
 assert scope['native_control']=='baseline-only'and scope['optimizer_executed']is False
 assert scope['preregistration_id']=='original_protocol'and scope['original_receipt_sha256']==w.phase['receipt_sha256']
 assert w.current==[{'allow_terminal':True}]


@pytest.mark.parametrize('damage',['ordinary_pair','parent_hash','phase_slot','phase_config','slot_replaced','settings_rebound','missing_enrollment','borrowed_receipt','queued_phase'])
def test_baseline_read_scope_cannot_be_borrowed_from_another_original(closed_baseline,damage):
 from .db import digest
 w=closed_baseline
 if damage=='ordinary_pair':w.row['profile']['schema_version']=enroll.SCHEMA+'-profile'
 elif damage=='parent_hash':w.parent['config_sha256']='0'*64
 elif damage=='phase_slot':w.phase['slot']='different-slot'
 elif damage=='phase_config':
  w.phase['intent']['config_sha256']='0'*64;w.phase['intent_sha256']=digest(w.phase['intent'])
 elif damage=='slot_replaced':w.row['config']['inputs']['slots'][0]['prompt_sha256']='0'*64
 elif damage=='settings_rebound':w.row['config']['inputs']['slots'][0]['settings_sha256']='0'*64
 elif damage=='missing_enrollment':w.enrolled.clear()
 elif damage=='borrowed_receipt':w.phase['receipt_sha256']='0'*64
 elif damage=='queued_phase':w.phase['status']='queued'
 with pytest.raises(ValueError):w.capture()


def test_paired_qualification_capture_retains_both_variants_and_validation_namespace(closed_baseline):
 from .db import digest
 w=closed_baseline;pair=w.parent['config']['production']
 w.row['profile']['schema_version']=enroll.SCHEMA+'-profile';del w.row['profile']['native_control']
 pair.pop('baseline_authorization_handle_only');pair['campaign_scope']['control_kind']='adapter-pair';pair['command_digests']['candidate']='f'*64
 w.row['config']['inputs']['source_pair']=deepcopy(pair)
 slot=w.phase['intent']['slot'];slot['case_ids'].append('original_candidate_case')
 w.parent['config_sha256']=digest(w.parent['config']);w.phase['pair_sha256']=digest(pair)
 w.phase['intent_sha256']=digest(w.phase['intent']);w.saved['parent']['config_sha256']=w.parent['config_sha256']
 w.saved['children'].append({'id':'second_original_native','variant':'candidate'});w.phase['receipt_sha256']=digest(w.saved)
 w.enrolled[0]['experiment_config_sha256']=w.parent['config_sha256']
 w.enrolled.append({'case_id':'original_candidate_case','experiment_config_sha256':w.parent['config_sha256']})
 proven=w.qualified()
 assert proven['native_control']=='adapter-pair'and proven['evaluation_split']=='validation'
 assert proven['official_evaluation_manifest_digest']=='e'*64
 with pytest.raises(ValueError,match='EXPLICIT_BASELINE_GRANT'):w.capture()
 assert w.current==[{'allow_terminal':True},{'allow_terminal':True}]
