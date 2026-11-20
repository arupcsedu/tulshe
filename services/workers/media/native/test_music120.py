"""Fixed120s protocol/limit tests; synthetic CPU WAVs never qualify a model."""
import base64,io,json,threading,time,wave
from pathlib import Path
import httpx
import pytest
from types import SimpleNamespace
from fastapi.testclient import TestClient
from . import music,music120 as m,music120_client as client,music120_server as server
from .validation import MediaError

@pytest.fixture(scope='module')
def wav120():
    output=io.BytesIO()
    with wave.open(output,'wb')as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(48000);w.writeframes(b'\xe8\x03\x18\xfc'*(120*48000))
    return output.getvalue()

@pytest.fixture
def configured(tmp_path,monkeypatch):
    token=tmp_path/'token';token.write_text('t'*48);token.chmod(0o600)
    value={'schema_version':'1.0.0','enabled':True,'base_url':'http://127.0.0.1:18111','token_file':str(token),'model_id':m.MODEL,'upstream_revision':m.REVISION,'release_id':m.RELEASE,'checkpoint_digest':m.CHECKPOINT,'runtime_image_digest':'sha256:'+'a'*64,'adapter_digest':m.source_digest(),'resource_pool_id':'gpu-media','max_execution_seconds':600}
    config=tmp_path/'runtime.json';config.write_text(json.dumps(value));config.chmod(0o600)
    monkeypatch.setenv('TULSHE_MUSIC_120_RUNTIME_FILE',str(config));return value,config

def health(config):return{**{k:v for k,v in config.items()if k not in{'schema_version','enabled','base_url','token_file'}},'ready':True,'capability_id':m.CAPABILITY,'max_duration_seconds':120,'qualified':False}

def test_fixed120_does_not_expand_old60_profile():
    assert m.settings('Original caption')['duration_seconds']==120
    assert music.settings('Original caption',{'duration_seconds':60})['duration_seconds']==60
    with pytest.raises(MediaError):music.settings('Original caption',{'duration_seconds':120})
    assert music.RELEASE!=m.RELEASE

def test_live_device_headroom_guard_has_no_synthesized_free_memory():
    low=SimpleNamespace(cuda=SimpleNamespace(mem_get_info=lambda:(m.MIN_FREE_GPU_BYTES-1,80*1024**3)))
    with pytest.raises(MediaError,match='headroom'):m.require_headroom(low)
    sufficient=SimpleNamespace(cuda=SimpleNamespace(mem_get_info=lambda:(m.MIN_FREE_GPU_BYTES,80*1024**3)))
    assert m.require_headroom(sufficient)==m.MIN_FREE_GPU_BYTES

@pytest.mark.parametrize('params',[{'duration_seconds':119},{'duration_seconds':121},{'duration_seconds':True},{'duration_seconds':120.0},{'inference_steps':4},{'inference_steps':False},{'seed':-1},{'seed':2147483648},{'bpm':29},{'bpm':301},{'language':'bn'},{'voice':'Ryan'},{'reference_audio':'unapproved'}])
def test_unsupported_fixed_profile_controls_fail_before_inference(params):
    with pytest.raises(MediaError):m.settings('Original caption',params)

@pytest.mark.parametrize('prompt,lyrics,style',[('x'*501,'',''),('x','y'*4097,''),('x'*499,'','zz'),('Bangla বাংলা','',''),('Original','curly ’ quote','')])
def test_input_lengths_and_declared_ascii_scope(prompt,lyrics,style):
    with pytest.raises(MediaError):m.settings(prompt,lyrics=lyrics,style=style)

def test_complete_fixed_pcm_contract_and_short_output_rejection(wav120):
    meta=m.validate_audio(wav120)
    assert meta['duration_ms']==120000 and meta['size_bytes']==23040044
    short=io.BytesIO()
    with wave.open(short,'wb')as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(48000);w.writeframes(b'\xe8\x03\x18\xfc'*48000)
    with pytest.raises(MediaError,match='complete'):m.validate_audio(short.getvalue())

def test_default_off_discovery_never_contacts_a_worker(monkeypatch):
    monkeypatch.delenv('TULSHE_MUSIC_120_ENABLED',raising=False)
    monkeypatch.setattr(m,'status',lambda:pytest.fail('Default-off discovery made a request'))
    assert m.capabilities('team',180)==[]
    metadata=m.capabilities('team',180,include_disabled=True,health={})[0]
    assert metadata['id']==m.CAPABILITY and metadata['available']is False
    assert metadata['limits']['max_duration_seconds']==120

def test_explicit_paid_plan_profile_keeps_allowance_funding_and_auto_disabled(configured,monkeypatch):
    config,_=configured;monkeypatch.setenv('TULSHE_MUSIC_120_ENABLED','1');monkeypatch.setattr(m,'status',lambda:health(config))
    cap=m.capabilities('team',180)[0]
    assert cap['available']is True and cap['paid_only']is False and cap['auto_eligible']is False and cap['qualified']is False
    assert cap['price_credits']==100 and cap['limits']['max_execution_seconds']==600
    assert m.capabilities('free',7)[0]['unavailable_code']=='entitlement_required'

@pytest.mark.parametrize('key,value',[('base_url','http://0.0.0.0:18111'),('release_id',music.RELEASE),('adapter_digest','b'*64),('max_execution_seconds',True),('max_execution_seconds',600.0),('enabled',1)])
def test_operator_configuration_requires_exact_pins_and_scope(configured,key,value):
    config,path=configured;config[key]=value;path.write_text(json.dumps(config))
    with pytest.raises(MediaError):m.configuration()

def test_private_profile_and_token_permissions_are_enforced(configured):
    config,path=configured;Path(config['token_file']).chmod(0o644)
    with pytest.raises(MediaError):m.configuration()
    Path(config['token_file']).chmod(0o600);path.chmod(0o644)
    with pytest.raises(MediaError):m.configuration()

class FakeGenerator:
    capability_id=m.CAPABILITY
    def __init__(self,config,block=False):self.config=config;self.calls=0;self.block=block;self.started=threading.Event()
    def health(self):return health(self.config)
    @staticmethod
    def validate(body):return m.settings(body.get('prompt'),body.get('parameters'),lyrics=body.get('lyrics',''),style=body.get('style',''))
    def generate_job(self,body,path,*,cancelled):
        self.calls+=1;self.started.set()
        while self.block and not cancelled():time.sleep(.005)
        if cancelled():raise InterruptedError()
        Path(path).write_bytes(b'protocol-fixture-only')
        return{'runtime_image_digest':self.config['runtime_image_digest']}

def envelope(config):return{'schema_version':'1.0.0','request_id':'attempt-1','job_id':'job-1','workspace_id':'workspace-1','capability_id':m.CAPABILITY,'model_id':m.MODEL,'release_id':m.RELEASE,'checkpoint_digest':m.CHECKPOINT,'runtime_image_digest':config['runtime_image_digest'],'prompt':'Original test','parameters':m.settings('Original test'),'lyrics':'','style':''}

def terminal(c,headers):
    for _ in range(200):
        value=c.get('/v1/media/attempt-1',headers=headers).json()
        if value['state']in{'completed','cancelled','failed'}:return value
        time.sleep(.005)
    pytest.fail('Synthetic protocol callback did not finish')

def test_server_auth_scope_idempotency_and_owned_store(configured,tmp_path):
    config,_=configured;g=FakeGenerator(config);root=tmp_path/'attempts';app=server.create_app(g,root,'t'*48);h={'Authorization':'Bearer '+'t'*48,'X-Workspace-ID':'workspace-1'}
    try:
        with pytest.raises(MediaError):server.create_app(g,root,'t'*48)
        with TestClient(app)as c:
            assert c.get('/healthz').status_code==401
            assert c.post('/v1/media/generate',json=envelope(config),headers={**h,'X-Workspace-ID':'foreign'}).status_code==422
            assert g.calls==0
            assert c.post('/v1/media/generate',json=envelope(config),headers=h).status_code==202
            terminal(c,h)
            assert c.post('/v1/media/generate',json=envelope(config),headers=h).status_code==202
            assert g.calls==1
            different={**envelope(config),'prompt':'Different original text'}
            assert c.post('/v1/media/generate',json=different,headers=h).status_code==409
            assert c.get('/v1/media/attempt-1',headers={**h,'X-Workspace-ID':'foreign'}).status_code==404
    finally:app.state.owner.close()

def test_active_purge_stays_pending_and_tombstone_cannot_reinfer(configured,tmp_path):
    config,_=configured;g=FakeGenerator(config,block=True);app=server.create_app(g,tmp_path/'attempts','t'*48);h={'Authorization':'Bearer '+'t'*48,'X-Workspace-ID':'workspace-1'}
    try:
        with TestClient(app)as c:
            c.post('/v1/media/generate',json=envelope(config),headers=h);assert g.started.wait(1)
            result=c.delete('/v1/media/attempt-1',headers=h).json();assert result['pending']is True
            terminal(c,h)
            for _ in range(100):
                result=c.delete('/v1/media/attempt-1',headers=h).json()
                if result['pending']is False:break
                time.sleep(.005)
            assert result['deleted']is True and result['pending']is False
            assert 'audio_base64'not in c.get('/v1/media/attempt-1',headers=h).json()
            other={**envelope(config),'request_id':'late'}
            assert c.delete('/v1/media/late',headers=h).json()['pending']is False
            assert c.post('/v1/media/generate',json=other,headers=h).status_code==409
            assert g.calls==1
    finally:app.state.owner.close()

@pytest.mark.parametrize('lost_ack',[False,True])
def test_client_one_dispatch_full_pcm_and_status_only_ack_recovery(configured,wav120,tmp_path,monkeypatch,lost_ack):
    config,_=configured;posts=[];meta={**m.validate_audio(wav120),'model_id':m.MODEL,'release_id':m.RELEASE,'checkpoint_digest':m.CHECKPOINT,'runtime_image_digest':config['runtime_image_digest'],'adapter_digest':m.source_digest(),'duration_limit_seconds':120,'num_inference_steps':8}
    done={'request_id':'job-1','job_id':'job-1','workspace_id':'workspace-1','state':'completed','metadata':meta,'audio_base64':base64.b64encode(wav120).decode()}
    def transport(request):
        if request.url.path=='/healthz':return httpx.Response(200,json=health(config))
        if request.method=='POST':
            posts.append(json.loads(request.content))
            if lost_ack:raise httpx.ReadTimeout('injected lost acknowledgment')
        return httpx.Response(200,json=done)
    from services.asset_processing import client as codec
    monkeypatch.setattr(codec,'probe',lambda *a,**k:{'_sandbox':{'full_decode':True,'image_id':'sha256:'+'d'*64},'streams':[{'codec_name':'pcm_s16le','sample_rate':'48000','channels':2}],'format':{'duration':'120.000000'}})
    path=tmp_path/'result.wav';result=client.generate_song120('Original test',m.settings('Original test'),path,job_id='job-1',workspace_id='workspace-1',_transport=httpx.MockTransport(transport),_sleep=lambda _:None)
    assert len(posts)==1 and result['duration_ms']==120000 and path.read_bytes()==wav120

def test_client_checks_current_cancellation_before_its_only_post(configured,tmp_path):
    config,_=configured;flag={'cancelled':False,'posts':0}
    def transport(request):
        if request.method=='POST':flag['posts']+=1
        flag['cancelled']=True;return httpx.Response(200,json=health(config))
    with pytest.raises(InterruptedError):client.generate_song120('Original',{},tmp_path/'none.wav',job_id='job',workspace_id='workspace',cancelled=lambda:flag['cancelled'],_transport=httpx.MockTransport(transport))
    assert flag['posts']==0

@pytest.mark.parametrize('pending,expected',[(True,False),(False,True),(None,False)])
def test_purge_requires_completed_boundary_ack(configured,pending,expected):
    response={'deleted':True}
    if pending is not None:response['pending']=pending
    assert client.purge_music120('job','workspace',_transport=httpx.MockTransport(lambda _:httpx.Response(200,json=response)))is expected
