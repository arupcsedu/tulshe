import json,math,unittest
from unittest.mock import patch
import httpx
from . import client
from .pins import RELEASE,ASR_RELEASE,MODELS,ADAPTER_DIGEST
from .runtime import RetrievalError

class ClientTests(unittest.TestCase):
 def fixture(self,change=None,status=200):
  seen=[]
  def handle(req):
   seen.append(req);value=json.loads(req.content)
   response={'request_id':value['request_id'],'vectors':[[1.]+[0.]*1023],'usage':{'input_tokens':4,'inputs':1},'provenance':{'release_id':RELEASE,'adapter_digest':ADAPTER_DIGEST,'embedding_digest':MODELS['embedding']['checkpoint_digest'],'reranker_digest':MODELS['reranker']['checkpoint_digest']}}
   if change:change(response)
   return httpx.Response(status,content=json.dumps(response).encode(),headers={'Content-Type':'application/json'})
  return seen,httpx.MockTransport(handle)
 def call(self,transport,**kwargs):
  with patch.object(client,'service_token',return_value='private-service-token-'*3):return client.embed(['public evidence'],workspace_id='tenant-a',request_id='trusted-id',_transport=transport,**kwargs)
 def test_exact_pin_scope_usage_and_no_input_persistence(self):
  seen,transport=self.fixture();result=self.call(transport)
  self.assertEqual(result['usage']['input_tokens'],4);self.assertEqual(len(seen),1);self.assertEqual(seen[0].headers['x-workspace-id'],'tenant-a')
  self.assertEqual(json.loads(seen[0].content)['workspace_id'],'tenant-a')
 def test_bad_identity_pin_vector_or_usage_is_rejected(self):
  changes=[lambda r:r.update(request_id='other'),lambda r:r['provenance'].update(adapter_digest='changed'),lambda r:r['provenance'].update(embedding_digest='changed'),lambda r:r.update(vectors=[[math.nan]*1024]),lambda r:r.update(vectors=[[0.]*1024]),lambda r:r['usage'].update(input_tokens=99999),lambda r:r['usage'].update(inputs=2)]
  for change in changes:
   with self.subTest(change=change):
    seen,transport=self.fixture(change)
    with self.assertRaises(RetrievalError):self.call(transport)
    self.assertEqual(len(seen),1)
 def test_busy_and_cancel_never_automatically_retry(self):
  seen,transport=self.fixture(status=429)
  with self.assertRaises(RetrievalError):self.call(transport)
  self.assertEqual(len(seen),1)
  seen,transport=self.fixture()
  with self.assertRaises(InterruptedError):self.call(transport,cancelled=lambda:True)
  self.assertEqual(seen,[])
 def test_private_origin_and_input_caps(self):
  for origin in ['https://public.example','http://169.254.169.254','http://user:secret@localhost:18120','http://localhost/path']:
   with patch.dict('os.environ',{'TULSHE_RETRIEVAL_URL':origin}):
    with self.assertRaises(RetrievalError):client.origin()
  seen,transport=self.fixture()
  with patch.object(client,'service_token',return_value='x'*40):
   with self.assertRaises(RetrievalError):client.embed(['x']*21,workspace_id='a',request_id='b',_transport=transport)
  self.assertEqual(seen,[])
if __name__=='__main__':unittest.main()
