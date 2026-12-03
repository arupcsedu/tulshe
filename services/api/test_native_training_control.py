"""Control-plane authority, lifecycle and cumulative resume tests without DB/GPU."""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import importlib.util,threading
from pathlib import Path
import pytest
import httpx
from fastapi import HTTPException
from . import native_training as n,admin
from ml.native import registry as native_registry
from ml.native.profiles import NativeError,profile

class Rows:
    def __init__(self,value=None):self.value=value
    def fetchone(self):return self.value
    def fetchall(self):return self.value or[]

class Conn:
    def __init__(self):
        self.queries=[];self.ctx={'workspace_id':'workspace-a','owner_id':'owner-a'};self.member=True;self.jobs=[];self.source={'kind':'native_training.train','result':{'safe':True}}
    def execute(self,sql,params=()):
        self.queries.append((sql,params))
        if sql.startswith('SELECT * FROM native_training_actions'):return Rows(self.ctx)
        if sql.startswith('SELECT 1 FROM memberships'):return Rows({'member':True}if self.member else None)
        if sql.startswith('SELECT payload FROM jobs'):return Rows(self.jobs)
        if sql.startswith('SELECT a.kind,a.result'):return Rows(self.source)
        return Rows()

class Registry:
    def __init__(self):
        self.calls=[];self.prior={'id':'run-prior','profile_id':'qwen35-9b-lora','dataset_id':'dataset-a','total_steps':2,'action_id':'action-prior','evaluation_action_id':'action-evaluation'}
        self.rel={'id':'release-a','profile_id':'qwen35-9b-lora','dataset_id':'dataset-a','registration_action_id':'action-registration','adapter_sha256':'a'*64}
    def call(self,name,*args,**kwargs):self.calls.append((name,args,kwargs))
    def dataset(self,*args):self.call('dataset',*args);return {'owner_id':'owner-a','action_id':'dataset-source'}
    def fixture(self,*args):self.call('fixture',*args);return {'id':'dataset-a'}
    def pause(self,*args):self.call('pause',*args)
    def run(self,*args):self.call('run',*args);return deepcopy(self.prior)
    def release(self,*args):self.call('release',*args);return deepcopy(self.rel)
    def create_run(self,*args,**kwargs):self.call('create_run',*args,**kwargs);return {'id':'run-new'}
    def dataset_payload(self,*args):self.call('dataset_payload',*args);return {'dataset':{'dataset_id':'dataset-a'}}
    def checkpoint_bundle(self,*args):self.call('checkpoint_bundle',*args);return {'manifest.json':'bound-checkpoint','state.safetensors':'bound-state'}
    def save_training(self,*args):self.call('save_training',*args);return {'id':'run-new','total_steps':4}
    def evaluate(self,*args):self.call('evaluate',*args)
    def run_adapter_bundle(self,*args):self.call('run_adapter_bundle',*args);return {'adapter.json':'bound-adapter'}
    def save_evaluation(self,*args):self.call('save_evaluation',*args);return {'evaluated':True}
    def register(self,*args):self.call('register',*args);return {'registered':True}
    def deploy(self,*args):self.call('deploy',*args)
    def adapter_bundle(self,*args):self.call('adapter_bundle',*args);return {'adapter.json':'bound-adapter'}
    def save_deployment(self,*args):self.call('save_deployment',*args);return {'deployed':True}
    def withdraw(self,*args):self.call('withdraw',*args);return {'withdrawn':True,'policies':[{'manifest':{'profile_id':'qwen35-9b-lora'}}]}

@pytest.fixture
def world(monkeypatch):
    conn=Conn();registry=Registry();events=[];owner={'value':'owner-a'}
    @contextmanager
    def transaction():yield conn
    monkeypatch.setattr(n,'transaction',transaction);monkeypatch.setattr(native_registry,'configured',lambda:registry)
    monkeypatch.setattr(n,'enabled',lambda:True)
    monkeypatch.setattr(n,'assert_run_runtime',lambda *_:None)
    monkeypatch.setattr(admin,'private_workspace_owner',lambda _conn,_workspace:owner['value'])
    def staff(_conn,row,lost,**kwargs):
        events.append('staff-check')
        if lost.is_set():raise HTTPException(409,detail={'code':'private_action_authorization_changed'})
    monkeypatch.setattr(admin,'private_action_authority',staff)
    row={'id':'action-current','operator_id':'operator-a','lease_token':'lease-a','kind':'native_training.train',
        'parameters':{'profile_id':'qwen35-9b-lora','dataset_id':'dataset-a','steps':4,'seed':42}}
    calls=[]
    def native(*args,**kwargs):
        calls.append((args,kwargs));packet={'result':{'state':'completed'},'bundle':{}}
        return kwargs['persist'](packet)if kwargs.get('persist')else packet
    monkeypatch.setattr(n,'native_operation',native)
    return SimpleNamespace(conn=conn,registry=registry,events=events,owner=owner,row=row,lost=threading.Event(),calls=calls,native=native,transaction=transaction)


def test_authority_binds_live_staff_lease_namespace_owner_and_membership(world):
    assert n.authority(world.conn,world.row,world.lost)==world.conn.ctx
    assert world.events==['staff-check']
    membership=next(params for sql,params in world.conn.queries if sql.startswith('SELECT 1 FROM memberships'))
    assert membership==('workspace-a','operator-a')


@pytest.mark.parametrize('failure',['lease','namespace','owner','membership'])
def test_authority_revocations_fail_before_any_executor_operation(world,failure):
    if failure=='lease':world.lost.set()
    elif failure=='namespace':world.conn.ctx=None
    elif failure=='owner':world.owner['value']='other-owner'
    else:world.conn.member=False
    with pytest.raises(HTTPException):n.authority(world.conn,world.row,world.lost)
    assert world.calls==[]


def test_dataset_authority_requires_owner_and_completed_matching_fixture_action(world):
    world.conn.source={'kind':'native_training.dataset_fixture','result':{}}
    assert n.dataset_authority(world.conn,world.registry,'workspace-a','dataset-a')['owner_id']=='owner-a'
    assert world.conn.queries[-1][1]==('dataset-source','workspace-a')
    world.conn.source={'kind':'native_training.train','result':{}}
    with pytest.raises(NativeError)as caught:n.dataset_authority(world.conn,world.registry,'workspace-a','dataset-a')
    assert caught.value.code=='NATIVE_SOURCE_ACTION_INCOMPLETE'
    world.owner['value']='changed-owner'
    with pytest.raises(NativeError)as caught:n.dataset_authority(world.conn,world.registry,'workspace-a','dataset-a')
    assert caught.value.code=='NATIVE_OWNER_CHANGED'


def test_train_dispatches_pinned_fixture_and_publishes_only_after_real_packet(world):
    world.conn.source={'kind':'native_training.dataset_fixture','result':{}}
    result=n.perform(world.row,world.lost)
    assert result['total_steps']==4 and len(world.calls)==1
    args,kwargs=world.calls[0];assert args[3:6]==('workspace-a','qwen35-9b-lora','train')
    assert args[6]=={'dataset':{'dataset':{'dataset_id':'dataset-a'}},'steps':4,'seed':42}
    assert [name for name,*_ in world.registry.calls][-1]=='save_training'


def test_resume_additional_steps_become_cumulative_target_with_bound_checkpoint(world,monkeypatch):
    monkeypatch.setattr(n,'dataset_authority',lambda *_:{})
    world.row.update(kind='native_training.resume',parameters={'run_id':'run-prior','steps':2})
    n.perform(world.row,world.lost);payload=world.calls[0][0][6]
    assert payload['steps']==4 and set(payload['checkpoint_bundle'])=={'manifest.json','state.safetensors'}
    create=next(call for call in world.registry.calls if call[0]=='create_run')
    assert create[1][-1]==4 and create[2]['resume_run_id']=='run-prior'


def test_resume_over_four_or_noncompleted_prior_never_dispatches(world,monkeypatch):
    monkeypatch.setattr(n,'dataset_authority',lambda *_:{})
    world.row.update(kind='native_training.resume',parameters={'run_id':'run-prior','steps':3})
    with pytest.raises(NativeError)as caught:n.perform(world.row,world.lost)
    assert caught.value.code=='TRAINING_BUDGET'and world.calls==[]
    world.row['parameters']['steps']=2;world.conn.source=None
    with pytest.raises(NativeError):n.perform(world.row,world.lost)
    assert world.calls==[]


def test_executor_failure_never_publishes_training_result(world,monkeypatch):
    monkeypatch.setattr(n,'dataset_authority',lambda *_:{})
    monkeypatch.setattr(n,'native_operation',lambda *_args,**_kwargs:(_ for _ in()).throw(NativeError('GPU_DEVICE_FENCED')))
    with pytest.raises(NativeError):n.perform(world.row,world.lost)
    assert all(call[0]!='save_training'for call in world.registry.calls)


def test_evaluation_requires_completed_origin_and_independent_executor_packet(world,monkeypatch):
    monkeypatch.setattr(n,'dataset_authority',lambda *_:{})
    world.row.update(kind='native_training.evaluate',parameters={'run_id':'run-prior'})
    assert n.perform(world.row,world.lost)=={'evaluated':True}
    assert world.calls[0][0][5]=='evaluate'
    assert [call[0]for call in world.registry.calls][-1]=='save_evaluation'


def test_registration_requires_evaluation_from_the_same_namespace(world,monkeypatch):
    monkeypatch.setattr(n,'dataset_authority',lambda *_:{})
    world.row.update(kind='native_training.register',parameters={'run_id':'run-prior'})
    world.conn.source={'kind':'native_training.train','result':{}}
    with pytest.raises(NativeError):n.perform(world.row,world.lost)
    assert all(call[0]!='register'for call in world.registry.calls)and world.calls==[]


def test_private_deploy_uses_supported_qwen_canary_and_records_actual_result_pins(world,monkeypatch):
    monkeypatch.setattr(n,'release_training_sources',lambda *_:None)
    monkeypatch.setattr(n,'dataset_authority',lambda *_:{})
    monkeypatch.setattr(n,'stage',lambda _: {'runtime_image_digest':'sha256:'+'b'*64,'executor_digest':'c'*64})
    world.row.update(kind='native_training.deploy',parameters={'release_id':'release-a'})
    world.conn.source={'kind':'native_training.register','result':{}}
    assert n.perform(world.row,world.lost)=={'deployed':True}
    args,kwargs=world.calls[0];assert args[5]=='infer'and args[6]['parameters']['max_output_tokens']in{12,32}
    assert kwargs['release_id']=='release-a'
    receipt=next(call[1][-1]for call in world.registry.calls if call[0]=='save_deployment')
    assert receipt['actual_inference']is True and receipt['adapter_sha256']=='a'*64 and receipt['production_eligible']is False
    assert receipt['runtime_image_digest']=='sha256:'+'b'*64 and receipt['executor_digest']=='c'*64


def test_withdrawal_stays_authoritative_when_cold_executor_is_unavailable(world,monkeypatch):
    world.row.update(kind='native_training.withdraw',parameters={'dataset_id':'dataset-a'})
    class Unavailable:
        def __init__(self,*args,**kwargs):raise NativeError('NATIVE_EXECUTOR_UNAVAILABLE')
    monkeypatch.setattr(n,'Client',Unavailable)
    assert n.perform(world.row,world.lost)=={'withdrawn':True}
    assert [call[0]for call in world.registry.calls]==['dataset','withdraw']and world.calls==[]


def test_authoritative_withdrawal_survives_cold_policy_disconnect_after_output_revocation(world,monkeypatch):
    from . import native_private
    world.row.update(kind='native_training.withdraw',parameters={'dataset_id':'dataset-a'})
    monkeypatch.setattr(n,'enabled',lambda:False)
    monkeypatch.setattr(n,'begin_gpu',lambda *_args,**_kwargs:pytest.fail('Withdrawal attempted GPU activation'))
    events=[];revoked={'value':False};envelope={'manifest':{'profile_id':'qwen35-9b-lora','allowed':False}}
    def withdraw(workspace,dataset):
        assert(workspace,dataset)==('workspace-a','dataset-a')
        revoked['value']=True;events.append('registry-withdrawn')
        return {'id':dataset,'revoked':True,'policies':[envelope]}
    def revoke_outputs(conn,workspace,dataset):
        assert conn is world.conn and revoked['value']is True
        assert(workspace,dataset)==('workspace-a','dataset-a');events.append('outputs-revoked')
    class ColdClient:
        def __init__(self,ident,*,current):
            assert ident=='qwen35-9b-lora'and current is False
        def __enter__(self):return self
        def __exit__(self,kind,_error,_traceback):
            assert kind is httpx.RemoteProtocolError;events.append('client-closed');return False
        def policy(self,value):
            assert value is envelope and events==['registry-withdrawn','outputs-revoked']
            events.append('cold-policy-disconnect')
            raise httpx.RemoteProtocolError('Synthetic cold worker closed before sending a response')
    monkeypatch.setattr(world.registry,'withdraw',withdraw)
    monkeypatch.setattr(native_private,'revoke_outputs',revoke_outputs)
    monkeypatch.setattr(n,'Client',ColdClient)
    assert n.perform(world.row,world.lost)=={'id':'dataset-a','revoked':True}
    assert revoked['value']is True and world.calls==[]
    assert events==['registry-withdrawn','outputs-revoked','cold-policy-disconnect','client-closed']


def test_legacy_training_is_disabled_before_subprocess_or_filesystem(world,monkeypatch,tmp_path):
    monkeypatch.setattr(admin.subprocess,'run',lambda *_args,**_kwargs:pytest.fail('Retired path invoked a process'))
    with pytest.raises(HTTPException)as caught:admin.verify_music('admin_'+'a'*32)
    assert caught.value.status_code==503 and caught.value.detail['code']=='legacy_training_retired'
    root=Path(__file__).resolve().parents[2];file=root/'infra/gpu/train-acestep.py'
    spec=importlib.util.spec_from_file_location('retired_ace_launcher',file);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    monkeypatch.setattr(module,'require_device',lambda *_:pytest.fail('Retired path inspected hardware'))
    with pytest.raises(SystemExit,match='retired'):module.main()

@pytest.mark.parametrize('blocked',['training','admitted-job','device-fence'])
def test_gpu_admission_denies_busy_or_fenced_device_before_controller_call(world,monkeypatch,blocked):
    from infra.gpu import two_a100 as gpu
    from services.workers import gpu_policy
    monkeypatch.setattr(n.capacity,'lock',lambda _conn:None)
    monkeypatch.setattr(n.capacity,'training_busy',lambda _conn,_device:blocked=='training')
    monkeypatch.setattr(n.capacity,'device_unavailable',lambda _device:blocked=='device-fence')
    monkeypatch.setattr(gpu_policy,'physical_device',lambda value:value['device'])
    if blocked=='admitted-job':world.conn.jobs=[{'payload':{'device':0}}]
    monkeypatch.setattr(gpu,'Docker',lambda:pytest.fail('Blocked admission reached Docker'))
    with pytest.raises(NativeError)as caught:n.begin_gpu(world.row,world.lost,profile('qwen35-9b-lora'))
    assert caught.value.code in{'NATIVE_DEVICE_BUSY','NATIVE_DEVICE_FENCED'}
    assert all(not sql.startswith('UPDATE native_training_actions')for sql,_ in world.conn.queries)


@pytest.mark.parametrize('activation_error',[False,True])
def test_gpu_activation_uses_action_exemption_and_clears_preparing_on_failure(world,monkeypatch,activation_error):
    from infra.gpu import two_a100 as gpu
    from services.workers import gpu_policy
    monkeypatch.setattr(n.capacity,'lock',lambda _conn:None);monkeypatch.setattr(n.capacity,'training_busy',lambda *_:False)
    monkeypatch.setattr(n.capacity,'device_unavailable',lambda _:False);monkeypatch.setattr(gpu_policy,'physical_device',lambda value:value['device'])
    world.conn.jobs=[{'payload':{'device':4}}];calls=[]
    @contextmanager
    def exclusive():yield
    monkeypatch.setattr(gpu,'exclusive',exclusive)
    docker=SimpleNamespace(client=SimpleNamespace(close=lambda:calls.append('close')))
    monkeypatch.setattr(gpu,'Docker',lambda:docker)
    monkeypatch.setattr(gpu,'applied',lambda _docker:{'cells':{}})
    def activate(_docker,cell,**kwargs):
        calls.append((cell,kwargs))
        if activation_error:raise RuntimeError('Synthetic controller failure')
    monkeypatch.setattr(gpu,'activate',activate)
    if activation_error:
        with pytest.raises(RuntimeError):n.begin_gpu(world.row,world.lost,profile('qwen35-9b-lora'))
    else:n.begin_gpu(world.row,world.lost,profile('qwen35-9b-lora'))
    assert calls==[('native-qwen-adapter',{'training_action_id':'action-current'}),'close']
    updates=[sql for sql,_ in world.conn.queries if sql.startswith('UPDATE native_training_actions')]
    assert "execution_state='preparing'"in updates[0]
    assert("execution_state='done'"if activation_error else"execution_state='running'")in updates[-1]
