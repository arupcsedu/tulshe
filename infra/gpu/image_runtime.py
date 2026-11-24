"""Immutable source-only FLUX cell, isolated networking and shared GPU1 mutex."""
import argparse,hashlib,json,os,shutil,socket,subprocess,sys,time,signal,fcntl
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import httpx
ROOT=Path(__file__).resolve().parents[2]
STATE=ROOT/'.data/image-hardened'
MODEL=Path('/raid/arup/.cache/tulshe-models/FLUX.2-klein-4B/e7b7dc27f91deacad38e78976d1f2b499d76a294')
BASE='tulshe-image:flux-klein-diffusers037'
NAME='tulshe-image-gpu1';NETWORK='tulshe-image-private';LABEL='com.tulshe.image-cell'

def command(args,**kwargs):guard_docker(args);return subprocess.run(args,check=True,capture_output=True,text=True,**kwargs)
def inspect(name):
    row=subprocess.run(['docker','container','inspect',name],capture_output=True,text=True)
    return json.loads(row.stdout)[0] if row.returncode==0 else None
def managed_proxy():
    try:
        row=json.loads((STATE/'proxy.json').read_text());pid=row['pid']
        if type(pid) is not int or pid<2:return None
        fields=Path(f'/proc/{pid}/stat').read_text().split()
        args=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        if fields[2]=='Z' or fields[21]!=row['start_ticks'] or b'ml.cell_proxy' not in args:return None
        if b'--port' not in args or args[args.index(b'--port')+1]!=b'18101':return None
        return row
    except (OSError,ValueError,KeyError,IndexError):return None
def stop_proxy():
    row=managed_proxy()
    if not row:return
    os.killpg(row['pid'],signal.SIGTERM)
    for _ in range(40):
        if managed_proxy() is None:break
        time.sleep(.05)
    else:raise RuntimeError('Owned image proxy did not stop')
def attest_old(row,base):
    if (row.get('Config',{}).get('Labels') or {}).get(LABEL)=='true':return True
    mounts={item['Destination']:item['Source'] for item in row.get('Mounts',[])}
    return row.get('Image')==base and mounts.get('/models')==str(MODEL) and mounts.get('/runtime')==str(ROOT/'.data/image-runtime') and mounts.get('/run/image.token')==str(ROOT/'.data/image-runtime.token') and 'services.workers.image.server' in row.get('Config',{}).get('Cmd',[])
def proxy():
    row=inspect(NAME);address=row['NetworkSettings']['Networks'][NETWORK]['IPAddress']
    subnet=json.loads(command(['docker','network','inspect',NETWORK]).stdout)[0]['IPAM']['Config'][0]['Subnet']
    with socket.socket() as probe:
        listening=probe.connect_ex(('127.0.0.1',18101))==0
    old=managed_proxy()
    if listening and old and old.get('address')==address:return
    if old:stop_proxy()
    elif listening:raise ValueError('Image service port belongs to an unowned listener')
    with (STATE/'proxy.log').open('ab') as log:child=subprocess.Popen([sys.executable,'-m','ml.cell_proxy','--address',address,'--port','18101','--subnet',subnet,'--idle-timeout','185','--connection-timeout','190'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    record=STATE/'proxy.json';record.write_text(json.dumps({'pid':child.pid,'start_ticks':Path(f'/proc/{child.pid}/stat').read_text().split()[21],'address':address,'port':18101})+'\n');record.chmod(0o600)
def wait_ready(image):
    token=ROOT/'.data/image-runtime.token';started=time.monotonic()
    with httpx.Client(timeout=2,trust_env=False,headers={'Authorization':'Bearer '+token.read_text().strip()}) as client:
        for _ in range(1500):
            row=inspect(NAME)
            if not row or not row['State']['Running']:raise RuntimeError('Private image cell exited before readiness')
            try:
                response=client.get('http://127.0.0.1:18101/healthz');value=response.json()
                if response.status_code==200 and value.get('ready') is True and value.get('runtime_image_digest')==image:return time.monotonic()-started
            except (httpx.HTTPError,ValueError):pass
            if time.monotonic()-started>300:raise TimeoutError('Private image startup exceeded300seconds')
            time.sleep(.2)
    raise TimeoutError('Private image startup did not finish')

def launch(replace=False):
    require_device(1)
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700);STATE.chmod(0o700)
    descriptor=os.open(STATE/'.launch.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(descriptor,'a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Another image runtime maintenance operation is active') from None
        return _launch(replace)

def _launch(replace=False):
    require_device(1)
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700);STATE.chmod(0o700)
    from services.workers.gpu_device import fenced
    device_lock=ROOT/'.data/gpu1-shared/gpu1.lock'
    if fenced(device_lock):raise RuntimeError('GPU_DEVICE_FENCED: explicit device recovery is required before image maintenance')
    base=command(['docker','image','inspect',BASE,'--format','{{.Id}}']).stdout.strip()
    source=STATE/'source'
    if source.exists():shutil.rmtree(source)
    package=source/'services/workers/image';package.mkdir(parents=True,exist_ok=True)
    for path in [source/'services/__init__.py',source/'services/workers/__init__.py']:path.write_text('')
    shutil.copyfile(ROOT/'services/workers/gpu_device.py',source/'services/workers/gpu_device.py')
    for path in (ROOT/'services/workers/image').glob('*.py'):
        if not path.name.startswith('test_') and path.name not in {'stage.py','download.py'}:shutil.copyfile(path,package/path.name)
    files={str(path.relative_to(source)):hashlib.sha256(path.read_bytes()).hexdigest() for path in source.rglob('*.py')}
    fingerprint=hashlib.sha256(json.dumps({'base':base,'files':files},sort_keys=True).encode()).hexdigest();tag='tulshe/image-private:'+fingerprint[:16]
    dockerfile=source/'Dockerfile';dockerfile.write_text('FROM '+base+'\nCOPY services /opt/tulshe/services\nENV PYTHONPATH=/opt/tulshe\n')
    command(['docker','build','--network','none','-t',tag,str(source)],timeout=120)
    image=command(['docker','image','inspect',tag,'--format','{{.Id}}']).stdout.strip()
    if subprocess.run(['docker','network','inspect',NETWORK],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:command(['docker','network','create','--internal','--label',LABEL+'=true',NETWORK])
    network=json.loads(command(['docker','network','inspect',NETWORK]).stdout)[0]
    if network.get('Internal') is not True or (network.get('Labels') or {}).get(LABEL)!='true':raise ValueError('Image network must be internal and owned by this project')
    shared=ROOT/'.data/gpu1-shared';shared.mkdir(exist_ok=True,mode=0o700);shared.chmod(0o700)
    runtime=ROOT/'.data/image-runtime';runtime.mkdir(exist_ok=True,mode=0o700);runtime.chmod(0o700)
    token=ROOT/'.data/image-runtime.token'
    if not token.is_file() or token.stat().st_mode&0o077:raise ValueError('A private mounted image service credential is required')
    old=inspect(NAME);rollback=None
    if old:
        if not attest_old(old,base):raise ValueError('Canonical image container does not have an attested project owner')
        if old['Image']==image and old['State']['Running']:
            proxy();wait_ready(image)
            return {'ready':True,'runtime_image_digest':image,'already_running':True}
        if not replace:raise ValueError('Use --replace to replace the existing private image cell')
        # Preserve the exact previous cell stopped for an explicit rollback.
        rollback=NAME+'-rollback-'+str(int(time.time()))
        stop_proxy()
        try:
            command(['docker','stop','--time','20',old['Id']],timeout=30)
            command(['docker','rename',old['Id'],rollback])
        except Exception:
            # Stop/rename acknowledgements can fail after Docker committed.
            # Recover by immutable ID before attempting any new model load.
            observed=inspect(old['Id'])
            if observed and observed.get('Name')=='/'+rollback:
                command(['docker','rename',old['Id'],NAME])
            if old['State']['Running'] and not fenced(device_lock):
                command(['docker','start',old['Id']],timeout=30)
                if NETWORK in old.get('NetworkSettings',{}).get('Networks',{}):proxy()
            raise
    args=['docker','run','-d','--name',NAME,'--label',LABEL+'=true','--network',NETWORK,'--dns','127.0.0.1','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','--gpus','device=1','--cpus','8','--memory','32g','--pids-limit','256','--shm-size','4g','--tmpfs','/tmp:rw,size=1g']
    for host,target,writable in [(MODEL,'/models',False),(runtime,'/runtime',True),(token,'/run/image.token',False),(shared,'/shared',True)]:args+=['-v',str(host)+':'+target+('' if writable else ':ro')]
    for key,value in {'PYTHONPATH':'/opt/tulshe','LOGNAME':'tulshe','USER':'tulshe','TORCHINDUCTOR_CACHE_DIR':'/runtime/torch-cache','TRITON_CACHE_DIR':'/runtime/triton-cache','HF_HOME':'/runtime/hf-cache','TULSHE_IMAGE_TOKEN_FILE':'/run/image.token','TULSHE_IMAGE_RUNTIME_DIGEST':image,'TULSHE_IMAGE_GPU_LOCK':'/shared/gpu1.lock','OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'4','NUMEXPR_NUM_THREADS':'4','TULSHE_IMAGE_CPU_THREADS':'4'}.items():args+=['-e',key+'='+value]
    args +=[image,'-m','services.workers.image.server','--model-path','/models','--root','/runtime/requests']
    try:
        command(args,timeout=30);proxy();elapsed=wait_ready(image)
        result={'ready':True,'runtime_image_digest':image,'source_sha256':files,'source_only':True,'read_only_root':True,'network':'internal','shared_gpu_mutex':True,'startup_seconds':elapsed,'rollback_container':rollback,'generation_calls':0,'production_qualified':False}
        (STATE/'launch.json').write_text(json.dumps(result,indent=2)+'\n');return result
    except Exception:
        # Preserve the failed cell, then restore only the exact old attested
        # container. No model generation is used as a readiness probe.
        stop_proxy();failed=inspect(NAME)
        if failed and (failed.get('Config',{}).get('Labels') or {}).get(LABEL)=='true':
            command(['docker','stop','--time','20',failed['Id']],timeout=30)
            command(['docker','rename',failed['Id'],NAME+'-failed-'+str(int(time.time()))])
        if rollback:
            command(['docker','rename',old['Id'],NAME])
            # A previous cell can predate the shared fence implementation.
            # Preserve its identity for recovery without loading it on a
            # device whose asynchronous work failed to drain.
            if old['State']['Running'] and not fenced(device_lock):
                command(['docker','start',old['Id']],timeout=30)
                if NETWORK in old.get('NetworkSettings',{}).get('Networks',{}):proxy()
        raise

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--replace',action='store_true');args=parser.parse_args()
    print(json.dumps(launch(args.replace),indent=2))
