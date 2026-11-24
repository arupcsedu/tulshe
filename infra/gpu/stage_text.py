#!/usr/bin/env python3
"""Reserve one local GPU, launch a pinned offline runtime, smoke and clean up."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
ROOT=Path(__file__).resolve().parents[2]
def run(cmd,**kwargs):guard_docker(cmd);return subprocess.run(cmd,check=True,capture_output=True,text=True,**kwargs)
def main(args):
    require_device(args.gpu_index)
    if not re.fullmatch(r'[^\s]+@sha256:[0-9a-f]{64}',args.image):raise ValueError('An immutable image@sha256 digest is required')
    if args.gpu_index not in [0,1,2,4] or not 1<=args.samples<=5 or not 1<=args.startup_timeout<=300:raise ValueError('Explicit bounded A100 staging profile required; display GPU3 is forbidden')
    lock=open(f'/tmp/tulshe-gpu-{args.gpu_index}.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    model=Path(args.model_path).resolve();snapshot=json.loads((model/'tulshe-snapshot.json').read_text())
    for row in snapshot['files']:
        path=model/row['file']
        if path.parent!=model or path.stat().st_size!=row['size_bytes']:raise ValueError('Snapshot contains invalid file metadata')
        with open(path,'rb') as file:actual=hashlib.file_digest(file,'sha256').hexdigest()
        if actual!=row['sha256']:raise ValueError('Snapshot file digest changed: '+row['file'])
    observed=json.loads(run(['docker','image','inspect',args.image]).stdout)[0]
    if args.image not in observed.get('RepoDigests',[]):raise ValueError('Pinned runtime image is not available locally; pull explicitly before this profile')
    hardware=run(['nvidia-smi','-i',str(args.gpu_index),'--query-gpu=index,uuid,name,driver_version,memory.used','--format=csv,noheader,nounits']).stdout.strip()
    if 'A100' not in hardware or int(hardware.split(',')[-1].strip())>1000:raise ValueError('Reserved A100 is not idle')
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    name=f'tulshe-stage-{args.engine}-gpu{args.gpu_index}';key=os.urandom(32).hex();env={**os.environ,'TULSHE_INFERENCE_API_KEY':key}
    if args.engine=='vllm':
        module='vllm.entrypoints.openai.api_server'
        flags=['--model','/models','--tokenizer','/models','--served-model-name',snapshot['model_id'],'--dtype','bfloat16','--max-model-len','10000','--max-num-seqs','1','--gpu-memory-utilization','0.70','--no-enable-prefix-caching','--enforce-eager','--no-enable-log-requests','--host','0.0.0.0','--port','8000']
    else:
        module='sglang.launch_server'
        flags=['--model-path','/models','--tokenizer-path','/models','--served-model-name',snapshot['model_id'],'--dtype','bfloat16','--context-length','10000','--max-running-requests','1','--mem-fraction-static','0.70','--disable-radix-cache','--host','0.0.0.0','--port','8000']
    bootstrap='import os,runpy,sys; sys.argv=['+repr(module)+']+'+repr(flags)+"+['--api-key',os.environ['TULSHE_INFERENCE_API_KEY']]; runpy.run_module("+repr(module)+",run_name='__main__')"
    cmd=['docker','run','-d','--name',name,'--gpus',f'device={args.gpu_index}','--shm-size','4g','-p',f'127.0.0.1:{args.port}:8000','-v',f'{model}:/models:ro','-e','TULSHE_INFERENCE_API_KEY','-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1','-e','HF_HUB_DISABLE_TELEMETRY=1','-e','VLLM_NO_USAGE_STATS=1','--entrypoint','/usr/bin/python3',args.image,'-c',bootstrap]
    started=time.monotonic();peak=0;result=None;launched=False
    try:
        run(cmd,env=env,timeout=30);launched=True
        while time.monotonic()-started<args.startup_timeout:
            running=run(['docker','inspect','--format','{{.State.Running}}',name]).stdout.strip()
            if running!='true':raise RuntimeError('Runtime exited during startup')
            peak=max(peak,int(run(['nvidia-smi','-i',str(args.gpu_index),'--query-gpu=memory.used','--format=csv,noheader,nounits']).stdout.strip()))
            try:
                req=urllib.request.Request(f'http://127.0.0.1:{args.port}/health',headers={'Authorization':'Bearer '+key})
                with urllib.request.urlopen(req,timeout=2) as response:
                    if response.status==200:break
            except (urllib.error.URLError,TimeoutError,ConnectionError):pass
            time.sleep(1)
        else:raise TimeoutError('Runtime startup budget exhausted')
        startup=time.monotonic()-started
        qualification=['docker','run','--rm','--user',f'{os.getuid()}:{os.getgid()}','--gpus',f'device={args.gpu_index}','--network','host','-e','TULSHE_INFERENCE_API_KEY','-v',f'{model}:/models:ro','-v',f'{ROOT}:/workspace:ro','-v',f'{output}:/evidence','--entrypoint','/usr/bin/python3',args.image,'/workspace/infra/gpu/qualify_text.py','--engine',args.engine,'--base-url',f'http://127.0.0.1:{args.port}','--model-path','/models','--model-id',snapshot['model_id'],'--release-id',args.release_id,'--image-digest',args.image.split('@')[1],'--samples',str(args.samples),'--output','/evidence/result.json']
        guard_docker(qualification)
        completed=subprocess.run(qualification,env=env,capture_output=True,text=True,timeout=180)
        (output/'harness.log').write_text((completed.stdout+completed.stderr).replace(key,'[REDACTED]'))
        if (output/'result.json').exists():
            result=json.loads((output/'result.json').read_text());result.update(server_startup_seconds=startup,host_hardware=hardware,peak_vram_mib=max(peak,result['peak_vram_mib']),command_exit_code=completed.returncode)
        else:result={'profile':'gpu-staging-smoke','status':'failed','reason':'Harness did not produce a result','command_exit_code':completed.returncode,'hardware':hardware,'engine':args.engine,'image':args.image,'upstream_revision':snapshot['upstream_revision'],'slo_qualified':False,'production_eligible':False}
        if completed.returncode:raise RuntimeError('Actual runtime harness failed; see sanitized harness.log')
    except BaseException as error:
        if result is None:result={'profile':'gpu-staging-smoke','status':'failed','reason':str(error),'engine':args.engine,'image':args.image,'upstream_revision':snapshot['upstream_revision'],'hardware':hardware,'peak_vram_mib':peak,'elapsed_seconds':time.monotonic()-started,'slo_qualified':False,'production_eligible':False}
        result['status']='failed';raise
    finally:
        if launched:
            logs=subprocess.run(['docker','logs',name],capture_output=True,text=True)
            (output/'runtime.log').write_text((logs.stdout+logs.stderr).replace(key,'[REDACTED]'))
            subprocess.run(['docker','stop','--time','10',name],capture_output=True,timeout=30)
            subprocess.run(['docker','rm',name],capture_output=True,timeout=30)
        if result is not None:(output/'result.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
        fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
    print(json.dumps({k:v for k,v in result.items() if k!='records'},indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engine',choices=['vllm','sglang'],required=True);p.add_argument('--image',required=True);p.add_argument('--model-path',required=True);p.add_argument('--release-id',required=True);p.add_argument('--gpu-index',type=int,required=True);p.add_argument('--port',type=int,default=18000);p.add_argument('--samples',type=int,default=5);p.add_argument('--startup-timeout',type=int,default=300);p.add_argument('--output',required=True);main(p.parse_args())
