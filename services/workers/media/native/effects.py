"""Pinned native MOSS text-to-sound-effect with separately pinned audio codec."""
import hashlib,math,os,threading,time,wave
from pathlib import Path
from .pins import verify_snapshot,gpu_serial
from .validation import MediaError,validate_wav
MODEL='OpenMOSS-Team/MOSS-SoundEffect';REVISION='1cc77ff2357c8aa8f95fd0c6512cf3cf65860d6e';CHECKPOINT='6d861b9bf42054deb199021c1e0aa0ffd9bfc933b4547173000af4fe37d65719'
CODEC='OpenMOSS-Team/MOSS-Audio-Tokenizer';CODEC_REVISION='3cd226ba2947efa357ef453bcad111b6eafba782';CODEC_DIGEST='158f27acf9e15743bd2384129b3a2462159e27d9fcac2e9a8f5a18148052972e'
RELEASE='moss-effects-1cc77ff2-t523-bounded-v2'
def settings(prompt,p=None):
 if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>500:raise MediaError('INVALID_INPUT','A bounded sound-effect description is required')
 p=p or {}
 if not isinstance(p,dict) or set(p)-{'duration_seconds','seed','language'}:raise MediaError('UNSUPPORTED_OPTION','Only declared text-to-effect controls are supported')
 d=p.get('duration_seconds',4);seed=p.get('seed',42)
 if type(d) is not int or not 2<=d<=10 or type(seed) is not int or not 0<=seed<=2147483647:raise MediaError('INVALID_LIMIT','Sound-effect cap or seed is outside the admitted bounds')
 if p.get('language','en')!='en':raise MediaError('UNSUPPORTED_LANGUAGE','Only English prompts are advertised in this staging profile')
 return {'duration_seconds':d,'seed':seed,'language':'en'}
class NativeEffectsGenerator:
 capability_id='effects-moss';suffix='.wav'
 def __init__(self,model_path,codec_path,runtime_digest):
  import torch
  from transformers import AutoModel
  from transformers.dynamic_module_utils import get_class_from_dynamic_module
  self.manifest=verify_snapshot(model_path,MODEL,REVISION,CHECKPOINT);verify_snapshot(codec_path,CODEC,CODEC_REVISION,CODEC_DIGEST)
  self.runtime_digest=runtime_digest;self.lock=threading.Lock();started=time.monotonic()
  # Exact remote-code files are verified locally above, with offline loading.
  if os.getenv('HF_HUB_OFFLINE')!='1' or os.getenv('TRANSFORMERS_OFFLINE')!='1':raise MediaError('OFFLINE_REQUIRED','Pinned native effects loads require offline mode')
  with gpu_serial():
   torch.backends.cuda.enable_cudnn_sdp(False)
   processor_class=get_class_from_dynamic_module('processing_moss_tts.MossTTSDelayProcessor',model_path,local_files_only=True)
   self.processor=processor_class.from_pretrained(model_path,codec_path=codec_path,trust_remote_code=True)
   self.processor.audio_tokenizer=self.processor.audio_tokenizer.to('cuda')
   self.model=AutoModel.from_pretrained(model_path,trust_remote_code=True,local_files_only=True,attn_implementation='sdpa',torch_dtype=torch.bfloat16).to('cuda').eval()
  self.load_seconds=time.monotonic()-started
 @staticmethod
 def validate(body):
  if body.get('lyrics') or body.get('style'):raise MediaError('UNSUPPORTED_OPTION','Effects accept a description only')
  return settings(body.get('prompt'),body.get('parameters'))
 def health(self):
  import importlib.metadata as m
  return {'ready':True,'capability_id':self.capability_id,'model_id':MODEL,'release_id':RELEASE,'upstream_revision':REVISION,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':self.runtime_digest,'codec_model_id':CODEC,'codec_revision':CODEC_REVISION,'codec_digest':CODEC_DIGEST,'load_seconds':self.load_seconds,'runtime_versions':{n:m.version(n) for n in ['torch','transformers','av']},'conditioning':['text'],'qualified':False}
 def generate_job(self,body,path,*,cancelled):
  import numpy as np,torch
  p=self.validate(body)
  with self.lock,gpu_serial(cancelled):
   if cancelled():raise InterruptedError('Sound effect cancelled before dispatch')
   torch.manual_seed(p['seed']);torch.cuda.reset_peak_memory_stats();start=time.monotonic();tokens=max(1,math.floor(p['duration_seconds']*12.5)-2) # Reserve two codec frames for native decoder boundary padding.
   conversation=[[self.processor.build_user_message(ambient_sound=body['prompt'],tokens=tokens)]]
   batch=self.processor(conversation,mode='generation');ids=batch['input_ids'].to('cuda');mask=batch['attention_mask'].to('cuda')
   if ids.shape[1]>2048:raise MediaError('INPUT_CAP','Sound-effect text exceeds exact tokenizer cap')
   def before(module,args):
    if cancelled():raise InterruptedError('Sound effect cancelled during model generation')
   hook=self.model.register_forward_pre_hook(before)
   try:
    with torch.inference_mode():output=self.model.generate(input_ids=ids,attention_mask=mask,max_new_tokens=tokens+64)
   finally:hook.remove()
   if cancelled():raise InterruptedError('Sound effect cancelled before decode')
   messages=self.processor.decode(output)
   if len(messages)!=1 or len(messages[0].audio_codes_list)!=1:raise MediaError('MALFORMED_OUTPUT','MOSS did not return one decoded sound effect')
   audio=messages[0].audio_codes_list[0].detach().float().cpu().numpy().reshape(-1)
   if not np.isfinite(audio).all() or self.processor.model_config.sampling_rate!=24000:raise MediaError('INVALID_AUDIO','MOSS output samples or rate are invalid')
   if len(audio)>p['duration_seconds']*24000:
    error=MediaError('DURATION_EXCEEDED','MOSS output exceeds its admitted cap; no trimming is performed');error.details={'decoded_samples':len(audio),'max_samples':p['duration_seconds']*24000,'requested_audio_tokens':tokens};raise error
   if cancelled():raise InterruptedError('Sound effect cancelled before publication')
   path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
   with wave.open(str(path),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes((np.clip(audio,-1,1)*32767).round().astype('<i2').tobytes())
   meta=validate_wav(path.read_bytes(),duration_seconds=p['duration_seconds']);meta.update(schema_version='1.0.0',model_id=MODEL,release_id=RELEASE,upstream_revision=REVISION,checkpoint_digest=CHECKPOINT,runtime_image_digest=self.runtime_digest,engine='moss-soundeffect-native',environment_profile='gpu-staging',synthetic=False,qualified=False,license='Apache-2.0',seed=p['seed'],codec_model_id=CODEC,codec_revision=CODEC_REVISION,codec_digest=CODEC_DIGEST,duration_limit_seconds=p['duration_seconds'],completion_seconds=time.monotonic()-start,peak_allocated_bytes=torch.cuda.max_memory_allocated(),runtime_versions=self.health()['runtime_versions'])
   return meta
