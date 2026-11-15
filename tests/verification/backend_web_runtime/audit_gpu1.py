"""Read-only live audit of the two frozen conditioned GPU1 cells; no inference."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import httpx

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from services.workers.media.native.conditioned_registry import configuration

DEVICE_HELPER='231aeff4e8be28807e4c6270d59984ec1586906d8c01cb3de6ad397e39916e60'
CELLS={
    'kandinsky6-master-audio':('tulshe-conditioned-audio-gpu1',600,'sha256:278ce27f2dee532b97a75960eca0b2ea8c71bef4808c740cc8c7484f308bcf34','tulshe-conditioned-audio-gpu1-pre-envelope-c17dad59287a','sha256:9251f41d02ac6ad92f10a449bab0ee4216d157da72bbd1e98ed436c70e52670a'),
    'wan22-performer':('tulshe-conditioned-wan-gpu1',3000,'sha256:54c5402942a7759d24968c7ea6a71da4365621ea4f9fe403ff9db4665f7be17c','tulshe-conditioned-wan-gpu1-pre-envelope-97b3e385b714','sha256:6802f225d5e448858778334457c29440a0a47f3e0c548e6918d787d99258d5a0'),
}

def command(*args):return subprocess.check_output(args,text=True).strip()
def inspect(name):return json.loads(command('docker','inspect',name))[0]

def main():
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    expected_uuid=command('nvidia-smi','-i','1','--query-gpu=uuid','--format=csv,noheader')
    display_uuid=command('nvidia-smi','-i','3','--query-gpu=uuid','--format=csv,noheader')
    result={'at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'scope':'Read-only Docker/physical device/authenticated health checks during one already-running native job. No model calls, control updates, restarts or CUDA import.','cells':{},'production_qualified':False}
    for target,(name,budget,image,rollback,old_image) in CELLS.items():
        row=inspect(name);host=row['HostConfig'];mounts={m['Destination']:m for m in row['Mounts']};cfg,secret=configuration(target)
        with httpx.Client(timeout=5,trust_env=False,follow_redirects=False) as client:
            denied=client.get(cfg['base_url']+'/healthz').status_code
            response=client.get(cfg['base_url']+'/healthz',headers={'Authorization':'Bearer '+secret});response.raise_for_status();health=response.json()
        networks=[json.loads(command('docker','network','inspect',network))[0] for network in row['NetworkSettings']['Networks']]
        previous=inspect(rollback)
        actual_uuid=command('docker','exec',name,'nvidia-smi','--query-gpu=uuid','--format=csv,noheader')
        helper=command('docker','exec',name,'/usr/bin/python3','-c',"import hashlib;print(hashlib.sha256(open('/app/services/workers/gpu_device.py','rb').read()).hexdigest())")
        checks={
            'running':row['State']['Running'] is True,'exact_image':row['Image']==image,
            'nonroot':row['Config']['User'].split(':')[0] not in {'','0','root'},
            'readonly_root':host['ReadonlyRootfs'] is True,'not_privileged':host['Privileged'] is False,
            'capabilities_dropped':host['CapDrop']==['ALL'],'no_added_capabilities':not host['CapAdd'],
            'no_new_privileges':'no-new-privileges' in host['SecurityOpt'],
            'bounded_memory':0<host['Memory']<=128*1024**3,'bounded_cpus':0<host['NanoCpus']<=8*10**9,
            'bounded_pids':0<host['PidsLimit']<=1024,'no_published_ports':not host['PortBindings'],
            'private_networks':bool(networks) and all(n['Internal'] for n in networks),
            'one_physical_gpu1':actual_uuid==expected_uuid,'display_gpu_excluded':actual_uuid!=display_uuid,
            'one_requested_device':len(host['DeviceRequests'])==1 and host['DeviceRequests'][0]['DeviceIDs']==['1'],
            'only_scoped_mount_destinations':set(mounts)=={'/run/service.token','/run/profile.json','/run/decode-runtime.json','/models','/runtime','/shared','/broker'},
            'credential_profile_model_broker_readonly':all(not mounts[p]['RW'] for p in ['/run/service.token','/run/profile.json','/run/decode-runtime.json','/models','/broker']),
            'only_state_and_mutex_writable':{p for p,m in mounts.items() if m['RW']}=={'/runtime','/shared'},
            'same_physical_mutex':Path(mounts['/shared']['Source']).resolve()==ROOT/'.data/gpu1-shared',
            'no_broad_project_or_host_mount':all(Path(m['Source']).resolve() not in {Path('/'),Path('/raid'),ROOT.parent,ROOT,Path('/home'),Path('/var/run'),Path('/var/run/docker.sock')} for m in mounts.values()),
            'device_helper_exact':helper==DEVICE_HELPER,'health_auth_required':denied==401,
            'ready':health.get('ready') is True,'health_target_exact':health.get('target')==target,
            'strict_execution_budget':type(health.get('max_execution_seconds'))is int and health['max_execution_seconds']==budget,
            'health_image_exact':health.get('runtime_image_digest')==image,
            'accepted_adapter_pin':health.get('adapter_digest')==cfg['adapter_digest'],
            'accepted_checkpoint_pin':health.get('checkpoint_digest')==cfg['checkpoint_digest'],
            'accepted_pool':health.get('resource_pool_id')=='gpu-image',
            'no_production_qualification':health.get('qualified') is False,
            'exact_rollback_stopped':previous['Image']==old_image and previous['State']['Running'] is False,
        }
        result['cells'][target]={'container_id':row['Id'],'runtime_image_digest':image,'rollback_container_id':previous['Id'],'checks':checks,'passed':sum(checks.values()),'failed':[key for key,value in checks.items() if not value]}
    result['status']='passed' if all(not row['failed'] for row in result['cells'].values()) else 'failed'
    result['total_checks']=sum(len(row['checks']) for row in result['cells'].values())
    result['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    out=ROOT/'artifacts/verification/backend-web-runtime/gpu1-live.json';out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'status':result['status'],'checks':result['total_checks'],'failures':{k:v['failed'] for k,v in result['cells'].items()}}))
    return 0 if result['status']=='passed' else 1

if __name__=='__main__':raise SystemExit(main())
