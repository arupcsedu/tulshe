"""Read-only live audit. Never exports Docker Env/Cmd or service credentials."""
import argparse,datetime,hashlib,json,os,re,stat,subprocess,sys
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[3]
STATE=ROOT/'.data/resident-hardening'
LABEL='com.tulshe.resident-cell'
EXPECTED={
 'tulshe-text-gpu0':('vllm',0,18000,'text-runtime.token'),
 'tulshe-research-gpu2':('sglang',2,18001,'research-runtime.token'),
 'tulshe-research-tokenizer':('tokenizer',None,18002,'research-runtime.token'),
 'tulshe-speech-gpu4':('media',4,18104,'media-runtime.token'),
 'tulshe-music-gpu4':('media',4,18105,'media-runtime.token'),
 'tulshe-effects-gpu4':('media',4,18107,'media-runtime.token'),
 'tulshe-video-gpu4':('media',4,18106,'media-runtime.token'),
 'tulshe-conditioned-image-gpu4':('conditioned',4,18108,'conditioned-runtime/service.token'),
}

def private(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode&0o077:raise ValueError('Private receipt required')
    return json.loads(path.read_bytes())

def docker(*args,input=None):
    result=subprocess.run(['docker',*args],input=input,capture_output=True,text=True,timeout=30)
    if result.returncode:raise RuntimeError('Read-only Docker inspection failed')
    return result.stdout

def expected_mount(plan,mount):
    name=plan['cell'];target,gpu,port,key=EXPECTED[name];source=Path(mount['Source']);dest=mount['Destination'];ro=mount['RW']is False
    if mount['Type']!='bind' or source.is_symlink():return False
    if dest in {'/models','/codec'}:
        base=Path('/raid/arup/.cache/tulshe-models')
        return ro and source.resolve().is_relative_to(base) and re.fullmatch('[a-f0-9]{40}',source.name)is not None
    own={'tulshe-speech-gpu4':'speech-runtime','tulshe-music-gpu4':'music-runtime','tulshe-effects-gpu4':'effects-runtime','tulshe-video-gpu4':'video-runtime','tulshe-conditioned-image-gpu4':'conditioned-runtime/cell'}
    allowed={'/run/cell.token':(ROOT/'.data'/key,True)}
    if target in {'vllm','sglang','tokenizer'}:
        allowed['/runtime']=(STATE/name/'runtime',False)
        if gpu is not None:allowed['/shared']=(STATE/'devices',False)
    else:
        allowed.update({'/runtime':(ROOT/'.data'/own[name],False),'/shared':(ROOT/'.data/media-gpu4',False),'/broker':(ROOT/'.data/conditioned-runtime/broker',True)})
        if target=='conditioned':allowed.update({'/run/profile.json':(ROOT/'.data/conditioned-runtime/profile.json',True),'/run/decode-runtime.json':(ROOT/'.data/decode-runtime.json',True)})
    return dest in allowed and (source,ro)==allowed[dest]

def proxy_identity(plan,row):
    record=private(STATE/plan['cell']/'proxy.json');pid=record['pid'];fields=Path(f'/proc/{pid}/stat').read_text().split();args=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0');address=row['NetworkSettings']['Networks'][plan['network']]['IPAddress']
    checks=[type(pid)is int and pid>1,fields[2]!='Z',fields[21]==record['start_ticks'],os.getpgid(pid)==pid,b'infra.gpu.resident_hardening' in args,b'proxy' in args,record['address']==address]
    for flag,wanted in [(b'--address',address),(b'--port',str(plan['public_port'])),(b'--upstream-port',str(plan['upstream_port'])),(b'--idle-seconds',str(plan['proxy_idle_seconds'])),(b'--total-seconds',str(plan['proxy_total_seconds']))]:checks.append(flag in args and args[args.index(flag)+1].decode()==wanted)
    return all(checks)

PROBE=r'''
import hashlib,json,os,stat,sys
from pathlib import Path
names=json.loads(sys.stdin.read(65536));assert len(names)<=128
hashes={}
for name in names:
 assert name.startswith('services/') and '..' not in Path(name).parts
 path=Path('/opt/tulshe')/name;assert not path.is_symlink() and path.stat().st_size<=1048576
 hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
key=Path('/run/cell.token');s=key.stat();nodes=[]
for i in range(8):
 p=Path('/dev/nvidia'+str(i))
 if p.exists():
  info=p.stat();nodes.append({'index':i,'character_device':stat.S_ISCHR(info.st_mode),'minor':os.minor(info.st_rdev)})
print(json.dumps({'hashes':hashes,'token_private':not key.is_symlink() and stat.S_ISREG(s.st_mode) and not s.st_mode&0o077,'token_sha256':hashlib.sha256(key.read_bytes().strip()).hexdigest(),'uid':os.getuid(),'gpu_nodes':nodes,'model_modules_imported':any(n in sys.modules for n in ['torch','transformers','diffusers','vllm','sglang'])}))
'''

def audit(plan,gpu_uuids):
    name=plan['cell'];target,gpu,port,key=EXPECTED[name];receipt=private(STATE/name/'build.json');row=json.loads(docker('inspect',name))[0];host=row['HostConfig'];config=row['Config'];image=receipt['runtime_image_digest'];checks={}
    checks['exact_image_plan_label']=row['Image']==image and receipt['plan_id']==plan['plan_id'] and config.get('Labels',{}).get(LABEL)==name and config['Labels'].get('com.tulshe.resident-plan')==plan['plan_id']
    checks['running_healthy_process']=row['State']['Running']is True and not row['State'].get('Restarting')
    checks['exact_wrapper_command']=config['Entrypoint']==[plan['python']] and config['Cmd']==['-m','services.workers.isolated_entrypoint','--target',target,'--',*plan['flags']]
    checks['unprivileged_readonly']=host['ReadonlyRootfs']is True and host['Privileged']is False and config['User']==f'{os.getuid()}:{os.getgid()}' and not host.get('CapAdd') and host.get('CapDrop')==['ALL'] and 'no-new-privileges' in host.get('SecurityOpt',[])
    checks['bounded_resources']=host['Memory']==plan['memory_gib']*1024**3 and host['MemorySwap']==host['Memory'] and host['NanoCpus']==plan['cpus']*10**9 and host['PidsLimit']==plan['pids_limit'] and host['ShmSize']==plan['shm_gib']*1024**3
    checks['bounded_tmpfs']=set(host.get('Tmpfs',{}))=={'/tmp'} and {'rw','exec','nosuid','nodev',f"size={plan['tmpfs_gib']}g",f'uid={os.getuid()}',f'gid={os.getgid()}','mode=0700'}<=set(host['Tmpfs']['/tmp'].split(','))
    checks['no_host_namespaces']=host.get('PidMode')!='host' and host.get('IpcMode')!='host' and not host.get('Devices')
    checks['exact_scoped_mounts']=all(expected_mount(plan,m) for m in row['Mounts']) and sorted((m['Source'],m['Destination'],not m['RW']) for m in row['Mounts'])==sorted((m['source'],m['destination'],m['readonly']) for m in plan['mounts'])
    env=dict(value.split('=',1) for value in config.get('Env',[]) if '=' in value);secret=(ROOT/'.data'/key).read_text().strip()
    exposed=[]
    for key_name,value in env.items():
        if value and re.search(r'(?:TOKEN|SECRET|PASSWORD|API_KEY|DATABASE_URL|SIGNING_KEY|PRIVATE_KEY|ACCESS_KEY)',key_name,re.I) and not key_name.endswith('_FILE') and key_name!='TOKENIZERS_PARALLELISM':exposed.append(key_name)
    checks['no_inline_credentials']=not exposed and secret not in json.dumps({'Env':config.get('Env',[]),'Cmd':config['Cmd']})
    checks['thread_bounds']=all(env.get(k)==v for k,v in plan['thread_bounds'].items())
    network=json.loads(docker('network','inspect',plan['network']))[0]
    checks['owned_internal_network']=network.get('Internal')is True and network.get('Labels',{}).get(LABEL)==name and host['NetworkMode']==plan['network'] and set(row['NetworkSettings']['Networks'])=={plan['network']}
    checks['no_published_ports_external_dns']=not host.get('PortBindings') and not host.get('PublishAllPorts') and host.get('Dns')==['127.0.0.1']
    requests=host.get('DeviceRequests') or [];checks['gpu_device_request']=not requests if gpu is None else len(requests)==1 and requests[0].get('DeviceIDs')==[str(gpu)]
    checks['owned_loopback_proxy']=proxy_identity(plan,row)
    probe=json.loads(docker('exec','-i',name,plan['python'],'-S','-c',PROBE,input=json.dumps(list(plan['source_sha256']))))
    checks['all_immutable_source_bytes']=probe['hashes']==plan['source_sha256']
    checks['probe_cpu_only']=probe['model_modules_imported']is False
    checks['mounted_private_identity']=probe['token_private'] and probe['token_sha256']==plan['token_sha256'] and probe['uid']==os.getuid()
    # NVML GPU indices and kernel device minors differ on this host. Verify
    # UUID against the host's requested index, and independently require just
    # one actual physical character device inside each GPU container.
    checks['gpu_character_devices']=not probe['gpu_nodes'] if gpu is None else len(probe['gpu_nodes'])==1 and probe['gpu_nodes'][0]['character_device'] and probe['gpu_nodes'][0]['minor']==probe['gpu_nodes'][0]['index']
    visible=[] if gpu is None else docker('exec',name,'nvidia-smi','--query-gpu=uuid','--format=csv,noheader,nounits').strip().splitlines()
    checks['exact_gpu_uuid']=not visible if gpu is None else visible==[gpu_uuids[gpu]]
    path='/v1/models' if target in {'vllm','sglang'} else '/health' if target=='tokenizer' else '/healthz'
    with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=5,trust_env=False,follow_redirects=False) as client:
        unauthorized=client.get(path);authorized=client.get(path,headers={'Authorization':'Bearer '+secret});value=authorized.json()
    checks['private_auth_boundary']=unauthorized.status_code in {401,403} and authorized.status_code==200
    if target in {'vllm','sglang'}:checks['pinned_native_health']=any(m.get('id')==plan['expected_model_alias'] for m in value.get('data',[]))
    elif target=='tokenizer':checks['pinned_native_health']=value.get('ready')is True
    else:checks['pinned_native_health']=value.get('ready')is True and value.get('runtime_image_digest')==image and value.get('device_fenced')is False
    launch=private(STATE/name/'launch.json');rollback=json.loads(docker('inspect',launch['rollback_container']))[0]
    checks['exact_stopped_rollback_retained']=rollback['Id']==plan['old_container_id'] and rollback['Image']==plan['base_image_id'] and rollback['State']['Running']is False
    drift=[p for p,sha in plan['source_sha256'].items() if (ROOT/p).exists() and hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=sha]
    return {'cell':name,'target':target,'gpu':gpu,'visible_physical_device_minors':[node['minor'] for node in probe['gpu_nodes']],'gpu_uuid_sha256':hashlib.sha256(gpu_uuids[gpu].encode()).hexdigest() if gpu is not None else None,'runtime_image_digest':image,'plan_id':plan['plan_id'],'checks':checks,'passed':all(checks.values()),'source_files_compared':len(probe['hashes']),'current_host_source_drift':drift,'source_scope':'Exact saved build manifest; later host Wan correction is separate and never substituted into these running cells.','unauthorized_status':unauthorized.status_code,'authorized_status':authorized.status_code,'resource_limits':{'cpus':plan['cpus'],'memory_gib':plan['memory_gib'],'pids':plan['pids_limit'],'tmpfs_gib':plan['tmpfs_gib']},'model_calls':0}

def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args(argv)
    plans=private(STATE/'plans.json');assert {p['cell'] for p in plans}==set(EXPECTED)
    result=subprocess.run(['nvidia-smi','--query-gpu=index,uuid','--format=csv,noheader,nounits'],capture_output=True,text=True,check=True,timeout=10);gpu_uuids={int(index):uuid.strip() for index,uuid in (line.split(',',1) for line in result.stdout.strip().splitlines())};cells=[]
    for plan in plans:
        try:cells.append(audit(plan,gpu_uuids))
        except Exception as error:cells.append({'cell':plan['cell'],'passed':False,'error_class':type(error).__name__})
    pins={}
    for name,file in [('tulshe-text-gpu0','text-runtime.json'),('tulshe-research-gpu2','research-runtime.json')]:
        config=private(ROOT/'.data'/file);image=next(row['runtime_image_digest'] for row in cells if row['cell']==name);pins[name]={'configured_image_matches':config['image_digest']==image,'shared_cache_disabled':config['cache_mode']=='disabled'}
    config=private(ROOT/'.data/conditioned-runtime/runtime.json');image=next(row['runtime_image_digest'] for row in cells if row['cell']=='tulshe-conditioned-image-gpu4');pins['tulshe-conditioned-image-gpu4']={'configured_image_matches':config['targets']['kandinsky6-image']['runtime_image_digest']==image}
    report={'timestamp_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'reviewer_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'scope':'Read-only Docker/network/process inspection, authenticated GETs, CPU-only python -S source hashing and read-only nvidia-smi identity queries. No generation, model import, model download, mutation, restart or registry changes. Raw Env/Cmd and keys stay unexported.','cells':cells,'pins':pins,'passed':all(c['passed'] for c in cells) and all(all(v.values()) for v in pins.values()),'production_qualified':False}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'cells':len(cells),'passed':report['passed'],'failures':[{ 'cell':r['cell'],'checks':[k for k,v in r.get('checks',{}).items() if not v],'error_class':r.get('error_class')} for r in cells if not r['passed']],'pins':pins,'output':str(args.output)}));return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
