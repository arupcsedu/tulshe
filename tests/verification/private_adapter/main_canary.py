"""Opt-in actual main5173/API8000 canary; one existing-credit job, no cleanup.

Only browser UI/API requests mutate main state. Canonical collection is read only.
No service restart, grant, rights mutation, fixture endpoint or inference retry.
"""
from __future__ import annotations
import argparse,hashlib,json,os,secrets,sqlite3,subprocess,sys,time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
SOURCE='pretrained-release-dc57e0042fde08c4'
FILES=['tests/verification/private_adapter/main_canary.py','tests/verification/private_adapter/main_canary.spec.ts',
 'services/api/admin.py','services/api/private_adapter.py','services/api/catalog.py','services/api/jobs.py','services/api/worker.py','services/api/rights.py','services/api/runtime_cleanup.py','services/api/cleanup.py',
 'ml/private_registry.py','ml/launch_private.py','ml/private_client.py','ml/serve_private.py','ml/lineage.py','apps/web/src/App.tsx','apps/web/src/admin/StaffWorkspace.tsx']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):path.write_text(json.dumps(value,indent=2,default=str)+'\n');path.chmod(0o600)
def preflight():
 from services.api import db
 with db.transaction() as c:
  c.execute('SET TRANSACTION READ ONLY')
  owners=c.execute("SELECT m.user_id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id='workspace_alpha' AND m.role='owner' AND u.deleted_at IS NULL ORDER BY m.user_id").fetchall()
  if owners!=[{'user_id':'user_alice'}]:raise RuntimeError('Alpha current owner is not exactly Alice')
  lots=c.execute("SELECT id,source,origin,available,held,frozen FROM credit_lots WHERE workspace_id='workspace_alpha' ORDER BY id").fetchall()
  actions=c.execute("SELECT id,state,result FROM admin_actions WHERE kind='private.verify_fixture' AND parameters->>'workspace_id'='workspace_alpha' AND parameters->>'source_release_id'=%s ORDER BY created_at DESC",(SOURCE,)).fetchall()
  existing=[row for row in actions if row['state']=='completed' and row['result'] and row['result'].get('actual_cpu_output') is True]
  if actions and not existing:raise RuntimeError('Prior non-completed main qualification requires audit; no duplicate action')
  return {'owner_ids':[row['user_id'] for row in owners],'lots':lots,'existing_action_id':existing[0]['id'] if existing else None}
def collect(state,baseline,public_route_sha):
 from services.api import db
 from ml.private_registry import PrivateRegistry
 from ml.lineage import LineageStore
 from ml.pretrained_registry import Registry
 from ml.launch_private import inspect,inspect_network,attest_owned,network_name
 envfile=ROOT/'.data/runtime-env.json';env=json.loads(envfile.read_text()) if envfile.exists() else {}
 private_root=Path(env.get('TULSHE_PRIVATE_REGISTRY_ROOT',ROOT/'.data/private-registry'))
 lineage_root=Path(env.get('TULSHE_LINEAGE_ROOT',ROOT/'.data/lineage'))
 public_root=Path(env.get('TULSHE_TRAINED_REGISTRY',ROOT/'.data/pretrained-registry'))
 registry=PrivateRegistry(private_root,lineage=LineageStore(lineage_root),source_registry=Registry(public_root))
 release=state['qualification_receipt']['release_id'];manifest=registry.read(release,'workspace_alpha',allow_retired=True)
 warm=registry.state()['warm'][release];cell=inspect(warm['container_id']);network=inspect_network(network_name(release))
 checks={'exact_signed_owned_cell':attest_owned(registry,manifest,cell,network=network),'running':bool(cell and cell['State']['Running']),
  'cpu_two':cell['HostConfig']['NanoCpus']==2_000_000_000,'memory_3g':cell['HostConfig']['Memory']==3*1024**3,'pids128':cell['HostConfig']['PidsLimit']==128,
  'source_release_unchanged':manifest['source_release_id']==SOURCE,'no_private_training':manifest['private_training_performed'] is False,
  'current_release_retained':registry.state()['current'].get('workspace_alpha')==release,'not_retired':release not in registry.state()['retired'],
  'public_route_unchanged':sha(public_root/'routing.json')==public_route_sha}
 rights=registry.lineage.dataset_status(manifest['deployment_rights_dataset_digest'],'workspace_alpha');deps=registry.lineage.dependencies(release)
 checks['owner_grant_exact']=deps['account_ids']==['user_alice'];checks['grant_retained']=datetime.fromisoformat(rights['retain_until'])>datetime.now(timezone.utc)
 canonical={'release_id':release,'workspace_namespace':'workspace_alpha','checkpoint_digest':manifest['checkpoint_digest'],
  'runtime_image_digest':manifest['runtime_image_digest'],'runtime_code_digest':manifest['private_runtime_code_digest'],
  'training_dataset_digest':manifest['training_dataset_digest'],'deployment_rights_dataset_digest':manifest['deployment_rights_dataset_digest'],
  'retain_until':rights['retain_until'],'deployment_account_ids':deps['account_ids'],'container_id':cell['Id'],'network_id':network['Id'],'checks':checks}
 with db.transaction() as c:
  c.execute('SET TRANSACTION READ ONLY')
  action=c.execute('SELECT id,operator_id,state,parameters,result FROM admin_actions WHERE id=%s',(state['admin_action_id'],)).fetchone()
  checks['completed_durable_admin_gate']=action['operator_id']=='user_operator' and action['state']=='completed' and action['parameters']=={'workspace_id':'workspace_alpha','source_release_id':SOURCE} and action['result']['checkpoint_digest']==manifest['checkpoint_digest'] and action['result']['release_id']==release
  lots=c.execute("SELECT id,source,origin,available,held,frozen FROM credit_lots WHERE workspace_id='workspace_alpha' ORDER BY id").fetchall()
  checks['no_funding_mutation']=[{k:v for k,v in r.items() if k not in {'available','held'}} for r in lots]==[{k:v for k,v in r.items() if k not in {'available','held'}} for r in baseline['lots']]
  checks['held_zero']=sum(row['held'] for row in lots)==0
  checks['journals_balanced']=c.execute('SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q').fetchone()['n']==0
  if state.get('job_id'):
   job=c.execute('SELECT id,user_id,workspace_id,project_id,state,payload,result,charged_credits,released_credits FROM jobs WHERE id=%s',(state['job_id'],)).fetchone()
   purge=c.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
   attempt=c.execute('SELECT route,state,usage FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchall()
   outbox=c.execute('SELECT done,attempts FROM outbox WHERE job_id=%s',(job['id'],)).fetchall()
   journals=c.execute('SELECT kind,count(*) n FROM journals WHERE job_id=%s GROUP BY kind ORDER BY kind',(job['id'],)).fetchall()
   count=c.execute('SELECT count(*) n FROM jobs WHERE workspace_id=%s AND project_id=%s',('workspace_alpha',state['project_id'])).fetchone()['n']
   checks.update({'exact_owner_project_job':job['user_id']=='user_alice' and job['workspace_id']=='workspace_alpha' and job['project_id']==state['project_id'] and count==1,
    'namespace_and_release_frozen':job['payload'].get('workspace_namespace')=='workspace_alpha' and job['payload'].get('release_id')==release and job['payload'].get('checkpoint_digest')==manifest['checkpoint_digest'],
    'completed_charge20':job['state']=='completed' and job['charged_credits']==20 and job['released_credits']==0,
    'one_native_intent':len(attempt)==1,'one_outbox':len(outbox)==1 and outbox[0]['done'] is True,'one_settlement':sum(row['n'] for row in journals if row['kind']=='settle')==1,
    'canonical_purge_done':bool(purge and purge['state']=='done'),'exact_wallet_delta':sum(row['available'] for row in lots)==sum(row['available'] for row in baseline['lots'])-20})
   path=private_root/'cells'/release/'attempts.sqlite'
   with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as native:receipt=native.execute('SELECT state,response FROM attempts WHERE request_id=?',(job['id'],)).fetchone()
   checks['native_payload_erased']=bool(receipt and receipt[0]=='purged' and receipt[1] is None)
   canonical['job']={'id':job['id'],'state':job['state'],'usage':job['result']['usage'],'output_sha256':hashlib.sha256(job['result']['text'].encode()).hexdigest(),'native_intents':attempt,'outbox':outbox,'journals':journals,'purge':purge,'native_receipt_state':receipt[0] if receipt else None}
 return canonical
def main():
 parser=argparse.ArgumentParser(description=__doc__);group=parser.add_mutually_exclusive_group(required=True)
 group.add_argument('--run',action='store_true');group.add_argument('--collect-only',type=Path,help='Read-only follow-up for an existing private run folder; never submits another action or job.')
 args=parser.parse_args()
 if args.collect_only:
  folder=args.collect_only.resolve();parent=(ROOT/'.data/private-main-canary').resolve()
  if folder.parent!=parent:parser.error('Select an exact main-canary private run folder')
  data=json.loads((folder/'baseline.json').read_text());state=json.loads((folder/'state.json').read_text())
  canonical=collect(state,data['baseline'],data['public_route_sha256'])
  report={'scope':'Read-only canonical follow-up; no browser action or generation replay.','observed_at':datetime.now(timezone.utc).isoformat(),'canonical':canonical,'passed':all(canonical['checks'].values())}
  path=ROOT/'artifacts/verification/private-adapter/main-canary'/folder.name/('followup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json')
  write(path,report);print(json.dumps({'passed':report['passed'],'evidence':str(path.relative_to(ROOT))}));return
 os.umask(0o077);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
 folder=ROOT/'.data/private-main-canary'/stamp;folder.mkdir(parents=True,mode=0o700)
 out=ROOT/'artifacts/verification/private-adapter/main-canary'/stamp;out.mkdir(parents=True)
 sources={name:sha(ROOT/name) for name in FILES};baseline=preflight()
 envfile=ROOT/'.data/runtime-env.json';env=json.loads(envfile.read_text()) if envfile.exists() else {}
 route=Path(env.get('TULSHE_TRAINED_REGISTRY',ROOT/'.data/pretrained-registry'))/'routing.json';route_sha=sha(route)
 write(folder/'baseline.json',{'baseline':baseline,'public_route_sha256':route_sha,'source_sha256':sources})
 state={'stamp':stamp,'source_release_id':SOURCE,'existing_action_id':baseline['existing_action_id'],'project_name':'Engineering canary - private CPU - '+stamp}
 statepath=folder/'state.json';write(statepath,state)
 config=folder/'playwright.mjs';index=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
 config.write_text('import {defineConfig,devices} from '+json.dumps(str(index))+';export default defineConfig('+json.dumps({'testDir':str(Path(__file__).parent),'testMatch':'main_canary.spec.ts','timeout':180000,'workers':1,'retries':0,'reporter':[['json',{'outputFile':str(folder/'playwright.json')}]],'outputDir':str(folder/'output'),'use':{'trace':'off','screenshot':'off','video':'off'},'projects':[{'name':'chromium','use':{'browserName':'chromium'}}]})+');\n')
 execution_env={**os.environ,'TULSHE_PRIVATE_MAIN_CANARY':'1','TULSHE_PRIVATE_MAIN_CANARY_STATE':str(statepath),'PLAYWRIGHT_NO_COPY_PROMPT':'1'}
 command=[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),str(ROOT/'apps/web/node_modules/@playwright/test/cli.js'),'test','--config',str(config)]
 with (folder/'runner.log').open('w') as log:run=subprocess.run(command,cwd=ROOT/'apps/web',env=execution_env,stdout=log,stderr=subprocess.STDOUT,timeout=210)
 state=json.loads(statepath.read_text());canonical=None;failure=None
 if state.get('qualification_completed'):
  deadline=time.monotonic()+90
  while True:
   try:canonical=collect(state,baseline,route_sha)
   except Exception as exc:failure=type(exc).__name__;break
   if canonical['checks'].get('canonical_purge_done',True) or time.monotonic()>=deadline:break
   time.sleep(1)
 unchanged=all(sha(ROOT/name)==value for name,value in sources.items())
 passed=run.returncode==0 and state.get('browser_passed') is True and bool(canonical) and all(canonical['checks'].values()) and unchanged
 result={'scope':'Actual main5173/API8000 Chromium Staff and Alice UI, original public CC0-trained private CPU fixture; one existing-credit job, no production quality qualification.',
  'passed':passed,'observed_at':datetime.now(timezone.utc).isoformat(),'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
  'browser':state,'canonical':canonical,'canonical_failure_class':failure,'source_sha256':sources,'source_unchanged_during_run':unchanged,
  'private_model_left_available':bool(canonical and canonical['checks']['running'] and canonical['checks']['not_retired']),
  'no_fixture_endpoints':True,'no_service_restarts':True,'no_funding_or_rights_mutations':True,'private_diagnostics':str(folder.relative_to(ROOT))}
 write(out/'result.json',result)
 print(json.dumps({'passed':passed,'evidence':str((out/'result.json').relative_to(ROOT)),'phase':{'qualification_completed':state.get('qualification_completed',False),'project_created':bool(state.get('project_id')),'job_submitted':bool(state.get('job_id'))},'failed_checks':[key for key,value in (canonical or {}).get('checks',{}).items() if not value],'canonical_failure_class':failure}))
 if not passed:raise SystemExit(1)
if __name__=='__main__':main()
