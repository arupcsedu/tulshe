"""Run the public pretrained train/resume exercise in a bounded offline cell."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

IMAGE='vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'

def verify(run_id,*,base=None):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}',run_id):raise ValueError('Choose a new bounded lowercase experiment ID')
    root=Path(__file__).resolve().parents[1]
    base=Path(base or '/raid/arup/.cache/tulshe-models/SmolLM2-135M').resolve()
    if not base.is_dir():raise ValueError('Stage the exact pinned public SmolLM2 snapshot first')
    if subprocess.run(['docker','image','inspect',IMAGE],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:raise ValueError('Stage the pinned experiment image before running the offline exercise')
    output=root/'.data'/'pretrained-smoke'/run_id
    output.mkdir(parents=True,exist_ok=False)
    name='tulshe-pretrained-'+run_id
    command=['docker','run','--rm','--name',name,'--network','none','--cpus','4','--memory','8g','--pids-limit','256','--read-only','--tmpfs','/tmp:rw,size=1g','--user',f'{os.getuid()}:{os.getgid()}']
    environment={'USER':'tulshe-experiment','LOGNAME':'tulshe-experiment','HOME':'/tmp/home','HF_HOME':'/tmp/hf','TORCH_HOME':'/tmp/torch','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','NVIDIA_VISIBLE_DEVICES':'void','PYTHONPATH':'/workspace'}
    for key,value in environment.items():command+=['-e',key+'='+value]
    for source,target,writable in [(base,'/model',False),(root/'ml','/workspace/ml',False),(output,'/experiment',True)]:
        command+=['-v',str(source)+':'+target+('' if writable else ':ro')]
    command+=['-w','/workspace','--entrypoint','/usr/bin/python3',IMAGE,'-m','ml.verify_pretrained','--dataset','/workspace/ml/fixtures/dataset.json','--snapshot','/model','--output','/experiment']
    try:
        with (output/'run.log').open('w') as log:result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=180)
        if result.returncode:raise RuntimeError('Isolated experiment failed; inspect its local run.log')
        return json.loads((output/'verification.json').read_text())
    finally:subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True);parser.add_argument('--base');args=parser.parse_args()
    result=verify(args.run_id,base=args.base)
    print(json.dumps({'checks_passed':result['checks_passed'],'adapter_sha256':result['full']['adapter_sha256'],'before':result['full']['before'],'after':result['full']['after'],'quality_qualified':False},indent=2))
