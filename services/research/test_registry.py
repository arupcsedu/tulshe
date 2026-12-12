import unittest
from services.research.registry import capabilities
from services.api.routing import resolve
class RegistryTests(unittest.TestCase):
 def test_live_profile_can_satisfy_auto_with_identical_explicit_scope(self):
  live=capabilities('creator',30,enabled=True)
  self.assertTrue(all(c['available'] for c in live))
  self.assertTrue(all('question' in c['data_handling_terms'] and not c['qualified'] for c in live))
  frozen={'id':'research-brief','mode':'research_brief','route':'fixture-sglang','environment_profile':'cpu-dev','available':True,'readiness':'dev_ready'}
  cap,meta=resolve([frozen,*live],{'capability_id':'auto','mode_group':'research'})
  self.assertEqual(cap['id'],'research-live-brief');self.assertIn('question is sent to English Wikipedia',meta['limitation'])
  cap,meta=resolve([frozen,*live],{'capability_id':'research-live-brief','mode_group':'research'})
  self.assertEqual(cap['route'],'wikipedia-readonly');self.assertEqual(meta['selection'],'explicit')
 def test_disabled_and_tier_gate(self):
  self.assertTrue(all(not c['available'] for c in capabilities('creator',30,enabled=False)))
  live=capabilities('free',7,enabled=True)
  self.assertTrue(live[0]['available']);self.assertFalse(live[1]['available'])
if __name__=='__main__':unittest.main()
