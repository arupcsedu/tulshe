"""New GPU1 participants share drain/fence semantics without editing image core."""
import os,tempfile,threading,time
from pathlib import Path
from services.workers.gpu_device import serial,fenced,synchronize_loaded_cuda
from .conditioned import LocalAsset,ConditioningConsent,digest as file_digest
from .conditioned_protocol import PROFILES,decode_asset,digest
from .conditioned_runtime import ConditionedGenerator
from .validation import MediaError

EXECUTION_SECONDS={'kandinsky6-master-audio':600,'wan22-performer':3000}
def execution_seconds(target):
 if target not in EXECUTION_SECONDS:raise MediaError('UNSUPPORTED_PROFILE','No execution envelope exists for this GPU1 native target')
 return EXECUTION_SECONDS[target]

def configure_cpu_threads():
 import torch
 try:intra=int(os.getenv('TULSHE_TORCH_NUM_THREADS','4'));inter=int(os.getenv('TULSHE_TORCH_INTEROP_THREADS','2'))
 except ValueError:raise MediaError('RUNTIME_MISMATCH','Native runtime CPU thread limits must be bounded integers') from None
 if not 1<=intra<=8 or not 1<=inter<=4:raise MediaError('RUNTIME_MISMATCH','Native runtime CPU thread limits are outside the bounded deployment profile')
 torch.set_num_threads(intra);torch.set_num_interop_threads(inter)
 return {'intra_op':intra,'inter_op':inter}

class GPU1ConditionedGenerator(ConditionedGenerator):
 def __init__(self,profile,*,root,adapter=None):
  self.max_execution_seconds=execution_seconds(profile.target);self._progress_lock=threading.RLock();self._native_progress=None
  super().__init__(profile,root=root,adapter=adapter)
 def health(self):
  with self._progress_lock:progress=dict(self._native_progress) if self._native_progress else None
  value={**super().health(),'ready':not fenced('/shared/gpu1.lock') and not getattr(self.adapter,'cleanup_failed',False),'resource_pool_id':'gpu-image','max_execution_seconds':self.max_execution_seconds}
  if progress:value['native_progress']=progress
  return value
 def _progress(self,job_id,phase,forward_returns=0,*,begin=False):
  if self.target!='wan22-performer':return
  if phase not in {'preparing','text_encoding','denoising','encoding','completed','failed','cancelled'} or type(forward_returns)is not int or not 0<=forward_returns<=80:raise MediaError('INVALID_PROGRESS','Native progress exceeds the exact forward envelope')
  with self._progress_lock:
   old=self._native_progress
   if not begin and (old is None or old['job_id']!=job_id):return
   if not begin and forward_returns<old['forward_returns']:raise MediaError('INVALID_PROGRESS','Native forward returns cannot decrease')
   self._native_progress={'job_id':job_id,'phase':phase,'forward_returns':forward_returns,'total_forwards':80}
 def _terminal_progress(self,job_id,phase):
  with self._progress_lock:
   if self._native_progress and self._native_progress['job_id']==job_id:self._progress(job_id,phase,self._native_progress['forward_returns'])
 def _drain(self):
  synchronize_loaded_cuda()
  if getattr(self.adapter,'cleanup_failed',False):raise RuntimeError('NATIVE_OFFLOAD_FAILED') # serial persists the shared device fence before unlock.
 def generate_job(self,body,path,*,cancelled):
  try:return self._generate_job(body,path,cancelled=cancelled)
  except BaseException as error:
   self._terminal_progress(body.get('job_id') if isinstance(body,dict) else None,'cancelled' if isinstance(error,InterruptedError) else 'failed');raise
 def _generate_job(self,body,path,*,cancelled):
  p=self.validate(body);workspace=body['workspace_id'];refs=body['conditioning_refs'];started=time.monotonic()
  def interrupted():
   if cancelled():return True
   if time.monotonic()-started>self.max_execution_seconds:raise MediaError('INFERENCE_TIMEOUT','Native conditioned job exceeded its declared execution window')
   self.validate(body)
   return False
  with tempfile.TemporaryDirectory(prefix='conditioned-input-',dir=self.root) as temporary:
   folder=Path(temporary);assets={}
   for role in ['reference','master']:
    if role in refs:
     ref=refs[role];local=folder/(role+('.png' if ref['mime_type']=='image/png' else '.jpg' if ref['mime_type']=='image/jpeg' else '.wav'))
     decode_asset(body['assets'][role],ref,local);assets[role]=LocalAsset(ref['asset_id'],workspace,local,ref['mime_type'],ref['sha256'])
   consent=body['performer_consent'];typed=ConditioningConsent(consent['reference_asset_id'],consent['subject_id'],True,consent['purpose'],consent['evidence_id']) if consent else None
   if interrupted():raise InterruptedError('Native conditioned request cancelled before device dispatch')
   # The common physical lock synchronizes already-loaded CUDA in finally and
   # persists a poison marker on drain fault. Never nest legacy gpu_serial.
   with serial('/shared/gpu1.lock',cancelled=interrupted,synchronize=self._drain):
    self._progress(body['job_id'],'preparing',begin=True)
    if self.target=='wan22-performer':self.adapter.progress=lambda phase,count,job_id=body['job_id']:self._progress(job_id,phase,count)
    try:meta=self.adapter.generate(body['prompt'],path,workspace_id=workspace,job_id=body['job_id'],reference=assets.get('reference'),master=assets.get('master'),master_offset_ms=body['master_offset_ms'],seed=p['seed'],performer_consent=typed,cancelled=interrupted)
    finally:
     if self.target=='wan22-performer':self.adapter.progress=lambda phase,count:None
   for asset in assets.values():
    if file_digest(asset.path)!=asset.sha256:raise MediaError('ASSET_INTEGRITY','An accepted source changed during native generation')
   master=assets.get('master');reference=assets.get('reference')
   meta.update(release_id=PROFILES[self.target]['release_id'],engine='native-conditioned-video',environment_profile='gpu-staging',conditioning_adapter_digest=self.source_digest,resource_pool_id='gpu-image',reference_source_sha256=reference.sha256 if reference else None,performer_consent_digest=digest(consent) if consent else None,completion_seconds=time.monotonic()-started,seed=p['seed'],num_inference_steps=p['num_inference_steps'],frame_rate=self.spec['fps'])
   if master:meta.update(master_asset_id=master.asset_id,master_offset_ms=body['master_offset_ms'],master_source_sha256=master.sha256,master_source_unchanged=True,master_audio_preserved=False,audio_preservation_policy='The unchanged accepted master is retained for P2. Native audio conditioning does not imply bit-identical compressed output audio.')
   self._terminal_progress(body['job_id'],'completed')
   return meta
