"""Tenant-private deployment of one independently evaluated original CC0 LoRA.

Generic imports and private-corpus training remain disabled. The original public
training provenance is preserved separately from namespace deployment rights.
"""
from __future__ import annotations
import base64, contextlib, fcntl, hashlib, json, os, re, secrets, shutil, socket, stat, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .pipeline import digest, packed, file_digest, TrainingError
from .pretrained import MODEL, REVISION, BASE_DIGEST
from .lineage import LineageStore, _atomic, _initialize_key, _id, scan_safetensors

IMAGE='sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'
PROFILE='cc0-smollm-private-deployment-v1'
from .serving_http import PRIVATE_SOURCES,PUBLIC_SOURCES,LEGACY_PUBLIC_SOURCES,LEGACY_PRIVATE_SOURCES,source_files,source_hashes
CODE=list(PRIVATE_SOURCES)
CORE=list(PUBLIC_SOURCES)
ROOT=Path(__file__).resolve().parents[1]

def require(value,code):
 if not value:raise TrainingError(code,'The private adapter deployment did not satisfy its bounded namespace policy.')
def enabled():return os.getenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED')=='1'
def identifier(value):return isinstance(value,str) and re.fullmatch(r'private-release-[a-f0-9]{24}',value) is not None
def code_digest(folder,*,closed=False):
 try:return digest(source_hashes(folder,private=True,closed=closed))
 except (OSError,ValueError):raise TrainingError('SERVING_CODE_CHANGED','Signed private serving-code snapshot is unavailable') from None
def signed(key,value):return {'algorithm':'Ed25519','manifest':value,'signature':base64.b64encode(key.sign(packed(value))).decode()}
def verify(public,value):
 try:
  require(value['algorithm']=='Ed25519','BAD_SIGNATURE');public.verify(base64.b64decode(value['signature'],validate=True),packed(value['manifest']));return value['manifest']
 except Exception:raise TrainingError('BAD_SIGNATURE','Private serving metadata signature failed') from None
def aad(manifest):return packed({key:manifest[key] for key in ['release_id','workspace_namespace','adapter_sha256']})

class PrivateRegistry:
 def __init__(self,root,*,lineage=None,source_registry=None,image_builder=None):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
  require(not self.root.is_symlink() and not self.root.stat().st_mode&0o077,'PRIVATE_REGISTRY_PERMISSIONS')
  self.key=serialization.load_pem_private_key(_initialize_key(self.root/'.signing-key.pem'),None)
  from .lineage import configured as lineage_store
  from .pretrained_registry import configured as public_registry
  self.lineage=lineage or lineage_store();self.source_registry=source_registry or public_registry()
  self.image_builder=image_builder
 @contextlib.contextmanager
 def locked(self):
  descriptor=os.open(self.root/'.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  with os.fdopen(descriptor,'a+b') as stream:
   fcntl.flock(stream,fcntl.LOCK_EX)
   try:yield
   finally:fcntl.flock(stream,fcntl.LOCK_UN)
 def state(self):
  path=self.root/'state.json'
  return verify(self.key.public_key(),json.loads(path.read_text())) if path.exists() else {'version':1,'events':{},'current':{},'warm':{},'verified':{},'retired':[]}
 def save(self,state):_atomic(self.root/'state.json',packed(signed(self.key,state)))
 def path(self,release):
  require(identifier(release),'INVALID_RELEASE');return self.root/'releases'/release
 def read(self,release,namespace,*,allow_retired=False):
  require(_id(namespace) and namespace!='public-synthetic','PRIVATE_NAMESPACE_REQUIRED')
  folder=self.path(release);manifest=verify(self.key.public_key(),json.loads((folder/'manifest.json').read_text()))
  require(manifest['release_id']==release and manifest['workspace_namespace']==namespace,'TENANT_DENIED')
  require(manifest['profile']==PROFILE and manifest['model_id']==MODEL and manifest['base_checkpoint_digest']==BASE_DIGEST
          and manifest['base_runtime_image_digest']==IMAGE and re.fullmatch(r'sha256:[a-f0-9]{64}',manifest['runtime_image_digest'])
          and manifest['private_runtime_code_digest']==code_digest(folder/'code/ml',closed=True)
          and manifest['runtime_code_digest']==digest({name:file_digest(folder/'code/ml'/name) for name in (LEGACY_PUBLIC_SOURCES if source_files(folder/'code/ml',private=True)==LEGACY_PRIVATE_SOURCES else PUBLIC_SOURCES)}),'PRIVATE_COMPONENT_MISMATCH')
  require(manifest['checkpoint_digest']==digest({k:v for k,v in manifest.items() if k!='checkpoint_digest'}),'PRIVATE_COMPONENT_MISMATCH')
  require(file_digest(folder/'adapter.encrypted')==manifest['adapter_ciphertext_sha256'],'CORRUPT_ARTIFACT')
  if not allow_retired:
   require(enabled(),'PRIVATE_FIXTURE_DISABLED')
   require(release not in self.state()['retired'] and not self.lineage.is_withdrawn(release),'RELEASE_RETIRED')
   require(not self.lineage.is_withdrawn(manifest['source_release_id']),'SOURCE_RELEASE_RETIRED')
   self.lineage.dataset_status(manifest['deployment_rights_dataset_digest'],namespace)
   source=self.source_registry.read(manifest['source_release_id'])
   require(source['adapter_sha256']==manifest['adapter_sha256'] and source['dataset_digest']==manifest['training_dataset_digest'],'SOURCE_RELEASE_CHANGED')
  return manifest
 def assert_allowed(self,release_id,namespace,checkpoint_digest=None):
  manifest=self.read(release_id,namespace)
  require(checkpoint_digest is None or manifest['checkpoint_digest']==checkpoint_digest,'RELEASE_MISMATCH')
  return manifest
 def dependencies(self,release_id,namespace):
  manifest=self.read(release_id,namespace,allow_retired=True);deployment=self.lineage.dependencies(release_id)
  source=self.lineage.dependencies(manifest['source_release_id'])
  return {**deployment,'source_release_id':manifest['source_release_id'],'training_dataset_digest':manifest['training_dataset_digest'],
          'source_ids':sorted(set(deployment.get('source_ids',[])+source.get('source_ids',[]))),
          'account_ids':sorted(set(deployment.get('account_ids',[])+source.get('account_ids',[])))}
 def create_fixture(self,namespace,source_release_id,*,actor_id,event_id,account_id=None):
  require(enabled(),'PRIVATE_FIXTURE_DISABLED');account_id=actor_id if account_id is None else account_id
  require(_id(namespace) and namespace!='public-synthetic' and _id(actor_id) and _id(account_id) and _id(event_id),'PRIVATE_NAMESPACE_REQUIRED')
  require(isinstance(source_release_id,str) and re.fullmatch(r'pretrained-release-[a-f0-9]{16}',source_release_id),'UNQUALIFIED_PRIVATE_SOURCE')
  private_code=code_digest(Path(__file__).parent)
  event=digest({'event_id':event_id});request=digest({'event_id':event_id,'namespace':namespace,'source_release_id':source_release_id,'actor_id':actor_id,'account_id':account_id,'runtime':private_code})
  with self.locked():
   state=self.state();previous=state['events'].get(event)
   if previous:
    require(previous['request_hash']==request,'IDEMPOTENCY_CONFLICT')
    if previous.get('release_id'):return self.read(previous['release_id'],namespace)
   else:
    state['events'][event]={'request_hash':request,'retain_until':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()};self.save(state)
   retain_until=state['events'][event]['retain_until']
   source=self.source_registry.read(source_release_id)
   data=json.loads((ROOT/'ml/fixtures/dataset.json').read_text())
   require(source['workspace_namespace']=='public-synthetic' and source['dataset_digest']==digest(data)
           and source['dataset_license']=='CC0-1.0' and source['evaluation'].get('independently_recomputed') is True,'UNQUALIFIED_PRIVATE_SOURCE')
   adapter=self.source_registry.path(source_release_id)/'adapter.safetensors';raw=adapter.read_bytes()
   scan=scan_safetensors(raw,rank=source['rank'],targets=source['targets'])
   require(scan['sha256']==source['adapter_sha256'] and scan['dtypes']==['F32'],'UNQUALIFIED_PRIVATE_SOURCE')
   grant={**data,'dataset_id':'private-deployment-'+request[:24],'version':'1.0.0','workspace_namespace':namespace,
    'consent_required':True,'consent_granted':True,'retention':'one-day-local-deployment-fixture','deployment_only':True,
    'training_dataset_digest':source['dataset_digest'],'private_training_performed':False}
   source_id='private-source-'+request[:24]
   obj={'object_id':'private-object-'+request[:24],'source_id':source_id,'account_id':account_id,'sha256':digest(data),
    'sample_sha256':[hashlib.sha256(text.encode()).hexdigest() for text in data['train']+data['evaluation']],
    'workspace_namespace':namespace,'region':data['region'],'retain_until':retain_until,
    'license':'CC0-1.0','rights_approved':True,'rights_evidence':'cc0-'+source['dataset_digest'][:24],
    'training_consent':True,'consent_required':True,'consent_evidence':'deployment-fixture-'+request[:24]}
   grant_digest=self.lineage.register_dataset(grant,[obj])
   imported=self.lineage.quarantine_adapter(namespace,adapter,{'schema_version':'1.0.0','workspace_namespace':namespace,
    'dataset_digest':grant_digest,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,'license':'Apache-2.0',
    'rights_evidence':'cc0-'+source['dataset_digest'][:24],'rank':source['rank'],'targets':source['targets'],'adapter_sha256':source['adapter_sha256']})
   record,checked=self.lineage.read_private_import(imported['import_id'],namespace)
   require(checked==raw,'ADAPTER_INTEGRITY')
   ident='private-release-'+digest({'profile':PROFILE,'request':request,'source':source_release_id,'adapter':scan['sha256'],
                                 'grant':grant_digest,'runtime':private_code})[:24]
   target=self.path(ident);target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
   if not target.exists():
    temporary=Path(tempfile.mkdtemp(prefix='private-candidate-',dir=target.parent))
    try:
     key=secrets.token_bytes(32);nonce=secrets.token_bytes(12)
     base={'release_id':ident,'workspace_namespace':namespace,'adapter_sha256':scan['sha256']}
     encrypted=nonce+AESGCM(key).encrypt(nonce,raw,aad(base))
     code=temporary/'code/ml';code.mkdir(parents=True)
     for name in CODE:shutil.copyfile(Path(__file__).with_name(name),code/name)
     require(code_digest(code,closed=True)==private_code,'SERVING_CODE_CHANGED')
     from .launch_private import build_image
     runtime_image=(self.image_builder or build_image)(code,private_code)
     require(isinstance(runtime_image,str) and re.fullmatch(r'sha256:[a-f0-9]{64}',runtime_image),'UNPINNED_PRIVATE_IMAGE')
     require(code_digest(code,closed=True)==private_code,'SERVING_CODE_CHANGED')
     manifest={**base,'schema_version':'1.0.0','profile':PROFILE,'model_id':MODEL,'upstream_revision':REVISION,
      'base_checkpoint_digest':BASE_DIGEST,'source_release_id':source_release_id,'training_checkpoint_digest':source['checkpoint_digest'],
      'training_dataset_digest':source['dataset_digest'],'training_workspace_namespace':'public-synthetic',
      'deployment_rights_dataset_digest':grant_digest,'dataset_digest':grant_digest,'import_id':record['import_id'],
      'private_training_performed':False,'rank':scan['rank'],'targets':scan['targets'],'license':'Apache-2.0','dataset_license':'CC0-1.0',
      'base_runtime_image_digest':IMAGE,'runtime_image_digest':runtime_image,'runtime_code_digest':digest(source_hashes(code)),
      'private_runtime_code_digest':private_code,'adapter_ciphertext_sha256':hashlib.sha256(encrypted).hexdigest(),
      'evaluation':source['evaluation'],'quality_qualified':False,'production_eligible':False}
     manifest['checkpoint_digest']=digest(manifest)
     _atomic(temporary/'adapter.encrypted',encrypted);_atomic(temporary/'model.key',key)
     _atomic(temporary/'state.key',secrets.token_bytes(32));_atomic(temporary/'service.token',secrets.token_hex(32).encode())
     _atomic(temporary/'public-key.pem',self.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
     _atomic(temporary/'manifest.json',packed(signed(self.key,manifest)));os.replace(temporary,target)
    finally:shutil.rmtree(temporary,ignore_errors=True)
   else:manifest=verify(self.key.public_key(),json.loads((target/'manifest.json').read_text()))
   self.lineage.index_private_serving(manifest)
   state['events'][event].update(release_id=ident);self.save(state)
  self.refresh_policy(ident,namespace)
  return self.read(ident,namespace)
 def refresh_policy(self,release,namespace):
  folder=self.path(release);allowed=True
  try:
   manifest=self.read(release,namespace);status=self.lineage.dataset_status(manifest['deployment_rights_dataset_digest'],namespace)
   retain=datetime.fromisoformat(status['retain_until'].replace('Z','+00:00'))
  except Exception:
   allowed=False;manifest=self.read(release,namespace,allow_retired=True);retain=datetime.now(timezone.utc)
  policy={'schema_version':'1.0.0','release_id':release,'workspace_namespace':namespace,'checkpoint_digest':manifest['checkpoint_digest'],
          'allowed':allowed,'expires_at':min(retain,datetime.now(timezone.utc)+timedelta(seconds=60)).isoformat()}
  directory=folder/'policy';directory.mkdir(exist_ok=True,mode=0o700)
  _atomic(directory/'policy.json',packed(signed(self.key,policy)));return allowed
 def warm(self,release,namespace,port,container_id,base_url=None):
  require(type(port) is int and 18210<=port<=18229,'CELL_POLICY');manifest=self.read(release,namespace)
  import httpx,ipaddress
  from urllib.parse import urlsplit
  base_url=base_url or self.state()['warm'].get(release,{}).get('base_url')
  require(isinstance(base_url,str),'PRIVATE_CELL_ORIGIN_REQUIRED');parsed=urlsplit(base_url)
  require(parsed.scheme=='http' and parsed.port==port and not parsed.path and not parsed.query and not parsed.fragment
          and not parsed.username and not parsed.password and any(ipaddress.ip_address(parsed.hostname) in ipaddress.ip_network(cidr) for cidr in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']),'PRIVATE_CELL_ORIGIN_REQUIRED')
  with httpx.Client(timeout=2,trust_env=False,follow_redirects=False) as client:
   response=client.get(base_url+'/healthz',headers={'Authorization':'Bearer '+(self.path(release)/'service.token').read_text().strip()})
  value=response.json();require(response.status_code==200 and value.get('ready') is True
    and all(value.get(key)==manifest[key] for key in ['release_id','workspace_namespace','checkpoint_digest','adapter_sha256','private_runtime_code_digest']),'COLD_CANDIDATE')
  with self.locked():
   state=self.state();state['warm'][release]={'port':port,'container_id':container_id,'workspace_namespace':namespace,'base_url':base_url};self.save(state)
  return value
 def qualify_fixture(self,release_id,namespace,*,event_id):
  """One recorded local probe; an uncertain attempt never launches or infers again."""
  manifest=self.read(release_id,namespace);require(_id(event_id),'PRIVATE_QUALIFICATION_EVENT_REQUIRED')
  event=digest({'qualification_event':event_id});request=digest({'release_id':release_id,'namespace':namespace,'event_id':event_id})
  with self.locked():
   state=self.state();events=state.setdefault('qualifications',{});previous=events.get(event)
   if previous:
    require(previous['request_hash']==request,'IDEMPOTENCY_CONFLICT')
    require(previous['state']=='qualified','PRIVATE_QUALIFICATION_UNCERTAIN')
    return previous['receipt']
   events[event]={'request_hash':request,'release_id':release_id,'workspace_namespace':namespace,'state':'dispatching'};self.save(state)
  try:
   from .launch_private import launch
   from .private_client import verify_fixture
   launch(namespace,release_id)
   receipt=verify_fixture(self,manifest,request_id='private-verify-'+request[:32])
   self.read(release_id,namespace)
   with self.locked():
    state=self.state();require(release_id in state['warm'],'COLD_CANDIDATE')
    state['verified'][release_id]=receipt;state['current'][namespace]=release_id
    state['qualifications'][event].update(state='qualified',receipt=receipt);self.save(state)
   return receipt
  except BaseException as exc:
   with self.locked():
    state=self.state();state['qualifications'][event].update(state='uncertain',error_code=getattr(exc,'code','PRIVATE_QUALIFICATION_UNCERTAIN'));self.save(state)
   raise
 def resolve(self,namespace):
  require(enabled(),'PRIVATE_FIXTURE_DISABLED');state=self.state();release=state['current'].get(namespace)
  if not release:return None
  require(release in state['verified'] and release in state['warm'],'PRIVATE_QUALIFICATION_INCOMPLETE')
  self.refresh_policy(release,namespace);return self.read(release,namespace)
 def snapshot(self):
  state=self.state();items=[]
  for path in sorted((self.root/'releases').glob('private-release-*')):
   try:
    m=verify(self.key.public_key(),json.loads((path/'manifest.json').read_text()))
    items.append({key:m[key] for key in ['release_id','workspace_namespace','source_release_id','training_dataset_digest','deployment_rights_dataset_digest','checkpoint_digest','private_training_performed','quality_qualified','production_eligible']}|{'warm':m['release_id'] in state['warm'],'verified':m['release_id'] in state['verified'],'retired':m['release_id'] in state['retired'] or self.lineage.is_withdrawn(m['release_id'])})
   except Exception:continue
  return {'available':enabled(),'local_only':True,'profile':PROFILE,'releases':items}
 def _rights_valid(self,manifest):
  try:
   require(manifest['release_id'] not in self.state()['retired'] and not self.lineage.is_withdrawn(manifest['release_id']),'RELEASE_RETIRED')
   require(not self.lineage.is_withdrawn(manifest['source_release_id']),'SOURCE_RELEASE_RETIRED')
   self.lineage.dataset_status(manifest['deployment_rights_dataset_digest'],manifest['workspace_namespace'])
   source=self.source_registry.read(manifest['source_release_id'])
   require(source['adapter_sha256']==manifest['adapter_sha256'] and source['dataset_digest']==manifest['training_dataset_digest'],'SOURCE_RELEASE_CHANGED')
   return True
  except (OSError,ValueError):return False
 def _completed_warm(self,state,manifest,row,approved_release_ids=None):
  release=manifest['release_id'];namespace=manifest['workspace_namespace'];warm=state['warm'].get(release,{});receipt=state['verified'].get(release,{})
  return bool((approved_release_ids is None or release in approved_release_ids) and warm.get('container_id')==row['Id'] and warm.get('workspace_namespace')==namespace
   and receipt.get('release_id')==release and receipt.get('workspace_namespace')==namespace
   and all(receipt.get(key) is True for key in ['actual_cpu_output','foreign_namespace_denied','purge_acknowledged']) and self._rights_valid(manifest))
 def _reclaim_orphan(self,manifest,container_id):
  from .launch_private import inspect,attest_owned,remove_owned,orphan_record_matches,network_name
  release=manifest['release_id'];namespace=manifest['workspace_namespace'];state=self.state();old=state.get('orphaned_cells',{}).get(release)
  if old:
   require(orphan_record_matches(self,manifest,old) and old['container_id']==container_id,'PRIVATE_ORPHAN_IDENTITY_CHANGED')
  else:
   row=inspect(container_id);require(row and attest_owned(self,manifest,row),'PRIVATE_CELL_IDENTITY_CHANGED')
   # Use only the deployment grant's dependencies, never the union with the
   # original training source or another grant belonging to the same account.
   dependencies=self.lineage.dependencies(release)
   require(dependencies.get('indexed') is True and dependencies.get('workspace_namespace')==namespace and dependencies.get('dataset_digest')==manifest['deployment_rights_dataset_digest'],'PRIVATE_ORPHAN_DEPENDENCY_CHANGED')
   for source in dependencies['source_ids']:
    self.lineage.withdraw_source(source_id=source,event_id='private-orphan:'+release+':'+source)
   state=self.state();events={key:value for key,value in state.get('qualifications',{}).items() if value.get('release_id')==release and value.get('workspace_namespace')==namespace}
   old={'release_id':release,'workspace_namespace':namespace,'checkpoint_digest':manifest['checkpoint_digest'],'runtime_image_digest':manifest['runtime_image_digest'],
    'custody_root_sha256':hashlib.sha256(str(self.root.resolve()).encode()).hexdigest(),'container_id':container_id,
    'network_id':row['NetworkSettings']['Networks'][network_name(release)]['NetworkID'],'fenced':True,'removed':False,'payloads_purged':False,'network_removed':False,
    'qualification_events':{key:{'previous_state':value.get('state'),'request_hash':value.get('request_hash')} for key,value in events.items()}}
   state.setdefault('orphaned_cells',{})[release]=old
   state['retired']=sorted(set(state['retired']+[release]));state['current']={key:value for key,value in state['current'].items() if value!=release}
   for value in events.values():
    if value.get('state')=='dispatching':value.update(state='uncertain',error_code='PRIVATE_QUALIFICATION_ORPHANED')
   self.save(state)
  self.refresh_policy(release,namespace)
  # Recovery from a crash after removal is bound to the original signed ID.
  row=inspect(container_id);named=inspect('tulshe-'+release)
  require(row is not None or named is None,'PRIVATE_ORPHAN_IDENTITY_CHANGED')
  if row is not None and old.get('network_id') is None:
   require(attest_owned(self,manifest,row),'PRIVATE_CELL_IDENTITY_CHANGED')
   old['network_id']=row['NetworkSettings']['Networks'][network_name(release)]['NetworkID']
   state=self.state();state['orphaned_cells'][release]=old;self.save(state)
  network_removed=remove_owned(self,manifest,container_id,expected_network_id=old.get('network_id'))
  state=self.state();state['orphaned_cells'][release].update(removed=True,network_removed=network_removed);self.save(state)
  from .private_client import purge_store
  purge_store(self,release,namespace,allow_missing=True)
  for event in old['qualification_events'].values():
   request=event.get('request_hash')
   if isinstance(request,str) and re.fullmatch(r'[a-f0-9]{64}',request):purge_store(self,release,namespace,'private-verify-'+request[:32],allow_missing=True)
  state=self.state();state['orphaned_cells'][release]['payloads_purged']=True;self.save(state)
  return release
 def reconcile(self,*,active_release_ids=None,approved_release_ids=None):
  """An explicit active set/callback authorizes orphan scans under this lock.

  The API binds current leases and durable completed receipts to fresh signed
  state under its admin admission lock. None active never scans orphans; None
  approved preserves standalone verified-warm behavior for existing callers.
  """
  retired=[];disabled=[];orphans=[];active_disabled=[]
  with self.locked():
   state=self.state();active=active_release_ids(json.loads(packed(state))) if callable(active_release_ids) else active_release_ids
   require(active is None or isinstance(active,(set,frozenset)) and all(identifier(value) for value in active),'PRIVATE_ACTIVE_RELEASES_REQUIRED')
   approved=approved_release_ids(json.loads(packed(state))) if callable(approved_release_ids) else approved_release_ids
   require(approved is None or isinstance(approved,(set,frozenset)) and all(identifier(value) for value in approved),'PRIVATE_APPROVED_RELEASES_REQUIRED')
   for release,cell in state['warm'].items():
    namespace=cell['workspace_namespace']
    if self.refresh_policy(release,namespace):continue
    manifest=self.read(release,namespace,allow_retired=True);rights_valid=self._rights_valid(manifest)
    current=self.state()
    if not rights_valid:
     current['retired']=sorted(set(current['retired']+[release]));current['current']={key:value for key,value in current['current'].items() if value!=release};retired.append(release)
    else:disabled.append(release)
    self.save(current)
    from .launch_private import stop_owned
    stop_owned(self,release)
   if active is not None:
    from .launch_private import owned_candidates,docker,inspect,orphan_record_matches
    candidates={manifest['release_id']:(manifest,row) for manifest,row in owned_candidates(self)}
    for release,(manifest,row) in candidates.items():
     rights_valid=self._rights_valid(manifest)
     if release in active and rights_valid:
      if not enabled():
       self.refresh_policy(release,manifest['workspace_namespace'])
       if row['State']['Running']:docker(['stop','-t','3',row['Id']],timeout=10)
       active_disabled.append(release)
      continue
     if self._completed_warm(self.state(),manifest,row,approved):continue
     orphans.append(self._reclaim_orphan(manifest,row['Id']))
    # Finish fenced records after crashes during Docker removal or SQLite purge.
    for release,record in self.state().get('orphaned_cells',{}).items():
     if release in candidates or record.get('removed') is True and record.get('payloads_purged') is True and record.get('network_removed') is True:continue
     manifest=self.read(release,record.get('workspace_namespace'),allow_retired=True)
     require(orphan_record_matches(self,manifest,record),'PRIVATE_ORPHAN_IDENTITY_CHANGED')
     orphans.append(self._reclaim_orphan(manifest,record['container_id']))
  return {'retired_releases':retired,'disabled_cells':disabled,'orphaned_releases':sorted(set(orphans)),'active_disabled_cells':active_disabled}

def configured():return PrivateRegistry(os.getenv('TULSHE_PRIVATE_REGISTRY_ROOT',str(ROOT/'.data/private-registry')))

def capabilities(retention_days,workspace_id):
 if not enabled() or not workspace_id:return []
 try:
  registry=configured();manifest=registry.resolve(workspace_id)
  if not manifest:return []
  cell=registry.state()['warm'][manifest['release_id']];registry.warm(manifest['release_id'],workspace_id,cell['port'],cell['container_id'])
 except Exception:return []
 return [{'id':'text-private-smollm','name':'Private SmolLM2 adapter · local proof','label':'Private SmolLM2 adapter · local proof',
  'mode':'text','model_id':MODEL,'route':'trained-private-smollm-cpu','release_id':manifest['release_id'],
  'workspace_namespace':workspace_id,
  'environment_profile':'cpu-private-pretrained-staging','price_credits':20,'available':True,'readiness':'dev_ready','qualified':False,
  'checkpoint_digest':manifest['checkpoint_digest'],'runtime_image_digest':manifest['runtime_image_digest'],'languages':['en'],'inputs':['text'],'outputs':['text'],
  'limits':{'max_input_tokens':1024,'max_input_bytes':896,'max_output_tokens':128},'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':128,'default':32,'title':'Maximum output tokens'}},
  'supports_reference_images':False,'external':False,'paid_only':False,'provider':None,'provider_details':{},'retention_days':min(retention_days,1),
  'license':'Apache-2.0; original training fixture CC0-1.0','price_scope':'Local engineering price; quality and production deployment unqualified.',
  'data_handling_terms':'The selected workspace has an isolated private deployment of an original public CC0 training fixture. No private corpus training or external service is used.',
  'partial_terms':'Stopped or unusable private adapter work releases the hold unless a verified usable result is published within the accepted maximum.'}]
