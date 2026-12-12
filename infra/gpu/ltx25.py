"""Install an exact prebuilt LTX2.5 runtime as one stopped physical-GPU4 cell.

Plan only reads metadata/files. Stage may create one stopped owned container and
publish its immutable controller identity. It never builds/downloads, activates
or starts a model, changes API flags, accesses a database, or replaces old cells.
Human model/license approval is an operator prerequisite, never inferred from
public metadata. Hugging Face credentials are never mounted into this cell.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from infra.gpu import advanced_media as shared,two_a100 as ctl
from services.workers.media.native import conditioned_ltx_profile as profile

KEY='ltx25'
TEMPLATE='wan'
DIRECTORY=ROOT/'.data/conditioned-ltx25'
READINESS=ROOT/'.data/conditioned-ltx25-image-readiness.json'
DEFAULT_WEIGHTS=ROOT.parent/'.cache/tulshe-models/LTX-2.5-49b093a3'
ENTRYPOINT=['/opt/ltx/bin/python','-m','services.workers.media.native.conditioned_ltx_server']
COMMAND=['--profile-file','/run/profile.json','--root','/runtime','--port','18119']
WORKDIR='/app'
PYTHONPATH='/app:/opt/ltx-src/packages/ltx-core/src:/opt/ltx-src/packages/ltx-pipelines/src'
CPU_COMMAND=['/opt/ltx/bin/python','-c',"from services.workers.media.native.conditioned_ltx import native_package_check; from services.workers.media.native.conditioned_native_runtime import configure_cpu_threads; print(configure_cpu_threads()); print(native_package_check()); print('CPU_IMPORT_READY_NO_GPU_MODEL_LOAD_OR_INFERENCE')"]
LABEL='com.tulshe.ltx25-installer'
JOURNAL_SCHEMA='stopped-ltx25-install-v1'

def require(value, code):
    if not value: raise RuntimeError(code)
def digest(raw): return hashlib.sha256(raw).hexdigest()
def private_read(path, maximum=4 * 1024**2):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path, 'LTX_PRIVATE_PATH')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid() and before.st_nlink==1
                and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=maximum,'LTX_PRIVATE_FILE')
        raw=stream.read(maximum+1);after=os.fstat(stream.fileno());linked=path.lstat()
        fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
        require(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)
                ==tuple(getattr(linked,k)for k in fields) and len(raw)==before.st_size,'LTX_PRIVATE_FILE_CHANGED')
    return raw

def private_directory(path):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path,'LTX_PRIVATE_DIRECTORY')
    if not path.exists(): path.mkdir(mode=0o700)
    info=path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o700,'LTX_PRIVATE_DIRECTORY')
    return path

def new_file(path, raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    fd=os.open(Path(path).parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def strict_json(raw):
    def pairs(rows):
        value={}
        for key,item in rows:
            require(key not in value,'LTX_DUPLICATE_JSON_KEY');value[key]=item
        return value
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _x:(_ for _ in()).throw(ValueError('Nonfinite JSON')))


def runtime_source_digest():
    from services.workers.media.native.conditioned_ltx_runtime import source_digest
    return source_digest()


def readiness_record(raw):
    value=strict_json(raw)
    keys={'schema_version','image_id','base_image_id','source_digest','upstream_git','checkpoint_digest','cpu_package_ready'}
    require(type(value)is dict and set(value)==keys and value['schema_version']=='ltx25-image-readiness-v1','LTX_IMAGE_READINESS_SCHEMA')
    require(all(type(value[k])is str and re.fullmatch('sha256:[a-f0-9]{64}',value[k])for k in('image_id','base_image_id')),'LTX_IMAGE_READINESS_PIN')
    require(type(value['source_digest'])is str and re.fullmatch('[a-f0-9]{64}',value['source_digest'])
            and value['upstream_git']==profile.NATIVE_SOURCE_REVISION
            and value['checkpoint_digest']==profile.CHECKPOINT_DIGEST
            and value['cpu_package_ready']is True,'LTX_IMAGE_READINESS_PIN')
    return value


def launch_profile():
    return {'target':profile.TARGET,'model_path':'/models','source_path':'/opt/ltx-src',
            'checkpoint_digest':profile.CHECKPOINT_DIGEST,'enabled':True,'license_approved':True,
            'execution_approved':True,'component_files':dict(profile.COMPONENT_FILES)}


def configuration(token,ready):
    target={'enabled':False,'base_url':'http://127.0.0.1:18119','token_file':str(token),
            'target':profile.TARGET,'capability_id':profile.CAPABILITY_ID,'model_id':profile.MODEL_ID,
            'release_id':profile.RELEASE_ID,'upstream_revision':profile.UPSTREAM_REVISION,
            'checkpoint_digest':profile.CHECKPOINT_DIGEST,'runtime_image_digest':ready['image_id'],
            'adapter_digest':ready['source_digest'],'resource_pool_id':profile.RESOURCE_POOL_ID,
            'physical_device':4,'max_execution_seconds':profile.MAX_EXECUTION_SECONDS,
            'native_source_revision':profile.NATIVE_SOURCE_REVISION,
            'width':profile.WIDTH,'height':profile.HEIGHT,
            'frame_count':profile.FRAME_COUNT,'frame_rate':profile.FRAME_RATE}
    return {'schema_version':'1.0.0','targets':{profile.TARGET:target}}


def verify_checkpoint(path):
    """The gated model keeps its real access state; only exact approved bytes load."""
    path=Path(path)
    require(path.is_absolute()and path.resolve()==path and path.is_dir()and not path.is_symlink(),'LTX_MODEL_DIRECTORY')
    manifest_path=path/'snapshot-manifest.json'
    require(manifest_path.is_file()and not manifest_path.is_symlink(),'LTX_MODEL_MANIFEST')
    fd=os.open(manifest_path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
                and 0<before.st_size<=1024*1024,'LTX_MODEL_MANIFEST')
        raw=stream.read(1024*1024+1);after=os.fstat(stream.fileno());linked=manifest_path.lstat()
        fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
        require(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)
                ==tuple(getattr(linked,k)for k in fields)and len(raw)==before.st_size,'LTX_MODEL_MANIFEST_CHANGED')
    manifest=strict_json(raw)
    require(manifest==profile.snapshot_manifest(),'LTX_EXACT_MODEL_MANIFEST_REQUIRED')
    for item in profile.FILES:
        file=path/item['path'];require(file.resolve()==file and file.is_relative_to(path),'LTX_MODEL_FILE_SCOPE')
        fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb')as stream:
            before=os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
                    and before.st_size==item['size_bytes'],'LTX_EXACT_MODEL_FILE_REQUIRED')
            checksum=hashlib.file_digest(stream,'sha256').hexdigest()
            after=os.fstat(stream.fileno());linked=file.lstat();fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
            require(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)
                    ==tuple(getattr(linked,k)for k in fields)and checksum==item['sha256'],'LTX_MODEL_FILE_CHANGED')
    return manifest


def image_metadata(docker,ready):
    require(runtime_source_digest()==ready['source_digest'],'LTX_SOURCE_CHANGED_FROM_BUILT_IMAGE')
    metadata=docker.call('GET','/images/'+ready['image_id']+'/json')
    config=metadata.get('Config',{});labels=config.get('Labels')or{}
    require(metadata.get('Id')==ready['image_id']
            and labels.get('com.tulshe.ltx25.source_digest')==ready['source_digest']
            and labels.get('com.tulshe.ltx25.base_image')==ready['base_image_id']
            and labels.get('com.tulshe.ltx25.upstream_git')==profile.NATIVE_SOURCE_REVISION
            and config.get('Entrypoint')in(None,[])and config.get('Cmd')==CPU_COMMAND
            and config.get('WorkingDir')==WORKDIR,'LTX_PREBUILT_IMAGE_CHANGED')
    environment=config.get('Env')or[]
    require(type(environment)is list and all(type(item)is str and '='in item for item in environment)
            and len({item.split('=',1)[0]for item in environment})==len(environment)
            and config.get('Volumes')in(None,{}),'LTX_IMAGE_DEFAULTS_OR_VOLUMES_CHANGED')
    return metadata


def cell_body(template,checkpoint,token,owner,metadata,ready):
    require(os.getuid()!=0 and template['Config'].get('User')in{str(os.getuid()),f'{os.getuid()}:{os.getgid()}'},'LTX_NONROOT_OWNER_REQUIRED')
    body=ctl.creation_body(KEY,template)
    body.update(Image=ready['image_id'],User=template['Config']['User'],Entrypoint=list(ENTRYPOINT),
                Cmd=list(COMMAND),WorkingDir=WORKDIR,ExposedPorts={'18119/tcp':{}},Healthcheck={'Test':['NONE']})
    body.pop('Volumes',None);defaults=metadata['Config']
    body['ExposedPorts']={**(defaults.get('ExposedPorts')or{}),'18119/tcp':{}}
    body['Labels']={**(defaults.get('Labels')or{}),**body['Labels']}
    body['Labels'].pop(shared.OWNER_LABEL,None)
    body['Labels'].update({LABEL:owner,'com.tulshe.ltx25.source_digest':ready['source_digest'],
                          'com.tulshe.ltx25.base_image':ready['base_image_id'],
                          'com.tulshe.ltx25.upstream_git':profile.NATIVE_SOURCE_REVISION})
    inherited=dict(item.split('=',1)for item in template['Config'].get('Env',[])if '='in item)
    keep={'PATH','LD_LIBRARY_PATH','CUDA_HOME','CUDA_PATH','NVIDIA_REQUIRE_CUDA','LANG','LC_ALL','TZ'}
    env=dict(item.split('=',1)for item in defaults.get('Env',[])if '='in item)
    env.update({key:value for key,value in inherited.items()if key in keep})
    for key in env:
        if key.endswith('TOKEN_FILE')or key in{'HF_TOKEN','HUGGING_FACE_HUB_TOKEN'}:env[key]=''
    env.update(PYTHONPATH=PYTHONPATH,CUDA_VISIBLE_DEVICES='0',NVIDIA_VISIBLE_DEVICES='4',
        NVIDIA_DRIVER_CAPABILITIES='compute,utility',TULSHE_RUNTIME_IMAGE_DIGEST=ready['image_id'],
        TULSHE_CONDITIONED_TOKEN_FILE='/run/service.token',TULSHE_MEDIA_GPU_LOCK='/shared/gpu4.lock',
        TULSHE_GPU_PROFILE='two-a100',TULSHE_LTX_PHYSICAL_DEVICE='4',TULSHE_CONDITIONED_RESOURCE_POOL_ID='gpu-image',
        TULSHE_DECODE_MODE='broker',TULSHE_DECODE_BROKER_SOCKET='/broker/broker.sock',
        TULSHE_DECODE_BROKER_TOKEN_FILE='/broker/token',TULSHE_DECODE_RUNTIME_FILE='/run/decode-runtime.json',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',PYTHONDONTWRITEBYTECODE='1',
        OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',OPENBLAS_NUM_THREADS='1',BLIS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',
        TULSHE_TORCH_NUM_THREADS='4',TULSHE_TORCH_INTEROP_THREADS='2',
        TORCHINDUCTOR_COMPILE_THREADS='1',MAX_JOBS='2',TOKENIZERS_PARALLELISM='false',
        HOME='/runtime/home',HF_HOME='/runtime/hf',XDG_CACHE_HOME='/runtime/cache/xdg',
        TRITON_CACHE_DIR='/runtime/cache/triton',TORCHINDUCTOR_CACHE_DIR='/runtime/cache/inductor',
        TORCH_EXTENSIONS_DIR='/runtime/cache/torch_extensions')
    body['Env']=[key+'='+value for key,value in sorted(env.items())]
    borrowed={m['Destination']:m for m in template['Mounts']if m['Destination']in{'/broker','/run/decode-runtime.json'}}
    require(set(borrowed)=={'/broker','/run/decode-runtime.json'}and all(m['Type']=='bind'and m['RW']is False for m in borrowed.values()),'LTX_EXACT_TEMPLATE_DECODE_MOUNTS_REQUIRED')
    mounts={'/runtime':(str(DIRECTORY/'cell'),False),'/shared':(str(ctl.STATE/'devices/4'),False),
            '/models':(str(checkpoint),True),'/run/service.token':(str(token),True),
            '/run/profile.json':(str(DIRECTORY/'profile.json'),True)}
    mounts.update({destination:(m['Source'],True)for destination,m in borrowed.items()})
    host=body['HostConfig'];host.update(Memory=192*1024**3,MemorySwap=192*1024**3,NanoCpus=8*10**9,
                CpuPeriod=0,CpuQuota=0,PidsLimit=512,
                Binds=None,ReadonlyRootfs=True,Privileged=False,CapDrop=['ALL'],CapAdd=None,Devices=[],PortBindings={},
                RestartPolicy={'Name':'no','MaximumRetryCount':0},AutoRemove=False,ShmSize=4*1024**3,
                Tmpfs={'/tmp':'rw,nosuid,size=2g'})
    host['SecurityOpt']=list(dict.fromkeys([*host.get('SecurityOpt',[]),'no-new-privileges']))
    host['Mounts']=[{'Type':'bind','Source':source,'Target':target,'ReadOnly':readonly,
                    'BindOptions':{'Propagation':'rprivate'}}for target,(source,readonly)in mounts.items()]
    return body


def attest(row,body,owner,ready):
    require(row and row['Name']=='/'+ctl.CELLS[KEY].name and row['Image']==ready['image_id']
            and row['State']['Running']is False and row['Config'].get('Labels',{}).get(LABEL)==owner,'LTX_OWNED_STOPPED_IDENTITY_REQUIRED')
    for field in('User','Env','Cmd','Entrypoint','WorkingDir','Labels','Hostname','ExposedPorts'):
        require(row['Config'].get(field)==body.get(field),'LTX_CREATED_CONFIGURATION_CHANGED')
    expected={m['Target']:(m['Source'],not m['ReadOnly'])for m in body['HostConfig']['Mounts']}
    actual={m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']}
    require(len(row['Mounts'])==len(expected)and actual==expected and all(m['Type']=='bind'for m in row['Mounts']),'LTX_EXACT_MODEL_TOKEN_RUNTIME_MOUNTS_REQUIRED')
    for field in('Memory','MemorySwap','NanoCpus','CpuPeriod','CpuQuota','PidsLimit','ReadonlyRootfs','Privileged','CapDrop','CapAdd','Devices',
                 'PortBindings','RestartPolicy','AutoRemove','SecurityOpt','NetworkMode','DeviceRequests','ShmSize','Tmpfs'):
        require(row['HostConfig'].get(field)==body['HostConfig'].get(field),'LTX_CREATED_RESOURCE_OR_ISOLATION_CHANGED')
    record={'id':row['Id'],'image':ready['image_id'],'original_id':body['Labels']['com.tulshe.two-a100-original'],
            'original_name':ctl.CELLS[TEMPLATE].name,'assigned_device':4,'fingerprint':ctl.fingerprint(row)}
    ctl.attest_clone(KEY,row,record)
    return record


class Installer:
    def __init__(self,docker,weights_root=None,image_readiness=None):
        self.docker=docker
        self.checkpoint=Path(weights_root if weights_root is not None else DEFAULT_WEIGHTS).expanduser()
        require(self.checkpoint.is_absolute() and self.checkpoint.resolve()==self.checkpoint,'LTX_CANONICAL_MODEL_DIRECTORY')
        self.readiness_path=Path(image_readiness if image_readiness is not None else READINESS)
        self.readiness_raw=private_read(self.readiness_path,65536)
        self.readiness=readiness_record(self.readiness_raw)
        self.image=self.readiness['image_id'];self.source=self.readiness['source_digest']
        self.journal_path=DIRECTORY/'stage.json';self.last_journal=None

    def current_readiness(self):
        require(private_read(self.readiness_path,65536)==self.readiness_raw,'LTX_IMAGE_READINESS_CHANGED')
        require(readiness_record(self.readiness_raw)==self.readiness,'LTX_IMAGE_READINESS_CHANGED')

    def plan(self):
        self.current_readiness()
        require(KEY in ctl.OPTIONAL_CELLS and (ctl.CELLS[KEY].name,ctl.CELLS[KEY].device,ctl.CELLS[KEY].port,
            ctl.CELLS[KEY].upstream,ctl.CELLS[KEY].free_mib,ctl.CELLS[KEY].startup_seconds)
            ==('tulshe-conditioned-ltx25-gpu4',4,18119,18119,73728,1200),'LTX_REVIEWED_CONTROLLER_PROFILE_REQUIRED')
        deployment=ctl.applied(self.docker);ctl.layout();image_metadata(self.docker,self.readiness)
        require(TEMPLATE in deployment['cells'],'LTX_EXISTING_WAN_TEMPLATE_REQUIRED')
        template=self.docker.inspect(deployment['cells'][TEMPLATE]['id'])
        ctl.attest_clone(TEMPLATE,template,deployment['cells'][TEMPLATE])
        require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,'LTX_INTERNAL_TEMPLATE_NETWORK_REQUIRED')
        verify_checkpoint(self.checkpoint)
        return {'profile':KEY,'already_installed':KEY in deployment['cells'],'image':self.image,
                'source_digest':self.source,'base_image':self.readiness['base_image_id'],
                'checkpoint':str(self.checkpoint),'physical_gpu':4,'port':18119,
                'model_starts':0,'generation_calls':0,'build_calls':0}

    def save(self,journal):
        if self.last_journal is None:
            require(not self.journal_path.exists() and not self.journal_path.is_symlink(),'LTX_UNKNOWN_JOURNAL')
            new_file(self.journal_path,ctl.packed(journal)+b'\n')
        else:
            require(private_read(self.journal_path)==self.last_journal,'LTX_JOURNAL_CAS_CHANGED')
            ctl.private(self.journal_path,journal)
        self.last_journal=private_read(self.journal_path)

    def load(self):
        private_directory(DIRECTORY)
        if not self.journal_path.exists():
            require(not self.journal_path.is_symlink() and not list(DIRECTORY.iterdir()),'LTX_UNKNOWN_INSTALLER_STATE')
            journal={'schema_version':JOURNAL_SCHEMA,'profile':KEY,'image':self.image,'source_digest':self.source,
                     'readiness_sha256':digest(self.readiness_raw),
                     'owner':secrets.token_hex(16),'phase':'prepared','intents':{},'records':{},'token_sha256':None}
            self.save(journal)
        else:
            self.last_journal=private_read(self.journal_path);journal=strict_json(self.last_journal)
        require(type(journal)is dict and set(journal)<= {'schema_version','profile','image','source_digest','readiness_sha256','owner','phase',
            'intents','records','token_sha256','publication'} and set(journal)>={'schema_version','profile','image','source_digest','readiness_sha256',
            'owner','phase','intents','records','token_sha256'} and journal['schema_version']==JOURNAL_SCHEMA
            and journal['profile']==KEY and journal['image']==self.image and journal['source_digest']==self.source
            and journal['readiness_sha256']==digest(self.readiness_raw)
            and re.fullmatch('[a-f0-9]{32}',str(journal['owner'])) and type(journal['intents'])is dict
            and type(journal['records'])is dict and not set(journal['intents'])-{KEY} and not set(journal['records'])-{KEY}
            and type(journal['phase'])is str and journal['phase']in{'prepared','publication_prepared','published'}
            and(journal['token_sha256']is None or(type(journal['token_sha256'])is str
                 and re.fullmatch('[a-f0-9]{64}',journal['token_sha256']))), 'LTX_JOURNAL_SCOPE_CHANGED')
        if 'publication'in journal:
            publication=journal['publication']
            require(type(publication)is dict and set(publication)=={'old_applied_sha256','old_layout_sha256','new_applied','new_layout'}
                    and all(type(publication[k])is str and re.fullmatch('[a-f0-9]{64}',publication[k])
                            for k in('old_applied_sha256','old_layout_sha256'))
                    and type(publication['new_applied'])is dict and type(publication['new_layout'])is dict,
                    'LTX_PUBLICATION_JOURNAL_CHANGED')
        require(journal['phase']=='prepared' or 'publication'in journal,'LTX_MISSING_PUBLICATION_JOURNAL')
        require(set(p.name for p in DIRECTORY.iterdir())<={'stage.json','service.token','cell','runtime.json','profile.json'},'LTX_UNKNOWN_INSTALLER_ENTRY')
        return journal

    def token(self,journal):
        path=DIRECTORY/'service.token'
        if path.exists()or path.is_symlink():
            raw=private_read(path,4096)
            require(journal['token_sha256']==digest(raw),'LTX_TOKEN_CHANGED_OR_UNOWNED')
        else:
            require(not journal['intents'] and not journal['records'],'LTX_ORIGINAL_TOKEN_MISSING')
            raw=secrets.token_urlsafe(48).encode()+b'\n'
            journal['token_sha256']=digest(raw);self.save(journal)
            new_file(path,raw)
        value=raw.decode('ascii').strip()
        require(32<=len(value)<=4096 and all(33<=ord(c)<=126 for c in value),'LTX_PRIVATE_TOKEN_INVALID')
        return path

    def runtime(self):
        runtime=private_directory(DIRECTORY/'cell')
        for relative in ('requests','home','hf','cache','cache/xdg','cache/triton','cache/inductor','cache/torch_extensions'):
            private_directory(runtime/relative)

    def config(self,token):
        for filename,value in [('profile.json',launch_profile()),('runtime.json',configuration(token,self.readiness))]:
            path=DIRECTORY/filename
            if path.exists()or path.is_symlink():require(strict_json(private_read(path))==value,'LTX_DISABLED_CONFIGURATION_CHANGED')
            else:new_file(path,ctl.packed(value)+b'\n')

    def resume_publication(self,journal,record):
        """Finish only a recognized byte-exact prefix of the frozen publication."""
        publication=journal['publication']
        new_layout=ctl.packed(publication['new_layout'])+b'\n'
        new_applied=ctl.packed(publication['new_applied'])+b'\n'
        require(publication['new_applied'].get('cells',{}).get(KEY)==record
                and KEY in publication['new_layout'].get('groups',{}).get('4',[])
                and publication['new_applied'].get('layout_sha256')==digest(new_layout),
                'LTX_PREPARED_PUBLICATION_BINDING_CHANGED')
        layout_path,applied_path=ctl.LAYOUT,ctl.STATE/'applied.json'
        current_layout,current_applied=layout_path.read_bytes(),applied_path.read_bytes()
        layout_old=digest(current_layout)==publication['old_layout_sha256']
        applied_old=digest(current_applied)==publication['old_applied_sha256']
        layout_new=current_layout==new_layout;applied_new=current_applied==new_applied
        require((layout_old and applied_old)or(layout_new and applied_old)or(layout_new and applied_new),
                'LTX_PREPARED_PUBLICATION_STATE_CHANGED')
        require(private_read(self.journal_path)==self.last_journal,'LTX_JOURNAL_CAS_CHANGED')
        if not layout_new:
            require(layout_path.read_bytes()==current_layout and applied_path.read_bytes()==current_applied,
                    'LTX_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(layout_path,publication['new_layout'])
        if not applied_new:
            require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==current_applied,
                    'LTX_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(applied_path,publication['new_applied'])
        require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==new_applied,
                'LTX_PREPARED_PUBLICATION_STATE_CHANGED')
        ctl.layout();ctl.applied(self.docker)
        journal['phase']='published';self.save(journal)

    def stage(self):
        with ctl.exclusive():
            proposed=self.plan();before=shared.inventory(self.docker);deployed=ctl.applied(self.docker)
            template=self.docker.inspect(deployed['cells'][TEMPLATE]['id'])
            existing=self.docker.inspect(ctl.CELLS[KEY].name)
            require(not existing or self.journal_path.exists(),'LTX_UNKNOWN_CANONICAL_NAME')
            journal=self.load();token=self.token(journal);self.runtime();self.config(token)
            self.current_readiness();metadata=image_metadata(self.docker,self.readiness)
            body=cell_body(template,self.checkpoint,token,journal['owner'],metadata,self.readiness)
            intent={'body':body,'body_sha256':digest(ctl.packed(body)),'token_sha256':journal['token_sha256']}
            require(not journal['intents']or journal['intents'].get(KEY)==intent,'LTX_ORIGINAL_CREATE_INTENT_CHANGED')
            require(not existing or KEY in journal['intents'],'LTX_UNOWNED_CANONICAL_NAME')
            if proposed['already_installed']:
                require(KEY in journal['records'] and existing and deployed['cells'][KEY]==journal['records'][KEY],
                        'LTX_INSTALLED_OWNER_JOURNAL_REQUIRED')
            journal['intents'][KEY]=intent;self.save(journal)
            new_ids=[]
            if existing is None:
                require(KEY not in journal['records'],'LTX_RECORDED_CELL_MISSING')
                try:created=self.docker.create(ctl.CELLS[KEY].name,body)
                except Exception:
                    observed=self.docker.inspect(ctl.CELLS[KEY].name)
                    if observed:
                        journal['records'][KEY]=attest(observed,body,journal['owner'],self.readiness);self.save(journal)
                    raise
                existing=self.docker.inspect(created);new_ids.append(created)
            record=attest(existing,body,journal['owner'],self.readiness)
            require(KEY not in journal['records']or journal['records'][KEY]==record,'LTX_ORIGINAL_STOPPED_IDENTITY_CHANGED')
            journal['records'][KEY]=record;self.save(journal);self.config(token)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            if journal['phase']=='publication_prepared':
                self.resume_publication(journal,record)
            elif proposed['already_installed']:
                require(journal['phase']=='published','LTX_UNFINISHED_INSTALLER_JOURNAL')
            else:
                require(private_read(self.journal_path)==self.last_journal,'LTX_JOURNAL_CAS_CHANGED')
                shared.publish(self.docker,{KEY:record},journal,self.journal_path)
                self.last_journal=private_read(self.journal_path)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            return {'already_installed':proposed['already_installed'],'installed_stopped':[record['id']],
                    'physical_gpu':4,'enabled':False,'model_starts':0,'generation_calls':0,'build_calls':0,
                    'api_flags_changed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','stage'])
    parser.add_argument('--weights-root',type=Path)
    parser.add_argument('--image-readiness',type=Path)
    args=parser.parse_args();docker=ctl.Docker()
    try:
        installer=Installer(docker,args.weights_root,args.image_readiness)
        print(json.dumps(installer.plan()if args.action=='plan'else installer.stage(),indent=2))
    finally:docker.client.close()


if __name__=='__main__':main()
