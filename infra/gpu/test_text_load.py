"""Offline scheduler, actual shared-adapter/MockTransport and receipt tests."""
import asyncio,copy,io,json,os,tempfile,threading,time,unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch
import httpx
from services.workers.test_text_adapter import config
from services.workers.vllm import VLLMAdapter
from services.workers.sglang import SGLangAdapter
from infra.gpu import text_load as load

def matrix(count=1,*,cancel=None):
 return {'version':1,'public_synthetic':True,'rows':[{'id':'public_'+str(index),'fixture':'arithmetic-v1','input_tokens':16,'output_tokens':16,'repetitions':1,'observation':'resident_state_unknown',**({'cancel_after_seconds':cancel} if cancel is not None else {})} for index in range(count)]}
def response(text='12',*,complete=True):
 value='data: '+json.dumps({'choices':[{'delta':{'content':text},'finish_reason':None}]})+'\n\n'
 if complete:value+='data: '+json.dumps({'choices':[{'delta':{},'finish_reason':'stop'}]})+'\n\ndata: '+json.dumps({'choices':[],'usage':{'prompt_tokens':16,'completion_tokens':1,'total_tokens':17}})+'\n\ndata: [DONE]\n\n'
 return value
class FakeClock:
 def __init__(self):self.value=100.;self.base=time.time();self.sleeps=[]
 def now(self):return self.value
 def wall(self):return self.base+self.value-100
 async def sleep(self,seconds):self.sleeps.append(seconds);self.value+=max(0,seconds);await asyncio.sleep(0)

class FakeObservation:
 def __init__(self,ident,*,kernel=None,fail_enter=False,fail_exit=False,clock=None):
  self.ident=ident;self.kernel=kernel;self.fail_enter=fail_enter;self.fail_exit=fail_exit;self.clock=clock;self.entered=False;self.closed=False;self.outcome=None;self.result=None
 def __enter__(self):
  if self.fail_enter:raise load.AttributionError('PROCESS_IDENTITY_CHANGED')
  self.entered=True
  if self.clock:self.clock.value+=100
  return self
 def __exit__(self,*args):
  self.closed=True
  if self.fail_exit:raise RuntimeError('synthetic observer finalization failure')
  self.result={'attempt_id':self.ident,'kernel_gpu_seconds':self.kernel,'outcome':self.outcome,'sample_count':1,'sample_scope':'synthetic host process window'}

class LoadTests(unittest.IsolatedAsyncioTestCase):
 async def run_case(self,engine='vllm',*,count=1,plan=None,modes=None,cancel=None,cfg_concurrency=1,clock=None,prepared_error=False,observation_factory=None):
  cfg=config(engine,concurrency=cfg_concurrency);plan=plan or load.Plan(max_seconds=2,request_timeout_seconds=.5);jobs=load.matrix_rows(matrix(count,cancel=cancel),cfg,plan);self.calls=[]
  prepared={('arithmetic-v1',16):{'prompt':'Original public synthetic fixture','ids':list(range(16)),'prompt_sha256':'a'*64,'token_ids_sha256':'b'*64}} if not prepared_error else {('arithmetic-v1',16):{'error_code':'TOKENIZER_TARGET_UNREACHABLE'}}
  class Delayed(httpx.AsyncByteStream):
   def __init__(self,partial):self.partial=partial
   async def __aiter__(self):
    if self.partial:yield response(complete=False).encode()
    await asyncio.sleep(1)
   async def aclose(self):pass
  async def handle(request):
   self.calls.append(request);index=int(request.headers['X-Request-ID'].rsplit('_',1)[1]);mode=(modes or ['success']*count)[index]
   if mode=='backpressure':return httpx.Response(429)
   if mode=='timeout':raise httpx.ReadTimeout('synthetic transport timeout',request=request)
   if mode=='failure':return httpx.Response(200,text='data: malformed\n\n',headers={'content-type':'text/event-stream'})
   if mode in {'waiting','partial_waiting'}:return httpx.Response(200,stream=Delayed(mode=='partial_waiting'),headers={'content-type':'text/event-stream'})
   await asyncio.sleep(.002)
   if clock:clock.value+=.1
   return httpx.Response(200,text=response(complete=mode!='partial'),headers={'content-type':'text/event-stream'})
  http=httpx.AsyncClient(base_url=cfg.base_url,transport=httpx.MockTransport(handle),follow_redirects=False);adapter=(VLLMAdapter if engine=='vllm' else SGLangAdapter)(cfg,lambda messages:list(range(16)),service_token='synthetic-auth-token',http_client=http,clock=clock.wall if clock else time.time)
  try:return await load.run_load(cfg,plan,jobs,prepared,adapter,clock=clock,observation_factory=observation_factory)
  finally:await http.aclose()
 async def test_both_engines_meter_actual_early_stop_and_keep_no_raw_text(self):
  for engine in ['vllm','sglang']:
   report=await self.run_case(engine,count=2);self.assertEqual(report['denominators']['outcomes']['success'],2);self.assertEqual(report['actual_usage_totals']['output_tokens'],2);self.assertEqual(report['actual_usage_totals']['input_tokens'],32);self.assertEqual(len(self.calls),2);self.assertEqual(report['goodput']['successful_requests_within_declared_slo'],2);self.assertFalse(report['slo_qualified']);self.assertFalse(report['cold_start_established']);self.assertIsNone(report['gpu_cost']['kernel_gpu_seconds']);self.assertIsNone(report['gpu_cost']['reserved_hardware_cost_estimate_usd']);self.assertNotIn('Original public synthetic fixture',json.dumps(report))
 async def test_failure_denominators_are_exclusive_and_no_attempt_is_retried(self):
  modes=['success','partial','backpressure','timeout','failure'];report=await self.run_case(count=5,modes=modes)
  self.assertEqual(report['denominators']['outcomes'],{'success':1,'partial':1,'cancelled':0,'failed':1,'backpressure':1,'timeout':1,'not_started':0});self.assertEqual(sum(report['denominators']['outcomes'].values()),5);self.assertEqual(report['denominators']['transport_attempts'],5);self.assertEqual(report['denominators']['admitted_streams'],3);self.assertEqual(len(self.calls),5);self.assertTrue(all(row['transport_attempts']==1 for row in report['records']));self.assertIsNone(report['denominators']['end_to_end_seconds']['p95_ci95']['upper'])
 async def test_cancel_and_partial_timeout_keep_unknown_usage(self):
  cancelled=await self.run_case(modes=['waiting'],cancel=.005);self.assertEqual(cancelled['denominators']['outcomes']['cancelled'],1)
  partial=await self.run_case(modes=['partial_waiting'],cancel=.005);self.assertEqual(partial['denominators']['outcomes']['partial'],1);self.assertEqual(partial['records'][0]['terminal_cause'],'cancelled');self.assertIsNone(partial['records'][0]['usage'])
  timed=await self.run_case(modes=['partial_waiting'],plan=load.Plan(max_seconds=1,request_timeout_seconds=.02));self.assertEqual(timed['records'][0]['terminal_cause'],'timeout');self.assertEqual(timed['records'][0]['outcome'],'partial');self.assertEqual(timed['actual_usage_totals']['unknown_dispatched_requests'],1)
 async def test_profile_limits_queue_inflight_and_nonadditive_gpu_proxies(self):
  report=await self.run_case(count=3,plan=load.Plan(concurrency=3,max_seconds=2,request_timeout_seconds=.5),cfg_concurrency=1)
  self.assertEqual(report['effective_inflight_limit'],1);self.assertEqual(report['maximum_observed_inflight'],1);self.assertGreater(report['records'][1]['queue_seconds'],0)
  parallel=await self.run_case(count=3,plan=load.Plan(concurrency=3,max_seconds=2,request_timeout_seconds=.5),cfg_concurrency=3)
  self.assertEqual(parallel['maximum_observed_inflight'],3);self.assertLess(parallel['gpu_cost']['declared_allocation_observation_window_gpu_seconds'],sum(row['client_window_gpu_seconds_proxy'] for row in parallel['records']));self.assertTrue(parallel['gpu_cost']['request_proxies_nonadditive_due_to_overlap'])
 async def test_fakeclock_rate_schedule_and_deadline_keep_every_planned_row(self):
  clock=FakeClock();report=await self.run_case(count=3,plan=load.Plan(arrival_mode='rate',offered_rps=4,max_seconds=3,request_timeout_seconds=1),clock=clock)
  self.assertEqual([row['scheduled_seconds'] for row in report['records']],[0,.25,.5]);self.assertTrue(any(value>0 for value in clock.sleeps));self.assertEqual(report['denominators']['planned'],3)
  deadline=await self.run_case(count=3,plan=load.Plan(arrival_mode='burst',burst_size=1,burst_interval_seconds=1,max_seconds=.1,request_timeout_seconds=.05));self.assertEqual(deadline['denominators']['outcomes']['not_started'],2);self.assertEqual(len(deadline['records']),3)
 async def test_failed_exact_target_preparation_never_dispatches(self):
  report=await self.run_case(count=2,prepared_error=True);self.assertFalse(self.calls);self.assertEqual(report['denominators']['outcomes']['failed'],2);self.assertEqual(report['denominators']['offered'],0)
 async def test_exact_token_search_reuse_and_unreachable_are_bounded(self):
  cfg=config();jobs=load.matrix_rows(matrix(2),cfg,load.Plan());calls=[];clock=FakeClock()
  async def tokenize(messages):calls.append(messages);return list(range(5+messages[0]['content'].count(' amber')))
  prepared,metadata=await load.prepare(jobs,cfg,tokenize,clock=clock);self.assertEqual(len(prepared[('arithmetic-v1',16)]['ids']),16);self.assertEqual(len(calls),2);self.assertEqual(metadata['tokenizer_calls'],2)
  async def impossible(messages):return list(range(1000))
  prepared,metadata=await load.prepare(jobs,cfg,impossible,clock=clock);self.assertIn('error_code',prepared[('arithmetic-v1',16)]);self.assertLessEqual(metadata['tokenizer_calls'],12)

 async def test_optional_observer_runs_once_per_actual_attempt_without_remote_kernel_claim(self):
  observations=[]
  def factory(ident,cfg):
   item=FakeObservation(ident);observations.append(item);return item
  report=await self.run_case(count=2,modes=['success','failure'],observation_factory=factory)
  self.assertEqual(len(observations),2);self.assertTrue(all(item.entered and item.closed for item in observations));self.assertEqual([item.outcome for item in observations],['success','failed'])
  self.assertEqual(report['telemetry']['observed_requests'],2);self.assertEqual(report['telemetry']['observer_errors'],0);self.assertIsNone(report['telemetry']['kernel_gpu_seconds']);self.assertIsNone(report['gpu_cost']['kernel_gpu_seconds'])
  self.assertTrue(all('gpu_observer_setup_seconds' in row and 'gpu_observer_finalize_seconds' in row for row in report['records']));self.assertEqual(report['denominators']['transport_attempts'],2)
 async def test_failed_preparation_never_starts_hardware_observation(self):
  def unexpected(*args):raise AssertionError('no hardware observation before valid preparation')
  report=await self.run_case(prepared_error=True,observation_factory=unexpected)
  self.assertFalse(self.calls);self.assertEqual(report['telemetry']['observed_requests'],0)
 async def test_observer_identity_failure_blocks_dispatch_without_retry(self):
  report=await self.run_case(observation_factory=lambda ident,cfg:FakeObservation(ident,fail_enter=True))
  self.assertFalse(self.calls);self.assertEqual(report['denominators']['outcomes']['failed'],1);self.assertEqual(report['records'][0]['gpu_observation_error'],'PROCESS_IDENTITY_CHANGED');self.assertEqual(report['records'][0]['transport_attempts'],0)
 async def test_observer_cannot_publish_fabricated_remote_kernel_time(self):
  report=await self.run_case(observation_factory=lambda ident,cfg:FakeObservation(ident,kernel=123))
  self.assertEqual(report['denominators']['outcomes']['success'],1);self.assertEqual(report['records'][0]['gpu_observation_error'],'GPU_OBSERVER_SCOPE');self.assertNotIn('gpu_observation',report['records'][0]);self.assertIsNone(report['gpu_cost']['kernel_gpu_seconds'])
 async def test_observer_cleanup_error_keeps_original_attempt_result_and_exclusive_denominator(self):
  report=await self.run_case(modes=['failure'],observation_factory=lambda ident,cfg:FakeObservation(ident,fail_exit=True))
  self.assertEqual(report['denominators']['outcomes']['failed'],1);self.assertEqual(report['denominators']['transport_attempts'],1);self.assertIn('gpu_observation_error',report['records'][0]);self.assertNotEqual(report['records'][0]['error_code'],'RuntimeError')
 async def test_observer_setup_cannot_start_generation_after_request_deadline(self):
  clock=FakeClock();items=[]
  def factory(ident,cfg):
   item=FakeObservation(ident,clock=clock);items.append(item);return item
  report=await self.run_case(clock=clock,observation_factory=factory)
  self.assertFalse(self.calls);self.assertEqual(report['denominators']['outcomes']['timeout'],1);self.assertTrue(items[0].closed);self.assertGreaterEqual(report['records'][0]['gpu_observer_setup_seconds'],100)
 async def test_external_cancellation_during_observer_entry_awaits_ownership_and_closes_it(self):
  entered=threading.Event();release=threading.Event();items=[]
  class BlockingEntry(FakeObservation):
   def __enter__(self):
    entered.set();release.wait(3);return super().__enter__()
  def factory(ident,cfg):
   item=BlockingEntry(ident);items.append(item);return item
  task=asyncio.create_task(self.run_case(observation_factory=factory))
  try:
   self.assertTrue(await asyncio.to_thread(entered.wait,1));task.cancel();await asyncio.sleep(.01)
   self.assertFalse(task.done());release.set()
   with self.assertRaises(asyncio.CancelledError):await task
   self.assertTrue(items[0].entered and items[0].closed);self.assertEqual(items[0].outcome,'cancelled');self.assertFalse(self.calls)
  finally:
   release.set()
   if not task.done():
    task.cancel();await asyncio.gather(task,return_exceptions=True)
 async def test_repeated_external_cancellation_during_observer_exit_still_finishes_cleanup(self):
  closing=threading.Event();release=threading.Event();items=[]
  class BlockingExit(FakeObservation):
   def __exit__(self,*args):
    closing.set();release.wait(3);return super().__exit__(*args)
  def factory(ident,cfg):
   item=BlockingExit(ident);items.append(item);return item
  task=asyncio.create_task(self.run_case(observation_factory=factory))
  try:
   self.assertTrue(await asyncio.to_thread(closing.wait,1));task.cancel();await asyncio.sleep(.01);task.cancel();await asyncio.sleep(.01)
   self.assertFalse(task.done());release.set()
   with self.assertRaises(asyncio.CancelledError):await task
   self.assertTrue(items[0].closed);self.assertEqual(len(self.calls),1)
  finally:
   release.set()
   if not task.done():
    task.cancel();await asyncio.gather(task,return_exceptions=True)

class PolicyAndCliTests(unittest.TestCase):
 def test_arrivals_budgets_types_cost_and_warmth_labels(self):
  self.assertEqual(load.arrival_offsets(5,load.Plan(arrival_mode='burst',burst_size=2,burst_interval_seconds=3)),[0,0,3,3,6])
  for change in [{'concurrency':True},{'max_requests':0},{'max_seconds':float('nan')},{'offered_rps':2},{'arrival_mode':'rate','offered_rps':0},{'hourly_cost_usd':'2','max_cost_usd':'0'}]:
   with self.subTest(change=change),self.assertRaises(load.LoadError):load.Plan(**change)
  for change in [{'input_tokens':8001},{'observation':'cold'},{'observation':'repeated_public_prompt_no_reset'},{'input_tokens':True}]:
   value=matrix();value['rows'][0].update(change)
   with self.assertRaises(load.LoadError):load.matrix_rows(value,config(),load.Plan())
  with self.assertRaises(load.LoadError):load.matrix_rows(matrix(2),config(),load.Plan(max_requests=1))
 def test_intervals_small_n_censoring_and_all_success_never_fabricate_p95_bound(self):
  self.assertIsNone(load.wilson(0,0)['upper']);self.assertLess(load.wilson(1,1)['lower'],.99);self.assertEqual(load.wilson(1,1)['upper'],1)
  for values in [[],[1],[1,2,3]]:self.assertIsNone(load.quantiles(values)['p95_ci95']['upper'])
  observed=load.quantiles(list(range(100)));self.assertIsNotNone(observed['p95_ci95']['upper']);self.assertIsNone(load.quantiles(list(range(100)),censored=1)['p95_ci95']['upper']);self.assertEqual(load.quantiles([1,2,3])['p50'],2)
 def test_cli_plan_and_existing_intent_require_no_secret_or_network(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);runtime=root/'runtime.json';runtime.write_text(json.dumps(asdict(config(base_url='http://127.0.0.1:18000'))));fixtures=root/'matrix.json';fixtures.write_text(json.dumps(matrix()));args=['--runtime-file',str(runtime),'--matrix',str(fixtures)];out=root/'intent.json'
   with patch.object(load,'_secret',side_effect=AssertionError('secret must not be read')) as secret,patch.object(load,'live',side_effect=AssertionError('network must not run')) as live,redirect_stdout(io.StringIO()):
    result=load.main(args);self.assertEqual(result['execution'],'plan_only');self.assertEqual(result['generation_requests'],0);out.write_text('existing durable evidence')
    with self.assertRaises(FileExistsError):load.main([*args,'--run','--output',str(out)])
    self.assertFalse(secret.called);self.assertFalse(live.called);self.assertEqual(out.read_text(),'existing durable evidence')
 def test_failed_live_retains_exclusive_unknown_intent_and_finalizes_success_atomically(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);runtime=root/'runtime.json';runtime.write_text(json.dumps(asdict(config(base_url='http://127.0.0.1:18000'))));fixtures=root/'matrix.json';fixtures.write_text(json.dumps(matrix()));out=root/'intent.json';args=['--runtime-file',str(runtime),'--matrix',str(fixtures),'--run','--output',str(out)]
   async def fail(*args,**kwargs):raise load.LoadError('SYNTHETIC_FAILURE')
   with patch.object(load,'_secret',return_value='synthetic-token'),patch.object(load,'live',side_effect=fail):
    with self.assertRaises(load.LoadError):load.main(args)
   receipt=json.loads(out.read_text());self.assertEqual(receipt['state'],'incomplete_unknown');self.assertTrue(receipt['generation_may_have_started']);self.assertEqual(out.stat().st_mode&0o077,0)
   with patch.object(load,'_secret',side_effect=AssertionError('never retry')),self.assertRaises(FileExistsError):load.main(args)
   async def success(*args,**kwargs):return {'execution':'offline_fixture','records':[]}
   fresh=root/'complete.json'
   with patch.object(load,'_secret',return_value='synthetic-token'),patch.object(load,'live',side_effect=success),redirect_stdout(io.StringIO()):load.main([*args[:-1],str(fresh)])
   self.assertEqual(json.loads(fresh.read_text())['state'],'complete');self.assertFalse(list(root.glob('complete.json.*')))
 def test_racing_output_reservations_allow_one_fake_dispatch_only(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);runtime=root/'runtime.json';runtime.write_text(json.dumps(asdict(config(base_url='http://127.0.0.1:18000'))));fixtures=root/'matrix.json';fixtures.write_text(json.dumps(matrix()));out=root/'race.json';args=['--runtime-file',str(runtime),'--matrix',str(fixtures),'--run','--output',str(out)];dispatches=[]
   async def fake(*args,**kwargs):dispatches.append(1);await asyncio.sleep(.02);return {'execution':'offline_fixture','records':[]}
   def attempt(_):
    try:load.main(args);return 'complete'
    except FileExistsError:return 'exists'
   with patch.object(load,'_secret',return_value='synthetic-token') as secret,patch.object(load,'live',side_effect=fake),redirect_stdout(io.StringIO()),ThreadPoolExecutor(2) as pool:outcomes=list(pool.map(attempt,range(2)))
   self.assertEqual(sorted(outcomes),['complete','exists']);self.assertEqual(secret.call_count,1);self.assertEqual(len(dispatches),1);self.assertEqual(json.loads(out.read_text())['state'],'complete')

if __name__=='__main__':unittest.main()
