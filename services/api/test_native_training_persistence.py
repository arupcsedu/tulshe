"""A completed native packet must be durable before transport key erasure."""
from contextlib import contextmanager
import threading
import pytest
from . import native_training as n

@pytest.mark.parametrize('reject',[False,True])
def test_registry_acceptance_precedes_purge_and_failed_acceptance_keeps_transport(monkeypatch,reject):
 events=[];states=[]
 class Conn:
  def execute(self,sql,params):states.append(params[0])
 @contextmanager
 def transaction():yield Conn()
 class Client:
  def __init__(self,*_):pass
  def __enter__(self):return self
  def __exit__(self,*_):pass
  def operation(self,*_,**kwargs):events.append('native-completed');return {'checkpoint':'original-scoped-packet'}
  def purge(self,*_):events.append('purged')
 def persist(packet):
  assert packet=={'checkpoint':'original-scoped-packet'};events.append('registry-validation')
  if reject:raise ValueError('Synthetic storage validation failure')
  events.append('durable-registry-commit');return {'stored':True}
 monkeypatch.setattr(n,'transaction',transaction);monkeypatch.setattr(n,'Client',Client)
 monkeypatch.setattr(n,'callback',lambda *_:lambda:None);monkeypatch.setattr(n,'begin_gpu',lambda *_:None)
 monkeypatch.setattr(n,'dataset_authority',lambda *_:None)
 args=({'id':'action-fixture'},threading.Event(),None,'workspace-a','qwen35-9b-lora','train',{'dataset':{'dataset':{'dataset_id':'dataset-a'}}})
 if reject:
  with pytest.raises(ValueError):n.native_operation(*args,persist=persist)
  assert events==['native-completed','registry-validation']
 else:
  assert n.native_operation(*args,persist=persist)=={'stored':True}
  assert events==['native-completed','registry-validation','durable-registry-commit','purged']
 assert states==['done']

@pytest.mark.parametrize('runtime',[None,'sha256:'+'a'*64,'sha256:'+'b'*64])
def test_old_runtime_checkpoint_is_rejected_before_gpu_activation(monkeypatch,runtime):
 monkeypatch.setattr(n,'stage',lambda _: {'runtime_image_digest':'sha256:'+'a'*64})
 run={'profile_id':'qwen35-9b-lora','metrics':{'runtime_image_digest':runtime}}
 if runtime=='sha256:'+'a'*64:n.assert_run_runtime(run)
 else:
  with pytest.raises(n.NativeError)as error:n.assert_run_runtime(run)
  assert error.value.code=='NATIVE_TRAINING_RUNTIME_CHANGED'


@pytest.fixture
def cleanup_world(monkeypatch):
 from types import SimpleNamespace
 from infra.gpu import two_a100 as gpu
 events=[];states=[];behavior={'error':None,'restore_error':None}
 class Conn:
  def execute(self,sql,params):
   assert 'UPDATE native_training_actions SET execution_state='in sql
   states.append(params);events.append('state-'+params[0])
 @contextmanager
 def transaction():yield Conn()
 @contextmanager
 def exclusive():events.append('restore-lock');yield
 class Client:
  def __init__(self,*_):pass
  def __enter__(self):return self
  def __exit__(self,*_):events.append('native-client-closed')
  def operation(self,*_args,**_kwargs):
   events.append('native-operation')
   if behavior['error']is not None:raise behavior['error']
   return {'safe':'original-result'}
 def activate(_docker,cell,**kwargs):
  assert cell=='text'and kwargs=={'training_action_id':'action-fixture'}
  events.append('restore-attempt')
  if behavior['restore_error']is not None:raise behavior['restore_error']
 docker=SimpleNamespace(client=SimpleNamespace(close=lambda:events.append('docker-closed')))
 monkeypatch.setattr(n,'transaction',transaction);monkeypatch.setattr(n,'Client',Client)
 monkeypatch.setattr(n,'callback',lambda *_:lambda:None);monkeypatch.setattr(n,'begin_gpu',lambda *_:'text')
 monkeypatch.setattr(n,'dataset_authority',lambda *_:None)
 monkeypatch.setattr(gpu,'exclusive',exclusive);monkeypatch.setattr(gpu,'Docker',lambda:docker);monkeypatch.setattr(gpu,'activate',activate)
 args=({'id':'action-fixture'},threading.Event(),None,'workspace-a','qwen35-9b-lora','train',{'dataset':{'dataset':{'dataset_id':'dataset-a'}}})
 return SimpleNamespace(args=args,events=events,states=states,behavior=behavior)


def test_unconfirmed_cuda_drain_never_restores_even_if_failed_attempt_claims_terminal(cleanup_world):
 world=cleanup_world;error=n.NativeError('CHILD_CUDA_DRAIN_UNCONFIRMED');error.native_terminal=True
 world.behavior['error']=error
 with pytest.raises(n.NativeError)as caught:n.native_operation(*world.args)
 assert caught.value is error
 assert world.events==['native-operation','native-client-closed','state-uncertain']
 assert world.states==[('uncertain','action-fixture')]


@pytest.mark.parametrize('primary_failure',[True,False])
def test_restoration_failure_records_uncertain_and_preserves_primary_error(cleanup_world,primary_failure):
 world=cleanup_world;primary=n.NativeError('NATIVE_OPERATION_FAILED');primary.native_terminal=True
 restoration=RuntimeError('Synthetic owned-device fence prevents restoration')
 world.behavior.update(error=primary if primary_failure else None,restore_error=restoration)
 with pytest.raises(n.NativeError if primary_failure else RuntimeError)as caught:n.native_operation(*world.args)
 assert caught.value is(primary if primary_failure else restoration)
 assert world.events==['native-operation','native-client-closed','restore-lock','restore-attempt','docker-closed','state-uncertain']
 assert world.states==[('uncertain','action-fixture')]


def test_known_terminal_failure_restores_and_records_done_only_after_success(cleanup_world):
 world=cleanup_world;error=n.NativeError('NATIVE_OPERATION_FAILED');error.native_terminal=True;world.behavior['error']=error
 with pytest.raises(n.NativeError)as caught:n.native_operation(*world.args)
 assert caught.value is error
 assert world.events==['native-operation','native-client-closed','restore-lock','restore-attempt','docker-closed','state-done']
 assert world.states==[('done','action-fixture')]


@pytest.fixture
def job_cell_world(monkeypatch):
 from types import SimpleNamespace
 from . import native_private,worker
 from infra.gpu import two_a100 as gpu
 events=[];queries=[];behavior={'restore_error':None}
 job={'id':'job-fixture','workspace_id':'workspace-a','payload':{'native_private_pins':{'profile_id':'qwen35-9b-lora'}}}
 class Conn:
  def execute(self,sql,params):
   assert sql=='SELECT * FROM jobs WHERE id=%s'and params==('job-fixture',)
   queries.append(sql);return SimpleNamespace(fetchone=lambda:{'payload':job['payload']})
 @contextmanager
 def transaction():yield Conn()
 @contextmanager
 def exclusive():yield
 def activate(_docker,cell,**kwargs):
  assert kwargs=={'active_job_id':'job-fixture'};events.append(('activate',cell))
  if cell=='text'and behavior['restore_error']is not None:raise behavior['restore_error']
 def inspect(ident):
  assert ident=='owned-text';return {'State':{'Running':True}}
 docker=SimpleNamespace(client=SimpleNamespace(close=lambda:events.append(('docker','closed'))),inspect=inspect)
 monkeypatch.setattr(n,'transaction',transaction);monkeypatch.setattr(worker,'_owns',lambda _conn,_job:True)
 monkeypatch.setattr(native_private,'assert_current',lambda _conn,quote:events.append(('source-guard',quote is job['payload'])))
 monkeypatch.setattr(gpu,'exclusive',exclusive);monkeypatch.setattr(gpu,'Docker',lambda:docker)
 monkeypatch.setattr(gpu,'CELLS',{'text':SimpleNamespace(device=0),'media':SimpleNamespace(device=4)})
 monkeypatch.setattr(gpu,'applied',lambda _docker:{'cells':{'text':{'id':'owned-text'},'media':{'id':'unrelated-device4'}}})
 monkeypatch.setattr(gpu,'activate',activate)
 return SimpleNamespace(job=job,events=events,queries=queries,behavior=behavior)


@pytest.mark.parametrize('failure',['custody','transport','unknown-native'])
def test_private_job_unconfirmed_failure_never_restores_or_masks_primary(job_cell_world,failure):
 import httpx
 world=job_cell_world
 if failure=='custody':error=n.NativeError('CHILD_CUDA_DRAIN_UNCONFIRMED');error.native_terminal=True
 elif failure=='transport':error=httpx.RemoteProtocolError('Synthetic lost child acknowledgment')
 else:error=n.NativeError('NATIVE_REQUEST_UNKNOWN')
 with pytest.raises(type(error))as caught:
  with n.job_cell(world.job):raise error
 assert caught.value is error
 assert [event for event in world.events if event[0]=='activate']==[('activate','native-qwen-adapter')]
 assert len(world.queries)==2


@pytest.mark.parametrize('primary_failure',[True,False])
def test_private_job_restoration_failure_preserves_primary_or_surfaces_failure(job_cell_world,primary_failure):
 world=job_cell_world;primary=n.NativeError('NATIVE_OPERATION_FAILED');primary.native_terminal=True
 restoration=RuntimeError('Synthetic restoration fence');world.behavior['restore_error']=restoration
 with pytest.raises(n.NativeError if primary_failure else RuntimeError)as caught:
  with n.job_cell(world.job):
   if primary_failure:raise primary
 assert caught.value is(primary if primary_failure else restoration)
 assert [event for event in world.events if event[0]=='activate']==[('activate','native-qwen-adapter'),('activate','text')]
 assert [event for event in world.events if event[0]=='docker']==[('docker','closed'),('docker','closed')]
 assert len(world.queries)==2


def test_private_job_success_restores_previous_cell_without_fabricating_job_state(job_cell_world):
 world=job_cell_world
 with n.job_cell(world.job):world.events.append(('operation','completed'))
 assert [event for event in world.events if event[0]=='activate']==[('activate','native-qwen-adapter'),('activate','text')]
 assert len(world.queries)==2
