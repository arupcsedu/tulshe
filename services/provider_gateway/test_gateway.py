import copy
import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path
from .gateway import ProviderError,ProviderGateway

def envelope(request="request_fixture"):
    return {"schema_version":"1.0.0","request_id":request,"attempt_id":"attempt_fixture","job_id":"job_fixture","reservation_id":"reservation_fixture","provider_id":"fixture-provider","model_id":"external-video-fixture","region":"us","rate_revision":"fixture-rate-v1","max_spend_minor":65,"currency":"USD","max_units":5,"unit":"seconds","consent":{"accepted":True,"provider":"fixture-provider","region":"us","policy_version":"fixture-consent-v1"},"asset_refs":[],"input":{"prompt":"A synthetic test clip"},"deadline":"2100-01-01T00:00:00Z"}
class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/"gateway.sqlite";self.g=ProviderGateway(self.path,clock=lambda:1800000000,callback_secret=b"fixture-secret")
    def tearDown(self):self.temp.cleanup()
    def test_lost_ack_restart_no_duplicate(self):
        self.assertTrue(self.g.submit(envelope(),simulate_lost_ack=True)["reconciling"])
        self.g=ProviderGateway(self.path,clock=lambda:1800000000)
        self.assertTrue(self.g.submit(envelope())["reconciling"])
        self.assertEqual(self.g.poll("request_fixture")["state"],"processing")
        self.assertEqual(self.g.audit()["remote_submits"],1)
        self.assertEqual(self.g.complete_fixture("request_fixture")["state"],"completed")
    def test_changed_body_conflicts(self):
        self.g.submit(envelope());other=envelope();other["input"]["prompt"]="changed"
        with self.assertRaises(ProviderError) as error:self.g.submit(other)
        self.assertEqual(error.exception.code,"IDEMPOTENCY_CONFLICT")
    def test_preflight_no_upstream(self):
        for key,value in [("region","eu"),("max_spend_minor",66),("provider_id","live-vendor"),("rate_revision","old"),("consent",None),("deadline","2020-01-01T00:00:00Z")]:
            request=envelope();request[key]=value
            with self.assertRaises(ProviderError):self.g.submit(request)
        self.assertEqual(self.g.audit()["remote_submits"],0)
    def test_cancel_unknown_reconciles_original(self):
        self.g.submit(envelope(),simulate_lost_ack=True)
        self.assertTrue(self.g.cancel("request_fixture")["reconciling"])
        self.assertEqual(self.g.poll("request_fixture")["state"],"cancelled")
        self.assertEqual(self.g.complete_fixture("request_fixture")["state"],"cancelled")
        self.assertEqual(self.g.audit()["remote_submits"],1)
    def test_callback_replay_and_out_of_order(self):
        initial=self.g.submit(envelope());event={"event_id":"event1","request_id":"request_fixture","remote_id":initial["remote_id"],"state":"completed","usage_units":5,"amount_minor":65,"currency":"USD"}
        def call(event):
            raw=json.dumps(event).encode();timestamp=1800000000;signature=hmac.new(b"fixture-secret",str(timestamp).encode()+b"."+raw,hashlib.sha256).hexdigest();return self.g.callback(raw,signature,timestamp)
        self.assertEqual(call(event)["state"],"completed");self.assertTrue(call(event)["duplicate"])
        event.update(event_id="event2",state="processing",usage_units=0,amount_minor=0)
        self.assertEqual(call(event)["state"],"completed")
        self.assertEqual(self.g.audit()["callbacks"],2)
    def test_signature_usage_and_circuit(self):
        with self.assertRaises(ProviderError):self.g.callback(b"{}","bad",1800000000)
        self.g.suspend("fixture-provider",60)
        with self.assertRaises(ProviderError):self.g.submit(envelope())
        self.assertEqual(self.g.audit()["remote_submits"],0)
    def test_url_and_unminimized_input(self):
        value=envelope();value["asset_refs"]=[{"asset_id":"asset1","url":"https://127.0.0.1/private","expires_at":"2100-01-01T00:00:00Z"}]
        with self.assertRaises(ProviderError):self.g.submit(value)
        value=envelope();value["session_token"]="not-authorized"
        with self.assertRaises(ProviderError):self.g.submit(value)
if __name__=="__main__":unittest.main()
