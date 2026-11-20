"""Disposable browser/API campaign with synthetic licensed pages and no live search.

The fixture owns a PostgreSQL schema and two local processes. It never restarts
the main app, enables its profiles, or permits remote Python TCP connections.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))


def api(folder):
    import socket
    from fastapi import Body
    from services.api import billing,config,crypto,db,worker
    from services.api.test_web_research import configure_web_profile,synthetic_request
    from services.research import web
    config.DATA_ROOT=folder
    config.WEB_ORIGIN='http://localhost:5175'
    crypto.create_keyring(folder/'keys')
    db.migrate()
    path,raw=configure_web_profile(folder/'operator')
    os.environ['TULSHE_RESEARCH_WEB_ENABLED']='1'
    os.environ['TULSHE_RESEARCH_WEB_PROFILE_FILE']=str(path)
    os.environ['TULSHE_CRYPTO_KEYRING_FILE']=str(folder/'keys')
    with db.transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES('web_owner','web_owner@example.test','Synthetic web owner',true)")
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('web_workspace','Synthetic web workspace','creator')")
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('web_workspace','web_owner','owner')")
        billing.grant(conn,'web_workspace','allowance',5000,'synthetic-browser-funding')
    (folder/'actors.json').write_text(json.dumps({'owner':{'user':'web_owner','workspace':'web_workspace'}}))
    seen=[]; real_run=web.run_web_research
    def run(*args,**kwargs):
        return real_run(*args,**kwargs,_request=synthetic_request(seen))
    web.run_web_research=run
    real_connect=socket.create_connection
    def local_only(address,*args,**kwargs):
        if address[0] not in {'localhost','127.0.0.1','::1'}:
            raise RuntimeError('Remote TCP is forbidden by this synthetic fixture')
        return real_connect(address,*args,**kwargs)
    socket.create_connection=local_only
    from services.api.main import app
    @app.post('/_fixture/source-policy')
    def change(body:dict=Body(...)):
        if body.get('enabled') is False:os.environ['TULSHE_RESEARCH_WEB_ENABLED']='0'
        else:
            path.write_text(json.dumps(raw));os.environ['TULSHE_RESEARCH_WEB_ENABLED']='1'
        return {'enabled':os.getenv('TULSHE_RESEARCH_WEB_ENABLED')=='1'}
    @app.get('/_fixture/evidence')
    def evidence():
        with db.transaction() as conn:
            rows=conn.execute('SELECT id,state,charged_credits,released_credits,payload,result FROM jobs ORDER BY created_at').fetchall()
            return {'jobs':rows,'mocked_request_count':len(seen),
                    'held_credits':conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'],
                    'journals_unbalanced':conn.execute('SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q').fetchone()['n']}
    def work():
        while True:
            try:
                if not worker.run_once('research'):time.sleep(.05)
            except Exception:time.sleep(.1)
    threading.Thread(target=work,daemon=True).start()
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=8025,lifespan='off',access_log=False)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)


def campaign():
    import httpx,psycopg
    from psycopg import sql
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/web-research-fixture'/stamp;folder.mkdir(parents=True)
    dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL','postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe')
    schema='web_research_'+secrets.token_hex(8)
    with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    env=dict(os.environ,DATABASE_URL=psycopg.conninfo.make_conninfo(dsn,options='-csearch_path='+schema),
             TULSHE_DATA_ROOT=str(folder),TULSHE_WEB_ORIGIN='http://localhost:5175',
             TULSHE_SAFETY_MODE='development',TULSHE_RESEARCH_WEB_ENABLED='1',TULSHE_RESEARCH_MODEL_ENABLED='0',
             TULSHE_RESEARCH_ENABLED='0',TULSHE_PROVIDER_ENABLED='0',TULSHE_WEB_APPROVED_RESEARCH='1',
             TULSHE_WEB_RESEARCH_ACTORS=str(folder/'actors.json'))
    processes=[];handles=[];reports=[];passed=True
    try:
        for role,cmd,cwd in [('api',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'api','--folder',str(folder)],ROOT),
            ('web',[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')]:
            if role=='web':
                vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
                (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:5175,strictPort:true,proxy:{{'/v1':'http://127.0.0.1:8025'}}}}}});\n")
            log=(folder/(role+'.log')).open('w');handles.append(log)
            process=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
            processes.append(process)
        with httpx.Client(timeout=1,trust_env=False) as client:
            for url in ('http://127.0.0.1:8025/healthz','http://127.0.0.1:5175'):
                deadline=time.monotonic()+45
                while True:
                    if any(p.poll() is not None for p in processes):raise RuntimeError('An owned fixture process exited')
                    try:
                        if client.get(url).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Owned fixture startup deadline')
                    time.sleep(.2)
            for engine in ('chromium','firefox','webkit'):
                output=folder/('browser-'+engine)
                runenv={**env,'TULSHE_BROWSER':engine,'TULSHE_WEB_OUTPUT':str(output)}
                private_env=ROOT/'.tools/playwright-deps/env.json'
                if private_env.is_file():
                    codec=json.loads(private_env.read_text())
                    if engine!='webkit':codec.pop('TULSHE_PLAYWRIGHT_EXECUTABLE_PATH',None)
                    codec.pop('TULSHE_BROWSER',None)
                    runenv.update(codec)
                result=subprocess.run([str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),'node_modules/@playwright/test/cli.js','test','backend-approved-web.spec.ts'],cwd=ROOT/'apps/web',env=runenv,capture_output=True,text=True,timeout=240)
                (folder/(engine+'.log')).write_text(result.stdout+result.stderr)
                print(engine,'exit',result.returncode,flush=True)
                source=Path(str(output)+'-results.json')
                raw_report=source.read_bytes();browser=json.loads(raw_report)
                cases=[]
                def collect(suite):
                    for spec in suite.get('specs',[]):
                        for case in spec['tests']:
                            last=case['results'][-1]
                            cases.append({'title':spec['title'],'status':last['status'],'duration_ms':last['duration'],'engine':case['projectName']})
                    for child in suite.get('suites',[]):collect(child)
                for suite in browser['suites']:collect(suite)
                reports.append({'engine':engine,'exit_code':result.returncode,'private_report_sha256':hashlib.sha256(raw_report).hexdigest(),
                                'counts':{key:browser['stats'][key] for key in ['expected','skipped','unexpected','flaky']},'cases':cases})
                passed=passed and result.returncode==0
            snapshot=client.get('http://127.0.0.1:8025/_fixture/evidence').json()
        result={'schema_version':'1.0.0','executed_at':datetime.now(timezone.utc).isoformat(),
                'scope':'Actual desktop browser and canonical PostgreSQL/API against strictly injected synthetic search/pages; no real search deployment, supplier call, model inference or production qualification.',
                'passed':passed,'reports':reports,'canonical':snapshot,
                'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__).resolve(),ROOT/'services/research/web.py',ROOT/'services/api/research_web.py',ROOT/'services/api/worker.py',ROOT/'services/api/jobs.py',ROOT/'apps/web/src/composer.ts',ROOT/'apps/web/tests/browser/backend-approved-web.spec.ts']},
                'disposable_schema_removed':False,'fixture_processes_stopped':False}
    finally:
        for process in reversed(processes):stop(process)
        for handle in handles:handle.close()
        with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
    result.update(disposable_schema_removed=True,fixture_processes_stopped=True)
    out=ROOT/'artifacts/verification/general-web/browser.json';out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():
        prior=out.read_bytes();archive=out.with_name('browser-history-'+hashlib.sha256(prior).hexdigest()[:12]+'.json')
        if not archive.exists():archive.write_bytes(prior)
    out.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':passed,'output':str(out.relative_to(ROOT)),'private_logs':str(folder.relative_to(ROOT))}))
    if not passed:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','run']);parser.add_argument('--folder',type=Path)
    args=parser.parse_args()
    if args.action=='api':api(args.folder)
    else:campaign()
