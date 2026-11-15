"""Authenticated request-local retrieval/ASR service; never logs or caches inputs."""
import argparse,base64,hmac,io,json,threading,time,wave
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from .runtime import RetrievalRuntime,ASRRuntime,RetrievalError

def serve(runtime,asr,token,port):
 if len(token)<32:raise ValueError('A distinct private service credential is required')
 lock=threading.BoundedSemaphore(1)
 class Handler(BaseHTTPRequestHandler):
  protocol_version='HTTP/1.0'
  def setup(self):super().setup();self.connection.settimeout(15)
  def log_message(self,*args):pass
  def respond(self,status,value):
   raw=json.dumps(value,separators=(',',':')).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
  def authorized(self):return hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+token)
  def do_GET(self):
   if not self.authorized():return self.respond(401,{'error':{'code':'SERVICE_AUTH_REQUIRED'}})
   if self.path!='/healthz':return self.respond(404,{'error':{'code':'NOT_FOUND'}})
   return self.respond(200,{**runtime.health(),'asr':asr.health() if asr else {'ready':False}})
  def do_POST(self):
   if not self.authorized():return self.respond(401,{'error':{'code':'SERVICE_AUTH_REQUIRED'}})
   if not lock.acquire(blocking=False):return self.respond(429,{'error':{'code':'RETRIEVAL_BUSY'}})
   try:
    length=int(self.headers.get('Content-Length','0'))
    if not 1<=length<=2*1024*1024:raise RetrievalError('BODY_LIMIT','The private envelope exceeds its bound')
    value=json.loads(self.rfile.read(length));workspace=self.headers.get('X-Workspace-ID','')
    if not isinstance(value,dict) or not isinstance(workspace,str) or not 1<=len(workspace)<=160 or value.get('workspace_id')!=workspace or not isinstance(value.get('request_id'),str) or not 1<=len(value['request_id'])<=200:raise RetrievalError('SCOPE_MISMATCH','A trusted scoped request identity is required')
    duration=value.get('max_runtime_seconds',90)
    if type(duration) not in (int,float) or not 1<=duration<=90:raise RetrievalError('DEADLINE','Choose a bounded private runtime duration')
    value.pop('max_runtime_seconds',None);deadline=time.monotonic()+duration;expired=lambda:time.monotonic()>=deadline
    if self.path=='/v1/embed':
     if set(value)-{'workspace_id','request_id','texts','query','release_id'} or value.get('release_id')!=runtime.health()['release_id']:raise RetrievalError('RELEASE_MISMATCH','The exact retrieval release is required')
     result=runtime.embed(value.get('texts'),query=value.get('query',False),cancelled=expired)
    elif self.path=='/v1/rerank':
     if set(value)-{'workspace_id','request_id','query','documents','release_id'} or value.get('release_id')!=runtime.health()['release_id']:raise RetrievalError('RELEASE_MISMATCH','The exact retrieval release is required')
     result=runtime.rerank(value.get('query'),value.get('documents'),cancelled=expired)
    elif self.path=='/v1/transcribe' and asr:
     if set(value)-{'workspace_id','request_id','audio_base64','release_id'} or value.get('release_id')!=asr.health()['release_id']:raise RetrievalError('RELEASE_MISMATCH','The exact ASR release is required')
     encoded=value.get('audio_base64')
     if not isinstance(encoded,str) or len(encoded)>1280100:raise RetrievalError('INVALID_AUDIO','Encoded ASR input exceeds the bounded WAV envelope')
     data=base64.b64decode(encoded,validate=True)
     with wave.open(io.BytesIO(data),'rb') as audio:
      if (audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getcomptype())!=(1,2,16000,'NONE') or not 1600<=audio.getnframes()<=480000:raise RetrievalError('INVALID_AUDIO','Expected at most30seconds of mono16kHzPCM16')
      raw=audio.readframes(audio.getnframes())
      if len(raw)!=audio.getnframes()*2:raise RetrievalError('INVALID_AUDIO','WAV frames are truncated')
     import array,sys
     samples=array.array('h',raw)
     if sys.byteorder!='little':samples.byteswap()
     result=asr.transcribe([x/32768 for x in samples],cancelled=expired)
    else:return self.respond(404,{'error':{'code':'NOT_FOUND'}})
    return self.respond(200,{'request_id':value['request_id'],**result})
   except Exception as error:return self.respond(422,{'error':{'code':error.code if isinstance(error,RetrievalError) else 'INVALID_RETRIEVAL_REQUEST'}})
   finally:lock.release()
 class PrivateServer(ThreadingHTTPServer):
  def handle_error(self,request,client_address):pass
 PrivateServer(('0.0.0.0',port),Handler).serve_forever()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--embedding',required=True);p.add_argument('--reranker',required=True);p.add_argument('--asr');p.add_argument('--token-file',required=True);p.add_argument('--port',type=int,default=18120);a=p.parse_args()
 serve(RetrievalRuntime(a.embedding,a.reranker),ASRRuntime(a.asr) if a.asr else None,Path(a.token_file).read_text().strip(),a.port)
