"""Install the reviewed pair-reference image as one stopped GPU0 cold cell.

No build, checkpoint download, model/GPU call, start/stop/remove/rename, proxy,
feature activation, database access or existing single-reference mutation occurs.
Only an exact prebuilt image and approved existing FLUX snapshot are accepted.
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
from services.workers.image import pair_reference as pair

KEY = 'image-pair'
TEMPLATE = 'image-reference'
DIRECTORY = ROOT / '.data/image-pair-v3'
IMAGE = 'sha256:d817a69f15570b207ebb70bf7d5d774b5c78183475191cdf89f6b0e0b48e055f'
SOURCE = 'd7bb19aba7c3c2f2e48ba2bb3514c22a9328f7e75f385c128ea2541f5522f3a4'
BASE = 'sha256:0d46f53ab7932d57451e825ad2c348de0583671196fb8d53597f3da8419971f6'
ENTRYPOINT = ['python3', '-m', 'services.workers.image.pair_server']
COMMAND = ['--model-path', '/models/flux-klein', '--root', '/runtime/requests', '--port', '18118']
LABEL = 'com.tulshe.image-pair-installer'
JOURNAL_SCHEMA = 'stopped-image-pair-install-v1'


def require(value, code):
    if not value: raise RuntimeError(code)
def digest(raw): return hashlib.sha256(raw).hexdigest()
def private_read(path, maximum=4 * 1024**2):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path, 'PAIR_PRIVATE_PATH')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid() and before.st_nlink==1
                and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=maximum,'PAIR_PRIVATE_FILE')
        raw=stream.read(maximum+1);after=os.fstat(stream.fileno());linked=path.lstat()
        fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
        require(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)
                ==tuple(getattr(linked,k)for k in fields) and len(raw)==before.st_size,'PAIR_PRIVATE_FILE_CHANGED')
    return raw

def private_directory(path):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path,'PAIR_PRIVATE_DIRECTORY')
    if not path.exists(): path.mkdir(mode=0o700)
    info=path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o700,'PAIR_PRIVATE_DIRECTORY')
    return path

def new_file(path, raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    fd=os.open(Path(path).parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def configuration(token):
    model=pair.MODELS[pair.BASE_CAPABILITY]
    return {'schema_version':'1.0.0','enabled':False,'base_url':'http://127.0.0.1:18118',
            'token_file':str(token),'capability_id':pair.CAPABILITY,'model_id':model['model_id'],
            'release_id':pair.RELEASE,'upstream_revision':model['revision'],
            'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':IMAGE,
            'conditioning_adapter_digest':SOURCE,'resource_pool_id':'gpu-image',
            'max_execution_seconds':pair.EXECUTION_SECONDS}


def image_metadata(docker):
    require(pair.source_digest()==SOURCE,'PAIR_SOURCE_CHANGED_FROM_BUILT_IMAGE')
    require(pair.PORT==18118 and pair.EXECUTION_SECONDS==180,'PAIR_EXECUTION_PROFILE_CHANGED')
    metadata=docker.call('GET','/images/'+IMAGE+'/json')
    config=metadata.get('Config',{});labels=config.get('Labels')or{}
    require(metadata.get('Id')==IMAGE and labels.get('com.tulshe.image-pair.source_digest')==SOURCE
            and labels.get('com.tulshe.image-pair.base_image')==BASE
            and config.get('Entrypoint')==ENTRYPOINT and config.get('Cmd')in(None,[])
            and config.get('WorkingDir')=='/opt/tulshe','PAIR_PREBUILT_IMAGE_CHANGED')
    environment=config.get('Env')or[]
    require(type(environment)is list and all(type(item)is str and '='in item for item in environment)
            and len({item.split('=',1)[0]for item in environment})==len(environment)
            and config.get('Volumes')in(None,{}), 'PAIR_IMAGE_DEFAULTS_OR_VOLUMES_CHANGED')
    return metadata


def cell_body(template, checkpoint, token, owner, metadata):
    require(os.getuid()==1006 and template['Config'].get('User') in {'1006','1006:1006'},'PAIR_NONROOT_OWNER_1006_REQUIRED')
    body=ctl.creation_body(KEY,template)
    body.update(Image=IMAGE,User=template['Config']['User'],Entrypoint=list(ENTRYPOINT),Cmd=list(COMMAND),
                WorkingDir='/opt/tulshe',ExposedPorts={'18118/tcp':{}},Healthcheck={'Test':['NONE']})
    body.pop('Volumes',None)
    defaults=metadata['Config']
    body['ExposedPorts']={**(defaults.get('ExposedPorts')or{}),'18118/tcp':{}}
    body['Labels']={**(defaults.get('Labels')or{}),**body['Labels']}
    body['Labels'].pop(shared.OWNER_LABEL,None)
    body['Labels'].update({LABEL:owner,'com.tulshe.image-pair.source_digest':SOURCE,
                          'com.tulshe.image-pair.base_image':BASE})
    inherited=dict(item.split('=',1)for item in template['Config'].get('Env',[])if '='in item)
    keep={'PATH','LD_LIBRARY_PATH','CUDA_HOME','CUDA_PATH','NVIDIA_REQUIRE_CUDA','LANG','LC_ALL','TZ'}
    env=dict(item.split('=',1)for item in defaults.get('Env',[])if '='in item)
    env.update({key:value for key,value in inherited.items()if key in keep})
    # Docker merges missing image ENV keys at create. Freeze every default,
    # blank legacy token selectors, then set only this cell's credential path.
    for key in env:
        if key.endswith('TOKEN_FILE'):env[key]=''
    env.update(PYTHONPATH='/opt/tulshe',CUDA_VISIBLE_DEVICES='0',NVIDIA_VISIBLE_DEVICES='0',
        NVIDIA_DRIVER_CAPABILITIES='compute,utility',TULSHE_IMAGE_RUNTIME_DIGEST=IMAGE,
        TULSHE_IMAGE_GPU_LOCK='/shared/gpu0.lock',TULSHE_IMAGE_TOKEN_FILE='/run/pair.token',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',PYTHONDONTWRITEBYTECODE='1',
        OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',BLIS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',
        TORCHINDUCTOR_COMPILE_THREADS='1',MAX_JOBS='2',TOKENIZERS_PARALLELISM='false',
        HOME='/runtime/home',HF_HOME='/runtime/hf',XDG_CACHE_HOME='/runtime/cache/xdg',
        TRITON_CACHE_DIR='/runtime/cache/triton',TORCHINDUCTOR_CACHE_DIR='/runtime/cache/inductor')
    body['Env']=[key+'='+value for key,value in sorted(env.items())]
    mounts={'/runtime':(str(DIRECTORY/'cell'),False),'/shared':(str(ctl.STATE/'devices/0'),False),
            '/models/flux-klein':(str(checkpoint),True),'/run/pair.token':(str(token),True)}
    host=body['HostConfig']
    host.update(Memory=64*1024**3,MemorySwap=64*1024**3,PidsLimit=512,Binds=None,
                ReadonlyRootfs=True,Privileged=False,CapDrop=['ALL'],CapAdd=None,Devices=[],PortBindings={},
                RestartPolicy={'Name':'no','MaximumRetryCount':0},AutoRemove=False)
    host['SecurityOpt']=list(dict.fromkeys([*host.get('SecurityOpt',[]),'no-new-privileges']))
    host['Mounts']=[{'Type':'bind','Source':source,'Target':target,'ReadOnly':readonly,
                    'BindOptions':{'Propagation':'rprivate'}}for target,(source,readonly)in mounts.items()]
    return body


def attest(row, body, owner):
    require(row and row['Name']=='/'+ctl.CELLS[KEY].name and row['Image']==IMAGE
            and row['State']['Running']is False and row['Config'].get('Labels',{}).get(LABEL)==owner,
            'PAIR_OWNED_STOPPED_IDENTITY_REQUIRED')
    for field in ('User','Env','Cmd','Entrypoint','WorkingDir','Labels','Hostname','ExposedPorts'):
        require(row['Config'].get(field)==body.get(field),'PAIR_CREATED_CONFIGURATION_CHANGED')
    expected={m['Target']:(m['Source'],not m['ReadOnly'])for m in body['HostConfig']['Mounts']}
    actual={m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']}
    require(len(row['Mounts'])==len(expected) and actual==expected and all(m['Type']=='bind'for m in row['Mounts']),
            'PAIR_EXACT_MODEL_TOKEN_RUNTIME_MOUNTS_REQUIRED')
    for field in ('Memory','MemorySwap','PidsLimit','ReadonlyRootfs','Privileged','CapDrop','CapAdd','Devices',
                  'PortBindings','RestartPolicy','AutoRemove','SecurityOpt','NetworkMode','DeviceRequests'):
        require(row['HostConfig'].get(field)==body['HostConfig'].get(field),'PAIR_CREATED_RESOURCE_OR_ISOLATION_CHANGED')
    record={'id':row['Id'],'image':IMAGE,'original_id':body['Labels']['com.tulshe.two-a100-original'],
            'original_name':ctl.CELLS[TEMPLATE].name,'assigned_device':0,'fingerprint':ctl.fingerprint(row)}
    ctl.attest_clone(KEY,row,record)
    return record


class Installer:
    def __init__(self,docker,cache_root=None):
        self.docker=docker
        self.cache_root=Path(cache_root if cache_root else ROOT.parent/'.cache/tulshe-models').expanduser().resolve()
        model=pair.MODELS[pair.BASE_CAPABILITY]
        self.spec={'kind':'image','model_id':model['model_id'],'revision':model['revision'],
                   'license':model['license'],'checkpoint_digest':model['checkpoint_digest']}
        self.checkpoint=self.cache_root/model['model_id'].rsplit('/',1)[-1]/model['revision']
        self.journal_path=DIRECTORY/'stage.json'
        self.last_journal=None

    def plan(self):
        require(KEY in ctl.OPTIONAL_CELLS and (ctl.CELLS[KEY].name,ctl.CELLS[KEY].device,ctl.CELLS[KEY].port,
            ctl.CELLS[KEY].upstream,ctl.CELLS[KEY].free_mib)==('tulshe-image-pair-gpu0',0,18118,18118,32768),
            'PAIR_REVIEWED_CONTROLLER_PROFILE_REQUIRED')
        deployment=ctl.applied(self.docker);ctl.layout();image_metadata(self.docker)
        require(TEMPLATE in deployment['cells'],'PAIR_EXISTING_REFERENCE_TEMPLATE_REQUIRED')
        template=self.docker.inspect(deployment['cells'][TEMPLATE]['id'])
        ctl.attest_clone(TEMPLATE,template,deployment['cells'][TEMPLATE])
        require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,'PAIR_INTERNAL_TEMPLATE_NETWORK_REQUIRED')
        shared.verify_snapshot(self.checkpoint,self.spec)
        return {'profile':KEY,'already_installed':KEY in deployment['cells'],'image':IMAGE,
                'source_digest':SOURCE,'base_image':BASE,'checkpoint':str(self.checkpoint),
                'physical_gpu':0,'port':18118,'model_starts':0,'generation_calls':0,'build_calls':0}

    def save(self,journal):
        if self.last_journal is None:
            require(not self.journal_path.exists() and not self.journal_path.is_symlink(),'PAIR_UNKNOWN_JOURNAL')
            new_file(self.journal_path,ctl.packed(journal)+b'\n')
        else:
            require(private_read(self.journal_path)==self.last_journal,'PAIR_JOURNAL_CAS_CHANGED')
            ctl.private(self.journal_path,journal)
        self.last_journal=private_read(self.journal_path)

    def load(self):
        private_directory(DIRECTORY)
        if not self.journal_path.exists():
            require(not self.journal_path.is_symlink() and not list(DIRECTORY.iterdir()),'PAIR_UNKNOWN_INSTALLER_STATE')
            journal={'schema_version':JOURNAL_SCHEMA,'profile':KEY,'image':IMAGE,'source_digest':SOURCE,
                     'owner':secrets.token_hex(16),'phase':'prepared','intents':{},'records':{},'token_sha256':None}
            self.save(journal)
        else:
            self.last_journal=private_read(self.journal_path);journal=pair.strict_json(self.last_journal)
        require(type(journal)is dict and set(journal)<= {'schema_version','profile','image','source_digest','owner','phase',
            'intents','records','token_sha256','publication'} and set(journal)>={'schema_version','profile','image','source_digest',
            'owner','phase','intents','records','token_sha256'} and journal['schema_version']==JOURNAL_SCHEMA
            and journal['profile']==KEY and journal['image']==IMAGE and journal['source_digest']==SOURCE
            and re.fullmatch('[a-f0-9]{32}',str(journal['owner'])) and type(journal['intents'])is dict
            and type(journal['records'])is dict and not set(journal['intents'])-{KEY} and not set(journal['records'])-{KEY}
            and type(journal['phase'])is str and journal['phase']in{'prepared','publication_prepared','published'}
            and(journal['token_sha256']is None or(type(journal['token_sha256'])is str
                 and re.fullmatch('[a-f0-9]{64}',journal['token_sha256']))), 'PAIR_JOURNAL_SCOPE_CHANGED')
        if 'publication'in journal:
            publication=journal['publication']
            require(type(publication)is dict and set(publication)=={'old_applied_sha256','old_layout_sha256','new_applied','new_layout'}
                    and all(type(publication[k])is str and re.fullmatch('[a-f0-9]{64}',publication[k])
                            for k in('old_applied_sha256','old_layout_sha256'))
                    and type(publication['new_applied'])is dict and type(publication['new_layout'])is dict,
                    'PAIR_PUBLICATION_JOURNAL_CHANGED')
        require(journal['phase']=='prepared' or 'publication'in journal,'PAIR_MISSING_PUBLICATION_JOURNAL')
        require(set(p.name for p in DIRECTORY.iterdir())<={'stage.json','service.token','cell','runtime.json'},'PAIR_UNKNOWN_INSTALLER_ENTRY')
        return journal

    def token(self,journal):
        path=DIRECTORY/'service.token'
        if path.exists()or path.is_symlink():
            raw=private_read(path,4096)
            require(journal['token_sha256']==digest(raw),'PAIR_TOKEN_CHANGED_OR_UNOWNED')
        else:
            require(not journal['intents'] and not journal['records'],'PAIR_ORIGINAL_TOKEN_MISSING')
            raw=secrets.token_urlsafe(48).encode()+b'\n'
            journal['token_sha256']=digest(raw);self.save(journal)
            new_file(path,raw)
        value=raw.decode('ascii').strip()
        require(32<=len(value)<=4096 and all(33<=ord(c)<=126 for c in value),'PAIR_PRIVATE_TOKEN_INVALID')
        return path

    def runtime(self):
        runtime=private_directory(DIRECTORY/'cell')
        for relative in ('requests','home','hf','cache','cache/xdg','cache/triton','cache/inductor'):
            private_directory(runtime/relative)

    def config(self,token):
        path=DIRECTORY/'runtime.json';value=configuration(token)
        if path.exists()or path.is_symlink():require(pair.strict_json(private_read(path))==value,'PAIR_DISABLED_CONFIGURATION_CHANGED')
        else:new_file(path,ctl.packed(value)+b'\n')

    def resume_publication(self,journal,record):
        """Finish only a recognized byte-exact prefix of the frozen publication."""
        publication=journal['publication']
        new_layout=ctl.packed(publication['new_layout'])+b'\n'
        new_applied=ctl.packed(publication['new_applied'])+b'\n'
        require(publication['new_applied'].get('cells',{}).get(KEY)==record
                and KEY in publication['new_layout'].get('groups',{}).get('0',[])
                and publication['new_applied'].get('layout_sha256')==digest(new_layout),
                'PAIR_PREPARED_PUBLICATION_BINDING_CHANGED')
        layout_path,applied_path=ctl.LAYOUT,ctl.STATE/'applied.json'
        current_layout,current_applied=layout_path.read_bytes(),applied_path.read_bytes()
        layout_old=digest(current_layout)==publication['old_layout_sha256']
        applied_old=digest(current_applied)==publication['old_applied_sha256']
        layout_new=current_layout==new_layout;applied_new=current_applied==new_applied
        require((layout_old and applied_old)or(layout_new and applied_old)or(layout_new and applied_new),
                'PAIR_PREPARED_PUBLICATION_STATE_CHANGED')
        require(private_read(self.journal_path)==self.last_journal,'PAIR_JOURNAL_CAS_CHANGED')
        if not layout_new:
            require(layout_path.read_bytes()==current_layout and applied_path.read_bytes()==current_applied,
                    'PAIR_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(layout_path,publication['new_layout'])
        if not applied_new:
            require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==current_applied,
                    'PAIR_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(applied_path,publication['new_applied'])
        require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==new_applied,
                'PAIR_PREPARED_PUBLICATION_STATE_CHANGED')
        ctl.layout();ctl.applied(self.docker)
        journal['phase']='published';self.save(journal)

    def stage(self):
        with ctl.exclusive():
            proposed=self.plan();before=shared.inventory(self.docker);deployed=ctl.applied(self.docker)
            template=self.docker.inspect(deployed['cells'][TEMPLATE]['id'])
            existing=self.docker.inspect(ctl.CELLS[KEY].name)
            require(not existing or self.journal_path.exists(),'PAIR_UNKNOWN_CANONICAL_NAME')
            journal=self.load();token=self.token(journal);self.runtime()
            metadata=image_metadata(self.docker)
            body=cell_body(template,self.checkpoint,token,journal['owner'],metadata)
            intent={'body':body,'body_sha256':digest(ctl.packed(body)),'token_sha256':journal['token_sha256']}
            require(not journal['intents']or journal['intents'].get(KEY)==intent,'PAIR_ORIGINAL_CREATE_INTENT_CHANGED')
            require(not existing or KEY in journal['intents'],'PAIR_UNOWNED_CANONICAL_NAME')
            if proposed['already_installed']:
                require(KEY in journal['records'] and existing and deployed['cells'][KEY]==journal['records'][KEY],
                        'PAIR_INSTALLED_OWNER_JOURNAL_REQUIRED')
            journal['intents'][KEY]=intent;self.save(journal)
            new_ids=[]
            if existing is None:
                require(KEY not in journal['records'],'PAIR_RECORDED_CELL_MISSING')
                try:created=self.docker.create(ctl.CELLS[KEY].name,body)
                except Exception:
                    observed=self.docker.inspect(ctl.CELLS[KEY].name)
                    if observed:
                        journal['records'][KEY]=attest(observed,body,journal['owner']);self.save(journal)
                    raise
                existing=self.docker.inspect(created);new_ids.append(created)
            record=attest(existing,body,journal['owner'])
            require(KEY not in journal['records']or journal['records'][KEY]==record,'PAIR_ORIGINAL_STOPPED_IDENTITY_CHANGED')
            journal['records'][KEY]=record;self.save(journal);self.config(token)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            if journal['phase']=='publication_prepared':
                self.resume_publication(journal,record)
            elif proposed['already_installed']:
                require(journal['phase']=='published','PAIR_UNFINISHED_INSTALLER_JOURNAL')
            else:
                require(private_read(self.journal_path)==self.last_journal,'PAIR_JOURNAL_CAS_CHANGED')
                shared.publish(self.docker,{KEY:record},journal,self.journal_path)
                self.last_journal=private_read(self.journal_path)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            return {'already_installed':proposed['already_installed'],'installed_stopped':[record['id']],
                    'physical_gpu':0,'enabled':False,'model_starts':0,'generation_calls':0,'build_calls':0,
                    'api_flags_changed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','stage']);parser.add_argument('--cache-root',type=Path)
    args=parser.parse_args();docker=ctl.Docker()
    try:
        installer=Installer(docker,args.cache_root)
        print(json.dumps(installer.plan()if args.action=='plan'else installer.stage(),indent=2))
    finally:docker.client.close()


if __name__=='__main__':main()
