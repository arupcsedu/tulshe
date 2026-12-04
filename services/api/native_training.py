"""Staff-authorized native training control plane; GPU work stays in cells."""
import threading
import httpx
from fastapi import HTTPException
from contextlib import contextmanager
from . import config,identity,operations,capacity
from .db import transaction,jsonb
from .errors import fail
from ml.native.profiles import NativeError,require,profile,PROFILES,digest
from ml.native.client import Client,enabled,stage,unconfirmed_failure

def scope(conn,request):
 from .admin import private_workspace_owner
 operations.staff_operator(conn,request)
 user,workspace=identity.scoped(conn,request,write=True)
 return workspace['id'],private_workspace_owner(conn,workspace['id'])

def context(conn,row):
 value=conn.execute('SELECT * FROM native_training_actions WHERE action_id=%s',(row['id'],)).fetchone()
 if not value:fail(409,'native_action_scope_lost','The recorded training namespace is unavailable.')
 return value

def authority(conn,row,lost,*,hold=False):
 from .admin import private_action_authority,private_workspace_owner
 private_action_authority(conn,row,lost,hold=hold);ctx=context(conn,row)
 if private_workspace_owner(conn,ctx['workspace_id'])!=ctx['owner_id']:fail(409,'native_owner_changed','The dataset owner changed.')
 member=conn.execute("SELECT 1 FROM memberships WHERE workspace_id=%s AND user_id=%s AND role IN ('owner','admin','editor')"+(' FOR SHARE'if hold else''),(ctx['workspace_id'],row['operator_id'])).fetchone()
 if not member:fail(409,'native_workspace_access_removed','The operator lost workspace training access.')
 return ctx

def callback(row,lost):
 def check():
  with transaction()as conn:authority(conn,row,lost)
 return check

def snapshot(request):
 from ml.native.registry import configured
 with transaction()as conn:workspace,_=scope(conn,request)
 value=configured().status(workspace);profiles=[];runtimes={}
 for ident in PROFILES:
  p=profile(ident);available=False;reason='Native training is disabled.'
  if enabled():
   try:runtimes[ident]=stage(ident)['runtime_image_digest'];available=True;reason=None
   except (ValueError,OSError):reason='The pinned native executor has not been installed.'
  profiles.append({'id':ident,'label':p['label'],'model_id':p['model_id'],'available':available,'reason':reason,'limits':{'max_steps':4,'rank':2,'seed':42,'max_execution_seconds':p['max_execution_seconds'],'fixture_only':True,'production_eligible':False}})
 for run in value['runs']:
  run['runtime_compatible']=bool(run.get('metrics')and run['metrics'].get('runtime_image_digest')==runtimes.get(run['profile_id']))
  if not run['runtime_compatible']:
   run['can_resume']=False;run['compatibility_reason']='Run a fresh experiment for the currently installed runtime.'
 return {**value,'profiles':profiles,'training_paused':value.get('training_paused',value.get('paused',False))}

def assert_run_runtime(run):
 require(isinstance(run.get('metrics'),dict)and run['metrics'].get('runtime_image_digest')==stage(run['profile_id'])['runtime_image_digest'],'NATIVE_TRAINING_RUNTIME_CHANGED')

def completed_source(conn,workspace,action_id,kind=None):
 row=conn.execute("SELECT a.kind,a.result FROM admin_actions a JOIN native_training_actions n ON n.action_id=a.id WHERE a.id=%s AND n.workspace_id=%s AND a.state='completed' AND a.cancel_requested=false",(action_id,workspace)).fetchone()
 require(row and(kind is None or row['kind']in kind),'NATIVE_SOURCE_ACTION_INCOMPLETE');return row['result']

def dataset_authority(conn,registry,workspace,dataset_id):
 from .admin import private_workspace_owner
 item=registry.dataset(workspace,dataset_id)
 require(private_workspace_owner(conn,workspace)==item['owner_id'],'NATIVE_OWNER_CHANGED')
 require(not conn.execute("SELECT 1 FROM admin_actions a JOIN native_training_actions n ON n.action_id=a.id WHERE n.workspace_id=%s AND a.kind='native_training.withdraw' AND a.parameters->>'dataset_id'=%s AND a.state IN ('queued','running') AND a.cancel_requested=false LIMIT 1",(workspace,dataset_id)).fetchone(),'NATIVE_WITHDRAWAL_PENDING')
 completed_source(conn,workspace,item['action_id'],{'native_training.dataset_fixture'})
 return item

def release_training_sources(conn,registry,workspace,release):
 from .native_private import _training_runs,_sql
 root,runs=_training_runs(registry,workspace,release)
 dataset_authority(conn,registry,workspace,release['dataset_id'])
 for run in runs:
  assert_run_runtime(run);_sql(conn,workspace,release['owner_id'],run['action_id'],{'native_training.train','native_training.resume'},run)
 _sql(conn,workspace,release['owner_id'],release['evaluation_action_id'],{'native_training.evaluate'},root)

def begin_gpu(row,lost,p):
 from services.workers.gpu_policy import physical_device
 with transaction()as conn:
  authority(conn,row,lost);capacity.lock(conn)
  require(not capacity.training_busy(conn,p['device']),'NATIVE_DEVICE_BUSY')
  rows=conn.execute("SELECT payload FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchall()
  require(not any(physical_device(r['payload'])==p['device']for r in rows),'NATIVE_DEVICE_BUSY')
  require(not capacity.device_unavailable(p['device']),'NATIVE_DEVICE_FENCED')
  conn.execute("UPDATE native_training_actions SET device=%s,execution_state='preparing',updated_at=now() WHERE action_id=%s",(p['device'],row['id']))
 from infra.gpu import two_a100 as gpu
 try:
  with gpu.exclusive():
   docker=gpu.Docker()
   try:
    deployment=gpu.applied(docker);previous=[key for key,record in deployment['cells'].items()if gpu.CELLS[key].device==p['device']and docker.inspect(record['id'])['State']['Running']]
    require(len(previous)<=1,'NATIVE_CONTROLLER_DRIFT');previous=previous[0]if previous else None
    gpu.activate(docker,p['cell'],training_action_id=row['id'])
   finally:docker.client.close()
  with transaction()as conn:
   authority(conn,row,lost)
   conn.execute("UPDATE native_training_actions SET execution_state='running',updated_at=now() WHERE action_id=%s AND execution_state='preparing'",(row['id'],))
  return previous
 except BaseException:
  with transaction()as conn:conn.execute("UPDATE native_training_actions SET execution_state='done',updated_at=now() WHERE action_id=%s AND execution_state='preparing'",(row['id'],))
  raise

def native_operation(row,lost,registry,workspace,profile_id,operation,payload,*,release_id=None,persist=None):
 p=profile(profile_id);staff_check=callback(row,lost)
 def check():
  staff_check()
  with transaction()as conn:
   if release_id:dataset_id=registry.release(workspace,release_id)['dataset_id']
   else:dataset_id=payload['dataset']['dataset']['dataset_id']
   dataset_authority(conn,registry,workspace,dataset_id)
 check();previous=begin_gpu(row,lost,p);confirmed=False;primary_error=None
 try:
  with Client(profile_id)as client:
   value=client.operation(workspace,row['id'],operation,payload,registry,authority=check,release_id=release_id)
   confirmed=True
   check();stored=persist(value)if persist else value;check()
   # Erase transport keys only after validated durable registry acceptance.
   # Failed validation retains the original encrypted attempt for GET recovery.
   if persist:
    try:client.purge(workspace,row['id'])
    except (ValueError,OSError,httpx.HTTPError):pass
   return stored
 except BaseException as error:
  primary_error=error
  if isinstance(error,NativeError):
   if unconfirmed_failure(error.code):confirmed=False
   elif getattr(error,'native_terminal',False):confirmed=True
  raise
 finally:
  cleanup_error=None
  try:
   if confirmed and previous and previous!=p['cell']:
    from infra.gpu import two_a100 as gpu
    with gpu.exclusive():
     docker=gpu.Docker()
     try:gpu.activate(docker,previous,training_action_id=row['id'])
     finally:docker.client.close()
  except BaseException as error:confirmed=False;cleanup_error=error
  # Recording uncertain custody must not be skipped by a failed restoration.
  try:
   with transaction()as conn:conn.execute("UPDATE native_training_actions SET execution_state=%s,updated_at=now() WHERE action_id=%s",('done'if confirmed else'uncertain',row['id']))
  except BaseException as error:
   if cleanup_error is None:cleanup_error=error
  if primary_error is None and cleanup_error is not None:raise cleanup_error

@contextmanager
def job_cell(job):
 """Use an existing claimed job's device, then restore its prior cold cell."""
 from . import native_private,worker
 from infra.gpu import two_a100 as gpu
 q=job['payload'];p=profile(q['native_private_pins']['profile_id'])
 def check():
  with transaction()as conn:
   current=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
   require(current and worker._owns(conn,job),'NATIVE_JOB_LEASE_LOST');native_private.assert_current(conn,current['payload'])
 check();previous=None
 with gpu.exclusive():
  docker=gpu.Docker()
  try:
   deployment=gpu.applied(docker);running=[key for key,record in deployment['cells'].items()if gpu.CELLS[key].device==p['device']and docker.inspect(record['id'])['State']['Running']]
   require(len(running)<=1,'NATIVE_CONTROLLER_DRIFT');previous=running[0]if running else None
   gpu.activate(docker,p['cell'],active_job_id=job['id'])
  finally:docker.client.close()
 confirmed=False;primary_error=None
 try:check();yield;confirmed=True
 except BaseException as error:
  primary_error=error
  confirmed=isinstance(error,NativeError)and getattr(error,'native_terminal',False)and not unconfirmed_failure(error.code)
  raise
 finally:
  if confirmed and previous and previous!=p['cell']:
   try:
    with gpu.exclusive():
     docker=gpu.Docker()
     try:gpu.activate(docker,previous,active_job_id=job['id'])
     finally:docker.client.close()
   except BaseException:
    if primary_error is None:raise

def perform(row,lost):
 from ml.native.registry import configured
 registry=configured();p=row['parameters'];kind=row['kind'];check=callback(row,lost)
 with transaction()as conn:ctx=authority(conn,row,lost)
 workspace=ctx['workspace_id'];owner=ctx['owner_id'];check()
 require(enabled()or kind=='native_training.withdraw','NATIVE_TRAINING_DISABLED')
 if kind=='native_training.dataset_fixture':
  value=registry.fixture(workspace,owner,p['profile_id'],row['id']);check();return value
 if kind=='native_training.pause':
  registry.pause(p['paused']);check();return {'training_paused':p['paused'],'production_eligible':False}
 if kind=='native_training.withdraw':
  with transaction()as conn:
   authority(conn,row,lost,hold=True);registry.dataset(workspace,p['dataset_id']);value=registry.withdraw(workspace,p['dataset_id'])
   from .native_private import revoke_outputs
   revoke_outputs(conn,workspace,p['dataset_id']);authority(conn,row,lost,hold=True)
  # Withdrawal is authoritative in the registry even if a cold worker is down.
  # Current child callbacks, API dispatch and all publication guards deny it.
  for envelope in value.get('policies',[]):
   try:
    with Client(envelope['manifest']['profile_id'],current=False)as client:client.policy(envelope)
   except (ValueError,OSError,httpx.HTTPError):pass
  return {k:v for k,v in value.items()if k!='policies'}
 if kind in{'native_training.train','native_training.resume'}:
  prior=registry.run(workspace,p['run_id'])if kind.endswith('.resume')else None
  if prior:assert_run_runtime(prior)
  profile_id=prior['profile_id']if prior else p['profile_id'];dataset_id=prior['dataset_id']if prior else p['dataset_id']
  with transaction()as conn:
   authority(conn,row,lost);dataset_authority(conn,registry,workspace,dataset_id)
   if prior:completed_source(conn,workspace,prior['action_id'],{'native_training.train','native_training.resume'})
  steps=prior['total_steps']+p['steps']if prior else p['steps'];require(steps<=4,'TRAINING_BUDGET')
  run=registry.create_run(workspace,owner,profile_id,dataset_id,row['id'],steps,resume_run_id=prior['id']if prior else None)
  payload={'dataset':registry.dataset_payload(workspace,dataset_id),'steps':steps,'seed':42}
  if prior:payload['checkpoint_bundle']=registry.checkpoint_bundle(workspace,prior['id'])
  value=native_operation(row,lost,registry,workspace,profile_id,'train',payload,persist=lambda packet:registry.save_training(workspace,run['id'],packet['result'],packet['bundle']));check();return value
 if kind=='native_training.evaluate':
  run=registry.run(workspace,p['run_id'])
  assert_run_runtime(run)
  with transaction()as conn:
   authority(conn,row,lost);dataset_authority(conn,registry,workspace,run['dataset_id']);completed_source(conn,workspace,run['action_id'])
  registry.evaluate(workspace,run['id'],row['id'])
  value=native_operation(row,lost,registry,workspace,run['profile_id'],'evaluate',{'dataset':registry.dataset_payload(workspace,run['dataset_id']),'adapter_bundle':registry.run_adapter_bundle(workspace,run['id'])},persist=lambda packet:registry.save_evaluation(workspace,run['id'],packet['result']));check();return value
 if kind=='native_training.register':
  run=registry.run(workspace,p['run_id'])
  assert_run_runtime(run)
  with transaction()as conn:
   authority(conn,row,lost);dataset_authority(conn,registry,workspace,run['dataset_id']);completed_source(conn,workspace,run['action_id']);completed_source(conn,workspace,run['evaluation_action_id'],{'native_training.evaluate'})
  value=registry.register(workspace,run['id'],row['id']);check()
  with transaction()as conn:authority(conn,row,lost);release_training_sources(conn,registry,workspace,value)
  return value
 if kind=='native_training.deploy':
  release=registry.release(workspace,p['release_id'])
  with transaction()as conn:
   authority(conn,row,lost);release_training_sources(conn,registry,workspace,release);completed_source(conn,workspace,release['registration_action_id'],{'native_training.register'})
  registry.deploy(workspace,release['id'],row['id']);spec=profile(release['profile_id'])
  parameters={'max_output_tokens':12}if spec['mode']=='text'else{'duration_seconds':10,'seed':42,'num_inference_steps':8}if spec['mode']=='song'else{'width':256,'height':256,'num_inference_steps':4,'seed':42}
  prompt='Name the original project marker.'if spec['mode']=='text'else'An original gentle sine tone with a soft pulsing rhythm.'if spec['mode']=='song'else'An original red square on a plain cream background.'
  def persist(packet):
   runtime=stage(spec['id']);receipt={'actual_inference':True,'result_digest':digest(packet),'adapter_sha256':release['adapter_sha256'],'runtime_image_digest':runtime['runtime_image_digest'],'executor_digest':runtime['executor_digest'],'production_eligible':False}
   return registry.save_deployment(workspace,release['id'],receipt)
  value=native_operation(row,lost,registry,workspace,spec['id'],'infer',{'adapter_bundle':registry.adapter_bundle(workspace,release['id']),'prompt':prompt,'parameters':parameters},release_id=release['id'],persist=persist);check();return value
 raise NativeError('UNSUPPORTED_NATIVE_ACTION')

def reconcile():
 """Retry source/key erasure and revocation independently of feature enablement."""
 from ml.native.registry import configured
 from ml.native.client import cleanup_requests
 from .admin import private_workspace_owner
 from .native_private import revoke_outputs
 registry=configured();policies=[];retired=0
 # Namespace files are signed, path-free metadata. Never scan user corpora.
 for path in list((registry.root/'namespaces').glob('*.json'))[:1000]:
  namespace=registry._read(path)['workspace_namespace'];status=registry.status(namespace)
  with transaction()as conn:
   conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(namespace,))
   try:owner=private_workspace_owner(conn,namespace)
   except HTTPException:owner=None
   for source in status['datasets']:
    if source.get('revoked')or source.get('expired')or owner!=source['owner_id']:
     if not source.get('revoked'):
      value=registry.withdraw(namespace,source['id']);policies.extend(value.get('policies',[]));retired+=1
     revoke_outputs(conn,namespace,source['id'])
  value=registry.reconcile(namespace);policies.extend(value.get('policies',[]))
 for envelope in policies:
  try:
   with Client(envelope['manifest']['profile_id'],current=False)as client:client.policy(envelope)
  except (ValueError,OSError,httpx.HTTPError):pass
 return {'retired_datasets':retired,'expired_requests_erased':cleanup_requests()}
