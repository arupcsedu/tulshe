"""Start an isolated warm CPU cell from a signed public synthetic release."""
import argparse,os,secrets,subprocess,time,json,sys
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from .pretrained_registry import configured

IMAGE='vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'
def launch(release_id,snapshot,port):
    registry=configured();manifest=registry.read(release_id)
    if not manifest.get('runtime_code_digest'):raise ValueError('Fresh cells require an immutable serving-code binding')
    if not 18200<=port<=18209:raise ValueError('Use an assigned local CPU cell port')
    token=registry.root/'.service-token'
    if not token.exists():
        fd=os.open(token,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as file:file.write(secrets.token_urlsafe(40))
    public=registry.root/'public-key.pem';public.write_bytes(registry.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    state=registry.root/'cells'/release_id;state.mkdir(parents=True,exist_ok=True)
    network='tulshe-trained-private'
    if subprocess.run(['docker','network','inspect',network],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
        subprocess.run(['docker','network','create','--internal',network],check=True,stdout=subprocess.DEVNULL)
    name='tulshe-'+release_id
    existing=subprocess.run(['docker','inspect','--format','{{.State.Running}}',name],capture_output=True,text=True)
    if existing.returncode==0 and existing.stdout.strip()=='true':
        _proxy(name,state,port);registry.warm(release_id,port);return name
    if existing.returncode==0:subprocess.run(['docker','rm',name],check=True,stdout=subprocess.DEVNULL)
    code=registry.path(release_id)/'code'/'ml'
    from .pipeline import digest,file_digest
    if digest({name:file_digest(code/name) for name in ['serve_pretrained.py','pretrained.py','pipeline.py']})!=manifest['runtime_code_digest']:raise ValueError('Immutable serving-code snapshot differs from its signed release')
    command=['docker','run','-d','--name',name,'--network',network,'--cpus','2','--memory','3g','--pids-limit','128','--read-only','--tmpfs','/tmp:rw,size=1g','--user',f'{os.getuid()}:{os.getgid()}','-p',f'127.0.0.1:{port}:{port}']
    for key,value in {'USER':'tulshe-serving','LOGNAME':'tulshe-serving','HOME':'/tmp/home','HF_HOME':'/tmp/hf','TORCH_HOME':'/tmp/torch','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','NVIDIA_VISIBLE_DEVICES':'void','PYTHONPATH':'/workspace'}.items():command+=['-e',key+'='+value]
    for source,target,writable in [(code,'/workspace/ml',False),(Path(snapshot).resolve(),'/model',False),(registry.path(release_id),'/release',False),(public,'/public-key.pem',False),(token,'/service-token',False),(state,'/state',True)]:command+=['-v',f'{source}:{target}'+('' if writable else ':ro')]
    command+=['-w','/workspace','--entrypoint','/usr/bin/python3',IMAGE,'-m','ml.serve_pretrained','--base','/model','--release','/release','--public-key','/public-key.pem','--token-file','/service-token','--state','/state','--port',str(port)]
    subprocess.run(command,check=True,stdout=subprocess.DEVNULL)
    _proxy(name,state,port)
    for _ in range(200):
        try:registry.warm(release_id,port);return name
        except Exception:time.sleep(.2)
    raise RuntimeError('Candidate did not become warm; inspect its private redacted container log')

def _proxy(name,state,port):
    import socket
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1',port))==0:return
    network=json.loads(subprocess.run(['docker','inspect',name],capture_output=True,text=True,check=True).stdout)[0]['NetworkSettings']['Networks']['tulshe-trained-private']
    address=network['IPAddress']
    subnet=json.loads(subprocess.run(['docker','network','inspect','tulshe-trained-private'],capture_output=True,text=True,check=True).stdout)[0]['IPAM']['Config'][0]['Subnet']
    with (state/'proxy.log').open('ab') as log:
        child=subprocess.Popen([sys.executable,'-m','ml.cell_proxy','--address',address,'--port',str(port),'--subnet',subnet],cwd=Path(__file__).resolve().parents[1],stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    (state/'proxy.pid').write_text(str(child.pid));time.sleep(.1)
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--experiment',required=True);parser.add_argument('--snapshot',required=True);parser.add_argument('--port',type=int,required=True);parser.add_argument('--promote-local',action='store_true');a=parser.parse_args()
    registry=configured();manifest=registry.register(a.experiment);name=launch(manifest['release_id'],a.snapshot,a.port)
    if a.promote_local:registry.rollout(manifest['release_id'])
    print({'release_id':manifest['release_id'],'container':name,'local_only':True,'quality_qualified':False})
