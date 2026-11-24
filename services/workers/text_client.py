"""Real app-facing text bridge with exact remote tokenization and durable attempts."""
import asyncio,hashlib,json,os,sqlite3,time
from datetime import datetime,timezone,timedelta
from contextlib import contextmanager
from pathlib import Path
import httpx
from .text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
from . import text_registry
from . import fixed_json

def _parameters(parameters):
 parameters={} if parameters is None else parameters
 if not isinstance(parameters,dict) or set(parameters)-{'max_output_tokens','temperature','top_p','language','output_preset'}:raise TextAdapterError('UNSUPPORTED_OPTION','Only plain text or the fixed public JSON preset is supported')
 if 'output_preset' in parameters and parameters['output_preset'] not in fixed_json.PRESET_IDS:raise TextAdapterError('UNSUPPORTED_OPTION','Choose a registered public JSON preset')
 if parameters.get('language','en')!='en':raise TextAdapterError('UNSUPPORTED_LANGUAGE','This staging profile only declares English')
 return parameters

def _fixed_profile(configuration,accepted):
 try:return fixed_json.assert_output_profile(configuration,accepted)
 except fixed_json.FixedJSONError as error:raise TextAdapterError(error.code,'The accepted fixed JSON profile is unavailable or changed') from None

def _public_text_configuration(runtime_profile,expected):
 if expected is None:return None
 from . import sglang_text
 if runtime_profile!=sglang_text.RUNTIME_PROFILE:raise TextAdapterError('TEXT_PROFILE_MISMATCH','The public text profile requires its exact runtime')
 return sglang_text.configuration(expected_profile_sha256=expected)

def _public_text_limits(limits):
 from .sglang_text import LIMITS
 value={'input_tokens':LIMITS['max_input_tokens'],'output_tokens':LIMITS['max_output_tokens']} if limits is None else limits
 if (not isinstance(value,dict) or set(value)!={'input_tokens','output_tokens'}
     or any(type(value[key]) is not int or not 0<value[key]<=LIMITS[cap]
            for key,cap in [('input_tokens','max_input_tokens'),('output_tokens','max_output_tokens')])):
  raise TextAdapterError('TOKEN_LIMIT','The request exceeds the accepted public text envelope')
 return dict(value)

def _fixed_tokenize(configuration,secret,body,profile,workspace_id):
 try:_,_,request_hash=fixed_json.validate_tokenizer_request(body,configuration,profile)
 except fixed_json.FixedJSONError as error:raise TextAdapterError(error.code,'Fixed JSON request tokenization profile differs') from None
 origin=text_registry.private_origin(configuration.get('tokenizer_base_url',configuration['base_url']))
 with httpx.Client(base_url=origin,timeout=10,trust_env=False,follow_redirects=False) as client:
  response=client.post('/tokenize/fixed-json',headers={'Authorization':'Bearer '+secret},json={'request':body,'output_profile':profile})
 if response.status_code!=200:raise TextAdapterError('TOKENIZER_FAILED','Private full-request tokenizer rejected the fixed JSON profile')
 try:
  data=response.json();ids=data['tokens']
  if (not isinstance(ids,list) or type(data.get('count')) is not int or data['count']!=len(ids)
      or any(type(token) is not int or token<0 for token in ids)
      or data.get('request_sha256')!=request_hash or fixed_json.digest(data.get('output_profile'))!=fixed_json.digest(profile)
      or data.get('max_model_len')!=configuration.get('context_window',10000)):
   raise ValueError()
 except (ValueError,KeyError,TypeError,fixed_json.FixedJSONError):raise TextAdapterError('TOKENIZER_FAILED','Full-request tokenizer response does not match the exact request') from None
 return ids

def _fixed_envelope(prompt,parameters,runtime,workspace_id,request_id,limits=None):
 params={key:value for key,value in parameters.items() if key in {'max_output_tokens','temperature','top_p'}}
 preset_id=parameters.get('output_preset',fixed_json.PRESET_ID)
 params.update(fixed_json.parser_parameters(preset_id=preset_id))
 return {'schema_version':'1.0.0','request_id':request_id,'attempt_id':request_id+':attempt1','job_id':request_id,
  'workspace_id':workspace_id,'model_id':runtime.model_id,'release_id':runtime.release_id,'checkpoint_digest':runtime.checkpoint_digest,
  'input':{'prompt':prompt,'messages':fixed_json.messages(prompt,preset_id=preset_id)},'parameters':params,
  'limits':limits or {'input_tokens':runtime.max_input_tokens,'output_tokens':runtime.max_output_tokens},
  'deadline':(datetime.now(timezone.utc)+timedelta(seconds=180)).isoformat(),'lease_id':request_id+':lease',
  'tenant_cache_namespace':workspace_id}

def preflight_fixed_json(prompt,parameters,*,workspace_id,output_profile,runtime_profile='interactive',limits=None,text_profile_sha256=None):
 """Enforce the accepted envelope with exact tokenization, without inference."""
 parameters=_parameters(parameters)
 if parameters.get('output_preset') not in fixed_json.PRESET_IDS or runtime_profile not in {'interactive','research'}:raise TextAdapterError('UNSUPPORTED_PROFILE','Choose a registered native JSON profile')
 cfg=_public_text_configuration(runtime_profile,text_profile_sha256)
 if text_profile_sha256 is not None:limits=_public_text_limits(limits)
 if cfg is None:cfg=text_registry.configuration(runtime_profile)
 secret=text_registry.token(runtime_profile)
 if not cfg or len(secret)<32:raise TextAdapterError('TEXT_RUNTIME_UNAVAILABLE','The pinned text worker is not configured')
 cfg={**cfg,'base_url':text_registry.private_origin(cfg.get('base_url'))}
 profile=_fixed_profile(cfg,output_profile)
 if profile['preset_id']!=parameters['output_preset']:raise TextAdapterError('OUTPUT_PROFILE_MISMATCH','The selected JSON preset differs from its accepted profile')
 runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
 counted={}
 def tokenize_request(body):
  counted.update(request_sha256=fixed_json.digest(body))
  return _fixed_tokenize(cfg,secret,body,profile,workspace_id)
 adapter=TextAdapter(runtime,lambda _messages:[],service_token=secret,tokenize_request=tokenize_request)
 try:
  _body,_deadline,input_count,output_count,_parser=adapter._normalize(_fixed_envelope(prompt,parameters,runtime,workspace_id,'fixed-json-preflight',limits=limits))
  _public_text_configuration(runtime_profile,text_profile_sha256)
  _fixed_profile(text_registry.configuration(runtime_profile),profile)
  return {'input_tokens':input_count,'output_tokens':output_count,'context_window':runtime.context_window,
          'request_sha256':counted['request_sha256'],'output_profile':profile}
 finally:asyncio.run(adapter.close())

@contextmanager
def _journal():
 path=Path(os.getenv('TULSHE_TEXT_ATTEMPT_DB',str(text_registry.ROOT/'.data/text-attempts.sqlite')));path.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(path,timeout=30);path.chmod(0o600);db.execute('CREATE TABLE IF NOT EXISTS attempts(request_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, body_hash TEXT NOT NULL,state TEXT NOT NULL,usage_json TEXT,error_code TEXT,updated_at REAL NOT NULL)');db.commit()
 try:
  with db:yield db
 finally:db.close()

def generate_text(prompt,parameters=None,*,job_id,workspace_id,request_id=None,on_token=lambda text:True,cancelled=lambda:False,model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,tokenizer_digest=None,template_digest=None,upstream_revision=None,limits=None,runtime_profile="interactive",cache_profile_id=None,cache_profile_digest=None,deployment_cell_id=None,output_profile=None,text_profile_sha256=None):
 parameters=_parameters(parameters);json_mode='output_preset' in parameters
 if not json_mode and output_profile is not None:raise TextAdapterError('OUTPUT_PROFILE_MISMATCH','A fixed JSON profile requires the selected public preset')
 if runtime_profile not in {'interactive','research','dedicated'}:raise TextAdapterError('UNSUPPORTED_PROFILE','Choose a pinned runtime profile')
 public_cfg=_public_text_configuration(runtime_profile,text_profile_sha256)
 if text_profile_sha256 is not None:limits=_public_text_limits(limits)
 if public_cfg is not None:cfg=public_cfg;secret=text_registry.token(runtime_profile)
 elif runtime_profile=='dedicated':
  if not all([cache_profile_id,cache_profile_digest,deployment_cell_id]):raise TextAdapterError('CACHE_PROFILE_REQUIRED','The accepted quote must pin its dedicated cache profile')
  cfg=text_registry.dedicated_configuration(workspace_id,cache_profile_id,cache_profile_digest=cache_profile_digest,deployment_cell_id=deployment_cell_id);secret=text_registry.dedicated_token(workspace_id,cache_profile_id)
 else:cfg=text_registry.configuration(runtime_profile);secret=text_registry.token(runtime_profile)
 if cfg:cfg={**cfg,'base_url':text_registry.private_origin(cfg.get('base_url'),dedicated=cfg.get('cache_mode')=='dedicated_workspace')}
 if cfg and cfg.get('tokenizer_base_url'):cfg['tokenizer_base_url']=text_registry.private_origin(cfg['tokenizer_base_url'],dedicated=cfg.get('cache_mode')=='dedicated_workspace')
 if not cfg or len(secret)<32:raise TextAdapterError('TEXT_RUNTIME_UNAVAILABLE','The pinned text worker is not configured')
 for key,expected in [('model_id',model_id),('release_id',release_id),('checkpoint_digest',checkpoint_digest),('image_digest',runtime_image_digest),('tokenizer_digest',tokenizer_digest),('template_digest',template_digest),('upstream_revision',upstream_revision)]:
  if expected is not None and cfg.get(key)!=expected:raise TextAdapterError('RELEASE_MISMATCH','The accepted text runtime pin no longer matches this worker')
 request_id=request_id or job_id;params={key:value for key,value in parameters.items() if key in {'max_output_tokens','temperature','top_p'}}
 profile=_fixed_profile(cfg,output_profile) if json_mode else None
 if json_mode:
  if profile['preset_id']!=parameters['output_preset']:raise TextAdapterError('OUTPUT_PROFILE_MISMATCH','The selected JSON preset differs from its accepted profile')
  params.update(fixed_json.parser_parameters(preset_id=profile['preset_id']))
 immutable={'prompt':prompt,'parameters':params,'model':cfg['model_id'],'release':cfg['release_id'],'workspace':workspace_id}
 if json_mode:immutable.update(output_preset=profile['preset_id'],output_profile=profile,limits=limits)
 if text_profile_sha256 is not None:immutable.update(text_profile_sha256=text_profile_sha256,limits=limits)
 if runtime_profile=='dedicated':immutable.update(cache_profile_id=cache_profile_id,cache_profile_digest=cache_profile_digest,deployment_cell_id=deployment_cell_id)
 body_hash=hashlib.sha256(json.dumps(immutable,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 with _journal() as db:
  db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT body_hash,state FROM attempts WHERE request_id=?',(request_id,)).fetchone()
  if old:
   if old[0]!=body_hash:raise TextAdapterError('IDEMPOTENCY_CONFLICT','Text attempt identity belongs to changed immutable input')
   raise TextAdapterError('ATTEMPT_REPLAY','Recover the existing job snapshot; a recorded inference attempt is never resubmitted')
  db.execute('INSERT INTO attempts(request_id,workspace_id,body_hash,state,updated_at) VALUES(?,?,?,\'dispatching\',?)',(request_id,workspace_id,body_hash,time.time()))
 def record(state,usage=None,error=None):
  with _journal() as db:db.execute('UPDATE attempts SET state=?,usage_json=COALESCE(?,usage_json),error_code=?,updated_at=? WHERE request_id=?',(state,json.dumps(usage) if usage else None,error,time.time(),request_id))
 def tokenize(messages):
  with httpx.Client(base_url=cfg.get('tokenizer_base_url',cfg['base_url']),timeout=10,trust_env=False,follow_redirects=False) as client:
   headers={'Authorization':'Bearer '+secret}
   if runtime_profile=='dedicated':headers.update({'X-Workspace-ID':workspace_id,'X-Release-ID':cfg['release_id']})
   response=client.post('/tokenize',headers=headers,json={'model':cfg['model_id'],'messages':messages,'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':cfg.get('chat_template_kwargs',{})})
  if response.status_code!=200:raise TextAdapterError('TOKENIZER_FAILED','Private exact tokenizer request failed')
  data=response.json();ids=data.get('tokens')
  if not isinstance(ids,list) or data.get('count')!=len(ids):raise TextAdapterError('TOKENIZER_FAILED','Runtime did not return exact token IDs')
  return ids
 def current_profile_valid():
  _public_text_configuration(runtime_profile,text_profile_sha256)
  if json_mode:_fixed_profile(text_registry.configuration(runtime_profile),profile)
  return True
 async def execute():
  if cancelled():record('cancelled');raise InterruptedError('Native text generation was cancelled before dispatch')
  config_keys=set(RuntimeConfig.__dataclass_fields__);runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in config_keys})
  adapter=TextAdapter(runtime,tokenize,service_token=secret,**({'tokenize_request':lambda body:_fixed_tokenize(cfg,secret,body,profile,workspace_id)} if json_mode else {}));cancel_event=asyncio.Event();text=[];usage=None;terminal=None;structured=None
  async def monitor():
   while not cancel_event.is_set():
    if cancelled():cancel_event.set();return
    await asyncio.sleep(0.1)
  watcher=asyncio.create_task(monitor())
  envelope={'schema_version':'1.0.0','request_id':request_id,'attempt_id':request_id+':attempt1','job_id':job_id,'workspace_id':workspace_id,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'checkpoint_digest':cfg['checkpoint_digest'],'input':{'prompt':prompt},'parameters':params,'limits':limits or {'input_tokens':runtime.max_input_tokens,'output_tokens':runtime.max_output_tokens},'deadline':(datetime.now(timezone.utc)+timedelta(seconds=180)).isoformat(),'lease_id':request_id+':lease','tenant_cache_namespace':workspace_id}
  if runtime_profile=='dedicated':envelope['deployment_cell_id']=deployment_cell_id
  if json_mode:envelope['input']['messages']=fixed_json.messages(prompt,preset_id=profile['preset_id'])
  try:
   async for event in adapter.stream(envelope,cancel_event=cancel_event,lease_valid=current_profile_valid):
    if event['type']=='token':
     if json_mode:raise TextAdapterError('STRUCTURED_INVALID','Fixed JSON output cannot publish text fragments')
     piece=event['data']['text'];text.append(piece)
     if on_token(piece) is False:cancel_event.set()
    elif event['type']=='usage':usage=event['data']
    elif event['type']=='structured_output':
     if not json_mode or structured is not None or event['data'].get('schema_sha256')!=profile['schema_sha256'] or event['data'].get('parser_profile')!=profile['parser_profile_id']:raise TextAdapterError('STRUCTURED_INVALID','Structured output identity does not match the accepted preset')
     structured={'value':fixed_json.validate_value(event['data']['value'],preset_id=profile['preset_id']),'output_profile':profile}
    elif event['type']=='tool_call':raise TextAdapterError('UNSUPPORTED_OPTION','The public fixed JSON bridge never exposes tool calls')
    elif event['type']=='terminal':terminal=event['data']
  finally:
   watcher.cancel();await asyncio.gather(watcher,return_exceptions=True);await adapter.close()
  state=terminal.get('state') if terminal else 'cancelled' if cancel_event.is_set() else 'failed'
  if state=='completed':current_profile_valid()
  if json_mode and state=='completed':
   current_profile_valid()
   if cancelled():record('cancelled',usage);raise InterruptedError('Fixed JSON generation cancelled before publication')
   if structured is None:raise TextAdapterError('STRUCTURED_INVALID','The fixed JSON result did not complete')
   text=[fixed_json.canonical_text(fixed_json.validate_result(structured,profile),preset_id=profile['preset_id'])]
  if state=='completed' and not ''.join(text).strip():
   record('failed',usage,'EMPTY_TEXT_RESULT')
   raise TextAdapterError('EMPTY_TEXT_RESULT','The language model returned no usable text')
  record(state,usage)
  if state=='cancelled':raise InterruptedError('Native text generation cancelled')
  if state!='completed' or usage is None:raise TextAdapterError('INCOMPLETE_STREAM','Native text did not finish with authoritative usage')
  return {'text':''.join(text),**({'structured_output':structured} if json_mode else {}),'usage':usage,'finish_reason':terminal['finish_reason'],'time_to_first_token_seconds':terminal['time_to_first_token_seconds'],'completion_seconds':terminal['completion_seconds'],'provenance':{'environment_profile':'gpu-dedicated-cache' if runtime_profile=='dedicated' else 'gpu-staging','synthetic':False,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'engine':cfg['engine'],'upstream_revision':cfg['upstream_revision'],'checkpoint_digest':cfg['checkpoint_digest'],'runtime_image_digest':cfg['image_digest'],'tokenizer_digest':cfg['tokenizer_digest'],'template_digest':cfg['template_digest'],'cache_mode':cfg.get('cache_mode','disabled'),'cache_profile_id':cache_profile_id,'deployment_cell_id':deployment_cell_id,'qualified':False,**({'text_profile_sha256':text_profile_sha256} if text_profile_sha256 is not None else {})}}
 try:return asyncio.run(execute())
 except InterruptedError:record('cancelled');raise
 except BaseException as error:record('failed',error=error.code if isinstance(error,TextAdapterError) else type(error).__name__);raise
