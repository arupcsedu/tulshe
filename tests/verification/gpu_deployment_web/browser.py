"""Independent Staff GPU observations through real PG/API/worker/Vite/Chromium.

Only the collector is replaced by synthetic observations. No Docker, GPU,
model, provider or configured application rows are touched by this campaign.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'artifacts/verification/gpu-deployment-web'
GROUPS = {0: ['text','research','image'], 4: ['speech','music','music120','video',
    'video720','effects','conditioned-image','conditioned-audio','wan']}


def event(folder, kind, **values):
    with (folder/'events.jsonl').open('a') as stream:
        stream.write(json.dumps({'kind':kind, **values})+'\n')


def custody():
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema = os.environ['TULSHE_GPU_BROWSER_SCHEMA']
    assert re.fullmatch(r'qa_gpu_browser_[0-9a-f]{24}',schema)
    assert conninfo_to_dict(config.DATABASE_URL)['options']=='-csearch_path='+schema
    assert config.ROOT==ROOT
    assert config.DATA_ROOT==Path(os.environ['TULSHE_DATA_ROOT'])


def prohibit_commands(folder):
    def denied(*args, **kwargs):
        event(folder,'external_command_attempt')
        raise AssertionError('The synthetic GPU browser campaign prohibits external commands.')
    subprocess.run=denied
    subprocess.Popen=denied


def api(folder, port):
    custody()
    from services.api.seed import seed
    seed()
    from services.api import db
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspace_alpha','user_operator','admin') ON CONFLICT DO NOTHING")
    from services.api.main import app
    import services.workers.gpu_snapshot as collector
    def forbidden_collection(**kwargs):
        event(folder,'api_collector_attempt')
        raise AssertionError('The API must only read saved GPU observations.')
    collector.collect_snapshot=forbidden_collection
    observed=(datetime.now(timezone.utc)-timedelta(minutes=11)).isoformat()
    fixture={'api':f'http://127.0.0.1:{port}','web':os.environ['TULSHE_WEB_ORIGIN'],
        'observed_at':observed,'control_file':str(folder/'control.json'),
        'checks_file':str(folder/'browser-checks.json'),'groups':GROUPS}
    (folder/'control.json').write_text(json.dumps({'behavior':'good','release':False}))
    (folder/'fixture.json').write_text(json.dumps(fixture))
    @app.get('/_fixture/evidence')
    def evidence():
        with db.transaction() as conn:
            actions=conn.execute("SELECT id,kind,state,parameters,result,error_code FROM admin_actions ORDER BY created_at,id").fetchall()
            counts={key:conn.execute(query).fetchone()['n'] for key,query in {
                'jobs':'SELECT count(*) n FROM jobs','reservations':'SELECT count(*) n FROM reservations',
                'held_credits':'SELECT COALESCE(sum(held),0) n FROM credit_lots'}.items()}
        events=[json.loads(line) for line in (folder/'events.jsonl').read_text().splitlines()] if (folder/'events.jsonl').exists() else []
        return {**counts,'actions':actions,'collector_calls':sum(value['kind']=='collector_call' for value in events),
            'external_command_attempts':sum(value['kind']=='external_command_attempt' for value in events),
            'api_collector_attempts':sum(value['kind']=='api_collector_attempt' for value in events)}
    prohibit_commands(folder)
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,lifespan='off',access_log=False)


def worker(folder):
    custody()
    import services.workers.gpu_snapshot as collector
    from services.api import admin,db
    def synthetic(**kwargs):
        control=json.loads((folder/'control.json').read_text())
        event(folder,'collector_call',behavior=control['behavior'])
        deadline=time.monotonic()+25
        while not json.loads((folder/'control.json').read_text()).get('release'):
            if time.monotonic()>deadline:raise TimeoutError('Synthetic collector gate was not released.')
            time.sleep(.05)
        fixture=json.loads((folder/'fixture.json').read_text())
        result={'schema_version':'1.0.0','observed_at':fixture['observed_at'],'profile':'two-a100',
            'allowed_devices':[0,4],'maximum_a100_devices':2,'runtime_mode':'exclusive-cold-profiles',
            'controller_state':'observed','reason_code':None,'model_health_checked':False,
            'live_model_qualification':False,'devices':[
                {'device':0,'cold_profiles':GROUPS[0],'running_profiles':['text'],'maintenance':True,
                 'fault':False,'foreign_allocation_count':1,'blocked_reasons':['maintenance','foreign_allocation']},
                {'device':4,'cold_profiles':GROUPS[4],'running_profiles':[],'maintenance':False,
                 'fault':True,'foreign_allocation_count':0,'blocked_reasons':['fault']}]}
        if control['behavior']=='malformed':
            result.update(private_token='qa-secret-must-never-reach-the-browser',
                container_id='qa-private-container-id',command=['docker','start','qa-private-cell'])
        return result
    collector.collect_snapshot=synthetic
    prohibit_commands(folder)
    while True:
        with db.transaction() as conn:
            assert not conn.execute("SELECT 1 FROM admin_actions WHERE state='queued' AND kind!='operations.gpu_snapshot'").fetchone()
        if not admin.run_once():time.sleep(.1)


def free_port():
    with socket.socket() as stream:
        stream.bind(('127.0.0.1',0));return stream.getsockname()[1]


def stop(process):
    if process.poll() is None:
        os.killpg(process.pid,signal.SIGTERM)
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=5)


def snapshot():
    names=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
    return {name:hashlib.sha256((os.readlink(ROOT/name).encode() if (ROOT/name).is_symlink()
        else (ROOT/name).read_bytes())).hexdigest() for name in sorted(set(names)-{''}) if (ROOT/name).is_file() or (ROOT/name).is_symlink()}


def run():
    import httpx,psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict,make_conninfo
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/gpu-deployment-web'/stamp;folder.mkdir(parents=True)
    dsn=os.environ['TULSHE_GPU_BROWSER_DATABASE_URL']
    assert conninfo_to_dict(dsn).get('host') in {'localhost','127.0.0.1'}
    schema='qa_gpu_browser_'+secrets.token_hex(12);created=False
    ports={'api':free_port(),'web':free_port()}
    while len(set(ports.values()))!=2:ports['web']=free_port()
    fields={'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','LC_CTYPE','TZ','TMPDIR','CI','PLAYWRIGHT_BROWSERS_PATH'}
    env={key:value for key,value in os.environ.items() if key in fields}
    env.update(DATABASE_URL=make_conninfo(dsn,options='-csearch_path='+schema),TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder/'data'),TULSHE_WEB_ORIGIN=f"http://127.0.0.1:{ports['web']}",
        TULSHE_GPU_PROFILE='two-a100',TULSHE_OBJECT_ENCRYPTION='0',TULSHE_SAFETY_MODE='development',
        TULSHE_GPU_BROWSER_SCHEMA=schema,TULSHE_GPU_BROWSER_FIXTURE=str(folder/'fixture.json'),
        TULSHE_TRAINED_REGISTRY=str(folder/'registry'),PYTHONUNBUFFERED='1',NVIDIA_VISIBLE_DEVICES='void',CUDA_VISIBLE_DEVICES='')
    for feature in ['TEXT','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:
        env['TULSHE_'+feature+'_ENABLED']='0'
    node=ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'
    vite=ROOT/'apps/web/node_modules/vite/dist/node/index.js';react=ROOT/'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
    (folder/'vite.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(vite))};import react from {json.dumps(str(react))};export default defineConfig({{root:{json.dumps(str(ROOT/'apps/web'))},plugins:[react()],server:{{port:{ports['web']},strictPort:true,proxy:{{'/v1':'http://127.0.0.1:{ports['api']}'}}}}}});\n")
    playwright=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
    (folder/'playwright.mjs').write_text(f"import {{defineConfig}} from {json.dumps(str(playwright))};export default defineConfig({{testDir:{json.dumps(str(Path(__file__).parent))},testMatch:'browser.spec.ts',workers:1,retries:0,timeout:90000,use:{{browserName:'chromium',trace:'off',screenshot:'off',video:'off'}},outputDir:{json.dumps(str(folder/'test-output'))},reporter:[['list'],['json',{{outputFile:{json.dumps(str(folder/'report.json'))}}}]]}});\n")
    result={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Actual Chromium + real isolated-schema PostgreSQL/API/Vite and a separate privileged admin worker; synthetic GPU observations only.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'database_schema':schema,'ports':ports,'model_starts':0,'docker_operations':0,'gpu_calls':0,
        'main_application_rows_modified':False,'disposable_schema_removed':False,'owned_processes_stopped':False}
    before=snapshot();processes=[];handles=[];phase='schema'
    try:
        with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created=True
        def launch(role,cmd,cwd=ROOT):
            handle=(folder/(role+'.log')).open('w');handles.append(handle)
            process=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
            processes.append(process);return process
        phase='services'
        launch('api',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'api','--folder',str(folder),'--port',str(ports['api'])])
        launch('web',[str(node),'node_modules/vite/bin/vite.js','--config',str(folder/'vite.mjs'),'--host','127.0.0.1'],ROOT/'apps/web')
        with httpx.Client(timeout=1,trust_env=False) as client:
            for url in [f"http://127.0.0.1:{ports['api']}/healthz",f"http://127.0.0.1:{ports['web']}/"]:
                deadline=time.monotonic()+45
                while True:
                    if any(process.poll() is not None for process in processes):raise RuntimeError('Owned fixture service exited.')
                    try:
                        if client.get(url).status_code==200:break
                    except httpx.HTTPError:pass
                    if time.monotonic()>deadline:raise TimeoutError('Owned fixture readiness expired.')
                    time.sleep(.15)
            launch('admin-worker',[str(ROOT/'.venv/bin/python'),str(Path(__file__).resolve()),'worker','--folder',str(folder)])
            phase='browser'
            browser=launch('browser',[str(node),'node_modules/@playwright/test/cli.js','test','--config',str(folder/'playwright.mjs')],ROOT/'apps/web')
            try:code=browser.wait(timeout=120)
            except subprocess.TimeoutExpired:stop(browser);raise
            result['browser_exit_code']=code
            result['canonical']=client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence").json()
            if (folder/'browser-checks.json').exists():result['checks']=json.loads((folder/'browser-checks.json').read_text())
            if (folder/'report.json').exists():
                report=json.loads((folder/'report.json').read_text())
                result['browser_stats']={key:report['stats'][key] for key in ['expected','unexpected','skipped','flaky']}
                result['private_browser_report_sha256']=hashlib.sha256((folder/'report.json').read_bytes()).hexdigest()
            result['passed']=code==0
    except BaseException as error:
        result.update(failure_phase=phase,error_class=type(error).__name__)
    finally:
        for process in reversed(processes):stop(process)
        for handle in handles:handle.close()
        result['owned_processes_stopped']=all(process.poll() is not None for process in processes)
        if created:
            try:
                with psycopg.connect(dsn,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                result['disposable_schema_removed']=True
            except Exception as error:result.update(passed=False,cleanup_error_class=type(error).__name__)
        after=snapshot();result.update(source_before=before,source_after=after,source_unchanged=before==after,
            completed_at=datetime.now(timezone.utc).isoformat(),private_logs=str(folder))
        if before!=after:result['passed']=False
        for path in [Path(__file__),Path(__file__).with_name('browser.spec.ts')]:
            result.setdefault('verifier_sha256',{})[str(path.relative_to(ROOT))]=hashlib.sha256(path.read_bytes()).hexdigest()
        OUT.mkdir(parents=True,exist_ok=True);target=OUT/('browser-'+stamp+'.json')
        target.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'passed':result['passed'],'output':str(target),'private_logs':str(folder),'failure_phase':result.get('failure_phase')}))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['api','worker','run'])
    parser.add_argument('--folder',type=Path);parser.add_argument('--port',type=int)
    args=parser.parse_args()
    if args.action=='api':api(args.folder,args.port)
    elif args.action=='worker':worker(args.folder)
    else:run()
