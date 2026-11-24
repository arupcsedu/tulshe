"""Explicit pinned27B/BF16/32K compatibility cell; replaces only owned9B GPU2."""
import hashlib,json,os,subprocess,time,urllib.request,urllib.error
from pathlib import Path
import sys
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2]
IMAGE='lmsysorg/sglang@sha256:37bbbd3444732a464bbc68dee4fb0164e0ce9e18e2f027f3fc967f1152d3c262'
MODEL=Path('/raid/arup/.cache/tulshe-models/Qwen3.8-27B/37561816e66b5b9153b1b64c10968c18c1e6f4a0')
MODEL_ID='Qwen/Qwen3.8-27B';REVISION='37561816e66b5b9153b1b64c10968c18c1e6f4a0'
def run(args,**kw):guard_docker(args);return subprocess.run(args,check=True,capture_output=True,text=True,**kw)
def sha(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
 require_device(2)
 from services.workers.media.native.pins import verify_snapshot
 manifest=verify_snapshot(MODEL,MODEL_ID,REVISION,'08178da8ece36df9cdc65e6de0535788cf6b205ed1a61020bde3b2910c607566');folder=ROOT/'.data';token_file=folder/'research-runtime.token';token=token_file.read_text().strip()
 versions=json.loads(run(['docker','run','--rm','--entrypoint','/opt/sglang/bin/python3',IMAGE,'-c','import importlib.metadata as m,json; print(json.dumps({n:m.version(n) for n in ["sglang","torch","transformers"]}))'],timeout=60).stdout.strip().splitlines()[-1])
 evidence=ROOT/'services/workers/text-evidence/qwen38-27b';evidence.mkdir(parents=True,exist_ok=True)
 # Root explicitly reserved replacement of these owned compatibility containers.
 for name in ['tulshe-research-gpu2','tulshe-research-tokenizer']:
  result=subprocess.run(['docker','inspect',name],capture_output=True,text=True)
  if result.returncode==0:
   logs=subprocess.run(['docker','logs',name],capture_output=True,text=True);(evidence/(name+'-previous9b.log')).write_text((logs.stdout+logs.stderr).replace(token,'[REDACTED]'))
   run(['docker','stop',name],timeout=30);run(['docker','rm',name])
 old_config=folder/'research-runtime.json'
 if old_config.exists():old_config.rename(folder/'research-runtime-previous9b.json')
 memory=int(run(['nvidia-smi','-i','2','--query-gpu=memory.used','--format=csv,noheader,nounits']).stdout.strip())
 if memory>1000:raise ValueError('Reserved GPU2 is not idle after owned-cell replacement')
 started=time.monotonic();hardware=run(['nvidia-smi','-i','2','--query-gpu=index,uuid,name,driver_version,memory.total','--format=csv,noheader,nounits']).stdout.strip()
 common=['-v',f'{ROOT}:/workspace:ro','-v',f'{MODEL}:/models:ro','-v',f'{token_file}:/run/token:ro','-e','PYTHONPATH=/workspace','-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1']
 run(['docker','run','-d','--name','tulshe-research-tokenizer','-p','127.0.0.1:18002:18002',*common,'-e','TULSHE_TOKENIZER_TOKEN_FILE=/run/token','--entrypoint','/opt/sglang/bin/python3',IMAGE,'-m','services.workers.text_tokenizer','--model-path','/models','--model-id',MODEL_ID,'--context-window','32768','--max-message-characters','262144'])
 flags=['--model-path','/models','--tokenizer-path','/models','--served-model-name',MODEL_ID,'--dtype','bfloat16','--context-length','32768','--max-running-requests','1','--mem-fraction-static','0.88','--max-total-tokens','32768','--max-mamba-cache-size','1','--chunked-prefill-size','2048','--disable-radix-cache','--host','0.0.0.0','--port','8000']
 run(['docker','run','-d','--name','tulshe-research-gpu2','--gpus','device=2','--shm-size','4g','-p','127.0.0.1:18001:8000',*common,'-e','TULSHE_ENGINE_TOKEN_FILE=/run/token','--entrypoint','/opt/sglang/bin/python3',IMAGE,'-m','services.workers.text_runtime_entry',*flags])
 try:
  while time.monotonic()-started<300:
   if run(['docker','inspect','--format','{{.State.Running}}','tulshe-research-gpu2']).stdout.strip()!='true':raise RuntimeError('Pinned27B engine exited before readiness')
   try:
    for port in [18001,18002]:
     request=urllib.request.Request(f'http://127.0.0.1:{port}/health',headers={'Authorization':'Bearer '+token})
     with urllib.request.urlopen(request,timeout=2) as response:
      if response.status!=200:raise ValueError('Runtime not ready')
    break
   except (urllib.error.URLError,TimeoutError,ConnectionError):pass
   time.sleep(1)
  else:raise TimeoutError('Pinned27B startup deadline expired')
  cfg={'engine':'sglang','base_url':'http://127.0.0.1:18001','tokenizer_base_url':'http://127.0.0.1:18002','model_id':MODEL_ID,'release_id':'qwen38-27b-37561816-sglang-0519','checkpoint_digest':manifest['checkpoint_digest'],'upstream_revision':REVISION,'tokenizer_digest':sha(MODEL/'tokenizer.json'),'template_digest':sha(MODEL/'chat_template.jinja'),'image_digest':IMAGE.split('@')[1],'max_input_tokens':30000,'max_output_tokens':2000,'context_window':32768,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False},'startup_seconds':time.monotonic()-started,'persistent':True,'qualification':'Exact27B32K compatibility only; full research quality/load and64K unqualified','production_eligible':False,'runtime_versions':versions}
  old_config.write_text(json.dumps(cfg,indent=2)+'\n')
  (evidence/'runtime.json').write_text(json.dumps({'configuration':cfg,'hardware':hardware,'flags':flags,'candidate_sha':run(['git','rev-parse','HEAD'],cwd=ROOT).stdout.strip(),'source_sha256':{str(p.relative_to(ROOT)):sha(p) for p in [ROOT/'services/workers/text_tokenizer.py',ROOT/'services/workers/text_runtime_entry.py',Path(__file__).resolve()]}},indent=2)+'\n')
  print(json.dumps(cfg,indent=2))
 finally:
  for name in ['tulshe-research-gpu2','tulshe-research-tokenizer']:
   logs=subprocess.run(['docker','logs',name],capture_output=True,text=True);(evidence/(name+'.log')).write_text((logs.stdout+logs.stderr).replace(token,'[REDACTED]'))
if __name__=='__main__':main()
