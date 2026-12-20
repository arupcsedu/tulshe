"""Build an isolated CPU-checked image or stage one new STOPPED GPU4 cell.

Neither operation starts a model, evicts a peer or revises the historical Story
and original-pilot images. Staging reuses the established journaled installer,
including exact create intent, preserved inventory and recoverable publication.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from infra.gpu import advanced_media as shared, story_video as existing, two_a100 as ctl
from infra.gpu.ltx25 import private_directory, new_file
from services.workers.media.native import private_ltx_profile as profile
from services.workers.media.native import story_video_spec as story
from services.model_lab import production

LABEL='com.tulshe.private-ltx-evaluation'
CPU_COMMAND=['/opt/ltx/bin/python','-B','-c',
    'from services.workers.media.native.conditioned_native_runtime import configure_cpu_threads; configure_cpu_threads(); '
    'import torch; from services.workers.media.native import private_ltx_profile, private_ltx_runtime, private_ltx_server, private_ltx_worker, private_ltx_adapter; '
    'from services.model_lab import production; '
    'from services.workers.media.native.story_ltx_binding import native_package_check; native_package_check(); '
    'assert not torch.cuda.is_initialized(); print("PRIVATE_LTX_SOURCE="+private_ltx_profile.source_digest()); '
    'print("PRIVATE_LTX_CPU_IMPORT_READY_NO_GPU_OR_MODEL_LOAD")']


def deployment(root):
    root=Path(root).absolute()
    profile.require(root.resolve()==root and (root/'.data/two-a100/applied.json').is_file(), 'PRIVATE_LTX_DEPLOYMENT')
    ctl.ROOT=root;ctl.STATE=root/'.data/two-a100';ctl.LAYOUT=root/'infra/gpu/two-a100.json'
    return root


def dockerfile():
    return '\n'.join(['FROM '+profile.BASE_IMAGE,'USER root','COPY . /app/',
        'RUN chmod -R a+rX /app/services /app/ml /app/infra',
        'WORKDIR /app','ENTRYPOINT []','CMD '+json.dumps(CPU_COMMAND,separators=(',',':')),''])


def build(area):
    """Explicit offline image build; the CPU probe has no NVIDIA DeviceRequest."""
    area=Path(area).absolute()
    profile.require(area.resolve()==area and not area.exists() and area.parent.is_dir(), 'PRIVATE_LTX_FRESH_BUILD_AREA')
    area.mkdir(mode=0o700);sources=profile.source_files()
    context=area/'context';context.mkdir(mode=0o700)
    for name,sha in sources.items():
        target=context/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,target)
        profile.require(profile.file_sha(target)==sha,'PRIVATE_LTX_BUILD_SOURCE_CHANGED')
    recipe={'schema_version':profile.SCHEMA,'base_image_id':profile.BASE_IMAGE,'sources':sources,
            'source_digest':profile.digest(sources),'dockerfile_sha256':hashlib.sha256(dockerfile().encode()).hexdigest()}
    recipe_digest=profile.digest(recipe);tag='tulshe/private-ltx-evaluation:'+recipe_digest[:20]
    (context/'Dockerfile').write_text(dockerfile())
    docker=ctl.Docker()
    try:
        base=docker.call('GET','/images/'+profile.BASE_IMAGE+'/json')
        profile.require(base.get('Id')==profile.BASE_IMAGE,'PRIVATE_LTX_BASE_IMAGE_CHANGED')
        command=['docker','build','--network=none','--pull=false','--label',LABEL+'='+recipe_digest,
                 '--label',LABEL+'.source='+recipe['source_digest'],'-t',tag,str(context)]
        result=subprocess.run(command,capture_output=True,timeout=600)
        with (area/'build.log').open('xb')as stream:stream.write(result.stdout+result.stderr)
        (area/'build.log').chmod(0o600)
        profile.require(result.returncode==0,'PRIVATE_LTX_BUILD_FAILED')
        image=docker.call('GET','/images/'+tag+'/json')
        profile.require(image['Config']['Labels'].get(LABEL)==recipe_digest,'PRIVATE_LTX_IMAGE_CHANGED')
        probe=subprocess.run(['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL',
            '--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}',
            '--cpus','4','--memory','12g','--pids-limit','256','--env','CUDA_VISIBLE_DEVICES=',
            '--env','NVIDIA_VISIBLE_DEVICES=void','--env','PYTHONDONTWRITEBYTECODE=1',
            '--tmpfs','/tmp:rw,exec,nosuid,nodev,size=1g,mode=1777',image['Id']],capture_output=True,timeout=300)
        with (area/'cpu-import.log').open('xb')as stream:stream.write(probe.stdout+probe.stderr)
        (area/'cpu-import.log').chmod(0o600)
        profile.require(probe.returncode==0 and b'PRIVATE_LTX_CPU_IMPORT_READY_NO_GPU_OR_MODEL_LOAD'in probe.stdout
                        and ('PRIVATE_LTX_SOURCE='+recipe['source_digest']).encode()in probe.stdout,
                        'PRIVATE_LTX_CPU_IMPORT_FAILED')
        profile.require(profile.source_files()==sources,'PRIVATE_LTX_BUILD_SOURCE_CHANGED')
        record={**recipe,'recipe_digest':recipe_digest,'runtime_image_digest':image['Id'],
                'executor_digest':recipe['source_digest'],'cpu_package_ready':True,'model_starts':0,'gpu_calls':0}
        profile.atomic(area/'image.json',record,exclusive=True)
        return {'image_record':str(area/'image.json'),'runtime_image_digest':image['Id'],
                'executor_digest':recipe['source_digest'],'model_starts':0,'gpu_calls':0}
    finally:docker.client.close()


def profile_directory(project_root,device=4,namespace=None):
    device=profile.physical_device(device)
    profile.require(namespace is None or type(namespace)is str and re.fullmatch(r'[a-z][a-z0-9-]{0,31}',namespace),
                    'PRIVATE_LTX_INSTALL_NAMESPACE')
    name='private-ltx-evaluation-gpu0'if device==0 else'private-ltx-evaluation'
    return Path(project_root)/'.data'/(name+('-'+namespace if namespace is not None else''))/'profile'


class Installer(existing.Installer):
    """Independent cell/config with the existing durable stopped-create journal."""
    def __init__(self,docker,*,project_root,weights,image_record,adapter_store,gpu_uuid,device=4,namespace=None):
        self.docker=docker;self.project_root=Path(project_root)
        self.device=profile.physical_device(device);self.port=profile.port(self.device)
        self.capability_id='video-ltx25';self.p={**story.profile('video-ltx25'),'port':self.port}
        self.key=profile.cell(self.device);self.engine='ltx'
        self.directory=profile_directory(self.project_root,self.device,namespace)
        self.keys=self.directory.parent/'keys'
        self.requests=self.directory.parent/'requests'
        self.checkpoint=Path(weights).absolute();self.adapter_store=Path(adapter_store).absolute()
        profile.require(self.checkpoint.resolve()==self.checkpoint and self.adapter_store.resolve()==self.adapter_store
                        and self.adapter_store.is_dir() and not self.adapter_store.stat().st_mode&0o077,
                        'PRIVATE_LTX_MODEL_OR_ADAPTER_DIRECTORY')
        profile.require(profile.UUID.fullmatch(gpu_uuid),'PRIVATE_LTX_GPU_UUID')
        self.uuid=gpu_uuid;self.readiness_path=Path(image_record).absolute()
        self.readiness_raw=profile.private_read(self.readiness_path)
        self.readiness=self.readiness_record(self.readiness_raw)
        self.image=self.readiness['runtime_image_digest'];self.source=self.readiness['executor_digest']
        self.journal_path=self.directory/'stage.json';self.last_journal=None

    def readiness_record(self,raw):
        value=json.loads(raw)
        profile.require(value.get('schema_version')==profile.SCHEMA
                        and value.get('base_image_id')==profile.BASE_IMAGE
                        and value.get('cpu_package_ready')is True and value.get('gpu_calls')==0
                        and value.get('sources')==profile.source_files()
                        and value.get('executor_digest')==profile.source_digest(), 'PRIVATE_LTX_IMAGE_READINESS')
        return value

    def image_metadata(self):
        row=self.docker.call('GET','/images/'+self.image+'/json');cfg=row.get('Config',{})
        profile.require(row.get('Id')==self.image and cfg.get('Labels',{}).get(LABEL)==self.readiness['recipe_digest']
                        and cfg.get('Labels',{}).get(LABEL+'.source')==self.source
                        and cfg.get('Entrypoint')in(None,[])and cfg.get('Cmd')==CPU_COMMAND
                        and cfg.get('WorkingDir')=='/app' and cfg.get('Volumes')in(None,{}),
                        'PRIVATE_LTX_PREBUILT_IMAGE_CHANGED')
        return row

    def _keys(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        private_directory(self.directory.parent);private_directory(self.keys);private_directory(self.requests)
        for role in ['signing','receipt']:
            private=self.keys/(role+'-private.pem');public=self.keys/(role+'-public.pem')
            if private.exists()or public.exists():
                key=serialization.load_pem_private_key(profile.private_read(private),password=None)
                profile.require(isinstance(key,Ed25519PrivateKey)and profile.private_read(public)==key.public_key().public_bytes(
                    serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo),'PRIVATE_LTX_KEY_CHANGED')
            else:
                key=Ed25519PrivateKey.generate()
                new_file(private,key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
                new_file(public,key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))

    def launch(self):
        value={'schema_version':profile.SCHEMA,'runtime_image_digest':self.image,'executor_digest':self.source,
                'binding_source_digest':production.source_digest(),'story_source_digest':story.source_digest(),
                'physical_uuid':self.uuid,'story_profile':{**story.launch_profile('video-ltx25'),
                    'runtime_image_digest':self.image,'max_execution_seconds':profile.MAX_SECONDS,
                    'private_evaluation_worker':profile.WORKER_MODULE},
                'adapter_store':'/registry','signing_public_key_file':'/run/signing-public.pem',
                'receipt_private_key_file':'/run/receipt-private.pem',
                'signing_public_key_sha256':profile.file_sha(self.keys/'signing-public.pem'),
                'receipt_public_key_sha256':profile.file_sha(self.keys/'receipt-public.pem')}
        if self.device==0:
            value['physical_device']=0
            value['story_profile'].update(private_physical_device=0,private_gpu_uuid=self.uuid)
        return value

    def config(self,token):
        value=self.launch();path=self.directory/'profile.json'
        if path.exists():profile.require(profile.load(path)==value,'PRIVATE_LTX_LAUNCH_CHANGED')
        else:new_file(path,profile.packed(value))
        # Base installer expects this disabled metadata file; it grants no route.
        runtime=self.directory/'runtime.json';value={'schema_version':profile.SCHEMA,'enabled':False}
        if runtime.exists():profile.require(profile.load(runtime)==value,'PRIVATE_LTX_LAUNCH_CHANGED')
        else:new_file(runtime,profile.packed(value))

    def cell_body(self,template,token,owner,metadata):
        body=super().cell_body(template,token,owner,metadata)
        body['Entrypoint']=['/opt/ltx/bin/python','-B','-m','services.workers.media.native.private_ltx_server']
        body['Env'] += ['TULSHE_PRIVATE_LTX_TOKEN_FILE=/run/service.token']
        body['Labels'][LABEL]=owner
        if self.device==0:
            env=dict(item.split('=',1)for item in body['Env'])
            env.update(NVIDIA_VISIBLE_DEVICES='0',TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE='0',
                       TULSHE_STORY_PHYSICAL_DEVICE='0',TULSHE_STORY_RESOURCE_POOL_ID='gpu-image',
                       TULSHE_MEDIA_GPU_LOCK='/shared/gpu0.lock')
            body['Env']=[key+'='+value for key,value in sorted(env.items())]
            for mount in body['HostConfig']['Mounts']:
                if mount['Target']=='/shared':mount['Source']=str(ctl.STATE/'devices/0')
        body['HostConfig']['Mounts'] += [
            {'Type':'bind','Source':str(self.adapter_store),'Target':'/registry','ReadOnly':True,'BindOptions':{'Propagation':'rprivate'}},
            {'Type':'bind','Source':str(self.keys/'signing-public.pem'),'Target':'/run/signing-public.pem','ReadOnly':True,'BindOptions':{'Propagation':'rprivate'}},
            {'Type':'bind','Source':str(self.keys/'receipt-private.pem'),'Target':'/run/receipt-private.pem','ReadOnly':True,'BindOptions':{'Propagation':'rprivate'}}]
        return body

    def plan(self):
        self.current_readiness();cell=ctl.CELLS.get(self.key)
        profile.require(cell is not None and (cell.name,cell.device,cell.port,cell.upstream,cell.free_mib)==
                        ('tulshe-private-ltx-eval-gpu'+str(self.device),self.device,self.port,self.port,73728),'PRIVATE_LTX_CONTROLLER_PROFILE')
        applied=ctl.applied(self.docker);ctl.layout();self.image_metadata()
        profile.require('wan'in applied['cells'],'PRIVATE_LTX_TEMPLATE_REQUIRED')
        template=self.docker.inspect(applied['cells']['wan']['id']);ctl.attest_clone('wan',template,applied['cells']['wan'])
        profile.require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal')is True,
                        'PRIVATE_LTX_INTERNAL_NETWORK')
        self.verify_checkpoint()
        return {'profile':self.key,'capability_id':self.capability_id,'already_installed':self.key in applied['cells'],
                'image':self.image,'source_digest':self.source,'model_starts':0,'generation_calls':0,'build_calls':0}

    def stage(self):
        self._keys()
        result=super().stage()
        record=ctl.applied(self.docker)['cells'][self.key]
        stage={'schema_version':profile.SCHEMA,'profile_id':profile.PROFILE_ID,'container_id':record['id'],
               'runtime_image_digest':self.image,'executor_digest':self.source,
               'runtime_profile_sha256':profile.file_sha(self.directory/'profile.json'),
               'signing_public_key_sha256':profile.file_sha(self.keys/'signing-public.pem'),
               'receipt_public_key_sha256':profile.file_sha(self.keys/'receipt-public.pem')}
        if self.device==0:stage['physical_device']=0
        stage_file=self.directory.parent/'native-stage.json'
        if stage_file.exists():profile.require(profile.load(stage_file)==stage,'PRIVATE_LTX_STAGE_CHANGED')
        else:profile.atomic(stage_file,stage,exclusive=True)
        client={'schema_version':profile.SCHEMA,'runtime_profile_file':str(self.directory/'profile.json'),
                'stage_file':str(stage_file),'signing_private_key_file':str(self.keys/'signing-private.pem'),
                'receipt_public_key_file':str(self.keys/'receipt-public.pem'),
                'service_token_file':str(self.directory/'service.token'),'requests_root':str(self.requests),
                'base_url':'http://127.0.0.1:'+str(self.port)}
        client_file=self.directory.parent/'client.json'
        if client_file.exists():profile.require(profile.load(client_file)==client,'PRIVATE_LTX_CLIENT_CHANGED')
        else:profile.atomic(client_file,client,exclusive=True)
        return {**result,'client_config':str(client_file),'profile_id':profile.PROFILE_ID}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['build','plan','stage']);parser.add_argument('--area',type=Path)
    parser.add_argument('--deployment-root',type=Path,default=ROOT);parser.add_argument('--weights',type=Path)
    parser.add_argument('--image-record',type=Path);parser.add_argument('--adapter-store',type=Path)
    parser.add_argument('--gpu-uuid');parser.add_argument('--device',type=int,choices=[0,4],default=4);parser.add_argument('--namespace');args=parser.parse_args()
    if args.action=='build':
        profile.require(args.area is not None,'PRIVATE_LTX_BUILD_AREA_REQUIRED');print(json.dumps(build(args.area)));return
    profile.require(all(value is not None for value in [args.weights,args.image_record,args.adapter_store,args.gpu_uuid]),
                    'PRIVATE_LTX_OPERATOR_ARGUMENTS')
    root=deployment(args.deployment_root);docker=ctl.Docker()
    try:
        installer=Installer(docker,project_root=root,weights=args.weights,image_record=args.image_record,
                            adapter_store=args.adapter_store,gpu_uuid=args.gpu_uuid,device=args.device,namespace=args.namespace)
        print(json.dumps(installer.plan()if args.action=='plan'else installer.stage()))
    finally:docker.client.close()


if __name__=='__main__':main()
