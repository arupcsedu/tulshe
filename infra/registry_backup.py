"""Scoped AES-GCM custody backup and validated restore into new private roots.

No model weights, cell state, runtime requests, prompts, logs or candidate trees
are archived. Plain archive and extraction scratch exist only in private tmpfs.
"""
import argparse,ast,base64,contextlib,fcntl,hashlib,json,os,re,secrets,shutil,signal,stat,tarfile,tempfile,threading,time
from datetime import datetime,timezone
from pathlib import Path,PurePosixPath
from cryptography.hazmat.primitives import serialization
from services.api.crypto import Keyring,encrypt_file,decrypt_file
from ml.pipeline import digest,packed,TrainingError
from ml.pretrained_registry import Registry
from ml.serving_http import PUBLIC_SOURCES,source_hashes
from ml.lineage import LineageStore,scan_safetensors

MAX_BYTES=1024*1024*1024;MAX_ENTRIES=4096;MAX_INDEX=16*1024*1024
RELEASE=r'pretrained-release-[a-f0-9]{16}';IMPORT=r'private-import-[a-f0-9]{24}'
# Current signed snapshots include the HTTP helper and package initializer;
# genuine legacy snapshots remain the exact reviewed three-source+init format.
CODE=set(PUBLIC_SOURCES)
class CustodyError(ValueError):
 def __init__(self,code):self.code=code;super().__init__('Registry custody operation failed its bounded integrity policy.')
def require(condition,code):
 if not condition:raise CustodyError(code)
def checksum(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def _json(path):
 require(path.stat().st_size<=MAX_INDEX,'json_limit');return json.loads(path.read_text())
def _check_time(deadline):require(time.monotonic()<deadline,'deadline')
@contextlib.contextmanager
def bounded(seconds):
 require(type(seconds) in {int,float} and 0<seconds<=120,'deadline_policy')
 require(threading.current_thread() is threading.main_thread(),'main_thread_required')
 def expired(*_):raise CustodyError('deadline')
 previous=signal.getsignal(signal.SIGALRM);timer=signal.getitimer(signal.ITIMER_REAL);signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,seconds)
 try:yield time.monotonic()+seconds
 finally:signal.setitimer(signal.ITIMER_REAL,*timer);signal.signal(signal.SIGALRM,previous)
@contextlib.contextmanager
def scratch():
 root=Path('/dev/shm/tulshe-registry-custody');root.mkdir(exist_ok=True,mode=0o700)
 require(not root.is_symlink() and not root.stat().st_mode&0o077 and root.stat().st_uid==os.getuid(),'scratch_permissions')
 with tempfile.TemporaryDirectory(prefix='custody-',dir=root) as temporary:yield Path(temporary)
def approved(name):
 parts=PurePosixPath(name).parts
 if not isinstance(name,str) or len(name)>300 or PurePosixPath(name).is_absolute() or any(part in {'.','..'} for part in parts) or '\\' in name:return False
 if name in {'registry/.signing-key.pem','registry/public-key.pem','registry/.service-token','registry/routing.json','lineage/.signing-key.pem','lineage/.encryption-key','lineage/index.json'}:return True
 if re.fullmatch(r'registry/releases/'+RELEASE+r'/(?:manifest\.json|adapter\.safetensors)',name):return True
 if re.fullmatch(r'registry/releases/'+RELEASE+r'/code/ml/[^/]+',name):return parts[-1] in CODE
 return re.fullmatch(r'lineage/private/[a-f0-9]{64}/'+IMPORT+r'/(?:manifest\.json|adapter\.encrypted|release\.json)',name) is not None
def _regular(path):
 info=path.lstat();require(stat.S_ISREG(info.st_mode) and info.st_nlink==1,'special_or_linked_file');return info
def _root(path):
 path=Path(path).absolute();require(path.is_dir() and not path.is_symlink() and path.resolve()==path,'root_invalid');return path
def _open_scoped(root,path):
 descriptor=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:
  parts=path.relative_to(root).parts
  for part in parts[:-1]:
   nested=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=descriptor);os.close(descriptor);descriptor=nested
  return os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW,dir_fd=descriptor)
 finally:os.close(descriptor)
def _enumerate(root,kind):
 selected=[]
 # Excluded root directories are never traversed, including cells and models.
 roots=['.signing-key.pem','public-key.pem','.service-token','routing.json','releases'] if kind=='registry' else ['.signing-key.pem','.encryption-key','index.json','private']
 for item in roots:
  path=root/item
  if not path.exists() and not path.is_symlink():continue
  require(not path.is_symlink(),'symlink_forbidden')
  if path.is_file():selected.append((kind+'/'+item,path));continue
  require(path.is_dir(),'special_file')
  for directory,folders,files in os.walk(path,followlinks=False):
   for name in folders:require(not (Path(directory)/name).is_symlink(),'symlink_forbidden')
   for name in files:selected.append((kind+'/'+(Path(directory)/name).relative_to(root).as_posix(),Path(directory)/name))
 for name,path in selected:
  require(approved(name),'unapproved_path');info=_regular(path)
  require(0<=info.st_size<=MAX_BYTES and (not name.endswith('.json') or info.st_size<=MAX_INDEX),'file_limit')
  if name.endswith(('/.signing-key.pem','/.service-token','/.encryption-key')):require(info.st_size<=4096 and not info.st_mode&0o077,'secret_permissions')
  if '/code/' in name:require(info.st_size<=1048576,'code_limit')
  if name.endswith(('/adapter.safetensors','/adapter.encrypted')):require(info.st_size<=64*1024*1024+28,'adapter_limit')
 return sorted(selected)
@contextlib.contextmanager
def _source_locks(registry,lineage):
 streams=[]
 try:
  for root,name in [(registry,'.lock'),(lineage,'.lineage-lock')]:
   path=root/name
   if path.exists():
    require(not path.is_symlink(),'symlink_forbidden');stream=path.open('rb');fcntl.flock(stream,fcntl.LOCK_SH);streams.append(stream)
  yield
 finally:
  for stream in streams:stream.close()
def _validate_registry(root):
 require((root/'.signing-key.pem').is_file(),'registry_key_missing')
 registry=Registry(root);public=registry.key.public_key()
 if (root/'public-key.pem').exists():
  supplied=serialization.load_pem_public_key((root/'public-key.pem').read_bytes());require(supplied.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)==public.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw),'public_key_mismatch')
 if (root/'.service-token').exists():require(32<=len((root/'.service-token').read_text().strip())<=512,'service_key_invalid')
 releases={}
 for folder in (root/'releases').glob('*'):
  require(folder.is_dir() and re.fullmatch(RELEASE,folder.name),'release_path_invalid');manifest=registry.read(folder.name,allow_retired=True)
  require(manifest.get('workspace_namespace')=='public-synthetic','registry_namespace_denied')
  require((folder/'adapter.safetensors').stat().st_size<=64*1024*1024,'adapter_limit')
  scan=scan_safetensors((folder/'adapter.safetensors').read_bytes(),rank=manifest['rank'],targets=manifest['targets']);require(scan['sha256']==manifest['adapter_sha256'],'adapter_hash')
  code=folder/'code'/'ml'
  if manifest.get('runtime_code_digest'):
   require(code.is_dir(),'code_missing')
   try:code_digest=digest(source_hashes(code,closed=True))
   except (OSError,ValueError):raise CustodyError('code_digest') from None
   require(code_digest==manifest['runtime_code_digest'],'code_digest')
   parsed=ast.parse((code/'__init__.py').read_text());require(not parsed.body or len(parsed.body)==1 and isinstance(parsed.body[0],ast.Expr) and isinstance(parsed.body[0].value,ast.Constant) and isinstance(parsed.body[0].value.value,str),'unsafe_package_initializer')
  else:require(not code.exists(),'unsigned_code')
  releases[folder.name]=manifest
 state=registry.state();require(isinstance(state.get('warm'),dict) and type(state.get('paused')) is bool,'routing_invalid')
 for ident in [state.get('current'),state.get('previous'),state.get('canary'),*state.get('retired',[]),*state['warm']]:
  require(ident is None or ident in releases,'routing_release_missing')
 return registry,releases,state
def _validate_lineage(root,release_manifests):
 require(all((root/name).is_file() for name in ['.signing-key.pem','.encryption-key','index.json']),'lineage_key_missing')
 store=LineageStore(root);require(len(store.encryption_key)==32,'lineage_key_invalid');state=store._state();private_releases={};imports=0
 for ident,dataset in state['datasets'].items():
  require(re.fullmatch(r'[a-f0-9]{64}',ident) and ident==dataset['dataset_digest'] and isinstance(dataset.get('workspace_namespace'),str),'lineage_dataset')
  for item in dataset['objects']:
   require(item['workspace_namespace']==dataset['workspace_namespace'] and re.fullmatch(r'[a-f0-9]{64}',item['sha256']),'lineage_object_scope')
 for namespace in (root/'private').glob('*'):
  require(namespace.is_dir() and re.fullmatch(r'[a-f0-9]{64}',namespace.name),'private_namespace_path')
  for folder in namespace.iterdir():
   require(folder.is_dir() and re.fullmatch(IMPORT,folder.name),'private_import_path');record=store._verify(_json(folder/'manifest.json'));original=record['original_manifest'];name=record['workspace_namespace'];dataset=state['datasets'][record['dataset_digest']]
   require(hashlib.sha256(name.encode()).hexdigest()==namespace.name and folder.name==record['import_id']=='private-import-'+digest(original)[:24] and name!='public-synthetic' and dataset['workspace_namespace']==name and original['workspace_namespace']==name and original['dataset_digest']==record['dataset_digest'],'private_scope')
   data=store._adapter_bytes(folder,name,folder.name);scan=scan_safetensors(data,rank=original['rank'],targets=original['targets']);require(scan==record['scan'] and scan['sha256']==original['adapter_sha256'],'private_adapter_integrity');imports+=1
   if (folder/'release.json').exists():
    release=store._verify(_json(folder/'release.json'));require(release['workspace_namespace']==name and release['dataset_digest']==record['dataset_digest'] and release['import_id']==folder.name and release['adapter_sha256']==scan['sha256'] and release['serve_enabled'] is False and release['production_eligible'] is False,'private_release_scope');private_releases[release['release_id']]=release
 for ident,release in state['releases'].items():
  dataset=state['datasets'][release['dataset_digest']];require(release['workspace_namespace']==dataset['workspace_namespace'],'release_dataset_scope')
  candidate=release_manifests.get(ident) if release['registry_kind']=='pretrained-signed' else private_releases.get(ident)
  require(candidate is not None and candidate['dataset_digest']==release['dataset_digest'] and candidate['workspace_namespace']==release['workspace_namespace'] and digest(candidate)==release['manifest_digest'],'lineage_release_binding')
 require(set(private_releases)<=set(state['releases']),'private_release_unindexed')
 return {'datasets':len(state['datasets']),'lineage_releases':len(state['releases']),'withdrawals':len(state['withdrawals']),'private_imports':imports}
def validate_roots(registry_root,lineage_root):
 try:
  registry,releases,routing=_validate_registry(Path(registry_root));counts=_validate_lineage(Path(lineage_root),releases)
 except TrainingError as error:
  # These are documented immutable/signature rejection outcomes from the
  # registry reader. Preserve the custody API boundary without disguising
  # unexpected training/routing errors or arbitrary programming exceptions.
  codes={'BAD_SIGNATURE':'registry_signature','BASE_INCOMPATIBLE':'registry_pins','CORRUPT_ARTIFACT':'registry_artifact'}
  if error.code not in codes:raise
  raise CustodyError(codes[error.code]) from None
 return {'release_count':len(releases),'release_ids_digest':digest(sorted(releases)),**counts},routing
def backup(registry_root,lineage_root,destination,*,keyring,backup_id=None,timeout=120):
 with bounded(timeout) as deadline,scratch() as temporary:
  registry=_root(registry_root);lineage=_root(lineage_root);destination=Path(destination).absolute();require(not destination.exists() and not destination.is_symlink(),'destination_exists');ident=backup_id or secrets.token_hex(16);require(re.fullmatch(r'[a-f0-9]{32}',ident),'backup_identity')
  snapshots=temporary/'snapshot';(snapshots/'registry').mkdir(parents=True,mode=0o700);(snapshots/'lineage').mkdir(mode=0o700)
  entries=[];total=0
  with _source_locks(registry,lineage):
   selected=_enumerate(registry,'registry')+_enumerate(lineage,'lineage');require(1<=len(selected)<=MAX_ENTRIES,'entry_limit')
   for name,path in selected:
    _check_time(deadline);info=_regular(path);total+=info.st_size;require(total<MAX_BYTES-16*1024*1024,'archive_limit');target=snapshots/name;target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    descriptor=_open_scoped(registry if name.startswith('registry/') else lineage,path)
    with os.fdopen(descriptor,'rb') as source,target.open('xb') as output:
     require(os.fstat(source.fileno()).st_ino==info.st_ino,'source_changed');shutil.copyfileobj(source,output,65536)
    target.chmod(0o600);require(target.stat().st_size==info.st_size,'source_changed');entries.append({'path':name,'bytes':info.st_size,'sha256':checksum(target)})
  counts,_=validate_roots(snapshots/'registry',snapshots/'lineage');manifest={'version':1,'backup_id':ident,'files':entries,'total_bytes':total,'counts':counts}
  archive=temporary/'custody.tar'
  with tarfile.open(archive,'w',format=tarfile.USTAR_FORMAT) as tar:
   encoded=packed(manifest);require(len(encoded)<=1048576,'manifest_limit');header=tarfile.TarInfo('custody-manifest.json');header.size=len(encoded);header.mode=0o600
   import io
   tar.addfile(header,io.BytesIO(encoded))
   for entry in entries:
    _check_time(deadline);info=tarfile.TarInfo(entry['path']);info.size=entry['bytes'];info.mode=0o600
    with (snapshots/entry['path']).open('rb') as source:tar.addfile(info,source)
  require(archive.stat().st_size<=MAX_BYTES,'archive_limit');encrypted=temporary/'sealed.enc';metadata=encrypt_file(archive,encrypted,context='registry-lineage-custody:'+ident,keyring=keyring);_check_time(deadline)
  destination.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
  with encrypted.open('rb') as sealed:os.fsync(sealed.fileno())
  try:os.link(encrypted,destination)
  except OSError:
   descriptor=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
   try:
    with os.fdopen(descriptor,'wb') as output,encrypted.open('rb') as source:shutil.copyfileobj(source,output,65536);output.flush();os.fsync(output.fileno())
   except BaseException:destination.unlink(missing_ok=True);raise
  directory=os.open(destination.parent,os.O_DIRECTORY)
  try:os.fsync(directory)
  finally:os.close(directory)
  return {'status':'PASS','backup_id':ident,'entries':len(entries),'source_bytes':total,'encrypted_bytes':destination.stat().st_size,'ciphertext_sha256':metadata['ciphertext_sha256'],'key_id':metadata['key_id'],**counts,'source_modified':False,'plaintext_archive_on_disk':False}
def _empty_target(path):
 path=Path(path).absolute();require(path.resolve()==path and not path.is_symlink(),'restore_target_invalid')
 require(not path.exists() or path.is_dir() and not any(path.iterdir()) and not path.stat().st_mode&0o077,'restore_target_not_empty')
 return path
def restore(source,registry_root,lineage_root,*,keyring,backup_id,timeout=120):
 with bounded(timeout) as deadline,scratch() as temporary:
  source=Path(source);_regular(source);require(source.stat().st_size<=MAX_BYTES+1048576 and re.fullmatch(r'[a-f0-9]{32}',backup_id),'archive_limit')
  registry=_empty_target(registry_root);lineage=_empty_target(lineage_root);require(registry!=lineage and not registry.is_relative_to(lineage) and not lineage.is_relative_to(registry),'restore_target_overlap')
  archive=temporary/'custody.tar';decrypt_file(source,archive,context='registry-lineage-custody:'+backup_id,keyring=keyring,max_bytes=MAX_BYTES);staging=temporary/'staging';staging.mkdir(mode=0o700);seen=set();total=0
  with tarfile.open(archive,'r:') as tar:
   first=tar.next();require(first is not None and first.name=='custody-manifest.json' and first.type==tarfile.REGTYPE and first.size<=1048576,'manifest_invalid');manifest=json.loads(tar.extractfile(first).read());require(manifest.get('version')==1 and manifest.get('backup_id')==backup_id and isinstance(manifest.get('files'),list) and 1<=len(manifest['files'])<=MAX_ENTRIES,'manifest_invalid')
   expected={item['path']:item for item in manifest['files']};require(len(expected)==len(manifest['files']) and all(approved(name) for name in expected),'manifest_paths')
   while True:
    member=tar.next()
    if member is None:break
    _check_time(deadline);require(member.type==tarfile.REGTYPE and not member.sparse and member.name in expected and member.name not in seen and not member.pax_headers,'archive_member_invalid');entry=expected[member.name];require(type(entry['bytes']) is int and 0<=entry['bytes']==member.size<=MAX_BYTES and re.fullmatch(r'[a-f0-9]{64}',entry['sha256']),'archive_size');seen.add(member.name);total+=member.size;require(total<MAX_BYTES,'archive_limit')
    target=staging/member.name;target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tar.extractfile(member) as incoming,target.open('xb') as outgoing:shutil.copyfileobj(incoming,outgoing,65536)
    target.chmod(0o600);require(checksum(target)==entry['sha256'],'archive_hash')
   require(seen==set(expected) and total==manifest['total_bytes'],'archive_incomplete')
   trailer=tar.fileobj.read(10241);require(len(trailer)<=10240 and not any(trailer),'archive_trailing_bytes')
  counts,state=validate_roots(staging/'registry',staging/'lineage');require(counts==manifest['counts'],'restored_counts')
  state.update(warm={},paused=True,canary=None,percentage=0);routing=staging/'registry'/'routing.json';routing.write_bytes(packed(state));routing.chmod(0o600)
  _check_time(deadline);created=[]
  try:
   for root,kind in [(registry,'registry'),(lineage,'lineage')]:
    require(_empty_target(root)==root,'restore_target_invalid');root.mkdir(parents=True,exist_ok=True,mode=0o700);root.chmod(0o700);created.append(root);shutil.copytree(staging/kind,root,dirs_exist_ok=True)
   final,_=validate_roots(registry,lineage);require(final==counts,'published_restore_integrity');_check_time(deadline)
  except BaseException:
   for root in created:shutil.rmtree(root,ignore_errors=True)
   raise
  return {'status':'PASS','backup_id':backup_id,**counts,'restored_entries':len(seen),'routing_paused':True,'warm_cells':0,'pinned_release_ids_preserved':True,'originals_modified':False,'plaintext_archive_on_disk':False}
def _inventory(registry_root,lineage_root,deadline):
 selected=_enumerate(_root(registry_root),'registry')+_enumerate(_root(lineage_root),'lineage')
 require(len(selected)<=MAX_ENTRIES and sum(path.stat().st_size for _,path in selected)<MAX_BYTES,'inventory_limit');values=[]
 for name,path in selected:_check_time(deadline);values.append((name,checksum(path)))
 return digest(values)
def exercise(registry_root,lineage_root,output,*,keyring,timeout=120):
 with bounded(timeout) as deadline:
  output=Path(output);output.mkdir(parents=True,exist_ok=True);ident=secrets.token_hex(16);archive=output/('registry-custody-'+ident+'.enc');started=time.monotonic()
  before=_inventory(registry_root,lineage_root,deadline)
  saved=backup(registry_root,lineage_root,archive,keyring=keyring,backup_id=ident,timeout=max(.01,deadline-time.monotonic()))
  with scratch() as temporary:restored=restore(archive,temporary/'registry',temporary/'lineage',keyring=keyring,backup_id=ident,timeout=max(.01,deadline-time.monotonic()))
  after=_inventory(registry_root,lineage_root,deadline);require(before==after,'source_changed_during_drill')
  result={'status':'PASS','qualification':'local encrypted custody roundtrip; no cell restart or regional recovery qualification','source_sha':__import__('subprocess').check_output(['git','rev-parse','HEAD'],text=True).strip(),'implementation_sha256':checksum(Path(__file__)),'backup':saved,'restore':restored,'source_inventory_unchanged':True,'wall_seconds':time.monotonic()-started}
  (output/'registry-custody.json').write_text(json.dumps(result,indent=2)+'\n');return result
def main():
 parser=argparse.ArgumentParser();parser.add_argument('command',choices=['backup','restore','exercise']);parser.add_argument('--registry',required=True);parser.add_argument('--lineage',required=True);parser.add_argument('--keyring',required=True);parser.add_argument('--archive');parser.add_argument('--backup-id');parser.add_argument('--output',default='infra/evidence/registry-custody');args=parser.parse_args();ring=Keyring(args.keyring);ring.read()
 if args.command=='exercise':result=exercise(args.registry,args.lineage,args.output,keyring=ring)
 elif args.command=='backup':result=backup(args.registry,args.lineage,args.archive,keyring=ring,backup_id=args.backup_id)
 else:result=restore(args.archive,args.registry,args.lineage,keyring=ring,backup_id=args.backup_id)
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
