"""Source/protocol custody controls; no CUDA, model, dataset or Docker access."""
import base64
from copy import deepcopy
import hashlib
import json
import os
import sys
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from . import campaign_runtime as runtime,campaign,spec
from .test_campaign import record

UUID='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'

def intent(qualification=False):
 return {'schema_version':runtime.SCHEMA+'-intent','native_action_id':'campaign-test','device':0,'gpu_uuid':UUID,'qualification_only':qualification,'authorization':None}

def signed(value,*,start=100,end=500):
 key=Ed25519PrivateKey.generate();claims={'schema_version':runtime.SCHEMA+'-authorization','intent_digest':spec.digest({k:v for k,v in value.items()if k!='authorization'}),'not_before':start,'expires_at':end}
 value['authorization']={'algorithm':'Ed25519','claims':claims,'signature':base64.b64encode(key.sign(spec.packed(claims))).decode()}
 return value,key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)

def test_signed_lease_binds_all_original_intent_fields():
 value,public=signed(intent());assert runtime.verify_authorization(value,public_key=public,clock=lambda:200)['expires_at']==500
 for field,new in [('device',4),('native_action_id','another'),('qualification_only',True)]:
  bad=deepcopy(value);bad[field]=new
  with pytest.raises(ValueError):runtime.verify_authorization(bad,public_key=public,clock=lambda:200,environ={})

@pytest.mark.parametrize('clock',[99,500,999])
def test_expired_or_future_authorization_never_admits(clock):
 value,public=signed(intent())
 with pytest.raises(ValueError):runtime.verify_authorization(value,public_key=public,clock=lambda:clock)

def test_engineering_needs_local_explicit_gate_and_never_signed_science():
 value=intent(True)
 with pytest.raises(ValueError):runtime.verify_authorization(value,environ={})
 assert runtime.verify_authorization(value,environ={'TULSHE_CAMPAIGN_ENGINEERING_QUALIFICATION':'1'})['qualification_only']is True
 value['authorization']={}
 with pytest.raises(ValueError):runtime.verify_authorization(value,environ={'TULSHE_CAMPAIGN_ENGINEERING_QUALIFICATION':'1'})

@pytest.mark.parametrize('device',[0,4])
def test_exact_physical_device_binding(device):
 value=intent();value['device']=device
 env={'NVIDIA_VISIBLE_DEVICES':str(device),'CUDA_VISIBLE_DEVICES':'0','TULSHE_NATIVE_GPU_UUID':UUID,'TULSHE_NATIVE_GPU_LOCK':f'/shared/gpu{device}.lock'}
 assert runtime.binding(value,env)['device']==device
 env['TULSHE_NATIVE_GPU_LOCK']=f'/shared/gpu{4-device}.lock'
 with pytest.raises(ValueError):runtime.binding(value,env)

@pytest.mark.parametrize('mode',['public','symlink','fifo','oversize'])
def test_private_json_does_not_follow_or_block_special_inputs(tmp_path,mode):
 path=tmp_path/'input.json';path.write_text('{}');path.chmod(0o600)
 if mode=='public':path.chmod(0o644)
 elif mode=='symlink':other=tmp_path/'other';path.rename(other);path.symlink_to(other)
 elif mode=='fifo':path.unlink();os.mkfifo(path,0o600)
 elif mode=='oversize':path.write_text(' '*40)
 with pytest.raises((ValueError,OSError)):runtime.read(path,limit=20)

def test_full_train_validation_files_rehashed_before_cuda(tmp_path):
 root=tmp_path/'snapshot';root.mkdir(mode=0o700)
 rows=[record(),record(1,split='validation')];files={}
 for index,row in enumerate(rows):
  row['video']=f'clip{index}.mp4';path=root/row['video'];raw=f'private synthetic file {index}'.encode();path.write_bytes(raw);path.chmod(0o600)
  row['provenance']['video_sha256']=hashlib.sha256(raw).hexdigest();files[row['video']]=row['provenance']['video_sha256']
 config=campaign.freeze_run('S00',rows,'a'*64,steps=2,validation_ids=[rows[1]['sample_id']],max_wall_seconds=300,max_output_bytes=1024**3,physical_device=0)
 scope={'schema_version':'ltx-campaign-training-inputs-v1','dataset_digest':'a'*64,'records_digest':spec.digest(rows),'videos':files,'test_media_opened':False};scope['scope_digest']=spec.digest(scope)
 value={'device':0,'config_digest':config['config_digest'],'dataset_digest':'a'*64,'input_scope_digest':scope['scope_digest']}
 runtime.verify_inputs(value,config,rows,scope,root)
 (root/'clip0.mp4').write_bytes(b'mutated')
 with pytest.raises(ValueError):runtime.verify_inputs(value,config,rows,scope,root)
 with pytest.raises(InterruptedError):runtime.verify_inputs(value,config,rows,scope,root,cancelled=lambda:True)
