"""Authenticated durable native video store; accepted attempts never replay."""
import argparse,base64,json,os,secrets,stat
from pathlib import Path
from . import story_video_spec as spec
from .story_video_runtime import StoryVideoGenerator
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from .conditioned_server import ConditionedStore
from .conditioned_protocol import MAX_OUTPUT
from .validation import MediaError
from .conditioned_ltx_server import prune_abandoned_payloads


class StoryVideoStore(ConditionedStore):
 """Story-only transfer envelope; historical conditioned stores stay unchanged."""
 def __init__(self,root,generator):
  # Snapshot trusted code configuration, never a request or persisted receipt field.
  output_cap=getattr(generator,'max_output_bytes',MAX_OUTPUT)
  if type(output_cap)is not int or not 1<=output_cap<=spec.MAX_BYTES:raise MediaError('INVALID_PROFILE','Private story artifact transfer cap is invalid')
  self.max_output_bytes=output_cap
  super().__init__(root,generator)
 def status(self,ident,workspace):
  with self.lock:
   state=self.get(ident,workspace);result={key:value for key,value in state.items()if key!='body_hash'}
   if state['state']=='completed'and not state.get('artifact_purged'):
    path=self.output_path(ident)
    try:
     fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
     with os.fdopen(fd,'rb')as stream:
      before=os.fstat(stream.fileno())
      if not stat.S_ISREG(before.st_mode)or not 0<before.st_size<=self.max_output_bytes:raise ValueError()
      data=stream.read(self.max_output_bytes+1);after=os.fstat(stream.fileno());linked=path.lstat()
      seal=lambda row:(row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns)
      if len(data)!=before.st_size or len(data)>self.max_output_bytes or seal(before)!=seal(after)or seal(after)!=seal(linked):raise ValueError()
    except(OSError,ValueError):raise MediaError('ARTIFACT_MISSING','Private story artifact is unavailable; never re-infer')from None
    result['video_base64']=base64.b64encode(data).decode()
   return result


def create_story_app(generator,root,token):
 """The same scoped durable protocol, with a story-owned transfer store."""
 if not isinstance(token,str)or len(token)<32:raise ValueError('A private service identity is required')
 store=StoryVideoStore(root,generator);app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
 @app.middleware('http')
 async def auth(request,call_next):
  if not secrets.compare_digest(request.headers.get('authorization',''),'Bearer '+token):return JSONResponse({'error':{'code':'UNAUTHORIZED'}},status_code=401)
  return await call_next(request)
 @app.exception_handler(MediaError)
 async def error(request,exc):return JSONResponse({'error':{'code':exc.code,'message':str(exc)}},status_code=404 if exc.code=='NOT_FOUND'else 409 if exc.code=='IDEMPOTENCY_CONFLICT'else 429 if exc.code=='BACKPRESSURE'else 422)
 @app.get('/healthz')
 def health():return generator.health()
 @app.post('/v1/conditioned/generate',status_code=202)
 async def generate(request:Request):
  captured=bytearray()
  async for part in request.stream():
   captured.extend(part)
   if len(captured)>2*spec.MAX_SOURCE_BYTES*4//3+65536:return JSONResponse({'error':{'code':'ASSET_LIMIT'}},status_code=413)
  try:body=json.loads(captured)
  except ValueError:raise MediaError('INVALID_INPUT','JSON object required')from None
  if not isinstance(body,dict)or body.get('workspace_id')!=request.headers.get('x-workspace-id'):raise MediaError('ASSET_SCOPE','Trusted workspace header and envelope must agree')
  return store.submit(body)
 @app.get('/v1/conditioned/{ident}')
 def status(ident:str,request:Request):return store.status(ident,request.headers.get('x-workspace-id',''))
 @app.post('/v1/conditioned/{ident}/cancel')
 def cancel(ident:str,request:Request):return store.cancel(ident,request.headers.get('x-workspace-id',''))
 @app.delete('/v1/conditioned/{ident}')
 def purge(ident:str,request:Request):return store.purge(ident,request.headers.get('x-workspace-id',''))
 app.state.store=store
 return app


def main():
 import uvicorn
 parser=argparse.ArgumentParser();parser.add_argument('--profile-file',required=True);parser.add_argument('--root',required=True);parser.add_argument('--port',required=True,type=int);args=parser.parse_args()
 launch=json.loads(Path(args.profile_file).read_text());profile=spec.profile(launch['capability_id'])
 if args.port!=profile['port']:raise ValueError('exact_native_video_port_required')
 launch={**launch,'runtime_image_digest':os.environ['TULSHE_RUNTIME_IMAGE_DIGEST']}
 generator=StoryVideoGenerator(launch,root=Path(args.root)/'inputs')
 secret=Path(os.environ['TULSHE_STORY_TOKEN_FILE']).read_text().strip()
 app=create_story_app(generator,Path(args.root)/'attempts',secret);app.state.abandoned_payloads_removed=prune_abandoned_payloads(app.state.store)
 uvicorn.run(app,host='0.0.0.0',port=args.port,access_log=False,log_level='warning')

if __name__=='__main__':main()
