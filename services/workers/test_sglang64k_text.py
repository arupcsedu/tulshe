"""CPU-only synthetic authority/transports. Never runtime qualification."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import httpx
import pytest
from . import sglang64k_text as long,sglang_text as standard,text_preflight,text_client,text_registry
from .text_adapter import RuntimeConfig,TextAdapter,TextAdapterError


def qualified_fixture():
    cfg={**long.PINS,'base_url':'http://127.0.0.1:18003','tokenizer_base_url':'http://127.0.0.1:18004',
        'max_input_tokens':63486,'max_output_tokens':2048,'context_window':65536,'reserved_context_tokens':2,
        'concurrency':1,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False},
        'idle_timeout_seconds':120,'parser_settings':{},'production_eligible':False}
    cfg['public_text_profile']={'version':1,'enabled':True,'qualified':True,'route':long.ROUTE,
        'capability_id':long.CAPABILITY_ID,'precision':'bfloat16','pins':deepcopy(long.PINS),
        'runtime_settings_sha256':long.digest(long.runtime_settings(cfg)),'limits':deepcopy(long.LIMITS),
        'tokenizer_policy_sha256':long.TOKENIZER_POLICY_SHA256,'tokenizer_evidence_sha256':'e'*64,'evidence_sha256':'f'*64}
    return cfg


def envelope(cfg):
    return {'id':long.CAPABILITY_ID,'capability_id':long.CAPABILITY_ID,'mode':'text','route':long.ROUTE,
        'environment_profile':long.ENVIRONMENT,**long.MODEL_PIN,'limits':deepcopy(long.LIMITS),
        'text_profile_sha256':long.digest(cfg['public_text_profile']),'parameters':{'max_output_tokens':2048}}


def install(monkeypatch,cfg):
    monkeypatch.setenv(long.ENABLE_FLAG,'1')
    def configuration(profile='interactive'):
        assert profile==long.RUNTIME_PROFILE,'No standard or interactive fallback allowed'
        return deepcopy(cfg)
    monkeypatch.setattr(text_registry,'configuration',configuration)
    monkeypatch.setattr(text_registry,'token',lambda profile: 'synthetic64k-secret-'*4 if profile==long.RUNTIME_PROFILE else pytest.fail('Wrong secret slot'))


def test_disabled_flag_never_loads_another_profile(monkeypatch):
    monkeypatch.delenv(long.ENABLE_FLAG,raising=False)
    monkeypatch.setattr(text_registry,'configuration',lambda *_:pytest.fail('Disabled profile read a config'))
    with pytest.raises(TextAdapterError):long.configuration()


@pytest.mark.parametrize('change',[{'context_window':32768},{'reserved_context_tokens':0},{'max_input_tokens':63487},
    {'max_output_tokens':2049},{'concurrency':2},{'cache_mode':'shared'},{'idle_timeout_seconds':30}])
def test_exact_independent_runtime_shape_is_required(monkeypatch,change):
    cfg=qualified_fixture();cfg.update(change);install(monkeypatch,cfg)
    with pytest.raises(TextAdapterError):long.configuration()


@pytest.mark.parametrize('field,value',[('precision','fp8'),('route',standard.ROUTE),('capability_id',standard.CAPABILITY_ID),('enabled',1),('qualified',1)])
def test_standard_fp8_or_boolean_like_authority_cannot_promote(monkeypatch,field,value):
    cfg=qualified_fixture();cfg['public_text_profile'][field]=value;install(monkeypatch,cfg)
    with pytest.raises(TextAdapterError):long.configuration()


@pytest.mark.parametrize('count,expected',[(63486,63486),(63487,None)])
def test_full_template_boundary_reserves_two_scheduler_tokens(monkeypatch,count,expected):
    cfg=qualified_fixture();install(monkeypatch,cfg);cap=envelope(cfg);calls=[]
    def transport(request):
        calls.append(request.url.path);body=__import__('json').loads(request.content)
        assert body=={'model':cfg['model_id'],'messages':[{'role':'user','content':'controlled input'}],
            'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':{'enable_thinking':False}}
        return httpx.Response(200,json={'tokens':list(range(count)),'count':count,'max_model_len':65536})
    kwargs={'_transport':httpx.MockTransport(transport)}
    if expected is None:
        with pytest.raises(TextAdapterError,match='admitted context'):text_preflight.input_tokens('controlled input',cap,{'max_output_tokens':2048},**kwargs)
    else:
        assert text_preflight.input_tokens('controlled input',cap,{'max_output_tokens':2048},**kwargs)==expected
        assert expected+2048+cfg['reserved_context_tokens']==65536
    assert calls==['/tokenize'] # No generation or journal is created by preflight.


def test_wrong_tokenizer_context_cannot_admit(monkeypatch):
    cfg=qualified_fixture();install(monkeypatch,cfg)
    with pytest.raises(TextAdapterError,match='context differs'):
        text_preflight.input_tokens('short',envelope(cfg),{'max_output_tokens':32},
            _transport=httpx.MockTransport(lambda _:httpx.Response(200,json={'tokens':[1],'count':1,'max_model_len':32768})))


def test_numeric_false_does_not_authorize_a_different_template(monkeypatch):
    cfg=qualified_fixture();cfg['chat_template_kwargs']={'enable_thinking':0}
    cfg['public_text_profile']['runtime_settings_sha256']=long.digest(long.runtime_settings(cfg))
    install(monkeypatch,cfg)
    with pytest.raises(TextAdapterError):long.configuration()


def test_standard_and_long_output_limits_are_independent():
    assert text_client._public_text_limits({'input_tokens':63486,'output_tokens':2048},long.RUNTIME_PROFILE)=={'input_tokens':63486,'output_tokens':2048}
    with pytest.raises(TextAdapterError):text_client._public_text_limits({'input_tokens':8000,'output_tokens':2001})
    assert text_client._public_text_limits({'input_tokens':8000,'output_tokens':2000})['output_tokens']==2000


def test_read_timeout_default_is_unchanged_and_new_value_bounded():
    cfg=qualified_fixture();runtime=RuntimeConfig(**{k:v for k,v in cfg.items()if k in RuntimeConfig.__dataclass_fields__})
    kwargs={'http_client':SimpleNamespace()}
    assert TextAdapter(runtime,lambda _:[],service_token='test',**kwargs).stream_read_timeout_seconds==60
    assert TextAdapter(runtime,lambda _:[],service_token='test',stream_read_timeout_seconds=120,**kwargs).stream_read_timeout_seconds==120
    for value in(True,0,181,float('nan')):
        with pytest.raises(TextAdapterError):TextAdapter(runtime,lambda _:[],service_token='test',stream_read_timeout_seconds=value,**kwargs)


def test_reservation_is_pure_after_withdrawal_and_physical_lock_is_shared(monkeypatch):
    from services.api import capacity
    from .gpu_policy import physical_device
    cfg=qualified_fixture();q=envelope(cfg);monkeypatch.setenv(long.ENABLE_FLAG,'0')
    monkeypatch.setattr(long,'assert_current',lambda *_:pytest.fail('Accounting must not load live authority'))
    req=capacity.requirements(q)
    assert req['pool_id']=='gpu-research64k'and req['task_queue']=='research'
    assert req['context_tokens']==65536 and req['estimated_gpu_millis']==600000
    assert physical_device(q)==physical_device(q,'legacy-four-a100')==0
    now=datetime.now(timezone.utc)
    class Conn:
        def execute(self,sql,*_):
            result=None
            if 'FROM resource_pools'in sql:result={'max_running_jobs':1,'max_running_tokens':65536}
            elif 'clock_timestamp() n'in sql:result={'n':now}
            return SimpleNamespace(fetchone=lambda:result)
    monkeypatch.setattr(capacity,'lock',lambda _:None)
    monkeypatch.setattr(capacity,'device_unavailable',lambda _:False)
    for requested,other in[(q,{'route':'native-vllm-text'}),({'route':'native-vllm-text','mode':'text','capability_id':'ordinary','limits':{'max_input_tokens':8000,'max_output_tokens':2000}},q)]:
        monkeypatch.setattr(capacity,'live_reservations',lambda _,other=other:[{'id':'other','workspace_id':'other-workspace','payload':other,'pool_id':'other-logical-pool','done':False,'lease_until':now+timedelta(seconds=60)}])
        assert capacity.claimable(Conn(),{'id':'new','workspace_id':'workspace','payload':requested},{})is False


def test_long_origin_is_once_600s_and_ordinary_origin_stays_180(monkeypatch,tmp_path):
    from .test_sglang_text import qualified_fixture as standard_fixture
    cfg=qualified_fixture();std=standard_fixture();times=[];observed=[]
    monkeypatch.setenv(long.ENABLE_FLAG,'1');monkeypatch.setenv(standard.ENABLE_FLAG,'1')
    monkeypatch.setattr(text_registry,'configuration',lambda profile:deepcopy(cfg if profile==long.RUNTIME_PROFILE else std))
    monkeypatch.setattr(text_registry,'token',lambda _:'synthetic-private-token-'*3)
    base=datetime(2026,1,1,tzinfo=timezone.utc)
    class Clock:
        @staticmethod
        def now(_):
            value=base+timedelta(seconds=len(times));times.append(value);return value
    monkeypatch.setattr(text_client,'datetime',Clock)
    class Adapter:
        def __init__(self,runtime,*_args,**kwargs):observed.append({'read_timeout':kwargs.get('stream_read_timeout_seconds',60)})
        async def stream(self,envelope,**_):
            observed[-1]['deadline']=envelope['deadline']
            yield {'type':'token','data':{'text':'Synthetic bounded output'}}
            yield {'type':'usage','data':{'input_tokens':19,'output_tokens':4,'cached_tokens':0,'authoritative':True}}
            yield {'type':'terminal','data':{'state':'completed','finish_reason':'stop',
                'time_to_first_token_seconds':0.01,'completion_seconds':0.02}}
        async def close(self):pass
    monkeypatch.setattr(text_client,'TextAdapter',Adapter)
    for index,(profile,current)in enumerate(((long.RUNTIME_PROFILE,cfg),('research',std))):
        times.clear();monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(tmp_path/('journal'+str(index)+'.sqlite')))
        text_client.generate_text('Synthetic input',{'max_output_tokens':32},job_id='job'+str(index),workspace_id='workspace',
            runtime_profile=profile,text_profile_sha256=long.digest(current['public_text_profile']),
            limits={'input_tokens':63486 if index==0 else 8000,'output_tokens':32})
        deadline=datetime.fromisoformat(observed[-1]['deadline'])
        origin=times[0] if index==0 else times[-1]
        assert(deadline-origin).total_seconds()==(600 if index==0 else 180)
        assert observed[-1]['read_timeout']==(120 if index==0 else 60)
