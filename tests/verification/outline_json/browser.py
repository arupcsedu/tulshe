"""Independent real browser/API/worker proof for two synthetic JSON presets."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
from copy import deepcopy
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
from tests.verification.outline_json.fixtures import ANSWER,OUTLINE,HASHES,VALUES,packed
OUT=ROOT/'artifacts/verification/outline-json'


def custody():
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema=os.environ['TULSHE_OUTLINE_BROWSER_SCHEMA']
    assert re.fullmatch(r'qa_outline_browser_[0-9a-f]{24}',schema)
    assert conninfo_to_dict(config.DATABASE_URL)['options']=='-csearch_path='+schema
    assert config.ROOT==ROOT and config.DATA_ROOT==Path(os.environ['TULSHE_DATA_ROOT'])


def record(folder,kind):
    with (folder/'calls.jsonl').open('a') as stream:stream.write(json.dumps({'kind':kind})+'\n')


def guards(folder):
    import httpx
    def deny(*args,**kwargs):record(folder,'external_command');raise AssertionError('No external command is permitted by this text-only fixture.')
    def http(*args,**kwargs):record(folder,'external_http');raise AssertionError('No outbound HTTP is permitted by this synthetic fixture.')
    subprocess.run=deny;subprocess.Popen=deny;httpx.Client.send=http;httpx.AsyncClient.send=http


def authority(folder):
    from services.api import fixed_json
    original=fixed_json.resolve
    def resolve(value,*,preset_id=ANSWER):
        if preset_id==OUTLINE and json.loads((folder/'control.json').read_text()).get('withdraw_outline'):
            raise fixed_json.protocol.FixedJSONError('OUTPUT_PROFILE_UNAVAILABLE')
        return original(value,preset_id=preset_id)
    fixed_json.resolve=resolve


def api(folder,port):
    custody()
    from services.api.seed import seed
    seed()
    from services.api import db
    from services.api.main import app
    fixture={'api':f'http://127.0.0.1:{port}','web':os.environ['TULSHE_WEB_ORIGIN'],'values':VALUES,'schema_hashes':HASHES,
        'control_file':str(folder/'control.json'),'checks_file':str(folder/'checks.json')}
    (folder/'control.json').write_text(json.dumps({'mode':'valid','release':False,'withdraw_outline':False}))
    (folder/'fixture.json').write_text(json.dumps(fixture))
    @app.get('/_fixture/evidence')
    def evidence():
        with db.transaction() as conn:
            jobs=conn.execute("SELECT id,state,charged_credits,released_credits,result,output_text,payload FROM jobs ORDER BY created_at,id").fetchall()
            held=conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            result_events=conn.execute("SELECT count(*) n FROM job_events WHERE type='result'").fetchone()['n']
            structured_events=conn.execute("SELECT e.type,count(*) n FROM job_events e JOIN jobs j ON j.id=e.job_id WHERE j.payload->'parameters' ? 'output_preset' GROUP BY e.type").fetchall()
        counters={row['type']:row['n'] for row in structured_events}
        calls=[json.loads(line)['kind'] for line in (folder/'calls.jsonl').read_text().splitlines()] if (folder/'calls.jsonl').exists() else []
        for job in jobs:
            payload=job.pop('payload');job['preset_id']=payload['parameters'].get('output_preset','plain')
        return {'jobs':jobs,'held_credits':held,'total_charge':sum(job['charged_credits'] for job in jobs),
            'total_released':sum(job['released_credits'] for job in jobs),'result_events':result_events,
            'structured_result_events':counters.get('result',0),'structured_token_events':counters.get('token',0),
            'fixture_calls':calls.count('fixture'),'fixture_closed':calls.count('fixture_closed'),
            'native_calls':calls.count('native'),'provider_calls':calls.count('provider'),
            'external_http':calls.count('external_http'),'external_commands':calls.count('external_command'),
            'gpu_calls':0,'model_starts':0}
    authority(folder);guards(folder)
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def worker(folder):
    custody()
    from services.api import worker,fixed_json
    from services.workers import text_client
    original=fixed_json.fixture_result
    def result(accepted):
        record(folder,'fixture')
        try:
            baseline=original(accepted) # Production validation before the synthetic wait.
            state=json.loads((folder/'control.json').read_text());mode=state['mode'];deadline=time.monotonic()+30
            while not json.loads((folder/'control.json').read_text())['release']:
                if time.monotonic()>deadline:raise TimeoutError('The synthetic fixture was not released.')
                time.sleep(.02)
            value=deepcopy(VALUES[accepted['parameters']['output_preset']])
            if mode=='invalid':value['unauthorized_tool']={'name':'forbidden'}
            baseline.update(text=packed(value),structured_output={'value':value,'output_profile':deepcopy(accepted['output_profile'])})
            return baseline
        finally:record(folder,'fixture_closed')
    def native(*args,**kwargs):record(folder,'native');raise AssertionError('Native calls are forbidden in this fixture.')
    fixed_json.fixture_result=result;text_client.generate_text=native;text_client.preflight_fixed_json=native
    from services.api import provider_bridge
    def provider(*args,**kwargs):record(folder,'provider');raise AssertionError('Provider calls are forbidden.')
    provider_bridge.run_live_provider=provider
    authority(folder);guards(folder)
    while True:
        if not worker.run_once('interactive'):time.sleep(.1)


def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    os.umask(0o077);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/outline-json-browser'/stamp;folder.mkdir(parents=True)
    base=os.environ['TULSHE_VERIFY_DATABASE_URL'];assert conninfo_to_dict(base).get('host') in {'127.0.0.1','localhost'}
    schema='qa_outline_browser_'+secrets.token_hex(12);created=False;processes=[];handles=[]
    ports={'api':free_port(),'web':free_port()}
    while len(set(ports.values()))!=2:ports['web']=free_port()
    node=shutil.which('node');assert node
    env={key:value for key,value in os.environ.items() if key in {'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','TZ','TMPDIR','CI','PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=f"http://127.0.0.1:{ports['web']}",
        TULSHE_OUTLINE_BROWSER_SCHEMA=schema,TULSHE_OUTLINE_BROWSER_FIXTURE=str(folder/'fixture.json'),
        TULSHE_FIXED_JSON_FIXTURE_ENABLED='1',TULSHE_GPU_PROFILE='two-a100',TULSHE_OBJECT_ENCRYPTION='0',
        TULSHE_SAFETY_MODE='development',TULSHE_TRAINED_REGISTRY=str(folder/'registry'),
        TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_DECODE_MODE='disabled',PYTHONUNBUFFERED='1',NVIDIA_VISIBLE_DEVICES='void',CUDA_VISIBLE_DEVICES='')
    for name in ['TEXT','SGLANG_TEXT','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:env['TULSHE_'+name+'_ENABLED']='0'
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:{ports['web']},strictPort:true,proxy:{{'/v1':'http://127.0.0.1:{ports['api']}'}}}}}});\n")
    playwright=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
    (folder/'playwright.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(playwright))};export default defineConfig({{testDir:{json.dumps(str(Path(__file__).parent))},testMatch:'browser.spec.ts',workers:1,retries:0,timeout:240000,use:{{browserName:'chromium',actionTimeout:20000,navigationTimeout:20000,trace:'off',screenshot:'off',video:'off'}},outputDir:{json.dumps(str(folder/'test-output'))},reporter:[['list'],['json',{{outputFile:{json.dumps(str(folder/'report.json'))}}}]]}});\n")
    before=snapshot();out={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Actual Chromium, isolated-schema PostgreSQL/API/Vite and CPU worker; independently specified answer/outline outputs and per-outline synthetic authority withdrawal; no native model/tokenizer qualification.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'source_state':'Exact source hashes bind code and independent verifier inputs.',
        'schema':schema,'ports':ports,'main_application_rows_modified':False,'disposable_schema_removed':False,'owned_processes_stopped':False}
    phase='schema'
    try:
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created=True
        def launch(name,args,cwd=ROOT):
            handle=(folder/(name+'.log')).open('w');handles.append(handle)
            process=subprocess.Popen(args,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True);processes.append(process);return process
        phase='services'
        launch('api',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'api','--folder',str(folder),'--port',str(ports['api'])])
        launch('web',[node,'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')
        with httpx.Client(timeout=1,trust_env=False) as client:
            for url in [f"http://127.0.0.1:{ports['api']}/healthz",f"http://127.0.0.1:{ports['web']}/"]:
                deadline=time.monotonic()+45
                while True:
                    if any(process.poll() is not None for process in processes):raise RuntimeError('Owned fixture exited before readiness.')
                    try:
                        if client.get(url).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Fixture readiness expired.')
                    time.sleep(.15)
            launch('worker',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'worker','--folder',str(folder)])
            phase='browser';browser=launch('browser',[node,'node_modules/@playwright/test/cli.js','test','--config',str(folder/'playwright.mjs')],ROOT/'apps/web')
            try:code=browser.wait(timeout=270)
            except subprocess.TimeoutExpired:stop(browser);raise
            out['browser_exit_code']=code;out['canonical']=client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence").json()
            if (folder/'checks.json').exists():out['checks']=json.loads((folder/'checks.json').read_text())
            if (folder/'report.json').exists():
                stats=json.loads((folder/'report.json').read_text())['stats'];out['browser_stats']={key:stats[key] for key in ['expected','unexpected','skipped','flaky']}
                out['private_report_sha256']=hashlib.sha256((folder/'report.json').read_bytes()).hexdigest()
            out['passed']=code==0
    except BaseException as error:out.update(error_class=type(error).__name__,failure_phase=phase)
    finally:
        for process in reversed(processes):stop(process)
        for handle in handles:handle.close()
        out['owned_processes_stopped']=all(process.poll() is not None for process in processes)
        if created:
            try:
                with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                out['disposable_schema_removed']=True
            except Exception as error:out.update(passed=False,cleanup_error_class=type(error).__name__)
        import socket
        released=[]
        for port in ports.values():
            with socket.socket() as stream:
                stream.settimeout(1);released.append(stream.connect_ex(('127.0.0.1',port))!=0)
        out['ports_released']=all(released)
        if not (out['ports_released'] and out['disposable_schema_removed'] and out['owned_processes_stopped']):out['passed']=False
        after=snapshot();out.update(source_before=before,source_after=after,source_unchanged=before==after,
            completed_at=datetime.now(timezone.utc).isoformat(),private_logs=str(folder))
        if before!=after:out['passed']=False
        OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json');target.write_text(json.dumps(out,indent=2)+'\n')
        print(json.dumps({'passed':out['passed'],'receipt':str(target),'private_logs':str(folder),'failure_phase':out.get('failure_phase')}))
    if not out['passed']:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','worker','run'])
    parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int);args=parser.parse_args()
    if args.action=='api':api(args.folder,args.port)
    elif args.action=='worker':worker(args.folder)
    else:run()
