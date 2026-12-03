"""Private exact chat tokenization; fixed JSON requires its own pinned policy."""
import argparse,hmac,json,os,stat
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field

from . import fixed_json, fixed_tools
from .text_parsing import strict_json

MAX_FIXED_REQUEST_BYTES=262144


class FixedBodyLimit:
 """Bound the complete JSON request before FastAPI/Pydantic parses it."""
 def __init__(self,app):self.app=app
 async def __call__(self,scope,receive,send):
  if scope['type']!='http' or scope.get('path') not in {'/tokenize/fixed-json','/tokenize/fixed-tool'}:
   await self.app(scope,receive,send);return
  payload=bytearray()
  while True:
   message=await receive()
   if message['type']=='http.disconnect':return
   if message['type']!='http.request':continue
   payload.extend(message.get('body',b''))
   if len(payload)>MAX_FIXED_REQUEST_BYTES:
    await JSONResponse({'detail':'Fixed JSON tokenizer request exceeds its byte bound.'},status_code=413)(scope,receive,send);return
   if not message.get('more_body'):break
  delivered=False
  async def replay():
   nonlocal delivered
   if not delivered:
    delivered=True
    return {'type':'http.request','body':bytes(payload),'more_body':False}
   return await receive()
  await self.app(scope,replay,send)


def build_app(tokenizer,token,*,model_id,context_window=10000,max_message_characters=32000,fixed_json_configuration=None,fixed_tool_configuration=None):
 """Inject an exact local tokenizer; an absent JSON profile stays unavailable."""
 app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
 app.add_middleware(FixedBodyLimit)
 class Tokenize(BaseModel):
  model_config=ConfigDict(extra='forbid',strict=True)
  model:str
  messages:list[dict[str,str]]=Field(max_length=100)
  add_generation_prompt:bool=True
  add_special_tokens:bool=False
  chat_template_kwargs:dict={}
 class FixedTokenize(BaseModel):
  model_config=ConfigDict(extra='forbid',strict=True)
  request:dict=Field(max_length=16)
  output_profile:dict=Field(max_length=32)
 class ToolTokenize(BaseModel):
  model_config=ConfigDict(extra='forbid',strict=True)
  request:dict=Field(max_length=16)
  tool_profile:dict=Field(max_length=32)
  stage:str=Field(max_length=32)
 def auth(request):
  if not hmac.compare_digest(request.headers.get('authorization',''),'Bearer '+token):raise HTTPException(401,'Private tokenizer identity required')
 def render(messages,tools=None):
  tokens=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False,**({'tools':tools} if tools is not None else {}))
  if not isinstance(tokens,list) or len(tokens)>131072 or any(type(value) is not int or value<0 for value in tokens):raise HTTPException(503,'Exact tokenizer did not return bounded token IDs')
  return tokens
 @app.get('/health')
 def health(request:Request):auth(request);return {'ready':True}
 @app.post('/tokenize')
 def tokenize(body:Tokenize,request:Request):
  auth(request)
  if body.model!=model_id or body.chat_template_kwargs!={'enable_thinking':False} or body.add_special_tokens or not body.add_generation_prompt:raise HTTPException(422,'Tokenizer request does not match the pinned profile')
  if any(set(message)!={'role','content'} or message['role'] not in {'system','user','assistant'} or len(message['content'])>max_message_characters for message in body.messages):raise HTTPException(422,'Only bounded plain text messages are supported')
  tokens=render(body.messages)
  return {'count':len(tokens),'tokens':tokens,'max_model_len':context_window}
 @app.post('/tokenize/fixed-json')
 def tokenize_fixed(body:FixedTokenize,request:Request):
  auth(request)
  if fixed_json_configuration is None:raise HTTPException(503,'The fixed JSON tokenizer profile is unavailable')
  try:
   config=fixed_json_configuration()
   messages,profile,request_hash=fixed_json.validate_tokenizer_request(body.request,config,body.output_profile)
   if config.get('model_id')!=model_id or config.get('context_window',10000)!=context_window:raise fixed_json.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
   if any(len(message['content'])>max_message_characters for message in messages):raise fixed_json.FixedJSONError('INVALID_INPUT')
   tokens=render(messages)
   fixed_json.assert_output_profile(fixed_json_configuration(),profile)
  except fixed_json.FixedJSONError as error:
   raise HTTPException(503 if error.code in {'OUTPUT_PROFILE_UNAVAILABLE','OUTPUT_PROFILE_MISMATCH','OUTPUT_PRESET_UNQUALIFIED'} else 422,'The fixed JSON tokenizer profile does not admit this exact request') from None
  except (OSError,ValueError,TypeError,KeyError,AttributeError):
   raise HTTPException(503,'The fixed JSON tokenizer configuration is unavailable') from None
  return {'count':len(tokens),'tokens':tokens,'max_model_len':context_window,'request_sha256':request_hash,'output_profile':profile}
 @app.post('/tokenize/fixed-tool')
 def tokenize_tool(body:ToolTokenize,request:Request):
  auth(request)
  if fixed_tool_configuration is None:raise HTTPException(503,'The fixed tool tokenizer profile is unavailable')
  try:
   config=fixed_tool_configuration()
   rows,profile,request_hash=fixed_tools.validate_tokenizer_request(body.request,config,body.tool_profile,body.stage)
   if config.get('model_id')!=model_id or config.get('context_window',10000)!=context_window:raise fixed_tools.FixedToolError('TOOL_PROFILE_MISMATCH')
   if any(isinstance(row.get('content'),str) and len(row['content'])>max_message_characters for row in rows):raise fixed_tools.FixedToolError('INVALID_INPUT')
   rows,tools=fixed_tools.native_template_inputs(body.stage,rows,body.request.get('tools'))
   tokens=render(rows,tools)
   fixed_tools.assert_tool_profile(fixed_tool_configuration(),profile)
  except fixed_tools.FixedToolError as error:
   raise HTTPException(503 if error.code in {'TOOL_PROFILE_UNAVAILABLE','TOOL_PROFILE_MISMATCH'} else 422,'The fixed tool tokenizer profile rejected this request') from None
  except (OSError,ValueError,TypeError,KeyError,AttributeError):raise HTTPException(503,'The fixed tool tokenizer configuration is unavailable') from None
  return {'count':len(tokens),'tokens':tokens,'max_model_len':context_window,'request_sha256':request_hash,'tool_profile':profile,'stage':body.stage}
 return app


def _fixed_configuration(path):
 if path is None:return None
 def load():
  descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  with os.fdopen(descriptor,'rb') as stream:
   info=os.fstat(stream.fileno())
   if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid!=os.getuid() or info.st_size>65536:raise ValueError('Invalid private tokenizer profile file')
   raw=stream.read(65537)
  if len(raw)>65536:raise ValueError('Tokenizer profile exceeds its byte bound')
  value=strict_json(raw.decode())
  if not isinstance(value,dict):raise ValueError('A tokenizer profile object is required')
  return value
 return load


def main():
 import uvicorn
 from transformers import AutoTokenizer
 p=argparse.ArgumentParser();p.add_argument('--model-path',required=True);p.add_argument('--port',type=int,default=18002);p.add_argument('--model-id',default='Qwen/Qwen3.5-9B');p.add_argument('--context-window',type=int,default=10000);p.add_argument('--max-message-characters',type=int,default=32000);p.add_argument('--fixed-json-config',type=Path);p.add_argument('--fixed-tool-config',type=Path);args=p.parse_args()
 tokenizer=AutoTokenizer.from_pretrained(args.model_path,local_files_only=True,trust_remote_code=False);token=Path(os.environ['TULSHE_TOKENIZER_TOKEN_FILE']).read_text().strip()
 app=build_app(tokenizer,token,model_id=args.model_id,context_window=args.context_window,
               max_message_characters=args.max_message_characters,fixed_json_configuration=_fixed_configuration(args.fixed_json_config),fixed_tool_configuration=_fixed_configuration(args.fixed_tool_config))
 if os.getenv('TULSHE_CACHE_CELL_CONFIG_FILE'):
  from .text_cache_runtime import Guard
  async def no_reset():return False
  app=Guard(app,json.loads(Path(os.environ['TULSHE_CACHE_CELL_CONFIG_FILE']).read_text()),token,Path(os.environ['TULSHE_CACHE_CONTROL_TOKEN_FILE']).read_text().strip(),no_reset)
 uvicorn.run(app,host='0.0.0.0',port=args.port,access_log=False,log_level='warning')


if __name__=='__main__':main()
