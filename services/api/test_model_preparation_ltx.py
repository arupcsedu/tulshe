"""CPU-only LTX cold authority and GET-only readiness; no DB/model/GPU calls."""
from copy import deepcopy
import json
import os

import httpx
import pytest
from fastapi import HTTPException

from . import model_preparation as prep
from services.workers.media.native import conditioned_ltx_profile as ltx,conditioned_registry as registry

@pytest.fixture
def staged(tmp_path,monkeypatch):
    monkeypatch.setattr(prep,'ROOT',tmp_path)
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    token=tmp_path/'.data/conditioned-ltx25/service.token'
    runtime=tmp_path/'.data/conditioned-runtime/runtime.json'
    launch=tmp_path/'.data/conditioned-ltx25/profile.json'
    cell={'assigned_device':4,'id':'a'*64,'image':'sha256:'+'b'*64,'fingerprint':'c'*64}
    state={'enabled':True,'base_url':'http://127.0.0.1:18119','token_file':str(token),
           **ltx.health_fields(),'runtime_image_digest':cell['image'],'adapter_digest':registry.expected_adapter_digest(ltx.TARGET)}
    config={'target':ltx.TARGET,'model_path':'/models','source_path':'/opt/ltx-src',
            'checkpoint_digest':ltx.CHECKPOINT_DIGEST,'enabled':True,'license_approved':True,
            'execution_approved':True,'component_files':dict(ltx.COMPONENT_FILES)}
    settings={'TULSHE_LTX_PREPARATION_ENABLED':'1','TULSHE_CONDITIONED_RUNTIME_FILE':str(runtime)}
    for key,value in settings.items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(prep,'operator_settings',lambda:deepcopy(settings))
    def put(path,value):
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        path.write_text(value if isinstance(value,str)else json.dumps(value));path.chmod(0o600)
    def publish():
        put(token,'synthetic-ltx-cold-service-token-'+'x'*48)
        put(runtime,{'schema_version':'1.0.0','targets':{ltx.TARGET:state}})
        put(launch,config)
        put(tmp_path/'.data/two-a100/applied.json',{'profile':'two-a100','cells':{'ltx25':cell}})
    publish()
    return {'target':state,'launch':config,'cell':cell,'settings':settings,'publish':publish,
            'token':token,'runtime':runtime,'profile_file':launch}

def test_exact_cold_ltx_descriptor_has_no_network_or_inference(staged,monkeypatch):
    monkeypatch.setattr(httpx,'Client',lambda **_k:pytest.fail('Cold discovery may not request health or generate'))
    value=prep.runtime_profile(ltx.CAPABILITY_ID)
    assert value['physical_device']==4 and value['controller_key']=='ltx25'and value['profile_id']==ltx.PROFILE_ID
    assert value['pins']['checkpoint_digest']==ltx.CHECKPOINT_DIGEST
    assert value['pins']['conditioning_adapter_digest']==staged['target']['adapter_digest']
    assert 'adapter_digest'not in value['pins']
    assert prep.configured_profiles()==prep.BASE_PROFILES|{ltx.CAPABILITY_ID}

@pytest.mark.parametrize('which',['operator','process'])
def test_ltx_preparation_requires_matched_specific_flag(staged,monkeypatch,which):
    if which=='operator':staged['settings']['TULSHE_LTX_PREPARATION_ENABLED']='0'
    else:monkeypatch.setenv('TULSHE_LTX_PREPARATION_ENABLED','0')
    with pytest.raises(ValueError):prep.runtime_profile(ltx.CAPABILITY_ID)

@pytest.mark.parametrize('scope,key,value',[
    ('target','enabled',False),('target','base_url','http://127.0.0.1:18111'),
    ('target','resource_pool_id','gpu-media'),('target','physical_device',1),
    ('target','max_execution_seconds',600),('target','checkpoint_digest','f'*64),
    ('target','native_source_revision','0'*40),('target','adapter_digest','e'*64),
    ('launch','license_approved',False),('launch','execution_approved',False),
    ('launch','source_path','/tmp/unapproved'),('launch','component_files',{}),
    ('cell','assigned_device',0),('cell','image','sha256:'+'f'*64),
])
def test_changed_runtime_source_launch_or_installed_cell_fails_closed(staged,scope,key,value):
    staged[scope][key]=value;staged['publish']()
    with pytest.raises(ValueError):prep.runtime_profile(ltx.CAPABILITY_ID)

@pytest.mark.parametrize('field',['runtime','token','profile_file'])
def test_private_operator_inputs_need_exact_owner_custody(staged,field):
    staged[field].chmod(0o644)
    with pytest.raises(ValueError):prep.runtime_profile(ltx.CAPABILITY_ID)

@pytest.mark.parametrize('change',[{}, {'ready':False},{'physical_device':1},{'width':864},{'max_execution_seconds':600},{'native_source_revision':'0'*40}])
def test_readiness_is_authenticated_get_only_and_all_exact_ltx_fields(staged,change):
    profile=prep.runtime_profile(ltx.CAPABILITY_ID);calls=[]
    health={**ltx.health_fields(),'adapter_digest':staged['target']['adapter_digest'],'runtime_image_digest':staged['cell']['image'],**change}
    def reply(request):
        calls.append(request.method)
        assert request.method=='GET'and request.url.port==18119 and request.url.path=='/healthz'
        assert request.headers['authorization']=='Bearer '+staged['token'].read_text()
        return httpx.Response(200,json=health)
    assert prep.live(profile,transport=httpx.MockTransport(reply))is(not change)
    assert calls==['GET']

def test_free_account_cannot_prepare_paid_ltx_and_alias_cannot_expand_scope(staged,monkeypatch):
    monkeypatch.setattr(prep,'enabled',lambda:True)
    with pytest.raises(HTTPException)as denied:prep.resolve(None,{'id':'workspace','plan':'free'},ltx.CAPABILITY_ID)
    assert denied.value.status_code==403
    assert prep.PreparationCreate(capability_id=ltx.CAPABILITY_ID).capability_id==ltx.CAPABILITY_ID
    with pytest.raises(ValueError):prep.PreparationCreate(capability_id='video-ltx25-text')

def test_additive044_keeps_the_ninth_exact_capability_device_pair():
    import re
    raw=(prep.ROOT/'services/api/migrations/044_model_preparations_ltx25.sql').read_text()
    statements=' '.join(line for line in raw.splitlines()if not line.startswith('--'))
    assert set(re.findall("'([^']+)'",statements))==set(prep.PROFILES)-prep.STORY_CAPABILITIES-{'image-flux-klein-edit'}
    assert 'physical_device=4'in statements and 'physical_device=0'in statements
    assert not re.search(r'\b(?:INSERT|DELETE|UPDATE|CREATE|TRUNCATE)\b',statements,re.I)
