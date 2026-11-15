import json,os,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from .text_client import generate_text
from .text_adapter import TextAdapterError
CFG={'engine':'vllm','base_url':'http://127.0.0.1:18000','model_id':'Qwen/Qwen3.5-9B','release_id':'release-v1','checkpoint_digest':'a'*64,'tokenizer_digest':'b'*64,'template_digest':'c'*64,'image_digest':'sha256:'+'d'*64,'upstream_revision':'e'*40}
class FakeAdapter:
 count=0;empty=False
 def __init__(self,*args,**kwargs):pass
 async def stream(self,envelope,**kwargs):
  type(self).count+=1
  if not self.empty:
   yield {'type':'token','data':{'text':'Private result '}}
   yield {'type':'token','data':{'text':'complete.'}}
  yield {'type':'usage','data':{'input_tokens':5,'output_tokens':3,'cached_tokens':0,'authoritative':True}}
  yield {'type':'terminal','data':{'state':'completed','finish_reason':'stop','time_to_first_token_seconds':.1,'completion_seconds':.2}}
 async def close(self):pass
class TextClientTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'attempts.sqlite';self.env=patch.dict(os.environ,TULSHE_TEXT_ATTEMPT_DB=str(self.path));self.env.start();self.cfg=patch('services.workers.text_registry.configuration',return_value=CFG);self.cfg.start();self.token=patch('services.workers.text_registry.token',return_value='private-service-token-synthetic-test-only');self.token.start();self.adapter=patch('services.workers.text_client.TextAdapter',FakeAdapter);self.adapter.start();FakeAdapter.count=0;FakeAdapter.empty=False
 def tearDown(self):self.adapter.stop();self.token.stop();self.cfg.stop();self.env.stop();self.temp.cleanup()
 def test_callback_order_and_replay_never_repeat_inference(self):
  pieces=[];result=generate_text('Private prompt',{},job_id='job1',workspace_id='workspace1',on_token=pieces.append)
  self.assertEqual(result['text'],''.join(pieces));self.assertEqual(pieces,['Private result ','complete.'])
  with self.assertRaises(TextAdapterError) as error:generate_text('Private prompt',{},job_id='job1',workspace_id='workspace1')
  self.assertEqual(error.exception.code,'ATTEMPT_REPLAY');self.assertEqual(FakeAdapter.count,1)
  with sqlite3.connect(self.path) as db:row=db.execute('SELECT * FROM attempts').fetchone()
  self.assertNotIn('Private prompt',str(row));self.assertNotIn('Private result',str(row))
 def test_changed_body_same_identity_conflicts(self):
  generate_text('First input',{},job_id='job1',workspace_id='workspace1')
  with self.assertRaises(TextAdapterError) as error:generate_text('Changed input',{},job_id='job1',workspace_id='workspace1')
  self.assertEqual(error.exception.code,'IDEMPOTENCY_CONFLICT');self.assertEqual(FakeAdapter.count,1)
 def test_accepted_model_pin_cannot_switch(self):
  with self.assertRaises(TextAdapterError):generate_text('Prompt',{},job_id='job1',workspace_id='workspace1',release_id='other-release')
  self.assertEqual(FakeAdapter.count,0)
 def test_tokenizer_template_and_upstream_pins_fail_before_journal(self):
  for key in ['tokenizer_digest','template_digest','upstream_revision']:
   with self.subTest(key=key),self.assertRaises(TextAdapterError) as error:
    generate_text('Prompt',{},job_id='job1',workspace_id='workspace1',**{key:'f'*(40 if key=='upstream_revision' else 64)})
   self.assertEqual(error.exception.code,'RELEASE_MISMATCH');self.assertEqual(FakeAdapter.count,0);self.assertFalse(self.path.exists())
 def test_empty_native_result_is_not_publishable(self):
  FakeAdapter.empty=True
  with self.assertRaises(TextAdapterError) as error:generate_text('Prompt',{},job_id='job1',workspace_id='workspace1')
  self.assertEqual(error.exception.code,'EMPTY_TEXT_RESULT')
if __name__=='__main__':unittest.main()
