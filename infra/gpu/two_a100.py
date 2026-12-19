"""Strict two-A100 deployment with explicit, mutually exclusive cold profiles.

apply creates stopped replacements only. activate refuses foreign allocations,
drains owned peers, and starts one exact container on one allowed device. Original
containers and private inspection snapshots remain available for investigation.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time

import httpx

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from services.workers.gpu_policy import DEFAULT_PROFILE, allowed_devices, require_device

STATE=ROOT/'.data/two-a100'
LAYOUT=ROOT/'infra/gpu/two-a100.json'
LABEL='com.tulshe.gpu-profile'
BASELINE=ROOT/'artifacts/verification/recursive-20261120/runtime-20261120T145624Z.json'


@dataclass(frozen=True)
class Cell:
    name:str
    device:int
    port:int
    upstream:int
    free_mib:int
    startup_seconds:int=600
    text:bool=False


BASE_CELLS={
 'text':Cell('tulshe-text-gpu0',0,18000,8000,65536,600,True),
 'research':Cell('tulshe-research-gpu2',0,18001,8000,75776,600,True),
 'image':Cell('tulshe-image-gpu1',0,18101,18101,32768),
 'speech':Cell('tulshe-speech-gpu4',4,18104,18104,16384),
 'music':Cell('tulshe-music-gpu4',4,18105,18105,16384),
 'music120':Cell('tulshe-music-120-gpu4',4,18111,18111,16384),
 'video':Cell('tulshe-video-gpu4',4,18106,18106,34816),
 'video720':Cell('tulshe-video-720-gpu4',4,18112,18112,34816),
 'effects':Cell('tulshe-effects-gpu4',4,18107,18107,16384),
 'conditioned-image':Cell('tulshe-conditioned-image-gpu4',4,18108,18108,34816),
 'conditioned-audio':Cell('tulshe-conditioned-audio-gpu1',4,18109,18109,53248),
 'wan':Cell('tulshe-conditioned-wan-gpu1',4,18110,18110,61440,900),
}

# Optional profiles are installed explicitly. Their absence does not invalidate
# the preserved twelve-cell deployment or create/start any model automatically.
OPTIONAL_CELLS={
 'research64k-bf16':Cell('tulshe-research64k-bf16-gpu0',0,18011,8000,75776,600,True),
 'speech-bengali':Cell('tulshe-speech-maya-bn-gpu4',4,18117,18117,32768,120),
 'image-reference':Cell('tulshe-image-reference-gpu0',0,18101,18101,32768),
 'image-pair':Cell('tulshe-image-pair-gpu0',0,18118,18118,32768),
 'zimage':Cell('tulshe-zimage-gpu0',0,18114,18114,32768),
 'video-native720':Cell('tulshe-video-native720-gpu4',4,18115,18115,34816,900),
 'video-native1080':Cell('tulshe-video-native1080-gpu4',4,18116,18116,53248,1200),
 'native-qwen-adapter':Cell('tulshe-native-qwen-adapter-gpu0',0,18130,18130,65536,120),
 'native-ace-adapter':Cell('tulshe-native-ace-adapter-gpu4',4,18131,18131,32768,120),
 'native-flux-adapter':Cell('tulshe-native-flux-adapter-gpu0',0,18132,18132,49152,120),
 'native-ltx-lab':Cell('tulshe-native-ltx-lab-gpu4',4,18127,18127,73728,120),
 'private-ltx-eval':Cell('tulshe-private-ltx-eval-gpu4',4,18128,18128,73728,1200),
 'private-ltx-eval-gpu0':Cell('tulshe-private-ltx-eval-gpu0',0,18129,18129,73728,1200),
 'ltx25':Cell('tulshe-conditioned-ltx25-gpu4',4,18119,18119,73728,1200),
 'story-ltx':Cell('tulshe-story-ltx-gpu4',4,18122,18122,73728,1200),
 'story-wan':Cell('tulshe-story-wan-gpu4',4,18121,18121,49152,1200),
}
CELLS={**BASE_CELLS,**OPTIONAL_CELLS}
# Immutable profile closure of the published rebuild-20261205 V1 template.
# New optional installers do not revise that historical release implicitly.
REBUILD_V1_CELLS=frozenset(BASE_CELLS)|frozenset({'speech-bengali','image-reference','image-pair','zimage',
    'video-native720','video-native1080','native-qwen-adapter','native-ace-adapter','native-flux-adapter'})
REBUILD_V2_CELLS=REBUILD_V1_CELLS|frozenset({'research64k-bf16'})


def require(value,message):
    if not value:raise RuntimeError(message)


def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),default=str).encode()
def fingerprint(row):
    value={key:row[key] for key in ('Id','Image','Config','HostConfig','Mounts')}
    # Docker can report the enabled OOM-killer default as false before first
    # start and null afterward (notably on cgroup v2). Keep existing false seals
    # stable without accepting true, a missing key, or any other field change.
    host=value['HostConfig']
    if isinstance(host,dict) and 'OomKillDisable' in host and host['OomKillDisable'] is None:
        value['HostConfig']={**host,'OomKillDisable':False}
    value['Mounts']=sorted(value['Mounts'],key=lambda item:(item['Destination'],packed(item)))
    return hashlib.sha256(packed(value)).hexdigest()


def private(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    temporary=path.with_name(path.name+'.'+secrets.token_hex(6))
    descriptor=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(packed(value)+b'\n');stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


@contextmanager
def exclusive():
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700);STATE.chmod(0o700)
    descriptor=os.open(STATE/'controller.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(descriptor,'a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


class Docker:
    def __init__(self):
        self.client=httpx.Client(transport=httpx.HTTPTransport(uds='/var/run/docker.sock'),
                                 base_url='http://docker',timeout=45,trust_env=False)
        version=self.client.get('/version');version.raise_for_status()
        api=version.json()['ApiVersion']
        require(re.fullmatch(r'[0-9]+\.[0-9]+',api),'Invalid local Docker API version.')
        self.prefix='/v'+api
    def call(self,method,path,*,body=None,params=None,missing=False,timeout=45):
        response=self.client.request(method,self.prefix+path,json=body,params=params,timeout=timeout)
        if missing and response.status_code==404:return None
        require(response.status_code<400,f'Docker {method} operation failed with status{response.status_code}.')
        return response.json() if response.content else None
    def inspect(self,ident):return self.call('GET','/containers/'+ident+'/json',missing=True)
    def network(self,name):return self.call('GET','/networks/'+name)
    def rename(self,ident,name):return self.call('POST','/containers/'+ident+'/rename',params={'name':name})
    def create(self,name,body):return self.call('POST','/containers/create',params={'name':name},body=body)['Id']
    def remove(self,ident):return self.call('DELETE','/containers/'+ident,params={'v':'false','force':'false'},missing=True)
    def running(self):return self.call('GET','/containers/json')
    def start(self,ident):return self.call('POST','/containers/'+ident+'/start')
    def stop(self,ident):return self.call('POST','/containers/'+ident+'/stop',params={'t':20},timeout=35)


def layout():
    value=json.loads(LAYOUT.read_text())
    require(value.get('id')==DEFAULT_PROFILE and value.get('allowed_devices')==[0,4] and
            value.get('maximum_a100_devices')==2 and value.get('maximum_running_cells_per_device')==1,
            'The reviewed two-A100 layout changed.')
    require(set(allowed_devices(DEFAULT_PROFILE))=={0,4},'The two-A100 software allowlist changed.')
    groups=value.get('groups',{})
    require(isinstance(groups,dict) and set(groups)=={'0','4'} and
            all(isinstance(names,list) and all(isinstance(name,str) for name in names) for names in groups.values()),
            'The cold profile groups changed.')
    names=[name for group in groups.values() for name in group]
    require(len(names)==len(set(names)) and set(BASE_CELLS)<=set(names)<=set(CELLS),
            'The cold profile registry does not match the layout.')
    for key in names:
        cell=CELLS[key];require_device(cell.device,DEFAULT_PROFILE)
        require(key in groups[str(cell.device)],'A cold profile is assigned to another GPU.')
    return value


def device_ids(row):
    requests=row.get('HostConfig',{}).get('DeviceRequests') or []
    if not requests:return []
    require(len(requests)==1 and requests[0].get('Count',0)==0 and
            len(requests[0].get('DeviceIDs') or [])==1,'One explicit physical GPU is required.')
    value=requests[0]['DeviceIDs'][0]
    require(isinstance(value,str) and value.isdigit(),'A numeric, explicit GPU assignment is required.')
    return [int(value)]


def attest_original(key,row,baseline):
    cell=CELLS[key];expected=baseline['native_cells'][cell.name]
    require(row and row['Name']=='/'+cell.name and row['Id']==expected['container_id'] and
            row['Image']==expected['runtime_image_digest'],'The preserved canonical identity/image changed.')
    require(not row['State']['Running'],'Drain and stop canonical GPU runtimes before reconfiguration.')
    host=row['HostConfig'];config=row['Config'];mounts={m['Destination']:m for m in row['Mounts']}
    require(host.get('ReadonlyRootfs') is True and not host.get('Privileged') and
            'ALL' in (host.get('CapDrop') or []) and not host.get('PortBindings'),
            'Canonical GPU isolation must remain intact.')
    models=[m for target,m in mounts.items() if target=='/models' or target.startswith('/models/')]
    require(config.get('User') not in ('','0','root') and models and
            not any(m['RW'] for m in models) and '/runtime' in mounts and '/shared' in mounts,
            'Private user, checkpoint, state and shared lock mounts are required.')
    require(Path(mounts['/runtime']['Source']).resolve().is_relative_to((ROOT/'.data').resolve()),
            'Canonical runtime state is outside project custody.')
    require(device_ids(row)[0] in {0,1,2,4},'The original cell has an unexpected device assignment.')


def creation_body(key,row):
    cell=CELLS[key];require_device(cell.device,DEFAULT_PROFILE)
    keys={'User','Env','Cmd','WorkingDir','Entrypoint','ExposedPorts','Labels','StopSignal','StopTimeout',
          'Healthcheck','Volumes','AttachStdin','AttachStdout','AttachStderr','OpenStdin','StdinOnce','Tty','Domainname'}
    body={k:deepcopy(v) for k,v in row['Config'].items() if k in keys}
    body.update(Image=row['Image'],Hostname=cell.name[:63])
    labels=body.setdefault('Labels',{}) or {};body['Labels']={**labels,LABEL:DEFAULT_PROFILE,
        'com.tulshe.two-a100-original':row['Id'],'com.tulshe.two-a100-profile':key}
    environment=dict(item.split('=',1) for item in body.get('Env',[]) if '=' in item)
    environment.update(NVIDIA_VISIBLE_DEVICES=str(cell.device),CUDA_VISIBLE_DEVICES='0')
    body['Env']=[k+'='+v for k,v in environment.items()]
    host=deepcopy(row['HostConfig']);host['RestartPolicy']={'Name':'no','MaximumRetryCount':0}
    host['AutoRemove']=False
    host['DeviceRequests']=[{'Driver':'nvidia','Count':0,'DeviceIDs':[str(cell.device)],
                             'Capabilities':[['gpu']],'Options':{}}]
    shared=str(STATE/'devices'/str(cell.device));replaced=0
    for mount in host.get('Mounts') or []:
        if mount['Target']=='/shared':
            require(mount['Type']=='bind','The GPU lock directory must be a bind mount.')
            mount['Source']=shared;replaced+=1
    binds=[]
    for value in host.get('Binds') or []:
        parts=value.split(':')
        if len(parts)>=2 and parts[1]=='/shared':parts[0]=shared;replaced+=1
        binds.append(':'.join(parts))
    if host.get('Binds') is not None:host['Binds']=binds
    require(replaced==1,'Exactly one shared GPU lock mount must be remapped.')
    body['HostConfig']=host
    network=host['NetworkMode']
    require(network.startswith('tulshe-') and network in row['NetworkSettings']['Networks'],
            'An existing private project network is required.')
    body['NetworkingConfig']={'EndpointsConfig':{network:{'Aliases':[cell.name]}}}
    return body


def attest_clone(key,row,record):
    cell=CELLS[key]
    require(row and row['Id']==record['id'] and row['Image']==record['image'],
            'The configured GPU cell identity/image changed.')
    labels=row['Config'].get('Labels') or {};host=row['HostConfig']
    require(labels.get(LABEL)==DEFAULT_PROFILE and labels.get('com.tulshe.two-a100-profile')==key and
            labels.get('com.tulshe.two-a100-original')==record['original_id'],
            'The configured GPU cell ownership changed.')
    require(device_ids(row)==[cell.device] and row['Config'].get('User') not in ('','0','root') and
            host.get('ReadonlyRootfs') is True and not host.get('Privileged') and
            'ALL' in (host.get('CapDrop') or []) and not host.get('PortBindings') and
            host.get('RestartPolicy',{}).get('Name')=='no','The two-A100 isolation/boot policy changed.')
    shared=[m for m in row['Mounts'] if m['Destination']=='/shared']
    require(len(shared)==1 and shared[0]['Source']==str(STATE/'devices'/str(cell.device)) and shared[0]['RW'],
            'The physical GPU lock/fence mount changed.')
    if record.get('fingerprint'):require(fingerprint(row)==record['fingerprint'],'The configured cell changed after review.')


def plan(docker):
    value=layout();baseline=json.loads(BASELINE.read_text());rows={}
    for key,cell in BASE_CELLS.items():
        row=docker.inspect(cell.name);attest_original(key,row,baseline)
        network=docker.network(row['HostConfig']['NetworkMode'])
        require(network.get('Internal') is True,'A GPU cell network permits external egress.')
        rows[key]=row
    summary={'profile':value,'generation_calls':0,'source':'Nov20 preserved canonical runtime identities',
             'cells':{key:{'canonical_name':cell.name,'original_id':rows[key]['Id'],
                         'image':rows[key]['Image'],'previous_devices':device_ids(rows[key]),
                         'assigned_device':cell.device,'initial_state':'stopped',
                         'shared_directory':str(STATE/'devices'/str(cell.device))}
                      for key,cell in BASE_CELLS.items()}}
    return rows,summary


def applied(docker):
    path=STATE/'applied.json'
    require(path.is_file() and not path.is_symlink(),'Apply the two-A100 stopped-cell layout first.')
    result=json.loads(path.read_text());require(result.get('profile')==DEFAULT_PROFILE,'Unexpected applied deployment.')
    require(isinstance(result.get('cells'),dict) and set(BASE_CELLS)<=set(result['cells'])<=set(CELLS),
            'The configured cold profile registry is incomplete or contains an unknown optional profile.')
    for key,record in result['cells'].items():
        row=docker.inspect(CELLS[key].name);attest_clone(key,row,record)
        require(row['Id']==record['id'],'Canonical name does not resolve to its configured cell.')
    return result


def apply(docker):
    if (STATE/'applied.json').exists():return {'already_applied':True,**status(docker)}
    rows,summary=plan(docker)
    run=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    directory=STATE/'history'/run;private(directory/'originals.json',rows);private(directory/'plan.json',summary)
    for device in (0,4):
        folder=STATE/'devices'/str(device);folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        for suffix in ('gpu0.lock','gpu1.lock','gpu2.lock','gpu4.lock'):
            descriptor=os.open(folder/suffix,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600);os.close(descriptor)
    records={};renamed=[];pending=None
    try:
        for key,row in rows.items():
            body=creation_body(key,row);temporary='tulshe-two-a100-'+key+'-'+run
            pending={'key':key,'name':temporary}
            private(directory/'progress.json',{'cells':records,'renamed':renamed,'create_intent':pending})
            ident=docker.create(temporary,body)
            record={'id':ident,'image':row['Image'],'original_id':row['Id'],
                    'original_name':CELLS[key].name,'backup_name':CELLS[key].name+'-two-a100-backup-'+run,
                    'assigned_device':CELLS[key].device}
            records[key]=record;private(directory/'progress.json',{'cells':records,'renamed':renamed})
            pending=None
            clone=docker.inspect(ident);attest_clone(key,clone,record)
            require(not clone['State']['Running'],'Configuration unexpectedly started a GPU cell.')
        for key,record in records.items():
            current=docker.inspect(record['original_id'])
            require(current and not current['State']['Running'] and fingerprint(current)==fingerprint(rows[key]),
                    'An original cell changed during configuration.')
            docker.rename(record['original_id'],record['backup_name']);renamed.append(key)
            private(directory/'progress.json',{'cells':records,'renamed':renamed})
            docker.rename(record['id'],CELLS[key].name)
            records[key]['fingerprint']=fingerprint(docker.inspect(record['id']))
        result={'schema_version':'1.0.0','profile':DEFAULT_PROFILE,'allowed_devices':[0,4],
                'runtime_mode':'exclusive-cold-profiles','configured_at':datetime.now(timezone.utc).isoformat(),
                'generation_calls':0,'model_starts':0,'originals_retained_stopped':True,'cells':records,
                'layout_sha256':hashlib.sha256(LAYOUT.read_bytes()).hexdigest()}
        private(STATE/'applied.json',result)
        return status(docker)
    except BaseException:
        # Configuration never starts a model. Restore names only after proving
        # each replacement is still our exact stopped container.
        if pending and pending['key'] not in records:
            key=pending['key'];clone=docker.inspect(pending['name'])
            if clone:
                records[key]={'id':clone['Id'],'image':rows[key]['Image'],'original_id':rows[key]['Id'],
                              'backup_name':CELLS[key].name+'-two-a100-backup-'+run}
        for key,record in reversed(list(records.items())):
            clone=docker.inspect(record['id'])
            if clone:
                attest_clone(key,clone,{k:v for k,v in record.items() if k!='fingerprint'})
                require(not clone['State']['Running'],'Retain unexpectedly running replacement for investigation.')
                try:docker.remove(record['id'])
                except Exception:
                    require(docker.inspect(record['id']) is None,'Retain a replacement whose removal is unconfirmed.')
            original=docker.inspect(record['original_id'])
            require(original and not original['State']['Running'] and
                    fingerprint(original)==fingerprint(rows[key]),'An original changed during rollback; retain it.')
            if original['Name']=='/'+record['backup_name']:
                try:docker.rename(record['original_id'],CELLS[key].name)
                except Exception:
                    require(docker.inspect(record['original_id'])['Name']=='/'+CELLS[key].name,
                            'An original name restoration is unconfirmed.')
            else:require(original['Name']=='/'+CELLS[key].name,'An original was renamed by another actor.')
        private(directory/'rolled-back.json',{'restored_stopped_originals':True,'generation_calls':0})
        raise


def status(docker):
    deployment=applied(docker);cells={};running={0:[],4:[]}
    for key,record in deployment['cells'].items():
        row=docker.inspect(record['id']);active=row['State']['Running']
        cells[key]={'canonical_name':CELLS[key].name,'container_id':row['Id'],'image':row['Image'],
                    'device':CELLS[key].device,'running':active}
        if active:running[CELLS[key].device].append(key)
    require(all(len(names)<=1 for names in running.values()),'More than one cold profile owns a physical device.')
    return {'profile':DEFAULT_PROFILE,'allowed_devices':[0,4],'maximum_a100_devices':2,
            'runtime_mode':'exclusive-cold-profiles','cells':cells,'running_profiles':running,
            'generation_calls':0,'live_model_qualification':False}


def idle(device,training_action_id=None,active_job_id=None,cleanup_only=False):
    from services.api.db import transaction
    from services.workers.gpu_policy import physical_device
    with transaction() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(7092123)')
        rows=conn.execute("SELECT id,payload FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchall()
        production_scope=False
        if device in{0,4} and active_job_id is not None:
            own=next((row for row in rows if row['id']==active_job_id),None)
            if own and own['payload'].get('internal_purpose')=='model_lab_production'and physical_device(own['payload'],DEFAULT_PROFILE)==device:
                from services.api import model_lab_production_jobs as production
                check=production.validate_cleanup_scope if cleanup_only else production.validate_switch_scope
                require(check(conn,active_job_id,training_action_id)is True,'The production child switch scope cannot be verified.')
                production_scope=True
        require(not cleanup_only or production_scope,'Cleanup custody requires the exact authenticated production child.')
        require(not any(physical_device(row['payload'],DEFAULT_PROFILE)==device and
                not(row['id']==active_job_id and(row['payload'].get('route')=='native-private-adapter'or production_scope)) for row in rows),
                'Drain all admitted jobs for this physical GPU before switching cold profiles.')
        require(not conn.execute("SELECT 1 FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running') LIMIT 1").fetchone(),
                'Drain GPU training before switching profiles.')
        if conn.execute("SELECT to_regclass('native_training_actions') AS name").fetchone()['name']:
            active=conn.execute("SELECT action_id,execution_state FROM native_training_actions WHERE device=%s AND execution_state IN ('preparing','running','uncertain')",(device,)).fetchall()
            require(all(row['action_id']==training_action_id and row['execution_state']in{'preparing','running'} for row in active),
                    'Drain or reconcile native training custody before switching profiles.')
        lab=conn.execute("SELECT to_regclass('model_lab_native_actions') AS name").fetchone()
        if lab and lab['name']:
            active=conn.execute("SELECT action_id,execution_state FROM model_lab_native_actions WHERE device=%s AND execution_state IN ('preparing','running','restoring','uncertain')",(device,)).fetchall()
            allowed={'preparing','running','restoring'}|({'uncertain'}if cleanup_only and production_scope else set())
            require(all(row['action_id']==training_action_id and row['execution_state']in allowed for row in active),
                    'Drain or reconcile model-lab custody before switching profiles.')


@contextmanager
def admission_maintenance(device,training_action_id=None,active_job_id=None,cleanup_only=False):
    """Fence admission under the same DB lock used by atomic credit holds."""
    from services.api import capacity
    from services.api.db import transaction
    path=capacity.maintenance_path(device)
    require(path==STATE/'maintenance'/(str(device)+'.json'),'Deployment and API data roots differ.')
    marker={'owner':secrets.token_hex(16),'device':device,'profile':DEFAULT_PROFILE}
    with transaction() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(7092123)')
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        descriptor=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(packed(marker));stream.flush();os.fsync(stream.fileno())
    try:
        if cleanup_only:idle(device,training_action_id=training_action_id,active_job_id=active_job_id,cleanup_only=True)
        elif training_action_id is None and active_job_id is None:idle(device)
        else:idle(device,training_action_id=training_action_id,active_job_id=active_job_id)
        yield
    finally:
        require(not path.is_symlink() and path.read_bytes()==packed(marker),
                'A different maintenance owner replaced this marker; retain it.')
        path.unlink()


def drained(device):
    output=subprocess.check_output(['nvidia-smi','-i',str(device),'--query-compute-apps=pid',
                                    '--format=csv,noheader,nounits'],text=True,timeout=10)
    require(not output.strip(),'The physical GPU still has a compute context; no replacement was started.')


def hardware(device):
    require_device(device,DEFAULT_PROFILE)
    output=subprocess.check_output(['nvidia-smi','-i',str(device),'--query-gpu=name,memory.free',
                                    '--format=csv,noheader,nounits'],text=True,timeout=10).strip()
    name,free=output.rsplit(',',1);require('A100' in name,'The configured device is not an A100.')
    return int(free)


def foreign_allocations(docker,device,owned):
    blocked=[]
    for info in docker.running():
        if info['Id'] in owned:continue
        row=docker.inspect(info['Id']);requests=row.get('HostConfig',{}).get('DeviceRequests') or []
        host=row.get('HostConfig',{});environment=dict(item.split('=',1) for item in row.get('Config',{}).get('Env',[]) if '=' in item)
        visible=environment.get('NVIDIA_VISIBLE_DEVICES','')
        legacy=host.get('Runtime')=='nvidia' and visible not in {'','none','void'}
        direct=any(str(item.get('PathOnHost','')).startswith('/dev/nvidia') for item in host.get('Devices') or [])
        if legacy or direct:
            blocked.append(row['Name'].lstrip('/'));continue
        for request in requests:
            ids=request.get('DeviceIDs') or []
            unknown=any(not isinstance(ident,str) or not ident.isdigit() for ident in ids)
            if request.get('Count')==-1 or str(device) in ids or request.get('Count',0)>0 or unknown:
                blocked.append(row['Name'].lstrip('/'));break
    return sorted(blocked)


def private_token(row):
    environment=dict(value.split('=',1) for value in row['Config']['Env'] if '=' in value)
    destination=next((environment[k] for k in ('TULSHE_NATIVE_TOKEN_FILE','TULSHE_CELL_TOKEN_FILE','TULSHE_IMAGE_TOKEN_FILE',
        'TULSHE_MEDIA_TOKEN_FILE','TULSHE_CONDITIONED_TOKEN_FILE','TULSHE_ENGINE_TOKEN_FILE','TULSHE_STORY_TOKEN_FILE') if environment.get(k)),None)
    matches=[m for m in row['Mounts'] if m['Destination']==destination]
    require(len(matches)==1 and not matches[0]['RW'],'An exact private mounted service key is required.')
    path=Path(matches[0]['Source'])
    require(path.is_file() and not path.is_symlink() and not path.stat().st_mode&0o077 and
            path.stat().st_size<=4096,'The private service key custody changed.')
    value=path.read_text().strip();require(32<=len(value)<=4096,'Invalid private service key.')
    return value


def ready(docker,key,record):
    cell=CELLS[key];started=time.monotonic()
    while time.monotonic()-started<cell.startup_seconds:
        row=docker.inspect(record['id']);attest_clone(key,row,record)
        require(row['State']['Running'],'The selected cold profile exited before readiness.')
        network=row['HostConfig']['NetworkMode'];address=row['NetworkSettings']['Networks'][network]['IPAddress']
        try:
            with httpx.Client(timeout=3,trust_env=False,follow_redirects=False,
                headers={'Authorization':'Bearer '+private_token(row)}) as client:
                response=client.get(f'http://{address}:{cell.upstream}'+('/health' if cell.text else '/healthz'))
                if cell.text:
                    models=client.get(f'http://{address}:{cell.upstream}/v1/models')
                    if response.status_code==200 and models.status_code==200 and models.json().get('data'):return row
                elif response.status_code==200 and response.json().get('ready') is True:
                    require(response.json().get('runtime_image_digest')==record['image'],'Native runtime image health differs.')
                    return row
        except (httpx.HTTPError,ValueError):pass
        time.sleep(.5)
    raise TimeoutError('The selected cold profile did not become ready within its startup bound.')


def proxy_record_paths():
    roots=[ROOT/'.data/resident-hardening',ROOT/'.data/image-hardened',ROOT/'.data/conditioned-runtime',
           ROOT/'.data/conditioned-native',ROOT/'.data/music120-runtime',ROOT/'.data/video720-runtime',STATE/'proxies']
    return [path for root in roots if root.is_dir() for path in root.rglob('proxy.json')]


def legacy_proxy_records(port):
    directory={18109:'conditioned-audio',18110:'conditioned-wan',18108:'conditioned-runtime'}.get(port)
    if not directory:return []
    path=ROOT/'.data'/directory/'proxy.pid'
    if path.is_symlink() or not path.is_file() or path.stat().st_size>32:return []
    try:
        pid=int(path.read_text().strip());args=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        fields=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        if fields[0]=='Z' or str(ROOT/'infra/gpu/conditioned_proxy.py').encode() not in args:return []
        if args[args.index(b'--port')+1]!=str(port).encode() or os.getpgid(pid)!=pid:return []
        return [{'pid':pid,'start_ticks':fields[19]}]
    except (OSError,ValueError,IndexError):return []


def terminate_proxy(pid,ticks):
    require(hasattr(os,'pidfd_open') and hasattr(signal,'pidfd_send_signal'),
            'Identity-safe proxy replacement requires Linux pidfd support.')
    descriptor=os.pidfd_open(pid)
    try:
        fields=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        require(fields[19]==str(ticks),'The proxy process identity changed.')
        signal.pidfd_send_signal(descriptor,signal.SIGTERM)
    finally:os.close(descriptor)
    until=time.monotonic()+5
    while time.monotonic()<until:
        try:
            if Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()[0]=='Z':return
        except FileNotFoundError:return
        time.sleep(.05)
    raise RuntimeError('Owned loopback proxy did not stop.')


def stop_proxy(port):
    for path in proxy_record_paths():
        if path.is_symlink() or path.stat().st_size>4096:continue
        try:
            value=json.loads(path.read_text());pid=value['pid']
            fields=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
            args=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
            if fields[0]=='Z' or fields[19]!=str(value['start_ticks']) or os.getpgid(pid)!=pid:continue
            known=(b'ml.cell_proxy' in args or b'infra.gpu.resident_hardening' in args and b'proxy' in args)
            if not known or b'--port' not in args or args[args.index(b'--port')+1]!=str(port).encode():continue
            terminate_proxy(pid,value['start_ticks'])
        except (OSError,ValueError,KeyError,IndexError):continue
    for value in legacy_proxy_records(port):terminate_proxy(value['pid'],value['start_ticks'])
    with socket.socket() as probe:
        require(probe.connect_ex(('127.0.0.1',port))!=0,'The private port has an unowned listener; retain it.')


def wait_proxy_ready(process,key,row):
    """Do not publish cold readiness before the owned loopback route can serve it."""
    cell=CELLS[key];deadline=time.monotonic()+15
    with httpx.Client(timeout=1,trust_env=False,follow_redirects=False,
            headers={'Authorization':'Bearer '+private_token(row)}) as client:
        while time.monotonic()<deadline:
            require(process.poll() is None,'The owned loopback proxy exited before readiness.')
            remaining=deadline-time.monotonic()
            if remaining<=0:break
            try:
                response=client.get(f'http://127.0.0.1:{cell.port}'+('/health' if cell.text else '/healthz'),
                                    timeout=min(1,remaining))
                if response.status_code==200:
                    if cell.text:
                        remaining=deadline-time.monotonic()
                        if remaining<=0:break
                        models=client.get(f'http://127.0.0.1:{cell.port}/v1/models',timeout=min(1,remaining))
                        value=models.json() if models.status_code==200 else None
                        healthy=isinstance(value,dict) and isinstance(value.get('data'),list) and bool(value['data'])
                    else:
                        value=response.json();healthy=isinstance(value,dict) and value.get('ready') is True
                        if healthy:require(value.get('runtime_image_digest')==row['Image'],
                                           'Loopback proxy native runtime image health differs.')
                    if healthy:
                        require(process.poll() is None,'The owned loopback proxy exited before readiness.')
                        if time.monotonic()>=deadline:break
                        return
            except (httpx.HTTPError,ValueError):pass
            remaining=deadline-time.monotonic()
            if remaining>0:time.sleep(min(.1,remaining))
    raise TimeoutError('The owned loopback proxy did not become ready within 15 seconds.')


def start_proxy(docker,key,row):
    cell=CELLS[key];stop_proxy(cell.port)
    network=docker.network(row['HostConfig']['NetworkMode'])
    require(network['Internal'] is True,'A private network is required for the GPU proxy.')
    address=row['NetworkSettings']['Networks'][row['HostConfig']['NetworkMode']]['IPAddress']
    directory=STATE/'proxies'/key;directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (directory/'proxy.log').open('ab') as log:
        process=subprocess.Popen([sys.executable,'-m','infra.gpu.resident_hardening','proxy','--address',address,
            '--port',str(cell.port),'--upstream-port',str(cell.upstream),'--subnet',network['IPAM']['Config'][0]['Subnet'],
            '--idle-seconds','120','--total-seconds','1200'],cwd=ROOT,stdin=subprocess.DEVNULL,
            stdout=log,stderr=log,start_new_session=True)
    private(directory/'proxy.json',{'pid':process.pid,'start_ticks':Path(f'/proc/{process.pid}/stat').read_text().rsplit(')',1)[1].split()[19],
            'address':address,'port':cell.port})
    try:
        wait_proxy_ready(process,key,row)
    except BaseException:
        # Reuse the recorded PID/start-time/command checks; never signal a
        # changed identity or remove a listener that belongs to somebody else.
        stop_proxy(cell.port)
        process.wait(timeout=5)
        raise


def assert_fault_controls_clear(base):
    """An unreadable, replaced or unbounded fault directory cannot grant a start."""
    try:
        descriptor=os.open(base,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    except OSError:
        require(False,'The GPU fault-control directory cannot be verified.')
    try:
        with os.scandir(descriptor) as entries:
            for index,entry in enumerate(entries):
                require(index<256,'The GPU fault-control inventory exceeds its bound.')
                require(not entry.name.endswith('.poison'),'A GPU fault fence requires investigation; it is never cleared automatically.')
    except OSError:
        require(False,'The GPU fault-control directory cannot be read.')
    finally:
        os.close(descriptor)


def fence_controller(device,value):
    """Add a durable fault without replacing any existing operator evidence."""
    parent=STATE/'devices'/str(device);parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    directory=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    def bound():
        opened=os.fstat(directory);linked=parent.lstat()
        require(stat.S_ISDIR(linked.st_mode) and
                (opened.st_dev,opened.st_ino,opened.st_uid,opened.st_mode)==
                (linked.st_dev,linked.st_ino,linked.st_uid,linked.st_mode),
                'The GPU fault directory changed during fencing.')
    try:
        bound()
        try:descriptor=os.open('controller.poison',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        except FileExistsError:
            bound();return
        with os.fdopen(descriptor,'wb')as stream:
            opened=os.fstat(stream.fileno())
            stream.write(packed(value)+b'\n');stream.flush();os.fsync(stream.fileno())
            linked=os.stat('controller.poison',dir_fd=directory,follow_symlinks=False)
            require(stat.S_ISREG(linked.st_mode) and
                    (opened.st_dev,opened.st_ino,opened.st_uid,opened.st_mode,opened.st_nlink)==
                    (linked.st_dev,linked.st_ino,linked.st_uid,linked.st_mode,linked.st_nlink),
                    'The GPU fault marker changed during fencing.')
        os.fsync(directory);bound()
    finally:os.close(directory)


def assert_activation_faults_clear(device):
    for base in (STATE/'devices'/str(device),ROOT/'.data/media-gpu4',ROOT/'.data/gpu1-shared',ROOT/'.data/resident-hardening/devices'):
        assert_fault_controls_clear(base)


def activate(docker,key,training_action_id=None,active_job_id=None):
    status(docker)
    deployment=applied(docker)
    require(key in deployment['cells'],'The requested cold profile is not installed; install its reviewed stopped cell first.')
    cell=CELLS[key];require_device(cell.device,DEFAULT_PROFILE)
    owned={record['id'] for record in deployment['cells'].values()}
    blocked=foreign_allocations(docker,cell.device,owned)
    require(not blocked,'Foreign GPU allocation blocks activation: '+', '.join(blocked))
    assert_activation_faults_clear(cell.device)
    maintenance=(admission_maintenance(cell.device)if training_action_id is None and active_job_id is None else
                 admission_maintenance(cell.device,training_action_id=training_action_id,active_job_id=active_job_id))
    with maintenance:return activate_owned(docker,key,deployment)


def activate_owned(docker,key,deployment):
    require(key in deployment['cells'],'The requested cold profile is not installed; no peer was stopped.')
    cell=CELLS[key]
    assert_activation_faults_clear(cell.device)
    try:
        for peer,record in deployment['cells'].items():
            if CELLS[peer].device!=cell.device:continue
            row=docker.inspect(record['id'])
            if peer==key and row['State']['Running']:
                row=ready(docker,key,record)
                assert_activation_faults_clear(cell.device)
                start_proxy(docker,key,row);return status(docker)
            if row['State']['Running']:docker.stop(row['Id'])
        drained(cell.device)
    except BaseException:
        fence_controller(cell.device,
                {'reason':'unconfirmed_peer_eviction_or_drain','device':cell.device})
        raise
    # A peer may fence an unknown CUDA drain during its shutdown.
    assert_activation_faults_clear(cell.device)
    require(hardware(cell.device)>=cell.free_mib,'Insufficient device memory after owned cold-profile eviction.')
    record=deployment['cells'][key]
    try:
        docker.start(record['id'])
        row=ready(docker,key,record)
        assert_activation_faults_clear(cell.device)
        start_proxy(docker,key,row)
        private(STATE/'last-activation.json',{'profile':key,'device':cell.device,'image':record['image'],
            'ready_at':datetime.now(timezone.utc).isoformat(),'generation_calls':0,'qualified':False})
        return status(docker)
    except BaseException:
        row=docker.inspect(record['id']);attest_clone(key,row,record)
        if row['State']['Running']:docker.stop(row['Id'])
        try:drained(cell.device)
        except BaseException:
            fence_controller(cell.device,
                    {'reason':'unconfirmed_cuda_drain','cell_id':record['id'],'device':cell.device})
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','apply','status','activate'])
    parser.add_argument('profile',nargs='?',choices=sorted(CELLS));args=parser.parse_args()
    if args.action=='activate' and args.profile is None:parser.error('Choose one explicit cold profile.')
    runtime=ROOT/'.data/runtime-env.json'
    if runtime.is_file():os.environ.update(json.loads(runtime.read_text()))
    os.environ['TULSHE_GPU_PROFILE']=DEFAULT_PROFILE
    with exclusive():
        docker=Docker()
        if args.action=='plan':
            result=({'already_applied':True,**status(docker)} if (STATE/'applied.json').exists() else plan(docker)[1])
        elif args.action=='apply':result=apply(docker)
        elif args.action=='activate':result=activate(docker,args.profile)
        else:result=status(docker)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
