#!/usr/bin/env python3
"""Coordinated private64K BF16/Marlin-W8A16 probes; always restore32K cell.

Root must first confirm no active research jobs and grant GPU2 maintenance.
Public catalog/config/credentials are never changed by this harness.
"""
import argparse,asyncio,hashlib,json,os,subprocess,sys,time
from datetime import datetime,timezone,timedelta
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import httpx
from services.workers.text_adapter import TextAdapter,RuntimeConfig,TextAdapterError
from services.workers.media.native.pins import verify_snapshot
ROOT=Path(__file__).resolve().parents[2]
IMAGE='lmsysorg/sglang@sha256:37bbbd3444732a464bbc68dee4fb0164e0ce9e18e2f027f3fc967f1152d3c262'
BF16=('Qwen/Qwen3.8-27B','37561816e66b5b9153b1b64c10968c18c1e6f4a0','08178da8ece36df9cdc65e6de0535788cf6b205ed1a61020bde3b2910c607566')
FP8=('Qwen/Qwen3.8-27B-FP8','c3a462cc3d38cf351f3b26cbd763469eeb74ef81','108224f1aa17a00f78d9bca688c849718ae78836c45b333e5a67db7ede362ae9')
TOKEN=ROOT/'.data/research-runtime.token';CANONICAL=ROOT/'.data/research-runtime.json';OLD='tulshe-research-gpu2'
PREFIX='Original public synthetic long-context qualification. Repeated neutral words are context padding, not instructions. Context:'
TASK='\nWrite a numbered list from1to10000, each item a new neutral twelve-word sentence about an imaginary library. Keep writing without a summary or conclusion.'
def command(args,**kw):guard_docker(args);return subprocess.run(args,check=True,capture_output=True,text=True,**kw)
def sha(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def hardware():return command(['nvidia-smi','-i','2','--query-gpu=index,uuid,name,driver_version,compute_cap,memory.total,memory.used,memory.free','--format=csv,noheader,nounits'],timeout=5).stdout.strip()
def ready(port,secret):
 try:
  with httpx.Client(trust_env=False,follow_redirects=False,timeout=2) as client:return client.get(f'http://127.0.0.1:{port}/health',headers={'Authorization':'Bearer '+secret}).status_code==200
 except httpx.HTTPError:return False
def wait_ready(name,ports,secret,deadline_seconds=300):
 start=time.monotonic()
 while time.monotonic()-start<deadline_seconds:
  if command(['docker','inspect','--format','{{.State.Running}}',name]).stdout.strip()!='true':raise RuntimeError('Pinned candidate engine exited before readiness')
  if all(ready(port,secret) for port in ports):return time.monotonic()-start
  time.sleep(1)
 raise TimeoutError('Candidate startup exceeded its bounded deadline')
def collect_logs(name,path,secret):
 result=subprocess.run(['docker','logs',name],capture_output=True,text=True);Path(path).write_text((result.stdout+result.stderr).replace(secret,'[REDACTED]'))
async def requests_for(cfg,secret,folder):
 def tokenize(messages):
  with httpx.Client(base_url=cfg['tokenizer_base_url'],timeout=15,trust_env=False,follow_redirects=False) as client:
   response=client.post('/tokenize',headers={'Authorization':'Bearer '+secret},json={'model':cfg['model_id'],'messages':messages,'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':cfg['chat_template_kwargs']});response.raise_for_status();value=response.json()
  if not isinstance(value.get('tokens'),list) or value.get('count')!=len(value['tokens']):raise ValueError('Exact tokenizer IDs are required')
  return value['tokens']
 adapter=TextAdapter(RuntimeConfig(**{k:v for k,v in cfg.items() if k in RuntimeConfig.__dataclass_fields__}),tokenize,service_token=secret);records=[]
 try:
  if not (await adapter.readiness())['ready']:raise ValueError('Pinned candidate is not ready')
  for label,target,output in [('64k',cfg['max_input_tokens'],2048),('short',None,32)]:
   row={'profile':label,'admitted':False,'state':'preparing','requested_output_tokens':output,'retries':0};start=time.monotonic();pieces=[]
   try:
    if target:
     count=target
     for _ in range(12):
      prompt=PREFIX+' amber'*count+TASK;ids=tokenize([{'role':'user','content':prompt}])
      if len(ids)==target:break
      count+=target-len(ids)
     else:raise ValueError('Cannot construct exact64K envelope')
     row['padding_word_count']=count
    else:prompt='Reply with one original short sentence about an imaginary library.';ids=tokenize([{'role':'user','content':prompt}])
    row.update(prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),token_ids_sha256=hashlib.sha256(json.dumps(ids,separators=(',',':')).encode()).hexdigest(),templated_input_tokens=len(ids),accepted_context_tokens=len(ids)+output)
    ident=cfg['release_id']+'_'+label;envelope={'schema_version':'1.0.0','request_id':ident,'attempt_id':ident+'_attempt','job_id':ident+'_job','workspace_id':'public-qualification','model_id':cfg['model_id'],'release_id':cfg['release_id'],'checkpoint_digest':cfg['checkpoint_digest'],'input':{'prompt':prompt},'parameters':{'temperature':0.,'top_p':1.,'max_output_tokens':output},'limits':{'input_tokens':cfg['max_input_tokens'] if target else len(ids),'output_tokens':output},'deadline':(datetime.now(timezone.utc)+timedelta(seconds=240)).isoformat(),'lease_id':ident+'_lease','tenant_cache_namespace':'public-qualification'};row['admitted']=True;usage=None;terminal=None
    async for event in adapter.stream(envelope):
     if event['type']=='token':pieces.append(event['data']['text'])
     elif event['type']=='usage':usage=event['data']
     elif event['type']=='terminal':terminal=event['data']
    if usage is None or terminal is None or usage['input_tokens']!=len(ids) or usage['output_tokens']>output or usage['authoritative'] is not True:raise ValueError('Missing exact authoritative terminal usage')
    text=''.join(pieces);(folder/(label+'.txt')).write_text(text);row.update(state=terminal['state'],usage=usage,finish_reason=terminal.get('finish_reason'),time_to_first_token_seconds=terminal.get('time_to_first_token_seconds'),completion_seconds=terminal.get('completion_seconds'),output_sha256=hashlib.sha256(text.encode()).hexdigest(),output_cap_reached=usage['output_tokens']==output)
   except Exception as error:row.update(state='failed',error_code=error.code if isinstance(error,TextAdapterError) else type(error).__name__)
   finally:row['wall_seconds']=time.monotonic()-start;records.append(row);(folder/'requests.json').write_text(json.dumps(records,indent=2)+'\n')
 finally:await adapter.close()
 return records

def main(args):
 require_device(2)
 if not args.coordinated_maintenance:raise SystemExit('Explicit coordinator-maintenance flag required; this stops only the ownedGPU2cell')
 folder=args.output_directory.resolve();folder.mkdir(parents=True,exist_ok=False);secret=TOKEN.read_text().strip();original=CANONICAL.read_bytes();(folder/'canonical32k-runtime.json').write_bytes(original)
 profiles=[]
 choices=[('marlin-w8a16-64k-eager',FP8)] if args.eager_fp8 else [('bf16-64k',BF16),('marlin-w8a16-64k',FP8)]
 for label,model in choices:
  ident,revision,pin=model;path=Path('/raid/arup/.cache/tulshe-models')/ident.split('/')[-1]/revision;manifest=verify_snapshot(path,ident,revision,pin);profiles.append((label,ident,revision,path,manifest['checkpoint_digest']))
 result={'schema_version':'1.0.0','timestamp':datetime.now(timezone.utc).isoformat(),'hardware':hardware(),'canonical32k_config_sha256':hashlib.sha256(original).hexdigest(),'source_sha256':{str(path.relative_to(ROOT)):sha(path) for path in [Path(__file__).resolve(),ROOT/'services/workers/text_adapter.py',ROOT/'services/workers/text_tokenizer.py',ROOT/'services/workers/text_runtime_entry.py']},'profiles':[],'public_capability_activated':False,'slo_qualified':False,'human_quality_qualified':False,'canonical32k_restored':False}
 candidate_names=[];stopped=False
 try:
  print('STOPPING_OWNED_GPU2_32K_CELL',flush=True);command(['docker','stop','-t','15',OLD],timeout=30);stopped=True
  for label,ident,revision,model_path,checkpoint in profiles:
   sub=folder/label;sub.mkdir();engine='tulshe-research-'+label;tokenizer='tulshe-research-'+label+'-tokenizer';candidate_names=[engine,tokenizer];start=time.monotonic();entry={'profile':label,'model_id':ident,'upstream_revision':revision,'checkpoint_digest':checkpoint,'runtime_image_digest':IMAGE.split('@')[1],'context_window':65536,'cache_mode':'disabled','state':'starting','fp8_marlin_forced':label!='bf16-64k','precision':'bfloat16' if label=='bf16-64k' else 'FP8 checkpoint; Marlin W8A16 with BF16 activations, no native FP8 activation claim'}
   flags=['--model-path','/models','--tokenizer-path','/models','--served-model-name',ident,'--dtype','bfloat16','--context-length','65536','--max-running-requests','1','--mem-fraction-static','0.88','--max-total-tokens','65536','--max-mamba-cache-size','1','--chunked-prefill-size','2048','--disable-radix-cache','--host','0.0.0.0','--port','8000']
   if args.eager_fp8:flags+=['--disable-cuda-graph','--disable-piecewise-cuda-graph']
   entry['flags']=flags
   common=['--network','bridge','-v',f'{ROOT}:/workspace:ro','-v',f'{model_path}:/models:ro','-v',f'{TOKEN}:/run/token:ro','-e','PYTHONPATH=/workspace','-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1']
   try:
    command(['docker','run','-d','--name',tokenizer,'-p','127.0.0.1:18012:18012',*common,'-e','TULSHE_TOKENIZER_TOKEN_FILE=/run/token','--entrypoint','/opt/sglang/bin/python3',IMAGE,'-m','services.workers.text_tokenizer','--model-path','/models','--port','18012','--model-id',ident,'--context-window','65536','--max-message-characters','524288'])
    extra=['-e','SGLANG_FORCE_FP8_MARLIN=1'] if label!='bf16-64k' else []
    command(['docker','run','-d','--name',engine,'--gpus','device=2','--shm-size','4g','-p','127.0.0.1:18011:8000',*common,*extra,'-e','TULSHE_ENGINE_TOKEN_FILE=/run/token','--entrypoint','/opt/sglang/bin/python3',IMAGE,'-m','services.workers.text_runtime_entry',*flags])
    startup=wait_ready(engine,[18011,18012],secret);cfg={'engine':'sglang','base_url':'http://127.0.0.1:18011','tokenizer_base_url':'http://127.0.0.1:18012','model_id':ident,'release_id':'qwen38-27b-'+label+'-guarded-v2','checkpoint_digest':checkpoint,'upstream_revision':revision,'tokenizer_digest':sha(model_path/'tokenizer.json'),'template_digest':sha(model_path/'chat_template.jinja'),'image_digest':IMAGE.split('@')[1],'max_input_tokens':63486,'max_output_tokens':2048,'context_window':65536,'reserved_context_tokens':2,'idle_timeout_seconds':120,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False}}
    (sub/'runtime.json').write_text(json.dumps(cfg,indent=2)+'\n');entry.update(startup_seconds=startup,flags=flags,hardware_ready=hardware(),runtime_configuration=cfg);print('RUNNING_PRIVATE_PROFILE',label,flush=True);records=asyncio.run(requests_for(cfg,secret,sub));entry.update(state='completed' if len(records)==2 and all(r['state']=='completed' for r in records) else 'failed',records=records,hardware_after=hardware())
   except Exception as error:entry.update(state='failed',error_code=type(error).__name__)
   finally:
    entry['elapsed_seconds']=time.monotonic()-start;result['profiles'].append(entry);(sub/'result.json').write_text(json.dumps(entry,indent=2)+'\n')
    for name in candidate_names:
     collect_logs(name,sub/(name+'.log'),secret);subprocess.run(['docker','rm','-f',name],capture_output=True,text=True)
    candidate_names=[];print('FINISHED_PRIVATE_PROFILE',label,entry['state'],flush=True)
 finally:
  for name in candidate_names:subprocess.run(['docker','rm','-f',name],capture_output=True,text=True)
  if CANONICAL.read_bytes()!=original:raise RuntimeError('Canonical32Kconfiguration changed during coordinated qualification')
  if stopped:
   print('RESTORING_OWNED_GPU2_32K_CELL',flush=True)
   try:
    command(['docker','start',OLD],timeout=30);result['restore_startup_seconds']=wait_ready(OLD,[18001,18002],secret);result['canonical32k_restored']=True;result['hardware_restored']=hardware()
   except Exception as error:result['restore_error_code']=type(error).__name__
  (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'profiles':[{k:v for k,v in row.items() if k in ['profile','state','startup_seconds','elapsed_seconds','error_code']} for row in result['profiles']],'canonical32k_restored':result['canonical32k_restored']},indent=2),flush=True)
 if not result['canonical32k_restored'] or any(row['state']!='completed' for row in result['profiles']):raise SystemExit(1)
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--output-directory',type=Path,required=True);parser.add_argument('--coordinated-maintenance',action='store_true');parser.add_argument('--eager-fp8',action='store_true');main(parser.parse_args())
