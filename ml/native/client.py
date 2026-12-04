"""Scoped, pinned native executor client with durable non-replaying intents.

The API retains request keys and corpus payloads encrypted. A lost POST is only
reconciled by GET; it never starts a second training or inference operation.
"""
import base64,fcntl,json,os,re,secrets,time,sqlite3
from contextlib import contextmanager
from pathlib import Path
import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .profiles import ROOT,NativeError,require,profile,source_digest,packed,digest,file_sha
from .protocol import decrypt_result,ident

def atomic(path,raw):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
 temporary=path.with_name(path.name+'.'+secrets.token_hex(8))
 fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
 os.replace(temporary,path)
 fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)

def enabled():return os.getenv('TULSHE_NATIVE_TRAINING_ENABLED')=='1'
def unconfirmed_failure(code):
 """Failure state alone cannot establish child/device custody or CUDA drain."""
 return not isinstance(code,str)or code.startswith(('CHILD_','GPU_','PHYSICAL_GPU_','ONE_VISIBLE_GPU_'))or code in{
  'WORKER_RESTART_OR_OPERATION_FAILED','NATIVE_REQUEST_UNKNOWN','NATIVE_OPERATION_UNCERTAIN','NATIVE_OPERATION_PURGED','NATIVE_OPERATION_TIMEOUT'}
def stage(profile_id,*,current=True):
 p=profile(profile_id);path=ROOT/'.data/native-training/profiles'/profile_id/'stage.json'
 require(path.is_file()and not path.is_symlink()and not path.stat().st_mode&0o077,'NATIVE_EXECUTOR_UNAVAILABLE')
 value=json.loads(path.read_bytes())
 require(value.get('profile_id')==profile_id and re.fullmatch(r'sha256:[a-f0-9]{64}',str(value.get('runtime_image_digest')))and re.fullmatch('[a-f0-9]{64}',str(value.get('executor_digest'))),'EXECUTOR_PINS')
 if current:require(value['executor_digest']==source_digest(profile_id),'EXECUTOR_SOURCE_CHANGED')
 require(value.get('stage_digest')==digest({k:v for k,v in value.items()if k!='stage_digest'}),'EXECUTOR_STAGE_CHANGED')
 control=ROOT/'.data/two-a100/applied.json';layout=ROOT/'infra/gpu/two-a100.json'
 require(control.is_file()and not control.is_symlink()and not control.stat().st_mode&0o077,'EXECUTOR_CONTROLLER_UNAVAILABLE')
 deployed=json.loads(control.read_bytes());record=deployed.get('cells',{}).get(p['cell'])
 require(isinstance(record,dict)and record.get('id')==value.get('container_id')and record.get('image')==value['runtime_image_digest']and deployed.get('layout_sha256')==file_sha(layout),'EXECUTOR_CONTROLLER_CHANGED')
 return value

class Client:
 def __init__(self,profile_id,*,data_root=None,current=True,transport=None):
  from services.api import config
  self.profile=profile(profile_id);self.stage=stage(profile_id,current=current)
  self.root=Path(data_root or config.DATA_ROOT)/'native-training-requests';self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
  require(not self.root.is_symlink()and not self.root.stat().st_mode&0o077,'REQUEST_STORE_PERMISSIONS')
  key_path=self.root/'encryption.key'
  try:
   fd=os.open(key_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  except FileExistsError:pass
  else:
   with os.fdopen(fd,'wb')as f:f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno())
  require(not key_path.is_symlink()and not key_path.stat().st_mode&0o077,'REQUEST_STORE_PERMISSIONS');self.key=key_path.read_bytes();require(len(self.key)==32,'REQUEST_STORE_KEY')
  token_path=ROOT/'.data/native-training/profiles'/profile_id/'service.token'
  require(not token_path.is_symlink()and not token_path.stat().st_mode&0o077,'EXECUTOR_CREDENTIAL')
  token=token_path.read_text().strip();require(re.fullmatch('[A-Za-z0-9_-]{32,128}',token),'EXECUTOR_CREDENTIAL')
  self.http=httpx.Client(base_url='http://127.0.0.1:'+str(self.profile['port']),headers={'Authorization':'Bearer '+token},trust_env=False,timeout=30,transport=transport)
 def close(self):self.http.close()
 def __enter__(self):return self
 def __exit__(self,*_):self.close()
 def path(self,workspace,request):
  require(ident(workspace)and ident(request),'REQUEST_SCOPE');return self.root/(digest({'workspace':workspace,'request':request})+'.encrypted')
 @contextmanager
 def locked(self):
  fd=os.open(self.root/'.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  try:fcntl.flock(fd,fcntl.LOCK_EX);yield
  finally:os.close(fd)
 def read(self,path):
  require(not path.is_symlink(),'REQUEST_STORE_PERMISSIONS');raw=path.read_bytes()
  try:return json.loads(AESGCM(self.key).decrypt(raw[:12],raw[12:],path.name.encode()))
  except Exception:raise NativeError('REQUEST_STORE_CORRUPT')from None
 def write(self,path,value):
  nonce=secrets.token_bytes(12);atomic(path,nonce+AESGCM(self.key).encrypt(nonce,packed(value),path.name.encode()))
 def request(self,method,path,workspace,body=None):
  response=self.http.request(method,path,json=body,headers={'X-Workspace-ID':workspace})
  if response.status_code>=400:
   code='NATIVE_REQUEST_UNKNOWN'if response.status_code==404 else 'NATIVE_EXECUTOR_REJECTED'
   try:
    data=response.json();detail=data.get('detail',data.get('error',{}));candidate=detail.get('code')if isinstance(detail,dict)else None
    if isinstance(candidate,str)and re.fullmatch('[A-Z0-9_]{1,80}',candidate):code=candidate
   except (ValueError,AttributeError):pass
   raise NativeError(code)
  require(len(response.content)<=self.profile['max_bundle_bytes']+1024*1024,'RESULT_LIMIT');return response.json()
 def operation(self,workspace,request_id,operation,payload,registry,*,authority=lambda:None,cancelled=lambda:False,release_id=None):
  require(enabled(),'NATIVE_TRAINING_DISABLED');authority();path=self.path(workspace,request_id)
  fingerprint=digest({'workspace':workspace,'request':request_id,'profile':self.profile['id'],'operation':operation,'payload':payload,'runtime':self.stage['runtime_image_digest'],'executor':self.stage['executor_digest']})
  with self.locked():
   require(not path.with_suffix('.retired.json').exists(),'ATTEMPT_RETIRED')
   if path.exists():
    record=self.read(path);require(record['fingerprint']==fingerprint,'REQUEST_IDEMPOTENCY_CONFLICT');first=False
   else:
    key=secrets.token_bytes(32)
    body={'schema_version':'1.0.0','request_id':request_id,'workspace_id':workspace,'profile_id':self.profile['id'],'operation':operation,'runtime_image_digest':self.stage['runtime_image_digest'],'executor_digest':self.stage['executor_digest'],'response_key':base64.b64encode(key).decode(),'payload':payload}
    dataset_id=payload.get('dataset',{}).get('dataset',{}).get('dataset_id')
    body['authorization']=registry.authorize(workspace,request_id,digest(body),profile_id=self.profile['id'],ttl_seconds=900,dataset_id=dataset_id,release_id=release_id)
    record={'fingerprint':fingerprint,'body':body,'sent':True,'created':time.time()};self.write(path,record);first=True
  body=record['body'];state=None
  if first:
   authority()
   try:state=self.request('POST','/v1/native/operations',workspace,body)
   except (httpx.HTTPError,NativeError):state=None
  deadline=time.monotonic()+self.profile['max_execution_seconds']+90
  while True:
   try:authority()
   except BaseException:
    try:self.cancel(workspace,request_id)
    except Exception:pass
    raise
   if cancelled():
    self.cancel(workspace,request_id)
   if state is None:state=self.request('GET','/v1/native/'+request_id,workspace)
   require(state.get('request_id')==request_id,'RESULT_SCOPE')
   require(state.get('state')in{'queued','processing','completed','failed','cancelled','purged','uncertain'},'RESULT_STATE')
   if state.get('state')in{'completed','failed','cancelled','purged','uncertain'}:break
   require(time.monotonic()<deadline,'NATIVE_OPERATION_TIMEOUT');time.sleep(1);state=None
  metadata=state.get('metadata')or{}
  for field,expected in {'workspace_id':workspace,'profile_id':self.profile['id'],'operation':operation,'runtime_image_digest':self.stage['runtime_image_digest'],'executor_digest':self.stage['executor_digest']}.items():require(metadata.get(field)==expected,'RESULT_PINS')
  cipher=state.get('encrypted_result_base64')
  if state['state']=='failed':
   code=state.get('error_code')or metadata.get('error_code');valid=isinstance(code,str)and re.fullmatch('[A-Z0-9_]{1,80}',code)
   error=NativeError(code if valid else'NATIVE_OPERATION_FAILED');error.native_terminal=bool(valid)and not unconfirmed_failure(code);raise error
  if not(state['state']=='completed'or state['state']=='cancelled'and operation=='train'and cipher):
   error=NativeError('NATIVE_OPERATION_'+str(state['state']).upper());error.native_terminal=state['state']=='cancelled';raise error
  require(isinstance(cipher,str)and len(cipher)<=self.profile['max_bundle_bytes']*2,'RESULT_CIPHER')
  import hashlib
  require(metadata.get('encrypted_blob_sha256')==hashlib.sha256(base64.b64decode(cipher,validate=True)).hexdigest(),'RESULT_CIPHER')
  value=decrypt_result(cipher,base64.b64decode(body['response_key'],validate=True),workspace,request_id,self.profile['id'])
  require(set(value)=={'operation','result','bundle'}and value['operation']==operation,'RESULT_FIELDS');authority()
  return value
 def cancel(self,workspace,request_id):return self.request('POST','/v1/native/'+request_id+'/cancel',workspace,{})
 def purge(self,workspace,request_id):
  try:value=self.request('DELETE','/v1/native/'+request_id,workspace)
  except httpx.HTTPError:value=self.purge_terminal_store(workspace,request_id)
  require(value.get('purged')is True,'PURGE_PENDING');self.retire(workspace,request_id);return value.get('pending')is False
 def purge_terminal_store(self,workspace,request_id):
  """Erase a closed attempt while its cold model cell is stopped.

  This acknowledges payload erasure only. GPU drain remains owned by the
  executor receipt and physical custody fence; active attempts require its RPC.
  """
  require(ident(workspace)and ident(request_id),'REQUEST_SCOPE')
  folder=ROOT/'.data/native-training/profiles'/self.profile['id']/'runtime'/'attempts';path=folder/'attempts.sqlite'
  require(folder.is_dir()and not folder.is_symlink()and folder.resolve()==folder and not folder.stat().st_mode&0o077,'RUNTIME_PURGE_SCOPE')
  require(path.is_file()and not path.is_symlink()and path.stat().st_nlink==1 and path.stat().st_uid==os.getuid()and not path.stat().st_mode&0o077,'RUNTIME_PURGE_SCOPE')
  conn=sqlite3.connect('file:'+str(path)+'?mode=rw',uri=True,timeout=2);conn.row_factory=sqlite3.Row
  try:
   conn.execute('PRAGMA secure_delete=ON')
   with conn:
    conn.execute('BEGIN IMMEDIATE')
    require([r[1]for r in conn.execute('PRAGMA table_info(attempts)')]==['workspace','id','profile','operation','body_hash','state','metadata','ciphertext','purged','cancelled'],'RUNTIME_PURGE_SCHEMA')
    row=conn.execute('SELECT * FROM attempts WHERE workspace=?AND id=?',(workspace,request_id)).fetchone()
    if row is None:
     conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(workspace,request_id,self.profile['id'],'purge','purged-before-dispatch','purged','{}',None,1,1))
    else:
     require(row['profile']==self.profile['id'],'RUNTIME_PURGE_SCOPE')
     require(row['state']in{'completed','failed','cancelled','purged'},'PURGE_PENDING')
     metadata=json.loads(row['metadata'])
     if metadata:require(metadata.get('workspace_id')==workspace and metadata.get('request_id')==request_id and metadata.get('profile_id')==self.profile['id'],'RUNTIME_PURGE_SCOPE')
     conn.execute("UPDATE attempts SET state='purged',ciphertext=NULL,purged=1,cancelled=1 WHERE workspace=?AND id=?",(workspace,request_id))
  finally:conn.close()
  return {'purged':True,'pending':False,'request_id':request_id}
 def retire(self,workspace,request_id):
  path=self.path(workspace,request_id)
  with self.locked():
   tombstone=path.with_suffix('.retired.json')
   if path.exists():
    record=self.read(path)
    atomic(tombstone,packed({'fingerprint':record['fingerprint'],'profile_id':self.profile['id'],'retired':True}))
    path.unlink()
   elif not tombstone.exists():atomic(tombstone,packed({'profile_id':self.profile['id'],'retired':True}))
 def policy(self,envelope):return self.request('POST','/v1/policies',envelope['manifest']['workspace_id'],envelope)

def cleanup_requests():
 """Erase expired request keys/corpora even when a retired worker is offline."""
 from services.api import config
 from datetime import datetime,timezone
 root=config.DATA_ROOT/'native-training-requests'
 if not root.is_dir():return 0
 require(not root.is_symlink()and not root.stat().st_mode&0o077,'REQUEST_STORE_PERMISSIONS')
 key_path=root/'encryption.key';require(not key_path.is_symlink()and not key_path.stat().st_mode&0o077,'REQUEST_STORE_PERMISSIONS');key=key_path.read_bytes();require(len(key)==32,'REQUEST_STORE_KEY')
 retired=0
 for path in list(root.glob('*.encrypted'))[:1000]:
  require(not path.is_symlink()and not path.stat().st_mode&0o077 and path.stat().st_size<=193*1024**2,'REQUEST_STORE_PERMISSIONS')
  raw=path.read_bytes();record=json.loads(AESGCM(key).decrypt(raw[:12],raw[12:],path.name.encode()));body=record['body']
  expiry=datetime.fromisoformat(body['authorization']['manifest']['expires_at'].replace('Z','+00:00'))
  if datetime.now(timezone.utc)<expiry:continue
  try:
   with Client(body['profile_id'],current=False)as client:client.purge(body['workspace_id'],body['request_id'])
  except (ValueError,OSError,httpx.HTTPError):
   # Expired authority cannot publish again. Destroy the only durable response
   # key/corpus copy even if the old worker or stage metadata is unavailable.
   atomic(path.with_suffix('.retired.json'),packed({'fingerprint':record['fingerprint'],'profile_id':body['profile_id'],'retired':True}));path.unlink(missing_ok=True)
  retired+=1
 return retired
