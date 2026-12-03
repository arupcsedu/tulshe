"""CPU fake-child/store tests, not native training or model qualification."""
import base64,json,os,threading,time
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from . import protocol,worker
from .profiles import NativeError,digest,packed
from .test_protocol import authorization

class FakeChild:
 def __init__(self):self.calls=[];self.entered=threading.Event();self.release=threading.Event();self.release.set();self.return_state='completed'
 def health(self):return {'profile_id':'qwen35-9b-lora','runtime_image_digest':'sha256:'+'c'*64,'executor_digest':'d'*64,'ready':True}
 def run(self,body,claims,event):
  self.calls.append(body['request_id']);self.entered.set();assert self.release.wait(3)
  return {'operation':body['operation'],'result':{'text':'original private response fixture','state':self.return_state},'bundle':{}},self.return_state

def request(key,*,ident='request_a',operation='infer',epoch=1):
 payload={'adapter_bundle':{},'prompt':'original private request fixture','parameters':{'max_output_tokens':12}}if operation=='infer'else{'dataset':{'dataset':{'train':['original private training fixture']},'objects':{}},'steps':2,'seed':42}
 body={'schema_version':'1.0.0','request_id':ident,'workspace_id':'alpha','profile_id':'qwen35-9b-lora','operation':operation,
  'runtime_image_digest':'sha256:'+'c'*64,'executor_digest':'d'*64,'response_key':base64.b64encode(os.urandom(32)).decode(),'payload':payload}
 body['authorization']=authorization(key,epoch=epoch,subject='nrel_fixture'if operation=='infer'else'ndat_fixture',request=digest(body));return body

@pytest.fixture
def world(tmp_path):
 key=Ed25519PrivateKey.generate();policies=protocol.Policies(tmp_path/'policies',key.public_key());executor=FakeChild()
 app=worker.create_app(executor,tmp_path/'runtime','synthetic-native-service-token-'*2,policies)
 with TestClient(app)as client:
  client.headers.update({'Authorization':'Bearer '+'synthetic-native-service-token-'*2,'X-Workspace-ID':'alpha'})
  yield SimpleNamespace(key=key,policies=policies,executor=executor,client=client,store=app.state.store,root=tmp_path)

def submit(world,body):
 response=world.client.post('/v1/native/operations',json=body);assert response.status_code==202,response.text;return response.json()
def terminal(world,ident='request_a'):
 deadline=time.monotonic()+3
 while time.monotonic()<deadline:
  response=world.client.get('/v1/native/'+ident);assert response.status_code==200,response.text;value=response.json()
  if value['state']not in{'queued','processing'}:return value
  time.sleep(.01)
 raise AssertionError('Fake child did not reach its controlled terminal boundary')

def test_authenticated_scoped_admission_encrypts_and_reuses_exact_attempt_without_secrets(world):
 body=request(world.key);assert world.client.get('/healthz',headers={'Authorization':'Bearer invalid'}).status_code==401
 assert world.client.post('/v1/native/operations',json=body,headers={'X-Workspace-ID':'beta'}).status_code==422
 submit(world,body);value=terminal(world);assert value['state']=='completed'
 raw=base64.b64decode(value['encrypted_result_base64']);assert value['metadata']['encrypted_blob_sha256']==__import__('hashlib').sha256(raw).hexdigest()
 assert protocol.decrypt_result(value['encrypted_result_base64'],base64.b64decode(body['response_key']),'alpha',body['request_id'],body['profile_id'])['result']['text']=='original private response fixture'
 assert submit(world,body)['state']=='completed'and world.executor.calls==['request_a']
 assert world.client.get('/v1/native/request_a',headers={'X-Workspace-ID':'beta'}).status_code==404
 for path in world.root.rglob('*'):
  if path.is_file():
   data=path.read_bytes();assert b'original private response fixture'not in data and b'original private request fixture'not in data and body['response_key'].encode()not in data

def test_changed_signed_body_is_a_conflict_and_never_runs_another_child(world):
 original=request(world.key);submit(world,original);terminal(world)
 changed={**original,'response_key':base64.b64encode(os.urandom(32)).decode()};changed['authorization']=authorization(world.key,subject='nrel_fixture',epoch=2,request=digest({k:v for k,v in changed.items()if k!='authorization'}))
 response=world.client.post('/v1/native/operations',json=changed);assert response.status_code==409
 assert response.json()['error']['code']=='IDEMPOTENCY_CONFLICT'and world.executor.calls==['request_a']

def test_purge_active_attempt_is_pending_then_erases_ciphertext_and_retains_tombstone(world):
 world.executor.release.clear();body=request(world.key);submit(world,body);assert world.executor.entered.wait(1)
 value=world.client.delete('/v1/native/request_a').json();assert value=={'request_id':'request_a','purged':True,'pending':True}
 world.executor.release.set();value=terminal(world);assert value['state']=='purged'and value['encrypted_result_base64']is None
 assert world.client.delete('/v1/native/request_a').json()['pending']is False
 assert world.client.post('/v1/native/operations',json=body).status_code==409
 assert world.executor.calls==['request_a']

def test_purge_before_dispatch_and_restart_cannot_replay_an_attempt(world):
 assert world.client.delete('/v1/native/unknown_request').json()['purged']is True
 body=request(world.key,ident='unknown_request');assert world.client.post('/v1/native/operations',json=body).status_code==409
 body=request(world.key);claims,checksum,_=protocol.validate_request(body,body['profile_id'],body['runtime_image_digest'],body['executor_digest'],world.key.public_key())
 metadata={k:body[k]for k in('request_id','workspace_id','profile_id','operation','runtime_image_digest','executor_digest')}
 world.policies.apply(body['authorization'])
 with world.store.db()as conn:conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',('alpha','request_a',body['profile_id'],'infer',checksum,'processing',packed(metadata).decode(),None,0,0))
 restarted=worker.Store(world.store.root,world.executor,world.policies);assert restarted.status('alpha','request_a')['state']=='failed'
 assert restarted.submit(body)['state']=='failed'and world.executor.calls==[]

def test_signed_withdrawal_during_child_never_publishes_a_result(world):
 world.executor.release.clear();body=request(world.key);submit(world,body);assert world.executor.entered.wait(1)
 denial=authorization(world.key,allowed=False,epoch=2,subject='nrel_fixture',request=body['authorization']['manifest']['request_sha256'])
 assert world.client.post('/v1/policies',json=denial).status_code==200
 world.executor.release.set();value=terminal(world);assert value['state']=='failed'and value['encrypted_result_base64']is None
 assert value['error_code']=='POLICY_DENIED'
 assert world.client.post('/v1/native/operations',json=body).status_code==409
 assert world.executor.calls==['request_a']

def test_completed_packet_cannot_be_retrieved_after_policy_withdrawal(world):
 body=request(world.key);submit(world,body);terminal(world)
 denial=authorization(world.key,allowed=False,epoch=2,subject='nrel_fixture')
 world.client.post('/v1/policies',json=denial)
 assert world.client.get('/v1/native/request_a').status_code==409
 assert world.client.delete('/v1/native/request_a').json()['pending']is False

def test_cancelled_train_retains_only_encrypted_result_when_policy_is_still_allowed(world):
 world.executor.release.clear();world.executor.return_state='cancelled';body=request(world.key,operation='train');submit(world,body);assert world.executor.entered.wait(1)
 assert world.client.post('/v1/native/request_a/cancel').json()['pending']is True
 world.executor.release.set();value=terminal(world);assert value['state']=='cancelled'and value['encrypted_result_base64']
 assert protocol.decrypt_result(value['encrypted_result_base64'],base64.b64decode(body['response_key']),'alpha','request_a',body['profile_id'])['operation']=='train'

def test_closed_request_pins_signature_types_and_extra_fields_fail_before_child(world):
 good=request(world.key)
 for change in [{'path':'/models/other'},{'executor_digest':'x'*64},{'profile_id':'unknown'},{'operation':{}},{'response_key':'invalid'}]:
  assert world.client.post('/v1/native/operations',json={**good,**change}).status_code==422
 assert world.executor.calls==[]

def test_dispatch_exports_only_normalized_checkpoint_and_adapter_files(tmp_path):
 def train(_base,work,**kwargs):
  work.mkdir();checkpoint=work/'checkpoint';adapter=work/'adapter';checkpoint.mkdir();adapter.mkdir()
  for target in[checkpoint/'manifest.json',adapter/'adapter.json']:target.write_text('{}')
  for target in[checkpoint/'state.safetensors',adapter/'adapter_model.safetensors']:target.write_bytes(b'tensor fixture')
  return {'state':'completed','total_steps':2,'metrics':{'loss':1},'checkpoint_path':str(checkpoint/'manifest.json'),'adapter_path':str(adapter)}
 module=SimpleNamespace(train=train,__name__='ml.native.qwen');work=tmp_path/'work';work.mkdir()
 value=worker._dispatch(module,'unused',work,'train',{'dataset':{'dataset':{},'objects':{}},'steps':2},lambda:False)
 assert set(value['bundle'])=={'checkpoint/manifest.json','checkpoint/state.safetensors','adapter/adapter.json','adapter/adapter_model.safetensors'}
 assert value['result']['checkpoint_path']=='checkpoint/manifest.json'and value['result']['adapter_path']=='adapter'
 assert not any(name.startswith('dataset')for name in value['bundle'])
