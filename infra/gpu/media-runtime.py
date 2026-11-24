"""Private resident native music/video cells sharing the reserved GPU4 queue."""
import argparse,hashlib,json,os,subprocess,time,urllib.request,urllib.error
from pathlib import Path
import sys
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2]
PROFILES={'effects':('tulshe-media:kandinsky6-d043','MOSS-SoundEffect','1cc77ff2357c8aa8f95fd0c6512cf3cf65860d6e',18107,240),'music':('tulshe-media:acestep15-native','Ace-Step1.5','19671f406d603126926c1b7e2adc169acbcade22',18105,240),'video':('tulshe-media:kandinsky6-d043','Kandinsky-6.0-Lite-distill-5s-Diffusers','4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81',18106,360)}
def run(args,**kw):guard_docker(args);return subprocess.run(args,check=True,capture_output=True,text=True,**kw)
def main(profile):
 require_device(4)
 image,model,revision,port,startup_limit=PROFILES[profile];snapshot=Path('/raid/arup/.cache/tulshe-models')/model/revision
 runtime=ROOT/f'.data/{profile}-runtime';runtime.mkdir(parents=True,exist_ok=True);shared=ROOT/'.data/media-gpu4';shared.mkdir(exist_ok=True)
 secret_path=ROOT/'.data/media-runtime.token';secret=secret_path.read_text().strip();digest=run(['docker','image','inspect',image,'--format','{{.Id}}']).stdout.strip();name='tulshe-'+profile+'-gpu4'
 started=time.monotonic();evidence=ROOT/'services/workers/media/native/evidence'/profile;evidence.mkdir(parents=True,exist_ok=True)
 command=['docker','run','-d','--name',name,'--user',f'{os.getuid()}:{os.getgid()}','--gpus','device=4','--shm-size','4g','-p',f'127.0.0.1:{port}:{port}','-e','LOGNAME=tulshe','-e','USER=tulshe','-e','FLASHINFER_WORKSPACE_BASE=/runtime','-e','XDG_CACHE_HOME=/runtime/xdg-cache','-e','HF_HOME=/runtime/hf-cache','-e','NUMBA_CACHE_DIR=/runtime/numba-cache','-e','TORCHINDUCTOR_CACHE_DIR=/runtime/torch-cache','-e','TRITON_CACHE_DIR=/runtime/triton-cache','-e','TULSHE_MEDIA_GPU_LOCK=/shared/gpu4.lock','-e','TULSHE_MEDIA_TOKEN_FILE=/run/media.token','-e','TULSHE_MEDIA_RUNTIME_DIGEST='+digest,'-v',f'{ROOT}:/workspace:ro','-v',f'{snapshot}:/models:ro','-v',f'{runtime}:/runtime','-v',f'{shared}:/shared','-v',f'{secret_path}:/run/media.token:ro']
 if profile!='music':command+=['-e','PYTHONPATH=/workspace']
 if profile=='effects':command+=['-v','/raid/arup/.cache/tulshe-models/MOSS-Audio-Tokenizer/3cd226ba2947efa357ef453bcad111b6eafba782:/codec:ro']
 command += [image,'-m','services.workers.media.native.server','--profile',profile,'--model-path','/models','--root','/runtime/requests','--port',str(port)]
 if profile=='effects':command+=['--codec-path','/codec']
 run(command)
 try:
  while time.monotonic()-started<startup_limit:
   if run(['docker','inspect','--format','{{.State.Running}}',name]).stdout.strip()!='true':raise RuntimeError('Native '+profile+' cell exited before readiness')
   try:
    req=urllib.request.Request(f'http://127.0.0.1:{port}/healthz',headers={'Authorization':'Bearer '+secret})
    with urllib.request.urlopen(req,timeout=2) as response:health=json.load(response)
    if health.get('ready'):break
   except (urllib.error.URLError,TimeoutError,ConnectionError):pass
   time.sleep(1)
  else:raise TimeoutError('Native '+profile+' startup deadline exceeded')
  info={'profile':'gpu-staging','workload':profile,'health':health,'startup_seconds':time.monotonic()-started,'hardware':run(['nvidia-smi','-i','4','--query-gpu=index,uuid,name,driver_version,memory.used','--format=csv,noheader,nounits']).stdout.strip(),'persistent':True,'production_eligible':False,'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'services/workers/media/native').glob('*.py'))}}
  (evidence/'startup.json').write_text(json.dumps(info,indent=2)+'\n');print(json.dumps(info,indent=2),flush=True)
 finally:
  logs=subprocess.run(['docker','logs',name],capture_output=True,text=True);(evidence/'startup.log').write_text((logs.stdout+logs.stderr).replace(secret,'[REDACTED]'))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('profile',choices=PROFILES);main(p.parse_args().profile)
