"""One-submit conditioned client with immutable scoped sources and strict decode."""
from __future__ import annotations
import base64,hashlib,json,os,re,time
from pathlib import Path
import httpx
from .conditioned import LocalAsset,validate_conditioned_video,TARGETS
from .conditioned_registry import configuration,resource_pool,execution_seconds
from .conditioned_protocol import PROFILES,MAX_OUTPUT,ID,settings,validate_inputs,digest
from .validation import MediaError

def progress_value(value,ident):
 if not isinstance(value,dict) or value.get('job_id')!=ident:return None
 phase=value.get('phase');done=value.get('forward_returns');total=value.get('total_forwards')
 if not isinstance(phase,str) or phase not in {'preparing','text_encoding','denoising','encoding','completed','failed','cancelled'} or type(done)is not int or type(total)is not int or total!=80 or not 0<=done<=total:return None
 return {'phase':phase,'completed_units':done,'total_units':total}

def generate_conditioned(prompt,parameters,output_path,*,target,job_id,workspace_id,request_id=None,reference=None,master=None,conditioning_refs,performer_consent=None,master_offset_ms=0,model_id,release_id,checkpoint_digest,runtime_image_digest,conditioning_adapter_digest,resource_pool_id=None,max_execution_seconds=None,on_progress=None,cancelled=lambda:False,_transport=None):
 parameters=settings(target,prompt,parameters);ident=request_id or job_id
 if any(not isinstance(value,str) or not ID.fullmatch(value) for value in [ident,job_id,workspace_id]):raise MediaError('INVALID_INPUT','Exact trusted conditioned identities are required')
 validate_inputs(target,conditioning_refs,workspace_id=workspace_id,reference_asset_id=reference.asset_id if isinstance(reference,LocalAsset) else None,master_asset_id=master.asset_id if isinstance(master,LocalAsset) else None,master_offset_ms=master_offset_ms,performer_consent=performer_consent)
 config,secret=configuration(target)
 budget=execution_seconds(target)
 if max_execution_seconds is not None and (type(max_execution_seconds)is not int or max_execution_seconds!=budget):raise MediaError('RELEASE_MISMATCH','Accepted conditioned execution budget changed before dispatch')
 declared=config.get('max_execution_seconds',600 if target=='kandinsky6-image' else None)
 if type(declared)is not int or declared!=budget:raise MediaError('RELEASE_MISMATCH','Private conditioned execution budget differs from the trusted profile')
 if resource_pool_id is not None and resource_pool_id!=config['resource_pool_id']:raise MediaError('RELEASE_MISMATCH','Accepted conditioned device pool changed before dispatch')
 pins={'model_id':model_id,'release_id':release_id,'checkpoint_digest':checkpoint_digest,'runtime_image_digest':runtime_image_digest,'adapter_digest':conditioning_adapter_digest}
 if any(config.get(key)!=value for key,value in pins.items()):raise MediaError('RELEASE_MISMATCH','Accepted conditioning pins changed before private dispatch')
 assets={}
 for role,asset in [('reference',reference),('master',master)]:
  if asset is None:continue
  ref=conditioning_refs[role]
  if not isinstance(asset,LocalAsset) or asset.workspace_id!=workspace_id or asset.asset_id!=ref['asset_id'] or asset.mime_type!=ref['mime_type'] or asset.sha256!=ref['sha256'] or asset.path.is_symlink() or not asset.path.is_file() or asset.path.stat().st_size!=ref['size_bytes']:raise MediaError('ASSET_SCOPE','Local source differs from the immutable accepted reference')
  data=asset.path.read_bytes()
  if hashlib.sha256(data).hexdigest()!=ref['sha256']:raise MediaError('ASSET_INTEGRITY','Source bytes changed after quote admission')
  assets[role]=base64.b64encode(data).decode()
 if cancelled():raise InterruptedError('Conditioned request cancelled before dispatch')
 body={'schema_version':'1.0.0','request_id':ident,'workspace_id':workspace_id,'job_id':job_id,'target':target,'capability_id':PROFILES[target]['id'],**pins,'prompt':prompt,'parameters':parameters,'conditioning_refs':conditioning_refs,'assets':assets,'master_offset_ms':master_offset_ms,'performer_consent':performer_consent}
 def request(client,method,path,body=None):
  with client.stream(method,path,json=body) as response:
   captured=bytearray()
   for chunk in response.iter_bytes():
    captured.extend(chunk)
    if len(captured)>MAX_OUTPUT*4//3+65536:raise MediaError('RESPONSE_LIMIT','Conditioned response exceeds its private transfer bound')
   try:value=json.loads(captured)
   except ValueError:raise MediaError('MALFORMED_RESPONSE','Private conditioned response is not JSON') from None
   if not isinstance(value,dict):raise MediaError('MALFORMED_RESPONSE','Private conditioned response is not an object')
   return response.status_code,value
 state=None
 with httpx.Client(base_url=config['base_url'],headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id},timeout=httpx.Timeout(3,connect=1),follow_redirects=False,trust_env=False,transport=_transport) as client:
  code,health=request(client,'GET','/healthz')
  if code!=200 or health.get('ready') is not True or health.get('target')!=target or any(health.get(key)!=value for key,value in pins.items()):raise MediaError('RELEASE_MISMATCH','Private conditioned worker is not ready with accepted pins')
  if target=='ltx25-audio':
   from .conditioned_ltx_profile import health_matches
   if not health_matches(health,pins):raise MediaError('RELEASE_MISMATCH','Private LTX worker geometry, native source or physical placement changed before dispatch')
  try:health_pool=resource_pool(health,target)
  except ValueError:raise MediaError('RELEASE_MISMATCH','Private conditioned worker has no exact device pool') from None
  if health_pool!=config['resource_pool_id']:raise MediaError('RELEASE_MISMATCH','Private conditioned device pool differs from trusted configuration')
  health_budget=health.get('max_execution_seconds',600 if target=='kandinsky6-image' else None)
  if type(health_budget)is not int or health_budget!=budget:raise MediaError('RELEASE_MISMATCH','Private conditioned execution budget differs from accepted settings')
  try:
   code,state=request(client,'POST','/v1/conditioned/generate',body)
   if code not in {200,202}:raise MediaError('DISPATCH_REJECTED','Private conditioned request was rejected')
  except httpx.TransportError:pass # Status recovery only: never issue another submit.
  deadline=time.monotonic()+budget+60;previous_progress=None
  while True:
   if cancelled():
    try:request(client,'POST','/v1/conditioned/'+ident+'/cancel')
    except httpx.HTTPError:pass
    raise InterruptedError('Conditioned cancellation requested')
   if isinstance(state,dict) and state.get('state') in {'completed','failed','cancelled'}:break
   if time.monotonic()>=deadline:raise MediaError('ATTEMPT_UNKNOWN','Conditioned attempt requires reconciliation; never redispatch')
   time.sleep(1 if target=='wan22-performer' else .1)
   try:
    code,state=request(client,'GET','/v1/conditioned/'+ident)
    if code==404:raise MediaError('ATTEMPT_UNKNOWN','No durable conditioned receipt after ambiguous submit; never retry')
    if code!=200:raise MediaError('STATUS_FAILED','Conditioned receipt is unavailable')
   except httpx.TransportError:continue
   if target=='wan22-performer' and on_progress is not None and state.get('state') in {'queued','processing'}:
    try:
     code,observed=request(client,'GET','/healthz')
     value=progress_value(observed.get('native_progress'),job_id) if code==200 else None
     if value is not None and value!=previous_progress:on_progress(value);previous_progress=value
    except httpx.HTTPError:pass # Telemetry never authorizes another submission.
  if state['state']=='cancelled':raise InterruptedError('Conditioned attempt cancelled')
  if state['state']!='completed':
   error=state.get('error');reason=error.get('code') if isinstance(error,dict) else None
   if not isinstance(reason,str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}',reason):reason='GENERATION_FAILED'
   raise MediaError(reason,'Native conditioned output was not completed and validated')
  metadata=state.get('metadata');encoded=state.get('video_base64')
  if not isinstance(metadata,dict) or any(metadata.get('conditioning_adapter_digest' if key=='adapter_digest' else key)!=value for key,value in pins.items()) or metadata.get('conditioning_target')!=target:raise MediaError('MANIFEST_MISMATCH','Conditioned output provenance differs from accepted components')
  if metadata.get('performer_consent_digest')!=(digest(performer_consent) if performer_consent is not None else None):raise MediaError('MANIFEST_MISMATCH','Conditioned output consent differs from the accepted purpose-specific record')
  if metadata.get('reference_asset_id')!=(conditioning_refs.get('reference') or {}).get('asset_id') or metadata.get('reference_source_sha256')!=(conditioning_refs.get('reference') or {}).get('sha256') or metadata.get('master_asset_id')!=(conditioning_refs.get('master') or {}).get('asset_id') or master is not None and (metadata.get('master_source_sha256')!=master.sha256 or metadata.get('master_offset_ms')!=master_offset_ms or metadata.get('master_audio_preserved') is not False):raise MediaError('MANIFEST_MISMATCH','Conditioned lineage differs from the accepted original sources')
  if not isinstance(encoded,str) or len(encoded)>MAX_OUTPUT*4//3+8:raise MediaError('RESPONSE_LIMIT','Conditioned output exceeds its encoded cap')
  try:data=base64.b64decode(encoded,validate=True)
  except ValueError:raise MediaError('MALFORMED_RESPONSE','Conditioned output encoding is invalid') from None
  if len(data)>MAX_OUTPUT or metadata.get('size_bytes')!=len(data) or metadata.get('sha256')!=hashlib.sha256(data).hexdigest() or metadata.get('mime_type')!='video/mp4':raise MediaError('MANIFEST_MISMATCH','Conditioned output MIME/size/hash differs')
  path=Path(output_path);path.parent.mkdir(parents=True,exist_ok=True);quarantine=path.with_suffix(path.suffix+'.quarantine')
  try:
   with quarantine.open('xb') as file:file.write(data)
   checked=validate_conditioned_video(quarantine,TARGETS[target])
   if any(metadata.get(key)!=checked[key] for key in ['width','height','duration_ms','frame_count','sha256','size_bytes','mime_type']):raise MediaError('MANIFEST_MISMATCH','Full isolated decode differs from conditioned output metadata')
   validate_inputs(target,conditioning_refs,workspace_id=workspace_id,reference_asset_id=reference.asset_id if reference is not None else None,master_asset_id=master.asset_id if master is not None else None,master_offset_ms=master_offset_ms,performer_consent=performer_consent)
   if cancelled():raise InterruptedError('Conditioned output cancelled before canonical publication')
   metadata['decode_sandbox']=checked['decode_sandbox'];os.replace(quarantine,path)
  finally:quarantine.unlink(missing_ok=True)
  # Fixed accepted profile provenance is supplied by the trusted app bridge;
  # older native receipts used checkpoint_revision and omitted the license.
  metadata['license']=TARGETS[target]['license']
  metadata['upstream_revision']=TARGETS[target]['revision']
  return metadata

def purge_conditioned(request_id,workspace_id,*,target,_transport=None):
 if any(not isinstance(value,str) or not ID.fullmatch(value) for value in [request_id,workspace_id]):raise MediaError('INVALID_INPUT','Scoped private purge identities required')
 config,secret=configuration(target)
 with httpx.Client(timeout=3,follow_redirects=False,trust_env=False,transport=_transport) as client:response=client.delete(config['base_url']+'/v1/conditioned/'+request_id,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id})
 if response.status_code!=200:raise MediaError('PURGE_FAILED','Private conditioned deletion must be retried without inference')
 value=response.json()
 # A purge intent can cancel an active native attempt before its context has
 # released staged input files. Keep the durable outbox pending until the
 # private worker confirms the attempt has actually left that boundary.
 return value.get('deleted') is True and value.get('pending') is False
