"""Source-only, namespace-owned CPU serving cells; no public cell replacement."""
import hashlib,json,os,re,shutil,subprocess,tempfile,time
from pathlib import Path
from .private_registry import configured,require,IMAGE,CODE,code_digest
from .pretrained import snapshot
from .serving_http import source_files

LABEL='com.tulshe.private-adapter'
BASE_IMAGE='vllm/vllm-openai@'+IMAGE
MAX_ACTIVE_CELLS=20

def docker(args,timeout=30):
 r=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=timeout)
 require(r.returncode==0,'PRIVATE_CELL_CONTROL_FAILED');return r.stdout
def inspect(name):
 r=subprocess.run(['docker','inspect','--type','container',name],capture_output=True,text=True,timeout=10)
 if r.returncode:
  require('no such' in r.stderr.lower(),'PRIVATE_CELL_INSPECTION_FAILED');return None
 return json.loads(r.stdout)[0]
def inspect_network(name):
 r=subprocess.run(['docker','network','inspect',name],capture_output=True,text=True,timeout=10)
 if r.returncode:
  missing='no such network' in r.stderr.lower() or re.fullmatch(r'error response from daemon: network [^\n]+ not found',r.stderr.strip(),re.I)
  require(missing,'PRIVATE_NETWORK_INSPECTION_FAILED');return None
 return json.loads(r.stdout)[0]
def network_name(release):return 'tulshe-private-'+release.removeprefix('private-release-')
def attest_owned(registry,manifest,row,*,network=None):
 """Attest this registry's exact namespace-owned cell, never a label alone."""
 if not isinstance(row,dict):return False
 release=manifest['release_id'];namespace=manifest['workspace_namespace'];name=network_name(release)
 try:
  labels=row['Config'].get('Labels',{});host=row['HostConfig'];mounts=row['Mounts']
  expected={'/model':(Path(os.getenv('TULSHE_TRAINING_BASE_PATH','/raid/arup/.cache/tulshe-models/SmolLM2-135M')),False),
   '/release':(registry.path(release),False),'/policy':(registry.path(release)/'policy',False),'/state':(registry.root/'cells'/release,True)}
  if not (re.fullmatch(r'[a-f0-9]{64}',row['Id']) and row['Name']=='/tulshe-'+release and row['Image']==manifest['runtime_image_digest']
   and labels.get(LABEL)==release and labels.get('com.tulshe.private-namespace')==hashlib.sha256(namespace.encode()).hexdigest()
   and row['Config']['User']==f'{os.getuid()}:{os.getgid()}' and os.getuid()!=0 and host['ReadonlyRootfs'] is True
   and not host.get('PortBindings') and not host.get('DeviceRequests') and 'NVIDIA_VISIBLE_DEVICES=void' in row['Config']['Env']
   and 'ALL' in host.get('CapDrop',[]) and 'no-new-privileges' in host.get('SecurityOpt',[])
   and host['NetworkMode']==name and set(row['NetworkSettings']['Networks'])=={name}
   and len(mounts)==4 and {m['Destination'] for m in mounts}==set(expected)):return False
  for mount in mounts:
   target,writable=expected[mount['Destination']];source=Path(mount['Source'])
   if mount['Type']!='bind' or mount['RW'] is not writable or not source.is_absolute() or target.is_symlink() or source.resolve()!=target.resolve():return False
  if not registry.path(release).resolve().is_relative_to(registry.root.resolve()):return False
  if not (registry.root/'cells'/release).resolve().is_relative_to(registry.root.resolve()):return False
  network=inspect_network(name) if network is None else network
  return bool(network and network['Name']==name and network['Internal'] is True and network.get('Labels',{}).get(LABEL)==release
   and set(network.get('Containers',{}))<={row['Id']} and row['NetworkSettings']['Networks'][name]['NetworkID']==network['Id'])
 except (KeyError,TypeError,ValueError,AttributeError):return False
def owned_candidates(registry):
 """Only inspect labelled IDs with a signed release in this custody root."""
 from .private_registry import identifier
 output=docker(['ps','-a','--no-trunc','--filter','label='+LABEL,'--format','{{.ID}} {{.Label "'+LABEL+'"}}'])
 found=[]
 for line in output.splitlines():
  parts=line.split()
  if len(parts)!=2 or not re.fullmatch(r'[a-f0-9]{64}',parts[0]) or not identifier(parts[1]):continue
  folder=registry.path(parts[1])
  if folder.is_symlink() or not (folder/'manifest.json').is_file():continue
  try:
   namespace=json.loads((folder/'manifest.json').read_text())['manifest']['workspace_namespace']
   manifest=registry.read(parts[1],namespace,allow_retired=True)
  except (OSError,ValueError,KeyError,TypeError):continue
  row=inspect(parts[0])
  if row and attest_owned(registry,manifest,row):found.append((manifest,row))
 return found
def remove_owned(registry,manifest,container_id,*,expected_network_id=None):
 row=inspect(container_id)
 if row:
  require(attest_owned(registry,manifest,row),'PRIVATE_CELL_IDENTITY_CHANGED')
  actual_network=row['NetworkSettings']['Networks'][network_name(manifest['release_id'])]['NetworkID']
  require(expected_network_id is None or expected_network_id==actual_network,'PRIVATE_NETWORK_CHANGED');expected_network_id=actual_network
  docker(['rm','-f',row['Id']],timeout=10)
 require(inspect(container_id) is None,'PRIVATE_CELL_REMOVAL_UNCONFIRMED')
 # Never delete a same-name replacement network after a crash/removal race.
 # A legacy record lacking the attested ID needs explicit operator review.
 if expected_network_id is None:return False
 name=network_name(manifest['release_id']);network=inspect_network(expected_network_id)
 if not network:return True
 require(network['Id']==expected_network_id and network['Name']==name and network['Internal'] is True and network.get('Labels',{}).get(LABEL)==manifest['release_id'],'PRIVATE_NETWORK_CHANGED')
 if network.get('Containers'):return False
 docker(['network','rm',network['Id']],timeout=10);return True
def orphan_record_matches(registry,manifest,record):
 if not isinstance(record,dict) or record.get('release_id')!=manifest['release_id'] or record.get('workspace_namespace')!=manifest['workspace_namespace'] or record.get('checkpoint_digest')!=manifest['checkpoint_digest'] or record.get('runtime_image_digest')!=manifest['runtime_image_digest'] or record.get('custody_root_sha256')!=hashlib.sha256(str(registry.root.resolve()).encode()).hexdigest() or record.get('fenced') is not True:return False
 ident=record.get('container_id')
 if not isinstance(ident,str) or not re.fullmatch(r'[a-f0-9]{64}',ident):return False
 if record.get('network_id') is not None and not re.fullmatch(r'[a-f0-9]{64}',str(record['network_id'])):return False
 return True
def orphan_stopped(registry,manifest,record):
 """A signed cleanup record plus present-day stopped/removed ownership."""
 if not orphan_record_matches(registry,manifest,record) or record.get('removed') is not True:return False
 ident=record['container_id']
 row=inspect(ident);named=inspect('tulshe-'+manifest['release_id'])
 if row is None:return named is None
 return bool(named and named['Id']==ident and attest_owned(registry,manifest,row) and row['State']['Running'] is False)
def build_image(code,expected_digest):
 """An offline CPU build copies only the frozen reviewed Python source."""
 require(code_digest(code,closed=True)==expected_digest,'SERVING_CODE_CHANGED')
 docker(['image','inspect',BASE_IMAGE],timeout=10)
 with tempfile.TemporaryDirectory(prefix='private-source-build-') as name:
  context=Path(name);target=context/'ml';target.mkdir();target.chmod(0o755)
  for file in source_files(code,private=True):
   destination=target/file;shutil.copyfile(Path(code)/file,destination);destination.chmod(0o644)
  require(code_digest(target,closed=True)==expected_digest,'SERVING_CODE_CHANGED')
  (context/'Dockerfile').write_text('FROM '+BASE_IMAGE+'\nCOPY ml /opt/private/ml\nENV PYTHONPATH=/opt/private PYTHONDONTWRITEBYTECODE=1\nLABEL com.tulshe.private-code="'+expected_digest+'"\n')
  receipt=context/'image.id'
  docker(['build','--network','none','--pull=false','--iidfile',str(receipt),str(context)],timeout=90)
  image=receipt.read_text().strip();require(re.fullmatch(r'sha256:[a-f0-9]{64}',image),'UNPINNED_PRIVATE_IMAGE')
  require(json.loads(docker(['image','inspect',image]))[0]['Config'].get('Labels',{}).get('com.tulshe.private-code')==expected_digest,'PRIVATE_IMAGE_CHANGED')
  return image

def launch(namespace,release_id,*,port=None):
 registry=configured();manifest=registry.read(release_id,namespace)
 base=Path(os.getenv('TULSHE_TRAINING_BASE_PATH','/raid/arup/.cache/tulshe-models/SmolLM2-135M')).resolve();snapshot(base)
 # Serialize active-capacity admission and Docker run with orphan reconciliation.
 # Qualification intent was recorded before this lock; the API callback protects it.
 with registry.locked():
  manifest=registry.read(release_id,namespace);started=_start(registry,manifest,base,port)
 if started.pop('existing',False):
  registry.warm(release_id,namespace,started['port'],started['container_id'],started['base_url']);return started
 container_id=started['container_id'];deadline=time.monotonic()+45
 try:
  while time.monotonic()<deadline:
   if not inspect(container_id)['State']['Running']:raise RuntimeError('Private cell exited before readiness')
   try:
    registry.warm(release_id,namespace,started['port'],container_id,started['base_url']);return started
   except Exception:time.sleep(.25)
  raise RuntimeError('Private cell startup deadline exceeded')
 except BaseException:
  row=inspect(container_id)
  if row and attest_owned(registry,manifest,row):remove_owned(registry,manifest,container_id)
  raise

def _start(registry,manifest,base,port):
 release_id=manifest['release_id'];namespace=manifest['workspace_namespace'];folder=registry.path(release_id)
 registry.refresh_policy(release_id,namespace);name='tulshe-'+release_id;network=network_name(release_id)
 state_folder=registry.root/'cells'/release_id;state_folder.mkdir(parents=True,exist_ok=True,mode=0o700)
 original=inspect(name)
 if original:
  require(attest_owned(registry,manifest,original),'PRIVATE_CELL_IDENTITY_CHANGED')
  if original['State']['Running']:
   owned=registry.state()['warm'].get(release_id)
   require(owned and owned['container_id']==original['Id'] and owned['workspace_namespace']==namespace,'PRIVATE_CELL_UNRECORDED')
   return {**owned,'existing':True}
 require(sum(row['State']['Running'] is True for _,row in owned_candidates(registry))<MAX_ACTIVE_CELLS,'PRIVATE_CELL_CAPACITY_EXHAUSTED')
 # Each cell has an isolated IP and no published ports. Listener ports therefore
 # do not consume a global/lifetime namespace slot. Stopped metadata is harmless.
 port=18210 if port is None else port
 require(type(port)is int and 18210<=port<=18229,'PRIVATE_CELL_PORT_EXHAUSTED')
 if original:docker(['rm',original['Id']])
 net=inspect_network(network)
 if net is None:docker(['network','create','--internal','--label',LABEL+'='+release_id,network]);net=inspect_network(network)
 require(net and net['Name']==network and net['Internal'] is True and net.get('Labels',{}).get(LABEL)==release_id and not net.get('Containers'),'PRIVATE_NETWORK_CHANGED')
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
 try:
  container_id=docker(args).strip();row=inspect(container_id)
  require(row and attest_owned(registry,manifest,row),'PRIVATE_CELL_IDENTITY_CHANGED')
  address=row['NetworkSettings']['Networks'][network]['IPAddress']
  return {'port':port,'container_id':container_id,'workspace_namespace':namespace,'base_url':f'http://{address}:{port}'}
 except BaseException:
  row=inspect(name)
  if row and attest_owned(registry,manifest,row):remove_owned(registry,manifest,row['Id'])
  raise

def stop_owned(registry,release_id):
 manifest=registry.read(release_id,verify_namespace(registry,release_id),allow_retired=True)
 owned=registry.state()['warm'].get(release_id)
 if not owned:return
 row=inspect(owned['container_id'])
 if row:
  require(attest_owned(registry,manifest,row),'PRIVATE_CELL_IDENTITY_CHANGED')
  if row['State']['Running']:docker(['stop','-t','3',row['Id']],timeout=10)

def verify_namespace(registry,release_id):
 return json.loads((registry.path(release_id)/'manifest.json').read_text())['manifest']['workspace_namespace']
