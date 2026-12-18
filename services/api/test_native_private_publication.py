"""Owned-PG private-model source/billing mechanics, with no model or GPU.

The native client and safety scanner are explicit CPU fixtures. These tests do
not qualify model outputs, training quality, decoder isolation or moderation.
"""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import os
from threading import Event
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict

_dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL')or os.getenv('DATABASE_URL')
if not _dsn:pytest.skip('Explicit disposable PostgreSQL required',allow_module_level=True)
if any(os.getenv(k)for k in('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE')):
 raise RuntimeError('Alternate libpq routing is forbidden in owned private tests')
_keys={'host','port','dbname','user','password','connect_timeout','application_name','sslmode'}
_info=conninfo_to_dict(_dsn)
if(set(_info)-_keys or _info.get('host')not in{'127.0.0.1','localhost'}or _info.get('port')in{None,'55432'}or
 _info.get('dbname')!='cpu_qa'or _info.get('user')!='cpu_qa'):
 raise RuntimeError('Owned private tests must not connect to the main/default database')
from . import config
_actual=conninfo_to_dict(config.DATABASE_URL)
if set(_actual)-_keys or any(_actual.get(k)!=_info.get(k)for k in('host','port','dbname','user')):
 raise RuntimeError('Imported application DSN must match the explicit owned database')
from . import assets,billing,capacity,db,identity,jobs,native_private as private,native_training,operations,runtime_cleanup,safety,worker
from .test_operations import environment
from .test_native_private import factory
from ml.native import client
from ml.native.profiles import profile
from services.workers.image.validation import synthetic_png

_completed_source=native_training.completed_source
_dataset_authority=native_training.dataset_authority

@pytest.fixture
def studio(environment,factory,monkeypatch,tmp_path):
 def create(profile_id='qwen35-9b-lora'):
  state=factory(profile_id)
  # Restore the real SQL gates replaced by the pure registry fixture.
  monkeypatch.setattr(native_training,'completed_source',_completed_source)
  monkeypatch.setattr(native_training,'dataset_authority',_dataset_authority)
  state.environment=environment;state.generations=0;state.output_status='allow';state.after_native=None;state.after_scan=None;state.purges=[];state.purge_ack=True;state.scans=[]
  p=profile(profile_id)
  with db.transaction()as conn:
   conn.execute("INSERT INTO users(id,email,name) VALUES('owner_a','native-owner@example.test','Native fixture owner')")
   conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('alpha','Native fixture','creator')")
   conn.execute("INSERT INTO memberships VALUES('alpha','owner_a','owner',NULL)")
   conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('native_project','alpha','Native fixture'),('foreign_project','workspaceB','Authorized copy fixture')")
   billing.grant(conn,'alpha','allowance',1000,'synthetic-native-private-funding')
   kinds={'dataset_action':'dataset_fixture','full_action':'train','half_action':'train','resume_action':'resume','eval_action':'evaluate','register_action':'register','deploy_action':'deploy'}
   for ident,value in state.records.items():
    conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state,result) VALUES(%s,'operator',%s,%s,%s,%s,'{}','completed',%s)",
      (ident,identity.token_hash(environment['sessions']['operator']['token']),ident,'a'*64,'native_training.'+kinds[ident],db.jsonb(value)))
    conn.execute("INSERT INTO native_training_actions(action_id,workspace_id,owner_id,device,execution_state) VALUES(%s,'alpha','owner_a',%s,'done')",(ident,p['device']))
  monkeypatch.setattr(jobs,'capabilities',lambda plan,workspace_id=None,capability_id=None:{'capabilities':private.capabilities(30,workspace_id)})
  monkeypatch.setattr(capacity,'device_unavailable',lambda _device:False)
  monkeypatch.setattr(state.registry,'adapter_bundle',lambda *_:{'adapter.json':'e30=','adapter_model.safetensors':'YQ=='},raising=False)
  @contextmanager
  def cell(_job):yield
  monkeypatch.setattr(native_training,'job_cell',cell)
  class FixtureClient:
   def __init__(self,ident,*,current=True):assert ident==profile_id;self.current=current
   def __enter__(self):return self
   def __exit__(self,*_):return False
   def operation(self,workspace,request_id,operation,payload,registry,*,authority,cancelled,release_id):
    assert workspace=='alpha'and operation=='infer'and release_id==state.release['id'];authority();assert not cancelled()
    state.generations+=1
    raw={'adapter_sha256':state.release['adapter_sha256'],'dataset_digest':state.dataset['dataset_digest'],'model_id':p['model_id'],'base_checkpoint_digest':p['checkpoint_digest'],'revision':p['revision'],'synthetic':False,'quality_qualified':False,'production_eligible':False}
    bundle={}
    if p['mode']=='text':raw.update(text='Original controlled native fixture response.',usage={'input_tokens':4,'output_tokens':12,'total_tokens':16})
    else:
     assert p['mode']=='image','Only text and explicit CPU PNG mechanics are covered here'
     path=tmp_path/'fixture.png';raw.update(synthetic_png(path,256,256),decode_sandbox={'full_decode':True},adapter_forward_calls=1)
     bundle={'output.png':base64.b64encode(path.read_bytes()).decode()}
    if state.after_native:state.after_native()
    return {'operation':'infer','result':raw,'bundle':bundle}
   def purge(self,workspace,request_id):
    state.purges.append((workspace,request_id,self.current));return state.purge_ack
  monkeypatch.setattr(client,'Client',FixtureClient)
  def scan(*_args,phase,**_kwargs):
   state.scans.append(phase);status='allow'if phase=='input'else state.output_status
   return safety.Decision(status,'allowed'if status=='allow'else'manual_review','policy-v1','scanner-v1',True)
  monkeypatch.setattr(safety,'scan',scan)
  original=safety.check_output
  def checked(conn,job,**kwargs):
   decision=original(conn,job,**kwargs)
   if state.after_scan:state.after_scan(conn)
   return decision
  monkeypatch.setattr(safety,'check_output',checked)
  safety.set_resolution_handler(worker.resolve_quarantined)
  state.body={'project_id':'native_project','capability_id':state.cap['id'],'mode_group':p['mode'],'selection':'explicit','input':{'prompt':'Name the original marker.','asset_ids':[]},'parameters':deepcopy(state.quote['parameters'])}
  def quote():
   with db.transaction()as conn:return jobs.quote(conn,conn.execute("SELECT * FROM workspaces WHERE id='alpha'").fetchone(),{'user_id':'owner_a'},deepcopy(state.body))
  def admit(q):
   with db.transaction()as conn:return jobs.admit(conn,conn.execute("SELECT * FROM workspaces WHERE id='alpha'").fetchone(),{'user_id':'owner_a'},q['id'],'native-fixture-'+q['id'])
  def prepare():
   state.quote=quote();state.job=worker.claim(job_id=admit(state.quote)['id']);assert state.job;return state.job
  state.make_quote=quote;state.admit=admit;state.prepare=prepare;return state
 return create

def snapshot(state):
 with db.transaction()as conn:return jobs.public_job(jobs.internal_job(conn,'alpha',state.job['id']),conn=conn)

def output_rows(state):
 with db.transaction()as conn:return conn.execute("SELECT * FROM assets WHERE metadata->'manifest'->>'job_id'=%s",(state.job['id'],)).fetchall()

def withdrawal(state,conn,phase='queued'):
 conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state) VALUES('withdraw_action','operator',%s,'withdraw-fixture',%s,'native_training.withdraw',%s,%s)",
  (identity.token_hash(state.environment['sessions']['operator']['token']),'b'*64,db.jsonb({'dataset_id':state.dataset['id']}),phase))
 conn.execute("INSERT INTO native_training_actions(action_id,workspace_id,owner_id,device,execution_state) VALUES('withdraw_action','alpha','owner_a',NULL,'planned')")

def assert_refunded(state):
 value=snapshot(state)
 assert value['state']=='failed'and value['charged_credits']==0 and value['released_credits']==20
 assert value['result']is None and value['output_text']==''
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+state.job['id'],)).fetchone()['n']==1
  assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots WHERE workspace_id='alpha'").fetchone()['n']==0
  assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN ('token','result')",(state.job['id'],)).fetchone()
  assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(state.job['id'],)).fetchone()
  assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL',(state.job['id'],)).fetchone()
  assert not conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s AND released_at IS NULL',(state.job['id'],)).fetchone()

def held(state):
 state.output_status='review';state.prepare();worker.execute(state.job);value=snapshot(state)
 assert value['state']=='validating'and value['charge_state']=='reserved'and value['result']is None
 with db.transaction()as conn:
  assert conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(state.job['id'],)).fetchone()
 return value['error']['details']['case_id']

def approve(state,case):
 return state.environment['client'].post('/internal/operations/safety/'+case+'/resolve',headers=state.environment['headers']('operator','alpha',private=True),json={'decision':'allow','reason':'Independent review of original controlled private fixture output.','evidence_id':'native-private-fixture-review'})

@pytest.mark.parametrize('mutation',[
 "UPDATE admin_actions SET state='running' WHERE id='deploy_action'",
 "UPDATE admin_actions SET state='failed' WHERE id='deploy_action'",
 "UPDATE admin_actions SET result=jsonb_set(result,'{checkpoint_digest}',to_jsonb(repeat('e',64))) WHERE id='deploy_action'",
 "UPDATE native_training_actions SET owner_id='other' WHERE action_id='deploy_action'",
])
def test_completed_file_deployment_without_exact_completed_sql_is_filtered_and_cannot_quote(studio,mutation):
 state=studio()
 with db.transaction()as conn:
  conn.execute(mutation)
  cap=operations.filter_capabilities(conn,{'capabilities':private.capabilities(30,'alpha')})['capabilities'][0]
  assert cap['available']is False
 with pytest.raises(HTTPException):state.make_quote()
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']==0
  assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n']==0

@pytest.mark.parametrize('phase',['queued','running'])
def test_pending_source_withdrawal_rejects_old_quote_before_any_hold(studio,phase):
 state=studio();q=state.make_quote()
 with db.transaction()as conn:withdrawal(state,conn,phase)
 with pytest.raises(HTTPException):state.admit(q)
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
  assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n']==0
 assert state.generations==0

def test_required_safety_recovery_publishes_original_response_exactly_once(studio):
 state=studio();case=held(state)
 assert approve(state,case).status_code==200
 assert approve(state,case).status_code==200
 value=snapshot(state)
 assert value['state']=='completed'and value['charged_credits']==20
 assert value['result']['text']=='Original controlled native fixture response.'
 assert value['result']['usage']['authoritative']is True and state.generations==1
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+state.job['id'],)).fetchone()['n']==1
  assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(state.job['id'],)).fetchone()

@pytest.mark.parametrize('revoke_now',[False,True])
def test_pending_withdrawal_never_releases_held_ciphertext_and_refunds_once(studio,revoke_now):
 state=studio();case=held(state)
 with db.transaction()as conn:
  withdrawal(state,conn)
  if revoke_now:
   conn.execute("SELECT id FROM workspaces WHERE id='alpha' FOR UPDATE")
   assert private.revoke_outputs(conn,'alpha',state.dataset['id'])['refunded_held_jobs']==[state.job['id']]
 for _ in range(2):
  response=approve(state,case)
  assert response.status_code==(410 if revoke_now else 200)
  if revoke_now:assert response.json()['detail']['code']=='safety_case_expired'
 assert_refunded(state);assert state.generations==1

@pytest.mark.parametrize('phase',['native','scan'])
def test_publication_guards_reject_source_withdrawal_after_model_or_scanner(studio,phase):
 state=studio();state.prepare()
 if phase=='native':
  def change():
   with db.transaction()as conn:withdrawal(state,conn)
  state.after_native=change
 else:state.after_scan=lambda conn:withdrawal(state,conn)
 worker.execute(state.job);assert_refunded(state);assert state.generations==1

def test_withdrawal_committing_during_real_billing_lot_wait_rolls_back_charge_and_result(studio,monkeypatch):
 state=studio();state.prepare()
 # Insert context before the worker takes its workspace lock; changing the
 # existing row later avoids an unrelated FK lock blocking this race fixture.
 with db.transaction()as conn:withdrawal(state,conn,'cancelled')
 settle=billing.settle;entered=Event();pids=[];charges=[]
 def waiting(conn,current,charged):
  charges.append(charged)
  if charged:pids.append(conn.info.backend_pid);entered.set()
  return settle(conn,current,charged)
 monkeypatch.setattr(billing,'settle',waiting)
 with ThreadPoolExecutor(max_workers=1)as pool:
  with db.transaction()as blocker:
   blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id WHERE r.job_id=%s FOR UPDATE OF l',(state.job['id'],)).fetchall()
   future=pool.submit(worker.execute,state.job);assert entered.wait(5)
   deadline=time.monotonic()+5
   while time.monotonic()<deadline:
    if blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) blocked',(blocker.info.backend_pid,pids[0])).fetchone()['blocked']:break
    time.sleep(.01)
   else:raise AssertionError('Worker did not wait on the owned reservation lot')
   blocker.execute("UPDATE admin_actions SET state='queued' WHERE id='withdraw_action'")
  future.result(timeout=10)
 assert charges==[20,0];assert_refunded(state);assert state.generations==1

@pytest.mark.parametrize('cause',['pending','expired'])
def test_native_media_and_authorized_foreign_copy_revoke_access_at_original_source(studio,cause):
 state=studio('flux2-klein4b-lora');state.prepare();worker.execute(state.job)
 assert snapshot(state)['state']=='completed'
 original=output_rows(state)[0];manifest=deepcopy(original['metadata']['manifest'])
 assert original['expires_at']<=private.source_expiry(state.quote)
 with db.transaction()as conn:
  assets.get_asset(conn,'alpha',original['id'])
  manifest['workspace_id']='workspaceB'
  conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES('native-copy','workspaceB','foreign_project','ready','copy.png','image/png',%s,%s,'workspaceB/native-copy',%s,%s)",(original['size_bytes'],original['checksum'],db.jsonb({'manifest':manifest}),original['expires_at']))
  assets.get_asset(conn,'workspaceB','native-copy')
  if cause=='pending':withdrawal(state,conn)
 if cause=='expired':
  state.dataset['retain_until']=(db.now()-timedelta(seconds=1)).isoformat()
 for workspace,ident in [('alpha',original['id']),('workspaceB','native-copy')]:
  with db.transaction()as conn,pytest.raises(HTTPException)as caught:assets.get_asset(conn,workspace,ident)
  assert caught.value.status_code==410
 with db.transaction()as conn:
  private.revoke_outputs(conn,'alpha',state.dataset['id'])
  assert conn.execute('SELECT status FROM assets WHERE id=%s',(original['id'],)).fetchone()['status']=='deleted'
  row=conn.execute('SELECT charged_credits,state FROM jobs WHERE id=%s',(state.job['id'],)).fetchone()
  assert row['state']=='completed'and row['charged_credits']==20
  assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+state.job['id'],)).fetchone()['n']==1

def test_disabled_feature_still_retries_runtime_purge_until_acknowledged(studio,monkeypatch):
 state=studio();state.prepare();worker.execute(state.job)
 monkeypatch.setattr(client,'enabled',lambda:False);state.purge_ack=False
 assert runtime_cleanup.cleanup()==0
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(state.job['id'],)).fetchone()
  assert row['state']=='pending'and row['attempts']==1
 state.purge_ack=True;assert runtime_cleanup.cleanup()==1
 assert state.purges==[('alpha',state.job['id'],False),('alpha',state.job['id'],False)]
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(state.job['id'],)).fetchone()
  assert row['state']=='done'and row['attempts']==2
