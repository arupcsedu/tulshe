"""Own a disposable PostgreSQL schema/API/Vite/Chromium pagination campaign."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/verification/project-asset-pagination'


def api(folder,port):
    from services.api import config,db
    from services.api.main import app
    from tests.verification.project_asset_pagination.test_api import sources
    db.migrate()
    with db.transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name) VALUES('pagination_owner','pagination@example.test','Independent pagination owner')")
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('pagination_workspace','Pagination fixture','creator')")
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('pagination_workspace','pagination_owner','owner')")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('pagination_project','pagination_workspace','Independent paginated project')")
    owner={'db':db,'project':'pagination_project','workspace':'pagination_workspace'}
    ids=sources(owner,237,prefix='pagination_source');clip,master=ids[-3:-1]
    with db.transaction() as conn:
        conn.execute("UPDATE assets SET filename='older-saved-clip.png' WHERE id=%s",(clip,))
        conn.execute("UPDATE assets SET filename='older-last-library-file.png' WHERE id=%s",(ids[-1],))
        conn.execute("UPDATE assets SET filename='older-original-master.wav',mime_type='audio/wav',metadata=%s WHERE id=%s",(db.jsonb({'manifest':{'duration_ms':5000}}),master))
        timeline={'clips':[{'asset_id':clip,'duration_ms':1000,'offset_ms':0,'fade_in_ms':0,'fade_out_ms':0}],
                  'master_asset_id':master,'master_offset_ms':0,'captions':[],'width':320,'height':256}
        conn.execute("UPDATE projects SET timeline=%s WHERE id='pagination_project'",(db.jsonb(timeline),))
    fixture={'api':f'http://127.0.0.1:{port}','web':os.environ['TULSHE_WEB_ORIGIN'],
             'user':'pagination_owner','workspace':'pagination_workspace','project':'pagination_project',
             'clip':clip,'master':master,'asset_count':len(ids)}
    (folder/'fixture.json').write_text(json.dumps(fixture))
    @app.get('/_fixture/evidence')
    def evidence():
        with db.transaction() as conn:
            return {key:conn.execute(query).fetchone()['n'] for key,query in {
                'jobs':'SELECT count(*) n FROM jobs','reservations':'SELECT count(*) n FROM reservations',
                'held_credits':'SELECT COALESCE(sum(held),0) n FROM credit_lots',
                'project_assets':"SELECT count(*) n FROM assets WHERE project_id='pagination_project'"}.items()}
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));return probe.getsockname()[1]


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)


def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/project-asset-pagination'/stamp;folder.mkdir(parents=True)
    dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL','postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe')
    schema='qa_asset_browser_'+secrets.token_hex(12)
    with psycopg.connect(dsn,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    api_port=free_port();web_port=free_port()
    env={key:value for key,value in os.environ.items() if not key.startswith('TULSHE_') and key!='DATABASE_URL'}
    env.update(DATABASE_URL=make_conninfo(dsn,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
               TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=f'http://127.0.0.1:{web_port}',
               TULSHE_GPU_PROFILE='two-a100',TULSHE_OBJECT_ENCRYPTION='0',TULSHE_SAFETY_MODE='development',
               TULSHE_PAGINATION_FIXTURE=str(folder/'fixture.json'),PYTHONUNBUFFERED='1')
    for feature in ['TEXT','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:
        env['TULSHE_'+feature+'_ENABLED']='0'
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:{web_port},strictPort:true,proxy:{{'/v1':'http://127.0.0.1:{api_port}'}}}}}});\n")
    playwright=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
    (folder/'playwright.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(playwright))};export default defineConfig({{testDir:{json.dumps(str(Path(__file__).parent))},testMatch:'browser.spec.ts',workers:1,timeout:60000,use:{{browserName:'chromium'}},outputDir:{json.dumps(str(folder/'test-output'))},reporter:[['list'],['json',{{outputFile:{json.dumps(str(folder/'report.json'))}}}]]}});\n")
    processes=[];handles=[];result={}
    before={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [
        ROOT/'services/api/editing.py',ROOT/'services/api/asset_cursor.py',
        ROOT/'services/api/migrations/034_project_asset_pagination.sql',
        ROOT/'apps/web/src/project/ProjectDetail.tsx',ROOT/'apps/web/src/App.tsx',
        ROOT/'apps/web/src/project/assets.ts',ROOT/'tools/contracts.py',ROOT/'contracts/openapi.json']}
    try:
        for role,cmd,cwd in [
            ('api',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'api','--folder',str(folder),'--port',str(api_port)],ROOT),
            ('web',[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')]:
            handle=(folder/(role+'.log')).open('w');handles.append(handle)
            processes.append(subprocess.Popen(cmd,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT))
        with httpx.Client(timeout=1,trust_env=False) as client:
            for url in [f'http://127.0.0.1:{api_port}/healthz',f'http://127.0.0.1:{web_port}/']:
                deadline=time.monotonic()+40
                while True:
                    if any(process.poll() is not None for process in processes):raise RuntimeError('Owned fixture process exited; inspect private logs.')
                    try:
                        if client.get(url).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Owned fixture did not become healthy.')
                    time.sleep(.15)
            started=datetime.now(timezone.utc).isoformat()
            command=[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),'node_modules/@playwright/test/cli.js','test','--config',str(folder/'playwright.mjs')]
            process=subprocess.run(command,cwd=ROOT/'apps/web',env=env,capture_output=True,text=True,timeout=120)
            (folder/'browser.log').write_text(process.stdout+process.stderr)
            report=json.loads((folder/'report.json').read_text()) if (folder/'report.json').exists() else None
            canonical=client.get(f'http://127.0.0.1:{api_port}/_fixture/evidence').json()
            after={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in before}
            result={'schema_version':'1.0.0','observed_at_utc':started,'passed':process.returncode==0,
                    'scope':'Actual Chromium, isolated API and disposable PostgreSQL using 237 synthetic ready metadata rows. No uploaded-byte/decode, model, supplier or production qualification claimed.',
                    'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                    'product_source_before':before,'product_source_after':after,'product_source_unchanged':before==after,
                    'fixture_asset_count':237,'canonical':canonical,'browser_exit_code':process.returncode,
                    'browser_stats':{key:report['stats'][key] for key in ['expected','unexpected','skipped','flaky']} if report else None,
                    'private_browser_report_sha256':hashlib.sha256((folder/'report.json').read_bytes()).hexdigest() if report else None,
                    'collector_path':str(Path(__file__).resolve().relative_to(ROOT)),
                    'collector_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    'browser_spec_sha256':hashlib.sha256(Path(__file__).with_name('browser.spec.ts').read_bytes()).hexdigest(),
                    'model_starts':0,'generation_jobs':0,'gpu_calls':0,'main_application_rows_modified':False}
    finally:
        for process in reversed(processes):stop(process)
        for handle in handles:handle.close()
        with psycopg.connect(dsn,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
    result.update(disposable_schema_removed=True,owned_processes_stopped=True)
    OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json')
    target.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'output':str(target.relative_to(ROOT)),
                      'private_logs':str(folder.relative_to(ROOT)),'canonical':result['canonical']}))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','run'])
    parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int)
    args=parser.parse_args()
    if args.action=='api':api(args.folder,args.port)
    else:run()
