"""Closed native training/serving profiles; imports never initialize a GPU."""
from pathlib import Path
import hashlib,json,re
ROOT=Path(__file__).resolve().parents[2]
PROFILES={
 'qwen35-9b-lora':dict(label='Qwen3.5 9B · text LoRA',module='qwen',mode='text',device=0,cell='native-qwen-adapter',port=18130,template='text',model_id='Qwen/Qwen3.5-9B',revision='c202236235762e1c871ad0ccb60c8ee5ba337b9a',checkpoint_digest='36b89a9886d94351c29c1c82a0c2c393b1b8837c848a3f63d9a4c10635ab05d5',license='Apache-2.0',base_image='sha256:d33f5c23da40b1362ebdbee17c1b475799949b9c5f29fcff212ebcd1c35938a1',manifest='tulshe-snapshot.json',resource_pool_id='gpu-text',price_credits=20),
 'ace15-turbo-lora':dict(label='ACE-Step 1.5 · audio LoRA',module='ace',mode='song',device=4,cell='native-ace-adapter',port=18131,template='music',model_id='ACE-Step/Ace-Step1.5',revision='19671f406d603126926c1b7e2adc169acbcade22',checkpoint_digest='70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106',license='MIT',base_image='sha256:4b4a05a8e8fbaeb6c0d96c9003bd2dab32138990be658543508006043b6d2b01',manifest='snapshot-manifest.json',resource_pool_id='gpu-media',price_credits=20),
 'flux2-klein4b-lora':dict(label='FLUX.2 Klein 4B · image LoRA',module='flux',mode='image',device=0,cell='native-flux-adapter',port=18132,template='image',model_id='black-forest-labs/FLUX.2-klein-4B',revision='e7b7dc27f91deacad38e78976d1f2b499d76a294',checkpoint_digest='d84b269db35a50f33bfd2abeedd6c2beebef7f84f04420a98940eafc2d2cf3f6',license='Apache-2.0',base_image='sha256:3a153aa7d7d257ce8c13dc882392a9d3ded88f5e0ccf86dbaeb6a1a06ebc0c47',manifest='tulshe-snapshot.json',resource_pool_id='gpu-image',price_credits=20),
}
COMMON_FILES=['ml/__init__.py','ml/native/__init__.py','ml/native/profiles.py','ml/native/checkpoint.py','ml/native/protocol.py','ml/native/custody.py','ml/native/worker.py','services/__init__.py','services/workers/__init__.py','services/workers/gpu_device.py']
class NativeError(ValueError):
 def __init__(self,code,message='The bounded native training operation was rejected.'):
  self.code=code;super().__init__(message)
def require(value,code):
 if not value:raise NativeError(code)
def profile(ident):
 require(isinstance(ident,str)and ident in PROFILES,'UNSUPPORTED_PROFILE');return {**PROFILES[ident],'id':ident,'max_steps':4,'rank':2,'seed':42,'max_execution_seconds':600,'max_adapter_bytes':64*1024*1024,'max_bundle_bytes':192*1024*1024,'production_eligible':False}
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def file_sha(path):
 with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def source_files(ident):
 p=profile(ident);files=COMMON_FILES+['ml/native/'+p['module']+'.py']
 if p['mode']!='text':files+=['services/asset_processing/__init__.py','services/asset_processing/client.py','services/asset_processing/recipes.py','services/workers/media/__init__.py','services/workers/media/native/__init__.py','services/workers/media/native/validation.py','services/workers/media/native/pins.py']
 # Flux uses ACE's shared training/checkpoint helpers. Close that module's
 # complete local imports too, including its lazy audio helpers.
 if p['module']in{'ace','flux'}:files+=['services/workers/media/native/music.py','services/workers/media/native/train_ace.py']
 if p['module']=='flux':files+=['ml/native/ace.py','services/workers/image/__init__.py','services/workers/image/validation.py']
 return sorted(set(files))
def source_digest(ident):return digest({name:file_sha(ROOT/name)for name in source_files(ident)})
def dataset_digest(value):return digest({k:v for k,v in value.items()if k not in {'root','dataset_digest','objects'}})
def verify_base(path,ident):
 p=profile(ident);root=Path(path);require(root.is_dir()and not root.is_symlink(),'BASE_SCOPE');m=json.loads((root/p['manifest']).read_text())
 require(m['model_id']==p['model_id']and m['upstream_revision']==p['revision']and m['checkpoint_digest']==p['checkpoint_digest']and digest(m['files'])==p['checkpoint_digest'],'BASE_PIN')
 for row in m['files']:
  name=row.get('path',row.get('file'));q=root/name;require(not q.is_symlink()and q.resolve().is_relative_to(root.resolve())and q.is_file()and q.stat().st_size==row['size_bytes']and file_sha(q)==row['sha256'],'BASE_CORRUPT')
 return m
