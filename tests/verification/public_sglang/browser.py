"""Real Chromium/ASGI/worker/private HTTP SG boundary, entirely synthetic CPU."""
from __future__ import annotations
import argparse
import asyncio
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
from fastapi import Request

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from tests.verification.gpu_deployment_web.browser import free_port,stop,snapshot
from tests.verification.public_sglang.fixtures import configuration,tokens,chunks,ANSWER,SECRET,DECOY_SECRET
OUT=ROOT/'artifacts/verification/public-sglang'


def record(folder,kind,**details):
    with (folder/'calls.jsonl').open('a') as stream:stream.write(json.dumps({'kind':kind,**details})+'\n')


def controls(folder):return json.loads((folder/'control.json').read_text())


def custody():
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema=os.environ['TULSHE_SG_BROWSER_SCHEMA']
    assert re.fullmatch(r'qa_sglang_browser_[0-9a-f]{24}',schema)
    assert conninfo_to_dict(config.DATABASE_URL)['options']=='-csearch_path='+schema
    assert config.ROOT==ROOT and config.DATA_ROOT==Path(os.environ['TULSHE_DATA_ROOT'])


def guards(folder,private_port):
    import httpx
    from services.workers import text_registry
    configured=text_registry.configuration;token=text_registry.token
    def cfg(profile='interactive'):
        record(folder,'configuration',profile=profile);return configured(profile)
    def secret(profile='interactive'):
        record(folder,'service_token',profile=profile);return token(profile)
    text_registry.configuration=cfg;text_registry.token=secret
    sync=httpx.Client.send;async_send=httpx.AsyncClient.send
    def permitted(request):
        if request.url.host!='127.0.0.1' or request.url.port!=private_port:
            record(folder,'forbidden_http');raise AssertionError('Only this owned private CPU fixture is reachable.')
    def send(client,request,**kwargs):permitted(request);return sync(client,request,**kwargs)
    async def send_async(client,request,**kwargs):permitted(request);return await async_send(client,request,**kwargs)
    httpx.Client.send=send;httpx.AsyncClient.send=send_async
    def deny(*args,**kwargs):record(folder,'external_command');raise AssertionError('No Docker/model/external command is authorized in this fixture.')
    subprocess.run=deny;subprocess.Popen=deny


def private_service(folder,port):
    from fastapi import FastAPI,Request
    from fastapi.responses import JSONResponse,StreamingResponse
    from services.workers import fixed_json
    app=FastAPI()
    def authorized(request):
        valid=request.headers.get('authorization')=='Bearer '+SECRET
        if not valid:record(folder,'forbidden_http')
        return valid
    @app.get('/health')
    def health(request:Request):
        assert authorized(request);return JSONResponse({'ready':controls(folder)['health']},status_code=200 if controls(folder)['health'] else 503)
    @app.get('/v1/models')
    def models(request:Request):
        assert authorized(request)
        return {'data':[{'id':json.loads((folder/'research-runtime.json').read_text())['model_id']}]}
    @app.post('/tokenize')
    async def tokenize(request:Request):
        assert authorized(request);body=await request.json();cfg=json.loads((folder/'research-runtime.json').read_text())
        assert body['model']==cfg['model_id'];record(folder,'tokenizer',structured=False)
        ids=tokens(body['messages']);return {'tokens':ids,'count':len(ids),'max_model_len':cfg['context_window']}
    @app.post('/tokenize/fixed-json')
    async def tokenize_json(request:Request):
        assert authorized(request);value=await request.json();cfg=json.loads((folder/'research-runtime.json').read_text())
        fixed_json.validate_tokenizer_request(value['request'],cfg,value['output_profile'])
        record(folder,'tokenizer',structured=True)
        ids=tokens(value['request']['messages'],body=value['request'])
        return {'tokens':ids,'count':len(ids),'max_model_len':cfg['context_window'],
            'request_sha256':fixed_json.digest(value['request']),'output_profile':value['output_profile']}
    @app.post('/v1/chat/completions')
    async def generate(request:Request):
        assert authorized(request);body=await request.json();cfg=json.loads((folder/'research-runtime.json').read_text())
        assert body['model']==cfg['model_id'] and 0<body['max_tokens']<=2000
        state=controls(folder);record(folder,'engine',structured='response_format' in body,max_tokens=body['max_tokens'])
        async def stream():
            try:
                frames=chunks(body,invalid=state['mode']=='invalid')
                yield frames[0]
                while not controls(folder)['release']:
                    if await request.is_disconnected():return
                    await asyncio.sleep(.02)
                for frame in frames[1:]:yield frame;await asyncio.sleep(.01)
            finally:record(folder,'engine_closed')
        return StreamingResponse(stream(),media_type='text/event-stream')
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def api(folder,port,private_port):
    custody()
    from services.api.seed import seed
    seed();guards(folder,private_port)
    from services.api import db
    from services.api.main import app
    @app.get('/_fixture/evidence')
    def evidence():
        with db.transaction() as conn:
            jobs=conn.execute('SELECT id,state,charged_credits,released_credits,result,output_text,payload FROM jobs ORDER BY created_at,id').fetchall()
            held=conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            attempts=conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']
            events=conn.execute("SELECT job_id,type,count(*) n FROM job_events WHERE type IN ('token','result') GROUP BY job_id,type").fetchall()
            json_tokens=conn.execute("SELECT count(*) n FROM job_events e JOIN jobs j ON j.id=e.job_id WHERE e.type='token' AND j.payload->'parameters'->>'output_preset'='answer-json-v1'").fetchone()['n']
            settlements=conn.execute("SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n']
        calls=[json.loads(line) for line in (folder/'calls.jsonl').read_text().splitlines()] if (folder/'calls.jsonl').exists() else []
        for job in jobs:
            payload=job.pop('payload');job.update(route=payload['route'],text_profile_sha256=payload.get('text_profile_sha256'))
        configuration_profiles=sorted({c['profile'] for c in calls if c['kind']=='configuration'})
        token_profiles=sorted({c['profile'] for c in calls if c['kind']=='service_token'})
        return {'jobs':jobs,'held_credits':held,'total_charge':sum(job['charged_credits'] for job in jobs),'inference_attempts':attempts,'settlements':settlements,'events':events,'json_token_events':json_tokens,
            'engine_requests':sum(c['kind']=='engine' for c in calls),'engine_closed':sum(c['kind']=='engine_closed' for c in calls),
            'configuration_profiles':configuration_profiles,'token_profiles':token_profiles,
            'research_profile_only':configuration_profiles==token_profiles==['research'],
            'interactive_requests':sum(c['kind'] in {'configuration','service_token'} and c['profile']!='research' for c in calls),
            'forbidden_http':sum(c['kind']=='forbidden_http' for c in calls),'external_commands':sum(c['kind']=='external_command' for c in calls)}
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def worker(folder,private_port):
    custody();guards(folder,private_port)
    from services.api import worker
    while True:
        if not worker.run_once('research'):time.sleep(.1)


def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    os.umask(0o077);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/public-sglang-browser'/stamp;folder.mkdir(parents=True)
    base=os.environ['TULSHE_VERIFY_DATABASE_URL'];assert conninfo_to_dict(base).get('host') in {'127.0.0.1','localhost'}
    schema='qa_sglang_browser_'+secrets.token_hex(12);created=False;processes=[];handles=[]
    ports={key:free_port() for key in ['api','web','engine']}
    while len(set(ports.values()))!=3:ports={key:free_port() for key in ports}
    decoy_port=free_port()
    while decoy_port in ports.values():decoy_port=free_port()
    node=shutil.which('node');assert node
    origin=f"http://127.0.0.1:{ports['engine']}";cfg=configuration(origin)
    (folder/'research-runtime.json').write_text(json.dumps(cfg));(folder/'research.token').write_text(SECRET)
    decoy={**deepcopy(cfg),'base_url':f'http://127.0.0.1:{decoy_port}','tokenizer_base_url':f'http://127.0.0.1:{decoy_port}','model_id':'interactive-decoy'}
    (folder/'interactive-runtime.json').write_text(json.dumps(decoy));(folder/'interactive.token').write_text(DECOY_SECRET)
    (folder/'control.json').write_text(json.dumps({'mode':'valid','release':False,'health':True}))
    fixture={'api':f"http://127.0.0.1:{ports['api']}",'web':f"http://127.0.0.1:{ports['web']}",'answer':ANSWER,
        'control_file':str(folder/'control.json'),'runtime_file':str(folder/'research-runtime.json'),'runtime':cfg,'checks_file':str(folder/'checks.json')}
    (folder/'fixture.json').write_text(json.dumps(fixture))
    env={key:value for key,value in os.environ.items() if key in {'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','TZ','TMPDIR','CI','PLAYWRIGHT_BROWSERS_PATH','LD_LIBRARY_PATH'}}
    env.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=fixture['web'],TULSHE_SG_BROWSER_SCHEMA=schema,
        TULSHE_SG_BROWSER_FIXTURE=str(folder/'fixture.json'),TULSHE_SGLANG_TEXT_ENABLED='1',TULSHE_GPU_PROFILE='two-a100',
        TULSHE_RESEARCH_RUNTIME_FILE=str(folder/'research-runtime.json'),TULSHE_RESEARCH_TOKEN_FILE=str(folder/'research.token'),
        TULSHE_TEXT_RUNTIME_FILE=str(folder/'interactive-runtime.json'),TULSHE_TEXT_TOKEN_FILE=str(folder/'interactive.token'),
        TULSHE_OBJECT_ENCRYPTION='0',TULSHE_SAFETY_MODE='development',TULSHE_TRAINED_REGISTRY=str(folder/'registry'),
        TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_TEXT_ATTEMPT_DB=str(folder/'attempts.sqlite'),
        PYTHONUNBUFFERED='1',NVIDIA_VISIBLE_DEVICES='void',CUDA_VISIBLE_DEVICES='')
    for name in ['TEXT','FIXED_JSON_FIXTURE','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:env['TULSHE_'+name+'_ENABLED']='0'
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    vite_config={'root':str(ROOT/'apps/web'),'server':{'port':ports['web'],'strictPort':True,'proxy':{'/v1':fixture['api']}}}
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{..."+json.dumps(vite_config)+",plugins:[react()]});\n")
    playwright=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
    (folder/'playwright.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(playwright))};export default defineConfig({{testDir:{json.dumps(str(Path(__file__).parent))},testMatch:'browser.spec.ts',workers:1,retries:0,timeout:180000,use:{{browserName:'chromium',trace:'off',screenshot:'off',video:'off'}},outputDir:{json.dumps(str(folder/'test-output'))},reporter:[['list'],['json',{{outputFile:{json.dumps(str(folder/'report.json'))}}}]]}});\n")
    before=snapshot();out={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Actual Chromium/ASGI/Vite/real research-queue worker and authenticated local private tokenizer/stream HTTP fixture; CPU synthetic qualification facts only, no actual native tokenizer/model/GPU/retrieval/provider qualification.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'source_state':'Exact whole-source hashes bind the candidate including any uncommitted patch.',
        'schema':schema,'ports':ports,'main_application_rows_modified':False,'disposable_schema_removed':False,'owned_processes_stopped':False}
    phase='schema'
    try:
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created=True
        def launch(name,args,cwd=ROOT):
            handle=(folder/(name+'.log')).open('w');handles.append(handle)
            process=subprocess.Popen(args,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True);processes.append(process);return process
        phase='services'
        script=str(Path(__file__).resolve());python=str(ROOT/'.venv/bin/python')
        launch('private-service',[python,script,'private','--folder',str(folder),'--port',str(ports['engine'])])
        launch('api',[python,script,'api','--folder',str(folder),'--port',str(ports['api']),'--private-port',str(ports['engine'])])
        launch('web',[node,'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')
        with httpx.Client(timeout=2,trust_env=False) as client:
            for url in [origin+'/health',fixture['api']+'/healthz',fixture['web']+'/']:
                deadline=time.monotonic()+45
                while True:
                    if any(p.poll() is not None for p in processes):raise RuntimeError('Owned fixture exited before readiness.')
                    try:
                        if client.get(url,headers={'Authorization':'Bearer '+SECRET}).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Owned fixture readiness deadline.')
                    time.sleep(.15)
            launch('worker',[python,script,'worker','--folder',str(folder),'--private-port',str(ports['engine'])])
            phase='browser';browser=launch('browser',[node,'node_modules/@playwright/test/cli.js','test','--config',str(folder/'playwright.mjs')],ROOT/'apps/web')
            try:code=browser.wait(timeout=240)
            except subprocess.TimeoutExpired:stop(browser);raise
            out['browser_exit_code']=code;out['canonical']=client.get(fixture['api']+'/_fixture/evidence').json()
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
                with psycopg.connect(base,autocommit=True) as conn:
                    conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                    assert conn.execute('SELECT to_regnamespace(%s)',(schema,)).fetchone()[0] is None
                out['disposable_schema_removed']=True
            except Exception as error:out.update(passed=False,cleanup_error_class=type(error).__name__)
        try:
            import socket
            for port in ports.values():
                with socket.socket() as stream:
                    stream.settimeout(1)
                    if stream.connect_ex(('127.0.0.1',port))==0:raise RuntimeError('Owned fixture listener remains.')
                with socket.socket() as stream:
                    stream.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);stream.bind(('127.0.0.1',port))
            out['owned_ports_released']=True
        except Exception as error:out.update(passed=False,port_cleanup_error_class=type(error).__name__)
        after=snapshot();out.update(source_before=before,source_after=after,source_unchanged=before==after,
            completed_at=datetime.now(timezone.utc).isoformat(),private_logs=str(folder))
        if before!=after or not out['owned_processes_stopped'] or not out['disposable_schema_removed']:out['passed']=False
        OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json');target.write_text(json.dumps(out,indent=2)+'\n')
        print(json.dumps({'passed':out['passed'],'receipt':str(target),'private_logs':str(folder),'failure_phase':out.get('failure_phase')}))
    if not out['passed']:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['private','api','worker','run'])
    parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int);parser.add_argument('--private-port',type=int);args=parser.parse_args()
    if args.action=='private':private_service(args.folder,args.port)
    elif args.action=='api':api(args.folder,args.port,args.private_port)
    elif args.action=='worker':worker(args.folder,args.private_port)
    else:run()
