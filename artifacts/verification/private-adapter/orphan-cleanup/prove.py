"""Real idle CPU control proof; no Torch, model inference, GPU or external call.

Run from project root: .venv/bin/python artifacts/verification/private-adapter/orphan-cleanup/prove.py
The immutable private image runs an inert stdlib listener, never the model server.
It creates only isolated custody and exact owned private networks/containers.
"""
import argparse,base64,fcntl,hashlib,ipaddress,json,os,secrets,sqlite3,subprocess,sys,time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4];sys.path.insert(0,str(ROOT))
from ml.pipeline import digest,file_digest,packed,TrainingError
from ml.private_registry import configured,code_digest,CODE
from ml.pretrained_registry import configured as public_registry
from ml.launch_private import docker,inspect,inspect_network,network_name,attest_owned,LABEL
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LISTENER="""from http.server import BaseHTTPRequestHandler,HTTPServer
import json,sys
class H(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  body=json.dumps({'idle_cleanup_fixture':True,'torch_loaded':'torch' in sys.modules}).encode()
  self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
HTTPServer(('0.0.0.0',18210),H).serve_forever()
"""

def check(value,message):
 if not value:raise RuntimeError(message)

def free_proof_subnets():
 routes=json.loads(subprocess.check_output(['ip','-j','route','show'],text=True));occupied=[]
 for route in routes:
  if route.get('dst') not in {None,'default'}:occupied.append(ipaddress.ip_network(route['dst'],strict=False))
 names=subprocess.check_output(['docker','network','ls','-q'],text=True).split()
 for network in json.loads(subprocess.check_output(['docker','network','inspect',*names],text=True)):
  for config in network.get('IPAM',{}).get('Config') or []:
   if config.get('Subnet'):occupied.append(ipaddress.ip_network(config['Subnet'],strict=False))
 chosen=[]
 for candidate in ipaddress.ip_network('10.253.240.0/24').subnets(new_prefix=29):
  if not any(candidate.version==other.version and candidate.overlaps(other) for other in occupied):chosen.append(str(candidate));occupied.append(candidate)
  if len(chosen)==2:return chosen
 raise RuntimeError('The bounded proof subnet pool overlaps existing host/network routes')

def launch_idle(registry,manifest,subnet):
 release=manifest['release_id'];folder=registry.path(release);state=registry.root/'cells'/release;state.mkdir(parents=True,exist_ok=True,mode=0o700)
 name=network_name(release);network_args=['network','create','--internal']
 if subnet:network_args+=['--subnet',subnet]
 docker([*network_args,'--label',LABEL+'='+release,name])
 base=Path(os.getenv('TULSHE_TRAINING_BASE_PATH','/raid/arup/.cache/tulshe-models/SmolLM2-135M')).resolve()
 args=['run','-d','--name','tulshe-'+release,'--label',LABEL+'='+release,'--label','com.tulshe.private-namespace='+hashlib.sha256(manifest['workspace_namespace'].encode()).hexdigest(),
  '--network',name,'--dns','127.0.0.1','--read-only','--user',f'{os.getuid()}:{os.getgid()}','--cap-drop','ALL','--security-opt','no-new-privileges',
  '--cpus','2','--memory','3g','--memory-swap','3g','--pids-limit','128','--tmpfs',f'/tmp:rw,nosuid,nodev,size=64m,uid={os.getuid()},gid={os.getgid()},mode=0700',
  '-e','NVIDIA_VISIBLE_DEVICES=void','-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1','-e','PYTHONDONTWRITEBYTECODE=1']
 for source,target,readonly in [(base,'/model',True),(folder,'/release',True),(folder/'policy','/policy',True),(state,'/state',False)]:args+=['-v',str(source)+':'+target+(':ro' if readonly else '')]
 args+=['--entrypoint','/usr/bin/python3',manifest['runtime_image_digest'],'-c',LISTENER]
 ident=docker(args).strip();row=inspect(ident);check(attest_owned(registry,manifest,row),'Idle cell did not attest to its exact custody root')
 address=row['NetworkSettings']['Networks'][name]['IPAddress'];origin=f'http://{address}:18210'
 import httpx
 with httpx.Client(timeout=1,trust_env=False) as client:
  deadline=time.monotonic()+10
  while True:
   try:
    response=client.get(origin);value=response.json()
    if response.status_code==200 and value=={'idle_cleanup_fixture':True,'torch_loaded':False}:break
   except httpx.HTTPError:pass
   if time.monotonic()>deadline:raise RuntimeError('Idle listener startup deadline exceeded')
   time.sleep(.1)
 return ident

def main(*,proof_subnets=False):
 os.umask(0o077);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
 folder=ROOT/'.data/private-orphan-proof'/stamp;folder.mkdir(parents=True,mode=0o700)
 os.environ.update(TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED='1',TULSHE_PRIVATE_REGISTRY_ROOT=str(folder/'registry'),TULSHE_LINEAGE_ROOT=str(folder/'lineage'))
 registry=configured();public=public_registry();source=public.read(public.state()['current']);public_before=digest(public.state());runtime_before=code_digest(ROOT/'ml')
 files=[Path(__file__).resolve(),*[ROOT/'ml'/name for name in ['private_registry.py','launch_private.py','private_client.py',*CODE]]]
 source_before={str(path.relative_to(ROOT)):file_digest(path) for path in files}
 namespace='orphan-proof-'+stamp;account='orphan-owner-'+stamp;manifests=[]
 report={'scope':'Actual isolated CPU Docker control, internal listener-port reuse and encrypted receipt erasure. Idle stdlib HTTP listeners in the unchanged immutable private image; no Torch/model loading or inference, no GPU, no external source/service calls.',
  'model_inference_calls':0,'model_generation_calls':0,'private_training_performed':False,'production_qualified':False,'passed':False}
 try:
  for suffix in ['orphan','active']:
   manifest=registry.create_fixture(namespace,source['release_id'],actor_id='local-orphan-proof-staff',account_id=account,event_id=stamp+'-'+suffix);manifests.append(manifest)
   event_id='action-'+stamp+'-'+suffix;event=digest({'qualification_event':event_id});request=digest({'release_id':manifest['release_id'],'namespace':namespace,'event_id':event_id})
   with registry.locked():
    state=registry.state();state.setdefault('qualifications',{})[event]={'request_hash':request,'release_id':manifest['release_id'],'workspace_namespace':namespace,'state':'dispatching'};registry.save(state)
   manifest['_proof_event']=event;manifest['_proof_action']=event_id
  subnets=free_proof_subnets() if proof_subnets else [None,None];report['proof_only_nonoverlapping_subnets']=subnets if proof_subnets else None
  report['ordinary_production_network_allocation']=not proof_subnets
  orphan,active=manifests;orphan_id=launch_idle(registry,orphan,subnets[0]);active_id=launch_idle(registry,active,subnets[1])
  check(registry.state()['warm']=={},'Pre-warm crash fixture unexpectedly wrote warm state')
  report['simultaneous_same_port']=18210;report['independent_internal_networks']=True;report['pre_warm_commit_crash_simulated']=True
  store=registry.root/'cells'/orphan['release_id']/'attempts.sqlite';nonce=os.urandom(12)
  context=packed({'namespace':namespace,'release_id':orphan['release_id'],'request_id':'synthetic-orphan-attempt'})
  encrypted=base64.b64encode(nonce+AESGCM((registry.path(orphan['release_id'])/'state.key').read_bytes()).encrypt(nonce,b'original synthetic custody-erasure fixture; no inference',context)).decode()
  with sqlite3.connect(store) as db:
   db.execute('CREATE TABLE attempts(request_id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,body_hash TEXT NOT NULL,state TEXT NOT NULL,response TEXT,created_at REAL NOT NULL)')
   db.execute("INSERT INTO attempts VALUES(?,?,?,'completed',?,0)",('synthetic-orphan-attempt',namespace,'synthetic-body-hash',encrypted))
   db.execute("INSERT INTO attempts VALUES('foreign-attempt','foreign-synthetic-workspace','synthetic','completed','foreign-synthetic-marker',0)")
  def protected(state):
   descriptor=os.open(registry.root/'.lock',os.O_RDWR)
   try:
    try:fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:report['callback_under_actual_lock']=True
    else:raise RuntimeError('Active callback ran outside registry lock')
   finally:os.close(descriptor)
   intent=state['qualifications'][active['_proof_event']]
   check(intent['release_id']==active['release_id'] and intent['workspace_namespace']==namespace,'Live action binding changed')
   return frozenset({intent['release_id']})
  first=registry.reconcile(active_release_ids=protected);report['first_cleanup']=first
  check(first['orphaned_releases']==[orphan['release_id']] and inspect(orphan_id) is None,'Pre-warm orphan was not reclaimed')
  check(inspect_network(network_name(orphan['release_id'])) is None,'Orphan private network survived')
  check(inspect(active_id)['State']['Running'] and registry.read(active['release_id'],namespace),'Same-account active deployment was affected')
  report['same_workspace_account_active_deployment_preserved']=True
  intent=registry.state()['qualifications'][orphan['_proof_event']];check(intent['state']=='uncertain' and intent['error_code']=='PRIVATE_QUALIFICATION_ORPHANED','Orphan intent did not retain an uncertain outcome')
  record=registry.state()['orphaned_cells'][orphan['release_id']];check(record['qualification_events'][orphan['_proof_event']]['previous_state']=='dispatching','Prior state was lost')
  report['uncertain_intent_and_prior_state_preserved']=True
  try:registry.qualify_fixture(orphan['release_id'],namespace,event_id=orphan['_proof_action'])
  except TrainingError:report['automatic_qualification_retry_denied']=True
  else:raise RuntimeError('An orphan qualification was repeated')
  again=registry.reconcile(active_release_ids=protected);check(again['orphaned_releases']==[],'Cleanup was not idempotent');report['idempotent_cleanup']=True
  with sqlite3.connect(store) as db:
   check(db.execute("SELECT state,response FROM attempts WHERE request_id='synthetic-orphan-attempt'").fetchone()==('purged',None),'Own encrypted payload survived')
   check(db.execute("SELECT response FROM attempts WHERE request_id='foreign-attempt'").fetchone()==('foreign-synthetic-marker',),'Foreign synthetic payload changed')
  from ml.private_client import purge
  os.environ['TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED']='0'
  check(purge('synthetic-orphan-attempt',namespace,orphan['release_id']) and purge('not-started-attempt',namespace,orphan['release_id']),'Disabled pre-warm orphan purge was not acknowledged')
  try:purge('foreign-attempt',namespace,orphan['release_id'])
  except TrainingError:report['foreign_receipt_purge_denied']=True
  else:raise RuntimeError('Foreign synthetic receipt was erased')
  with sqlite3.connect(store) as db:check(db.execute("SELECT state,response FROM attempts WHERE request_id='not-started-attempt'").fetchone()==('purged',None),'Not-started purge lacked a durable tombstone')
  report['removed_disabled_no_warm_purge_acknowledged']=True;report['foreign_synthetic_payload_preserved']=True
  disabled=registry.reconcile(active_release_ids=protected);check(active['release_id'] in disabled['active_disabled_cells'] and not inspect(active_id)['State']['Running'],'Feature disable did not stop protected cell')
  report['feature_disable_overrides_active_lease']=True
  expired=registry.reconcile(active_release_ids=frozenset());check(active['release_id'] in expired['orphaned_releases'] and inspect(active_id) is None,'Stale action lease was not reclaimed')
  report['stale_lease_reclaimed']=True
  public.read(source['release_id']);report['original_public_source_retained']=True
  report['passed']=True
 finally:
  registry.reconcile(active_release_ids=frozenset())
  report['public_route_unchanged']=digest(public.state())==public_before
  report['runtime_code_and_images_unchanged']=code_digest(ROOT/'ml')==runtime_before
  report['runtime_code_digest']=runtime_before
  report['source_sha256']=source_before;report['source_unchanged_during_run']=all(file_digest(ROOT/name)==sha for name,sha in source_before.items())
  report['all_own_containers_removed']=all(inspect('tulshe-'+manifest['release_id']) is None for manifest in manifests)
  report['all_own_networks_removed']=all(inspect_network(network_name(manifest['release_id'])) is None for manifest in manifests)
  destination=ROOT/'artifacts/verification/private-adapter/orphan-cleanup'/stamp;destination.mkdir(parents=True,exist_ok=True)
  (destination/'result.json').write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
  print(json.dumps({'passed':report['passed'],'output':str(destination.relative_to(ROOT)),'model_inference_calls':0,'all_own_containers_removed':report['all_own_containers_removed']}))

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--proof-subnets',action='store_true',help='Proof-only fallback after verifying two free private/29s; never changes production allocation.')
 main(proof_subnets=parser.parse_args().proof_subnets)
