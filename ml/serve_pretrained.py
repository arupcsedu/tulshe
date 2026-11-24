"""Private warmed CPU cell for one signed LoRA release; no registry write key."""
import argparse,base64,hashlib,hmac,json,os,sqlite3,threading,time,re
from .serving_http import BoundedHandler,BoundedHTTPServer,CellBusy,InputTimeout,source_hashes
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from .pipeline import packed,file_digest,TrainingError,digest
from .pretrained import MODEL,BASE_DIGEST,snapshot

class Cell:
    def __init__(self,base,release,public_key,token_file,state_dir):
        self.token=Path(token_file).read_text().strip()
        if len(self.token)<32:raise ValueError('Private cell credential is required')
        signed=json.loads((Path(release)/'manifest.json').read_text());self.manifest=signed['manifest']
        public=serialization.load_pem_public_key(Path(public_key).read_bytes());public.verify(base64.b64decode(signed['signature'],validate=True),packed(self.manifest))
        runtime_digest=digest(source_hashes(Path(__file__).parent))
        if self.manifest.get('runtime_code_digest')!=runtime_digest:raise TrainingError('CORRUPT_ARTIFACT','Serving code differs from the signed release')
        if self.manifest['model_id']!=MODEL or self.manifest['base_checkpoint_digest']!=BASE_DIGEST or file_digest(Path(release)/'adapter.safetensors')!=self.manifest['adapter_sha256']:raise TrainingError('CORRUPT_ARTIFACT','Warm release artifact pin mismatch')
        import torch
        from transformers import AutoTokenizer,AutoModelForCausalLM
        from safetensors.torch import load_file
        snapshot(base);torch.set_num_threads(2);torch.manual_seed(31)
        self.tokenizer=AutoTokenizer.from_pretrained(base,local_files_only=True,trust_remote_code=False)
        self.model=AutoModelForCausalLM.from_pretrained(base,local_files_only=True,trust_remote_code=False,dtype=torch.float32,attn_implementation='eager')
        rank=self.manifest['rank'];state=load_file(str(Path(release)/'adapter.safetensors'),device='cpu');seen=set()
        class LoRALinear(torch.nn.Module):
            def __init__(self,linear,name):
                super().__init__();self.base=linear
                a=state[name+'.lora_A'];b=state[name+'.lora_B'];seen.update([name+'.lora_A',name+'.lora_B'])
                if a.shape!=(rank,linear.in_features) or b.shape!=(linear.out_features,rank) or not torch.isfinite(a).all() or not torch.isfinite(b).all():raise ValueError('Adapter tensor shape or values differ')
                self.lora_A=torch.nn.Parameter(a,requires_grad=False);self.lora_B=torch.nn.Parameter(b,requires_grad=False)
            def forward(self,value):return self.base(value)+(value@self.lora_A.T)@self.lora_B.T
        for name in self.manifest['targets']:
            parent,_,leaf=name.rpartition('.');linear=self.model.get_submodule(name)
            if not isinstance(linear,torch.nn.Linear):raise ValueError('Adapter target is not a linear projection')
            setattr(self.model.get_submodule(parent),leaf,LoRALinear(linear,name))
        if set(state)!=seen:raise ValueError('Unexpected adapter tensors are not executable')
        self.model.eval();self.lock=threading.Lock();self.db_path=Path(state_dir)/'attempts.sqlite';self.db_path.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(self.db_path) as db:db.execute('CREATE TABLE IF NOT EXISTS attempts(request_id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,body_hash TEXT NOT NULL,state TEXT NOT NULL,response TEXT,created_at REAL NOT NULL)')
        # Warm with only a fixed public synthetic string; no app funds/provider.
        with torch.no_grad():self.model(input_ids=self.tokenizer('Warm local model.',return_tensors='pt')['input_ids'],use_cache=False)
    def generate(self,body):
        import torch
        allowed={'request_id','workspace_id','job_id','release_id','checkpoint_digest','prompt','parameters'}
        if not isinstance(body,dict) or set(body)-allowed:raise ValueError('Unsupported private envelope')
        if body.get('release_id')!=self.manifest['release_id'] or body.get('checkpoint_digest')!=self.manifest['checkpoint_digest']:raise ValueError('Release pin changed')
        prompt=body.get('prompt');parameters=body.get('parameters',{});maximum=parameters.get('max_output_tokens',64)
        if not isinstance(prompt,str) or not 1<=len(prompt.encode())<=896 or set(parameters)-{'max_output_tokens'} or isinstance(maximum,bool) or not isinstance(maximum,int) or not 1<=maximum<=128:raise ValueError('Input exceeds the admitted plain-text envelope')
        for key in ('request_id','workspace_id','job_id'):
            if not isinstance(body.get(key),str) or not 1<=len(body[key])<=160:raise ValueError('Invalid scoped immutable identifier')
        fingerprint=hashlib.sha256(packed(body)).hexdigest()
        with self.lock:
            with sqlite3.connect(self.db_path) as db:
                old=db.execute('SELECT workspace_id,body_hash,state,response FROM attempts WHERE request_id=?',(body['request_id'],)).fetchone()
                if old:
                    if old[:2]!=(body['workspace_id'],fingerprint):raise ValueError('Attempt identity conflict')
                    if old[2]!='completed':raise ValueError('An incomplete recorded inference is never silently repeated')
                    return json.loads(old[3])
                db.execute("INSERT INTO attempts VALUES(?,?,?,'dispatching',NULL,?)",(body['request_id'],body['workspace_id'],fingerprint,time.time()))
            started=time.monotonic();encoded=self.tokenizer(prompt,return_tensors='pt',add_special_tokens=False)['input_ids']
            if encoded.shape[1]>1024:raise ValueError('Exact input token cap exceeded')
            with torch.no_grad():generated=self.model.generate(input_ids=encoded,max_new_tokens=maximum,do_sample=False,pad_token_id=self.tokenizer.eos_token_id,use_cache=True)
            output=generated[0,encoded.shape[1]:];text=self.tokenizer.decode(output,skip_special_tokens=True)
            result={'request_id':body['request_id'],'state':'completed','text':text,'usage':{'input_tokens':encoded.shape[1],'output_tokens':len(output),'total_tokens':encoded.shape[1]+len(output)},'completion_seconds':time.monotonic()-started,'provenance':{'environment_profile':'cpu-pretrained-staging','synthetic':False,'engine':'transformers-cpu-lora','model_id':MODEL,'release_id':self.manifest['release_id'],'checkpoint_digest':self.manifest['checkpoint_digest'],'adapter_sha256':self.manifest['adapter_sha256'],'base_checkpoint_digest':BASE_DIGEST,'runtime_image_digest':self.manifest['runtime_image_digest'],'runtime_code_digest':self.manifest.get('runtime_code_digest'),'qualified':False}}
            with sqlite3.connect(self.db_path) as db:db.execute("UPDATE attempts SET state='completed',response=? WHERE request_id=?",(json.dumps(result),body['request_id']))
            return result
    def purge(self,request_id,workspace_id):
        if not re.fullmatch(r'[A-Za-z0-9_:.\-]{1,160}',request_id or '') or not 1<=len(workspace_id)<=160:raise ValueError('Invalid scoped request identity')
        with self.lock,sqlite3.connect(self.db_path) as db:
            db.execute('PRAGMA secure_delete=ON')
            row=db.execute('SELECT workspace_id FROM attempts WHERE request_id=?',(request_id,)).fetchone()
            if row and row[0]!=workspace_id:raise ValueError('Attempt belongs to another workspace')
            if row:db.execute("UPDATE attempts SET state='purged',response=NULL WHERE request_id=?",(request_id,))
            else:db.execute("INSERT INTO attempts VALUES(?,?,?,'purged',NULL,?)",(request_id,workspace_id,'purged-before-dispatch',time.time()))
        return {'purged':True,'request_id':request_id}

def build_server(cell,port,*,host='0.0.0.0',policy=None):
    class Handler(BoundedHandler):
        def log_message(self,*args):pass
        def send_json(self,status,value):
            raw=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(raw)
        def authorized(self):return hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+cell.token)
        def do_GET(self):
            if not self.authorized():return self.send_json(401,{'error':'private_service_auth'})
            if self.path!='/healthz':return self.send_json(404,{'error':'not_found'})
            return self.send_json(200,{'ready':True,**{key:cell.manifest[key] for key in ('model_id','release_id','adapter_sha256','checkpoint_digest')},'runtime_code_digest':cell.manifest.get('runtime_code_digest')})
        def do_POST(self):
            if not self.authorized():return self.send_json(401,{'error':'private_service_auth'})
            if self.path!='/generate':return self.send_json(404,{'error':'not_found'})
            try:
                body=json.loads(self.read_body());result=self.call_cell(cell.generate,body)
                return self.send_json(200,result)
            except CellBusy:return self.send_json(429,{'error':'cell_busy'})
            except InputTimeout:return self.send_json(408,{'error':'request_timeout'})
            except Exception:return self.send_json(422,{'error':'invalid_or_recorded_inference'})
        def do_DELETE(self):
            if not self.authorized():return self.send_json(401,{'error':'private_service_auth'})
            if not self.path.startswith('/v1/attempts/'):return self.send_json(404,{'error':'not_found'})
            try:return self.send_json(200,self.call_cell(cell.purge,self.path.removeprefix('/v1/attempts/'),self.headers.get('X-Workspace-ID','')))
            except CellBusy:return self.send_json(429,{'error':'cell_busy'})
            except Exception:return self.send_json(404,{'error':'attempt_unavailable'})
    return BoundedHTTPServer((host,port),Handler,policy=policy)

def serve(cell,port):
    with build_server(cell,port) as server:server.serve_forever()
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--base',required=True);parser.add_argument('--release',required=True);parser.add_argument('--public-key',required=True);parser.add_argument('--token-file',required=True);parser.add_argument('--state',required=True);parser.add_argument('--port',type=int,default=18200);a=parser.parse_args()
    serve(Cell(a.base,a.release,a.public_key,a.token_file,a.state),a.port)
