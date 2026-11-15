"""New GPU1 participants share drain/fence semantics without editing image core."""
import os,tempfile,time
from pathlib import Path
from services.workers.gpu_device import serial,fenced
from .conditioned import LocalAsset,ConditioningConsent,digest as file_digest
from .conditioned_protocol import PROFILES,decode_asset,digest
from .conditioned_runtime import ConditionedGenerator
from .validation import MediaError

def configure_cpu_threads():
 import torch
 try:intra=int(os.getenv('TULSHE_TORCH_NUM_THREADS','4'));inter=int(os.getenv('TULSHE_TORCH_INTEROP_THREADS','2'))
 except ValueError:raise MediaError('RUNTIME_MISMATCH','Native runtime CPU thread limits must be bounded integers') from None
 if not 1<=intra<=8 or not 1<=inter<=4:raise MediaError('RUNTIME_MISMATCH','Native runtime CPU thread limits are outside the bounded deployment profile')
 torch.set_num_threads(intra);torch.set_num_interop_threads(inter)
 return {'intra_op':intra,'inter_op':inter}

class GPU1ConditionedGenerator(ConditionedGenerator):
 def health(self):
  return {**super().health(),'ready':not fenced('/shared/gpu1.lock'),'resource_pool_id':'gpu-image'}
 def generate_job(self,body,path,*,cancelled):
  p=self.validate(body);workspace=body['workspace_id'];refs=body['conditioning_refs'];started=time.monotonic()
  def interrupted():
   if cancelled():return True
   if time.monotonic()-started>600:raise MediaError('INFERENCE_TIMEOUT','Native conditioned job exceeded its bounded600second execution window')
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
   with serial('/shared/gpu1.lock',cancelled=interrupted):
    meta=self.adapter.generate(body['prompt'],path,workspace_id=workspace,job_id=body['job_id'],reference=assets.get('reference'),master=assets.get('master'),master_offset_ms=body['master_offset_ms'],seed=p['seed'],performer_consent=typed,cancelled=interrupted)
   for asset in assets.values():
    if file_digest(asset.path)!=asset.sha256:raise MediaError('ASSET_INTEGRITY','An accepted source changed during native generation')
   master=assets.get('master');reference=assets.get('reference')
   meta.update(release_id=PROFILES[self.target]['release_id'],engine='native-conditioned-video',environment_profile='gpu-staging',conditioning_adapter_digest=self.source_digest,resource_pool_id='gpu-image',reference_source_sha256=reference.sha256 if reference else None,performer_consent_digest=digest(consent) if consent else None,completion_seconds=time.monotonic()-started,seed=p['seed'],num_inference_steps=p['num_inference_steps'],frame_rate=self.spec['fps'])
   if master:meta.update(master_asset_id=master.asset_id,master_offset_ms=body['master_offset_ms'],master_source_sha256=master.sha256,master_source_unchanged=True,master_audio_preserved=False,audio_preservation_policy='The unchanged accepted master is retained for P2. Native audio conditioning does not imply bit-identical compressed output audio.')
   return meta
