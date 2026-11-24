"""Source-only fixed120s ACE cell; build is CPU-only,start needs a drainedGPU4."""
from __future__ import annotations
import argparse,fcntl,hashlib,json,os,secrets,shutil,signal,socket,subprocess,sys,time
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import httpx

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from services.workers.media.native.music120 import MODEL,REVISION,CHECKPOINT,RELEASE,SOURCE_FILES,EXECUTION_SECONDS,source_digest
from services.workers.gpu_device import fenced

STATE=ROOT/'.data/music120-runtime'
NAME='tulshe-music-120-gpu4';OLD='tulshe-music-gpu4';PORT=18111
NETWORK='tulshe-music-120-private';LABEL='com.tulshe.music120-cell'
BASE='sha256:940559207c273584914403c08a3cd90d4d00ce8211db85c6c0baa3acff21841b'
DEVICE_LOCK=ROOT/'.data/media-gpu4/gpu4.lock'

def packed(v):return json.dumps(v,sort_keys=True,separators=(',',':')).encode()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def private(path,value):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);tmp=path.with_name(path.name+'.tmp')
    with tmp.open('w')as out:json.dump(value,out,indent=2);out.write('\n')
    tmp.chmod(0o600);os.replace(tmp,path)
def command(args,*,timeout=30):guard_docker(args);return subprocess.run(args,capture_output=True,text=True,check=True,timeout=timeout)
def inspect(name):
    if name not in{NAME,OLD}:raise ValueError('Only owned canonical cell names are accepted')
    r=subprocess.run(['docker','inspect',name],capture_output=True,text=True,timeout=10)
    return json.loads(r.stdout)[0]if r.returncode==0 else None
def fingerprint(row):return hashlib.sha256(packed({k:sorted(row[k],key=lambda m:m['Destination'])if k=='Mounts'else row[k]for k in['Id','Image','Config','HostConfig','Mounts']})).hexdigest()
def source_files():
    result={}
    for name in SOURCE_FILES:
        path=ROOT/name
        if not path.is_file()or path.is_symlink():raise ValueError('Exact regular source files are required')
        result[name]=sha(path)
    return result
def model_path():
    old=inspect(OLD)
    if not old or old['Image']!=BASE:raise ValueError('The unchanged60s canonical base cell is required')
    mounts={m['Destination']:m for m in old['Mounts']};model=Path(mounts['/models']['Source'])
    if mounts['/models']['RW']or model.name!=REVISION or not model.resolve().is_relative_to(Path('/raid/arup/.cache/tulshe-models')):raise ValueError('Exact immutable ACE checkpoint mount required')
    return model,old

def build():
    from services.workers.media.native.pins import verify_snapshot
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700);STATE.chmod(0o700)
    model,old=model_path();verify_snapshot(model,MODEL,REVISION,CHECKPOINT)
    files=source_files();context=STATE/'source'
    if context.exists():shutil.rmtree(context)
    for name in files:
        dest=context/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
    (context/'Dockerfile').write_text('FROM '+BASE+'\nCOPY services /opt/tulshe/services\n')
    tag='tulshe/music120-private:'+hashlib.sha256(packed({'base':BASE,'source':files})).hexdigest()[:16]
    result=command(['docker','build','--network','none','--label',LABEL+'=true','-t',tag,str(context)],timeout=180)
    (STATE/'build.log').write_text(result.stdout+result.stderr)
    image=command(['docker','image','inspect',tag,'--format','{{.Id}}']).stdout.strip()
    code="import json,sys;from pathlib import Path;from services.workers.media.native.music120 import settings,source_digest,capabilities;import services.workers.media.native.music120_server;assert not Path('/dev/nvidia0').exists();assert 'torch' not in sys.modules;assert settings('Original test')['duration_seconds']==120;assert capabilities('team',180)==[];print(json.dumps({'cpu_import_ready':True,'adapter_digest':source_digest(),'gpu_calls':0}))"
    probe=command(['docker','run','--rm','--runtime','runc','--network','none','--ipc','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user',old['Config']['User'],'--pids-limit','128','--cpus','2','--memory','2g','--tmpfs','/tmp:rw,nosuid,nodev,size=64m','-e','NVIDIA_VISIBLE_DEVICES=void','-e','TULSHE_MUSIC_120_ENABLED=0','--entrypoint','/usr/bin/python3',image,'-c',code],timeout=60)
    actual=json.loads(probe.stdout)
    if actual['adapter_digest']!=source_digest():raise ValueError('The image/source adapter digest differs')
    receipt={'schema_version':'1.0.0','image_digest':image,'base_image_digest':BASE,'source_sha256':files,'adapter_digest':source_digest(),'full_checkpoint_gate_passed':True,'cpu_import':actual,'old60_container_id':old['Id'],'old60_configuration_sha256':fingerprint(old),'controller_sha256':sha(Path(__file__)),'source_only':True,'model_generation_calls':0,'public_enabled':False}
    private(STATE/'build.json',receipt);return receipt

def idle():
    from services.api.db import transaction
    with transaction()as c:
        count=c.execute("SELECT count(*) n FROM jobs j LEFT JOIN job_capacity c ON c.job_id=j.id WHERE j.state NOT IN ('completed','partial','failed','cancelled') AND(c.pool_id='gpu-media' OR j.payload->>'route'='native-acestep-music-120')").fetchone()['n']
        training=c.execute("SELECT count(*)n FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running')").fetchone()['n']
    if count or training:raise ValueError('The sharedGPU4 media pool must be drained')

def managed_proxy():
    try:
        value=json.loads((STATE/'proxy.json').read_text());pid=value['pid'];fields=Path(f'/proc/{pid}/stat').read_text().split();args=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        if fields[2]=='Z'or fields[21]!=value['start_ticks']or os.getpgid(pid)!=pid or b'ml.cell_proxy'not in args:return None
        for key,want in[(b'--address',value['address']),(b'--port',str(PORT))]:
            if key not in args or args[args.index(key)+1].decode()!=want:return None
        return value
    except(OSError,ValueError,KeyError,IndexError):return None

def proxy(row):
    net=json.loads(command(['docker','network','inspect',NETWORK]).stdout)[0];address=row['NetworkSettings']['Networks'][NETWORK]['IPAddress'];subnet=net['IPAM']['Config'][0]['Subnet'];old=managed_proxy()
    with socket.socket()as probe:listening=probe.connect_ex(('127.0.0.1',PORT))==0
    if listening and old and old['address']==address:return
    if old:
        os.killpg(old['pid'],signal.SIGTERM)
        for _ in range(100):
            if managed_proxy()is None:break
            time.sleep(.05)
        else:raise ValueError('Owned proxy did not stop')
    elif listening:raise ValueError('The loopback port has an unowned listener')
    with (STATE/'proxy.log').open('ab')as log:p=subprocess.Popen([sys.executable,'-m','ml.cell_proxy','--address',address,'--port',str(PORT),'--subnet',subnet,'--idle-timeout','120','--connection-timeout','660'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    private(STATE/'proxy.json',{'pid':p.pid,'start_ticks':Path(f'/proc/{p.pid}/stat').read_text().split()[21],'address':address,'port':PORT})

def start(*,maintenance_confirmed):
    require_device(4)
    if not maintenance_confirmed:raise ValueError('A coordinated paused/drainedGPU4 window is required')
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    idle()
    if fenced(DEVICE_LOCK):raise ValueError('The sharedGPU4 device is poisoned; no recovery or fence clearing is attempted')
    with DEVICE_LOCK.open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);fcntl.flock(lock,fcntl.LOCK_UN)
    receipt=json.loads((STATE/'build.json').read_text())
    if receipt['source_sha256']!=source_files()or receipt['adapter_digest']!=source_digest()or receipt['cpu_import']['cpu_import_ready']is not True:raise ValueError('Source-only build and CPU gate are stale')
    model,old=model_path()
    if old['Id']!=receipt['old60_container_id']or fingerprint(old)!=receipt['old60_configuration_sha256']:raise ValueError('The60s base cell changed after the reviewed build')
    image=receipt['image_digest'];cell=inspect(NAME)
    if cell:raise ValueError('A120s cell already exists; no implicit replacement or replay is allowed')
    broker=ROOT/'.data/conditioned-runtime/broker'
    if not(broker/'broker.sock').is_socket()or not(broker/'token').is_file():raise ValueError('Pinned decoder broker is required')
    free=int(command(['nvidia-smi','-i','4','--query-gpu=memory.free','--format=csv,noheader,nounits']).stdout.strip())
    if free<12288:raise ValueError('At least12GiB free is required before the separate ACE load')
    existing=subprocess.run(['docker','network','inspect',NETWORK],capture_output=True,text=True)
    if existing.returncode:command(['docker','network','create','--internal','--label',LABEL+'=true',NETWORK])
    else:
        n=json.loads(existing.stdout)[0]
        if n['Internal']is not True or(n.get('Labels')or{}).get(LABEL)!='true':raise ValueError('Only the owned internal network is permitted')
    token=STATE/'service.token'
    if not token.exists():token.write_text(secrets.token_urlsafe(48));token.chmod(0o600)
    cellroot=STATE/'cell';cellroot.mkdir(exist_ok=True,mode=0o700)
    env={'PYTHONPATH':'/opt/tulshe:/opt/acestep','PYTHONDONTWRITEBYTECODE':'1','HOME':'/runtime/home','HF_HOME':'/runtime/hf-cache','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','DO_NOT_TRACK':'1','CUDA_VISIBLE_DEVICES':'0','TULSHE_PROFILE':'gpu-staging','TULSHE_CELL_TOKEN_FILE':'/run/cell.token','TULSHE_MEDIA_RUNTIME_DIGEST':image,'TULSHE_RUNTIME_IMAGE_DIGEST':image,'TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock','TULSHE_DECODE_MODE':'broker','TULSHE_DECODE_BROKER_SOCKET':'/broker/broker.sock','TULSHE_DECODE_BROKER_TOKEN_FILE':'/broker/token','TMPDIR':'/tmp','XDG_CACHE_HOME':'/runtime/cache','TRITON_CACHE_DIR':'/runtime/cache/triton','TORCHINDUCTOR_CACHE_DIR':'/runtime/cache/inductor'}
    argv=['docker','run','-d','--name',NAME,'--label',LABEL+'=true','--network',NETWORK,'--user',old['Config']['User'],'--gpus','device=4','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--cpus','8','--memory','64g','--pids-limit','1024','--ulimit','core=0:0','--shm-size','4g','--tmpfs','/tmp:rw,nosuid,nodev,size=4g']
    for key,value in env.items():argv+=['-e',key+'='+value]
    for src,dst,ro in[(model,'/models',True),(cellroot,'/runtime',False),(DEVICE_LOCK.parent,'/shared',False),(broker,'/broker',True),(token,'/run/cell.token',True)]:argv+=['--mount',f'type=bind,src={src},dst={dst}'+(',readonly'if ro else'')]
    argv+=['--entrypoint','/usr/bin/python3',image,'-m','services.workers.media.native.music120_server','--model-path','/models','--root','/runtime/attempts','--port',str(PORT)]
    started=time.monotonic();command(argv,timeout=30);proxy(inspect(NAME));health=None
    with httpx.Client(timeout=3,trust_env=False,follow_redirects=False,headers={'Authorization':'Bearer '+token.read_text().strip()})as client:
        while time.monotonic()-started<300:
            row=inspect(NAME)
            if not row or not row['State']['Running']:raise RuntimeError('The new private120s cell exited before readiness; existing60s remains intact')
            if fenced(DEVICE_LOCK):raise RuntimeError('GPU4 poison fence appeared; no automatic clearing or rollback')
            if int(command(['nvidia-smi','-i','4','--query-gpu=memory.free','--format=csv,noheader,nounits']).stdout.strip())<2048:
                command(['docker','stop','--time','10',NAME]);raise RuntimeError('Private120s startup violated the2GiB device headroom guard')
            try:
                response=client.get('http://127.0.0.1:'+str(PORT)+'/healthz');candidate=response.json()
                if response.status_code==200 and candidate.get('ready')is True:health=candidate;break
            except(httpx.HTTPError,ValueError):pass
            time.sleep(.5)
    if health is None:raise TimeoutError('Private120s startup exceeded300seconds; no inference was requested')
    expected={'model_id':MODEL,'upstream_revision':REVISION,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':image,'adapter_digest':source_digest(),'resource_pool_id':'gpu-media','max_execution_seconds':EXECUTION_SECONDS}
    if any(health.get(k)!=v for k,v in expected.items())or health.get('max_duration_seconds')!=120:raise ValueError('Private120s health differs from exact approved pins')
    if fingerprint(inspect(OLD))!=receipt['old60_configuration_sha256']:raise ValueError('The original60s cell changed during isolated startup')
    config={'schema_version':'1.0.0','enabled':True,'base_url':'http://127.0.0.1:'+str(PORT),'token_file':str(token),**expected}
    private(STATE/'runtime.json',config)
    result={'startup_seconds':time.monotonic()-started,'container_id':inspect(NAME)['Id'],'health':health,'old60_configuration_unchanged':True,'old60_image_digest':BASE,'source_only':True,'model_generation_calls':0,'public_enabled':False,'production_qualified':False}
    private(STATE/'startup.json',result);return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['build','start']);p.add_argument('--maintenance-confirmed',action='store_true');a=p.parse_args()
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700);STATE.chmod(0o700)
    with (STATE/'maintenance.lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        result=build()if a.action=='build'else start(maintenance_confirmed=a.maintenance_confirmed)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
