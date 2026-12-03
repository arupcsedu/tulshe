"""CPU-only authenticated parent; one bounded model child and encrypted results."""
import argparse,asyncio,base64,fcntl,hashlib,importlib,json,os,re,secrets,shutil,signal,sqlite3,stat,subprocess,sys,tempfile,threading,time
from contextlib import asynccontextmanager,contextmanager
from pathlib import Path
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from . import custody,protocol
from .profiles import NativeError,require,profile,source_digest,verify_base,packed,digest,file_sha

CHECKPOINT={'manifest.json','state.safetensors'}
ADAPTER={'adapter.json','adapter_model.safetensors'}
def _write(path,value):
 raw=packed(value);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
def _error(error):
 code=getattr(error,'code','NATIVE_OPERATION_FAILED');return code if isinstance(code,str)and re.fullmatch('[A-Z][A-Z0-9_]{0,79}',code)else'NATIVE_OPERATION_FAILED'
def _export(source,destination,names):
 source=Path(source);source=source.parent if source.is_file()else source
 bundle=protocol.pack_directory(source,allowed=names);return protocol.unpack_bundle(bundle,destination,allowed=names)
def _dispatch(module,base,work,operation,payload,guard):
 result={};exports=work/'exports';exports.mkdir(mode=0o700)
 dataset=protocol.unpack_dataset(payload['dataset'],work/'dataset')if operation!='infer'else None
 if operation=='train':
  previous=protocol.unpack_bundle(payload['checkpoint_bundle'],work/'resume',allowed=CHECKPOINT)if'checkpoint_bundle'in payload else None
  result=module.train(base,work/'training',dataset=dataset,steps=payload['steps'],resume_path=previous,rank=2,seed=42,max_wall_seconds=540,cancelled=guard)
  require(type(result)is dict and result.get('state')in{'completed','cancelled'},'PLUGIN_RESULT')
  _export(result['checkpoint_path'],exports/'checkpoint',CHECKPOINT);_export(result['adapter_path'],exports/'adapter',ADAPTER)
  result={**result,'checkpoint_path':'checkpoint/manifest.json','adapter_path':'adapter'}
 elif operation=='evaluate':
  adapter=protocol.unpack_bundle(payload['adapter_bundle'],work/'adapter',allowed=ADAPTER)
  result=module.evaluate(base,adapter,dataset,work_path=work/'evaluation',seed=42,max_wall_seconds=540,cancelled=guard)
 else:
  adapter=protocol.unpack_bundle(payload['adapter_bundle'],work/'adapter',allowed=ADAPTER)
  suffix='.png'if module.__name__.endswith('.flux')else'.wav';output=exports/('output'+suffix)
  result=module.infer(base,adapter,payload['prompt'],payload['parameters'],output_path=output,cancelled=guard,max_wall_seconds=540)
  if output.exists():
   require(not output.is_symlink()and output.stat().st_nlink==1 and output.stat().st_size<=40*1024*1024,'INFERENCE_OUTPUT')
   require(result.get('sha256')==file_sha(output)and result.get('size_bytes')==output.stat().st_size,'INFERENCE_OUTPUT')
   result={**result,'output_path':output.name}
  else:require(module.__name__.endswith('.qwen')and type(result.get('text'))is str and len(result['text'].encode())<=32768,'INFERENCE_OUTPUT')
 require(type(result)is dict and len(packed(result))<=2*1024*1024,'PLUGIN_RESULT')
 allowed={'checkpoint/'+name for name in CHECKPOINT}|{'adapter/'+name for name in ADAPTER}if operation=='train'else({'output.png'}if module.__name__.endswith('.flux')else{'output.wav'})if operation=='infer'and not module.__name__.endswith('.qwen')else set()
 return {'operation':operation,'result':result,'bundle':protocol.pack_directory(exports,allowed=allowed)}

def child(input_bytes,result_file,receipt_file):
 scope=hashlib.sha256(input_bytes).hexdigest();receipt={'scope_sha256':scope,'state':'failed','cuda_synchronized_before_exit':False}
 try:
  envelope=protocol.loads(input_bytes);require(type(envelope)is dict,'CHILD_REQUEST');p=profile(envelope['profile_id'])
  receipt['executor_digest']=envelope['executor_digest'];require(envelope['executor_digest']==source_digest(p['id']),'EXECUTOR_PINS')
  config=custody.configuration(p['id']);require(config==envelope['gpu'],'GPU_DEVICE_SCOPE')
  custody.inherited_descriptor(config,envelope['lock_fd'],protocol.b64(envelope['marker_base64'],16384))
  policies=protocol.Policies(envelope['policy_root'],Path('/run/native-public.pem').read_bytes())
  claims=envelope['claims'];work=Path(envelope['work_root']);require(work.is_dir()and not work.is_symlink(),'CHILD_SCOPE')
  def guard():
   policies.check(claims)
   if(work/'cancel').exists():return True
   return False
  require(not guard(),'CANCELLED');custody.verify_cuda(config)
  module=importlib.import_module('ml.native.'+p['module'])
  result=_dispatch(module,envelope['base'],work,envelope['operation'],envelope['payload'],guard)
  policies.check(claims);_write(result_file,result);receipt['state']=result['result'].get('state','completed')
  require(receipt['state']in{'completed','cancelled'},'PLUGIN_RESULT')
 except BaseException as error:
  receipt['state']='cancelled'if isinstance(error,(InterruptedError,KeyboardInterrupt))else'failed';receipt['error_code']=_error(error)
  import traceback
  receipt['error_class']=type(error).__name__
  receipt['frames']=[{'file':Path(frame.filename).name,'line':frame.lineno,'function':frame.name}for frame in traceback.extract_tb(error.__traceback__)[-12:]]
 finally:
  try:
   torch=sys.modules.get('torch')
   if torch is not None and torch.cuda.is_initialized():torch.cuda.synchronize()
   receipt['cuda_synchronized_before_exit']=True
  except BaseException:receipt['error_code']='GPU_SYNCHRONIZATION_FAILED'
  _write(receipt_file,receipt)

class NativeExecutor:
 def __init__(self,profile_id,base,runtime_digest,policies,*,scratch='/scratch'):
  require('torch'not in sys.modules,'PARENT_TORCH_FORBIDDEN');self.profile=profile(profile_id)
  require(re.fullmatch('sha256:[a-f0-9]{64}',runtime_digest)is not None,'RUNTIME_PIN')
  self.gpu=custody.configuration(profile_id);self.base=str(base);verify_base(base,profile_id)
  self.runtime_digest=runtime_digest;self.executor_digest=source_digest(profile_id);self.policies=policies;self.scratch=Path(scratch)
  require(self.scratch.is_dir()and not self.scratch.is_symlink(),'SCRATCH_SCOPE')
 def health(self):
  p=self.profile;blocked=custody.fenced(self.gpu['path'])
  return {'profile_id':p['id'],'model_id':p['model_id'],'upstream_revision':p['revision'],'checkpoint_digest':p['checkpoint_digest'],
   'runtime_image_digest':self.runtime_digest,'executor_digest':self.executor_digest,'ready':not blocked,'device_fenced':blocked,'resident_model_loads':0}
 def run(self,body,claims,cancel):
  process=None;owner=None;receipt={};reaped=False;forced=False;scope=None;started=time.monotonic();writer=None
  with tempfile.TemporaryDirectory(prefix='native-',dir=self.scratch)as folder:
   work=Path(folder);work.chmod(0o700);result_file=work/'result.json';receipt_file=work/'receipt.json'
   def drained():return reaped and receipt.get('scope_sha256')==scope and receipt.get('executor_digest')==self.executor_digest and receipt.get('cuda_synchronized_before_exit')is True
   with custody.owned_lock(self.gpu['path'],drained,cancelled=cancel.is_set,metadata={'profile_id':self.profile['id'],'gpu_uuid':self.gpu['uuid']})as(fd,marker):
    try:
     self.policies.check(claims)
     if cancel.is_set():raise InterruptedError('Cancelled before native child dispatch')
     envelope={'profile_id':self.profile['id'],'operation':body['operation'],'payload':body['payload'],'claims':claims,
      'base':self.base,'work_root':str(work),'policy_root':str(self.policies.root),'gpu':self.gpu,'lock_fd':fd,
      'marker_base64':base64.b64encode(marker).decode(),'executor_digest':self.executor_digest}
     raw=packed(envelope);require(len(raw)<=protocol.MAX_BYTES,'BODY_LIMIT');scope=hashlib.sha256(raw).hexdigest()
     env={**os.environ,'TULSHE_NATIVE_LOCK_FD':str(fd),'CUDA_VISIBLE_DEVICES':'0','CUBLAS_WORKSPACE_CONFIG':':4096:8',
      'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','PYTHONDONTWRITEBYTECODE':'1'}
     process=subprocess.Popen([sys.executable,'-B','-m','ml.native.worker','--child','--result',str(result_file),'--receipt',str(receipt_file)],
      stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,close_fds=True,pass_fds=(fd,),env=env)
     owner=custody.identity(process)
     def send():
      try:process.stdin.write(raw);process.stdin.close()
      except (BrokenPipeError,OSError,ValueError):pass
     writer=threading.Thread(target=send,daemon=True);writer.start();marked=None
     while process.poll()is None:
      elapsed=time.monotonic()-started
      try:self.policies.check(claims)
      except NativeError:cancel.set()
      if cancel.is_set()or elapsed>=self.profile['max_execution_seconds']-30:
       if marked is None:(work/'cancel').touch(mode=0o600);marked=time.monotonic()
       if time.monotonic()-marked>3:custody.signal_owned(process,owner,signal.SIGINT)
      if elapsed>=self.profile['max_execution_seconds']-5:
       forced=True;custody.signal_owned(process,owner,signal.SIGKILL);break
      time.sleep(.05)
     process.wait(timeout=5);reaped=True
    finally:
     if process is not None and process.poll()is None:
      forced=True
      try:custody.signal_owned(process,owner,signal.SIGKILL)
      finally:
       try:process.wait(timeout=5);reaped=True
       except subprocess.TimeoutExpired:pass
     if writer:writer.join(timeout=1)
     if receipt_file.is_file()and not receipt_file.is_symlink():
      receipt=protocol.loads(receipt_file.read_bytes(),16384)
      if receipt.get('state')=='failed':print(json.dumps({key:receipt.get(key)for key in('error_code','error_class','frames')}),file=sys.stderr,flush=True)
     if process is None:reaped=True;scope='not-started';receipt={'scope_sha256':scope,'executor_digest':self.executor_digest,'cuda_synchronized_before_exit':True}
    require(not forced,'CHILD_FORCED');require(drained(),'CHILD_CUDA_DRAIN_UNCONFIRMED');self.policies.check(claims)
    require(process is not None and process.returncode==0,'CHILD_EXIT_FAILED')
    require(receipt.get('state')in{'completed','cancelled'},receipt.get('error_code','NATIVE_OPERATION_FAILED'))
    if receipt['state']=='cancelled'and not result_file.exists():raise InterruptedError('Child cancelled without an exportable checkpoint')
    require(result_file.is_file()and not result_file.is_symlink(),'CHILD_RESULT_MISSING');value=protocol.loads(result_file.read_bytes())
    require(value.get('operation')==body['operation']and type(value.get('result'))is dict and type(value.get('bundle'))is dict,'CHILD_RESULT')
    if cancel.is_set()and body['operation']!='train':raise InterruptedError('Inference cancelled')
    return value,receipt['state']

class Store:
 def __init__(self,root,executor,policies):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700);require(not self.root.is_symlink(),'STORE_SCOPE')
  self.executor=executor;self.policies=policies;self.lock=threading.RLock();self.active={};self.path=self.root/'attempts.sqlite'
  require(not self.path.is_symlink(),'STORE_SCOPE')
  with self.db()as conn:
   conn.execute('CREATE TABLE IF NOT EXISTS attempts(workspace TEXT,id TEXT,profile TEXT,operation TEXT,body_hash TEXT,state TEXT,metadata TEXT,ciphertext TEXT,purged INTEGER,cancelled INTEGER,PRIMARY KEY(workspace,id))')
   conn.execute("UPDATE attempts SET state='failed',ciphertext=NULL WHERE state IN ('queued','processing')")
  self.path.chmod(0o600)
 @contextmanager
 def db(self):
  conn=sqlite3.connect(self.path,timeout=5);conn.row_factory=sqlite3.Row;conn.execute('PRAGMA secure_delete=ON')
  try:
   with conn:yield conn
  finally:conn.close()
 def _get(self,workspace,ident):
  require(protocol.ident(workspace)and protocol.ident(ident),'REQUEST_SCOPE')
  with self.db()as conn:row=conn.execute('SELECT * FROM attempts WHERE workspace=?AND id=?',(workspace,ident)).fetchone()
  require(row is not None,'NOT_FOUND');return dict(row)
 def status(self,workspace,ident):
  with self.lock:
   row=self._get(workspace,ident);metadata=protocol.loads(row['metadata']);cipher=None if row['purged']else row['ciphertext']
   if cipher:
    claims=protocol.verify_authorization(protocol.loads(self.policies.path(workspace,metadata['subject_id']).read_bytes(),16384),self.policies.key)
    require(claims['allowed'],'POLICY_DENIED');require(claims['epoch']==metadata['policy_epoch']and claims['request_sha256']==row['body_hash'],'POLICY_CHANGED');self.policies.check(claims)
   return {'request_id':row['id'],'state':row['state'],'metadata':metadata,'encrypted_result_base64':cipher,'purged':bool(row['purged']),
    'error_code':metadata.get('error_code','WORKER_RESTART_OR_OPERATION_FAILED')if row['state']=='failed'else None}
 def submit(self,body):
  info=self.executor.health();claims,checksum,key=protocol.validate_request(body,info['profile_id'],info['runtime_image_digest'],info['executor_digest'],self.policies.key)
  workspace=body['workspace_id'];ident=body['request_id']
  with self.lock:
   with self.db()as conn:
    old=conn.execute('SELECT * FROM attempts WHERE workspace=?AND id=?',(workspace,ident)).fetchone()
    if old:
     require(not old['purged'],'ATTEMPT_PURGED');require(old['body_hash']==checksum,'IDEMPOTENCY_CONFLICT');self.policies.check(claims);return self.status(workspace,ident)
    require(not self.active,'EXECUTOR_BUSY');require(info['ready']is True,'GPU_DEVICE_FENCED')
    self.policies.apply(body['authorization']);self.policies.check(claims)
    metadata={k:body[k]for k in('request_id','workspace_id','profile_id','operation','runtime_image_digest','executor_digest')};metadata.update(subject_id=claims['subject_id'],policy_epoch=claims['epoch'])
    conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(workspace,ident,body['profile_id'],body['operation'],checksum,'queued',packed(metadata).decode(),None,0,0))
   event=threading.Event();self.active[(workspace,ident)]=event
   threading.Thread(target=self._run,args=(body,claims,key,event),daemon=True).start();return self.status(workspace,ident)
 def _run(self,body,claims,key,event):
  workspace=body['workspace_id'];ident=body['request_id'];cipher=None;state='failed';error_code=None
  try:
   with self.db()as conn:conn.execute("UPDATE attempts SET state='processing' WHERE workspace=?AND id=?AND purged=0",(workspace,ident))
   if event.is_set():raise InterruptedError('Cancelled before native dispatch')
   self.policies.check(claims);value,state=self.executor.run(body,claims,event);self.policies.check(claims)
   require(state in{'completed','cancelled'},'PLUGIN_RESULT');cipher=protocol.encrypt_result(value,key,workspace,ident,body['profile_id'])
  except BaseException as error:state='cancelled'if isinstance(error,InterruptedError)else'failed';error_code=_error(error)
  finally:
   with self.lock:
    row=self._get(workspace,ident);metadata=protocol.loads(row['metadata'])
    with self.policies.locked():
     if cipher:
      try:self.policies.check(claims)
      except NativeError as error:state='failed';cipher=None;error_code=_error(error)
     if row['purged']:state='purged';cipher=None
     elif row['cancelled']and body['operation']!='train':state='cancelled';cipher=None
     if error_code:metadata['error_code']=error_code
     if cipher:metadata['encrypted_blob_sha256']=hashlib.sha256(base64.b64decode(cipher)).hexdigest()
     with self.db()as conn:conn.execute('UPDATE attempts SET state=?,metadata=?,ciphertext=?WHERE workspace=?AND id=?',(state,packed(metadata).decode(),cipher,workspace,ident))
    self.active.pop((workspace,ident),None)
 def purge(self,workspace,ident):
  require(protocol.ident(workspace)and protocol.ident(ident),'REQUEST_SCOPE')
  with self.lock:
   with self.db()as conn:
    row=conn.execute('SELECT id FROM attempts WHERE workspace=?AND id=?',(workspace,ident)).fetchone()
    if row:conn.execute("UPDATE attempts SET state='purged',ciphertext=NULL,purged=1,cancelled=1 WHERE workspace=?AND id=?",(workspace,ident))
    else:conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(workspace,ident,self.executor.health()['profile_id'],'purge','purged-before-dispatch','purged','{}',None,1,1))
   event=self.active.get((workspace,ident))
   if event:event.set()
   return {'request_id':ident,'purged':True,'pending':event is not None}
 def cancel(self,workspace,ident):
  with self.lock:
   self._get(workspace,ident)
   with self.db()as conn:conn.execute('UPDATE attempts SET cancelled=1 WHERE workspace=?AND id=?',(workspace,ident))
   event=self.active.get((workspace,ident))
   if event:event.set()
   return {'request_id':ident,'cancelled':True,'pending':event is not None}

def create_app(executor,root,token,policies):
 require(type(token)is str and len(token)>=32,'SERVICE_TOKEN');root=Path(root);root.mkdir(parents=True,exist_ok=True,mode=0o700)
 fd=os.open(root/'.owner.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
 try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:os.close(fd);raise NativeError('STORE_OWNED')from None
 try:store=Store(root,executor,policies)
 except BaseException:os.close(fd);raise
 @asynccontextmanager
 async def lifespan(app):
  try:yield
  finally:
   for event in list(store.active.values()):event.set()
   until=time.monotonic()+10
   while store.active and time.monotonic()<until:await asyncio.sleep(.02)
   if not store.active:os.close(fd)
 app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
 @app.middleware('http')
 async def auth(request,call_next):
  if not secrets.compare_digest(request.headers.get('authorization',''),'Bearer '+token):return JSONResponse({'error':{'code':'UNAUTHORIZED'}},status_code=401)
  return await call_next(request)
 @app.exception_handler(NativeError)
 async def failed(request,error):return JSONResponse({'error':{'code':error.code}},status_code=404 if error.code=='NOT_FOUND'else 409 if error.code in{'IDEMPOTENCY_CONFLICT','ATTEMPT_PURGED','EXECUTOR_BUSY','POLICY_EPOCH','POLICY_DENIED'}else 422)
 async def body(request,limit=protocol.MAX_BYTES):
  captured=bytearray()
  async for part in request.stream():
   captured.extend(part);require(len(captured)<=limit,'BODY_LIMIT')
  return protocol.loads(captured,limit)
 @app.get('/healthz')
 def health():return executor.health()
 @app.post('/v1/policies')
 async def policy(request:Request):
  value=policies.apply(await body(request,16384));return {'subject_id':value['subject_id'],'epoch':value['epoch'],'allowed':value['allowed']}
 @app.post('/v1/native/operations',status_code=202)
 async def operation(request:Request):
  value=await body(request);require(type(value)is dict and value.get('workspace_id')==request.headers.get('x-workspace-id'),'REQUEST_SCOPE');return store.submit(value)
 @app.get('/v1/native/{ident}')
 def status(ident:str,request:Request):return store.status(request.headers.get('x-workspace-id',''),ident)
 @app.delete('/v1/native/{ident}')
 def purge(ident:str,request:Request):return store.purge(request.headers.get('x-workspace-id',''),ident)
 @app.post('/v1/native/{ident}/cancel')
 def cancel(ident:str,request:Request):return store.cancel(request.headers.get('x-workspace-id',''),ident)
 app.state.store=store;return app

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--child',action='store_true');parser.add_argument('--result');parser.add_argument('--receipt')
 parser.add_argument('--profile-id');parser.add_argument('--base');parser.add_argument('--root');parser.add_argument('--port',type=int);args=parser.parse_args()
 if args.child:
  child(sys.stdin.buffer.read(protocol.MAX_BYTES+1),Path(args.result),Path(args.receipt));return
 p=profile(args.profile_id);require(args.base=='/models'and args.root=='/runtime'and args.port==p['port'],'RUNTIME_SCOPE')
 policies=protocol.Policies('/runtime/policies',Path('/run/native-public.pem').read_bytes())
 executor=NativeExecutor(p['id'],args.base,os.environ['TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST'],policies)
 import uvicorn
 uvicorn.run(create_app(executor,Path(args.root)/'attempts',Path('/run/native.token').read_text().strip(),policies),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
if __name__=='__main__':main()
