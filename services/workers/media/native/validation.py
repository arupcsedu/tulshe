"""Bounded full-decode validation for the native PCM speech artifact."""
import array,hashlib,io,struct,sys,wave
class MediaError(ValueError):
 def __init__(self,code,message):self.code=code;super().__init__(message)

def settings(prompt,parameters=None):
 if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>1000:raise MediaError('INVALID_INPUT','Enter1–1000characters of speech text')
 p=parameters or {}
 if not isinstance(p,dict) or set(p)-{'voice','language','duration_seconds','seed'}:raise MediaError('UNSUPPORTED_OPTION','Only stock voice, English language, duration cap and seed are supported')
 voice=p.get('voice','Ryan');language=p.get('language','en');duration=p.get('duration_seconds',15);seed=p.get('seed',0)
 if voice not in {'Ryan','Aiden'} or language!='en':raise MediaError('UNSUPPORTED_VOICE','Choose a declared English stock voice')
 if isinstance(duration,bool) or not isinstance(duration,int) or not 1<=duration<=60:raise MediaError('INVALID_LIMIT','Duration cap must be1–60seconds')
 if isinstance(seed,bool) or not isinstance(seed,int) or not 0<=seed<=2147483647:raise MediaError('INVALID_LIMIT','Seed must be a bounded integer')
 return {'voice':voice,'language':language,'duration_seconds':duration,'seed':seed}

def validate_wav(data,*,duration_seconds=60,expected=None):
 if not isinstance(data,bytes) or not 44<len(data)<=44+24000*2*duration_seconds:raise MediaError('INVALID_AUDIO','WAV size exceeds its admitted cap')
 if data[:4]!=b'RIFF' or data[8:12]!=b'WAVE' or struct.unpack_from('<I',data,4)[0]!=len(data)-8:raise MediaError('INVALID_AUDIO','Invalid RIFF size or MIME')
 try:
  with wave.open(io.BytesIO(data),'rb') as f:
   if f.getnchannels()!=1 or f.getsampwidth()!=2 or f.getframerate()!=24000 or f.getcomptype()!='NONE':raise MediaError('INVALID_AUDIO','Expected mono24kHz PCM16')
   frames=f.getnframes();pcm=f.readframes(frames)
 except (wave.Error,EOFError) as exc:raise MediaError('INVALID_AUDIO','WAV failed full decode') from exc
 if not 2400<=frames<=duration_seconds*24000 or len(pcm)!=frames*2:raise MediaError('INVALID_AUDIO','Audio duration or decoded frames are invalid')
 values=array.array('h',pcm)
 if sys.byteorder!='little':values.byteswap()
 peak=max(abs(v) for v in values);energy=sum(v*v for v in values)/len(values)
 if peak<16 or energy<4:raise MediaError('EMPTY_AUDIO','Silent or nearly empty audio is quarantined')
 result={'mime_type':'audio/wav','codec':'pcm_s16le','sample_rate':24000,'channels':1,'duration_ms':round(frames*1000/24000),'size_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
 if expected:
  for key,value in result.items():
   if key in expected and expected[key]!=value:raise MediaError('MANIFEST_MISMATCH','Audio bytes differ from declared '+key)
 return result
