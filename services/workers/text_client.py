"""Real app-facing text bridge with exact remote tokenization and durable attempts."""
import asyncio,hashlib,json,os,sqlite3,time
from datetime import datetime,timezone,timedelta
from contextlib import contextmanager
from pathlib import Path
import httpx
from .text_adapter import RuntimeConfig,TextAdapter,TextAdapterError
from . import text_registry

@contextmanager
def _journal():
 path=Path(os.getenv('TULSHE_TEXT_ATTEMPT_DB',str(text_registry.ROOT/'.data/text-attempts.sqlite')));path.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(path,timeout=30);path.chmod(0o600);db.execute('CREATE TABLE IF NOT EXISTS attempts(request_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, body_hash TEXT NOT NULL,state TEXT NOT NULL,usage_json TEXT,error_code TEXT,updated_at REAL NOT NULL)');db.commit()
 try:
  with db:yield db
 finally:db.close()

def generate_text(prompt,parameters=None,*,job_id,workspace_id,request_id=None,on_token=lambda text:True,cancelled=lambda:False,model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,tokenizer_digest=None,template_digest=None,upstream_revision=None,limits=None,runtime_profile="interactive",cache_profile_id=None,cache_profile_digest=None,deployment_cell_id=None):
 if runtime_profile not in {'interactive','research','dedicated'}:raise TextAdapterError('UNSUPPORTED_PROFILE','Choose a pinned runtime profile')
 if runtime_profile=='dedicated':
  if not all([cache_profile_id,cache_profile_digest,deployment_cell_id]):raise TextAdapterError('CACHE_PROFILE_REQUIRED','The accepted quote must pin its dedicated cache profile')
  cfg=text_registry.dedicated_configuration(workspace_id,cache_profile_id,cache_profile_digest=cache_profile_digest,deployment_cell_id=deployment_cell_id);secret=text_registry.dedicated_token(workspace_id,cache_profile_id)
 else:cfg=text_registry.configuration(runtime_profile);secret=text_registry.token(runtime_profile)
 if cfg:cfg={**cfg,'base_url':text_registry.private_origin(cfg.get('base_url'),dedicated=cfg.get('cache_mode')=='dedicated_workspace')}
 if cfg and cfg.get('tokenizer_base_url'):cfg['tokenizer_base_url']=text_registry.private_origin(cfg['tokenizer_base_url'],dedicated=cfg.get('cache_mode')=='dedicated_workspace')
 if not cfg or len(secret)<32:raise TextAdapterError('TEXT_RUNTIME_UNAVAILABLE','The pinned text worker is not configured')
 for key,expected in [('model_id',model_id),('release_id',release_id),('checkpoint_digest',checkpoint_digest),('image_digest',runtime_image_digest),('tokenizer_digest',tokenizer_digest),('template_digest',template_digest),('upstream_revision',upstream_revision)]:
  if expected is not None and cfg.get(key)!=expected:raise TextAdapterError('RELEASE_MISMATCH','The accepted text runtime pin no longer matches this worker')
 request_id=request_id or job_id;parameters=parameters or {};params={key:value for key,value in parameters.items() if key in {'max_output_tokens','temperature','top_p'}}
 if set(parameters)-{'max_output_tokens','temperature','top_p','language'}:raise TextAdapterError('UNSUPPORTED_OPTION','The native text bridge has no qualified attachment/tool parser')
 if parameters.get('language','en')!='en':raise TextAdapterError('UNSUPPORTED_LANGUAGE','This staging profile only declares English')
 immutable={'prompt':prompt,'parameters':params,'model':cfg['model_id'],'release':cfg['release_id'],'workspace':workspace_id}
 if runtime_profile=='dedicated':immutable.update(cache_profile_id=cache_profile_id,cache_profile_digest=cache_profile_digest,deployment_cell_id=deployment_cell_id)
 body_hash=hashlib.sha256(json.dumps(immutable,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 with _journal() as db:
  db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT body_hash,state FROM attempts WHERE request_id=?',(request_id,)).fetchone()
  if old:
   if old[0]!=body_hash:raise TextAdapterError('IDEMPOTENCY_CONFLICT','Text attempt identity belongs to changed immutable input')
   raise TextAdapterError('ATTEMPT_REPLAY','Recover the existing job snapshot; a recorded inference attempt is never resubmitted')
  db.execute('INSERT INTO attempts(request_id,workspace_id,body_hash,state,updated_at) VALUES(?,?,?,\'dispatching\',?)',(request_id,workspace_id,body_hash,time.time()))
 def record(state,usage=None,error=None):
  with _journal() as db:db.execute('UPDATE attempts SET state=?,usage_json=?,error_code=?,updated_at=? WHERE request_id=?',(state,json.dumps(usage) if usage else None,error,time.time(),request_id))
 def tokenize(messages):
  with httpx.Client(base_url=cfg.get('tokenizer_base_url',cfg['base_url']),timeout=10,trust_env=False,follow_redirects=False) as client:
   headers={'Authorization':'Bearer '+secret}
   if runtime_profile=='dedicated':headers.update({'X-Workspace-ID':workspace_id,'X-Release-ID':cfg['release_id']})
   response=client.post('/tokenize',headers=headers,json={'model':cfg['model_id'],'messages':messages,'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':cfg.get('chat_template_kwargs',{})})
  if response.status_code!=200:raise TextAdapterError('TOKENIZER_FAILED','Private exact tokenizer request failed')
  data=response.json();ids=data.get('tokens')
  if not isinstance(ids,list) or data.get('count')!=len(ids):raise TextAdapterError('TOKENIZER_FAILED','Runtime did not return exact token IDs')
  return ids
 async def execute():
  config_keys=set(RuntimeConfig.__dataclass_fields__);runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in config_keys})
  adapter=TextAdapter(runtime,tokenize,service_token=secret);cancel_event=asyncio.Event();text=[];usage=None;terminal=None
  async def monitor():
   while not cancel_event.is_set():
    if cancelled():cancel_event.set();return
    await asyncio.sleep(0.1)
  watcher=asyncio.create_task(monitor())
  envelope={'schema_version':'1.0.0','request_id':request_id,'attempt_id':request_id+':attempt1','job_id':job_id,'workspace_id':workspace_id,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'checkpoint_digest':cfg['checkpoint_digest'],'input':{'prompt':prompt},'parameters':params,'limits':limits or {'input_tokens':runtime.max_input_tokens,'output_tokens':runtime.max_output_tokens},'deadline':(datetime.now(timezone.utc)+timedelta(seconds=180)).isoformat(),'lease_id':request_id+':lease','tenant_cache_namespace':workspace_id}
  if runtime_profile=='dedicated':envelope['deployment_cell_id']=deployment_cell_id
  try:
   async for event in adapter.stream(envelope,cancel_event=cancel_event):
    if event['type']=='token':
     piece=event['data']['text'];text.append(piece)
     if on_token(piece) is False:cancel_event.set()
    elif event['type']=='usage':usage=event['data']
    elif event['type']=='terminal':terminal=event['data']
  finally:
   watcher.cancel();await asyncio.gather(watcher,return_exceptions=True);await adapter.close()
  state=terminal.get('state') if terminal else 'cancelled' if cancel_event.is_set() else 'failed'
  if state=='completed' and not ''.join(text).strip():
   record('failed',usage,'EMPTY_TEXT_RESULT')
   raise TextAdapterError('EMPTY_TEXT_RESULT','The language model returned no usable text')
  record(state,usage)
  if state=='cancelled':raise InterruptedError('Native text generation cancelled')
  if state!='completed' or usage is None:raise TextAdapterError('INCOMPLETE_STREAM','Native text did not finish with authoritative usage')
  return {'text':''.join(text),'usage':usage,'finish_reason':terminal['finish_reason'],'time_to_first_token_seconds':terminal['time_to_first_token_seconds'],'completion_seconds':terminal['completion_seconds'],'provenance':{'environment_profile':'gpu-dedicated-cache' if runtime_profile=='dedicated' else 'gpu-staging','synthetic':False,'model_id':cfg['model_id'],'release_id':cfg['release_id'],'engine':cfg['engine'],'upstream_revision':cfg['upstream_revision'],'checkpoint_digest':cfg['checkpoint_digest'],'runtime_image_digest':cfg['image_digest'],'tokenizer_digest':cfg['tokenizer_digest'],'template_digest':cfg['template_digest'],'cache_mode':cfg.get('cache_mode','disabled'),'cache_profile_id':cache_profile_id,'deployment_cell_id':deployment_cell_id,'qualified':False}}
 try:return asyncio.run(execute())
 except InterruptedError:record('cancelled');raise
 except BaseException as error:record('failed',error=error.code if isinstance(error,TextAdapterError) else type(error).__name__);raise
