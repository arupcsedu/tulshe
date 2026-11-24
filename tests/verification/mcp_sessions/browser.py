"""Actual Chromium/PG/worker/MCP transport with synthetic supplier bytes only."""
from __future__ import annotations
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from tests.verification.gpu_deployment_web.browser import snapshot,stop,free_port
from tests.verification.mcp_sessions.api_fixtures import (
    TOKEN,PRICE,write_json,write_control,record,read_calls,write_profile,build_video,
    create_gateway,MockVendor,FixtureRuntime,fund_paid)
OUT=ROOT/'artifacts/verification/mcp-sessions'

def resolve_node():
    """Use setup-node's PATH runtime or the existing local pin, never download."""
    selected=shutil.which('node')
    node=Path(selected) if selected is not None else ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'
    node=node.resolve()
    if not node.is_file() or not os.access(node,os.X_OK):
        raise RuntimeError('MCP browser requires an executable Node v22.23.5 on PATH or in the local toolchain')
    try:
        result=subprocess.run([str(node),'--version'],check=True,capture_output=True,text=True,timeout=5)
    except (OSError,subprocess.SubprocessError) as error:
        raise RuntimeError('MCP browser could not verify the Node v22.23.5 runtime') from error
    if result.stdout.strip()!='v22.23.5':
        raise RuntimeError('MCP browser requires the exact Node v22.23.5 runtime')
    return node

def custody():
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema=os.environ['TULSHE_MCP_SESSIONS_SCHEMA']
    assert re.fullmatch(r'qa_mcp_sessions_browser_[0-9a-f]{24}',schema)
    assert conninfo_to_dict(config.DATABASE_URL)['options']=='-csearch_path='+schema
    assert config.ROOT==ROOT and config.DATA_ROOT==Path(os.environ['TULSHE_DATA_ROOT'])
    assert os.environ['TEMPORAL_ADDRESS']==os.environ['TULSHE_TEMPORAL_ADDRESS']=='127.0.0.1:1'

def calls(folder):return read_calls(folder/'calls.jsonl')

def guard_network(folder,gateway_port):
    import httpx
    original=httpx.HTTPTransport.handle_request;original_async=httpx.AsyncHTTPTransport.handle_async_request
    def check(request):
        if request.url.host not in {'127.0.0.1','localhost'} or request.url.port!=gateway_port:
            record(folder/'calls.jsonl',kind='unexpected_network');raise AssertionError('Only the owned gateway TCP HTTP is allowed')
    def sync(self,request):check(request);return original(self,request)
    async def async_(self,request):check(request);return await original_async(self,request)
    httpx.HTTPTransport.handle_request=sync;httpx.AsyncHTTPTransport.handle_async_request=async_

def guard_commands(folder):
    original_run=subprocess.run;original_popen=subprocess.Popen
    def allowed(command,log=False):
        parts=list(command) if isinstance(command,(list,tuple)) else []
        if parts and parts[0]==sys.executable and len(parts)>1 and Path(parts[1])==Path(__file__).with_name('sdk_client.py'):
            return
        if parts and parts[0]=='docker' and len(parts)>1 and parts[1] in {'run','rm','kill','image','inspect'} and '--gpus' not in parts:
            if log:record(folder/'calls.jsonl',kind='cpu_decoder_command',action=parts[1])
            return
        record(folder/'calls.jsonl',kind='unexpected_command');raise AssertionError('Only the owned SDK peer and pinned CPU decoder commands are allowed')
    def run(command,*args,**kwargs):allowed(command);return original_run(command,*args,**kwargs)
    class GuardedPopen(original_popen):
        def __init__(self,command,*args,**kwargs):allowed(command,log=True);super().__init__(command,*args,**kwargs)
    subprocess.run=run;subprocess.Popen=GuardedPopen

def operations(folder):
    with sqlite3.connect(folder/'gateway.sqlite',timeout=10) as conn:
        conn.row_factory=sqlite3.Row
        return [dict(row) for row in conn.execute('SELECT request_id,workspace_id,remote_id,state,amount_minor,scope_json FROM live_attempts ORDER BY request_id')]

def api(folder,port,gateway_port):
    custody()
    from fastapi import Request
    from services.api.seed import seed
    from services.api import db
    from services.api.main import app
    seed()
    with db.transaction() as conn:fund_paid(conn,'workspace_alpha')
    fixture={'api':f'http://127.0.0.1:{port}','web':os.environ['TULSHE_WEB_ORIGIN'],
        'capability_id':'mcp-recovery-runway-fixture-v1','control_file':str(folder/'control.json'),'checks_file':str(folder/'checks.json')}
    write_json(folder/'fixture.json',fixture)
    @app.get('/_fixture/evidence')
    async def evidence():
        import httpx
        with db.transaction() as conn:
            jobs=conn.execute('SELECT id,quote_id,state,charged_credits,released_credits,result,output_text,error,payload FROM jobs ORDER BY created_at,id').fetchall()
            counts={key:conn.execute(query).fetchone()['n'] for key,query in {
                'held_credits':'SELECT COALESCE(sum(held),0) n FROM credit_lots',
                'inference_intents':'SELECT count(*) n FROM inference_attempts','settlements':"SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
                'result_events':"SELECT count(*) n FROM job_events WHERE type='result'",'token_events':"SELECT count(*) n FROM job_events WHERE type='token'",'output_assets':"SELECT count(*) n FROM assets WHERE status='ready'"}.items()}
        events=calls(folder);losses=[x for x in events if x['kind']=='client_loss'];rows=[]
        async with httpx.AsyncClient(trust_env=False,timeout=2) as client:metric=(await client.get(f'http://127.0.0.1:{gateway_port}/_fixture/state')).json()
        for loss in losses:
            status=None
            # Observing a live session with a legitimate POST would keep it
            # active. Only probe the old ID after actual ownership has ended.
            if loss['session_sha256'] not in metric['session_sha256s']:
                async with httpx.AsyncClient(trust_env=False,timeout=2) as client:
                    response=await client.post(f'http://127.0.0.1:{gateway_port}/mcp',headers={'Authorization':'Bearer '+TOKEN,'Mcp-Session-Id':loss['session_id'],'Accept':'application/json','Content-Type':'application/json'},json={'jsonrpc':'2.0','id':91,'method':'tools/list'})
                status=response.status_code
            rows.append({'job_id':loss['job_id'],'session_sha256':loss['session_sha256'],'expired_status':status,
                'logical_active_at_loss':loss['logical_active_at_loss'],'http_active_at_loss':loss['http_active_at_loss']})
        for job in jobs:
            payload=job.pop('payload');job.update(provider_profile_id=payload['provider_profile_id'],provider_profile_digest=payload['provider_profile_digest'])
        effects=read_calls(folder/'expiry-effects.jsonl');bindings=[]
        for row in rows:
            if row['expired_status']!=404 or any(x['job_id']==row['job_id'] for x in effects):continue
            loss=next(x for x in losses if x['job_id']==row['job_id'])
            with db.transaction() as conn:ended=conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+row['job_id'],)).fetchone()['n']
            effect={'job_id':row['job_id'],
                'mock_vendor_submit_delta':sum(x['kind']=='mock_vendor' and x['method']=='POST' for x in events)-loss['mock_vendor_submit_at_loss'],
                'mock_vendor_cancel_delta':sum(x['kind']=='mock_vendor' and x['method']=='DELETE' for x in events)-loss['mock_vendor_cancel_at_loss'],
                'customer_settlement_delta':ended-loss['customer_settlements_at_loss']}
            record(folder/'expiry-effects.jsonl',**effect);effects.append(effect)
        for op in operations(folder):
            scope=json.loads(op['scope_json']);jobid=scope['job_id'];remote=op['remote_id'];rpc=[x for x in events if x['kind']=='mcp_rpc' and x.get('request_id')==op['request_id']]
            recovered=next((x for x in rpc if x.get('remote_id') and x['tool'] in {'generation.status.v1','usage.reconcile.v1','generation.cancel.v1'}),None)
            loss=next((x for x in losses if x['job_id']==jobid),None)
            bindings.append({'job_id':jobid,'request_id':op['request_id'],'attempt_id':scope['attempt_id'],'original_remote_id':remote,
                'recovered_remote_id':recovered.get('remote_id') if recovered else None,'cancel_remote_id':remote if any(x['kind']=='mock_vendor' and x['method']=='DELETE' and x['remote_id']==remote for x in events) else None,
                'original_session_sha256':loss.get('session_sha256') if loss else None,'recovery_session_sha256':recovered.get('session_sha256') if recovered else None,
                'mock_vendor_submit_calls':sum(x['kind']=='mock_vendor' and x['method']=='POST' and x['remote_id']==remote for x in events),
                'mock_vendor_poll_calls':sum(x['kind']=='mock_vendor' and x['method']=='GET' and x['remote_id']==remote for x in events),
                'mock_vendor_cancel_calls':sum(x['kind']=='mock_vendor' and x['method']=='DELETE' and x['remote_id']==remote for x in events),
                'supplier_fiat_minor':op['amount_minor'],'state':op['state']})
        return {'jobs':jobs,**counts,'total_charge':sum(j['charged_credits'] for j in jobs),'total_released':sum(j['released_credits'] for j in jobs),
            'completed_jobs':sum(j['state']=='completed' for j in jobs),'cancelled_jobs':sum(j['state']=='cancelled' for j in jobs),
            'mock_vendor_submit_calls':sum(x['kind']=='mock_vendor' and x['method']=='POST' for x in events),
            'mock_vendor_cancel_calls':sum(x['kind']=='mock_vendor' and x['method']=='DELETE' for x in events),
            'real_vendor_http_calls':sum(x['kind']=='unexpected_network' for x in events),'unexpected_commands':sum(x['kind']=='unexpected_command' for x in events),
            'paid_calls':0,'model_starts':0,'gpu_calls':0,'temporal_calls':0,'client_losses':rows,'operations':bindings,'expiry_effects':effects,'mcp':metric}
    guard_network(folder,gateway_port)
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)

def gateway(folder,port):
    custody()
    from services.provider_gateway.live_mcp import create_live_server
    from services.provider_gateway.mcp_sessions import SessionPolicy
    from tests.verification.mcp_sessions.transport import DisconnectScope,raw_resources
    import uvicorn
    raw=json.loads((folder/'profiles.json').read_text())['profiles'][0]
    mcp,app=create_live_server(create_gateway(folder,raw),service_token=TOKEN,session_policy=SessionPolicy(2,1))
    for tool in mcp._tool_manager._tools.values():
        original=tool.fn;name=tool.name
        async def offloaded(*args,_original=original,_name=name,**kwargs):
            record(folder/'calls.jsonl',kind='tool_call',tool=_name)
            return await asyncio.to_thread(_original,*args,**kwargs)
        tool.fn=offloaded;tool.is_async=True
    world=SimpleNamespace(mcp=mcp,bounds=app.session_bounds,abort_disconnect=True,http_disconnects=0)
    resources=[];inner=DisconnectScope(app,world)
    def state(final=False):
        value=raw_resources(world);active=[s for s in world.bounds._slots.values() if s.active]
        value['active_age_seconds']=max((time.monotonic()-s.last_activity for s in active),default=0)
        value['policy']={'max_sessions':2,'idle_timeout_seconds':1,'sweep_interval_seconds':.25}
        value['http_disconnects']=world.http_disconnects
        value['session_sha256s']=[hashlib.sha256(s.session_id.encode()).hexdigest() for s in world.bounds._slots.values() if s.session_id]
        events=calls(folder);recovered=any(x['kind']=='mcp_rpc' and x.get('remote_id') and x['tool']!='generation.submit.v1' for x in events)
        value.update(monotonic_seconds=time.monotonic(),registered=value['initialized'],sweeper_tasks=int(value['sweeper_running']),close_faults=value['termination_faults'])
        value['phase']=('after-shutdown' if final else 'baseline' if value['admitted']==0 else
            'logical-active-after-disconnect' if value['logical_active']>0 and value['http_active']==0 else
            'after-recovery' if recovered else 'idle-before-expiry' if value['initialized']>0 and not active else
            'after-expiry' if value['expired']>0 else 'initializing-or-active')
        if len(resources)<128 or final:resources.append(value)
        return value
    async def instrumented(scope,receive,send):
        if scope['type']=='http' and scope.get('path')=='/_fixture/state':
            from starlette.responses import JSONResponse
            return await JSONResponse(state())(scope,receive,send)
        forwarded=receive
        if scope['type']=='http' and scope.get('path')=='/mcp':
            messages=[];body=bytearray()
            if scope.get('method')=='POST':
                while True:
                    message=await receive();messages.append(message)
                    if message['type']!='http.request':break
                    body.extend(message.get('body',b''))
                    if not message.get('more_body'):break
                try:rpc_method=json.loads(body).get('method')
                except (ValueError,AttributeError):rpc_method=None
            else:rpc_method=None
            record(folder/'calls.jsonl',kind='mcp_http',method=scope.get('method'),rpc_method=rpc_method)
            async def replay():return messages.pop(0) if messages else await receive()
            forwarded=replay
        try:return await inner(scope,forwarded,send)
        finally:
            if scope['type']=='lifespan':write_json(folder/'gateway-final.json',{'state':state(final=True),'resource_samples':resources})
    guard_network(folder,port)
    uvicorn.run(instrumented,host='127.0.0.1',port=port,access_log=False,log_level='warning')

def worker(folder,gateway_port):
    custody()
    import httpx
    from services.api import provider_runtime as runtime,worker as ordinary
    from services.provider_gateway.gateway import ProviderError
    sequence=0
    def rpc(service,name,arguments):
        nonlocal sequence
        sequence+=1;request=arguments.get('request_id') or arguments.get('envelope',{}).get('request_id');jobid=request.removesuffix('_provider') if request else ''
        cfg=json.loads((folder/'control.json').read_text());drop=name=='generation.submit.v1' and cfg.get('drop_submit_reply')
        argument_file=folder/f'rpc-{sequence}.args';output=folder/f'rpc-{sequence}.result';write_json(argument_file,arguments)
        command=[sys.executable,str(Path(__file__).with_name('sdk_client.py')),'--url',f'http://127.0.0.1:{gateway_port}/mcp','--token-file',str(folder/'mcp-fixture.key'),'--output',str(output),'--tool',name,'--arguments-file',str(argument_file)]
        if drop:command.append('--hold-after-result')
        with (folder/f'rpc-{sequence}.log').open('w') as log:
            child=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT)
            record(folder/'calls.jsonl',kind='client_start',pid=child.pid)
            try:
                deadline=time.monotonic()+25
                while True:
                    value=json.loads(output.read_text()) if output.exists() else {}
                    if drop and cfg.get('gate_submit'):
                        if value.get('initialized') and any(e['kind']=='mock_vendor' and e['method']=='POST' for e in calls(folder)):break
                    elif 'result' in value:break
                    if child.poll() is not None:raise RuntimeError('Owned SDK peer exited before its RPC result')
                    if time.monotonic()>deadline:raise TimeoutError('Owned SDK RPC exceeded its bound')
                    time.sleep(.01)
                sid=value['session_id'];detail={'kind':'mcp_rpc','tool':name,'request_id':request,'session_sha256':hashlib.sha256(sid.encode()).hexdigest()}
                result=value.get('result',{}).get('structuredContent')
                if isinstance(result,dict):detail.update(remote_id=result.get('remote_id'),state=result.get('state'))
                record(folder/'calls.jsonl',**detail)
                if drop:
                    with httpx.Client(trust_env=False,timeout=2) as probe:at_loss=probe.get(f'http://127.0.0.1:{gateway_port}/_fixture/state').json()
                    from services.api import db
                    with db.transaction() as conn:before_settle=conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+jobid,)).fetchone()['n']
                    before_events=calls(folder)
                    child.kill();child.wait(timeout=3)
                    record(folder/'calls.jsonl',kind='client_loss',job_id=jobid,request_id=request,session_id=sid,session_sha256=detail['session_sha256'],peer_exit_code=child.returncode,
                        logical_active_at_loss=at_loss['logical_active'],http_active_at_loss=at_loss['http_active'],
                        mock_vendor_submit_at_loss=sum(x['kind']=='mock_vendor' and x['method']=='POST' for x in before_events),
                        mock_vendor_cancel_at_loss=sum(x['kind']=='mock_vendor' and x['method']=='DELETE' for x in before_events),customer_settlements_at_loss=before_settle)
                    raise httpx.ReadError('Owned SDK peer died after the original actual RPC dispatch')
                child.wait(timeout=5);assert child.returncode==0
                if not isinstance(result,dict):raise RuntimeError('Actual SDK returned no structured provider result')
                if result.get('error') and 'state' not in result:raise ProviderError(result['error']['code'],'Actual MCP fixture rejected the scoped operation')
                return result
            finally:
                if child.poll() is None:child.kill();child.wait(timeout=3)
                record(folder/'calls.jsonl',kind='client_exit',pid=child.pid,exit_code=child.returncode)
    def configured(q):
        try:
            service=FixtureRuntime(q,folder,f'http://127.0.0.1:{gateway_port}/mcp',call_override=rpc)
            original=service.gateway.status
            def observed(*args,**kwargs):record(folder/'calls.jsonl',kind='local_journal_fallback_read');return original(*args,**kwargs)
            service.gateway.status=observed
            return service
        except Exception as error:
            import traceback
            traceback.print_exc();record(folder/'calls.jsonl',kind='fixture_runtime_error',error_class=type(error).__name__,message=str(error)[:512]);raise
    runtime.runtime_for=configured
    guard_network(folder,gateway_port);guard_commands(folder)
    while True:
        if not ordinary.run_once('provider'):time.sleep(.05)

def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    from datetime import datetime,timezone
    node=resolve_node()
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/mcp-sessions-browser'/stamp;folder.mkdir(parents=True)
    base=os.environ['TULSHE_VERIFY_DATABASE_URL'];assert conninfo_to_dict(base).get('host') in {'127.0.0.1','localhost'}
    schema='qa_mcp_sessions_browser_'+secrets.token_hex(12);ports={name:free_port() for name in ['api','web','gateway']}
    while len(set(ports.values()))!=3:ports={name:free_port() for name in ports}
    raw,profile_file,_token=write_profile(folder);video=build_video(folder)
    write_control(folder/'control.json',mode='known',release_vendor=True,complete=False,drop_submit_reply=True,gate_submit=False)
    env={k:v for k,v in os.environ.items() if k in {'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','TZ','TMPDIR','CI','PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(DATABASE_URL=make_conninfo(base,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=f"http://127.0.0.1:{ports['web']}",TULSHE_MCP_SESSIONS_SCHEMA=schema,
        TULSHE_PROVIDER_ENABLED='1',TULSHE_PROVIDER_PROFILES_FILE=str(profile_file),TULSHE_GPU_PROFILE='two-a100',
        TULSHE_OBJECT_ENCRYPTION='0',TULSHE_SAFETY_MODE='development',TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_DECODE_MODE='disabled',
        TULSHE_DECODE_RUNTIME_FILE=str(Path(os.getenv('TULSHE_DECODE_RUNTIME_FILE',str(ROOT/'.data/decode-runtime.json'))).resolve()),
        TULSHE_DECODE_TMPDIR=str(folder/'decode-scratch'),CUDA_VISIBLE_DEVICES='',NVIDIA_VISIBLE_DEVICES='void',PYTHONUNBUFFERED='1',
        TEMPORAL_ADDRESS='127.0.0.1:1',TULSHE_TEMPORAL_ADDRESS='127.0.0.1:1',
        TULSHE_MCP_SESSIONS_FIXTURE=str(folder/'fixture.json'),TULSHE_MCP_SESSIONS_OUTPUT_DIR=str(folder/'test-output'),TULSHE_MCP_SESSIONS_REPORT_FILE=str(folder/'report.json'))
    for feature in ['TEXT','SGLANG_TEXT','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PRETRAINED','PRIVATE_ADAPTER_FIXTURE','FIXED_JSON_FIXTURE','CALCULATOR','CALCULATOR_FIXTURE']:env['TULSHE_'+feature+'_ENABLED']='0'
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:{ports['web']},strictPort:true,proxy:{{'/v1':'http://127.0.0.1:{ports['api']}'}}}}}});\n")
    before=snapshot();out={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Actual Chromium/PG/API/ordinary CPU worker/pinned MCP SDK HTTP. Test-only call transport and async scheduling retain real gateway/intent/ledger; supplier HTTP/downloads mocked and CPU media predetermined. No native qualification.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'schema':schema,'ports':ports,
        'main_application_rows_modified':False,'disposable_schema_removed':False,'owned_processes_stopped':False}
    processes=[];handles=[];created=False;phase='schema'
    def launch(name,args,cwd=ROOT,worker_env=None):
        handle=(folder/(name+'.log')).open('w');handles.append(handle)
        process=subprocess.Popen(args,cwd=cwd,env=worker_env or env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
        processes.append((name,process));return process
    try:
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created=True;phase='services'
        script=str(Path(__file__).resolve())
        launch('gateway',[str(ROOT/'.venv/bin/python'),script,'gateway','--folder',str(folder),'--port',str(ports['gateway'])])
        launch('api',[str(ROOT/'.venv/bin/python'),script,'api','--folder',str(folder),'--port',str(ports['api']),'--gateway-port',str(ports['gateway'])])
        launch('web',[str(node),'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')
        with httpx.Client(timeout=1,trust_env=False) as client:
            for url in [f"http://127.0.0.1:{ports['gateway']}/_fixture/state",f"http://127.0.0.1:{ports['api']}/healthz",f"http://127.0.0.1:{ports['web']}/"]:
                deadline=time.monotonic()+45
                while True:
                    if any(p.poll() is not None for _,p in processes):raise RuntimeError('Owned MCP fixture process exited before readiness')
                    try:
                        if client.get(url).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Owned MCP fixture readiness expired')
                    time.sleep(.1)
            launch('worker',[str(ROOT/'.venv/bin/python'),script,'worker','--folder',str(folder),'--gateway-port',str(ports['gateway'])],worker_env={**env,'TULSHE_DECODE_MODE':'host'})
            phase='browser';browser=launch('browser',[str(node),'node_modules/@playwright/test/cli.js','test','--config','playwright.mcp-sessions.config.ts'],ROOT/'apps/web')
            try:code=browser.wait(timeout=270)
            except subprocess.TimeoutExpired:stop(browser);raise
            out['browser_exit_code']=code
            response=client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence",timeout=10);response.raise_for_status();out['canonical']=response.json()
            if (folder/'checks.json').exists():out['checks']=json.loads((folder/'checks.json').read_text())
            if (folder/'report.json').exists():
                stats=json.loads((folder/'report.json').read_text())['stats'];out['browser_stats']={key:stats[key] for key in ['expected','unexpected','skipped','flaky']}
                out['private_report_sha256']=hashlib.sha256((folder/'report.json').read_bytes()).hexdigest()
            out['passed']=code==0
    except BaseException as error:out.update(error_class=type(error).__name__,failure_phase=phase)
    finally:
        write_control(folder/'control.json',release_vendor=True)
        for name,process in reversed(processes):
            if name!='gateway':stop(process)
        gateway_process=next((p for n,p in processes if n=='gateway'),None)
        if gateway_process:stop(gateway_process)
        for handle in handles:handle.close()
        out['owned_processes_stopped']=all(p.poll() is not None for _,p in processes)
        events=calls(folder);starts={x['pid'] for x in events if x['kind']=='client_start'};exits={x['pid'] for x in events if x['kind']=='client_exit'}
        out['owned_clients_reaped']=starts<=exits
        if (folder/'gateway-final.json').exists():
            final=json.loads((folder/'gateway-final.json').read_text());state=final['state']
            out['gateway_shutdown_verified']=all(state[k]==0 for k in ['slots','reserved','initialized','closing','http_active','logical_active','close_tasks']) and not state['sweeper_running']
            if 'canonical' in out:
                raw_mcp=out['canonical'].pop('mcp');bindings=out['canonical'].pop('operations');loss=out['canonical'].pop('client_losses');effects=out['canonical'].pop('expiry_effects')
                out['canonical']['mcp']={'used':True,'sdk_version':'1.21.0','transport':'streamable-http','factory':'live-mcp',
                    'policy_scope':'explicit isolated fixture override','policy':{'max_sessions':2,'idle_timeout_seconds':1,'sweep_interval_seconds':.25},
                    'session_initializations':state['admitted'],'session_expirations':state['expired'],'session_limit_rejections':state['rejected'],
                    'active_disconnects':sum(x['logical_active_at_loss']>0 for x in loss),'http_disconnects_observed':state['http_disconnects'],'operations':bindings,'client_losses':loss,
                    'new_sessions_after_expiry':sum(bool(x['recovery_session_sha256']) and x['recovery_session_sha256']!=x['original_session_sha256'] for x in bindings),
                    'local_journal_fallback_reads':sum(x['kind']=='local_journal_fallback_read' for x in events),
                    'http_counts':{'initialize':sum(x['kind']=='mcp_http' and x['rpc_method']=='initialize' for x in events),
                        'delete':sum(x['kind']=='mcp_http' and x['method']=='DELETE' for x in events),'post':sum(x['kind']=='mcp_http' and x['method']=='POST' for x in events),
                        'get':sum(x['kind']=='mcp_http' and x['method']=='GET' for x in events)},
                    'expiry_effects':effects,
                    'tool_counts':{name:sum(x['kind']=='tool_call' and x['tool']==name for x in events) for name in ['model.capabilities.v1','generation.submit.v1','generation.status.v1','generation.cancel.v1','usage.reconcile.v1']},
                    'resource_samples':final['resource_samples'],'final':state}
                complete=next((j for j in out['canonical']['jobs'] if j['state']=='completed'),None)
                asset=complete['result']['assets'][0] if complete else {}
                out['canonical']['cpu_media']={'fixture':'predetermined2s1280x72024fpsH264blueMP4','model_generated':False,
                    'fixture_sha256':hashlib.sha256(video.read_bytes()).hexdigest(),'published_asset_sha256':asset.get('sha256'),
                    'full_decode':asset.get('decode_sandbox',{}).get('full_decode') is True,'canonical_sanitized':bool(asset.get('canonical')),
                    'fixture_codec_commands':1,'decoder_commands':sum(x['kind']=='cpu_decoder_command' for x in events),'sandbox_network':'none'}
        else:out['gateway_shutdown_verified']=False
        if created:
            try:
                with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                out['disposable_schema_removed']=True
            except Exception as error:out.update(passed=False,cleanup_error_class=type(error).__name__)
        released=[]
        for value in ports.values():
            with socket.socket() as stream:
                stream.settimeout(1);released.append(stream.connect_ex(('127.0.0.1',value))!=0)
        out['ports_released']=all(released)
        if any(out.get(k) is not True for k in ['owned_processes_stopped','owned_clients_reaped','gateway_shutdown_verified','disposable_schema_removed','ports_released']):out['passed']=False
        after=snapshot();out.update(source_before=before,source_after=after,source_unchanged=before==after,completed_at=datetime.now(timezone.utc).isoformat(),private_logs=str(folder))
        if before!=after:out['passed']=False
        OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json');target.write_text(json.dumps(out,indent=2)+'\n')
        print(json.dumps({'passed':out['passed'],'receipt':str(target),'private_logs':str(folder),'failure_phase':out.get('failure_phase')}))
    if not out['passed']:raise SystemExit(1)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','gateway','worker','run']);parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int);parser.add_argument('--gateway-port',type=int);args=parser.parse_args()
    if args.action=='api':api(args.folder,args.port,args.gateway_port)
    elif args.action=='gateway':gateway(args.folder,args.port)
    elif args.action=='worker':worker(args.folder,args.gateway_port)
    else:run()
