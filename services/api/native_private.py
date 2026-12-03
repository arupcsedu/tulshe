"""Workspace-private native fixture releases with complete source/action pins."""
from datetime import datetime
import hashlib,re
from fastapi import HTTPException
from .db import now,transaction
from .errors import fail
from ml.native.profiles import NativeError,require,profile,digest

ROUTE='native-private-adapter'
CAPABILITIES={'text-native-private-qwen35':'qwen35-9b-lora','song-native-private-ace15':'ace15-turbo-lora','image-native-private-flux2':'flux2-klein4b-lora'}
ERRORS=(NativeError,HTTPException,OSError,KeyError,TypeError,ValueError)
def selected(value):return isinstance(value,dict)and value.get('route')==ROUTE
def _workspace(value):return value.get('workspace_id')or value.get('workspace_namespace')
def _sql(conn,workspace,owner,action_id,kinds,entity):
 from .native_training import completed_source
 result=completed_source(conn,workspace,action_id,kinds)
 context=conn.execute('SELECT workspace_id,owner_id FROM native_training_actions WHERE action_id=%s',(action_id,)).fetchone()
 require(context and context['workspace_id']==workspace and context['owner_id']==owner,'NATIVE_SOURCE_OWNER')
 require(isinstance(result,dict)and result.get('id')==entity['id'],'NATIVE_SOURCE_RESULT')
 for key in('workspace_namespace','owner_id','profile_id','dataset_id','dataset_digest','adapter_sha256','checkpoint_digest'):
  if key in entity:require(result.get(key)==entity[key],'NATIVE_SOURCE_RESULT')
 return result
def _training_runs(registry,workspace,release):
 root=registry.run(workspace,release['run_id']);proof=release['resume_qualification']
 require(proof and proof.get('passed')is True,'NATIVE_RESUME_UNQUALIFIED');finals={root['id'],proof['run_id'],proof['reference_run_id']};pending=list(finals);runs={}
 while pending:
  ident=pending.pop()
  if ident in runs:continue
  require(len(runs)<4,'NATIVE_TRAINING_CHAIN');item=registry.run(workspace,ident)
  require(all(item[k]==release[k]for k in('workspace_namespace','owner_id','profile_id','dataset_id','dataset_digest')),'NATIVE_TRAINING_SOURCE')
  complete=item['state']=='completed'and type(item['total_steps'])is int and 1<=item['total_steps']<=4
  if ident in finals:require(complete and item['total_steps']==4,'NATIVE_TRAINING_INCOMPLETE')
  elif not complete:
   require(item['state']=='cancelled'and type(item['total_steps'])is int and 0<=item['total_steps']<4,'NATIVE_TRAINING_INCOMPLETE')
   # The registry authenticates and decrypts the immutable optimizer checkpoint.
   from ml.native.protocol import b64
   checkpoint=registry.checkpoint_bundle(workspace,ident)
   require(type(checkpoint)is dict and set(checkpoint)=={'manifest.json','state.safetensors'}and all(b64(value)for value in checkpoint.values()),'NATIVE_TRAINING_CHECKPOINT')
  runs[ident]=item
  if item.get('resume_run_id'):pending.append(item['resume_run_id'])
 require(root['total_steps']==4 and root['adapter_sha256']==release['adapter_sha256']and root['checkpoint_digest']==release['checkpoint_digest'],'NATIVE_TRAINING_SOURCE')
 return root,sorted(runs.values(),key=lambda item:item['id'])
def _binding(registry,workspace,release):
 from ml.native.client import stage
 p=profile(release['profile_id']);dataset=registry.dataset(workspace,release['dataset_id']);root,runs=_training_runs(registry,workspace,release);runtime=stage(p['id'])
 receipt=release.get('deployment_receipt')or{}
 require(receipt.get('actual_inference')is True and receipt.get('adapter_sha256')==release['adapter_sha256']and
  all(receipt.get(k)==runtime[k]for k in('runtime_image_digest','executor_digest')),'NATIVE_DEPLOYMENT_CHANGED')
 pins={'schema_version':'1.0.0','profile_id':p['id'],'workspace_namespace':workspace,'owner_id':release['owner_id'],
  'dataset_id':dataset['id'],'dataset_digest':dataset['dataset_digest'],'release_id':release['id'],'run_id':root['id'],
  'adapter_sha256':release['adapter_sha256'],'checkpoint_digest':release['checkpoint_digest'],'retain_until':min(datetime.fromisoformat(dataset['retain_until']),datetime.fromisoformat(release['retain_until'])).isoformat(),
  'runtime_image_digest':runtime['runtime_image_digest'],'executor_digest':runtime['executor_digest'],
  'dataset_action_id':dataset['action_id'],'training_action_ids':[item['action_id']for item in runs],'evaluation_action_id':release['evaluation_action_id'],'evaluation_digest':digest(release['evaluation']),
  'registration_action_id':release['registration_action_id'],'deployment_action_id':release['deployment_action_id'],
  'deployment_receipt_digest':digest(receipt),'resume_qualification_digest':digest(release['resume_qualification'])}
 return pins,dataset,runs
def assert_current(conn,quote,require_deployed=True):
 from ml.native.registry import configured
 from .native_training import dataset_authority
 ident=quote.get('capability_id',quote.get('id'));workspace=_workspace(quote);require(ident in CAPABILITIES and workspace,'NATIVE_PRIVATE_SCOPE')
 p=profile(CAPABILITIES[ident]);registry=configured();release=registry.release(workspace,quote['release_id'])
 require(not conn.execute("SELECT 1 FROM admin_actions a JOIN native_training_actions n ON n.action_id=a.id WHERE n.workspace_id=%s AND a.kind='native_training.withdraw' AND a.parameters->>'dataset_id'=%s AND a.state IN ('queued','running') AND a.cancel_requested=false LIMIT 1",(workspace,release['dataset_id'])).fetchone(),'NATIVE_WITHDRAWAL_PENDING')
 require(release['profile_id']==p['id']and release['workspace_namespace']==workspace and quote.get('workspace_namespace')==workspace,'NATIVE_PRIVATE_SCOPE')
 if require_deployed:require(release['serve_enabled']is True and release['state']=='ready'and not release['retired'],'NATIVE_PRIVATE_NOT_DEPLOYED')
 pins,dataset,runs=_binding(registry,workspace,release)
 require(quote.get('route')==ROUTE and quote.get('mode')==p['mode']and quote.get('model_id')==p['model_id']and
  quote.get('checkpoint_digest')==pins['checkpoint_digest']and quote.get('runtime_image_digest')==pins['runtime_image_digest']and
  quote.get('adapter_digest')==pins['adapter_sha256']and quote.get('native_private_pins')==pins,'NATIVE_PRIVATE_PINS_CHANGED')
 dataset_authority(conn,registry,workspace,dataset['id']);_sql(conn,workspace,pins['owner_id'],dataset['action_id'],{'native_training.dataset_fixture'},dataset)
 for run in runs:_sql(conn,workspace,pins['owner_id'],run['action_id'],{'native_training.train','native_training.resume'},run)
 root=registry.run(workspace,release['run_id']);evaluated=_sql(conn,workspace,pins['owner_id'],release['evaluation_action_id'],{'native_training.evaluate'},root)
 require(evaluated.get('evaluation')==release['evaluation'],'NATIVE_EVALUATION_ACTION_CHANGED')
 _sql(conn,workspace,pins['owner_id'],release['registration_action_id'],{'native_training.register'},release)
 if require_deployed:
  completed=_sql(conn,workspace,pins['owner_id'],release['deployment_action_id'],{'native_training.deploy'},release)
  require(completed.get('serve_enabled')is True and completed.get('deployment_receipt')==release['deployment_receipt'],'NATIVE_DEPLOYMENT_ACTION_CHANGED')
 require(source_expiry(quote)>now(),'NATIVE_SOURCE_EXPIRED');return release
def source_expiry(quote):
 try:value=datetime.fromisoformat(quote['native_private_pins']['retain_until'].replace('Z','+00:00'))
 except (ValueError,TypeError,KeyError,AttributeError):raise NativeError('NATIVE_SOURCE_EXPIRED')from None
 require(value.tzinfo is not None,'NATIVE_SOURCE_EXPIRED');return value
def withdrawn(conn,quote):
 try:assert_current(conn,quote);return False
 except ERRORS:return True
def controls(profile_id):
 if profile_id=='qwen35-9b-lora':return {'max_output_tokens':{'type':'integer','enum':[12,32],'default':12,'title':'Maximum output tokens'}}
 values={'duration_seconds':10,'num_inference_steps':8,'seed':42}if profile_id=='ace15-turbo-lora'else{'width':256,'height':256,'num_inference_steps':4,'seed':42}
 return {key:{'type':'integer','enum':[value],'default':value,'minimum':value,'maximum':value,'title':key.replace('_',' ')}for key,value in values.items()}
def capabilities(retention_days,workspace):
 from ml.native.registry import configured
 from ml.native.client import enabled
 if not workspace or not enabled():return []
 registry=configured();result=[]
 try:releases=registry.status(workspace)['releases']
 except ERRORS:return []
 for ident,profile_id in CAPABILITIES.items():
  matches=sorted([row for row in releases if row['profile_id']==profile_id and row.get('serve_enabled')and not row.get('retired')],key=lambda row:row['created_at'],reverse=True)
  if not matches:continue
  release=matches[0];p=profile(profile_id)
  try:pins,_,_=_binding(registry,workspace,release)
  except ERRORS:continue
  maximum=96 if p['mode']=='text'else 500
  result.append({'id':ident,'name':p['label']+' · private fixture','label':p['label']+' · private fixture','mode':p['mode'],'route':ROUTE,'model_id':p['model_id'],
   'release_id':release['id'],'checkpoint_revision':p['revision'],'upstream_revision':p['revision'],'checkpoint_digest':release['checkpoint_digest'],
   'runtime_image_digest':pins['runtime_image_digest'],'adapter_digest':pins['adapter_sha256'],'native_private_pins':pins,'workspace_namespace':workspace,
   'resource_pool_id':p['resource_pool_id'],'readiness':'dev_ready','available':True,'auto_eligible':False,'qualified':False,'environment_profile':'gpu-staging',
   'price_credits':p['price_credits'],'price_scope':'Provisional local engineering credits; quality and production pricing unqualified.',
   'retention_days':retention_days,'parameters':controls(profile_id),'limits':{'max_execution_seconds':600,'max_input_tokens':128 if p['mode']=='text'else 8000,'max_input_bytes':maximum,
    'max_output_tokens':32,'max_duration_seconds':10,'max_output_bytes':8388608,'width':256,'height':256},'inputs':['text'],'outputs':['text'if p['mode']=='text'else'audio'if p['mode']=='song'else'image'],
   'supports_reference_images':False,'supports_reference_audio':False,'external':False,'paid_only':False,'languages':['en'],'license':p['license'],
   'data_handling_terms':'Uses the selected workspace fixture-trained adapter for local inference. Current prompts are excluded from training. Source withdrawal revokes dependent output access.',
   'limitation':'Four-step original CC0 fixture mechanics and independent loss evaluation only. Useful text, musical or visual quality and production approval remain unqualified.'})
 return result
def validate_quote(conn,workspace,body,cap):
 require(_workspace(cap)==workspace,'NATIVE_PRIVATE_SCOPE');assert_current(conn,cap)
 inputs=body.get('input');require(type(inputs)is dict and not set(inputs)-{'prompt','asset_ids'}and type(inputs.get('asset_ids',[]))is list and not inputs.get('asset_ids'),'NATIVE_PRIVATE_INPUT')
 prompt=inputs.get('prompt');require(type(prompt)is str and prompt.strip()and'\x00'not in prompt,'NATIVE_PRIVATE_INPUT')
 try:require(len(prompt.encode())<=cap['limits']['max_input_bytes'],'NATIVE_PRIVATE_INPUT_LIMIT')
 except UnicodeError:raise NativeError('NATIVE_PRIVATE_INPUT')from None
 params=body.get('parameters',{});spec=controls(CAPABILITIES[cap.get('id',cap.get('capability_id'))]);require(type(params)is dict and not set(params)-set(spec),'NATIVE_PRIVATE_PARAMETERS')
 for key,value in params.items():require(type(value)is int and value in spec[key]['enum'],'NATIVE_PRIVATE_PARAMETERS')
 return cap
def _provenance(quote):
 pins=quote['native_private_pins'];return {'native_private_pins':pins,'workspace_namespace':pins['workspace_namespace'],'mode':quote['mode'],'route':ROUTE,'capability_id':quote['capability_id'],'model_id':quote['model_id'],'release_id':quote['release_id'],
  'checkpoint_digest':quote['checkpoint_digest'],'adapter_digest':quote['adapter_digest'],'runtime_image_digest':quote['runtime_image_digest'],
  'upstream_revision':quote['upstream_revision'],'environment_profile':'gpu-staging','synthetic':False,'qualified':False,'input_training_included':False,'engine':ROUTE}
def validate_result(conn,quote,result):
 assert_current(conn,quote);p=profile(quote['native_private_pins']['profile_id']);expected=_provenance(quote)
 require(type(result)is dict,'NATIVE_PRIVATE_RESULT')
 if p['mode']=='text':actual=result.get('provenance',{})
 else:
  require(type(result.get('assets'))is list and len(result['assets'])==1,'NATIVE_PRIVATE_RESULT');actual=result['assets'][0]
 require(type(actual)is dict and all(actual.get(k)==value for k,value in expected.items()),'NATIVE_PRIVATE_RESULT_PINS')
 if p['mode']=='text':
  usage=result.get('usage',{});require(type(result.get('text'))is str and result['text'].strip()and len(result['text'].encode())<=32768,'NATIVE_PRIVATE_RESULT')
  require(all(type(usage.get(k))is int and usage[k]>=0 for k in('input_tokens','output_tokens','total_tokens'))and usage['total_tokens']==usage['input_tokens']+usage['output_tokens']and 0<usage['input_tokens']<=128 and 0<usage['output_tokens']<=quote['parameters'].get('max_output_tokens',12),'NATIVE_PRIVATE_USAGE')
 else:
  require(len(result.get('assets',[]))==1 and actual.get('mime_type')==('image/png'if p['mode']=='image'else'audio/wav'),'NATIVE_PRIVATE_RESULT')
  expiry=datetime.fromisoformat(actual['expires_at']);require(expiry.tzinfo is not None and now()<expiry<=source_expiry(quote),'NATIVE_SOURCE_EXPIRED')
 return True
def result_digest(result):
 from copy import deepcopy
 value=deepcopy(result)
 if isinstance(value.get('provenance'),dict):value['provenance'].pop('safety',None)
 return digest(value)
def invalidate(conn,job,result):
 from . import assets,jobs
 from .worker import _owns,LeaseLost,_terminal_options
 if not _owns(conn,job):raise LeaseLost('A stale native private worker cannot refund')
 for manifest in result.get('assets',[]):
  if isinstance(manifest,dict)and manifest.get('asset_id'):
   row=conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND metadata->'manifest'->>'job_id'=%s",(manifest['asset_id'],job['workspace_id'],job['id'])).fetchone()
   if row:assets.tombstone(conn,job['workspace_id'],row['id'])
 conn.execute("UPDATE jobs SET output_text='',result=NULL WHERE id=%s",(job['id'],))
 conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
 jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={'code':'native_private_withdrawn','message':'The private release or its source permission changed. Your hold was released.'},**_terminal_options(job))
def assert_asset_current(conn,row):
 manifest=row.get('metadata',{}).get('manifest')or{}
 if not isinstance(manifest.get('native_private_pins'),dict):return
 # An authorized output copy may belong to another workspace. Serving rights
 # remain bound to its original training namespace; inference cannot borrow it.
 origin={**manifest,'route':ROUTE,'workspace_id':manifest['native_private_pins']['workspace_namespace']}
 try:
  assert_current(conn,origin);require(source_expiry(origin)>now(),'NATIVE_SOURCE_EXPIRED')
 except ERRORS:fail(410,'native_private_withdrawn','This output is unavailable because its original training source or private release changed.')
def revoke_outputs(conn,workspace,dataset_id):
 from . import assets,jobs,crypto
 revoked=[]
 rows=conn.execute("SELECT id FROM assets WHERE workspace_id=%s AND metadata->'manifest'->'native_private_pins'->>'dataset_id'=%s AND status NOT IN ('deleted','expired')",(workspace,dataset_id)).fetchall()
 for row in rows:revoked.extend(item['id']for item in assets.tombstone(conn,workspace,row['id']))
 held=conn.execute("SELECT j.id,q.result_ciphertext FROM jobs j JOIN quarantined_results q ON q.job_id=j.id WHERE j.workspace_id=%s AND j.payload->>'route'=%s AND j.payload->'native_private_pins'->>'dataset_id'=%s AND j.state='validating' FOR UPDATE OF j",(workspace,ROUTE,dataset_id)).fetchall()
 for row in held:
  job=jobs.internal_job(conn,workspace,row['id'],True);result=crypto.open_json(row['result_ciphertext'],context='quarantined-job:'+workspace+':'+row['id']);invalidate(conn,job,result)
 return {'revoked_asset_ids':sorted(set(revoked)),'refunded_held_jobs':[row['id']for row in held]}
def generate(job,cancelled):
 from ml.native.registry import configured
 from ml.native.client import Client
 from ml.native import protocol
 from .worker import _owns,LeaseLost,attempt_folder
 from .native_training import job_cell
 q=job['payload'];workspace=job['workspace_id'];registry=configured()
 def authority():
  with transaction()as conn:
   conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
   if not _owns(conn,job):raise LeaseLost('The native private worker lease changed')
   assert_current(conn,q)
 authority()
 with transaction()as conn:
  conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
  if not _owns(conn,job):raise LeaseLost('The native private dispatch lease changed')
  assert_current(conn,q)
  inserted=conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',(job['id'],workspace,ROUTE,q['input_digest'],job.get('_lease_token'))).fetchone()
  require(inserted,'NATIVE_PRIVATE_ATTEMPT_EXISTS')
 p=profile(q['native_private_pins']['profile_id']);payload={'adapter_bundle':registry.adapter_bundle(workspace,q['release_id']),'prompt':q['input']['prompt'],'parameters':q['parameters']}
 with job_cell(job):
  authority()
  with Client(p['id'])as client:packet=client.operation(workspace,job['id'],'infer',payload,registry,authority=authority,cancelled=cancelled,release_id=q['release_id'])
 authority();value=packet['result'];pins=q['native_private_pins']
 require(value.get('adapter_sha256')==pins['adapter_sha256']and value.get('dataset_digest')==pins['dataset_digest']and value.get('model_id')==p['model_id']and value.get('base_checkpoint_digest')==p['checkpoint_digest']and value.get('revision')==p['revision']and value.get('synthetic')is False and value.get('quality_qualified')is False and value.get('production_eligible')is False,'NATIVE_PRIVATE_RESULT_PINS')
 result={'provenance':_provenance(q)}
 if p['mode']=='text':
  require(not packet['bundle'],'NATIVE_PRIVATE_RESULT');result.update(text=value['text'],usage={**value['usage'],'authoritative':True},finish_reason='stop')
  return result,None,None,None
 name='output.png'if p['mode']=='image'else'output.wav';folder=attempt_folder(job);folder.mkdir(parents=True,exist_ok=True)
 exported=protocol.unpack_bundle(packet['bundle'],folder/'native-output',allowed={name});path=exported/name
 require(path.stat().st_size==value['size_bytes']and hashlib.sha256(path.read_bytes()).hexdigest()==value['sha256']and value.get('decode_sandbox',{}).get('full_decode')is True and type(value.get('adapter_forward_calls'))is int and value['adapter_forward_calls']>0,'NATIVE_PRIVATE_RESULT')
 metadata={**value,**_provenance(q),'mime_type':'image/png'if p['mode']=='image'else'audio/wav'}
 return result,path,metadata['mime_type'],metadata
def purge(job_id,workspace,quote):
 from ml.native.client import Client
 p=profile(CAPABILITIES[quote['capability_id']])
 with Client(p['id'],current=False)as client:return client.purge(workspace,job_id)
