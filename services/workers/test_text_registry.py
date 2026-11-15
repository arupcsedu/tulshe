"""Readiness metadata caching never survives changed release/config/identity."""
import copy,os,unittest
from unittest.mock import patch
import httpx
from . import text_registry as registry
from .test_text_adapter import config

class TextRegistryTests(unittest.TestCase):
 def setUp(self):
  self.cfg=vars(config(model_id=registry.MODEL_ID,release_id=registry.RELEASE_ID,base_url='http://127.0.0.1:18000')).copy();self.secret='synthetic-private-service-token-at-least32';self.calls=0
  registry._CACHE.update(at=0.0,value={},stamp=None)
  self.env=patch.dict(os.environ,TULSHE_TEXT_ENABLED='1');self.env.start()
  self.configuration=patch.object(registry,'configuration',side_effect=lambda:copy.deepcopy(self.cfg));self.configuration.start()
  self.token=patch.object(registry,'token',side_effect=lambda:self.secret);self.token.start()
  outer=self
  class Client:
   def __init__(self,**kwargs):pass
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def get(self,path,**kwargs):outer.calls+=1;return httpx.Response(200,json={'data':[{'id':registry.MODEL_ID}]})
  self.client=patch('httpx.Client',Client);self.client.start()
 def tearDown(self):self.client.stop();self.token.stop();self.configuration.stop();self.env.stop();registry._CACHE.update(at=0.0,value={},stamp=None)
 def test_reuses_only_unchanged_public_readiness_metadata(self):
  first=registry.status();self.assertTrue(first);first['chat_template_kwargs']['enable_thinking']=True
  self.assertFalse(registry.status()['chat_template_kwargs']['enable_thinking']);self.assertEqual(self.calls,2)
 def test_changed_pin_and_removed_configuration_immediately_invalidate(self):
  self.assertTrue(registry.status());self.cfg['release_id']='new-release'
  self.assertEqual(registry.status(),{});self.cfg={};self.assertEqual(registry.status(),{})
 def test_identity_rotation_rechecks_health_without_a_wait(self):
  registry.status();self.secret+='rotated';self.assertTrue(registry.status());self.assertEqual(self.calls,4)
 def test_cache_configuration_or_disable_never_uses_stale_readiness(self):
  registry.status();self.cfg['cache_mode']='dedicated_workspace';self.cfg['workspace_namespace']='workspace_one';self.assertEqual(registry.status(),{})
  self.cfg['cache_mode']='disabled'
  with patch.dict(os.environ,TULSHE_TEXT_ENABLED='0'):self.assertEqual(registry.status(),{})
  self.assertTrue(registry.status());self.assertEqual(self.calls,4)

if __name__=='__main__':unittest.main()
