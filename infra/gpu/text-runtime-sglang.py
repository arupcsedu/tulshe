#!/usr/bin/env python3
"""Persistent9B SGLang compatibility cell plus same-build private tokenizer."""
import hashlib,json,os,subprocess,time,urllib.request,urllib.error
from pathlib import Path
import sys
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2]
IMAGE='lmsysorg/sglang@sha256:b2947675b7736f6e51b18d0f1ef248fba904058b3c5340b2cf69db8b60f5a346'
MODEL=Path('/raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a')
def run(cmd,**kwargs):guard_docker(cmd);return subprocess.run(cmd,check=True,capture_output=True,text=True,**kwargs)
def main():
 require_device(2)
 memory=int(run(['nvidia-smi','-i','2','--query-gpu=memory.used','--format=csv,noheader,nounits']).stdout.strip())
 if memory>1000:raise ValueError('Reserved GPU2 is not idle')
 snapshot=json.loads((MODEL/'tulshe-snapshot.json').read_text());folder=ROOT/'.data';token_file=folder/'research-runtime.token'
 if not token_file.exists():
  fd=os.open(token_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(os.urandom(32).hex())
 token=token_file.read_text().strip();env={**os.environ,'TULSHE_SGLANG_SERVICE_TOKEN':token};started=time.monotonic()
 run(['docker','run','-d','--name','tulshe-research-tokenizer','-p','127.0.0.1:18002:18002','-v',f'{ROOT}:/workspace:ro','-v',f'{MODEL}:/models:ro','-v',f'{token_file}:/run/token:ro','-e','PYTHONPATH=/workspace','-e','TULSHE_TOKENIZER_TOKEN_FILE=/run/token','-e','HF_HUB_OFFLINE=1','--entrypoint','/usr/bin/python3',IMAGE,'-m','services.workers.text_tokenizer','--model-path','/models'])
 flags=['--model-path','/models','--tokenizer-path','/models','--served-model-name',snapshot['model_id'],'--dtype','bfloat16','--context-length','10000','--max-running-requests','1','--mem-fraction-static','0.70','--disable-radix-cache','--host','0.0.0.0','--port','8000']
 bootstrap='import os,runpy,sys;sys.argv=["sglang.launch_server"]+'+repr(flags)+"+['--api-key',os.environ['TULSHE_SGLANG_SERVICE_TOKEN']];runpy.run_module('sglang.launch_server',run_name='__main__')"
 run(['docker','run','-d','--name','tulshe-research-gpu2','--gpus','device=2','--shm-size','4g','-p','127.0.0.1:18001:8000','-v',f'{MODEL}:/models:ro','-e','TULSHE_SGLANG_SERVICE_TOKEN','-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1','--entrypoint','/usr/bin/python3',IMAGE,'-c',bootstrap],env=env)
 while time.monotonic()-started<180:
  try:
   for port in [18001,18002]:
    req=urllib.request.Request(f'http://127.0.0.1:{port}/health',headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(req,timeout=2) as response:
     if response.status!=200:raise ValueError('Not ready')
   break
  except (urllib.error.URLError,TimeoutError,ConnectionError):pass
  time.sleep(1)
 else:raise TimeoutError('SGLang/tokenizer startup budget exhausted')
 def sha(file):
  with open(file,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
 cfg={'engine':'sglang','base_url':'http://127.0.0.1:18001','tokenizer_base_url':'http://127.0.0.1:18002','model_id':snapshot['model_id'],'release_id':'qwen35-9b-c2022362-sglang-059','checkpoint_digest':snapshot['checkpoint_digest'],'upstream_revision':snapshot['upstream_revision'],'tokenizer_digest':sha(MODEL/'tokenizer.json'),'template_digest':sha(MODEL/'chat_template.jinja'),'image_digest':IMAGE.split('@')[1],'max_input_tokens':8000,'max_output_tokens':2000,'context_window':10000,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False},'startup_seconds':time.monotonic()-started,'persistent':True,'qualification':'9B compatibility profile only;27B/32K/64K unqualified','production_eligible':False}
 (folder/'research-runtime.json').write_text(json.dumps(cfg,indent=2)+'\n');print(json.dumps(cfg,indent=2))
if __name__=='__main__':main()
