"""Authorized isolated CPU proof. No private corpus, GPU, download or paid call.

Run once from the project root: .venv/bin/python artifacts/verification/private-adapter/prove.py
Creates an isolated one-day deployment grant and always withdraws/stops that cell.
Only safe metadata is written under artifacts; keys and receipts remain in .data.
"""
import hashlib,json,os,sqlite3,subprocess,sys,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ml.pipeline import TrainingError,file_digest,digest
from ml.pretrained_registry import configured as public_registry
from ml.private_registry import configured,code_digest
from ml.private_client import generate,purge
from ml.launch_private import inspect

def check(value,message):
 if not value:raise RuntimeError(message)

def main():
 run='cpu-'+time.strftime('%Y%m%d-%H%M%S');private=ROOT/'.data/private-adapter-proof'/run
 private.mkdir(parents=True,mode=0o700)
 os.environ.update(TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED='1',TULSHE_PRIVATE_REGISTRY_ROOT=str(private/'registry'),TULSHE_LINEAGE_ROOT=str(private/'lineage'))
 namespace='private-proof-'+run;account='private-owner-'+run
 source=public_registry();before=digest(source.state());manifest=None;report={'scope':'real isolated CPU; original public CC0 fixture privately deployed; no private corpus training','run_id':run,'private_training_performed':False,'quality_qualified':False,'production_eligible':False}
 registry=configured();executed={str(p.relative_to(ROOT)):file_digest(p) for p in [ROOT/'ml'/name for name in ['private_registry.py','private_client.py','launch_private.py','serve_private.py','lineage.py']]}
 try:
  public=source.read(source.state()['current'])
  manifest=registry.create_fixture(namespace,public['release_id'],actor_id='local-proof-staff',event_id=run,account_id=account)
  report['manifest']={key:manifest[key] for key in ['release_id','workspace_namespace','source_release_id','adapter_sha256','checkpoint_digest','training_dataset_digest','deployment_rights_dataset_digest','private_runtime_code_digest','runtime_image_digest']}
  check(registry.resolve(namespace) is None,'Unqualified cell was selectable')
  receipt=registry.qualify_fixture(manifest['release_id'],namespace,event_id='qualify-'+run);report['qualification']=receipt
  check(registry.qualify_fixture(manifest['release_id'],namespace,event_id='qualify-'+run)==receipt,'Qualified event replay changed')
  report['idempotent_qualification_replay']=True
  cell=registry.state()['warm'][manifest['release_id']];row=inspect(cell['container_id']);host=row['HostConfig']
  mounts={item['Destination']:item for item in row['Mounts']}
  net=json.loads(subprocess.check_output(['docker','network','inspect',host['NetworkMode']],text=True))[0]
  safety={'immutable_image':row['Image']==manifest['runtime_image_digest'],'read_only_root':host['ReadonlyRootfs'],
   'non_root_user':row['Config']['User']==f'{os.getuid()}:{os.getgid()}' and os.getuid()!=0,
   'all_capabilities_dropped':'ALL' in host['CapDrop'],'no_new_privileges':'no-new-privileges' in host['SecurityOpt'],
   'no_published_ports':not host['PortBindings'],'internal_owned_network':net['Internal'] and net['Labels'].get('com.tulshe.private-adapter')==manifest['release_id'],
   'no_gpu':not host.get('DeviceRequests'),'cpu_two':host['NanoCpus']==2_000_000_000,'memory_3g':host['Memory']==3*1024**3,
   'pids128':host['PidsLimit']==128,'scoped_mounts':set(mounts)=={'/model','/release','/policy','/state'},
   'model_readonly':not mounts['/model']['RW'],'release_readonly':not mounts['/release']['RW'],'policy_readonly':not mounts['/policy']['RW'],
   'own_state_only':Path(mounts['/state']['Source']).is_relative_to(private),'no_global_signer_mounted':not (Path(mounts['/release']['Source'])/'.signing-key.pem').exists()}
  check(all(safety.values()),'CPU cell isolation failed');report['isolation']=safety
  try:registry.read(manifest['release_id'],'foreign-proof')
  except TrainingError:report['host_foreign_namespace_denied']=True
  else:raise RuntimeError('Foreign registry read succeeded')
  emitted=[];job='private-job-'+run
  output=generate('hello tulshe',{'max_output_tokens':6},job_id=job,workspace_id=namespace,release_id=manifest['release_id'],checkpoint_digest=manifest['checkpoint_digest'],on_token=lambda part:emitted.append(part) or True)
  check(''.join(emitted)==output['text'] and output['text'].strip(),'Canonical bridge produced no verified output')
  report['canonical_bridge']={'output_sha256':hashlib.sha256(output['text'].encode()).hexdigest(),'usage':output['usage'],'provenance':output['provenance'],'completion_seconds':output['completion_seconds']}
  db_path=private/'registry/cells'/manifest['release_id']/'attempts.sqlite'
  with sqlite3.connect(db_path) as db:
   record=db.execute('SELECT state,response FROM attempts WHERE request_id=?',(job,)).fetchone()
  check(record[0]=='completed' and record[1] and output['text'] not in record[1] and 'provenance' not in record[1],'Receipt was not encrypted')
  report['receipt_encrypted']=True
  # Withdraw selected workspace owner, then update signed per-cell policy before
  # cleanup. The old private token cannot bypass the current rights fence.
  registry.lineage.withdraw_account(account,event_id='withdraw-'+run)
  check(not registry.refresh_policy(manifest['release_id'],namespace),'Withdrawn policy remained allowed')
  import httpx
  secret=(registry.path(manifest['release_id'])/'service.token').read_text().strip()
  body={'request_id':'after-withdraw-'+run,'job_id':'after-withdraw-'+run,'workspace_id':namespace,'release_id':manifest['release_id'],'checkpoint_digest':manifest['checkpoint_digest'],'prompt':'hello tulshe','parameters':{'max_output_tokens':1}}
  with httpx.Client(timeout=3,trust_env=False) as client:
   denied=client.post(cell['base_url']+'/generate',headers={'Authorization':'Bearer '+secret},json=body)
   unauthorized=client.post(cell['base_url']+'/generate',headers={'Authorization':'Bearer wrong-namespace-service-token'},json=body)
  check(denied.status_code==422 and unauthorized.status_code==401,'Runtime withdrawal or credential fence failed')
  report['runtime_withdrawal_denied']=True;report['foreign_service_key_denied']=True
  report['reconcile']=registry.reconcile();check(not inspect(cell['container_id'])['State']['Running'],'Withdrawn cell still running')
  os.environ['TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED']='0'
  check(purge(job,namespace,manifest['release_id']),'Stopped disabled cell did not purge')
  with sqlite3.connect(db_path) as db:erased=db.execute('SELECT state,response FROM attempts WHERE request_id=?',(job,)).fetchone()
  check(erased==('purged',None),'Stopped encrypted receipt payload survived purge')
  report['disabled_stopped_cell_purge']=True
 finally:
  if manifest:
   registry.lineage.withdraw_account(account,event_id='withdraw-'+run)
   registry.reconcile()
  report['public_route_unchanged']=digest(source.state())==before
  report['source_hashes']=executed
  report['source_unchanged_during_run']=all(file_digest(ROOT/name)==sha for name,sha in executed.items())
  destination=ROOT/'artifacts/verification/private-adapter'/run;destination.mkdir(parents=True,exist_ok=True)
  (destination/'result.json').write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
  print(json.dumps({'evidence':str(destination.relative_to(ROOT)),'public_route_unchanged':report['public_route_unchanged'],'completed':bool(report.get('disabled_stopped_cell_purge'))}))

if __name__=='__main__':main()
