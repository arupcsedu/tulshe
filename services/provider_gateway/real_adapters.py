"""Documented fixed-origin vendor protocols. No network authorization is granted.

Only the explicit model endpoints below exist. The durable gateway owns dispatch,
credentials, policy gates, uncertainty and supplier invoice reconciliation.
"""
from __future__ import annotations
import base64,hashlib,io,ipaddress,json,re,wave
from urllib.parse import urlsplit
from .gateway import ProviderError
RUNWAY_ORIGIN='https://api.dev.runwayml.com'
RUNWAY_VERSION='2024-11-06'
VERTEX_ORIGINS={'global':'https://aiplatform.googleapis.com','us-central1':'https://us-central1-aiplatform.googleapis.com'}
UUID=re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$')

def integer(value,minimum,maximum,code='INVALID_INPUT'):
 if type(value) is not int or not minimum<=value<=maximum:raise ProviderError(code,'A declared integer control exceeds its accepted bound')
 return value

def bounded_text(value,maximum):
 if not isinstance(value,str) or not value.strip() or len(value.encode('utf-16-le'))//2>maximum:raise ProviderError('INVALID_INPUT','A bounded plain text prompt is required')
 return value

def object_response(value):
 if not isinstance(value,dict):raise ProviderError('MALFORMED_UPSTREAM','Vendor response must be a JSON object')
 return value

def output_url(value,allowed_hosts):
 if not isinstance(value,str) or len(value)>8192:raise ProviderError('OUTPUT_POLICY','Vendor output URL is invalid')
 try:p=urlsplit(value);port=p.port
 except ValueError:raise ProviderError('OUTPUT_POLICY','Vendor output URL is invalid')
 if p.scheme!='https' or p.hostname not in allowed_hosts or p.username or p.password or port not in {None,443}:raise ProviderError('OUTPUT_POLICY','Vendor output host is outside the operator-reviewed allowlist')
 try:address=ipaddress.ip_address(p.hostname)
 except ValueError:address=None
 if address is not None and not address.is_global:raise ProviderError('OUTPUT_POLICY','Private vendor output addresses are forbidden')
 return value

class RunwayVideo:
 provider_id='runway';model_id='gen4.5';origin=RUNWAY_ORIGIN;minimum_poll_seconds=5;max_response_bytes=1024*1024
 def prepare(self,envelope,policy):
  data=envelope['input'];p=envelope.get('parameters',{})
  if set(data)!={'prompt'} or set(p)-{'duration_seconds','ratio','seed'} or envelope['asset_refs']:raise ProviderError('UNSUPPORTED_INPUT','This exact Runway profile supports text-to-video only')
  prompt=bounded_text(data['prompt'],1000);duration=integer(p.get('duration_seconds',5),2,5)
  ratio=p.get('ratio','1280:720')
  if ratio not in ('1280:720','720:1280'):raise ProviderError('UNSUPPORTED_INPUT','Only the reviewed720p orientations are allowed')
  if envelope['max_units']!=duration*1000:raise ProviderError('UNIT_CAP','Runway duration must match its frozen millisecond cap')
  payload={'model':self.model_id,'promptText':prompt,'duration':duration,'ratio':ratio,'outputFormat':'mp4'}
  if 'seed' in p:payload['seed']=integer(p['seed'],0,4294967295)
  return '/v1/text_to_video',payload
 def headers(self,credential):return {'Authorization':'Bearer '+credential,'X-Runway-Version':RUNWAY_VERSION}
 def parse_submit(self,data,policy):
  data=object_response(data);ident=data.get('id')
  if not isinstance(ident,str) or not UUID.fullmatch(ident):raise ProviderError('MALFORMED_UPSTREAM','Runway did not return a valid original task ID')
  return {'state':'processing','remote_id':ident,'provider_usage':None,'delivered_duration_ms':None,'outputs':[]}
 def parse_status(self,data,remote_id,policy):
  data=object_response(data)
  if data.get('id')!=remote_id:raise ProviderError('UPSTREAM_SCOPE','Vendor response belongs to another operation')
  if not isinstance(data.get('status'),str):raise ProviderError('MALFORMED_UPSTREAM','Runway status must be a declared string')
  state={'PENDING':'processing','THROTTLED':'processing','RUNNING':'processing','SUCCEEDED':'completed','FAILED':'failed','CANCELLED':'cancelled'}.get(data.get('status'))
  if state is None:raise ProviderError('MALFORMED_UPSTREAM','Unknown Runway task status')
  credits=None
  if 'cost' in data:
   cost=object_response(data['cost']);credits=integer(cost.get('credits'),0,10**9,'MALFORMED_UPSTREAM')
  # estimatedCost is deliberately never treated as authoritative usage/fiat.
  outputs=[]
  if state=='completed':
   values=data.get('output')
   if not isinstance(values,list) or len(values)!=1:raise ProviderError('MALFORMED_UPSTREAM','Expected one reviewed video output')
   outputs=[{'url':output_url(values[0],policy.output_hosts),'mime_type':'video/mp4','validation_state':'quarantined'}]
  return {'state':state,'remote_id':remote_id,'provider_usage':{'unit':'vendor_credits','units':credits,'authoritative':True} if credits is not None else None,'delivered_duration_ms':None,'outputs':outputs}
 def status_path(self,remote_id):
  if not UUID.fullmatch(remote_id):raise ProviderError('UPSTREAM_SCOPE','Invalid original vendor task ID')
  return '/v1/tasks/'+remote_id

class VertexLyria:
 provider_id='vertex-lyria';model_id='lyria-002';minimum_poll_seconds=0;max_response_bytes=12*1024*1024
 def origin_for(self,policy):
  if policy.region not in VERTEX_ORIGINS:raise ProviderError('REGION_DENIED','Lyria region requires an explicitly reviewed endpoint')
  return VERTEX_ORIGINS[policy.region]
 def prepare(self,envelope,policy):
  data=envelope['input'];p=envelope.get('parameters',{})
  if set(data)-{'prompt','negative_prompt'} or set(p)-{'seed'} or envelope['asset_refs']:raise ProviderError('UNSUPPORTED_INPUT','The reviewed Lyria profile accepts text only; no vocals, lyrics, references or duration control')
  if envelope['max_units']!=32800:raise ProviderError('UNIT_CAP','Lyria has a fixed admitted32.8second maximum, not the120second fixture SKU')
  if not re.fullmatch(r'[a-z][a-z0-9-]{4,61}[a-z0-9]',policy.project_id):raise ProviderError('PROJECT_SCOPE','A fixed operator-owned Google project ID is required')
  instance={'prompt':bounded_text(data.get('prompt'),1000)}
  if data.get('negative_prompt'):instance['negative_prompt']=bounded_text(data['negative_prompt'],1000)
  parameters={}
  if 'seed' in p:instance['seed']=integer(p['seed'],0,2147483647)
  else:parameters={'sample_count':1}
  path=f'/v1/projects/{policy.project_id}/locations/{policy.region}/publishers/google/models/lyria-002:predict'
  return path,{'instances':[instance],'parameters':parameters}
 def headers(self,credential):return {'Authorization':'Bearer '+credential}
 def parse_submit(self,data,policy):
  data=object_response(data);predictions=data.get('predictions')
  expected=f'projects/{policy.project_id}/locations/{policy.region}/publishers/google/models/lyria-002'
  if data.get('model') is not None and data['model']!=expected:raise ProviderError('UPSTREAM_SCOPE','Lyria response identifies a different project/model')
  if not isinstance(predictions,list) or len(predictions)!=1 or not isinstance(predictions[0],dict) or predictions[0].get('mimeType')!='audio/wav':raise ProviderError('MALFORMED_UPSTREAM','Expected exactly one Lyria WAV prediction')
  encoded=predictions[0].get('audioContent')
  if not isinstance(encoded,str) or len(encoded)>10*1024*1024:raise ProviderError('OUTPUT_CAP','Lyria payload exceeds its transfer cap')
  try:audio=base64.b64decode(encoded,validate=True)
  except ValueError:raise ProviderError('MALFORMED_UPSTREAM','Lyria payload is not valid base64')
  metadata=validate_lyria_wav(audio)
  return {'state':'completed','remote_id':None,'provider_usage':None,'delivered_duration_ms':metadata['duration_ms'],'outputs':[{'mime_type':'audio/wav','sha256':metadata['sha256'],'size_bytes':len(audio),'duration_ms':metadata['duration_ms'],'sample_rate':48000,'channels':metadata['channels'],'validation_state':'quarantined'}],'artifact_bytes':audio}

def validate_lyria_wav(audio):
 if not isinstance(audio,bytes) or not 44<len(audio)<=8*1024*1024:raise ProviderError('OUTPUT_CAP','Lyria WAV exceeds the admitted output size')
 if audio[:4]!=b'RIFF' or int.from_bytes(audio[4:8],'little')+8!=len(audio) or audio[8:12]!=b'WAVE':raise ProviderError('OUTPUT_FORMAT','Lyria WAV container length is inconsistent')
 try:
  with wave.open(io.BytesIO(audio),'rb') as stream:
   rate=stream.getframerate();channels=stream.getnchannels();width=stream.getsampwidth();frames=stream.getnframes();pcm=stream.readframes(frames)
   if rate!=48000 or channels not in {1,2} or width not in {2,3,4} or stream.getcomptype()!='NONE' or len(pcm)!=frames*channels*width:raise ProviderError('OUTPUT_FORMAT','Lyria WAV failed bounded complete PCM decode')
 except (wave.Error,EOFError):raise ProviderError('OUTPUT_FORMAT','Lyria did not return a decodable PCM WAV')
 duration=frames*1000/rate
 # Official model/guide say32.8s; reference prose says30s. Keep the
 # admitted maximum and measured duration without inventing an exact promise.
 if not 30000<=duration<=32800:raise ProviderError('OUTPUT_CAP','Lyria WAV is outside the documented30–32.8second envelope')
 if not any(pcm):raise ProviderError('EMPTY_OUTPUT','Silent Lyria output is quarantined')
 return {'duration_ms':round(duration),'sample_rate':rate,'channels':channels,'sha256':hashlib.sha256(audio).hexdigest()}
