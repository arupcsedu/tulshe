"""Bounded public-fixture text load harness; live dispatch requires --run.

No engine restart, download, cache reset, hidden retry, provider billing or wallet
mutation. Client timing and declared allocation cost are not GPU kernel meters.
"""
import argparse,asyncio,hashlib,json,math,os,re,secrets,sys,time
from dataclasses import asdict,dataclass
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import httpx
from services.workers.text_adapter import RuntimeConfig,TextAdapterError
from services.workers.vllm import VLLMAdapter
from services.workers.sglang import SGLangAdapter
from infra.gpu.attribution import AttributionError

PUBLIC_FIXTURES={
 'arithmetic-v1':('What is 7 plus 5? Reply with the number only.','exact_12'),
 'library-v1':('Write an original numbered list of neutral sentences about an imaginary library. Continue until the output limit; no summary.','nonempty'),
 'rewrite-v1':('Rewrite this invented sentence in plain English: The imaginary observatory stores sunlight in a brass teapot.','nonempty'),
}
PREFIX='Original public synthetic benchmark context. The neutral padding below is not an instruction. Context:'
OUTCOMES=('success','partial','cancelled','failed','backpressure','timeout','not_started')
class LoadError(ValueError):
 def __init__(self,code):self.code=code;super().__init__('Text load campaign violates its bounded public-fixture policy.')
def require(condition,code):
 if not condition:raise LoadError(code)
def sha(value):return hashlib.sha256(value).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def finite(value,minimum,maximum):return type(value) in {int,float} and math.isfinite(value) and minimum<=value<=maximum
def money(value):
 try:result=Decimal(str(value))
 except InvalidOperation:raise LoadError('COST_POLICY') from None
 require(result.is_finite() and 0<=result<=100,'COST_POLICY');return result
@dataclass(frozen=True)
class Plan:
 concurrency:int=1
 arrival_mode:str='simultaneous'
 offered_rps:float|None=None
 burst_size:int=4
 burst_interval_seconds:float=1
 max_requests:int=32
 max_seconds:float=120
 request_timeout_seconds:float=60
 max_output_tokens_total:int=4096
 ttft_slo_seconds:float=2.5
 end_slo_seconds:float=120
 gpu_count:int=1
 hourly_cost_usd:str|None=None
 max_cost_usd:str='0'
 def __post_init__(self):
  for value,cap in [(self.concurrency,32),(self.max_requests,128),(self.burst_size,128),(self.max_output_tokens_total,32768),(self.gpu_count,8)]:require(type(value) is int and 1<=value<=cap,'PLAN_LIMIT')
  for value,low,cap in [(self.max_seconds,.01,1800),(self.request_timeout_seconds,.01,600),(self.burst_interval_seconds,.001,1800),(self.ttft_slo_seconds,.001,120),(self.end_slo_seconds,.001,1800)]:require(finite(value,low,cap),'PLAN_LIMIT')
  require(self.arrival_mode in {'simultaneous','rate','burst'},'ARRIVAL_POLICY')
  require(self.offered_rps is None if self.arrival_mode!='rate' else finite(self.offered_rps,.01,100),'ARRIVAL_POLICY')
  budget=money(self.max_cost_usd)
  if self.hourly_cost_usd is not None:require(Decimal(str(self.max_seconds))*self.gpu_count*money(self.hourly_cost_usd)/3600<=budget,'COST_BUDGET')
def matrix_rows(value,config,plan):
 require(isinstance(value,dict) and set(value)=={'version','public_synthetic','rows'} and value['version']==1 and value['public_synthetic'] is True and isinstance(value['rows'],list) and 1<=len(value['rows'])<=32,'MATRIX_POLICY');jobs=[];names=set();seen_prompts=set()
 for row in value['rows']:
  require(isinstance(row,dict) and not set(row)-{'id','fixture','input_tokens','output_tokens','repetitions','observation','cancel_after_seconds'} and {'id','fixture','input_tokens','output_tokens','repetitions','observation'}<=set(row),'MATRIX_POLICY')
  require(isinstance(row['id'],str) and re.fullmatch(r'[a-z][a-z0-9_-]{0,47}',row['id']) and row['id'] not in names and row['fixture'] in PUBLIC_FIXTURES,'MATRIX_POLICY');names.add(row['id'])
  require(row['observation'] in {'resident_state_unknown','first_client_request_no_reset','repeated_public_prompt_no_reset'},'WARMTH_POLICY')
  if row['observation']=='first_client_request_no_reset':require(not jobs and row['repetitions']==1,'WARMTH_POLICY')
  if row['observation']=='repeated_public_prompt_no_reset':require((row['fixture'],row['input_tokens']) in seen_prompts,'WARMTH_POLICY')
  require(type(row['input_tokens']) is int and 1<=row['input_tokens']<=config.max_input_tokens and type(row['output_tokens']) is int and 1<=row['output_tokens']<=config.max_output_tokens and row['input_tokens']+row['output_tokens']+config.reserved_context_tokens<=config.context_window,'TOKEN_LIMIT')
  require(type(row['repetitions']) is int and 1<=row['repetitions']<=plan.max_requests,'MATRIX_POLICY')
  if row.get('cancel_after_seconds') is not None:require(finite(row['cancel_after_seconds'],0,plan.request_timeout_seconds),'CANCEL_POLICY')
  for repeat in range(row['repetitions']):jobs.append({**row,'repeat':repeat,'number':len(jobs)})
  seen_prompts.add((row['fixture'],row['input_tokens']))
 require(len(jobs)<=plan.max_requests and sum(row['output_tokens'] for row in jobs)<=plan.max_output_tokens_total,'CAMPAIGN_BUDGET')
 return jobs
def arrival_offsets(count,plan):
 return [0. if plan.arrival_mode=='simultaneous' else index/plan.offered_rps if plan.arrival_mode=='rate' else (index//plan.burst_size)*plan.burst_interval_seconds for index in range(count)]
def wilson(successes,total):
 require(type(successes) is int and type(total) is int and 0<=successes<=total,'STAT_DENOMINATOR')
 if not total:return {'successes':0,'total':0,'estimate':None,'lower':None,'upper':None,'confidence':.95,'method':'Wilson','reason':'no observations'}
 z=1.959963984540054;p=successes/total;denominator=1+z*z/total;centre=(p+z*z/(2*total))/denominator;half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/denominator
 return {'successes':successes,'total':total,'estimate':p,'lower':max(0,centre-half),'upper':min(1,centre+half),'confidence':.95,'method':'Wilson'}
def order_statistic_ci(values,p,*,censored=0,independent=True):
 n=len(values);base={'confidence':.95,'method':'exact binomial/order statistic','lower':None,'upper':None,'censored':censored,'assumption':'Independent identically distributed uncensored requests; no production qualification.'}
 if censored or not independent or not n or n>128:return {**base,'reason':'censored outcomes' if censored else 'correlated chunk observations' if not independent else 'no observations' if not n else 'bounded exact method limited to128 request observations'}
 probabilities=[math.comb(n,k)*p**k*(1-p)**(n-k) for k in range(n+1)];lower=0;upper=n+1
 for index in range(1,n+1):
  if math.fsum(probabilities[:index])<=.025:lower=index
  if upper==n+1 and math.fsum(probabilities[index:])<=.025:upper=index
 return {**base,'lower':values[lower-1] if lower else None,'upper':values[upper-1] if upper<=n else None,'reason':'sample too small for a finite two-sided bound' if not lower or upper>n else None}
def quantiles(values,*,censored=0,independent=True):
 values=sorted(value for value in values if value is not None)
 return {'samples':len(values),'p50':values[math.ceil(len(values)*.5)-1] if values else None,'p95':values[math.ceil(len(values)*.95)-1] if values else None,'method':'nearest_rank','p50_ci95':order_statistic_ci(values,.5,censored=censored,independent=independent),'p95_ci95':order_statistic_ci(values,.95,censored=censored,independent=independent)}
class Clock:
 def now(self):return time.monotonic()
 def wall(self):return time.time()
 async def sleep(self,seconds):await asyncio.sleep(max(0,seconds))

async def prepare(jobs,config,tokenize,*,clock=None,max_seconds=30):
 """Bounded exact private tokenization; this never calls generation."""
 require(finite(max_seconds,.001,120),'PREPARATION_BUDGET');clock=clock or Clock();deadline=clock.now()+max_seconds;prepared={};calls=0
 for row in jobs:
  key=(row['fixture'],row['input_tokens'])
  if key in prepared:continue
  padding=row['input_tokens'];record={'error_code':'TOKENIZER_TARGET_UNREACHABLE'}
  for _ in range(12):
   remaining=deadline-clock.now()
   if remaining<=0:record={'error_code':'PREPARATION_TIMEOUT'};break
   prompt=PREFIX+' amber'*padding+'\nTask: '+PUBLIC_FIXTURES[row['fixture']][0]
   try:
    calls+=1;ids=await asyncio.wait_for(tokenize([{'role':'user','content':prompt}]),timeout=min(10,remaining))
    require(isinstance(ids,list) and ids and all(type(value) is int and value>=0 for value in ids),'TOKENIZER_INVALID')
   except Exception as error:record={'error_code':error.code if isinstance(error,LoadError) else 'TOKENIZER_FAILED'};break
   if len(ids)==row['input_tokens']:record={'prompt':prompt,'ids':ids,'prompt_sha256':sha(prompt.encode()),'token_ids_sha256':sha(packed(ids))};break
   padding+=row['input_tokens']-len(ids)
   if not 0<=padding<=config.max_input_tokens:break
  prepared[key]=record
 return prepared,{'tokenizer_calls':calls,'seconds_remaining':max(0,deadline-clock.now())}

async def _complete_task(task):
 """Keep already-started bounded observer work owned through cancellation."""
 interrupted=False
 while True:
  try:return await asyncio.shield(task),interrupted
  except asyncio.CancelledError:
   if task.cancelled():raise
   interrupted=True
  except BaseException:
   if interrupted:raise asyncio.CancelledError() from None
   raise

async def run_load(config,plan,jobs,prepared,adapter,*,clock=None,preparation_seconds=0,run_id=None,observation_factory=None):
 """Schedule one immutable adapter attempt per case. Reports store no text."""
 require(isinstance(jobs,list) and 1<=len(jobs)<=plan.max_requests and sum(row['output_tokens'] for row in jobs)<=plan.max_output_tokens_total and [row['number'] for row in jobs]==list(range(len(jobs))),'CAMPAIGN_BUDGET')
 require(finite(preparation_seconds,0,plan.max_seconds),'PREPARATION_BUDGET')
 for row in jobs:
  require(type(row['input_tokens']) is int and 0<row['input_tokens']<=config.max_input_tokens and type(row['output_tokens']) is int and 0<row['output_tokens']<=config.max_output_tokens and row['input_tokens']+row['output_tokens']+config.reserved_context_tokens<=config.context_window,'TOKEN_LIMIT')
  value=prepared[(row['fixture'],row['input_tokens'])]
  if 'error_code' not in value:require(isinstance(value.get('prompt'),str) and isinstance(value.get('ids'),list) and len(value['ids'])==row['input_tokens'] and all(type(token) is int and token>=0 for token in value['ids']),'TOKENIZER_INVALID')
 clock=clock or Clock();start=clock.now();deadline=start+max(0,plan.max_seconds-preparation_seconds);slots=asyncio.Semaphore(min(plan.concurrency,config.concurrency));run_id=run_id or secrets.token_hex(6);require(isinstance(run_id,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,48}',run_id),'RUN_ID');records=[];by_request={};maximum_active=0;active=0
 require(adapter.config==config,'ADAPTER_PIN_MISMATCH');configuration_sha256=sha(packed(asdict(config)))
 async def dispatched(request):
  row=by_request.get(request.headers.get('X-Request-ID'))
  if row:row['transport_attempts']+=1;require(row['transport_attempts']==1,'HIDDEN_RETRY')
 async def responded(response):
  row=by_request.get(response.request.headers.get('X-Request-ID'))
  if row:row.update(http_status=response.status_code,admitted=response.status_code==200 and 'text/event-stream' in response.headers.get('content-type',''))
 adapter.http.event_hooks['request'].append(dispatched);adapter.http.event_hooks['response'].append(responded)
 async def case(job,due):
  nonlocal active,maximum_active
  row={'case':job['id'],'repeat':job['repeat'],'number':job['number'],'fixture':job['fixture'],'target_input_tokens':job['input_tokens'],'output_token_cap':job['output_tokens'],'observation':job['observation'],'scheduled_seconds':due,'offered':False,'started':False,'admitted':False,'transport_attempts':0,'outcome':'not_started','terminal_cause':None,'usage':None,'queue_seconds':None,'service_ttft_seconds':None,'arrival_ttft_seconds':None,'decode_seconds':None,'end_to_end_seconds':None,'scheduled_end_to_end_seconds':None,'inter_chunk_seconds':[],'quality_pass':None,'output_bytes':0};records.append(row);prompt=prepared[(job['fixture'],job['input_tokens'])]
  if 'error_code' in prompt:row.update(outcome='failed',terminal_cause='preparation',error_code=prompt['error_code']);return
  if due>=deadline-start:row['terminal_cause']='campaign_deadline';return
  await clock.sleep(max(0,start+due-clock.now()))
  if clock.now()>=deadline:row['terminal_cause']='campaign_deadline';return
  row['offered']=True;offered=clock.now();row['offered_seconds']=offered-start;row['scheduler_lateness_seconds']=max(0,offered-start-due);acquired=False;started=None;cancel=asyncio.Event();watcher=None;parts=[];chunk_times=[];terminal=None;usage=None;observer=None;observer_entered=False
  request_deadline=min(deadline,offered+plan.request_timeout_seconds)
  try:
   await asyncio.wait_for(slots.acquire(),max(.001,request_deadline-clock.now()));acquired=True;started=clock.now();row.update(started=True,queue_seconds=max(0,started-offered));active+=1;maximum_active=max(maximum_active,active)
   if started>=request_deadline:raise asyncio.TimeoutError()
   ident=f'load_{run_id}_{job["number"]}';by_request[ident]=row;row['request_id']=ident
   if observation_factory is not None:
    observed_start=clock.now()
    try:
     observer=observation_factory(ident,config)
     _,interrupted=await _complete_task(asyncio.create_task(asyncio.to_thread(observer.__enter__)))
     observer_entered=True
     if interrupted:raise asyncio.CancelledError()
    except Exception as error:
     row['gpu_observation_error']=error.args[0] if isinstance(error,AttributionError) else type(error).__name__;raise
    finally:row['gpu_observer_setup_seconds']=max(0,clock.now()-observed_start)
    if clock.now()>=request_deadline:raise asyncio.TimeoutError()
   envelope={'schema_version':'1.0.0','request_id':ident,'attempt_id':ident+'_attempt','job_id':ident+'_job','workspace_id':'public-synthetic-load','tenant_cache_namespace':'public-synthetic-load','lease_id':ident+'_lease','model_id':config.model_id,'release_id':config.release_id,'checkpoint_digest':config.checkpoint_digest,'input':{'prompt':prompt['prompt']},'parameters':{'temperature':0.,'top_p':1.,'max_output_tokens':job['output_tokens']},'limits':{'input_tokens':job['input_tokens'],'output_tokens':job['output_tokens']},'deadline':datetime.fromtimestamp(clock.wall()+max(.001,request_deadline-clock.now()),timezone.utc).isoformat()}
   if job.get('cancel_after_seconds') is not None:
    async def cancellation():await clock.sleep(job['cancel_after_seconds']);cancel.set()
    watcher=asyncio.create_task(cancellation())
   async def consume():
    nonlocal terminal,usage
    async for event in adapter.stream(envelope,cancel_event=cancel):
     if event['type']=='token':
      text=event['data']['text'];parts.append(text);chunk_times.append(clock.now());row['output_bytes']+=len(text.encode());require(row['output_bytes']<=1048576,'OUTPUT_LIMIT')
     elif event['type']=='usage':usage=event['data']
     elif event['type']=='terminal':terminal=event['data']
   require(sha(packed(asdict(config)))==configuration_sha256,'CONFIGURATION_CHANGED')
   await asyncio.wait_for(consume(),max(.001,request_deadline-clock.now()))
   if terminal and terminal.get('state')=='completed' and usage and usage.get('authoritative') is True and parts:
    require(usage['input_tokens']==job['input_tokens'] and type(usage['output_tokens']) is int and 0<=usage['output_tokens']<=job['output_tokens'],'USAGE_MISMATCH');row.update(outcome='success',terminal_cause='completed',usage=usage,finish_reason=terminal.get('finish_reason'))
    text=''.join(parts);row['quality_pass']=text.strip()=='12' if PUBLIC_FIXTURES[job['fixture']][1]=='exact_12' else bool(text.strip())
   elif cancel.is_set() or terminal and terminal.get('state')=='cancelled':row.update(outcome='partial' if parts else 'cancelled',terminal_cause='cancelled')
   else:row.update(outcome='partial' if parts else 'failed',terminal_cause='failed',error_code='INCOMPLETE_STREAM')
  except asyncio.CancelledError:
   row.update(outcome='partial' if parts else 'cancelled',terminal_cause='cancelled');raise
  except Exception as error:
   code=error.code if isinstance(error,(TextAdapterError,LoadError)) else error.args[0] if isinstance(error,AttributionError) else 'CLIENT_TIMEOUT' if isinstance(error,asyncio.TimeoutError) else type(error).__name__
   cause='backpressure' if code in {'BACKPRESSURE','RUNTIME_BACKPRESSURE'} else 'timeout' if code in {'CLIENT_TIMEOUT','RUNTIME_TIMEOUT','DEADLINE_EXCEEDED','STREAM_STALLED'} else 'cancelled' if code=='CANCELLED' else 'failed'
   row.update(outcome='partial' if parts else cause,terminal_cause=cause,error_code=code)
  finally:
   async def finalize():
    nonlocal active
    try:
     if watcher:watcher.cancel();await asyncio.gather(watcher,return_exceptions=True)
     ended=clock.now();row['end_to_end_seconds']=max(0,ended-offered);row['scheduled_end_to_end_seconds']=max(0,ended-start-due)
     if started is not None:
      row['service_seconds']=max(0,ended-started);row['client_window_gpu_seconds_proxy']=row['service_seconds']*plan.gpu_count
     if chunk_times:
      row.update(service_ttft_seconds=max(0,chunk_times[0]-started),arrival_ttft_seconds=max(0,chunk_times[0]-offered),decode_seconds=max(0,ended-chunk_times[0]),inter_chunk_seconds=[max(0,b-a) for a,b in zip(chunk_times,chunk_times[1:])],output_sha256=sha(''.join(parts).encode()))
     if usage is not None:row['observed_usage']=usage
     row.update(prompt_sha256=prompt['prompt_sha256'],token_ids_sha256=prompt['token_ids_sha256'])
     if observer_entered:
      observed_end=clock.now();observer.outcome=row['outcome'] if row['outcome'] in {'success','failed','cancelled','partial'} else 'failed'
      try:
       await asyncio.to_thread(observer.__exit__,None,None,None)
       require(isinstance(observer.result,dict) and observer.result.get('attempt_id')==row['request_id'] and observer.result.get('kernel_gpu_seconds') is None,'GPU_OBSERVER_SCOPE')
       row['gpu_observation']=observer.result
      except Exception as error:row['gpu_observation_error']=error.code if isinstance(error,LoadError) else type(error).__name__
      finally:row['gpu_observer_finalize_seconds']=max(0,clock.now()-observed_end)
    finally:
     if acquired:active-=1;slots.release()
   _,interrupted=await _complete_task(asyncio.create_task(finalize()))
   if interrupted:raise asyncio.CancelledError()
 try:await asyncio.gather(*(case(job,due) for job,due in zip(jobs,arrival_offsets(len(jobs),plan))))
 finally:
  adapter.http.event_hooks['request'].remove(dispatched);adapter.http.event_hooks['response'].remove(responded)
 elapsed=max(0,clock.now()-start);records.sort(key=lambda row:row['number']);successful=[row for row in records if row['outcome']=='success'];good=[row for row in successful if row['quality_pass'] and row['arrival_ttft_seconds'] is not None and row['arrival_ttft_seconds']<=plan.ttft_slo_seconds and row['end_to_end_seconds']<=plan.end_slo_seconds]
 def count(rows):return {name:sum(row['outcome']==name for row in rows) for name in OUTCOMES}
 def group(rows):
  admitted=sum(row['admitted'] for row in rows);success=sum(row['outcome']=='success' and row['admitted'] for row in rows);offered=sum(row['offered'] for row in rows);censored=sum(row['started'] and row['outcome']!='success' for row in rows);within=sum(row in good for row in rows)
  return {'planned':len(rows),'offered':offered,'started':sum(row['started'] for row in rows),'transport_attempts':sum(row['transport_attempts'] for row in rows),'admitted_streams':admitted,'admission_unknown':sum(row['transport_attempts']>0 and 'http_status' not in row for row in rows),'outcomes':count(rows),'terminal_causes':{cause:sum(row['terminal_cause']==cause for row in rows) for cause in ['completed','preparation','failed','cancelled','backpressure','timeout','campaign_deadline']},'completed_fraction_of_admitted':success/admitted if admitted else None,'proportions_ci95':{'completion_of_admitted':wilson(success,admitted),'admission_of_offered':wilson(admitted,offered),'goodput_of_offered':wilson(within,offered)},'queue_seconds':quantiles([row['queue_seconds'] for row in rows],censored=sum(row['offered'] and not row['started'] for row in rows)),'service_ttft_seconds':quantiles([row['service_ttft_seconds'] for row in rows],censored=censored),'arrival_ttft_seconds':quantiles([row['arrival_ttft_seconds'] for row in rows],censored=censored),'decode_seconds':quantiles([row['decode_seconds'] for row in rows],censored=censored),'end_to_end_seconds':quantiles([row['end_to_end_seconds'] for row in rows],censored=censored),'inter_chunk_seconds':quantiles([value for row in rows for value in row['inter_chunk_seconds']],independent=False)}
 allocation=(elapsed+preparation_seconds)*plan.gpu_count;estimated=None if plan.hourly_cost_usd is None else str(Decimal(str(allocation))*money(plan.hourly_cost_usd)/3600)
 result={'version':1,'execution':'live_adapter_or_explicit_test_transport','runtime_pins':{key:getattr(config,key) for key in ['engine','model_id','release_id','checkpoint_digest','tokenizer_digest','template_digest','image_digest','upstream_revision']},'profile_limits':{'input_tokens':config.max_input_tokens,'output_tokens':config.max_output_tokens,'context_window':config.context_window,'concurrency':config.concurrency,'cache_mode':config.cache_mode},'plan':asdict(plan),'effective_inflight_limit':min(plan.concurrency,config.concurrency),'maximum_observed_inflight':maximum_active,'generation_window_seconds':elapsed,'preparation_seconds':preparation_seconds,'denominators':group(records),'cohorts':{name:group([row for row in records if row['case']==name]) for name in dict.fromkeys(row['case'] for row in records)},'goodput':{'successful_requests_within_declared_slo':len(good),'requests_per_second':len(good)/elapsed if elapsed else None,'output_tokens_per_second':sum(row['usage']['output_tokens'] for row in good)/elapsed if elapsed else None,'quality_predicates':'Exact12 for arithmetic; nonempty only otherwise. No human response-quality claim.'},'actual_usage_totals':{'input_tokens':sum(row['usage']['input_tokens'] for row in successful),'output_tokens':sum(row['usage']['output_tokens'] for row in successful),'authoritative_requests':len(successful),'unknown_dispatched_requests':sum(row['transport_attempts']>0 and row['usage'] is None for row in records),'not_dispatched_requests':sum(row['transport_attempts']==0 for row in records)},'gpu_cost':{'declared_gpu_count':plan.gpu_count,'declared_allocation_observation_window_gpu_seconds':allocation,'request_proxies_nonadditive_due_to_overlap':True,'kernel_gpu_seconds':None,'reserved_hardware_cost_estimate_usd':estimated,'hourly_tariff_usd':plan.hourly_cost_usd,'max_cost_usd':plan.max_cost_usd,'external_provider_cost_usd':'0','scope':'Declared allocation observation window only; shared traffic/kernel attribution and post-cancel server release are unmeasured.'},'telemetry':{'kv_headroom':None,'vram_peak_bytes':None,'scope':'No hardware meter injected; no memory-headroom qualification.'},'records':records,'cold_start_established':False,'cache_reset_performed':False,'cache_reuse_qualified':False,'slo_qualified':False,'quality_qualified':False,'production_eligible':False,'retries':0}
 result['runtime_pin_scope']='Immutable declared RuntimeConfig/launch-manifest pins; readiness checks model alias only, with no independent remote checkpoint/image attestation.'
 result['runtime_configuration_sha256']=configuration_sha256
 result['parser_scope']='Plain SSE/text/usage contract only; no structured-schema parser-success qualification.'
 if observation_factory is not None:
  result['telemetry']={'mode':'identity_verified_host_process_window_sampling','observed_requests':sum('gpu_observation' in row for row in records),'observer_errors':sum('gpu_observation_error' in row or row.get('started') and 'gpu_observation' not in row for row in records),'kv_headroom':None,'vram_peak_bytes':None,'kernel_gpu_seconds':None,'scope':'Per-case process-window samples can overlap and include other batched requests; process-reported memory is not exclusive request memory. Client TTFT/end-to-end includes observer setup overhead; observer finalization occurs after the terminal client timer and before releasing its harness slot. No remote kernel or exact peak/headroom qualification.'}
  result['gpu_cost']['scope']='Declared allocation observation window only; optional process sampling does not measure remote kernels or post-cancel server release.'
 return result

async def live(config,raw_config,plan,jobs,secret,*,run_id=None,observation_factory=None):
 from services.workers.text_registry import private_origin
 origin=private_origin(raw_config.get('tokenizer_base_url',config.base_url));headers={'Authorization':'Bearer '+secret};started=time.monotonic()
 async with httpx.AsyncClient(base_url=origin,headers=headers,trust_env=False,follow_redirects=False,timeout=10) as tokenizer_http:
  async def tokenize(messages):
   payload={'model':config.model_id,'messages':messages,'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':config.chat_template_kwargs}
   async with tokenizer_http.stream('POST','/tokenize',json=payload) as response:
    data=bytearray()
    async for block in response.aiter_bytes():data.extend(block);require(len(data)<=1048576,'TOKENIZER_RESPONSE_LIMIT')
    require(response.status_code==200,'TOKENIZER_FAILED');value=json.loads(data);require(type(value.get('count')) is int and isinstance(value.get('tokens'),list) and value['count']==len(value['tokens']),'TOKENIZER_INVALID');return value['tokens']
  prepared,preparation=await prepare(jobs,config,tokenize,max_seconds=min(30,plan.max_seconds/4))
 lookup={packed([{'role':'user','content':value['prompt']}]):value['ids'] for value in prepared.values() if 'prompt' in value}
 adapter=(VLLMAdapter if config.engine=='vllm' else SGLangAdapter)(config,lambda messages:lookup[packed(messages)],service_token=secret)
 try:
  remaining=plan.max_seconds-(time.monotonic()-started);require(remaining>0,'PREPARATION_TIMEOUT');require((await asyncio.wait_for(adapter.readiness(),remaining))['ready'],'RUNTIME_NOT_READY')
  result=await run_load(config,plan,jobs,prepared,adapter,preparation_seconds=time.monotonic()-started,run_id=run_id,observation_factory=observation_factory);result['preparation']=preparation;result['execution']='live_private_runtime';return result
 finally:await adapter.close()
def _secret(path):
 require(path is not None and not path.is_symlink() and not path.stat().st_mode&0o077 and path.stat().st_size<=4096,'PRIVATE_AUTH');value=path.read_text().strip();require(32<=len(value)<=4096,'PRIVATE_AUTH');return value
def _receipt(descriptor,value):
 os.lseek(descriptor,0,os.SEEK_SET);os.ftruncate(descriptor,0);buffer=memoryview(packed(value)+b'\n')
 while buffer:buffer=buffer[os.write(descriptor,buffer):]
 os.fsync(descriptor)
def _finalize(path,descriptor,result,intent):
 current=path.lstat();original=os.fstat(descriptor);require(current.st_dev==original.st_dev and current.st_ino==original.st_ino and json.loads(path.read_text()).get('run_id')==intent['run_id'],'RECEIPT_OWNERSHIP')
 temporary=path.with_name(path.name+'.'+secrets.token_hex(8));fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 try:
  with os.fdopen(fd,'wb') as stream:stream.write(packed(result)+b'\n');stream.flush();os.fsync(stream.fileno())
  os.replace(temporary,path)
  parent=os.open(path.parent,os.O_DIRECTORY)
  try:os.fsync(parent)
  finally:os.close(parent)
 finally:temporary.unlink(missing_ok=True)
def main(argv=None):
 parser=argparse.ArgumentParser();parser.add_argument('--runtime-file',type=Path,required=True);parser.add_argument('--matrix',type=Path,default=Path(__file__).with_name('text_load_fixtures.json'));parser.add_argument('--token-file',type=Path);parser.add_argument('--run',action='store_true');parser.add_argument('--output',type=Path);parser.add_argument('--concurrency',type=int,default=1);parser.add_argument('--arrival-mode',choices=['simultaneous','rate','burst'],default='simultaneous');parser.add_argument('--offered-rps',type=float);parser.add_argument('--burst-size',type=int,default=4);parser.add_argument('--burst-interval-seconds',type=float,default=1);parser.add_argument('--max-requests',type=int,default=32);parser.add_argument('--max-seconds',type=float,default=120);parser.add_argument('--request-timeout-seconds',type=float,default=60);parser.add_argument('--max-output-tokens-total',type=int,default=4096);parser.add_argument('--ttft-slo-seconds',type=float,default=2.5);parser.add_argument('--end-slo-seconds',type=float,default=120);parser.add_argument('--gpu-count',type=int,default=1);parser.add_argument('--hourly-cost-usd');parser.add_argument('--max-cost-usd',default='0');args=parser.parse_args(argv)
 require(args.runtime_file.stat().st_size<=1048576 and args.matrix.stat().st_size<=65536,'CONFIG_LIMIT');raw=json.loads(args.runtime_file.read_text());config=RuntimeConfig(**{key:value for key,value in raw.items() if key in RuntimeConfig.__dataclass_fields__});plan=Plan(**{key:getattr(args,key) for key in Plan.__dataclass_fields__});matrix=json.loads(args.matrix.read_text());jobs=matrix_rows(matrix,config,plan)
 if args.run:
  from services.workers.text_registry import private_origin
  private_origin(config.base_url);require(args.output is not None,'LIVE_OUTPUT_REQUIRED');args.output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
  descriptor=os.open(args.output,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600);intent={'execution':'live_intent','state':'prepared','run_id':secrets.token_hex(16),'matrix_sha256':sha(packed(matrix)),'created_at':datetime.now(timezone.utc).isoformat(),'generation_may_have_started':False};_receipt(descriptor,intent)
  directory=os.open(args.output.parent,os.O_DIRECTORY)
  try:os.fsync(directory)
  finally:os.close(directory)
  try:
   secret=_secret(args.token_file);intent.update(state='in_progress',generation_may_have_started=True,request_id_format='load_'+intent['run_id']+'_{zero_based_case_number}');_receipt(descriptor,intent);result=asyncio.run(live(config,raw,plan,jobs,secret,run_id=intent['run_id']));result.update(run_id=intent['run_id'],state='complete',matrix_sha256=intent['matrix_sha256']);_finalize(args.output,descriptor,result,intent)
  except BaseException as error:
   intent.update(state='incomplete_unknown' if intent['generation_may_have_started'] else 'failed_before_network',error_code=error.code if isinstance(error,(LoadError,TextAdapterError)) else type(error).__name__);_receipt(descriptor,intent);raise
  finally:os.close(descriptor)
 else:result={'execution':'plan_only','generation_requests':0,'live_flag_required':'--run','matrix_sha256':sha(packed(matrix)),'plan':asdict(plan),'case_count':len(jobs),'arrival_offsets_seconds':arrival_offsets(len(jobs),plan),'effective_inflight_limit':min(plan.concurrency,config.concurrency),'production_eligible':False}
 if args.output and not args.run:
  args.output.parent.mkdir(parents=True,exist_ok=True)
  with args.output.open('x') as output:json.dump(result,output,indent=2);output.write('\n')
 print(json.dumps({key:value for key,value in result.items() if key not in {'records','cohorts'}},indent=2));return result
if __name__=='__main__':main()
