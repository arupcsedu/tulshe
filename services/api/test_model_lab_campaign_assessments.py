"""CPU authentication and blinding fixtures; never genuine human approvals."""
from copy import deepcopy
from types import SimpleNamespace
import json

import pytest
from fastapi import HTTPException

from . import model_lab_campaign_assessments as reviews,crypto
from .db import digest
from .test_model_lab_power_registration import Result


def blind_target(*,kind='visual_quality'):
 scope={'schema_version':'ltx-canonical-validation-unit-v1','campaign_id':'campaign','workspace_id':'workspace','head_epoch':1,
  'evaluation_split':'validation','training_manifest_digest':'a'*64,'official_evaluation_manifest_digest':'b'*64,
  'sample_id':'scn09600-cam00','group_id':'scn09600','seed':42,'endpoint':kind,
  'inference_settings_digest':'c'*64,'qualified_metric_receipt_digest':'d'*64,
  'metric_id':'human_consensus','method_id':'human_consensus_v1',
  'baseline_job_id':'base-job','candidate_job_id':'candidate-job','baseline_artifact_sha256':'e'*64,'candidate_artifact_sha256':'f'*64}
 original=digest(scope);assignment={'order':['candidate','baseline'],'nonce':'1'*64}
 blind=digest({'scope_sha256':original,**assignment});scope['blinding_digest']=blind
 return {'id':'target','campaign_id':'campaign','workspace_id':'workspace','head_epoch':1,'kind':kind,
  'scope':scope,'scope_sha256':original,'blind_order':assignment,'blinding_digest':blind,'target_digest':digest(scope)}


class Connection:
 def __init__(self,target):self.target=target;self.saved=[];self.calls=[];self.sealed=False
 def execute(self,sql,params):
  self.calls.append((sql,params))
  if 'FROM model_lab_campaign_review_targets' in sql:
   if 'scope_sha256=%s' in sql:return Result([self.target]if self.target['scope_sha256']==params[-1]else[])
   return Result([self.target])
  if 'INSERT INTO model_lab_campaign_review_targets' in sql:
   names=['id','campaign_id','workspace_id','head_epoch','kind','scope','scope_sha256','blind_order','blinding_digest','target_digest']
   self.target={name:value.obj if hasattr(value,'obj')else value for name,value in zip(names,params)};return Result([])
  if 'FROM model_lab_experiments' in sql:return Result([{'config':self.config}])
  if 'SELECT id FROM jobs' in sql:return Result([{'id':'base-job'},{'id':'candidate-job'}])
  if 'SELECT * FROM model_lab_campaign_assessments WHERE reviewer_id' in sql:return Result(self.saved)
  if 'SELECT id,content_sha256' in sql:return Result([])
  if 'FROM model_lab_measurement_units' in sql:return Result([{'id':'frozen-unit'}]if self.sealed else[])
  if 'pg_advisory_xact_lock' in sql:return Result([])
  if 'INSERT INTO model_lab_campaign_assessments' in sql:
   content=params[-2].obj if hasattr(params[-2],'obj')else params[-2]
   self.saved.append({'id':params[0],'content':content,'content_sha256':params[-1]});return Result([])
  pytest.fail('Unexpected assessment query '+sql)


@pytest.fixture
def world(tmp_path,monkeypatch):
 from . import model_lab_production_jobs as media
 target=blind_target();conn=Connection(target)
 campaign={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'}
 actor={'user_id':'independent-human','token_hash':'synthetic-session'};workspace={'id':'workspace','role':'editor'}
 stepups=[];children=[];audits=[]
 monkeypatch.setattr(reviews.identity,'scoped',lambda *_a,**_k:(actor,workspace))
 monkeypatch.setattr(reviews,'require_stepup',lambda *_:stepups.append(actor['user_id']))
 monkeypatch.setattr(reviews.core,'_find',lambda *_:campaign)
 monkeypatch.setattr(reviews.core,'require_current',lambda *_:None)
 monkeypatch.setattr(reviews,'audit',lambda *_a,**_k:audits.append(_a))
 monkeypatch.setattr(media,'canonical_child_receipt',lambda _c,ident,_w:children.append(ident)or{'asset_id':ident+'-asset','output_sha256':('e'if ident=='base-job'else'f')*64,'output_size_bytes':1024 if ident=='base-job' else 2048})
 keyring=tmp_path/'synthetic-keyring.json';crypto.create_keyring(keyring)
 monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(keyring));monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local')
 request=SimpleNamespace(headers={'idempotency-key':'original-assessment'},base_url='http://synthetic.local/')
 body={'target_digest':target['target_digest'],'decision':'approve','scores':{'A':.1,'B':.8},
  'attestation':'I personally reviewed both synthetic fixture clips independently.'}
 return SimpleNamespace(conn=conn,target=target,campaign=campaign,actor=actor,workspace=workspace,
  request=request,body=body,stepups=stepups,children=children,audits=audits)


def test_independent_stepup_submission_maps_blinded_scores_and_encrypts_attestation(world):
 w=world;result=reviews.submit(w.conn,w.request,'campaign','target',w.body)
 stored=w.conn.saved[0];content=stored['content']
 assert w.stepups==['independent-human']and w.children==['base-job','candidate-job']
 assert content['scores']=={'candidate':.1,'baseline':.8}
 assert w.body['attestation']not in json.dumps(content)
 assert crypto.open_json(content['attestation_ciphertext'],context='model-lab-campaign-assessment:'+stored['id'])=={'attestation':w.body['attestation']}
 assert content['binding_digest']==w.target['target_digest']and content['blinding_digest']==w.target['blinding_digest']
 assert result['quality_approval_granted']is False
 assert reviews.submit(w.conn,w.request,'campaign','target',w.body)==result and len(w.conn.saved)==1


def test_self_review_and_missing_strong_authentication_do_not_write_assessments(world,monkeypatch):
 w=world;w.actor['user_id']='operator'
 with pytest.raises(HTTPException)as error:reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert error.value.status_code==403 and w.conn.saved==[]
 w.actor['user_id']='independent-human'
 monkeypatch.setattr(reviews,'require_stepup',lambda *_:(_ for _ in()).throw(HTTPException(403,'strong-auth-required')))
 with pytest.raises(HTTPException):reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert w.conn.saved==[]


@pytest.mark.parametrize('damage',['nan','bool','range','decision','short_attestation','unknown_field','stale_target','missing_key'])
def test_invalid_or_stale_browser_scores_never_become_human_evidence(world,damage):
 w=world
 if damage=='nan':w.body['scores']['A']=float('nan')
 elif damage=='bool':w.body['scores']['B']=True
 elif damage=='range':w.body['scores']['A']=1.01
 elif damage=='decision':w.body['decision']='model-approved'
 elif damage=='short_attestation':w.body['attestation']='yes'
 elif damage=='unknown_field':w.body['qualified']=True
 elif damage=='stale_target':w.body['target_digest']='0'*64
 elif damage=='missing_key':w.request.headers={}
 with pytest.raises(HTTPException):reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert w.conn.saved==[]


def test_immutable_reviewer_identity_cannot_replace_scores_on_retry(world):
 w=world;reviews.submit(w.conn,w.request,'campaign','target',w.body)
 w.body['scores']['A']=.9
 with pytest.raises(HTTPException)as error:reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert error.value.status_code==409 and len(w.conn.saved)==1


def test_frozen_human_aggregate_cannot_be_changed_by_adding_a_later_favorable_review(world):
 w=world;w.conn.sealed=True
 with pytest.raises(HTTPException)as error:reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert error.value.status_code==409 and w.conn.saved==[]


@pytest.mark.parametrize('damage',['order','nonce','scope','commitment'])
def test_blind_assignment_mapping_is_hash_bound_not_an_editable_order(world,damage):
 w=world
 if damage=='order':w.target['blind_order']['order'].reverse()
 elif damage=='nonce':w.target['blind_order']['nonce']='0'*64
 elif damage=='scope':w.target['scope_sha256']='0'*64
 else:w.target['blinding_digest']='0'*64
 with pytest.raises(ValueError,match='BLIND_ORDER_CHANGED'):reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert w.conn.saved==[]


def test_review_delivery_exposes_only_A_B_and_no_private_mapping(world,monkeypatch):
 from . import assets
 monkeypatch.setattr(assets,'download',lambda _c,_w,ident,*_a,**_k:{'url':'/retained/'+digest(ident),'filename':'clip.mp4'})
 value=reviews.target(world.conn,world.request,'campaign','target')
 assert set(value['samples'])=={'A','B'}
 assert value['samples']['A']['sha256']=='f'*64 and value['samples']['A']['size_bytes']==2048
 assert value['samples']['B']['sha256']=='e'*64 and value['samples']['B']['size_bytes']==1024
 assert all(sample['mime_type']=='video/mp4'for sample in value['samples'].values())
 assert not({'blind_order','scope','baseline_job_id','candidate_job_id'}&set(value))


def test_design_attestations_accept_no_media_scores_and_preserve_objections(world):
 w=world;scope={'schema_version':'ltx-campaign-design-target-v1','kind':'campaign_budget',
  'binding_digest':'2'*64,'review_document':{'declared_ceilings':{'virtual_credits':1000}}}
 w.target.update(kind='campaign_budget',scope=scope,scope_sha256=digest(scope),target_digest='2'*64,blind_order=None,blinding_digest=digest(scope))
 w.body.update(target_digest='2'*64,scores=None,decision='needs-correction')
 reviews.submit(w.conn,w.request,'campaign','target',w.body)
 assert w.conn.saved[0]['content']['scores']is None and w.conn.saved[0]['content']['decision']=='needs-correction'
 assert w.children==[]


def test_final_human_target_uses_actual_final_manifest_without_validation_cohort(world,monkeypatch):
 from . import model_lab_campaign_evidence as evidence,model_lab_production as production,model_lab_production_jobs as media,model_lab_campaign_final as final
 w=world;settings={'content':{'settings':{'parameters':{'seed':42}},'settings_digest':digest({'parameters':{'seed':42}})}}
 parent={'id':'parent','campaign_id':'campaign','head_epoch':1,'state':'completed','all_agent_jobs_completed':True,
  'settings_digest':settings['content']['settings_digest'],'pair_digest':'1'*64,
  'campaign_scope':{'sample_id':'scn09800-cam00','seed':42,'comparison_id':'F01','run_id':'final-run'}}
 w.conn.config={'production':{'parameters':{'seed':42}},'dataset':{'digest':'a'*64}}
 monkeypatch.setattr(reviews.core,'_operator_campaign',lambda *_:w.campaign)
 monkeypatch.setattr(production,'canonical_parent_receipt',lambda *_:parent)
 monkeypatch.setattr(evidence,'_ref',lambda _c,_r,_ref,*,kinds:settings if'inference_settings'in kinds else{
  'content_sha256':'2'*64,'content':{'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[]}}})
 observed=[]
 monkeypatch.setattr(final,'_bound_record',lambda _c,_r,kind,run:observed.append((kind,run))or{
  'content':{'official_evaluation_manifest_digest':'3'*64}})
 def child(_conn,ident,_workspace):
  return {'id':ident,'experiment_id':'parent','variant':'baseline'if ident=='base-job'else'candidate',
   'pair_digest':'1'*64,'settings_digest':parent['settings_digest'],'output_sha256':digest(ident),
   'native_process_drained':True,'prior_profile_restored':True}
 monkeypatch.setattr(media,'canonical_child_receipt',child)
 result=reviews.prepare_target(w.conn,'campaign',workspace_id='workspace',operator_id='operator',
  experiment_id='parent',kind='visual_quality',metric_reference={},settings_reference={})
 assert observed==[('actual_final_source_audit','final-run')]
 assert w.conn.target['scope']['official_evaluation_manifest_digest']=='3'*64
 assert w.conn.target['scope']['evaluation_split']=='test'and result['target_digest']==digest(w.conn.target['scope'])


def test_design_target_status_recovers_only_current_accounts_prior_submission(world,monkeypatch):
 w=world;scope={'schema_version':'ltx-campaign-design-target-v1','kind':'campaign_budget','binding_digest':'2'*64,'review_document':{'declared_ceilings':{'virtual_credits':1000}}}
 w.target.update(kind='campaign_budget',scope=scope,scope_sha256=digest(scope),target_digest='2'*64,blind_order=None,blinding_digest=digest(scope))
 original=w.conn.execute;prior={'id':'own-original-assessment','content_sha256':'7'*64,'created_at':'synthetic-time'}
 def execute(sql,params):
  if 'SELECT id,content_sha256' in sql:return Result([prior]if params[1]=='independent-human'else[])
  return original(sql,params)
 monkeypatch.setattr(w.conn,'execute',execute)
 value=reviews.target(w.conn,w.request,'campaign','target');assert value['submitted']==prior and w.children==[]
 w.actor['user_id']='another-independent-human'
 assert reviews.target(w.conn,w.request,'campaign','target')['submitted']is None
