"""Real app-facing text bridge with exact remote tokenization and durable attempts."""
import asyncio,hashlib,json,os,sqlite3,time
from datetime import datetime,timezone,timedelta
from contextlib import contextmanager
from pathlib import Path
import httpx
from .text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
from . import text_registry
from . import fixed_json
from . import fixed_tools

def _parameters(parameters):
 parameters={} if parameters is None else parameters
 if not isinstance(parameters,dict) or set(parameters)-{'max_output_tokens','temperature','top_p','language','output_preset'}:raise TextAdapterError('UNSUPPORTED_OPTION','Only plain text or the fixed public JSON preset is supported')
 if 'output_preset' in parameters and parameters['output_preset'] not in fixed_json.preset_ids():raise TextAdapterError('UNSUPPORTED_OPTION','Choose a registered public JSON preset')
 if parameters.get('language','en')!='en':raise TextAdapterError('UNSUPPORTED_LANGUAGE','This staging profile only declares English')
 return parameters

def _fixed_profile(configuration,accepted):
 try:return fixed_json.assert_output_profile(configuration,accepted)
 except fixed_json.FixedJSONError as error:raise TextAdapterError(error.code,'The accepted fixed JSON profile is unavailable or changed') from None

def _public_text_configuration(runtime_profile,expected):
 if expected is None:return None
 from . import sglang_text
 if runtime_profile==sglang_text.RUNTIME_PROFILE:profile=sglang_text
 elif runtime_profile=='research64k_bf16':
  from . import sglang64k_text as profile
 else:raise TextAdapterError('TEXT_PROFILE_MISMATCH','The public text profile requires its exact runtime')
 return profile.configuration(expected_profile_sha256=expected)

def _public_text_limits(limits,runtime_profile="research"):
 if runtime_profile=="research64k_bf16":from .sglang64k_text import LIMITS
 else:from .sglang_text import LIMITS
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
 if parameters.get('output_preset') not in fixed_json.preset_ids() or runtime_profile not in {'interactive','research'}:raise TextAdapterError('UNSUPPORTED_PROFILE','Choose a registered native JSON profile')
 cfg=_public_text_configuration(runtime_profile,text_profile_sha256)
 if text_profile_sha256 is not None:limits=_public_text_limits(limits,runtime_profile)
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
 if runtime_profile not in {'interactive','research','dedicated','research64k_bf16'}:raise TextAdapterError('UNSUPPORTED_PROFILE','Choose a pinned runtime profile')
 execution_origin=datetime.now(timezone.utc)
 public_cfg=_public_text_configuration(runtime_profile,text_profile_sha256)
 if text_profile_sha256 is not None:limits=_public_text_limits(limits,runtime_profile)
 if runtime_profile=='research64k_bf16' and public_cfg is None:raise TextAdapterError('TEXT_PROFILE_MISMATCH','The BF16 64K profile requires its accepted authority digest')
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
  if runtime_profile=='research64k_bf16' and (type(data.get('count'))is not int or data.get('max_model_len')!=65536):raise TextAdapterError('TOKENIZER_FAILED','The 64K tokenizer context differs from its accepted authority')
  return ids
 def current_profile_valid():
  _public_text_configuration(runtime_profile,text_profile_sha256)
  if json_mode:_fixed_profile(text_registry.configuration(runtime_profile),profile)
  return True
 async def execute():
  if cancelled():record('cancelled');raise InterruptedError('Native text generation was cancelled before dispatch')
  config_keys=set(RuntimeConfig.__dataclass_fields__);runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in config_keys})
  adapter=TextAdapter(runtime,tokenize,service_token=secret,**({'stream_read_timeout_seconds':120}if runtime_profile=='research64k_bf16'else{}),**({'tokenize_request':lambda body:_fixed_tokenize(cfg,secret,body,profile,workspace_id)} if json_mode else {}));cancel_event=asyncio.Event();text=[];usage=None;terminal=None;structured=None
  async def monitor():
   while not cancel_event.is_set():
    if cancelled():cancel_event.set();return
    await asyncio.sleep(0.1)
  watcher=asyncio.create_task(monitor())
  envelope={'schema_version':'1.0.0','request_id':request_id,'attempt_id':request_id+':attempt1','job_id':job_id,'workspace_id':workspace_id,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'checkpoint_digest':cfg['checkpoint_digest'],'input':{'prompt':prompt},'parameters':params,'limits':limits or {'input_tokens':runtime.max_input_tokens,'output_tokens':runtime.max_output_tokens},'deadline':((execution_origin+timedelta(seconds=600))if runtime_profile=='research64k_bf16'else(datetime.now(timezone.utc)+timedelta(seconds=180))).isoformat(),'lease_id':request_id+':lease','tenant_cache_namespace':workspace_id}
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
  return {'text':''.join(text),**({'structured_output':structured} if json_mode else {}),'usage':usage,'finish_reason':terminal['finish_reason'],'time_to_first_token_seconds':terminal['time_to_first_token_seconds'],'completion_seconds':terminal['completion_seconds'],'provenance':{'environment_profile':'gpu-dedicated-cache' if runtime_profile=='dedicated' else 'gpu-staging-64k-bf16' if runtime_profile=='research64k_bf16' else 'gpu-staging','synthetic':False,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'engine':cfg['engine'],'upstream_revision':cfg['upstream_revision'],'checkpoint_digest':cfg['checkpoint_digest'],'runtime_image_digest':cfg['image_digest'],'tokenizer_digest':cfg['tokenizer_digest'],'template_digest':cfg['template_digest'],'cache_mode':cfg.get('cache_mode','disabled'),'cache_profile_id':cache_profile_id,'deployment_cell_id':deployment_cell_id,'qualified':False,**({'text_profile_sha256':text_profile_sha256} if text_profile_sha256 is not None else {})}}
 try:return asyncio.run(execute())
 except InterruptedError:record('cancelled');raise
 except BaseException as error:record('failed',error=error.code if isinstance(error,TextAdapterError) else type(error).__name__);raise


def _calculator_configuration(runtime_profile,profile,text_profile_sha256=None,tool_profile_sha256=None):
 if os.getenv('TULSHE_CALCULATOR_ENABLED')!='1' or runtime_profile not in {'interactive','research'}:
  raise fixed_tools.FixedToolError('TOOL_PROFILE_UNAVAILABLE')
 if os.getenv('TULSHE_SGLANG_TEXT_ENABLED' if runtime_profile=='research' else 'TULSHE_TEXT_ENABLED')!='1':
  raise fixed_tools.FixedToolError('TOOL_PROFILE_UNAVAILABLE')
 if tool_profile_sha256 is not None and tool_profile_sha256!=fixed_tools.digest(profile):raise fixed_tools.FixedToolError('TOOL_PROFILE_MISMATCH')
 cfg=_public_text_configuration(runtime_profile,text_profile_sha256)
 if cfg is None:cfg=text_registry.configuration(runtime_profile)
 fixed_tools.assert_tool_profile(cfg,profile)
 secret=text_registry.token(runtime_profile)
 if len(secret)<32:raise TextAdapterError('TEXT_RUNTIME_UNAVAILABLE','The private calculator runtime is unavailable')
 cfg={**cfg,'base_url':text_registry.private_origin(cfg.get('base_url'))}
 if cfg.get('tokenizer_base_url'):cfg['tokenizer_base_url']=text_registry.private_origin(cfg['tokenizer_base_url'])
 return cfg,secret

def _calculator_tokenize(cfg,secret,body,profile,stage):
 _,_,request_hash=fixed_tools.validate_tokenizer_request(body,cfg,profile,stage)
 origin=cfg.get('tokenizer_base_url',cfg['base_url'])
 try:
  with httpx.Client(base_url=origin,timeout=10,trust_env=False,follow_redirects=False) as client:
   with client.stream('POST','/tokenize/fixed-tool',headers={'Authorization':'Bearer '+secret},json={'request':body,'tool_profile':profile,'stage':stage}) as response:
    if response.status_code!=200:raise ValueError()
    raw=bytearray()
    for chunk in response.iter_bytes():
     raw.extend(chunk)
     if len(raw)>1048576:raise ValueError()
  data=json.loads(raw);ids=data['tokens']
  if (not isinstance(ids,list) or len(ids)>131072 or type(data.get('count')) is not int or data['count']!=len(ids)
      or any(type(token) is not int or token<0 for token in ids) or data.get('request_sha256')!=request_hash
      or fixed_tools.digest(data.get('tool_profile'))!=fixed_tools.digest(profile) or data.get('stage')!=stage
      or type(data.get('max_model_len')) is not int or data['max_model_len']!=cfg.get('context_window',10000)):
   raise ValueError()
 except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError):raise TextAdapterError('TOKENIZER_FAILED','The calculator tokenizer did not verify the exact request') from None
 return ids

def _calculator_envelope(prompt,options,cfg,profile,stage,rows,phase_limits,workspace_id,request_id,deadline_at):
 params={key:value for key,value in options.items() if key in {'temperature','top_p'}}
 params.update(fixed_tools.parser_parameters(stage));params['max_output_tokens']=phase_limits['output_tokens']
 return {'schema_version':'1.0.0','request_id':request_id,'attempt_id':request_id+':attempt1','job_id':request_id,
  'workspace_id':workspace_id,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'checkpoint_digest':cfg['checkpoint_digest'],
  'input':{'prompt':prompt,'messages':rows},'parameters':params,'limits':phase_limits,
  'deadline':deadline_at.isoformat(),'lease_id':request_id+':lease','tenant_cache_namespace':workspace_id,
  'tool_profile':profile,'tool_stage':stage}

def preflight_calculator(prompt,parameters,*,workspace_id,tool_profile,limits=None,runtime_profile='interactive',text_profile_sha256=None,tool_profile_sha256=None):
 """No intent or inference: enforce the initial3500-token envelope before hold."""
 accepted=fixed_tools.parameters(parameters,limits)
 cfg,secret=_calculator_configuration(runtime_profile,tool_profile,text_profile_sha256,tool_profile_sha256)
 runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
 rows=fixed_tools.messages(fixed_tools.CALL_STAGE,prompt,profile=tool_profile)
 envelope=_calculator_envelope(prompt,parameters,cfg,tool_profile,fixed_tools.CALL_STAGE,rows,
     {'input_tokens':3500,'output_tokens':256},workspace_id,'calculator-preflight',datetime.now(timezone.utc)+timedelta(seconds=180))
 counted={}
 def tokenize(body):
  counted['request_sha256']=fixed_tools.digest(body)
  return _calculator_tokenize(cfg,secret,body,tool_profile,fixed_tools.CALL_STAGE)
 adapter=TextAdapter(runtime,lambda _rows:[],service_token=secret,tokenize_request=tokenize)
 try:
  _,_,input_count,_,_=adapter._normalize(envelope)
  _calculator_configuration(runtime_profile,tool_profile,text_profile_sha256,tool_profile_sha256)
  return {'input_tokens':input_count,'output_tokens':accepted['output_tokens'],
      'request_sha256':counted['request_sha256'],'tool_profile':tool_profile}
 finally:asyncio.run(adapter.close())

def generate_calculator(prompt,parameters,*,job_id,workspace_id,tool_profile,deadline_at,model_intent,model_result,
                        limits=None,runtime_profile='interactive',text_profile_sha256=None,tool_profile_sha256=None,
                        cancelled=lambda:False,model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,
                        tokenizer_digest=None,template_digest=None,upstream_revision=None):
 """One real engine attempt per phase, fully buffered and durably checkpointed."""
 accepted=fixed_tools.parameters(parameters,limits)
 cfg,secret=_calculator_configuration(runtime_profile,tool_profile,text_profile_sha256,tool_profile_sha256)
 for key,expected in [('model_id',model_id),('release_id',release_id),('checkpoint_digest',checkpoint_digest),('image_digest',runtime_image_digest),('tokenizer_digest',tokenizer_digest),('template_digest',template_digest),('upstream_revision',upstream_revision)]:
  if expected is not None and cfg.get(key)!=expected:raise TextAdapterError('RELEASE_MISMATCH','The calculator release differs from its accepted pins')
 runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
 def current():
  if cancelled():return False
  _calculator_configuration(runtime_profile,tool_profile,text_profile_sha256,tool_profile_sha256)
  return True
 def prepare(stage,rows,phase_limits):
  if not current():raise InterruptedError('Calculator cancelled before tokenization')
  suffix='calculator-call-v1' if stage==fixed_tools.CALL_STAGE else 'calculator-final-v1'
  request_id=job_id+':'+suffix
  envelope=_calculator_envelope(prompt,parameters,cfg,tool_profile,stage,rows,phase_limits,workspace_id,request_id,deadline_at)
  counted={}
  def tokenize(body):
   if counted:
    if counted['hash']!=fixed_tools.digest(body):raise fixed_tools.FixedToolError('TOOL_PROFILE_MISMATCH')
    return counted['tokens']
   ids=_calculator_tokenize(cfg,secret,body,tool_profile,stage)
   counted.update(hash=fixed_tools.digest(body),tokens=ids)
   return ids
  probe=TextAdapter(runtime,lambda _rows:[],service_token=secret,tokenize_request=tokenize)
  try:body,_,_,_,_=probe._normalize(envelope)
  finally:asyncio.run(probe.close())
  if not current():raise InterruptedError('Calculator cancelled after tokenization')
  request_hash=fixed_tools.digest({'request':body,'parent_job_id':job_id,'workspace_id':workspace_id,
      'tool_profile':tool_profile,'limits':accepted,'phase_limits':phase_limits,'deadline_at':deadline_at.isoformat()})
  def dispatch():
   if not current():raise InterruptedError('Calculator cancelled before dispatch')
   with _journal() as db:
    db.execute('BEGIN IMMEDIATE')
    old=db.execute('SELECT body_hash FROM attempts WHERE request_id=?',(request_id,)).fetchone()
    if old:
     raise TextAdapterError('IDEMPOTENCY_CONFLICT' if old[0]!=request_hash else 'ATTEMPT_REPLAY','A recorded calculator model phase is never inferred again')
    db.execute("INSERT INTO attempts(request_id,workspace_id,body_hash,state,updated_at) VALUES(?,?,?,'dispatching',?)",(request_id,workspace_id,request_hash,time.time()))
   async def execute():
    adapter=TextAdapter(runtime,lambda _rows:[],service_token=secret,tokenize_request=tokenize)
    usage=terminal=parsed=None
    try:
     async for event in adapter.stream(envelope,lease_valid=current):
      if event['type']=='usage':usage=event['data']
      elif event['type']=='tool_call':
       if stage!=fixed_tools.CALL_STAGE or parsed is not None or event['data'].get('name')!=fixed_tools.TOOL_NAME or event['data'].get('schema_sha256')!=fixed_tools.TOOL_SCHEMA_SHA256 or event['data'].get('parser_profile')!=tool_profile['parser_profile_id']:
        raise fixed_tools.FixedToolError('TOOL_RESULT_INVALID')
       parsed={'tool_result':fixed_tools.tool_result(event['data']['arguments'],tool_profile)}
      elif event['type']=='structured_output':
       if stage!=fixed_tools.FINAL_STAGE or parsed is not None or event['data'].get('schema_sha256')!=fixed_tools.FINAL_SCHEMA_SHA256 or event['data'].get('parser_profile')!=tool_profile['parser_profile_id']:
        raise fixed_tools.FixedToolError('TOOL_RESULT_INVALID')
       answer=event['data']['value']
       fixed_tools.require(isinstance(answer,dict) and set(answer)=={'answer'},'TOOL_RESULT_INVALID')
       from .text_parsing import strict_json
       receipt=fixed_tools.tool_result(strict_json(rows[2]['tool_calls'][0]['function']['arguments']),tool_profile)
       parsed={'answer':answer['answer'],'tool_result_sha256':fixed_tools.digest(receipt)}
      elif event['type']=='terminal':terminal=event['data']
      else:raise fixed_tools.FixedToolError('TOOL_RESULT_INVALID')
    finally:await adapter.close()
    if not current():raise InterruptedError('Calculator cancelled after model completion')
    fixed_tools.require(terminal is not None and terminal.get('state')=='completed' and usage is not None and parsed is not None,'TOOL_RESULT_INVALID')
    return {'value':parsed,'usage':usage}
   try:
    value=asyncio.run(execute())
    with _journal() as db:db.execute("UPDATE attempts SET state='completed',usage_json=?,updated_at=? WHERE request_id=?",(json.dumps(value['usage']),time.time(),request_id))
    return value
   except BaseException as error:
    with _journal() as db:db.execute("UPDATE attempts SET state='failed',error_code=?,updated_at=? WHERE request_id=?",(getattr(error,'code',type(error).__name__),time.time(),request_id))
    raise
  return request_hash,dispatch
 result=fixed_tools.orchestrate_calculator(prompt,parameters,tool_profile=tool_profile,limits=accepted,deadline_at=deadline_at,
     model_intent=model_intent,model_result=model_result,prepare=prepare,cancelled=cancelled)
 _calculator_configuration(runtime_profile,tool_profile,text_profile_sha256,tool_profile_sha256)
 result['provenance']={'environment_profile':'gpu-staging','synthetic':False,'qualified':False,
     'engine':cfg['engine'],'model_id':cfg['model_id'],'release_id':cfg['release_id'],'checkpoint_digest':cfg['checkpoint_digest'],
     'runtime_image_digest':cfg['image_digest'],'tokenizer_digest':cfg['tokenizer_digest'],'template_digest':cfg['template_digest'],
     'upstream_revision':cfg['upstream_revision'],'tool_profile_sha256':fixed_tools.digest(tool_profile)}
 return result
