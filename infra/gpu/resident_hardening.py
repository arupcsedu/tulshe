"""Reviewable source-only resident clones; no action without an explicit phase.

Original Docker inspection (which may contain old inline credentials) stays in
ignored0600 snapshots. Plans contain file references/digests, never credential
values. Build is CPU/offline; apply requires an independently scheduled idle pool.
"""
import argparse,ast,asyncio,contextlib,fcntl,hashlib,ipaddress,json,os,re,secrets,shutil,signal,socket,stat,subprocess,sys,time
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import httpx
from services.workers.gpu_device import fenced
ROOT=Path(__file__).resolve().parents[2];STATE=ROOT/'.data/resident-hardening';MODEL_ROOT=Path('/raid/arup/.cache/tulshe-models');LABEL='com.tulshe.resident-cell'
SPECS={
 'tulshe-text-gpu0':('vllm',0,18000,8000,'/usr/bin/python3','text-runtime.token','gpu-text',64,2048),
 'tulshe-research-gpu2':('sglang',2,18001,8000,'/opt/sglang/bin/python3','research-runtime.token','gpu-research',96,2048),
 'tulshe-research-tokenizer':('tokenizer',None,18002,18002,'/opt/sglang/bin/python3','research-runtime.token','gpu-research',8,512),
 'tulshe-speech-gpu4':('media',4,18104,18104,'/usr/bin/python3','media-runtime.token','gpu-media',64,1024),
 'tulshe-music-gpu4':('media',4,18105,18105,'/usr/bin/python3','media-runtime.token','gpu-media',64,1024),
 'tulshe-video-gpu4':('media',4,18106,18106,'/usr/bin/python3','media-runtime.token','gpu-media',64,1024),
 'tulshe-effects-gpu4':('media',4,18107,18107,'/usr/bin/python3','media-runtime.token','gpu-media',64,1024),
 'tulshe-conditioned-image-gpu4':('conditioned',4,18108,18108,'/usr/bin/python3','conditioned-runtime/service.token','gpu-media',64,1024),
}
MODULES={'media':'services.workers.media.native.server','conditioned':'services.workers.media.native.conditioned_server','sglang':'services.workers.text_runtime_entry','tokenizer':'services.workers.text_tokenizer'}
SAFE_DESTINATIONS={'/models','/codec','/runtime','/shared','/broker','/run/profile.json','/run/decode-runtime.json'}
THREADS={'OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'1','BLIS_NUM_THREADS':'1','VECLIB_MAXIMUM_THREADS':'1','NUMEXPR_NUM_THREADS':'4','NUMBA_NUM_THREADS':'4','RAYON_NUM_THREADS':'4','MAX_JOBS':'2','TOKENIZERS_PARALLELISM':'false'}
class HardeningError(RuntimeError):
 def __init__(self,code):self.code=code;super().__init__('Resident hardening did not satisfy its reviewed deployment boundary.')
def require(value,code):
 if not value:raise HardeningError(code)
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def private_write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);temporary=path.with_name(path.name+'.'+secrets.token_hex(8));fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 try:
  with os.fdopen(fd,'wb') as stream:stream.write(packed(value)+b'\n');stream.flush();os.fsync(stream.fileno())
  os.replace(temporary,path)
 finally:temporary.unlink(missing_ok=True)
def private_json(path):
 path=Path(path);require(path.is_file() and not path.is_symlink() and not path.stat().st_mode&0o077 and path.stat().st_size<=2097152,'PRIVATE_SNAPSHOT_REQUIRED');return json.loads(path.read_bytes())
def token_bytes(path):
 path=Path(path);require(path.is_file() and not path.is_symlink() and not path.stat().st_mode&0o077 and path.stat().st_size<=4096,'PRIVATE_TOKEN_REQUIRED');value=path.read_text().strip();require(32<=len(value)<=4096,'PRIVATE_TOKEN_REQUIRED');return value
def docker(args,*,timeout=30):
 guard_docker(['docker', *args])
 result=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=timeout)
 require(result.returncode==0,'DOCKER_OPERATION_FAILED');return result.stdout

def inspect(name):
 require(name in SPECS or re.fullmatch(r'[0-9a-f]{64}',name) or re.fullmatch(r'tulshe-[a-z0-9-]+-(?:rollback|failed)-[0-9a-f]+',name),'CELL_NOT_APPROVED')
 result=subprocess.run(['docker','inspect',name],capture_output=True,text=True,timeout=10)
 if result.returncode:
  if 'No such' in result.stderr:return None
  raise HardeningError('DOCKER_INSPECTION_FAILED')
 return json.loads(result.stdout)[0]
def fingerprint(row,version=1):
 require(type(version)is int and version in {1,2},'FINGERPRINT_VERSION_UNSUPPORTED')
 value={key:row[key] for key in ['Id','Image','Config','HostConfig','Mounts']}
 # Docker does not promise Mounts ordering. Preserve every field and duplicate;
 # only the list order is incidental. Version1 remains exact for old receipts.
 if version==2:value['Mounts']=sorted(value['Mounts'],key=lambda item:(item['Destination'],packed(item)))
 return digest(value)
def plan_fingerprint(plan,row):
 version=plan.get('fingerprint_version',1)
 return fingerprint(row) if type(version)is int and version==1 else fingerprint(row,version)
def source_files():
 files={}
 for base in [ROOT/'services/workers',ROOT/'services/asset_processing']:
  for path in base.rglob('*.py'):
   relative=path.relative_to(ROOT)
   if any(part in {'__pycache__','tests','fixtures','evidence'} for part in relative.parts) or path.name.startswith('test_'):continue
   if base.name=='asset_processing' and path.name not in {'__init__.py','client.py','recipes.py'}:continue
   require(not path.is_symlink(),'SOURCE_SYMLINK');files[str(relative)]=hashlib.sha256(path.read_bytes()).hexdigest()
 for name in ['services/__init__.py','services/workers/__init__.py','services/asset_processing/__init__.py']:
  path=ROOT/name;files.setdefault(name,hashlib.sha256(path.read_bytes() if path.exists() else b'').hexdigest())
 return dict(sorted(files.items()))
def approved_flags(row,target):
 argv=(row['Config'].get('Entrypoint') or [])+(row['Config'].get('Cmd') or [])
 if target=='vllm':
  require('-c' in argv,'UNRECOGNIZED_VLLM_BOOTSTRAP');tree=ast.parse(argv[argv.index('-c')+1]);candidates=[]
  for node in ast.walk(tree):
   if isinstance(node,ast.List):
    try:value=ast.literal_eval(node)
    except (ValueError,TypeError):continue
    if isinstance(value,list) and '--model' in value and all(isinstance(item,str) for item in value):candidates.append(value)
  require(len(candidates)==1,'UNRECOGNIZED_VLLM_FLAGS');flags=candidates[0]
 else:
  require('-m' in argv and argv[argv.index('-m')+1]==MODULES[target],'UNRECOGNIZED_RESIDENT_MODULE');flags=argv[argv.index('-m')+2:]
 require(all(isinstance(value,str) and len(value)<=4096 for value in flags) and not any(value=='--api-key' or value.startswith('--api-key=') for value in flags),'INLINE_CREDENTIAL_REFUSED')
 return flags

def legacy_proxy(row):
    path=ROOT/'.data/conditioned-runtime/proxy.pid'
    if not path.exists():return None
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<=32,'LEGACY_PROXY_RECEIPT_INVALID')
    try:
        pid=int(path.read_text().strip());fields=Path('/proc/'+str(pid)+'/stat').read_text().split();args=Path('/proc/'+str(pid)+'/cmdline').read_bytes().split(b'\0')
        require(pid>1 and fields[2]!='Z' and os.getpgid(pid)==pid and str(ROOT/'infra/gpu/conditioned_proxy.py').encode() in args,'LEGACY_PROXY_IDENTITY_CHANGED')
        port=args[args.index(b'--port')+1].decode();address=args[args.index(b'--address')+1].decode();require(port=='18108','LEGACY_PROXY_ORIGIN_CHANGED')
        networks=row['NetworkSettings']['Networks'];name=next(name for name,data in networks.items() if data['IPAddress']==address);network=json.loads(docker(['network','inspect',name]))[0]
        require(network.get('Internal')is True,'LEGACY_PROXY_NETWORK_NOT_INTERNAL')
        return {'pid':pid,'start_ticks':fields[21],'address':address,'port':18108,'network':name}
    except (OSError,ValueError,KeyError,IndexError,StopIteration):raise HardeningError('LEGACY_PROXY_ATTESTATION_FAILED') from None

def stop_legacy_proxy(plan):
    record=plan.get('legacy_proxy')
    if not record:return
    pid=record['pid']
    try:
        fields=Path('/proc/'+str(pid)+'/stat').read_text().split();args=Path('/proc/'+str(pid)+'/cmdline').read_bytes().split(b'\0')
    except FileNotFoundError:return
    require(fields[21]==record['start_ticks'] and os.getpgid(pid)==pid and str(ROOT/'infra/gpu/conditioned_proxy.py').encode() in args and b'--address' in args and args[args.index(b'--address')+1].decode()==record['address'] and b'--port' in args and args[args.index(b'--port')+1]==b'18108','LEGACY_PROXY_IDENTITY_CHANGED')
    os.killpg(pid,signal.SIGTERM)
    for _ in range(50):
        try:
            current=Path('/proc/'+str(pid)+'/stat').read_text().split()
            if current[2]=='Z' or current[21]!=record['start_ticks']:return
        except FileNotFoundError:return
        time.sleep(.05)
    raise HardeningError('LEGACY_PROXY_DID_NOT_STOP')

def make_plan(rows,*,targets=None,measurements=None):
 by_name={row['Name'].lstrip('/'):row for row in rows};names=targets or list(by_name);files=source_files();result=[]
 for name in names:
  require(name in SPECS and name in by_name,'CELL_NOT_APPROVED');old=by_name[name];target,gpu,port,upstream,python,key,pool,ram,pids=SPECS[name]
  require(re.fullmatch(r'[0-9a-f]{64}',old['Id']) and re.fullmatch(r'sha256:[0-9a-f]{64}',old['Image']),'UNPINNED_OLD_CELL')
  requests=old['HostConfig'].get('DeviceRequests') or []
  require((not requests) if gpu is None else any(request.get('DeviceIDs')==[str(gpu)] for request in requests),'DEVICE_ASSIGNMENT_CHANGED')
  bindings=old['HostConfig'].get('PortBindings') or {};previous_proxy=legacy_proxy(old) if target=='conditioned' else None
  require(bindings.get(str(upstream)+'/tcp')==[{'HostIp':'127.0.0.1','HostPort':str(port)}] or (target=='conditioned' and previous_proxy is not None),'ORIGIN_BINDING_CHANGED')
  token=ROOT/'.data'/key;secret=token_bytes(token);env=dict(value.split('=',1) for value in old['Config'].get('Env',[]) if '=' in value)
  if target=='vllm':require(env.get('TULSHE_TEXT_SERVICE_TOKEN')==secret,'OLD_SERVICE_KEY_DIFFERS')
  mounts=[]
  own_name={'tulshe-speech-gpu4':'speech-runtime','tulshe-music-gpu4':'music-runtime','tulshe-video-gpu4':'video-runtime','tulshe-effects-gpu4':'effects-runtime','tulshe-conditioned-image-gpu4':'conditioned-runtime/cell'}.get(name)
  for mount in old['Mounts']:
   destination=mount['Destination']
   if destination not in SAFE_DESTINATIONS:continue
   require(destination not in {'/models','/codec'} or not mount['RW'],'WRITABLE_CHECKPOINT_REFUSED')
   host=Path(mount['Source']);require(not host.is_symlink(),'MOUNT_SYMLINK_REFUSED')
   if destination in {'/models','/codec'}:require(host.resolve().is_relative_to(MODEL_ROOT.resolve()) and host.resolve()!=MODEL_ROOT.resolve() and re.fullmatch(r'[a-f0-9]{40}',host.name),'CHECKPOINT_SCOPE_REQUIRED')
   elif destination=='/runtime':require(own_name is not None and host==ROOT/'.data'/own_name,'OWN_RUNTIME_SCOPE_REQUIRED')
   elif destination=='/shared':require(host==ROOT/'.data/media-gpu4','SHARED_DEVICE_SCOPE_REQUIRED')
   elif destination=='/broker':require(host==ROOT/'.data/conditioned-runtime/broker' and not mount['RW'],'BROKER_SCOPE_REQUIRED')
   elif destination=='/run/profile.json':require(host==ROOT/'.data/conditioned-runtime/profile.json' and not mount['RW'],'PROFILE_SCOPE_REQUIRED')
   elif destination=='/run/decode-runtime.json':require(host==ROOT/'.data/decode-runtime.json' and not mount['RW'],'DECODER_SCOPE_REQUIRED')
   mounts.append({'source':mount['Source'],'destination':destination,'readonly':not mount['RW']})
  if target in {'vllm','sglang','tokenizer'}:
   own=STATE/name/'runtime';mounts=[item for item in mounts if item['destination']=='/models'];mounts.append({'source':str(own),'destination':'/runtime','readonly':False})
   if gpu is not None:mounts.append({'source':str(STATE/'devices'),'destination':'/shared','readonly':False})
  else:
   require(any(item['destination']=='/runtime' for item in mounts) and any(item['destination']=='/shared' and item['source']==str(ROOT/'.data/media-gpu4') for item in mounts),'MEDIA_SCOPE_CHANGED')
   if not any(item['destination']=='/broker' for item in mounts):mounts.append({'source':str(ROOT/'.data/conditioned-runtime/broker'),'destination':'/broker','readonly':True})
  require(any(item['destination']=='/models' for item in mounts),'CHECKPOINT_SCOPE_REQUIRED');mounts.append({'source':str(token),'destination':'/run/cell.token','readonly':True});mounts.sort(key=lambda item:(item['destination'],packed(item)))
  python_paths=['/opt/tulshe']
  for value in env.get('PYTHONPATH','').split(':'):
   if value.startswith('/opt/') and value not in python_paths:python_paths.append(value)
  flags=approved_flags(old,target)
  if target=='tokenizer' and '--port' not in flags:flags+=['--port',str(upstream)]
  device=None if gpu is None else '/shared/gpu'+str(gpu)+'.lock'
  plan={'version':1,'fingerprint_version':2,'cell':name,'legacy_proxy':previous_proxy,'target':target,'gpu':gpu,'pool_id':pool,'python':python,'public_port':port,'upstream_port':upstream,'base_image_id':old['Image'],'old_container_id':old['Id'],'old_fingerprint':fingerprint(old,2),'flags':flags,'expected_model_alias':(flags[flags.index('--served-model-name')+1] if '--served-model-name' in flags else None),'python_path':':'.join(python_paths),'token_file':str(token),'token_sha256':hashlib.sha256(secret.encode()).hexdigest(),'mounts':mounts,'device_lock':device,'network':'tulshe-resident-'+name.removeprefix('tulshe-')+'-private','memory_gib':ram,'cpus':4 if gpu is None else 8,'pids_limit':pids,'observed_idle_pids':(measurements or {}).get(name),'shm_gib':4 if gpu is not None else 1,'tmpfs_gib':4,'thread_bounds':THREADS,'source_sha256':files,'proxy_idle_seconds':120,'proxy_total_seconds':900,'maintenance_requires_paused_admission_and_idle_pool':True,'model_calls':0,'production_qualified':False}
  plan['plan_id']=digest(plan);result.append(plan)
 return result

def attest_plan(plan):
 require(plan.get('cell') in SPECS and plan.get('plan_id')==digest({key:value for key,value in plan.items() if key!='plan_id'}),'PLAN_CHANGED')
 require(plan['source_sha256']==source_files(),'SOURCE_CHANGED_SINCE_REVIEW');require(hashlib.sha256(token_bytes(plan['token_file']).encode()).hexdigest()==plan['token_sha256'],'SERVICE_KEY_CHANGED')
 return True

def stage(plan):
 attest_plan(plan);cell=STATE/plan['cell'];cell.mkdir(parents=True,exist_ok=True,mode=0o700);context_id=digest({'base':plan['base_image_id'],'files':plan['source_sha256']});source=cell/('source-'+context_id[:24])
 if not source.exists():
  temporary=cell/('stage-'+secrets.token_hex(8));temporary.mkdir(mode=0o700)
  try:
   for relative,expected in plan['source_sha256'].items():
    path=temporary/relative;path.parent.mkdir(parents=True,exist_ok=True)
    if (ROOT/relative).exists():shutil.copyfile(ROOT/relative,path)
    else:path.write_bytes(b'')
    require(hashlib.sha256(path.read_bytes()).hexdigest()==expected,'SOURCE_CHANGED_DURING_STAGE')
   (temporary/'Dockerfile').write_text('FROM '+plan['base_image_id']+'\nCOPY services /opt/tulshe/services\nENV PYTHONPATH=/opt/tulshe PYTHONDONTWRITEBYTECODE=1\n')
   try:os.rename(temporary,source)
   except FileExistsError:pass
  finally:shutil.rmtree(temporary,ignore_errors=True)
 actual={str(path.relative_to(source)):hashlib.sha256(path.read_bytes()).hexdigest() for path in source.rglob('*.py')};require(actual==plan['source_sha256'],'STAGED_SOURCE_CHANGED');require({str(path.relative_to(source)) for path in source.rglob('*') if path.is_file()}==set(plan['source_sha256'])|{'Dockerfile'} and not any(path.is_symlink() for path in source.rglob('*')),'UNAPPROVED_BUILD_CONTEXT_FILE')
 tag='tulshe/resident-private:'+context_id[:24];docker(['build','--pull=false','--network','none','-t',tag,str(source)],timeout=180)
 image=docker(['image','inspect',tag,'--format','{{.Id}}']).strip();require(re.fullmatch(r'sha256:[a-f0-9]{64}',image),'BUILT_IMAGE_NOT_PINNED')
 image_info=json.loads(docker(['image','inspect',image]))[0]
 for value in image_info['Config'].get('Env',[]):
  key,_,content=value.partition('=')
  require(not content or key not in {'TULSHE_TEXT_SERVICE_TOKEN','OPENAI_API_KEY','AWS_SECRET_ACCESS_KEY','STRIPE_SECRET_KEY','DATABASE_URL','TULSHE_SIGNING_KEY'},'BAKED_APP_CREDENTIAL_REFUSED')
 paths=['/workspace/.data','/app/.data','/opt/tulshe/.data','/workspace/.env','/app/.env','/opt/tulshe/.env',str(ROOT/'.data'),str(ROOT/'.env')]
 script='import json,os;print(json.dumps({"private_app_paths_present":[p for p in '+repr(paths)+' if os.path.lexists(p)]}))'
 checked=json.loads(docker(['run','--rm','--runtime','runc','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','256m','--cpus','1','--pids-limit','32','-e','NVIDIA_VISIBLE_DEVICES=void','--entrypoint',plan['python'],image,'-S','-c',script],timeout=30));require(checked['private_app_paths_present']==[],'BAKED_PRIVATE_APP_PATH_REFUSED')
 receipt={'version':1,'cell':plan['cell'],'plan_id':plan['plan_id'],'runtime_image_digest':image,'source_only':True,'gpu_calls':0,'cpu_only_filesystem_audit':True};history=cell/'build-history'
 if (cell/'build.json').exists():
  previous=private_json(cell/'build.json');prior=history/(previous['plan_id']+'.json')
  if not prior.exists():private_write(prior,previous)
 archived=history/(plan['plan_id']+'.json')
 if not archived.exists():private_write(archived,receipt)
 private_write(cell/'build.json',receipt);return receipt

def launch_args(plan,image):
 args=['run','-d','--name',plan['cell'],'--label',LABEL+'='+plan['cell'],'--label','com.tulshe.resident-plan='+plan['plan_id'],'--network',plan['network'],'--dns','127.0.0.1','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','--cpus',str(plan['cpus']),'--memory',str(plan['memory_gib'])+'g','--memory-swap',str(plan['memory_gib'])+'g','--pids-limit',str(plan['pids_limit']),'--shm-size',str(plan['shm_gib'])+'g','--tmpfs','/tmp:rw,exec,nosuid,nodev,size='+str(plan['tmpfs_gib'])+'g,uid='+str(os.getuid())+',gid='+str(os.getgid())+',mode=0700','--workdir','/runtime']
 if plan['gpu'] is not None:args+=['--gpus','device='+str(plan['gpu'])]
 for mount in plan['mounts']:args+=['-v',mount['source']+':'+mount['destination']+(':ro' if mount['readonly'] else '')]
 env={**THREADS,'PYTHONPATH':plan['python_path'],'PYTHONDONTWRITEBYTECODE':'1','HOME':'/runtime/home','TMPDIR':'/tmp','HF_HOME':'/runtime/hf-cache','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','VLLM_NO_USAGE_STATS':'1','DO_NOT_TRACK':'1','USER':'tulshe-resident','LOGNAME':'tulshe-resident','XDG_CACHE_HOME':'/runtime/xdg','TORCHINDUCTOR_CACHE_DIR':'/runtime/torch-cache','TRITON_CACHE_DIR':'/runtime/triton-cache','NUMBA_CACHE_DIR':'/runtime/numba-cache','FLASHINFER_WORKSPACE_BASE':'/runtime/flashinfer','TULSHE_CELL_TOKEN_FILE':'/run/cell.token','TULSHE_MEDIA_RUNTIME_DIGEST':image,'TULSHE_RUNTIME_IMAGE_DIGEST':image,'TULSHE_PROFILE':'gpu-staging'}
 if plan['target'] in {'media','conditioned'}:env.update(TULSHE_MEDIA_GPU_LOCK=plan['device_lock'],TULSHE_DECODE_MODE='broker',TULSHE_DECODE_BROKER_SOCKET='/broker/broker.sock',TULSHE_DECODE_BROKER_TOKEN_FILE='/broker/token')
 elif plan['gpu'] is not None:env['TULSHE_DEVICE_LOCK']=plan['device_lock']
 else:env['NVIDIA_VISIBLE_DEVICES']='void'
 for key,value in env.items():args+=['-e',key+'='+value]
 return [*args,'--entrypoint',plan['python'],image,'-m','services.workers.isolated_entrypoint','--target',plan['target'],'--',*plan['flags']]

def host_lock(plan):
 if plan['device_lock'] is None:return None
 mount=next(item for item in plan['mounts'] if item['destination']=='/shared');return Path(mount['source'])/Path(plan['device_lock']).name

def idle(plan):
 from services.api.db import transaction
 with transaction() as conn:
  count=conn.execute("SELECT count(*) n FROM jobs j LEFT JOIN job_capacity c ON c.job_id=j.id WHERE j.state NOT IN ('completed','partial','failed','cancelled') AND (c.pool_id=%s OR (c.pool_id IS NULL AND (j.payload->>'route')=ANY(%s)))",(plan['pool_id'],{'gpu-text':['native-vllm-text','native-dedicated-text'],'gpu-research':['wikipedia-qwen38-research'],'gpu-media':['native-qwen3-tts','native-acestep-music','native-kandinsky6-video','native-moss-effects','native-conditioned-video']}[plan['pool_id']])).fetchone()['n']
  if plan['gpu']==4:count+=conn.execute("SELECT count(*) n FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running')").fetchone()['n']
 return count==0

def _proxy_record(plan):return STATE/plan['cell']/'proxy.json'
def managed_proxy(plan):
 try:
  value=private_json(_proxy_record(plan));pid=value['pid'];require(type(pid)is int and pid>1,'BAD_PROXY_PID');fields=Path('/proc/'+str(pid)+'/stat').read_text().split();args=Path('/proc/'+str(pid)+'/cmdline').read_bytes().split(b'\0')
  require(fields[2]!='Z' and fields[21]==value['start_ticks'] and os.getpgid(pid)==pid and b'infra.gpu.resident_hardening' in args and b'proxy' in args,'PROXY_IDENTITY_CHANGED')
  for flag,expected in [(b'--port',str(plan['public_port']).encode()),(b'--address',value['address'].encode()),(b'--upstream-port',str(plan['upstream_port']).encode())]:require(flag in args and args[args.index(flag)+1]==expected,'PROXY_IDENTITY_CHANGED')
  return value
 except (HardeningError,OSError,ValueError,KeyError,IndexError):return None

def stop_proxy(plan):
 value=managed_proxy(plan)
 if not value:return
 os.killpg(value['pid'],signal.SIGTERM)
 for _ in range(50):
  if managed_proxy(plan)is None:return
  time.sleep(.05)
 raise HardeningError('OWNED_PROXY_DID_NOT_STOP')

def ensure_proxy(plan,row):
 network=json.loads(docker(['network','inspect',plan['network']]))[0];address=row['NetworkSettings']['Networks'][plan['network']]['IPAddress'];subnet=network['IPAM']['Config'][0]['Subnet'];old=managed_proxy(plan)
 with socket.socket() as probe:listening=probe.connect_ex(('127.0.0.1',plan['public_port']))==0
 if listening and old and old['address']==address:return
 if old:stop_proxy(plan)
 else:require(not listening,'UNOWNED_LOOPBACK_LISTENER')
 log=STATE/plan['cell']/'proxy.log'
 with log.open('ab') as stream:
  process=subprocess.Popen([sys.executable,'-m','infra.gpu.resident_hardening','proxy','--address',address,'--port',str(plan['public_port']),'--upstream-port',str(plan['upstream_port']),'--subnet',subnet,'--idle-seconds',str(plan['proxy_idle_seconds']),'--total-seconds',str(plan['proxy_total_seconds'])],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
 private_write(_proxy_record(plan),{'pid':process.pid,'start_ticks':Path('/proc/'+str(process.pid)+'/stat').read_text().split()[21],'address':address})

def ready(plan,image,*,timeout=480):
 started=time.monotonic();origin='http://127.0.0.1:'+str(plan['public_port']);header={'Authorization':'Bearer '+token_bytes(plan['token_file'])}
 with httpx.Client(base_url=origin,headers=header,timeout=2,trust_env=False,follow_redirects=False) as client:
  while time.monotonic()-started<timeout:
   row=inspect(plan['cell']);require(row and row['State']['Running'],'PRIVATE_CELL_EXITED')
   try:
    path='/health' if plan['target'] in {'vllm','sglang','tokenizer'} else '/healthz';response=client.get(path)
    if response.status_code==200:
     if plan['target'] in {'media','conditioned'}:
      value=response.json()
      if value.get('ready')is True and value.get('runtime_image_digest')==image:return
     elif plan['target']=='tokenizer':
      if response.json().get('ready')is True:return
     else:
      models=client.get('/v1/models')
      if models.status_code==200 and any(item.get('id')==plan['expected_model_alias'] for item in models.json().get('data',[])):return
   except (httpx.HTTPError,ValueError):pass
   time.sleep(.5)
 raise HardeningError('PRIVATE_CELL_STARTUP_TIMEOUT')

def update_pins(plan,image):
 if plan['target'] not in {'vllm','sglang'}:return
 path=ROOT/'.data'/('text-runtime.json' if plan['target']=='vllm' else 'research-runtime.json');old=json.loads(path.read_bytes())
 if old.get('image_digest')==image:return None
 backup=STATE/plan['cell']/'config.before.json'
 if not backup.exists():private_write(backup,old)
 value={**old,'image_digest':image};private_write(path,value);return {'path':str(path),'before':old,'after_sha256':digest(value)}

@contextlib.contextmanager
def maintenance(plan):
 path=STATE/'maintenance'/(plan['pool_id']+'.lock');path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'a') as stream:
  try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise HardeningError('MAINTENANCE_ALREADY_RUNNING') from None
  try:yield
  finally:fcntl.flock(stream,fcntl.LOCK_UN)

def guarded(row,name):
 try:
  receipt=private_json(STATE/name/'build.json');labels=row['Config'].get('Labels') or {};command=row['Config'].get('Cmd') or []
  return labels.get(LABEL)==name and labels.get('com.tulshe.resident-plan')==receipt['plan_id'] and row['Image']==receipt['runtime_image_digest'] and 'services.workers.isolated_entrypoint' in command
 except (HardeningError,OSError,KeyError,TypeError):return False

def apply(plan,*,maintenance_confirmed=False):
 require_device(plan['gpu']) if plan.get('gpu') is not None else None
 with maintenance(plan):return _apply(plan,maintenance_confirmed=maintenance_confirmed)

def _apply(plan,*,maintenance_confirmed=False):
 require_device(plan['gpu']) if plan.get('gpu') is not None else None
 attest_plan(plan);require(maintenance_confirmed and idle(plan),'IDLE_MAINTENANCE_REQUIRED');lock=host_lock(plan);require(not fenced(lock),'GPU_DEVICE_FENCED')
 if plan['gpu']==4:
  for peer,spec in SPECS.items():
   if spec[1]!=4:continue
   resident=inspect(peer)
   require(not resident or not resident['State']['Running'] or guarded(resident,peer),'UNFENCED_GPU4_PARTICIPANT_RUNNING')
 build=private_json(STATE/plan['cell']/'build.json');require(build['plan_id']==plan['plan_id'],'BUILD_PLAN_CHANGED');image=build['runtime_image_digest'];old=inspect(plan['cell']);require(old is not None,'OLD_CELL_MISSING')
 if old.get('Config',{}).get('Labels',{}).get(LABEL)==plan['cell']:
  require(old['Image']==image and old['Config']['Labels'].get('com.tulshe.resident-plan')==plan['plan_id'],'DIFFERENT_HARDENED_PROFILE');ensure_proxy(plan,old);ready(plan,image);update_pins(plan,image);return {'cell':plan['cell'],'ready':True,'already_running':True,'generation_calls':0}
 require(old['Id']==plan['old_container_id'] and plan_fingerprint(plan,old)==plan['old_fingerprint'],'OLD_CELL_CHANGED');private_write(STATE/plan['cell']/'original.json',old)
 network_probe=subprocess.run(['docker','network','inspect',plan['network']],capture_output=True,text=True,timeout=10)
 if network_probe.returncode:docker(['network','create','--internal','--label',LABEL+'='+plan['cell'],plan['network']])
 network=json.loads(docker(['network','inspect',plan['network']]))[0];require(network.get('Internal')is True and network.get('Labels',{}).get(LABEL)==plan['cell'],'UNOWNED_OR_EXTERNAL_NETWORK')
 for mount in plan['mounts']:
  if not mount['readonly']:
   Path(mount['source']).mkdir(parents=True,exist_ok=True,mode=0o700);Path(mount['source']).chmod(0o700)
  else:require(Path(mount['source']).exists(),'MOUNT_SOURCE_MISSING')
 rollback=plan['cell']+'-rollback-'+secrets.token_hex(5);pin_state=None
 try:
  stop_proxy(plan);stop_legacy_proxy(plan);docker(['stop','--time','30',old['Id']],timeout=40);docker(['rename',old['Id'],rollback])
  docker(launch_args(plan,image));current=inspect(plan['cell']);ensure_proxy(plan,current);ready(plan,image);pin_state=update_pins(plan,image);result={'cell':plan['cell'],'ready':True,'runtime_image_digest':image,'rollback_container':rollback,'source_only':True,'readonly_root':True,'internal_network':True,'generation_calls':0,'generation_count_scope':'Explicit controller requests only; engine-internal startup warmup is not metered.','configuration_updates_required':({'path_env':'TULSHE_CONDITIONED_RUNTIME_FILE','json_pointer':'/targets/kandinsky6-image/runtime_image_digest','value':image,'before_public_traffic':True} if plan['target']=='conditioned' else None)};private_write(STATE/plan['cell']/'launch.json',result);return result
 except BaseException:
  pin_conflict=False
  if pin_state:
   current=json.loads(Path(pin_state['path']).read_bytes())
   if digest(current)==pin_state['after_sha256']:private_write(pin_state['path'],pin_state['before'])
   else:pin_conflict=True
  stop_proxy(plan);failed=inspect(plan['cell'])
  if failed and failed['Id']!=old['Id']:
   require(failed.get('Config',{}).get('Labels',{}).get(LABEL)==plan['cell'] and failed['Image']==image,'ROLLBACK_BLOCKED_BY_UNOWNED_CELL')
   docker(['stop','--time','20',failed['Id']],timeout=30);docker(['rename',failed['Id'],plan['cell']+'-failed-'+secrets.token_hex(5)])
  previous=inspect(old['Id']);require(previous is not None and previous['Id']==old['Id'] and plan_fingerprint(plan,previous)==plan['old_fingerprint'],'ROLLBACK_OLD_IDENTITY_CHANGED')
  require(previous['Name'].lstrip('/') in {plan['cell'],rollback},'ROLLBACK_NAME_CHANGED')
  if previous['Name'].lstrip('/')!=plan['cell']:docker(['rename',old['Id'],plan['cell']])
  if old['State']['Running'] and not fenced(lock) and not pin_conflict:
   if not previous['State']['Running']:docker(['start',old['Id']],timeout=40)
   restored=inspect(plan['cell'])
   if plan.get('legacy_proxy'):ensure_proxy({**plan,'network':plan['legacy_proxy']['network']},restored)
  if pin_conflict:raise HardeningError('CONFIG_CHANGED_DURING_ROLLBACK') from None
  raise

async def proxy(address,port,upstream_port,subnet,*,idle_seconds=120,total_seconds=900):
 network=ipaddress.ip_network(subnet);require(network.is_private and network.prefixlen>=16 and ipaddress.ip_address(address)in network and 1<=port<=65535 and 1<=upstream_port<=65535 and 5<=idle_seconds<=300 and idle_seconds<=total_seconds<=1200,'PRIVATE_PROXY_POLICY');semaphore=asyncio.Semaphore(16)
 async def forward(reader,writer):
  async with semaphore:
   outgoing=None;tasks=[]
   try:
    incoming,outgoing=await asyncio.wait_for(asyncio.open_connection(address,upstream_port),2)
    async def copy(source,target):
     while True:
      chunk=await asyncio.wait_for(source.read(65536),idle_seconds)
      if not chunk:return
      target.write(chunk);await target.drain()
    tasks=[asyncio.create_task(copy(reader,outgoing)),asyncio.create_task(copy(incoming,writer))];await asyncio.wait(tasks,timeout=total_seconds,return_when=asyncio.FIRST_COMPLETED)
   except (OSError,asyncio.TimeoutError):pass
   finally:
    for task in tasks:task.cancel()
    if tasks:await asyncio.gather(*tasks,return_exceptions=True)
    writer.close()
    if outgoing:outgoing.close()
 server=await asyncio.start_server(forward,'127.0.0.1',port)
 async with server:await server.serve_forever()

def main(argv=None):
 parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='action',required=True)
 planning=sub.add_parser('plan');planning.add_argument('--snapshot',type=Path,required=True);planning.add_argument('--output',type=Path,required=True)
 for action in ['build','apply']:
  p=sub.add_parser(action);p.add_argument('--plans',type=Path,required=True);p.add_argument('--cell',choices=list(SPECS),required=True);p.add_argument('--run',action='store_true')
  if action=='apply':p.add_argument('--maintenance-confirmed',action='store_true')
 p=sub.add_parser('proxy');p.add_argument('--address',required=True);p.add_argument('--port',type=int,required=True);p.add_argument('--upstream-port',type=int,required=True);p.add_argument('--subnet',required=True);p.add_argument('--idle-seconds',type=int,default=120);p.add_argument('--total-seconds',type=int,default=900)
 args=parser.parse_args(argv)
 if args.action=='proxy':return asyncio.run(proxy(args.address,args.port,args.upstream_port,args.subnet,idle_seconds=args.idle_seconds,total_seconds=args.total_seconds))
 if args.action=='plan':
  plans=make_plan(private_json(args.snapshot));private_write(args.output,plans);print(json.dumps({'planned_cells':[p['cell'] for p in plans],'generation_calls':0,'mutated_residents':False}));return plans
 require(args.run,'EXPLICIT_RUN_REQUIRED');plans=private_json(args.plans);plan=next((p for p in plans if p['cell']==args.cell),None);require(plan is not None,'CELL_NOT_PLANNED');result=stage(plan) if args.action=='build' else apply(plan,maintenance_confirmed=args.maintenance_confirmed);print(json.dumps(result));return result
if __name__=='__main__':
 try:main()
 except HardeningError as error:print(json.dumps({'error':error.code}),file=sys.stderr);raise SystemExit(1)
