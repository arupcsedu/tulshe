"""Closed full-recipe CUDA child and CPU custody parent for campaign execution.

The ordinary pilot and engineering probe remain separate. No import initializes
Torch. The persistent started marker prevents replay of any original operation.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time

from ml.native import custody
from . import spec

SCHEMA='ltx-campaign-native-v1'


def require(value,code):
    if not value:raise ValueError(code)


def read(path,limit=16*1024**2):
    path=Path(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        before=os.fstat(fd)
        require(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()
                and before.st_mode&0o077==0 and 0<before.st_size<=limit,'CAMPAIGN_PRIVATE_INPUT')
        raw=b''
        while len(raw)<=limit:
            part=os.read(fd,min(65536,limit+1-len(raw)))
            if not part:break
            raw+=part
        after=os.fstat(fd)
        require(len(raw)==before.st_size and len(raw)<=limit
                and (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==
                    (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),'CAMPAIGN_PRIVATE_INPUT_CHANGED')
        return json.loads(raw)
    finally:os.close(fd)


def write(path,value):
    from infra.gpu.ltx_campaign_probe import write as persist
    persist(Path(path),value)


def sources():
    return {name:spec.file_sha(spec.ROOT/name)for name in spec.source_files()}


def binding(intent,environ):
    device=intent.get('device');uuid=intent.get('gpu_uuid')
    require(type(device)is int and device in{0,4}and re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(uuid)), 'CAMPAIGN_DEVICE')
    require(environ.get('NVIDIA_VISIBLE_DEVICES')in{str(device),'void'}
            and environ.get('CUDA_VISIBLE_DEVICES')=='0'
            and environ.get('TULSHE_NATIVE_GPU_UUID')==uuid
            and environ.get('TULSHE_NATIVE_GPU_LOCK')==f'/shared/gpu{device}.lock','CAMPAIGN_DEVICE_ENV')
    return {'device':device,'uuid':uuid,'path':f'/shared/gpu{device}.lock'}


def verify_authorization(intent,*,public_key=None,environ=None,clock=time.time):
    """Engineering is an explicit local qualification mode, never API admission."""
    environ=os.environ if environ is None else environ
    require(intent.get('schema_version')==SCHEMA+'-intent'and type(intent.get('qualification_only'))is bool,
            'CAMPAIGN_INTENT')
    if intent['qualification_only']:
        require(environ.get('TULSHE_CAMPAIGN_ENGINEERING_QUALIFICATION')=='1'
                and intent.get('authorization')is None,'CAMPAIGN_ENGINEERING_SCOPE')
        return {'qualification_only':True}
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    envelope=intent.get('authorization')
    require(type(envelope)is dict and set(envelope)=={'algorithm','claims','signature'}
            and envelope['algorithm']=='Ed25519','CAMPAIGN_AUTHORIZATION')
    claims=envelope['claims']
    unsigned={key:value for key,value in intent.items()if key!='authorization'}
    require(type(claims)is dict and set(claims)=={'schema_version','intent_digest','not_before','expires_at'}
            and claims['schema_version']==SCHEMA+'-authorization'
            and claims['intent_digest']==spec.digest(unsigned)
            and type(claims['not_before'])in{int,float}and type(claims['expires_at'])in{int,float}
            and clock()>=claims['not_before']and clock()<claims['expires_at']
            and 0<claims['expires_at']-claims['not_before']<=7500,'CAMPAIGN_AUTHORIZATION_SCOPE')
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(base64.b64decode(envelope['signature'],validate=True),spec.packed(claims))
    except Exception as error:raise ValueError('CAMPAIGN_AUTHORIZATION_SIGNATURE')from error
    return claims


def verify_inputs(intent,config,records,scope,root,*,cancelled=lambda:False):
    from . import campaign,kubric_validation_scope as paths
    campaign.validate_run(config,records)
    require(config['config_digest']==intent['config_digest']and config['dataset_digest']==intent['dataset_digest']
            and config['physical_device']==intent['device']and config['records_digest']==spec.digest(records),
            'CAMPAIGN_CONFIG_BINDING')
    require(type(scope)is dict and scope.get('schema_version')=='ltx-campaign-training-inputs-v1'
            and scope.get('records_digest')==config['records_digest']
            and scope.get('dataset_digest')==config['dataset_digest']
            and scope.get('scope_digest')==spec.digest({key:value for key,value in scope.items()if key!='scope_digest'})
            and scope['scope_digest']==intent['input_scope_digest']
            and scope.get('test_media_opened')is False,'CAMPAIGN_INPUT_SCOPE')
    files=scope.get('videos')
    require(type(files)is dict and len(files)==len(records)<=4096,'CAMPAIGN_INPUT_FILES')
    root=Path(root);fd=paths._root_descriptor(root)
    try:
        for row in records:
            if cancelled():raise InterruptedError('Cancelled before campaign CUDA admission')
            relative=row.get('video');expected=files.get(relative)
            require(row['split']in{'train','validation'}and expected==row.get('provenance',{}).get('video_sha256'),
                    'CAMPAIGN_TRAIN_VALIDATION_ONLY')
            _,observed=paths._read(root/relative,256*1024**2,private=True,content=False,root=root,root_fd=fd)
            require(observed==expected,'CAMPAIGN_INPUT_CHANGED')
    finally:os.close(fd)


def child():
    receipt={'schema_version':SCHEMA+'-child','state':'failed','cuda_synchronized_before_exit':False}
    try:
        body=json.loads(sys.stdin.buffer.read(1024**2));intent=read('/probe/intent.json')
        config=read('/probe/config.json');records=read('/probe/records.json');scope=read('/probe/input-scope.json')
        receipt.update(intent_sha256=spec.file_sha('/probe/intent.json'),native_action_id=intent['native_action_id'],
                       device=intent['device'],gpu_uuid=intent['gpu_uuid'])
        public=Path('/run/campaign-public.key').read_bytes()if not intent['qualification_only']else None
        def cancelled():
            verify_authorization(intent,public_key=public)
            return Path('/output/cancel').exists()
        verify_authorization(intent,public_key=public)
        require(intent['executor_digest']==spec.digest(sources())
                and intent['engine_digest']==spec.file_sha(spec.ROOT/'ml/ltx_lab/campaign_engine.py'), 'CAMPAIGN_SOURCE_CHANGED')
        require(type(intent.get('ffmpeg_size_bytes'))is int and intent['ffmpeg_size_bytes']>0
                and Path('/usr/local/bin/ffmpeg').stat().st_size==intent['ffmpeg_size_bytes']
                and spec.file_sha('/usr/local/bin/ffmpeg')==intent.get('ffmpeg_sha256'),'CAMPAIGN_FFMPEG_CHANGED')
        bound=binding(intent,os.environ)
        verify_inputs(intent,config,records,scope,'/dataset',cancelled=cancelled)
        custody.inherited_descriptor(bound,body['descriptor'],bytes.fromhex(body['marker_hex']))
        from infra.gpu.ltx_campaign_probe import resume_identity
        if intent.get('resume_checkpoint')is not None:
            require(resume_identity('/resume',config,records)==intent['resume_checkpoint'],'CAMPAIGN_RESUME_CHANGED')
        custody.verify_cuda(bound)
        from . import campaign_engine
        def progress(phase,done,total):
            with open('/output/progress.jsonl','a')as stream:
                stream.write(json.dumps({'phase':phase,'completed':done,'total':total})+'\n')
        result=campaign_engine.run('/models','/output/training',config,dataset_root='/dataset',records=records,
            physical_device=bound['device'],physical_uuid=bound['uuid'],cancelled=cancelled,progress=progress,
            resume_checkpoint=Path('/resume')if intent.get('resume_checkpoint')is not None else None)
        require(not cancelled(),'CAMPAIGN_CANCELLED')
        receipt.update(state='completed',result_sha256=spec.file_sha('/output/training/result.json'),
                       config_digest=result['config_digest'],qualification_only=intent['qualification_only'])
    except BaseException as error:
        receipt.update(error_class=type(error).__name__,error_code=str(error)if re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',str(error))else'CAMPAIGN_CHILD_FAILED')
    finally:
        try:
            torch=sys.modules.get('torch')
            if torch is not None and torch.cuda.is_initialized():torch.cuda.synchronize()
            receipt['cuda_synchronized_before_exit']=True
        except BaseException:receipt['error_code']='CAMPAIGN_CUDA_SYNC_FAILED'
        write('/output/child-receipt.json',receipt)


def parent():
    """Exactly one original child, bounded cancellation and inherited mutex."""
    process=None;owner=None;reaped=False;forced=False;receipt={};intent=None
    def drained():
        return (reaped and not forced and intent is not None
                and receipt.get('intent_sha256')==spec.file_sha('/probe/intent.json')
                and receipt.get('cuda_synchronized_before_exit')is True)
    try:
        require('torch'not in sys.modules,'CAMPAIGN_PARENT_TORCH')
        intent=read('/probe/intent.json');bound=binding(intent,os.environ)
        verify_authorization(intent,public_key=Path('/run/campaign-public.key').read_bytes()if not intent['qualification_only']else None)
        write('/output/started.json',{'native_action_id':intent['native_action_id'],'intent_sha256':spec.file_sha('/probe/intent.json'),'replay_allowed':False})
        with custody.owned_lock(bound['path'],drained,metadata={'purpose':'scientific-campaign','native_action_id':intent['native_action_id'],'device':bound['device'],'gpu_uuid':bound['uuid']})as(fd,marker):
            try:
                process=subprocess.Popen([sys.executable,'-B','-m','ml.ltx_lab.campaign_runtime','child'],
                    stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(fd,),start_new_session=True)
                owner=custody.identity(process);process.stdin.write(spec.packed({'descriptor':fd,'marker_hex':marker.hex()}));process.stdin.close()
                started=time.monotonic();marked=None
                while process.poll()is None:
                    elapsed=time.monotonic()-started
                    if Path('/output/cancel').exists()or elapsed>intent['max_wall_seconds']:
                        if marked is None:Path('/output/cancel').touch(mode=0o600,exist_ok=True);marked=time.monotonic()
                        if time.monotonic()-marked>10:custody.signal_owned(process,owner,signal.SIGINT)
                        if time.monotonic()-marked>30:forced=True;custody.signal_owned(process,owner,signal.SIGKILL)
                    time.sleep(.1)
                process.wait(timeout=10);reaped=True;receipt=read('/output/child-receipt.json')
            finally:
                if process is not None and process.poll()is None:
                    forced=True;custody.signal_owned(process,owner,signal.SIGKILL);process.wait(timeout=10);reaped=True
        value={'schema_version':SCHEMA+'-container','native_action_id':intent['native_action_id'],
               'intent_sha256':spec.file_sha('/probe/intent.json'),'device':bound['device'],'gpu_uuid':bound['uuid'],
               'child_reaped':reaped,'forced_termination':forced,'cuda_synchronized_before_exit':receipt.get('cuda_synchronized_before_exit'),
               'mutex_held_through_cuda_drain':drained(),'state':receipt.get('state'),'qualification_only':intent['qualification_only']}
        write('/output/container-receipt.json',value)
        return 0 if value['state']=='completed'else 2
    except BaseException as error:
        import traceback
        write('/output/parent-diagnostic.json',{'schema_version':SCHEMA+'-parent-diagnostic','error_class':type(error).__name__,
            'error_code':str(error)if re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',str(error))else'CAMPAIGN_PARENT_FAILED',
            'child_reaped':reaped,'forced_termination':forced,'frames':[{'file':Path(frame.filename).name,'line':frame.lineno,'function':frame.name}for frame in traceback.extract_tb(error.__traceback__)[-12:]]})
        return 3


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['parent','child'])
    args=parser.parse_args();os.umask(0o077)
    return parent()if args.action=='parent'else child()or 0


if __name__=='__main__':raise SystemExit(main())
