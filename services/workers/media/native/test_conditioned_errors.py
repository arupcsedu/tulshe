"""One failed private attempt exposes only its bounded code, without replay."""
import httpx,pytest
from . import conditioned_client as client
from .conditioned import LocalAsset
from .test_conditioned_service import body,health,TARGET,TOKEN
from .validation import MediaError

@pytest.mark.parametrize('reason,expected',[('IMAGE_DECODE','IMAGE_DECODE'),('private prompt and file text','GENERATION_FAILED'),(None,'GENERATION_FAILED')])
def test_failed_attempt_preserves_safe_reason_and_submits_once(tmp_path,monkeypatch,reason,expected):
    value=body(tmp_path);info=health();posts=[]
    monkeypatch.setattr(client,'configuration',lambda target:({**info,'base_url':'http://127.0.0.1:18108','resource_pool_id':'gpu-media'},TOKEN))
    def handle(request):
        if request.url.path=='/healthz':return httpx.Response(200,json=info)
        assert request.method=='POST';posts.append(request)
        return httpx.Response(202,json={'state':'failed','error':{'code':reason,'message':'private source text'}})
    with pytest.raises(MediaError) as error:
        client.generate_conditioned(value['prompt'],{},tmp_path/'unused.mp4',target=TARGET,job_id=value['job_id'],workspace_id=value['workspace_id'],reference=LocalAsset('asset_reference',value['workspace_id'],tmp_path/'reference.png','image/png',value['conditioning_refs']['reference']['sha256']),conditioning_refs=value['conditioning_refs'],model_id=info['model_id'],release_id=info['release_id'],checkpoint_digest=info['checkpoint_digest'],runtime_image_digest=info['runtime_image_digest'],conditioning_adapter_digest=info['adapter_digest'],_transport=httpx.MockTransport(handle))
    assert error.value.code==expected and 'private source text' not in str(error.value)
    assert len(posts)==1 and not (tmp_path/'unused.mp4').exists()

@pytest.mark.parametrize('reply,expected',[
    ({'deleted':True,'pending':True},False),
    ({'deleted':True,'pending':False},True),
    ({'deleted':1,'pending':False},False),
    ({'deleted':True},False),
])
def test_active_purge_intent_is_not_completed_deletion(monkeypatch,reply,expected):
    monkeypatch.setattr(client,'configuration',lambda target:({'base_url':'http://127.0.0.1:18108'},TOKEN))
    methods=[]
    def handle(request):
        methods.append(request.method)
        assert request.headers['x-workspace-id']=='workspace_alpha'
        return httpx.Response(200,json=reply)
    assert client.purge_conditioned('job_conditioned','workspace_alpha',target=TARGET,_transport=httpx.MockTransport(handle)) is expected
    assert methods==['DELETE']
