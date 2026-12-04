"""Public routes through ASGI with real PostgreSQL and fake official transport."""
from copy import deepcopy
import hashlib,hmac,json,time
from uuid import uuid4
from fastapi.testclient import TestClient
import httpx
import psycopg
import pytest
from services.api import commerce
from services.api.main import app
from services.api.payment_channels import StripeSandbox,owner_token
from q0.test_ledger_integration import reconcile
from q16.test_channel_adapters import PRICES,stripe_payload


def headers(owner):
    return {'Authorization':owner.client.headers['Authorization'],'X-Workspace-ID':owner.workspace_id}


def signature(raw):
    stamp=int(time.time());mac=hmac.new(b'whsec_independent',str(stamp).encode()+b'.'+raw,hashlib.sha256).hexdigest()
    return f't={stamp},v1={mac}'


def test_default_real_payment_channels_are_disabled_and_cannot_grant_client_credits(wallet_factory,monkeypatch):
    owner=wallet_factory(allowance=10);monkeypatch.delenv('TULSHE_PAYMENT_POLICY_FILE',raising=False)
    monkeypatch.delenv('TULSHE_PAYMENT_SANDBOX_ENABLED',raising=False)
    with TestClient(app) as client:
        config=client.get('/v1/billing/config',headers=headers(owner))
        assert config.status_code==200,config.text
        assert config.json()['server_verified_entitlements'] is True
        assert all(row['enabled'] is False and row['products']==[] and row['production_enabled'] is False for row in config.json()['channels'].values())
        denied=client.post('/v1/purchases/verify',headers=headers(owner),json={'channel':'stripe','transaction_id':'cs_test_unverified','product_id':'pack_1000','receipt':'client-success-is-not-a-receipt'})
        assert denied.status_code==409,denied.text
        assert client.get('/v1/billing/credits',headers=headers(owner)).json()['available_credits']==10


def test_stripe_public_verify_and_charge_refund_webhook_read_bound_canonical_truth_once(wallet_factory,verification_dsn,monkeypatch):
    owner=wallet_factory(allowance=0,paid=0);suffix=uuid4().hex
    payload=stripe_payload();payload['id']='cs_test_'+suffix
    token=owner_token(owner.user_id,owner.workspace_id);payload['client_reference_id']=token;payload['metadata']['tulshe_owner']=token
    payload['payment_intent']['id']='pi_'+suffix;payload['payment_intent']['latest_charge']['id']='ch_'+suffix
    observed=[]
    def vendor(request):
        observed.append(request)
        assert request.url.host=='api.stripe.com' and request.method=='GET'
        assert request.url.path.endswith('/'+payload['id'])
        return httpx.Response(200,json=deepcopy(payload))
    upstream=httpx.Client(transport=httpx.MockTransport(vendor));service=StripeSandbox('sk_test_independent','whsec_independent',PRICES,http=upstream)
    monkeypatch.setattr(commerce,'adapter',lambda channel:service)
    monkeypatch.setattr(commerce,'_qualified_skus',lambda:PRICES)
    monkeypatch.setattr(commerce,'_qualified_policy_hash',lambda:'a'*64)
    body={'channel':'stripe','transaction_id':payload['id'],'product_id':'pack_1000','receipt':'opaque-client-reference'}
    try:
        with TestClient(app) as client:
            first=client.post('/v1/purchases/verify',headers=headers(owner),json=body)
            assert first.status_code==200 and first.json()['status']=='verified',first.text
            assert client.post('/v1/purchases/verify',headers=headers(owner),json=body).status_code==200
            assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==1000
            payload['payment_intent']['latest_charge']['amount_refunded']=1000
            notice={'id':'evt_'+suffix,'livemode':False,'type':'charge.refunded','data':{'object':{'id':'ch_'+suffix,'object':'charge','payment_intent':'pi_'+suffix,'metadata':{'tulshe_owner':'untrusted-notification-metadata'}}}}
            raw=json.dumps(notice,separators=(',',':')).encode()
            for _ in range(2):
                handled=client.post('/v1/webhooks/stripe',content=raw,headers={'Stripe-Signature':signature(raw),'Content-Type':'application/json'})
                assert handled.status_code==200 and handled.json()['reconciled']==1,handled.text
            assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==0
            bad=client.post('/v1/webhooks/stripe',content=raw+b' ',headers={'Stripe-Signature':signature(raw)})
            assert bad.status_code==401,bad.text
            unbound={'id':'evt_unbound_'+suffix,'livemode':False,'data':{'object':{'object':'charge','id':'ch_unbound_'+suffix,'payment_intent':'pi_unbound_'+suffix}}}
            raw_unbound=json.dumps(unbound).encode();count=len(observed)
            ignored=client.post('/v1/webhooks/stripe',content=raw_unbound,headers={'Stripe-Signature':signature(raw_unbound)})
            assert ignored.status_code==200 and ignored.json()['reconciled']==0 and len(observed)==count,ignored.text
        with psycopg.connect(verification_dsn) as conn:
            assert conn.execute('SELECT count(*) FROM channel_observations WHERE transaction_id=%s',('stripe:'+payload['id'],)).fetchone()[0]==2
            assert conn.execute('SELECT sum(amount_minor) FROM fiat_events WHERE transaction_id=%s',('stripe:'+payload['id'],)).fetchone()[0]==0
        reconcile(verification_dsn,owner.workspace_id)
    finally:upstream.close()


def test_free_workspace_cannot_start_a_new_real_credit_pack_checkout(wallet_factory,monkeypatch):
    owner=wallet_factory(allowance=100,plan='free')
    class FakeStripe:
        def checkout(self,*args):return {'id':'cs_test_should_not_start','url':'https://checkout.stripe.com/c/pay/synthetic'}
    calls=[]
    def adapter(channel):calls.append(channel);return FakeStripe()
    monkeypatch.setattr(commerce,'adapter',adapter)
    monkeypatch.setattr(commerce,'_qualified_skus',lambda:PRICES)
    monkeypatch.setattr(commerce,'_qualified_policy_hash',lambda:'a'*64)
    with TestClient(app) as client:
        response=client.post('/v1/billing/checkout',headers=headers(owner),json={'product_id':'pack_1000','channel':'stripe'})
    assert response.status_code==403,response.text
    assert calls==[],'Ineligible pack checkout contacted the vendor before checking the plan'


def test_stripe_checkout_idempotency_preserves_product_user_and_pending_response(wallet_factory,verification_dsn,monkeypatch):
    owner=wallet_factory(allowance=10);other=wallet_factory(allowance=1)
    with psycopg.connect(verification_dsn) as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'billing_manager')",(owner.workspace_id,other.user_id))
    calls=[]
    class FakeStripe:
        def checkout(self,product,owner_token,return_url,key):
            calls.append((product,owner_token,return_url,key))
            return {'id':'cs_test_'+uuid4().hex,'url':'https://checkout.stripe.com/c/pay/synthetic'}
    monkeypatch.setattr(commerce,'adapter',lambda channel:FakeStripe())
    monkeypatch.setattr(commerce,'_qualified_skus',lambda:PRICES)
    monkeypatch.setattr(commerce,'_qualified_policy_hash',lambda:'a'*64)
    key='checkout-v2:q16-'+uuid4().hex;scoped={**headers(owner),'Idempotency-Key':key}
    body={'product_id':'pack_1000','channel':'stripe'}
    with TestClient(app) as client:
        missing=client.post('/v1/billing/checkout',headers=headers(owner),json=body)
        assert missing.status_code==422 and calls==[],missing.text
        first=client.post('/v1/billing/checkout',headers=scoped,json=body)
        second=client.post('/v1/billing/checkout',headers=scoped,json=body)
        assert first.status_code==second.status_code==200 and first.json()==second.json(),(first.text,second.text)
        assert first.json()['status']=='pending' and first.json()['requires_server_confirmation'] is True
        assert len(calls)==1 and calls[0][3] and key not in calls[0][3]
        assert client.get('/v1/billing/credits',headers=headers(owner)).json()['available_credits']==10
        changed=client.post('/v1/billing/checkout',headers=scoped,json={**body,'product_id':'pack_3000'})
        assert changed.status_code==409,changed.text
        changed_user=client.post('/v1/billing/checkout',headers={**headers(other),'X-Workspace-ID':owner.workspace_id,'Idempotency-Key':key},json=body)
        assert changed_user.status_code==409,changed_user.text
        assert len(calls)==1
