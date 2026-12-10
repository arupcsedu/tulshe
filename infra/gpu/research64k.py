"""Stage an explicit BF16 64K GPU0 cold cell without starting or qualifying it.

Uses the existing immutable BF16 image/checkpoint; never changes existing cells,
API flags, public authority, model downloads or inference. A separately staged
CPU-only tokenizer companion requires explicit operator start and proxy setup.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import advanced_media as shared, two_a100 as ctl
from services.workers import sglang64k_text as profile

KEY = 'research64k-bf16'
TEMPLATE = 'research'
DIRECTORY = ROOT / '.data/research64k-bf16'
IMAGE = profile.PINS['image_digest']
ENTRYPOINT = ['/opt/sglang/bin/python3']
FLAGS = ['--model-path','/models','--tokenizer-path','/models','--served-model-name','Qwen/Qwen3.8-27B',
    '--dtype','bfloat16','--context-length','65536','--max-running-requests','1','--mem-fraction-static','0.88',
    '--max-total-tokens','65536','--max-mamba-cache-size','1','--chunked-prefill-size','2048','--disable-radix-cache',
    '--host','0.0.0.0','--port','8000']
COMMAND = ['-m','services.workers.isolated_entrypoint','--target','sglang','--',*FLAGS]
SOURCE = profile.digest({'pins':profile.PINS,'command':COMMAND})
BASE = IMAGE
LABEL = 'com.tulshe.research64k-bf16-installer'
JOURNAL_SCHEMA = 'stopped-research64k-bf16-install-v1'


def require(value, code):
    if not value: raise RuntimeError(code)
def digest(raw): return hashlib.sha256(raw).hexdigest()
def strict_json(raw):
    def unique(rows):
        result={}
        for key,value in rows:
            require(key not in result,'TEXT64K_DUPLICATE_JSON_KEY');result[key]=value
        return result
    def constant(_):raise ValueError('TEXT64K_NONFINITE_JSON')
    return json.loads(raw,object_pairs_hook=unique,parse_constant=constant)
def private_read(path, maximum=4 * 1024**2):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path, 'TEXT64K_PRIVATE_PATH')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid() and before.st_nlink==1
                and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=maximum,'TEXT64K_PRIVATE_FILE')
        raw=stream.read(maximum+1);after=os.fstat(stream.fileno());linked=path.lstat()
        fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
        require(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)
                ==tuple(getattr(linked,k)for k in fields) and len(raw)==before.st_size,'TEXT64K_PRIVATE_FILE_CHANGED')
    return raw

def private_directory(path):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path,'TEXT64K_PRIVATE_DIRECTORY')
    if not path.exists(): path.mkdir(mode=0o700)
    info=path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o700,'TEXT64K_PRIVATE_DIRECTORY')
    return path

def new_file(path, raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    fd=os.open(Path(path).parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def configuration(token):
    # Staging never mints public_text_profile or turns on the application flag.
    return {'enabled':False,**profile.PINS,'base_url':'http://127.0.0.1:18011',
        'tokenizer_base_url':'http://127.0.0.1:18012','max_input_tokens':63486,
        'max_output_tokens':2048,'context_window':65536,'reserved_context_tokens':2,
        'concurrency':1,'idle_timeout_seconds':120,'cache_mode':'disabled','health_path':'/health',
        'chat_template_kwargs':{'enable_thinking':False},'parser_settings':{}}


def image_metadata(docker):
    metadata=docker.call('GET','/images/'+IMAGE+'/json')
    defaults=metadata.get('Config',{})
    require(metadata.get('Id')==IMAGE and defaults.get('Volumes')in(None,{}),'TEXT64K_PREBUILT_IMAGE_CHANGED')
    environment=defaults.get('Env')or[]
    require(type(environment)is list and all(type(item)is str and '='in item for item in environment)
        and len({item.split('=',1)[0]for item in environment})==len(environment),'TEXT64K_IMAGE_ENV_CHANGED')
    return metadata


def cell_body(template,checkpoint,token,owner,metadata):
    require(os.getuid()==1006 and template['Config'].get('User')in{'1006','1006:1006'},'TEXT64K_NONROOT_OWNER_1006_REQUIRED')
    canonical=list(COMMAND)
    canonical[canonical.index('--context-length')+1]='32768'
    canonical[canonical.index('--max-total-tokens')+1]='32768'
    require(template['Image']==IMAGE and template['Config'].get('Entrypoint')==ENTRYPOINT
        and template['Config'].get('Cmd')==canonical,'TEXT64K_EXACT_BF16_TEMPLATE_REQUIRED')
    body=ctl.creation_body(KEY,template)
    body.update(Image=IMAGE,Entrypoint=list(ENTRYPOINT),Cmd=list(COMMAND),Healthcheck={'Test':['NONE']})
    body.pop('Volumes',None)
    body['ExposedPorts']=deepcopy(metadata['Config'].get('ExposedPorts')or{})
    body['Labels']={**(metadata['Config'].get('Labels')or{}),**body['Labels'],LABEL:owner}
    env=dict(item.split('=',1)for item in(metadata['Config'].get('Env')or[]))
    env.update(dict(item.split('=',1)for item in body['Env']))
    require(not env.get('SGLANG_FORCE_FP8_MARLIN'),'TEXT64K_FP8_OVERRIDE_REFUSED')
    for key in env:
        if key.endswith('TOKEN_FILE'):env[key]=''
    env.update(TULSHE_CELL_TOKEN_FILE='/run/cell.token',NVIDIA_VISIBLE_DEVICES='0',CUDA_VISIBLE_DEVICES='0',
        TULSHE_DEVICE_LOCK='/shared/gpu0.lock',SGLANG_ENABLE_HEALTH_ENDPOINT_GENERATION='0',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1')
    body['Env']=[key+'='+value for key,value in sorted(env.items())]
    mounts={'/models':(str(checkpoint),True),'/runtime':(str(DIRECTORY/'cell'),False),
        '/shared':(str(ctl.STATE/'devices/0'),False),'/run/cell.token':(str(token),True)}
    host=body['HostConfig'];host['Binds']=None
    host['Mounts']=[{'Type':'bind','Source':source,'Target':target,'ReadOnly':readonly,
        'BindOptions':{'Propagation':'rprivate'}}for target,(source,readonly)in mounts.items()]
    return body


def attest(row, body, owner):
    require(row and row['Name']=='/'+ctl.CELLS[KEY].name and row['Image']==IMAGE
            and row['State']['Running']is False and row['Config'].get('Labels',{}).get(LABEL)==owner,
            'TEXT64K_OWNED_STOPPED_IDENTITY_REQUIRED')
    for field in ('User','Env','Cmd','Entrypoint','WorkingDir','Labels','Hostname','ExposedPorts'):
        actual,expected=row['Config'].get(field),body.get(field)
        # Docker omits an empty ExposedPorts object after create. This accepts
        # only that representation, without changing the frozen create body.
        empty_ports=field=='ExposedPorts'and expected=={}and actual is None
        require(actual==expected or empty_ports,'TEXT64K_CREATED_CONFIGURATION_CHANGED')
    expected={m['Target']:(m['Source'],not m['ReadOnly'])for m in body['HostConfig']['Mounts']}
    actual={m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']}
    require(len(row['Mounts'])==len(expected) and actual==expected and all(m['Type']=='bind'for m in row['Mounts']),
            'TEXT64K_EXACT_MODEL_TOKEN_RUNTIME_MOUNTS_REQUIRED')
    for field in ('Memory','MemorySwap','PidsLimit','ReadonlyRootfs','Privileged','CapDrop','CapAdd','Devices',
                  'PortBindings','RestartPolicy','AutoRemove','SecurityOpt','NetworkMode','DeviceRequests'):
        require(row['HostConfig'].get(field)==body['HostConfig'].get(field),'TEXT64K_CREATED_RESOURCE_OR_ISOLATION_CHANGED')
    record={'id':row['Id'],'image':IMAGE,'original_id':body['Labels']['com.tulshe.two-a100-original'],
            'original_name':ctl.CELLS[TEMPLATE].name,'assigned_device':0,'fingerprint':ctl.fingerprint(row)}
    ctl.attest_clone(KEY,row,record)
    return record


class Installer:
    def __init__(self,docker,cache_root=None):
        self.docker=docker
        self.cache_root=Path(cache_root if cache_root else ROOT.parent/'.cache/tulshe-models').expanduser().resolve()
        self.spec={'kind':'text','model_id':profile.PINS['model_id'],'revision':profile.PINS['upstream_revision'],
                   'license':'apache-2.0','checkpoint_digest':profile.PINS['checkpoint_digest']}
        self.checkpoint=self.cache_root/profile.PINS['model_id'].rsplit('/',1)[-1]/profile.PINS['upstream_revision']
        self.journal_path=DIRECTORY/'stage.json'
        self.last_journal=None

    def plan(self):
        require(KEY in ctl.OPTIONAL_CELLS and (ctl.CELLS[KEY].name,ctl.CELLS[KEY].device,ctl.CELLS[KEY].port,
            ctl.CELLS[KEY].upstream,ctl.CELLS[KEY].free_mib)==('tulshe-research64k-bf16-gpu0',0,18011,8000,75776),
            'TEXT64K_REVIEWED_CONTROLLER_PROFILE_REQUIRED')
        deployment=ctl.applied(self.docker);ctl.layout();image_metadata(self.docker)
        require(TEMPLATE in deployment['cells'],'TEXT64K_EXISTING_REFERENCE_TEMPLATE_REQUIRED')
        template=self.docker.inspect(deployment['cells'][TEMPLATE]['id'])
        ctl.attest_clone(TEMPLATE,template,deployment['cells'][TEMPLATE])
        require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,'TEXT64K_INTERNAL_TEMPLATE_NETWORK_REQUIRED')
        shared.verify_snapshot(self.checkpoint,self.spec)
        cell_body(template,self.checkpoint,DIRECTORY/'service.token','0'*32,image_metadata(self.docker))
        return {'profile':KEY,'already_installed':KEY in deployment['cells'],'image':IMAGE,
                'source_digest':SOURCE,'base_image':BASE,'checkpoint':str(self.checkpoint),
                'physical_gpu':0,'port':18011,'model_starts':0,'generation_calls':0,'build_calls':0}

    def save(self,journal):
        if self.last_journal is None:
            require(not self.journal_path.exists() and not self.journal_path.is_symlink(),'TEXT64K_UNKNOWN_JOURNAL')
            new_file(self.journal_path,ctl.packed(journal)+b'\n')
        else:
            require(private_read(self.journal_path)==self.last_journal,'TEXT64K_JOURNAL_CAS_CHANGED')
            ctl.private(self.journal_path,journal)
        self.last_journal=private_read(self.journal_path)

    def load(self):
        private_directory(DIRECTORY)
        if not self.journal_path.exists():
            require(not self.journal_path.is_symlink() and not list(DIRECTORY.iterdir()),'TEXT64K_UNKNOWN_INSTALLER_STATE')
            journal={'schema_version':JOURNAL_SCHEMA,'profile':KEY,'image':IMAGE,'source_digest':SOURCE,
                     'owner':secrets.token_hex(16),'phase':'prepared','intents':{},'records':{},'token_sha256':None}
            self.save(journal)
        else:
            self.last_journal=private_read(self.journal_path);journal=strict_json(self.last_journal)
        require(type(journal)is dict and set(journal)<= {'schema_version','profile','image','source_digest','owner','phase',
            'intents','records','token_sha256','publication'} and set(journal)>={'schema_version','profile','image','source_digest',
            'owner','phase','intents','records','token_sha256'} and journal['schema_version']==JOURNAL_SCHEMA
            and journal['profile']==KEY and journal['image']==IMAGE and journal['source_digest']==SOURCE
            and re.fullmatch('[a-f0-9]{32}',str(journal['owner'])) and type(journal['intents'])is dict
            and type(journal['records'])is dict and not set(journal['intents'])-{KEY} and not set(journal['records'])-{KEY}
            and type(journal['phase'])is str and journal['phase']in{'prepared','publication_prepared','published'}
            and(journal['token_sha256']is None or(type(journal['token_sha256'])is str
                 and re.fullmatch('[a-f0-9]{64}',journal['token_sha256']))), 'TEXT64K_JOURNAL_SCOPE_CHANGED')
        if 'publication'in journal:
            publication=journal['publication']
            require(type(publication)is dict and set(publication)=={'old_applied_sha256','old_layout_sha256','new_applied','new_layout'}
                    and all(type(publication[k])is str and re.fullmatch('[a-f0-9]{64}',publication[k])
                            for k in('old_applied_sha256','old_layout_sha256'))
                    and type(publication['new_applied'])is dict and type(publication['new_layout'])is dict,
                    'TEXT64K_PUBLICATION_JOURNAL_CHANGED')
        require(journal['phase']=='prepared' or 'publication'in journal,'TEXT64K_MISSING_PUBLICATION_JOURNAL')
        require(set(p.name for p in DIRECTORY.iterdir())<={'stage.json','service.token','cell','runtime.json','tokenizer'},'TEXT64K_UNKNOWN_INSTALLER_ENTRY')
        return journal

    def token(self,journal):
        path=DIRECTORY/'service.token'
        if path.exists()or path.is_symlink():
            raw=private_read(path,4096)
            require(journal['token_sha256']==digest(raw),'TEXT64K_TOKEN_CHANGED_OR_UNOWNED')
        else:
            require(not journal['intents'] and not journal['records'],'TEXT64K_ORIGINAL_TOKEN_MISSING')
            raw=secrets.token_urlsafe(48).encode()+b'\n'
            journal['token_sha256']=digest(raw);self.save(journal)
            new_file(path,raw)
        value=raw.decode('ascii').strip()
        require(32<=len(value)<=4096 and all(33<=ord(c)<=126 for c in value),'TEXT64K_PRIVATE_TOKEN_INVALID')
        return path

    def runtime(self):
        runtime=private_directory(DIRECTORY/'cell')
        for relative in ('requests','home','hf','cache','cache/xdg','cache/triton','cache/inductor'):
            private_directory(runtime/relative)

    def config(self,token):
        path=DIRECTORY/'runtime.json';value=configuration(token)
        if path.exists()or path.is_symlink():require(strict_json(private_read(path))==value,'TEXT64K_DISABLED_CONFIGURATION_CHANGED')
        else:new_file(path,ctl.packed(value)+b'\n')

    def resume_publication(self,journal,record):
        """Finish only a recognized byte-exact prefix of the frozen publication."""
        publication=journal['publication']
        new_layout=ctl.packed(publication['new_layout'])+b'\n'
        new_applied=ctl.packed(publication['new_applied'])+b'\n'
        require(publication['new_applied'].get('cells',{}).get(KEY)==record
                and KEY in publication['new_layout'].get('groups',{}).get('0',[])
                and publication['new_applied'].get('layout_sha256')==digest(new_layout),
                'TEXT64K_PREPARED_PUBLICATION_BINDING_CHANGED')
        layout_path,applied_path=ctl.LAYOUT,ctl.STATE/'applied.json'
        current_layout,current_applied=layout_path.read_bytes(),applied_path.read_bytes()
        layout_old=digest(current_layout)==publication['old_layout_sha256']
        applied_old=digest(current_applied)==publication['old_applied_sha256']
        layout_new=current_layout==new_layout;applied_new=current_applied==new_applied
        require((layout_old and applied_old)or(layout_new and applied_old)or(layout_new and applied_new),
                'TEXT64K_PREPARED_PUBLICATION_STATE_CHANGED')
        require(private_read(self.journal_path)==self.last_journal,'TEXT64K_JOURNAL_CAS_CHANGED')
        if not layout_new:
            require(layout_path.read_bytes()==current_layout and applied_path.read_bytes()==current_applied,
                    'TEXT64K_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(layout_path,publication['new_layout'])
        if not applied_new:
            require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==current_applied,
                    'TEXT64K_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(applied_path,publication['new_applied'])
        require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==new_applied,
                'TEXT64K_PREPARED_PUBLICATION_STATE_CHANGED')
        ctl.layout();ctl.applied(self.docker)
        journal['phase']='published';self.save(journal)

    def stage(self):
        with ctl.exclusive():
            proposed=self.plan();before=shared.inventory(self.docker);deployed=ctl.applied(self.docker)
            template=self.docker.inspect(deployed['cells'][TEMPLATE]['id'])
            existing=self.docker.inspect(ctl.CELLS[KEY].name)
            require(not existing or self.journal_path.exists(),'TEXT64K_UNKNOWN_CANONICAL_NAME')
            journal=self.load();token=self.token(journal);self.runtime()
            metadata=image_metadata(self.docker)
            body=cell_body(template,self.checkpoint,token,journal['owner'],metadata)
            intent={'body':body,'body_sha256':digest(ctl.packed(body)),'token_sha256':journal['token_sha256']}
            require(not journal['intents']or journal['intents'].get(KEY)==intent,'TEXT64K_ORIGINAL_CREATE_INTENT_CHANGED')
            require(not existing or KEY in journal['intents'],'TEXT64K_UNOWNED_CANONICAL_NAME')
            if proposed['already_installed']:
                require(KEY in journal['records'] and existing and deployed['cells'][KEY]==journal['records'][KEY],
                        'TEXT64K_INSTALLED_OWNER_JOURNAL_REQUIRED')
            journal['intents'][KEY]=intent;self.save(journal)
            new_ids=[]
            if existing is None:
                require(KEY not in journal['records'],'TEXT64K_RECORDED_CELL_MISSING')
                try:created=self.docker.create(ctl.CELLS[KEY].name,body)
                except Exception:
                    observed=self.docker.inspect(ctl.CELLS[KEY].name)
                    if observed:
                        journal['records'][KEY]=attest(observed,body,journal['owner']);self.save(journal)
                    raise
                existing=self.docker.inspect(created);new_ids.append(created)
            record=attest(existing,body,journal['owner'])
            require(KEY not in journal['records']or journal['records'][KEY]==record,'TEXT64K_ORIGINAL_STOPPED_IDENTITY_CHANGED')
            journal['records'][KEY]=record;self.save(journal);self.config(token)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            if journal['phase']=='publication_prepared':
                self.resume_publication(journal,record)
            elif proposed['already_installed']:
                require(journal['phase']=='published','TEXT64K_UNFINISHED_INSTALLER_JOURNAL')
            else:
                require(private_read(self.journal_path)==self.last_journal,'TEXT64K_JOURNAL_CAS_CHANGED')
                shared.publish(self.docker,{KEY:record},journal,self.journal_path)
                self.last_journal=private_read(self.journal_path)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            return {'already_installed':proposed['already_installed'],'installed_stopped':[record['id']],
                    'physical_gpu':0,'enabled':False,'model_starts':0,'generation_calls':0,'build_calls':0,
                    'api_flags_changed':False}


TOKENIZER_NAME='tulshe-research64k-bf16-tokenizer'
TOKENIZER_COMMAND=['-m','services.workers.text_tokenizer','--model-path','/models','--port','18012',
    '--model-id','Qwen/Qwen3.8-27B','--context-window','65536','--max-message-characters','262144']


def tokenizer_body(template,owner):
    body=deepcopy(template)
    body.update(Hostname=TOKENIZER_NAME,Entrypoint=list(ENTRYPOINT),Cmd=list(TOKENIZER_COMMAND),
        ExposedPorts={'18012/tcp':{}},Healthcheck={'Test':['NONE']})
    # CPU companion shares only this new profile's readonly weights and key.
    body['Labels']={LABEL:owner,'com.tulshe.research64k-bf16-role':'tokenizer'}
    env=dict(item.split('=',1)for item in body['Env'])
    env.update(CUDA_VISIBLE_DEVICES='',NVIDIA_VISIBLE_DEVICES='void',TULSHE_CELL_TOKEN_FILE='',
        TULSHE_DEVICE_LOCK='',TULSHE_TOKENIZER_TOKEN_FILE='/run/cell.token',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    body['Env']=[key+'='+value for key,value in sorted(env.items())]
    host=body['HostConfig']
    host.update(DeviceRequests=[],Devices=[],Runtime='runc',Memory=4*1024**3,MemorySwap=4*1024**3,
        NanoCpus=2000000000,PidsLimit=256,ShmSize=64*1024**2)
    host['Mounts']=[m for m in host['Mounts']if m['Target']!='/shared']
    for mount in host['Mounts']:
        if mount['Target']=='/runtime':mount['Source']=str(DIRECTORY/'tokenizer/cell')
    network=host['NetworkMode']
    body['NetworkingConfig']={'EndpointsConfig':{network:{'Aliases':[TOKENIZER_NAME]}}}
    return body


def attest_tokenizer(row,body,owner,*,image_labels):
    require(row and row['Name']=='/'+TOKENIZER_NAME and row['Image']==IMAGE
        and row['State']['Running']is False and row['Config'].get('Labels',{}).get(LABEL)==owner,
        'TEXT64K_EXACT_STOPPED_TOKENIZER_REQUIRED')
    for field in ('User','Env','Cmd','Entrypoint','WorkingDir','Labels','Hostname','ExposedPorts'):
        # Docker merges immutable image defaults with explicit create labels.
        # Keep the original body untouched; arbitrary additional labels fail.
        expected={**image_labels,**body['Labels']}if field=='Labels'else body.get(field)
        require(row['Config'].get(field)==expected,'TEXT64K_TOKENIZER_CONFIGURATION_CHANGED')
    expected={m['Target']:(m['Source'],not m['ReadOnly'])for m in body['HostConfig']['Mounts']}
    actual={m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']}
    require(len(row['Mounts'])==len(expected)and actual==expected,'TEXT64K_TOKENIZER_MOUNTS_CHANGED')
    for field in ('DeviceRequests','Devices','Runtime','Memory','MemorySwap','NanoCpus','PidsLimit','ShmSize',
            'ReadonlyRootfs','Privileged','CapDrop','CapAdd','SecurityOpt','PortBindings','NetworkMode','RestartPolicy','AutoRemove'):
        require(row['HostConfig'].get(field)==body['HostConfig'].get(field),'TEXT64K_CPU_TOKENIZER_ISOLATION_CHANGED')
    return {'id':row['Id'],'image':IMAGE,'fingerprint':ctl.fingerprint(row)}


def stage_tokenizer(installer,*,plan_only=False,fresh=False):
    """One separately journaled stopped CPU create; never starts or opens a port.

    A lost acknowledgment is reconciled only against the original frozen name,
    body and owner. An absent original create after uncertainty is not replayed.
    """
    with ctl.exclusive():
        deployment=ctl.applied(installer.docker)
        require(KEY in deployment['cells'],'TEXT64K_STAGE_GPU_CELL_FIRST')
        installed=installer.docker.inspect(deployment['cells'][KEY]['id'])
        ctl.attest_clone(KEY,installed,deployment['cells'][KEY])
        require(not fresh or installed['State']['Running']is False,'TEXT64K_STAGE_FRESH_COMPANION_BEFORE_GPU_START')
        models=[m for m in installed['Mounts']if m['Destination']=='/models']
        require(len(models)==1 and models[0]['Type']=='bind'and models[0]['RW']is False,
            'TEXT64K_EXACT_INSTALLED_READONLY_MODEL_REQUIRED')
        installed_checkpoint=Path(models[0]['Source'])
        if not fresh:require(installed_checkpoint==installer.checkpoint,'TEXT64K_TOKENIZER_CHECKPOINT_SUBSTITUTION_REFUSED')
        shared.verify_snapshot(installed_checkpoint,installer.spec)
        metadata=image_metadata(installer.docker)
        image_labels=metadata['Config'].get('Labels')or{}
        require(type(image_labels)is dict and all(type(k)is type(v)is str for k,v in image_labels.items()),
            'TEXT64K_IMMUTABLE_IMAGE_LABELS_REQUIRED')
        if fresh:
            # Exact frozen V2 plan, original controller nonce and every prepared
            # path/source/model pin are re-attested; no installed cell is adopted.
            from tools import native_host, native_bootstrap
            plan,applied=native_host.native_authority(installer.docker,ctl,stopped=True)
            require(set(plan['cells'])==ctl.REBUILD_V2_CELLS and applied['cells'][KEY]==deployment['cells'][KEY],
                'TEXT64K_EXACT_FRESH_V2_AUTHORITY_REQUIRED')
            sources=[m for m in installed['Mounts']if m['Destination']=='/run/cell.token'and not m['RW']]
            require(len(sources)==1,'TEXT64K_EXACT_FRESH_TOKEN_MOUNT_REQUIRED')
            token=Path(sources[0]['Source'])
            journal={'owner':plan['nonce'],'token_sha256':digest(private_read(token))}
            authority_sha=native_bootstrap.digest(native_host.store()/'plan.json')
            template=ctl.creation_body(KEY,installed)
            body=tokenizer_body(template,journal['owner'])
        else:
            authority=private_read(installer.journal_path);journal=strict_json(authority)
            require(journal['phase']=='published'and journal['profile']==KEY,'TEXT64K_PUBLISHED_GPU_OWNER_REQUIRED')
            token=DIRECTORY/'service.token'
            require(digest(private_read(token))==journal['token_sha256'],'TEXT64K_COMPANION_TOKEN_CHANGED')
            authority_sha=digest(authority)
            template=installer.docker.inspect(deployment['cells'][TEMPLATE]['id'])
            body=tokenizer_body(cell_body(template,installer.checkpoint,token,journal['owner'],metadata),journal['owner'])
        body_sha=digest(ctl.packed(body));folder=DIRECTORY/'tokenizer';path=folder/'stage.json'
        if plan_only:return {'name':TOKENIZER_NAME,'image':IMAGE,'body_sha256':body_sha,'create_body':body,
            'model_starts':0,'generation_calls':0,'physical_devices':[]}
        before=shared.inventory(installer.docker)
        if fresh:
            private_directory(DIRECTORY)
            require({item.name for item in DIRECTORY.iterdir()}<={'tokenizer'},'TEXT64K_FRESH_COMPANION_INSTALL_HISTORY_REFUSED')
        private_directory(folder)
        require({item.name for item in folder.iterdir()}<={'stage.json','cell'},'TEXT64K_UNKNOWN_TOKENIZER_ENTRY')
        if path.exists():
            raw=private_read(path);state=strict_json(raw)
            require(set(state)=={'schema_version','owner','body_sha256','token_sha256','authority_sha256','record'}
                and state['schema_version']=='stopped-text64k-cpu-tokenizer-v1'and state['owner']==journal['owner']
                and state['body_sha256']==body_sha and state['token_sha256']==journal['token_sha256']
                and state['authority_sha256']==authority_sha,
                'TEXT64K_ORIGINAL_TOKENIZER_INTENT_CHANGED')
        else:
            require(not path.is_symlink()and not list(folder.iterdir())and installer.docker.inspect(TOKENIZER_NAME)is None,
                'TEXT64K_UNKNOWN_TOKENIZER_HISTORY')
            private_directory(folder/'cell')
            state={'schema_version':'stopped-text64k-cpu-tokenizer-v1','owner':journal['owner'],
                'body_sha256':body_sha,'token_sha256':journal['token_sha256'],'authority_sha256':authority_sha,'record':None}
            raw=ctl.packed(state)+b'\n';new_file(path,raw)
            try:installer.docker.create(TOKENIZER_NAME,body)
            except Exception:
                # Preserve the original intent even if Docker created the cell.
                raise
        observed=installer.docker.inspect(TOKENIZER_NAME)
        require(observed is not None,'TEXT64K_TOKENIZER_CREATE_UNCERTAIN_NO_REPLAY')
        record=attest_tokenizer(observed,body,journal['owner'],image_labels=image_labels)
        require(state['record']in(None,record),'TEXT64K_TOKENIZER_ORIGINAL_IDENTITY_CHANGED')
        require(private_read(path)==raw,'TEXT64K_TOKENIZER_JOURNAL_CAS_CHANGED')
        if state['record']is None:ctl.private(path,{**state,'record':record})
        # Only the new exact CPU container may be added to the inventory.
        added=[record['id']]if record['id']not in before else[]
        shared.assert_preserved(before,shared.inventory(installer.docker),added)
        return {'installed_stopped':[record['id']],'physical_devices':[],'model_starts':0,
            'generation_calls':0,'api_flags_changed':False,'loopback_proxy_started':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','stage','tokenizer-plan','stage-tokenizer','fresh-tokenizer-plan','stage-fresh-tokenizer']);parser.add_argument('--cache-root',type=Path)
    args=parser.parse_args();docker=ctl.Docker()
    try:
        installer=Installer(docker,args.cache_root)
        if args.action in{'tokenizer-plan','stage-tokenizer','fresh-tokenizer-plan','stage-fresh-tokenizer'}:
            result=stage_tokenizer(installer,plan_only=args.action.endswith('tokenizer-plan'),fresh='fresh' in args.action)
        else:result=installer.plan()if args.action=='plan'else installer.stage()
        print(json.dumps(result,indent=2))
    finally:docker.client.close()


if __name__=='__main__':main()
