"""Bounded private service calls without host ML dependencies or implicit retries."""
import base64,math,os,re,time
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from .pins import RELEASE,ASR_RELEASE,MODELS,TOKENIZERS,ADAPTER_DIGEST
from .runtime import RetrievalError,texts

def origin():
 value=os.getenv('TULSHE_RETRIEVAL_URL','http://127.0.0.1:18120').rstrip('/');part=urlsplit(value)
 if part.scheme!='http' or part.hostname not in {'127.0.0.1','localhost','retrieval-worker','retrieval-worker.internal'} or part.path or part.username or part.password or part.query or part.fragment:raise RetrievalError('PRIVATE_ORIGIN','Only the approved private retrieval origin is allowed')
 return value
def service_token():
 path=Path(os.getenv('TULSHE_RETRIEVAL_TOKEN_FILE',str(Path(__file__).resolve().parents[3]/'.data/retrieval-runtime.token')))
 return path.read_text().strip() if path.is_file() else ''
def status():
 try:
  token=service_token()
  if len(token)<32:return {}
  with httpx.Client(timeout=.35,trust_env=False,follow_redirects=False) as client:r=client.get(origin()+'/healthz',headers={'Authorization':'Bearer '+token})
  data=r.json()
  if r.status_code==200 and data.get('ready') is True and data.get('release_id')==RELEASE and data.get('adapter_digest')==ADAPTER_DIGEST and data.get('embedding_digest')==MODELS['embedding']['checkpoint_digest'] and data.get('reranker_digest')==MODELS['reranker']['checkpoint_digest'] and data.get('embedding_tokenizer_digest')==TOKENIZERS['embedding'] and data.get('reranker_tokenizer_digest')==TOKENIZERS['reranker']:return data
 except Exception:pass
 return {}
def _request_once(path,body,workspace,request_id,*,cancelled=lambda:False,_transport=None):
 if not isinstance(workspace,str) or not 1<=len(workspace)<=160 or not isinstance(request_id,str) or not 1<=len(request_id)<=200:raise RetrievalError('SCOPE_MISMATCH','A bounded trusted workspace/request identity is required')
 token=service_token()
 if len(token)<32:raise RetrievalError('SERVICE_AUTH_REQUIRED','The retrieval workload credential is unavailable')
 if cancelled():raise InterruptedError('Retrieval cancelled before dispatch')
 body={'workspace_id':workspace,'request_id':request_id,**body}
 with httpx.Client(timeout=httpx.Timeout(180,connect=2),trust_env=False,follow_redirects=False,transport=_transport) as client:
  with client.stream('POST',origin()+path,headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace},json=body) as response:
   raw=bytearray()
   for chunk in response.iter_bytes():
    if cancelled():raise InterruptedError('Retrieval cancelled during transfer')
    raw.extend(chunk)
    if len(raw)>2*1024*1024:raise RetrievalError('RESPONSE_LIMIT','The retrieval response exceeds its admitted byte cap')
   if response.status_code!=200:raise RetrievalError('RETRIEVAL_FAILED','The private retrieval call did not complete; no automatic retry was made')
   try:result=__import__('json').loads(raw)
   except ValueError:raise RetrievalError('INVALID_RESPONSE','The retrieval result is not JSON') from None
 if not isinstance(result,dict) or result.get('request_id')!=request_id:raise RetrievalError('SCOPE_MISMATCH','The retrieval result does not match this request')
 expected=ASR_RELEASE if path=='/v1/transcribe' else RELEASE
 if not isinstance(result.get('provenance'),dict) or result['provenance'].get('release_id')!=expected:raise RetrievalError('RELEASE_MISMATCH','The retrieval result changed release')
 if result['provenance'].get('adapter_digest')!=ADAPTER_DIGEST:raise RetrievalError('RELEASE_MISMATCH','The retrieval adapter code changed')
 if path!='/v1/transcribe':
  for key,profile in [('embedding_digest','embedding'),('reranker_digest','reranker')]:
   if result['provenance'].get(key)!=MODELS[profile]['checkpoint_digest']:raise RetrievalError('RELEASE_MISMATCH','The retrieval model checkpoint changed')
 if cancelled():raise InterruptedError('Retrieval cancelled before publication')
 return result
def _request(*args,**kwargs):
 try:return _request_once(*args,**kwargs)
 except httpx.HTTPError:raise RetrievalError('RETRIEVAL_UNAVAILABLE','The bounded private retrieval request did not complete; no automatic retry') from None
def _usage(result,kind,count):
 usage=result.get('usage')
 if not isinstance(usage,dict) or type(usage.get('input_tokens')) is not int or not count<=usage['input_tokens']<=count*2048 or type(usage.get(kind)) is not int or usage[kind]!=count:raise RetrievalError('INVALID_USAGE','Authoritative retrieval usage does not match its admitted inputs')
def embed(values,*,workspace_id,request_id,query=False,cancelled=lambda:False,_transport=None):
 texts(values)
 result=_request('/v1/embed',{'release_id':RELEASE,'texts':values,'query':query},workspace_id,request_id,cancelled=cancelled,_transport=_transport)
 vectors=result.get('vectors')
 if not isinstance(vectors,list) or len(vectors)!=len(values) or any(not isinstance(v,list) or len(v)!=1024 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in v) or not .999<=sum(x*x for x in v)<=1.001 for v in vectors):raise RetrievalError('INVALID_EMBEDDING','The returned vectors are not finite unit1024-dimensional embeddings')
 _usage(result,'inputs',len(values))
 return result
def rerank(query,documents,*,workspace_id,request_id,cancelled=lambda:False,_transport=None):
 texts([query],maximum=1);texts(documents)
 result=_request('/v1/rerank',{'release_id':RELEASE,'query':query,'documents':documents},workspace_id,request_id,cancelled=cancelled,_transport=_transport)
 scores=result.get('scores')
 if not isinstance(scores,list) or len(scores)!=len(documents) or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or not 0<=x<=1 for x in scores):raise RetrievalError('INVALID_SCORE','The returned reranker scores are invalid')
 _usage(result,'pairs',len(documents))
 return result
def transcribe(wav_bytes,*,workspace_id,request_id,cancelled=lambda:False,_transport=None):
 if not isinstance(wav_bytes,bytes) or not 44<len(wav_bytes)<=960100:raise RetrievalError('INVALID_AUDIO','Choose at most30seconds of mono16kHzPCM16 WAV')
 result=_request('/v1/transcribe',{'release_id':ASR_RELEASE,'audio_base64':base64.b64encode(wav_bytes).decode()},workspace_id,request_id,cancelled=cancelled,_transport=_transport)
 if not isinstance(result.get('text'),str) or len(result['text'].encode())>16384 or result['provenance'].get('checkpoint_digest')!=MODELS['asr']['checkpoint_digest']:raise RetrievalError('INVALID_TRANSCRIPT','The transcript or ASR provenance is invalid')
 return result
