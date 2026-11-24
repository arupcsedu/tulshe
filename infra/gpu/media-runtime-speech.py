"""Start a private resident Qwen3 stock-voice worker on reserved GPU4."""
import argparse,hashlib,json,os,subprocess,time,urllib.request,urllib.error
from pathlib import Path
import sys
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2]
IMAGE='tulshe-speech:qwen3-06b-011'
MODEL=Path('/raid/arup/.cache/tulshe-models/Qwen3-TTS-0.6B-CustomVoice/85e237c12c027371202489a0ec509ded67b5e4b5')
def command(args,**kw):guard_docker(args);return subprocess.run(args,check=True,capture_output=True,text=True,**kw)
def main(serve_only=False):
 require_device(4)
 name='tulshe-speech-gpu4';runtime=ROOT/'.data/speech-runtime';runtime.mkdir(parents=True,exist_ok=True)
 # A previous direct Docker smoke may have created this bind mount as root.
 if runtime.stat().st_uid!=os.getuid():
  command(['docker','run','--rm','-v',str(runtime)+':/runtime',IMAGE,'-c',f'import os; os.chown("/runtime",{os.getuid()},{os.getgid()})'])
 secret_path=ROOT/'.data/media-runtime.token'
 if not secret_path.exists():
  fd=os.open(secret_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(os.urandom(32).hex())
 shared=ROOT/'.data/media-gpu4';shared.mkdir(exist_ok=True)
 secret=secret_path.read_text().strip();digest=command(['docker','image','inspect',IMAGE,'--format','{{.Id}}']).stdout.strip()
 hardware=command(['nvidia-smi','-i','4','--query-gpu=index,uuid,name,driver_version,memory.used','--format=csv,noheader,nounits']).stdout.strip()
 if not serve_only and int(hardware.split(',')[-1].strip())>1000:raise ValueError('Reserved GPU4 is not idle for an isolated qualification')
 if serve_only and int(command(['nvidia-smi','-i','4','--query-gpu=memory.free','--format=csv,noheader,nounits']).stdout.strip())<8000:raise ValueError('Reserved GPU4 has insufficient speech-serving headroom')
 started=time.monotonic()
 command(['docker','run','-d','--name',name,'--user',f'{os.getuid()}:{os.getgid()}','--gpus','device=4','--shm-size','2g','-p','127.0.0.1:18104:18104','-e','TULSHE_MEDIA_GPU_LOCK=/shared/gpu4.lock','-v',f'{shared}:/shared','-e','PYTHONPATH=/workspace','-e','LOGNAME=tulshe','-e','USER=tulshe','-e','HF_HOME=/runtime/hf-cache','-e','NUMBA_CACHE_DIR=/runtime/numba-cache','-e','TULSHE_MEDIA_TOKEN_FILE=/run/media.token','-e','TULSHE_MEDIA_RUNTIME_DIGEST='+digest,'-v',f'{ROOT}:/workspace:ro','-v',f'{MODEL}:/models:ro','-v',f'{runtime}:/runtime','-v',f'{secret_path}:/run/media.token:ro',IMAGE,'-m','services.workers.media.native.server','--model-path','/models','--root','/runtime/requests'])
 try:
  while time.monotonic()-started<120:
   if command(['docker','inspect','--format','{{.State.Running}}',name]).stdout.strip()!='true':raise RuntimeError('Speech runtime exited before readiness')
   try:
    request=urllib.request.Request('http://127.0.0.1:18104/healthz',headers={'Authorization':'Bearer '+secret})
    with urllib.request.urlopen(request,timeout=2) as response:health=json.load(response)
    if health.get('ready'):break
   except (urllib.error.URLError,TimeoutError,ConnectionError):pass
   time.sleep(1)
  else:raise TimeoutError('Speech runtime startup cap exceeded')
  if serve_only:
   print(json.dumps({'ready':True,'startup_seconds':time.monotonic()-started,'health':health,'serve_only':True},indent=2));return
  from services.workers.media.native.client import generate_speech
  os.environ.update(TULSHE_MEDIA_URL='http://127.0.0.1:18104',TULSHE_MEDIA_TOKEN_FILE=str(secret_path))
  records=[];startup=time.monotonic()-started
  for index,(voice,prompt,limit) in enumerate([('Ryan','Welcome to Tulshe. This original speech is generated locally.',15),('Aiden','The library opens at nine. Please return your books on Friday.',15),('Ryan','One two three four five six seven eight nine ten.',2)]):
   begin=time.monotonic();manifest=generate_speech(prompt,{'voice':voice,'duration_seconds':limit,'seed':42},runtime/f'smoke-{index}.wav',job_id=f'native-speech-smoke-v2-{index}',workspace_id='qualification-synthetic',runtime_image_digest=digest)
   records.append({'state':'completed','voice':voice,'synthetic_input':prompt,'wall_seconds':time.monotonic()-begin,'manifest':manifest})
  evidence={'schema_version':'1.0.0','profile':'gpu-staging','hardware':hardware,'model':health,'startup_seconds':startup,'admitted':len(records),'successful':len(records),'failed':0,'concurrency':1,'records':records,'quality_qualified':False,'production_eligible':False,'worker_persistent':True,'candidate_sha':command(['git','rev-parse','HEAD'],cwd=ROOT).stdout.strip(),'dirty_source':bool(command(['git','status','--porcelain'],cwd=ROOT).stdout),'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'services/workers/media/native').glob('*.py'))}}
  out=ROOT/'services/workers/media/native/evidence';out.mkdir(exist_ok=True);(out/'gpu-smoke.json').write_text(json.dumps(evidence,indent=2)+'\n')
  print(json.dumps({k:v for k,v in evidence.items() if k not in {'records','source_sha256'}},indent=2))
 finally:
  logs=subprocess.run(['docker','logs',name],capture_output=True,text=True);out=ROOT/'services/workers/media/native/evidence';out.mkdir(exist_ok=True);(out/('runtime-maintenance.log' if serve_only else 'runtime.log')).write_text((logs.stdout+logs.stderr).replace(secret,'[REDACTED]'))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--serve-only',action='store_true');main(p.parse_args().serve_only)
