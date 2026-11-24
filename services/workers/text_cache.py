"""Signed dedicated-workspace cache cells and durable cross-process retirement.

Only an explicitly qualified cell can admit private reuse. A cell never changes
workspace or release. Producers only fence locally; the maintenance consumer
drains, resets and destroys the attested dedicated container.
"""
import asyncio,base64,contextlib,hashlib,json,os,re,secrets,sqlite3,subprocess,time
from dataclasses import asdict
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx

ROOT=Path(__file__).resolve().parents[2];PINS=('engine','model_id','release_id','checkpoint_digest','tokenizer_digest','template_digest','image_digest','upstream_revision')
CHECKS=('reuse_observed','cross_workspace_denied','native_reset_verified','destroyed_cell_absent','replacement_zero_cached','release_denied','deletion_denied','namespace_immutable')
class CacheError(ValueError):
 def __init__(self,code):self.code=code;super().__init__('The dedicated text cache lifecycle did not authorize this operation.')
def require(value,code):
 if not value:raise CacheError(code)
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def root_path():return Path(os.getenv('TULSHE_TEXT_CACHE_ROOT',str(ROOT/'.data/text-cache')))
def control_code_digest():return hashlib.sha256(Path(__file__).with_name('text_cache_runtime.py').read_bytes()).hexdigest()
def _atomic(path,data):
 path=Path(path);temporary=path.with_name(path.name+'.'+secrets.token_hex(8));fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 try:
  with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
  os.replace(temporary,path)
 finally:temporary.unlink(missing_ok=True)
def _token(path):
 path=Path(path);require(not path.is_symlink() and path.stat().st_size<=4096 and not path.stat().st_mode&0o077,'CACHE_AUTH');value=path.read_text().strip();require(32<=len(value)<=4096,'CACHE_AUTH');return value
def require_cache_device(device):
 """Dedicated text belongs to GPU0; GPU1 exists only in old CPU proof scope."""
 from .gpu_policy import DEFAULT_PROFILE,profile_name,require_device
 try:
  require_device(device)
  require(device in ((0,) if profile_name()==DEFAULT_PROFILE else (0,1)),'CACHE_PHYSICAL_DEVICE_POLICY')
 except CacheError:raise
 except ValueError:raise CacheError('CACHE_PHYSICAL_DEVICE_POLICY') from None
 return device
def require_cache_hardware(observed):
 """Check the attested primary's physical assignment without starting a cell."""
 from infra.gpu.launch_policy import require_container_devices
 try:
  require(isinstance(observed,dict) and isinstance(observed.get('State'),dict) and observed['State'].get('Running') is True,'CACHE_CELL_NOT_RUNNING')
  require_container_devices(observed)
  requests=observed['HostConfig'].get('DeviceRequests') or []
  require(len(requests)==1 and len(requests[0]['DeviceIDs'])==1,'CACHE_PHYSICAL_DEVICE_POLICY')
  require_cache_device(int(requests[0]['DeviceIDs'][0]))
 except CacheError:raise
 except (ValueError,KeyError,TypeError):raise CacheError('CACHE_PHYSICAL_DEVICE_POLICY') from None
 return observed
def validate_profile(config,*,public_key=None):
 try:
  signed=config.cache_profile;require(isinstance(signed,dict) and set(signed)=={'manifest','signature','algorithm'} and signed['algorithm']=='Ed25519','CACHE_ISOLATION')
  public=public_key or serialization.load_pem_public_key(Path(os.getenv('TULSHE_TEXT_CACHE_PUBLIC_KEY_FILE',str(root_path()/'authority-public.pem'))).read_bytes());public.verify(base64.b64decode(signed['signature'],validate=True),packed(signed['manifest']));value=signed['manifest']
  require(value.get('usage_meter')==('vllm-conditional-details-v1' if config.engine=='vllm' else 'sglang-conditional-details-v1'),'CACHE_METER_PROFILE')
  require(value['version']==1 and value['qualified'] is True and value['enabled'] is True and value['protocol']=='verified-engine-cache-v1','CACHE_UNQUALIFIED')
  require(value['pins']=={key:getattr(config,key) for key in PINS} and value['cell_id']==config.deployment_cell_id and value['workspace_namespace']==config.workspace_namespace and isinstance(config.workspace_namespace,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',config.workspace_namespace),'CACHE_PROFILE_MISMATCH')
  require(value.get('origins')=={'inference':config.base_url,'tokenizer':getattr(config,'tokenizer_base_url',None)},'CACHE_PROFILE_MISMATCH')
  require(value['limits']=={key:getattr(config,key) for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']} and value['cache_tiers']==config.cache_tiers and value['control_code_sha256']==control_code_digest(),'CACHE_PROFILE_MISMATCH')
  expected={'prefix':'dedicated' if config.engine=='vllm' else 'disabled','radix':'dedicated' if config.engine=='sglang' else 'disabled','host':'disabled','storage':'disabled','public_prefix':'disabled'}
  require(config.cache_tiers==expected and isinstance(value['proof_sha256'],str) and re.fullmatch(r'[a-f0-9]{64}',value['proof_sha256']) and type(value['expires_at']) in {int,float} and time.time()<value['expires_at'],'CACHE_EXPIRED_OR_UNQUALIFIED')
  return value
 except CacheError:raise
 except Exception:raise CacheError('CACHE_PROFILE_SIGNATURE') from None

class Permit:
 def __init__(self,store,cell_id,token,epoch):self.store=store;self.cell_id=cell_id;self.token=token;self.epoch=epoch
 def valid(self):
  try:
   with self.store.connection() as db:row=db.execute('SELECT c.state,c.epoch,c.expires_at,l.expires_at AS lease_expiry FROM cells c JOIN leases l ON l.cell_id=c.id WHERE c.id=? AND l.token=?',(self.cell_id,self.token)).fetchone()
   return bool(row and row['state']=='active' and row['epoch']==self.epoch and min(row['expires_at'],row['lease_expiry'])>time.time())
  except Exception:return False
 def close(self):
  with self.store.connection() as db:db.execute('DELETE FROM leases WHERE token=?',(self.token,))

class DedicatedCacheStore:
 def __init__(self,root=None):
  self.root=Path(root or root_path());self.root.mkdir(parents=True,exist_ok=True,mode=0o700);require(not self.root.is_symlink() and not self.root.stat().st_mode&0o077,'CACHE_ROOT_PERMISSIONS');self.path=self.root/'cells.sqlite'
  key=self.root/'authority.pem'
  if not key.exists():
   temporary=key.with_name('authority-'+secrets.token_hex(8));raw=Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption());_atomic(temporary,raw)
   try:
    try:os.link(temporary,key)
    except FileExistsError:pass
   finally:temporary.unlink(missing_ok=True)
  require(not key.stat().st_mode&0o077 and not key.is_symlink(),'CACHE_AUTHORITY');self.key=serialization.load_pem_private_key(key.read_bytes(),None);public=self.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
  if not (self.root/'authority-public.pem').exists():_atomic(self.root/'authority-public.pem',public)
  with self.connection() as db:
   db.executescript('CREATE TABLE IF NOT EXISTS cells(id TEXT PRIMARY KEY,workspace TEXT NOT NULL,release_id TEXT NOT NULL,profile_id TEXT UNIQUE NOT NULL,profile_digest TEXT NOT NULL,config TEXT NOT NULL,service_token_file TEXT NOT NULL,control_token_file TEXT NOT NULL,container_id TEXT UNIQUE NOT NULL,state TEXT NOT NULL,epoch INTEGER NOT NULL DEFAULT 0,expires_at REAL NOT NULL,purge_state TEXT NOT NULL DEFAULT \'none\',owner TEXT,claim_until REAL,error_code TEXT,reset_verified INTEGER NOT NULL DEFAULT 0,purge_verified INTEGER NOT NULL DEFAULT 0);CREATE TABLE IF NOT EXISTS leases(token TEXT PRIMARY KEY,cell_id TEXT NOT NULL,expires_at REAL NOT NULL);CREATE TABLE IF NOT EXISTS invalidations(event_id TEXT PRIMARY KEY,scope_hash TEXT NOT NULL,created_at REAL NOT NULL);CREATE TABLE IF NOT EXISTS invalidation_cells(event_id TEXT PRIMARY KEY,cell_ids TEXT NOT NULL);')
   if 'cell_ids' in {row[1] for row in db.execute('PRAGMA table_info(invalidations)')}:
    db.execute('INSERT OR IGNORE INTO invalidation_cells SELECT event_id,cell_ids FROM invalidations');db.execute('ALTER TABLE invalidations DROP COLUMN cell_ids')
  self.path.chmod(0o600)
 @contextlib.contextmanager
 def connection(self):
  db=sqlite3.connect(self.path,timeout=2);db.row_factory=sqlite3.Row
  try:
   with db:yield db
  finally:db.close()
 def register(self,raw_config,*,cell_id,workspace_id,service_token_file,control_token_file,container_id,proof_path,expires_at,attest=None):
  from .text_adapter import RuntimeConfig
  require(re.fullmatch(r'cache-[a-z0-9-]{1,64}',cell_id) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',workspace_id) and re.fullmatch(r'[a-f0-9]{64}',container_id),'CACHE_CELL_ID')
  require(time.time()<expires_at<=time.time()+3600,'CACHE_TTL');_token(service_token_file);_token(control_token_file)
  proof_path=Path(proof_path);require(proof_path.stat().st_size<=1048576,'CACHE_PROOF');proof=json.loads(proof_path.read_text());pins={key:raw_config[key] for key in PINS}
  require(proof.get('pins')==pins and proof.get('control_code_sha256')==control_code_digest() and proof.get('limits')=={key:raw_config.get(key,getattr(RuntimeConfig,key)) for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']} and all(proof.get('checks',{}).get(key) is True for key in CHECKS),'CACHE_UNQUALIFIED')
  tiers={'prefix':'dedicated' if pins['engine']=='vllm' else 'disabled','radix':'dedicated' if pins['engine']=='sglang' else 'disabled','host':'disabled','storage':'disabled','public_prefix':'disabled'}
  auxiliary=raw_config.get('auxiliary_container_ids',[]);require(isinstance(auxiliary,list) and len(auxiliary)<=2 and all(isinstance(ident,str) and re.fullmatch(r'[a-f0-9]{64}',ident) for ident in auxiliary),'CACHE_CONTAINER')
  config={key:value for key,value in raw_config.items() if key in RuntimeConfig.__dataclass_fields__};config.update(cache_mode='dedicated_workspace',workspace_namespace=workspace_id,deployment_cell_id=cell_id,cache_tiers=tiers)
  manifest={'version':1,'profile_id':'cache-profile-'+secrets.token_hex(12),'enabled':True,'qualified':True,'protocol':'verified-engine-cache-v1','usage_meter':'vllm-conditional-details-v1' if pins['engine']=='vllm' else 'sglang-conditional-details-v1','cell_id':cell_id,'workspace_namespace':workspace_id,'pins':pins,'origins':{'inference':config['base_url'],'tokenizer':config.get('tokenizer_base_url')},'limits':{key:config.get(key,getattr(RuntimeConfig,key)) for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']},'cache_tiers':tiers,'expires_at':expires_at,'proof_sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest(),'control_code_sha256':control_code_digest(),'auxiliary_container_ids':auxiliary}
  config['cache_profile']={'algorithm':'Ed25519','manifest':manifest,'signature':base64.b64encode(self.key.sign(packed(manifest))).decode()}
  observed=(attest or attest_container)({'id':cell_id,'config':json.dumps(config),'container_id':container_id});require_cache_hardware(observed)
  if attest is None:
   with httpx.Client(base_url=config['base_url'],headers={'Authorization':'Bearer '+_token(control_token_file)},trust_env=False,follow_redirects=False,timeout=2) as client:
    response=client.get('/internal/cache/status');status=response.json();require(response.status_code==200 and status['cell_id']==cell_id and status['workspace_namespace']==workspace_id and status['pins_sha256']==digest(pins) and status['control_code_sha256']==control_code_digest() and status['state']=='active' and status['active']==0,'CACHE_RUNTIME_ATTESTATION')
  # Constructor signature validation uses the configured public key; the local
  # verifier below also makes an alternate store root usable by private tools.
  class Fields:pass
  fields=Fields()
  for key,value in config.items():setattr(fields,key,value)
  for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']:
   if not hasattr(fields,key):setattr(fields,key,getattr(RuntimeConfig,key))
  validate_profile(fields,public_key=self.key.public_key())
  with self.connection() as db:
   db.execute('BEGIN IMMEDIATE');require(not db.execute("SELECT 1 FROM cells WHERE (workspace=? OR json_extract(config,'$.base_url')=?) AND state='active'",(workspace_id,config['base_url'])).fetchone(),'CACHE_CELL_CONFLICT')
   db.execute('INSERT INTO cells(id,workspace,release_id,profile_id,profile_digest,config,service_token_file,control_token_file,container_id,state,expires_at) VALUES(?,?,?,?,?,?,?,?,?,\'active\',?)',(cell_id,workspace_id,pins['release_id'],manifest['profile_id'],digest(config['cache_profile']),json.dumps(config),str(Path(service_token_file).resolve()),str(Path(control_token_file).resolve()),container_id,expires_at))
  return config
 def resolve(self,workspace_id,profile_id=None):
  with self.connection() as db:
   row=db.execute("SELECT * FROM cells WHERE workspace=? AND state='active' AND expires_at>?"+(' AND profile_id=?' if profile_id else ''),(workspace_id,time.time(),profile_id) if profile_id else (workspace_id,time.time())).fetchone()
  require(row is not None,'CACHE_CELL_UNAVAILABLE');value=dict(row)
  require_cache_hardware(attest_container(value));return value
 def acquire(self,config,workspace_id,deadline):
  value=validate_profile(config,public_key=self.key.public_key());require(workspace_id==value['workspace_namespace'],'CACHE_TENANT_DENIED');token=secrets.token_hex(16)
  # Device identity is immutable for an exact container ID. Perform Docker
  # attestation outside the SQLite writer lock, then recheck durable state below.
  self.resolve(workspace_id,value['profile_id'])
  with self.connection() as db:
   db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT * FROM cells WHERE id=?',(value['cell_id'],)).fetchone();require(row and row['state']=='active' and row['expires_at']>time.time() and row['profile_digest']==digest(config.cache_profile),'CACHE_CELL_RETIRED')
   require(db.execute('SELECT count(*) FROM leases WHERE cell_id=? AND expires_at>?',(row['id'],time.time())).fetchone()[0]<config.concurrency,'CACHE_BACKPRESSURE')
   db.execute('INSERT INTO leases VALUES(?,?,?)',(token,row['id'],min(deadline,row['expires_at'])));epoch=row['epoch']
  return Permit(self,row['id'],token,epoch)
 def invalidate(self,workspace_id=None,*,release_id=None,event_id,reason='deletion'):
  require(workspace_id is not None or release_id is not None,'CACHE_SCOPE_REQUIRED');require(isinstance(event_id,str) and 1<=len(event_id)<=240 and isinstance(reason,str) and len(reason)<=64,'CACHE_EVENT');scope=digest({'workspace':workspace_id,'release':release_id,'reason':reason})
  conditions=[];args=[]
  for key,value in [('workspace',workspace_id),('release_id',release_id)]:
   if value is not None:conditions.append(key+'=?');args.append(value)
  with self.connection() as db:
   db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT scope_hash,cell_ids FROM invalidations LEFT JOIN invalidation_cells USING(event_id) WHERE event_id=?',(event_id,)).fetchone()
   if old:
    require(old[0]==scope,'CACHE_EVENT_CONFLICT')
    if old['cell_ids'] is not None:
     ids=json.loads(old['cell_ids']);return {'retired':len(ids),'cell_ids':ids}
   rows=db.execute('SELECT id FROM cells WHERE '+' AND '.join(conditions),args).fetchall()
   db.execute('INSERT OR IGNORE INTO invalidations VALUES(?,?,?)',(event_id,scope,time.time()));db.execute('INSERT INTO invalidation_cells VALUES(?,?)',(event_id,json.dumps([row['id'] for row in rows])))
   db.execute("UPDATE cells SET state='retired',epoch=epoch+1,purge_state=CASE WHEN purge_verified=1 THEN 'done' ELSE 'pending' END WHERE "+' AND '.join(conditions)+" AND state!='retired'",args)
  return {'retired':len(rows),'cell_ids':[row['id'] for row in rows]}
 def status(self,workspace_id=None):
  with self.connection() as db:rows=db.execute('SELECT id,workspace,release_id,profile_id,profile_digest,state,epoch,expires_at,purge_state,error_code,reset_verified,purge_verified,(SELECT count(*) FROM leases l WHERE l.cell_id=cells.id AND l.expires_at>?) AS active_leases FROM cells'+(' WHERE workspace=?' if workspace_id else ''),(time.time(),workspace_id) if workspace_id else (time.time(),)).fetchall()
  return [dict(row) for row in rows]
 async def process_pending(self,*,limit=4,timeout=30,http_factory=None,destroy=None):
  require(type(limit) is int and 1<=limit<=16 and 1<=timeout<=60,'CACHE_MAINTENANCE_LIMIT');now=time.time();results=[]
  with self.connection() as db:expired=db.execute("SELECT id FROM cells WHERE state='active' AND expires_at<=?",(now,)).fetchall()
  for row in expired:
   with self.connection() as db:cell=db.execute('SELECT workspace,release_id FROM cells WHERE id=?',(row['id'],)).fetchone()
   self.invalidate(cell['workspace'],release_id=cell['release_id'],event_id='ttl:'+row['id'],reason='retention')
  for _ in range(limit):
   owner=secrets.token_hex(12)
   with self.connection() as db:
    db.execute('BEGIN IMMEDIATE');row=db.execute("SELECT * FROM cells WHERE state='retired' AND purge_verified=0 AND (purge_state='pending' OR claim_until<?) ORDER BY expires_at LIMIT 1",(time.time(),)).fetchone()
    if not row:break
    db.execute("UPDATE cells SET purge_state='running',owner=?,claim_until=? WHERE id=?",(owner,time.time()+timeout+30,row['id']))
   config=json.loads(row['config']);reset=False;error=None
   try:
    try:
     factory=http_factory or (lambda **kw:httpx.AsyncClient(**kw))
     async with factory(base_url=config['base_url'],headers={'Authorization':'Bearer '+_token(row['control_token_file'])},trust_env=False,follow_redirects=False,timeout=timeout) as client:
      observed=await client.get('/internal/cache/status');data=observed.json();require(observed.status_code==200 and data['cell_id']==row['id'] and data['workspace_namespace']==row['workspace'] and data['pins_sha256']==digest({key:config[key] for key in PINS}) and data['control_code_sha256']==control_code_digest(),'CACHE_RUNTIME_ATTESTATION')
      reply=await client.post('/internal/cache/reset',json={'timeout_seconds':min(timeout,10)});reset=reply.status_code==200 and reply.json().get('reset_verified') is True
      if not reset:error='CACHE_RESET_NOT_VERIFIED'
    except Exception as failure:error=failure.code if isinstance(failure,CacheError) else type(failure).__name__
    # An unavailable/failed native reset must not retain deleted data forever.
    # Destruction still verifies the exact owned container identity and image.
    if destroy is None:await asyncio.to_thread(destroy_container,dict(row))
    else:await destroy(dict(row))
    with self.connection() as db:db.execute("UPDATE cells SET purge_state='done',purge_verified=1,reset_verified=?,error_code=?,owner=NULL,claim_until=NULL WHERE id=? AND owner=?",(int(reset),error,row['id'],owner))
    results.append({'cell_id':row['id'],'destroyed':True,'reset_verified':reset})
   except Exception as failure:
    with self.connection() as db:db.execute("UPDATE cells SET purge_state='pending',error_code=?,owner=NULL,claim_until=NULL WHERE id=? AND owner=?",(failure.code if isinstance(failure,CacheError) else type(failure).__name__,row['id'],owner))
    results.append({'cell_id':row['id'],'destroyed':False,'error_code':failure.code if isinstance(failure,CacheError) else type(failure).__name__})
  return results

def attest_container(row):
 config=json.loads(row['config']);ident=row['container_id'];require(re.fullmatch(r'[a-f0-9]{64}',ident),'CACHE_CONTAINER')
 result=subprocess.run(['docker','inspect',ident],capture_output=True,text=True,timeout=5)
 if result.returncode:
  if 'No such' in result.stderr:return None
  raise CacheError('CACHE_CONTAINER_UNAVAILABLE')
 value=json.loads(result.stdout)[0];labels=value['Config'].get('Labels') or {};require(labels.get('com.tulshe.cache-cell')==row['id'] and value['Id']==ident,'CACHE_CONTAINER_ATTESTATION')
 image=subprocess.run(['docker','image','inspect',value['Image']],capture_output=True,text=True,timeout=5);require(image.returncode==0,'CACHE_IMAGE_ATTESTATION');image_data=json.loads(image.stdout)[0]
 require(value['Image']==config['image_digest'] or any(name.endswith('@'+config['image_digest']) for name in image_data.get('RepoDigests',[])),'CACHE_IMAGE_ATTESTATION');return value
def destroy_container(row):
 config=json.loads(row['config']);extra=config['cache_profile']['manifest'].get('auxiliary_container_ids',[])
 for ident in [row['container_id'],*extra]:
  value=attest_container({**row,'container_id':ident})
  if value is None:continue # Already absent: no process or cache survives.
  subprocess.run(['docker','rm','--force',ident],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
  require(subprocess.run(['docker','inspect',ident],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode!=0,'CACHE_CONTAINER_SURVIVED')
def configured():return DedicatedCacheStore()
