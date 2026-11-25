"""Reversible STOPPED calculator-parser staging. No action occurs on import.

Candidate installation target: infra/gpu/calculator_stage.py. Preparation and
execution require explicit root release and a clean, committed current HEAD.
This module never starts/stops/removes/execs a container or calls a model/GPU.
Native qualification and activation belong to a separate reviewed window.
"""
from __future__ import annotations
import argparse
import base64
from copy import deepcopy
import datetime as dt
import fcntl
import hashlib
import importlib.util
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

ROOT=Path(__file__).resolve().parents[2]
OLD_ID='c47635770ba093c86844ca0069dc5e6c6a571725329af79aa58ea7d5c1eba1d0'
IMAGE='sha256:d33f5c23da40b1362ebdbee17c1b475799949b9c5f29fcff212ebcd1c35938a1'
OLD_SEAL='251341919d131b3a99589d06103b94da2e8a069a2a2c24c86fd4d3ff9bce911d'
FOREIGN='fa5df8e9118a26c211365c364f2dbd81ef798bd3a9aa12343f577ed6a74e131c'
FOREIGN_IMAGE='sha256:0372147e2b3daa1baa5c6aa9b90ae5de2f926e25742650f91fa24dbca9cc645a'
FOREIGN_FP='7db21e79edf033a2df7a1c54ca1a4daa7e207a7ae262427906874d80a80b6e01'
CANONICAL='tulshe-text-gpu0'
LABEL='com.tulshe.calculator-staging-nonce'
PARSER_FLAGS=['--enable-auto-tool-choice','--tool-call-parser','qwen3_coder']
REVIEWED_CLOSURE={
 'infra/gpu/two_a100.py':'18c49323b5279d0b7c759f0588aa05e451edce0e5d6a42705aa1e3ce697fb3bc',
 'services/workers/gpu_policy.py':'9a9fffbbd383be6abab8ef57149ab418dec9c915e7ef40410020db24a4681440',
 'infra/gpu/two-a100.json':'fcade6366b9af0774427233493e5f9bfed3dad5daa2cd061d77c0dc0e5c9c39b'}
CODE=tuple(REVIEWED_CLOSURE)+('infra/gpu/calculator_stage.py','services/workers/fixed_tools.py',
 'services/workers/text_tokenizer.py','services/workers/text_parsing.py','services/workers/text_client.py',
 'services/workers/fixed_json.py','services/workers/text_registry.py','services/workers/sglang_text.py',
 'services/workers/text_adapter.py','services/workers/json_presets.py',
 'services/api/capacity.py','services/api/db.py','services/api/config.py')
BASELINE='.data/native-foreign-baseline-20261125/baseline.json'
BASELINE_SHA='f2e35b1e61c0066eac11c67ad0b62fc18019cf132383b18146d2455de3cd27f1'
PROJECT_SNAPSHOT='.data/native-foreign-baseline-20261125/operational-snapshot.json'
FILES=('.data/two-a100/applied.json','.data/text-runtime.json','.data/runtime-env.json','.data/text-runtime.token',
       BASELINE,PROJECT_SNAPSHOT)
MAX_SECONDS=300
LIBPQ_CONTROL_OVERRIDES=('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE')

def need(value,message):
    if not value:raise RuntimeError(message)
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),default=str).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def fsync_dir(path):
    descriptor=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)
def private_bytes(path,maximum=16*1024*1024):
    need(path.is_file() and not path.is_symlink() and path.stat().st_uid==os.getuid()
         and path.stat().st_mode&0o077==0 and path.stat().st_size<=maximum,'Private input custody differs')
    return path.read_bytes()
def read(path):return json.loads(private_bytes(path))
def publish(path,value,*,replace=False,raw=False):
    """Complete fsynced bytes appear atomically; exclusive publication by default."""
    data=value if raw else packed(value)+b'\n'
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    temporary=path.with_name('.'+path.name+'.'+secrets.token_hex(8))
    descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(descriptor,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        if replace:
            if path.exists():private_bytes(path)
            need(not path.is_symlink(),'Refuse symlink publication target');os.replace(temporary,path)
        else:os.link(temporary,path,follow_symlinks=False)
        fsync_dir(path.parent)
    finally:temporary.unlink(missing_ok=True)
def source_snapshot():
    """Seal actual clean committed HEAD and exact reviewed closure/protocol bytes."""
    def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT,timeout=10)
    need(Path(__file__).resolve()==ROOT/'infra/gpu/calculator_stage.py','Install/review/commit candidate before preparation')
    head=git('rev-parse','HEAD').decode().strip();need(re.fullmatch('[a-f0-9]{40}',head),'Invalid source HEAD')
    need(not git('status','--porcelain','--untracked-files=no').strip(),'Tracked source must be clean')
    hashes={}
    for name in CODE:
        data=(ROOT/name).read_bytes();need(data==git('show',head+':'+name),'Source bytes are not committed')
        hashes[name]=hashlib.sha256(data).hexdigest()
    need(all(hashes[name]==value for name,value in REVIEWED_CLOSURE.items()),'Reviewed controller/creation/fingerprint closure changed')
    need(git('rev-parse','HEAD').decode().strip()==head,'Source changed during preparation')
    return {'commit':head,'hashes':hashes}
def controller():
    spec=importlib.util.spec_from_file_location('calculator_stage_controller',ROOT/'infra/gpu/two_a100.py')
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    module.layout();return module
def control_database():
    """Bind normal admission locking to the main DB, without connecting to it."""
    # conninfo_to_dict does not expand libpq environment defaults. These
    # otherwise fill absent DSN fields and can redirect a fixed host or change
    # the unqualified normal idle queries' schema despite a pinned DSN string.
    need(not any(os.getenv(key) for key in LIBPQ_CONTROL_OVERRIDES),
         'Inherited libpq host/schema/service overrides are forbidden for main admission locking')
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    value=conninfo_to_dict(config.DATABASE_URL)
    need(config.DATA_ROOT.resolve()==ROOT/'.data','Normal controller must use main physical admission controls')
    need(value.get('host')=='127.0.0.1' and value.get('port','5432')=='55432'
        and value.get('dbname')=='tulshe' and value.get('user')=='tulshe'
        and not any(value.get(key) for key in ('options','service','servicefile','hostaddr')),
        'Normal admission locking must bind the exact main loopback database, never an inherited disposable DSN')
    return {'host':'127.0.0.1','port':55432,'dbname':'tulshe','user':'tulshe',
        'dsn_sha256':hashlib.sha256(config.DATABASE_URL.encode()).hexdigest(),'database_connection_performed':False}
def raw_fp(row):
    value={key:row[key] for key in ('Id','Image','Config','HostConfig','Mounts')}
    value['Mounts']=sorted(value['Mounts'],key=lambda item:(item['Destination'],packed(item)))
    return digest(value)
def signature(row):
    return {'id':row['Id'],'image':row['Image'],'name':row['Name'],'raw_fingerprint':raw_fp(row),
        'running':row['State']['Running'],'started_at':row['State']['StartedAt'],'pid':row['State']['Pid'],
        'restart_count':row['RestartCount']}

class Docker:
    """Read-only facade; mutations are possible solely through durable_claim()."""
    def __init__(self,ctl):self.inner=ctl.Docker();self.deadline=time.monotonic()+MAX_SECONDS;self.pending=None
    def call(self,method,path,**options):
        need(method=='GET','Mutation requires durable_claim')
        need(path in ('/containers/json',) or re.fullmatch(r'/(?:containers|networks)/[^/]+(?:/json)?',path),'Unreviewed Docker read')
        left=self.deadline-time.monotonic();need(left>0,'Staging deadline exceeded')
        return self.inner.call(method,path,timeout=min(10,left),**options)
    def inspect(self,ident):return self.call('GET','/containers/'+ident+'/json',missing=True)
    def network(self,name):return self.call('GET','/networks/'+name)
    def inventory(self):
        values=self.call('GET','/containers/json',params={'all':'true'})
        need(len(values)<=128,'Docker inventory exceeds bound')
        return {value['Id']:signature(self.inspect(value['Id'])) for value in values}
    def durable_claim(self,run,nonce,operation,path,*,body=None,params=None):
        need(operation in ('create-stopped','rename-old-away','rename-new-canonical','rollback-new-away','rollback-old-canonical'),
             'Unreviewed staging operation')
        expected='/containers/create' if operation=='create-stopped' else '/containers/'+(OLD_ID if 'old' in operation else read(run/'created.json')['id'])+'/rename'
        need(path==expected,'Mutation identity/path differs')
        value={'nonce':nonce,'operation':operation,'method':'POST','path':path,'params':params,
               'body_sha256':digest(body) if body is not None else None,'claimed_at':utc()}
        publish(run/(operation+'.claim.json'),value);self.pending=operation
        left=self.deadline-time.monotonic();need(left>0,'Staging deadline exceeded before transport')
        response=self.inner.call('POST',path,body=body,params=params,timeout=min(35,left))
        publish(run/(operation+'.ack.json'),{'nonce':nonce,'operation':operation,'acknowledged_at':utc(),'response':response})
        self.pending=None;return response

def verify_foreign(docker):
    row=docker.inspect(FOREIGN)
    need(row and row['Name']=='/ragbench_engine' and row['Image']==FOREIGN_IMAGE and raw_fp(row)==FOREIGN_FP
        and row['State']['Running'],'Exact prospective foreign service changed')
    return signature(row)
def quiet_cells(ctl,docker,deployment):
    rows={}
    for key,record in deployment['cells'].items():
        row=docker.inspect(record['id']);ctl.attest_clone(key,row,record)
        need(row['Name']=='/'+ctl.CELLS[key].name and not row['State']['Running'],'A canonical cell is active or renamed')
        rows[key]=row
    return rows
def free_port():
    with socket.socket() as sock:
        try:sock.bind(('127.0.0.1',18000))
        except OSError:raise RuntimeError('Text proxy must be stopped before static handoff') from None
def runtime_owner(path):
    value=path.stat();return {'uid':value.st_uid,'gid':value.st_gid,'mode':value.st_mode&0o777}
def create_runtime(runtime,directory):
    need(runtime.parent==directory and not runtime.exists() and not runtime.is_symlink(),'Runtime ownership differs')
    runtime.mkdir(mode=0o700);os.chown(runtime,1006,1006)
    paths=[runtime]
    for name in ('home','xdg','torch-cache','triton-cache','flashinfer'):
        child=runtime/name;child.mkdir(mode=0o700);os.chown(child,1006,1006);paths.append(child)
    for path in paths:need(runtime_owner(path)=={'uid':1006,'gid':1006,'mode':0o700},'Actual fresh runtime owner/mode differs')
    return {'uid':1006,'gid':1006,'mode':'0700','path':str(runtime),'observed_owner_verified':True}
def proposal(ctl,old,applied,config,generation,nonce):
    """Adapt reviewed b6fea0ab pure planner to a separately sealed current HEAD."""
    need(old['Id']==OLD_ID and old['Image']==IMAGE and ctl.fingerprint(old)==OLD_SEAL
        and old['Name']=='/'+CANONICAL and not old['State']['Running'],'Exact stopped rollback cell differs')
    need(old['Config']['User']=='1006:1006' and LABEL not in old['Config'].get('Labels',{}),'User/ownership differs')
    need(applied['cells']['text']['id']==OLD_ID and applied['cells']['text']['fingerprint']==OLD_SEAL,'Applied text differs')
    need(config.get('engine')=='vllm' and config.get('model_id')=='Qwen/Qwen3.5-9B' and config.get('image_digest')==IMAGE
        and config.get('release_id')=='qwen35-9b-c2022362-vllm-0191'
        and config.get('parser_settings',{})=={} and config.get('chat_template_kwargs')=={'enable_thinking':False},'Runtime settings differ')
    need(not any(key in config for key in ('parser_profile','native_tool_profiles','tool_profiles','fixed_tool_profiles')),'Tool authority must remain absent')
    cmd=old['Config']['Cmd'];need(cmd[:5]==['-m','services.workers.isolated_entrypoint','--target','vllm','--']
        and not any(x.startswith(('--tool-call-parser','--enable-auto-tool-choice','--reasoning-parser','--tool-parser-plugin')) for x in cmd),'Launch differs')
    body=ctl.creation_body('text',deepcopy(old));body['Cmd']=list(cmd)+PARSER_FLAGS;body['Labels'][LABEL]=nonce
    need(body['HostConfig']['DeviceRequests']==[{'Driver':'nvidia','Count':0,'DeviceIDs':['0'],'Capabilities':[['gpu']],'Options':{}}],
         'Stopped parser clone must target physical0 only')
    runtime=str(ROOT/'.data/calculator-stage'/generation/'runtime');count=0
    host=body['HostConfig']
    for mount in host.get('Mounts') or []:
        if mount['Target']=='/runtime':need(mount['Type']=='bind' and not mount.get('ReadOnly'),'Runtime mount differs');mount['Source']=runtime;count+=1
    binds=[]
    for value in host.get('Binds') or []:
        fields=value.split(':')
        if len(fields)>=2 and fields[1]=='/runtime':need(len(fields)==2 or fields[2]=='rw','Runtime mode differs');fields[0]=runtime;count+=1
        binds.append(':'.join(fields))
    if host.get('Binds') is not None:host['Binds']=binds
    need(count==1,'Exactly one fresh RW runtime source required')
    draft=deepcopy(config);draft['parser_settings']={'tool_call_parser':'qwen3_coder'}
    return {'create_body':body,'create_body_sha256':digest(body),'runtime':runtime,'runtime_config':draft,
        'staging_name':CANONICAL+'-parser-stage-'+generation,'rollback_name':CANONICAL+'-parser-rollback-'+generation}
def expected_new(ctl,old,row,plan,canonical=False,*,private_network):
    proposed=plan['proposal'];body=proposed['create_body']
    need(row and row['Id']!=OLD_ID and re.fullmatch('[a-f0-9]{64}',row['Id']) and row['Image']==IMAGE
        and not row['State']['Running'] and row['State']['Pid']==0,'New clone must be stopped')
    need(row['Name']=='/'+(CANONICAL if canonical else proposed['staging_name']),'New clone name differs')
    expected=deepcopy(old['Config']);expected.update({key:value for key,value in body.items() if key not in ('HostConfig','NetworkingConfig')})
    need(row['Config']==expected,'Docker created an unexpected Config')
    def host(value):
        value=deepcopy(value)
        if 'OomKillDisable' in value and value['OomKillDisable'] is None:value['OomKillDisable']=False
        return value
    need(host(row['HostConfig'])==host(body['HostConfig']),'Docker created an unexpected HostConfig')
    mounts=deepcopy(old['Mounts'])
    for mount in mounts:
        if mount['Destination']=='/runtime':mount['Source']=proposed['runtime']
    need(sorted(row['Mounts'],key=packed)==sorted(mounts,key=packed),'Docker created unexpected effective mounts')
    network=body['HostConfig']['NetworkMode'];settings=row['NetworkSettings'];endpoints=settings['Networks']
    need(isinstance(private_network,dict) and private_network.get('Id')==plan['private_network_id']
        and private_network.get('Name')==network and private_network.get('Internal') is True,
        'Actual sealed private Docker network changed')
    requested=body['NetworkingConfig']['EndpointsConfig']
    need(set(requested)==set(endpoints)=={network}
        and endpoints[network].get('Aliases')==requested[network].get('Aliases'),
        'Created clone private network name/aliases differ')
    endpoint=endpoints[network]
    if endpoint.get('NetworkID')!=plan['private_network_id']:
        # Docker has not materialized any attachment for a never-started create.
        # This exact shape comes from the retained root inspection, not from a
        # general missing-network/default-value normalization. After any start,
        # only the actual sealed NetworkID branch above is acceptable.
        empty_endpoint={'IPAMConfig':None,'Links':None,'Aliases':requested[network]['Aliases'],
            'DriverOpts':None,'GwPriority':0,'NetworkID':'','EndpointID':'','Gateway':'','IPAddress':'',
            'MacAddress':'','IPPrefixLen':0,'IPv6Gateway':'','GlobalIPv6Address':'',
            'GlobalIPv6PrefixLen':0,'DNSNames':None}
        never_started={'Status':'created','Running':False,'Paused':False,'Restarting':False,
            'OOMKilled':False,'Dead':False,'Pid':0,'ExitCode':0,'Error':'',
            'StartedAt':'0001-01-01T00:00:00Z','FinishedAt':'0001-01-01T00:00:00Z'}
        need(row['State']==never_started and type(row['RestartCount']) is int and row['RestartCount']==0
            and settings=={'SandboxID':'','SandboxKey':'','Ports':{},
            'Networks':{network:empty_endpoint}},'Unmaterialized network is allowed only for the exact never-started clone')
    record=deepcopy(plan['applied']['cells']['text']);record.update(id=row['Id'],image=IMAGE,original_id=OLD_ID,
        backup_name=proposed['rollback_name'],fingerprint=ctl.fingerprint(row),parser_runtime_generation=plan['generation'])
    ctl.attest_clone('text',row,record);return record
def pair_bytes(plan,publication=None):
    old={key:base64.b64decode(value) for key,value in plan['old_pair_b64'].items()}
    if publication is None:return old
    return {key:base64.b64decode(value) for key,value in publication['new_pair_b64'].items()}
def write_pair(run,plan,values,allowed):
    # Complete transaction intent is durable before either actual file replace.
    for relative,data in values.items():
        current=private_bytes(ROOT/relative)
        need(hashlib.sha256(current).hexdigest() in allowed[relative],'Unexpected registry/config bytes; retain fence')
        publish(ROOT/relative,data,replace=True,raw=True)
    need(all(private_bytes(ROOT/name)==value for name,value in values.items()),'Pair publication incomplete')
def verify_inventory(docker,plan,new=None,old_renamed=False):
    current=docker.inventory();before=plan['inventory'];extra=set(current)-set(before)
    need(set(before)<=set(current) and extra==({new['Id']} if new else set()),'Unexpected Docker inventory change')
    for ident,record in before.items():
        expected=deepcopy(record)
        if ident==OLD_ID and old_renamed:expected['name']='/'+plan['proposal']['rollback_name']
        need(current[ident]==expected,'Existing container static/epoch custody changed')
    need(signature(docker.inspect(FOREIGN))==plan['foreign'],'Foreign static service custody changed')
def configuration_checks(plan,*,source=True):
    current=source_snapshot()
    need(current['hashes']==plan['source']['hashes'],'Sealed code/protocol changed')
    if source:need(current==plan['source'],'Sealed current source changed')
    need(control_database()==plan['control_database'],'Normal main admission database binding changed')
    for name,value in plan['files'].items():
        if name not in plan['old_pair_b64']:need(sha(ROOT/name)==value,'Unchanged main runtime input changed')
    return current

def prepare():
    need(os.getenv('TULSHE_CALCULATOR_STAGE_PREPARE_RELEASE')=='1','Explicit root read-only preparation release required')
    source=source_snapshot();database=control_database();ctl=controller();docker=Docker(ctl)
    with ctl.exclusive():
        applied=ctl.applied(docker);rows=quiet_cells(ctl,docker,applied);free_port();foreign=verify_foreign(docker)
        inventory=docker.inventory()
        need(sha(ROOT/BASELINE)==BASELINE_SHA,'Reviewed prospective baseline changed')
        baseline=read(ROOT/BASELINE);need(sha(ROOT/PROJECT_SNAPSHOT)==baseline['snapshot_sha256'],'Project custody snapshot changed')
        protected_project=read(ROOT/PROJECT_SNAPSHOT)['docker']
        need(len(protected_project)==72 and set(protected_project)<=set(inventory),'Exact prior project identity scope differs')
        network=docker.network(rows['text']['HostConfig']['NetworkMode']);need(network['Internal'] is True,'Private internal network required')
        generation=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4);nonce=secrets.token_hex(16)
        directory=ROOT/'.data/calculator-stage'/generation;directory.mkdir(parents=True,mode=0o700,exist_ok=False)
        blobs={name:private_bytes(ROOT/name) for name in FILES};config=json.loads(blobs['.data/text-runtime.json'])
        proposed=proposal(ctl,rows['text'],applied,config,generation,nonce)
        plan={'version':1,'created_at':utc(),'generation':generation,'nonce':nonce,'source':source,'control_database':database,'old_text':rows['text'],
            'applied':applied,'inventory':inventory,'foreign':foreign,'private_network_id':network['Id'],
            'all_host_before_count':len(inventory),'protected_project_ids':sorted(protected_project),
            'files':{name:hashlib.sha256(value).hexdigest() for name,value in blobs.items()},
            'old_pair_b64':{name:base64.b64encode(blobs[name]).decode() for name in FILES[:2]},'proposal':proposed,
            'native_activation_allowed':False,'model_qualified':False,'maximum_seconds':MAX_SECONDS}
        need(source_snapshot()==source,'Source changed during preparation')
        publish(directory/'plan.json',plan)
    print(json.dumps({'plan':str(directory/'plan.json'),'sha256':sha(directory/'plan.json'),'native_activation_allowed':False}))

def read_plan(path,expected_sha):
    need(re.fullmatch('[a-f0-9]{64}',expected_sha) and sha(path)==expected_sha,'Root-reviewed plan digest differs')
    plan=read(path);need(plan['version']==1 and plan['native_activation_allowed'] is False and plan['model_qualified'] is False,'Plan scope differs')
    need(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}',plan['generation']) and re.fullmatch('[a-f0-9]{32}',plan['nonce']),'Plan ownership differs')
    directory=ROOT/'.data/calculator-stage'/plan['generation'];need(path.resolve()==directory/'plan.json' and not path.is_symlink(),'Plan location differs')
    need(plan['all_host_before_count']==len(plan['inventory']) and len(plan['protected_project_ids'])==72
         and set(plan['protected_project_ids'])<=set(plan['inventory']) and set(plan['files'])==set(FILES),'Sealed inventory/input scope differs')
    return plan,directory
def hold_fence(run,plan,reason):
    marker=ROOT/'.data/two-a100/maintenance/0.json';original=private_bytes(run/'maintenance-original.raw')
    need(private_bytes(marker)==original,'Unknown maintenance owner; do not alter its marker')
    retained=json.loads(original);retained.update(calculator_stage_nonce=plan['nonce'],operator_resolution_required=True)
    data=packed(retained)
    retained_path=run/'maintenance-retained.raw'
    if retained_path.exists():need(private_bytes(retained_path)==data,'Retained fence record changed')
    else:publish(retained_path,data,raw=True)
    poison=ROOT/'.data/two-a100/devices/0'/('calculator-stage-'+plan['nonce']+'.poison')
    if poison.exists():
        prior=read(poison);need(prior['nonce']==plan['nonce'] and prior['plan_sha256']==sha(run.parent/'plan.json'),'Foreign fault marker differs')
    else:publish(poison,{'nonce':plan['nonce'],'plan_sha256':sha(run.parent/'plan.json'),'reason':reason,'created_at':utc()})
    publish(marker,data,replace=True,raw=True)
def rollback_known(ctl,docker,run,plan,publication):
    """Only acknowledged mutations; unknown in-flight RPCs require operator resolution."""
    need(docker.pending is None,'Uncertain mutation must not race a rollback')
    old=docker.inspect(OLD_ID);need(old and not old['State']['Running'] and ctl.fingerprint(old)==OLD_SEAL,'Rollback original changed/active')
    created=read(run/'created.json') if (run/'created.json').exists() else None
    if created:
        new=docker.inspect(created['id']);need(new and not new['State']['Running'],'Variant changed/active')
        canonical=new['Name']=='/'+CANONICAL
        expected_new(ctl,plan['old_text'],new,plan,canonical=canonical,private_network=docker.network(plan['old_text']['HostConfig']['NetworkMode']))
        if canonical:
            docker.durable_claim(run,plan['nonce'],'rollback-new-away','/containers/'+new['Id']+'/rename',params={'name':plan['proposal']['staging_name']})
        old=docker.inspect(OLD_ID)
    need(old['Name'] in ('/'+CANONICAL,'/'+plan['proposal']['rollback_name']),'Rollback original has unknown name')
    if old['Name']!='/'+CANONICAL:
        docker.durable_claim(run,plan['nonce'],'rollback-old-canonical','/containers/'+OLD_ID+'/rename',params={'name':CANONICAL})
    values=pair_bytes(plan);allowed={name:{hashlib.sha256(value).hexdigest()} for name,value in values.items()}
    if publication:
        for name,value in pair_bytes(plan,publication).items():allowed[name].add(hashlib.sha256(value).hexdigest())
    write_pair(run,plan,values,allowed);quiet_cells(ctl,docker,plan['applied']);verify_inventory(docker,plan,docker.inspect(created['id']) if created else None)
    return True

def apply(path,expected_sha):
    need(os.getenv('TULSHE_CALCULATOR_STAGE_APPLY_RELEASE')=='1','Explicit root stopped-staging release required')
    plan,directory=read_plan(path,expected_sha);configuration_checks(plan)
    need((dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(plan['created_at'])).total_seconds()<=600,'Fresh staging plan required')
    ctl=controller();docker=Docker(ctl);run=directory/'apply';run.mkdir(mode=0o700,exist_ok=False)
    result={'passed':False,'plan_sha256':expected_sha,'source_commit':plan['source']['commit'],'nonce':plan['nonce'],
        'native_activations':0,'model_posts':0,'tool_authority_minted':False,'started_at':utc()}
    publish(run/'execution-intent.json',result);publication=None;manager=None;entered=False;resolved=False
    def interrupted(signum,frame):raise InterruptedError('Root staging signal '+str(signum))
    previous={sig:signal.signal(sig,interrupted) for sig in (signal.SIGINT,signal.SIGTERM)}
    with ctl.exclusive():
        try:
            configuration_checks(plan);need(all(sha(ROOT/name)==value for name,value in plan['files'].items()),'Prepared config bytes changed')
            rows=quiet_cells(ctl,docker,plan['applied']);free_port();verify_inventory(docker,plan)
            current_config=json.loads(private_bytes(ROOT/'.data/text-runtime.json'))
            need(proposal(ctl,rows['text'],plan['applied'],current_config,plan['generation'],plan['nonce'])==plan['proposal'],
                 'Actual stopped-clone proposal differs from sealed current inputs')
            network=docker.network(plan['old_text']['HostConfig']['NetworkMode'])
            need(network['Id']==plan['private_network_id'] and network['Internal'] is True,'Sealed private network changed')
            for base in (ROOT/'.data/two-a100/devices/0',ROOT/'.data/resident-hardening/devices'):ctl.assert_fault_controls_clear(base)
            manager=ctl.admission_maintenance(0);manager.__enter__();entered=True
            fsync_dir(ROOT/'.data/two-a100/maintenance')
            publish(run/'maintenance-original.raw',private_bytes(ROOT/'.data/two-a100/maintenance/0.json'),raw=True)
            quiet_cells(ctl,docker,plan['applied']);free_port();configuration_checks(plan)
            runtime=Path(plan['proposal']['runtime']);owner=create_runtime(runtime,directory)
            publish(run/'runtime-owner.json',{'nonce':plan['nonce'],**owner})
            response=docker.durable_claim(run,plan['nonce'],'create-stopped','/containers/create',
                body=plan['proposal']['create_body'],params={'name':plan['proposal']['staging_name']})
            need(re.fullmatch('[a-f0-9]{64}',response.get('Id','')),'Created identity missing')
            publish(run/'created.json',{'nonce':plan['nonce'],'id':response['Id'],'body_sha256':plan['proposal']['create_body_sha256']})
            new=docker.inspect(response['Id']);record=expected_new(ctl,plan['old_text'],new,plan,private_network=docker.network(plan['old_text']['HostConfig']['NetworkMode']))
            deployment=deepcopy(plan['applied']);deployment['cells']['text']=record
            values={'.data/two-a100/applied.json':packed(deployment)+b'\n',
                '.data/text-runtime.json':packed(plan['proposal']['runtime_config'])+b'\n'}
            publication={'nonce':plan['nonce'],'new_record':record,'new_pair_b64':{name:base64.b64encode(value).decode() for name,value in values.items()},
                'old_pair_sha256':{name:hashlib.sha256(value).hexdigest() for name,value in pair_bytes(plan).items()},
                'created_inspect_sha256':digest(new),'created_inspect':new}
            publish(run/'publication-intent.json',publication)
            docker.durable_claim(run,plan['nonce'],'rename-old-away','/containers/'+OLD_ID+'/rename',params={'name':plan['proposal']['rollback_name']})
            docker.durable_claim(run,plan['nonce'],'rename-new-canonical','/containers/'+new['Id']+'/rename',params={'name':CANONICAL})
            allowed={name:{hashlib.sha256(old).hexdigest(),hashlib.sha256(values[name]).hexdigest()} for name,old in pair_bytes(plan).items()}
            write_pair(run,plan,values,allowed);configuration_checks(plan)
            quiet_cells(ctl,docker,deployment);expected_new(ctl,plan['old_text'],docker.inspect(new['Id']),plan,canonical=True,private_network=docker.network(plan['old_text']['HostConfig']['NetworkMode']))
            verify_inventory(docker,plan,docker.inspect(new['Id']),old_renamed=True)
            result.update(passed=True,staged_stopped=True,new_record=record,
                all_host_inventory_count=len(plan['inventory'])+1,
                protected_project_inventory_count=len(set(plan['protected_project_ids'])|{new['Id']}),rollback_original_preserved=True,
                main_business_database_mutations_issued=False,foreign_lifecycle_mutations_issued=False)
            resolved=True
        except BaseException as error:
            result.update(passed=False,staged_stopped=False,error_class=type(error).__name__,
                error_message=str(error)[:400],uncertain_mutation=docker.pending)
            for sig in previous:signal.signal(sig,signal.SIG_IGN)
            if entered:
                try:
                    if not list(run.glob('*.claim.json')):
                        # Before any external mutation, an admission-directory
                        # durability failure needs no shared pair rewrite.
                        need(all(private_bytes(ROOT/name)==value for name,value in pair_bytes(plan).items()),'Unexpected pretransport pair change')
                        quiet_cells(ctl,docker,plan['applied']);verify_inventory(docker,plan)
                        result['pretransport_failed_without_shared_mutations']=True;resolved=True
                    else:
                        need(docker.pending is None,'Uncertain Docker mutation requires operator reconciliation')
                        result['known_mutations_rolled_back']=rollback_known(ctl,docker,run,plan,publication);resolved=True
                except BaseException as cleanup:
                    result.update(rollback_passed=False,rollback_error_class=type(cleanup).__name__)
                    try:hold_fence(run,plan,'Uncertain staging state: '+type(cleanup).__name__);result['owned_fence_retained']=True
                    except BaseException as fence:result['fence_error_class']=type(fence).__name__
        finally:
            if entered and not resolved and not result.get('owned_fence_retained'):
                # A filesystem failure must never let generator finalization
                # remove the already-fsynced original normal admission fence.
                # os._exit leaves that exact owner marker for root resolution;
                # it does not stop/start any container or touch the foreign app.
                try:publish(run/'emergency-retained-fence.json',result)
                except BaseException:pass
                os.write(2,b'Unresolved stopped staging; normal admission fence retained. Root reconciliation required.\n')
                os._exit(3)
            if entered:
                try:
                    manager.__exit__(None,None,None);fsync_dir(ROOT/'.data/two-a100/maintenance')
                    result['normal_maintenance_released']=True
                except BaseException as error:result['maintenance_exit_error_class']=type(error).__name__
            for sig,handler in previous.items():signal.signal(sig,handler)
            result.update(completed_at=utc(),resolved=resolved)
            result['passed']=bool(result['passed'] and not result.get('error_class') and resolved
                and result.get('normal_maintenance_released'))
            publish(run/'result.json',result)
    print(json.dumps({'passed':result['passed'],'result':str(run/'result.json'),'native_activations':0}));return 0 if result['passed'] else 2

def reconcile(path,expected_sha):
    """Read-only inspection; never adopts an uncertain create or clears a fence."""
    plan,directory=read_plan(path,expected_sha);configuration_checks(plan,source=False);ctl=controller();docker=Docker(ctl)
    with ctl.exclusive():
        run=directory/'apply';old=docker.inspect(OLD_ID);candidate=docker.inspect(plan['proposal']['staging_name']);canonical=docker.inspect(CANONICAL)
        created=read(run/'created.json') if (run/'created.json').exists() else None
        new=docker.inspect(created['id']) if created else candidate
        claims=[p.stem.replace('.claim','') for p in run.glob('*.claim.json')]
        unacknowledged=[name for name in claims if not (run/(name+'.ack.json')).exists()]
        classification='operator_resolution_required'
        if not unacknowledged and old and old['Name']=='/'+CANONICAL and all(private_bytes(ROOT/n)==v for n,v in pair_bytes(plan).items()):classification='old_pair_consistent'
        if (run/'publication-intent.json').exists():
            publication=read(run/'publication-intent.json')
            if not unacknowledged and new and new['Name']=='/'+CANONICAL and all(private_bytes(ROOT/n)==v for n,v in pair_bytes(plan,publication).items()):classification='new_pair_consistent_stopped' if not new['State']['Running'] else 'new_pair_active_stop_externally_first'
        report={'plan_sha256':expected_sha,'nonce':plan['nonce'],'classification':classification,'unacknowledged_mutations':unacknowledged,
            'old':signature(old) if old else None,'new':signature(new) if new else None,'canonical_id':canonical['Id'] if canonical else None,
            'foreign_unchanged':verify_foreign(docker)==plan['foreign'],'runtime_config_sha256':sha(ROOT/'.data/text-runtime.json'),
            'applied_sha256':sha(ROOT/'.data/two-a100/applied.json'),'mutations_performed':False,'read_at':utc()}
    # stdout only; root may save a new private immutable read-only observation.
    print(json.dumps(report));return 0

def rollback(path,expected_sha,resolution):
    """Explicit root operator rollback, including an exactly retained own fence.

    Root must first resolve every in-flight/uncertain Docker transport externally.
    This command never retries an old mutation, stops a model or deletes a clone.
    """
    need(os.getenv('TULSHE_CALCULATOR_STAGE_ROLLBACK_RELEASE')=='1','Explicit root rollback release required')
    plan,directory=read_plan(path,expected_sha);current=configuration_checks(plan,source=False);operator=read(resolution)
    need(operator.get('plan_sha256')==expected_sha and operator.get('nonce')==plan['nonce']
        and operator.get('current_source_commit')==current['commit'] and operator.get('no_mutation_rpc_inflight_confirmed') is True
        and operator.get('rollback_exact_owned_generation') is True,'Explicit source-bound operator resolution required')
    ctl=controller();docker=Docker(ctl);run=directory/'apply';original=read(run/'execution-intent.json')
    need(original['nonce']==plan['nonce'],'Apply owner differs')
    # New rollback operation names never reuse an earlier claim. A failed
    # rollback must be independently reconciled, never automatically repeated.
    need(not (run/'rollback-execution-intent.json').exists(),'A prior rollback requires a new reviewed recovery plan')
    publish(run/'rollback-execution-intent.json',{'plan_sha256':expected_sha,'resolution_sha256':sha(resolution),'nonce':plan['nonce'],'at':utc()})
    marker=ROOT/'.data/two-a100/maintenance/0.json';poison=ROOT/'.data/two-a100/devices/0'/('calculator-stage-'+plan['nonce']+'.poison')
    manager=None;entered=False;fence_durable=False;resolved_noop=False;owned_marker=None;success=False
    out={'passed':False,'native_activations':0,'started_at':utc()}
    with ctl.exclusive():
        try:
            if marker.exists():
                actual=private_bytes(marker);choices=[private_bytes(run/name) for name in ('maintenance-original.raw','maintenance-retained.raw') if (run/name).exists()]
                need(actual in choices,'Foreign maintenance marker must never be removed');owned_marker=actual
                fsync_dir(marker.parent);fence_durable=True;ctl.idle(0)
            else:
                manager=ctl.admission_maintenance(0);manager.__enter__();entered=True
                fsync_dir(marker.parent);fence_durable=True
                # A later explicit rollback has a fresh normal marker. Keep its
                # exact bytes under a distinct name; never overwrite old proof.
                publish(run/'rollback-maintenance-original.raw',private_bytes(marker),raw=True)
            publication=read(run/'publication-intent.json') if (run/'publication-intent.json').exists() else None
            # Unacknowledged original transports are resolved only by the
            # source-bound operator record. A positive exact nonce/body/ID
            # inspection may create a NEW resolution receipt, never a fake RPC
            # acknowledgment or a repeated create operation.
            if (run/'create-stopped.claim.json').exists() and not (run/'created.json').exists():
                resolved_id=operator.get('resolved_created_id')
                if resolved_id is not None:
                    need(re.fullmatch('[a-f0-9]{64}',resolved_id),'Resolved created identity differs')
                    observed=docker.inspect(resolved_id)
                    expected_new(ctl,plan['old_text'],observed,plan,canonical=bool(observed and observed['Name']=='/'+CANONICAL),private_network=docker.network(plan['old_text']['HostConfig']['NetworkMode']))
                    publish(run/'created.json',{'nonce':plan['nonce'],'id':resolved_id,
                        'body_sha256':plan['proposal']['create_body_sha256'],'operator_resolution_sha256':sha(resolution),
                        'rpc_acknowledgment_claimed':False})
                else:
                    need(operator.get('no_created_container_confirmed') is True and docker.inspect(plan['proposal']['staging_name']) is None,
                         'Exact created identity/absence needs explicit resolved operator evidence')
                    verify_inventory(docker,plan)
            success=rollback_known(ctl,docker,run,plan,publication)
            if poison.exists():
                value=read(poison);need(value['nonce']==plan['nonce'] and value['plan_sha256']==expected_sha,'Unknown fault fence');publish(run/'resolved-poison.json',value);poison.unlink();fsync_dir(poison.parent)
            if owned_marker is not None:
                need(private_bytes(marker)==owned_marker,'Maintenance owner changed');publish(run/'resolved-maintenance.raw',owned_marker,raw=True);marker.unlink();fsync_dir(marker.parent)
            out.update(passed=True,old_pair_restored=True,retained_clone_deleted=False)
        except BaseException as error:
            out.update(passed=False,error_class=type(error).__name__,error_message=str(error)[:400])
            if entered and not fence_durable:
                resolved_noop=True;out['pretransport_failed_without_shared_mutations']=True
            elif entered:
                # This rollback owns a fresh normal marker, so retain it by an
                # atomic change to its recorded same owner/nonce. The original
                # apply marker/proof remains untouched.
                try:
                    raw=private_bytes(run/'rollback-maintenance-original.raw');need(private_bytes(marker)==raw,'Rollback maintenance owner changed')
                    retained=json.loads(raw);retained.update(calculator_stage_nonce=plan['nonce'],operator_resolution_required=True)
                    publish(run/'rollback-maintenance-retained.raw',packed(retained),raw=True)
                    publish(marker,packed(retained),replace=True,raw=True);out['owned_fence_retained']=True
                except BaseException as held:out['fence_error_class']=type(held).__name__
        finally:
            if entered and not (success or resolved_noop) and not out.get('owned_fence_retained'):
                try:publish(run/'rollback-emergency-retained-fence.json',out)
                except BaseException:pass
                os.write(2,b'Unresolved rollback; normal admission fence retained. Root reconciliation required.\n');os._exit(3)
            if entered:
                try:manager.__exit__(None,None,None);fsync_dir(marker.parent)
                except BaseException as error:out['maintenance_exit_error_class']=type(error).__name__
            out['passed']=bool(out['passed'] and success and not out.get('error_class')
                and not out.get('maintenance_exit_error_class'))
            out['completed_at']=utc();publish(run/'rollback-result.json',out)
    print(json.dumps({'passed':out['passed'],'result':str(run/'rollback-result.json')}));return 0 if out['passed'] else 2

def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('prepare')
    for name in ('apply','reconcile','rollback'):
        child=sub.add_parser(name);child.add_argument('--plan',type=Path,required=True);child.add_argument('--plan-sha256',required=True)
        if name=='rollback':child.add_argument('--operator-resolution',type=Path,required=True)
    args=parser.parse_args();os.umask(0o077)
    if args.command=='prepare':prepare();return 0
    if args.command=='apply':return apply(args.plan,args.plan_sha256)
    if args.command=='reconcile':return reconcile(args.plan,args.plan_sha256)
    return rollback(args.plan,args.plan_sha256,args.operator_resolution)

if __name__=='__main__':raise SystemExit(main())
