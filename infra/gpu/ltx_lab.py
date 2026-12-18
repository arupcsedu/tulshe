"""Build and stage only a NEW stopped lab cell through the canonical registry.

No operation in this installer starts a model, evicts a peer or replaces an
existing image/container. CPU checks run without NVIDIA devices or networking.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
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
    def build(self):
        with ctl.exclusive():
            self.plan();private_dir(DIRECTORY)
            base=self.docker.call('GET','/images/'+spec.BASE_IMAGE+'/json')
            require(base.get('Id')==spec.BASE_IMAGE,'LAB_EXACT_OFFLINE_BASE')
            labels=base.get('Config',{}).get('Labels')or{}
            require(labels.get('com.tulshe.ltx25.upstream_git')==spec.base.NATIVE_SOURCE_REVISION,
                    'LAB_BASE_UPSTREAM_SOURCE')
            files=source_files();recipe={'base_image':spec.BASE_IMAGE,'source_sha256':files,
                'native_source_revision':spec.base.NATIVE_SOURCE_REVISION,'python':'/opt/ltx/bin/python'}
            checksum=spec.digest(recipe);tag='tulshe/ltx-lab:'+checksum[:20]
            context=private_dir(DIRECTORY/('build-'+checksum[:20]))
            for name,expected in files.items():
                target=context/name;target.parent.mkdir(parents=True,exist_ok=True)
                require(not target.is_symlink(),'LAB_BUILD_SCOPE');shutil.copyfile(ROOT/name,target);target.chmod(0o644)
                for parent in target.parents:
                    if parent==context:break
                    parent.chmod(0o755)
                require(spec.file_sha(target)==expected,'LAB_BUILD_CHANGED')
            dockerfile='\n'.join(['FROM '+spec.BASE_IMAGE,'COPY ml /opt/tulshe/ml','COPY services /opt/tulshe/services',
                'ENV PYTHONPATH=/opt/tulshe:/opt/ltx-src/packages/ltx-core/src:/opt/ltx-src/packages/ltx-trainer/src',
                'ENV OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 NUMEXPR_NUM_THREADS=4'])+'\n'
            (context/'Dockerfile').write_text(dockerfile);(context/'Dockerfile').chmod(0o600)
            require({str(p.relative_to(context))for p in context.rglob('*')if p.is_file()}==set(files)|{'Dockerfile'},'LAB_BUILD_CLOSURE')
            result=subprocess.run(['docker','build','--network','none','--pull=false','--label',LABEL+'='+checksum,
                '--label','com.tulshe.ltx-lab.executor_digest='+spec.source_digest(),'-t',tag,str(context)],
                capture_output=True,text=True,timeout=300,check=True)
            (DIRECTORY/'build.log').write_text(result.stdout+result.stderr);(DIRECTORY/'build.log').chmod(0o600)
            image=self.docker.call('GET','/images/'+tag+'/json')
            require(image['RootFS']['Layers'][:len(base['RootFS']['Layers'])]==base['RootFS']['Layers']
                and image.get('Config',{}).get('Labels',{}).get(LABEL)==checksum and source_files()==files,'LAB_IMAGE_CHANGED')
            code='import torch,json; from ml.ltx_lab import spec,protocol,worker,engine; from ltx_trainer.model_loader import load_transformer,load_text_encoder,load_video_vae_decoder; from ml.ltx_lab.cpu_probe import run; print(json.dumps(run(),sort_keys=True)); assert not torch.cuda.is_initialized(); print("LTX_LAB_CPU_IMPORT_READY_NO_GPU_OR_MODEL_LOAD")'
            check=subprocess.run(['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL',
                '--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}',
                '--env','CUDA_VISIBLE_DEVICES=','--env','NVIDIA_VISIBLE_DEVICES=void','--env','PYTHONDONTWRITEBYTECODE=1',
                '--tmpfs','/tmp:rw,nosuid,nodev,size=67108864,mode=1777','--entrypoint','/opt/ltx/bin/python',
                image['Id'],'-B','-c',code],capture_output=True,text=True,timeout=120,check=True)
            (DIRECTORY/'cpu-import.log').write_text(check.stdout+check.stderr);(DIRECTORY/'cpu-import.log').chmod(0o600)
            value={'schema_version':'ltx-lab-image-readiness-v1','runtime_image_digest':image['Id'],
                'base_image_digest':spec.BASE_IMAGE,'executor_digest':spec.source_digest(),
                'native_source_revision':spec.base.NATIVE_SOURCE_REVISION,'source_sha256':files,
                'cpu_package_ready':True,'model_loads':0,'gpu_calls':0}
            ctl.private(DIRECTORY/'image-readiness.json',value);return value
    def body(self, template, image, owner):
        require(os.getuid()!=0 and template['Config'].get('User')==f'{os.getuid()}:{os.getgid()}','LAB_NONROOT_OWNER')
        require(ctl.device_ids(template)==[4] and self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,'LAB_TEMPLATE_SCOPE')
        require(__import__('re').fullmatch(r'GPU-[a-fA-F0-9-]{36}',self.uuid),'LAB_GPU_UUID')
        body=ctl.creation_body(spec.CELL,template);body.update(Image=image,Entrypoint=['/opt/ltx/bin/python'],
            Cmd=['-B','-m','ml.ltx_lab.worker'],WorkingDir='/opt/tulshe',Healthcheck={'Test':['NONE']})
        body.pop('Volumes',None);body['Labels'].update({LABEL:owner,'com.tulshe.ltx-lab.executor_digest':spec.source_digest()})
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
            NUMEXPR_NUM_THREADS='4',HOME='/scratch/home',HF_HOME='/scratch/hf',TMPDIR='/scratch',
            XDG_CACHE_HOME='/scratch/cache',TORCHINDUCTOR_CACHE_DIR='/scratch/inductor')
        body['Env']=[k+'='+v for k,v in env.items()]
        runtime=private_dir(DIRECTORY/'runtime')
        mounts={'/runtime':(runtime,False),'/models':(self.weights,True),
            '/shared':(ctl.STATE/'devices/4',False),'/run/lab.token':(DIRECTORY/'service.token',True),
            '/run/lab-public.pem':(DIRECTORY/'signing-public.pem',True)}
        body['HostConfig'].update(Binds=None,Memory=96*1024**3,MemorySwap=96*1024**3,
            Tmpfs={'/scratch':f'rw,noexec,nosuid,nodev,size=8g,mode=0700,uid={os.getuid()},gid={os.getgid()}'},
            Mounts=[{'Type':'bind','Source':str(source),'Target':target,'ReadOnly':ro,
                'BindOptions':{'Propagation':'rprivate'}}for target,(source,ro)in mounts.items()])
        return body
    def stage(self):
        with ctl.exclusive():
            self.plan();private_dir(DIRECTORY);deployment=ctl.applied(self.docker)
            require(spec.CELL not in deployment['cells'],'LAB_ALREADY_INSTALLED_NO_REPLACEMENT')
            require(self.docker.inspect(ctl.CELLS[spec.CELL].name)is None,'LAB_UNOWNED_CONTAINER')
            spec.verify_base(self.weights)
            ready=json.loads(private_file(DIRECTORY/'image-readiness.json').read_bytes())
            require(ready.get('executor_digest')==spec.source_digest()and ready.get('source_sha256')==source_files()
                and ready.get('cpu_package_ready')is True,'LAB_IMAGE_NOT_READY')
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
            require(row['State']['Running']is False and row['Image']==image,'LAB_STOPPED_CELL_REQUIRED')
            record={'id':row['Id'],'image':row['Image'],'original_id':template['Id'],
                'original_name':ctl.CELLS[TEMPLATE].name,'assigned_device':4,'fingerprint':ctl.fingerprint(row)}
            ctl.attest_clone(spec.CELL,row,record);preserved(before,inventory(self.docker),[ident])
            publish(self.docker,spec.CELL,record,journal,journal_path)
            value={'schema_version':'ltx-lab-stage-v1','profile_id':spec.PROFILE_ID,'container_id':ident,
                'runtime_image_digest':image,'executor_digest':spec.source_digest(),
                'base_checkpoint_digest':spec.base.CHECKPOINT_DIGEST,'enabled':False,'qualified':False}
            value['stage_digest']=spec.digest(value);ctl.private(DIRECTORY/'stage.json',value)
            return {**value,'model_starts':0,'generation_calls':0,'installed_stopped':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['plan','build','stage'])
    parser.add_argument('--weights',type=Path,default=ROOT.parent/'.cache/tulshe-models/LTX-2.5-49b093a3')
    parser.add_argument('--gpu-uuid',default='');args=parser.parse_args();docker=ctl.Docker()
    try:print(json.dumps(getattr(Installer(docker,args.weights,args.gpu_uuid),args.action)(),sort_keys=True))
    finally:docker.client.close()


if __name__=='__main__':main()
