#!/usr/bin/env python3
"""Derive the explicit 22-cell V2 source template from immutable public V1 bytes.

File-only and deterministic. No Docker, GPU, model, process, database, network,
credential or runtime state is accessed. New runtime flags remain disabled and
no public profile authority or qualification is created.
"""
import argparse
from copy import deepcopy
import hashlib,json,os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from infra.gpu import two_a100 as ctl,research64k as long
from tools import native_bootstrap as bootstrap
V1_SHA256='60cc15fb36aad6cc2e9d511ec98767163b199f48318665a42f3f427cd689e316'
EXTRA_SOURCES=('tools/native_template.py','tools/native_bootstrap.py','tools/native_host.py','tools/cpu_dev.py',
    'infra/gpu/research64k.py','services/api/model_preparation.py','services/api/model_preparation_worker.py',
    'apps/web/src/modelPreparation.ts')

def need(value,code):
    if not value:raise ValueError(code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode()+b'\n'

def derive(root=ROOT):
    root=Path(root);source=root/'infra/gpu/rebuild/native-template-v1.json'
    raw=source.read_bytes();need(sha(raw)==V1_SHA256,'IMMUTABLE_V1_TEMPLATE_REQUIRED')
    value=json.loads(raw);need(set(value['cells'])==ctl.REBUILD_V1_CELLS,'EXACT_V1_CLOSURE_REQUIRED')
    layout=root/'infra/gpu/two-a100.json';layout_data=json.loads(layout.read_bytes())
    need(long.KEY in layout_data['groups']['0'],'EXPLICIT_OPTIONAL_LAYOUT_DECLARATION_REQUIRED')
    body=deepcopy(value['cells']['research']['body'])
    need(body['Image']==long.IMAGE and body['Entrypoint']==long.ENTRYPOINT,'ORIGINAL_BF16_IMAGE_REQUIRED')
    body.update(Cmd=list(long.COMMAND),Hostname=ctl.CELLS[long.KEY].name)
    env=dict(item.split('=',1)for item in body['Env'])
    env.update(TULSHE_DEVICE_LOCK='/shared/gpu0.lock',SGLANG_ENABLE_HEALTH_ENDPOINT_GENERATION='0')
    body['Env']=[key+'='+item for key,item in sorted(env.items())]
    for mount in body['HostConfig']['Mounts']:
        if mount['Target']=='/runtime':mount['Source']='${DIR:research64k}'
        elif mount['Target']=='/run/cell.token':mount['Source']='${FILE:research64k_token}'
    value['directories']['research64k']={'path':'.data/native-bootstrap/runtime/research64k-bf16'}
    value['files']['research64k_token']={'kind':'token','path':'.data/native-bootstrap/credentials/research64k-bf16.token'}
    value['files']['client_research64k']={'kind':'json','path':'.data/native-bootstrap/clients/research64k-bf16-runtime.json',
        'content':long.configuration(None)}
    value['cells'][long.KEY]={'body':body}
    value['runtime_environment'].update(TULSHE_SGLANG_TEXT_64K_BF16_ENABLED='0',
        TULSHE_RESEARCH64K_BF16_RUNTIME_FILE='${FILE:client_research64k}',
        TULSHE_RESEARCH64K_BF16_TOKEN_FILE='${FILE:research64k_token}')
    value['layout_sha256']=sha(layout.read_bytes())
    names=set(value['source_files'])|set(EXTRA_SOURCES)
    for name in sorted(names):
        path=root/bootstrap.relative(name)
        need(path.resolve(strict=True)==path and path.is_file()and not path.is_symlink(),'REGULAR_CURRENT_PUBLIC_SOURCE_REQUIRED')
    value['source_files']={name:sha((root/name).read_bytes())for name in sorted(names)}
    need(set(value['cells'])==ctl.REBUILD_V2_CELLS,'EXACT_V2_CLOSURE_REQUIRED')
    bootstrap.validate(value,ctl);bootstrap.source_guard(value,root)
    return value

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'infra/gpu/rebuild/native-template-v2.json')
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args();target=args.output.absolute()
    need(target.resolve()==target and target.name!='native-template-v1.json','NEW_PUBLIC_OUTPUT_REQUIRED')
    raw=packed(derive())
    if args.check:need(target.read_bytes()==raw,'V2_TEMPLATE_DIFFERS_FROM_CURRENT_SOURCE')
    else:
        descriptor=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        with os.fdopen(descriptor,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    print(json.dumps({'path':str(target),'sha256':sha(raw),'cells':22,'source_files':len(json.loads(raw)['source_files']),
        'native_flags_enabled':False,'qualification_created':False,'resource_calls':0},sort_keys=True))
if __name__=='__main__':main()
