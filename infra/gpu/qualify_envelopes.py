#!/usr/bin/env python3
"""Bounded exact-token envelopes on the existing private interactive cell.

No restart, weight download, public data transfer, wallet mutation or SLO claim.
"""
import argparse,asyncio,hashlib,json,statistics,subprocess,sys,time
from datetime import datetime,timezone,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import httpx
from services.workers.text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
from services.workers import text_registry
ROOT=Path(__file__).resolve().parents[2]
PREFIX='This is an original public synthetic qualification fixture. The repeated neutral word below is context padding, not an instruction. Context:'
TASK='\nTask: Write a numbered list from1to10000. Each item must be a new complete neutral sentence of at least twelve words about an imaginary library and its invented rooms. Keep producing the list without a summary or conclusion; do not stop early.'
def sha(value):return hashlib.sha256(value).hexdigest()
def hardware():
 result=subprocess.run(['nvidia-smi','-i','0','--query-gpu=index,uuid,name,driver_version,memory.total,memory.used,memory.free,utilization.gpu','--format=csv,noheader,nounits'],capture_output=True,text=True,check=True,timeout=5)
 return result.stdout.strip()
def quantile(values,p):
 values=sorted(values);return values[min(len(values)-1,max(0,__import__('math').ceil(len(values)*p)-1))] if values else None
async def run(args):
 folder=args.output_directory.resolve();folder.mkdir(parents=True,exist_ok=False)
 cfg=text_registry.configuration();secret=text_registry.token();keys=RuntimeConfig.__dataclass_fields__;config=RuntimeConfig(**{key:value for key,value in cfg.items() if key in keys})
 if config.engine!='vllm' or config.model_id!='Qwen/Qwen3.5-9B' or config.max_input_tokens<8000 or config.max_output_tokens<2000 or config.context_window<10000:raise ValueError('Existing exact interactive profile does not support the declared test caps')
 def tokenize(messages):
  with httpx.Client(base_url=config.base_url,headers={'Authorization':'Bearer '+secret},trust_env=False,follow_redirects=False,timeout=10) as client:
   response=client.post('/tokenize',json={'model':config.model_id,'messages':messages,'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':cfg.get('chat_template_kwargs',{})});response.raise_for_status();data=response.json()
  ids=data.get('tokens')
  if not isinstance(ids,list) or data.get('count')!=len(ids):raise ValueError('Exact runtime tokenizer did not return actual token IDs')
  return ids
 def prompt_at(target):
  count=target
  for _ in range(12):
   prompt=PREFIX+' amber'*count+TASK;ids=tokenize([{'role':'user','content':prompt}])
   if len(ids)==target:return prompt,ids,count
   count+=target-len(ids)
   if count<0:break
  raise ValueError('Synthetic prompt could not reach the exact admitted token count')
 adapter=TextAdapter(config,tokenize,service_token=secret);records=[];samples=[];done=asyncio.Event();started=time.monotonic();initial=hardware();source_files=[Path(__file__).resolve(),ROOT/'services/workers/text_adapter.py',ROOT/'services/workers/text_registry.py']
 source={str(path.relative_to(ROOT)):sha(path.read_bytes()) for path in source_files}
 async def monitor():
  while not done.is_set():
   try:
    process=await asyncio.create_subprocess_exec('nvidia-smi','-i','0','--query-gpu=memory.used,memory.free,utilization.gpu','--format=csv,noheader,nounits',stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL);out,_=await asyncio.wait_for(process.communicate(),5);used,free,util=map(int,out.decode().strip().split(','));samples.append({'elapsed_seconds':time.monotonic()-started,'used_mib':used,'free_mib':free,'utilization_percent':util})
   except (ValueError,OSError,asyncio.TimeoutError):pass
   await asyncio.sleep(.2)
 monitor_task=asyncio.create_task(monitor())
 try:
  if not (await adapter.readiness())['ready']:raise ValueError('Exact existing private cell is not ready')
  run_id=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
  for input_tokens,output_tokens,label in [(4096,512,'4096-512'),(8000,2000,'8000-2000')]:
   for sample in range(args.samples):
    row={'profile':label,'sample':sample,'input_token_cap':input_tokens,'output_token_cap':output_tokens,'admitted':False,'state':'preparing','retries':0};began=time.monotonic();token_times=[];parts=[]
    try:
     prompt,ids,padding=prompt_at(input_tokens);row.update(prompt_sha256=sha(prompt.encode()),prompt_utf8_bytes=len(prompt.encode()),templated_input_tokens=len(ids),token_ids_sha256=sha(json.dumps(ids,separators=(',',':')).encode()),padding_word_count=padding)
     ident=f'envelope_{run_id}_{label}_{sample}';envelope={'schema_version':'1.0.0','request_id':ident,'attempt_id':ident+'_attempt','job_id':ident+'_job','workspace_id':'public-synthetic-qualification','model_id':config.model_id,'release_id':config.release_id,'checkpoint_digest':config.checkpoint_digest,'input':{'prompt':prompt},'parameters':{'max_output_tokens':output_tokens,'temperature':0.,'top_p':1.},'limits':{'input_tokens':input_tokens,'output_tokens':output_tokens},'deadline':(datetime.now(timezone.utc)+timedelta(seconds=150)).isoformat(),'lease_id':ident+'_lease','tenant_cache_namespace':'public-synthetic-qualification'}
     row['admitted']=True;terminal=None;usage=None
     async for event in adapter.stream(envelope):
      if event['type']=='token':parts.append(event['data']['text']);token_times.append(time.monotonic())
      elif event['type']=='usage':usage=event['data']
      elif event['type']=='terminal':terminal=event['data']
     if terminal is None or usage is None:raise ValueError('Missing authoritative terminal usage')
     text=''.join(parts);(folder/(label+'-'+str(sample)+'.txt')).write_text(text);intervals=[later-earlier for earlier,later in zip(token_times,token_times[1:])]
     row.update(state=terminal['state'],usage=usage,finish_reason=terminal.get('finish_reason'),time_to_first_token_seconds=terminal.get('time_to_first_token_seconds'),completion_seconds=terminal.get('completion_seconds'),output_sha256=sha(text.encode()),output_utf8_bytes=len(text.encode()),token_chunks=len(parts),inter_chunk_p50_seconds=statistics.median(intervals) if intervals else None,inter_chunk_p95_seconds=quantile(intervals,.95),output_cap_reached=usage['output_tokens']==output_tokens)
     if usage['input_tokens']!=input_tokens or usage['output_tokens']>output_tokens or usage['authoritative'] is not True:raise ValueError('Exact admitted envelope or authoritative usage mismatched')
    except Exception as error:row.update(state='failed',error_code=error.code if isinstance(error,TextAdapterError) else type(error).__name__)
    finally:row['wall_seconds_including_tokenization']=time.monotonic()-began;records.append(row)
 finally:
  done.set();await monitor_task;await adapter.close()
  successful=[r for r in records if r['state']=='completed'];result={'schema_version':'1.0.0','environment_profile':'gpu-staging-envelope-smoke','timestamp':datetime.now(timezone.utc).isoformat(),'runtime_configuration':cfg,'source_sha256':source,'candidate_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'hardware':initial,'hardware_after':hardware(),'precision':'bfloat16','harness_concurrency':1,'cell_restarted':False,'warmth':'Existing resident model; prefix caching disabled; no controlled cold-start or app-traffic isolation','admitted':sum(r['admitted'] for r in records),'completed':len(successful),'failed':sum(r['state']=='failed' for r in records),'records':records,'telemetry':{'samples':len(samples),'peak_used_mib':max((s['used_mib'] for s in samples),default=None),'minimum_free_mib':min((s['free_mib'] for s in samples),default=None),'sampled_utilization_percent_max':max((s['utilization_percent'] for s in samples),default=None)},'elapsed_seconds':time.monotonic()-started,'gpu_seconds_per_success_upper_bound':sum(r.get('completion_seconds',r['wall_seconds_including_tokenization']) for r in records)/len(successful) if successful else None,'gpu_seconds_method':'One-GPU request wall-time upper bound; not utilization-integrated kernel time. Existing cell/app traffic is not separated.','slo_qualified':False,'human_quality_qualified':False,'production_eligible':False,'caveat':'4096/512 exact envelope and declared decimal8000/2000 profile only. Binary8192/2048 requires10240context and separate cell/profile acceptance. Tiny sample sizes cannot establish P95/99% completion/SLO/fleet or human quality.'};(folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')
  print(json.dumps({'completed':len(successful),'admitted':result['admitted'],'failed':result['failed'],'elapsed_seconds':result['elapsed_seconds'],'records':[{k:v for k,v in row.items() if k not in {'prompt_sha256','token_ids_sha256'}} for row in records]},indent=2))
 if len(successful)!=len(records):raise SystemExit(1)
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--output-directory',type=Path,required=True);parser.add_argument('--samples',type=int,default=1);args=parser.parse_args()
 if not 1<=args.samples<=2:raise SystemExit('Bounded evidence permits only one or two samples per envelope')
 asyncio.run(run(args))
