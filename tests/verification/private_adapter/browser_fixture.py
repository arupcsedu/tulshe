"""Real CPU private-deployment browser campaign in disposable local custody.

Uses the exact existing signed public CC0 release read only; no model output,
signatures, tensor scanner, private model HTTP or accounting behavior is mocked.
No GPU, external download, supplier service, public activation or main restart.
"""
from __future__ import annotations
import argparse,hashlib,json,os,secrets,sqlite3,subprocess,sys,threading,time
from datetime import datetime,timezone
from pathlib import Path
from fastapi import Body,Request
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))

def api(folder):
 from services.api import billing,config,crypto,db,worker,admin,operations,rights,runtime_cleanup,private_adapter
 from ml import pretrained_registry
 from ml.private_registry import configured as private_registry,PrivateRegistry
 from ml.launch_private import inspect,inspect_network,network_name,LABEL,orphan_record_matches
 stats_lock=threading.Lock();stats={'hook_calls':0,'native_delete_calls':0,'active_protection':{},'cleanup_errors':[],'cleanup_rounds':[]};live_isolation={}
 # Observe actual callback results and physical liveness without altering any
 # authority, controller decision, transport response or model output.
 original_reconcile=PrivateRegistry.reconcile
 def observed_reconcile(registry,**kwargs):
  protected=[];active_callback=kwargs.get('active_release_ids')
  if callable(active_callback):
   def active(state):
    releases=active_callback(state)
    for release in releases:
     cell=inspect('tulshe-'+release)
     if cell and cell['State']['Running']:
      protected.append({'release_id':release,'container_id':cell['Id'],'pre_warm':release not in state['warm']})
    return releases
   kwargs={**kwargs,'active_release_ids':active}
  result=original_reconcile(registry,**kwargs)
  if callable(active_callback):
   with stats_lock:stats['hook_calls']+=1
   for item in protected:
    cell=inspect(item['container_id']);alive=bool(cell and cell['State']['Running'])
    with stats_lock:
     record=stats['active_protection'].setdefault(item['release_id'],{'passes':0,'pre_warm_alive_passes':0,'last_observed_at':None})
     record['passes']+=int(alive);record['pre_warm_alive_passes']+=int(alive and item['pre_warm']);record['last_observed_at']=datetime.now(timezone.utc).isoformat()
  return result
 PrivateRegistry.reconcile=observed_reconcile
 import httpx
 original_delete=httpx.Client.delete
 def observed_delete(client,url,*args,**kwargs):
  if '/v1/attempts/' in str(url):
   with stats_lock:stats['native_delete_calls']+=1
  return original_delete(client,url,*args,**kwargs)
 httpx.Client.delete=observed_delete
 original=pretrained_registry.configured();original_state=original.state()
 # The integrated rights sweeper may call retire_dataset for a private-only
 # deployment grant. Its public source view cannot mutate canonical routing.
 class ReadOnlySource:
  root=original.root
  def state(self):return original.state()
  def path(self,release):return original.path(release)
  def read(self,*args,**kwargs):return original.read(*args,**kwargs)
  def retire_dataset(self,dataset_digest):
   for path in (original.root/'releases').glob('pretrained-release-*'):
    if original.read(path.name,allow_retired=True)['dataset_digest']==dataset_digest:raise RuntimeError('The isolated campaign may not retire a public training source')
   return []
 pretrained_registry.configured=lambda:ReadOnlySource()
 config.DATA_ROOT=folder;config.WEB_ORIGIN='http://localhost:5176';crypto.create_keyring(folder/'keys');db.migrate()
 actors={'staff':{'user':'private_browser_staff','workspace':'private_browser_staff_workspace'},'foreign':{'user':'private_browser_foreign','workspace':'private_browser_foreign_workspace'}}
 for engine in ['chromium','firefox','webkit']:actors[engine]={'user':'private_browser_'+engine,'workspace':'private_workspace_'+engine}
 with db.transaction() as conn:
  for key,value in actors.items():
   conn.execute('INSERT INTO users(id,email,name,is_staff,allowance_issued) VALUES(%s,%s,%s,%s,true)',(value['user'],value['user']+'@example.test','Private CPU '+key,key=='staff'))
   conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'creator')",(value['workspace'],'Private CPU '+key))
   conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(value['workspace'],value['user']))
   billing.grant(conn,value['workspace'],'allowance',1000,'private-browser-funding:'+key)
 (folder/'actors.json').write_text(json.dumps(actors))
 from services.api.main import app
 @app.post('/_fixture/withdraw')
 def withdraw(request:Request,body:dict=Body(...)):
  value=next((value for key,value in actors.items() if key in {'chromium','firefox','webkit'} and value['workspace']==body.get('workspace_id')),None)
  if not value:raise ValueError('Select only an owned disposable fixture workspace')
  with db.transaction() as conn:operations.staff_operator(conn,request);rights.enqueue_account(conn,value['user'])
  return {'pending_withdrawal':True}
 @app.post('/_fixture/cleanup')
 def cleanup(request:Request,body:dict=Body(...)):
  with db.transaction() as conn:operations.staff_operator(conn,request)
  with stats_lock:before=stats['native_delete_calls']
  rights.cleanup();result=private_adapter.reconcile();purges=runtime_cleanup.cleanup()
  with stats_lock:
   record={'workspace_id':body.get('workspace_id'),'observed_at':datetime.now(timezone.utc).isoformat(),'native_delete_calls_after_removal':stats['native_delete_calls']-before,'canonical_purges_acknowledged':purges,'controller':result}
   stats['cleanup_rounds'].append(record)
  return {'cleaned':True,**record}
 @app.get('/_fixture/evidence')
 def evidence():
  registry=private_registry();isolation=[]
  for release,owned in registry.state()['warm'].items():
   cell=inspect(owned['container_id']);manifest=registry.read(release,owned['workspace_namespace'],allow_retired=True)
   if not cell:
    record=registry.state().get('orphaned_cells',{}).get(release)
    if not record or not orphan_record_matches(registry,manifest,record):raise RuntimeError('Missing signed removed-cell custody record')
    snapshot=live_isolation.get(release)
    if not snapshot:raise RuntimeError('No actual pre-removal isolation snapshot was captured')
    verified=record.get('removed') is True and inspect(record['container_id']) is None and inspect_network(record['network_id']) is None
    isolation.append({**snapshot,'capture_kind':'historical_live_snapshot_after_removal','replayed_at':datetime.now(timezone.utc).isoformat(),
     'signed_cleanup_record_verified':bool(verified),'resource_presence':{'container_present':False,'network_present':False},
     'cleanup_record':{key:record[key] for key in ['release_id','workspace_namespace','checkpoint_digest','runtime_image_digest','container_id','network_id','fenced','removed','payloads_purged','network_removed']}})
    continue
   host=cell['HostConfig'];mounts={item['Destination']:item for item in cell['Mounts']};labels=cell['Config'].get('Labels',{})
   network=json.loads(subprocess.check_output(['docker','network','inspect',host['NetworkMode']],text=True))[0]
   checks={'immutable_image':cell['Image']==manifest['runtime_image_digest'],'recorded_identity':cell['Id']==owned['container_id'] and labels.get(LABEL)==release and labels.get('com.tulshe.private-namespace')==hashlib.sha256(owned['workspace_namespace'].encode()).hexdigest(),
    'nonroot':cell['Config']['User']==f'{os.getuid()}:{os.getgid()}' and os.getuid()!=0,'read_only_root':host['ReadonlyRootfs'],'no_published_ports':not host['PortBindings'],'all_caps_dropped':'ALL' in host['CapDrop'],'no_new_privileges':'no-new-privileges' in host['SecurityOpt'],
    'internal_owned_network':network['Internal'] and network.get('Labels',{}).get(LABEL)==release,'no_gpu':not host.get('DeviceRequests') and 'NVIDIA_VISIBLE_DEVICES=void' in cell['Config']['Env'],
    'cpu_two':host['NanoCpus']==2_000_000_000,'memory_3g':host['Memory']==3*1024**3,'pids128':host['PidsLimit']==128,'scoped_mounts':set(mounts)=={'/model','/release','/policy','/state'},
    'model_readonly':not mounts['/model']['RW'],'release_readonly':not mounts['/release']['RW'],'policy_readonly':not mounts['/policy']['RW'],'own_state_only':Path(mounts['/state']['Source']).is_relative_to(folder),
    'no_global_signer_mounted':not (Path(mounts['/release']['Source'])/'.signing-key.pem').exists()}
   item={'release_id':release,'workspace_namespace':owned['workspace_namespace'],'container_id':cell['Id'],'network_id':network['Id'],'capture_kind':'live_before_removal','observed_at':datetime.now(timezone.utc).isoformat(),'checks':checks}
   live_isolation[release]=item;isolation.append(item)
  with db.transaction() as conn:
   rows=conn.execute('SELECT j.id,j.workspace_id,j.state,j.charged_credits,j.released_credits,j.payload,j.result,p.state purge_state FROM jobs j LEFT JOIN runtime_purges p ON p.job_id=j.id ORDER BY j.created_at').fetchall()
   safe=[]
   for row in rows:
    result=row['result'] or {};release=row['payload'].get('release_id');receipt=None
    database=folder/'private/cells'/str(release)/'attempts.sqlite'
    if database.is_file():
     with sqlite3.connect(database) as cell:receipt=cell.execute('SELECT state,response FROM attempts WHERE request_id=?',(row['id'],)).fetchone()
    safe.append({key:row[key] for key in ['id','workspace_id','state','charged_credits','released_credits','purge_state']}|{'release_id':release,'workspace_namespace':row['payload'].get('workspace_namespace'),'usage':result.get('usage'),'provenance':result.get('provenance'),'output_sha256':hashlib.sha256(result.get('text','').encode()).hexdigest(),'private_receipt_state':receipt[0] if receipt else None,'private_receipt_payload_present':bool(receipt and receipt[1])})
   with stats_lock:observations=json.loads(json.dumps(stats))
   return {'jobs':safe,'private_registry':private_registry().snapshot(),'isolation':isolation,'controller_observations':observations,'public_route_unchanged':original.state()==original_state,
    'actions':conn.execute("SELECT id,kind,state,error_code,result FROM admin_actions WHERE kind='private.verify_fixture' ORDER BY created_at").fetchall(),
    'held_credits':conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'],
    'journals_unbalanced':conn.execute('SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q').fetchone()['n']}
 def work():
  while True:
   try:
    active=admin.run_once();active=worker.run_once('interactive') or active
    # Leave the real durable purge pending until withdrawal/removal so the web
    # journey exercises the new signed offline acknowledgement path.
    if not active:time.sleep(.05)
   except Exception as exc:
    print('FIXTURE_WORKER_ERROR',type(exc).__name__,flush=True);time.sleep(.1)
 threading.Thread(target=work,daemon=True).start()
 def reconcile_candidates():
  while True:
   try:private_adapter.reconcile()
   except Exception as exc:
    with stats_lock:stats['cleanup_errors'].append(type(exc).__name__)
   time.sleep(.1)
 threading.Thread(target=reconcile_candidates,daemon=True).start()
 import uvicorn
 uvicorn.run(app,host='127.0.0.1',port=8026,lifespan='off',access_log=False)

def stop(process):
 if process.poll() is None:
  process.terminate()
  try:process.wait(timeout=10)
  except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)

def campaign():
 import httpx,psycopg
 from psycopg import sql
 os.umask(0o077);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
 folder=ROOT/'.data/private-browser-fixture'/stamp;folder.mkdir(parents=True)
 dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL','postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe');schema='private_browser_'+secrets.token_hex(8)
 with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
 env=dict(os.environ,DATABASE_URL=psycopg.conninfo.make_conninfo(dsn,options='-csearch_path='+schema),TULSHE_DATA_ROOT=str(folder),TULSHE_WEB_ORIGIN='http://localhost:5176',
  TULSHE_CRYPTO_KEYRING_FILE=str(folder/'keys'),TULSHE_SAFETY_MODE='development',TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED='1',TULSHE_PRIVATE_REGISTRY_ROOT=str(folder/'private'),TULSHE_LINEAGE_ROOT=str(folder/'lineage'),
  TULSHE_TEXT_ENABLED='0',TULSHE_TRAINED_ENABLED='0',TULSHE_RESEARCH_WEB_ENABLED='0',TULSHE_RESEARCH_MODEL_ENABLED='0',TULSHE_RESEARCH_ENABLED='0',TULSHE_PROVIDER_ENABLED='0',TULSHE_IMAGE_ENABLED='0',TULSHE_MEDIA_ENABLED='0',TULSHE_MUSIC_ENABLED='0',TULSHE_VIDEO_ENABLED='0',TULSHE_EFFECTS_ENABLED='0',
  TULSHE_PRIVATE_BROWSER='1',TULSHE_PRIVATE_BROWSER_ACTORS=str(folder/'actors.json'))
 processes=[];handles=[];reports=[];passed=True;canonical=None
 files=[Path(__file__).resolve(),ROOT/'services/api/admin.py',ROOT/'apps/web/src/admin/StaffWorkspace.tsx',ROOT/'apps/web/src/api.ts',ROOT/'apps/web/src/App.tsx',ROOT/'apps/web/src/composer.ts',ROOT/'apps/web/tests/browser/backend-private.spec.ts',*[ROOT/'ml'/name for name in ['private_registry.py','private_client.py','serve_private.py','launch_private.py','lineage.py']],*[ROOT/'services/api'/name for name in ['catalog.py','jobs.py','worker.py','rights.py','runtime_cleanup.py','private_adapter.py','cleanup.py']]]
 executed={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
 try:
  for role,cmd,cwd in [('api',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'api','--folder',str(folder)],ROOT),('web',[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')]:
   if role=='web':
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:5176,strictPort:true,proxy:{{'/v1':'http://127.0.0.1:8026'}}}}}});\n")
   handle=(folder/(role+'.log')).open('w');handles.append(handle);processes.append(subprocess.Popen(cmd,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT))
  with httpx.Client(timeout=5,trust_env=False) as client:
   for url in ['http://127.0.0.1:8026/healthz','http://127.0.0.1:5176']:
    deadline=time.monotonic()+45
    while True:
     if any(process.poll() is not None for process in processes):raise RuntimeError('An owned private fixture process exited')
     try:
      if client.get(url).status_code==200:break
     except httpx.HTTPError:pass
     if time.monotonic()>deadline:raise TimeoutError('Owned private browser startup deadline')
     time.sleep(.2)
   for engine in ['chromium','firefox','webkit']:
    output=folder/('browser-'+engine);runenv={**env,'TULSHE_BROWSER':engine,'TULSHE_WEB_OUTPUT':str(output)}
    private_env=ROOT/'.tools/playwright-deps/env.json'
    if private_env.is_file():
     codec=json.loads(private_env.read_text())
     if engine!='webkit':codec.pop('TULSHE_PLAYWRIGHT_EXECUTABLE_PATH',None)
     codec.pop('TULSHE_BROWSER',None);runenv.update(codec)
    run=subprocess.run([str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),'node_modules/@playwright/test/cli.js','test','--config','playwright.private.config.ts'],cwd=ROOT/'apps/web',env=runenv,capture_output=True,text=True,timeout=210)
    (folder/(engine+'.log')).write_text(run.stdout+run.stderr);print(engine,'exit',run.returncode,flush=True)
    raw=Path(str(output)+'-results.json').read_bytes();report=json.loads(raw);cases=[]
    def collect(suite):
     for spec in suite.get('specs',[]):
      for case in spec['tests']:
       last=case['results'][-1];cases.append({'title':spec['title'],'status':last['status'],'duration_ms':last['duration'],'engine':case['projectName']})
     for child in suite.get('suites',[]):collect(child)
    for suite in report['suites']:collect(suite)
    reports.append({'engine':engine,'exit_code':run.returncode,'report_sha256':hashlib.sha256(raw).hexdigest(),'counts':{key:report['stats'][key] for key in ['expected','skipped','unexpected','flaky']},'cases':cases});passed=passed and run.returncode==0
   canonical=client.get('http://127.0.0.1:8026/_fixture/evidence').json()
 finally:
  for process in reversed(processes):stop(process)
  for handle in handles:handle.close()
  # Retire and stop even cells left behind by a failed browser assertion. The
  # source view in this controller is only read; no public registry is changed.
  os.environ.update({key:value for key,value in env.items() if key in {'TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED','TULSHE_PRIVATE_REGISTRY_ROOT','TULSHE_LINEAGE_ROOT'}})
  from ml.private_registry import configured as private_registry
  private=private_registry()
  for item in private.snapshot()['releases']:
   deps=private.lineage.dependencies(item['release_id'])
   for account in deps.get('account_ids',[]):private.lineage.withdraw_account(account,event_id='browser-campaign-final:'+stamp+':'+account)
  private.reconcile(active_release_ids=frozenset(),approved_release_ids=frozenset())
  # A fixture process interrupted between Docker run and its warm-state commit
  # can leave an unrecorded cell. Stop only exact immutable, namespace-owned IDs.
  from ml.launch_private import inspect,docker,LABEL
  for item in private.snapshot()['releases']:
   manifest=private.read(item['release_id'],item['workspace_namespace'],allow_retired=True);private.refresh_policy(item['release_id'],item['workspace_namespace'])
   cell=inspect('tulshe-'+item['release_id'])
   if cell:
    labels=cell['Config'].get('Labels',{})
    if cell['Image']!=manifest['runtime_image_digest'] or labels.get(LABEL)!=item['release_id'] or labels.get('com.tulshe.private-namespace')!=hashlib.sha256(item['workspace_namespace'].encode()).hexdigest():raise RuntimeError('Owned fixture cell identity changed; refusing unrelated control')
    raise RuntimeError('An attested fixture cell survived controller cleanup')
  with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
 result={'scope':'Actual Chromium/Firefox/WebKit staff UI, canonical PostgreSQL/API and real isolated CPU LoRA output from original public CC0 fixture; no private corpus training, GPU, supplier call, public activation or quality/production qualification.',
  'passed':passed,'reports':reports,'canonical':canonical,'source_sha256':executed,'source_unchanged_during_run':all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==sha for name,sha in executed.items()),'fixture_processes_stopped':True,'disposable_schema_removed':True,'owned_private_cells_stopped':True,'owned_private_cells_removed':True,
  'instrumentation_scope':'Read-only observation of actual active callback results/container liveness and native DELETE counts; transport responses, model output, grants, controller authority and durable acknowledgement are unchanged. The fixture deliberately schedules canonical purge only after withdrawal/removal.'}
 out=ROOT/'artifacts/verification/private-adapter'/('browser-'+stamp+'.json');out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'passed':passed,'output':str(out.relative_to(ROOT)),'private_logs':str(folder.relative_to(ROOT))}))
 if not passed:raise SystemExit(1)

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','run']);parser.add_argument('--folder',type=Path);args=parser.parse_args()
 api(args.folder) if args.action=='api' else campaign()
