"""Live readiness of the exact native stock-voice runtime, never fixture parity."""
import os,threading,time
from .speech import MODEL,RELEASE,CHECKPOINT
from .stage_speech import REVISION
from .client import private_origin,token
_CACHE={'at':0,'value':{}};LOCK=threading.Lock()
def status():
 if os.getenv('TULSHE_MEDIA_ENABLED')!='1':return {}
 with LOCK:
  if time.monotonic()-_CACHE['at']<2:return dict(_CACHE['value'])
  value={}
  try:
   import httpx
   secret=token()
   if len(secret)<32:raise ValueError('Missing private credential')
   endpoint=private_origin(os.getenv('TULSHE_MEDIA_URL','http://127.0.0.1:18104'))
   with httpx.Client(timeout=.35,trust_env=False,follow_redirects=False) as client:r=client.get(endpoint+'/healthz',headers={'Authorization':'Bearer '+secret})
   if r.status_code==200:
    data=r.json()
    if data.get('ready') is True and data.get('model_id')==MODEL and data.get('release_id')==RELEASE and data.get('checkpoint_digest')==CHECKPOINT and data.get('upstream_revision')==REVISION:value=data
  except Exception:pass
  _CACHE.update(at=time.monotonic(),value=value);return dict(value)
def capabilities(retention_days,*,health=None,plan=None):
 offline_override=health is not None
 health=status() if health is None else health;ready=health.get('ready') is True and health.get('model_id')==MODEL and health.get('release_id')==RELEASE and health.get('checkpoint_digest')==CHECKPOINT and health.get('upstream_revision')==REVISION
 result=[{'id':'speech-qwen3-06b','label':'Qwen3-TTS0.6B · local stock voices','name':'Qwen3-TTS0.6B · local stock voices','mode':'speech','model_id':MODEL,'route':'native-qwen3-tts','release_id':RELEASE,'price_credits':60,'price_scope':'Provisional local engineering credits; production pricing unqualified.','readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The pinned native stock-voice worker is not ready.','environment_profile':'gpu-staging','inputs':['text'],'outputs':['audio'],'output_mime_types':['audio/wav'],'supports_reference_images':False,'supports_reference_audio':False,'languages':['en'],'voices':['Ryan','Aiden'],'limits':{'max_input_characters':1000,'max_duration_seconds':60,'max_output_bytes':2880044,'sample_rate':24000,'channels':1},'parameters':{'voice':{'type':'string','enum':['Ryan','Aiden'],'default':'Ryan','title':'Stock voice'},'language':{'type':'string','enum':['en'],'default':'en','title':'Language'},'duration_seconds':{'type':'integer','minimum':1,'maximum':60,'default':15,'title':'Maximum duration (seconds)'},'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':0,'title':'Seed'}},'external':False,'paid_only':False,'provider':None,'provider_details':{},'retention_days':retention_days,'checkpoint_revision':REVISION,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':health.get('runtime_image_digest'),'runtime_version':'qwen-tts==0.1.1','license':'Apache-2.0','limitation':'English stock voices only. A maximum duration can stop generation before all text is spoken; no cloned voice, emotion instruction or Bengali quality claim.'}]
 from .music import MODEL as MUSIC_MODEL,REVISION as MUSIC_REVISION,RELEASE as MUSIC_RELEASE,CHECKPOINT as MUSIC_CHECKPOINT
 from .video import MODEL as VIDEO_MODEL,REVISION as VIDEO_REVISION,RELEASE as VIDEO_RELEASE,CHECKPOINT as VIDEO_CHECKPOINT
 for profile,ident,mode,model,revision,release,checkpoint,route,price in [
  ('music','song-acestep15','song',MUSIC_MODEL,MUSIC_REVISION,MUSIC_RELEASE,MUSIC_CHECKPOINT,'native-acestep-music',50),
  ('video','video-kandinsky6-lite','video',VIDEO_MODEL,VIDEO_REVISION,VIDEO_RELEASE,VIDEO_CHECKPOINT,'native-kandinsky6-video',225)]:
  info=_profile_status(profile,model,revision,release,checkpoint) if not offline_override else {};ready=bool(info);entitled=mode!='video' or plan!='free';available=ready and entitled
  controls=({'duration_seconds':{'type':'integer','minimum':10,'maximum':60,'default':30,'title':'Song duration (seconds)'},'bpm':{'type':'integer','minimum':30,'maximum':300,'default':120,'title':'Tempo (BPM)'},'inference_steps':{'type':'integer','enum':[8],'minimum':8,'maximum':8,'default':8,'title':'Native diffusion steps'},'language':{'type':'string','enum':['en'],'default':'en','title':'Lyrics language'}} if mode=='song' else {'width':{'type':'integer','enum':[864],'minimum':864,'maximum':864,'default':864,'title':'Width (pixels)'},'height':{'type':'integer','enum':[480],'minimum':480,'maximum':480,'default':480,'title':'Height (pixels)'},'duration_seconds':{'type':'integer','enum':[5],'minimum':5,'maximum':5,'default':5,'title':'Model clip length (~5s; container up to5.1s)'},'num_inference_steps':{'type':'integer','enum':[10],'minimum':10,'maximum':10,'default':10,'title':'Native diffusion steps'}})
  controls['seed']={'type':'integer','minimum':0,'maximum':2147483647,'default':42,'title':'Seed'}
  limits={'max_input_characters':500,'max_lyrics_characters':4096,'max_duration_seconds':60,'sample_rate':48000,'channels':2,'max_output_bytes':11520044} if mode=='song' else {'max_input_characters':2000,'max_duration_seconds':5.1,'max_duration_ms':5100,'max_width':864,'max_height':480,'max_frames':121,'max_output_bytes':20971520}
  label='ACE-Step1.5 Turbo · local song' if mode=='song' else 'Kandinsky6 Lite · local SD audio/video'
  result.append({'id':ident,'name':label,'label':label,'mode':mode,'model_id':model,'route':route,'release_id':release,'price_credits':price,'price_scope':'Provisional local engineering credits; production pricing unqualified.','readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':available,'unavailable_code':None if available else 'entitlement_required' if not entitled else 'route_unavailable','unavailable_reason':None if available else 'A paid plan is required.' if not entitled else 'The exact native media worker is not ready.','environment_profile':'gpu-staging','inputs':['text','lyrics','style'] if mode=='song' else ['text'],'outputs':['audio'] if mode=='song' else ['video','audio'],'output_mime_types':['audio/wav'] if mode=='song' else ['video/mp4'],'supports_reference_images':False,'supports_reference_audio':False,'languages':['en'],'limits':limits,'parameters':controls,'external':False,'paid_only':mode=='video','provider':None,'provider_details':{},'retention_days':retention_days,'checkpoint_revision':revision,'checkpoint_digest':checkpoint,'runtime_image_digest':info.get('runtime_image_digest'),'runtime_version':'ACE-Step1.5 native pinned source' if mode=='song' else 'diffusers==0.43.0','license':'MIT; component licenses retained in snapshot','limitation':'Blank lyrics selects instrumental; original lyrics are passed directly. English lyric-order/intelligibility and60/120second quality remain unqualified.' if mode=='song' else 'Fixed864×480 SD,121frames@24fps with generated audio; container up to5.1s. No720p/1080p, image/audio conditioning or lip-sync qualification.'})
 from .effects import MODEL as E_MODEL,REVISION as E_REVISION,RELEASE as E_RELEASE,CHECKPOINT as E_CHECKPOINT
 info=_profile_status('effects',E_MODEL,E_REVISION,E_RELEASE,E_CHECKPOINT) if not offline_override else {};ready=bool(info)
 result.append({'id':'effects-moss','name':'MOSS SoundEffect · local ambience/foley','label':'MOSS SoundEffect · local ambience/foley','mode':'effects','model_id':E_MODEL,'route':'native-moss-effects','release_id':E_RELEASE,'price_credits':50,'price_scope':'Provisional local engineering credits; production pricing unqualified.','readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The pinned native effects worker is not ready.','environment_profile':'gpu-staging','inputs':['text'],'outputs':['audio'],'output_mime_types':['audio/wav'],'supports_reference_images':False,'supports_reference_audio':False,'languages':['en'],'limits':{'max_input_characters':500,'max_duration_seconds':10,'max_output_bytes':480044,'sample_rate':24000,'channels':1},'parameters':{'duration_seconds':{'type':'integer','minimum':2,'maximum':10,'default':4,'title':'Maximum duration (seconds)'},'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':42,'title':'Seed'},'language':{'type':'string','enum':['en'],'default':'en','title':'Prompt language'}},'external':False,'paid_only':False,'provider':None,'provider_details':{},'retention_days':retention_days,'checkpoint_revision':E_REVISION,'checkpoint_digest':E_CHECKPOINT,'runtime_image_digest':info.get('runtime_image_digest'),'runtime_version':'MOSS native pinned remote code; transformers==5.23.0','license':'Apache-2.0','limitation':'Text-to-effect only, maximum duration rather than exact length; semantic fidelity and30second quality/load qualification remain open.'})
 return result

_PROFILE_CACHE={}
def _profile_status(profile,model,revision,release,checkpoint):
 if os.getenv({'music':'TULSHE_MUSIC_ENABLED','video':'TULSHE_VIDEO_ENABLED','effects':'TULSHE_EFFECTS_ENABLED'}[profile])!='1':return {}
 with LOCK:
  old=_PROFILE_CACHE.get(profile,{})
  if time.monotonic()-old.get('at',0)<2:return dict(old.get('value',{}))
  info={}
  try:
   import httpx
   endpoint=private_origin(os.getenv({'music':'TULSHE_MUSIC_URL','video':'TULSHE_VIDEO_URL','effects':'TULSHE_EFFECTS_URL'}[profile],'http://127.0.0.1:'+{'music':'18105','video':'18106','effects':'18107'}[profile]))
   secret=token()
   if len(secret)<32:raise ValueError('Missing private service credential')
   with httpx.Client(timeout=.35,trust_env=False,follow_redirects=False) as client:r=client.get(endpoint+'/healthz',headers={'Authorization':'Bearer '+secret})
   if r.status_code==200:
    candidate=r.json()
    if candidate.get('ready') is True and all(candidate.get(k)==v for k,v in [('model_id',model),('upstream_revision',revision),('release_id',release),('checkpoint_digest',checkpoint)]):info=candidate
  except Exception:pass
  _PROFILE_CACHE[profile]={'at':time.monotonic(),'value':info};return dict(info)
