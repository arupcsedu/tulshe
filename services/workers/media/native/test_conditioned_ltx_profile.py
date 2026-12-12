"""CPU-only LTX identity, explicit readiness and one-submit preflight controls."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import wave

import httpx
import pytest
from fastapi import HTTPException

from . import conditioned_ltx_profile as ltx,conditioned_registry as registry
from .conditioned_protocol import PROFILES,adapter_digest
from .validation import MediaError

SOURCE='a'*64
IMAGE='sha256:'+'b'*64

def health():
    return {**ltx.health_fields(),'adapter_digest':SOURCE,'runtime_image_digest':IMAGE}

@pytest.fixture
def ready(monkeypatch):
    original=registry.expected_adapter_digest
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.setattr(registry,'expected_adapter_digest',lambda target:SOURCE if target==ltx.TARGET else original(target))
    return health()

def capability(info):
    return next(row for row in registry.capabilities('creator',30,health={ltx.TARGET:info})if row['id']==ltx.CAPABILITY_ID)

def test_six_component_snapshot_identity_is_complete_exact_and_copied():
    value=ltx.snapshot_manifest()
    assert len(value['files'])==6 and sum(row['size_bytes']for row in value['files'])==80014806972
    assert value['files']==sorted(value['files'],key=lambda row:row['path'])
    assert set(ltx.COMPONENT_FILES.values())=={row['path']for row in value['files']}
    assert hashlib.sha256(json.dumps(value['files'],sort_keys=True,separators=(',',':')).encode()).hexdigest()==ltx.CHECKPOINT_DIGEST=='81a7ebaa2d8ad4c09b8dd705fa82e65252591ddd931414a79efba471b1c486b4'
    value['files'][0]['sha256']='changed'
    assert ltx.snapshot_manifest()['files'][0]['sha256']!='changed'
    # Existing resident model source digests remain bound to unchanged bytes.
    assert adapter_digest()=='366a2a94a91029b309793e1fc5432e6b9984c7ef82887a606fdacbd620a0d08c'
    assert PROFILES[ltx.TARGET]['price_credits']==0 and PROFILES[ltx.TARGET]['checkpoint_digest']is None
    assert PROFILES[ltx.TARGET]['port']==18111 and ltx.PORT==18119

def test_ready_ltx_is_priced_explicit_audio_only_and_engineering_unqualified(ready):
    row=capability(ready)
    assert row['available']is True and row['price_credits']==225 and row['qualified']is False
    assert row['auto_eligible']is False and row['resource_pool_id']=='gpu-image'
    assert row['conditioning']['master_audio']=='required'and row['conditioning']['reference_image']=='unsupported'
    assert row['conditioning']['model_conditions_on_audio']is True and row['conditioning']['performer_consent_required']is False
    assert row['limits']['max_execution_seconds']==3000 and row['limits']['width']==768 and row['limits']['height']==512
    assert row['limits']['frame_count']==121 and row['limits']['frame_rate']==24
    assert 'unqualified'in row['limitation']and 'master'in row['limitation']
    free=next(row for row in registry.capabilities('free',7,health={ltx.TARGET:ready})if row['id']==ltx.CAPABILITY_ID)
    assert free['available']is False and free['unavailable_code']=='entitlement_required'

@pytest.mark.parametrize('change',[
    {'ready':False},{'target':'wan22-performer'},{'capability_id':'video-wan22-performer'},
    {'model_id':'different-model'},{'upstream_revision':'0'*40},{'release_id':'different-release'},
    {'checkpoint_digest':'0'*64},{'runtime_image_digest':'mutable:latest'},
    {'adapter_digest':'0'*64},{'qualified':True},{'synthetic':True},
    {'environment_profile':'cpu-dev'},{'resource_pool_id':'gpu-media'},
    {'physical_device':0},{'physical_device':1},{'physical_device':True},
    {'max_execution_seconds':600},{'max_execution_seconds':True},
    {'native_source_revision':'0'*40},{'width':864},{'height':480},
    {'frame_count':120},{'frame_rate':16},{'frame_rate':24.0},
])
def test_stale_or_unqualified_identity_cannot_advertise_readiness(ready,change):
    row=capability({**ready,**change})
    assert row['available']is False and row['readiness']=='blocked'
    assert row['unavailable_code']=='route_unavailable'

def test_legacy_four_device_pool_cannot_move_new_ltx_to_gpu_one(ready,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','legacy-four-a100')
    assert capability(ready)['available']is False
    with pytest.raises(ValueError):registry.resource_pool(ready,ltx.TARGET)

@pytest.fixture
def configured(ready,tmp_path):
    token=tmp_path/'token';token.write_text('synthetic-private-ltx-service-token-'+'c'*32)
    value={**ready,'enabled':True,'base_url':'http://127.0.0.1:18119','token_file':str(token)}
    path=tmp_path/'runtime.json'
    def write(change=None):
        path.write_text(json.dumps({'schema_version':'1.0.0','targets':{ltx.TARGET:{**value,**(change or {})}}}))
        return path
    return write,value,token.read_text()

def test_exact_config_can_be_read_cold_but_never_implies_live_readiness(configured):
    write,value,secret=configured
    cfg,actual=registry.configuration(ltx.TARGET,runtime_file=write())
    assert cfg==value and actual==secret
    assert capability({})['available']is False

@pytest.mark.parametrize('change',[
    {'base_url':'http://127.0.0.1:18111'},{'physical_device':1},
    {'native_source_revision':'0'*40},{'width':864},{'height':480},
    {'frame_count':120},{'frame_rate':24.0},{'max_execution_seconds':600},
    {'max_execution_seconds':None},{'enabled':False},{'checkpoint_digest':'0'*64},
])
def test_config_geometry_and_budget_cannot_be_borrowed_from_another_target(configured,change):
    write,_value,_secret=configured
    with pytest.raises(MediaError)as caught:registry.configuration(ltx.TARGET,runtime_file=write(change))
    assert caught.value.code=='RUNTIME_UNAVAILABLE'

@pytest.mark.parametrize('change',[{}, {'width':864},{'physical_device':1},{'native_source_revision':'0'*40},{'max_execution_seconds':600}])
def test_live_status_validates_fresh_exact_health_with_only_one_get(configured,monkeypatch,change):
    write,_value,secret=configured;path=write();calls=[];client=httpx.Client
    def get(request):
        calls.append(request.method)
        assert request.method=='GET'and request.url.path=='/healthz'and request.url.port==18119
        assert request.headers['authorization']=='Bearer '+secret
        return httpx.Response(200,json={**health(),**change})
    monkeypatch.setattr(registry.httpx,'Client',lambda **kwargs:client(**kwargs,transport=httpx.MockTransport(get)))
    actual=registry.status(ltx.TARGET,runtime_file=path)
    assert bool(actual)==(not change)and calls==['GET']

@pytest.mark.parametrize('change',[{'width':864},{'physical_device':1},{'native_source_revision':'0'*40}])
def test_client_rechecks_ltx_identity_before_sole_generation_submit(ready,tmp_path,monkeypatch,change):
    from . import conditioned_client as client
    from .conditioned import LocalAsset
    path=tmp_path/'master.wav'
    with wave.open(str(path),'wb')as out:
        out.setnchannels(1);out.setsampwidth(2);out.setframerate(24000);out.writeframes(b'\0\0'*24000*5)
    raw=path.read_bytes();sha=hashlib.sha256(raw).hexdigest()
    asset=LocalAsset('asset_master','workspace_ltx',path,'audio/wav',sha)
    ref={'asset_id':asset.asset_id,'sha256':sha,'mime_type':'audio/wav','size_bytes':len(raw),'expires_at':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()}
    cfg={**ready,'base_url':'http://127.0.0.1:18119'};calls=[]
    monkeypatch.setattr(client,'configuration',lambda target:(cfg,'synthetic-private-token-'*3))
    def handle(request):
        calls.append(request.method)
        assert request.method=='GET','No generation may be dispatched after changed health'
        return httpx.Response(200,json={**ready,**change})
    with pytest.raises(MediaError)as caught:
        client.generate_conditioned('Original bounded scene.',{},tmp_path/'out.mp4',target=ltx.TARGET,
            job_id='job_ltx',workspace_id='workspace_ltx',master=asset,conditioning_refs={'master':ref},
            model_id=ltx.MODEL_ID,release_id=ltx.RELEASE_ID,checkpoint_digest=ltx.CHECKPOINT_DIGEST,
            runtime_image_digest=IMAGE,conditioning_adapter_digest=SOURCE,resource_pool_id='gpu-image',
            max_execution_seconds=3000,_transport=httpx.MockTransport(handle))
    assert caught.value.code=='RELEASE_MISMATCH'and calls==['GET']

def test_ltx_capacity_is_physical_four_and_exact_native_budget_without_gpu_access(monkeypatch):
    from services.api import capacity,conditioning
    from services.workers.gpu_policy import physical_device
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    q={'capability_id':ltx.CAPABILITY_ID,'route':'native-conditioned-video','mode':'video','environment_profile':'gpu-staging',
       'resource_pool_id':'gpu-image','conditioning':{'target':ltx.TARGET},'limits':{'max_execution_seconds':3000},'parameters':{}}
    assert physical_device(q)==4
    expected=capacity.requirements(q)
    assert expected['estimated_gpu_millis']==3000000 and expected['work_units']==3000000 and expected['task_queue']=='long-media'
    for value in (None,True,600,1800,3001):
        with pytest.raises(HTTPException):conditioning.accepted_execution_seconds({**q,'limits':{'max_execution_seconds':value}})
    assert conditioning.accepted_execution_seconds({**q,'conditioning':{'target':'wan22-performer'},'limits':{'max_execution_seconds':600}})==600
    assert conditioning.accepted_execution_seconds({**q,'conditioning':{'target':'kandinsky6-master-audio'},'limits':{'max_execution_seconds':600}})==600
    monkeypatch.setenv('TULSHE_GPU_PROFILE','legacy-four-a100')
    with pytest.raises(HTTPException)as denied:capacity.requirements(q)
    assert denied.value.status_code==503
