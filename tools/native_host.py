#!/usr/bin/env python3
"""Wire a fresh local development app to a newly bootstrapped native controller.

init-app starts ONLY its separately initialized owned PostgreSQL service. Native
models are activated explicitly with the existing controller. No old app DB,
runtime file, object key, training approval or qualification is adopted.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(Path(__file__).parent))
import native_bootstrap as nb
from tools import cpu_dev as cpu


def private(path):return nb.read_json(path,private=True)
def store():return ROOT/'.data/native-bootstrap/control'
def runtime():return ROOT/'.data/runtime-env.json'


def no_postgres_environment():
    # libpq combines explicit connection strings with ambient PGHOSTADDR,
    # PGSERVICE and other PG* defaults. Refuse them before any SQL or launch.
    nb.require(not any(key.startswith('PG')for key in os.environ),'AMBIENT_POSTGRES_SELECTORS_REFUSED')


def native_authority(docker,ctl,*,stopped):
    plan=private(store()/'plan.json');seal=private(store()/'plan-seal.json')
    nb.require(plan['root']==str(ROOT)and seal=={'plan_sha256':nb.digest(store()/'plan.json'),
               'preparation_sha256':nb.digest(store()/'preparation.json')},'FRESH_NATIVE_PLAN_CHANGED')
    nb.require(plan['template_sha256']==private(store()/'preparation.json')['template_sha256'],'FRESH_TEMPLATE_BINDING_CHANGED')
    for name,expected in plan['source_files'].items():
        path=ROOT/nb.relative(name)
        nb.require(path.resolve(strict=True)==path and nb.regular(path).st_size<=nb.MAX_JSON
                   and nb.digest(path)==expected,'FRESH_PUBLIC_SOURCE_CHANGED')
    for path,expected in plan['pins'].items():
        # Explicit activation creates controller proxy files; the pinned
        # directory identities and every prepared file remain unchanged.
        nb.require(nb.pin(Path(path),private=Path(path)not in(ROOT,ROOT/'.data'),contents='sha256'in expected)==expected,'FRESH_NATIVE_PATH_CHANGED')
    applied=ctl.applied(docker)
    nb.require(set(plan['cells'])in(set(ctl.REBUILD_V1_CELLS),set(ctl.REBUILD_V2_CELLS))and set(plan['cells'])<=set(ctl.CELLS)
               and applied.get('fresh_deployment_nonce')==plan['nonce']and set(applied['cells'])==set(plan['cells'])
               and applied['layout_sha256']==nb.digest(ROOT/'infra/gpu/two-a100.json'),'FRESH_NATIVE_CONTROLLER_REQUIRED')
    for key,record in applied['cells'].items():
        row=docker.inspect(record['id'])
        nb.require(record['image']==plan['cells'][key]['Image']and row['Config']['Labels'].get(nb.OWNER)==plan['nonce']
                   and(not stopped or row['State']['Running']is False),'FRESH_STOPPED_NATIVE_REGISTRY_REQUIRED')
    return plan,applied


def pg_scope(docker,record,*,running=False):
    filters=json.dumps({'label':['com.docker.compose.project='+record['project']]})
    rows=docker.call('GET','/containers/json',params={'all':True,'filters':filters})
    nb.require(type(rows)is list and len(rows)<=1,'CPU_PROJECT_APP_HISTORY_REFUSED')
    row=None
    for summary in rows:
        row=docker.inspect(summary['Id']);nb.require(type(row)is dict,'OWNED_POSTGRES_CONTAINER_UNAVAILABLE')
        labels=row['Config'].get('Labels')or{}
        nb.require(labels.get(cpu.LABEL)==record['owner']and labels.get('com.docker.compose.project')==record['project']
                   and labels.get('com.docker.compose.service')=='postgres'
                   and row['Config'].get('Image')==cpu.POSTGRES and not row['HostConfig'].get('DeviceRequests')
                   and not row['HostConfig'].get('Devices')and row['HostConfig'].get('Runtime')=='runc','CPU_APP_OR_FOREIGN_CONTAINER_REFUSED')
    volumes=docker.call('GET','/volumes',params={'filters':filters}).get('Volumes')or[]
    nb.require(all(v['Name']==record['project']+'_postgres'and(v.get('Labels')or{}).get(cpu.LABEL)==record['owner']for v in volumes),'CPU_ARTIFACT_OR_FOREIGN_VOLUME_REFUSED')
    for network in docker.call('GET','/networks',params={'filters':filters}):
        nb.require(network.get('Labels',{}).get(cpu.LABEL)==record['owner']and network.get('Driver')=='bridge'
                   and network.get('Internal')is False,'OWNED_CPU_PUBLISHED_PORT_BRIDGE_REQUIRED')
    if running:
        nb.require(row and row['State']['Running']is True,'OWNED_POSTGRES_NOT_RUNNING')
        binding=[{'HostIp':'127.0.0.1','HostPort':str(record['ports']['postgres'])}]
        nb.require(row['NetworkSettings'].get('Ports',{}).get('5432/tcp')==binding,'OWNED_LOOPBACK_POSTGRES_PORT_REQUIRED')
    return row


def empty_database(url):
    no_postgres_environment()
    import psycopg
    from psycopg.rows import dict_row
    try:
        with psycopg.connect(url,autocommit=True,row_factory=dict_row,connect_timeout=5,
                             options='-c statement_timeout=5000 -c default_transaction_read_only=on')as connection:
            with connection.transaction():
                connection.execute('SET TRANSACTION READ ONLY')
                identity=connection.execute("SELECT current_database() AS database,current_user AS role,(SELECT system_identifier::text FROM pg_control_system()) AS system_id").fetchone()
                count=connection.execute("SELECT count(*) AS count FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_%' AND c.relkind IN ('r','p','v','m','S','f')").fetchone()['count']
                nb.require(identity['database']=='tulshe'and identity['role']=='tulshe'and re.fullmatch('[0-9]{1,30}',identity['system_id'])
                           and count==0,'NEW_EMPTY_APPLICATION_DATABASE_REQUIRED')
                return dict(identity)
    except psycopg.Error:
        raise nb.Error('NEW_EMPTY_APPLICATION_DATABASE_UNAVAILABLE')from None


def database_identity(url):
    """Observe cluster identity without migrating or otherwise writing the DB."""
    no_postgres_environment()
    import psycopg
    from psycopg.rows import dict_row
    try:
        with psycopg.connect(url,autocommit=True,row_factory=dict_row,connect_timeout=5,
                             options='-c statement_timeout=5000 -c default_transaction_read_only=on')as connection:
            with connection.transaction():
                connection.execute('SET TRANSACTION READ ONLY')
                return dict(connection.execute("SELECT current_database() AS database,current_user AS role,(SELECT system_identifier::text FROM pg_control_system()) AS system_id").fetchone())
    except psycopg.Error:
        raise nb.Error('OWNED_POSTGRES_IDENTITY_UNAVAILABLE')from None


def attest_database(docker,record,receipt,url,*,check_database=None):
    expected=receipt['database_identity']
    nb.require(type(expected)is dict and set(expected)=={'database','role','system_id'}
               and expected['database']=='tulshe'and expected['role']=='tulshe'
               and type(expected['system_id'])is str and re.fullmatch('[0-9]{1,30}',expected['system_id'])
               and type(receipt['postgres_id'])is str and bool(receipt['postgres_id']),'ORIGINAL_POSTGRES_RECEIPT_REQUIRED')
    def observe():
        row=pg_scope(docker,record,running=True)
        nb.require(row['Id']==receipt['postgres_id'],'ORIGINAL_POSTGRES_CONTAINER_REQUIRED')
        state=row['State']
        nb.require(type(state.get('StartedAt'))is str and bool(state['StartedAt'])
                   and type(state.get('Pid'))is int and state['Pid']>0
                   and type(row.get('RestartCount'))is int and row['RestartCount']>=0,'POSTGRES_RUNNING_IDENTITY_REQUIRED')
        return row['Id'],state['StartedAt'],state['Pid'],row['RestartCount']
    before=observe()
    try:identity=(check_database or database_identity)(url)
    except nb.Error:raise
    except Exception:raise nb.Error('OWNED_POSTGRES_IDENTITY_UNAVAILABLE')from None
    nb.require(observe()==before,'POSTGRES_CHANGED_DURING_IDENTITY_QUERY')
    nb.require(type(identity)is dict and identity==expected,'ORIGINAL_POSTGRES_DATABASE_IDENTITY_REQUIRED')


def init_app(name,docker,ctl,*,check_database=empty_database):
    no_postgres_environment()
    nb.require(name=='native'or name.startswith('native-'),'SEPARATE_NEW_NATIVE_CPU_PROJECT_REQUIRED')
    nb.require(not runtime().exists()and not runtime().is_symlink(),'EXISTING_MAIN_RUNTIME_REFUSED')
    plan,_=native_authority(docker,ctl,stopped=True)
    path,record=cpu.load(name);cpu.assert_owned(record)
    nb.require(not(path/'web-build.sha256').exists(),'PREVIOUS_CPU_APPLICATION_PROJECT_REFUSED')
    pg_scope(docker,record)
    native_env=private(Path(plan['runtime_environment_path']))
    nb.require('DATABASE_URL'not in native_env and all(v=='0'for k,v in native_env.items()if k.endswith('_ENABLED')),'NATIVE_DEFAULT_OFF_ENV_REQUIRED')
    intent={'schema_version':'1.0.0','native_nonce':plan['nonce'],'cpu_name':name,'cpu_project':record['project'],
            'cpu_owner':record['owner'],'compose_sha256':record['compose_sha256'],'generation_calls':0}
    intent_path=store()/'app-setup-intent.json'
    if intent_path.exists():nb.require(private(intent_path)==intent,'APP_SETUP_INTENT_CHANGED')
    else:nb.write_new(intent_path,intent)
    cpu.compose(path,record,['up','-d','--wait','--wait-timeout','90','postgres'])
    pg=pg_scope(docker,record,running=True)
    spec=private(path/'compose.json');password=spec['services']['postgres']['environment']['POSTGRES_PASSWORD']
    database=f'postgresql://tulshe:{password}@127.0.0.1:{record["ports"]["postgres"]}/tulshe'
    identity=check_database(database)  # Read-only; runs before generating keys.
    native_authority(docker,ctl,stopped=True);cpu.assert_owned(record)
    keys=ROOT/'.data/native-bootstrap/app-keys';cpu.container_init(keys)
    env={**native_env,'DATABASE_URL':database,'TULSHE_PROFILE':'cpu-dev','TULSHE_DATA_ROOT':str(ROOT/'.data'),
         'TULSHE_WEB_ORIGIN':'http://localhost:5173','TULSHE_OBJECT_ENCRYPTION':'1','TULSHE_CRYPTO_BACKEND':'local',
         'TULSHE_SIGNING_KEY_FILE':str(keys/'session.key'),'TULSHE_CRYPTO_KEYRING_FILE':str(keys/'objects.json'),
         'TULSHE_PLAINTEXT_TMPDIR':'/dev/shm/tulshe-native-'+plan['nonce'][:16], 'TULSHE_DECODE_MODE':'broker'}
    nb.require(all(v=='0'for k,v in env.items()if k.endswith('_ENABLED')),'APP_DEFAULT_OFF_REQUIRED')
    nb.write_new(runtime(),env)
    receipt={**intent,'postgres_id':pg['Id'],'database_identity':identity,'runtime_sha256':nb.digest(runtime()),
             'session_sha256':nb.digest(keys/'session.key'),'objects_sha256':nb.digest(keys/'objects.json')}
    nb.write_new(store()/'app-setup-receipt.json',receipt)
    return {'initialized':True,'profile':'cpu-dev','native_flags_enabled':False,'generation_calls':0}


def environment(docker,*,check_database=None):
    no_postgres_environment()
    receipt_path=store()/'app-setup-receipt.json'
    observed={receipt_path:nb.pin(receipt_path,private=True,contents=True)}
    receipt=private(receipt_path);path,record=cpu.load(receipt['cpu_name']);record_bytes=nb.packed(record)
    nb.require(record['project']==receipt['cpu_project']and record['owner']==receipt['cpu_owner']
               and record['compose_sha256']==receipt['compose_sha256'],'FRESH_APP_PROJECT_CHANGED')
    observed[runtime()]=nb.pin(runtime(),private=True,contents=True)
    initial=receipt['runtime_sha256'];current=observed[runtime()]['sha256']
    enabled=store()/'text-engineering-enabled.json'
    if enabled.exists():
        observed[enabled]=nb.pin(enabled,private=True,contents=True)
        evidence=private(enabled)
        nb.require(evidence['original_runtime_sha256']==initial and evidence['runtime_sha256']==current,'ENGINEERING_RUNTIME_CHANGED')
    else:nb.require(current==initial,'FRESH_APP_RUNTIME_CHANGED')
    env=private(runtime());keys=ROOT/'.data/native-bootstrap/app-keys'
    for target in(path/'compose.json',keys/'session.key',keys/'objects.json'):
        observed[target]=nb.pin(target,private=True,contents=True)
    spec=private(path/'compose.json');password=spec['services']['postgres']['environment']['POSTGRES_PASSWORD']
    expected=f'postgresql://tulshe:{password}@127.0.0.1:{record["ports"]["postgres"]}/tulshe'
    nb.require(env.get('DATABASE_URL')==expected and env.get('TULSHE_PROFILE')=='cpu-dev'
               and env.get('TULSHE_DATA_ROOT')==str(ROOT/'.data')and env.get('TULSHE_OBJECT_ENCRYPTION')=='1'
               and nb.digest(keys/'session.key')==receipt['session_sha256']and nb.digest(keys/'objects.json')==receipt['objects_sha256'], 'FRESH_APP_KEYS_OR_DATABASE_CHANGED')
    nb.require(all(v=='0'or(k=='TULSHE_TEXT_ENABLED'and enabled.exists()and v=='1')for k,v in env.items()if k.endswith('_ENABLED')),'UNAPPROVED_NATIVE_FLAG_CHANGE')
    attest_database(docker,record,receipt,expected,check_database=check_database)
    final_path,final_record=cpu.load(receipt['cpu_name'])
    nb.require(final_path==path and nb.packed(final_record)==record_bytes
               and enabled.exists()==(enabled in observed)
               and all(nb.pin(target,private=True,contents=True)==pin for target,pin in observed.items()),
               'FRESH_APP_STATE_CHANGED_DURING_DATABASE_ATTESTATION')
    return {**cpu.clean_env(),**env},receipt


def proxy_owned(row,ctl):
    record=private(ctl.STATE/'proxies/text/proxy.json');pid=record['pid']
    info=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
    cmd=[v.decode()for v in Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')if v]
    network=row['HostConfig']['NetworkMode'];address=row['NetworkSettings']['Networks'][network]['IPAddress']
    nb.require(info[0]!='Z'and info[19]==str(record['start_ticks'])and os.getpgid(pid)==pid
               and Path(f'/proc/{pid}').stat().st_uid==1006 and record['address']==address and record['port']==18000
               and cmd[1:4]==['-m','infra.gpu.resident_hardening','proxy']
               and cmd[cmd.index('--address')+1]==address and cmd[cmd.index('--port')+1]=='18000'
               and cmd[cmd.index('--upstream-port')+1]=='8000','OWNED_TEXT_LOOPBACK_PROXY_REQUIRED')


def text_ready(env,docker,ctl):
    plan,applied=native_authority(docker,ctl,stopped=False);record=applied['cells']['text'];row=docker.inspect(record['id'])
    nb.require(row['State']['Running']is True and all(not docker.inspect(r['id'])['State']['Running']for k,r in applied['cells'].items()if k!='text'and r['assigned_device']==0),'EXCLUSIVE_TEXT_GPU0_REQUIRED')
    ctl.assert_activation_faults_clear(0);proxy_owned(row,ctl)
    config=private(Path(env['TULSHE_TEXT_RUNTIME_FILE']))
    nb.require(config.get('engine')=='vllm'and config.get('base_url')=='http://127.0.0.1:18000'
               and config.get('image_digest')==record['image']and config.get('model_id')=='Qwen/Qwen3.5-9B'
               and config.get('cache_mode')=='disabled'and config.get('chat_template_kwargs')=={'enable_thinking':False}
               and config.get('production_eligible')is False,'EXACT_PLAINTEXT_ENGINEERING_PROFILE_REQUIRED')
    token_path=Path(env['TULSHE_TEXT_TOKEN_FILE']);nb.pin(token_path,private=True);nb.regular(token_path,4096)
    token=token_path.read_text().strip();nb.require(32<=len(token)<=4096,'FRESH_TEXT_TOKEN_REQUIRED')
    import httpx
    with httpx.Client(timeout=5,trust_env=False,follow_redirects=False,headers={'Authorization':'Bearer '+token})as client:
        for suffix in ('/health','/v1/models'):
            with client.stream('GET',config['base_url']+suffix)as response:
                nb.require(response.status_code==200,'TEXT_HEALTH_OR_MODEL_NOT_READY');raw=bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk);nb.require(len(raw)<=65536,'TEXT_READINESS_RESPONSE_TOO_LARGE')
                if suffix=='/v1/models':
                    models=json.loads(raw);nb.require(type(models.get('data'))is list and [m.get('id')for m in models['data']]==[config['model_id']],'EXACT_TEXT_MODEL_NOT_READY')
    # Health calls are observations, never generation. Recheck current custody.
    _,final=native_authority(docker,ctl,stopped=False)
    nb.require(final['cells']['text']==record and docker.inspect(record['id'])['State']['Running']is True
               and all(not docker.inspect(r['id'])['State']['Running']for k,r in final['cells'].items()if k!='text'and r['assigned_device']==0),'TEXT_READINESS_CHANGED_DURING_HEALTH')
    ctl.assert_activation_faults_clear(0);proxy_owned(docker.inspect(record['id']),ctl)
    return {'cell_id':record['id'],'image':record['image'],'model_id':config['model_id'],'generation_calls':0,
            'scope':'local plaintext engineering readiness only; no production or historical qualification'}


def enable_text(docker,ctl,*,ready=text_ready,check_database=None):
    env,receipt=environment(docker,check_database=check_database);evidence=ready(env,docker,ctl)
    final_env,final_receipt=environment(docker,check_database=check_database)
    nb.require(final_env==env and final_receipt==receipt,'APP_ENV_CHANGED_DURING_TEXT_READINESS')
    target=runtime();before=nb.pin(target,private=True,contents=True);old=private(target)
    nb.require(before['sha256']==receipt['runtime_sha256']and nb.sha(nb.packed(old)+b'\n')==receipt['runtime_sha256']
               and old.get('TULSHE_TEXT_ENABLED')=='0','TEXT_ALREADY_ENABLED_OR_CHANGED')
    new={**old,'TULSHE_TEXT_ENABLED':'1'}
    intent={**evidence,'original_runtime_sha256':nb.digest(target),'new_runtime_sha256':nb.sha(nb.packed(new)+b'\n')}
    nb.write_new(store()/'text-engineering-enable-intent.json',intent)
    nb.require(nb.pin(target,private=True,contents=True)==before,'APP_ENV_CHANGED_BEFORE_TEXT_ENABLE')
    replacement=store()/'text-enabled-runtime.json';nb.write_new(replacement,new)
    os.replace(replacement,target)
    parent=os.open(target.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(parent)
    finally:os.close(parent)
    nb.write_new(store()/'text-engineering-enabled.json',{'original_runtime_sha256':receipt['runtime_sha256'],
                 'runtime_sha256':nb.digest(target),**evidence})
    return {'text_engineering_enabled':True,'other_native_flags_enabled':False,'generation_calls':0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('init-app').add_argument('--cpu-name',default='native')
    commands.add_parser('broker')
    commands.add_parser('enable-text')
    commands.add_parser('run').add_argument('argv',nargs=argparse.REMAINDER)
    args=parser.parse_args()
    try:
        # Strip ambient DSNs/flags/secret selectors before importing app crypto.
        no_postgres_environment()
        clean=cpu.clean_env();os.environ.clear();os.environ.update(clean)
        if args.command in('init-app','enable-text'):
            from infra.gpu import two_a100 as ctl
            docker=ctl.Docker()
            try:result=init_app(args.cpu_name,docker,ctl)if args.command=='init-app'else enable_text(docker,ctl)
            finally:docker.client.close()
            print(json.dumps(result,sort_keys=True));return
        from infra.gpu import two_a100 as ctl
        docker=ctl.Docker()
        try:env,_=environment(docker)
        finally:docker.client.close()
        if args.command=='broker':
            target=Path(env['TULSHE_DECODE_BROKER_SOCKET'])
            nb.require(not target.exists()and not target.is_symlink(),'EXISTING_BROKER_SOCKET_REFUSED')
            command=[str(ROOT/'.venv/bin/python'),'-m','services.asset_processing.broker','--socket',str(target)]
        else:
            command=args.argv[1:]if args.argv[:1]==['--']else args.argv
            nb.require(bool(command),'EXPLICIT_COMMAND_REQUIRED')
        os.chdir(ROOT);os.execvpe(command[0],command,env)
    except nb.Error as exc:parser.exit(1,'Fresh native host setup refused: '+str(exc)+'. Existing data and resources were retained.\n')
    except (OSError,ValueError,KeyError,IndexError):parser.exit(1,'Fresh native host setup failed; retain the owned state and inspect its private journal.\n')


if __name__=='__main__':main()
