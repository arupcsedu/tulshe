"""Disposable PostgreSQL model-lab authority/idempotency/lease tests; no GPU."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from .test_operations import environment
from . import db, model_lab as lab, model_lab_api
from .test_model_lab import ready,measurement

@pytest.fixture(autouse=True)
def owned_boundary():
 import os
 from psycopg.conninfo import conninfo_to_dict
 supplied=os.getenv('DATABASE_URL')
 if not supplied:pytest.skip('Use the explicit owned_postgres CPU wrapper.')
 value=conninfo_to_dict(supplied)
 assert value.get('host')=='127.0.0.1'and value.get('port')not in {None,'','5432','55432'}and value.get('user')==value.get('dbname')=='cpu_qa'

@pytest.fixture
def owned(environment,monkeypatch):
 env=environment;env['client'].app.include_router(model_lab_api.router)
 monkeypatch.setattr(lab,'readiness',ready)
 with db.transaction()as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','operator','editor')")
 return env

def create(env,key='request-one',**fields):
 return env['client'].post('/v1/model-lab/experiments',headers={**env['headers']('operator'),'Idempotency-Key':key},json={'request_id':key,**fields})

def getrow(ident):
 with db.transaction()as conn:return conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ident,)).fetchone()

def start(env):
 response=create(env);assert response.status_code==202,response.text
 row=lab.claim('worker-one');assert row and row['id']==response.json()['id']
 return row

def canonical_fixture(row,role,round=0,credits=20,**payload_overrides):
 """Database-only receipt fixture, never a claim of model/GPU execution."""
 slot=role+'-'+str(round);job_id=db.uid('testjob');quote_id=db.uid('testquote')
 context={'experiment_id':row['id'],'slot':slot,'role':role,'round':round,'config_sha256':row['config_sha256']}
 payload={'internal_purpose':'model_lab','model_lab_context':context,'capability_id':'text-qwen38-27b-64k-bf16','mode':'text','route':'native-sglang-text-64k-bf16','parameters':{'max_output_tokens':512},**payload_overrides}
 with db.transaction()as conn:
  conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('fixture-project','workspaceA','CPU authority fixture') ON CONFLICT DO NOTHING")
  lab.agent_call_intent(conn,row,slot,role,round,'f'*64)
  conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,'workspaceA','operator','fixture-project',%s,now()+interval '1 hour')",(quote_id,db.jsonb(payload)))
  conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits,charged_credits) VALUES(%s,'workspaceA','operator','fixture-project',%s,%s,%s,%s,'completed','settled',%s,%s)",(job_id,quote_id,job_id,'a'*64,db.jsonb(payload),credits,credits))
  lab.agent_call_bind(conn,row,slot,quote_id,job_id,credits)
 return job_id

def candidate_fixture(row):
 lab.reserve_native(row,'native-fixture','native-attempt-fixture')
 lab.native_state(row,'native-fixture','done',{'native_confirmed':True,'adapter_sha256':'b'*64})
 return lab.register_candidate(row,{'adapter_sha256':'b'*64,'runtime_image_digest':row['config']['runtime']['runtime_image_digest'],'executor_digest':row['config']['runtime']['executor_digest'],'native_action_id':'native-fixture'})

def test_readonly_member_can_see_schema_but_cannot_train(owned):
 schema=owned['client'].get('/v1/model-lab/schema',headers=owned['headers']()).json()
 assert not schema['authorization']['can_create']and len(schema['roles'])==7
 denied=owned['client'].post('/v1/model-lab/experiments',headers={**owned['headers'](),'Idempotency-Key':'denied'},json={'request_id':'denied'})
 assert denied.status_code==403

def test_admission_and_get_by_request_are_scoped_and_idempotent(owned):
 first=create(owned);assert first.status_code==202,first.text
 replay=create(owned);assert replay.status_code==202 and replay.json()['id']==first.json()['id']
 conflict=create(owned,rank=4);assert conflict.status_code==409
 lookup=owned['client'].get('/v1/model-lab/experiments/by-request/request-one',headers=owned['headers']('operator'))
 assert lookup.status_code==200 and lookup.json()['id']==first.json()['id']
 assert owned['client'].get('/v1/model-lab/experiments/'+first.json()['id'],headers=owned['headers']('other','workspaceB')).status_code==404
 assert owned['client'].get('/v1/model-lab/experiments/by-request/request-one',headers=owned['headers']('other','workspaceB')).status_code==404
 assert len(first.json()['agents'])==7 and all(r['status']=='pending'for r in first.json()['agents'])
 assert all(r['value']is None for r in first.json()['metrics'])

def test_database_refuses_configuration_rewrite(owned):
 ident=create(owned).json()['id']
 with pytest.raises(Exception),db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET config='{}' WHERE id=%s",(ident,))
 assert getrow(ident)['config']['base']['upstream_revision']==lab.base.UPSTREAM_REVISION

def test_concurrent_admission_produces_one_seven_lane_experiment(owned):
 with ThreadPoolExecutor(max_workers=4)as pool:responses=list(pool.map(lambda _:create(owned),range(4)))
 assert all(r.status_code==202 for r in responses)
 assert len({r.json()['id']for r in responses})==1
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*) n FROM model_lab_experiments').fetchone()['n']==1
  assert conn.execute('SELECT count(*) n FROM model_lab_tasks').fetchone()['n']==7

@pytest.mark.parametrize('mutation',["UPDATE users SET is_staff=false WHERE id='operator'","UPDATE sessions SET revoked_at=now() WHERE user_id='operator'","UPDATE session_stepups SET expires_at=now() WHERE token_hash IN (SELECT token_hash FROM sessions WHERE user_id='operator')","DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='operator'"])
def test_authority_is_rechecked_before_worker_execution(owned,mutation):
 ident=create(owned).json()['id']
 with db.transaction()as conn:conn.execute(mutation)
 assert lab.claim('worker-one')is None
 assert getrow(ident)['status']=='blocked'

def test_expired_worker_is_fenced_and_new_worker_recovers_original_intent(owned):
 row=start(owned);assert lab.claim('worker-two')is None
 lab.reserve_native(row,'native-original','attempt-original')
 with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second' WHERE id=%s",(row['id'],))
 nextrow=lab.claim('worker-two');assert nextrow['recovery_required']and nextrow['attempt']==2
 with pytest.raises(HTTPException):lab.record_task(row,'data_developer','completed','Old worker cannot publish.')
 original=lab.reserve_native(nextrow,'native-original','attempt-original');assert original['action_id']=='native-original'
 with pytest.raises(HTTPException):lab.reserve_native(nextrow,'replacement','replacement')

def test_cancellation_blocks_publication_and_retains_uncertain_native_fence(owned):
 row=start(owned);lab.reserve_native(row,'native-one','attempt-one');lab.native_state(row,'native-one','preparing');lab.native_state(row,'native-one','running')
 response=owned['client'].post('/v1/model-lab/experiments/'+row['id']+'/cancel',headers=owned['headers']('operator'),json={})
 assert response.status_code==200 and response.json()['status']=='cancel_requested'
 with pytest.raises(HTTPException):lab.record_task(row,'master','completed','Must not publish cancelled output.')
 lab.native_state(row,'native-one','uncertain')
 with pytest.raises(HTTPException):lab.finish(row,'cancelled')
 lab.native_state(row,'native-one','restoring',{'native_confirmed':True,'receipt_sha256':'e'*64})
 with pytest.raises(HTTPException):lab.finish(row,'cancelled')
 lab.native_state(row,'native-one','done',{'recovered_terminal':True});lab.finish(row,'cancelled')
 assert getrow(row['id'])['status']=='cancelled'

def test_task_feedback_is_append_only_and_all_roles_required(owned):
 row=start(owned)
 lab.record_task(row,'data_developer','running','Working on original fixture.',round=0)
 job=canonical_fixture(row,'data_developer',round=1)
 lab.record_task(row,'data_developer','completed','Verified original fixture.',feedback={'verdict':'revise'},round=1,evidence={'canonical_job_id':job},artifact={'dataset_digest':row['config']['dataset']['digest']})
 with pytest.raises(HTTPException):lab.finish(row,'completed')
 for role in lab.ROLES:
  job=canonical_fixture(row,role['id'])
  lab.record_task(row,role['id'],'completed','Synthetic database-only test-role receipt exists.',evidence={'canonical_job_id':job})
 with pytest.raises(HTTPException):lab.finish(row,'completed')
 candidate_fixture(row)
 lab.decide(row,'complete','All seven typed test-role receipts accepted.')
 lab.finish(row,'completed')
 with db.transaction()as conn:
  events=conn.execute("SELECT detail FROM model_lab_events WHERE experiment_id=%s AND role='data_developer'AND kind='task_update' ORDER BY id",(row['id'],)).fetchall()
 assert events[0]['detail']['round']==0 and events[1]['detail']['round']==1

def test_measurements_cannot_be_overwritten_or_relabelled(owned):
 row=start(owned);a=measurement(row['config']);b=measurement(row['config'],'candidate');a['version_id']=lab.BASE_VERSION;b['version_id']=lab.candidate_id(row)
 assert lab.record_measurements(row,[a,b])==2
 assert lab.record_measurements(row,[a,b])==2
 with pytest.raises(HTTPException):lab.record_measurements(row,[{**a,'value':999}])
 with pytest.raises(ValueError):lab.record_measurements(row,[{**b,'version_id':'unrelated-model'}])

def test_review_notes_are_encrypted_and_do_not_qualify_commercial_release(owned):
 row=start(owned);body={'kind':'quality','decision':'approve','evidence_id':'review-test','notes':'Independent test review notes are private.'}
 response=owned['client'].post('/v1/model-lab/experiments/'+row['id']+'/reviews',headers=owned['headers']('operator'),json=body)
 assert response.status_code==200,response.text
 assert response.json()['release_gate']['qualified']is False
 assert 'Independent test review notes'not in response.text
 with db.transaction()as conn:
  review=conn.execute('SELECT * FROM model_lab_reviews WHERE experiment_id=%s',(row['id'],)).fetchone()
 assert 'Independent test review notes'not in str(review)
 body['notes']='A different claim under the same evidence is disallowed.'
 assert owned['client'].post('/v1/model-lab/experiments/'+row['id']+'/reviews',headers=owned['headers']('operator'),json=body).status_code==409

def test_runtime_or_attestation_withdrawal_blocks_further_actions(owned,monkeypatch):
 row=start(owned);changed=ready();changed['pins']['rights_attestation_digest']='f'*64;monkeypatch.setattr(lab,'readiness',lambda:changed)
 with pytest.raises(HTTPException):lab.record_task(row,'master','completed','This stale approval cannot be accepted.')
 assert getrow(row['id'])['status']=='running'

def test_completed_roles_require_exact_canonical_job_receipt(owned):
 row=start(owned)
 with pytest.raises(HTTPException):lab.record_task(row,'master','completed','A fake local role is not model inference.')
 job=canonical_fixture(row,'data_developer')
 with pytest.raises(HTTPException):lab.record_task(row,'training_verifier','completed','An unrelated role job is not accepted.',evidence={'canonical_job_id':job})
 lab.record_task(row,'data_developer','completed','The exact database fixture receipt was checked.',evidence={'canonical_job_id':job})

def test_agent_budget_and_unrelated_job_cannot_be_bound(owned):
 response=create(owned,max_credits=20);assert response.status_code==202
 row=lab.claim('worker-one');canonical_fixture(row,'master')
 with pytest.raises(HTTPException):canonical_fixture(row,'data_developer')
 with db.transaction()as conn:assert len(lab.calls(conn,row))==1

def test_external_or_unbounded_job_cannot_masquerade_as_local_agent(owned):
 row=start(owned)
 with pytest.raises(HTTPException):canonical_fixture(row,'master',route='live-provider-text-openai')
 with pytest.raises(HTTPException):canonical_fixture(row,'master',parameters={'max_output_tokens':4096})
 with db.transaction()as conn:assert lab.calls(conn,row)==[]

def test_candidate_must_match_confirmed_native_receipt(owned):
 row=start(owned);lab.reserve_native(row,'native-one','attempt-one');lab.native_state(row,'native-one','done',{})
 with pytest.raises(HTTPException):lab.register_candidate(row,{'adapter_sha256':'b'*64,'runtime_image_digest':row['config']['runtime']['runtime_image_digest'],'executor_digest':row['config']['runtime']['executor_digest'],'native_action_id':'native-one'})

def test_artifact_route_enforces_namespace_owner_custody_and_retention(owned):
 import hashlib,json
 row=start(owned);root=owned['tmp']/'model-lab';root.mkdir(mode=0o700);root=root/row['id'];root.mkdir(mode=0o700);root=root/'artifacts';root.mkdir(mode=0o700)
 raw=b'CPU adapter custody fixture';file=root/'adapter.safetensors';file.write_bytes(raw);file.chmod(0o600)
 manifest={'schema_version':'ltx-model-lab-artifacts-v1','experiment_id':row['id'],'workspace_id':'workspaceA','config_sha256':row['config_sha256'],'files':[{'filename':file.name,'sha256':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw),'mime_type':'application/octet-stream','role':'adapter'}]}
 path=root/'manifest.json';path.write_text(json.dumps(manifest));path.chmod(0o600)
 url='/v1/model-lab/experiments/'+row['id']+'/artifacts/'+file.name
 response=owned['client'].get(url,headers=owned['headers']('owner'));assert response.status_code==200 and response.content==raw
 assert response.headers['cache-control']=='private, no-store'and'attachment'in response.headers['content-disposition']
 assert owned['client'].get(url,headers=owned['headers']('other','workspaceB')).status_code==404
 with db.transaction()as conn:
  conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','viewer')")
 assert owned['client'].get(url,headers=owned['headers']('other')).status_code==403
 with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET created_at=now()-interval '40 days' WHERE id=%s",(row['id'],))
 assert owned['client'].get(url,headers=owned['headers']('owner')).status_code==404

def test_revoked_operator_can_only_recover_existing_native_custody(owned):
 row=start(owned);lab.reserve_native(row,'native-original','attempt-original');lab.native_state(row,'native-original','preparing');lab.native_state(row,'native-original','running')
 with db.transaction()as conn:
  conn.execute("UPDATE sessions SET revoked_at=now() WHERE user_id='operator'")
  conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second' WHERE id=%s",(row['id'],))
 cleanup=lab.claim('cleanup-worker');assert cleanup['cleanup_only']and cleanup['cancel_requested']and cleanup['status']=='cancel_requested'
 with db.transaction()as conn:
  assert lab.cleanup_authority(conn,cleanup,'native-original')['id']==row['id']
  with pytest.raises(HTTPException):lab.authority(conn,cleanup)
 with pytest.raises(HTTPException):lab.reserve_native(cleanup,'replacement','replacement')
 with pytest.raises(HTTPException):lab.record_task(cleanup,'master','completed','Revoked authority cannot publish a model decision.')
 with pytest.raises(HTTPException):lab.native_state(cleanup,'native-original','running',cleanup_only=True)
 with pytest.raises(HTTPException):lab.native_state(cleanup,'native-original','restoring',{'native_confirmed':True},cleanup_only=True)
 with pytest.raises(HTTPException):lab.finish_cleanup(cleanup)
 refreshed=lab.heartbeat(cleanup);assert refreshed['cleanup_only']
 lab.native_state(cleanup,'native-original','uncertain',{'status_recovery_only':True},cleanup_only=True)
 lab.native_state(cleanup,'native-original','restoring',{'native_confirmed':True,'receipt_sha256':'e'*64},cleanup_only=True)
 with pytest.raises(HTTPException):lab.finish_cleanup(cleanup)
 lab.native_state(cleanup,'native-original','done',{'native_confirmed':True,'receipt_sha256':'e'*64,'restored_original_profile':True},cleanup_only=True)
 lab.finish_cleanup(cleanup);assert getrow(row['id'])['status']=='cancelled'

def test_new_cleanup_lease_fences_previous_cleanup_worker(owned):
 row=start(owned);lab.reserve_native(row,'native-original','attempt-original');lab.native_state(row,'native-original','preparing')
 with db.transaction()as conn:
  conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
  conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second' WHERE id=%s",(row['id'],))
 first=lab.claim('cleanup-one')
 with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second' WHERE id=%s",(row['id'],))
 second=lab.claim('cleanup-two');assert second['cleanup_only']
 with db.transaction()as conn:
  with pytest.raises(HTTPException):lab.cleanup_authority(conn,first,'native-original')
  assert lab.cleanup_authority(conn,second,'native-original')['id']==row['id']

def test_normal_cancellation_reclaims_active_native_as_cleanup_only(owned):
 row=start(owned);lab.reserve_native(row,'native-original','attempt-original');lab.native_state(row,'native-original','preparing')
 response=owned['client'].post('/v1/model-lab/experiments/'+row['id']+'/cancel',headers=owned['headers']('operator'),json={});assert response.status_code==200
 with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second' WHERE id=%s",(row['id'],))
 cleanup=lab.claim('cleanup-after-cancel');assert cleanup['cleanup_only']and cleanup['cancel_requested']
 with db.transaction()as conn:assert lab.cleanup_authority(conn,cleanup,'native-original')

def test_natural_stepup_expiry_is_bounded_without_silently_revoking_training(owned,monkeypatch):
 from datetime import datetime,timedelta
 row=start(owned);admitted=datetime.fromisoformat(row['config']['authorization']['admitted_at']);deadline=datetime.fromisoformat(row['config']['authorization']['execution_expires_at'])
 monkeypatch.setattr(lab,'now',lambda:admitted+timedelta(minutes=20))
 with db.transaction()as conn:assert lab.authority(conn,row)['id']==row['id']
 monkeypatch.setattr(lab,'now',lambda:deadline+timedelta(seconds=1))
 with db.transaction()as conn:
  with pytest.raises(HTTPException):lab.authority(conn,row)

@pytest.mark.parametrize('trigger',['cancel','finish','claim'])
def test_parent_cancellation_failure_or_revocation_cancels_linked_children(owned,trigger):
 row=start(owned);job=canonical_fixture(row,'master')
 with db.transaction()as conn:conn.execute("UPDATE jobs SET state='processing',charge_state='reserved',charged_credits=0 WHERE id=%s",(job,))
 if trigger=='cancel':
  response=owned['client'].post('/v1/model-lab/experiments/'+row['id']+'/cancel',headers=owned['headers']('operator'),json={});assert response.status_code==200
 elif trigger=='finish':lab.finish(row,'failed','synthetic_fixture_failure')
 else:
  with db.transaction()as conn:
   conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
   conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second' WHERE id=%s",(row['id'],))
  assert lab.claim('recovery-worker')is None
 with db.transaction()as conn:assert conn.execute('SELECT cancel_requested FROM jobs WHERE id=%s',(job,)).fetchone()['cancel_requested']is True

def test_child_publication_guard_is_scoped_readonly_and_tracks_live_parent(owned,monkeypatch):
 row=start(owned);job=canonical_fixture(row,'master')
 with db.transaction()as conn:
  payload=conn.execute('SELECT payload FROM jobs WHERE id=%s',(job,)).fetchone()['payload']
  class ReadOnly:
   def execute(self,sql,params=()):
    assert sql.lstrip().startswith('SELECT')and'FOR UPDATE'not in sql and'FOR SHARE'not in sql
    return conn.execute(sql,params)
  assert lab.child_live(ReadOnly(),job,payload)
  assert not lab.child_live(ReadOnly(),job,{**payload,'model_lab_context':{**payload['model_lab_context'],'role':'data_verifier'}})
  assert not lab.child_live(ReadOnly(),'job-unrelated',payload)
 changed=ready();changed['pins']['rights_attestation_digest']='e'*64;monkeypatch.setattr(lab,'readiness',lambda:changed)
 with db.transaction()as conn:assert not lab.child_live(conn,job,payload)

@pytest.mark.parametrize('mutation',["UPDATE users SET is_staff=false WHERE id='operator'","UPDATE sessions SET revoked_at=now() WHERE user_id='operator'","UPDATE session_stepups SET expires_at=now() WHERE token_hash IN (SELECT token_hash FROM sessions WHERE user_id='operator')","DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='operator'","UPDATE model_lab_experiments SET cancel_requested=true","UPDATE model_lab_experiments SET lease_until=now()-interval '1 second'"])
def test_child_cannot_generate_or_publish_after_parent_authority_loss(owned,mutation):
 row=start(owned);job=canonical_fixture(row,'master')
 with db.transaction()as conn:
  payload=conn.execute('SELECT payload FROM jobs WHERE id=%s',(job,)).fetchone()['payload'];assert lab.child_live(conn,job,payload)
  conn.execute(mutation)
  assert not lab.child_live(conn,job,payload)

def test_two_coordinators_cannot_prepare_the_same_physical_gpu(owned):
 one=start(owned)
 with db.transaction()as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceB','operator','editor')")
 response=owned['client'].post('/v1/model-lab/experiments',headers={**owned['headers']('operator','workspaceB'),'Idempotency-Key':'request-two'},json={'request_id':'request-two'});assert response.status_code==202,response.text
 two=lab.claim('worker-two');assert two and two['workspace_id']=='workspaceB'
 def prepare(args):
  row,ident=args
  try:
   lab.reserve_native(row,ident,ident+'-attempt');lab.native_state(row,ident,'preparing');return 'preparing'
  except HTTPException as error:return error.detail['code']
 with ThreadPoolExecutor(max_workers=2)as pool:results=list(pool.map(prepare,[(one,'native-one'),(two,'native-two')]))
 assert sorted(results)==['model_lab_native_busy','preparing']
 with db.transaction()as conn:assert conn.execute("SELECT count(*) n FROM model_lab_native_actions WHERE execution_state='preparing'").fetchone()['n']==1

def test_existing_native_training_fences_lab_before_creating_intent(owned):
 row=start(owned)
 with db.transaction()as conn:
  conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state) VALUES('legacy-native','operator',%s,'legacy-native',%s,'native_training.train','{}','running')",(row['session_hash'],'f'*64))
  conn.execute("INSERT INTO native_training_actions(action_id,workspace_id,owner_id,device,execution_state) VALUES('legacy-native','workspaceA','owner',4,'running')")
 with pytest.raises(HTTPException)as error:lab.reserve_native(row,'new-native','new-attempt')
 assert error.value.detail['code']=='model_lab_native_busy'
 with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM model_lab_native_actions').fetchone()['n']==0

def test_admitted_media_workload_fences_lab_before_creating_intent(owned):
 row=start(owned);job=canonical_fixture(row,'master')
 # Synthetic metadata for an already-admitted public media job. No worker runs.
 with db.transaction()as conn:conn.execute("UPDATE jobs SET state='processing',payload=%s WHERE id=%s",(db.jsonb({'route':'native-story-video','resource_pool_id':'gpu-media','environment_profile':'gpu-staging'}),job))
 with pytest.raises(HTTPException)as error:lab.reserve_native(row,'new-native','new-attempt')
 assert error.value.detail['code']=='model_lab_native_busy'
 with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM model_lab_native_actions').fetchone()['n']==0
