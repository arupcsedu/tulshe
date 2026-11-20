"""Source-only, namespace-owned CPU serving cells; no public cell replacement."""
import hashlib,json,os,re,shutil,socket,subprocess,tempfile,time
from pathlib import Path
from .private_registry import configured,require,IMAGE,CODE,code_digest
from .pretrained import snapshot

LABEL='com.tulshe.private-adapter'
BASE_IMAGE='vllm/vllm-openai@'+IMAGE

def docker(args,timeout=30):
 r=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=timeout)
 require(r.returncode==0,'PRIVATE_CELL_CONTROL_FAILED');return r.stdout
def inspect(name):
 r=subprocess.run(['docker','inspect','--type','container',name],capture_output=True,text=True,timeout=10)
 if r.returncode:
  require('no such' in r.stderr.lower(),'PRIVATE_CELL_INSPECTION_FAILED');return None
 return json.loads(r.stdout)[0]
def build_image(code,expected_digest):
 """An offline CPU build copies only the frozen reviewed Python source."""
 require(code_digest(code)==expected_digest,'SERVING_CODE_CHANGED')
 docker(['image','inspect',BASE_IMAGE],timeout=10)
 with tempfile.TemporaryDirectory(prefix='private-source-build-') as name:
  context=Path(name);target=context/'ml';target.mkdir();target.chmod(0o755)
  for file in CODE:
   destination=target/file;shutil.copyfile(Path(code)/file,destination);destination.chmod(0o644)
  (context/'Dockerfile').write_text('FROM '+BASE_IMAGE+'\nCOPY ml /opt/private/ml\nENV PYTHONPATH=/opt/private PYTHONDONTWRITEBYTECODE=1\nLABEL com.tulshe.private-code="'+expected_digest+'"\n')
  receipt=context/'image.id'
  docker(['build','--network','none','--pull=false','--iidfile',str(receipt),str(context)],timeout=90)
  image=receipt.read_text().strip();require(re.fullmatch(r'sha256:[a-f0-9]{64}',image),'UNPINNED_PRIVATE_IMAGE')
  require(json.loads(docker(['image','inspect',image]))[0]['Config'].get('Labels',{}).get('com.tulshe.private-code')==expected_digest,'PRIVATE_IMAGE_CHANGED')
  return image

def launch(namespace,release_id,*,port=None):
 registry=configured();manifest=registry.read(release_id,namespace);folder=registry.path(release_id)
 base=Path(os.getenv('TULSHE_TRAINING_BASE_PATH','/raid/arup/.cache/tulshe-models/SmolLM2-135M')).resolve();snapshot(base)
 registry.refresh_policy(release_id,namespace)
 name='tulshe-'+release_id;network='tulshe-private-'+release_id.removeprefix('private-release-')
 state_folder=registry.root/'cells'/release_id;state_folder.mkdir(parents=True,exist_ok=True,mode=0o700)
 original=inspect(name)
 if original:
  require(original['Image']==manifest['runtime_image_digest'] and original['Config'].get('Labels',{}).get(LABEL)==release_id,'PRIVATE_CELL_IDENTITY_CHANGED')
  if original['State']['Running']:
   owned=registry.state()['warm'].get(release_id)
   require(owned and owned['container_id']==original['Id'] and owned['workspace_namespace']==namespace,'PRIVATE_CELL_UNRECORDED')
   registry.warm(release_id,namespace,owned['port'],original['Id'],owned['base_url']);return owned
  docker(['rm',original['Id']])
 if port is None:
  used={value['port'] for value in registry.state()['warm'].values()}
  for candidate in range(18210,18230):
   if candidate in used:continue
   with socket.socket() as probe:
    if probe.connect_ex(('127.0.0.1',candidate))!=0:port=candidate;break
 require(type(port)is int and 18210<=port<=18229,'PRIVATE_CELL_PORT_EXHAUSTED')
 result=subprocess.run(['docker','network','inspect',network],capture_output=True,text=True)
 if result.returncode:docker(['network','create','--internal','--label',LABEL+'='+release_id,network])
 net=json.loads(docker(['network','inspect',network]))[0]
 require(net['Internal'] is True and net.get('Labels',{}).get(LABEL)==release_id,'PRIVATE_NETWORK_CHANGED')
 args=['run','-d','--name',name,'--label',LABEL+'='+release_id,'--label','com.tulshe.private-namespace='+hashlib.sha256(namespace.encode()).hexdigest(),
  '--network',network,'--dns','127.0.0.1','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
  '--user',f'{os.getuid()}:{os.getgid()}','--cpus','2','--memory','3g','--memory-swap','3g','--pids-limit','128',
  '--tmpfs',f'/tmp:rw,exec,nosuid,nodev,size=1g,uid={os.getuid()},gid={os.getgid()},mode=0700']
 env={'USER':'tulshe-private','LOGNAME':'tulshe-private','HOME':'/tmp/home','HF_HOME':'/tmp/hf','TORCH_HOME':'/tmp/torch',
      'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','NVIDIA_VISIBLE_DEVICES':'void',
      'PYTHONPATH':'/opt/private','PYTHONDONTWRITEBYTECODE':'1','OMP_NUM_THREADS':'2','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'2'}
 for key,value in env.items():args+=['-e',key+'='+value]
 for source,target,readonly in [(base,'/model',True),(folder,'/release',True),(folder/'policy','/policy',True),(state_folder,'/state',False)]:
  args+=['-v',str(source)+':'+target+(':ro' if readonly else '')]
 args+=['--entrypoint','/usr/bin/python3',manifest['runtime_image_digest'],'-m','ml.serve_private','--base','/model','--release','/release',
  '--public-key','/release/public-key.pem','--token-file','/release/service.token','--state','/state','--policy','/policy','--port',str(port)]
 try:container_id=docker(args).strip()
 except BaseException:
  # A lost docker-run acknowledgement may still have created this exact cell.
  # Reconcile only this release's immutable image/name/namespace ownership.
  row=inspect(name)
  if row and row['Image']==manifest['runtime_image_digest'] and row['Config'].get('Labels',{}).get(LABEL)==release_id and row['Config'].get('Labels',{}).get('com.tulshe.private-namespace')==hashlib.sha256(namespace.encode()).hexdigest():docker(['rm','-f',row['Id']])
  raise
 deadline=time.monotonic()+45
 address=inspect(container_id)['NetworkSettings']['Networks'][network]['IPAddress'];base_url=f'http://{address}:{port}'
 try:
  while time.monotonic()<deadline:
   if not inspect(container_id)['State']['Running']:raise RuntimeError('Private cell exited before readiness')
   try:
    registry.warm(release_id,namespace,port,container_id,base_url)
    return {'port':port,'container_id':container_id,'workspace_namespace':namespace,'base_url':base_url}
   except Exception:time.sleep(.25)
  raise RuntimeError('Private cell startup deadline exceeded')
 except BaseException:
  row=inspect(container_id)
  if row and row['Image']==manifest['runtime_image_digest'] and row['Config'].get('Labels',{}).get(LABEL)==release_id:docker(['rm','-f',container_id])
  raise

def stop_owned(registry,release_id):
 manifest=registry.read(release_id,verify_namespace(registry,release_id),allow_retired=True)
 owned=registry.state()['warm'].get(release_id)
 if not owned:return
 row=inspect(owned['container_id'])
 if row:
  require(row['Image']==manifest['runtime_image_digest'] and row['Name']=='/tulshe-'+release_id
          and row['Config'].get('Labels',{}).get(LABEL)==release_id,'PRIVATE_CELL_IDENTITY_CHANGED')
  docker(['stop','-t','3',row['Id']],timeout=10)

def verify_namespace(registry,release_id):
 return json.loads((registry.path(release_id)/'manifest.json').read_text())['manifest']['workspace_namespace']
