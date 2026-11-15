"""Exact conditioned profiles and pre-dispatch checks shared by API/private cell."""
from __future__ import annotations
import base64,hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
from .conditioned import TARGETS
from .validation import MediaError

VERSION='1.0.0'
PROFILES={
 'kandinsky6-image':{'id':'video-kandinsky6-image','release_id':'kandinsky6-i2av-4c487e8b-d043-v1','checkpoint_digest':'621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560','port':18108,'master_audio':'editor-only','price_credits':180},
 'kandinsky6-master-audio':{'id':'video-kandinsky6-audio','release_id':'kandinsky6-a2av-4c487e8b-native-v1','checkpoint_digest':None,'port':18109,'master_audio':'required','price_credits':0},
 'wan22-performer':{'id':'video-wan22-performer','release_id':'wan22-s2v-dab4e9c5-native-v1','checkpoint_digest':None,'port':18110,'master_audio':'required','price_credits':0},
 'ltx25-audio':{'id':'video-ltx25-audio','release_id':'ltx25-a2v-49b093a3-native-v1','checkpoint_digest':None,'port':18111,'master_audio':'required','price_credits':0},
}
MAX_ASSET=20*1024*1024
MAX_OUTPUT=20*1024*1024
SHA=re.compile(r'^[0-9a-f]{64}$')
ID=re.compile(r'^[A-Za-z0-9_:.\-]{1,160}$')
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def adapter_digest():
 root=Path(__file__).parent
 names=['conditioned.py','conditioned_protocol.py','conditioned_runtime.py','conditioned_server.py','video.py','pins.py','validation.py']
 return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})
def utc(value):
 try:
  result=datetime.fromisoformat(value.replace('Z','+00:00'))
  if result.tzinfo is None:raise ValueError()
  return result
 except (TypeError,ValueError,AttributeError):raise MediaError('ASSET_EXPIRED','A timezone-bound source expiry is required') from None
def settings(target,prompt,parameters=None):
 if target not in PROFILES:raise MediaError('UNSUPPORTED_PROFILE','Unknown conditioned video target')
 if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>2000:raise MediaError('INVALID_INPUT','A bounded conditioned video prompt is required')
 values={} if parameters is None else parameters;spec=TARGETS[target]
 if not isinstance(values,dict) or set(values)-{'width','height','duration_seconds','num_inference_steps','seed'}:raise MediaError('UNSUPPORTED_OPTION','Only declared exact conditioned settings are accepted')
 fixed={'width':spec['width'],'height':spec['height'],'duration_seconds':5,'num_inference_steps':10 if target=='kandinsky6-image' else 30 if target=='ltx25-audio' else 40 if target=='wan22-performer' else 10}
 if any(type(values.get(key,value)) is not int or values.get(key,value)!=value for key,value in fixed.items()):raise MediaError('UNSUPPORTED_PRESET','The requested conditioned preset is not this exact profile')
 seed=values.get('seed',42)
 if type(seed) is not int or not 0<=seed<=2147483647:raise MediaError('INVALID_LIMIT','A bounded integer seed is required')
 return {**fixed,'seed':seed}
def validate_inputs(target,refs,*,workspace_id,reference_asset_id=None,master_asset_id=None,master_offset_ms=0,performer_consent=None):
 if target not in PROFILES or not isinstance(refs,dict) or set(refs)-{'reference','master','master_offset_ms','duration_ms'}:raise MediaError('INVALID_INPUT','Exact conditioning references are required')
 if type(master_offset_ms) is not int or not 0<=master_offset_ms<=120000:raise MediaError('INVALID_LIMIT','A bounded integer master offset is required')
 spec=TARGETS[target];reference=refs.get('reference');master=refs.get('master')
 if spec['needs_image']!=(reference is not None) or spec['needs_audio'] and master is None:raise MediaError('UNSUPPORTED_CONDITIONING','This target requires its declared reference image/master audio')
 if reference_asset_id!=(reference or {}).get('asset_id') or master_asset_id!=(master or {}).get('asset_id'):raise MediaError('ASSET_SCOPE','Frozen conditioning handles differ from accepted inputs')
 if master is None and master_offset_ms:raise MediaError('INVALID_LIMIT','A master offset requires a master asset')
 for role,ref in [('reference',reference),('master',master)]:
  if ref is None:continue
  if not isinstance(ref,dict) or set(ref)-{'asset_id','sha256','mime_type','size_bytes','expires_at','workspace_id','project_id'}:raise MediaError('ASSET_SCOPE','Invalid frozen conditioning reference')
  if not isinstance(ref.get('asset_id'),str) or not ID.fullmatch(ref['asset_id']) or not SHA.fullmatch(str(ref.get('sha256',''))) or type(ref.get('size_bytes')) is not int or not 0<ref['size_bytes']<=MAX_ASSET:raise MediaError('ASSET_SCOPE','A bounded immutable conditioning asset is required')
  if ref.get('workspace_id',workspace_id)!=workspace_id:raise MediaError('ASSET_SCOPE','Conditioning source belongs to another workspace')
  if utc(ref.get('expires_at'))<=datetime.now(timezone.utc):raise MediaError('ASSET_EXPIRED','An accepted conditioning source expired')
  if ref.get('mime_type') not in ({'image/png','image/jpeg'} if role=='reference' else {'audio/wav'}):raise MediaError('UNSUPPORTED_CONDITIONING','Unsupported conditioning source format')
 if 'master_offset_ms' in refs and refs['master_offset_ms']!=master_offset_ms or 'duration_ms' in refs and refs['duration_ms']!=5000:raise MediaError('INVALID_LIMIT','Frozen master excerpt changed')
 if target=='wan22-performer':
  consent=performer_consent
  if not isinstance(consent,dict) or set(consent)!={'accepted','purpose','version','subject_id','reference_asset_id','evidence_id','accepted_at'} or consent.get('accepted') is not True or consent.get('purpose')!='performer-animation' or consent.get('version')!='performer-animation-v1' or consent.get('reference_asset_id')!=reference_asset_id or not isinstance(consent.get('subject_id'),str) or not 1<=len(consent['subject_id'])<=128 or not isinstance(consent.get('evidence_id'),str) or not 1<=len(consent['evidence_id'])<=160:raise MediaError('PERFORMER_CONSENT_REQUIRED','Subject-specific performer-animation consent is required')
  if utc(consent['accepted_at'])>datetime.now(timezone.utc):raise MediaError('PERFORMER_CONSENT_REQUIRED','Consent acceptance cannot be in the future')
 elif performer_consent is not None:raise MediaError('UNSUPPORTED_CONDITIONING','Performer consent cannot silently enable a different conditioning target')
 return refs
def decode_asset(encoded,ref,path):
 if not isinstance(encoded,str) or len(encoded)>MAX_ASSET*4//3+8:raise MediaError('ASSET_LIMIT','Private conditioning transfer exceeds its byte bound')
 try:data=base64.b64decode(encoded,validate=True)
 except ValueError:raise MediaError('ASSET_INTEGRITY','Private conditioning payload is not valid base64') from None
 if len(data)!=ref['size_bytes'] or hashlib.sha256(data).hexdigest()!=ref['sha256']:raise MediaError('ASSET_INTEGRITY','Conditioning bytes differ from the accepted source')
 path=Path(path)
 with path.open('xb') as output:output.write(data)
 path.chmod(0o600)
