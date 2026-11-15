"""Exact-engine cache control shim, private auth and immutable cell namespace.

The vLLM public reset route discards the engine bool in the pinned build. This
shim calls the native engine method and reports that bool instead of assuming a
200 response proves a purge. It never rebinds a cell to another workspace.
"""
import argparse,asyncio,hashlib,hmac,json,os,sys,time
from pathlib import Path

PINS=('engine','model_id','release_id','checkpoint_digest','tokenizer_digest','template_digest','image_digest','upstream_revision')
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
LOADED_CODE_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
def code_digest():return LOADED_CODE_SHA256
class Guard:
 def __init__(self,app,config,inference_token,control_token,reset):
  self.app=app;self.config=config;self.inference=inference_token;self.control=control_token;self.reset_native=reset;self.active=0;self.draining=False;self.retired=False;self.epoch=0;self.lock=asyncio.Lock();self.reset_lock=asyncio.Lock()
 def __getattr__(self,name):return getattr(self.app,name)
 def __setattr__(self,name,value):
  # SGLang attaches lifespan startup metadata after wrapping the app. Its
  # lifespan receives the original FastAPI object, so writes must reach it.
  if name in {'is_single_tokenizer_mode','server_args','warmup_thread_kwargs'} and 'app' in self.__dict__:setattr(self.app,name,value)
  else:object.__setattr__(self,name,value)
 async def reply(self,send,status,value):
  body=json.dumps(value,separators=(',',':')).encode();await send({'type':'http.response.start','status':status,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]});await send({'type':'http.response.body','body':body})
 async def __call__(self,scope,receive,send):
  if scope['type']!='http':return await self.app(scope,receive,send)
  path=scope.get('path','');headers={key.decode('latin1').lower():value.decode('latin1') for key,value in scope['headers']};auth=headers.get('authorization','')
  if path.startswith('/internal/cache/'):
   if not hmac.compare_digest(auth,'Bearer '+self.control):return await self.reply(send,401,{'error':'private_cache_control_required'})
   if path=='/internal/cache/status' and scope['method']=='GET':return await self.reply(send,200,{'cell_id':self.config['deployment_cell_id'],'workspace_namespace':self.config['workspace_namespace'],'pins_sha256':digest({key:self.config[key] for key in PINS}),'control_code_sha256':code_digest(),'state':'retired' if self.retired else 'draining' if self.draining else 'active','active':self.active,'epoch':self.epoch})
   if path=='/internal/cache/reset' and scope['method']=='POST':
    data=bytearray()
    while True:
     message=await receive()
     if message['type']=='http.disconnect':return
     data.extend(message.get('body',b''))
     if len(data)>4096:return await self.reply(send,413,{'error':'control_body_limit'})
     if not message.get('more_body'):break
    try:
     value=json.loads(data);timeout=value['timeout_seconds']
     if set(value)!={'timeout_seconds'} or type(timeout) not in {int,float} or not 0<timeout<=10:raise ValueError()
    except (ValueError,KeyError,TypeError):return await self.reply(send,422,{'error':'control_body_invalid'})
    async with self.reset_lock:
     self.draining=True;deadline=time.monotonic()+timeout
     while self.active and time.monotonic()<deadline:await asyncio.sleep(.02)
     if self.active:return await self.reply(send,409,{'reset_verified':False,'error':'active_requests'})
     try:verified=await asyncio.wait_for(self.reset_native(),max(.001,deadline-time.monotonic()))
     except Exception:return await self.reply(send,503,{'reset_verified':False,'error':'native_reset_failed'})
     if verified is not True:return await self.reply(send,503,{'reset_verified':False,'error':'native_reset_not_verified'})
     self.epoch+=1;self.retired=True
     return await self.reply(send,200,{'reset_verified':True,'retired':True,'epoch':self.epoch})
   return await self.reply(send,404,{'error':'unknown_control_method'})
  # No inference credential can access native unguarded reset/drain/admin APIs.
  if path not in {'/health','/v1/models','/v1/chat/completions','/tokenize'}:return await self.reply(send,404,{'error':'dedicated_cell_route_denied'})
  if not hmac.compare_digest(auth,'Bearer '+self.inference):return await self.reply(send,401,{'error':'private_inference_required'})
  if headers.get('x-workspace-id')!=self.config['workspace_namespace']:return await self.reply(send,403,{'error':'cache_namespace_mismatch'})
  if headers.get('x-release-id')!=self.config['release_id']:return await self.reply(send,409,{'error':'cache_release_mismatch'})
  streaming=path=='/v1/chat/completions'
  async with self.lock:
   if self.draining or self.retired:return await self.reply(send,409,{'error':'cache_cell_retired'})
   if streaming:self.active+=1
  try:return await self.app(scope,receive,send)
  finally:
   if streaming:
    async with self.lock:self.active-=1

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--engine',choices=['vllm','sglang'],required=True);parser.add_argument('--cell-config',required=True);args,flags=parser.parse_known_args();config=json.loads(Path(args.cell_config).read_text());inference=Path(os.environ['TULSHE_CACHE_INFERENCE_TOKEN_FILE']).read_text().strip();control=Path(os.environ['TULSHE_CACHE_CONTROL_TOKEN_FILE']).read_text().strip()
 if min(len(inference),len(control))<32 or inference==control or config['engine']!=args.engine:raise ValueError('Dedicated cache identity is invalid')
 from .text_runtime_entry import Redacted
 for secret in [inference,control]:sys.stdout=Redacted(sys.stdout,secret);sys.stderr=Redacted(sys.stderr,secret)
 if args.engine=='vllm':
  if '--enable-prompt-tokens-details' not in flags:raise ValueError('Dedicated vLLM requires explicit cache usage reporting')
  if any(flag in flags for flag in ['--api-server-count','--data-parallel-size','--data-parallel-size-local','--headless']):raise ValueError('Dedicated cache requires one guarded frontend')
  import uvloop
  from vllm.entrypoints.openai import api_server as server
  original=server.build_app
  def build(*values,**kwargs):
   app=original(*values,**kwargs)
   async def reset():return await app.state.engine_client.reset_prefix_cache(reset_running_requests=False,reset_connector=False)
   return Guard(app,config,inference,control,reset)
  server.build_app=build;server.cli_env_setup();argument_parser=server.make_arg_parser(server.FlexibleArgumentParser());options=argument_parser.parse_args([*flags,'--api-key',inference]);server.validate_parsed_serve_args(options);uvloop.run(server.run_server(options))
 else:
  if '--enable-cache-report' not in flags:raise ValueError('Dedicated SGLang requires explicit cache usage reporting')
  if '--tokenizer-worker-num' not in flags or flags[flags.index('--tokenizer-worker-num')+1]!='1' or any(flag in flags for flag in ['--grpc-mode','--encoder-only','--tokenizer-only','--dp-size','--data-parallel-size']):raise ValueError('Dedicated cache requires one guarded frontend')
  from sglang.srt.entrypoints import http_server as server
  async def reset():return (await server._global_state.tokenizer_manager.flush_cache(timeout_s=0)).success is True
  server.app=Guard(server.app,config,inference,control,reset)
  import runpy
  sys.argv=['sglang.launch_server',*flags,'--api-key',inference];runpy.run_module('sglang.launch_server',run_name='__main__')
if __name__=='__main__':main()
