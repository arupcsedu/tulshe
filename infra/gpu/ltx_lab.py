"""Build/stage a stopped lab cell, or explicitly upgrade only that owned cell.

No operation starts a model or evicts a running peer. Upgrade retains the old
stopped revision; CPU checks run without NVIDIA devices or networking.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import two_a100 as ctl
from infra.gpu.native_training import inventory, preserved, publish, private_dir, private_file
from ml.ltx_lab import spec
from ml.native.profiles import require

DIRECTORY = ROOT/'.data/ltx-lab/profile'
LABEL = 'com.tulshe.ltx-lab-installer'
TEMPLATE = 'story-ltx'
RECIPE_VERSION = 'ltx-lab-runtime-v3-reference-performance'
RECIPE_LABEL = 'com.tulshe.ltx-lab.recipe_version'
JIT_ENV = {'TMPDIR':'/jit','TORCHINDUCTOR_CACHE_DIR':'/jit/inductor','TRITON_CACHE_DIR':'/jit/triton'}


def dockerfile():
    return '\n'.join(['FROM '+spec.BASE_IMAGE,'COPY ml /opt/tulshe/ml','COPY services /opt/tulshe/services',
        'ENV PYTHONPATH=/opt/tulshe:/opt/ltx-src/packages/ltx-core/src:/opt/ltx-src/packages/ltx-trainer/src',
        'ENV OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 NUMEXPR_NUM_THREADS=4',
        'ENV '+' '.join(key+'='+value for key,value in JIT_ENV.items())])+'\n'


def build_recipe(files):
    return {'base_image':spec.BASE_IMAGE,'source_sha256':files,
        'native_source_revision':spec.base.NATIVE_SOURCE_REVISION,'python':'/opt/ltx/bin/python',
        'runtime_recipe_version':RECIPE_VERSION,'dockerfile_sha256':hashlib.sha256(dockerfile().encode()).hexdigest(),
        'jit_env':dict(JIT_ENV)}


def assert_body(row, body):
    require(row['Image']==body['Image'] and row['State']['Running']is False,'LAB_STOPPED_CELL_REQUIRED')
    for key in ['User','Env','Cmd','Entrypoint','WorkingDir','Labels','Hostname']:
        require(row['Config'].get(key)==body.get(key),'LAB_CREATED_CONFIG_CHANGED')
    wanted={m['Target']:(m['Source'],not m.get('ReadOnly',False))for m in body['HostConfig']['Mounts']}
    actual={m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']if m.get('Type')!='tmpfs'}
    require(actual==wanted,'LAB_CREATED_MOUNTS_CHANGED')
    for key in ['Memory','MemorySwap','Tmpfs','DeviceRequests','ReadonlyRootfs','CapDrop','Privileged','PortBindings','RestartPolicy']:
        require(row['HostConfig'].get(key)==body['HostConfig'].get(key),'LAB_CREATED_ISOLATION_CHANGED')


def assert_upgrade_idle(conn):
    """Caller holds the canonical capacity lock and controller lock."""
    from services.workers.gpu_policy import physical_device
    for table,states in [('native_training_actions',('preparing','running','uncertain')),
                         ('model_lab_native_actions',('planned','preparing','running','restoring','uncertain'))]:
        exists=conn.execute('SELECT to_regclass(%s) AS name',(table,)).fetchone()
        if exists and exists['name']:
            require(not conn.execute('SELECT 1 FROM '+table+' WHERE device=4 AND execution_state=ANY(%s) LIMIT 1',
                (list(states),)).fetchone(),'LAB_UPGRADE_NATIVE_UNRESOLVED')
    require(not conn.execute("SELECT 1 FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running') LIMIT 1").fetchone(),
        'LAB_UPGRADE_NATIVE_UNRESOLVED')
    jobs=conn.execute("SELECT payload FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchall()
    require(not any(physical_device(row['payload'],ctl.DEFAULT_PROFILE)==4 for row in jobs),'LAB_UPGRADE_GPU_JOB_ACTIVE')


def upgrade_preserved(before, after, old_id, new_id, retired_name):
    require(set(after)==set(before)|{new_id},'LAB_UPGRADE_CONTAINER_SET_CHANGED')
    require(all(after[k]==v for k,v in before.items()if k!=old_id),'LAB_UPGRADE_UNRELATED_CONTAINER_CHANGED')
    expected={**before[old_id],'name':'/'+retired_name}
    require(after[old_id]==expected,'LAB_UPGRADE_OLD_REVISION_CHANGED')


def write_raw(path, raw):
    temp=path.with_name(path.name+'.'+secrets.token_hex(8))
    fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:temp.unlink(missing_ok=True)


def source_files():
    return {name:spec.file_sha(ROOT/name) for name in spec.source_files()}


class Installer:
    def __init__(self, docker, weights, gpu_uuid):
        self.docker=docker;self.weights=Path(weights);self.uuid=gpu_uuid
    def plan(self):
        applied=ctl.applied(self.docker)
        require(spec.CELL in ctl.OPTIONAL_CELLS,'LAB_CONTROLLER_PROFILE')
        return {'profile_id':spec.PROFILE_ID,'cell':spec.CELL,'device':4,'port':spec.PORT,
            'base_image':spec.BASE_IMAGE,'executor_digest':spec.source_digest(),
            'already_installed':spec.CELL in applied['cells'],'model_starts':0,'generation_calls':0}
    def ready_image(self):
        ready=json.loads(private_file(DIRECTORY/'image-readiness.json',maximum=1024*1024).read_bytes())
        recipe=build_recipe(source_files())
        require(ready.get('executor_digest')==spec.source_digest() and ready.get('source_sha256')==source_files()
            and ready.get('runtime_recipe_version')==RECIPE_VERSION and ready.get('recipe_sha256')==spec.digest(recipe)
            and ready.get('dockerfile_sha256')==recipe['dockerfile_sha256'] and ready.get('jit_env')==JIT_ENV
            and ready.get('cpu_package_ready')is True and ready.get('cpu_jit_exec_ready')is True,'LAB_IMAGE_NOT_READY')
        image=self.docker.call('GET','/images/'+ready['runtime_image_digest']+'/json')
        labels=image.get('Config',{}).get('Labels')or{}
        env=dict(row.split('=',1)for row in image.get('Config',{}).get('Env',[])if'='in row)
        require(image.get('Id')==ready['runtime_image_digest'] and labels.get(LABEL)==ready['recipe_sha256']
            and labels.get(RECIPE_LABEL)==RECIPE_VERSION and labels.get('com.tulshe.ltx-lab.executor_digest')==spec.source_digest()
            and all(env.get(key)==value for key,value in JIT_ENV.items()),'LAB_IMAGE_CHANGED')
        return ready
    def build(self):
        with ctl.exclusive():
            self.plan();private_dir(DIRECTORY)
            base=self.docker.call('GET','/images/'+spec.BASE_IMAGE+'/json')
            require(base.get('Id')==spec.BASE_IMAGE,'LAB_EXACT_OFFLINE_BASE')
            labels=base.get('Config',{}).get('Labels')or{}
            require(labels.get('com.tulshe.ltx25.upstream_git')==spec.base.NATIVE_SOURCE_REVISION,
                    'LAB_BASE_UPSTREAM_SOURCE')
            files=source_files();recipe=build_recipe(files)
            checksum=spec.digest(recipe);tag='tulshe/ltx-lab:'+checksum[:20]
            context=private_dir(DIRECTORY/('build-'+checksum[:20]))
            for name,expected in files.items():
                target=context/name;target.parent.mkdir(parents=True,exist_ok=True)
                require(not target.is_symlink(),'LAB_BUILD_SCOPE');shutil.copyfile(ROOT/name,target);target.chmod(0o644)
                for parent in target.parents:
                    if parent==context:break
                    parent.chmod(0o755)
                require(spec.file_sha(target)==expected,'LAB_BUILD_CHANGED')
            (context/'Dockerfile').write_text(dockerfile());(context/'Dockerfile').chmod(0o600)
            require({str(p.relative_to(context))for p in context.rglob('*')if p.is_file()}==set(files)|{'Dockerfile'},'LAB_BUILD_CLOSURE')
            result=subprocess.run(['docker','build','--network','none','--pull=false','--label',LABEL+'='+checksum,
                '--label','com.tulshe.ltx-lab.executor_digest='+spec.source_digest(),
                '--label',RECIPE_LABEL+'='+RECIPE_VERSION,'-t',tag,str(context)],
                capture_output=True,text=True,timeout=300,check=True)
            (DIRECTORY/'build.log').write_text(result.stdout+result.stderr);(DIRECTORY/'build.log').chmod(0o600)
            image=self.docker.call('GET','/images/'+tag+'/json')
            image_labels=image.get('Config',{}).get('Labels')or{}
            require(image['RootFS']['Layers'][:len(base['RootFS']['Layers'])]==base['RootFS']['Layers']
                and image_labels.get(LABEL)==checksum and image_labels.get(RECIPE_LABEL)==RECIPE_VERSION
                and source_files()==files,'LAB_IMAGE_CHANGED')
            code='import torch,json,ctypes,tempfile,subprocess; from pathlib import Path; from ml.ltx_lab import spec,protocol,worker,engine; from ltx_trainer.model_loader import load_transformer,load_text_encoder,load_video_vae_decoder; from ml.ltx_lab.cpu_probe import run; print(json.dumps(run(),sort_keys=True)); assert tempfile.gettempdir()=="/jit"; folder=tempfile.TemporaryDirectory(); output=Path(folder.name)/"probe.so"; subprocess.run(["cc","-shared","-fPIC","-x","c","-o",str(output),"-"],input="int tulshe_jit_probe(void){return 7;}",text=True,check=True,capture_output=True); assert ctypes.CDLL(str(output)).tulshe_jit_probe()==7; print("LTX_LAB_CPU_JIT_EXEC_READY_NO_GPU_OR_MODEL_LOAD"); assert not torch.cuda.is_initialized(); print("LTX_LAB_CPU_IMPORT_READY_NO_GPU_OR_MODEL_LOAD")'
            check=subprocess.run(['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL',
                '--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}',
                '--env','CUDA_VISIBLE_DEVICES=','--env','NVIDIA_VISIBLE_DEVICES=void','--env','PYTHONDONTWRITEBYTECODE=1',
                '--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=67108864,mode=1777',
                '--tmpfs',f'/jit:rw,exec,nosuid,nodev,size=1g,mode=0700,uid={os.getuid()},gid={os.getgid()}',
                '--entrypoint','/opt/ltx/bin/python',
                image['Id'],'-B','-c',code],capture_output=True,text=True,timeout=120,check=True)
            (DIRECTORY/'cpu-import.log').write_text(check.stdout+check.stderr);(DIRECTORY/'cpu-import.log').chmod(0o600)
            value={'schema_version':'ltx-lab-image-readiness-v1','runtime_image_digest':image['Id'],
                'base_image_digest':spec.BASE_IMAGE,'executor_digest':spec.source_digest(),
                'native_source_revision':spec.base.NATIVE_SOURCE_REVISION,'source_sha256':files,
                'runtime_recipe_version':RECIPE_VERSION,'recipe_sha256':checksum,
                'dockerfile_sha256':recipe['dockerfile_sha256'],'jit_env':dict(JIT_ENV),
                'cpu_package_ready':True,'cpu_jit_exec_ready':True,'model_loads':0,'gpu_calls':0}
            ctl.private(DIRECTORY/'image-readiness.json',value);return value
    def body(self, template, image, owner):
        require(os.getuid()!=0 and template['Config'].get('User')==f'{os.getuid()}:{os.getgid()}','LAB_NONROOT_OWNER')
        require(ctl.device_ids(template)==[4] and self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,'LAB_TEMPLATE_SCOPE')
        require(__import__('re').fullmatch(r'GPU-[a-fA-F0-9-]{36}',self.uuid),'LAB_GPU_UUID')
        body=ctl.creation_body(spec.CELL,template);body.update(Image=image,Entrypoint=['/opt/ltx/bin/python'],
            Cmd=['-B','-m','ml.ltx_lab.worker'],WorkingDir='/opt/tulshe',Healthcheck={'Test':['NONE']})
        body.pop('Volumes',None);body['Labels'].update({LABEL:owner,RECIPE_LABEL:RECIPE_VERSION,
            'com.tulshe.ltx-lab.executor_digest':spec.source_digest()})
        body['ExposedPorts']={str(spec.PORT)+'/tcp':{}}
        base=self.docker.call('GET','/images/'+image+'/json')
        env=dict(item.split('=',1)for item in base.get('Config',{}).get('Env',[])if'='in item)
        harmless={'TOKENIZERS_PARALLELISM':{'false','true','0','1'}}
        import re
        require(not any(value and re.search(r'(?:TOKEN|SECRET|PASSWORD|API_KEY|CREDENTIAL)',key,re.I)
            and value not in harmless.get(key,set())for key,value in env.items()),'LAB_IMAGE_CREDENTIALS')
        env.update(PYTHONPATH='/opt/tulshe:/opt/ltx-src/packages/ltx-core/src:/opt/ltx-src/packages/ltx-trainer/src',
            TULSHE_GPU_PROFILE='two-a100',TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST=image,
            TULSHE_NATIVE_GPU_UUID=self.uuid,TULSHE_NATIVE_GPU_LOCK='/shared/gpu4.lock',
            TULSHE_NATIVE_TOKEN_FILE='/run/lab.token',
            CUDA_VISIBLE_DEVICES='0',NVIDIA_VISIBLE_DEVICES='4',CUBLAS_WORKSPACE_CONFIG=':4096:8',
            HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
            PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',OPENBLAS_NUM_THREADS='4',
            NUMEXPR_NUM_THREADS='4',HOME='/scratch/home',HF_HOME='/scratch/hf',
            XDG_CACHE_HOME='/scratch/cache',**JIT_ENV)
        body['Env']=[k+'='+v for k,v in env.items()]
        runtime=private_dir(DIRECTORY/'runtime')
        mounts={'/runtime':(runtime,False),'/models':(self.weights,True),
            '/shared':(ctl.STATE/'devices/4',False),'/run/lab.token':(DIRECTORY/'service.token',True),
            '/run/lab-public.pem':(DIRECTORY/'signing-public.pem',True)}
        body['HostConfig'].update(Binds=None,Memory=96*1024**3,MemorySwap=96*1024**3,
            Tmpfs={'/scratch':f'rw,noexec,nosuid,nodev,size=8g,mode=0700,uid={os.getuid()},gid={os.getgid()}',
                '/jit':f'rw,exec,nosuid,nodev,size=1g,mode=0700,uid={os.getuid()},gid={os.getgid()}'},
            Mounts=[{'Type':'bind','Source':str(source),'Target':target,'ReadOnly':ro,
                'BindOptions':{'Propagation':'rprivate'}}for target,(source,ro)in mounts.items()])
        return body
    def stage(self):
        with ctl.exclusive():
            self.plan();private_dir(DIRECTORY);deployment=ctl.applied(self.docker)
            require(spec.CELL not in deployment['cells'],'LAB_ALREADY_INSTALLED_NO_REPLACEMENT')
            require(self.docker.inspect(ctl.CELLS[spec.CELL].name)is None,'LAB_UNOWNED_CONTAINER')
            spec.verify_base(self.weights)
            ready=self.ready_image()
            image=ready['runtime_image_digest'];owner=secrets.token_hex(16)
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            from cryptography.hazmat.primitives import serialization
            signer=Ed25519PrivateKey.generate()
            credentials={'service.token':secrets.token_urlsafe(48).encode(),'transport.key':secrets.token_bytes(32),
                'signing-private.pem':signer.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),
                'signing-public.pem':signer.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)}
            for name,raw in credentials.items():
                path=DIRECTORY/name;require(not path.exists()and not path.is_symlink(),'LAB_EXISTING_CREDENTIAL_NO_OVERWRITE')
                fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            template=self.docker.inspect(deployment['cells'][TEMPLATE]['id'])
            ctl.attest_clone(TEMPLATE,template,deployment['cells'][TEMPLATE])
            body=self.body(template,image,owner);before=inventory(self.docker)
            journal={'schema_version':'ltx-lab-stage-v1','owner':owner,'phase':'create_intent',
                'profile_id':spec.PROFILE_ID,'runtime_image_digest':image,'body':body}
            journal_path=DIRECTORY/'installer.json';ctl.private(journal_path,journal)
            ident=self.docker.create(ctl.CELLS[spec.CELL].name,body);row=self.docker.inspect(ident)
            assert_body(row,body)
            record={'id':row['Id'],'image':row['Image'],'original_id':template['Id'],
                'original_name':ctl.CELLS[TEMPLATE].name,'assigned_device':4,'fingerprint':ctl.fingerprint(row)}
            ctl.attest_clone(spec.CELL,row,record);preserved(before,inventory(self.docker),[ident])
            publish(self.docker,spec.CELL,record,journal,journal_path)
            value={'schema_version':'ltx-lab-stage-v1','profile_id':spec.PROFILE_ID,'container_id':ident,
                'runtime_image_digest':image,'executor_digest':spec.source_digest(),
                'base_checkpoint_digest':spec.base.CHECKPOINT_DIGEST,'enabled':False,'qualified':False}
            value['stage_digest']=spec.digest(value);ctl.private(DIRECTORY/'stage.json',value)
            return {**value,'model_starts':0,'generation_calls':0,'installed_stopped':True}
    def upgrade(self,expected_current_image,expected_current_executor=None):
        """Replace only an idle stopped owned lab revision; retain both revisions."""
        from services.api.db import transaction
        from services.api import capacity
        require(isinstance(expected_current_image,str)and re.fullmatch(r'sha256:[a-f0-9]{64}',expected_current_image),
            'LAB_UPGRADE_EXPLICIT_OLD_IMAGE_REQUIRED')
        require(expected_current_executor is None or isinstance(expected_current_executor,str)
            and re.fullmatch(r'[a-f0-9]{64}',expected_current_executor),'LAB_UPGRADE_EXECUTOR_PIN')
        with ctl.exclusive():
            with transaction()as conn:
                capacity.lock(conn);assert_upgrade_idle(conn);ctl.assert_activation_faults_clear(4)
                deployment=ctl.applied(self.docker);require(spec.CELL in deployment['cells'],'LAB_UPGRADE_NOT_INSTALLED')
                old_record=deployment['cells'][spec.CELL];old=self.docker.inspect(old_record['id'])
                ctl.attest_clone(spec.CELL,old,old_record)
                require(old['State']['Running']is False,'LAB_UPGRADE_STOPPED_REQUIRED')
                old_stage_raw=private_file(DIRECTORY/'stage.json').read_bytes();old_stage=json.loads(old_stage_raw)
                require(old_stage.get('stage_digest')==spec.digest({k:v for k,v in old_stage.items()if k!='stage_digest'})
                    and old_stage.get('profile_id')==spec.PROFILE_ID and old_stage.get('container_id')==old['Id']
                    and old_stage.get('runtime_image_digest')==old['Image']
                    and re.fullmatch(r'[a-f0-9]{64}',str(old_stage.get('executor_digest'))),
                    'LAB_UPGRADE_STAGE_CHANGED')
                ready=self.ready_image();image=ready['runtime_image_digest']
                journal_path=DIRECTORY/('upgrade-'+ready['recipe_sha256'][:20]+'.json')
                if journal_path.exists():
                    prior=json.loads(private_file(journal_path,maximum=4*1024*1024).read_bytes())
                    require(prior.get('phase')=='published'and prior.get('old_image')==expected_current_image
                        and prior.get('new_record')==old_record and old['Image']==image
                        and old_stage.get('executor_digest')==spec.source_digest(),'LAB_UPGRADE_UNRESOLVED')
                    require(expected_current_executor==prior.get('old_executor_digest')or
                        expected_current_executor is None and prior.get('old_executor_digest')==spec.source_digest(),
                        'LAB_UPGRADE_EXPLICIT_OLD_EXECUTOR_REQUIRED')
                    return {'already_upgraded':True,'runtime_image_digest':image,'model_starts':0,'generation_calls':0}
                require(old['Image']==expected_current_image and image!=old['Image'],'LAB_UPGRADE_OLD_IMAGE_CHANGED')
                old_installer_raw=private_file(DIRECTORY/'installer.json',maximum=1024*1024).read_bytes()
                old_installer=json.loads(old_installer_raw);owner=old['Config'].get('Labels',{}).get(LABEL)
                require(isinstance(owner,str)and re.fullmatch(r'[a-f0-9]{32}',owner)
                    and old_installer.get('owner')==owner and old_installer.get('phase')=='published','LAB_UPGRADE_OWNER_CHANGED')
                old_executor=old_stage['executor_digest']
                require(old['Config'].get('Labels',{}).get('com.tulshe.ltx-lab.executor_digest')==old_executor,
                    'LAB_UPGRADE_EXECUTOR_CHANGED')
                require(expected_current_executor==old_executor or
                    expected_current_executor is None and old_executor==spec.source_digest(),
                    'LAB_UPGRADE_EXPLICIT_OLD_EXECUTOR_REQUIRED')
                credentials={name:spec.file_sha(private_file(DIRECTORY/name))for name in
                    ['service.token','transport.key','signing-private.pem','signing-public.pem']}
                template=self.docker.inspect(deployment['cells'][TEMPLATE]['id'])
                ctl.attest_clone(TEMPLATE,template,deployment['cells'][TEMPLATE])
                body=self.body(template,image,secrets.token_hex(16));before=inventory(self.docker)
                old_mounts={m['Destination']:(m['Source'],m['RW'])for m in old['Mounts']if m.get('Type')=='bind'}
                new_mounts={m['Target']:(m['Source'],not m.get('ReadOnly',False))for m in body['HostConfig']['Mounts']}
                old_env=dict(item.split('=',1)for item in old['Config'].get('Env',[])if'='in item)
                require(old_mounts==new_mounts and old_env.get('TULSHE_NATIVE_GPU_UUID')==self.uuid,
                    'LAB_UPGRADE_CUSTODY_MOUNT_OR_GPU_CHANGED')
                retired=ctl.CELLS[spec.CELL].name+'-retired-'+old['Id'][:12]
                require(self.docker.inspect(retired)is None,'LAB_UPGRADE_RETIRED_NAME_OCCUPIED')
                archive=private_dir(DIRECTORY/'revisions')/old['Id']
                require(not archive.exists()and not archive.is_symlink(),'LAB_UPGRADE_ARCHIVE_EXISTS')
                archive.mkdir(mode=0o700)
                applied_path=ctl.STATE/'applied.json';old_applied_raw=private_file(applied_path,maximum=1024*1024).read_bytes()
                old_layout_raw=ctl.LAYOUT.read_bytes()
                for name,raw in [('stage.json',old_stage_raw),('installer.json',old_installer_raw),('applied.json',old_applied_raw)]:
                    write_raw(archive/name,raw)
                ctl.private(archive/'container.json',old)
                journal={'schema_version':'ltx-lab-upgrade-v2','phase':'rename_intent','old_id':old['Id'],
                    'old_image':old['Image'],'old_record':old_record,'retired_name':retired,'new_image':image,
                    'old_executor_digest':old_executor,'expected_current_executor':expected_current_executor,
                    'new_owner':body['Labels'][LABEL],'new_body':body,'new_body_sha256':spec.digest(body),
                    'runtime_recipe_version':RECIPE_VERSION,'recipe_sha256':ready['recipe_sha256'],
                    'executor_digest':spec.source_digest(),'credential_sha256':credentials,'archive':str(archive),
                    'old_applied_sha256':hashlib.sha256(old_applied_raw).hexdigest(),
                    'old_stage_sha256':hashlib.sha256(old_stage_raw).hexdigest()}
                ctl.private(journal_path,journal);new_id=None;renamed=False;new_raw={}
                try:
                    self.docker.rename(old['Id'],retired);renamed=True
                    journal['phase']='create_intent';ctl.private(journal_path,journal)
                    new_id=self.docker.create(ctl.CELLS[spec.CELL].name,body);row=self.docker.inspect(new_id);assert_body(row,body)
                    record={'id':new_id,'image':image,'original_id':template['Id'],'original_name':ctl.CELLS[TEMPLATE].name,
                        'assigned_device':4,'fingerprint':ctl.fingerprint(row)}
                    ctl.attest_clone(spec.CELL,row,record)
                    upgrade_preserved(before,inventory(self.docker),old['Id'],new_id,retired)
                    require({name:spec.file_sha(private_file(DIRECTORY/name))for name in credentials}==credentials,'LAB_UPGRADE_CREDENTIAL_CHANGED')
                    require(applied_path.read_bytes()==old_applied_raw and (DIRECTORY/'stage.json').read_bytes()==old_stage_raw
                        and ctl.LAYOUT.read_bytes()==old_layout_raw,'LAB_UPGRADE_PUBLICATION_CAS_CHANGED')
                    merged={**deployment,'cells':{**deployment['cells'],spec.CELL:record}}
                    value={**old_stage,'container_id':new_id,'runtime_image_digest':image,'executor_digest':spec.source_digest(),
                        'runtime_recipe_version':RECIPE_VERSION,'recipe_sha256':ready['recipe_sha256']}
                    value['stage_digest']=spec.digest({k:v for k,v in value.items()if k!='stage_digest'})
                    journal.update(phase='publication_prepared',new_record=record,new_stage=value,new_applied=merged)
                    ctl.private(journal_path,journal)
                    installer_value={'schema_version':'ltx-lab-stage-v2','owner':body['Labels'][LABEL],
                        'phase':'published','profile_id':spec.PROFILE_ID,'runtime_image_digest':image,
                        'runtime_recipe_version':RECIPE_VERSION,'archive':str(archive)}
                    new_raw={applied_path:ctl.packed(merged)+b'\n',DIRECTORY/'stage.json':ctl.packed(value)+b'\n',
                        DIRECTORY/'installer.json':ctl.packed(installer_value)+b'\n'}
                    ctl.private(applied_path,merged);ctl.private(DIRECTORY/'stage.json',value)
                    ctl.private(DIRECTORY/'installer.json',installer_value)
                    ctl.applied(self.docker)
                    upgrade_preserved(before,inventory(self.docker),old['Id'],new_id,retired)
                    journal['phase']='published';ctl.private(journal_path,journal)
                    return {**value,'retired_container_id':old['Id'],'retired_container_name':retired,
                        'old_revision_preserved_stopped':True,'model_starts':0,'generation_calls':0}
                except BaseException as error:
                    journal.update(phase='rollback_intent',error_class=type(error).__name__)
                    ctl.private(journal_path,journal)
                    try:
                        if not new_id:
                            candidate=self.docker.inspect(ctl.CELLS[spec.CELL].name)
                            if candidate and candidate['Id']!=old['Id']:
                                require(candidate['Config'].get('Labels',{}).get(LABEL)==body['Labels'][LABEL],
                                    'LAB_UPGRADE_PARTIAL_UNOWNED')
                                assert_body(candidate,body);new_id=candidate['Id']
                        if new_id:
                            row=self.docker.inspect(new_id)
                            require(row is not None and row['State']['Running']is False and row['Image']==image,'LAB_UPGRADE_PARTIAL_CHANGED')
                            self.docker.rename(new_id,ctl.CELLS[spec.CELL].name+'-unpublished-'+new_id[:12])
                        if renamed:self.docker.rename(old['Id'],ctl.CELLS[spec.CELL].name)
                        for path,old_raw in [(applied_path,old_applied_raw),(DIRECTORY/'stage.json',old_stage_raw),
                                            (DIRECTORY/'installer.json',old_installer_raw)]:
                            current=path.read_bytes()
                            require(current==old_raw or current==new_raw.get(path),'LAB_UPGRADE_ROLLBACK_CAS_CHANGED')
                            write_raw(path,old_raw)
                        ctl.applied(self.docker);journal['phase']='rolled_back'
                    except BaseException as rollback_error:
                        journal.update(phase='uncertain',rollback_error_class=type(rollback_error).__name__)
                    ctl.private(journal_path,journal)
                    raise


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['plan','build','stage','upgrade'])
    parser.add_argument('--weights',type=Path,default=ROOT.parent/'.cache/tulshe-models/LTX-2.5-49b093a3')
    parser.add_argument('--gpu-uuid',default='');parser.add_argument('--expected-current-image')
    parser.add_argument('--expected-current-executor');args=parser.parse_args();docker=ctl.Docker()
    try:
        installer=Installer(docker,args.weights,args.gpu_uuid)
        result=installer.upgrade(args.expected_current_image,args.expected_current_executor)if args.action=='upgrade'else getattr(installer,args.action)()
        print(json.dumps(result,sort_keys=True))
    finally:docker.client.close()


if __name__=='__main__':main()
