"""Private durable native-media boundary. A recorded attempt never reinfers."""
import argparse,base64,hashlib,json,os,re,secrets,shutil,threading,time
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import JSONResponse
from .speech import MODEL,RELEASE,CHECKPOINT,NativeSpeechGenerator
from .validation import MediaError,settings

class Store:
 def __init__(self,root,generator):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.generator=generator;self.lock=threading.RLock();self.cancels={}
  for path in self.root.glob('*.json'):
   data=json.loads(path.read_text())
   if data['state'] in {'queued','processing'}:data.update(state='failed',error={'code':'WORKER_RESTART','message':'Recorded inference was interrupted; it will not be repeated'});self.save(data)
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
  if set(body)-{'schema_version','request_id','workspace_id','job_id','capability_id','model_id','release_id','checkpoint_digest','runtime_image_digest','prompt','parameters','lyrics','style'}:raise MediaError('UNSUPPORTED_OPTION','Unknown native request field')
  if body.get('schema_version')!='1.0.0' or body.get('capability_id')!=getattr(self.generator,'capability_id','speech-qwen3-06b'):raise MediaError('UNSUPPORTED_CAPABILITY','Only the pinned stock-voice capability is supported')
  info=self.generator.health()
  for key,value in [(key,info[key]) for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest']]:
   if body.get(key)!=value:raise MediaError('RELEASE_MISMATCH','Immutable native release pin mismatch')
  if hasattr(self.generator,'validate'):self.generator.validate(body)
  else:
   if body.get('lyrics') or body.get('style'):raise MediaError('UNSUPPORTED_OPTION','Speech has no lyrics/style conditioning')
   settings(body.get('prompt'),body.get('parameters'))
  digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
  with self.lock:
   if self.file(ident).exists():
    old=self.get(ident,workspace)
    if old['body_hash']!=digest:raise MediaError('IDEMPOTENCY_CONFLICT','Recorded request input cannot change')
    return self.status(ident,workspace)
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
   shutil.rmtree(self.root/('raw-'+self.file(ident).stem),ignore_errors=True)
   return {'deleted':True,'pending':ident in self.cancels,'request_id':ident}
 def cancel(self,ident,workspace):
  with self.lock:
   state=self.get(ident,workspace)
   if ident in self.cancels:self.cancels[ident].set()
   return {'request_id':ident,'state':state['state'],'cancel_requested':ident in self.cancels}

def create_app(generator,root,token):
 if not isinstance(token,str) or len(token)<32:raise ValueError('A private service token is required')
 store=Store(root,generator);app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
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
  except ValueError:raise MediaError('INVALID_INPUT','A JSON object is required')
  if not isinstance(body,dict):raise MediaError('INVALID_INPUT','A JSON object is required')
  return store.submit(body)
 @app.delete('/v1/media/{ident}')
 def purge(ident:str,request:Request):return store.purge(ident,request.headers.get('x-workspace-id',''))
 @app.get('/v1/media/{ident}')
 def status(ident:str,request:Request):return store.status(ident,request.headers.get('x-workspace-id',''))
 @app.post('/v1/media/{ident}/cancel')
 def cancel(ident:str,request:Request):return store.cancel(ident,request.headers.get('x-workspace-id',''))
 app.state.store=store
 return app
if __name__=='__main__':
 import uvicorn
 p=argparse.ArgumentParser();p.add_argument('--model-path',required=True);p.add_argument('--root',required=True);p.add_argument('--port',type=int,default=18104);p.add_argument('--codec-path');p.add_argument('--profile',choices=['speech','music','video','effects'],default='speech');args=p.parse_args()
 secret=Path(os.environ['TULSHE_MEDIA_TOKEN_FILE']).read_text().strip()
 if args.profile=='music':
  from .music import NativeMusicGenerator
  generator=NativeMusicGenerator(args.model_path,os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'],Path(args.root).parent)
 elif args.profile=='effects':
  from .effects import NativeEffectsGenerator
  generator=NativeEffectsGenerator(args.model_path,args.codec_path,os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'])
 elif args.profile=='video':
  from .video import NativeVideoGenerator
  generator=NativeVideoGenerator(args.model_path,os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'])
 else:generator=NativeSpeechGenerator(args.model_path,os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'])
 uvicorn.run(create_app(generator,args.root,secret),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
