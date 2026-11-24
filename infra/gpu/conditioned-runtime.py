#!/usr/bin/env python3
"""Isolated image-conditioning cell; explicit one-output mechanical smoke only."""
import argparse,base64,fcntl,hashlib,json,os,secrets,subprocess,sys,threading,time,urllib.request
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from services.workers.media.native.conditioned_protocol import PROFILES,adapter_digest
from services.workers.media.native.conditioned import TARGETS,LocalAsset
TARGET='kandinsky6-image';BASE='sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1'
CELL='tulshe-conditioned-image-gpu4';IMAGE='tulshe-conditioned:kandinsky6-image-v1';PORT=18108
NETWORK='tulshe-conditioned-private'
DATA=ROOT/'.data/conditioned-runtime';EVIDENCE=ROOT/'services/workers/media/native/evidence/conditioned-image'
def run(command,**kwargs):guard_docker(command);return subprocess.run(command,check=True,capture_output=True,text=True,**kwargs)
def save(path,value):path.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n');path.chmod(0o600)
def token(path):
 if not path.exists():path.write_text(secrets.token_urlsafe(48));path.chmod(0o600)
 return path.read_text().strip()
def build():
 if run(['docker','image','inspect','tulshe-media:kandinsky6-d043','--format','{{.Id}}']).stdout.strip()!=BASE:raise RuntimeError('Exact already-installed base image changed')
 result=run(['docker','build','--pull=false','--network=none','-f','services/workers/media/native/Dockerfile.conditioned','-t',IMAGE,'.'],cwd=ROOT,timeout=180)
 (DATA/'build.log').write_text(result.stdout+result.stderr)
 return run(['docker','image','inspect',IMAGE,'--format','{{.Id}}']).stdout.strip()
def broker():
 folder=DATA/'broker';folder.mkdir(exist_ok=True,mode=0o700);token(folder/'token')
 socket=folder/'broker.sock';pidfile=folder/'pid'
 if not socket.exists():
  environment=dict(os.environ,TULSHE_DECODE_BROKER_TOKEN_FILE=str(folder/'token'),TULSHE_DECODE_MODE='host',TULSHE_PROFILE='cpu-dev')
  with (folder/'broker.log').open('ab') as log:process=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','services.asset_processing.broker','--socket',str(socket)],cwd=ROOT,env=environment,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
  pidfile.write_text(str(process.pid))
  for _ in range(100):
   if process.poll() is not None:raise RuntimeError('Task-scoped private decoder broker did not start')
   if socket.exists():break
   time.sleep(.1)
  else:raise RuntimeError('Private decoder broker socket deadline expired')
 return folder
def start():
 require_device(4)
 if subprocess.run(['docker','inspect',CELL],capture_output=True).returncode==0:raise RuntimeError('Candidate cell already exists; do not replace a running or failed attempt implicitly')
 free=int(run(['nvidia-smi','-i','4','--query-gpu=memory.free','--format=csv,noheader,nounits']).stdout.strip())
 if free<36000:raise RuntimeError('Less than36,000MiB headroom on reserved GPU4; no load attempted')
 image=run(['docker','image','inspect',IMAGE,'--format','{{.Id}}']).stdout.strip();folder=broker();secret=token(DATA/'service.token');spec=TARGETS[TARGET];cell=DATA/'cell';cell.mkdir(exist_ok=True,mode=0o700)
 snapshot=Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-Lite-distill-5s-Diffusers')/spec['revision']
 profile={'target':TARGET,'model_path':'/models','checkpoint_digest':PROFILES[TARGET]['checkpoint_digest'],'license_approved':True,'execution_approved':True};save(DATA/'profile.json',profile)
 network=subprocess.run(['docker','network','inspect',NETWORK],capture_output=True,text=True)
 if network.returncode:run(['docker','network','create','--internal',NETWORK])
 elif json.loads(network.stdout)[0].get('Internal') is not True:raise RuntimeError('Candidate network is not private/internal')
 command=['docker','run','-d','--name',CELL,'--network',NETWORK,'--user',f'{os.getuid()}:{os.getgid()}','--gpus','device=4','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--cpus','8','--memory','64g','--pids-limit','512','--ulimit','core=0:0','--shm-size','4g','--tmpfs','/tmp:rw,nosuid,size=2g','-p',f'127.0.0.1:{PORT}:{PORT}']
 env={'TULSHE_RUNTIME_IMAGE_DIGEST':image,'TULSHE_CONDITIONED_TOKEN_FILE':'/run/service.token','TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock','TULSHE_DECODE_MODE':'broker','TULSHE_DECODE_BROKER_SOCKET':'/broker/broker.sock','TULSHE_DECODE_BROKER_TOKEN_FILE':'/broker/token','TULSHE_DECODE_RUNTIME_FILE':'/run/decode-runtime.json','HF_HOME':'/runtime/cache/hf','XDG_CACHE_HOME':'/runtime/cache','TRITON_CACHE_DIR':'/runtime/cache/triton','FLASHINFER_WORKSPACE_BASE':'/runtime/cache/flashinfer','USER':'tulshe-conditioning','LOGNAME':'tulshe-conditioning'}
 for key,value in env.items():command+=['-e',key+'='+value]
 for source,target,mode in [(snapshot,'/models','ro'),(cell,'/runtime','rw'),(DATA/'service.token','/run/service.token','ro'),(DATA/'profile.json','/run/profile.json','ro'),(ROOT/'.data/decode-runtime.json','/run/decode-runtime.json','ro'),(folder,'/broker','ro'),(ROOT/'.data/media-gpu4','/shared','rw')]:command+=['-v',f'{source}:{target}:{mode}']
 command += [image,'-m','services.workers.media.native.conditioned_server','--profile-file','/run/profile.json','--root','/runtime','--port',str(PORT)]
 started=time.monotonic();run(command)
 network=json.loads(run(['docker','inspect',CELL]).stdout)[0]['NetworkSettings']['Networks'][NETWORK]
 subnet=json.loads(run(['docker','network','inspect',NETWORK]).stdout)[0]['IPAM']['Config'][0]['Subnet']
 with (DATA/'proxy.log').open('ab') as log:proxy=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'infra/gpu/conditioned_proxy.py'),'--address',network['IPAddress'],'--port',str(PORT),'--subnet',subnet],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
 (DATA/'proxy.pid').write_text(str(proxy.pid))
 try:
  while time.monotonic()-started<240:
   if run(['docker','inspect',CELL,'--format','{{.State.Running}}']).stdout.strip()!='true':raise RuntimeError('Candidate exited before readiness')
   try:
    with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{PORT}/healthz',headers={'Authorization':'Bearer '+secret}),timeout=2) as response:health=json.load(response)
    if health.get('ready') is True:break
   except (OSError,ValueError):pass
   time.sleep(1)
  else:raise RuntimeError('Candidate startup240second bound exceeded')
  if health.get('adapter_digest')!=adapter_digest() or health.get('runtime_image_digest')!=image:raise RuntimeError('Immutable image source/runtime differs from this checkout')
  config={**health,'enabled':True,'base_url':f'http://127.0.0.1:{PORT}','token_file':str(DATA/'service.token')};save(DATA/'runtime.json',{'schema_version':'1.0.0','targets':{TARGET:config}})
  result={'startup_seconds':time.monotonic()-started,'health':health,'initial_free_vram_mib':free,'model_directory':str(snapshot),'persistent':True,'production_eligible':False};save(EVIDENCE/'startup.json',result);print(json.dumps(result,indent=2))
 finally:
  logs=subprocess.run(['docker','logs',CELL],capture_output=True,text=True);(EVIDENCE/'startup.log').write_text((logs.stdout+logs.stderr).replace(secret,'[REDACTED]'))
def smoke():
 from PIL import Image,ImageDraw
 from services.workers.media.native.conditioned_client import generate_conditioned,purge_conditioned
 os.environ['TULSHE_CONDITIONED_RUNTIME_FILE']=str(DATA/'runtime.json');config=json.loads((DATA/'runtime.json').read_text())['targets'][TARGET]
 image=Image.new('RGB',(864,480),(26,40,58));draw=ImageDraw.Draw(image);draw.rectangle((120,235,744,420),fill=(166,112,62));draw.ellipse((290,90,570,340),fill=(220,170,80));draw.rectangle((405,100,455,200),fill=(65,125,170));reference=DATA/'original-cc0-still-life.png';image.save(reference)
 checksum=hashlib.sha256(reference.read_bytes()).hexdigest();ref={'asset_id':'asset_conditioned_cc0_reference','sha256':checksum,'mime_type':'image/png','size_bytes':reference.stat().st_size,'expires_at':'2030-01-01T00:00:00Z'}
 ident='conditioned_image_smoke_'+secrets.token_hex(6);path=DATA/(ident+'.mp4');started=time.monotonic();stop=threading.Event();peaks=[]
 def monitor():
  while not stop.is_set():
   try:peaks.append(int(run(['nvidia-smi','-i','4','--query-gpu=memory.used','--format=csv,noheader,nounits'],timeout=3).stdout.strip()))
   except Exception:pass
   stop.wait(.25)
 thread=threading.Thread(target=monitor,daemon=True);thread.start()
 try:
  metadata=generate_conditioned('An original ceramic still life on a wooden table. A gentle camera push-in. Soft ambient room sound.',{'seed':42},path,target=TARGET,job_id=ident,workspace_id='public_synthetic_conditioning',reference=LocalAsset(ref['asset_id'],'public_synthetic_conditioning',reference,'image/png',checksum),conditioning_refs={'reference':ref},model_id=config['model_id'],release_id=config['release_id'],checkpoint_digest=config['checkpoint_digest'],runtime_image_digest=config['runtime_image_digest'],conditioning_adapter_digest=config['adapter_digest'])
  result={'profile':'single-pinned-image-conditioning-mechanical-smoke','admitted':1,'completed':1,'failed':0,'metadata':metadata,'elapsed_seconds':time.monotonic()-started,'allocated_gpu_seconds_upper_bound':time.monotonic()-started,'peak_total_gpu4_used_mib':max(peaks) if peaks else None,'gpu_memory_scope':'Total device usage including idle resident canonical cells; not attributed exclusively to candidate.','reference':ref,'reference_license':'CC0-1.0 original procedural geometry; no real person','runtime_config_sha256':hashlib.sha256((DATA/'runtime.json').read_bytes()).hexdigest(),'production_eligible':False,'quality_qualified':False}
  print(json.dumps(result,indent=2));save(EVIDENCE/'smoke.json',result)
 except Exception as exc:
  save(EVIDENCE/'smoke-failed.json',{'admitted':1,'completed':0,'failed':1,'error_class':type(exc).__name__,'error_code':getattr(exc,'code',None),'elapsed_seconds':time.monotonic()-started,'production_eligible':False});raise
 finally:
  stop.set();thread.join(timeout=4)
  try:purge_conditioned(ident,'public_synthetic_conditioning',target=TARGET)
  except Exception:pass
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['build','start','smoke']);args=parser.parse_args();DATA.mkdir(parents=True,exist_ok=True,mode=0o700);DATA.chmod(0o700);EVIDENCE.mkdir(parents=True,exist_ok=True)
 lock=(DATA/'maintenance.lock').open('a+b')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise SystemExit('Task-specific conditioned maintenance lock is occupied')
 {'build':build,'start':start,'smoke':smoke}[args.action]()
