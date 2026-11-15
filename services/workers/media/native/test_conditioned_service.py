"""Private/public boundary mechanics; synthetic bytes and no model inference."""
import base64,copy,hashlib,json,threading,time,wave
from pathlib import Path
from unittest.mock import patch
import httpx,pytest
from fastapi.testclient import TestClient
from PIL import Image
from .conditioned import LocalAsset,TARGETS,validate_conditioned_video
from .conditioned_protocol import PROFILES,adapter_digest,validate_inputs,settings
from .conditioned_registry import capabilities
from .conditioned_runtime import ConditionedGenerator
from .conditioned_server import create_app,ConditionedStore
from .conditioned_client import generate_conditioned
from .test_conditioned import sample_video
from .validation import MediaError

TARGET='kandinsky6-image';TOKEN='synthetic-service-token-'+'t'*40
def refs(tmp_path):
 image=tmp_path/'reference.png';Image.new('RGB',(64,64),(20,40,60)).save(image)
 audio=tmp_path/'master.wav'
 with wave.open(str(audio),'wb') as file:file.setnchannels(1);file.setsampwidth(2);file.setframerate(24000);file.writeframes(b'\x00\x10'*24000*10)
 def ref(path,ident,mime):return {'asset_id':ident,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'mime_type':mime,'size_bytes':path.stat().st_size,'expires_at':'2030-01-01T00:00:00Z'}
 return image,audio,{'reference':ref(image,'asset_reference','image/png'),'master':ref(audio,'asset_master','audio/wav')}
def health():return {'ready':True,'target':TARGET,'capability_id':PROFILES[TARGET]['id'],'model_id':TARGETS[TARGET]['model_id'],'upstream_revision':TARGETS[TARGET]['revision'],'release_id':PROFILES[TARGET]['release_id'],'checkpoint_digest':PROFILES[TARGET]['checkpoint_digest'],'runtime_image_digest':'sha256:'+'b'*64,'adapter_digest':adapter_digest()}
def body(tmp_path):
 image,audio,source=refs(tmp_path);info=health()
 return {'schema_version':'1.0.0','request_id':'job_conditioned','workspace_id':'workspace_alpha','job_id':'job_conditioned','target':TARGET,'capability_id':PROFILES[TARGET]['id'],**{key:info[key] for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest']},'prompt':'An original still life.','parameters':{},'conditioning_refs':{'reference':source['reference']},'assets':{'reference':base64.b64encode(image.read_bytes()).decode()},'master_offset_ms':0,'performer_consent':None}
class SyntheticGenerator:
 target=TARGET;capability_id=PROFILES[TARGET]['id']
 def __init__(self,root,block=False):self.root=root;root.mkdir(exist_ok=True);self.calls=0;self.block=block;self.started=threading.Event()
 def health(self):return health()
 def validate(self,value):return ConditionedGenerator.validate(self,value)
 def generate_job(self,value,path,*,cancelled):
  self.calls+=1;self.started.set()
  if self.block:
   while not cancelled():time.sleep(.01)
   raise InterruptedError('synthetic cancellation')
  path.write_bytes(b'Synthetic boundary artifact; not real media')
  return {'synthetic':True}
def wait(client):
 for _ in range(100):
  value=client.get('/v1/conditioned/job_conditioned').json()
  if value['state'] not in {'queued','processing'}:return value
  time.sleep(.01)
 raise AssertionError('Synthetic private attempt did not stop')

@pytest.fixture
def private(tmp_path):
 generator=SyntheticGenerator(tmp_path/'inputs');app=create_app(generator,tmp_path/'attempts',TOKEN)
 with TestClient(app,headers={'Authorization':'Bearer '+TOKEN,'X-Workspace-ID':'workspace_alpha'}) as client:yield client,generator,app.state.store
 app.state.store.owner.close()

def test_catalog_only_exact_image_profile_can_be_available_and_never_auto_upgrades(tmp_path):
 assert all(not row['available'] for row in capabilities('creator',30,health={}))
 rows=capabilities('creator',30,health={TARGET:health()});image=next(row for row in rows if row['id']=='video-kandinsky6-image')
 assert image['available'] and not image['qualified'] and image['conditioning']['master_audio']=='editor-only'
 assert not image['conditioning']['model_conditions_on_audio'] and all(not row['available'] for row in rows if row['id']!=image['id'])
 assert not next(row for row in capabilities('free',7,health={TARGET:health()}) if row['id']==image['id'])['available']

@pytest.mark.parametrize('change',[{'seed':True},{'width':1280},{'duration_seconds':6},{'num_inference_steps':30},{'source_url':'https://bad.test'}])
def test_unsupported_settings_cannot_gain_authority(change):
 with pytest.raises(MediaError):settings(TARGET,'An original still life.',change)

def test_source_scope_expiry_and_exact_role_inputs_fail_before_dispatch(tmp_path):
 _,_,source=refs(tmp_path)
 for change in [{'workspace_id':'workspace_beta'},{'expires_at':'2020-01-01T00:00:00Z'},{'sha256':'bad'},{'size_bytes':True},{'mime_type':'video/mp4'}]:
  bad={'reference':{**source['reference'],**change}}
  with pytest.raises(MediaError):validate_inputs(TARGET,bad,workspace_id='workspace_alpha',reference_asset_id='asset_reference')
 with pytest.raises(MediaError):validate_inputs(TARGET,{'reference':source['reference']},workspace_id='workspace_alpha',reference_asset_id='other')
 with pytest.raises(MediaError):validate_inputs(TARGET,{'reference':source['reference']},workspace_id='workspace_alpha',reference_asset_id='asset_reference',master_offset_ms=1)

def test_wan_consent_requires_exact_subject_purpose_reference_and_literal_boolean(tmp_path):
 _,_,source=refs(tmp_path);consent={'accepted':True,'purpose':'performer-animation','version':'performer-animation-v1','subject_id':'subject_test','reference_asset_id':'asset_reference','evidence_id':'evidence_test','accepted_at':'2026-01-01T00:00:00Z'}
 for change in [{'accepted':1},{'purpose':'training'},{'reference_asset_id':'another'},{'subject_id':''},{'version':'unknown'}]:
  with pytest.raises(MediaError) as error:validate_inputs('wan22-performer',source,workspace_id='workspace_alpha',reference_asset_id='asset_reference',master_asset_id='asset_master',performer_consent={**consent,**change})
  assert error.value.code=='PERFORMER_CONSENT_REQUIRED'

def test_private_auth_workspace_header_and_exact_pins(private,tmp_path):
 client,generator,_=private;value=body(tmp_path)
 assert client.post('/v1/conditioned/generate',json=value,headers={'Authorization':'Bearer wrong'}).status_code==401
 assert client.post('/v1/conditioned/generate',json=value,headers={'X-Workspace-ID':'workspace_beta'}).status_code==422
 changed=copy.deepcopy(value);changed['adapter_digest']='0'*64
 assert client.post('/v1/conditioned/generate',json=changed).status_code==422
 assert generator.calls==0

def test_private_idempotency_foreign_scope_and_terminal_purge(private,tmp_path):
 client,generator,store=private;value=body(tmp_path)
 assert client.post('/v1/conditioned/generate',json=value).status_code==202;assert wait(client)['state']=='completed'
 assert client.post('/v1/conditioned/generate',json=value).status_code==202 and generator.calls==1
 assert client.post('/v1/conditioned/generate',json={**value,'prompt':'Changed'}).status_code==409
 assert client.get('/v1/conditioned/job_conditioned',headers={'X-Workspace-ID':'workspace_beta'}).status_code==404
 assert client.delete('/v1/conditioned/job_conditioned').json()['deleted']
 status=client.get('/v1/conditioned/job_conditioned').json();assert status['artifact_purged'] and 'metadata' not in status and 'video_base64' not in status
 assert not store.output_path(value['request_id']).exists()
 assert 'An original' not in store.file(value['request_id']).read_text()

def test_cancelled_inflight_purge_cannot_repopulate_payload(tmp_path):
 generator=SyntheticGenerator(tmp_path/'inputs',block=True);app=create_app(generator,tmp_path/'attempts',TOKEN)
 with TestClient(app,headers={'Authorization':'Bearer '+TOKEN,'X-Workspace-ID':'workspace_alpha'}) as client:
  assert client.post('/v1/conditioned/generate',json=body(tmp_path)).status_code==202;assert generator.started.wait(1)
  assert client.delete('/v1/conditioned/job_conditioned').json()['deleted'];status=wait(client)
  assert status['state']=='cancelled' and status['artifact_purged'] and 'video_base64' not in status
  assert not app.state.store.output_path('job_conditioned').exists()
 app.state.store.owner.close()

def test_restart_keeps_durable_intent_and_no_second_model_call(tmp_path):
 generator=SyntheticGenerator(tmp_path/'inputs');store=ConditionedStore(tmp_path/'attempts',generator);value=body(tmp_path)
 with patch('threading.Thread.start'):store.submit(value)
 store.owner.close();restarted=ConditionedStore(tmp_path/'attempts',generator)
 assert restarted.submit(value)['state']=='failed' and generator.calls==0
 assert restarted.status(value['request_id'],'workspace_alpha')['error']['code']=='WORKER_RESTART';restarted.owner.close()

def test_client_lost_ack_uses_one_submit_then_full_sandbox_decode_and_exact_lineage(tmp_path,monkeypatch):
 value=body(tmp_path);image=tmp_path/'reference.png';path=tmp_path/'synthetic.mp4';sample_video(path,864,480,24,121);meta=validate_conditioned_video(path,TARGETS[TARGET]);info=health()
 meta.update(**{key:info[key] for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest']},conditioning_target=TARGET,conditioning_adapter_digest=info['adapter_digest'],reference_asset_id='asset_reference',reference_source_sha256=value['conditioning_refs']['reference']['sha256'],master_asset_id=None)
 config={**info,'base_url':'http://127.0.0.1:18108','enabled':True,'token_file':str(tmp_path/'service.token')};(tmp_path/'service.token').write_text(TOKEN);runtime=tmp_path/'runtime.json';runtime.write_text(json.dumps({'schema_version':'1.0.0','targets':{TARGET:config}}));monkeypatch.setenv('TULSHE_CONDITIONED_RUNTIME_FILE',str(runtime));posts=[]
 def handle(request):
  if request.url.path=='/healthz':return httpx.Response(200,json=info)
  if request.method=='POST':posts.append(request);raise httpx.ReadTimeout('synthetic lost ack')
  return httpx.Response(200,json={'state':'completed','metadata':meta,'video_base64':base64.b64encode(path.read_bytes()).decode()})
 output=tmp_path/'client.mp4';arguments=dict(target=TARGET,job_id='job_conditioned',workspace_id='workspace_alpha',reference=LocalAsset('asset_reference','workspace_alpha',image,'image/png',value['conditioning_refs']['reference']['sha256']),conditioning_refs=value['conditioning_refs'],model_id=info['model_id'],release_id=info['release_id'],checkpoint_digest=info['checkpoint_digest'],runtime_image_digest=info['runtime_image_digest'],conditioning_adapter_digest=info['adapter_digest'],_transport=httpx.MockTransport(handle))
 result=generate_conditioned(value['prompt'],{},output,**arguments)
 assert output.read_bytes()==path.read_bytes() and result['decode_sandbox']['full_decode'] and len(posts)==1
 assert result['license']=='MIT' and result['upstream_revision']==TARGETS[TARGET]['revision']
 assert len(posts)==1
 with pytest.raises(MediaError,match='device pool'):generate_conditioned(value['prompt'],{},output,resource_pool_id='gpu-image',**arguments)
 assert len(posts)==1 # Accepted placement drift fails before any submit.
 info['resource_pool_id']='gpu-image'
 with pytest.raises(MediaError,match='device pool'):generate_conditioned(value['prompt'],{},output,**arguments)
 assert len(posts)==1
 info.pop('resource_pool_id')
 output.unlink();meta['reference_source_sha256']='changed'
 with pytest.raises(MediaError):generate_conditioned(value['prompt'],{},output,**arguments)
 assert not output.exists() and not output.with_suffix('.mp4.quarantine').exists()
