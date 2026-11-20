"""Authenticated CPU-only parent; durable one-submit audiovisual attempts."""
import argparse,asyncio,base64,fcntl,hashlib,json,os,re,secrets,shutil,stat,threading,time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import JSONResponse
from .validation import MediaError

class Store:
 def __init__(self,root,generator):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.generator=generator;self.lock=threading.RLock();self.cancels={}
  for path in self.root.glob('*.json'):
   data=json.loads(path.read_text())
   if data['state'] in {'queued','processing'}:
    data.update(state='failed',error={'code':'WORKER_RESTART','message':'Recorded inference was interrupted; it will not be repeated'});self.save(data);self.output_path(data['request_id']).unlink(missing_ok=True)
  known={path.stem for path in self.root.glob('*.json')}
  for raw in self.root.glob('raw-*'):
   if re.fullmatch(r'raw-[a-f0-9]{64}',raw.name)and raw.name[4:]in known:
    if raw.is_symlink():raw.unlink()
    elif raw.is_dir():shutil.rmtree(raw)
 def file(self,ident):return self.root/(hashlib.sha256(ident.encode()).hexdigest()+'.json')
 def output_path(self,ident):return self.file(ident).with_suffix(getattr(self.generator,'suffix','.wav'))
 def save(self,state):
  path=self.file(state['request_id']);tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(state));tmp.chmod(0o600);os.replace(tmp,path)
 def get(self,ident,workspace):
  path=self.file(ident)
  if not path.is_file():raise MediaError('NOT_FOUND','No matching recorded attempt')
  state=json.loads(path.read_text())
  if state['workspace_id']!=workspace:raise MediaError('NOT_FOUND','No matching recorded attempt')
  return state
 def status(self,ident,workspace):
  with self.lock:
   state=self.get(ident,workspace);result={k:v for k,v in state.items() if k!='body_hash'}
   if state['state']=='completed' and not state.get('artifact_purged'):result['video_base64' if getattr(self.generator,'suffix','.wav')=='.mp4' else 'audio_base64']=base64.b64encode(self.output_path(ident).read_bytes()).decode()
   return result
 def submit(self,body):
  ident=body.get('request_id');workspace=body.get('workspace_id')
  if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_:.\-]{1,160}',ident) or not isinstance(workspace,str) or not 1<=len(workspace)<=160:raise MediaError('INVALID_INPUT','Bounded trusted request/workspace IDs are required')
  if set(body)-{'schema_version','request_id','workspace_id','job_id','capability_id','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','prompt','parameters','lyrics','style'}:raise MediaError('UNSUPPORTED_OPTION','Unknown native request field')
  if body.get('schema_version')!='1.0.0' or body.get('capability_id')!=getattr(self.generator,'capability_id','speech-qwen3-06b'):raise MediaError('UNSUPPORTED_CAPABILITY','Only the pinned stock-voice capability is supported')
  info=self.generator.health()
  for key,value in [(key,info[key]) for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest']]:
   if body.get(key)!=value:raise MediaError('RELEASE_MISMATCH','Immutable native release pin mismatch')
  if hasattr(self.generator,'validate'):self.generator.validate(body)
  else:
   if body.get('lyrics') or body.get('style'):raise MediaError('UNSUPPORTED_OPTION','Speech has no lyrics/style conditioning')
   settings(body.get('prompt'),body.get('parameters'))
  if not isinstance(body.get('job_id'),str)or not re.fullmatch(r'[a-zA-Z0-9_:.\-]{1,160}',body['job_id']):raise MediaError('INVALID_INPUT','A bounded trusted job ID is required')
  digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
  with self.lock:
   if self.file(ident).exists():
    old=self.get(ident,workspace)
    if old['body_hash']!=digest:raise MediaError('IDEMPOTENCY_CONFLICT','Recorded request input cannot change')
    return self.status(ident,workspace)
   if self.cancels:raise MediaError('GPU_BUSY','An upscaled720 attempt is already active')
   state={'request_id':ident,'workspace_id':workspace,'job_id':body.get('job_id'),'state':'queued','body_hash':digest,'created_at':time.time()};self.save(state)
   cancel=threading.Event();self.cancels[ident]=cancel
   threading.Thread(target=self.run,args=(body,cancel),daemon=True).start()
   return self.status(ident,workspace)
 def run(self,body,cancel):
  ident=body['request_id'];workspace=body['workspace_id'];path=self.output_path(ident)
  try:
   with self.lock:state=self.get(ident,workspace);state['state']='processing';self.save(state)
   metadata=self.generator.generate_job(body,path,cancelled=cancel.is_set) if hasattr(self.generator,'generate_job') else self.generator.generate(body['prompt'],body.get('parameters'),path,cancelled=cancel.is_set)
   with self.lock:
    state=self.get(ident,workspace);state.update(state='cancelled' if cancel.is_set() else 'completed',metadata=metadata);self.save(state)
    if state.get('purge_requested'):path.unlink(missing_ok=True)
   if cancel.is_set():path.unlink(missing_ok=True)
  except Exception as exc:
   path.unlink(missing_ok=True)
   with self.lock:
    state=self.get(ident,workspace);state.update(state='cancelled' if isinstance(exc,InterruptedError) or cancel.is_set() else 'failed',error={'code':exc.code if isinstance(exc,MediaError) else 'NATIVE_GENERATION_FAILED','message':'Native media did not produce a validated artifact','details':getattr(exc,'details',{})});self.save(state)
  finally:
   with self.lock:
    latest=self.get(ident,workspace)
    shutil.rmtree(self.root/('raw-'+self.file(ident).stem),ignore_errors=True)
    if latest.get('purge_requested'):path.unlink(missing_ok=True);shutil.rmtree(self.root/('raw-'+self.file(ident).stem),ignore_errors=True)
    self.cancels.pop(ident,None)
 def purge(self,ident,workspace):
  with self.lock:
   if not isinstance(workspace,str) or not workspace or not re.fullmatch(r'[a-zA-Z0-9_:.\-]{1,160}',ident):raise MediaError('INVALID_INPUT','Scoped immutable purge identity is required')
   if not self.file(ident).exists():self.save({'request_id':ident,'workspace_id':workspace,'state':'cancelled','body_hash':None,'created_at':time.time(),'purge_requested':True,'artifact_purged':True})
   state=self.get(ident,workspace);state.update(purge_requested=True,artifact_purged=True)
   if ident in self.cancels:self.cancels[ident].set()
   self.save(state);self.output_path(ident).unlink(missing_ok=True)
   if ident not in self.cancels:shutil.rmtree(self.root/('raw-'+self.file(ident).stem),ignore_errors=True)
   return {'deleted':True,'pending':ident in self.cancels,'request_id':ident}
 def cancel(self,ident,workspace):
  with self.lock:
   state=self.get(ident,workspace)
   if ident in self.cancels:self.cancels[ident].set()
   return {'request_id':ident,'state':state['state'],'cancel_requested':ident in self.cancels}

def owner_lock(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    fd=os.open(root/'.owner.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):os.close(fd);raise MediaError('STORE_OWNED','An exact regular owner lock is required.')
    owner=os.fdopen(fd,'a')
    try:fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:owner.close();raise MediaError('STORE_OWNED','Another private worker owns this exact attempt store.')from None
    return owner


def create_app(generator,root,token,*,owner=None):
    if not isinstance(token,str)or len(token)<32:raise ValueError('A private service token is required')
    owned=owner or owner_lock(root)
    try:store=Store(root,generator)
    except BaseException:owned.close();raise
    @asynccontextmanager
    async def lifespan(app):
        try:yield
        finally:
            with store.lock:active=list(store.cancels.values())
            for event in active:event.set()
            deadline=time.monotonic()+2
            while store.cancels and time.monotonic()<deadline:await asyncio.sleep(.01)
            if not store.cancels:owned.close()
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    @app.middleware('http')
    async def auth(request,call_next):
        if not secrets.compare_digest(request.headers.get('authorization',''),'Bearer '+token):return JSONResponse({'error':{'code':'UNAUTHORIZED'}},status_code=401)
        return await call_next(request)
    @app.exception_handler(MediaError)
    async def error(request,exc):return JSONResponse({'error':{'code':exc.code,'message':str(exc)}},status_code=404 if exc.code=='NOT_FOUND' else 409 if exc.code=='IDEMPOTENCY_CONFLICT' else 422)
    @app.get('/healthz')
    def health():return generator.health()
    @app.post('/v1/media/generate',status_code=202)
    async def generate(request:Request):
        captured=bytearray()
        async for part in request.stream():
            captured.extend(part)
            if len(captured)>16000:raise HTTPException(413,'Bounded request exceeded')
        try:body=json.loads(captured)
        except ValueError:raise MediaError('INVALID_INPUT','A bounded JSON object is required')from None
        if not isinstance(body,dict)or body.get('workspace_id')!=request.headers.get('x-workspace-id'):raise MediaError('ASSET_SCOPE','Trusted workspace header and body must match.')
        return store.submit(body)
    @app.get('/v1/media/{ident}')
    def status(ident:str,request:Request):return store.status(ident,request.headers.get('x-workspace-id',''))
    @app.post('/v1/media/{ident}/cancel')
    def cancel(ident:str,request:Request):return store.cancel(ident,request.headers.get('x-workspace-id',''))
    @app.delete('/v1/media/{ident}')
    def purge(ident:str,request:Request):return store.purge(ident,request.headers.get('x-workspace-id',''))
    app.state.store=store;app.state.owner=owned
    return app



def _serve():
    import uvicorn
    from services.workers.isolated_entrypoint import private_token,THREAD_ENV
    from services.workers.gpu_device import fenced
    from services.asset_processing.client import readiness
    from .video720_engine import NativeVideo720Generator
    os.environ.update(THREAD_ENV)
    if os.environ.get('TULSHE_MEDIA_GPU_LOCK')!='/shared/gpu4.lock'or fenced('/shared/gpu4.lock'):
        raise MediaError('GPU_DEVICE_FENCED','The exact healthy shared GPU boundary is required')
    if os.environ.get('TULSHE_DECODE_MODE')!='broker'or readiness().get('ready')is not True:
        raise MediaError('DECODE_UNAVAILABLE','The isolated decoder broker must be ready')
    p=argparse.ArgumentParser();p.add_argument('--base-path',required=True);p.add_argument('--sr-path',required=True)
    p.add_argument('--root',required=True);p.add_argument('--port',type=int,default=18112);args=p.parse_args()
    if args.root!='/runtime/attempts'or args.port!=18112:raise ValueError('Exact private server scope is required')
    root=Path(args.root);owner=owner_lock(root)
    try:
        generator=NativeVideo720Generator(args.base_path,args.sr_path,os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'])
        token=private_token(os.environ['TULSHE_CELL_TOKEN_FILE'])
        uvicorn.run(create_app(generator,root,token,owner=owner),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
    finally:owner.close()

if __name__=='__main__':_serve()
