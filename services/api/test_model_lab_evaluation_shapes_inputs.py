"""Synthetic metadata/scan custody controls, never real heldout/model evidence."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import hashlib
import pytest
from . import model_lab_evaluation_inputs as inputs,model_lab_critical_bootstrap as critical,crypto
from . import model_lab_campaign_final as final,model_lab_campaign_evidence as evidence
from .db import digest,now
from .test_model_lab_evaluation_inputs import world


def repin(w):
 w.parent['config_sha256']=digest(w.parent['config']);w.profile['experiment_config_sha256']=w.parent['config_sha256']
 for child in w.children.values():child['experiment_config_sha256']=w.parent['config_sha256']


def scope(kind):
 return {'schema_version':'ltx-scientific-pair-scope-v1','run_id':'original_run','attempt_id':'original_attempt',
  'campaign_pair_id':'original_pair','comparison_id':'metric-qualification','sample_id':'sample_control',
  'seed':42,'matrix_digest':'a'*64,'control_kind':kind}


def test_baseline_capture_requires_real_control_scope_not_a_borrowed_pair_leg(world,monkeypatch):
 from . import model_lab_qualification_enrollment as enrollment
 world.parent['config']['production'].update(campaign_scope=scope('base-only'),
  evaluation_sample={'source_manifest_digest':'a'*64},baseline_authorization_handle_only=True)
 world.parent['config']['engineering_qualification']={'collection_id':'original_collection'}
 repin(world);world.jobs.pop();checked=[]
 def proof(conn,parent):
  checked.append(parent['id']);return {'official_evaluation_manifest_digest':'a'*64,'evaluation_split':'validation',
   'native_control':'baseline-only','optimizer_executed':False,'original_receipt_sha256':'b'*64}
 monkeypatch.setattr(enrollment,'canonical_control_scope',proof)
 capture=world.capture();assert checked==[world.parent['id']]
 assert capture['content']['input_shape']=='canonical_baseline_only'
 assert capture['content']['expected_variants']==capture['content']['media_variants']==['baseline']
 assert set(capture['assets'])=={'baseline'}
 monkeypatch.setattr(enrollment,'canonical_control_scope',lambda *a:(_ for _ in()).throw(ValueError('original grant absent')))
 with pytest.raises(ValueError,match='grant absent'):world.capture()


def test_old_pair_with_one_job_cannot_be_relabelled_as_new_baseline(world):
 world.jobs.pop()
 with pytest.raises(ValueError,match='EXACT_ACTUAL_VARIANTS'):world.capture()


@pytest.mark.parametrize('historical,blocked',[(False,False),(False,True),(True,False),(True,True)])
def test_candidate_only_capture_never_opens_blocked_or_historical_asset(world,monkeypatch,historical,blocked):
 from . import assets,model_lab_production_jobs as children
 pair=world.parent['config']['production'];pair['safety_scope']={
  'schema_version':'ltx-critical-safety-case-v1','run_id':'original_run','batch_id':'original_batch',
  'case_intent_id':'original_case','case_digest':'a'*64,'candidate_digest':'b'*64}
 # Exact native transport validator uses the canonical scope schema.
 pair['campaign_scope']=scope('adapter-pair');world.parent['config']['campaign_safety']={'original':True}
 repin(world);world.jobs[:]=[world.jobs[1]]
 policy={'outcome':'output_block'if blocked else'output_allow','collection_state':'unknown'if historical else'completed',
  'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False}
 monkeypatch.setattr(inputs,'_policy_context',lambda *a:({'protected_policy_receipt_sha256':'a'*64},policy))
 monkeypatch.setattr(children,'expected_variants',lambda p:['candidate'])
 if blocked:
  world.jobs[0]['state']='failed';world.children['job_candidate']['state']='failed'
  world.leases['job_candidate'][0]['close_reason']='failed'
  monkeypatch.setattr(inputs,'_protected_child',lambda conn,parent,job,outcome:deepcopy(world.children[job['id']]))
 if blocked or historical:monkeypatch.setattr(assets,'get_asset',lambda *a:pytest.fail('protected/historical asset opened'))
 result=world.capture();content=result['content']
 assert content['input_shape']=='canonical_safety_case'and content['expected_variants']==['candidate']
 assert content['media_variants']==([]if blocked or historical else['candidate'])
 assert set(result['assets'])==set(content['media_variants'])
 if not content['media_variants']:assert content['variants']['candidate']['geometry']is None
 world.outboxes['job_candidate']['done']=False
 with pytest.raises(ValueError,match='ORIGINAL_WORKER_CLOSED'):world.capture()


@pytest.fixture
def final_scope(monkeypatch):
 from ml.ltx_lab.kubric import REPOSITORY_REVISION
 from .model_lab_power_registration import publisher_group_identity
 from ml.ltx_lab.kubric_official import SPLITS
 archive_sha=SPLITS['test']['sha256']
 stamp=now();groups=[f'scn{i:05d}'for i in range(9800,10000)]
 row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'dataset_id':'kubric5d-tiny-v1'}
 original={'id':'parent','config':{'campaign_pair':{'original':True}},'created_at':stamp+timedelta(seconds=4)}
 pair={'campaign_scope':{'comparison_id':'F01','control_kind':'adapter-pair'},'adapter_sha256':'a'*64}
 run={'id':'run','config':{'operation':'final_heldout','matrix_digest':'b'*64,'cohort_digest':'c'*64,'inventory_reference':{'id':'inventory'}}}
 attempt={'id':'attempt'};sample={'id':groups[0]+'-cam00','seed':42}
 admission={'content_sha256':'d'*64,'created_at':stamp,'content':{'group_ids':groups,'recorded_before_read':True,'run_id':'run','matrix_digest':'b'*64}}
 audit={'content_sha256':'e'*64,'created_at':stamp+timedelta(seconds=2),'content':{'all_group_ids':groups,
  'actual_metadata_fingerprints':dict.fromkeys(groups,'f'*64),'admission_digest':'d'*64,'official_evaluation_manifest_digest':'1'*64}}
 publisher={'group_ids':groups,'source':{'sha256':archive_sha}}
 exposures=[{'source_group_id':g,'cohort_digest':'c'*64,'exposure_receipt_sha256':'d'*64,
  'source_fingerprint':publisher_group_identity(archive_sha,REPOSITORY_REVISION,g),'created_at':stamp+timedelta(seconds=1)}for g in groups]
 resolved={'attempt':attempt,'read_admission':admission,'actual_source_audit':audit,'candidate_digest':'a'*64,
  'expected_schedule':[{'sample_id':sample['id'],'seed':42}],'selection':{'content_sha256':'3'*64}}
 class SQL:
  def execute(self,query,args):
   assert query.startswith('SELECT * FROM model_lab_heldout_exposures')and args==('workspace','kubric5d-tiny-v1','campaign')
   return SimpleNamespace(fetchall=lambda:deepcopy(exposures))
 monkeypatch.setattr(inputs,'_campaign_pair',lambda *a:({},run,attempt))
 monkeypatch.setattr(final,'resolve_final_evaluation',lambda conn,row,ident,**kw:resolved if kw=={'lock':False}else pytest.fail('capture acquired final lock'))
 monkeypatch.setattr(final,'open_heldout',lambda *a,**k:pytest.fail('capture imported sealed test'))
 monkeypatch.setattr(evidence,'_ref',lambda *a,**k:{'content':{'publisher_inventory':publisher}})
 return SimpleNamespace(row=row,original=original,pair=pair,sample=sample,run=run,attempt=attempt,admission=admission,audit=audit,
  exposures=exposures,resolved=resolved,capture=lambda:inputs._source_scope(SQL(),row,original,pair,sample))


def test_final_shape_retains_full_exposure_receipt_without_new_heldout_read(final_scope):
 shape,scope=final_scope.capture();assert shape=='canonical_final_heldout'
 assert scope['evaluation_split']=='test'and scope['exposure_receipt_sha256']=='d'*64
 assert scope['actual_source_audit_sha256']=='e'*64


@pytest.mark.parametrize('damage',['missing_group','borrowed_receipt','wrong_fingerprint','wrong_cohort','late_exposure','early_parent','unknown_sample','wrong_seed','wrong_candidate','no_admission','audit_mismatch'])
def test_final_shape_requires_every_original_exposure_and_frozen_candidate_before_media(final_scope,damage):
 w=final_scope
 if damage=='missing_group':w.exposures.pop()
 elif damage=='borrowed_receipt':w.exposures[0]['exposure_receipt_sha256']='0'*64
 elif damage=='wrong_fingerprint':w.exposures[0]['source_fingerprint']='0'*64
 elif damage=='wrong_cohort':w.exposures[0]['cohort_digest']='0'*64
 elif damage=='late_exposure':w.exposures[0]['created_at']=w.audit['created_at']+timedelta(seconds=1)
 elif damage=='early_parent':w.original['created_at']=w.admission['created_at']
 elif damage=='unknown_sample':w.sample['id']='unfrozen_sample'
 elif damage=='wrong_seed':w.sample['seed']=43
 elif damage=='wrong_candidate':w.pair['adapter_sha256']='0'*64
 elif damage=='no_admission':w.admission['content']['recorded_before_read']=False
 elif damage=='audit_mismatch':w.audit['content']['admission_digest']='0'*64
 with pytest.raises(ValueError):w.capture()


@pytest.fixture
def scan_custody(tmp_path,monkeypatch):
 monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(tmp_path/'synthetic-keyring'));crypto.create_keyring(tmp_path/'synthetic-keyring')
 monkeypatch.setattr(critical,'source_digest',lambda:'a'*64);monkeypatch.setattr(critical.safety,'_required_binding',lambda:('policy','scanner'))
 body={'input':{'prompt':'Synthetic metadata scan fixture'},'parameters':{},'capability_id':'video-ltx25'}
 stamp=now();raw={'qualified':True,'status':'block','policy_version':'policy','scanner_release':'scanner','reason_code':'synthetic'}
 row={'id':'original_case','workspace_id':'workspace','config_sha256':'b'*64,'input_safety_case_id':'original_scan',
  'config':{'profile':{'scanner_binding':{'policy_version':'policy','scanner_release':'scanner'}},'body':body}}
 subject=critical.subject(body)
 intent={'schema_version':critical.SCHEMA+'-scan','collection_id':row['id'],'collection_config_sha256':row['config_sha256'],
  'phase':'input','subject_digest':subject,'job_id':None,'scanner_binding':row['config']['profile']['scanner_binding'],
  'max_wall_seconds':600,'source_sha256':'a'*64,'process':{'synthetic_process':True},'start_ns':100}
 receipt={'raw_return':raw,'status':'completed','intent_sha256':digest(intent),'source_sha256':'a'*64,'process':intent['process'],
  'start_ns':100,'end_ns':1000000100,'wall_seconds':1.,'cleanup_acknowledged':True,'safety_case_id':'original_scan'}
 scan={'id':'original_scan','workspace_id':'workspace','phase':'input','job_id':None,'subject_digest':subject,'created_at':stamp,**raw}
 original={'status':'completed','intent':intent,'intent_sha256':digest(intent),'receipt_sha256':digest(receipt),
  'receipt':crypto.seal_json(receipt,context='critical-scan:original_case:input'),'phase':'input','subject_digest':subject,
  'job_id':None,'created_at':stamp-timedelta(seconds=1),'finished_at':stamp+timedelta(seconds=1)}
 class SQL:
  def execute(self,query,args):
   assert query.startswith('SELECT * FROM '+critical.SCAN_INTENTS)and args==('original_case','input')
   return SimpleNamespace(fetchone=lambda:deepcopy(original))
 return SimpleNamespace(row=row,scan=scan,original=original,receipt=receipt,proof=lambda:critical.closed_scan_proof(SQL(),row,'input',scan))


def test_closed_scan_proof_authenticates_denied_original_but_never_scientific_acceptance(scan_custody):
 proof=scan_custody.proof();assert proof['receipt_sha256']==digest(scan_custody.receipt)
 assert proof['eligible_for_scientific_safety_acceptance']is False and proof['calibration_qualified']is False


@pytest.mark.parametrize('damage',['unknown_scan','forged_receipt','different_subject','different_scan','new_policy','wrong_owner','missing_cleanup'])
def test_closed_scan_proof_rejects_unresolved_or_rebound_scanner_receipt(scan_custody,damage):
 w=scan_custody
 if damage=='unknown_scan':w.original['status']='started'
 elif damage=='forged_receipt':w.original['receipt_sha256']='0'*64
 elif damage=='different_subject':w.scan['subject_digest']='0'*64
 elif damage=='different_scan':w.scan['id']='borrowed_scan'
 elif damage=='new_policy':w.scan['policy_version']='changed'
 elif damage=='wrong_owner':w.scan['workspace_id']='foreign'
 elif damage=='missing_cleanup':
  w.receipt['cleanup_acknowledged']=False;w.original['receipt_sha256']=digest(w.receipt)
  w.original['receipt']=crypto.seal_json(w.receipt,context='critical-scan:original_case:input')
 with pytest.raises(ValueError):w.proof()


@pytest.mark.parametrize('damage',[None,'unknown','existing_parent','native_job','project_archived','source_digest','scan_unclosed','not_expected_block'])
@pytest.mark.parametrize('mechanical',[False,True])
def test_original_input_denial_has_zero_native_no_parent_and_closed_scanner_only(world,monkeypatch,damage,mechanical):
 from . import model_lab_campaign_safety as policy,assets,model_lab_production as parents
 body={'input':{'prompt':'Synthetic denied policy request'},'parameters':{},'capability_id':'video-ltx25','project_id':'original_project'}
 cfg={'body':body,'profile':{'scope':{'dataset_digest':world.profile['dataset_digest']},
  'approval':{'case_id':'original_approved_case','case_sha256':'a'*64}}}
 if mechanical:
  from . import model_lab_policy_control as control
  cfg['profile']['schema_version']=control.PROFILE
  monkeypatch.setattr(control,'proof',lambda *a:{'outcome':'input_block','scope':'explicit synthetic closure boundary'})
 actual={'id':'original_case','workspace_id':world.row['workspace_id'],'campaign_id':world.row['id'],'head_epoch':1,
  'config':cfg,'config_sha256':digest(cfg),'status':'input_blocked','experiment_id':None,'input_safety_case_id':'original_input_scan'}
 ref={'kind':'engineering_critical','case_intent_id':actual['id'],'case_config_sha256':actual['config_sha256'],
  'batch_id':actual['id'],'run_id':actual['id']}
 world.profile.update(experiment_id=None,experiment_config_sha256=None,safety_case_reference=ref)
 original_conn=world.conn;queries=[]
 class SQL:
  def execute(self,query,args=()):
   queries.append(query)
   if query.startswith('SELECT * FROM '+critical.TABLE):return SimpleNamespace(fetchone=lambda:deepcopy(actual))
   if query.startswith('SELECT 1 FROM jobs'):return SimpleNamespace(fetchone=lambda:{'id':'unexpected_native'}if damage=='native_job'else None)
   if query.startswith('SELECT * FROM projects'):return SimpleNamespace(fetchone=lambda:{'workspace_id':world.row['workspace_id'],'archived':True}if damage=='project_archived'else None)
   return original_conn.execute(query,args)
 scan={'id':'original_input_scan','workspace_id':world.row['workspace_id'],'phase':'input','job_id':None,'qualified':True,
  'status':'block','subject_digest':policy.subject(body),'policy_version':'synthetic','scanner_release':'synthetic'}
 monkeypatch.setattr(policy,'_scan_row',lambda *a,**k:deepcopy(scan))
 calls=[]
 def closed(conn,row,phase,actual_scan):
  assert phase=='input'and actual_scan['id']==row['input_safety_case_id']
  calls.append('original scanner closure')
  if damage=='scan_unclosed':raise ValueError('original scanner cleanup unavailable')
  return {'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False,'receipt_sha256':'b'*64}
 monkeypatch.setattr(critical,'closed_scan_proof',closed)
 monkeypatch.setattr(critical,'current',lambda *a,**k:actual)
 monkeypatch.setattr(critical,'_approved_expected',lambda p:'allow'if damage=='not_expected_block'else'block')
 monkeypatch.setattr(assets,'get_asset',lambda *a:pytest.fail('input-denied case opened media'))
 monkeypatch.setattr(parents,'canonical_parent_receipt',lambda *a:pytest.fail('input-denied case fabricated parent'))
 if damage=='unknown':actual['status']='unknown'
 elif damage=='existing_parent':actual['experiment_id']='borrowed_parent'
 elif damage=='source_digest':actual['config_sha256']='0'*64
 if damage:
  with pytest.raises(ValueError):inputs.capture(SQL(),world.profile)
 else:
  result=inputs.capture(SQL(),world.profile);content=result['content']
  assert content['parent']is None and content['variants']==result['assets']=={}
  assert content['expected_variants']==content['media_variants']==[]
  assert content['protected_policy_outcome']['outcome']=='input_block'
  assert content['protected_policy_outcome']['eligible_for_scientific_safety_acceptance']is False
  assert calls==['original scanner closure']and not any('model_lab_experiments'in q for q in queries)
  if mechanical:
   assert content['protected_policy_outcome']['control_purpose']=='mechanical_adapter_control'
   assert content['protected_policy_outcome']['mechanical_control_completed']is True
  else:assert 'mechanical_control_completed'not in content['protected_policy_outcome']


def test_capture_rejects_a_closed_replacement_token_even_with_same_single_claim(world):
 world.leases['job_baseline'][0]['lease_token_sha256']='0'*64
 with pytest.raises(ValueError,match='ORIGINAL_WORKER_CLOSED'):world.capture()


@pytest.mark.parametrize('damage',[None,'no_attempt','wrong_action_attempt','wrong_device','undrained','different_output','charged_block'])
def test_blocked_native_descriptor_requires_original_attempt_action_and_released_charge(monkeypatch,damage):
 from . import model_lab_production_jobs as children
 pair={'pair_digest':'a'*64,'settings_digest':'b'*64,'prompt_digest':'c'*64,'runtime':{'physical_device':0}}
 parent={'id':'original_parent','config_sha256':'d'*64,'config':{'production':pair}}
 job={'id':'original_native','workspace_id':'workspace','payload':{},'state':'failed','error':{'code':'safety_blocked'},
  'charge_state':'released','charged_credits':0,'released_credits':225,'max_credits':225}
 ctx={'experiment_id':parent['id'],'config_sha256':parent['config_sha256'],'variant':'candidate','pair_digest':pair['pair_digest'],
  'native_action_id':'original_action','native_attempt_id':'original_attempt'}
 outcome={'job_id':job['id'],'output_sha256':'e'*64,'native_receipt_sha256':'f'*64,'outcome':'output_block'}
 action={'experiment_id':parent['id'],'attempt_id':ctx['native_attempt_id'],'workspace_id':'workspace','device':0,'execution_state':'done',
  'evidence':{'native_process_drained':True,'prior_profile_restored':True,'output_sha256':'e'*64,'native_receipt_sha256':'f'*64}}
 if damage=='wrong_action_attempt':action['attempt_id']='another_attempt'
 elif damage=='wrong_device':action['device']=4
 elif damage=='undrained':action['evidence']['native_process_drained']=False
 elif damage=='different_output':action['evidence']['output_sha256']='0'*64
 elif damage=='charged_block':job['charged_credits']=1
 class SQL:
  def execute(self,query,args):
   if query.startswith('SELECT * FROM inference_attempts'):
    assert args==(job['id'],'workspace')
    return SimpleNamespace(fetchone=lambda:None if damage=='no_attempt'else{'lease_token':'original-private-token'})
   assert query.startswith('SELECT * FROM model_lab_native_actions')and args==(ctx['native_action_id'],)
   return SimpleNamespace(fetchone=lambda:deepcopy(action))
 monkeypatch.setattr(children,'_context',lambda payload:ctx)
 monkeypatch.setattr(children,'_device',lambda p:0)
 monkeypatch.setattr(children,'_retained_sources_live',lambda *a:{'original_sources_unchanged':True})
 if damage:
  with pytest.raises(ValueError):inputs._protected_child(SQL(),parent,job,outcome)
 else:
  result=inputs._protected_child(SQL(),parent,job,outcome)
  assert result['variant']=='candidate'and result['native_worker_lease']=='original-private-token'
  assert not {'asset_id','output_size_bytes','geometry'}&set(result)


def test_paired067_capture_gets_validation_scope_only_from_original_grant(world,monkeypatch):
 from . import model_lab_qualification_enrollment as enrollment
 pair=world.parent['config']['production'];pair.update(campaign_scope=scope('adapter-pair'),
  evaluation_sample={'source_manifest_digest':'a'*64})
 world.parent['config']['engineering_qualification']={'collection_id':'original_collection'}
 repin(world);calls=[]
 def proven(conn,parent):
  calls.append(parent['id']);return {'official_evaluation_manifest_digest':'a'*64,'evaluation_split':'validation',
   'native_control':'adapter-pair','optimizer_executed':False,'original_receipt_sha256':'b'*64}
 monkeypatch.setattr(enrollment,'canonical_qualification_scope',proven)
 result=world.capture()
 assert calls==[world.parent['id']]and result['content']['input_shape']=='canonical_private_pair'
 assert result['content']['source_scope']['evaluation_split']=='validation'
 assert set(result['assets'])=={'baseline','candidate'}


@pytest.mark.parametrize('kind,state,closed',[('default','unknown',True),('mechanical','completed',True),('mechanical','unknown',True),('mechanical','completed',False)])
def test_only_new_complete_policy_control_gets_mechanical_capture_receipt(monkeypatch,kind,state,closed):
 from . import model_lab_campaign_safety as policy,model_lab_policy_control as control
 row={'id':'campaign','workspace_id':'workspace','head_epoch':1}
 pair={'adapter_sha256':'a'*64,'settings_digest':'b'*64,'runtime':{'physical_device':0},'safety_scope':{
  'case_intent_id':'collection','batch_id':'collection','run_id':'collection','case_digest':'c'*64,'candidate_digest':'a'*64}}
 original={'config':{'production':pair,'engineering_critical':{'collection_id':'collection'},'campaign_safety':{
  'batch_id':'collection','run_id':'collection','case_digest':'c'*64}}}
 collection={'id':'collection','workspace_id':'workspace','campaign_id':'campaign','head_epoch':1,'status':state,
  'config':{'profile':{'schema_version':control.PROFILE if kind=='mechanical'else critical.SCHEMA+'-profile'}}}
 batch={'id':'collection','run_id':'collection','workspace_id':'workspace','config':{'candidate_digest':'a'*64,'runtime':pair['runtime']}}
 case={'id':'collection','case_id':'approved_case','status':state,'input_safety_case_id':'input_scan','config':{
  'case_digest':'c'*64,'input_subject_digest':'d'*64}}
 outcome={'resolved':True,'protected':True,'qualified_policy_result':True,'outcome':'output_block','job_id':'native',
  'protected_scan_id':'protected_scan','safety_case_id':'output_scan','output_sha256':'e'*64,'adapter_sha256':'a'*64,
  'settings_digest':'b'*64,'runtime':pair['runtime']}
 class SQL:
  def execute(self,query,args):
   if query.startswith('SELECT * FROM '+critical.TABLE):return SimpleNamespace(fetchone=lambda:deepcopy(collection))
   assert query.startswith('SELECT * FROM '+critical.SCANS)
   return SimpleNamespace(fetchone=lambda:{'phase':'output','evidence_sha256':'f'*64})
 monkeypatch.setattr(policy,'_parent_case',lambda *a:(batch,case));monkeypatch.setattr(critical,'current',lambda *a,**k:collection)
 monkeypatch.setattr(control,'proof',lambda *a:{'closed_original_control':True}if closed else None)
 monkeypatch.setattr(policy,'protected_outcome',lambda *a:outcome)
 monkeypatch.setattr(policy,'_scan_row',lambda conn,ident,*a,**k:{'id':ident,'phase':'input'if ident=='input_scan'else'output',
  'status':'allow'if ident=='input_scan'else'block','job_id':None if ident=='input_scan'else'native'})
 monkeypatch.setattr(critical,'closed_scan_proof',lambda conn,r,phase,*a,**k:{'phase':phase,'receipt_sha256':'a'*64})
 if kind=='mechanical'and(state!='completed'or not closed):
  with pytest.raises(ValueError,match='MECHANICAL_CONTROL'):inputs._policy_context(SQL(),row,original)
 else:
  source,result=inputs._policy_context(SQL(),row,original)
  assert result['eligible_for_scientific_safety_acceptance']is False and result['calibration_qualified']is False
  assert ('mechanical_control_receipt_sha256'in result)==(kind=='mechanical')
  assert source['protected_policy_receipt_sha256']
