"""Private exact chat tokenizer companion for engines exposing only raw tokenize."""
import argparse,hmac,os
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field

def main():
 import uvicorn
 from transformers import AutoTokenizer
 p=argparse.ArgumentParser();p.add_argument('--model-path',required=True);p.add_argument('--port',type=int,default=18002);p.add_argument('--model-id',default='Qwen/Qwen3.5-9B');p.add_argument('--context-window',type=int,default=10000);p.add_argument('--max-message-characters',type=int,default=32000);args=p.parse_args()
 tokenizer=AutoTokenizer.from_pretrained(args.model_path,local_files_only=True,trust_remote_code=False);token=Path(os.environ['TULSHE_TOKENIZER_TOKEN_FILE']).read_text().strip()
 app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
 class Tokenize(BaseModel):
  model_config=ConfigDict(extra='forbid',strict=True)
  model:str
  messages:list[dict[str,str]]=Field(max_length=100)
  add_generation_prompt:bool=True
  add_special_tokens:bool=False
  chat_template_kwargs:dict={}
 def auth(request):
  if not hmac.compare_digest(request.headers.get('authorization',''),'Bearer '+token):raise HTTPException(401,'Private tokenizer identity required')
 @app.get('/health')
 def health(request:Request):auth(request);return {'ready':True}
 @app.post('/tokenize')
 def tokenize(body:Tokenize,request:Request):
  auth(request)
  if body.model!=args.model_id or body.chat_template_kwargs!={'enable_thinking':False} or body.add_special_tokens or not body.add_generation_prompt:raise HTTPException(422,'Tokenizer request does not match the pinned profile')
  if any(set(message)!={'role','content'} or message['role'] not in {'system','user','assistant'} or len(message['content'])>args.max_message_characters for message in body.messages):raise HTTPException(422,'Only bounded plain text messages are supported')
  tokens=tokenizer.apply_chat_template(body.messages,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
  return {'count':len(tokens),'tokens':tokens,'max_model_len':args.context_window}
 if os.getenv('TULSHE_CACHE_CELL_CONFIG_FILE'):
  import json
  from .text_cache_runtime import Guard
  async def no_reset():return False
  app=Guard(app,json.loads(Path(os.environ['TULSHE_CACHE_CELL_CONFIG_FILE']).read_text()),token,Path(os.environ['TULSHE_CACHE_CONTROL_TOKEN_FILE']).read_text().strip(),no_reset)
 uvicorn.run(app,host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
if __name__=='__main__':main()
