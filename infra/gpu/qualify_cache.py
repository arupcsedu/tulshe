"""Explicit isolated cache-cell launcher; never modifies canonical runtimes."""
import argparse,re,concurrent.futures,hashlib,json,os,secrets,subprocess,sys,time
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import httpx
from services.workers.text_cache import PINS,digest,control_code_digest
from services.workers.text_cache_entrypoint import assert_empty_device
from services.workers.gpu_device import fenced
from services.workers.isolated_entrypoint import THREAD_ENV

ROOT=Path(__file__).resolve().parents[2]
MODEL=Path('/raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a')
IMAGES={'vllm':'vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833','sglang':'lmsysorg/sglang@sha256:37bbbd3444732a464bbc68dee4fb0164e0ce9e18e2f027f3fc967f1152d3c262'}
def run(command,**kw):guard_docker(command);return subprocess.run(command,check=True,capture_output=True,text=True,**kw)
def sha(path):
 with path.open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()
def launch(engine,cell_id,workspace,port,*,gpu=1):
 require_device(gpu)
 if gpu!=1 or not re.fullmatch(r'cache-[a-z0-9-]{1,64}',cell_id) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',workspace) or not 18320<=port<=18339:raise ValueError('Only the assigned GPU1 isolated cache window is allowed')
 if fenced(ROOT/'.data/gpu1-shared/gpu1.lock'):raise ValueError('GPU_DEVICE_FENCED')
 assert_empty_device(1)
 gpu_uuid=run(['nvidia-smi','-i','1','--query-gpu=uuid','--format=csv,noheader,nounits'],timeout=5).stdout.strip()
 if not re.fullmatch(r'GPU-[a-fA-F0-9-]{36}',gpu_uuid):raise ValueError('Assigned GPU identity is unavailable')
 shared=ROOT/'.data/gpu1-shared';shared.mkdir(parents=True,exist_ok=True,mode=0o700)
 image=IMAGES[engine];run(['docker','image','inspect',image],timeout=10)
 snapshot=json.loads((MODEL/'tulshe-snapshot.json').read_text())
 if snapshot['model_id']!='Qwen/Qwen3.5-9B' or snapshot['upstream_revision']!='c202236235762e1c871ad0ccb60c8ee5ba337b9a' or digest(snapshot['files'])!=snapshot['checkpoint_digest']:raise ValueError('Pinned public text snapshot identity differs')
 def verify(row):
  path=MODEL/row['file']
  if path.parent!=MODEL or path.is_symlink() or path.stat().st_size!=row['size_bytes'] or sha(path)!=row['sha256']:raise ValueError('Pinned text snapshot bytes differ')
 with concurrent.futures.ThreadPoolExecutor(4) as pool:list(pool.map(verify,snapshot['files']))
 folder=ROOT/'.data/text-cache-candidates'/cell_id;folder.mkdir(parents=True,mode=0o700,exist_ok=False)
 for name in ['inference.token','control.token']:
  fd=os.open(folder/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
  with os.fdopen(fd,'w') as target:target.write(secrets.token_hex(32))
 cfg={'engine':engine,'base_url':f'http://127.0.0.1:{port}','model_id':snapshot['model_id'],'release_id':f'qwen35-9b-{engine}-dedicated-cache-v1','checkpoint_digest':snapshot['checkpoint_digest'],'tokenizer_digest':sha(MODEL/'tokenizer.json'),'template_digest':sha(MODEL/'chat_template.jinja'),'image_digest':image.split('@')[1],'upstream_revision':snapshot['upstream_revision'],'workspace_namespace':workspace,'deployment_cell_id':cell_id,'max_input_tokens':1792,'max_output_tokens':128,'context_window':2048,'concurrency':1,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False}}
 (folder/'cell.json').write_text(json.dumps(cfg,indent=2)+'\n');(folder/'cell.json').chmod(0o600)
 image_python='/usr/bin/python3' if engine=='vllm' else '/opt/sglang/bin/python3'
 if engine=='vllm':flags=['--model','/models','--tokenizer','/models','--served-model-name',cfg['model_id'],'--dtype','bfloat16','--max-model-len','2048','--max-num-seqs','1','--max-num-batched-tokens','2048','--gpu-memory-utilization','0.32','--kv-cache-memory-bytes','1073741824','--enable-prefix-caching','--enable-prompt-tokens-details','--limit-mm-per-prompt','{"image":0,"video":0}','--mamba-cache-mode','all','--enforce-eager','--no-enable-log-requests','--disable-log-stats','--disable-uvicorn-access-log','--host','0.0.0.0','--port','8000']
 else:flags=['--model-path','/models','--tokenizer-path','/models','--served-model-name',cfg['model_id'],'--dtype','bfloat16','--context-length','2048','--max-running-requests','1','--mem-fraction-static','0.32','--max-total-tokens','2048','--max-mamba-cache-size','16','--chunked-prefill-size','512','--enable-cache-report','--disable-cuda-graph','--disable-piecewise-cuda-graph','--skip-server-warmup','--tokenizer-worker-num','1','--host','0.0.0.0','--port','8000']
 name='tulshe-'+cell_id
 common=['--label','com.tulshe.cache-cell='+cell_id,'--user',f'{os.getuid()}:{os.getgid()}','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges:true','--pids-limit','1024','--cpus','8','--memory','64g','--memory-swap','64g','--tmpfs',f'/runtime:rw,exec,nosuid,nodev,size=4g,uid={os.getuid()},gid={os.getgid()},mode=0700','-v',f'{ROOT}/services/workers:/workspace/services/workers:ro','-v',f'{MODEL}:/models:ro','-v',f'{folder}:/cell:ro','-v',f'{shared}:/shared']
 environment={**THREAD_ENV,'TULSHE_CACHE_GPU_LOCK':'/shared/gpu1.lock','TULSHE_CACHE_GPU_UUID':gpu_uuid,'PYTHONPATH':'/workspace','PYTHONDONTWRITEBYTECODE':'1','HOME':'/runtime','TMPDIR':'/runtime','HF_HOME':'/runtime/hf','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','VLLM_NO_USAGE_STATS':'1','DO_NOT_TRACK':'1','TULSHE_CACHE_INFERENCE_TOKEN_FILE':'/cell/inference.token','TULSHE_CACHE_CONTROL_TOKEN_FILE':'/cell/control.token','LOGNAME':'tulshe-cache','USER':'tulshe-cache','XDG_CACHE_HOME':'/runtime/xdg','TRITON_CACHE_DIR':'/runtime/triton','TORCHINDUCTOR_CACHE_DIR':'/runtime/torch'}
 for key,value in environment.items():common+=['-e',key+'='+value]
 # The internal network provides no general egress. Published ingress is loopback.
 network='tulshe-cache-private'
 if subprocess.run(['docker','network','inspect',network],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:run(['docker','network','create','--internal',network],timeout=10)
 command=['docker','run','-d','--name',name,'--network',network,'--gpus','device='+str(gpu),'--shm-size','2g','-p',f'127.0.0.1:{port}:8000',*common,'--entrypoint',image_python,image,'-m','services.workers.text_cache_entrypoint','--engine',engine,'--cell-config','/cell/cell.json',*flags]
 started=time.monotonic();container=run(command,timeout=30).stdout.strip();private_ip=json.loads(run(['docker','inspect',container],timeout=5).stdout)[0]['NetworkSettings']['Networks'][network]['IPAddress'];cfg['base_url']='http://'+private_ip+':8000';(folder/'cell.json').write_text(json.dumps(cfg,indent=2)+'\n');record={'config':cfg,'container_id':container,'folder':str(folder),'flags':flags,'gpu':gpu,'image':image,'control_code_sha256':control_code_digest(),'physical_device_policy':'exclusive-drained-gpu1-lifetime-v1','physical_wrapper_sha256':sha(ROOT/'services/workers/text_cache_entrypoint.py'),'auxiliary_container_ids':[]};(folder/'launch.json').write_text(json.dumps(record,indent=2)+'\n')
 headers={'Authorization':'Bearer '+(folder/'inference.token').read_text().strip(),'X-Workspace-ID':workspace,'X-Release-ID':cfg['release_id']}
 ready=False
 try:
  if engine=='sglang':
   cfg['tokenizer_base_url']=f'http://127.0.0.1:{port+10}'
   token_command=['docker','run','-d','--name',name+'-tokenizer','--network',network,'-p',f'127.0.0.1:{port+10}:{port+10}',*common,'-e','TULSHE_TOKENIZER_TOKEN_FILE=/cell/inference.token','-e','TULSHE_CACHE_CELL_CONFIG_FILE=/cell/cell.json','--entrypoint',image_python,image,'-m','services.workers.text_tokenizer','--model-path','/models','--model-id',cfg['model_id'],'--port',str(port+10),'--context-window','2048']
   record['auxiliary_container_ids'].append(run(token_command,timeout=30).stdout.strip());token_ip=json.loads(run(['docker','inspect',record['auxiliary_container_ids'][-1]],timeout=5).stdout)[0]['NetworkSettings']['Networks'][network]['IPAddress'];cfg['tokenizer_base_url']='http://'+token_ip+':'+str(port+10);(folder/'cell.json').write_text(json.dumps(cfg,indent=2)+'\n');record['config']=cfg;(folder/'launch.json').write_text(json.dumps(record,indent=2)+'\n')
  with httpx.Client(timeout=2,trust_env=False) as client:
   while time.monotonic()-started<300:
    if run(['docker','inspect','--format','{{.State.Running}}',container],timeout=5).stdout.strip()!='true':raise RuntimeError('Dedicated candidate exited before readiness')
    try:
     response=client.get(cfg['base_url']+'/health',headers=headers)
     if response.status_code==200:break
    except httpx.HTTPError:pass
    time.sleep(1)
   else:raise TimeoutError('Dedicated candidate startup exceeded300s')
  ready=True;record['startup_seconds']=time.monotonic()-started;(folder/'launch.json').write_text(json.dumps(record,indent=2)+'\n');return record
 finally:
  logs=subprocess.run(['docker','logs',container],capture_output=True,text=True);text=logs.stdout+logs.stderr
  for name in ['inference.token','control.token']:text=text.replace((folder/name).read_text().strip(),'[REDACTED]')
  (folder/'startup.log').write_text(text)
  if not ready:cleanup(record)
def cleanup(record):
 for ident in [record['container_id'],*record.get('auxiliary_container_ids',[])]:subprocess.run(['docker','rm','--force',ident],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
def main():
 parser=argparse.ArgumentParser();parser.add_argument('--engine',choices=list(IMAGES),required=True);parser.add_argument('--cell-id',required=True);parser.add_argument('--workspace',required=True);parser.add_argument('--port',type=int,required=True);parser.add_argument('--run',action='store_true');args=parser.parse_args()
 if not args.run:raise SystemExit('Explicit --run is required to launch an isolated cache candidate')
 record=launch(args.engine,args.cell_id,args.workspace,args.port);print(json.dumps({'cell_id':args.cell_id,'engine':args.engine,'startup_seconds':record['startup_seconds'],'launch_record':str(Path(record['folder'])/'launch.json')}))
if __name__=='__main__':main()
