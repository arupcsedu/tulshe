"""Independent real browser/API/worker proof for a durable synthetic calculator workflow."""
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
import traceback
from fastapi import Request

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from tests.verification.gpu_deployment_web.browser import free_port,stop,snapshot
from tests.verification.calculator_tools.fixtures import PRESET,TOOL,CALL,FINAL,ARGUMENTS,LARGE_ARGUMENTS,ANSWER,reference,packed,digest
OUT=ROOT/'artifacts/verification/calculator-tools'


def custody():
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema=os.environ['TULSHE_CALCULATOR_BROWSER_SCHEMA']
    assert re.fullmatch(r'qa_calculator_browser_[0-9a-f]{24}',schema)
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
    from services.api import fixed_tools
    original=fixed_tools.resolve
    def resolve(value):
        if json.loads((folder/'control.json').read_text()).get('withdraw'):
            raise fixed_tools.protocol.FixedToolError('TOOL_PROFILE_UNAVAILABLE')
        return original(value)
    fixed_tools.resolve=resolve


def temporal_address():
    value=os.environ['TULSHE_VERIFY_TEMPORAL_ADDRESS']
    assert value==os.environ['TEMPORAL_ADDRESS']==os.environ['TULSHE_TEMPORAL_ADDRESS']
    assert value.startswith(('127.0.0.1:','localhost:')) and value.rsplit(':',1)[1]!='7233'
    return value


def browser_errors(report):
    """Keep actual Playwright failures in the scoped receipt as well as its raw log."""
    errors=[]
    def add(error):
        if isinstance(error,dict):
            value={key:str(error[key])[:12000] for key in ('message','stack') if key in error}
            if isinstance(error.get('location'),dict):value['location']=error['location']
            if value and value not in errors:errors.append(value)
    def visit(suite):
        for spec in suite.get('specs',[]):
            for test in spec.get('tests',[]):
                for result in test.get('results',[]):
                    add(result.get('error'))
                    for error in result.get('errors',[]):add(error)
        for child in suite.get('suites',[]):visit(child)
    for error in report.get('errors',[]):add(error)
    for suite in report.get('suites',[]):visit(suite)
    return errors[:16]


async def relay_fixture_once(client,queue,*,after_remap=None):
    """Relay only the exact owned row whose private queue was remapped."""
    from services.api import db
    from services.worker_control import temporal_worker as temporal
    with db.transaction() as conn:
        pending=conn.execute('''UPDATE outbox SET task_queue=%s WHERE job_id=(
            SELECT job_id FROM outbox WHERE workflow_id IS NULL AND done=false
            ORDER BY created_at,job_id FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING job_id''',(queue,)).fetchone()
    if after_remap is not None:await after_remap()
    if pending and await temporal.relay_once(client,job_id=pending['job_id']):return pending['job_id']
    return None


async def temporal_evidence(folder,jobs,*,wait_for_closed=True):
    from temporalio.client import Client
    from temporalio.api.enums.v1 import EventType
    client=await Client.connect(temporal_address());rows=[]
    for job in jobs:
        ident='tulshe-'+job['id'];handle=client.get_workflow_handle(ident);deadline=time.monotonic()+20
        while True:
            description=await handle.describe()
            if description.close_time is not None or not wait_for_closed:break
            if time.monotonic()>deadline:raise AssertionError('An owned calculator workflow remained open after the browser journey')
            await asyncio.sleep(.05)
        history=await handle.fetch_history();events=history.events
        selected_queue=next(event.workflow_execution_started_event_attributes.task_queue.name
            for event in events if event.event_type==EventType.EVENT_TYPE_WORKFLOW_EXECUTION_STARTED)
        chunks=[event.SerializeToString(deterministic=True) for event in events]
        raw=b''.join(len(chunk).to_bytes(8,'big')+chunk for chunk in chunks)
        (folder/('temporal-'+job['id']+'.bin')).write_bytes(raw)
        assert selected_queue=='tulshe-'+os.environ['TULSHE_CALCULATOR_TEMPORAL_QUEUE'], 'Calculator fixture workflow escaped its owned queue: '+selected_queue
        scheduled=[event.activity_task_scheduled_event_attributes.activity_type.name for event in events
            if event.event_type==EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED]
        rows.append({'job_id':job['id'],'workflow_id':ident,'run_id':description.run_id,
            'status':description.status.name,'closed':description.close_time is not None,'task_queue':selected_queue,
            'recovery_timer_count':sum(event.event_type==EventType.EVENT_TYPE_TIMER_STARTED for event in events),
            'execution_activity_count':scheduled.count('execute_existing_job'),
            'finalization_activity_count':scheduled.count('finalize_calculator_job'),
            'history_event_count':len(events),'history_sha256':hashlib.sha256(raw).hexdigest()})
    return {'used':True,'workflow_count':len(rows),'closed_workflow_count':sum(row['closed'] for row in rows),
        'open_workflow_count':sum(not row['closed'] for row in rows),
        'recovery_timer_count':sum(row['recovery_timer_count'] for row in rows),
        'execution_activity_count':sum(row['execution_activity_count'] for row in rows),'workflows':rows}


async def close_owned_workflows(identifiers):
    from temporalio.client import Client
    client=await Client.connect(temporal_address())
    for ident in identifiers:
        assert re.fullmatch(r'tulshe-job_[0-9a-f]{32}',ident)
        handle=client.get_workflow_handle(ident);description=await handle.describe()
        if description.close_time is None:await handle.cancel()
    deadline=time.monotonic()+20
    for ident in identifiers:
        handle=client.get_workflow_handle(ident)
        while (await handle.describe()).close_time is None:
            if time.monotonic()>deadline:return False
            await asyncio.sleep(.05)
    return True


def api(folder,port):
    custody()
    from services.api.crypto import create_keyring
    create_keyring(Path(os.environ['TULSHE_CRYPTO_KEYRING_FILE']))
    from services.api.seed import seed
    seed()
    from services.api import db
    from services.api.main import app
    fixture={'api':f'http://127.0.0.1:{port}','web':os.environ['TULSHE_WEB_ORIGIN'],
        'answer':ANSWER,'arguments':ARGUMENTS,'result':reference(ARGUMENTS),'large_arguments':LARGE_ARGUMENTS,'large_result':reference(LARGE_ARGUMENTS),
        'control_file':str(folder/'control.json'),'checks_file':str(folder/'checks.json'),
        'diagnostics_file':str(folder/'diagnostics.json')}
    (folder/'control.json').write_text(json.dumps({'mode':'success','release_after_call':True,'withdraw':False}))
    (folder/'fixture.json').write_text(json.dumps(fixture))
    @app.get('/_fixture/evidence')
    async def evidence(temporal:bool=False,wait_for_closed:bool=True):
        with db.transaction() as conn:
            jobs=conn.execute("SELECT id,state,charged_credits,released_credits,result,output_text,payload FROM jobs ORDER BY created_at,id").fetchall()
            held=conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            counters={key:conn.execute(query).fetchone()['n'] for key,query in {
                'result_events':"SELECT count(*) n FROM job_events WHERE type='result'",
                'token_events':"SELECT count(*) n FROM job_events WHERE type='token'",
                'inference_intents':'SELECT count(*) n FROM inference_attempts',
                'settlements':"SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
                'model_phase_rows':'SELECT count(*) n FROM research_stages'}.items()}
            stages=conn.execute('SELECT job_id,stage_id,state,request_hash FROM research_stages ORDER BY job_id,stage_id').fetchall()
            origins=conn.execute('SELECT job_id,created_at FROM inference_attempts ORDER BY job_id').fetchall()
            outbox=conn.execute('SELECT job_id,workflow_id,task_queue,done,attempts,lease_until,dispatched_at FROM outbox ORDER BY created_at,job_id').fetchall()
        calls=[json.loads(line) for line in (folder/'calls.jsonl').read_text().splitlines()] if (folder/'calls.jsonl').exists() else []
        for job in jobs:
            payload=job.pop('payload');job.update(preset_id=payload['parameters'].get('tool_preset'),tool_profile_sha256=payload.get('tool_profile_sha256'),tool_profile=payload.get('tool_profile'))
        result={'jobs':jobs,'held_credits':held,'total_charge':sum(job['charged_credits'] for job in jobs),
            'total_released':sum(job['released_credits'] for job in jobs),**counters,'phase_receipts':stages,'origins':origins,
            'fixture_model_calls':sum(item['kind']=='fixture_model' for item in calls),
            'native_calls':sum(item['kind']=='native' for item in calls),'provider_calls':sum(item['kind']=='provider' for item in calls),
            'external_http':sum(item['kind']=='external_http' for item in calls),'external_commands':sum(item['kind']=='external_command' for item in calls),
            'gpu_calls':0,'model_starts':0,'outbox':outbox}
        if temporal:
            try:result['temporal']=await temporal_evidence(folder,jobs,wait_for_closed=wait_for_closed)
            except Exception as error:
                result['temporal_evidence_error']={'error_class':type(error).__name__,'message':str(error)[:2000]}
        return result
    @app.post('/_fixture/reclaim')
    async def reclaim(request:Request):
        body=await request.json();ident=body['id']
        with db.transaction() as conn:
            scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(ident,)).fetchone();assert scope
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
            row=conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE',(ident,)).fetchone()
            assert row['state']=='processing' and row['payload']['parameters']['tool_preset']==PRESET
            call=conn.execute('SELECT * FROM research_stages WHERE job_id=%s AND stage_id=%s',(ident,CALL)).fetchone()
            assert call and call['state']=='completed'
            assert not conn.execute('SELECT 1 FROM research_stages WHERE job_id=%s AND stage_id=%s',(ident,FINAL)).fetchone()
            conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(ident,))
        return {'reclaim_released':True}
    authority(folder);guards(folder)
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def worker(folder):
    custody()
    from services.api import worker,fixed_tools,calculator_checkpoints
    from services.workers import text_client
    def event(kind,**values):
        value={'kind':kind,**values}
        with (folder/'calls.jsonl').open('a') as stream:stream.write(json.dumps(value)+'\n')
        print(json.dumps(value),flush=True)
    def phase(stage,rows,limits,*,job):
        state=json.loads((folder/'control.json').read_text());mode=state['mode']
        event('fixture_model',stage=stage,job_id=job['id'])
        args=deepcopy(LARGE_ARGUMENTS if mode=='replay' else ARGUMENTS)
        if mode=='invalid_args':args['left']=True
        if mode=='divide_zero':args['right']=0
        profile=job['payload']['tool_profile']
        # The real approved pure calculator executes here. No whole-workflow
        # result is fabricated; the orchestrator/checkpoints validate this phase.
        if stage==CALL:value={'tool_result':fixed_tools.protocol.tool_result(args,profile)}
        else:
            args=json.loads(rows[2]['tool_calls'][0]['function']['arguments'])
            proof=fixed_tools.protocol.tool_result(args,profile)
            value={'answer':'' if mode=='invalid_final' else ANSWER,'tool_result_sha256':digest(proof)}
        count=fixed_tools.fixture_count(stage,rows,limits,profile=profile,parameters=job['payload']['parameters'])
        return {'value':value,'usage':{'input_tokens':count,'output_tokens':64,'cached_tokens':0,'authoritative':True}}
    fixed_tools.fixture_dispatch=phase
    original=calculator_checkpoints.open_session
    def session(job):
        deadline,intent,result=original(job)
        def complete(stage,*values):
            try:result(stage,*values)
            except Exception as error:
                event('checkpoint_error',stage=stage,job_id=job['id'],error_class=type(error).__name__,message=str(error));raise
            event('committed_phase',stage=stage,job_id=job['id'])
            if stage==CALL:
                state=json.loads((folder/'control.json').read_text())
                if state['mode']=='replay':raise worker.LeaseLost('Fixture interruption after the durable call checkpoint')
                end=time.monotonic()+30
                event('after_call_gate_enter',job_id=job['id'],mode=state['mode'])
                while not json.loads((folder/'control.json').read_text())['release_after_call']:
                    if time.monotonic()>end:raise TimeoutError('Synthetic after-call checkpoint gate was not released.')
                    time.sleep(.02)
                event('after_call_gate_exit',job_id=job['id'],mode=state['mode'])
        return deadline,intent,complete
    calculator_checkpoints.open_session=session
    def native(*args,**kwargs):event('native');raise AssertionError('Native model calls are forbidden in this fixture.')
    text_client.generate_calculator=native;text_client.preflight_calculator=native
    from services.api import provider_bridge
    def provider(*args,**kwargs):event('provider');raise AssertionError('Provider calls are forbidden.')
    provider_bridge.run_live_provider=provider
    authority(folder);guards(folder)
    async def run_temporal():
        from temporalio.client import Client
        from temporalio.worker import Worker
        from services.worker_control import temporal_worker as temporal
        queue=os.environ['TULSHE_CALCULATOR_TEMPORAL_QUEUE']
        assert re.fullmatch(r'qa-calculator-browser-[0-9a-f]{24}',queue)
        client=await Client.connect(temporal_address())
        async with Worker(client,task_queue='tulshe-'+queue,workflows=[temporal.TulsheJob],
                activities=[temporal.execute_existing_job,temporal.fail_native_job,temporal.finalize_calculator_job]):
            event('worker_started',task_queue=queue)
            while True:
                # This isolated schema owns every row. A unique transport queue
                # keeps this actual Temporal worker separate from other QA.
                # Freeze the exact row whose queue was remapped. An admission
                # after this transaction must wait for the next iteration;
                # an unrestricted relay could dispatch it to interactive.
                ident=await relay_fixture_once(client,queue)
                if ident:
                    event('relay_admitted',job_id=ident,task_queue=queue)
                else:await asyncio.sleep(.05)
    asyncio.run(run_temporal())


def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    os.umask(0o077);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/calculator-browser'/stamp;folder.mkdir(parents=True)
    base=os.environ['TULSHE_VERIFY_DATABASE_URL'];assert conninfo_to_dict(base).get('host') in {'127.0.0.1','localhost'}
    address=temporal_address()
    schema='qa_calculator_browser_'+secrets.token_hex(12);created=False;processes=[];process_roles=[];handles=[]
    ports={'api':free_port(),'web':free_port()}
    while len(set(ports.values()))!=2:ports['web']=free_port()
    node=shutil.which('node');assert node
    env={key:value for key,value in os.environ.items() if key in {'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','TZ','TMPDIR','CI','PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=f"http://127.0.0.1:{ports['web']}",
        TULSHE_CALCULATOR_BROWSER_SCHEMA=schema,TULSHE_CALCULATOR_BROWSER_FIXTURE=str(folder/'fixture.json'),
        TULSHE_VERIFY_TEMPORAL_ADDRESS=address,TEMPORAL_ADDRESS=address,TULSHE_TEMPORAL_ADDRESS=address,
        TULSHE_CALCULATOR_TEMPORAL_QUEUE='qa-calculator-browser-'+secrets.token_hex(12),
        TULSHE_CRYPTO_KEYRING_FILE=str(folder/'keys.json'),
        TULSHE_FIXED_JSON_FIXTURE_ENABLED='1',TULSHE_CALCULATOR_FIXTURE_ENABLED='1',TULSHE_CALCULATOR_ENABLED='0',TULSHE_GPU_PROFILE='two-a100',TULSHE_OBJECT_ENCRYPTION='0',
        TULSHE_SAFETY_MODE='development',TULSHE_TRAINED_REGISTRY=str(folder/'registry'),
        TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_DECODE_MODE='disabled',PYTHONUNBUFFERED='1',NVIDIA_VISIBLE_DEVICES='void',CUDA_VISIBLE_DEVICES='')
    for name in ['TEXT','SGLANG_TEXT','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:env['TULSHE_'+name+'_ENABLED']='0'
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:{ports['web']},strictPort:true,proxy:{{'/v1':'http://127.0.0.1:{ports['api']}'}}}}}});\n")
    playwright=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
    (folder/'playwright.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(playwright))};export default defineConfig({{testDir:{json.dumps(str(Path(__file__).parent))},testMatch:'browser.spec.ts',workers:1,retries:0,timeout:240000,use:{{browserName:'chromium',actionTimeout:20000,navigationTimeout:20000,trace:'off',screenshot:'off',video:'off'}},outputDir:{json.dumps(str(folder/'test-output'))},reporter:[['list'],['json',{{outputFile:{json.dumps(str(folder/'report.json'))}}}]]}});\n")
    before=snapshot();out={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Actual Chromium/PG/API/CPU worker/owned Temporal server with real two-stage orchestrator, encrypted callbacks and approved pure math; phase-only synthetic model outputs, no native qualification.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'source_state':'Exact source hashes bind code and independent verifier inputs.',
        'schema':schema,'ports':ports,'main_application_rows_modified':False,'disposable_schema_removed':False,'owned_processes_stopped':False}
    phase='schema'
    try:
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created=True
        def launch(name,args,cwd=ROOT):
            handle=(folder/(name+'.log')).open('w');handles.append(handle)
            process=subprocess.Popen(args,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True);processes.append(process);process_roles.append(name);return process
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
            out['browser_exit_code']=code
            # Capture ordinary DB/job/ledger evidence first. A history-read
            # failure must never replace it with a generic HTTP error envelope.
            response=client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence",timeout=30)
            out['canonical_http_status']=response.status_code
            out['canonical']=response.json()
            response.raise_for_status()
            temporal_response=client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence?temporal=true&wait_for_closed={'true' if code==0 else 'false'}",timeout=30)
            out['temporal_evidence_http_status']=temporal_response.status_code
            temporal_value=temporal_response.json()
            if temporal_response.status_code==200 and isinstance(temporal_value.get('temporal'),dict):
                out['canonical']['temporal']=temporal_value['temporal']
            else:out['temporal_evidence_error']=temporal_value.get('temporal_evidence_error',temporal_value)
            out['passed']=code==0 and 'temporal_evidence_error' not in out
    except BaseException as error:
        out.update(error_class=type(error).__name__,error_message=str(error)[:2000],
            error_traceback=traceback.format_exc(limit=20)[-16000:],failure_phase=phase)
    finally:
        # Parse files independently of HTTP/Temporal evidence. Even an API
        # failure must retain the actual Playwright assertion and last substep.
        try:
            if (folder/'checks.json').exists():out['checks']=json.loads((folder/'checks.json').read_text())
            if (folder/'report.json').exists():
                report=json.loads((folder/'report.json').read_text());stats=report['stats']
                out['browser_stats']={key:stats[key] for key in ['expected','unexpected','skipped','flaky']}
                out['browser_errors']=browser_errors(report)
                out['private_report_sha256']=hashlib.sha256((folder/'report.json').read_bytes()).hexdigest()
        except Exception as error:
            out.update(passed=False,diagnostic_parse_error_class=type(error).__name__)
        # The exact schema's opaque IDs are the sole cleanup authority. Keep
        # this fixture's worker alive until its own workflows have closed.
        try:
            control=folder/'control.json'
            if control.exists():
                value=json.loads(control.read_text());value['release_after_call']=True
                temporary=folder/'control.cleanup';temporary.write_text(json.dumps(value));os.replace(temporary,control)
            with psycopg.connect(base,autocommit=True) as conn:
                table=conn.execute('SELECT to_regclass(%s)',(schema+'.outbox',)).fetchone()[0]
                identifiers=[] if table is None else [row[0] for row in conn.execute(sql.SQL('SELECT workflow_id FROM {}.outbox WHERE workflow_id IS NOT NULL').format(sql.Identifier(schema)))]
            out['temporal_workflows_closed']=asyncio.run(close_owned_workflows(identifiers))
        except Exception as error:out.update(passed=False,temporal_cleanup_error_class=type(error).__name__)
        if out.get('temporal_workflows_closed') is not True:out['passed']=False
        for process in reversed(processes):stop(process)
        for handle in handles:handle.close()
        out['owned_processes_stopped']=all(process.poll() is not None for process in processes)
        out['owned_process_exit_codes']={name:process.poll() for name,process in zip(process_roles,processes)}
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
        # The CI uploader adopts only this exact, source-bound owned folder and
        # a fixed file allowlist. Keys, controls, payloads and data stay private.
        out['diagnostic_files']={name:{'sha256':hashlib.sha256((folder/name).read_bytes()).hexdigest(),
            'bytes':(folder/name).stat().st_size} for name in (
                'report.json','checks.json','diagnostics.json','api.log','worker.log','web.log','browser.log')
            if (folder/name).is_file() and not (folder/name).is_symlink()}
        OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json');target.write_text(json.dumps(out,indent=2)+'\n')
        print(json.dumps({'passed':out['passed'],'receipt':str(target),'private_logs':str(folder),'failure_phase':out.get('failure_phase')}))
    if not out['passed']:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','worker','run'])
    parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int);args=parser.parse_args()
    if args.action=='api':api(args.folder,args.port)
    elif args.action=='worker':worker(args.folder)
    else:run()
