"""Native pinned Qwen3-TTS CustomVoice; no voice cloning or remote loads."""
import hashlib,json,threading,time,wave
from pathlib import Path
from .stage_speech import MODEL,REVISION
from .validation import MediaError,settings,validate_wav
from .pins import gpu_serial
RELEASE='qwen3tts-06b-85e237c1-011-v1'
CHECKPOINT='2b2c862b0b0e4ce5b20441461eb35ed308ed4fbcc98fd85aa5cb98f24a348889'
class NativeSpeechGenerator:
 def __init__(self,model_path,runtime_digest):
  import torch
  from qwen_tts import Qwen3TTSModel
  path=Path(model_path);manifest=json.loads((path/'snapshot-manifest.json').read_text())
  if manifest['model_id']!=MODEL or manifest['upstream_revision']!=REVISION or manifest['checkpoint_digest']!=CHECKPOINT:raise MediaError('CHECKPOINT_MISMATCH','Native speech snapshot pin mismatch')
  records=manifest['files']
  if hashlib.sha256(json.dumps(records,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=CHECKPOINT:raise MediaError('CHECKPOINT_MISMATCH','Snapshot manifest digest mismatch')
  for row in records:
   file=path/row['path']
   if not file.is_file() or file.stat().st_size!=row['size_bytes']:raise MediaError('CHECKPOINT_MISMATCH','Snapshot file is missing or changed')
   sha=hashlib.sha256()
   with file.open('rb') as stream:
    for chunk in iter(lambda:stream.read(4*1024*1024),b''):sha.update(chunk)
   if sha.hexdigest()!=row['sha256']:raise MediaError('CHECKPOINT_MISMATCH','Snapshot file digest mismatch')
  if not torch.cuda.is_available():raise MediaError('GPU_REQUIRED','Native speech staging profile requires its reserved GPU')
  started=time.monotonic();self.model=Qwen3TTSModel.from_pretrained(str(path),device_map='cuda:0',dtype=torch.bfloat16,attn_implementation='sdpa',local_files_only=True)
  speakers={s.lower() for s in self.model.get_supported_speakers()}
  if not {'ryan','aiden'}<=speakers:raise MediaError('VOICE_MISMATCH','Pinned stock voices are unavailable')
  self.runtime_digest=runtime_digest;self.lock=threading.Lock();self.load_seconds=time.monotonic()-started
 def health(self):
  import importlib.metadata as m
  return {'ready':True,'model_id':MODEL,'release_id':RELEASE,'upstream_revision':REVISION,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':self.runtime_digest,'load_seconds':self.load_seconds,'runtime_versions':{n:m.version(n) for n in ['qwen-tts','torch','transformers','accelerate','soundfile']},'voices':['Ryan','Aiden'],'languages':['en'],'reference_audio':False,'qualified':False}
 def generate(self,prompt,parameters,path,*,cancelled=lambda:False):
  import numpy as np
  import torch
  from transformers import StoppingCriteria,StoppingCriteriaList
  p=settings(prompt,parameters)
  class Cancel(StoppingCriteria):
   def __call__(self,input_ids,scores,**kwargs):return torch.tensor([bool(cancelled())],device=input_ids.device)
  with self.lock,gpu_serial(cancelled):
   if cancelled():raise InterruptedError('Speech cancelled before model dispatch')
   torch.manual_seed(p['seed']);torch.cuda.reset_peak_memory_stats();started=time.monotonic()
   wavs,sr=self.model.generate_custom_voice(text=prompt,language='English',speaker=p['voice'],do_sample=False,subtalker_dosample=False,max_new_tokens=p['duration_seconds']*12,stopping_criteria=StoppingCriteriaList([Cancel()]))
   if cancelled():raise InterruptedError('Speech cancelled during generation')
   if sr!=24000 or len(wavs)!=1:raise MediaError('MALFORMED_OUTPUT','Native speech output format mismatch')
   audio=np.asarray(wavs[0])
   if audio.ndim!=1 or not audio.size or not np.isfinite(audio).all():raise MediaError('MALFORMED_OUTPUT','Native speech output is empty or nonfinite')
   if len(audio)>sr*p['duration_seconds']:raise MediaError('DURATION_EXCEEDED','Native output exceeds the admitted duration cap; the artifact is quarantined')
   pcm=(np.clip(audio,-1,1)*32767).round().astype('<i2').tobytes();path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
   with wave.open(str(path),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(sr);f.writeframes(pcm)
   metadata=validate_wav(path.read_bytes(),duration_seconds=p['duration_seconds'])
   metadata.update(schema_version='1.0.0',model_id=MODEL,release_id=RELEASE,upstream_revision=REVISION,checkpoint_digest=CHECKPOINT,runtime_image_digest=self.runtime_digest,engine='qwen-tts-native',environment_profile='gpu-staging',synthetic=False,qualified=False,license='Apache-2.0',voice=p['voice'],language='en',seed=p['seed'],duration_limit_seconds=p['duration_seconds'],completion_seconds=time.monotonic()-started,peak_allocated_bytes=torch.cuda.max_memory_allocated(),runtime_versions=self.health()['runtime_versions'])
   return metadata
