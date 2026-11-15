"""Injected official-protocol responses; no Stripe/Apple/Google account is used."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace as Obj
from urllib.parse import parse_qs
from uuid import UUID

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest
from services.api.payment_channels import AppleSandbox,GooglePlaySandbox,GooglePushVerifier,PaymentError,ServiceAccountToken,StripeSandbox,owner_token

OWNER='d4683e04-0757-4ca4-8fc5-1c17dddaaf79'
PRICES={'pack_1000':{'price_id':'price_test_pack','amount_minor':1000},'plan_creator':{'price_id':'price_test_creator','amount_minor':1999}}


def stripe_payload(product='pack_1000'):
    return {'id':'cs_test_independent','object':'checkout.session','livemode':False,'payment_status':'paid','client_reference_id':OWNER,'metadata':{'tulshe_product':product,'tulshe_owner':OWNER},'line_items':{'data':[{'quantity':1,'price':{'id':PRICES[product]['price_id']}}]},'amount_total':PRICES[product]['amount_minor'],'currency':'usd','customer':'cus_independent','subscription':None,'payment_intent':{'id':'pi_independent','latest_charge':{'id':'ch_independent','amount':PRICES[product]['amount_minor'],'amount_refunded':0,'refunded':False,'disputed':False,'livemode':False}}}


def stripe_adapter(payload=None):
    observed=[]
    def handler(request):
        observed.append(request)
        return httpx.Response(200,json=deepcopy(payload) if payload is not None else {'id':'cs_test_independent','url':'https://checkout.stripe.com/c/pay/synthetic'})
    client=httpx.Client(transport=httpx.MockTransport(handler))
    return StripeSandbox('sk_test_independent','whsec_independent',PRICES,http=client),client,observed


def signed_stripe(raw,stamp=1700000000):
    mac=hmac.new(b'whsec_independent',str(stamp).encode()+b'.'+raw,hashlib.sha256).hexdigest()
    return f't={stamp},v1={mac}'


def test_store_binding_token_is_opaque_stable_and_identity_workspace_specific():
    first=owner_token('qa_user','qa_workspace')
    assert UUID(first) and first==owner_token('qa_user','qa_workspace')
    assert first!=owner_token('qa_other','qa_workspace') and first!=owner_token('qa_user','qa_other')
    assert 'qa_' not in first


def test_stripe_checkout_uses_registered_price_binding_and_stable_idempotency_key():
    service,client,observed=stripe_adapter()
    try:
        result=service.checkout('plan_creator',OWNER,'http://localhost:5173/#/account','immutable-checkout-key')
        assert result['id'].startswith('cs_test_')
        request=observed[0];fields=parse_qs(request.content.decode())
        assert request.url.host=='api.stripe.com' and request.method=='POST'
        assert request.headers['idempotency-key']=='immutable-checkout-key'
        assert request.headers['authorization']=='Bearer sk_test_independent'
        assert fields['mode']==['subscription'] and fields['line_items[0][price]']==['price_test_creator']
        assert fields['client_reference_id']==fields['metadata[tulshe_owner]']==fields['subscription_data[metadata][tulshe_owner]']==[OWNER]
        with pytest.raises(PaymentError):service.checkout('unregistered',OWNER,'http://localhost/','unused')
        assert len(observed)==1
    finally:client.close()


@pytest.mark.parametrize('mutation',['signature','expired','livemode','array'])
def test_stripe_webhook_requires_exact_bytes_signature_time_test_environment_and_object(mutation):
    service,client,_=stripe_adapter()
    raw=json.dumps([] if mutation=='array' else {'id':'evt_independent','livemode':mutation=='livemode'}).encode()
    signature=signed_stripe(raw)
    if mutation=='signature':raw+=b' '
    try:
        with pytest.raises(PaymentError):service.notification(raw,signature,clock=lambda:1700001000 if mutation=='expired' else 1700000000)
    finally:client.close()


def test_stripe_verified_pack_comes_from_canonical_server_fields():
    service,client,observed=stripe_adapter(stripe_payload())
    try:
        result=service.canonical('cs_test_independent')
        assert result.transaction_id=='cs_test_independent' and result.product_id=='pack_1000' and result.owner_token==OWNER
        assert result.state=='verified' and result.amount_minor==1000 and result.currency=='USD'
        assert observed[0].method=='GET' and observed[0].url.path=='/v1/checkout/sessions/cs_test_independent'
        assert not observed[0].content
    finally:client.close()


@pytest.mark.parametrize('change',[{'livemode':True},{'client_reference_id':'another-owner'},{'amount_total':True},{'amount_total':999},{'currency':'eur'},{'line_items':{'data':[{'quantity':2,'price':{'id':'price_test_pack'}}]}},{'metadata':{'tulshe_product':'unregistered','tulshe_owner':OWNER}}])
def test_stripe_ineligible_canonical_pack_fields_fail_closed(change):
    payload=stripe_payload();payload.update(change);service,client,_=stripe_adapter(payload)
    try:
        with pytest.raises(PaymentError):service.canonical('cs_test_independent')
    finally:client.close()


@pytest.mark.parametrize('status,expected',[('active','verified'),('past_due','grace'),('unpaid','grace'),('canceled','expired'),('incomplete_expired','expired')])
def test_stripe_subscription_reads_expanded_invoice_period_and_cancellation(status,expected):
    payload=stripe_payload('plan_creator');start=int(time.time())-60;end=start+86400
    payload['subscription']={'id':'sub_independent','status':status,'cancel_at_period_end':True,'items':{'data':[{'current_period_start':start,'current_period_end':end}]},'latest_invoice':{'id':'in_independent','amount_paid':1999,'currency':'usd','status':'paid'}}
    service,client,_=stripe_adapter(payload)
    try:
        result=service.canonical('cs_test_independent')
        assert result.subscription_id=='sub_independent' and result.transaction_id=='in_independent'
        assert result.state==expected and result.cancel_at_period_end is True
        assert datetime.fromisoformat(result.period_end).timestamp()==end
    finally:client.close()


def google_payload(subscription=False):
    if subscription:return {'testPurchase':{},'lineItems':[{'productId':'creator_monthly','latestSuccessfulOrderId':'GPA.test.renewal','expiryTime':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()}],'externalAccountIdentifiers':{'obfuscatedExternalAccountId':OWNER},'subscriptionState':'SUBSCRIPTION_STATE_ACTIVE','startTime':(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()}
    return {'testPurchaseContext':{'fopType':'TEST'},'productLineItem':[{'productId':'pack1000','productOfferDetails':{'quantity':1,'refundableQuantity':1}}],'obfuscatedExternalAccountId':OWNER,'purchaseStateContext':{'purchaseState':'PURCHASED'},'orderId':'GPA.test.pack','purchaseCompletionTime':datetime.now(timezone.utc).isoformat()}


def google_adapter(payload):
    observed=[]
    def handler(request):observed.append(request);return httpx.Response(200,json=payload)
    client=httpx.Client(transport=httpx.MockTransport(handler))
    service=GooglePlaySandbox('com.example.tulshe',{'pack1000':{'product_id':'pack_1000','amount_minor':1000},'creator_monthly':{'product_id':'plan_creator','amount_minor':1999}},lambda:'synthetic-oauth-token',http=client)
    return service,client,observed


@pytest.mark.parametrize('subscription',[False,True])
def test_google_v2_canonical_purchase_binds_account_without_inventing_fiat(subscription):
    service,client,observed=google_adapter(google_payload(subscription))
    try:
        result=service.canonical('independent-token','creator_monthly' if subscription else 'pack1000')
        assert result.state=='verified' and result.owner_token==OWNER and result.fiat_verified is False
        assert result.amount_minor is None and result.currency is None
        assert observed[0].url.host=='androidpublisher.googleapis.com' and observed[0].method=='GET'
        assert '/purchases/subscriptionsv2/tokens/' in observed[0].url.path if subscription else '/purchases/productsv2/tokens/' in observed[0].url.path
        assert observed[0].headers['authorization']=='Bearer synthetic-oauth-token' and not observed[0].content
    finally:client.close()


@pytest.mark.parametrize('change',[{'testPurchaseContext':None},{'obfuscatedExternalAccountId':''},{'productLineItem':[{'productId':'wrong','productOfferDetails':{'quantity':1}}]},{'productLineItem':[{'productId':'pack1000','productOfferDetails':{'quantity':2}}]},{'orderId':None}])
def test_google_unbound_wrong_sku_quantity_or_nontest_purchases_are_rejected(change):
    payload=google_payload();payload.update(change);service,client,_=google_adapter(payload)
    try:
        with pytest.raises(PaymentError):service.canonical('independent-token','pack1000')
    finally:client.close()


@pytest.mark.parametrize('state,expected',[('SUBSCRIPTION_STATE_IN_GRACE_PERIOD','grace'),('SUBSCRIPTION_STATE_ON_HOLD','expired'),('SUBSCRIPTION_STATE_EXPIRED','expired'),('SUBSCRIPTION_STATE_PENDING','pending'),('SUBSCRIPTION_STATE_CANCELED','verified')])
def test_google_subscription_states_and_cancel_at_period_end(state,expected):
    payload=google_payload(True);payload['subscriptionState']=state;service,client,_=google_adapter(payload)
    try:
        result=service.canonical('independent-token','creator_monthly');assert result.state==expected
        assert result.cancel_at_period_end==(state=='SUBSCRIPTION_STATE_CANCELED')
    finally:client.close()


def test_google_pubsub_push_verifies_signed_jwt_audience_issuer_and_service_email():
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    jwk=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()));jwk.update(kid='qa-push-key',alg='RS256',use='sig')
    client=httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'keys':[jwk]})))
    verifier=GooglePushVerifier('https://tulshe.example.test/push','push@example.test',http=client)
    claims={'iss':'https://accounts.google.com','aud':'https://tulshe.example.test/push','iat':int(time.time()),'exp':int(time.time())+300,'email':'push@example.test','email_verified':True}
    try:
        encoded=jwt.encode(claims,key,algorithm='RS256',headers={'kid':'qa-push-key'})
        assert verifier('Bearer '+encoded)['email']=='push@example.test'
        for update in [{'aud':'wrong'},{'email':'wrong@example.test'},{'email_verified':False},{'exp':1},{'iss':'https://attacker.example.test'}]:
            bad=jwt.encode({**claims,**update},key,algorithm='RS256',headers={'kid':'qa-push-key'})
            with pytest.raises(PaymentError):verifier('Bearer '+bad)
    finally:client.close()


def apple_fixture(**changes):
    now=int(time.time()*1000)
    return Obj(environment='Sandbox',bundleId='com.example.tulshe',productId='creator_monthly',appAccountToken=OWNER,revocationDate=None,expiresDate=now+86400000,price=19990,currency='USD',originalTransactionId='apple-original',transactionId='apple-transaction',purchaseDate=now-86400000,**changes)


def apple_adapter(data):
    observed=[]
    class Verifier:
        def verify_and_decode_signed_transaction(self,payload):observed.append(('verified',payload));return data
        def verify_and_decode_renewal_info(self,payload):return Obj(originalTransactionId='apple-original',autoRenewStatus=0,gracePeriodExpiresDate=int(time.time()*1000)+300000)
    class API:
        def get_transaction_info(self,ident):observed.append(('canonical-read',ident));return Obj(signedTransactionInfo='verified-signed-transaction')
        def get_all_subscription_statuses(self,ident):return Obj(data=[Obj(lastTransactions=[Obj(signedTransactionInfo='verified-signed-latest',status=1,signedRenewalInfo='verified-signed-renewal')])])
    return AppleSandbox(Verifier(),API(),{'creator_monthly':{'product_id':'plan_creator','amount_minor':1999}},'com.example.tulshe'),observed


def test_apple_adapter_consumes_verified_sdk_transaction_and_canonical_renewal():
    service,observed=apple_adapter(apple_fixture());result=service.canonical('apple-transaction')
    assert observed[0]==('canonical-read','apple-transaction') and any(name=='verified' for name,_ in observed)
    assert result.state=='verified' and result.product_id=='plan_creator' and result.owner_token==OWNER
    assert result.amount_minor==1999 and result.subscription_id=='apple-original' and result.cancel_at_period_end is True


@pytest.mark.parametrize('field,value',[('environment','Production'),('bundleId','wrong.bundle'),('appAccountToken',None),('productId','unknown'),('price',19991),('currency','EUR')])
def test_apple_adapter_rejects_ineligible_verified_payload_fields(field,value):
    data=apple_fixture();setattr(data,field,value);service,_=apple_adapter(data)
    with pytest.raises(PaymentError):service.canonical('apple-transaction')


def test_workload_service_account_oauth_assertion_is_scoped_short_lived_and_cached(tmp_path):
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    pem=private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode()
    credentials=tmp_path/'synthetic-service-account.json';credentials.write_text(json.dumps({'type':'service_account','client_email':'workload@example.test','private_key':pem,'private_key_id':'qa-key'}))
    observed=[]
    def handler(request):
        observed.append(request);fields=parse_qs(request.content.decode());encoded=fields['assertion'][0]
        verified=jwt.decode(encoded,private.public_key(),algorithms=['RS256'],audience='https://oauth2.googleapis.com/token')
        assert verified['scope']=='https://www.googleapis.com/auth/androidpublisher'
        assert verified['exp']-verified['iat']==3600 and verified['iss']=='workload@example.test'
        return httpx.Response(200,json={'access_token':'synthetic-short-lived-token','expires_in':3600,'token_type':'Bearer'})
    client=httpx.Client(transport=httpx.MockTransport(handler))
    try:
        provider=ServiceAccountToken(credentials,http=client)
        assert provider()==provider()=='synthetic-short-lived-token' and len(observed)==1
    finally:client.close()


@pytest.mark.parametrize('payload',[{'metadata':None},{'line_items':{'data':None}},{'line_items':{'data':[None]}},{'currency':None}])
def test_malformed_stripe_canonical_nested_fields_are_typed_rejections(payload):
    value=stripe_payload();value.update(payload);service,client,_=stripe_adapter(value)
    try:
        with pytest.raises(PaymentError):service.canonical('cs_test_independent')
    finally:client.close()


def test_nonjson_canonical_success_is_a_typed_rejection():
    client=httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,content=b'not-json')))
    service=StripeSandbox('sk_test_independent','whsec_independent',PRICES,http=client)
    try:
        with pytest.raises(PaymentError):service.canonical('cs_test_independent')
    finally:client.close()


def test_payment_gate_requires_effective_policy_explicit_enablement_and_qualification(tmp_path,monkeypatch):
    from services.api import commerce
    monkeypatch.delenv('TULSHE_PAYMENT_POLICY_FILE',raising=False);monkeypatch.setenv('TULSHE_PAYMENT_SANDBOX_ENABLED','1')
    with pytest.raises(PaymentError):commerce.channel_config('stripe')
    file=tmp_path/'synthetic-policy.json';monkeypatch.setenv('TULSHE_PAYMENT_POLICY_FILE',str(file))
    current=datetime.now(timezone.utc)
    base={'version':'qa-policy-v1','effective_from':(current-timedelta(days=1)).isoformat(),'expires_at':(current+timedelta(days=1)).isoformat(),'channels':{'stripe':{'enabled':True,'sandbox_qualified':True,'skus':PRICES}}}
    file.write_text(json.dumps(base));assert commerce.channel_config('stripe')['enabled'] is True
    for changed in [{'enabled':False,'sandbox_qualified':True},{'enabled':True,'sandbox_qualified':False},{'enabled':1,'sandbox_qualified':True}]:
        value=deepcopy(base);value['channels']['stripe'].update(changed);file.write_text(json.dumps(value))
        with pytest.raises(PaymentError):commerce.channel_config('stripe')
    for change in [{'effective_from':(current+timedelta(days=1)).isoformat()},{'expires_at':(current-timedelta(days=1)).isoformat()}]:
        value={**base,**change};file.write_text(json.dumps(value))
        with pytest.raises(PaymentError):commerce.channel_config('stripe')


@pytest.mark.parametrize('refund,state',[(0,'verified'),(250,'verified'),(1000,'refunded')])
def test_stripe_partial_and_full_refund_are_canonical_amounts_not_checkout_return_states(refund,state):
    payload=stripe_payload();payload['payment_intent']['latest_charge']['amount_refunded']=refund
    service,client,_=stripe_adapter(payload)
    try:
        result=service.canonical('cs_test_independent')
        assert result.state==state and result.refunded_minor==refund and result.revocation_milli_percent==refund*100
        assert {'cs_test_independent','pi_independent','ch_independent'}<=set(result.related_ids)
    finally:client.close()


def test_stripe_disputed_paid_charge_is_revoked():
    payload=stripe_payload();payload['payment_intent']['latest_charge']['disputed']=True
    service,client,_=stripe_adapter(payload)
    try:assert service.canonical('cs_test_independent').state=='revoked'
    finally:client.close()


def test_google_cancelled_canonical_pack_revokes_previous_grant():
    payload=google_payload();payload['purchaseStateContext']['purchaseState']='CANCELLED'
    service,client,_=google_adapter(payload)
    try:assert service.canonical('independent-token','pack1000').state=='revoked'
    finally:client.close()


def test_apple_prorated_signed_revocation_preserves_partial_not_full_reversal():
    data=apple_fixture();data.revocationDate=int(time.time()*1000);data.revocationPercentage=25000
    service,_=apple_adapter(data);result=service.canonical('apple-transaction')
    assert result.state=='verified' and result.revocation_milli_percent==25000
    assert result.fiat_verified is False,'Signed display price is not a verified financial-report cash event'


def test_invalid_apple_sdk_verification_and_upstream_timeouts_remain_typed():
    service,_=apple_adapter(apple_fixture())
    def failed(*args):raise ValueError('Independent invalid signed payload fixture')
    service.verifier.verify_and_decode_signed_transaction=failed
    with pytest.raises(PaymentError):service.canonical('apple-transaction')
    client=httpx.Client(transport=httpx.MockTransport(lambda request:(_ for _ in ()).throw(httpx.ReadTimeout('Independent timeout',request=request))))
    stripe=StripeSandbox('sk_test_independent','whsec_independent',PRICES,http=client)
    try:
        with pytest.raises(PaymentError):stripe.canonical('cs_test_independent')
    finally:client.close()
