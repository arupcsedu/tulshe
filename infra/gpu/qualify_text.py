#!/usr/bin/env python3
"""Small actual-engine qualification; not a production SLO/load campaign.

Run inside the exact engine image to reuse its pinned local tokenizer. All prompts
are synthetic and no weights/provider requests are downloaded by this harness.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from services.workers.text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
PROMPTS=["Write exactly one friendly sentence welcoming a creator to Tulshe.","What is 7 plus 5? Reply with the number only.","List two safe ways to save water in one short sentence.","Return one sentence describing a solar-powered observatory.","Write one short original sentence about a quiet river."]

def sha(path):
    with open(path,'rb') as file:return hashlib.file_digest(file,'sha256').hexdigest()
def hardware():
    try:
        result=subprocess.run(['nvidia-smi','--query-gpu=index,uuid,name,driver_version,memory.total,memory.used','--format=csv,noheader,nounits'],check=True,capture_output=True,text=True,timeout=10)
        return result.stdout.strip().splitlines()
    except (subprocess.SubprocessError,FileNotFoundError):return []
async def main(args):
    from transformers import AutoTokenizer
    model_path=Path(args.model_path);snapshot=json.loads((model_path/'tulshe-snapshot.json').read_text())
    if snapshot['model_id']!=args.model_id:raise ValueError('Snapshot model must exactly match the admitted model')
    tokenizer=AutoTokenizer.from_pretrained(model_path,local_files_only=True,trust_remote_code=False)
    template_kwargs={'enable_thinking':False}
    tokenize=lambda messages:tokenizer.apply_chat_template(messages,tokenize=True,return_dict=False,add_generation_prompt=True,**template_kwargs)
    cfg=RuntimeConfig(engine=args.engine,base_url=args.base_url,model_id=args.model_id,release_id=args.release_id,checkpoint_digest=snapshot['checkpoint_digest'],tokenizer_digest=sha(model_path/'tokenizer.json'),template_digest=sha(model_path/'chat_template.jinja'),image_digest=args.image_digest,upstream_revision=snapshot['upstream_revision'],chat_template_kwargs=template_kwargs,max_input_tokens=8000,max_output_tokens=2000,context_window=10000)
    adapter=TextAdapter(cfg,tokenize,service_token=os.environ['TULSHE_INFERENCE_API_KEY'])
    if not (await adapter.readiness())['ready']:raise ValueError('Exact model runtime is not ready')
    records=[];initial=hardware();peak_mib=0;monitor_done=asyncio.Event()
    async def monitor():
        nonlocal peak_mib
        while not monitor_done.is_set():
            try:
                proc=await asyncio.create_subprocess_exec('nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits',stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                stdout,_=await asyncio.wait_for(proc.communicate(),5)
                peak_mib=max([peak_mib]+[int(x) for x in stdout.decode().split()])
            except (ValueError,FileNotFoundError,asyncio.TimeoutError):pass
            await asyncio.sleep(0.2)
    monitor_task=asyncio.create_task(monitor());started=time.monotonic()
    try:
        for sample in range(args.samples):
            prompt=PROMPTS[sample%len(PROMPTS)];request=f'qualification_{args.engine}_{sample}'
            env={'schema_version':'1.0.0','request_id':request,'attempt_id':request+'_attempt','job_id':request+'_job','workspace_id':'qualification-synthetic','model_id':cfg.model_id,'release_id':cfg.release_id,'checkpoint_digest':cfg.checkpoint_digest,'input':{'prompt':prompt},'limits':{'input_tokens':8000,'output_tokens':args.output_tokens},'deadline':(datetime.now(timezone.utc)+timedelta(seconds=60)).isoformat(),'lease_id':request+'_lease','tenant_cache_namespace':'qualification-synthetic','parameters':{'temperature':0.7,'top_p':0.8}}
            began=time.monotonic();events=[]
            try:
                async for event in adapter.stream(env):events.append(event)
                terminal=next(event['data'] for event in events if event['type']=='terminal')
                usage=next(event['data'] for event in events if event['type']=='usage')
                records.append({'sample':sample,'state':terminal['state'],'time_to_first_token_seconds':terminal['time_to_first_token_seconds'],'completion_seconds':terminal['completion_seconds'],'allocated_gpu_seconds':terminal['completion_seconds'],'usage':usage,'output':terminal['text'],'arrival':'cold-model-request' if sample==0 else 'warm-model-no-prefix-cache'})
            except TextAdapterError as error:records.append({'sample':sample,'state':'failed','code':error.code,'completion_seconds':time.monotonic()-began,'allocated_gpu_seconds':time.monotonic()-began})
    finally:
        monitor_done.set();await monitor_task;await adapter.close()
    good=[row for row in records if row['state']=='completed'];ttfts=sorted(row['time_to_first_token_seconds'] for row in good if row['time_to_first_token_seconds'] is not None)
    result={'profile':'gpu-staging-smoke','date':datetime.now(timezone.utc).isoformat(),'engine':args.engine,'model_id':cfg.model_id,'release_id':cfg.release_id,'checkpoint_digest':cfg.checkpoint_digest,'upstream_revision':cfg.upstream_revision,'tokenizer_digest':cfg.tokenizer_digest,'template_digest':cfg.template_digest,'image_digest':cfg.image_digest,'hardware':initial,'precision':'bfloat16','gpu_count':1,'peak_vram_mib':peak_mib,'input_distribution':'5 fixed synthetic short prompts','output_token_cap':args.output_tokens,'concurrency':1,'cache_mode':'disabled','warmup_requests':0,'admitted':len(records),'successful':len(good),'failed':len(records)-len(good),'cancelled':0,'partial':0,'retries':0,'elapsed_seconds':time.monotonic()-started,'p50_ttft_seconds':statistics.median(ttfts) if ttfts else None,'p95_ttft_seconds':ttfts[max(0,int(len(ttfts)*0.95+0.999)-1)] if ttfts else None,'gpu_seconds_per_success':sum(r['allocated_gpu_seconds'] for r in records)/len(good) if good else None,'gpu_seconds_measurement':'allocated one-GPU inference wall-clock including transport, not utilization-integrated kernel time','records':records,'slo_qualified':False,'production_eligible':False}
    Path(args.output).parent.mkdir(parents=True,exist_ok=True);Path(args.output).write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='records'},indent=2))
    if len(good)!=len(records):raise SystemExit(1)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engine',choices=['vllm','sglang'],required=True);p.add_argument('--base-url',required=True);p.add_argument('--model-path',required=True);p.add_argument('--model-id',required=True);p.add_argument('--release-id',required=True);p.add_argument('--image-digest',required=True);p.add_argument('--samples',type=int,default=5);p.add_argument('--output-tokens',type=int,default=32);p.add_argument('--output',required=True);a=p.parse_args()
    if not 1<=a.samples<=10 or not 1<=a.output_tokens<=512:raise SystemExit('Smoke budget exceeded')
    asyncio.run(main(a))
