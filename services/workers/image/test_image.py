import base64,json,tempfile,threading,time
from pathlib import Path
import unittest
from fastapi.testclient import TestClient
from .registry import MODELS,capabilities
from .server import create_app
from .validation import ImageError,settings,synthetic_png,validate_png
TOKEN='synthetic-image-service-identity-for-tests'
class ImageTests(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def test_png_full_bounded_decode_and_expected_dimensions(self):
  path=self.root/'fixture.png';meta=synthetic_png(path,512,512)
  self.assertEqual(meta['mime_type'],'image/png');self.assertEqual(meta['color_mode'],'RGB')
  with self.assertRaises(ImageError):validate_png(path,expected_width=1024)
  raw=bytearray(path.read_bytes());raw[-5]^=1;path.write_bytes(raw)
  with self.assertRaises(ImageError):validate_png(path)
 def test_trailing_bytes_and_nonpng_fail(self):
  path=self.root/'fixture.png';synthetic_png(path)
  path.write_bytes(path.read_bytes()+b'private appended bytes')
  with self.assertRaises(ImageError):validate_png(path)
  path.write_bytes(b'not a real PNG')
  with self.assertRaises(ImageError):validate_png(path)
 def test_dimension_seed_step_and_unknown_parameter_caps(self):
  model=MODELS['image-flux-klein'];self.assertEqual(settings({},model)['num_inference_steps'],4)
  for parameters in [{'width':257},{'height':2048},{'seed':True},{'seed':-1},{'num_inference_steps':50},{'image_url':'https://example.test/private'},{'num_images':2}]:
   with self.assertRaises(ImageError):settings(parameters,model)
 def test_model_readiness_requires_exact_model_release_and_checkpoint(self):
  model=MODELS['image-flux-klein'];status={'ready':True,'model_id':model['model_id'],'release_id':model['release_id'],'upstream_revision':model['revision'],'checkpoint_digest':model['checkpoint_digest']}
  rows=capabilities('free',7,status=status);self.assertTrue(rows[0]['available']);self.assertFalse(rows[1]['available'])
  status['checkpoint_digest']='wrong';self.assertFalse(capabilities('free',7,status=status)[0]['available'])
  self.assertTrue(all(not row['supports_reference_images']for row in rows[:2]));self.assertTrue(rows[2]['supports_reference_images']);self.assertFalse(rows[2]['available'])
 def test_private_transport_auth_pin_dedup_and_cancelled_replay(self):
  model=MODELS['image-flux-klein']
  class Stub:
   count=0
   def health(self):return {'ready':True,'model_id':model['model_id'],'release_id':model['release_id'],'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'a'*64}
   def generate(self,prompt,parameters,path,*,cancelled):
    self.count+=1;meta=synthetic_png(path,512,512);meta.update(model_id=model['model_id'],release_id=model['release_id'],upstream_revision=model['revision'],synthetic=False,environment_profile='gpu-staging');return meta
  stub=Stub();app=create_app(stub,TOKEN,self.root/'worker')
  body={'schema_version':'1.0.0','request_id':'test_request','job_id':'test_job','workspace_id':'test_workspace','model_id':model['model_id'],'release_id':model['release_id'],'prompt':'A synthetic protocol fixture','parameters':{}}
  with TestClient(app) as client:
   self.assertEqual(client.get('/healthz').status_code,401)
   headers={'Authorization':'Bearer '+TOKEN,'X-Workspace-ID':body['workspace_id']};bad={**body,'release_id':'wrong'}
   self.assertEqual(client.post('/v1/images/generate',headers=headers,json=bad).status_code,409)
   self.assertEqual(client.post('/v1/images/generate',headers=headers,json={**body,'request_id':'..'}).status_code,422)
   result=client.post('/v1/images/generate',headers=headers,json=body);self.assertEqual(result.status_code,200)
   self.assertEqual(result.json()['state'],'completed')
   self.assertEqual(client.post('/v1/images/generate',headers=headers,json=body).json()['state'],'completed')
   self.assertEqual(stub.count,1)
   self.assertEqual(client.post('/v1/images/generate',headers=headers,json={**body,'prompt':'changed'}).status_code,409)
   self.assertTrue(base64.b64decode(result.json()['image_base64']).startswith(b'\x89PNG'))
   self.assertEqual(client.request('DELETE','/v1/images/test_request',headers={**headers,'X-Workspace-ID':'other'},json={}).status_code,404)
   self.assertTrue(client.request('DELETE','/v1/images/test_request',headers=headers,json={}).json()['deleted'])
   replay=client.post('/v1/images/generate',headers=headers,json=body).json()
   self.assertTrue(replay['artifact_purged']);self.assertNotIn('image_base64',replay);self.assertEqual(stub.count,1)
   self.assertFalse((self.root/'worker/test_request/image.png').exists())
   self.assertEqual(client.request('DELETE','/v1/images/not_started',headers=headers,json={}).status_code,200)
   self.assertEqual(client.post('/v1/images/generate',headers=headers,json={**body,'request_id':'not_started'}).status_code,409)
   self.assertEqual(stub.count,1)
 def test_scoped_purge_proof_and_late_generation_tombstone(self):
  model=MODELS['image-flux-klein'];started=threading.Event();gate=threading.Event()
  class Late:
   count=0
   def health(inner):return {'ready':True,'model_id':model['model_id'],'release_id':model['release_id'],'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'a'*64}
   def generate(inner,prompt,parameters,path,*,cancelled):inner.count+=1;started.set();gate.wait(2);return synthetic_png(path,512,512)
  gen=Late();app=create_app(gen,TOKEN,self.root/'purge');body={'schema_version':'1.0.0','request_id':'late','job_id':'job','workspace_id':'alpha','model_id':model['model_id'],'release_id':model['release_id'],'prompt':'Synthetic input','parameters':{}}
  h={'Authorization':'Bearer '+TOKEN,'X-Workspace-ID':'alpha'}
  with TestClient(app) as client:
   results=[];thread=threading.Thread(target=lambda:results.append(client.post('/v1/images/generate',headers=h,json=body)));thread.start();self.assertTrue(started.wait(1))
   self.assertTrue(client.request('DELETE','/v1/images/late',headers=h,json={}).json()['pending']);gate.set();thread.join(2)
   self.assertFalse((self.root/'purge/late/image.png').exists());state=client.get('/v1/images/late',headers=h).json();self.assertTrue(state['artifact_purged']);self.assertNotIn('image_base64',state);self.assertEqual(gen.count,1)
   # Remove scope to model a pre-migration receipt; ownership must be proven.
   path=self.root/'purge/late/state.json';state=json.loads(path.read_text());state.pop('workspace_id');state.pop('job_id');path.write_text(json.dumps(state))
   self.assertEqual(client.request('DELETE','/v1/images/late',headers=h,json={}).status_code,409)
   self.assertEqual(client.request('DELETE','/v1/images/late',headers=h,json={'proof':body}).status_code,200)
   self.assertEqual(client.request('DELETE','/v1/images/late',headers=h,json={}).status_code,200)
if __name__=='__main__':unittest.main()
