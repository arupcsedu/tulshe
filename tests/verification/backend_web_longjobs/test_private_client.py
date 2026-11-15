"""One-submit private receipt polling with virtual time and synthetic sources."""
import hashlib,types
from pathlib import Path
import httpx,pytest
from services.workers.media.native import conditioned_client as client
from services.workers.media.native.conditioned import LocalAsset
from services.workers.media.native.validation import MediaError

def arguments(tmp_path,monkeypatch,target):
    workspace='long_client_workspace';job='long_client_job';refs={};assets={}
    for role,mime in [('reference','image/png'),('master','audio/wav')]:
        path=tmp_path/role;path.write_bytes(('Synthetic private protocol '+role).encode());sha=hashlib.sha256(path.read_bytes()).hexdigest();ident='synthetic_'+role
        assets[role]=LocalAsset(ident,workspace,path,mime,sha);refs[role]={'asset_id':ident,'workspace_id':workspace,'mime_type':mime,'sha256':sha,'size_bytes':path.stat().st_size,'expires_at':'2030-01-01T00:00:00Z'}
    refs.update(master_offset_ms=0,duration_ms=5000)
    budget=3000 if target=='wan22-performer' else 600
    info={'ready':True,'target':target,'resource_pool_id':'gpu-image','max_execution_seconds':budget,'model_id':'synthetic-model','release_id':'synthetic-release','checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64,'adapter_digest':'c'*64}
    monkeypatch.setattr(client,'configuration',lambda t:({**info,'base_url':'http://127.0.0.1:18110'},'synthetic-private-worker-key-'*3))
    kwargs={'target':target,'job_id':job,'workspace_id':workspace,'reference':assets['reference'],'master':assets['master'],'conditioning_refs':refs,'model_id':info['model_id'],'release_id':info['release_id'],'checkpoint_digest':info['checkpoint_digest'],'runtime_image_digest':info['runtime_image_digest'],'conditioning_adapter_digest':info['adapter_digest'],'resource_pool_id':'gpu-image','max_execution_seconds':budget}
    if target=='wan22-performer':kwargs['performer_consent']={'accepted':True,'purpose':'performer-animation','version':'performer-animation-v1','subject_id':'synthetic-subject','reference_asset_id':assets['reference'].asset_id,'evidence_id':'synthetic-permission','accepted_at':'2026-01-01T00:00:00Z'}
    else:kwargs['reference']=None;refs.pop('reference')
    return info,kwargs

@pytest.mark.parametrize('target,expected',[('wan22-performer','SYNTHETIC_FINISHED'),('kandinsky6-master-audio','ATTEMPT_UNKNOWN')])
def test_wan_can_cross_old_660_second_limit_without_extending_audio_or_resubmitting(tmp_path,monkeypatch,target,expected):
    info,kwargs=arguments(tmp_path,monkeypatch,target);clock=[0.];posts=[]
    monkeypatch.setattr(client,'time',types.SimpleNamespace(monotonic=lambda:clock[0],sleep=lambda _seconds:clock.__setitem__(0,clock[0]+100)))
    def handle(request):
        if request.url.path=='/healthz':return httpx.Response(200,json=info)
        if request.method=='POST':posts.append(request.url.path);return httpx.Response(202,json={'state':'processing'})
        return httpx.Response(200,json={'state':'failed','error':{'code':'SYNTHETIC_FINISHED'}} if clock[0]>=800 else {'state':'processing'})
    with pytest.raises(MediaError) as error:client.generate_conditioned('Public synthetic protocol fixture.',{},tmp_path/'unused.mp4',**kwargs,_transport=httpx.MockTransport(handle))
    assert error.value.code==expected and posts==['/v1/conditioned/generate']
    if target=='wan22-performer':assert clock[0]>=800
    else:assert clock[0]<=700

@pytest.mark.parametrize('bad',[True,3001,3000.0,'3000'])
def test_declared_budget_cannot_be_overridden_before_submit(tmp_path,monkeypatch,bad):
    info,kwargs=arguments(tmp_path,monkeypatch,'wan22-performer');kwargs['max_execution_seconds']=bad;posts=[]
    def handle(request):
        if request.method=='POST':posts.append(request.url.path)
        return httpx.Response(200,json=info) if request.url.path=='/healthz' else httpx.Response(202,json={'state':'failed','error':{'code':'SYNTHETIC_FINISHED'}})
    with pytest.raises(MediaError):client.generate_conditioned('Public synthetic fixture.',{},tmp_path/'unused.mp4',**kwargs,_transport=httpx.MockTransport(handle))
    assert posts==[]

def test_private_progress_only_for_exact_job_is_projected_without_private_fields(tmp_path,monkeypatch):
    info,kwargs=arguments(tmp_path,monkeypatch,'wan22-performer');clock=[0.];health_calls=[0];statuses=[0];seen=[];posts=[]
    kwargs['request_id']='distinct_private_attempt'
    monkeypatch.setattr(client,'time',types.SimpleNamespace(monotonic=lambda:clock[0],sleep=lambda _seconds:clock.__setitem__(0,clock[0]+1)))
    def handle(request):
        if request.url.path=='/healthz':
            health_calls[0]+=1
            foreign=health_calls[0]<=2
            private={'job_id':kwargs['request_id'] if foreign else kwargs['job_id'],'phase':'denoising','forward_returns':79 if foreign else 7,'total_forwards':80,'prompt':'private model text','internal_path':'/private/model/path'}
            return httpx.Response(200,json={**info,'native_progress':private})
        if request.method=='POST':posts.append(request.url.path);return httpx.Response(202,json={'state':'processing'})
        statuses[0]+=1
        return httpx.Response(200,json={'state':'failed','error':{'code':'SYNTHETIC_FINISHED'}} if statuses[0]>=5 else {'state':'processing'})
    with pytest.raises(MediaError):client.generate_conditioned('Public synthetic fixture.',{},tmp_path/'unused.mp4',**kwargs,on_progress=seen.append,_transport=httpx.MockTransport(handle))
    assert seen and all(v=={'phase':'denoising','completed_units':7,'total_units':80} for v in seen)
    assert health_calls[0]>=3 and posts==['/v1/conditioned/generate']
