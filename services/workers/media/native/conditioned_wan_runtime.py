"""Private persistent Wan GPU1 cell with exact pins and physical drain/fence."""
import argparse,fcntl,hashlib,json,os,shutil,stat,time
from pathlib import Path
from services.workers.gpu_device import serial
from .conditioned import ConditionedProfile
from .conditioned_protocol import adapter_digest,digest
from .conditioned_native_runtime import GPU1ConditionedGenerator,configure_cpu_threads
from .conditioned_wan import NativeWanAdapter,runtime_versions
from .validation import MediaError

def source_digest():
 root=Path(__file__).parent
 return digest({'common':adapter_digest(),'gpu_device':hashlib.sha256((root.parents[1]/'gpu_device.py').read_bytes()).hexdigest(),**{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ['conditioned_wan.py','conditioned_wan_runtime.py','conditioned_native_runtime.py']}})

def prune_abandoned_payloads(store):
 """Before serving, remove native temporary payloads under the owned store."""
 if store.cancels:raise MediaError('STORE_ACTIVE','Cannot recover payloads while an attempt is active')
 rootfd=os.open(store.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:
  actual=os.fstat(store.owner.fileno());expected=os.stat('.owner.lock',dir_fd=rootfd,follow_symlinks=False)
  if not stat.S_ISREG(actual.st_mode) or (actual.st_dev,actual.st_ino)!=(expected.st_dev,expected.st_ino):raise MediaError('STORE_OWNED','The exact store owner lock is required')
  try:fcntl.flock(store.owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise MediaError('STORE_OWNED','Another private worker owns these durable attempts') from None
  if not shutil.rmtree.avoids_symlink_attacks:raise MediaError('RUNTIME_MISMATCH','Descriptor-safe payload recovery is required')
  removed=0
  with os.scandir(rootfd) as entries:
   for entry in entries:
    if entry.name.startswith('conditioned-') and entry.is_dir(follow_symlinks=False):
     shutil.rmtree(entry.name,dir_fd=rootfd);removed+=1
  return removed
 finally:os.close(rootfd)

def startup_app(generator,root,token):
 from .conditioned_server import create_app
 app=create_app(generator,root,token)
 app.state.abandoned_payloads_removed=prune_abandoned_payloads(app.state.store)
 return app

class NativeWanGenerator(GPU1ConditionedGenerator):
 def __init__(self,profile,*,root):
  if profile.target!='wan22-performer' or os.getenv('TULSHE_MEDIA_GPU_LOCK')!='/shared/gpu1.lock' or os.getenv('TULSHE_CONDITIONED_RESOURCE_POOL_ID')!='gpu-image':raise MediaError('RUNTIME_MISMATCH','Exact Wan GPU1 placement, device lock and gpu-image admission are required')
  started=time.monotonic();adapter=NativeWanAdapter(profile,asset_root=root)
  with serial('/shared/gpu1.lock'):
   self.cpu_threads=configure_cpu_threads();adapter.load()
  super().__init__(profile,root=root,adapter=adapter);self.source_digest=source_digest();self.load_seconds=time.monotonic()-started
 def health(self):return {**super().health(),'cpu_threads':self.cpu_threads,'runtime_versions':runtime_versions(),'attention':'flash-attn2','offload':'cpu','text_encoder_placement':'cuda-bfloat16-staged-before-denoiser','initial_denoiser_placement':'cpu','native_source_revision':'1ea34ff48f87168174e12956e200b1d908b1c5ff'}
 def generate_job(self,*args,**kwargs):
  value=super().generate_job(*args,**kwargs);value.update(model_conditions_on_audio=True,reference_geometry_policy='Exact1024x704 original reference; no hidden resize/crop.',native_audio_policy='Native Wan consumes the accepted five-second excerpt as wav2vec conditioning; original excerpt is then muxed for output assembly. AAC is not byte-identical master audio.')
  return value

if __name__=='__main__':
 import uvicorn
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--profile-file',required=True);p.add_argument('--root',required=True);p.add_argument('--port',type=int,default=18110);args=p.parse_args();config=json.loads(Path(args.profile_file).read_text())
 profile=ConditionedProfile(target=config['target'],model_path=Path(config['model_path']),source_path=Path(config['source_path']),checkpoint_digest=config['checkpoint_digest'],runtime_image_digest=os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],enabled=config.get('enabled') is True,license_approved=config.get('license_approved') is True,isolated_offline_runtime=True,gpu_profile_approved=config.get('execution_approved') is True,python_path='/opt/wan/bin/python')
 generator=NativeWanGenerator(profile,root=Path(args.root)/'inputs');token=Path(os.environ['TULSHE_CONDITIONED_TOKEN_FILE']).read_text().strip();uvicorn.run(startup_app(generator,Path(args.root)/'attempts',token),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
