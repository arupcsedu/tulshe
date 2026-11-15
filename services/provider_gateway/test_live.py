"""Actual vendor wire shapes against synthetic HTTP only; no live supplier evidence."""
import base64,copy,hashlib,hmac,io,json,sqlite3,tempfile,threading,unittest,wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime,timezone
from pathlib import Path
import httpx
from .gateway import ProviderError,canonical
from .live import LiveProviderGateway,ProviderPolicy
from .real_adapters import VertexLyria,RunwayVideo,validate_lyria_wav
REMOTE='12345678-1234-4234-8234-123456789abc'
NOW=1800000000

def policy(provider='runway'):
 return ProviderPolicy(provider_id=provider,account_id='test-account',region='global' if provider=='vertex-lyria' else 'us',project_id='synthetic-project',terms_version='review-test-v1',retention_policy='reviewed-test-only',rate_revision='mock-rate-v1',rate_expires_at=NOW+3600,cost_ceiling_minor=65,max_provider_credits=100,output_hosts=frozenset({'outputs.vendor.test'}),terms_approved=True,processor_approved=True,region_approved=True,rates_approved=True,credential=lambda:'synthetic-provider-credential')
def envelope(provider='runway',ident='request_test'):
 return {'schema_version':'1.0.0','request_id':ident,'attempt_id':'attempt_test','job_id':'job_test','workspace_id':'workspace_alpha','reservation_id':'reservation_test','provider_id':provider,'model_id':'gen4.5' if provider=='runway' else 'lyria-002','region':'us' if provider=='runway' else 'global','rate_revision':'mock-rate-v1','max_spend_minor':65,'currency':'USD','max_units':5000 if provider=='runway' else 32800,'unit':'milliseconds','consent':{'accepted':True,'provider':provider,'region':'us' if provider=='runway' else 'global','policy_version':'review-test-v1','retention_policy':'reviewed-test-only'},'asset_refs':[],'input':{'prompt':'An original quiet forest stream.'},'parameters':{'duration_seconds':5} if provider=='runway' else {},'deadline':datetime.fromtimestamp(NOW+60,timezone.utc).isoformat().replace('+00:00','Z'),'funding_source':'paid'}
def wav(seconds=30,rate=48000):
 output=io.BytesIO()
 with wave.open(output,'wb') as stream:
  stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(rate);stream.writeframes((b'\x00\x10\x00\xf0')*(round(seconds*rate)//2))
 return output.getvalue()
class LiveTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'vendor.sqlite';self.now=NOW;self.calls=[]
 def tearDown(self):self.temp.cleanup()
 def gateway(self,handler=None,policies=None,transport=True):
  def record(request):
   self.calls.append(request)
   return handler(request) if handler else httpx.Response(200,json={'id':REMOTE})
  return LiveProviderGateway(self.path,policies=policies or {'runway':policy(),'vertex-lyria':policy('vertex-lyria')},transport=httpx.MockTransport(record) if transport else None,clock=lambda:self.now,invoice_secret=b'synthetic-invoice-key')
 def assert_code(self,code,fn,*args):
  with self.assertRaises(ProviderError) as caught:fn(*args)
  self.assertEqual(caught.exception.code,code)
 def test_fixed_runway_wire_and_immutable_replay(self):
  gateway=self.gateway();e=envelope();result=gateway.submit(e)
  self.assertEqual(result['state'],'processing');self.assertIsNone(result['amount_minor']);self.assertTrue(result['fiat_reconciling'])
  request=self.calls[0];self.assertEqual(str(request.url),'https://api.dev.runwayml.com/v1/text_to_video');self.assertEqual(request.headers['x-runway-version'],'2024-11-06')
  self.assertEqual(json.loads(request.content),{'model':'gen4.5','promptText':e['input']['prompt'],'duration':5,'ratio':'1280:720','outputFormat':'mp4'})
  gateway.submit(e);self.assertEqual(len(self.calls),1)
  changed=copy.deepcopy(e);changed['parameters']['seed']=12;self.assert_code('IDEMPOTENCY_CONFLICT',gateway.submit,changed)
  changed=copy.deepcopy(e);changed['workspace_id']='workspace_beta';self.assert_code('NOT_FOUND',gateway.submit,changed)
  with sqlite3.connect(self.path) as db:
   persisted=db.execute('SELECT scope_json FROM live_attempts').fetchone()[0]
  self.assertNotIn(e['input']['prompt'],persisted);self.assertNotIn('synthetic-provider-credential',persisted);self.assertEqual(self.path.stat().st_mode&0o777,0o600)
 def test_live_calls_blocked_even_with_credentials_and_policy_approval(self):
  gateway=self.gateway(transport=False);self.assert_code('PAID_CANARY_DISABLED',gateway.submit,envelope());self.assertEqual(gateway.audit()['attempts'],0)
  self.assertFalse(gateway.capabilities()['live_enabled'])
 def test_default_policy_fail_closed(self):
  gateway=LiveProviderGateway(self.path,transport=httpx.MockTransport(lambda _:self.fail('must not dispatch')),clock=lambda:self.now)
  self.assert_code('POLICY_UNAPPROVED',gateway.submit,envelope());self.assertEqual(gateway.audit()['attempts'],0)
 def test_preflight_denies_tampered_caps_consent_and_unreviewed_inputs(self):
  vectors=[('max_spend_minor',True,'SPEND_CAP'),('max_spend_minor',64,'SPEND_CAP'),('model_id','model-router','UNSUPPORTED_MODEL'),('rate_revision','stale','STALE_RATE'),('region','eu','REGION_DENIED'),('funding_source','allowance','FUNDING_REQUIRED'),('schema_version','999','SCHEMA_VERSION')]
  gateway=self.gateway()
  for name,value,code in vectors:
   e=envelope();e[name]=value;self.assert_code(code,gateway.submit,e)
  for change in [lambda e:e['consent'].update(accepted=1),lambda e:e['consent'].update(retention_policy='unknown')]:
   e=envelope();change(e);self.assert_code('CONSENT_REQUIRED',gateway.submit,e)
  for change in [lambda e:e['input'].update(lyrics='Not permitted'),lambda e:e['parameters'].update(duration_seconds=6),lambda e:e.update(asset_refs=[{'url':'https://evil.test'}])]:
   e=envelope();change(e)
   with self.assertRaises(ProviderError):gateway.submit(e)
  self.assertEqual(gateway.audit()['attempts'],0);self.assertEqual(len(self.calls),0)
 def test_durable_intent_exists_before_dispatch_and_ambiguous_acceptance_never_repeats(self):
  def lost(request):
   with sqlite3.connect(self.path) as db:self.assertEqual(db.execute('SELECT state FROM live_attempts').fetchone()[0],'submitting')
   raise httpx.ReadTimeout('synthetic lost ACK')
  gateway=self.gateway(lost);first=gateway.submit(envelope());self.assertEqual(first['state'],'external_unknown')
  gateway=self.gateway(lambda _:self.fail('must not repeat chargeable POST'))
  for _ in range(10):self.assertEqual(gateway.submit(envelope())['state'],'external_unknown')
  self.assertEqual(len(self.calls),1);self.assertEqual(gateway.poll('request_test','workspace_alpha')['state'],'external_unknown')
 def test_process_loss_after_intent_keeps_uncertain_state_without_dispatch_replay(self):
  def lost(request):raise SystemExit('simulated process loss after durable intent')
  gateway=self.gateway(lost)
  with self.assertRaises(SystemExit):gateway.submit(envelope())
  restarted=self.gateway(lambda _:self.fail('uncertain original intent cannot be resubmitted'));result=restarted.submit(envelope())
  self.assertEqual(result['state'],'submitting');self.assertTrue(result['reconciling']);self.assertTrue(restarted.operation_report()['operations'][0]['acceptance_reconciling']);self.assertEqual(len(self.calls),1)
 def test_concurrent_duplicate_submit_is_one_original_post(self):
  gateway=self.gateway()
  with ThreadPoolExecutor(max_workers=12) as pool:results=list(pool.map(lambda _:gateway.submit(envelope()),range(40)))
  self.assertEqual(len(self.calls),1);self.assertEqual(gateway.audit()['attempts'],1);self.assertTrue(all(r['state'] in {'submitting','processing'} for r in results))
 def test_paced_poll_authoritative_credits_are_never_fiat_and_outputs_quarantined(self):
  def handler(request):
   if request.method=='POST':return httpx.Response(200,json={'id':REMOTE})
   return httpx.Response(200,json={'id':REMOTE,'status':'SUCCEEDED','cost':{'credits':60},'estimatedCost':999.9,'output':['https://outputs.vendor.test/video.mp4']})
  gateway=self.gateway(handler);gateway.submit(envelope());result=gateway.poll('request_test','workspace_alpha');self.assertEqual(result['state'],'completed');self.assertEqual(result['provider_usage'],{'unit':'vendor_credits','units':60,'authoritative':True});self.assertIsNone(result['amount_minor']);self.assertEqual(result['outputs'][0]['validation_state'],'quarantined')
  gateway.poll('request_test','workspace_alpha');self.assertEqual(len(self.calls),2)
 def test_malformed_scope_or_output_url_never_published(self):
  for data in [{'id':'wrong','status':'RUNNING'},{'id':REMOTE,'status':'SUCCEEDED','output':['https://127.0.0.1/secret']},{'id':REMOTE,'status':'SUCCEEDED','output':['http://outputs.vendor.test/video.mp4']},{'id':REMOTE,'status':'SUCCEEDED','output':['https://outputs.vendor.test/a','https://outputs.vendor.test/b']}]:
   self.path.unlink(missing_ok=True);gateway=self.gateway(lambda request:httpx.Response(200,json={'id':REMOTE} if request.method=='POST' else data));gateway.submit(envelope());result=gateway.poll('request_test','workspace_alpha');self.assertEqual(result['state'],'processing');self.assertEqual(result['outputs'],[]);self.assertIsNotNone(result['error'])
 def test_cancel_while_post_awaits_ack_cancels_original_remote_id(self):
  entered=threading.Event();finish=threading.Event()
  def handler(request):
   if request.method=='POST':entered.set();self.assertTrue(finish.wait(3));return httpx.Response(200,json={'id':REMOTE})
   self.assertEqual(request.method,'DELETE');return httpx.Response(204)
  gateway=self.gateway(handler)
  with ThreadPoolExecutor(max_workers=1) as pool:
   pending=pool.submit(gateway.submit,envelope());self.assertTrue(entered.wait(3));gateway.cancel('request_test','workspace_alpha');finish.set();result=pending.result(3)
  self.assertEqual(result['state'],'cancelled');self.assertEqual([r.method for r in self.calls],['POST','DELETE']);self.assertIsNone(result['amount_minor'])
 def test_terminal_poll_cannot_regress_to_running(self):
  statuses=iter([{'id':REMOTE,'status':'SUCCEEDED','cost':{'credits':55},'output':['https://outputs.vendor.test/a.mp4']},{'id':REMOTE,'status':'RUNNING'}])
  gateway=self.gateway(lambda request:httpx.Response(200,json={'id':REMOTE} if request.method=='POST' else next(statuses)));gateway.submit(envelope());first=gateway.poll('request_test','workspace_alpha');self.now+=5;second=gateway.poll('request_test','workspace_alpha');self.assertEqual(second['state'],'completed');self.assertEqual(second['outputs'],first['outputs']);self.assertEqual(second['provider_usage'],first['provider_usage'])
 def test_first_terminal_winner_preserves_status_outputs_and_usage(self):
  gateway=self.gateway();gateway.submit(envelope())
  first=gateway._record_result('request_test','workspace_alpha',{'state':'completed','remote_id':REMOTE,'provider_usage':{'unit':'vendor_credits','units':60,'authoritative':True},'outputs':[{'url':'https://outputs.vendor.test/a.mp4','validation_state':'quarantined'}]})
  for state in ['failed','cancelled','processing','completed']:
   result=gateway._record_result('request_test','workspace_alpha',{'state':state,'remote_id':REMOTE,'provider_usage':{'unit':'vendor_credits','units':999,'authoritative':True},'outputs':[]})
   self.assertEqual(result,first)
  self.assertEqual(gateway.cancel('request_test','workspace_alpha'),first);self.assertEqual(len(self.calls),1)
  with sqlite3.connect(self.path) as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM live_receipts WHERE disposition='ignored_after_terminal'").fetchone()[0],4)
 def test_original_account_and_region_cannot_switch_during_reconciliation(self):
  gateway=self.gateway();gateway.submit(envelope());gateway.policies['runway']=replace(policy(),account_id='different-account');self.assert_code('PROVIDER_SCOPE_CHANGED',gateway.poll,'request_test','workspace_alpha');self.assertEqual(len(self.calls),1)
 def test_lyria_fixed_sync_wire_decode_and_private_purge(self):
  audio=wav(32.8)
  gateway=self.gateway(lambda _:httpx.Response(200,json={'predictions':[{'audioContent':base64.b64encode(audio).decode(),'mimeType':'audio/wav'}]}));result=gateway.submit(envelope('vertex-lyria'))
  request=self.calls[0];self.assertEqual(str(request.url),'https://aiplatform.googleapis.com/v1/projects/synthetic-project/locations/global/publishers/google/models/lyria-002:predict');self.assertEqual(json.loads(request.content)['parameters'],{'sample_count':1})
  self.assertEqual(result['delivered_duration_ms'],32800);self.assertIsNone(result['provider_usage']);self.assertIsNone(result['amount_minor']);self.assertEqual(result['outputs'][0]['sha256'],hashlib.sha256(audio).hexdigest());self.assertEqual(len(list((self.path.parent/'quarantine').iterdir())),1)
  gateway.purge('request_test','workspace_alpha');self.assertFalse(list((self.path.parent/'quarantine').iterdir()));self.assertEqual(gateway.submit(envelope('vertex-lyria'))['outputs'],[]);self.assertEqual(len(self.calls),1)
 def test_lyria_lost_ack_is_not_replayed_or_claimed_cancellable(self):
  def lost(_):raise httpx.ReadTimeout('synthetic lost response')
  gateway=self.gateway(lost);e=envelope('vertex-lyria');result=gateway.submit(e);self.assertEqual(result['state'],'external_unknown');result=gateway.cancel('request_test','workspace_alpha');self.assertTrue(result['cancel_requested']);self.assertEqual(result['state'],'external_unknown');gateway.poll('request_test','workspace_alpha');gateway.submit(e);self.assertEqual(len(self.calls),1)
 def test_lyria_rejects_wrong_mime_duration_payload_and_undeclared_controls(self):
  adapter=VertexLyria()
  for audio in [wav(29),wav(33),wav(30,24000),wav(30)+b'trailing',b'not audio']:
   with self.assertRaises(ProviderError):validate_lyria_wav(audio)
  for data in [{'predictions':[]},{'predictions':[None]},{'predictions':[{'audioContent':'invalid','mimeType':'audio/mpeg'}]},{'model':'another-model','predictions':[]}]:
   with self.assertRaises(ProviderError):adapter.parse_submit(data,policy('vertex-lyria'))
  for extra in ['lyrics','duration_seconds','vocals']:
   e=envelope('vertex-lyria');e['parameters'][extra]='not permitted'
   with self.assertRaises(ProviderError):self.gateway().submit(e)
 def invoice(self,**changes):
  value={'invoice_id':'invoice_test','line_id':'line1','request_id':'request_test','workspace_id':'workspace_alpha','provider_id':'runway','account_id':'test-account','operation_id':REMOTE,'currency':'USD','amount_minor':40,'source_sha256':'a'*64,'allocation':'operation','line_type':'charge'};value.update(changes);return value
 def proof(self,gateway,value):
  signature=hmac.new(b'synthetic-invoice-key',canonical(value).encode(),hashlib.sha256).hexdigest();return gateway.reconcile_invoice(value,signature)
 def test_invoice_is_authenticated_allocated_cumulative_and_duplicate_safe(self):
  gateway=self.gateway();gateway.submit(envelope());self.assert_code('INVOICE_AUTH',gateway.reconcile_invoice,self.invoice(),'forged');first=self.proof(gateway,self.invoice());self.assertEqual(first['amount_minor'],40);self.proof(gateway,self.invoice());self.assertEqual(gateway.audit()['invoice_lines'],1)
  self.assertEqual(self.proof(gateway,self.invoice(line_id='line2',amount_minor=20))['amount_minor'],60)
  self.assertEqual(self.proof(gateway,self.invoice(line_id='credit1',line_type='credit',amount_minor=10))['amount_minor'],50)
  self.assert_code('INVOICE_CONFLICT',self.proof,gateway,self.invoice(amount_minor=41))
  self.assertEqual(self.proof(gateway,self.invoice(line_id='aggregate',allocation='aggregate',operation_id=None,amount_minor=900))['amount_minor'],50)
 def test_aggregate_invoice_does_not_invent_per_operation_cost(self):
  gateway=self.gateway();gateway.submit(envelope());result=self.proof(gateway,self.invoice(allocation='aggregate',operation_id=None));self.assertIsNone(result['amount_minor']);self.assertTrue(result['fiat_reconciling']);self.assertEqual(result['invoice_state'],'unallocated')
 def test_authoritative_cost_variance_opens_new_submission_circuit(self):
  gateway=self.gateway();gateway.submit(envelope());result=self.proof(gateway,self.invoice(amount_minor=66));self.assertEqual(result['amount_minor'],66);self.assertEqual(result['invoice_state'],'verified_over_cap');self.assert_code('CIRCUIT_OPEN',gateway.submit,envelope(ident='request_another'));self.assertEqual(len(self.calls),1)
 def test_purge_during_sync_generation_cannot_repopulate_payload(self):
  entered=threading.Event();finish=threading.Event();audio=wav()
  def handler(_):entered.set();self.assertTrue(finish.wait(3));return httpx.Response(200,json={'predictions':[{'audioContent':base64.b64encode(audio).decode(),'mimeType':'audio/wav'}]})
  gateway=self.gateway(handler)
  with ThreadPoolExecutor(max_workers=1) as pool:
   pending=pool.submit(gateway.submit,envelope('vertex-lyria'));self.assertTrue(entered.wait(3));gateway.purge('request_test','workspace_alpha');finish.set();result=pending.result(3)
  self.assertEqual(result['state'],'cancelled');self.assertEqual(result['outputs'],[]);self.assertTrue(result['payload_purged']);self.assertFalse((self.path.parent/'quarantine').exists())
if __name__=='__main__':unittest.main()
