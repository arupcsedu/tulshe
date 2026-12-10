"""Explicit owned-campaign expiry; default dry-run, no services or dependencies.

Install this frozen source and control files OUTSIDE the campaign before use.
Only root's reviewed closed-resource/exclusive-writer handoff permits mutation.
"""
from __future__ import annotations
import argparse,ctypes,hashlib,json,os,secrets,stat,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path,PurePosixPath

VERSION='owned-campaign-expiry-v1'
MAX_ENTRIES=50000;MAX_BYTES=8*1024**3;MAX_FILE=1024**3;MAX_DEPTH=40
NOFOLLOW=os.O_NOFOLLOW;DIRECTORY=os.O_DIRECTORY
_WRITTEN={}
class Blocked(ValueError):
 def __init__(self,code):self.code=code;super().__init__(code)
def need(value,code):
 if not value:raise Blocked(code)
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def checksum(value):return isinstance(value,str) and len(value)==64 and all(c in '0123456789abcdef' for c in value)
def utc(value):
 try:
  parsed=datetime.fromisoformat(value.replace('Z','+00:00'));need(parsed.tzinfo is not None and parsed.utcoffset()==timedelta(0),'UTC_REQUIRED');return parsed
 except (ValueError,AttributeError,TypeError):raise Blocked('UTC_REQUIRED') from None
def instant():return datetime.now(timezone.utc)
def absolute(path):
 p=Path(path);need(p.is_absolute() and '..' not in p.parts,'ABSOLUTE_SCOPE_REQUIRED');return p
def relative(path):
 p=PurePosixPath(path);need(isinstance(path,str) and path and not p.is_absolute() and '..' not in p.parts and str(p)==path and '\\' not in path,'RELATIVE_SCOPE_REQUIRED');return p.parts
def dirfd(path):
 p=absolute(path);fd=os.open('/',os.O_RDONLY|DIRECTORY)
 try:
  for part in p.parts[1:]:
   child=os.open(part,os.O_RDONLY|DIRECTORY|NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
  return fd
 except BaseException:os.close(fd);raise
def metadata(info,kind):
 return {'kind':kind,'uid':info.st_uid,'dev':info.st_dev,'ino':info.st_ino,'mode':stat.S_IMODE(info.st_mode),'size':info.st_size,'mtime_ns':info.st_mtime_ns,'ctime_ns':info.st_ctime_ns}
def same(before,after,*,moved=False):
 keys=('kind','uid','dev','ino','mode') if before['kind']=='directory' else ('kind','uid','dev','ino','mode','size','mtime_ns','sha256')
 if not moved:keys+=('ctime_ns',)
 return all(before.get(k)==after.get(k) for k in keys)
def file_at(fd,name,*,private=False):
 handle=os.open(name,os.O_RDONLY|NOFOLLOW,dir_fd=fd)
 try:
  before=os.fstat(handle);need(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid() and before.st_nlink==1,'FILE_CUSTODY')
  need(not private or not stat.S_IMODE(before.st_mode)&0o077,'PRIVATE_FILE_REQUIRED');need(0<=before.st_size<=MAX_FILE,'FILE_BOUND')
  h=hashlib.sha256();data=bytearray()
  while True:
   block=os.read(handle,1024*1024)
   if not block:break
   h.update(block)
   if private:data.extend(block);need(len(data)<=16*1024**2,'CONTROL_BOUND')
  after=os.fstat(handle);need((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'FILE_CHANGED')
  item=metadata(after,'file');item['sha256']=h.hexdigest();return item,bytes(data) if private else None
 finally:os.close(handle)
def read_file(path,*,private=False):
 p=absolute(path);fd=dirfd(p.parent)
 try:return file_at(fd,p.name,private=private)
 finally:os.close(fd)
def read_json(path):
 item,raw=read_file(path,private=True)
 def pairs(rows):
  result={}
  for key,value in rows:need(key not in result,'DUPLICATE_JSON_KEY');result[key]=value
  return result
 try:return item,json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(Blocked('NONFINITE_JSON')))
 except (ValueError,UnicodeError):raise Blocked('JSON_INVALID') from None
def new_json(path,value):
 p=absolute(path);parent=dirfd(p.parent)
 try:
  info=os.fstat(parent);need(info.st_uid==os.getuid() and not stat.S_IMODE(info.st_mode)&0o077,'PRIVATE_PARENT_REQUIRED')
  raw=packed(value)+b'\n';need(len(raw)<=16*1024**2,'CONTROL_BOUND')
  fd=os.open(p.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|NOFOLLOW,0o600,dir_fd=parent)
  with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
  os.fsync(parent);_WRITTEN[str(p)]=file_at(parent,p.name,private=True)[0]
 finally:os.close(parent)
def update_json(path,value):
 p=absolute(path);parent=dirfd(p.parent)
 try:
  base=os.fstat(parent);need(base.st_uid==os.getuid() and not stat.S_IMODE(base.st_mode)&0o077,'PRIVATE_PARENT_REQUIRED');expected=_WRITTEN.get(str(p));need(expected is not None,'JOURNAL_NOT_OWNED')
  need(same(expected,file_at(parent,p.name,private=True)[0]),'JOURNAL_CHANGED');raw=packed(value)+b'\n';need(len(raw)<=16*1024**2,'CONTROL_BOUND');temp='.'+p.name+'.'+secrets.token_hex(12)
  handle=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|NOFOLLOW,0o600,dir_fd=parent)
  with os.fdopen(handle,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
  check=dirfd(p.parent)
  try:need((os.fstat(check).st_dev,os.fstat(check).st_ino)==(base.st_dev,base.st_ino),'CONTROL_PARENT_CHANGED')
  finally:os.close(check)
  need(same(expected,file_at(parent,p.name,private=True)[0]),'JOURNAL_CHANGED');os.replace(temp,p.name,src_dir_fd=parent,dst_dir_fd=parent);os.fsync(parent);_WRITTEN[str(p)]=file_at(parent,p.name,private=True)[0]
 finally:os.close(parent)
def scan(root):
 result={};total=0;fd=dirfd(root);base=os.fstat(fd)
 need(base.st_uid==os.getuid(),'ROOT_CUSTODY')
 def walk(current,prefix,depth):
  nonlocal total
  need(depth<=MAX_DEPTH,'DEPTH_BOUND')
  for entry in sorted(os.scandir(current),key=lambda v:v.name):
   rel=prefix+'/'+entry.name if prefix else entry.name;relative(rel);need(len(result)<MAX_ENTRIES,'ENTRY_BOUND')
   info=entry.stat(follow_symlinks=False);need(info.st_uid==os.getuid() and info.st_dev==base.st_dev,'ENTRY_CUSTODY')
   if stat.S_ISDIR(info.st_mode):
    result[rel]=metadata(info,'directory');child=os.open(entry.name,os.O_RDONLY|DIRECTORY|NOFOLLOW,dir_fd=current)
    try:need(os.fstat(child).st_ino==info.st_ino,'DIRECTORY_CHANGED');walk(child,rel,depth+1)
    finally:os.close(child)
   elif stat.S_ISREG(info.st_mode):result[rel]=file_at(current,entry.name)[0];total+=result[rel]['size']
   elif stat.S_ISLNK(info.st_mode):
    need(info.st_nlink==1,'LINK_CUSTODY');target=os.fsencode(os.readlink(entry.name,dir_fd=current));result[rel]=metadata(info,'symlink');result[rel]['sha256']=hashlib.sha256(target).hexdigest();total+=len(target)
   else:raise Blocked('UNSUPPORTED_RESOURCE_STILL_PRESENT')
   need(total<=MAX_BYTES,'TOTAL_BYTE_BOUND')
 try:walk(fd,'',0);return metadata(base,'directory'),result,total
 finally:os.close(fd)
def nested_mounts(root,mountinfo=Path('/proc/self/mountinfo')):
 # A systemd ReadWritePaths bind of the pinned root itself is permissible;
 # any nested mount can expose a foreign tree and must be closed first.
 text=mountinfo.read_text();prefix=str(root).rstrip('/')+'/'
 for line in text.splitlines():
  fields=line.split();need(len(fields)>=6,'MOUNT_OBSERVATION_FAILED')
  mount=fields[4]
  for encoded,plain in [('\\040',' '),('\\011','\t'),('\\012','\n'),('\\134','\\')]:mount=mount.replace(encoded,plain)
  need(not mount.startswith(prefix),'NESTED_MOUNT_PRESENT')
def capture_deadline(value):
 need(isinstance(value,dict) and isinstance(value.get('pages'),list) and isinstance(value.get('reference_sources'),list) and 1<=len(value['pages'])<=100 and 1<=len(value['reference_sources'])<=100,'CAPTURE_SCHEMA')
 dates=[utc(value['earliest_expires_at'])]
 for row in value['pages']:
  if row.get('status')=='captured':need('expires_at' in row,'CAPTURE_EXPIRY_REQUIRED');dates.append(utc(row['expires_at']))
  else:need(row.get('status')=='failed' and not any(key in row for key in ('expires_at','passage_sha256','capture_receipt_sha256')),'FAILED_CAPTURE_RETAINS_UNBOUND_DATA')
 for row in value['reference_sources']:
  dates.extend([utc(row['expires_at']),utc(row['capture_receipt']['expires_at'])]);days=row['retention_days'];need(type(days)is int and 1<=days<=7,'RETENTION_POLICY')
  dates.append(utc(row['retrieved_at'])+timedelta(days=days))
 if value.get('profile_approval_expires_at'):dates.append(utc(value['profile_approval_expires_at']))
 return min(dates)
def process_identity(pid,proc):
 path=proc/str(pid)
 try:
  raw=(path/'stat').read_text();tail=raw[raw.rfind(')')+2:].split();return path.stat().st_uid,int(tail[19])
 except FileNotFoundError:return None
 except (ValueError,IndexError,PermissionError):raise Blocked('PROCESS_OBSERVATION_UNAVAILABLE') from None
def references(raw,root):
 needles=(str(root),root.name+'/', '.data/'+root.name)
 if any(os.fsencode(v) in raw for v in needles):return True
 # Runtime JSON may encode separators or letters with escapes. Inspect decoded
 # scalar values as well; do not print or retain the configuration contents.
 try:value=json.loads(raw)
 except RecursionError:raise Blocked('GUARD_STRUCTURE_BOUND') from None
 except (ValueError,UnicodeError):return False
 stack=[value];visited=0
 while stack:
  item=stack.pop();visited+=1;need(visited<=100000,'GUARD_STRUCTURE_BOUND')
  if isinstance(item,str) and (item==root.name or any(v in item for v in needles)):return True
  if isinstance(item,dict):stack.extend(item.keys());stack.extend(item.values())
  elif isinstance(item,list):stack.extend(item)
 return False
def processes_clear(root,handoff,proc=Path('/proc')):
 for item in handoff['known_processes']:
  need(set(item)=={'pid','uid','start_ticks'} and all(type(v)is int and v>=0 for v in item.values()),'PROCESS_PIN_INVALID')
  observed=process_identity(item['pid'],proc);need(observed!=(item['uid'],item['start_ticks']),'OWNED_RESOURCE_STILL_RUNNING')
 # Inspect only this account's processes. Other users are never controlled.
 # No command, environment, descriptor path, PID or content is emitted.
 for path in proc.iterdir():
  if not path.name.isdigit() or int(path.name)==os.getpid():continue
  try:
   try:owner=path.stat().st_uid
   except FileNotFoundError:continue
   if owner!=os.getuid():continue
   before=process_identity(int(path.name),proc)
   if before is None:continue
   if before[0]!=os.getuid():continue
   for name in ('cmdline','environ','mountinfo'):
    try:
     with (path/name).open('rb') as stream:raw=stream.read(1024*1024+1)
    except FileNotFoundError:continue
    need(len(raw)<=1024*1024,'PROCESS_OBSERVATION_BOUND');need(not references(raw,root),'CAMPAIGN_IN_USE')
   for name in ('cwd','root'):
    try:need(not references(os.fsencode(os.readlink(path/name)),root),'CAMPAIGN_IN_USE')
    except FileNotFoundError:pass
   try:handles=list((path/'fd').iterdir())
   except FileNotFoundError:handles=[]
   for handle in handles:
    try:need(not references(os.fsencode(os.readlink(handle)),root),'CAMPAIGN_IN_USE')
    except FileNotFoundError:pass
   after=process_identity(int(path.name),proc);need(after is None or after==before,'PROCESS_CHANGED_DURING_INSPECTION')
  except PermissionError:raise Blocked('PROCESS_OBSERVATION_UNAVAILABLE') from None
def handoff_check(root,value):
 expected={'schema_version','campaign_root_sha256','closed_at','known_owned_resources_closed','all_agents_finished','exclusive_writer_handoff','main_runtime_points_into_campaign','models_and_runtime_configs_outside_campaign','sanitized_evidence_and_code_preserved','known_processes'}
 need(isinstance(value,dict) and set(value)==expected and value['schema_version']==VERSION and value['campaign_root_sha256']==hashlib.sha256(os.fsencode(root)).hexdigest(),'HANDOFF_SCOPE')
 need(value['main_runtime_points_into_campaign'] is False and all(value[k] is True for k in ('known_owned_resources_closed','all_agents_finished','exclusive_writer_handoff','models_and_runtime_configs_outside_campaign','sanitized_evidence_and_code_preserved')),'HANDOFF_INCOMPLETE')
 need(utc(value['closed_at'])<=instant() and isinstance(value['known_processes'],list) and len(value['known_processes'])<=256,'HANDOFF_INVALID')
def guards_clear(root,guards):
 need(1<=len(guards)<=64,'RUNTIME_GUARDS_REQUIRED');rows=[]
 for guard in guards:
  path=absolute(guard['path']);need(not path.is_relative_to(root),'GUARD_INSIDE_CAMPAIGN')
  item,raw=read_file(path,private=True);need(not references(raw,root),'RUNTIME_CONFIG_POINTS_INTO_CAMPAIGN');need(same(guard['metadata'],item),'RUNTIME_GUARD_CHANGED');rows.append(item['sha256'])
 return digest(rows)
def self_hash():return read_file(Path(__file__).absolute())[0]['sha256']
def freeze(root,manifest,capture,handoff,runtime_guards,preserved,expected_helper_sha256,*,buffer_seconds=3600,proc=Path('/proc'),mountinfo=Path('/proc/self/mountinfo')):
 root=absolute(root);manifest=absolute(manifest);need(not manifest.is_relative_to(root) and not Path(__file__).absolute().is_relative_to(root),'CONTROL_MUST_BE_OUTSIDE_CAMPAIGN')
 need(checksum(expected_helper_sha256),'HASH_PIN_REQUIRED');need(self_hash()==expected_helper_sha256,'HELPER_SOURCE_CHANGED');need(type(buffer_seconds)is int and 300<=buffer_seconds<=86400,'BUFFER_BOUND')
 handoff=absolute(handoff);need(not handoff.is_relative_to(root),'HANDOFF_INSIDE_CAMPAIGN');handmeta,closed=read_json(handoff);handoff_check(root,closed)
 guard_records=[{'path':str(absolute(path)),'metadata':read_file(path,private=True)[0]} for path in runtime_guards]
 nested_mounts(root,mountinfo);processes_clear(root,closed,proc);guard_sha=guards_clear(root,guard_records)
 need(1<=len(preserved)<=128,'PRESERVED_EVIDENCE_REQUIRED');copies=[]
 for name in preserved:
  path=absolute(name);need(not path.is_relative_to(root),'PRESERVED_ARTIFACT_INSIDE_CAMPAIGN');item,_=read_file(path);copies.append({'path':str(path),'sha256':item['sha256']})
 basemeta,entries,total=scan(root);relative(capture);capmeta,value=read_json(root/capture);need(entries.get(capture,{}).get('sha256')==capmeta['sha256'],'CAPTURE_CHANGED')
 expires=capture_deadline(value);due=(expires-timedelta(seconds=buffer_seconds)).replace(microsecond=0)
 frozen={'schema_version':VERSION,'root':str(root),'root_metadata':basemeta,'entries':entries,'total_bytes':total,'helper_sha256':expected_helper_sha256,'capture':{'path':capture,'sha256':capmeta['sha256']},'expires_at':expires.isoformat(),'due_at':due.isoformat(),'handoff':{'path':str(handoff),'sha256':handmeta['sha256']},'runtime_guards':guard_records,'preserved':copies,'limits':{'entries':MAX_ENTRIES,'bytes':MAX_BYTES,'file_bytes':MAX_FILE}}
 new_json(manifest,frozen);return {'status':'frozen','manifest_sha256':read_file(manifest,private=True)[0]['sha256'],'helper_sha256':expected_helper_sha256,'expires_at':frozen['expires_at'],'due_at':frozen['due_at'],'entries':len(entries),'bytes':total,'runtime_guard_observation_sha256':guard_sha}
def open_parent(rootfd,rel,entries):
 parts=relative(rel);fd=os.dup(rootfd)
 try:
  for n,part in enumerate(parts[:-1],1):
   child=os.open(part,os.O_RDONLY|DIRECTORY|NOFOLLOW,dir_fd=fd);expected=entries['/'.join(parts[:n])];need(same(expected,metadata(os.fstat(child),'directory'),moved=True),'DIRECTORY_CHANGED');os.close(fd);fd=child
  return fd,parts[-1]
 except BaseException:os.close(fd);raise
def item_at(fd,name,expected):
 info=os.stat(name,dir_fd=fd,follow_symlinks=False)
 if expected['kind']=='file':return file_at(fd,name)[0]
 need(stat.S_ISLNK(info.st_mode) and info.st_nlink==1,'ENTRY_CHANGED');result=metadata(info,'symlink');result['sha256']=hashlib.sha256(os.fsencode(os.readlink(name,dir_fd=fd))).hexdigest();return result
def rename_noreplace(source,name,target,slot):
 # Linux renameat2 is accessed through the standard-library ctypes module.
 # Never fall back to replacing an unrecognized destination.
 library=ctypes.CDLL(None,use_errno=True);function=getattr(library,'renameat2',None);need(function is not None,'ATOMIC_RENAME_UNAVAILABLE')
 function.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];function.restype=ctypes.c_int
 if function(source,os.fsencode(name),target,os.fsencode(slot),1)!=0:raise OSError(ctypes.get_errno(),'ATOMIC_RENAME_FAILED')
def root_current(root,expected):
 fd=dirfd(root)
 try:need(same(expected,metadata(os.fstat(fd),'directory'),moved=True),'ROOT_CHANGED')
 finally:os.close(fd)
def staged_set(root,frozen,qname,state):
 _,actual,_=scan(root);directories={key for key,value in frozen['entries'].items() if value['kind']=='directory'}
 need(set(actual)==directories|{qname}|{qname+'/'+v['slot'] for v in state['moved']},'UNRECOGNIZED_ENTRY_AFTER_STAGING')
 for rel in directories:need(same(frozen['entries'][rel],actual[rel],moved=True),'DIRECTORY_CHANGED')
 need(same(state['quarantine_metadata'],actual[qname],moved=True),'QUARANTINE_CHANGED')
def inspect(manifest,manifest_sha256,expected_helper_sha256,*,proc=Path('/proc'),mountinfo=Path('/proc/self/mountinfo')):
 need(self_hash()==expected_helper_sha256,'HELPER_SOURCE_CHANGED');meta,frozen=read_json(manifest);need(meta['sha256']==manifest_sha256 and frozen['helper_sha256']==expected_helper_sha256,'MANIFEST_BINDING_CHANGED');need(frozen['schema_version']==VERSION,'MANIFEST_SCHEMA')
 root=absolute(frozen['root']);need(not absolute(manifest).is_relative_to(root) and not Path(__file__).absolute().is_relative_to(root),'CONTROL_MUST_BE_OUTSIDE_CAMPAIGN')
 handmeta,handoff=read_json(frozen['handoff']['path']);need(handmeta['sha256']==frozen['handoff']['sha256'],'HANDOFF_CHANGED');handoff_check(root,handoff)
 processes_clear(root,handoff,proc);guard_sha=guards_clear(root,frozen['runtime_guards'])
 for item in frozen['preserved']:need(read_file(item['path'])[0]['sha256']==item['sha256'],'PRESERVED_ARTIFACT_CHANGED')
 if not os.path.lexists(root):return frozen,{'status':'already_absent','deleted_entries':0,'runtime_guard_observation_sha256':guard_sha}
 nested_mounts(root,mountinfo);base,entries,total=scan(root);need(same(frozen['root_metadata'],base),'ROOT_CHANGED');need(entries==frozen['entries'] and total==frozen['total_bytes'],'INVENTORY_CHANGED')
 return frozen,{'status':'ready','entries':len(entries),'bytes':total,'runtime_guard_observation_sha256':guard_sha}
def sweep(manifest,manifest_sha256,expected_helper_sha256,control,*,execute=False,now=None,proc=Path('/proc'),mountinfo=Path('/proc/self/mountinfo'),hook=lambda *_:None):
 """Interrupted mutations are fenced by their original journal, never replayed."""
 control=absolute(control);frozen=None;journal=None;changed=False;deleted=0;removed_dirs=0
 try:
  need(checksum(manifest_sha256) and checksum(expected_helper_sha256),'HASH_PIN_REQUIRED')
  # Observe an existing mutation journal before comparing a now-partial tree.
  # It is a persistent fence, never a reason to silently start another sweep.
  need(self_hash()==expected_helper_sha256,'HELPER_SOURCE_CHANGED');prior_meta,prior_manifest=read_json(manifest)
  need(prior_meta['sha256']==manifest_sha256 and prior_manifest['helper_sha256']==expected_helper_sha256,'MANIFEST_BINDING_CHANGED')
  prior_root=absolute(prior_manifest['root']);need(not control.is_relative_to(prior_root),'CONTROL_MUST_BE_OUTSIDE_CAMPAIGN');prior_path=control/(manifest_sha256+'.journal.json')
  if os.path.lexists(prior_path):
   _,prior=read_json(prior_path);need(prior['manifest_sha256']==manifest_sha256 and prior['helper_sha256']==expected_helper_sha256,'JOURNAL_BINDING_CHANGED')
   if prior['phase']=='deleted' and not os.path.lexists(prior_root):return {'status':'already_absent','deleted_entries':0,'prior_deleted_entries':prior['deleted_entries'],'manifest_sha256':manifest_sha256,'helper_sha256':expected_helper_sha256}
   return {'status':'partially_deleted' if prior['deleted_entries'] else 'mutation_blocked','reason':'PRIOR_ATTEMPT_REQUIRES_RECONCILIATION','deleted_entries':prior['deleted_entries'],'mutation_started':True,'outcome_uncertain':True,'manifest_sha256':manifest_sha256,'helper_sha256':expected_helper_sha256}
  frozen,report=inspect(manifest,manifest_sha256,expected_helper_sha256,proc=proc,mountinfo=mountinfo);root=absolute(frozen['root']);need(not control.is_relative_to(root),'CONTROL_MUST_BE_OUTSIDE_CAMPAIGN');now=now or instant();due=utc(frozen['due_at']);report.update(due=now>=due,expires_at=frozen['expires_at'],due_at=frozen['due_at'],manifest_sha256=manifest_sha256,helper_sha256=expected_helper_sha256)
  if report['status']=='already_absent':return report
  if not execute:report['status']='dry_run';return report
  if now<due:report['status']='not_due';return report
  journal=control/(manifest_sha256+'.journal.json');need(not os.path.lexists(journal),'PRIOR_ATTEMPT_REQUIRES_RECONCILIATION')
  qname='.expiry-'+secrets.token_hex(20);state={'schema_version':VERSION,'manifest_sha256':manifest_sha256,'helper_sha256':expected_helper_sha256,'quarantine':qname,'phase':'creating_quarantine','deleted_entries':0,'removed_directories':0,'moved':[]}
  new_json(journal,state);rootfd=dirfd(root);qfd=None
  try:
   need(same(frozen['root_metadata'],metadata(os.fstat(rootfd),'directory')),'ROOT_CHANGED');os.mkdir(qname,mode=0o700,dir_fd=rootfd);changed=True;os.fsync(rootfd);qfd=os.open(qname,os.O_RDONLY|DIRECTORY|NOFOLLOW,dir_fd=rootfd);state['quarantine_metadata']=metadata(os.fstat(qfd),'directory');state['phase']='staging';update_json(journal,state)
   for rel,expected in sorted(frozen['entries'].items()):
    if expected['kind']=='directory':continue
    parent,name=open_parent(rootfd,rel,frozen['entries']);slot=secrets.token_hex(20)
    try:
     need(same(expected,item_at(parent,name,expected)),'ENTRY_CHANGED');state['pending_move']={'path':rel,'slot':slot};update_json(journal,state);hook('before_rename',root/rel)
     # A replacement captured by rename is rechecked before deletion. Never
     # overwrite a new original-path object when restoring a changed capture.
     root_current(root,frozen['root_metadata']);check,_=open_parent(rootfd,rel,frozen['entries'])
     try:need(os.fstat(check).st_ino==os.fstat(parent).st_ino,'DIRECTORY_CHANGED')
     finally:os.close(check)
     rename_noreplace(parent,name,qfd,slot);os.fsync(parent);os.fsync(qfd)
     try:need(same(expected,item_at(qfd,slot,expected),moved=True),'ENTRY_CHANGED_DURING_QUARANTINE')
     except (Blocked,OSError):
      try:rename_noreplace(qfd,slot,parent,name);os.fsync(parent);os.fsync(qfd)
      except OSError:pass
      raise Blocked('ENTRY_CHANGED_DURING_QUARANTINE') from None
     state['moved'].append({'path':rel,'slot':slot});state.pop('pending_move');update_json(journal,state)
    finally:os.close(parent)
   staged_set(root,frozen,qname,state);state['phase']='deleting';update_json(journal,state);processes_clear(root,handoff=read_json(frozen['handoff']['path'])[1],proc=proc);guards_clear(root,frozen['runtime_guards'])
   for item in state['moved']:
    expected=frozen['entries'][item['path']];need(same(expected,item_at(qfd,item['slot'],expected),moved=True),'QUARANTINE_CHANGED');hook('before_unlink',root/qname/item['slot']);need(same(expected,item_at(qfd,item['slot'],expected),moved=True),'QUARANTINE_CHANGED')
    root_current(root,frozen['root_metadata']);check=os.open(qname,os.O_RDONLY|DIRECTORY|NOFOLLOW,dir_fd=rootfd)
    try:need(os.fstat(check).st_ino==os.fstat(qfd).st_ino,'QUARANTINE_CHANGED')
    finally:os.close(check)
    state['pending_unlink_slot']=item['slot'];update_json(journal,state);os.unlink(item['slot'],dir_fd=qfd);deleted+=1;state['deleted_entries']=deleted;os.fsync(qfd);state.pop('pending_unlink_slot');update_json(journal,state)
   for rel,expected in sorted(frozen['entries'].items(),key=lambda item:item[0].count('/'),reverse=True):
    if expected['kind']!='directory':continue
    parent,name=open_parent(rootfd,rel,frozen['entries'])
    try:need(same(expected,metadata(os.stat(name,dir_fd=parent,follow_symlinks=False),'directory'),moved=True),'DIRECTORY_CHANGED');os.rmdir(name,dir_fd=parent);removed_dirs+=1;os.fsync(parent)
    finally:os.close(parent)
   need(same(state['quarantine_metadata'],metadata(os.fstat(qfd),'directory'),moved=True),'QUARANTINE_CHANGED');os.close(qfd);qfd=None;os.rmdir(qname,dir_fd=rootfd);os.fsync(rootfd)
  finally:
   if qfd is not None:os.close(qfd)
   os.close(rootfd)
  parent=dirfd(root.parent)
  try:need(same(frozen['root_metadata'],metadata(os.stat(root.name,dir_fd=parent,follow_symlinks=False),'directory'),moved=True),'ROOT_CHANGED');os.rmdir(root.name,dir_fd=parent);removed_dirs+=1;os.fsync(parent)
  finally:os.close(parent)
  state.update(phase='deleted',removed_directories=removed_dirs);update_json(journal,state);report.update(status='deleted',deleted_entries=deleted,removed_directories=removed_dirs);return report
 except Exception as error:
  return {'status':'partially_deleted' if deleted else 'mutation_blocked' if changed else 'blocked','reason':error.code if isinstance(error,Blocked) else 'FILESYSTEM_OR_CONTRACT_ERROR','deleted_entries':deleted,'removed_directories':removed_dirs,'mutation_started':changed,'outcome_uncertain':changed,'manifest_sha256':manifest_sha256 if checksum(manifest_sha256) else None,'helper_sha256':expected_helper_sha256 if checksum(expected_helper_sha256) else None}
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['freeze','sweep']);p.add_argument('--root');p.add_argument('--manifest',required=True);p.add_argument('--helper-sha256',required=True);p.add_argument('--capture',default='reference-capture.json');p.add_argument('--handoff');p.add_argument('--runtime-guard',action='append',default=[]);p.add_argument('--preserved',action='append',default=[]);p.add_argument('--buffer-seconds',type=int,default=3600);p.add_argument('--manifest-sha256');p.add_argument('--control');p.add_argument('--execute',action='store_true');p.add_argument('--receipt-directory');args=p.parse_args()
 try:
  if args.action=='freeze':report=freeze(args.root,args.manifest,args.capture,args.handoff,args.runtime_guard,args.preserved,args.helper_sha256,buffer_seconds=args.buffer_seconds)
  else:report=sweep(args.manifest,args.manifest_sha256,args.helper_sha256,args.control,execute=args.execute)
 except Exception as error:report={'status':'blocked','reason':error.code if isinstance(error,Blocked) else 'PREFLIGHT_FAILED'}
 if args.receipt_directory:
  try:new_json(absolute(args.receipt_directory)/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+secrets.token_hex(12)+'.json'),report);report['receipt_persisted']=True
  except Exception:report={**report,'status':'deleted_receipt_unavailable' if report['status']=='deleted' else 'receipt_unavailable','prior_status':report['status'],'receipt_persisted':False}
 print(json.dumps(report,sort_keys=True));return 0 if report['status'] in {'frozen','dry_run','not_due','deleted','already_absent'} else 2
if __name__=='__main__':raise SystemExit(main())
