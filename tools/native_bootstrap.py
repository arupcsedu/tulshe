#!/usr/bin/env python3
"""Create a fresh stopped two-A100 deployment from a reviewed public template.

This tool never starts/stops, renames/removes, pulls/builds, activates a feature,
connects to an application database, or imports an old deployment's credentials.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STORE = Path('.data/native-bootstrap/control')
OWNER = 'com.tulshe.native-bootstrap'
MAX_JSON = 32 * 1024**2
HEX = re.compile('[a-f0-9]{64}')
IDENT = re.compile('[a-z][a-z0-9_-]{0,63}')
PLACEHOLDER = re.compile(r'\$\{([^{}]+)\}')
TOP = {'schema_version','profile','required_uid','required_gid','layout_sha256','source_files',
       'directories','files','weights','networks','cells','runtime_environment'}


class Error(RuntimeError): pass
def require(value, code):
    if not value: raise Error(code)
def packed(value): return json.dumps(value, sort_keys=True, separators=(',',':')).encode()
def sha(raw): return hashlib.sha256(raw).hexdigest()
def digest(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream,'sha256').hexdigest()


def relative(value, *, data=False, shared=False):
    require(type(value) is str and value and not Path(value).is_absolute() and '\\' not in value
            and all(p not in ('','.','..') for p in value.split('/')), 'INVALID_RELATIVE_PATH')
    path=Path(value)
    require(not data or (path.parts[0]=='.data' and len(path.parts)>1
            and not path.is_relative_to(STORE) and (path.parts[1]!='two-a100'or(shared and value in('.data/two-a100/devices/0','.data/two-a100/devices/4')))
            and path!=Path('.data/runtime-env.json')), 'GENERATED_PATH_OUTSIDE_NEW_DATA')
    return path


def regular(path, maximum=None):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and
            (maximum is None or info.st_size<=maximum), 'REGULAR_SINGLE_LINK_FILE_REQUIRED')
    return info


def canonical(path):
    require(path.is_absolute() and path.resolve(strict=True)==path, 'CANONICAL_EXISTING_PATH_REQUIRED')
    return path


def pin(path, *, private=False, contents=False):
    info=path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and info.st_uid==os.getuid()
            and (not private or stat.S_IMODE(info.st_mode)==(0o700 if stat.S_ISDIR(info.st_mode) else 0o600)),
            'PATH_OWNER_OR_PERMISSIONS_CHANGED')
    require(stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink==1), 'UNSUPPORTED_PATH_TYPE')
    out={'device':info.st_dev,'inode':info.st_ino,'uid':info.st_uid,'mode':stat.S_IMODE(info.st_mode)}
    if stat.S_ISREG(info.st_mode):
        out.update(size=info.st_size,mtime_ns=info.st_mtime_ns,ctime_ns=info.st_ctime_ns)
        if contents: out['sha256']=digest(path)
    return out


def weight_pin(path):
    value=pin(path)
    if path.is_dir():
        info=path.stat();value.update(mtime_ns=info.st_mtime_ns,ctime_ns=info.st_ctime_ns)
    return value


def authenticated_weight(path,size,expected):
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(descriptor,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode)and before.st_nlink==1 and before.st_uid==os.getuid()
                and before.st_size==size,'WEIGHT_REGULAR_SIZE_REQUIRED')
        actual=hashlib.file_digest(stream,'sha256').hexdigest();after=os.fstat(stream.fileno())
    fields=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
    require(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)
            and tuple(getattr(path.lstat(),k)for k in fields)==tuple(getattr(after,k)for k in fields)
            and actual==expected,'WEIGHT_BYTES_OR_OPEN_FILE_CHANGED')
    return {'device':after.st_dev,'inode':after.st_ino,'uid':after.st_uid,'mode':stat.S_IMODE(after.st_mode),
            'size':after.st_size,'mtime_ns':after.st_mtime_ns,'ctime_ns':after.st_ctime_ns,'sha256':actual}


def write_new(path, value, *, raw=False):
    data=value if raw else packed(value)+b'\n'
    parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fd=os.open(path.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
        with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.fsync(parent)
    finally:os.close(parent)


def mkdir_private(path,root):
    require(path.is_relative_to(root/'.data'),'PRIVATE_DIRECTORY_OUTSIDE_DATA')
    for current in reversed([path,*path.parents]):
        if not current.is_relative_to(root/'.data')or current==root/'.data':continue
        if not current.exists()and not current.is_symlink():current.mkdir(mode=0o700)
        pin(current,private=True)


def read_json(path, *, private=False):
    info=regular(path,MAX_JSON)
    require(not private or (info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o600), 'PRIVATE_JSON_REQUIRED')
    return json.loads(path.read_bytes())


def source_guard(template, root):
    require(sha((root/'infra/gpu/two-a100.json').read_bytes())==template['layout_sha256'],'LAYOUT_SOURCE_CHANGED')
    for name,expected in template['source_files'].items():
        path=root/relative(name)
        require(path.resolve(strict=True)==path and regular(path).st_size<=MAX_JSON
                and digest(path)==expected,'REVIEWED_SOURCE_CHANGED')


def validate(template, ctl):
    require(type(template) is dict and set(template)==TOP and template['schema_version']=='1.0.0'
            and template['profile']=='two-a100' and template['required_uid']==1006
            and template['required_gid']==1006 and HEX.fullmatch(template['layout_sha256']), 'TEMPLATE_SCHEMA_CHANGED')
    require(type(template['source_files']) is dict and template['source_files']
            and all(type(v) is str and HEX.fullmatch(v) for v in template['source_files'].values()),'SOURCE_PINS_REQUIRED')
    for category in ('directories','files','weights','networks','cells','runtime_environment'):
        require(type(template[category]) is dict,'TEMPLATE_MAP_REQUIRED')
    # The published V1 template remains the exact original 21-cell closure.
    # Later optional profiles have their own stopped-only installers; merely
    # adding a controller key must not silently expand this immutable release.
    require(set(template['cells'])in(ctl.REBUILD_V1_CELLS,ctl.REBUILD_V2_CELLS),
            'EXACT_PUBLISHED_CELL_REGISTRY_REQUIRED')
    require(template['networks'] and len(template['networks'])<=32,'INTERNAL_NETWORKS_REQUIRED')
    paths=[]
    for category in ('directories','files'):
        for ident,item in template[category].items():
            require(IDENT.fullmatch(ident) and type(item) is dict,'INVALID_GLOBAL_ID')
            path=relative(item['path'],data=True,shared=category=='directories');paths.append(path)
            if category=='directories':require(set(item)=={'path'},'DIRECTORY_SCHEMA_CHANGED')
            else:
                kinds={'token':{'path','kind'},'json':{'path','kind','content'},
                       'ed25519-public':{'path','kind','private_path'},'external-json':{'path','kind','content'}}
                require(item.get('kind')in kinds and set(item)==kinds[item['kind']],'FILE_SCHEMA_CHANGED')
                if item['kind']=='ed25519-public':paths.append(relative(item['private_path'],data=True))
                if item['kind']=='external-json':require(item['path']=='.data/decode-runtime.json','ONLY_PUBLIC_DECODE_EXTERNAL_CONFIG_ALLOWED')
    require(len(paths)==len(set(paths)),'DUPLICATE_GENERATED_PATH')
    for ident,spec in template['networks'].items():
        require(IDENT.fullmatch(ident) and type(spec) is dict and spec.get('Driver')=='bridge'
                and spec.get('Internal') is True and set(spec)<={'Driver','Internal','EnableIPv6'}
                and spec.get('EnableIPv6',False)is False,'INTERNAL_FRESH_NETWORK_REQUIRED')
    for key,item in template['cells'].items():
        require(type(item) is dict and set(item)=={'body'},'CELL_SCHEMA_CHANGED')
        body=item['body'];host=body.get('HostConfig',{});cell=ctl.CELLS[key]
        require(type(body) is dict and HEX.fullmatch(str(body.get('Image','')).removeprefix('sha256:'))
                and body['Image'].startswith('sha256:') and body.get('User') in ('1006','1006:1006'), 'PINNED_IMAGE_AND_OWNER_REQUIRED')
        require(host.get('ReadonlyRootfs') is True and host.get('Privileged') is False
                and host.get('CapDrop')==['ALL'] and not host.get('CapAdd')
                and not host.get('PortBindings') and not host.get('Devices')
                and host.get('AutoRemove') is False and host.get('RestartPolicy')=={'Name':'no','MaximumRetryCount':0}, 'CELL_ISOLATION_CHANGED')
        require(ctl.device_ids({'HostConfig':host})==[cell.device]
                and host['DeviceRequests'][0].get('Capabilities')==[['gpu']]
                and host['DeviceRequests'][0].get('Driver')=='nvidia','EXACT_PHYSICAL_0_4_REQUIRED')
        require(not host.get('Binds') and type(host.get('Mounts')) is list
                and all(m.get('Type')=='bind' for m in host['Mounts']), 'EXPLICIT_BIND_MOUNTS_REQUIRED')
        mounts=host['Mounts'];targets=[m.get('Target')for m in mounts]
        require(len(targets)==len(set(targets))and all(type(t)is str and t.startswith('/')for t in targets),'UNIQUE_ABSOLUTE_MOUNT_TARGETS_REQUIRED')
        shared_sources={f'${{STATE}}/devices/{cell.device}'}|{f'${{DIR:{ident}}}'for ident,item in template['directories'].items()
                        if item['path']==f'.data/two-a100/devices/{cell.device}'}
        require(sum(m.get('Target')=='/shared' and m.get('Source')in shared_sources and not m.get('ReadOnly',False) for m in mounts)==1, 'EXACT_SHARED_LOCK_MOUNT_REQUIRED')
        for mount in mounts:
            source=mount.get('Source','')
            allowed=source=='${ROOT}'or source.startswith('${ROOT}/')or source==f'${{STATE}}/devices/{cell.device}'
            for category,prefix in (('files','FILE'),('directories','DIR'),('weights','WEIGHT')):
                allowed=allowed or source in {f'${{{prefix}:{ident}}}'for ident in template[category]}
            require(allowed,'MOUNT_SOURCE_MUST_BE_DECLARED')
            require(mount.get('ReadOnly')is True or source==f'${{STATE}}/devices/{cell.device}'
                    or source in {f'${{DIR:{ident}}}'for ident in template['directories']},'ONLY_NEW_RUNTIME_AND_SHARED_MOUNTS_WRITABLE')
        require(any(m.get('Target')=='/models'or m.get('Target','').startswith('/models/')for m in mounts),'READONLY_MODEL_MOUNT_REQUIRED')
        env=dict(v.split('=',1)for v in body.get('Env',[])if'='in v)
        require(env.get('NVIDIA_VISIBLE_DEVICES')==str(cell.device)and env.get('CUDA_VISIBLE_DEVICES')=='0','GPU_ENVIRONMENT_MAPPING_CHANGED')
        network=host.get('NetworkMode','')
        require(network in {f'${{NETWORK:{ident}}}' for ident in template['networks']},'EXPLICIT_INTERNAL_NETWORK_REQUIRED')
        require(not body.get('Volumes'),'ANONYMOUS_VOLUMES_FORBIDDEN')
    env=template['runtime_environment']
    require(all(type(k) is str and type(v) is str and re.fullmatch('[A-Z][A-Z0-9_]*',k) for k,v in env.items())
            and 'DATABASE_URL' not in env and all(v=='0' for k,v in env.items() if k.endswith('_ENABLED'))
            and env.get('TULSHE_GPU_PROFILE')=='two-a100','DEFAULT_OFF_NATIVE_ONLY_ENV_REQUIRED')
    return template


def hardware():
    rows={}
    for device in (0,4):
        result=subprocess.run(['nvidia-smi','-i',str(device),'--query-gpu=index,name,uuid,memory.total','--format=csv,noheader,nounits'],check=True,capture_output=True,text=True,timeout=10)
        parts=[p.strip() for p in result.stdout.strip().split(',')]
        require(len(parts)==4 and parts[0]==str(device) and 'A100' in parts[1]
                and re.fullmatch('GPU-[a-f0-9-]{36}',parts[2]) and int(parts[3])>=80000,'PHYSICAL_A100_80GB_0_AND_4_REQUIRED')
        rows[str(device)]={'index':device,'name':parts[1],'uuid':parts[2],'memory_mib':int(parts[3])}
    require(rows['0']['uuid']!=rows['4']['uuid'],'DISTINCT_PHYSICAL_DEVICES_REQUIRED')
    return rows


def ports_free(ctl):
    for port in sorted({c.port for c in ctl.CELLS.values()}):
        with socket.socket() as listener:listener.bind(('127.0.0.1',port))


def weight_inventory(template, weights_root):
    canonical(weights_root);out={};roots={}
    for ident,item in template['weights'].items():
        require(IDENT.fullmatch(ident) and type(item) is dict and set(item)=={'relative_path','manifest'},'WEIGHT_SCHEMA_CHANGED')
        root=canonical(weights_root/relative(item['relative_path']));require(root.is_dir(),'WEIGHT_DIRECTORY_REQUIRED')
        manifest=item['manifest'];require(type(manifest) is dict and type(manifest.get('files')) is list and 0<len(manifest['files'])<=100000,'CLOSED_WEIGHT_MANIFEST_REQUIRED')
        seen=set()
        for row in manifest['files']:
            require(type(row) is dict and set(row)=={'file','size_bytes','sha256'} and type(row['size_bytes']) is int and row['size_bytes']>=0
                    and type(row['sha256']) is str and HEX.fullmatch(row['sha256']),'WEIGHT_FILE_SCHEMA_CHANGED')
            name=relative(row['file']);require(name not in seen,'DUPLICATE_WEIGHT_PATH');seen.add(name)
            path=canonical(root/name)
            out[str(path)]=authenticated_weight(path,row['size_bytes'],row['sha256'])
        actual=set();directories=[root]
        for path in root.rglob('*'):
            require(path.resolve(strict=True)==path,'WEIGHT_SYMLINK_REFUSED')
            if path.is_dir():directories.append(path)
            else:regular(path);actual.add(path.relative_to(root))
            require(len(actual)+len(directories)<=200000,'WEIGHT_TREE_TOO_LARGE')
        require(actual==seen,'UNLISTED_OR_MISSING_WEIGHT_FILE')
        for directory in directories:out[str(directory)]=weight_pin(directory)
        roots[ident]=str(root)
    return roots,out


def expand(value, bindings):
    if type(value) is str:
        def replacement(match):
            require(match[1] in bindings,'UNKNOWN_TEMPLATE_PLACEHOLDER')
            return bindings[match[1]]
        result=PLACEHOLDER.sub(replacement,value)
        require('${' not in result,'UNRESOLVED_TEMPLATE_PLACEHOLDER')
        return result
    if type(value) is dict:return {expand(k,bindings):expand(v,bindings) for k,v in value.items()}
    if type(value) is list:return [expand(v,bindings) for v in value]
    require(value is None or type(value) in (bool,int,float),'NON_JSON_TEMPLATE_VALUE')
    return value


def normalized_host(host):
    value=deepcopy(host)
    if value.get('OomKillDisable') is None and 'OomKillDisable'in value:value['OomKillDisable']=False
    for mount in value.get('Mounts')or[]:
        if mount.get('Type')=='bind' and 'ReadOnly'not in mount:mount['ReadOnly']=False
    return value


class Installer:
    def __init__(self,root,template_path,template_sha,weights_root,docker,ctl,*,observe=hardware,port_check=ports_free):
        self.root=root;self.template_path=template_path;self.template_sha=template_sha
        self.weights_root=weights_root;self.docker=docker;self.ctl=ctl;self.observe=observe;self.port_check=port_check
        self.store=root/STORE;self.state=root/'.data/two-a100'
    def template(self):
        raw=self.template_path.read_bytes();require(len(raw)<=MAX_JSON and sha(raw)==self.template_sha,'PUBLIC_TEMPLATE_HASH_CHANGED')
        return validate(json.loads(raw),self.ctl)
    def empty_host(self):
        require(os.getuid()==1006 and os.getgid()==1006,'CURRENT_PIPELINE_REQUIRES_UID_GID_1006')
        canonical(self.root)
        require(not (self.root/'.data/runtime-env.json').exists() and not (self.root/'.data/runtime-env.json').is_symlink(),'EXISTING_MAIN_RUNTIME_REFUSED')
    def fresh(self,template):
        self.empty_host();require(not self.state.exists() and not self.state.is_symlink() and not (self.root/'.data/native-bootstrap').exists(),'EXISTING_CONTROLLER_OR_BOOTSTRAP_REFUSED')
        data=self.root/'.data'
        require(not data.is_symlink() and (not data.exists()or data.is_dir()),'CANONICAL_DATA_PARENT_REQUIRED')
        generated=[*template['directories'].values(),*[v for v in template['files'].values()if v.get('kind')!='external-json']]
        for item in generated:
            path=self.root/relative(item['path'],data=True,shared=item in template['directories'].values())
            top=self.root/'.data'/path.relative_to(data).parts[0]
            require(not top.exists() and not top.is_symlink(),'EXISTING_GENERATED_ROOT_REFUSED')
            if item.get('kind')=='ed25519-public':
                private=self.root/relative(item['private_path'],data=True)
                private_top=self.root/'.data'/private.relative_to(data).parts[0]
                require(not private_top.exists()and not private_top.is_symlink(),'EXISTING_PRIVATE_KEY_ROOT_REFUSED')
        for cell in self.ctl.CELLS.values():require(self.docker.inspect(cell.name)is None,'EXISTING_CANONICAL_CELL_REFUSED')
    def external(self,item):
        require(item['path']=='.data/decode-runtime.json','UNRECOGNIZED_EXTERNAL_CONFIG')
        path=self.root/item['path'];value=read_json(path,private=True)
        require(set(value)==set(item['content'])|{'image_id'}and {k:v for k,v in value.items()if k!='image_id'}==item['content'],'PUBLIC_DECODER_CONFIGURATION_CHANGED')
        require(value.get('version')==1 and value.get('policy')=='decode-cell-v1'and value.get('network')=='none'and value.get('gpu')is False,'CPU_DECODER_BOUNDARY_CHANGED')
        from infra.sandbox.build import PINS
        require(value.get('tool_sha256')==PINS,'PUBLIC_DECODER_TOOL_PINS_CHANGED')
        names=['services/asset_processing/worker.py','infra/sandbox/Dockerfile','infra/sandbox/fonts.conf']
        require(value.get('source_sha256')=={name:digest(self.root/name)for name in names},'PUBLIC_DECODER_SOURCE_CHANGED')
        image=value.get('image_id','');require(image.startswith('sha256:')and HEX.fullmatch(image[7:]),'ACTUAL_LOCAL_DECODER_IMAGE_REQUIRED')
        metadata=self.docker.call('GET','/images/'+image+'/json');config=metadata.get('Config')or{}
        env=dict(v.split('=',1)for v in config.get('Env',[])if'='in v)
        require(metadata['Id']==image and config.get('User')=='65532:65532'and config.get('WorkingDir')=='/work'
                and config.get('Entrypoint')==['python','/opt/sandbox/worker.py']and not config.get('Volumes')
                and env.get('NVIDIA_VISIBLE_DEVICES')=='void'and env.get('CUDA_VISIBLE_DEVICES')=='','ACTUAL_CPU_DECODER_IMAGE_CONFIGURATION_REQUIRED')
        return value
    def prepare(self):
        template=self.template();self.fresh(template);source_guard(template,self.root)
        observed=self.observe();self.port_check(self.ctl)
        weights,weight_pins=weight_inventory(template,self.weights_root)
        images=sorted({c['body']['Image']for c in template['cells'].values()})
        for image in images:require(self.docker.call('GET','/images/'+image+'/json')['Id']==image,'EXACT_PRELOADED_IMAGE_REQUIRED')
        for item in template['files'].values():
            if item['kind']=='external-json':self.external(item)
        nonce=secrets.token_hex(16)
        # All external actions so far were observations. New filesystem state
        # starts with a durable immutable declaration, and is never auto-erased.
        data=self.root/'.data';data.mkdir(mode=0o700,exist_ok=True)
        (self.root/'.data/native-bootstrap').mkdir(mode=0o700);self.store.mkdir(mode=0o700)
        for name in ('intents','receipts'):(self.store/name).mkdir(mode=0o700)
        write_new(self.store/'preparation.json',{'schema_version':'1.0.0','nonce':nonce,'template_sha256':self.template_sha,
                  'configured_at':datetime.now(timezone.utc).isoformat(),'generation_calls':0,'model_starts':0})
        self.state.mkdir(mode=0o700)
        write_new(self.state/'controller.lock',b'',raw=True)
        for device in (0,4):
            folder=self.state/'devices'/str(device);mkdir_private(folder,self.root)
            for lock in ('gpu0.lock','gpu1.lock','gpu2.lock','gpu4.lock'):write_new(folder/lock,b'',raw=True)
        bindings={'ROOT':str(self.root),'STATE':str(self.state),'DEPLOYMENT':nonce,
                  'GPU0_UUID':observed['0']['uuid'],'GPU4_UUID':observed['4']['uuid']}
        bindings.update({'WEIGHT:'+k:v for k,v in weights.items()})
        networks={ident:'tulshe-native-'+nonce[:12]+'-'+ident for ident in template['networks']}
        bindings.update({'NETWORK:'+k:v for k,v in networks.items()})
        for ident,item in template['directories'].items():bindings['DIR:'+ident]=str(self.root/item['path'])
        for ident,item in template['files'].items():bindings['FILE:'+ident]=str(self.root/item['path'])
        for ident,item in template['files'].items():
            if item['kind']=='token':bindings['TOKEN:'+ident]=secrets.token_urlsafe(48)
        generated=[]
        for item in sorted(template['directories'].values(),key=lambda v:len(Path(v['path']).parts)):
            path=self.root/item['path'];mkdir_private(path,self.root);generated.append(path)
        for ident,item in template['files'].items():
            path=self.root/item['path'];mkdir_private(path.parent,self.root)
            if item['kind']=='token':write_new(path,(bindings['TOKEN:'+ident]+'\n').encode(),raw=True)
            elif item['kind']=='external-json':self.external(item)
            elif item['kind']=='ed25519-public':
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
                from cryptography.hazmat.primitives import serialization
                private=self.root/item['private_path'];mkdir_private(private.parent,self.root)
                key=Ed25519PrivateKey.generate()
                write_new(private,key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),raw=True)
                write_new(path,key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo),raw=True)
                generated.append(private)
            else:write_new(path,expand(item['content'],bindings))
            generated.append(path)
        bodies={}
        for key,item in template['cells'].items():
            body=expand(item['body'],bindings);original='fresh-'+nonce+'-'+key
            body['Labels']={**(body.get('Labels')or{}),self.ctl.LABEL:'two-a100','com.tulshe.two-a100-profile':key,
                            'com.tulshe.two-a100-original':original,OWNER:nonce}
            body['Hostname']=self.ctl.CELLS[key].name[:63]
            network=body['HostConfig']['NetworkMode']
            body['NetworkingConfig']={'EndpointsConfig':{network:{'Aliases':[self.ctl.CELLS[key].name]}}}
            bodies[key]=body
        env=expand(template['runtime_environment'],bindings)
        write_new(self.root/'.data/native-bootstrap/runtime-env.json',env);generated.append(self.root/'.data/native-bootstrap/runtime-env.json')
        paths={self.root,self.root/'.data',self.root/'.data/native-bootstrap',self.store,self.store/'intents',self.store/'receipts',self.state,self.state/'controller.lock',self.state/'devices',*generated}
        for generated_path in list(paths):
            if generated_path.is_relative_to(self.root/'.data'):
                paths.update(p for p in generated_path.parents if p.is_relative_to(self.root/'.data'))
        paths.update(self.state/'devices'/str(d)for d in(0,4))
        paths.update(self.state/'devices'/str(d)/name for d in(0,4)for name in('gpu0.lock','gpu1.lock','gpu2.lock','gpu4.lock'))
        pins={str(p):pin(p,private=p!=self.root and p!=self.root/'.data',contents=p.is_file())for p in paths}
        plan={'schema_version':'1.0.0','nonce':nonce,'root':str(self.root),'template_sha256':self.template_sha,
              'source_files':template['source_files'],'hardware':observed,'weights_root':str(self.weights_root),'weights':weight_pins,'pins':pins,
              'networks':{k:{**expand(v,bindings),'Name':networks[k],'Labels':{OWNER:nonce}}for k,v in template['networks'].items()},
              'cells':bodies,'runtime_environment_path':str(self.root/'.data/native-bootstrap/runtime-env.json')}
        write_new(self.store/'plan.json',plan)
        write_new(self.store/'plan-seal.json',{'plan_sha256':digest(self.store/'plan.json'),
                  'preparation_sha256':digest(self.store/'preparation.json')})
        return {'prepared':True,'generation_calls':0,'model_starts':0,'cells':len(bodies)}
    def guard(self,plan):
        self.empty_host();template=self.template();source_guard(template,self.root)
        require(all(pin(Path(name),private=True,contents=True)==value for name,value in self.authority.items()),'PLAN_AUTHORITY_PATH_CHANGED')
        require(plan['root']==str(self.root)and plan['template_sha256']==self.template_sha
                and plan['source_files']==template['source_files']and plan['weights_root']==str(self.weights_root),'PREPARED_SCOPE_CHANGED')
        for name,expected in plan['pins'].items():
            require(pin(Path(name),private=Path(name)not in(self.root,self.root/'.data'),contents='sha256'in expected)==expected,'PREPARED_PATH_CHANGED')
        for name,expected in plan['weights'].items():
            actual=weight_pin(Path(name));require(actual=={k:v for k,v in expected.items()if k!='sha256'},'WEIGHT_CUSTODY_CHANGED')
        require(self.observe()==plan['hardware'],'PHYSICAL_DEVICE_IDENTITY_CHANGED')
        return template
    @contextmanager
    def locked(self):
        fd=os.open(self.state/'controller.lock',os.O_RDWR|os.O_NOFOLLOW)
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
        finally:os.close(fd)
    def attest_cell(self,key,row,body,nonce):
        require(row and row['Name']=='/'+self.ctl.CELLS[key].name and row['State']['Running']is False
                and row['Image']==body['Image'],'EXACT_STOPPED_CREATED_CELL_REQUIRED')
        for field,value in body.items():
            if field in ('HostConfig','NetworkingConfig','Image'):continue
            require(row['Config'].get(field)==value,'CREATED_CELL_CONFIG_CHANGED')
        expected=normalized_host(body['HostConfig']);actual=normalized_host(row['HostConfig'])
        require(all(actual.get(k)==v for k,v in expected.items()),'CREATED_CELL_HOST_CONFIG_CHANGED')
        mounts={m['Target']:(m['Source'],not m.get('ReadOnly',False))for m in body['HostConfig']['Mounts']}
        require(len(row['Mounts'])==len(mounts)and all(m['Type']=='bind'for m in row['Mounts'])
                and {m['Destination']:(m['Source'],m['RW'])for m in row['Mounts']}==mounts,'CREATED_CELL_MOUNTS_CHANGED')
        record={'id':row['Id'],'image':row['Image'],'original_id':'fresh-'+nonce+'-'+key,
                'original_name':self.ctl.CELLS[key].name,'assigned_device':self.ctl.CELLS[key].device,
                'fingerprint':self.ctl.fingerprint(row)}
        self.ctl.attest_clone(key,row,record);return record
    def execute(self):
        plan=read_json(self.store/'plan.json',private=True)
        seal=read_json(self.store/'plan-seal.json',private=True)
        require(seal=={'plan_sha256':digest(self.store/'plan.json'),'preparation_sha256':digest(self.store/'preparation.json')},'PREPARED_PLAN_CHANGED')
        self.authority={str(self.store/name):pin(self.store/name,private=True,contents=True)
                        for name in('plan.json','plan-seal.json','preparation.json')}
        with self.locked():
            self.guard(plan)
            for category,items in (('network',plan['networks']),('cell',plan['cells'])):
                for key,body in items.items():
                    self.guard(plan)
                    intent=self.store/'intents'/(category+'-'+key+'.json');receipt=self.store/'receipts'/(category+'-'+key+'.json')
                    name=body['Name']if category=='network'else self.ctl.CELLS[key].name
                    expected={'kind':category,'name':name,'body_sha256':sha(packed(body)),'nonce':plan['nonce']}
                    prior=intent.exists()
                    if prior:require(read_json(intent,private=True)==expected,'CREATE_INTENT_CHANGED')
                    else:
                        found=self.docker.call('GET','/networks/'+name,missing=True)if category=='network'else self.docker.inspect(name)
                        require(found is None,'FOREIGN_OR_UNINTENDED_CANONICAL_RESOURCE')
                        write_new(intent,expected)
                    if receipt.exists():
                        saved=read_json(receipt,private=True);ident=saved['id']
                        row=self.docker.call('GET','/networks/'+ident)if category=='network'else self.docker.inspect(ident)
                    else:
                        if prior:
                            row=self.docker.call('GET','/networks/'+name,missing=True)if category=='network'else self.docker.inspect(name)
                            require(row is not None,'UNKNOWN_CREATE_ACK_RETAIN_INTENT_NO_RETRY')
                        else:
                            self.guard(plan)
                            result=self.docker.call('POST','/networks/create',body=body)if category=='network'else {'Id':self.docker.create(name,body)}
                            row=self.docker.call('GET','/networks/'+result['Id'])if category=='network'else self.docker.inspect(result['Id'])
                        self.guard(plan)
                    if category=='network':
                        require(row and row['Name']==name and row['Labels'].get(OWNER)==plan['nonce']
                                and row['Internal']is True and row['Driver']==body['Driver'],'EXACT_OWNED_INTERNAL_NETWORK_REQUIRED')
                        saved={'id':row['Id'],'name':name,'body_sha256':sha(packed(body)),'nonce':plan['nonce']}
                    else:saved=self.attest_cell(key,row,body,plan['nonce'])
                    if receipt.exists():require(read_json(receipt,private=True)==saved,'RESOURCE_RECEIPT_CHANGED')
                    else:write_new(receipt,saved)
                    self.guard(plan)
            records={key:read_json(self.store/'receipts'/('cell-'+key+'.json'),private=True)for key in plan['cells']}
            def final_resources():
                self.guard(plan)
                for key,body in plan['networks'].items():
                    receipt=read_json(self.store/'receipts'/('network-'+key+'.json'),private=True)
                    row=self.docker.call('GET','/networks/'+receipt['id'])
                    require(row and row['Name']==body['Name']and row['Labels'].get(OWNER)==plan['nonce']
                            and row['Internal']is True and row['Driver']==body['Driver'],'NETWORK_CHANGED_BEFORE_PUBLICATION')
                for key,body in plan['cells'].items():
                    require(self.attest_cell(key,self.docker.inspect(records[key]['id']),body,plan['nonce'])==records[key],'CELL_CHANGED_BEFORE_PUBLICATION')
                self.guard(plan)
            result={'schema_version':'1.0.0','profile':'two-a100','allowed_devices':[0,4],
                    'runtime_mode':'exclusive-cold-profiles','configured_at':read_json(self.store/'preparation.json',private=True)['configured_at'],
                    'generation_calls':0,'model_starts':0,'originals_retained_stopped':False,'cells':records,
                    'layout_sha256':self.template()['layout_sha256'],'fresh_deployment_nonce':plan['nonce']}
            final_resources();applied=self.state/'applied.json'
            if applied.exists():require(read_json(applied,private=True)==result,'APPLIED_PUBLICATION_CHANGED')
            else:write_new(applied,result)
            final_resources();self.ctl.applied(self.docker)
            return {'created_stopped_cells':len(records),'generation_calls':0,'model_starts':0,'native_flags_enabled':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['prepare','create','resume'])
    parser.add_argument('--template',required=True,type=Path);parser.add_argument('--template-sha256',required=True)
    parser.add_argument('--weights-root',required=True,type=Path)
    args=parser.parse_args()
    from infra.gpu import two_a100 as ctl
    docker=ctl.Docker()
    try:
        installer=Installer(ROOT,args.template,args.template_sha256,args.weights_root,docker,ctl)
        result=installer.prepare()if args.command=='prepare'else installer.execute()
        print(json.dumps(result,sort_keys=True))
    except Error as exc:
        parser.exit(1,'Native bootstrap refused: '+str(exc)+'. Retain private state/resources; no cleanup or model activation was performed.\n')
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError):
        parser.exit(1,'Native bootstrap refused or is incomplete. Retain private state/resources; inspect the owned journal. No cleanup or model activation was performed.\n')
    finally:docker.client.close()


if __name__=='__main__':main()
