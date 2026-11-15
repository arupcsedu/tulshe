"""Atomic operator-side native target merge; no generation or API restart."""
import argparse,fcntl,hashlib,json,os,secrets,tempfile
from datetime import datetime,timezone
from pathlib import Path
from .conditioned_registry import configuration,status,profile_for
from .validation import MediaError

TARGET='kandinsky6-master-audio'
def _load(path):
 path=Path(path)
 if path.is_symlink() or not path.is_file() or path.stat().st_size>131072:raise ValueError('A bounded regular private runtime file is required')
 value=json.loads(path.read_bytes())
 if not isinstance(value,dict) or value.get('schema_version')!='1.0.0' or not isinstance(value.get('targets'),dict):raise ValueError('Exact private runtime schema required')
 return value
def _live_configuration(path,target):
 config,_=configuration(target,runtime_file=path);health=status(target,runtime_file=path)
 if profile_for(target)['price_credits']<=0 or health.get('ready') is not True or config['resource_pool_id']!='gpu-image':raise MediaError('RUNTIME_UNAVAILABLE','A priced, healthy exact GPU1 native target is required before activation')
 return config

def merge_runtime(current,candidate):
 current=Path(current);candidate=Path(candidate)
 # The lock coordinates only private config writers; readers see old or new
 # whole JSON through replace. GPU/model execution uses a different lock.
 with (current.parent/'activation.lock').open('a+b') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  raw=current.read_bytes();existing=_load(current);addition=_load(candidate)
  if 'kandinsky6-image' not in existing['targets'] or set(addition['targets'])!={TARGET}:raise ValueError('Preserve the original image target and merge only the approved audio target')
  config=_live_configuration(candidate,TARGET)
  if existing['targets'].get(TARGET)==config:return {'changed':False,'target':TARGET,'image_target_preserved':True}
  merged={**existing,'targets':{**existing['targets'],TARGET:config}}
  encoded=(json.dumps(merged,indent=2,sort_keys=True,allow_nan=False)+'\n').encode()
  if current.read_bytes()!=raw:raise RuntimeError('Private runtime changed during validation; refuse a stale merge')
  folder=current.parent/'backups';folder.mkdir(exist_ok=True,mode=0o700)
  stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=folder/f'runtime.pre-audio.{stamp}.{secrets.token_hex(4)}.json'
  descriptor=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(descriptor,'wb') as output:output.write(raw);output.flush();os.fsync(output.fileno())
  directory=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
  try:os.fsync(directory)
  finally:os.close(directory)
  descriptor,temporary=tempfile.mkstemp(prefix='.runtime-',dir=current.parent)
  try:
   with os.fdopen(descriptor,'wb') as output:output.write(encoded);output.flush();os.fsync(output.fileno())
   os.replace(temporary,current)
   directory=os.open(current.parent,os.O_RDONLY|os.O_DIRECTORY)
   try:os.fsync(directory)
   finally:os.close(directory)
  finally:Path(temporary).unlink(missing_ok=True)
  assert json.loads(current.read_bytes())['targets']['kandinsky6-image']==existing['targets']['kandinsky6-image']
  return {'changed':True,'target':TARGET,'image_target_preserved':True,'backup':str(backup),'runtime_sha256':hashlib.sha256(encoded).hexdigest()}

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--current',required=True);p.add_argument('--candidate',required=True);args=p.parse_args();print(json.dumps(merge_runtime(args.current,args.candidate),indent=2))
