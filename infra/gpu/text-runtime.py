#!/usr/bin/env python3
"""Persistent private vLLM9B staging worker; one reserved A100 and immutable pins."""
import argparse,hashlib,json,os,subprocess,time,urllib.request,urllib.error
from pathlib import Path
import sys
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2]
IMAGE='vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'
MODEL=Path('/raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a')
def run(command,**kwargs):guard_docker(command);return subprocess.run(command,check=True,capture_output=True,text=True,**kwargs)
def main(args):
 require_device(0)
 if args.gpu!=0:raise ValueError('Persistent interactive worker is reserved onGPU0')
 snapshot=json.loads((MODEL/'tulshe-snapshot.json').read_text())
 for row in snapshot['files']:
  with open(MODEL/row['file'],'rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
  if actual!=row['sha256']:raise ValueError('Pinned text snapshot failed integrity')
 folder=ROOT/'.data';folder.mkdir(exist_ok=True);token_file=folder/'text-runtime.token'
 if not token_file.exists():
  fd=os.open(token_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(os.urandom(32).hex())
 token=token_file.read_text().strip();name='tulshe-text-gpu0'
 flags=['--model','/models','--tokenizer','/models','--served-model-name',snapshot['model_id'],'--dtype','bfloat16','--max-model-len','10000','--max-num-seqs','2','--gpu-memory-utilization','0.70','--no-enable-prefix-caching','--enforce-eager','--no-enable-log-requests','--disable-log-stats','--host','0.0.0.0','--port','8000']
 bootstrap='import os,runpy,sys;sys.argv=["vllm.entrypoints.openai.api_server"]+'+repr(flags)+"+['--api-key',os.environ['TULSHE_TEXT_SERVICE_TOKEN']];runpy.run_module('vllm.entrypoints.openai.api_server',run_name='__main__')"
 env={**os.environ,'TULSHE_TEXT_SERVICE_TOKEN':token};started=time.monotonic()
 run(['docker','run','-d','--name',name,'--gpus','device=0','--shm-size','4g','-p','127.0.0.1:18000:8000','-v',f'{MODEL}:/models:ro','-e','TULSHE_TEXT_SERVICE_TOKEN','-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1','-e','VLLM_NO_USAGE_STATS=1','--entrypoint','/usr/bin/python3',IMAGE,'-c',bootstrap],env=env,timeout=30)
 try:
  while time.monotonic()-started<300:
   if run(['docker','inspect','--format','{{.State.Running}}',name]).stdout.strip()!='true':raise RuntimeError('Pinned text runtime exited before readiness')
   try:
    req=urllib.request.Request('http://127.0.0.1:18000/health',headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(req,timeout=2) as response:
     if response.status==200:break
   except (urllib.error.URLError,TimeoutError,ConnectionError):pass
   time.sleep(1)
  else:raise TimeoutError('Text runtime exceeded bounded startup budget')
  def sha(file):
   with open(file,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
  result={'engine':'vllm','base_url':'http://127.0.0.1:18000','model_id':snapshot['model_id'],'release_id':'qwen35-9b-c2022362-vllm-0191','checkpoint_digest':snapshot['checkpoint_digest'],'upstream_revision':snapshot['upstream_revision'],'tokenizer_digest':sha(MODEL/'tokenizer.json'),'template_digest':sha(MODEL/'chat_template.jinja'),'image_digest':IMAGE.split('@')[1],'max_input_tokens':8000,'max_output_tokens':2000,'context_window':10000,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False},'startup_seconds':time.monotonic()-started,'persistent':True,'qualification':'gpu-staging-smoke-only','production_eligible':False}
  (folder/'text-runtime.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
 finally:
  logs=subprocess.run(['docker','logs',name],capture_output=True,text=True)
  (folder/'text-runtime-startup.log').write_text((logs.stdout+logs.stderr).replace(token,'[REDACTED]'))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--gpu',type=int,default=0);main(p.parse_args())
