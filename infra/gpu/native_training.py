"""Stage bounded native adapter executors as stopped optional two-A100 cells.

The default operation is a read-only plan. Builds use pinned local images and a
closed source context without a network. Staging creates only missing stopped
cells; it never starts, replaces, removes or upgrades an existing container.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib,json,os,re,secrets,shutil,subprocess,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from infra.gpu import two_a100 as ctl
from ml.native import profiles

INSTALL_DIR=ROOT/'.data/native-training/profiles'
PUBLIC_KEY=ROOT/'.data/native-training-registry/public-key.pem'
OWNER_LABEL='com.tulshe.native-training-installer'
PEFT_NAME='peft-0.18.1-py3-none-any.whl'
PEFT_SHA='0bf06847a3551e3019fc58c440cffc9a6b73e6e2962c95b52e224f77bbdb50f1'
DEFAULT_PEFT=ROOT/'.data/training-private-20261203/wheels'/PEFT_NAME
FLUX_RUNTIME_ENV={'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1','NUMEXPR_NUM_THREADS':'1'}
UUID=re.compile(r'GPU-[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}')
IMAGE=re.compile(r'sha256:[a-f0-9]{64}')


def require(value,message):
    if not value:raise RuntimeError(message)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def file_sha(path):return profiles.file_sha(path)
def private_dir(path):
    path=Path(path);require(not path.is_symlink(),'Private directories cannot be symlinks.')
    path.mkdir(parents=True,exist_ok=True,mode=0o700)
    require(path.stat().st_uid==os.getuid(),'Private state must belong to the runtime owner.')
    path.chmod(0o700);return path
def private_file(path,minimum=1,maximum=65536):
    path=Path(path)
    require(not path.is_symlink()and path.is_file()and path.stat().st_uid==os.getuid()and
        not path.stat().st_mode&0o077 and minimum<=path.stat().st_size<=maximum,'An owner-private regular credential file is required.')
    return path

def source_files(ident):
    result={}
    for name in profiles.source_files(ident):
        file=ROOT/name
        require(not file.is_symlink()and file.is_file()and file.resolve().is_relative_to(ROOT.resolve()),'The exact regular source closure is required.')
        result[name]=file_sha(file)
    require(profiles.digest(result)==profiles.source_digest(ident),'The executor source digest changed.')
    return result

def inventory(docker):
    result={}
    for item in docker.call('GET','/containers/json',params={'all':'true'}):
        row=docker.inspect(item['Id']);result[row['Id']]={'name':row['Name'],'fingerprint':ctl.fingerprint(row),
            'state':{k:v for k,v in row['State'].items()if k!='Health'}}
    return result

def preserved(before,after,new_ids):
    require(set(after)==set(before)|set(new_ids)and all(after.get(k)==v for k,v in before.items()),
        'An existing container identity, configuration or running state changed; retain the staging journal.')

def attest(ident,row,body,owner):
    p=profiles.profile(ident);key=p['cell'];cell=ctl.CELLS[key]
    require(row and row['Name']=='/'+cell.name and row['Image']==body['Image']and row['State']['Running']is False,
        'Only the exact stopped native executor may be reconciled.')
    require((row['Config'].get('Labels')or{}).get(OWNER_LABEL)==owner,'Native executor ownership changed.')
    for key_name in('User','Env','Cmd','Entrypoint','WorkingDir','Labels','Hostname'):
        require(row['Config'].get(key_name)==body.get(key_name),'An executor credential path, command or identity changed.')
    expected={m['Target']:(m['Source'],not m.get('ReadOnly',False))for m in body['HostConfig']['Mounts']}
    actual={m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']if m.get('Type')!='tmpfs'}
    require(actual==expected,'An executor model, authority or custody mount changed.')
    for field in('Memory','MemorySwap','Tmpfs','SecurityOpt'):
        require(row['HostConfig'].get(field)==body['HostConfig'].get(field),'An executor memory or scratch isolation bound changed.')
    record={'id':row['Id'],'image':row['Image'],'original_id':body['Labels']['com.tulshe.two-a100-original'],
        'original_name':ctl.CELLS[p['template']].name,'assigned_device':cell.device,'fingerprint':ctl.fingerprint(row)}
    ctl.attest_clone(key,row,record);return record


def publish(docker,key,record,journal,path):
    current=ctl.applied(docker);layout=ctl.layout();old_applied=(ctl.STATE/'applied.json').read_bytes();old_layout=ctl.LAYOUT.read_bytes()
    require(key not in current['cells']or current['cells'][key]==record,'An installed executor identity changed.')
    ctl.attest_clone(key,docker.inspect(record['id']),record)
    require(docker.inspect(record['id'])['State']['Running']is False,'A new executor must remain stopped.')
    group=layout['groups'][str(ctl.CELLS[key].device)]
    if key not in group:group.append(key)
    merged={**current,'cells':{**current['cells'],key:record},'layout_sha256':sha(ctl.packed(layout)+b'\n')}
    journal.update(phase='publication_prepared',publication={'old_applied_sha256':sha(old_applied),'old_layout_sha256':sha(old_layout),
        'new_applied':merged,'new_layout':layout});ctl.private(path,journal)
    require((ctl.STATE/'applied.json').read_bytes()==old_applied and ctl.LAYOUT.read_bytes()==old_layout,'Controller state changed outside its lock.')
    ctl.private(ctl.LAYOUT,layout);ctl.private(ctl.STATE/'applied.json',merged);ctl.layout();ctl.applied(docker)
    journal.update(phase='published');ctl.private(path,journal)


class Installer:
    def __init__(self,docker,profile_id,base,*,gpu_uuid=None,peft_wheel=None,build=None):
        self.docker=docker;self.p=profiles.profile(profile_id);self.ident=profile_id;self.key=self.p['cell']
        require(self.key in ctl.OPTIONAL_CELLS,'Install the reviewed optional controller profile definitions first.')
        cell=ctl.CELLS[self.key]
        require((cell.device,cell.port,cell.upstream)==(self.p['device'],self.p['port'],self.p['port']),'Executor controller placement changed.')
        self.base=Path(base).expanduser();require(self.base.is_absolute(),'The exact absolute checkpoint path is required.')
        self.gpu_uuid=gpu_uuid if gpu_uuid is not None else os.getenv('TULSHE_NATIVE_GPU_UUID','')
        self.peft_wheel=Path(peft_wheel)if peft_wheel is not None else DEFAULT_PEFT
        self.directory=INSTALL_DIR/profile_id;self.journal_path=self.directory/'installer.json'
        self.builder=build or self.build_image

    def plan(self):
        deployment=ctl.applied(self.docker);ctl.layout();installed=self.key in deployment['cells']
        if not installed:
            template=self.p['template'];ctl.attest_clone(template,self.docker.inspect(deployment['cells'][template]['id']),deployment['cells'][template])
        return {'profile_id':self.ident,'cell':self.key,'container_name':ctl.CELLS[self.key].name,'physical_gpu':self.p['device'],
            'port':self.p['port'],'base_path':str(self.base),'base_image':self.p['base_image'],'executor_digest':profiles.source_digest(self.ident),
            'installed':installed,'model_starts':0,'generation_calls':0,'api_flags_changed':False}

    def build_recipe(self,files):
        recipe={'base':self.p['base_image'],'files':files,'wheels':{}}
        if self.p['module']=='flux':recipe.update(wheels={PEFT_NAME:PEFT_SHA},runtime_env=dict(FLUX_RUNTIME_ENV))
        return recipe

    def build_image(self,files,journal):
        base=self.p['base_image'];require(self.docker.call('GET','/images/'+base+'/json').get('Id')==base,'The pinned offline local base image is required.')
        extra={}
        if self.p['module']=='flux':
            wheel=self.peft_wheel;require(wheel.name==PEFT_NAME and wheel.is_file()and not wheel.is_symlink()and file_sha(wheel)==PEFT_SHA,
                'The reviewed local PEFT0.18.1 wheel with its exact checksum is required.');extra[PEFT_NAME]=PEFT_SHA
        recipe=self.build_recipe(files);fingerprint=sha(ctl.packed(recipe));context=private_dir(self.directory/('build-'+fingerprint[:20]))
        for name,expected in files.items():
            target=context/name;target.parent.mkdir(parents=True,exist_ok=True)
            require(not target.is_symlink()and all(not p.is_symlink()for p in target.parents if p!=context.parent),'Build context paths cannot be symlinks.')
            shutil.copyfile(ROOT/name,target);target.chmod(0o644)
            for parent in target.parents:
                if parent==context:break
                parent.chmod(0o755)
            require(file_sha(target)==expected,'Source changed during closed-context copying.')
        instructions=['FROM '+base,'COPY ml /opt/tulshe/ml','COPY services /opt/tulshe/services','ENV PYTHONPATH=/opt/tulshe']
        if extra:
            shutil.copyfile(self.peft_wheel,context/PEFT_NAME);(context/PEFT_NAME).chmod(0o644)
            require(file_sha(context/PEFT_NAME)==PEFT_SHA,'The pinned PEFT wheel changed while copying.')
            instructions+=['COPY '+PEFT_NAME+' /tmp/'+PEFT_NAME,
                'RUN python3 -m pip install --no-index --no-deps /tmp/'+PEFT_NAME+' && rm /tmp/'+PEFT_NAME]
        if 'runtime_env'in recipe:instructions+=['ENV '+' '.join(key+'='+value for key,value in recipe['runtime_env'].items())]
        (context/'Dockerfile').write_text('\n'.join(instructions)+'\n');(context/'Dockerfile').chmod(0o600)
        require({str(p.relative_to(context))for p in context.rglob('*')if p.is_file()}==set(files)|set(extra)|{'Dockerfile'},'Build context contains unbound files.')
        tag='tulshe/native-training:'+fingerprint[:20]
        output=subprocess.run(['docker','build','--network','none','--pull=false','--label',OWNER_LABEL+'='+fingerprint,'-t',tag,str(context)],
            capture_output=True,text=True,timeout=300,check=True)
        log=self.directory/'build.log';log.write_text(output.stdout+output.stderr);log.chmod(0o600)
        image=self.docker.call('GET','/images/'+tag+'/json')
        require(IMAGE.fullmatch(str(image.get('Id')))and(image.get('Config',{}).get('Labels')or{}).get(OWNER_LABEL)==fingerprint and
            source_files(self.ident)==files,'The immutable image or executor sources changed during build.')
        if 'runtime_env'in recipe:
            actual=dict(row.split('=',1)for row in image.get('Config',{}).get('Env',[])if'='in row)
            require(all(actual.get(key)==value for key,value in recipe['runtime_env'].items()),'The immutable Flux image numerical thread policy changed.')
        return image['Id']

    def _journal(self):
        private_dir(self.directory)
        if self.journal_path.exists():
            private_file(self.journal_path,maximum=1024*1024);journal=json.loads(self.journal_path.read_text())
            require(journal.get('profile_id')==self.ident and re.fullmatch('[a-f0-9]{32}',str(journal.get('owner'))),'Installer ownership changed.')
        else:journal={'schema_version':'1.0.0','profile_id':self.ident,'owner':secrets.token_hex(16),'phase':'prepared'}
        return journal

    def _build(self,journal):
        files=source_files(self.ident);saved=journal.get('build')
        require(not saved or saved['source_sha256']==files,'An existing staging source intent changed; upgrades require separate review.')
        runtime_recipe={}
        if self.p['module']=='flux':
            runtime_recipe={'runtime_env':dict(FLUX_RUNTIME_ENV),'recipe_sha256':sha(ctl.packed(self.build_recipe(files)))}
            require(not saved or all(saved.get(key)==value for key,value in runtime_recipe.items()),'The saved Flux build recipe changed; archive the old owned build explicitly before rebuilding.')
        if not saved or not saved.get('image'):
            journal['build']={'source_sha256':files,**runtime_recipe};ctl.private(self.journal_path,journal)
            image=self.builder(files,journal);require(IMAGE.fullmatch(str(image)),'A pinned immutable runtime image is required.')
            journal['build']['image']=image;ctl.private(self.journal_path,journal)
        require(IMAGE.fullmatch(str(journal['build']['image'])),'The saved runtime image identity changed.')
        return journal['build']['image']

    def build(self):
        with ctl.exclusive():
            self.plan();profiles.verify_base(self.base,self.ident);journal=self._journal();image=self._build(journal)
            return {'profile_id':self.ident,'runtime_image_digest':image,'executor_digest':profiles.source_digest(self.ident),
                'model_starts':0,'generation_calls':0,'container_creations':0}

    def body(self,template,image,owner,token,broker=None):
        p=self.p;cell=ctl.CELLS[self.key];require(UUID.fullmatch(self.gpu_uuid),'Provide the exact assigned physical A100 UUID using --gpu-uuid.')
        require(template['Config']['User']==f'{os.getuid()}:{os.getgid()}'and os.getuid()!=0,'Run staging as the existing non-root runtime owner.')
        require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,'The existing project network must prohibit external egress.')
        private_file(PUBLIC_KEY);private_file(token,32,4096);runtime=private_dir(self.directory/'runtime')
        body=ctl.creation_body(self.key,template);body['Image']=image;body['Entrypoint']=['python3'];body['WorkingDir']='/opt/tulshe'
        body['Cmd']=['-B','-m','ml.native.worker','--profile-id',self.ident,'--base','/models','--root','/runtime','--port',str(p['port'])]
        body['Labels'][OWNER_LABEL]=owner;body['Labels']['com.tulshe.native-executor']=profiles.source_digest(self.ident)
        body['Healthcheck']={'Test':['NONE']};body.pop('Volumes',None);body['ExposedPorts']={str(p['port'])+'/tcp':{}}
        inherited=self.docker.call('GET','/images/'+image+'/json')
        require(inherited.get('Id')==image,'The immutable executor image identity changed.')
        image_env=dict(row.split('=',1)for row in inherited.get('Config',{}).get('Env',[])if'='in row)
        harmless={'TOKENIZERS_PARALLELISM':{'false','true','0','1'}}
        require(not any(value and re.search(r'(?:TOKEN|SECRET|PASSWORD|API_KEY|CREDENTIAL)',key,re.I)and value not in harmless.get(key,set())
            for key,value in image_env.items()),'The source image contains an unreviewed credential environment.')
        old_env=dict(row.split('=',1)for row in template['Config'].get('Env',[])if'='in row)
        allowed={'PATH','LD_LIBRARY_PATH','NVIDIA_DRIVER_CAPABILITIES','NVIDIA_REQUIRE_CUDA','CUDA_VERSION','LANG','LC_ALL'}
        env={**image_env,**{k:v for k,v in old_env.items()if k in allowed}}
        env.update(PYTHONPATH='/opt/tulshe:/opt/acestep'if p['module']=='ace'else'/opt/tulshe',PYTHONDONTWRITEBYTECODE='1',PYTHONHASHSEED='42',NVIDIA_VISIBLE_DEVICES=str(p['device']),
            CUDA_VISIBLE_DEVICES='0',CUBLAS_WORKSPACE_CONFIG=':4096:8',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
            TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST=image,TULSHE_NATIVE_GPU_UUID=self.gpu_uuid,TULSHE_NATIVE_GPU_LOCK=f"/shared/gpu{p['device']}.lock",TULSHE_NATIVE_TOKEN_FILE='/run/native.token',
            HOME='/scratch/home',USER='tulshe-training',LOGNAME='tulshe-training',HF_HOME='/scratch/hf',TMPDIR='/scratch',XDG_CACHE_HOME='/scratch/cache',
            TORCHINDUCTOR_CACHE_DIR='/scratch/torchinductor',NUMBA_CACHE_DIR='/scratch/numba')
        if p['module']=='flux':
            env.update(FLUX_RUNTIME_ENV)
        selected={'/runtime':(str(runtime),False),'/shared':(str(ctl.STATE/'devices'/str(p['device'])),False),'/models':(str(self.base),True),
            '/run/native.token':(str(token),True),'/run/native-public.pem':(str(PUBLIC_KEY),True)}
        if p['mode']!='text':
            require(broker and broker['RW']is False,'An existing read-only decode broker mount is required.')
            selected['/broker']=(broker['Source'],True)
            env.update(TULSHE_DECODE_MODE='broker',TULSHE_DECODE_BROKER_SOCKET='/broker/broker.sock',TULSHE_DECODE_BROKER_TOKEN_FILE='/broker/token')
        body['Env']=[k+'='+v for k,v in env.items()]
        host=body['HostConfig'];host.update(Binds=None,Memory=96*1024**3,MemorySwap=96*1024**3,
            Tmpfs={'/scratch':f'rw,noexec,nosuid,nodev,size=4g,mode=0700,uid={os.getuid()},gid={os.getgid()}'})
        host['SecurityOpt']=list(dict.fromkeys([*host.get('SecurityOpt',[]),'no-new-privileges']))
        host['Mounts']=[{'Type':'bind','Source':source,'Target':target,'ReadOnly':ro,'BindOptions':{'Propagation':'rprivate'}}for target,(source,ro)in selected.items()]
        return body

    def configuration(self,image,record):
        value={'schema_version':'1.0.0','profile_id':self.ident,'runtime_image_digest':image,'executor_digest':profiles.source_digest(self.ident),
            'container_id':record['id'],'container_name':ctl.CELLS[self.key].name,'base_path':str(self.base),'enabled':False,'qualified':False}
        value['stage_digest']=profiles.digest(value);path=self.directory/'stage.json'
        if path.exists():
            private_file(path);require(json.loads(path.read_text())==value,'An existing native stage record changed; upgrades are not automatic.')
        else:ctl.private(path,value)
        return value

    def stage(self):
        with ctl.exclusive():
            plan=self.plan()
            if plan['installed']:
                private_file(self.directory/'stage.json');value=json.loads((self.directory/'stage.json').read_text());deployment=ctl.applied(self.docker)
                record=deployment['cells'][self.key]
                require(value.get('profile_id')==self.ident and value.get('executor_digest')==profiles.source_digest(self.ident)and
                    value.get('runtime_image_digest')==record['image']and value.get('container_id')==record['id']and value.get('base_path')==str(self.base),
                    'An installed executor no longer matches this source/base record; never upgrade it automatically.')
                require(value.get('stage_digest')==profiles.digest({k:v for k,v in value.items()if k!='stage_digest'}),
                    'The immutable private stage record checksum changed.')
                return {'already_installed':True,'installed_stopped':[],'records':{},'model_starts':0,'generation_calls':0}
            before=inventory(self.docker);deployment=ctl.applied(self.docker);profiles.verify_base(self.base,self.ident);journal=self._journal()
            unknown=self.docker.inspect(ctl.CELLS[self.key].name)
            require(not unknown or journal.get('intent'),'An unknown canonical executor name exists; never adopt it.')
            private_file(PUBLIC_KEY);require(UUID.fullmatch(self.gpu_uuid),'Provide --gpu-uuid for this assigned physical A100.')
            token=self.directory/'service.token'
            if not token.exists():
                fd=os.open(token,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'w')as stream:stream.write(secrets.token_hex(32)+'\n');stream.flush();os.fsync(stream.fileno())
            private_file(token,32,4096);image=self._build(journal);template=self.docker.inspect(deployment['cells'][self.p['template']]['id'])
            broker=next((m for m in template['Mounts']if m['Destination']=='/broker'),None)
            if self.p['mode']!='text'and broker is None:
                donor=self.docker.inspect(deployment['cells']['video720']['id']);broker=next((m for m in donor['Mounts']if m['Destination']=='/broker'),None)
            body=self.body(template,image,journal['owner'],token,broker);intent={'body':body,'body_sha256':sha(ctl.packed(body))}
            require(not journal.get('intent')or journal['intent']==intent,'The original stopped create intent changed; never replace it.')
            journal['intent']=intent;ctl.private(self.journal_path,journal);row=self.docker.inspect(ctl.CELLS[self.key].name);new_ids=[]
            if not row:
                require(not journal.get('record'),'A recorded executor is missing; never silently recreate it.')
                try:ident=self.docker.create(ctl.CELLS[self.key].name,body)
                except Exception:
                    observed=self.docker.inspect(ctl.CELLS[self.key].name)
                    if observed:journal['record']=attest(self.ident,observed,body,journal['owner']);ctl.private(self.journal_path,journal)
                    raise
                row=self.docker.inspect(ident);new_ids.append(ident)
            record=attest(self.ident,row,body,journal['owner']);require(not journal.get('record')or journal['record']==record,'A recorded stopped executor changed identity.')
            journal['record']=record;ctl.private(self.journal_path,journal);self.configuration(image,record)
            preserved(before,inventory(self.docker),new_ids);publish(self.docker,self.key,record,journal,self.journal_path);preserved(before,inventory(self.docker),new_ids)
            return {'already_installed':False,'records':{self.key:record},'installed_stopped':[self.key],'model_starts':0,'generation_calls':0,'api_flags_changed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--profile-id','--profile',required=True,choices=list(profiles.PROFILES));parser.add_argument('--base',required=True,type=Path)
    actions=parser.add_mutually_exclusive_group();actions.add_argument('--build',action='store_true');actions.add_argument('--stage',action='store_true')
    parser.add_argument('--gpu-uuid');parser.add_argument('--peft-wheel',type=Path);args=parser.parse_args();docker=ctl.Docker()
    try:
        installer=Installer(docker,args.profile_id,args.base,gpu_uuid=args.gpu_uuid,peft_wheel=args.peft_wheel)
        result=installer.stage()if args.stage else installer.build()if args.build else installer.plan();print(json.dumps(result,indent=2))
    finally:docker.client.close()
if __name__=='__main__':main()
