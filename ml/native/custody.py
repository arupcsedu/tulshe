"""Owned physical mutex, inherited descriptor, child identity and CUDA fence."""
import fcntl,json,os,re,secrets,signal,stat,time
from contextlib import contextmanager
from pathlib import Path
from .profiles import NativeError,require,profile

def configuration(profile_id,environ=None):
 env=os.environ if environ is None else environ;p=profile(profile_id);device=p['device']
 require(type(device)is int and device in{0,4},'GPU_DEVICE_SCOPE')
 path=env.get('TULSHE_NATIVE_GPU_LOCK');uuid=env.get('TULSHE_NATIVE_GPU_UUID','')
 require(path==f'/shared/gpu{device}.lock','GPU_LOCK_SCOPE')
 require(re.fullmatch(r'GPU-[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}',uuid)is not None,'GPU_UUID_REQUIRED')
 return {'device':device,'path':path,'uuid':uuid}
def fenced(path):
 marker=Path(str(path)+'.poison');return marker.exists()or marker.is_symlink()
@contextmanager
def owned_lock(path,drained,*,cancelled=lambda:False,timeout=3,metadata=None):
 path=Path(path);require(path.parent.is_dir()and not path.parent.is_symlink()and not fenced(path),'GPU_DEVICE_FENCED')
 fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600);marker=Path(str(path)+'.poison');owned=None
 try:
  require(stat.S_ISREG(os.fstat(fd).st_mode),'GPU_LOCK_SCOPE');started=time.monotonic()
  while True:
   if cancelled():raise InterruptedError('Cancelled before device custody')
   require(not fenced(path),'GPU_DEVICE_FENCED')
   try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
   except BlockingIOError:require(time.monotonic()-started<timeout,'GPU_QUEUE_TIMEOUT');time.sleep(.02)
  require(not fenced(path),'GPU_DEVICE_FENCED')
  owned=json.dumps({'version':1,'error_class':'ActiveNativeTrainingCustody','owner':secrets.token_hex(16),'created_at':time.time(),**(metadata or{})},sort_keys=True).encode()
  out=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
  with os.fdopen(out,'wb')as stream:stream.write(owned);stream.flush();os.fsync(stream.fileno())
  try:yield fd,owned
  finally:
   # Failure here deliberately preserves the persistent fence. The child holds
   # the same open-file description until it is reaped, even if parent dies.
   require(drained()is True,'CHILD_CUDA_DRAIN_UNCONFIRMED')
   require(not marker.is_symlink()and marker.read_bytes()==owned,'GPU_CUSTODY_CHANGED');marker.unlink()
 finally:os.close(fd)
def identity(process):
 require(process.poll()is None,'CHILD_NOT_RUNNING')
 ticks=Path(f'/proc/{process.pid}/stat').read_text().rsplit(')',1)[1].split()[19]
 require(os.getpgid(process.pid)==process.pid,'CHILD_SESSION_CHANGED');return {'pid':process.pid,'start_ticks':ticks}
def signal_owned(process,expected,number):
 if process.poll()is not None:return
 require(expected is not None and identity(process)==expected,'CHILD_IDENTITY_CHANGED');os.killpg(process.pid,number)
def inherited_descriptor(config,descriptor,marker):
 require(type(descriptor)is int and descriptor>=0,'GPU_LOCK_DESCRIPTOR');info=os.fstat(descriptor);path=Path(config['path'])
 require(not path.is_symlink()and stat.S_ISREG(info.st_mode)and(path.stat().st_dev,path.stat().st_ino)==(info.st_dev,info.st_ino),'GPU_LOCK_DESCRIPTOR')
 require(Path(str(path)+'.poison').read_bytes()==marker,'GPU_CUSTODY_CHANGED');return True
def verify_cuda(config):
 import torch
 require(torch.cuda.device_count()==1,'ONE_VISIBLE_GPU_REQUIRED');props=torch.cuda.get_device_properties(0)
 uuid=str(props.uuid);uuid=uuid if uuid.startswith('GPU-')else'GPU-'+uuid
 require(uuid.lower()==config['uuid'].lower()and'A100'in props.name and props.total_memory>=72*1024**3,'PHYSICAL_GPU_CHANGED')
 torch.cuda.set_per_process_memory_fraction(64*1024**3/props.total_memory,device=0);return torch
