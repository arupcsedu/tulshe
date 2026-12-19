"""Operator-only Kubric resource qualification with durable two-A100 custody.

This is a prerequisite probe, not a campaign trial or a public training API.
It never marks a technique, perceptual metric, release or resume qualified.
An uncertain original operation is status-only; it is not resubmitted.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
BASE_IMAGE='sha256:033197872696feb33c743d506099305f6f739ee4ad26d40e9d2ad57941ef5e7a'
SCHEMA='tulshe-ltx-campaign-probe'
LABEL='com.tulshe.ltx-campaign-probe'
GPU_UUID='GPU-65be4c86-ba09-d1e9-808c-982249492645'
SHA=re.compile(r'^[0-9a-f]{64}$')

def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def checksum(value):return hashlib.sha256(packed(value)).hexdigest()
def require(value,code):
 if not value:raise ValueError(code)
def physical_device(value=4):
 require(type(value)is int and value in{0,4},'PROBE_DEVICE_SCOPE')
 return value
def device_custody(intent,config=None,environ=None,*,runtime=False):
 """Derive child custody only from a strictly bound host intent."""
 require(type(runtime)is bool,'PROBE_DEVICE_ENV_SCOPE')
 device=physical_device(intent['device']);uuid=intent['gpu_uuid']
 require(type(uuid)is str and re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',uuid),'PROBE_GPU_UUID_REQUIRED')
 if config is not None:require(physical_device(config['physical_device'])==device,'PROBE_CONFIG_DEVICE_CHANGED')
 value={'device':device,'path':f'/shared/gpu{device}.lock','uuid':uuid}
 if environ is not None:
  # NVIDIA's CDI injection may consume the selector and set it to exactly
  # 'void' inside the process. The actual Docker configuration stays strict;
  # the child must still verify one visible A100 with the exact physical UUID.
  require(environ.get('NVIDIA_VISIBLE_DEVICES')in({str(device),'void'}if runtime else{str(device)}),'PROBE_DEVICE_ENV_CHANGED')
  require(all(environ.get(key)==expected for key,expected in
   {'CUDA_VISIBLE_DEVICES':'0','TULSHE_NATIVE_GPU_UUID':uuid,'TULSHE_NATIVE_GPU_LOCK':value['path']}.items()),'PROBE_DEVICE_ENV_CHANGED')
 return value
def verify_physical_uuid(device,uuid):
 device=physical_device(device);device_custody({'device':device,'gpu_uuid':uuid})
 observed=subprocess.check_output(['nvidia-smi','-i',str(device),'--query-gpu=uuid','--format=csv,noheader'],text=True,timeout=10).strip()
 require(observed==uuid,'PROBE_PHYSICAL_GPU_CHANGED')
 return uuid
def assert_container_device(row,intent,state_root):
 """Attest the actual stopped container before allowing a native start."""
 require(row['Image']==intent['image_digest']and row['Config'].get('Labels',{}).get(LABEL)==intent['native_action_id'],'PROBE_CONTAINER_SOURCE_CHANGED')
 bound=device_custody(intent);host=row['HostConfig'];requests=host.get('DeviceRequests')
 require(type(requests)is list and len(requests)==1,'PROBE_CONTAINER_DEVICE_CHANGED')
 request=requests[0]
 require(request.get('Driver')=='nvidia'and request.get('DeviceIDs')==[str(bound['device'])]
  and type(request.get('Count',0))is int and request.get('Count',0)==0 and request.get('Capabilities')==[['gpu']]
  and request.get('Options')in(None,{})and not host.get('Devices'),'PROBE_CONTAINER_DEVICE_CHANGED')
 values=row['Config']['Env'];require(type(values)is list and all(type(v)is str and '='in v for v in values),'PROBE_DEVICE_ENV_CHANGED')
 env=dict(v.split('=',1)for v in values);require(len(env)==len(values),'PROBE_DEVICE_ENV_CHANGED')
 device_custody(intent,environ=env)
 shared=[m for m in row['Mounts']if m.get('Destination')=='/shared']
 require(len(shared)==1 and shared[0].get('Type')=='bind'and shared[0].get('RW')is True
  and shared[0].get('Source')==str(Path(state_root)/'devices'/str(bound['device'])),'PROBE_CONTAINER_MOUNT_CHANGED')
 require(row['State']['Running']is False,'PROBE_CONTAINER_ALREADY_RUNNING')
def file_sha(path):
 with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def private_dir(path):
 path=Path(path)
 require(path.is_absolute()and not any(p.is_symlink()for p in [path,*path.parents]),'PROBE_PATH_SCOPE')
 path.mkdir(parents=True,exist_ok=True,mode=0o700)
 require(path.stat().st_uid==os.getuid()and not path.stat().st_mode&0o077,'PROBE_PRIVATE_DIRECTORY')
 return path
def write(path,value):
 path=Path(path);raw=packed(value)
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
 directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(directory)
 finally:os.close(directory)
def load(path,limit=16*1024**2):
 path=Path(path);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,'rb')as stream:
  before=os.fstat(stream.fileno());require(before.st_uid==os.getuid()and not before.st_mode&0o077 and before.st_nlink==1 and 0<before.st_size<=limit,'PROBE_PRIVATE_FILE')
  raw=stream.read(limit+1);after=os.fstat(stream.fileno())
 require(len(raw)==before.st_size and(before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns),'PROBE_FILE_CHANGED')
 return json.loads(raw)

def source_files():
 from ml.ltx_lab import spec
 names=set(spec.source_files())|{'infra/gpu/ltx_campaign_probe.py','infra/gpu/ltx_probe_inputs.py'}
 return {name:file_sha(ROOT/name)for name in sorted(names)}

def resume_identity(path,config,records):
 from ml.ltx_lab import campaign,campaign_engine,spec
 path=Path(path)
 require(path.is_absolute()and path.is_dir()and not any(p.is_symlink()for p in [path,*path.parents])and path.stat().st_uid==os.getuid()and not path.stat().st_mode&0o077,'PROBE_RESUME_PRIVATE_DIRECTORY')
 manifest=campaign_engine.checkpoint_manifest(path,config,spec.digest(campaign.training_order(records,config['recipe'],config['steps'])))
 for name in ['weights.safetensors','state.pt','manifest.json']:
  require((path/name).is_file()and not(path/name).is_symlink(),'PROBE_RESUME_PRIVATE_FILE')
  info=(path/name).stat()
  require(info.st_uid==os.getuid()and not info.st_mode&0o077 and info.st_nlink==1,'PROBE_RESUME_PRIVATE_FILE')
 return {'step':manifest['step'],'manifest_sha256':file_sha(path/'manifest.json'),'files':manifest['files'],'sample_order_digest':manifest['sample_order_digest']}

def validate_probe_options(args):
 physical_device(getattr(args,'device',4))
 seed=getattr(args,'training_seed',None);stop=getattr(args,'stop_after_checkpoint',False)
 require(seed is None or type(seed)is int and seed in {42,43,44},'PROBE_TRAINING_SEED')
 require(type(stop)is bool and type(args.steps)is int and 1<=args.steps<=2000,'PROBE_INTERRUPT_OPTIONS')
 require(not stop or args.steps>=2 and getattr(args,'resume_from',None)is None,'PROBE_INTERRUPT_MIDPOINT_ONLY')
 return seed,stop

class CheckpointStop:
 """Cancel only after the existing committed midpoint is independently durable."""
 def __init__(self,output,intent,config,records,intent_path):
  self.output=Path(output);self.intent=intent;self.config=config;self.records=records
  self.intent_path=Path(intent_path);self.trigger=None
  flag=intent.get('stop_after_checkpoint',False);step=intent.get('stop_after_checkpoint_step')
  require(type(flag)is bool and(not flag and step is None or flag and type(step)is int and config['steps']>=2
   and step==max(1,config['steps']//2)and intent.get('resume_checkpoint')is None),'PROBE_INTERRUPT_INTENT')
 def __call__(self):
  if(self.output/'cancel').exists():return True
  if not self.intent.get('stop_after_checkpoint',False):return False
  if self.trigger is not None:return True
  step=self.intent['stop_after_checkpoint_step'];path=self.output/'training/checkpoints'/f'step-{step:05d}'
  if not path.exists():return False
  require((path/'manifest.json').is_file(),'PROBE_INTERRUPT_CHECKPOINT_INCOMPLETE')
  before=resume_identity(path,self.config,self.records)
  require(before['step']==step,'PROBE_INTERRUPT_CHECKPOINT_STEP')
  # The unchanged engine commits the directory by rename. Flush every payload
  # and both directory entries here before writing evidence or cancelling.
  for name in ['weights.safetensors','state.pt','manifest.json']:
   fd=os.open(path/name,os.O_RDONLY|os.O_NOFOLLOW)
   try:os.fsync(fd)
   finally:os.close(fd)
  for directory in [path,path.parent,path.parent.parent,self.output]:
   fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
   try:os.fsync(fd)
   finally:os.close(fd)
  require(resume_identity(path,self.config,self.records)==before,'PROBE_INTERRUPT_CHECKPOINT_CHANGED')
  trigger={'schema_version':SCHEMA+'-checkpoint-interruption-v1','native_action_id':self.intent['native_action_id'],
   'intent_sha256':file_sha(self.intent_path),'config_digest':self.config['config_digest'],
   'step':step,'checkpoint':before,'all_checkpoint_files_and_directories_fsynced':True,
   'trigger':'next-engine-guard-after-committed-midpoint','quality_qualified':False}
  write(self.output/'checkpoint-interruption.json',trigger);self.trigger=trigger
  return True

def validate_interruption(output,intent,config,records,child_receipt,intent_path):
 output=Path(output);marker=output/'checkpoint-interruption.json'
 require(intent.get('stop_after_checkpoint')is True and child_receipt.get('error_class')=='InterruptedError'
  and child_receipt.get('error_code')=='PROBE_EXPECTED_CHECKPOINT_INTERRUPTION'
  and child_receipt.get('checkpoint_interruption_sha256')==file_sha(marker),'PROBE_INTERRUPT_EVIDENCE')
 trigger=load(marker);step=intent['stop_after_checkpoint_step']
 checkpoint=resume_identity(output/'training/checkpoints'/f'step-{step:05d}',config,records)
 require(trigger.get('schema_version')==SCHEMA+'-checkpoint-interruption-v1'
  and trigger.get('native_action_id')==intent['native_action_id']
  and trigger.get('intent_sha256')==file_sha(intent_path)and trigger.get('config_digest')==config['config_digest']
  and trigger.get('step')==step and trigger.get('checkpoint')==checkpoint
  and trigger.get('all_checkpoint_files_and_directories_fsynced')is True,'PROBE_INTERRUPT_EVIDENCE')
 return trigger

def build(output):
 """Build from the installed, pinned offline runtime; no GPU is requested."""
 import shutil
 from infra.gpu.two_a100 import Docker
 output=private_dir(output);sources=source_files()
 dockerfile=('FROM '+BASE_IMAGE+f'\nUSER root\nCOPY --chown={os.getuid()}:{os.getgid()} . /opt/tulshe/\n'
             'ENV PYTHONPATH=/opt/tulshe:/opt/ltx-src/packages/ltx-core/src:/opt/ltx-src/packages/ltx-trainer/src\n'
             'WORKDIR /opt/tulshe\n')
 recipe={'schema_version':SCHEMA+'-image-v1','base_image':BASE_IMAGE,'sources':sources,'dockerfile_sha256':hashlib.sha256(dockerfile.encode()).hexdigest()}
 recipe_digest=checksum(recipe);record_path=output/('image-'+recipe_digest[:20]+'.json')
 if record_path.exists():
  ready=load(record_path);docker=Docker()
  try:
   image=docker.call('GET','/images/'+ready['image_digest']+'/json')
   require(ready.get('sources')==sources and ready.get('recipe_digest')==recipe_digest and ready.get('cpu_import_ready')is True and image['Id']==ready['image_digest']and image['Config']['Labels'].get(LABEL)==recipe_digest,'PROBE_IMAGE_CHANGED')
   return {'image_record':str(record_path),'image_digest':image['Id'],'recipe_digest':recipe_digest,'gpu_calls':0,'already_built':True}
  finally:docker.client.close()
 context=output/('build-'+recipe_digest[:20]);context.mkdir(mode=0o700,exist_ok=False)
 for name in sources:
  target=context/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,target)
  require(file_sha(target)==sources[name],'PROBE_SOURCE_CHANGED')
 (context/'Dockerfile').write_text(dockerfile)
 tag='tulshe/ltx-kubric-probe:'+recipe_digest[:20]
 result=subprocess.run(['docker','build','--network','none','--pull=false','--label',LABEL+'='+recipe_digest,'-t',tag,str(context)],capture_output=True,text=True,timeout=300)
 (context/'build.log').write_text(result.stdout+result.stderr);(context/'build.log').chmod(0o600)
 require(result.returncode==0,'PROBE_IMAGE_BUILD_FAILED')
 docker=Docker()
 try:
  image=docker.call('GET','/images/'+tag+'/json');require(image['Config']['Labels'].get(LABEL)==recipe_digest,'PROBE_IMAGE_CHANGED')
  probe=subprocess.run(['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
   '--user',f'{os.getuid()}:{os.getgid()}','--env','NVIDIA_VISIBLE_DEVICES=void','--env','CUDA_VISIBLE_DEVICES=',
   '--env','PYTHONDONTWRITEBYTECODE=1','--tmpfs',f'/jit:rw,exec,nosuid,nodev,size=1g,mode=0700,uid={os.getuid()},gid={os.getgid()}',
   '--entrypoint','/opt/ltx/bin/python',image['Id'],'-B','-c',
   'import torch; from ml.ltx_lab import campaign,campaign_engine,kubric; import infra.gpu.ltx_campaign_probe; assert not torch.cuda.is_initialized(); print("CPU_IMPORT_READY_NO_GPU")'],capture_output=True,text=True,timeout=60)
  (context/'cpu-import.log').write_text(probe.stdout+probe.stderr);(context/'cpu-import.log').chmod(0o600)
  require(probe.returncode==0,'PROBE_CPU_IMPORT_FAILED')
  require(source_files()==sources,'PROBE_SOURCE_CHANGED')
  receipt={**recipe,'recipe_digest':recipe_digest,'image_digest':image['Id'],'executor_digest':checksum(sources),'engine_digest':sources['ml/ltx_lab/campaign_engine.py'],'cpu_import_ready':True,'gpu_calls':0}
  path=output/('image-'+recipe_digest[:20]+'.json');write(path,receipt)
  return {'image_record':str(path),'image_digest':image['Id'],'recipe_digest':recipe_digest,'gpu_calls':0}
 finally:docker.client.close()

def child():
 """CUDA child inherits the device lock from its CPU parent."""
 from ml.native import custody
 from ml.ltx_lab import campaign_engine,spec
 from infra.gpu import ltx_probe_inputs
 body=json.loads(sys.stdin.buffer.read(1024**2));intent=load('/probe/intent.json');config=load('/probe/config.json');records=load('/probe/records.json')
 receipt={'schema_version':SCHEMA+'-child-v1','intent_sha256':file_sha('/probe/intent.json'),'state':'failed','cuda_synchronized_before_exit':False}
 stop=None
 try:
  require(intent['config_digest']==config['config_digest']and intent['dataset_digest']==config['dataset_digest'],'PROBE_INPUT_CHANGED')
  require(intent['dataset_input_scope_digest']==checksum(load('/probe/dataset-input-scope.json')),'PROBE_DATASET_INPUT_SCOPE_CHANGED')
  ltx_probe_inputs.verify_snapshot('/dataset',records,load('/probe/dataset-input-scope.json'))
  require(intent['executor_digest']==checksum(source_files())and intent['engine_digest']==file_sha(ROOT/'ml/ltx_lab/campaign_engine.py'),'PROBE_EXECUTOR_CHANGED')
  require(file_sha('/usr/local/bin/ffmpeg')==intent['ffmpeg_sha256']and Path('/usr/local/bin/ffmpeg').stat().st_size==intent['ffmpeg_size_bytes'],'PROBE_FFMPEG_CHANGED')
  resume=intent.get('resume_checkpoint')
  if resume is not None:require(resume_identity('/resume',config,records)==resume,'PROBE_RESUME_CHANGED')
  stop=CheckpointStop('/output',intent,config,records,'/probe/intent.json')
  config_gpu=device_custody(intent,config,os.environ,runtime=True)
  receipt.update(device=config_gpu['device'],gpu_uuid=config_gpu['uuid'])
  custody.inherited_descriptor(config_gpu,body['descriptor'],bytes.fromhex(body['marker_hex']))
  custody.verify_cuda(config_gpu)
  def progress(phase,done,total):
   with open('/output/progress.jsonl','a')as stream:stream.write(json.dumps({'phase':phase,'completed':done,'total':total})+'\n')
  result=campaign_engine.run('/models','/output/training',config,dataset_root='/dataset',records=records,physical_uuid=intent['gpu_uuid'],physical_device=config_gpu['device'],
   cancelled=stop,progress=progress,resume_checkpoint=Path('/resume')if resume is not None else None)
  require(not intent.get('stop_after_checkpoint',False),'PROBE_EXPECTED_INTERRUPTION_NOT_OBSERVED')
  receipt.update(state='completed',result_sha256=file_sha('/output/training/result.json'),config_digest=result['config_digest'])
 except BaseException as error:
  receipt.update(error_class=type(error).__name__,error_code=str(error)if re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',str(error))else'PROBE_ENGINE_FAILED')
  if type(error)is InterruptedError and stop is not None and stop.trigger is not None:
   receipt.update(error_code='PROBE_EXPECTED_CHECKPOINT_INTERRUPTION',
    checkpoint_interruption_sha256=file_sha('/output/checkpoint-interruption.json'))
  import traceback
  diagnostic={'error_class':type(error).__name__,'frames':[{'file':Path(x.filename).name,'line':x.lineno,'function':x.name}for x in traceback.extract_tb(error.__traceback__)[-12:]]}
  write('/output/private-diagnostic.json',diagnostic)
 finally:
  try:
   torch=sys.modules.get('torch')
   if torch is not None and torch.cuda.is_initialized():torch.cuda.synchronize()
   receipt['cuda_synchronized_before_exit']=True
  except BaseException:receipt['error_code']='GPU_SYNCHRONIZATION_FAILED'
  write('/output/child-receipt.json',receipt)

def container_parent():
 """No Torch import in this process; keep the mutex through child reaping."""
 from ml.native import custody
 intent={};receipt={};reaped=False;forced=False;process=None;owner=None;stage='intent_load'
 def drained():return reaped and receipt.get('cuda_synchronized_before_exit')is True and receipt.get('intent_sha256')==file_sha('/probe/intent.json')and not forced
 try:
  intent=load('/probe/intent.json');stage='device_binding'
  bound=device_custody(intent,environ=os.environ,runtime=True)
  stage='mutex_entry'
  with custody.owned_lock(bound['path'],drained,metadata={'native_action_id':intent['native_action_id'],'device':bound['device'],'gpu_uuid':intent['gpu_uuid'],'purpose':'kubric-resource-probe'})as(fd,marker):
   try:
    stage='child_spawn'
    process=subprocess.Popen([sys.executable,'-B','-m','infra.gpu.ltx_campaign_probe','cuda-child'],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(fd,),start_new_session=True)
    stage='child_identity'
    owner=custody.identity(process);process.stdin.write(packed({'descriptor':fd,'marker_hex':marker.hex()}));process.stdin.close();started=time.monotonic();cancelled_at=None
    stage='child_wait'
    while process.poll()is None:
     if Path('/output/cancel').exists()or time.monotonic()-started>intent['max_wall_seconds']+30:
      if cancelled_at is None:Path('/output/cancel').touch(mode=0o600);cancelled_at=time.monotonic()
      if time.monotonic()-cancelled_at>10:custody.signal_owned(process,owner,signal.SIGINT)
      if time.monotonic()-cancelled_at>30:forced=True;custody.signal_owned(process,owner,signal.SIGKILL)
     time.sleep(.1)
    process.wait(timeout=10);reaped=True;stage='child_receipt';receipt=load('/output/child-receipt.json');stage='mutex_release'
   finally:
    if process is not None and process.poll()is None:
     forced=True;custody.signal_owned(process,owner,signal.SIGKILL);process.wait(timeout=10);reaped=True
  stage='container_receipt'
  value={'schema_version':SCHEMA+'-container-v1','device':bound['device'],'gpu_uuid':bound['uuid'],'state':receipt.get('state'),'child_reaped':reaped,'forced_termination':forced,'cuda_synchronized_before_exit':receipt.get('cuda_synchronized_before_exit'),'intent_sha256':file_sha('/probe/intent.json'),'mutex_held_through_cuda_drain':drained()}
  write('/output/container-receipt.json',value)
  return 0 if value['state']=='completed'else 2
 except BaseException as error:
  # Keep the original failure/custody unchanged while preserving enough bounded
  # context to diagnose failures before the CUDA child can create its receipt.
  try:
   import traceback
   code=getattr(error,'code',str(error))
   write('/output/parent-diagnostic.json',{'schema_version':SCHEMA+'-parent-diagnostic-v1',
    'stage':stage,'device':intent.get('device'),'native_action_id':intent.get('native_action_id'),
    'intent_sha256':file_sha('/probe/intent.json'),'error_class':type(error).__name__,
    'error_code':code if type(code)is str and re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',code)else'PROBE_PARENT_FAILED',
    'child_spawned':process is not None,'child_reaped':reaped,'forced_termination':forced,
    'frames':[{'file':Path(x.filename).name,'line':x.lineno,'function':x.name}for x in traceback.extract_tb(error.__traceback__)[-12:]],
    'status_only':True,'qualification_only':True})
  except BaseException:pass
  return 3

def _deployment(root):
 """Use the authorized deployment's private state from an isolated checkout."""
 root=Path(root).resolve();require(root.is_dir()and(root/'.data/two-a100/applied.json').is_file(),'PROBE_DEPLOYMENT_ROOT')
 settings=load(root/'.data/runtime-env.json')
 os.environ.update({key:str(value)for key,value in settings.items()})
 os.environ['TULSHE_DATA_ROOT']=str(root/'.data')
 from infra.gpu import two_a100 as gpu
 gpu.ROOT=root;gpu.STATE=root/'.data/two-a100';gpu.LAYOUT=root/'infra/gpu/two-a100.json'
 return gpu

@contextmanager
def maintained(gpu,state):
 """Persist uncertainty before releasing the admission maintenance marker."""
 device=physical_device(state.get('device',4))
 with gpu.admission_maintenance(device):
  try:yield
  except BaseException:
   uncertain=state.get('start_sent')and not state.get('drained')
   restore_pending=state.get('peer_evicted')and not state.get('restored')
   if uncertain or restore_pending:
    gpu.fence_controller(device,{'reason':'kubric_probe_cuda_or_restore_unconfirmed','device':device,'native_action_id':state['native_action_id'],'container_id':state.get('container_id')})
   raise

def wait_drained(device,timeout_seconds=30):
 """Retry only the bounded read-only physical PID query; never start or signal."""
 physical_device(device)
 require(type(timeout_seconds)in{int,float}and 0<timeout_seconds<=30,'PROBE_DRAIN_SCOPE')
 deadline=time.monotonic()+timeout_seconds
 while True:
  remaining=deadline-time.monotonic()
  if remaining<=0:raise ValueError('PROBE_PREPARATION_DRAIN_UNCONFIRMED')
  try:
   output=subprocess.check_output(['nvidia-smi','-i',str(device),'--query-compute-apps=pid','--format=csv,noheader,nounits'],
    text=True,stderr=subprocess.PIPE,timeout=min(10,remaining))
   if not output.strip():return
  except(OSError,subprocess.SubprocessError):pass
  remaining=deadline-time.monotonic()
  if remaining<=0:raise ValueError('PROBE_PREPARATION_DRAIN_UNCONFIRMED')
  time.sleep(min(.1,remaining))

def _physical_compute_pids(device=4):
 """Read selected physical host PIDs; an unreadable namespace is never idle."""
 device=physical_device(device)
 try:
  raw=subprocess.check_output(['nvidia-smi','-i',str(device),'--query-compute-apps=pid',
   '--format=csv,noheader,nounits'],text=True,stderr=subprocess.PIPE,timeout=10)
 except(OSError,subprocess.SubprocessError):raise ValueError('PROBE_PHYSICAL_CONTEXT_QUERY_UNAVAILABLE')from None
 require(type(raw)is str and len(raw)<=65536,'PROBE_PHYSICAL_CONTEXT_QUERY_MALFORMED')
 rows=[]if not raw.strip()else[line.strip()for line in raw.splitlines()]
 require(all(re.fullmatch(r'[1-9][0-9]{0,9}',row)and int(row)<=2147483647 for row in rows)
  and len(rows)==len(set(rows)),'PROBE_PHYSICAL_CONTEXT_QUERY_MALFORMED')
 return {int(row)for row in rows}

def assert_pre_eviction_contexts(docker,prior_id,device=4):
 """Only exact attested prior-container host PIDs may own existing contexts.

 The second snapshot narrows the observation race; strict post-stop drain is
 still mandatory. Local /proc visibility is deliberately not consulted.
 """
 device=physical_device(device);first=_physical_compute_pids(device);allowed=set()
 if prior_id is not None:
  try:top=docker.call('GET','/containers/'+prior_id+'/top',params={'ps_args':'-eo pid'})
  except(Exception):raise ValueError('PROBE_PRIOR_CONTAINER_TOP_UNAVAILABLE')from None
  require(type(top)is dict and top.get('Titles')==['PID']and type(top.get('Processes'))is list
   and 0<len(top['Processes'])<=4096,'PROBE_PRIOR_CONTAINER_TOP_MALFORMED')
  for row in top['Processes']:
   require(type(row)is list and len(row)==1 and type(row[0])is str
    and re.fullmatch(r'[1-9][0-9]{0,9}',row[0].strip())and int(row[0])<=2147483647,
    'PROBE_PRIOR_CONTAINER_TOP_MALFORMED')
   allowed.add(int(row[0]))
  require(len(allowed)==len(top['Processes']),'PROBE_PRIOR_CONTAINER_TOP_MALFORMED')
 require(first<=allowed,'PROBE_FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION')
 second=_physical_compute_pids(device)
 require(second<=allowed,'PROBE_FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION')
 return {'schema_version':SCHEMA+'-pre-eviction-contexts-v1','device':device,
  'prior_container_id':prior_id,'first_compute_host_pids':sorted(first),'confirmed_compute_host_pids':sorted(second),
  'allowed_prior_host_pids':sorted(allowed),'local_proc_namespace_used':False,
  'scope':'Read-only pre-eviction snapshots; strict physical post-stop drain remains required.'}

def prepare_peer(gpu,docker,probe,deployed,intent,state):
 """Caller holds maintenance/exclusive; commit prior identity before eviction."""
 device=physical_device(intent['device'])
 require(physical_device(state.get('device',device))==device,'PROBE_STATE_DEVICE_CHANGED');state['device']=device
 active=[key for key,record in deployed['cells'].items()if gpu.CELLS[key].device==device and docker.inspect(record['id'])['State']['Running']]
 require(device!=0 or not active,'PROBE_GPU0_PRIOR_MUST_BE_COLD')
 require(len(active)<=1,'PROBE_CONTROLLER_DRIFT');prior=active[0]if active else None
 original=docker.inspect(deployed['cells'][prior]['id'])if prior else None
 if prior:gpu.attest_clone(prior,original,deployed['cells'][prior])
 state['stage']='pre_eviction_physical_context_check'
 contexts=assert_pre_eviction_contexts(docker,original['Id']if original else None,device)
 identity={'native_action_id':intent['native_action_id'],'container_name':'tulshe-kubric-probe-'+intent['native_action_id'][-16:],
  'image_digest':intent['image_digest'],'device':device,'prior_profile':prior,'prior_record':deployed['cells'].get(prior),
  'prior_started_at':original['State'].get('StartedAt')if original else None,
  'intent_sha256':file_sha(probe/'inputs/intent.json'),'phase':'before_peer_stop','physical_context_guard':contexts}
 write(probe/'custody-intent.json',identity);state['stage']='custody_intent_committed'
 if prior:
  state['peer_evicted']=True;state['stage']='peer_stop_sent';docker.stop(original['Id'])
 state['stage']='preparation_drain_wait';wait_drained(device)
 state['prior_drained']=True;gpu.assert_activation_faults_clear(device);state['stage']='preparation_memory_check'
 require(gpu.hardware(device)>=73728,'PROBE_INSUFFICIENT_MEMORY')
 state['stage']='preparation_complete'
 return identity

def host_failure(probe,intent,state,error):
 """Preserve one sanitized outcome; this never clears a fence or retries work."""
 value={'schema_version':SCHEMA+'-host-failure-v1','native_action_id':intent['native_action_id'],'device':physical_device(intent['device']),
  'intent_sha256':file_sha(probe/'inputs/intent.json'),'stage':state.get('stage','preparation'),
  'error_class':type(error).__name__,'error_code':str(error)if re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',str(error))else'PROBE_HOST_FAILURE',
  'start_sent':bool(state.get('start_sent')),'peer_eviction_sent':bool(state.get('peer_evicted')),
  'prior_drain_confirmed':bool(state.get('prior_drained')),'cuda_drain_confirmed':bool(state.get('drained')),
  'prior_profile_restored':bool(state.get('restored')),'container_id':state.get('container_id'),
  'status_only':True,'qualification_only':True}
 write(probe/'host-failure.json',value)

def run(args):
 from infra.gpu import ltx_probe_inputs
 probe=private_dir(args.output);require(not any(probe.iterdir()),'PROBE_ORIGINAL_INTENT_EXISTS_STATUS_ONLY')
 validate_probe_options(args)
 state={'start_sent':False,'drained':False,'device':physical_device(getattr(args,'device',4))}
 with ltx_probe_inputs.prepare(args.dataset_root,args.import_id,
   expected_manifest_digest=getattr(args,'expected_manifest_digest',None),snapshot_parent=probe,
   operation_state=state,cleanup_receipt=probe/'dataset-input-cleanup.json')as selected:
  return _run_selected(args,probe,state,selected)

def _run_selected(args,probe,state,selected):
 from ml.ltx_lab import campaign,spec
 device=physical_device(getattr(args,'device',4))
 image=load(args.image_record);require(image.get('sources')==source_files()and image.get('executor_digest')==checksum(source_files())and image.get('cpu_import_ready')is True,'PROBE_IMAGE_SOURCE_CHANGED')
 spec.verify_base(args.weights)
 gpu_uuid=verify_physical_uuid(device,args.gpu_uuid)
 ffmpeg=Path(args.ffmpeg)
 require(ffmpeg.is_absolute()and ffmpeg.is_file()and not any(p.is_symlink()for p in [ffmpeg,*ffmpeg.parents])and not ffmpeg.stat().st_mode&0o022,'PROBE_FFMPEG_SCOPE')
 dataset=selected['manifest'];records=selected['selected_records']
 config=campaign.freeze_run(args.trial,records,dataset['manifest_digest'],steps=args.steps,validation_ids=[r['sample_id']for r in records if r['split']=='validation'],max_wall_seconds=args.max_wall_seconds,max_output_bytes=8*1024**3,deterministic=args.deterministic,training_seed=getattr(args,'training_seed',None),physical_device=device)
 require(physical_device(config['physical_device'])==device,'PROBE_CONFIG_DEVICE_CHANGED')
 resume=resume_identity(args.resume_from,config,records)if args.resume_from is not None else None
 gpu=_deployment(args.deployment_root)
 inputs=private_dir(probe/'inputs');output=private_dir(probe/'output')
 action='kprobe_'+secrets.token_hex(16)
 intent={'schema_version':SCHEMA+'-intent-v1','native_action_id':action,'dataset_digest':dataset['manifest_digest'],'config_digest':config['config_digest'],'image_digest':image['image_digest'],'executor_digest':image['executor_digest'],'engine_digest':image['engine_digest'],'base_revision':spec.base.UPSTREAM_REVISION,'device':device,'gpu_uuid':gpu_uuid,'max_wall_seconds':args.max_wall_seconds,'qualification_only':True,'timeline_policy':'raw-frame-index-at-metadata-24Hz; MP4-playback10Hz recorded separately','source_manifest_digest':checksum(image['sources']),'ffmpeg_sha256':file_sha(ffmpeg),'ffmpeg_size_bytes':ffmpeg.stat().st_size,'recipe_digest':config['recipe_digest'],'matrix_digest':config['matrix_digest'],'trial_id':args.trial,'steps':args.steps}
 intent['resume_checkpoint']=resume
 intent['resume_source_path']=str(Path(args.resume_from).resolve())if resume is not None else None
 intent['deterministic_policy']=config.get('deterministic_policy')
 intent['training_seed']=config['recipe']['training_seed']
 intent['stop_after_checkpoint']=getattr(args,'stop_after_checkpoint',False)
 intent['stop_after_checkpoint_step']=max(1,args.steps//2)if intent['stop_after_checkpoint']else None
 intent['dataset_input_scope_digest']=checksum(selected['input_scope'])
 write(inputs/'dataset-input-scope.json',selected['input_scope'])
 write(inputs/'config.json',config);write(inputs/'records.json',records);write(inputs/'intent.json',intent)
 docker=gpu.Docker();prior=None;original=None;deployed=None;container_id=None
 state.update(native_action_id=action,device=device,start_sent=False,peer_evicted=False,drained=False,restored=False,stage='preflight')
 try:
  with gpu.exclusive():
   deployed=gpu.applied(docker);require(not gpu.foreign_allocations(docker,device,{r['id']for r in deployed['cells'].values()}),'PROBE_FOREIGN_GPU_ALLOCATION')
   gpu.assert_activation_faults_clear(device)
   with maintained(gpu,state):
    identity=prepare_peer(gpu,docker,probe,deployed,intent,state);prior=identity['prior_profile'];name=identity['container_name']
    env={'CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':str(device),'TULSHE_NATIVE_GPU_UUID':gpu_uuid,'TULSHE_NATIVE_GPU_LOCK':f'/shared/gpu{device}.lock','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','HF_HUB_DISABLE_IMPLICIT_TOKEN':'1','PYTHONDONTWRITEBYTECODE':'1','TMPDIR':'/jit','TRITON_CACHE_DIR':'/jit/triton','TORCHINDUCTOR_CACHE_DIR':'/jit/inductor','HF_HOME':'/scratch/hf','XDG_CACHE_HOME':'/scratch/cache','OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'4','CUBLAS_WORKSPACE_CONFIG':':4096:8'}
    mounts=[(Path(args.weights),'/models',True),(selected['snapshot_root'],'/dataset',True),(inputs,'/probe',True),(output,'/output',False),(gpu.STATE/'devices'/str(device),'/shared',False),(Path(args.ffmpeg),'/usr/local/bin/ffmpeg',True)]
    if resume is not None:mounts.append((Path(intent['resume_source_path']),'/resume',True))
    body={'Image':image['image_digest'],'User':f'{os.getuid()}:{os.getgid()}','Entrypoint':['/opt/ltx/bin/python'],'Cmd':['-B','-m','infra.gpu.ltx_campaign_probe','container-parent'],'WorkingDir':'/opt/tulshe','Env':[k+'='+v for k,v in env.items()],'Labels':{LABEL:action},'HostConfig':{'NetworkMode':'none','ReadonlyRootfs':True,'CapDrop':['ALL'],'SecurityOpt':['no-new-privileges'],'Memory':96*1024**3,'MemorySwap':96*1024**3,'DeviceRequests':[{'Driver':'nvidia','DeviceIDs':[str(device)],'Capabilities':[['gpu']]}],'Tmpfs':{'/scratch':f'rw,noexec,nosuid,nodev,size=8g,mode=0700,uid={os.getuid()},gid={os.getgid()}','/jit':f'rw,exec,nosuid,nodev,size=1g,mode=0700,uid={os.getuid()},gid={os.getgid()}'},'Mounts':[{'Type':'bind','Source':str(source.resolve()),'Target':target,'ReadOnly':ro,'BindOptions':{'Propagation':'rprivate'}}for source,target,ro in mounts]}}
    inspected=docker.call('GET','/images/'+image['image_digest']+'/json');require(inspected['Config']['Labels'].get(LABEL)==image['recipe_digest'],'PROBE_IMAGE_CHANGED')
    state['stage']='container_create_sent';container_id=docker.create(name,body);state['container_id']=container_id;write(probe/'container.json',{'id':container_id,'body_digest':checksum(body),'native_action_id':action,'device':device})
    assert_container_device(docker.inspect(container_id),intent,gpu.STATE)
    state['start_sent']=True;state['stage']='container_start_sent';docker.start(container_id)
    started=time.monotonic();last=None
    while True:
     row=docker.inspect(container_id)
     if not row['State']['Running']:break
     if time.monotonic()-started>args.max_wall_seconds+90:(output/'cancel').touch(mode=0o600,exist_ok=True)
     progress_file=output/'progress.jsonl'
     if progress_file.is_file():
      lines=progress_file.read_bytes().splitlines();progress=json.loads(lines[-1])if lines else None
      if progress and progress!=last:print(json.dumps(progress),flush=True);last=progress
     if time.monotonic()-started>args.max_wall_seconds+180:
      docker.stop(container_id);raise ValueError('PROBE_TIMEOUT_CUDA_DRAIN_UNCONFIRMED')
     time.sleep(1)
    native=load(output/'container-receipt.json');require(native.get('device')==device and type(native.get('device'))is int and native.get('gpu_uuid')==gpu_uuid and native.get('intent_sha256')==file_sha(inputs/'intent.json')and native.get('child_reaped')is True and native.get('forced_termination')is False and native.get('cuda_synchronized_before_exit')is True and native.get('mutex_held_through_cuda_drain')is True,'PROBE_CUDA_DRAIN_UNCONFIRMED')
    gpu.drained(device);state['drained']=True;state['stage']='prior_profile_restoration'
    if prior:
     require(deployed['cells'][prior]==identity['prior_record'],'PROBE_PRIOR_PROFILE_CHANGED');gpu.activate_owned(docker,prior,deployed)
    state['restored']=True
    if native.get('state')!='completed':
     child_receipt=load(output/'child-receipt.json');interruption=None
     if child_receipt.get('error_code')=='PROBE_EXPECTED_CHECKPOINT_INTERRUPTION':
      interruption=validate_interruption(output,intent,config,records,child_receipt,inputs/'intent.json')
     write(probe/'failed.json',{'native_action_id':action,'drain_confirmed':True,'prior_profile_restored':True,
      'child':child_receipt,'expected_checkpoint_interruption':interruption is not None})
     raise ValueError('PROBE_EXPECTED_CHECKPOINT_INTERRUPTION'if interruption is not None else'PROBE_ENGINE_FAILED')
    result=load(output/'training/result.json');training=result['training']
    require(result['config_digest']==config['config_digest']and result['dataset_digest']==dataset['manifest_digest']and type(result['physical_device'])is int and result['physical_device']==device and result['physical_uuid']==gpu_uuid,'PROBE_RESULT_CHANGED')
    require(result.get('deterministic_policy')==config.get('deterministic_policy'),'PROBE_DETERMINISM_CHANGED')
    import math
    require(training['updates']==training['optimizer_steps']==args.steps and len(training['grad_norms'])==args.steps and all(type(x)in{int,float}and math.isfinite(x)and x>0 for x in training['grad_norms'])and math.isfinite(training['adapter_delta_l2'])and training['adapter_delta_l2']>0,'PROBE_UPDATES_INVALID')
    require(type(training.get('new_updates'))is int and training['new_updates']==args.steps-(resume['step']if resume else 0),'PROBE_NEW_UPDATES_INVALID')
    receipt={'schema_version':SCHEMA+'-receipt-v1','status':'completed','intent_sha256':file_sha(inputs/'intent.json'),**{k:intent[k]for k in ['native_action_id','dataset_digest','config_digest','image_digest','executor_digest','engine_digest','base_revision','device','gpu_uuid','recipe_digest','matrix_digest','trial_id','steps']},'qualification':{k:training[k]for k in ['updates','trainable_parameters','adapter_delta_l2','grad_norms']}|{'adapter_sha256':result['adapter_sha256'],'all_finite':True},'measurements':{'elapsed_seconds':result['timing']['executor_wall_seconds'],'peak_vram_bytes':training['peak_vram_bytes']},'custody':{'mutex_held_through_cuda_drain':True,'drain_confirmed':True,'prior_profile_restored':True},'result_sha256':file_sha(output/'training/result.json'),'quality_qualified':False,'techniques_completed':False}
    receipt['qualification']['new_updates']=training['new_updates']
    receipt['resumed_from']=result.get('resumed_from')
    receipt['deterministic_policy']=result.get('deterministic_policy')
    require((resume is None and receipt['resumed_from']is None)or(resume is not None and receipt['resumed_from']=={'step':resume['step'],'manifest_sha256':resume['manifest_sha256']}),'PROBE_RESUME_RECEIPT_CHANGED')
    write(probe/'receipt.json',receipt);state['stage']='completed'
    return {'state':'completed','native_action_id':action,'updates':training['updates'],'new_updates':training['new_updates'],'receipt':str(probe/'receipt.json'),'intent':str(inputs/'intent.json'),'quality_qualified':False,'techniques_completed':False}
 except BaseException as error:
  try:host_failure(probe,intent,state,error)
  except(OSError,ValueError):pass
  raise
 finally:docker.client.close()

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['build','run','status','container-parent','cuda-child'])
 parser.add_argument('--output',type=Path);parser.add_argument('--image-record',type=Path);parser.add_argument('--dataset-root',type=Path);parser.add_argument('--import-id');parser.add_argument('--deployment-root',type=Path,default=ROOT)
 parser.add_argument('--weights',type=Path,default=Path('/raid/arup/.cache/tulshe-models/LTX-2.5-49b093a3'));parser.add_argument('--ffmpeg',type=Path,default=Path('/raid/arup/tulshe/.tools/ffmpeg-7.0.2-amd64-static/ffmpeg'))
 parser.add_argument('--trial',default='S00');parser.add_argument('--steps',type=int,default=2);parser.add_argument('--max-wall-seconds',type=int,default=1200)
 parser.add_argument('--gpu-uuid',default=GPU_UUID)
 parser.add_argument('--device',type=int,choices=[0,4],default=4,help='Physical A100 index; GPU0 requires every owned profile cold and an explicitly matching UUID.')
 parser.add_argument('--resume-from',type=Path)
 parser.add_argument('--expected-manifest-digest',help='SHA256 from a trusted registered import receipt or independent operator pin; required for run.')
 parser.add_argument('--deterministic',action='store_true')
 parser.add_argument('--training-seed',type=int,choices=[42,43,44])
 parser.add_argument('--stop-after-checkpoint',action='store_true',help='Cooperatively interrupt after the existing durable midpoint; incompatible with --resume-from.')
 args=parser.parse_args();os.umask(0o077)
 if args.action=='cuda-child':child();return 0
 if args.action=='container-parent':return container_parent()
 if args.action=='build':value=build(args.output)
 elif args.action=='run':value=run(args)
 else:
  require(args.output is not None,'PROBE_OUTPUT_REQUIRED');value={'receipt':load(args.output/'receipt.json')if(args.output/'receipt.json').is_file()else None,'original_intent_exists':(args.output/'inputs/intent.json').is_file(),'status_only':True}
 print(json.dumps(value,sort_keys=True));return 0

if __name__=='__main__':sys.exit(main())
