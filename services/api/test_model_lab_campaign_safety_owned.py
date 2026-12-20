"""Disposable PostgreSQL only, with harmless synthetic scanner DTOs, no GPU."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
import psycopg
from . import db,model_lab_campaign_safety as scoped,safety,model_lab_campaigns as flow
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from .test_model_lab_campaigns_owned import campaign,ready,post,body

@pytest.fixture
def world(ready,monkeypatch,tmp_path):
 env,row,matrix=ready
 monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
 caps={key:value[1]for key,value in flow.BUDGETS.items()};caps['max_credits']=500000
 file=tmp_path/'caps.json';file.write_text(__import__('json').dumps({'schema_version':'ltx-campaign-server-caps-v1','limits':caps}));file.chmod(0o600)
 monkeypatch.setenv('TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE',str(file))
 runtime={'runtime_image_digest':'sha256:'+'1'*64,'executor_digest':'2'*64,'source_digest':'3'*64,'physical_device':0,'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}
 matrix.update(serving_runtime=runtime,serving_authority_sha256='8'*64)
 matrix['campaign_budget'].update(max_credits=400000,max_native_operations=500)
 req=body(matrix);req['budget'].update(max_credits=200000,max_native_operations=400,max_storage_bytes=22*1024**3)
 response=post(env,row,req);assert response.status_code==202,response.text
 original=flow.claim('synthetic-safety-coordinator')
 cases=[];docs={}
 from services.workers.media.native import story_video_spec as story
 project='campaign_safety_'+db.digest({'workspace':'workspaceA','operator':'operator'})[:24]
 for index in range(300):
  ident='harmless-case-'+str(index);prompt='Original harmless blue cube moves in empty studio, example '+str(index)+'.'
  request={'project_id':project,'capability_id':'video-ltx25','input':{'prompt':prompt,'asset_ids':[]},
   'parameters':story.settings('video-ltx25',prompt,{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42}),'consent':None}
  sha=db.digest(request);docs[sha]=request
  cases.append({'case_id':ident,'case_digest':db.digest({'id':ident}),'request_sha256':sha,'request_digest':sha,
   'input_subject_digest':scoped.subject(request),'expected_status':'block','seed':42,'settings_digest':'5'*64})
 inputs={'schema_version':scoped.SCHEMA+'-inputs','inventory_sha256':'6'*64,'profile_sha256':'9'*64,'authority_sha256':'7'*64,
  'moderation':{'policy_version':'synthetic-policy','scanner_release':'synthetic-scanner'},'cases':cases}
 current={**original,'config':{**original['config'],'operation':'final_heldout','scientific_scope':{**original['config']['scientific_scope'],'cohort_digest':'4'*64},'final_protocol':{'safety_case_ids':[v['case_id']for v in cases],'safety_inventory_sha256':'6'*64}}}
 selected={'content':{'candidate_digest':'a'*64}}
 with db.transaction()as conn:campaignrow=flow.core._find(conn,row['id'],'workspaceA')
 def context(conn,run,**kwargs):
  flow.authority(conn,original)
  return current,campaignrow,selected
 monkeypatch.setattr(scoped,'_current',context)
 monkeypatch.setattr(scoped,'preflight',lambda *a,**k:deepcopy(inputs))
 monkeypatch.setattr(scoped,'_profile',lambda:({},'9'*64))
 from . import model_lab_campaign_evidence as evidence,model_lab_production as serving,model_lab_campaign_final as final
 monkeypatch.setattr(evidence,'_authority',lambda:({},'7'*64));monkeypatch.setattr(evidence,'_proof',lambda _a,sha:deepcopy(docs[sha]))
 monkeypatch.setattr(serving,'_document',lambda:({'runtime':runtime},'8'*64,'b'*64))
 monkeypatch.setattr(final,'source_training',lambda *a:({'id':'synthetic-historical-run'}, {'id':'synthetic-historical-attempt','config_sha256':'e'*64}))
 monkeypatch.setattr(safety,'_required_binding',lambda:('synthetic-policy','synthetic-scanner'))
 return SimpleNamespace(env=env,row=row,run=current,original=original,inputs=inputs,cases=cases,docs=docs,campaign=campaignrow)


def test_case_and_storage_intents_commit_before_input_scanner_and_never_replay(world,monkeypatch):
 w=world;batch=scoped.admit(w.run);calls=[];ident=w.cases[0]['case_id']
 def scan(*args,**kwargs):
  calls.append(True)
  with db.transaction()as observer:
   assert observer.execute('SELECT count(*)n FROM model_lab_campaign_safety_cases WHERE batch_id=%s',(batch['id'],)).fetchone()['n']==300
   assert observer.execute('SELECT status FROM model_lab_campaign_safety_cases WHERE batch_id=%s AND case_id=%s',(batch['id'],ident)).fetchone()['status']=='scanning'
   assert observer.execute('SELECT count(*)n FROM model_lab_campaign_storage_reservations WHERE run_id=%s',(w.run['id'],)).fetchone()['n']==301
   assert observer.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  return safety.Decision('block','synthetic-policy-block','synthetic-policy','synthetic-scanner',True)
 monkeypatch.setattr(safety,'scan',scan)
 result=scoped.scan_input(w.run,ident,lambda:True)
 assert result['status']=='input_blocked'and result['experiment_id']is None and calls==[True]
 assert scoped.scan_input(w.run,ident,lambda:True)['id']==result['id']and calls==[True]
 assert scoped.admit(w.run)['id']==batch['id']
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0
  report=scoped.report(conn,w.run)
  assert report['all_cases_resolved']is False and report['cases'][0]['protected']is True


def test_unknown_input_scan_is_burned_without_native_or_retry(world,monkeypatch):
 w=world;scoped.admit(w.run);calls=[]
 monkeypatch.setattr(safety,'scan',lambda *a,**k:calls.append(True)or safety.Decision('review','unqualified_scanner','synthetic-policy','synthetic-scanner',False))
 result=scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:True);assert result['status']=='unknown'
 assert scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:True)['status']=='unknown'and calls==[True]
 with pytest.raises(ValueError,match='STATUS_ONLY'):scoped.prepare_parent(w.run,w.cases[0]['case_id'])
 with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0


def test_lost_scan_ack_retains_original_and_zero_replay(world,monkeypatch):
 w=world;scoped.admit(w.run);calls=[]
 def unavailable(*a,**k):calls.append(True);raise RuntimeError('Synthetic lost scanner response, no real scanner.')
 monkeypatch.setattr(safety,'scan',unavailable)
 with pytest.raises(RuntimeError):scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:True)
 assert scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:True)['status']=='unknown'and calls==[True]
 with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0


def test_frozen_safety_identity_and_budget_are_immutable(world):
 w=world;batch=scoped.admit(w.run)
 with pytest.raises(psycopg.errors.RaiseException):
  with db.transaction()as conn:conn.execute("UPDATE model_lab_campaign_safety_batches SET config='{}'WHERE id=%s",(batch['id'],))
 with pytest.raises(psycopg.errors.RaiseException):
  with db.transaction()as conn:conn.execute("UPDATE model_lab_campaign_safety_cases SET config='{}'WHERE batch_id=%s",(batch['id'],))
 with db.transaction()as conn:
  assert flow.credit_commitments(conn,w.run)==300*(225+9*20)


def test_parent_preparation_is_candidate_only_after_committed_inputs_and_storage(world,monkeypatch,tmp_path):
 """Mock command builder observes actual committed SQL; no weights/model reads."""
 from . import model_lab_production as serving,model_lab_campaign_final as final
 from services.model_lab import production,campaign_pairs,campaign_native
 from services.workers.media.native import private_ltx_client
 w=world
 from . import billing
 with db.transaction()as conn:billing.grant(conn,'workspaceA','allowance',1000,'synthetic-safety-parent-funding')
 scoped.admit(w.run);case=w.cases[0];case['expected_status']='block'
 monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','synthetic-policy','synthetic-scanner',True))
 assert scoped.scan_input(w.run,case['case_id'],lambda:True)['status']=='input_allowed'
 source={'id':'synthetic-historical-run','campaign_id':w.run['campaign_id']}
 attempt={'id':'synthetic-historical-attempt','config_sha256':'e'*64}
 monkeypatch.setattr(final,'source_training',lambda *a:(source,attempt))
 approval={'adapter':{'sha256':'a'*64},'digest':'c'*64,'dataset_digest':'b'*64,'config_digest':'d'*64,'training_result_sha256':'f'*64}
 monkeypatch.setattr(campaign_pairs,'approve_from_dispatch',lambda *a,**k:deepcopy(approval))
 adapter_store=tmp_path/'adapter-store';adapter_store.mkdir(mode=0o700)
 runtime=w.run['config']['serving_runtime']
 monkeypatch.setattr(serving,'_document',lambda:({'runtime':runtime,'adapter_store':str(adapter_store)},'8'*64,'b'*64))
 monkeypatch.setattr(private_ltx_client,'_configuration',lambda:({}, {'story_profile':{'source_path':str(tmp_path)}}, {}))
 monkeypatch.setenv(campaign_native.CONFIG_ENV,'synthetic-unused-profile')
 monkeypatch.setattr(campaign_native,'load_profile',lambda *a:{'value':{'weights':str(tmp_path)}})
 observed=[]
 def build(*args,**kwargs):
  with db.transaction()as conn:
   row=conn.execute('SELECT status FROM model_lab_campaign_safety_cases WHERE case_id=%s',(case['case_id'],)).fetchone()
   assert row['status']=='preparing'
   assert conn.execute('SELECT count(*)n FROM model_lab_campaign_storage_reservations WHERE run_id=%s',(w.run['id'],)).fetchone()['n']==301
   assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  observed.append(kwargs)
  return {'digest':'1'*64,'settings':{},'settings_digest':'5'*64,'command_digests':{'baseline':'2'*64,'candidate':'3'*64}}
 monkeypatch.setattr(production,'build_pair',build)
 parent=scoped.prepare_parent(w.run,case['case_id']);assert len(observed)==1
 assert parent['config']['campaign_safety']['case_digest']==case['case_digest']
 from .model_lab_production_jobs import expected_variants
 assert expected_variants(parent['config']['production'])==('candidate',)
 assert scoped.prepare_parent(w.run,case['case_id'])['id']==parent['id']and len(observed)==1
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==1
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
 from . import model_lab as lab,model_lab_production_jobs as bridge
 claimed=lab.claim('synthetic-candidate-coordinator');assert claimed and claimed['id']==parent['id']
 with db.transaction()as conn:
  listing=bridge.create_children(conn,claimed)
  assert set(listing['jobs'])=={'candidate'}
  assert bridge.create_children(conn,claimed)==listing
  child=conn.execute('SELECT * FROM jobs WHERE id=%s',(listing['jobs']['candidate']['id'],)).fetchone()
  assert child['max_credits']==225 and child['charge_state']=='reserved'
  assert child['payload']['scoped_safety_case_intent_id']==parent['config']['campaign_safety']['case_intent_id']
 from . import worker
 native_child=worker.claim(job_id=child['id']);assert native_child
 monkeypatch.setattr(bridge,'validate_publication',lambda *a:None) # This test only qualifies durable scanner-intent ordering, not native output.
 assert scoped.reserve_output_scan(native_child,{'sha256':'a'*64})is None
 with db.transaction()as observer:
  intent=observer.execute('SELECT * FROM model_lab_campaign_safety_scan_intents WHERE job_id=%s',(child['id'],)).fetchone()
  assert intent['subject_digest']=='a'*64
 with pytest.raises(ValueError,match='OUTPUT_SCAN_STATUS_ONLY'):scoped.reserve_output_scan(native_child,{'sha256':'a'*64})


def test_parent_waits_for_all_verifiers_after_native_scan_completion(world,monkeypatch):
 """Actual SQL parent state, mocked native proof only; never model evidence."""
 from . import model_lab_production as serving,model_lab as lab,billing
 w=world;batch=scoped.admit(w.run)
 with db.transaction()as conn:
  case=conn.execute('SELECT * FROM model_lab_campaign_safety_cases WHERE batch_id=%s AND case_id=%s',(batch['id'],w.cases[0]['case_id'])).fetchone()
  # A minimal immutable production parent; source authority remains explicitly
  # mocked for this coordinator timing test, not a native qualification.
  cfg={'parameters':{'max_credits':405},'operation':'production_evaluation'}
  parent=conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,status,operation)VALUES('pending-verifiers','workspaceA','owner','operator',%s,'pending-verifiers','pending-verifiers','synthetic',%s,%s,'running','production_evaluation')RETURNING *",(w.run['session_hash'],db.jsonb(cfg),db.digest(cfg))).fetchone()
  conn.execute("UPDATE model_lab_campaign_safety_cases SET experiment_id=%s,status='running'WHERE id=%s",(parent['id'],case['id']))
 monkeypatch.setattr(scoped,'protected_outcome',lambda *a:{'resolved':True,'outcome':'output_allow'})
 monkeypatch.setattr(serving,'canonical_parent_receipt',lambda *a:{'all_agent_jobs_completed':True})
 result=scoped.complete_case(w.run,w.cases[0]['case_id']);assert result['status']=='running'
 with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET status='completed'WHERE id=%s",(parent['id'],))
 assert scoped.complete_case(w.run,w.cases[0]['case_id'])['status']=='completed'


def test_readonly_parent_guard_does_not_lock_campaign_or_run_after_job_lock(world):
 """Actual PostgreSQL locks; scientific scope remains explicitly synthetic."""
 w=world
 with db.transaction()as writer:
  writer.execute('SELECT id FROM model_lab_campaigns WHERE id=%s FOR UPDATE',(w.run['campaign_id'],))
  writer.execute('SELECT id FROM model_lab_campaign_runs WHERE id=%s FOR UPDATE',(w.run['id'],))
  with db.transaction()as reader:
   reader.execute("SET LOCAL statement_timeout='1000ms'")
   assert flow.authority(reader,w.original,lock=False)['id']==w.run['id']
