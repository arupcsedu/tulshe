"""One namespace-private CPU LoRA cell with encrypted receipts and live policy."""
import argparse, base64, hashlib, hmac, json, os, re, sqlite3, tempfile, time
from datetime import datetime, timezone
from .serving_http import BoundedHandler,BoundedHTTPServer,CellBusy,InputTimeout,PRIVATE_SOURCES,source_hashes
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .pipeline import packed, digest, file_digest
from .serve_pretrained import Cell as PublicCell

CODE=list(PRIVATE_SOURCES)

def verify(public,value):
 if value.get('algorithm')!='Ed25519':raise ValueError('Private signature required')
 public.verify(base64.b64decode(value['signature'],validate=True),packed(value['manifest']));return value['manifest']
def aad(manifest):return packed({key:manifest[key] for key in ['release_id','workspace_namespace','adapter_sha256']})
def pairs(items):
 result={}
 for key,value in items:
  if key in result:raise ValueError('Duplicate field')
  result[key]=value
 return result

class Cell(PublicCell):
 def __init__(self,base,release,public_key,token_file,state_dir,policy_dir):
  release=Path(release);self.public=serialization.load_pem_public_key(Path(public_key).read_bytes())
  signed=json.loads((release/'manifest.json').read_text());manifest=verify(self.public,signed)
  if manifest.get('workspace_namespace') in {None,'public-synthetic'}:raise ValueError('Private namespace required')
  actual=digest(source_hashes(Path(__file__).parent,private=True,closed=True))
  if manifest.get('private_runtime_code_digest')!=actual:raise ValueError('Private serving code changed')
  self.namespace=manifest['workspace_namespace'];self.release_id=manifest['release_id'];self.checkpoint=manifest['checkpoint_digest'];self.policy_dir=Path(policy_dir)
  self.policy_check()
  key=(release/'model.key').read_bytes();encrypted=(release/'adapter.encrypted').read_bytes()
  if hashlib.sha256(encrypted).hexdigest()!=manifest['adapter_ciphertext_sha256']:raise ValueError('Encrypted adapter changed')
  data=AESGCM(key).decrypt(encrypted[:12],encrypted[12:],aad(manifest))
  if hashlib.sha256(data).hexdigest()!=manifest['adapter_sha256']:raise ValueError('Private adapter bytes changed')
  # Plain adapter material exists only in container tmpfs during initialization.
  with tempfile.TemporaryDirectory(prefix='private-adapter-',dir='/tmp') as temporary:
   folder=Path(temporary);(folder/'manifest.json').write_text(json.dumps(signed))
   adapter=folder/'adapter.safetensors';adapter.write_bytes(data);adapter.chmod(0o600)
   super().__init__(base,folder,public_key,token_file,state_dir)
  self.response_key=(release/'state.key').read_bytes()
  if len(self.response_key)!=32:raise ValueError('Private state key required')
 def policy_check(self):
  value=verify(self.public,json.loads((self.policy_dir/'policy.json').read_text()))
  expiry=datetime.fromisoformat(value['expires_at'].replace('Z','+00:00'))
  if value.get('allowed') is not True or value.get('workspace_namespace')!=self.namespace or value.get('release_id')!=self.release_id or value.get('checkpoint_digest')!=self.checkpoint or expiry.tzinfo is None or expiry<=datetime.now(timezone.utc):raise ValueError('Private serving policy was withdrawn or expired')
  return value
 def seal(self,value,request_id):
  nonce=os.urandom(12);context=packed({'namespace':self.namespace,'release_id':self.release_id,'request_id':request_id})
  return base64.b64encode(nonce+AESGCM(self.response_key).encrypt(nonce,packed(value),context)).decode()
 def opened(self,value,request_id):
  raw=base64.b64decode(value,validate=True);context=packed({'namespace':self.namespace,'release_id':self.release_id,'request_id':request_id})
  return json.loads(AESGCM(self.response_key).decrypt(raw[:12],raw[12:],context))
 def generate(self,body):
  import torch
  from transformers import StoppingCriteria,StoppingCriteriaList
  self.policy_check()
  allowed={'request_id','workspace_id','job_id','release_id','checkpoint_digest','prompt','parameters'}
  if not isinstance(body,dict) or set(body)!=allowed or body.get('workspace_id')!=self.namespace or body.get('release_id')!=self.release_id or body.get('checkpoint_digest')!=self.checkpoint:raise ValueError('Private namespace or component mismatch')
  prompt=body['prompt'];parameters=body['parameters'];maximum=parameters.get('max_output_tokens',32) if isinstance(parameters,dict) else None
  if not isinstance(prompt,str) or not 1<=len(prompt.encode())<=896 or not isinstance(parameters,dict) or set(parameters)-{'max_output_tokens'} or type(maximum)is not int or not 1<=maximum<=128:raise ValueError('Private input exceeds admitted limits')
  for key in ['request_id','workspace_id','job_id']:
   if not isinstance(body[key],str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',body[key]):raise ValueError('Invalid private identity')
  fingerprint=hashlib.sha256(packed(body)).hexdigest();request_id=body['request_id']
  with self.lock:
   self.policy_check()
   with sqlite3.connect(self.db_path) as db:
    old=db.execute('SELECT workspace_id,body_hash,state,response FROM attempts WHERE request_id=?',(request_id,)).fetchone()
    if old:
     if old[:2]!=(self.namespace,fingerprint) or old[2]!='completed':raise ValueError('Private attempt cannot be replayed')
     return self.opened(old[3],request_id)
    db.execute("INSERT INTO attempts VALUES(?,?,?,'dispatching',NULL,?)",(request_id,self.namespace,fingerprint,time.time()))
   encoded=self.tokenizer(prompt,return_tensors='pt',add_special_tokens=False)['input_ids']
   if encoded.shape[1]>1024:raise ValueError('Private input token cap exceeded')
   retired=[False];cell=self
   class CurrentPolicy(StoppingCriteria):
    def __call__(self,input_ids,scores,**kwargs):
     try:cell.policy_check();return False
     except Exception:retired[0]=True;return True
   started=time.monotonic()
   with torch.no_grad():generated=self.model.generate(input_ids=encoded,max_new_tokens=maximum,do_sample=False,pad_token_id=self.tokenizer.eos_token_id,use_cache=True,stopping_criteria=StoppingCriteriaList([CurrentPolicy()]))
   self.policy_check()
   if retired[0]:raise ValueError('Private source was withdrawn during inference')
   output=generated[0,encoded.shape[1]:];text=self.tokenizer.decode(output,skip_special_tokens=True)
   result={'request_id':request_id,'state':'completed','text':text,'usage':{'input_tokens':encoded.shape[1],'output_tokens':len(output),'total_tokens':encoded.shape[1]+len(output)},'completion_seconds':time.monotonic()-started,
    'provenance':{key:self.manifest[key] for key in ['model_id','release_id','checkpoint_digest','adapter_sha256','base_checkpoint_digest','runtime_image_digest','runtime_code_digest','private_runtime_code_digest','workspace_namespace','training_dataset_digest','deployment_rights_dataset_digest','private_training_performed']}|{'environment_profile':'cpu-private-pretrained-staging','synthetic':False,'engine':'transformers-cpu-private-lora','qualified':False}}
   with sqlite3.connect(self.db_path) as db:
    changed=db.execute("UPDATE attempts SET state='completed',response=? WHERE request_id=? AND state='dispatching'",(self.seal(result,request_id),request_id))
    if changed.rowcount!=1:raise ValueError('Private attempt was erased before completion')
   return result
 def purge(self,request_id,workspace_id):
  if workspace_id!=self.namespace:raise ValueError('Private namespace mismatch')
  return super().purge(request_id,workspace_id)

def build_server(cell,port,*,host='0.0.0.0',policy=None):
 class Handler(BoundedHandler):
  def log_message(self,*args):pass
  def send_json(self,status,value):
   raw=packed(value);self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(raw)
  def authorized(self):return hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+cell.token)
  def do_GET(self):
   if not self.authorized():return self.send_json(401,{'error':'private_service_auth'})
   if self.path!='/healthz':return self.send_json(404,{'error':'not_found'})
   try:cell.policy_check()
   except Exception:return self.send_json(503,{'ready':False})
   return self.send_json(200,{'ready':True,**{key:cell.manifest[key] for key in ['model_id','release_id','workspace_namespace','checkpoint_digest','adapter_sha256','private_runtime_code_digest']}})
  def do_POST(self):
   if not self.authorized():return self.send_json(401,{'error':'private_service_auth'})
   if self.path!='/generate':return self.send_json(404,{'error':'not_found'})
   try:
    body=json.loads(self.read_body(),object_pairs_hook=pairs)
    result=self.call_cell(cell.generate,body);return self.send_json(200,result)
   except CellBusy:return self.send_json(429,{'error':'cell_busy'})
   except InputTimeout:return self.send_json(408,{'error':'request_timeout'})
   except Exception:return self.send_json(422,{'error':'private_policy_or_recorded_attempt'})
  def do_DELETE(self):
   if not self.authorized():return self.send_json(401,{'error':'private_service_auth'})
   if not self.path.startswith('/v1/attempts/'):return self.send_json(404,{'error':'not_found'})
   try:return self.send_json(200,self.call_cell(cell.purge,self.path.removeprefix('/v1/attempts/'),self.headers.get('X-Workspace-ID','')))
   except CellBusy:return self.send_json(429,{'error':'cell_busy'})
   except Exception:return self.send_json(404,{'error':'private_attempt_unavailable'})
 return BoundedHTTPServer((host,port),Handler,policy=policy)

def serve(cell,port):
 with build_server(cell,port) as server:server.serve_forever()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--release',required=True);p.add_argument('--public-key',required=True);p.add_argument('--token-file',required=True);p.add_argument('--state',required=True);p.add_argument('--policy',required=True);p.add_argument('--port',type=int,required=True);a=p.parse_args()
 serve(Cell(a.base,a.release,a.public_key,a.token_file,a.state,a.policy),a.port)
