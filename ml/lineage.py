"""Rights-indexed immutable datasets and namespace-private adapter quarantine.

This control plane never trains or serves private data. Existing public registry
artifacts are touched only by an indexed dependency withdrawal.
"""
import base64,contextlib,fcntl,hashlib,json,math,os,re,secrets,shutil,stat,struct,tempfile
from datetime import datetime,timezone
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .pipeline import digest,packed
from .pretrained import MODEL,BASE_DIGEST

MAX_ADAPTER=64*1024*1024;SHA=re.compile(r'[a-f0-9]{64}');ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}')
class LineageError(ValueError):
 def __init__(self,code):self.code=code;super().__init__('The private training lineage policy rejected this operation.')
def _require(condition,code):
 if not condition:raise LineageError(code)
def _id(value):return isinstance(value,str) and ID.fullmatch(value) is not None
def _now():return datetime.now(timezone.utc)
def _date(value):
 try:
  result=datetime.fromisoformat(value.replace('Z','+00:00'));_require(result.tzinfo is not None,'RETENTION_REQUIRED');return result.astimezone(timezone.utc)
 except (ValueError,TypeError,AttributeError):raise LineageError('RETENTION_REQUIRED') from None
def _json_pairs(items):
 result={}
 for key,value in items:
  _require(key not in result,'DUPLICATE_FIELD');result[key]=value
 return result
def _atomic(path,data):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);temporary=path.with_name(path.name+'.'+secrets.token_hex(8))
 fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 try:
  with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
  os.replace(temporary,path)
  directory=os.open(path.parent,os.O_DIRECTORY)
  try:os.fsync(directory)
  finally:os.close(directory)
 finally:temporary.unlink(missing_ok=True)
def _initialize_key(path,length=None):
 if not path.exists():
  value=os.urandom(length) if length else Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
  temporary=path.with_name(path.name+'.'+secrets.token_hex(8));fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  try:
   with os.fdopen(fd,'wb') as stream:stream.write(value)
   try:os.link(temporary,path)
   except FileExistsError:pass
  finally:temporary.unlink(missing_ok=True)
 _require(not path.is_symlink() and not path.stat().st_mode&0o077,'KEY_PERMISSIONS')
 return path.read_bytes()

def scan_safetensors(data,*,rank,targets):
 """Parse only bounded JSON and primitive float bytes; never unpickle/load code."""
 _require(type(rank) is int and 1<=rank<=8 and isinstance(targets,list) and targets and all(isinstance(t,str) for t in targets),'ADAPTER_LIMIT')
 _require(isinstance(data,bytes) and 8<len(data)<=MAX_ADAPTER,'ADAPTER_SIZE')
 length=struct.unpack('<Q',data[:8])[0];_require(2<=length<=1048576 and 8+length<len(data),'SAFETENSORS_HEADER')
 try:header=json.loads(data[8:8+length],object_pairs_hook=_json_pairs)
 except (ValueError,UnicodeError):raise LineageError('SAFETENSORS_HEADER') from None
 _require(isinstance(header,dict) and 1<=len(header)<=129,'TENSOR_LIMIT')
 metadata=header.pop('__metadata__',{})
 _require(isinstance(metadata,dict) and len(packed(metadata))<=4096 and all(isinstance(k,str) and isinstance(v,str) for k,v in metadata.items()),'UNSAFE_METADATA')
 payload=memoryview(data)[8+length:];ranges=[];pairs={};parameters=0;dtypes=set()
 for name,tensor in header.items():
  match=re.fullmatch(r'(model\.layers\.[0-9]{1,2}\.self_attn\.(?:q_proj|v_proj))\.lora_([AB])(?:\.weight)?',name)
  _require(match is not None and match[1] in targets,'UNAPPROVED_TARGET')
  _require(isinstance(tensor,dict) and set(tensor)=={'dtype','shape','data_offsets'},'TENSOR_SCHEMA')
  dtype=tensor['dtype'];shape=tensor['shape'];offset=tensor['data_offsets'];width={'F32':4,'F16':2,'BF16':2}.get(dtype)
  _require(width and isinstance(shape,list) and len(shape)==2 and all(type(v) is int and 1<=v<=8192 for v in shape),'TENSOR_SHAPE')
  _require(shape[0 if match[2]=='A' else 1]==rank,'ADAPTER_RANK')
  # Exact geometry of the immutable SmolLM2-135M base revision: 30 layers,
  # hidden 576, nine query heads / three KV heads of width 64.
  layer=int(match[1].split('.')[2]);output_width=576 if match[1].endswith('q_proj') else 192
  _require(layer<30 and shape==([rank,576] if match[2]=='A' else [output_width,rank]),'BASE_TENSOR_GEOMETRY')
  _require(isinstance(offset,list) and len(offset)==2 and all(type(v) is int for v in offset) and 0<=offset[0]<offset[1]<=len(payload) and offset[1]-offset[0]==math.prod(shape)*width,'TENSOR_OFFSETS')
  identity=(match[1],match[2]);_require(identity not in pairs,'DUPLICATE_TARGET');pairs[identity]=shape
  block=payload[offset[0]:offset[1]]
  if dtype in {'F32','F16'}:_require(all(math.isfinite(v[0]) for v in struct.iter_unpack('<f' if dtype=='F32' else '<e',block)),'NONFINITE_TENSOR')
  else:_require(all(value[0]&0x7f80!=0x7f80 for value in struct.iter_unpack('<H',block)),'NONFINITE_TENSOR')
  ranges.append(tuple(offset));parameters+=math.prod(shape);dtypes.add(dtype)
 _require(len(pairs)==len(targets)*2 and all((target,kind) in pairs for target in targets for kind in ['A','B']),'MISSING_TARGET')
 cursor=0
 for start,end in sorted(ranges):_require(start==cursor,'TENSOR_OVERLAP_OR_GAP');cursor=end
 _require(cursor==len(payload),'TRAILING_PAYLOAD')
 return {'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'tensor_count':len(pairs),'parameters':parameters,'dtypes':sorted(dtypes),'rank':rank,'targets':sorted(targets),'scanner':'bounded-safetensors-v1'}

class LineageStore:
 def __init__(self,root):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
  _require(not self.root.is_symlink() and not self.root.stat().st_mode&0o077,'INDEX_PERMISSIONS')
  self.key=serialization.load_pem_private_key(_initialize_key(self.root/'.signing-key.pem'),None)
  self.encryption_key=_initialize_key(self.root/'.encryption-key',32)
 @contextlib.contextmanager
 def locked(self):
  descriptor=os.open(self.root/'.lineage-lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  with os.fdopen(descriptor,'a+b') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX)
   try:yield
   finally:fcntl.flock(lock,fcntl.LOCK_UN)
 def _signed(self,value):return {'algorithm':'Ed25519','manifest':value,'signature':base64.b64encode(self.key.sign(packed(value))).decode()}
 def _verify(self,value):
  try:
   _require(value['algorithm']=='Ed25519','INDEX_SIGNATURE');self.key.public_key().verify(base64.b64decode(value['signature'],validate=True),packed(value['manifest']));return value['manifest']
  except Exception:raise LineageError('INDEX_SIGNATURE') from None
 def _state(self):
  path=self.root/'index.json'
  return self._verify(json.loads(path.read_text())) if path.exists() else {'version':1,'datasets':{},'objects':{},'sources':{},'releases':{},'withdrawals':{},'source_tombstones':[],'account_tombstones':[],'pending':[],'applied':{}}
 def _save(self,state):_atomic(self.root/'index.json',packed(self._signed(state)))
 def _adapter_bytes(self,folder,namespace,ident):
  try:
   path=folder/'adapter.encrypted';_require(28<path.stat().st_size<=MAX_ADAPTER+28,'ADAPTER_INTEGRITY');encrypted=path.read_bytes()
   return AESGCM(self.encryption_key).decrypt(encrypted[:12],encrypted[12:],packed({'namespace':namespace,'import_id':ident}))
  except Exception:raise LineageError('ADAPTER_INTEGRITY') from None
 def _objects(self,manifest,objects,now):
  _require(isinstance(manifest,dict) and manifest.get('purpose')=='training' and manifest.get('rights_approved') is True and manifest.get('revoked') is not True and _id(manifest.get('dataset_id')) and _id(manifest.get('workspace_namespace')) and isinstance(manifest.get('license'),str) and 1<=len(manifest['license'])<=100 and isinstance(manifest.get('retention'),str) and manifest['retention'],'DATASET_POLICY')
  namespace=manifest['workspace_namespace'];private=namespace!='public-synthetic'
  _require(isinstance(objects,list) and 1<=len(objects)<=256,'OBJECT_LIMIT')
  samples=manifest.get('train',[])+manifest.get('evaluation',[])
  _require(samples and all(isinstance(value,str) and 0<len(value.encode())<=4096 for value in samples) and len(samples)<=256,'DATASET_SAMPLE_LIMIT')
  expected={hashlib.sha256(text.encode()).hexdigest() for text in samples};_require(len(expected)==len(samples),'SAMPLE_PROVENANCE');seen=set();identities=set();result=[]
  _require(type(manifest.get('consent_required')) is bool and type(manifest.get('consent_granted')) is bool,'CONSENT_REQUIRED')
  if manifest['consent_required']:_require(manifest['consent_granted'] is True,'CONSENT_REQUIRED')
  region=manifest.get('region');_require(isinstance(region,str) and region==os.getenv('TULSHE_LINEAGE_REGION','us'),'REGION_DENIED')
  fields={'object_id','source_id','account_id','sha256','sample_sha256','workspace_namespace','region','retain_until','license','rights_approved','rights_evidence','training_consent','consent_required','consent_evidence'}
  for item in objects:
   _require(isinstance(item,dict) and set(item)==fields,'OBJECT_SCHEMA')
   _require(_id(item['object_id']) and item['object_id'] not in identities and _id(item['source_id']) and (item['account_id'] is None and not private or _id(item['account_id'])),'SOURCE_IDENTITY')
   _require(isinstance(item['sha256'],str) and SHA.fullmatch(item['sha256']) and item['workspace_namespace']==namespace and item['region']==region,'OBJECT_SCOPE')
   _require(item['rights_approved'] is True and isinstance(item['license'],str) and 0<len(item['license'])<=100 and _id(item['rights_evidence']),'RIGHTS_REQUIRED')
   _require(type(item['consent_required']) is bool and type(item['training_consent']) is bool,'CONSENT_REQUIRED')
   if private or item['consent_required'] or manifest['consent_required']:_require(item['training_consent'] is True and _id(item['consent_evidence']),'CONSENT_REQUIRED')
   else:_require(item['consent_evidence'] is None or _id(item['consent_evidence']),'CONSENT_REQUIRED')
   _require(_date(item['retain_until'])>now,'RETENTION_EXPIRED')
   values=item['sample_sha256'];_require(isinstance(values,list) and values and all(isinstance(value,str) and value in expected for value in values) and len(values)==len(set(values)) and not seen.intersection(values),'SAMPLE_PROVENANCE')
   seen.update(values);identities.add(item['object_id']);result.append(json.loads(json.dumps(item)))
  _require(seen==expected,'SAMPLE_PROVENANCE')
  return sorted(result,key=lambda item:item['object_id'])
 def register_dataset(self,manifest,objects):
  canonical=self._objects(manifest,objects,_now());ident=digest(manifest)
  record={'dataset_digest':ident,'dataset_id':manifest['dataset_id'],'workspace_namespace':manifest['workspace_namespace'],'region':manifest['region'],'objects':canonical,'retired':False}
  with self.locked():
   state=self._state();_require(not any(o['source_id'] in state['source_tombstones'] or o['account_id'] in state['account_tombstones'] for o in canonical),'SOURCE_WITHDRAWN')
   for item in canonical:
    identity={key:item[key] for key in ['object_id','source_id','account_id','sha256','workspace_namespace','region']};key=digest({'namespace':item['workspace_namespace'],'object_id':item['object_id']})
    source={'account_id':item['account_id'],'workspace_namespace':item['workspace_namespace']}
    _require(key not in state['objects'] or state['objects'][key]==identity,'IMMUTABLE_OBJECT')
    _require(item['source_id'] not in state['sources'] or state['sources'][item['source_id']]==source,'IMMUTABLE_SOURCE')
    state['objects'][key]=identity;state['sources'][item['source_id']]=source
   previous=state['datasets'].get(ident)
   if previous:_require(previous==record,'IMMUTABLE_DATASET')
   else:state['datasets'][ident]=record;self._save(state)
  return ident
 def index_release(self,registry,release_id,dataset_digest,namespace):
  manifest=registry.read(release_id)
  _require(manifest.get('release_id')==release_id and manifest.get('dataset_digest')==dataset_digest and manifest.get('workspace_namespace')==namespace,'RELEASE_PROVENANCE')
  with self.locked():
   state=self._state();dataset=state['datasets'].get(dataset_digest);_require(dataset and not dataset['retired'] and dataset['workspace_namespace']==namespace,'DATASET_UNAVAILABLE')
   record={'dataset_digest':dataset_digest,'workspace_namespace':namespace,'manifest_digest':digest(manifest),'registry_kind':'pretrained-signed','retired':False}
   _require(release_id not in state['releases'] or state['releases'][release_id]==record,'IMMUTABLE_RELEASE')
   state['releases'][release_id]=record;self._save(state)
  return self.dependencies(release_id)
 def dependencies(self,release_id):
  state=self._state();release=state['releases'].get(release_id)
  if not release:return {'release_id':release_id,'indexed':False,'dataset_digest':None,'workspace_namespace':None,'source_ids':[],'account_ids':[]}
  dataset=state['datasets'][release['dataset_digest']]
  return {'release_id':release_id,'indexed':True,'dataset_digest':release['dataset_digest'],'workspace_namespace':release['workspace_namespace'],'source_ids':sorted({o['source_id'] for o in dataset['objects']}),'account_ids':sorted({o['account_id'] for o in dataset['objects'] if o['account_id'] is not None})}
 def is_withdrawn(self,release_id):
  state=self._state();release=state['releases'].get(release_id)
  if not release:return False
  dataset=state['datasets'][release['dataset_digest']]
  return bool(release['retired'] or dataset['retired'] or any(_date(o['retain_until'])<=_now() or o['source_id'] in state['source_tombstones'] or o['account_id'] in state['account_tombstones'] for o in dataset['objects']))
 def _withdraw(self,kind,subject,event_id):
  _require(_id(subject) and isinstance(event_id,str) and 1<=len(event_id)<=240,'WITHDRAWAL_IDENTITY')
  with self.locked():
   state=self._state();key=hashlib.sha256(event_id.encode()).hexdigest();prior=state['withdrawals'].get(key)
   if prior:_require(prior['kind']==kind and prior['subject_id']==subject,'WITHDRAWAL_COLLISION');return prior
   tombstones=state['source_tombstones' if kind=='source' else 'account_tombstones'];tombstones[:]=sorted(set(tombstones+[subject]));field='source_id' if kind=='source' else 'account_id'
   affected=[]
   for ident,dataset in state['datasets'].items():
    if any(item[field]==subject for item in dataset['objects']):dataset['retired']=True;affected.append(ident)
   for release in state['releases'].values():
    if release['dataset_digest'] in affected:release['retired']=True
   state['pending']=sorted(set(state['pending']+affected));result={'kind':kind,'subject_id':subject,'affected_dataset_digests':sorted(affected)};state['withdrawals'][key]=result;self._save(state)
  return result
 def withdraw_source(self,*,source_id,account_id=None,event_id):return self._withdraw('source',source_id,event_id)
 def withdraw_account(self,account_id,*,event_id):return self._withdraw('account',account_id,event_id)
 def expire(self,now=None):
  now=_date(now) if isinstance(now,str) else now or _now()
  sources=sorted({o['source_id'] for dataset in self._state()['datasets'].values() for o in dataset['objects'] if _date(o['retain_until'])<=now})
  return [self.withdraw_source(source_id=source,event_id='retention:'+source) for source in sources]
 def retired_release_ids(self):
  state=self._state()
  return sorted({ident for ident,release in state['releases'].items() if release['retired']}|{ident for values in state['applied'].values() for ident in values})
 def apply_withdrawals(self,registry):
  retired=[]
  for ident in list(self._state()['pending']):
   # Index tombstones are immediate; failed registry work remains pending.
   releases=registry.retire_dataset(ident)
   with self.locked():
    state=self._state();state['pending']=[value for value in state['pending'] if value!=ident];state['applied'][ident]=sorted(set(state['applied'].get(ident,[])+releases));self._save(state);retired+=state['applied'][ident]
  return {'retired_releases':sorted(set(retired)),'pending':self._state()['pending']}
 def quarantine_adapter(self,namespace,path,manifest):
  _require(_id(namespace) and namespace!='public-synthetic','PRIVATE_NAMESPACE_REQUIRED');path=Path(path)
  _require(path.suffix=='.safetensors' and not path.is_symlink(),'UNSAFE_FORMAT')
  descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(descriptor,'rb') as source:
   info=os.fstat(source.fileno());_require(stat.S_ISREG(info.st_mode) and 0<info.st_size<=MAX_ADAPTER,'ADAPTER_SIZE');data=source.read(MAX_ADAPTER+1)
  fields={'schema_version','workspace_namespace','dataset_digest','model_id','base_checkpoint_digest','license','rights_evidence','rank','targets','adapter_sha256'}
  _require(isinstance(manifest,dict) and set(manifest)==fields and manifest['schema_version']=='1.0.0' and manifest['workspace_namespace']==namespace,'IMPORT_MANIFEST')
  _require(manifest['model_id']==MODEL and manifest['base_checkpoint_digest']==BASE_DIGEST and _id(manifest['rights_evidence']) and isinstance(manifest['license'],str) and 0<len(manifest['license'])<=100,'BASE_OR_RIGHTS_DENIED')
  _require(type(manifest['rank']) is int and 1<=manifest['rank']<=8 and isinstance(manifest['targets'],list) and 1<=len(manifest['targets'])<=64 and len(set(manifest['targets']))==len(manifest['targets']) and all(isinstance(t,str) and re.fullmatch(r'model\.layers\.[0-9]{1,2}\.self_attn\.(q_proj|v_proj)',t) for t in manifest['targets']),'ADAPTER_LIMIT')
  scanned=scan_safetensors(data,rank=manifest['rank'],targets=manifest['targets']);_require(scanned['sha256']==manifest['adapter_sha256'],'ADAPTER_INTEGRITY')
  with self.locked():
   state=self._state();dataset=state['datasets'].get(manifest['dataset_digest']);_require(dataset and dataset['workspace_namespace']==namespace and not dataset['retired'] and all(_date(o['retain_until'])>_now() for o in dataset['objects']),'DATASET_UNAVAILABLE')
   ident='private-import-'+digest(manifest)[:24];folder=self.root/'private'/hashlib.sha256(namespace.encode()).hexdigest()/ident
   if folder.exists():
    previous=self._verify(json.loads((folder/'manifest.json').read_text()));_require(previous['original_manifest']==manifest and previous['scan']==scanned and hashlib.sha256(self._adapter_bytes(folder,namespace,ident)).hexdigest()==scanned['sha256'],'ADAPTER_INTEGRITY');return previous
   (self.root/'private').mkdir(exist_ok=True,mode=0o700);folder.parent.mkdir(exist_ok=True,mode=0o700);temporary=Path(tempfile.mkdtemp(prefix='candidate-',dir=folder.parent))
   try:
    nonce=os.urandom(12);encrypted=AESGCM(self.encryption_key).encrypt(nonce,data,packed({'namespace':namespace,'import_id':ident}))
    _atomic(temporary/'adapter.encrypted',nonce+encrypted);record={'import_id':ident,'workspace_namespace':namespace,'dataset_digest':manifest['dataset_digest'],'original_manifest':manifest,'scan':scanned,'state':'quarantined','production_eligible':False}
    _atomic(temporary/'manifest.json',packed(self._signed(record)));os.replace(temporary,folder)
   finally:shutil.rmtree(temporary,ignore_errors=True)
  return record
 def promote_private(self,import_id,namespace,*,approved=False):
  _require(os.getenv('TULSHE_PRIVATE_ADAPTER_PROMOTION')=='1' and approved is True,'PRIVATE_PROMOTION_DISABLED')
  _require(_id(namespace) and namespace!='public-synthetic' and re.fullmatch(r'private-import-[a-f0-9]{24}',str(import_id)),'PRIVATE_NAMESPACE_REQUIRED')
  folder=self.root/'private'/hashlib.sha256(namespace.encode()).hexdigest()/import_id
  _require(folder.is_dir(),'TENANT_DENIED')
  with self.locked():
   record=self._verify(json.loads((folder/'manifest.json').read_text()));_require(record['workspace_namespace']==namespace,'TENANT_DENIED')
   state=self._state();dataset=state['datasets'][record['dataset_digest']];_require(not dataset['retired'] and all(_date(o['retain_until'])>_now() for o in dataset['objects']),'DATASET_UNAVAILABLE')
   data=self._adapter_bytes(folder,namespace,import_id)
   scan=scan_safetensors(data,rank=record['scan']['rank'],targets=record['scan']['targets']);_require(scan==record['scan'],'ADAPTER_INTEGRITY')
   ident='private-release-'+digest(record)[:24];release={'release_id':ident,'workspace_namespace':namespace,'dataset_digest':record['dataset_digest'],'import_id':import_id,'adapter_sha256':scan['sha256'],'runtime_qualified':False,'production_eligible':False,'serve_enabled':False}
   _atomic(folder/'release.json',packed(self._signed(release)));state['releases'][ident]={'dataset_digest':record['dataset_digest'],'workspace_namespace':namespace,'manifest_digest':digest(release),'registry_kind':'private-quarantined','retired':False};self._save(state)
  return release

 def read_private_import(self,import_id,namespace):
  """Host-only custody export for an independently qualified serving profile.

  Reading does not promote a generic import or enable serving. Callers still
  need their own exact runtime/evaluation policy; no key is exported.
  """
  _require(_id(namespace) and namespace!='public-synthetic' and re.fullmatch(r'private-import-[a-f0-9]{24}',str(import_id)),'PRIVATE_NAMESPACE_REQUIRED')
  folder=self.root/'private'/hashlib.sha256(namespace.encode()).hexdigest()/import_id
  with self.locked():
   _require(folder.is_dir(),'TENANT_DENIED');record=self._verify(json.loads((folder/'manifest.json').read_text()))
   _require(record['workspace_namespace']==namespace,'TENANT_DENIED')
   self.dataset_status(record['dataset_digest'],namespace)
   data=self._adapter_bytes(folder,namespace,import_id)
   _require(scan_safetensors(data,rank=record['scan']['rank'],targets=record['scan']['targets'])==record['scan'],'ADAPTER_INTEGRITY')
   return record,data

 def dataset_status(self,dataset_digest,namespace):
  state=self._state();dataset=state['datasets'].get(dataset_digest)
  _require(dataset and dataset['workspace_namespace']==namespace,'TENANT_DENIED')
  _require(not dataset['retired'] and all(_date(o['retain_until'])>_now() and o['source_id'] not in state['source_tombstones'] and o['account_id'] not in state['account_tombstones'] for o in dataset['objects']),'DATASET_UNAVAILABLE')
  return {'dataset_digest':dataset_digest,'workspace_namespace':namespace,'retain_until':min(o['retain_until'] for o in dataset['objects']),
    'source_ids':sorted({o['source_id'] for o in dataset['objects']}),'account_ids':sorted({o['account_id'] for o in dataset['objects'] if o['account_id'] is not None})}

 def index_private_serving(self,manifest):
  """Index a host-signed serving grant without promoting its source import."""
  ident=manifest.get('release_id');namespace=manifest.get('workspace_namespace');dataset_digest=manifest.get('deployment_rights_dataset_digest')
  _require(re.fullmatch(r'private-release-[a-f0-9]{24}',str(ident)) and _id(namespace) and namespace!='public-synthetic','PRIVATE_NAMESPACE_REQUIRED')
  with self.locked():
   self.dataset_status(dataset_digest,namespace)
   state=self._state();record={'dataset_digest':dataset_digest,'workspace_namespace':namespace,'manifest_digest':digest(manifest),'registry_kind':'private-serving-signed','retired':False}
   _require(ident not in state['releases'] or state['releases'][ident]==record,'IMMUTABLE_RELEASE')
   state['releases'][ident]=record;self._save(state)
  return self.dependencies(ident)

def configured():return LineageStore(os.getenv('TULSHE_LINEAGE_ROOT',str(Path(__file__).resolve().parents[1]/'.data/lineage')))
