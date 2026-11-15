"""Private native-audio entry point; loading requires explicit execution gates."""
import argparse,hashlib,json,os,time
from pathlib import Path
from .conditioned import ConditionedProfile
from .conditioned_audio import NativeAudioAdapter,runtime_versions
from .conditioned_protocol import adapter_digest,digest
from .conditioned_native_runtime import GPU1ConditionedGenerator,configure_cpu_threads
from services.workers.gpu_device import serial
from .validation import MediaError

def source_digest():
 root=Path(__file__).parent
 return digest({'common':adapter_digest(),'gpu_device':hashlib.sha256((root.parents[1]/'gpu_device.py').read_bytes()).hexdigest(),**{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ['conditioned_audio.py','conditioned_audio_runtime.py','conditioned_native_runtime.py']}})

class NativeAudioGenerator(GPU1ConditionedGenerator):
 def __init__(self,profile,*,root):
  if profile.target!='kandinsky6-master-audio' or os.getenv('TULSHE_MEDIA_GPU_LOCK')!='/shared/gpu1.lock':raise MediaError('RUNTIME_MISMATCH','Exact native-audio profile and shared GPU1 device lock are required')
  self.resource_pool_id=os.getenv('TULSHE_CONDITIONED_RESOURCE_POOL_ID')
  if self.resource_pool_id!='gpu-image':raise MediaError('RUNTIME_MISMATCH','The native-audio GPU1 profile requires the gpu-image resource pool')
  started=time.monotonic();adapter=NativeAudioAdapter(profile,asset_root=root)
  with serial('/shared/gpu1.lock'):
   self.cpu_threads=configure_cpu_threads();adapter.load()
  super().__init__(profile,root=root,adapter=adapter)
  self.source_digest=source_digest();self.load_seconds=time.monotonic()-started
 def health(self):
  return {**super().health(),'resource_pool_id':self.resource_pool_id,'cpu_threads':self.cpu_threads,'runtime_versions':runtime_versions(),'attention':'sage','offload':'module','native_source_revision':'73b892b730885e02ab58fbf7fc5cb10b78e1e3da'}
 def generate_job(self,*args,**kwargs):
  result=super().generate_job(*args,**kwargs)
  result.update(model_conditions_on_audio=True,native_audio_policy='Accepted five-second excerpt conditions the audio VAE. Upstream converts it to44100Hz mono and may zero-pad at most one video frame for temporal alignment. AAC output is not bit-identical original audio; P2 uses the immutable original master.')
  return result

if __name__=='__main__':
 import uvicorn
 from .conditioned_server import create_app
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--profile-file',required=True);parser.add_argument('--root',required=True);parser.add_argument('--port',type=int,default=18109);args=parser.parse_args()
 config=json.loads(Path(args.profile_file).read_text())
 profile=ConditionedProfile(target=config['target'],model_path=Path(config['model_path']),source_path=Path(config['source_path']),checkpoint_digest=config['checkpoint_digest'],runtime_image_digest=os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],enabled=config.get('enabled') is True,license_approved=config.get('license_approved') is True,isolated_offline_runtime=True,gpu_profile_approved=config.get('execution_approved') is True,python_path='/opt/native/bin/python')
 generator=NativeAudioGenerator(profile,root=Path(args.root)/'inputs');token=Path(os.environ['TULSHE_CONDITIONED_TOKEN_FILE']).read_text().strip()
 uvicorn.run(create_app(generator,Path(args.root)/'attempts',token),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
