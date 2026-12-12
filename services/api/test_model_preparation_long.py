"""No Docker/DB/model access; exact optional 64K eligibility and health bounds."""
from copy import deepcopy
import httpx,pytest
from . import model_preparation as prep
from services.workers import sglang64k_text as long,text_registry
from services.workers.test_sglang64k_text import qualified_fixture

@pytest.fixture
def authority(monkeypatch):
    settings={long.ENABLE_FLAG:'1'};cfg=qualified_fixture()
    monkeypatch.setattr(prep,'operator_settings',lambda:deepcopy(settings))
    monkeypatch.setenv(long.ENABLE_FLAG,'1')
    monkeypatch.setattr(text_registry,'configuration',lambda name:deepcopy(cfg)if name==long.RUNTIME_PROFILE else pytest.fail('No profile fallback'))
    monkeypatch.setattr(text_registry,'token',lambda name:'inert-long-token-'*4 if name==long.RUNTIME_PROFILE else pytest.fail('No secret fallback'))
    return settings,cfg

def test_optional_disabled_does_not_expand_original_inventory(monkeypatch):
    monkeypatch.setattr(prep,'operator_settings',lambda:{})
    assert prep.configured_profiles()=={'text-qwen35-9b','image-flux-klein-pair-edit'}

def test_optional_enable_requires_exact_existing_authority(authority):
    result=prep.runtime_profile(long.CAPABILITY_ID)
    assert prep.configured_profiles()==prep.BASE_PROFILES|{long.CAPABILITY_ID}
    assert result['controller_key']=='research64k-bf16'and result['physical_device']==0
    assert result['pins']['text_profile_sha256']==long.digest(authority[1]['public_text_profile'])
    assert result['pins']['runtime_image_digest']==long.PINS['image_digest']

@pytest.mark.parametrize('change',['operator-off','process-off','authority-absent','context-32k','schema','cache','short-token'])
def test_optional_ineligible_variants_stay_unavailable(authority,monkeypatch,change):
    settings,cfg=authority
    if change=='operator-off':settings[long.ENABLE_FLAG]='0'
    elif change=='process-off':monkeypatch.setenv(long.ENABLE_FLAG,'0')
    elif change=='authority-absent':cfg.pop('public_text_profile')
    elif change=='context-32k':cfg['context_window']=32768
    elif change=='schema':cfg['parser_settings']={'json':True}
    elif change=='cache':cfg['cache_mode']='shared'
    else:monkeypatch.setattr(text_registry,'token',lambda _: 'short')
    with pytest.raises(ValueError):prep.runtime_profile(long.CAPABILITY_ID)

@pytest.mark.parametrize('context,ready',[(65536,True),(32768,False),(None,False)])
def test_live_readiness_requires_independent_64k_tokenizer(authority,context,ready):
    accepted=prep.runtime_profile(long.CAPABILITY_ID);accepted['cell']={'inert':True};calls=[]
    def response(request):
        calls.append((request.method,request.url.path))
        if request.url.path=='/health':return httpx.Response(200,json={'ready':True})
        if request.url.path=='/v1/models':return httpx.Response(200,json={'data':[{'id':long.PINS['model_id']}]})
        assert request.url.path=='/tokenize'and request.method=='POST'
        return httpx.Response(200,json={'count':5,'max_model_len':context})
    assert prep.live(accepted,transport=httpx.MockTransport(response))is ready
    assert calls==[('GET','/health'),('GET','/v1/models'),('POST','/tokenize')]


def test_additive041_database_allowlist_matches_closed_api_profiles():
    import re
    path=prep.ROOT/'services/api/migrations/041_model_preparations_public64k.sql'
    raw=path.read_text()
    # This historical migration predates the separately opted-in media/WAN
    # extensions. Later migrations own their additive, current allowlists.
    assert set(re.findall("'([^']+)'",raw))==prep.BASE_PROFILES|{long.CAPABILITY_ID}
    statements=' '.join(line for line in raw.splitlines()if not line.startswith('--'))
    assert statements.count('ALTER TABLE model_preparations')==1
    assert statements.count('DROP CONSTRAINT model_preparations_capability_id_check')==1
    assert statements.count('ADD CONSTRAINT model_preparations_capability_id_check')==1
    assert statements.count(';')==1
    for forbidden in ('INSERT','UPDATE','DELETE','CREATE TABLE','physical_device','activation_token'):
        assert forbidden not in statements
