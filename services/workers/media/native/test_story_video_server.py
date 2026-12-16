"""CPU story transport controls; no shared closure edits, models or GPU calls."""
import base64,time
import pytest
from fastapi.testclient import TestClient
from .conditioned_server import ConditionedStore
from .story_video_server import StoryVideoStore,create_story_app
from .validation import MediaError

class SyntheticGenerator:
 def __init__(self,root):self.root=root;root.mkdir(exist_ok=True);self.calls=0
 def health(self):return {'ready':True}
 def validate(self,body):return None
 def generate_job(self,body,path,*,cancelled):
  self.calls+=1;path.write_bytes(b'x'*1024);return {'synthetic':True}

def completed_store(tmp_path,*,declared_cap=None,size=1024,metadata=None):
 generator=SyntheticGenerator(tmp_path/'inputs')
 if declared_cap is not None:generator.max_output_bytes=declared_cap
 store=StoryVideoStore(tmp_path/'attempts',generator)
 state={'request_id':'request_transfer','workspace_id':'workspace_transfer','job_id':'job_transfer',
        'state':'completed','body_hash':'synthetic','metadata':metadata or {'synthetic':True}}
 store.save(state)
 with store.output_path(state['request_id']).open('wb')as stream:stream.truncate(size)
 return store,generator


@pytest.mark.parametrize('cap,size,allowed',[
 (None,20*1024*1024,True),
 (None,20*1024*1024+1,False),
 (64*1024*1024,20*1024*1024+1,True),
 (64*1024*1024,64*1024*1024,True),
 (64*1024*1024,64*1024*1024+1,False),
])
def test_private_transfer_uses_trusted_bounded_generator_cap_preserving_legacy_default(tmp_path,cap,size,allowed):
 store,generator=completed_store(tmp_path,declared_cap=cap,size=size)
 try:
  assert store.max_output_bytes==(20*1024*1024 if cap is None else cap)
  if allowed:
   receipt=store.status('request_transfer','workspace_transfer')
   assert len(receipt['video_base64'])==4*((size+2)//3)
   assert base64.b64decode(receipt['video_base64'][:4])==b'\0'*3
  else:
   with pytest.raises(MediaError)as error:store.status('request_transfer','workspace_transfer')
   assert error.value.code=='ARTIFACT_MISSING'
  assert generator.calls==0
 finally:store.owner.close()


@pytest.mark.parametrize('cap',[True,False,0,-1,64*1024*1024+1,1.5,'67108864'])
def test_private_transfer_invalid_generator_cap_is_refused_before_store_creation(tmp_path,cap):
 generator=SyntheticGenerator(tmp_path/'inputs');generator.max_output_bytes=cap
 with pytest.raises(MediaError)as error:StoryVideoStore(tmp_path/'attempts',generator)
 assert error.value.code=='INVALID_PROFILE'and not(tmp_path/'attempts').exists()


def test_private_receipt_or_later_generator_mutation_cannot_expand_captured_transfer_cap(tmp_path):
 store,generator=completed_store(tmp_path,size=20*1024*1024+1,metadata={'max_output_bytes':64*1024*1024})
 try:
  generator.max_output_bytes=64*1024*1024
  state=store.get('request_transfer','workspace_transfer');state['max_output_bytes']=64*1024*1024;store.save(state)
  for _ in range(2):
   with pytest.raises(MediaError):store.status('request_transfer','workspace_transfer')
  assert store.max_output_bytes==20*1024*1024 and generator.calls==0
 finally:store.owner.close()


def test_private_transfer_refuses_artifact_replaced_by_symlink(tmp_path):
 store,generator=completed_store(tmp_path,declared_cap=64*1024*1024)
 try:
  output=store.output_path('request_transfer');output.unlink()
  original=tmp_path/'unaccepted.mp4';original.write_bytes(b'Unaccepted substituted output')
  output.symlink_to(original)
  with pytest.raises(MediaError)as error:store.status('request_transfer','workspace_transfer')
  assert error.value.code=='ARTIFACT_MISSING'and generator.calls==0
 finally:store.owner.close()


def test_story_generator_advertises_exact_v2_transfer_cap():
 from .story_video_runtime import StoryVideoGenerator
 from . import story_video_spec as spec
 assert StoryVideoGenerator.max_output_bytes==spec.MAX_BYTES==64*1024*1024


def test_story_override_does_not_raise_legacy_conditioned_store_cap(tmp_path):
 from . import conditioned_protocol,conditioned_server
 from .story_video_runtime import StoryVideoGenerator
 assert conditioned_protocol.MAX_OUTPUT==conditioned_server.MAX_OUTPUT==20*1024*1024
 generator=SyntheticGenerator(tmp_path/'inputs');generator.max_output_bytes=StoryVideoGenerator.max_output_bytes
 store=ConditionedStore(tmp_path/'legacy-attempts',generator)
 try:
  store.save({'request_id':'legacy_transfer','workspace_id':'workspace_transfer','job_id':'legacy_job',
              'state':'completed','body_hash':'synthetic','metadata':{'max_output_bytes':64*1024*1024}})
  with store.output_path('legacy_transfer').open('wb')as stream:stream.truncate(20*1024*1024+1)
  with pytest.raises(MediaError):store.status('legacy_transfer','workspace_transfer')
  assert generator.calls==0 and conditioned_server.ConditionedStore is ConditionedStore
 finally:store.owner.close()


def test_story_app_auth_scope_durable_once_only_submission_and_purge(tmp_path):
 token='synthetic-story-service-token-'+'x'*40
 generator=SyntheticGenerator(tmp_path/'inputs');generator.max_output_bytes=64*1024*1024
 app=create_story_app(generator,tmp_path/'attempts',token)
 body={'request_id':'story_transfer','workspace_id':'workspace_transfer','job_id':'story_job','prompt':'Synthetic transport control'}
 try:
  assert type(app.state.store)is StoryVideoStore
  with TestClient(app,headers={'Authorization':'Bearer '+token,'X-Workspace-ID':'workspace_transfer'})as client:
   assert client.get('/healthz',headers={'Authorization':'Bearer wrong'}).status_code==401
   assert client.get('/healthz').json()=={'ready':True}
   assert client.post('/v1/conditioned/generate',json=body,headers={'X-Workspace-ID':'foreign_workspace'}).status_code==422
   assert client.post('/v1/conditioned/generate',json=body).status_code==202
   for _ in range(100):
    response=client.get('/v1/conditioned/story_transfer');receipt=response.json()
    if receipt['state']=='completed':break
    time.sleep(.01)
   assert receipt['state']=='completed'and base64.b64decode(receipt['video_base64'])==b'x'*1024
   assert client.post('/v1/conditioned/generate',json=body).status_code==202 and generator.calls==1
   assert client.post('/v1/conditioned/generate',json={**body,'prompt':'Changed'}).status_code==409
   assert client.get('/v1/conditioned/story_transfer',headers={'X-Workspace-ID':'foreign_workspace'}).status_code==404
   assert client.post('/v1/conditioned/story_transfer/cancel').json()['cancel_requested']is False
   assert client.delete('/v1/conditioned/story_transfer').json()['deleted']is True
   receipt=client.get('/v1/conditioned/story_transfer').json()
   assert receipt['artifact_purged']is True and'video_base64'not in receipt and'metadata'not in receipt
   assert not app.state.store.output_path('story_transfer').exists()and generator.calls==1
 finally:app.state.store.owner.close()


def test_story_authenticated_get_transfers_full64mib_without_inference(tmp_path):
 token='synthetic-story-service-token-'+'x'*40;size=64*1024*1024
 generator=SyntheticGenerator(tmp_path/'inputs');generator.max_output_bytes=size
 app=create_story_app(generator,tmp_path/'attempts',token);store=app.state.store
 store.save({'request_id':'large_transfer','workspace_id':'workspace_transfer','job_id':'large_job',
             'state':'completed','body_hash':'synthetic','metadata':{'synthetic':True,'size_bytes':size}})
 with store.output_path('large_transfer').open('wb')as stream:stream.truncate(size)
 try:
  with TestClient(app,headers={'Authorization':'Bearer '+token,'X-Workspace-ID':'workspace_transfer'})as client:
   assert client.get('/v1/conditioned/large_transfer',headers={'Authorization':'Bearer wrong'}).status_code==401
   assert client.get('/v1/conditioned/large_transfer',headers={'X-Workspace-ID':'foreign_workspace'}).status_code==404
   response=client.get('/v1/conditioned/large_transfer')
   assert response.status_code==200
   receipt=response.json()
   assert len(receipt['video_base64'])==4*((size+2)//3)
   assert base64.b64decode(receipt['video_base64'][:4])==b'\0'*3
   assert receipt['metadata']['size_bytes']==size and generator.calls==0
 finally:store.owner.close()
