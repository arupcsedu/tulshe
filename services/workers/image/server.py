"""Private resident image worker; no public arbitrary model/path/URL tools."""
import argparse,asyncio,base64,hashlib,hmac,json,os,re,threading,time
from pathlib import Path
from typing import Any,Literal
from fastapi import FastAPI,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field
from .adapter import NativeImageGenerator
from .validation import ImageError,validate_png

def create_app(generator,token,root):
 if len(token)<32:raise ValueError('Private image service identity must be at least32characters')
 root=Path(root);root.mkdir(parents=True,exist_ok=True);app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None);operations={};lock=threading.RLock();busy=threading.Lock()
 class ImageRequest(BaseModel):
  model_config=ConfigDict(extra='forbid',strict=True)
  schema_version:Literal['1.0.0']
  request_id:str=Field(pattern=r'^[A-Za-z0-9_.:-]{1,128}$')
  job_id:str=Field(pattern=r'^[A-Za-z0-9_.:-]{1,128}$')
  workspace_id:str=Field(pattern=r'^[A-Za-z0-9_.:-]{1,128}$')
  model_id:str
  release_id:str
  prompt:str=Field(min_length=1,max_length=8000)
  parameters:dict[str,Any]=Field(default_factory=dict)
  checkpoint_digest:str|None=None
  runtime_image_digest:str|None=None
 def auth(request):
  if not hmac.compare_digest(request.headers.get('authorization',''),'Bearer '+token):raise HTTPException(401,'Private image service authentication required')
 def key_path(ident):
  if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',ident):raise HTTPException(422,'Invalid operation identity')
  return root/ident
 def saved(ident):
  folder=key_path(ident);state=folder/'state.json'
  if not state.exists():raise HTTPException(404,'Image operation is unavailable')
  data=json.loads(state.read_text())
  if data['state']=='completed':
   path=folder/'image.png';metadata=json.loads((folder/'manifest.json').read_text());validate_png(path,expected_width=metadata['width'],expected_height=metadata['height'])
   data.update(manifest=metadata,image_base64=base64.b64encode(path.read_bytes()).decode())
  return data
 def persist(folder,data):
  folder.mkdir(parents=True,exist_ok=True);temporary=folder/'state.tmp';temporary.write_text(json.dumps(data));os.replace(temporary,folder/'state.json')
 @app.get('/healthz')
 def health(request:Request):auth(request);return generator.health()
 @app.get('/v1/images/{ident}')
 def status(ident:str,request:Request):
  auth(request)
  with lock:
   op=operations.get(ident)
   if op and op['state']=='processing':return {'request_id':ident,'state':'processing'}
  data=saved(ident)
  if data['state']=='processing':return {'request_id':ident,'state':'failed','error':{'code':'WORKER_RESTARTED','message':'The original image attempt did not finish; no duplicate generation was started.'}}
  return data
 @app.post('/v1/images/{ident}/cancel')
 def cancel(ident:str,request:Request):
  auth(request)
  with lock:
   op=operations.get(ident)
   if op:op['cancel'].set()
  return {'request_id':ident,'cancel_requested':True}
 @app.post('/v1/images/generate')
 async def generate(body:ImageRequest,request:Request):
  auth(request);health=generator.health()
  for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest']:
   expected=getattr(body,key)
   if expected is not None and expected!=health[key]:raise HTTPException(409,'The accepted image runtime pin does not match this worker')
  identity=body.request_id;folder=key_path(identity);body_hash=hashlib.sha256(json.dumps(body.model_dump(),sort_keys=True,separators=(',',':')).encode()).hexdigest()
  with lock:
   if (folder/'state.json').exists():
    previous=json.loads((folder/'state.json').read_text())
    if previous['body_hash']!=body_hash:raise HTTPException(409,'Image request ID belongs to different immutable input')
    return status(identity,request)
   if not busy.acquire(blocking=False):raise HTTPException(429,'The image worker is busy',headers={'Retry-After':'1'})
   op={'state':'processing','cancel':threading.Event()};operations[identity]=op;persist(folder,{'request_id':identity,'state':'processing','body_hash':body_hash})
  try:
   metadata=await asyncio.to_thread(generator.generate,body.prompt,body.parameters,folder/'image.png',cancelled=op['cancel'].is_set)
   if op['cancel'].is_set():raise InterruptedError('Cancelled before transfer')
   (folder/'manifest.json').write_text(json.dumps(metadata));persist(folder,{'request_id':identity,'state':'completed','body_hash':body_hash});op['state']='completed';return saved(identity)
  except InterruptedError:
   persist(folder,{'request_id':identity,'state':'cancelled','body_hash':body_hash});op['state']='cancelled';return {'request_id':identity,'state':'cancelled'}
  except Exception as error:
   code=error.code if isinstance(error,ImageError) else 'IMAGE_RUNTIME_FAILED'
   persist(folder,{'request_id':identity,'state':'failed','body_hash':body_hash,'error':{'code':code,'message':'The native image worker did not produce a validated result.'}});op['state']='failed';return saved(identity)
  finally:busy.release()
 return app

def main():
 import uvicorn
 p=argparse.ArgumentParser();p.add_argument('--model-path',required=True);p.add_argument('--capability-id',default='image-flux-klein');p.add_argument('--root',required=True);p.add_argument('--port',type=int,default=18101);args=p.parse_args()
 token=Path(os.environ['TULSHE_IMAGE_TOKEN_FILE']).read_text().strip();generator=NativeImageGenerator(args.model_path,capability_id=args.capability_id,runtime_image_digest=os.environ['TULSHE_IMAGE_RUNTIME_DIGEST'])
 uvicorn.run(create_app(generator,token,args.root),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
if __name__=='__main__':main()
