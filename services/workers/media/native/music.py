"""Native ACE-Step1.5 Turbo DiT, with explicit lyrics or instrumental input."""
import hashlib,json,os,shutil,threading,time,wave
from pathlib import Path
from .pins import verify_snapshot,gpu_serial
from .validation import MediaError
MODEL='ACE-Step/Ace-Step1.5';REVISION='19671f406d603126926c1b7e2adc169acbcade22'
CHECKPOINT='70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106'
SOURCE='ca1e85fe9430179831e6bc6be790c332190a3866';RELEASE='acestep15-turbo-19671f40-native-v1'
def settings(prompt,p=None,*,lyrics='',style=''):
 if not isinstance(prompt,str) or not prompt.strip() or not isinstance(style,str) or len(prompt)+len(style)>500:raise MediaError('INVALID_INPUT','A music caption/style of at most500characters is required')
 if not isinstance(lyrics,str) or len(lyrics)>4096:raise MediaError('INVALID_INPUT','Lyrics must be at most4096characters')
 p=p or {}
 if not isinstance(p,dict) or set(p)-{'duration_seconds','seed','inference_steps','bpm','language'}:raise MediaError('UNSUPPORTED_OPTION','Only declared native music controls are supported')
 d=p.get('duration_seconds',30);seed=p.get('seed',42);steps=p.get('inference_steps',8);bpm=p.get('bpm',120)
 for value,low,high in [(d,10,60),(seed,0,2147483647),(steps,8,8),(bpm,30,300)]:
  if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:raise MediaError('INVALID_LIMIT','Native music control is outside its immutable cap')
 if p.get('language','en')!='en':raise MediaError('UNSUPPORTED_LANGUAGE','Only English lyrics are advertised in this staging profile')
 return {'duration_seconds':d,'seed':seed,'inference_steps':8,'bpm':bpm,'language':'en'}

def validate_music(data,*,duration_seconds,expected=None):
 import array,io,struct,sys
 if not isinstance(data,bytes) or not 44<len(data)<=44+48000*4*duration_seconds:raise MediaError('INVALID_AUDIO','Music output exceeds its size/duration cap')
 if data[:4]!=b'RIFF' or data[8:12]!=b'WAVE' or struct.unpack_from('<I',data,4)[0]!=len(data)-8:raise MediaError('INVALID_AUDIO','Music RIFF/MIME mismatch')
 try:
  with wave.open(io.BytesIO(data),'rb') as f:
   if (f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getcomptype())!=(2,2,48000,'NONE'):raise MediaError('INVALID_AUDIO','Expected stereo48kHzPCM16')
   frames=f.getnframes();pcm=f.readframes(frames)
 except (wave.Error,EOFError) as e:raise MediaError('INVALID_AUDIO','Music failed complete decode') from e
 if not 4800<=frames<=duration_seconds*48000 or len(pcm)!=frames*4:raise MediaError('INVALID_AUDIO','Music frame count exceeds admitted duration')
 values=array.array('h',pcm)
 if sys.byteorder!='little':values.byteswap()
 if max(abs(v) for v in values)<16 or sum(v*v for v in values)/len(values)<4:raise MediaError('EMPTY_AUDIO','Nearly silent music is quarantined')
 meta={'mime_type':'audio/wav','codec':'pcm_s16le','channels':2,'sample_rate':48000,'duration_ms':round(frames/48),'size_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
 if expected and any(key in expected and expected[key]!=value for key,value in meta.items()):raise MediaError('MANIFEST_MISMATCH','Music bytes differ from declared manifest')
 return meta
class NativeMusicGenerator:
 capability_id='song-acestep15';suffix='.wav'
 def __init__(self,model_path,runtime_digest,work_root):
  from acestep.handler import AceStepHandler
  self.manifest=verify_snapshot(model_path,MODEL,REVISION,CHECKPOINT);self.runtime_digest=runtime_digest;self.lock=threading.Lock();self.model_path=Path(model_path)
  # Upstream syncs Python model code from its exact source revision. Use a
  # writable code overlay with immutable symlinked weights, never mutate cache.
  overlay=Path(work_root)/'checkpoints';overlay.mkdir(parents=True,exist_ok=True)
  for row in self.manifest['files']:
   src=self.model_path/row['path'];dest=overlay/row['path'];dest.parent.mkdir(parents=True,exist_ok=True)
   if src.suffix in {'.safetensors','.pt'}:
    if dest.exists() or dest.is_symlink():
     if not dest.is_symlink() or dest.resolve()!=src.resolve():raise MediaError('CHECKPOINT_MISMATCH','Native overlay weight link changed')
    else:dest.symlink_to(src)
   else:shutil.copy2(src,dest)
  os.environ['ACESTEP_CHECKPOINTS_DIR']=str(overlay)
  class OfflineDiTHandler(AceStepHandler):
   def _ensure_models_present(inner,**kwargs):
    # Upstream's convenience precheck also demands the optional LM. This
    # explicit DiT-only adapter already verifies every required file/hash.
    for rel in ['acestep-v15-turbo/model.safetensors','vae/diffusion_pytorch_model.safetensors','Qwen3-Embedding-0.6B/model.safetensors']:
     if not (overlay/rel).is_file():raise MediaError('CHECKPOINT_MISMATCH','Required native DiT component is missing')
    return None
  self.handler=OfflineDiTHandler();start=time.monotonic()
  message,ok=self.handler.initialize_service(project_root='/opt/acestep',config_path='acestep-v15-turbo',device='cuda',use_flash_attention=False,compile_model=False,offload_to_cpu=False,offload_dit_to_cpu=False,quantization=None,use_mlx_dit=False,vae_checkpoint='official')
  if not ok:raise MediaError('RUNTIME_LOAD_FAILED',message)
  if self.handler.config._attn_implementation!='sdpa':raise MediaError('ATTENTION_MISMATCH','Only the explicitly selected SDPA profile is allowed')
  self.load_seconds=time.monotonic()-start
  from loguru import logger
  logger.disable('acestep') # Upstream INFO generation logs can contain captions/lyrics.
 @staticmethod
 def validate(body):return settings(body.get('prompt'),body.get('parameters'),lyrics=body.get('lyrics',''),style=body.get('style',''))
 def health(self):
  import importlib.metadata as m
  return {'ready':True,'capability_id':self.capability_id,'model_id':MODEL,'release_id':RELEASE,'upstream_revision':REVISION,'checkpoint_digest':self.manifest['checkpoint_digest'],'runtime_image_digest':self.runtime_digest,'source_revision':SOURCE,'load_seconds':self.load_seconds,'runtime_versions':{n:m.version(n) for n in ['torch','transformers','diffusers','soundfile']},'lm_enabled':False,'conditioning':['text','lyrics','style'],'qualified':False}
 def generate_job(self,body,path,*,cancelled):
  from acestep.inference import GenerationParams,GenerationConfig,generate_music
  import torch
  p=self.validate(body);lyrics=body.get('lyrics','');caption='; '.join(v for v in [body.get('style','').strip(),body['prompt'].strip()] if v)
  with self.lock,gpu_serial(cancelled):
   if cancelled():raise InterruptedError('Music cancelled before dispatch')
   torch.cuda.reset_peak_memory_stats();start=time.monotonic()
   def before(module,args):
    if cancelled():raise InterruptedError('Music cancelled during diffusion')
   hook=self.handler.model.decoder.register_forward_pre_hook(before);raw_dir=Path(path).parent/('raw-'+Path(path).stem)
   try:
    params=GenerationParams(caption=caption,lyrics=lyrics or '[Instrumental]',instrumental=not bool(lyrics.strip()),duration=p['duration_seconds'],bpm=p['bpm'],vocal_language='en',inference_steps=8,guidance_scale=1.0,seed=p['seed'],thinking=False,use_cot_metas=False,use_cot_caption=False,use_cot_language=False)
    cfg=GenerationConfig(batch_size=1,seeds=[p['seed']],use_random_seed=False,audio_format='wav')
    result=generate_music(self.handler,None,params,cfg,save_dir=str(raw_dir))
   finally:hook.remove()
   if cancelled():raise InterruptedError('Music cancelled before publication')
   if not result.success or len(result.audios)!=1:raise MediaError('GENERATION_FAILED','ACE-Step did not return one usable native artifact')
   produced=Path(result.audios[0]['path'])
   try:data=produced.read_bytes();meta=validate_music(data,duration_seconds=p['duration_seconds']);Path(path).write_bytes(data)
   finally:shutil.rmtree(raw_dir,ignore_errors=True)
   meta.update(schema_version='1.0.0',model_id=MODEL,release_id=RELEASE,upstream_revision=REVISION,checkpoint_digest=self.manifest['checkpoint_digest'],runtime_image_digest=self.runtime_digest,source_revision=SOURCE,engine='acestep-native',environment_profile='gpu-staging',synthetic=False,qualified=False,license='ACE-Step MIT; bundled Qwen3-Embedding Apache-2.0',language='en',instrumental=not bool(lyrics.strip()),seed=p['seed'],num_inference_steps=8,duration_limit_seconds=p['duration_seconds'],completion_seconds=time.monotonic()-start,peak_allocated_bytes=torch.cuda.max_memory_allocated(),runtime_versions=self.health()['runtime_versions'],lm_enabled=False)
   return meta
