"""Private cold story authority and authenticated GET-only exact health."""
from copy import deepcopy
import json
import httpx,pytest
from . import model_preparation as prep
from services.workers.media.native import story_video_spec as spec


@pytest.fixture(params=['video-ltx25','video-wan22'])
def staged(request,tmp_path,monkeypatch):
    ident=request.param;p=spec.profile(ident)
    monkeypatch.setattr(prep,'ROOT',tmp_path);monkeypatch.setattr(spec,'source_digest',lambda:'a'*64)
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    runtime=tmp_path/'.data/story-video/runtime.json';folder=tmp_path/'.data/story-video'/p['engine'];token=folder/'service.token'
    cell={'assigned_device':4,'id':'c'*64,'image':'sha256:'+'b'*64,'fingerprint':'d'*64}
    state={'cfg':spec.runtime_target(ident,cell['image'],str(token),enabled=True),'launch':spec.launch_profile(ident),'cell':cell}
    settings={p['flag']:'1',spec.RUNTIME_KEY:str(runtime)}
    for key,value in settings.items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(prep,'operator_settings',lambda:deepcopy(settings))
    def put(path,value):
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        path.write_text(value if isinstance(value,str)else json.dumps(value));path.chmod(0o600)
    def publish():
        put(token,'synthetic-story-private-identity-'+'x'*48)
        put(runtime,{'schema_version':'1.0.0','targets':{p['target']:state['cfg']}})
        put(folder/'profile.json',state['launch'])
        put(tmp_path/'.data/two-a100/applied.json',{'profile':'two-a100','cells':{p['controller_key']:state['cell']}})
    publish()
    return {'id':ident,'profile':p,'state':state,'settings':settings,'publish':publish}


def test_exact_cold_profile_requires_canonical_source_image_token_and_gpu4(staged):
    value=prep.runtime_profile(staged['id'])
    assert value['profile_id']==staged['profile']['profile_id']and value['controller_key']==staged['profile']['controller_key']
    assert value['route']=='native-story-video'and value['physical_device']==4
    assert value['pins']['conditioning_adapter_digest']==value['pins']['adapter_digest']=='a'*64
    assert prep.configured_profiles()==prep.BASE_PROFILES|{staged['id']}


@pytest.mark.parametrize('scope,key,value',[
    ('cfg','base_url','http://127.0.0.1:18119'),('cfg','physical_device',0),('cfg','resource_pool_id','gpu-image'),
    ('cfg','max_execution_seconds',3000),('cfg','adapter_digest','e'*64),('cfg','target','unregistered'),
    ('cfg','unapproved_extra',True),('launch','license_approved',False),('launch','execution_approved',False),
    ('launch','python_path','/tmp/python'),('launch','component_files',{}),('launch','extra',True),
    ('cell','assigned_device',0),('cell','image','sha256:'+'f'*64),
])
def test_changed_cold_authority_fails_closed(staged,scope,key,value):
    staged['state'][scope][key]=value;staged['publish']()
    with pytest.raises((ValueError,OSError)):prep.runtime_profile(staged['id'])


def test_process_and_operator_flags_must_match(staged,monkeypatch):
    monkeypatch.setenv(staged['profile']['flag'],'0')
    with pytest.raises(ValueError):prep.runtime_profile(staged['id'])


def test_fresh_readiness_is_authenticated_get_and_accepts_only_exact_health(staged):
    value=prep.runtime_profile(staged['id']);health=spec.health_fields(staged['id'],staged['state']['cell']['image']);calls=[]
    def request(req):
        calls.append(req.method);assert req.method=='GET'and req.url.path=='/healthz'
        assert req.headers['authorization'].startswith('Bearer synthetic-story-private-identity-')
        return httpx.Response(200,json=health)
    value['cell']={k:staged['state']['cell'][k]for k in('id','image','fingerprint')}
    assert prep.live(value,transport=httpx.MockTransport(request))is True
    health['max_duration_seconds']=5
    assert prep.live(value,transport=httpx.MockTransport(request))is False
    assert calls==['GET','GET']
