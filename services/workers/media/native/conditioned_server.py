"""Private durable conditioned attempts; restart/ambiguity never re-infers."""
from __future__ import annotations
import argparse,base64,fcntl,hashlib,json,os,secrets,shutil,threading,time
from pathlib import Path
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from .conditioned_protocol import ID,MAX_ASSET,MAX_OUTPUT,packed
from .validation import MediaError

class ConditionedStore:
 def __init__(self,root,generator):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700);self.root.chmod(0o700);self.generator=generator;self.lock=threading.RLock();self.cancels={}
  self.owner=(self.root/'.owner.lock').open('a+b')
  try:fcntl.flock(self.owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise MediaError('STORE_OWNED','Another private worker owns these durable attempts') from None
  for path in self.root.glob('*.json'):
   state=json.loads(path.read_text())
   if state['state'] in {'queued','processing'}:
    state.update(state='failed',error={'code':'WORKER_RESTART'});self.output_path(state['request_id']).unlink(missing_ok=True);self.save(state)
  for path in self.generator.root.glob('conditioned-input-*'):shutil.rmtree(path,ignore_errors=True)
 def file(self,ident):return self.root/(hashlib.sha256(ident.encode()).hexdigest()+'.json')
 def output_path(self,ident):return self.file(ident).with_suffix('.mp4')
 def save(self,state):
  path=self.file(state['request_id']);temporary=path.with_suffix('.tmp')
  with temporary.open('w') as stream:json.dump(state,stream,separators=(',',':'));stream.flush();os.fsync(stream.fileno())
  temporary.chmod(0o600);os.replace(temporary,path)
  descriptor=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
  try:os.fsync(descriptor)
  finally:os.close(descriptor)
 def get(self,ident,workspace):
  if not isinstance(ident,str) or not ID.fullmatch(ident) or not isinstance(workspace,str) or not ID.fullmatch(workspace):raise MediaError('INVALID_INPUT','Exact private attempt/workspace identity required')
  path=self.file(ident)
  if not path.is_file():raise MediaError('NOT_FOUND','No matching private attempt')
  state=json.loads(path.read_text())
  if state['workspace_id']!=workspace:raise MediaError('NOT_FOUND','No matching private attempt')
  return state
 def status(self,ident,workspace):
  with self.lock:
   state=self.get(ident,workspace);result={key:value for key,value in state.items() if key!='body_hash'}
   if state['state']=='completed' and not state.get('artifact_purged'):
    path=self.output_path(ident)
    if not path.is_file() or path.stat().st_size>MAX_OUTPUT:raise MediaError('ARTIFACT_MISSING','Private artifact is unavailable; never re-infer')
    result['video_base64']=base64.b64encode(path.read_bytes()).decode()
   return result
 def submit(self,body):
  if not isinstance(body,dict) or any(not isinstance(body.get(key),str) or not ID.fullmatch(body[key]) for key in ['request_id','workspace_id','job_id']):raise MediaError('INVALID_INPUT','Exact bounded private identities required')
  ident=body['request_id'];workspace=body['workspace_id'];checksum=hashlib.sha256(packed(body)).hexdigest()
  with self.lock:
   if self.file(ident).exists():
    old=self.get(ident,workspace)
    if old['body_hash']!=checksum:raise MediaError('IDEMPOTENCY_CONFLICT','This attempt is already bound to different immutable inputs')
    return self.status(ident,workspace)
   self.generator.validate(body)
   if len(self.cancels)>=8:raise MediaError('BACKPRESSURE','Private conditioned queue is full')
   state={'request_id':ident,'workspace_id':workspace,'job_id':body['job_id'],'state':'queued','body_hash':checksum,'created_at':time.time()};self.save(state)
   cancel=threading.Event();self.cancels[ident]=cancel
   threading.Thread(target=self.run,args=(body,cancel),daemon=True).start()
   return self.status(ident,workspace)
 def run(self,body,cancel):
  ident=body['request_id'];workspace=body['workspace_id'];path=self.output_path(ident)
  try:
   with self.lock:
    state=self.get(ident,workspace);state['state']='processing';self.save(state)
   if cancel.is_set():raise InterruptedError('Private attempt was cancelled before inference')
   metadata=self.generator.generate_job(body,path,cancelled=cancel.is_set)
   with self.lock:
    state=self.get(ident,workspace)
    if state.get('purge_requested') or cancel.is_set():path.unlink(missing_ok=True);state['state']='cancelled'
    else:state.update(state='completed',metadata=metadata)
    self.save(state)
  except BaseException as exc:
   path.unlink(missing_ok=True)
   with self.lock:
    state=self.get(ident,workspace);state.update(state='cancelled' if cancel.is_set() or isinstance(exc,InterruptedError) else 'failed',error={'code':exc.code if isinstance(exc,MediaError) else 'NATIVE_GENERATION_FAILED','class':type(exc).__name__});self.save(state)
  finally:
   with self.lock:
    state=self.get(ident,workspace)
    if state.get('purge_requested'):self._purged(state)
    self.cancels.pop(ident,None)
 def _purged(self,state):
  self.output_path(state['request_id']).unlink(missing_ok=True)
  for key in ['metadata','error']:state.pop(key,None)
  state.update(purge_requested=True,artifact_purged=True);self.save(state)
 def purge(self,ident,workspace):
  with self.lock:
   if not isinstance(ident,str) or not ID.fullmatch(ident) or not isinstance(workspace,str) or not ID.fullmatch(workspace):raise MediaError('INVALID_INPUT','Exact scoped purge identity required')
   if not self.file(ident).exists():self.save({'request_id':ident,'workspace_id':workspace,'state':'cancelled','body_hash':None,'created_at':time.time()})
   state=self.get(ident,workspace)
   if ident in self.cancels:self.cancels[ident].set()
   self._purged(state)
   return {'deleted':True,'pending':ident in self.cancels,'request_id':ident}
 def cancel(self,ident,workspace):
  with self.lock:
   state=self.get(ident,workspace)
   if ident in self.cancels:self.cancels[ident].set()
   return {'request_id':ident,'state':state['state'],'cancel_requested':ident in self.cancels}

def create_app(generator,root,token):
 if not isinstance(token,str) or len(token)<32:raise ValueError('A private service identity is required')
 store=ConditionedStore(root,generator);app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
 @app.middleware('http')
 async def auth(request,call_next):
  if not secrets.compare_digest(request.headers.get('authorization',''),'Bearer '+token):return JSONResponse({'error':{'code':'UNAUTHORIZED'}},status_code=401)
  return await call_next(request)
 @app.exception_handler(MediaError)
 async def error(request,exc):return JSONResponse({'error':{'code':exc.code,'message':str(exc)}},status_code=404 if exc.code=='NOT_FOUND' else 409 if exc.code=='IDEMPOTENCY_CONFLICT' else 429 if exc.code=='BACKPRESSURE' else 422)
 @app.get('/healthz')
 def health():return generator.health()
 @app.post('/v1/conditioned/generate',status_code=202)
 async def generate(request:Request):
  captured=bytearray()
  async for part in request.stream():
   captured.extend(part)
   if len(captured)>2*MAX_ASSET*4//3+65536:return JSONResponse({'error':{'code':'ASSET_LIMIT'}},status_code=413)
  try:body=json.loads(captured)
  except ValueError:raise MediaError('INVALID_INPUT','JSON object required') from None
  if not isinstance(body,dict) or body.get('workspace_id')!=request.headers.get('x-workspace-id'):raise MediaError('ASSET_SCOPE','Trusted workspace header and envelope must agree')
  return store.submit(body)
 @app.get('/v1/conditioned/{ident}')
 def status(ident:str,request:Request):return store.status(ident,request.headers.get('x-workspace-id',''))
 @app.post('/v1/conditioned/{ident}/cancel')
 def cancel(ident:str,request:Request):return store.cancel(ident,request.headers.get('x-workspace-id',''))
 @app.delete('/v1/conditioned/{ident}')
 def purge(ident:str,request:Request):return store.purge(ident,request.headers.get('x-workspace-id',''))
 app.state.store=store
 return app

if __name__=='__main__':
 import uvicorn
 from .conditioned import ConditionedProfile
 from .conditioned_runtime import ConditionedGenerator
 parser=argparse.ArgumentParser();parser.add_argument('--profile-file',required=True);parser.add_argument('--root',required=True);parser.add_argument('--port',type=int,default=18108);args=parser.parse_args()
 config=json.loads(Path(args.profile_file).read_text());profile=ConditionedProfile(target=config['target'],model_path=Path(config['model_path']),source_path=Path(config.get('source_path','/source')),checkpoint_digest=config['checkpoint_digest'],runtime_image_digest=os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],enabled=True,license_approved=config.get('license_approved') is True,isolated_offline_runtime=True,gpu_profile_approved=config.get('execution_approved') is True,component_files=config.get('component_files',{}))
 generator=ConditionedGenerator(profile,root=Path(args.root)/'inputs');secret=Path(os.environ['TULSHE_CONDITIONED_TOKEN_FILE']).read_text().strip()
 uvicorn.run(create_app(generator,Path(args.root)/'attempts',secret),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
