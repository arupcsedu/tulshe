"""Loaded native conditioning cell; exact model API and immutable input bytes."""
import logging,os,time,tempfile
from pathlib import Path
from .conditioned import NativeConditionedAdapter,ConditionedProfile,LocalAsset,ConditioningConsent,TARGETS,load_kandinsky_pipeline
from .conditioned_protocol import PROFILES,adapter_digest,validate_inputs,settings,decode_asset,digest
from .pins import gpu_serial
from .validation import MediaError

class ConditionedGenerator:
 suffix='.mp4'
 def __init__(self,profile:ConditionedProfile,*,root,adapter=None):
  self.profile=profile;self.target=profile.target;self.spec=TARGETS[self.target];self.capability_id=PROFILES[self.target]['id'];self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700);self.root.chmod(0o700)
  self.source_digest=adapter_digest();started=time.monotonic()
  self.adapter=adapter or NativeConditionedAdapter(profile,asset_root=self.root)
  if adapter is None:
   if not Path(os.getenv('TULSHE_MEDIA_GPU_LOCK','')).is_absolute():raise MediaError('RUNTIME_MISMATCH','The private conditioned cell requires its shared GPU serialization lock')
   self.adapter._gate()
   if self.target.startswith('kandinsky6'):
    logging.getLogger('transformers').setLevel(logging.ERROR);logging.getLogger('diffusers').setLevel(logging.ERROR)
    self.pipe=load_kandinsky_pipeline(profile)
    if hasattr(self.pipe,'set_progress_bar_config'):self.pipe.set_progress_bar_config(disable=True)
    self.adapter.kandinsky_factory=lambda _:self.pipe
  self.load_seconds=time.monotonic()-started
 def health(self):
  return {'ready':True,'target':self.target,'capability_id':self.capability_id,'model_id':self.spec['model_id'],'upstream_revision':self.spec['revision'],'release_id':PROFILES[self.target]['release_id'],'checkpoint_digest':self.profile.checkpoint_digest,'runtime_image_digest':self.profile.runtime_image_digest,'adapter_digest':self.source_digest,'load_seconds':self.load_seconds,'qualified':False,'synthetic':False,'environment_profile':'gpu-staging'}
 def validate(self,body):
  if not isinstance(body,dict) or set(body)!={'schema_version','request_id','workspace_id','job_id','target','capability_id','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','prompt','parameters','conditioning_refs','assets','master_offset_ms','performer_consent'}:raise MediaError('INVALID_INPUT','Only the exact trusted conditioned envelope is accepted')
  if body['schema_version']!='1.0.0' or body['target']!=self.target or body['capability_id']!=self.capability_id:raise MediaError('UNSUPPORTED_PROFILE','This private cell serves only its exact conditioned profile')
  health=self.health()
  if any(body.get(key)!=health[key] for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest']):raise MediaError('RELEASE_MISMATCH','Conditioned request differs from the accepted worker pins')
  p=settings(self.target,body['prompt'],body['parameters']);refs=body['conditioning_refs']
  if not isinstance(refs,dict):raise MediaError('INVALID_INPUT','Frozen conditioning references must be an object')
  validate_inputs(self.target,refs,workspace_id=body['workspace_id'],reference_asset_id=(refs.get('reference') or {}).get('asset_id'),master_asset_id=(refs.get('master') or {}).get('asset_id'),master_offset_ms=body['master_offset_ms'],performer_consent=body['performer_consent'])
  if not isinstance(body['assets'],dict) or set(body['assets'])!={key for key in ['reference','master'] if refs.get(key) is not None}:raise MediaError('ASSET_SCOPE','Private source bytes must exactly match the frozen source roles')
  return p
 def generate_job(self,body,path,*,cancelled):
  p=self.validate(body);workspace=body['workspace_id'];refs=body['conditioning_refs'];started=time.monotonic()
  def interrupted():
   if cancelled():return True
   self.validate(body) # Expiry/consent/pins are checked again while waiting and at native step boundaries.
   return False
  with tempfile.TemporaryDirectory(prefix='conditioned-input-',dir=self.root) as temporary:
   folder=Path(temporary);assets={}
   for role in ['reference','master']:
    if role in refs:
     ref=refs[role];local=folder/(role+('.png' if ref['mime_type']=='image/png' else '.jpg' if ref['mime_type']=='image/jpeg' else '.wav'))
     decode_asset(body['assets'][role],ref,local);assets[role]=LocalAsset(ref['asset_id'],workspace,local,ref['mime_type'],ref['sha256'])
   consent=body['performer_consent'];typed=ConditioningConsent(consent['reference_asset_id'],consent['subject_id'],True,consent['purpose'],consent['evidence_id']) if consent else None
   if interrupted():raise InterruptedError('Conditioned request cancelled before GPU dispatch')
   with gpu_serial(interrupted):
    # Image-model audio is explicitly editorial lineage, never silently passed
    # as native audio conditioning. Check the real accepted excerpt regardless.
    if self.target=='kandinsky6-image' and 'master' in assets:self.adapter._excerpt(assets['master'],workspace,folder/'editor-master.wav',body['master_offset_ms'],5000)
    meta=self.adapter.generate(body['prompt'],path,workspace_id=workspace,job_id=body['job_id'],reference=assets.get('reference'),master=assets.get('master') if self.spec['needs_audio'] else None,master_offset_ms=body['master_offset_ms'],seed=p['seed'],performer_consent=typed,cancelled=interrupted)
   for role,asset in assets.items():
    from .conditioned import digest as file_digest
    if file_digest(asset.path)!=asset.sha256:raise MediaError('ASSET_INTEGRITY','An admitted source changed during native generation')
   master=assets.get('master');reference=assets.get('reference')
   meta.update(release_id=PROFILES[self.target]['release_id'],engine='native-conditioned-video',environment_profile='gpu-staging',conditioning_adapter_digest=self.source_digest,reference_source_sha256=reference.sha256 if reference else None,performer_consent_digest=digest(consent) if consent else None,completion_seconds=time.monotonic()-started,seed=p['seed'],num_inference_steps=p['num_inference_steps'],frame_rate=self.spec['fps'])
   if master:meta.update(master_asset_id=master.asset_id,master_offset_ms=body['master_offset_ms'],master_source_sha256=master.sha256,master_source_unchanged=True,master_audio_preserved=False,audio_preservation_policy='The unchanged accepted master excerpt is retained for P2 composition. Generated clip audio is separate and is not claimed to preserve the original master.')
   return meta
