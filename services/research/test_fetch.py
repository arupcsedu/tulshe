import time,unittest
from unittest.mock import patch,MagicMock
from .engine import ResearchError
from .fetch import GuardedFetcher,SourcePolicy,public_addresses,pinned_get

class FetchTests(unittest.TestCase):
 def fetcher(self,handler):return GuardedFetcher([SourcePolicy('public.example','explicit-public-license')],request=handler)
 def test_inert_capture_robots_and_retention(self):
  seen=[]
  def request(url,**kwargs):
   seen.append(url)
   return (200,{},b'User-agent: *\nAllow: /') if url.endswith('/robots.txt') else (200,{'content-type':'text/html'},b'<html><script>post secrets()</script><p>Public evidence.</p><form>credentials</form></html>')
  result=self.fetcher(request).fetch('https://public.example/article')
  self.assertEqual(result['passage'],'Public evidence.');self.assertEqual(result['retention_days'],7);self.assertTrue(result['instructions_are_data'])
  self.assertEqual(seen,['https://public.example/robots.txt','https://public.example/article'])
 def test_redirect_revalidation_cannot_escalate_source_policy(self):
  for target in ['http://127.0.0.1/','https://169.254.169.254/latest/meta-data','https://unapproved.example/']:
   seen=[]
   def request(url,**kwargs):seen.append(url);return (404,{},b'') if url.endswith('/robots.txt') else (302,{'location':target},b'')
   with self.assertRaises(ResearchError):self.fetcher(request).fetch('https://public.example/article')
   self.assertEqual(len(seen),2)
 def test_robots_retention_and_deadline_fail_closed(self):
  for response in [(200,{},b'User-agent: *\nDisallow: /'),(503,{},b'')]:
   seen=[]
   def request(url,**kwargs):seen.append(url);return response
   with self.assertRaises(ResearchError):self.fetcher(request).fetch('https://public.example/article')
   self.assertEqual(len(seen),1)
  def noarchive(url,**kwargs):return (404,{},b'') if url.endswith('/robots.txt') else (200,{'content-type':'text/plain','x-robots-tag':'noarchive'},b'public')
  with self.assertRaises(ResearchError):self.fetcher(noarchive).fetch('https://public.example/article')
  with self.assertRaises(ResearchError):pinned_get('https://public.example/a',deadline=time.monotonic()-1,cancelled=lambda:False,maximum=100,resolver=lambda h:['8.8.8.8'])
 def test_dns_mixed_private_and_tls_peer_pinning(self):
  with patch('services.research.fetch.socket.getaddrinfo',return_value=[(2,1,6,'',('8.8.8.8',443)),(2,1,6,'',('127.0.0.1',443))]):
   with self.assertRaises(ResearchError):public_addresses('public.example')
  connection=MagicMock();response=connection.getresponse.return_value;response.status=200;response.getheaders.return_value=[('Content-Type','text/plain')];response.read.side_effect=[b'public',b''];context=MagicMock()
  with patch('services.research.fetch.socket.create_connection') as connect,patch('services.research.fetch.ssl.create_default_context',return_value=context),patch('services.research.fetch.http.client.HTTPSConnection',return_value=connection):
   result=pinned_get('https://public.example/a',deadline=time.monotonic()+5,cancelled=lambda:False,maximum=100,resolver=lambda h:['8.8.8.8'])
   self.assertEqual(connect.call_args.args[0],('8.8.8.8',443));self.assertEqual(context.wrap_socket.call_args.kwargs['server_hostname'],'public.example');self.assertEqual(result[2],b'public')
 def test_cap_cancel_and_no_implicit_policy(self):
  with self.assertRaises(ResearchError):GuardedFetcher([])
  with self.assertRaises(ResearchError):SourcePolicy('public.example','license',retention_days=31).check()
  with self.assertRaises(ResearchError):pinned_get('https://public.example/',deadline=time.monotonic()+5,cancelled=lambda:True,maximum=100,resolver=lambda h:['8.8.8.8'])
if __name__=='__main__':unittest.main()
