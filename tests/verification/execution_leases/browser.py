"""Independent actual CPU worker / PG / admin / Vite / Chromium report campaign.

No remote model, GPU, Docker, provider or configured application state is used.
The only mutable resources are the explicitly owned schema, ports and processes.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from tests.verification.gpu_deployment_web.browser import free_port,stop,snapshot
OUT=ROOT/'artifacts/verification/execution-leases'


def record(folder,kind,**detail):
    with (folder/'events.jsonl').open('a') as stream:stream.write(json.dumps({'kind':kind,**detail})+'\n')


def custody():
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema=os.environ['TULSHE_EXECUTION_BROWSER_SCHEMA']
    assert re.fullmatch(r'qa_execution_browser_[0-9a-f]{24}',schema)
    assert conninfo_to_dict(config.DATABASE_URL)['options']=='-csearch_path='+schema
    assert config.ROOT==ROOT and config.DATA_ROOT==Path(os.environ['TULSHE_DATA_ROOT'])


def guards(folder):
    import httpx
    def denied_command(*args,**kwargs):
        record(folder,'external_command');raise AssertionError('CPU lease campaign forbids model/Docker/external commands.')
    def denied_http(*args,**kwargs):
        record(folder,'external_http');raise AssertionError('CPU lease campaign forbids outbound HTTP.')
    subprocess.run=denied_command;subprocess.Popen=denied_command
    httpx.Client.send=denied_http;httpx.AsyncClient.send=denied_http


def api(folder,port):
    custody()
    from services.api.seed import seed
    seed()
    from services.api import db,admin
    from services.api.main import app
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspace_alpha','user_operator','admin') ON CONFLICT DO NOTHING")
    # The fixture omits unrelated registry UI data, without replacing any
    # report, authentication, worker, lease or financial implementation.
    admin.training_snapshot=lambda:{'available':False,'local_only':True,'production_eligible':False,
        'profiles':[],'routing':{'paused':False,'warm':[]},'warm_cells':[],'releases':[]}
    admin.cache_snapshot=lambda:{'configured':False,'profiles':[]}
    fixture={'api':f'http://127.0.0.1:{port}','web':os.environ['TULSHE_WEB_ORIGIN'],
        'checks_file':str(folder/'browser-checks.json'),'control_file':str(folder/'control.json')}
    (folder/'fixture.json').write_text(json.dumps(fixture));(folder/'control.json').write_text('{}')
    @app.get('/_fixture/evidence')
    def evidence():
        with db.transaction() as conn:
            jobs=conn.execute('SELECT id,state,charged_credits FROM jobs ORDER BY created_at,id').fetchall()
            leases=conn.execute('SELECT id,job_id,close_reason,closed_at,rate_status,physical_device FROM execution_leases ORDER BY claimed_at,id').fetchall()
            held=conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            actions=conn.execute("SELECT id,state,result,error_code FROM admin_actions WHERE kind='operations.execution_report' ORDER BY created_at,id").fetchall()
        control=json.loads((folder/'control.json').read_text())
        events=[json.loads(line) for line in (folder/'events.jsonl').read_text().splitlines()] if (folder/'events.jsonl').exists() else []
        result=next((item['result'] for item in actions if item['state']=='completed' and item['result']),None)
        summary=(result or {}).get('summary',{})
        public_export=None
        if result:
            from services.api.execution_reports import DESCRIPTOR_FIELDS
            public_export={'schema_version':'1.0.0','action_id':next(item['id'] for item in actions if item['result'] is result),
                **{key:result[key] for key in DESCRIPTOR_FIELDS},'items':result['items']}
        export_sha=hashlib.sha256(json.dumps(public_export,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest() if public_export else None
        return {'jobs':len(jobs),'completed_jobs':sum(item['state']=='completed' for item in jobs),
            'charged_credits':sum(item['charged_credits'] for item in jobs),'held_credits':held,
            'execution_leases':len(leases),'closed_execution_leases':sum(item['closed_at'] is not None for item in leases),
            'open_execution_leases':sum(item['closed_at'] is None for item in leases),
            'report_actions':len(actions),'completed_report_actions':sum(item['state']=='completed' for item in actions),
            'snapshot_rows':(result or {}).get('row_count'),
            'snapshot_unchanged_after_new_job':bool(result and control.get('snapshot_id')==result.get('snapshot_id') and control.get('export_sha256')==export_sha),
            'credits_unchanged_by_reporting':control.get('credits_unchanged_by_reporting',False),
            'kernel_gpu_seconds':summary.get('native_kernel_seconds'),'actual_fiat_usd':summary.get('actual_fiat_usd'),
            'rate_statuses':sorted({item['rate_status'] for item in leases}),
            'external_commands':sum(item['kind']=='external_command' for item in events),
            'external_http':sum(item['kind']=='external_http' for item in events),'model_starts':0,'gpu_calls':0,
            'job_receipts':jobs,'lease_receipts':leases,
            'action_receipts':[{key:item[key] for key in ['id','state','error_code']} for item in actions]}
    @app.post('/_fixture/expire-stepup')
    def expire_stepup():
        with db.transaction() as conn:
            conn.execute("UPDATE session_stepups SET expires_at=clock_timestamp()-interval '1 second' WHERE token_hash IN (SELECT token_hash FROM sessions WHERE user_id='user_operator')")
        return {'expired':True}
    guards(folder)
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def worker(folder,staff=False):
    custody();guards(folder)
    from services.api import worker as jobs,admin,db
    while True:
        if staff:
            with db.transaction() as conn:
                assert not conn.execute("SELECT 1 FROM admin_actions WHERE state='queued' AND kind<>'operations.execution_report'").fetchone()
            worked=admin.run_once()
        else:worked=jobs.run_once('interactive')
        if not worked:time.sleep(.05)


def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/execution-leases-browser'/stamp;folder.mkdir(parents=True)
    base=os.environ['TULSHE_VERIFY_DATABASE_URL']
    assert conninfo_to_dict(base).get('host') in {'127.0.0.1','localhost'}
    schema='qa_execution_browser_'+secrets.token_hex(12);created=False
    ports={name:free_port() for name in ['api','web']}
    while len(set(ports.values()))!=2:ports['web']=free_port()
    fields={'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','LC_CTYPE','TZ','TMPDIR','CI','PLAYWRIGHT_BROWSERS_PATH'}
    env={key:value for key,value in os.environ.items() if key in fields}
    env.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=f"http://127.0.0.1:{ports['web']}",
        TULSHE_GPU_PROFILE='two-a100',TULSHE_OBJECT_ENCRYPTION='0',TULSHE_SAFETY_MODE='development',
        TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_STORAGE_BACKEND='local',TULSHE_DECODE_MODE='disabled',
        TULSHE_EXECUTION_BROWSER_SCHEMA=schema,TULSHE_EXECUTION_BROWSER_FIXTURE=str(folder/'fixture.json'),
        TULSHE_TRAINED_REGISTRY=str(folder/'registry'),TULSHE_LINEAGE_ROOT=str(folder/'lineage'),
        PYTHONUNBUFFERED='1',NVIDIA_VISIBLE_DEVICES='void',CUDA_VISIBLE_DEVICES='')
    for feature in ['TEXT','SGLANG_TEXT','FIXED_JSON_FIXTURE','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:
        env['TULSHE_'+feature+'_ENABLED']='0'
    node=shutil.which('node')
    if not node:raise RuntimeError('Node 22 is required for the real browser campaign.')
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:{ports['web']},strictPort:true,proxy:{{'/v1':'http://127.0.0.1:{ports['api']}'}}}}}});\n")
    playwright=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
    (folder/'playwright.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(playwright))};export default defineConfig({{testDir:{json.dumps(str(Path(__file__).parent))},testMatch:'browser.spec.ts',workers:1,retries:0,timeout:300000,use:{{browserName:'chromium',actionTimeout:20000,navigationTimeout:20000,trace:'off',screenshot:'off',video:'off',acceptDownloads:true}},outputDir:{json.dumps(str(folder/'test-output'))},reporter:[['list'],['json',{{outputFile:{json.dumps(str(folder/'report.json'))}}}]]}});\n")
    result={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Real isolated PostgreSQL/API/CPU fixture worker/admin/Vite/Chromium; no native models or actual GPU attribution.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'schema':schema,'ports':ports,'main_application_rows_modified':False,'schema_removed':False,
        'processes_stopped':False,'ports_released':False,'model_starts':0,'docker_operations':0,'gpu_calls':0}
    before=snapshot();processes=[];handles=[];phase='schema'
    try:
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created=True
        def launch(role,args,cwd=ROOT):
            handle=(folder/(role+'.log')).open('w');handles.append(handle)
            process=subprocess.Popen(args,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
            processes.append(process);return process
        phase='services'
        launch('api',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'api','--folder',str(folder),'--port',str(ports['api'])])
        launch('web',[node,'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')
        with httpx.Client(timeout=2,trust_env=False) as client:
            for url in [f"http://127.0.0.1:{ports['api']}/healthz",f"http://127.0.0.1:{ports['web']}/"]:
                deadline=time.monotonic()+45
                while True:
                    if any(process.poll() is not None for process in processes):raise RuntimeError('Owned fixture service exited.')
                    try:
                        if client.get(url).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Owned fixture service readiness expired.')
                    time.sleep(.1)
            launch('worker',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'worker','--folder',str(folder)])
            launch('admin-worker',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'admin-worker','--folder',str(folder)])
            phase='browser'
            browser=launch('browser',[node,'node_modules/@playwright/test/cli.js','test','--config',str(folder/'playwright.mjs')],ROOT/'apps/web')
            try:code=browser.wait(timeout=340)
            except subprocess.TimeoutExpired:stop(browser);raise
            result['browser_exit_code']=code
            result['canonical']=client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence").json()
            if (folder/'browser-checks.json').exists():result['checks']=json.loads((folder/'browser-checks.json').read_text())
            if (folder/'report.json').exists():
                report=json.loads((folder/'report.json').read_text())
                result['browser_stats']={key:report['stats'][key] for key in ['expected','unexpected','skipped','flaky']}
                result['private_browser_report_sha256']=hashlib.sha256((folder/'report.json').read_bytes()).hexdigest()
            result['passed']=code==0
    except BaseException as error:result.update(failure_phase=phase,error_class=type(error).__name__)
    finally:
        for process in reversed(processes):stop(process)
        for handle in handles:handle.close()
        result['processes_stopped']=all(process.poll() is not None for process in processes)
        result['owned_processes_stopped']=result['processes_stopped']
        if created:
            try:
                with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                result['schema_removed']=True
            except Exception as error:result.update(passed=False,cleanup_error_class=type(error).__name__)
        result['disposable_schema_removed']=result['schema_removed']
        import socket
        released=[]
        for port in ports.values():
            with socket.socket() as sock:
                sock.settimeout(1);released.append(sock.connect_ex(('127.0.0.1',port))!=0)
        result['ports_released']=all(released)
        if not (result['schema_removed'] and result['processes_stopped'] and result['ports_released']):result['passed']=False
        after=snapshot();result.update(source_before=before,source_after=after,source_unchanged=before==after,
            completed_at=datetime.now(timezone.utc).isoformat(),private_logs=str(folder))
        if before!=after:result['passed']=False
        for path in [Path(__file__),Path(__file__).with_name('browser.spec.ts')]:
            if path.exists():result.setdefault('verifier_sha256',{})[str(path.relative_to(ROOT))]=hashlib.sha256(path.read_bytes()).hexdigest()
        OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json')
        target.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'passed':result['passed'],'output':str(target),'private_logs':str(folder),'failure_phase':result.get('failure_phase')}))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','worker','admin-worker','run'])
    parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int)
    args=parser.parse_args()
    if args.action=='api':api(args.folder,args.port)
    elif args.action in {'worker','admin-worker'}:worker(args.folder,args.action=='admin-worker')
    else:run()
