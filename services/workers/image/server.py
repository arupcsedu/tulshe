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
  if ident in {'.','..'} or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',ident):raise HTTPException(422,'Invalid operation identity')
  return root/ident
 def check_scope(ident,request):
  state=key_path(ident)/'state.json'
  if state.exists():
   scope=json.loads(state.read_text()).get('workspace_id')
   if scope and scope!=request.headers.get('x-workspace-id'):raise HTTPException(404,'Image attempt is unavailable')
 def saved(ident):
  folder=key_path(ident);state=folder/'state.json'
  if not state.exists():raise HTTPException(404,'Image operation is unavailable')
  data=json.loads(state.read_text())
  if data['state']=='completed' and not data.get('artifact_purged'):
   path=folder/'image.png';metadata=json.loads((folder/'manifest.json').read_text());validate_png(path,expected_width=metadata['width'],expected_height=metadata['height'])
   data.update(manifest=metadata,image_base64=base64.b64encode(path.read_bytes()).decode())
  return data
 def persist(folder,data):
  with lock:
   folder.mkdir(parents=True,exist_ok=True);previous=folder/'state.json'
   if previous.exists():
    old=json.loads(previous.read_text())
    for key in ['workspace_id','job_id','purge_requested','artifact_purged']:
     if key in old:data.setdefault(key,old[key])
   if data.get('purge_requested'):
    data['artifact_purged']=True;(folder/'image.png').unlink(missing_ok=True)
   temporary=folder/'state.tmp';temporary.write_text(json.dumps(data));os.replace(temporary,previous)
 @app.get('/healthz')
 def health(request:Request):auth(request);return generator.health()
 @app.get('/v1/images/{ident}')
 def status(ident:str,request:Request):
  auth(request);check_scope(ident,request)
  with lock:
   op=operations.get(ident)
   if op and op['state']=='processing':return {'request_id':ident,'state':'processing'}
  data=saved(ident)
  if data['state']=='processing':return {'request_id':ident,'state':'failed','error':{'code':'WORKER_RESTARTED','message':'The original image attempt did not finish; no duplicate generation was started.'}}
  return data
 @app.post('/v1/images/{ident}/cancel')
 def cancel(ident:str,request:Request):
  auth(request);check_scope(ident,request)
  with lock:
   op=operations.get(ident)
   if op:op['cancel'].set()
  return {'request_id':ident,'cancel_requested':True}
 @app.delete('/v1/images/{ident}')
 async def purge(ident:str,request:Request):
  auth(request);folder=key_path(ident);workspace=request.headers.get('x-workspace-id','')
  if not workspace:raise HTTPException(422,'Scoped image purge identity is required')
  try:payload=await request.json()
  except ValueError:payload={}
  with lock:
   state_path=folder/'state.json'
   if not state_path.exists():persist(folder,{'request_id':ident,'workspace_id':workspace,'state':'cancelled','body_hash':None,'purge_requested':True,'artifact_purged':True})
   data=json.loads(state_path.read_text())
   if data.get('workspace_id'):
    if data['workspace_id']!=workspace:raise HTTPException(404,'Image attempt is unavailable')
   else:
    # Legacy receipts did not record scope. Verify the original immutable
    # envelope, including its workspace, instead of trusting a claimed owner.
    try:proof=ImageRequest.model_validate(payload.get('proof',{}))
    except Exception:raise HTTPException(409,'Legacy image purge requires its immutable quote proof')
    digest=hashlib.sha256(json.dumps(proof.model_dump(),sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if proof.workspace_id!=workspace or proof.request_id!=ident or digest!=data['body_hash']:raise HTTPException(404,'Image attempt is unavailable')
    data.update(workspace_id=proof.workspace_id,job_id=proof.job_id)
   op=operations.get(ident)
   if op:op['cancel'].set()
   data.update(purge_requested=True,artifact_purged=True);persist(folder,data)
   return {'deleted':True,'pending':bool(op and op['state']=='processing'),'request_id':ident}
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
   op={'state':'processing','cancel':threading.Event()};operations[identity]=op;persist(folder,{'request_id':identity,'workspace_id':body.workspace_id,'job_id':body.job_id,'state':'processing','body_hash':body_hash})
  try:
   metadata=await asyncio.to_thread(generator.generate,body.prompt,body.parameters,folder/'image.png',cancelled=op['cancel'].is_set)
   if op['cancel'].is_set():raise InterruptedError('Cancelled before transfer')
   (folder/'manifest.json').write_text(json.dumps(metadata));persist(folder,{'request_id':identity,'state':'completed','body_hash':body_hash});op['state']='completed';return saved(identity)
  except InterruptedError:
   (folder/'image.png').unlink(missing_ok=True)
   persist(folder,{'request_id':identity,'state':'cancelled','body_hash':body_hash});op['state']='cancelled';return {'request_id':identity,'state':'cancelled'}
  except Exception as error:
   (folder/'image.png').unlink(missing_ok=True)
   code=error.code if isinstance(error,ImageError) else 'IMAGE_RUNTIME_FAILED'
   persist(folder,{'request_id':identity,'state':'failed','body_hash':body_hash,'error':{'code':code,'message':'The native image worker did not produce a validated result.'}});op['state']='failed';return saved(identity)
  finally:busy.release()
 return app

def main():
 import uvicorn
 import torch
 torch.set_num_threads(int(os.getenv('TULSHE_IMAGE_CPU_THREADS','4')));torch.set_num_interop_threads(1)
 p=argparse.ArgumentParser();p.add_argument('--model-path',required=True);p.add_argument('--capability-id',default='image-flux-klein');p.add_argument('--root',required=True);p.add_argument('--port',type=int,default=18101);args=p.parse_args()
 token=Path(os.environ['TULSHE_IMAGE_TOKEN_FILE']).read_text().strip();generator=NativeImageGenerator(args.model_path,capability_id=args.capability_id,runtime_image_digest=os.environ['TULSHE_IMAGE_RUNTIME_DIGEST'])
 uvicorn.run(create_app(generator,token,args.root),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
if __name__=='__main__':main()
