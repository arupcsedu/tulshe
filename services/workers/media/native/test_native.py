import base64,hashlib,io,json,math,os,struct,tempfile,threading,time,unittest,wave
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from .validation import MediaError,settings,validate_wav
from .server import Store,create_app
from .speech import MODEL,RELEASE,CHECKPOINT
from .client import generate_speech,private_origin
DIGEST='sha256:'+'a'*64

def audio(seconds=.25):
 out=io.BytesIO()
 with wave.open(out,'wb') as f:
  f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(b''.join(struct.pack('<h',int(1000*math.sin(i/20))) for i in range(int(24000*seconds))))
 return out.getvalue()
class FakeGenerator:
 runtime_digest=DIGEST
 def __init__(self):self.calls=0;self.gate=threading.Event();self.gate.set()
 def health(self):return {'ready':True,'model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':DIGEST}
 def generate(self,prompt,parameters,path,*,cancelled):
  self.calls+=1;self.gate.wait(2)
  if cancelled():raise InterruptedError()
  data=audio();Path(path).write_bytes(data);return {**validate_wav(data),'model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':DIGEST}
def body():return {'schema_version':'1.0.0','request_id':'request1','workspace_id':'alpha','job_id':'job1','capability_id':'speech-qwen3-06b','model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':DIGEST,'prompt':'Hello','parameters':{}}
class NativeTests(unittest.TestCase):
 def test_full_pcm_decode_and_tampered_manifest(self):
  data=audio();meta=validate_wav(data);self.assertEqual(meta['duration_ms'],250)
  for bad in [data[:-1],b'bad',data[:4]+b'\0'*4+data[8:]]:
   with self.assertRaises(MediaError):validate_wav(bad)
  with self.assertRaises(MediaError):validate_wav(data,expected={**meta,'sample_rate':48000})
  with self.assertRaises(MediaError):validate_wav(audio(2),duration_seconds=1)
  silent=bytearray(data);silent[44:]=b'\0'*(len(silent)-44)
  with self.assertRaises(MediaError):validate_wav(bytes(silent))
 def test_unsupported_conditioning_and_caps(self):
  for p in [{'voice':'clone'},{'language':'bn'},{'duration_seconds':True},{'seed':-1},{'reference_audio':'http://localhost'},{'instruct':'angry'}]:
   with self.assertRaises(MediaError):settings('Hello',p)
  with self.assertRaises(MediaError):settings('x'*1001,{})
 def test_durable_same_id_once_conflict_and_scope(self):
  with tempfile.TemporaryDirectory() as tmp:
   model=FakeGenerator();store=Store(tmp,model);b=body();store.submit(b)
   for _ in range(100):
    if store.status('request1','alpha')['state']=='completed':break
    time.sleep(.005)
   for _ in range(5):self.assertEqual(store.submit(b)['state'],'completed')
   self.assertEqual(model.calls,1)
   with self.assertRaises(MediaError):store.submit({**b,'prompt':'changed'})
   with self.assertRaises(MediaError):store.status('request1','beta')
   restarted=Store(tmp,model);self.assertEqual(restarted.submit(b)['state'],'completed');self.assertEqual(model.calls,1)
   self.assertNotIn('Hello',''.join(p.read_text() for p in Path(tmp).glob('*.json')))
 def test_restart_pending_never_infers(self):
  with tempfile.TemporaryDirectory() as tmp:
   model=FakeGenerator();store=Store(tmp,model);b=body()
   store.save({'request_id':'request1','workspace_id':'alpha','state':'processing','body_hash':hashlib.sha256(json.dumps(b,sort_keys=True,separators=(',',':')).encode()).hexdigest()})
   restarted=Store(tmp,model);self.assertEqual(restarted.submit(b)['state'],'failed');self.assertEqual(model.calls,0)
 def test_private_auth_pin_and_cancel(self):
  with tempfile.TemporaryDirectory() as tmp:
   model=FakeGenerator();model.gate.clear();app=create_app(model,tmp,'s'*64)
   with TestClient(app) as client:
    self.assertEqual(client.get('/healthz').status_code,401)
    h={'Authorization':'Bearer '+'s'*64,'X-Workspace-ID':'alpha'}
    self.assertEqual(client.post('/v1/media/generate',headers=h,json={**body(),'checkpoint_digest':'wrong'}).status_code,422);self.assertEqual(model.calls,0)
    self.assertEqual(client.post('/v1/media/generate',headers=h,json=body()).status_code,202)
    self.assertEqual(client.post('/v1/media/request1/cancel',headers=h).status_code,200);model.gate.set()
    for _ in range(100):
     state=client.get('/v1/media/request1',headers=h).json()
     if state['state']=='cancelled':break
     time.sleep(.005)
    self.assertEqual(state['state'],'cancelled');self.assertNotIn('audio_base64',state)
 def test_ambiguous_post_recovers_without_second_dispatch(self):
  data=audio();meta={**validate_wav(data),'model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':DIGEST};posts=[]
  def handle(req):
   if req.url.path=='/healthz':return httpx.Response(200,json=FakeGenerator().health())
   if req.method=='POST':posts.append(req);raise httpx.ReadTimeout('lost acknowledgement')
   return httpx.Response(200,json={'state':'completed','metadata':meta,'audio_base64':base64.b64encode(data).decode()})
  with tempfile.TemporaryDirectory() as tmp:
   token=Path(tmp)/'token';token.write_text('s'*64)
   with patch.dict(os.environ,{'TULSHE_MEDIA_TOKEN_FILE':str(token)}):
    out=Path(tmp)/'out.wav';result=generate_speech('Hello',{},out,job_id='job1',workspace_id='alpha',_transport=httpx.MockTransport(handle))
   self.assertEqual(len(posts),1);self.assertEqual(out.read_bytes(),data);self.assertEqual(result['sha256'],meta['sha256'])
 def test_purge_unknown_and_late_generation_cannot_repopulate(self):
  with tempfile.TemporaryDirectory() as tmp:
   model=FakeGenerator();store=Store(tmp,model)
   self.assertTrue(store.purge('request1','alpha')['deleted'])
   with self.assertRaises(MediaError):store.submit(body())
   self.assertEqual(model.calls,0)
   class Late(FakeGenerator):
    def generate(inner,prompt,parameters,path,*,cancelled):
     inner.calls+=1;inner.gate.wait(2);Path(path).write_bytes(audio());return {**validate_wav(audio()),'model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':DIGEST}
   late=Late();late.gate.clear();store=Store(tmp,late);b={**body(),'request_id':'late'};store.submit(b)
   for _ in range(100):
    if late.calls:break
    time.sleep(.005)
   self.assertTrue(store.purge('late','alpha')['pending']);late.gate.set()
   for _ in range(100):
    if store.status('late','alpha')['state']=='cancelled':break
    time.sleep(.005)
   self.assertFalse(store.output_path('late').exists());self.assertNotIn('audio_base64',store.status('late','alpha'));self.assertEqual(late.calls,1)
 def test_private_origin_rejects_user_endpoint(self):
  for url in ['https://example.org','http://127.0.0.1:18104?x=1','http://user@127.0.0.1','http://127.0.0.1/path','http://169.254.169.254','http://localhost:bad']:
   with self.assertRaises(MediaError):private_origin(url)
if __name__=='__main__':unittest.main()
