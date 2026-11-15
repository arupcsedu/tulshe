import copy,json,unittest
from unittest.mock import patch
import httpx
from .live import run_live_research,_public_dns,MAX_RESPONSE_BYTES
from .engine import ResearchError,verify_report

class LiveResearchTests(unittest.TestCase):
 def fixture(self,*,failure=False,cancel=None,summary_change=None):
  seen=[]
  def handle(request):
   seen.append(request)
   if request.url.path=='/w/api.php':
    return httpx.Response(200,json={'query':{'search':[{'pageid':1,'title':'Solar power'},{'pageid':1,'title':'Duplicate'},{'pageid':2,'title':'Wind'}]}})
   if cancel:cancel[0]=True
   if failure:return httpx.Response(503)
   data={'pageid':1 if 'Solar' in request.url.path else 2,'revision':'123','extract':'Solar power converts sunlight.','timestamp':'2026-11-14T12:00:00Z','content_urls':{'desktop':{'page':'https://en.wikipedia.org/wiki/Solar_power'}}}
   if summary_change:summary_change(data)
   return httpx.Response(200,json=data)
  return seen,httpx.MockTransport(handle)
 def run_fixture(self,**kwargs):
  seen,transport=self.fixture(**kwargs)
  return seen,run_live_research('solar power',_transport=transport,_resolver=lambda host:None)
 def test_captured_revision_attribution_and_scope(self):
  seen,r=self.run_fixture()
  self.assertEqual(len(seen),3);self.assertEqual(len(r['sources']),1)
  self.assertEqual(r['coverage'],'partial');self.assertTrue(r['qualification']['live_search'])
  self.assertFalse(r['qualification']['llm_synthesis']);self.assertEqual(r['sources'][0]['revision'],'123')
  self.assertIsNone(r['sources'][0]['published_at']);self.assertIn('oldid=123',r['sources'][0]['version_url'])
  self.assertEqual(r['sources'][0]['license'],'CC-BY-SA-4.0')
  self.assertEqual(r['claims'][0]['text'],r['sources'][0]['passage'])
  verify_report(r,allowed_hosts={'en.wikipedia.org'})
  for req in seen:self.assertEqual(req.url.host,'en.wikipedia.org');self.assertEqual(req.method,'GET');self.assertNotIn('authorization',req.headers)
 def test_failures_consume_pages_and_no_retry(self):
  seen,r=self.run_fixture(failure=True)
  self.assertEqual(r['coverage'],'none');self.assertEqual(r['budget']['pages_used'],2)
  self.assertEqual(r['budget']['searches_used'],1);self.assertEqual(len(seen),3)
 def test_cancel_during_fetch_stops_followup(self):
  cancel=[False];seen,transport=self.fixture(cancel=cancel)
  r=run_live_research('solar',cancelled=lambda:cancel[0],_transport=transport,_resolver=lambda h:None)
  self.assertEqual(r['completion_reason'],'cancelled');self.assertEqual(len(seen),2)
 def test_zero_and_failed_search_budget(self):
  seen,transport=self.fixture()
  r=run_live_research('solar',limits={'pages':0},_transport=transport,_resolver=lambda h:None)
  self.assertEqual(seen,[]);self.assertEqual(r['budget']['searches_used'],0)
  with self.assertRaises(ResearchError):run_live_research('solar',limits={'searches':13})
  r=run_live_research('solar',limits={'searches':0},_transport=transport,_resolver=lambda h:None)
  self.assertEqual(r['completion_reason'],'search_budget_exhausted');self.assertEqual(seen,[])
 def test_rejects_source_url_identity_and_missing_revision(self):
  changes=[lambda d:d.update(pageid=99),lambda d:d.update(revision=None),lambda d:d.update(content_urls={'desktop':{'page':'https://127.0.0.1/private'}}),lambda d:d.update(content_urls=None)]
  for change in changes:
   with self.subTest(change=change):
    seen,r=self.run_fixture(summary_change=change);self.assertEqual(r['sources'],[]);self.assertEqual(len(seen),3)
 def test_no_redirects_and_byte_limit(self):
  for response in [httpx.Response(302,headers={'location':'http://127.0.0.1/'}),httpx.Response(200,headers={'content-type':'application/json'},content=b' '* (MAX_RESPONSE_BYTES+1))]:
   seen=[]
   def handle(req):seen.append(req);return response
   r=run_live_research('solar',_transport=httpx.MockTransport(handle),_resolver=lambda h:None)
   self.assertEqual(len(seen),1);self.assertEqual(r['sources'],[]);self.assertEqual(r['budget']['searches_used'],1)
 def test_private_dns_blocks_before_request(self):
  seen,transport=self.fixture()
  with patch('services.research.live.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
   r=run_live_research('solar',_transport=transport)
  self.assertEqual(seen,[]);self.assertEqual(r['budget']['searches_used'],1);self.assertEqual(r['sources'],[])
 def test_tampered_evidence_does_not_verify(self):
  _,r=self.run_fixture();r['claims'][0]['text']='A fabricated claim'
  with self.assertRaises(ResearchError):verify_report(r,allowed_hosts={'en.wikipedia.org'})
if __name__=='__main__':unittest.main()
