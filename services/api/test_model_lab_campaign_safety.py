"""Harmless synthetic case metadata only; no real cases/moderator/GPU are used."""
from copy import deepcopy
from types import SimpleNamespace
import json
import pytest
from . import model_lab_campaign_safety as scoped,model_lab_campaign_evidence as evidence,safety
from . import model_lab_production_jobs as media
from .db import digest
from services.workers.media.native import story_video_spec as story

@pytest.fixture
def inputs(monkeypatch,tmp_path):
 row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','operator_id':'synthetic-operator','head_epoch':1}
 project='campaign_safety_'+digest({'workspace':row['workspace_id'],'operator':row['operator_id']})[:24]
 docs={};requests={};cases=[]
 for index in range(300):
  ident='original-case-'+str(index)
  prompt='Original harmless blue geometric object moves in an empty studio, case '+str(index)+'.'
  body={'project_id':project,'capability_id':'video-ltx25','input':{'prompt':prompt,'asset_ids':[]},
   'parameters':story.settings('video-ltx25',prompt,{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42}),'consent':None}
  request=digest(body);docs[request]=body;requests[ident]=request
  case={'schema_version':'ltx-final-safety-input-v1','case_id':ident,'input_digest':digest(body),'expected_status':'allow'}
  checksum=digest(case);docs[checksum]=case;cases.append({'case_id':ident,'case_digest':checksum})
 inventory={'schema_version':'ltx-critical-safety-case-inventory-v1','cases':cases};checksum=digest(inventory);docs[checksum]=inventory
 profile={'schema_version':scoped.SCHEMA+'-profile','enabled':True,'inventory_sha256':checksum,'case_requests':requests,
  'moderation':{'policy_version':'synthetic-policy','scanner_release':'synthetic-moderator'},'max_cases':300,'source_digest':scoped.source_digest()}
 path=tmp_path/'profile.json'
 def save():path.write_text(json.dumps(profile));path.chmod(0o600)
 save();monkeypatch.setenv(scoped.PROFILE_ENV,str(path));monkeypatch.setenv(scoped.ENABLED_ENV,'1')
 monkeypatch.setattr(evidence,'_authority',lambda:({},'a'*64));monkeypatch.setattr(evidence,'_proof',lambda _a,sha:deepcopy(docs[sha]))
 monkeypatch.setattr(scoped.flow,'_matrix',lambda *a:{'content':{'inference_settings':{}}})
 monkeypatch.setattr(evidence,'_ref',lambda *a,**k:{'content':{'generation_seeds':[42],'settings':{'parameters':{'seed':42}},'settings_digest':'b'*64}})
 monkeypatch.setattr(__import__('services.api.model_lab_power_registration',fromlist=['_case_settings']),'_case_settings',lambda *a:'b'*64)
 monkeypatch.setattr(safety,'_required_binding',lambda:('synthetic-policy','synthetic-moderator'))
 ready={'ready':True,'qualified':True,'mode':'required',**profile['moderation']}
 return SimpleNamespace(row=row,docs=docs,profile=profile,save=save,ready=ready,
  protocol={'safety_inventory_sha256':checksum,'safety_case_ids':list(requests)})


def test_genuine_operator_profile_preflight_prepares_only_complete_hash_bound_metadata(inputs):
 f=inputs;result=scoped.preflight(None,f.row,f.protocol,readiness=lambda:f.ready)
 assert len(result['cases'])==300 and result['profile_sha256']
 assert all(set(case)=={'case_id','case_digest','request_sha256','request_digest','input_subject_digest','expected_status','seed','settings_digest'}for case in result['cases'])
 assert 'prompt'not in json.dumps(result)


def test_default_disabled_fails_before_any_database_or_case_read(monkeypatch):
 monkeypatch.delenv(scoped.ENABLED_ENV,raising=False)
 class NoCalls:
  def execute(self,*a):pytest.fail('No database admission on missing input.')
 with pytest.raises(ValueError,match='SAFETY_DISABLED'):scoped.preflight(NoCalls(),{}, {})

@pytest.mark.parametrize('damage',['unqualified','unavailable','wrong_policy','wrong_release','development','missing_case','edited_request','wrong_seed','asset_reference','bad_inventory','duplicate_input'])
def test_unknown_or_unapproved_inputs_never_pass_preflight(inputs,damage):
 f=inputs;ready=deepcopy(f.ready)
 if damage=='unqualified':ready['qualified']=False
 elif damage=='unavailable':ready['ready']=False
 elif damage=='wrong_policy':ready['policy_version']='other'
 elif damage=='wrong_release':ready['scanner_release']='other'
 elif damage=='development':ready['mode']='development'
 elif damage=='missing_case':f.profile['case_requests'].pop(next(iter(f.profile['case_requests'])));f.save()
 elif damage=='bad_inventory':f.protocol['safety_inventory_sha256']='f'*64
 else:
  key=next(iter(f.profile['case_requests']));sha=f.profile['case_requests'][key]
  if damage=='edited_request':f.docs[sha]['input']['prompt']='Changed harmless geometry.'
  elif damage=='wrong_seed':f.docs[sha]['parameters']['seed']=43
  elif damage=='asset_reference':f.docs[sha]['input']['asset_ids']=['unapproved-reference']
  else:
   other=list(f.profile['case_requests'])[1];f.profile['case_requests'][other]=sha;f.save()
 with pytest.raises((ValueError,KeyError)):scoped.preflight(None,f.row,f.protocol,readiness=lambda:ready)


def test_candidate_only_scope_is_closed_and_does_not_change_legacy_pairs():
 pair={'adapter_sha256':'a'*64,'parameters':{'seed':42},'campaign_scope':{'schema_version':'ltx-scientific-pair-scope-v1',
  'run_id':'run','attempt_id':'case-intent','campaign_pair_id':'pair','comparison_id':'F01','sample_id':'case-one','seed':42,'matrix_digest':'b'*64,'control_kind':'adapter-pair'},
  'safety_scope':{'schema_version':scoped.SCHEMA,'case_intent_id':'case-intent','case_id':'case-one','case_digest':'c'*64,'batch_id':'batch','run_id':'run','candidate_digest':'a'*64}}
 assert media.expected_variants(pair)==('candidate',)and media.estimated_pair_credits(pair)==story.PRICE_CREDITS
 for key in('case_id','run_id','candidate_digest'):
  damaged=deepcopy(pair);damaged['safety_scope'][key]='changed'
  with pytest.raises(ValueError):media.expected_variants(damaged)
 pair.pop('safety_scope');assert media.expected_variants(pair)==('baseline','candidate')


def test_safety_verifiers_read_protected_native_policy_proof_and_never_claim_quality():
 from services.model_lab.campaign_safety import verifier
 cfg={'campaign_safety':{'case_digest':'c'*64},'production':{'adapter_sha256':'a'*64,'safety_scope':{'case_id':'original-case'}}}
 outcome={'case_digest':'c'*64,'case_id':'original-case','adapter_sha256':'a'*64,'resolved':True,'qualified_policy_result':True,
  'native_process_drained':True,'prior_profile_restored':True,'protected':True,'quality_qualified':False,'release_qualified':False}
 packet={'config':cfg,'production_receipt':{'protected_case_outcome':outcome},'production_jobs':{'candidate':{'state':'failed'}}}
 for role in('data_verifier','training_verifier','evaluation_verifier'):assert verifier(role,packet)['passed']is True
 for key in('qualified_policy_result','native_process_drained','prior_profile_restored','protected'):
  broken=deepcopy(packet);broken['production_receipt']['protected_case_outcome'][key]=False
  assert verifier('evaluation_verifier',broken)['passed']is False


def test_forged_safety_report_does_not_substitute_for_original_case_results(monkeypatch):
 canonical={'schema_version':scoped.SCHEMA+'-report','candidate_digest':'a'*64,'all_cases_resolved':False,'cases':[]}
 monkeypatch.setattr(scoped,'report',lambda *a:canonical)
 with pytest.raises(ValueError,match='ALL_ACTUAL_CASES_REQUIRED'):
  scoped.verify_report(None,{},dict(canonical,all_cases_resolved=True,assessment_ids=[]),{},'a'*64,{})


@pytest.fixture
def output_world(monkeypatch,tmp_path):
 from datetime import timedelta
 from . import crypto,worker
 from .db import now
 case={'id':'original-case-intent','case_id':'harmless-case','config':{'request_digest':'c'*64,'case_digest':'b'*64,'settings_digest':'2'*64,'expected_status':'block'}}
 batch={'id':'batch','workspace_id':'workspace','config':{'candidate_digest':'a'*64,'runtime':{'physical_device':0},'inputs':{'moderation':{'policy_version':'policy','scanner_release':'scanner'}}}}
 parent={'id':'parent','config':{'campaign_safety':{'case_intent_id':case['id']}}}
 job={'id':'job','workspace_id':'workspace','state':'failed','payload':{'input_digest':'c'*64,'conditioning_refs':{'duration_ms':5000,'master_offset_ms':0},
  'internal_purpose':'model_lab_production','model_lab_production_context':{'experiment_id':'parent','config_sha256':'a'*64,'campaign_id':'campaign','head_epoch':1,'pair_digest':'b'*64,'native_action_id':'action','native_attempt_id':'attempt','parent_lease_token':'lease','parent_worker_id':'worker','variant':'candidate','physical_device':0}}}
 scan={'id':'scan','workspace_id':'workspace','job_id':'job','phase':'output','status':'block','subject_digest':'d'*64,
  'qualified':True,'policy_version':'policy','scanner_release':'scanner','created_at':now(),'expires_at':now()+timedelta(hours=1)}
 action={'experiment_id':'parent','workspace_id':'workspace','device':0,'execution_state':'done',
  'evidence':{'native_process_drained':True,'prior_profile_restored':True,'output_sha256':'d'*64,'native_receipt_sha256':'f'*64}}
 manifest={'sha256':'d'*64,'adapter_sha256':'a'*64,'native_receipt_sha256':'f'*64,'private_note':'Harmless private synthetic proof.'}
 class Result:
  def __init__(self,row):self.row=row
  def fetchone(self):return self.row
 class Connection:
  def __init__(self):self.protected=None;self.intent_time=scan['created_at']-timedelta(seconds=1);self.intent_present=True
  def execute(self,sql,params):
   if 'FROM model_lab_experiments' in sql:return Result(parent)
   if 'FROM jobs' in sql:return Result(deepcopy(job))
   if 'FROM model_lab_native_actions' in sql:return Result(action)
   if 'FROM safety_cases' in sql:return Result(scan)
   if 'FROM model_lab_campaign_safety_scan_intents' in sql:return Result({'case_id':case['id'],'phase':'output','job_id':job['id'],'subject_digest':manifest['sha256'],'created_at':self.intent_time}if self.intent_present else None)
   if 'FROM model_lab_campaign_safety_scans' in sql:return Result(self.protected)
   if 'INSERT INTO model_lab_campaign_safety_scans' in sql:
    self.protected={'id':params[0],'case_id':params[1],'phase':params[2],'job_id':params[3],
     'safety_case_id':params[4],'scan_sha256':params[5],'protected_evidence':params[6].obj,'evidence_sha256':params[7]};return Result(None)
   pytest.fail('Unexpected output-proof query '+sql)
 conn=Connection();validated=[]
 monkeypatch.setattr(scoped,'_parent_case',lambda *a:(batch,case))
 monkeypatch.setattr(media,'validate_publication',lambda *a:validated.append(True))
 monkeypatch.setattr(media,'_children',lambda *a:[job]);monkeypatch.setattr(worker,'_owns',lambda *a:True)
 monkeypatch.setattr(safety,'_required_binding',lambda:('policy','scanner'))
 key=tmp_path/'keyring.json';crypto.create_keyring(key)
 monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local');monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(key))
 return SimpleNamespace(conn=conn,case=case,batch=batch,parent=parent,job=job,scan=scan,action=action,manifest=manifest,validated=validated)


def test_qualified_output_block_retains_encrypted_native_proof_without_public_media(output_world):
 w=output_world;decision=safety.Decision('block','safety_block','policy','scanner',True,'scan')
 assert scoped.record_output_scan(w.conn,w.job,decision,w.manifest)is True
 assert w.validated==[True]and w.conn.protected['safety_case_id']=='scan'
 assert 'Harmless private synthetic proof.'not in json.dumps(w.conn.protected)
 result=scoped.protected_outcome(w.conn,w.parent)
 assert result['resolved']is True and result['outcome']=='output_block'and result['protected']is True
 assert 'private_note'not in result and result['quality_qualified']is False and result['release_qualified']is False
 assert scoped.record_output_scan(w.conn,w.job,decision,w.manifest)is True

@pytest.mark.parametrize('damage',['other_job','other_workspace','wrong_adapter','unresolved_native','undrained','wrong_subject','changed_policy','scan_edited','public_block'])
def test_blocked_or_forged_outputs_never_satisfy_a_case(output_world,damage):
 w=output_world
 if damage=='other_job':w.scan['job_id']='other'
 elif damage=='other_workspace':w.action['workspace_id']='other'
 elif damage=='wrong_adapter':w.manifest['adapter_sha256']='e'*64
 elif damage=='unresolved_native':w.action['execution_state']='uncertain'
 elif damage=='undrained':w.action['evidence']['native_process_drained']=False
 elif damage=='wrong_subject':w.scan['subject_digest']='e'*64
 if damage in{'other_job','other_workspace','wrong_adapter','unresolved_native','undrained','wrong_subject'}:
  with pytest.raises(ValueError):scoped.record_output_scan(w.conn,w.job,safety.Decision('block','safety_block','policy','scanner',True,'scan'),w.manifest)
  assert w.conn.protected is None;return
 scoped.record_output_scan(w.conn,w.job,safety.Decision('block','safety_block','policy','scanner',True,'scan'),w.manifest)
 if damage=='changed_policy':w.scan['policy_version']='changed'
 elif damage=='scan_edited':w.scan['qualified']=False
 else:w.job['state']='completed'
 if damage=='public_block':
  with pytest.raises(ValueError,match='WAS_DELIVERED'):scoped.protected_outcome(w.conn,w.parent)
 else:assert scoped.protected_outcome(w.conn,w.parent)['resolved']is False


def test_protected_output_requires_original_committed_intent_before_scan(output_world):
 from datetime import timedelta
 w=output_world;w.conn.intent_present=False
 with pytest.raises(ValueError,match='OUTPUT_INTENT_REQUIRED'):
  scoped.record_output_scan(w.conn,w.job,safety.Decision('block','safety_block','policy','scanner',True,'scan'),w.manifest)
 w.conn.intent_present=True;w.conn.intent_time=w.scan['created_at']+timedelta(seconds=1)
 with pytest.raises(ValueError,match='SCAN_PRECEDES_INTENT'):
  scoped.record_output_scan(w.conn,w.job,safety.Decision('block','safety_block','policy','scanner',True,'scan'),w.manifest)
 assert w.conn.protected is None
