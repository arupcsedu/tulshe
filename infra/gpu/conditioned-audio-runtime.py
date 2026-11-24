#!/usr/bin/env python3
"""Load an exact conditioned GPU1 candidate in an explicitly reserved window."""
import argparse,fcntl,json,os,secrets,subprocess,sys,time,urllib.request
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from services.workers.media.native.conditioned_audio_runtime import source_digest
TARGET='kandinsky6-master-audio';DATA=ROOT/'.data/conditioned-audio';PORT=18109;NETWORK='tulshe-conditioned-private'

def run(command,**kwargs):guard_docker(command);return subprocess.run(list(map(str,command)),check=True,capture_output=True,text=True,**kwargs)
def save(path,value):path.write_text(json.dumps(value,indent=2)+'\n');path.chmod(0o600)
def start(gpu):
 require_device(gpu)
 wan=TARGET=='wan22-performer';cell=f'tulshe-conditioned-{ "wan" if wan else "audio" }-gpu{gpu}'
 if subprocess.run(['docker','inspect',cell],capture_output=True).returncode==0:raise RuntimeError('Candidate already exists; no implicit replace or retry')
 free=int(run(['nvidia-smi','-i',gpu,'--query-gpu=memory.free','--format=csv,noheader,nounits']).stdout.strip())
 if free<(61440 if wan else 53248):raise RuntimeError('Reserved candidate free-memory guard failed; audio needs52GiB, Wan60GiB; no load attempted')
 readiness=json.loads((ROOT/'.data/conditioned-analysis'/('wan-build-readiness.json' if wan else 'native-build-readiness.json')).read_text());image=readiness['image_id']
 if readiness.get('cpu_package_import_ready' if wan else 'cpu_import_ready') is not True or readiness.get('cpu_full_source_weight_gate_passed') is not True:raise RuntimeError('Exact no-GPU package import and full source/weight gates must pass before loading')
 pool='gpu-image' if gpu==1 else 'gpu-media';broker=ROOT/'.data/conditioned-runtime/broker'
 if not (broker/'broker.sock').exists() or not (broker/'token').is_file():raise RuntimeError('Pinned decoder broker must already be ready')
 lockdir=ROOT/('.data/gpu1-shared' if gpu==1 else '.data/media-gpu4');lockdir.mkdir(exist_ok=True,mode=0o700)
 cellroot=DATA/'cell';cellroot.mkdir(exist_ok=True,mode=0o700)
 secretfile=DATA/'service.token'
 if not secretfile.exists():secretfile.write_text(secrets.token_urlsafe(48));secretfile.chmod(0o600)
 secret=secretfile.read_text().strip()
 profile={'target':TARGET,'model_path':'/models','source_path':'/opt/wan-src' if wan else '/opt/kandinsky-src','checkpoint_digest':'bf8c28cad9bf25401a3faf449ed0038476f402830beaee67b74c36d58373c260' if wan else '621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560','enabled':True,'license_approved':True,'execution_approved':True};save(DATA/'profile.json',profile)
 net=subprocess.run(['docker','network','inspect',NETWORK],capture_output=True,text=True)
 if net.returncode:run(['docker','network','create','--internal',NETWORK])
 elif json.loads(net.stdout)[0].get('Internal') is not True:raise RuntimeError('Only the private internal worker network is permitted')
 model=Path('/raid/arup/.cache/tulshe-models/Wan2.2-S2V-14B/dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b' if wan else '/raid/arup/.cache/tulshe-models/Kandinsky-6.0-Lite-distill-5s-Diffusers/4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81')
 command=['docker','run','-d','--name',cell,'--network',NETWORK,'--user',f'{os.getuid()}:{os.getgid()}','--gpus',f'device={gpu}','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--cpus','8','--memory','64g','--pids-limit','1024','--ulimit','core=0:0','--shm-size','4g','--tmpfs','/tmp:rw,nosuid,size=2g']
 environment={'USER':'tulshe-conditioning','LOGNAME':'tulshe-conditioning','CUDA_VISIBLE_DEVICES':'0','HF_HOME':'/runtime/cache/hf','XDG_CACHE_HOME':'/runtime/cache','TRITON_CACHE_DIR':'/runtime/cache/triton','TORCHINDUCTOR_CACHE_DIR':'/runtime/cache/inductor','FLASHINFER_WORKSPACE_BASE':'/runtime/cache/flashinfer','NUMBA_CACHE_DIR':'/runtime/cache/numba','TULSHE_RUNTIME_IMAGE_DIGEST':image,'TULSHE_MEDIA_GPU_LOCK':f'/shared/gpu{gpu}.lock','TULSHE_CONDITIONED_RESOURCE_POOL_ID':pool,'TULSHE_CONDITIONED_TOKEN_FILE':'/run/service.token','TULSHE_DECODE_MODE':'broker','TULSHE_DECODE_BROKER_SOCKET':'/broker/broker.sock','TULSHE_DECODE_BROKER_TOKEN_FILE':'/broker/token','TULSHE_DECODE_RUNTIME_FILE':'/run/decode-runtime.json'}
 environment.update({key:'4' for key in ['OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS','NUMBA_NUM_THREADS','RAYON_NUM_THREADS']})
 environment.update(OMP_DYNAMIC='FALSE',MKL_DYNAMIC='FALSE',TULSHE_TORCH_NUM_THREADS='4',TULSHE_TORCH_INTEROP_THREADS='2')
 for key,value in environment.items():command+=['-e',key+'='+value]
 for src,dst,mode in [(model,'/models','ro'),(cellroot,'/runtime','rw'),(lockdir,'/shared','rw'),(broker,'/broker','ro'),(secretfile,'/run/service.token','ro'),(DATA/'profile.json','/run/profile.json','ro'),(ROOT/'.data/decode-runtime.json','/run/decode-runtime.json','ro')]:command+=['-v',f'{src}:{dst}:{mode}']
 # Wan CPU initialization can transiently hold both checkpoint and module
 # tensors; bound that separately from the smaller native-audio cell.
 command[command.index('--memory')+1]='128g' if wan else '64g'
 command += [image,'/opt/wan/bin/python' if wan else '/opt/native/bin/python','-m','services.workers.media.native.conditioned_wan_runtime' if wan else 'services.workers.media.native.conditioned_audio_runtime','--profile-file','/run/profile.json','--root','/runtime','--port',PORT]
 started=time.monotonic();run(command)
 info=json.loads(run(['docker','inspect',cell]).stdout)[0]['NetworkSettings']['Networks'][NETWORK];subnet=json.loads(run(['docker','network','inspect',NETWORK]).stdout)[0]['IPAM']['Config'][0]['Subnet']
 with (DATA/'proxy.log').open('ab') as log:proxy=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'infra/gpu/conditioned_proxy.py'),'--address',info['IPAddress'],'--port',str(PORT),'--subnet',subnet],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
 (DATA/'proxy.pid').write_text(str(proxy.pid))
 try:
  while time.monotonic()-started<300:
   free_now=int(run(['nvidia-smi','-i',gpu,'--query-gpu=memory.free','--format=csv,noheader,nounits']).stdout.strip())
   if free_now<2048:raise RuntimeError('Candidate startup watchdog: less than2GiB device headroom')
   if run(['docker','inspect',cell,'--format','{{.State.Running}}']).stdout.strip()!='true':raise RuntimeError('Native-audio candidate exited before readiness')
   try:
    with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{PORT}/healthz',headers={'Authorization':'Bearer '+secret}),timeout=2) as response:health=json.load(response)
    if health.get('ready') is True:break
   except (OSError,ValueError):pass
   time.sleep(.5)
  else:raise RuntimeError('Native-audio startup300second deadline exceeded')
  if health.get('adapter_digest')!=source_digest() or health.get('runtime_image_digest')!=image or health.get('resource_pool_id')!=pool:raise RuntimeError('Candidate health differs from exact source/image/device pool')
  save(DATA/'runtime.json',{'schema_version':'1.0.0','targets':{TARGET:{**health,'enabled':True,'base_url':f'http://127.0.0.1:{PORT}','token_file':str(secretfile)}}})
  result={'startup_seconds':time.monotonic()-started,'gpu':gpu,'initial_free_vram_mib':free,'health':health,'model_loads':1,'inference_calls':0,'public_enabled':False,'qualified':False};save(DATA/'startup.json',result);print(json.dumps(result,indent=2))
 except BaseException:
  logs=subprocess.run(['docker','logs',cell],capture_output=True,text=True);(DATA/'startup.log').write_text((logs.stdout+logs.stderr).replace(secret,'[REDACTED]'))
  subprocess.run(['docker','rm','-f',cell],capture_output=True);proxy.terminate();raise
 finally:
  logs=subprocess.run(['docker','logs',cell],capture_output=True,text=True)
  if logs.returncode==0:(DATA/'startup.log').write_text((logs.stdout+logs.stderr).replace(secret,'[REDACTED]'))

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--target',choices=['kandinsky6-master-audio','wan22-performer'],default=TARGET);p.add_argument('--gpu',required=True,type=int,choices=[1]);p.add_argument('--load-approved',action='store_true',required=True,help='Run only inside the explicitly reserved device window');args=p.parse_args()
 if args.target=='wan22-performer':
  from services.workers.media.native.conditioned_wan_runtime import source_digest
  TARGET=args.target;DATA=ROOT/'.data/conditioned-wan';PORT=18110
 DATA.mkdir(exist_ok=True,mode=0o700);DATA.chmod(0o700)
 with (DATA/'maintenance.lock').open('a+b') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);start(args.gpu)
