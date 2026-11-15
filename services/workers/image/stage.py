"""Start one private resident A100 image worker and record real PNG smoke evidence."""
import argparse,hashlib,json,os,subprocess,time,urllib.error,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
IMAGE='tulshe-image:flux-klein-diffusers037'
MODEL='/raid/arup/.cache/tulshe-models/FLUX.2-klein-4B/e7b7dc27f91deacad38e78976d1f2b499d76a294'
def execute(command,**kwargs):return subprocess.run(command,check=True,text=True,capture_output=True,**kwargs)
def main(args):
 if args.gpu!=1:raise ValueError('This isolated staging reservation uses onlyGPU1')
 version=execute(['docker','image','inspect',IMAGE,'--format','{{.Id}}']).stdout.strip();folder=ROOT/'.data/image-runtime';folder.mkdir(parents=True,exist_ok=True)
 token_file=ROOT/'.data/image-runtime.token'
 if not token_file.exists():
  fd=os.open(token_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(os.urandom(32).hex())
 token=token_file.read_text().strip();name='tulshe-image-gpu1'
 hardware=execute(['nvidia-smi','-i','1','--query-gpu=index,uuid,name,driver_version,memory.used','--format=csv,noheader,nounits']).stdout.strip()
 if int(hardware.split(',')[-1].strip())>1000:raise ValueError('Reserved GPU1 is not idle')
 command=['docker','run','-d','--name',name,'--user',f'{os.getuid()}:{os.getgid()}','--gpus','device=1','--shm-size','4g','-p','127.0.0.1:18101:18101','-v',f'{ROOT}:/workspace:ro','-v',f'{Path(MODEL)}:/models:ro','-v',f'{folder}:/runtime','-v',f'{token_file}:/run/image.token:ro','-e','PYTHONPATH=/workspace','-e','LOGNAME=tulshe','-e','USER=tulshe','-e','TORCHINDUCTOR_CACHE_DIR=/runtime/torch-cache','-e','TRITON_CACHE_DIR=/runtime/triton-cache','-e','HF_HOME=/runtime/hf-cache','-e','TULSHE_IMAGE_TOKEN_FILE=/run/image.token','-e','TULSHE_IMAGE_RUNTIME_DIGEST='+version,IMAGE,'-m','services.workers.image.server','--model-path','/models','--root','/runtime/requests']
 started=time.monotonic();execute(command,timeout=30);health=None
 try:
  while time.monotonic()-started<300:
   if execute(['docker','inspect','--format','{{.State.Running}}',name]).stdout.strip()!='true':raise RuntimeError('Native image runtime exited before ready')
   try:
    req=urllib.request.Request('http://127.0.0.1:18101/healthz',headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(req,timeout=2) as response:health=json.load(response)
    if health.get('ready'):break
   except (urllib.error.URLError,TimeoutError,ConnectionError):pass
   time.sleep(1)
  else:raise TimeoutError('Image worker startup budget exhausted')
  os.environ.update(TULSHE_IMAGE_ENABLED='1',TULSHE_IMAGE_URL='http://127.0.0.1:18101',TULSHE_IMAGE_TOKEN_FILE=str(token_file))
  from services.workers.image.client import generate_image
  records=[]
  for index,dimension in enumerate([512,768,1024]):
   output=folder/'smoke'/f'image-{dimension}.png';begin=time.monotonic()
   metadata=generate_image('An original watercolor illustration of a small green teapot on a wooden table beside a sunlit window, no text, no people.',{'width':dimension,'height':dimension,'seed':42,'num_inference_steps':4},output,request_id='smoke-image-'+str(dimension),job_id='staging-image-'+str(dimension),workspace_id='staging-synthetic',checkpoint_digest=health['checkpoint_digest'],runtime_image_digest=version)
   records.append({'dimension':dimension,'state':'completed','completion_seconds':time.monotonic()-begin,'manifest':metadata})
  git_sha=execute(['git','rev-parse','HEAD'],cwd=ROOT).stdout.strip();dirty=bool(execute(['git','status','--porcelain'],cwd=ROOT).stdout)
  source={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((ROOT/'services/workers/image').glob('*.py'))}
  result={'profile':'gpu-staging-image-smoke','candidate_sha':git_sha,'dirty_source':dirty,'source_sha256':source,'runtime_image_digest':version,'model':health,'hardware':hardware,'startup_seconds':time.monotonic()-started-sum(row['completion_seconds'] for row in records),'admitted':len(records),'successful':len(records),'failed':0,'concurrency':1,'precision':'bfloat16','records':records,'quality_qualified':False,'production_eligible':False,'worker_persistent':True}
  target=ROOT/'services/workers/image/evidence';target.mkdir(exist_ok=True)
  (target/'gpu-smoke.json').write_text(json.dumps(result,indent=2)+'\n')
  print(json.dumps({key:value for key,value in result.items() if key not in ['source_sha256','records']},indent=2))
 finally:
  logs=subprocess.run(['docker','logs',name],capture_output=True,text=True)
  target=ROOT/'services/workers/image/evidence';target.mkdir(exist_ok=True)
  (target/'runtime.log').write_text((logs.stdout+logs.stderr).replace(token,'[REDACTED]'))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--gpu',type=int,default=1);main(p.parse_args())
