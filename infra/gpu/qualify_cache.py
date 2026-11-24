"""Explicit dedicated-cache cold profile with guarded GPU0 peer transitions."""
import argparse,re,concurrent.futures,hashlib,json,os,secrets,socket,subprocess,sys,time
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import httpx
from services.workers.text_cache import PINS,digest,control_code_digest,require_cache_device
from services.workers.text_cache_entrypoint import assert_empty_device
from services.workers.gpu_device import fenced
from services.workers.isolated_entrypoint import THREAD_ENV
from services.workers.gpu_policy import DEFAULT_PROFILE,profile_name
from infra.gpu import cache_window

ROOT=Path(__file__).resolve().parents[2]
MODEL=Path('/raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a')
IMAGES={'vllm':'vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833','sglang':'lmsysorg/sglang@sha256:37bbbd3444732a464bbc68dee4fb0164e0ce9e18e2f027f3fc967f1152d3c262'}
def run(command,**kw):guard_docker(command);return subprocess.run(command,check=True,capture_output=True,text=True,**kw)
def sha(path):
 with path.open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()
def launch(engine,cell_id,workspace,port,*,gpu=None):
 gpu=(0 if profile_name()==DEFAULT_PROFILE else 1) if gpu is None else gpu
 require_device(gpu);require_cache_device(gpu)
 if engine not in IMAGES or not re.fullmatch(r'cache-[a-z0-9-]{1,64}',cell_id) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',workspace) or type(port) is not int or not 18320<=port<=18339:raise ValueError('A bounded private dedicated-cache profile is required')
 if profile_name()!=DEFAULT_PROFILE:
  if gpu!=1:raise ValueError('Historical cache proof scope uses GPU1 only')
  return _launch(engine,cell_id,workspace,port,gpu=gpu)
 prepared={}
 with cache_window.window(prepare=lambda docker:prepared.update(prepare(engine,cell_id,docker,port=port))) as docker:
  return _launch(engine,cell_id,workspace,port,gpu=gpu,docker=docker,prepared=prepared)
def port_available(port):
 try:
  with socket.socket() as probe:probe.bind(('127.0.0.1',port))
 except OSError:raise ValueError('The dedicated-cache loopback port is already occupied') from None
def prepare(engine,cell_id,docker=None,*,port=None):
 """Validate every available non-mutating prerequisite before GPU0 eviction."""
 folder=ROOT/'.data/text-cache-candidates'/cell_id
 if folder.exists() or folder.is_symlink():raise ValueError('Cache candidate directory already exists; choose a new cell ID')
 if port is not None:port_available(port)
 if docker is not None:
  names=['tulshe-'+cell_id]+(['tulshe-'+cell_id+'-tokenizer'] if engine=='sglang' else [])
  if any(docker.inspect(name) is not None for name in names):raise ValueError('Cache candidate Docker name already exists; choose a new cell ID')
 image=IMAGES[engine];images=json.loads(run(['docker','image','inspect',image],timeout=10).stdout)
 if not isinstance(images,list) or len(images)!=1 or image not in images[0].get('RepoDigests',[]):raise ValueError('Pinned cache runtime image is unavailable')
 if docker is not None:
  network=docker.call('GET','/networks/tulshe-cache-private',missing=True)
  if network is None or network.get('Internal') is not True:raise ValueError('Prepare the internal tulshe-cache-private network before provisioning a dedicated cache')
 snapshot=json.loads((MODEL/'tulshe-snapshot.json').read_text())
 if snapshot['model_id']!='Qwen/Qwen3.5-9B' or snapshot['upstream_revision']!='c202236235762e1c871ad0ccb60c8ee5ba337b9a' or digest(snapshot['files'])!=snapshot['checkpoint_digest']:raise ValueError('Pinned public text snapshot identity differs')
 def verify(row):
  path=MODEL/row['file']
  if path.parent!=MODEL or path.is_symlink() or path.stat().st_size!=row['size_bytes'] or sha(path)!=row['sha256']:raise ValueError('Pinned text snapshot bytes differ')
 with concurrent.futures.ThreadPoolExecutor(4) as pool:list(pool.map(verify,snapshot['files']))
 return {'snapshot':snapshot,'tokenizer_digest':sha(MODEL/'tokenizer.json'),'template_digest':sha(MODEL/'chat_template.jinja'),'wrapper_sha256':sha(ROOT/'services/workers/text_cache_entrypoint.py')}
def _launch(engine,cell_id,workspace,port,*,gpu,docker=None,prepared=None):
 require_device(gpu)
 shared=cache_window.controller.STATE/'devices/0' if gpu==0 else ROOT/'.data/gpu1-shared'
 lock=f'gpu{gpu}.lock'
 if fenced(shared/lock):raise ValueError('GPU_DEVICE_FENCED')
 assert_empty_device(gpu)
 prepared=prepared or prepare(engine,cell_id,docker);snapshot=prepared['snapshot'];image=IMAGES[engine]
 gpu_uuid=run(['nvidia-smi','-i',str(gpu),'--query-gpu=uuid','--format=csv,noheader,nounits'],timeout=5).stdout.strip()
 if not re.fullmatch(r'GPU-[a-fA-F0-9-]{36}',gpu_uuid):raise ValueError('Assigned GPU identity is unavailable')
 shared.mkdir(parents=True,exist_ok=True,mode=0o700)
 folder=ROOT/'.data/text-cache-candidates'/cell_id;folder.mkdir(parents=True,mode=0o700,exist_ok=False)
 for name in ['inference.token','control.token']:
  fd=os.open(folder/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
  with os.fdopen(fd,'w') as target:target.write(secrets.token_hex(32))
 cfg={'engine':engine,'base_url':f'http://127.0.0.1:{port}','model_id':snapshot['model_id'],'release_id':f'qwen35-9b-{engine}-dedicated-cache-v1','checkpoint_digest':snapshot['checkpoint_digest'],'tokenizer_digest':prepared['tokenizer_digest'],'template_digest':prepared['template_digest'],'image_digest':image.split('@')[1],'upstream_revision':snapshot['upstream_revision'],'workspace_namespace':workspace,'deployment_cell_id':cell_id,'max_input_tokens':1792,'max_output_tokens':128,'context_window':2048,'concurrency':1,'cache_mode':'disabled','chat_template_kwargs':{'enable_thinking':False}}
 (folder/'cell.json').write_text(json.dumps(cfg,indent=2)+'\n');(folder/'cell.json').chmod(0o600)
 image_python='/usr/bin/python3' if engine=='vllm' else '/opt/sglang/bin/python3'
 if engine=='vllm':flags=['--model','/models','--tokenizer','/models','--served-model-name',cfg['model_id'],'--dtype','bfloat16','--max-model-len','2048','--max-num-seqs','1','--max-num-batched-tokens','2048','--gpu-memory-utilization','0.32','--kv-cache-memory-bytes','1073741824','--enable-prefix-caching','--enable-prompt-tokens-details','--limit-mm-per-prompt','{"image":0,"video":0}','--mamba-cache-mode','all','--enforce-eager','--no-enable-log-requests','--disable-log-stats','--disable-uvicorn-access-log','--host','0.0.0.0','--port','8000']
 else:flags=['--model-path','/models','--tokenizer-path','/models','--served-model-name',cfg['model_id'],'--dtype','bfloat16','--context-length','2048','--max-running-requests','1','--mem-fraction-static','0.32','--max-total-tokens','2048','--max-mamba-cache-size','16','--chunked-prefill-size','512','--enable-cache-report','--disable-cuda-graph','--disable-piecewise-cuda-graph','--skip-server-warmup','--tokenizer-worker-num','1','--host','0.0.0.0','--port','8000']
 name='tulshe-'+cell_id;owner=secrets.token_hex(16)
 common=['--label','com.tulshe.cache-cell='+cell_id,'--label',cache_window.LABEL+'='+owner,'--restart','no','--runtime','runc','--user',f'{os.getuid()}:{os.getgid()}','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges:true','--pids-limit','1024','--cpus','8','--memory','64g','--memory-swap','64g','--tmpfs',f'/runtime:rw,exec,nosuid,nodev,size=4g,uid={os.getuid()},gid={os.getgid()},mode=0700','-v',f'{ROOT}/services/workers:/workspace/services/workers:ro','-v',f'{MODEL}:/models:ro','-v',f'{folder}:/cell:ro','-v',f'{shared}:/shared']
 environment={**THREAD_ENV,'TULSHE_GPU_PROFILE':profile_name(),'NVIDIA_VISIBLE_DEVICES':str(gpu),'CUDA_VISIBLE_DEVICES':'0','TULSHE_CACHE_GPU_LOCK':'/shared/'+lock,'TULSHE_CACHE_GPU_UUID':gpu_uuid,'PYTHONPATH':'/workspace','PYTHONDONTWRITEBYTECODE':'1','HOME':'/runtime','TMPDIR':'/runtime','HF_HOME':'/runtime/hf','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','VLLM_NO_USAGE_STATS':'1','DO_NOT_TRACK':'1','TULSHE_CACHE_INFERENCE_TOKEN_FILE':'/cell/inference.token','TULSHE_CACHE_CONTROL_TOKEN_FILE':'/cell/control.token','LOGNAME':'tulshe-cache','USER':'tulshe-cache','XDG_CACHE_HOME':'/runtime/xdg','TRITON_CACHE_DIR':'/runtime/triton','TORCHINDUCTOR_CACHE_DIR':'/runtime/torch'}
 for key,value in environment.items():common+=['-e',key+'='+value]
 # The internal network provides no general egress. Published ingress is loopback.
 network='tulshe-cache-private'
 if subprocess.run(['docker','network','inspect',network],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:run(['docker','network','create','--internal',network],timeout=10)
 if docker is not None and docker.network(network).get('Internal') is not True:raise ValueError('Dedicated cache network must have no external egress')
 command=['docker','run','-d','--name',name,'--network',network,'--gpus','device='+str(gpu),'--shm-size','2g','-p',f'127.0.0.1:{port}:8000',*common,'--entrypoint',image_python,image,'-m','services.workers.text_cache_entrypoint','--engine',engine,'--cell-config','/cell/cell.json',*flags]
 headers={'Authorization':'Bearer '+(folder/'inference.token').read_text().strip(),'X-Workspace-ID':cfg['workspace_namespace'],'X-Release-ID':cfg['release_id']}
 started=time.monotonic();ready=False
 record={'config':cfg,'container_id':'','folder':str(folder),'flags':flags,'gpu':gpu,'image':image,'launch_owner':owner,'creation_intents':[],'control_code_sha256':control_code_digest(),'physical_device_policy':f'exclusive-drained-gpu{gpu}-lifetime-v2','physical_wrapper_sha256':prepared['wrapper_sha256'],'auxiliary_container_ids':[]}
 def save():cache_window.controller.private(folder/'launch.json',record)
 def create(args,primary):
  candidate=args[args.index('--name')+1]
  if docker is None:return run(args,timeout=30).stdout.strip()
  if docker.inspect(candidate) is not None:raise ValueError('Cache candidate name already exists; no container was changed')
  record['creation_intents'].append({'name':candidate,'primary':primary});save()
  values=list(args);values[1]='create';values.remove('-d')
  try:
   result=run(values,timeout=30).stdout.strip()
   if not re.fullmatch(r'[a-f0-9]{64}',result):raise ValueError('Cache create acknowledgement is invalid')
   if cache_window.attest(docker,result,record,primary=primary) is None:raise RuntimeError('Created cache identity is unavailable')
   if primary:record['container_id']=result
   else:record['auxiliary_container_ids'].append(result)
   save();run(['docker','start',result],timeout=30);return result
  except BaseException:
   cache_window.recover(docker,record);save();raise
 save()
 try:
  container=create(command,True);record['container_id']=container
  private_ip=json.loads(run(['docker','inspect',container],timeout=5).stdout)[0]['NetworkSettings']['Networks'][network]['IPAddress'];cfg['base_url']='http://'+private_ip+':8000';cache_window.controller.private(folder/'cell.json',cfg);save()
  if engine=='sglang':
   token_command=['docker','run','-d','--name',name+'-tokenizer','--network',network,*common,'-e','NVIDIA_VISIBLE_DEVICES=void','-e','CUDA_VISIBLE_DEVICES=','-e','TULSHE_TOKENIZER_TOKEN_FILE=/cell/inference.token','-e','TULSHE_CACHE_CELL_CONFIG_FILE=/cell/cell.json','--entrypoint',image_python,image,'-m','services.workers.text_tokenizer','--model-path','/models','--model-id',cfg['model_id'],'--port',str(port+10),'--context-window','2048']
   tokenizer=create(token_command,False)
   if tokenizer not in record['auxiliary_container_ids']:record['auxiliary_container_ids'].append(tokenizer)
   token_ip=json.loads(run(['docker','inspect',tokenizer],timeout=5).stdout)[0]['NetworkSettings']['Networks'][network]['IPAddress'];cfg['tokenizer_base_url']='http://'+token_ip+':'+str(port+10);cache_window.controller.private(folder/'cell.json',cfg);save()
  with httpx.Client(timeout=2,trust_env=False,follow_redirects=False) as client:
   while time.monotonic()-started<300:
    if run(['docker','inspect','--format','{{.State.Running}}',container],timeout=5).stdout.strip()!='true':raise RuntimeError('Dedicated candidate exited before readiness')
    try:
     response=client.get(cfg['base_url']+'/health',headers=headers)
     if response.status_code==200:break
    except httpx.HTTPError:pass
    time.sleep(1)
   else:raise TimeoutError('Dedicated candidate startup exceeded300s')
  ready=True;record['startup_seconds']=time.monotonic()-started;save();return record
 finally:
  try:
   if record['container_id']:
    logs=subprocess.run(['docker','logs',record['container_id']],capture_output=True,text=True,timeout=10);text=logs.stdout+logs.stderr
    for token_name in ['inference.token','control.token']:text=text.replace((folder/token_name).read_text().strip(),'[REDACTED]')
    (folder/'startup.log').write_text(text);(folder/'startup.log').chmod(0o600)
  except Exception:pass # Diagnostics cannot prevent exact failed-start cleanup.
  if not ready:
   if docker is None:cleanup(record)
   else:
    try:cache_window.destroy(docker,record)
    except BaseException:
     cache_window.poison('cache_unconfirmed_failed_start_cleanup');raise

def cleanup(record):
 if record.get('gpu')==0:
  with cache_window.window(record,cleanup=True) as docker:
   try:
    cache_window.controller.private(Path(record['folder'])/'launch.json',record)
    cache_window.destroy(docker,record)
    cache_window.controller.private(Path(record['folder'])/'launch.json',record)
   except BaseException:
    cache_window.poison('cache_unconfirmed_cleanup_or_drain');raise
  return
 if profile_name()==DEFAULT_PROFILE:raise ValueError('Use an explicit historical profile to clean up a legacy GPU1 launch record')
 for ident in [record['container_id'],*record.get('auxiliary_container_ids',[])]:subprocess.run(['docker','rm','--force',ident],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)

def main(argv=None):
 parser=argparse.ArgumentParser();parser.add_argument('--engine',choices=list(IMAGES));parser.add_argument('--cell-id');parser.add_argument('--workspace');parser.add_argument('--port',type=int);parser.add_argument('--gpu',type=int);parser.add_argument('--cleanup-launch-record',type=Path);parser.add_argument('--run',action='store_true');args=parser.parse_args(argv)
 if not args.run:raise SystemExit('Explicit --run is required to launch an isolated cache candidate')
 if args.cleanup_launch_record:
  path=args.cleanup_launch_record
  if path.is_symlink() or not path.is_file() or path.stat().st_size>1048576 or path.stat().st_mode&0o077:raise ValueError('A bounded private launch record is required')
  record=json.loads(path.read_text())
  if Path(record['folder']).resolve()!=path.parent.resolve() or not path.parent.resolve().is_relative_to((ROOT/'.data/text-cache-candidates').resolve()):raise ValueError('Cache launch record is outside project custody')
  if record.get('gpu')!=0:raise ValueError('Current dedicated text caches require physical GPU0')
  cache_window.runtime_environment();cleanup(record);print(json.dumps({'destroyed':True,'cell_id':record['config']['deployment_cell_id'],'gpu':0}));return
 if not all([args.engine,args.cell_id,args.workspace,args.port]):parser.error('Choose engine,cell-id,workspace and port for provisioning')
 if args.gpu not in (None,0):raise ValueError('Current dedicated text caches require physical GPU0')
 cache_window.runtime_environment()
 record=launch(args.engine,args.cell_id,args.workspace,args.port,gpu=args.gpu);print(json.dumps({'cell_id':args.cell_id,'engine':args.engine,'gpu':record['gpu'],'startup_seconds':record['startup_seconds'],'launch_record':str(Path(record['folder'])/'launch.json')}))
if __name__=='__main__':main()
