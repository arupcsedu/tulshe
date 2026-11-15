"""Synthetic download/full-codec tests; no supplier HTTP or credentials."""
import io,json,socket,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import httpx
from .gateway import ProviderError
from .ingest import PinnedDNSBackend,RunwayOutputIngestor,resolve_public,inspect_mp4
from .live import ExecutionProfile
from . import test_live as fixtures
envelope=fixtures.envelope;policy=fixtures.policy;NOW=fixtures.NOW;REMOTE=fixtures.REMOTE
from services.workers.media.native.conditioned import codec_binary
class IngestTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name);source=cls.root/'synthetic.mp4'
  subprocess.run([codec_binary('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i','color=c=blue:s=1280x720:r=24:d=2','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=2','-c:v','libx264','-threads','2','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac','-metadata','comment=untrusted metadata','-shortest','-y',str(source)],check=True,timeout=15);cls.payload=source.read_bytes()
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def setUp(self):self.directory=tempfile.TemporaryDirectory();self.target=Path(self.directory.name)/'quarantine.mp4';self.calls=[]
 def tearDown(self):self.directory.cleanup()
 def resolver(self,*args,**kwargs):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))]
 def ingestor(self,handler=None,resolver=None):
  def response(request):self.calls.append(request);return handler(request) if handler else httpx.Response(200,headers={'content-type':'video/mp4'},stream=httpx.ByteStream(self.payload))
  return RunwayOutputIngestor(allowed_hosts={'outputs.vendor.test'},transport=httpx.MockTransport(response),resolver=resolver or self.resolver)
 def ingest(self,ingestor,**changes):
  options={'duration_ms':2000,'width':1280,'height':720};options.update(changes);return ingestor.ingest('https://outputs.vendor.test/signed.mp4?receipt=synthetic',self.target,**options)
 def test_actual_bounded_download_canonical_decode_strips_metadata_and_never_sends_auth(self):
  metadata=self.ingest(self.ingestor());self.assertTrue(metadata['canonical']);self.assertEqual(metadata['validation_state'],'quarantined');self.assertEqual(metadata['frame_count'],48);self.assertNotIn('authorization',self.calls[0].headers);self.assertEqual(self.target.stat().st_mode&0o777,0o600)
  result=subprocess.run([codec_binary('ffprobe'),'-v','error','-show_format','-of','json',str(self.target)],capture_output=True,check=True);self.assertNotIn('untrusted metadata',result.stdout.decode());self.assertFalse(list(self.target.parent.glob('supplier-download-*')))
 def test_all_dns_answers_must_be_public_even_if_host_explicitly_allowlisted(self):
  for address in ['127.0.0.1','10.0.0.1','169.254.169.254','::1']:
   def resolver(*args,**kwargs):return [*self.resolver(),(socket.AF_INET,socket.SOCK_STREAM,6,'',(address,443))]
   with self.assertRaises(ProviderError):self.ingest(self.ingestor(resolver=resolver))
  self.assertEqual(self.calls,[])
 def test_dns_backend_connects_only_once_to_checked_ip_preserving_original_origin(self):
  delegate=Mock();backend=PinnedDNSBackend('outputs.vendor.test','93.184.216.34',delegate);backend.connect_tcp('outputs.vendor.test',443,timeout=2);self.assertEqual(delegate.connect_tcp.call_args.args[:2],('93.184.216.34',443))
  with self.assertRaises(ProviderError):backend.connect_tcp('different.test',443)
  with self.assertRaises(ProviderError):backend.connect_tcp('outputs.vendor.test',80)
 def test_redirect_mime_encoding_length_and_forged_mp4_fail_without_residue(self):
  responses=[lambda _:httpx.Response(302,headers={'location':'https://127.0.0.1/secret'}),lambda _:httpx.Response(200,headers={'content-type':'text/html'},stream=httpx.ByteStream(self.payload)),lambda _:httpx.Response(200,headers={'content-type':'video/mp4','content-encoding':'gzip'},stream=httpx.ByteStream(b'bad')),lambda _:httpx.Response(200,headers={'content-type':'video/mp4','content-length':str(21*1024*1024)},stream=httpx.ByteStream(b'')),lambda _:httpx.Response(200,headers={'content-type':'video/mp4'},stream=httpx.ByteStream(b'not mp4'*200))]
  for response in responses:
   with self.assertRaises(ProviderError):self.ingest(self.ingestor(response))
   self.assertFalse(self.target.exists());self.assertFalse(list(self.target.parent.glob('supplier-download-*')))
 def test_wrong_geometry_and_cancel_never_publish(self):
  with self.assertRaises(ProviderError):self.ingest(self.ingestor(),width=720,height=1280)
  with self.assertRaises(InterruptedError):self.ingest(self.ingestor(),cancelled=lambda:True)
  self.assertFalse(self.target.exists());self.assertFalse(list(self.target.parent.glob('supplier-download-*')))
 def test_live_media_download_default_denied_before_dns_or_http(self):
  ingestor=RunwayOutputIngestor(allowed_hosts={'outputs.vendor.test'},resolver=lambda *a,**k:self.fail('default disabled'))
  with self.assertRaises(ProviderError) as caught:self.ingest(ingestor)
  self.assertEqual(caught.exception.code,'OUTPUT_EGRESS_DISABLED')
class QualifiedExecutionTests(unittest.TestCase):
 setUp=fixtures.LiveTests.setUp
 tearDown=fixtures.LiveTests.tearDown
 gateway=fixtures.LiveTests.gateway
 assert_code=fixtures.LiveTests.assert_code
 def test_explicit_qualified_profile_is_operational_with_no_network_test_transport(self):
  profile=ExecutionProfile(enabled=True,authorization_id='synthetic-authorization',qualification_sha256='f'*64,expires_at=NOW+300,max_calls=1,max_spend_minor=65,provider_ids=frozenset({'runway'}));gateway=self.gateway();gateway.transport=httpx.HTTPTransport(retries=0);gateway.execution_profile=profile
  def response(request):self.calls.append(request);return httpx.Response(200,json={'id':REMOTE})
  with patch.object(gateway.transport,'handle_request',side_effect=response):
   result=gateway.submit(envelope());self.assertEqual(result['state'],'processing');self.assertEqual(result['environment_profile'],'provider-staging');self.assertEqual(len(self.calls),1)
   self.assert_code('EXECUTION_BUDGET',gateway.submit,envelope(ident='request_other'))
  self.assertTrue(gateway.audit()['live_network_authorized'])
 def test_expired_or_incomplete_qualified_profile_never_dispatches(self):
  gateway=self.gateway(transport=False)
  for profile in [ExecutionProfile(enabled=True),ExecutionProfile(enabled=True,authorization_id='test',qualification_sha256='f'*64,expires_at=NOW-1,max_calls=1,max_spend_minor=65,provider_ids=frozenset({'runway'}))]:
   gateway.execution_profile=profile;self.assert_code('PAID_CANARY_DISABLED',gateway.submit,envelope())
  self.assertEqual(gateway.audit()['attempts'],0)
if __name__=='__main__':unittest.main()
