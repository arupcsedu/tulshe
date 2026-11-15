"""Offline independent real-adapter transport accounting; no engine is contacted."""
import asyncio,json
from dataclasses import asdict
import httpx
import pytest
from infra.gpu import text_load as load
from services.workers.text_adapter import RuntimeConfig
from services.workers.vllm import VLLMAdapter


def config(**changes):
    return RuntimeConfig(**{'engine':'vllm','base_url':'http://runtime.test','model_id':'independent-fixture','release_id':'fixture-v1','checkpoint_digest':'1'*64,'tokenizer_digest':'2'*64,'template_digest':'3'*64,'image_digest':'sha256:'+'4'*64,'upstream_revision':'5'*40,'max_input_tokens':128,'max_output_tokens':16,'context_window':160,'concurrency':2,**changes})

def matrix(count=1):return {'version':1,'public_synthetic':True,'rows':[{'id':'independent_'+str(i),'fixture':'arithmetic-v1','input_tokens':16,'output_tokens':8,'repetitions':1,'observation':'resident_state_unknown'} for i in range(count)]}

def event(value):return ('data: '+json.dumps(value)+'\n\n').encode()

async def drive(modes,*,plan=None,cancel=None,prepared_error=False):
    cfg=config();plan=plan or load.Plan(concurrency=2,max_seconds=1,request_timeout_seconds=.2)
    raw=matrix(len(modes))
    if cancel is not None:raw['rows'][0]['cancel_after_seconds']=cancel
    jobs=load.matrix_rows(raw,cfg,plan);requests=[];streams=[]
    class Body(httpx.AsyncByteStream):
        def __init__(self,mode):self.mode=mode;self.closed=False
        async def __aiter__(self):
            if self.mode=='timeout':await asyncio.sleep(.5)
            yield event({'choices':[{'index':0,'delta':{'content':'12'},'finish_reason':None}]})
            if self.mode=='stall':await asyncio.sleep(.5)
            if self.mode=='partial':return
            await asyncio.sleep(.01)
            yield event({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})
            yield event({'choices':[],'usage':{'prompt_tokens':16,'completion_tokens':2,'total_tokens':18}})
            yield b'data: [DONE]\n\n'
        async def aclose(self):self.closed=True
    async def respond(request):
        requests.append(request);number=int(request.headers['X-Request-ID'].rsplit('_',1)[1]);mode=modes[number]
        if mode=='pressure':return httpx.Response(429)
        if mode=='disconnect':raise httpx.ConnectError('Synthetic transport failure',request=request)
        body=Body(mode);streams.append(body);return httpx.Response(200,stream=body,headers={'content-type':'text/event-stream'})
    prepared={('arithmetic-v1',16):{'prompt':'Independent marker never stored in report.','ids':list(range(16)),'prompt_sha256':'a'*64,'token_ids_sha256':'b'*64}}
    if prepared_error:prepared[('arithmetic-v1',16)]={'error_code':'TOKENIZER_TARGET_UNREACHABLE'}
    async with httpx.AsyncClient(base_url=cfg.base_url,transport=httpx.MockTransport(respond)) as client:
        adapter=VLLMAdapter(cfg,lambda messages:list(range(16)),service_token='synthetic-private-fixture-token',http_client=client)
        report=await load.run_load(cfg,plan,jobs,prepared,adapter)
        assert adapter.active_requests==0
        assert client.event_hooks['request']==[] and client.event_hooks['response']==[]
    return report,requests,streams


def test_every_attempt_and_failure_stays_in_denominator_without_retries_or_raw_content():
    report,requests,streams=asyncio.run(drive(['ok','partial','pressure','disconnect']))
    counts=report['denominators'];assert counts['planned']==4 and counts['transport_attempts']==4 and len(requests)==4
    assert counts['outcomes']=={'success':1,'partial':1,'cancelled':0,'failed':1,'backpressure':1,'timeout':0,'not_started':0}
    assert sum(counts['outcomes'].values())==4 and counts['admitted_streams']==2
    assert report['actual_usage_totals']['output_tokens']==2 and report['records'][0]['output_token_cap']==8
    assert report['actual_usage_totals']['unknown_dispatched_requests']==3
    assert report['retries']==0 and report['production_eligible'] is False
    assert report['slo_qualified'] is report['quality_qualified'] is report['cold_start_established'] is False
    assert 'Independent marker' not in json.dumps(report)
    assert all(stream.closed for stream in streams)

@pytest.mark.parametrize('mode,cancel,expected',[('timeout',None,'timeout'),('stall',.005,'partial')])
def test_timeout_or_partial_cancel_closes_transport_and_never_invents_authoritative_usage(mode,cancel,expected):
    plan=load.Plan(max_seconds=.2,request_timeout_seconds=.03)
    report,requests,streams=asyncio.run(drive([mode],plan=plan,cancel=cancel))
    assert report['denominators']['outcomes'][expected]==1 and len(requests)==1
    assert report['actual_usage_totals']['authoritative_requests']==0 and report['actual_usage_totals']['unknown_dispatched_requests']==1
    assert all(stream.closed for stream in streams)


def test_preparation_failure_and_future_arrivals_are_not_dropped_or_dispatched():
    report,requests,_=asyncio.run(drive(['ok','ok'],prepared_error=True))
    assert requests==[] and report['denominators']['offered']==0 and report['denominators']['outcomes']['failed']==2
    report,requests,_=asyncio.run(drive(['ok','ok','ok'],plan=load.Plan(arrival_mode='burst',burst_size=1,burst_interval_seconds=1,max_seconds=.2,request_timeout_seconds=.1)))
    assert len(requests)==1 and report['denominators']['outcomes']['not_started']==2 and len(report['records'])==3


def test_concurrency_allocation_and_usage_are_separate_from_cap_and_kernel_time():
    report,requests,_=asyncio.run(drive(['ok']*6,plan=load.Plan(concurrency=2,gpu_count=2,max_seconds=1,request_timeout_seconds=.2)))
    assert report['maximum_observed_inflight']==report['effective_inflight_limit']==2
    assert report['gpu_cost']['declared_allocation_observation_window_gpu_seconds']==pytest.approx(report['generation_window_seconds']*2)
    assert report['gpu_cost']['kernel_gpu_seconds'] is None and report['gpu_cost']['request_proxies_nonadditive_due_to_overlap']
    assert report['actual_usage_totals']['output_tokens']==12 and sum(row['output_token_cap'] for row in report['records'])==48
    assert 'declared' in report['runtime_pin_scope'].lower()


def test_exact_token_target_search_uses_callback_overhead_and_unreachable_target_never_guesses():
    async def run():
        cfg=config();jobs=load.matrix_rows(matrix(2),cfg,load.Plan());calls=[]
        async def tokenizer(messages):calls.append(messages);return list(range(7+messages[0]['content'].count(' amber')))
        prepared,metadata=await load.prepare(jobs,cfg,tokenizer)
        assert len(prepared[('arithmetic-v1',16)]['ids'])==16 and len(calls)==2
        assert metadata['tokenizer_calls']==2
        async def impossible(messages):return list(range(1000))
        failed,metadata=await load.prepare(jobs,cfg,impossible)
        assert 'error_code' in failed[('arithmetic-v1',16)] and metadata['tokenizer_calls']<=12
    asyncio.run(run())


def test_plan_only_never_reads_key_or_calls_runtime_and_existing_output_is_preserved(tmp_path,monkeypatch):
    runtime=tmp_path/'runtime.json';runtime.write_text(json.dumps(asdict(config(base_url="http://127.0.0.1:18000"))))
    fixtures=tmp_path/'matrix.json';fixtures.write_text(json.dumps(matrix()))
    def forbidden(*args,**kwargs):raise AssertionError('Plan-only command crossed explicit execution boundary')
    monkeypatch.setattr(load,'_secret',forbidden);monkeypatch.setattr(load,'live',forbidden)
    args=['--runtime-file',str(runtime),'--matrix',str(fixtures),'--token-file',str(tmp_path/'absent-private-key')]
    result=load.main(args);assert result['execution']=='plan_only' and result['generation_requests']==0
    output=tmp_path/'existing.json';output.write_text('Retained old intent')
    with pytest.raises(FileExistsError):load.main([*args,'--run','--output',str(output)])
    assert output.read_text()=='Retained old intent'


def test_arrivals_and_small_or_censored_samples_do_not_claim_statistical_gate():
    assert load.arrival_offsets(4,load.Plan(arrival_mode='rate',offered_rps=2))==[0,.5,1,1.5]
    assert load.arrival_offsets(5,load.Plan(arrival_mode='burst',burst_size=2,burst_interval_seconds=3))==[0,0,3,3,6]
    assert load.quantiles([1,2,3])['p95_ci95']['upper'] is None
    assert load.quantiles(list(range(100)),censored=1)['p95_ci95']['upper'] is None
    assert load.wilson(1,1)['lower']<.99
