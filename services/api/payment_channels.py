"""Official sandbox channel adapters. Notifications only trigger canonical reads.

No adapter enables a paid product by itself. Deployment policy, registered SKUs,
server credentials and independent store-sandbox qualification are separate gates.
Transport is injectable for deterministic negative and reconciliation tests.
"""
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib,hmac,json,os,time,uuid
from pathlib import Path
from urllib.parse import quote
import httpx
import jwt
from functools import wraps
from . import config

class PaymentError(ValueError):pass

def channel_errors(function):
    @wraps(function)
    def guarded(*args,**kwargs):
        try:return function(*args,**kwargs)
        except PaymentError:raise
        except Exception as error:raise PaymentError('Channel response failed canonical validation') from None
    return guarded

@dataclass(frozen=True)
class CanonicalPurchase:
    channel:str
    transaction_id:str
    subscription_id:str|None
    product_id:str
    owner_token:str
    state:str
    amount_minor:int|None
    currency:str|None
    period_start:str|None=None
    period_end:str|None=None
    cancel_at_period_end:bool=False
    environment:str='sandbox'
    fiat_verified:bool=True
    customer_id:str|None=None
    related_ids:tuple[str,...]=()
    refunded_minor:int=0
    revocation_milli_percent:int=0

def owner_token(user_id,workspace_id):
    # Opaque stable UUID is suitable for Apple's appAccountToken; no email/PII.
    digest=hmac.new(config.SECRET.encode(),f'purchase-owner:{user_id}:{workspace_id}'.encode(),hashlib.sha256).digest()
    return str(uuid.UUID(bytes=digest[:16],version=4))

def timestamp(value,milliseconds=False):
    if value is None:return None
    if isinstance(value,bool) or not isinstance(value,(int,float)):raise PaymentError('Invalid canonical period')
    return datetime.fromtimestamp(value/(1000 if milliseconds else 1),timezone.utc).isoformat()

@channel_errors
def _json(response):
    if response.status_code not in {200,201}:raise PaymentError('Canonical channel API is unavailable or rejected the request')
    if len(response.content)>1048576:raise PaymentError('Canonical response exceeds the byte cap')
    value=response.json()
    if not isinstance(value,dict):raise PaymentError('Invalid canonical response')
    return value

class StripeSandbox:
    def __init__(self,api_key,webhook_secret,prices,*,http=None,api_version='2025-10-29.clover'):
        if not api_key.startswith('sk_test_') or not webhook_secret.startswith('whsec_'):raise PaymentError('Only configured Stripe test credentials are accepted')
        self.key=api_key;self.secret=webhook_secret;self.prices=prices;self.version=api_version
        self.http=http or httpx.Client(base_url='https://api.stripe.com',timeout=15,follow_redirects=False,trust_env=False)
    def request(self,method,path,**kwargs):
        return _json(self.http.request(method,'https://api.stripe.com/v1'+path,headers={'Authorization':'Bearer '+self.key,'Stripe-Version':self.version,**kwargs.pop('headers',{})},**kwargs))
    @channel_errors
    def checkout(self,product,owner,return_url,attempt_id):
        if product not in self.prices:raise PaymentError('Unregistered Stripe SKU')
        spec=self.prices[product]
        return self.request('POST','/checkout/sessions',headers={'Idempotency-Key':attempt_id},data={'mode':'subscription' if product.startswith('plan_') else 'payment','line_items[0][price]':spec['price_id'],'line_items[0][quantity]':'1','client_reference_id':owner,'metadata[tulshe_owner]':owner,'metadata[tulshe_product]':product,'success_url':return_url,'cancel_url':return_url,**({'subscription_data[metadata][tulshe_owner]':owner,'subscription_data[metadata][tulshe_product]':product} if product.startswith('plan_') else {})})
    @channel_errors
    def portal(self,customer,return_url,attempt_id):
        if not customer.startswith('cus_'):raise PaymentError('Invalid canonical customer')
        return self.request('POST','/billing_portal/sessions',headers={'Idempotency-Key':attempt_id},data={'customer':customer,'return_url':return_url})
    @channel_errors
    def notification(self,raw,signature,*,clock=time.time):
        try:
            values=[part.split('=',1) for part in signature.split(',')];stamp=int(next(v for k,v in values if k=='t'))
            expected=hmac.new(self.secret.encode(),str(stamp).encode()+b'.'+raw,hashlib.sha256).hexdigest()
            if abs(clock()-stamp)>300 or not any(k=='v1' and hmac.compare_digest(v,expected) for k,v in values):raise ValueError()
            event=json.loads(raw)
            if not isinstance(event,dict) or event.get('livemode') is not False or not isinstance(event.get('id'),str):raise ValueError()
            return event
        except (ValueError,StopIteration,TypeError):raise PaymentError('Invalid Stripe webhook signature or environment') from None
    @channel_errors
    def canonical(self,session_id,*,intent_id=None,intent_nonce=None,expected_mode=None):
        if not session_id.startswith('cs_test_'):raise PaymentError('A Stripe test checkout session is required')
        data=self.request('GET','/checkout/sessions/'+quote(session_id,safe=''),params=[('expand[]','line_items.data.price'),('expand[]','subscription.latest_invoice'),('expand[]','payment_intent.latest_charge')])
        if data.get('id')!=session_id:raise PaymentError('Stripe canonical session identity mismatch')
        if data.get('livemode') is not False:raise PaymentError('Stripe environment mismatch')
        if (intent_id is None)!=(intent_nonce is None):raise PaymentError('Incomplete checkout intent binding')
        if intent_id is not None and (data.get('metadata',{}).get('tulshe_checkout_intent')!=intent_id or data.get('metadata',{}).get('tulshe_checkout_nonce')!=intent_nonce):raise PaymentError('Canonical checkout intent binding mismatch')
        if expected_mode is not None and (expected_mode not in {'payment','subscription'} or data.get('mode')!=expected_mode or expected_mode=='payment' and data.get('subscription') is not None or expected_mode=='subscription' and not isinstance(data.get('subscription'),dict)):raise PaymentError('Canonical checkout mode mismatch')
        product=data.get('metadata',{}).get('tulshe_product');owner=data.get('metadata',{}).get('tulshe_owner')
        if product not in self.prices or owner!=data.get('client_reference_id'):raise PaymentError('Unbound Stripe checkout')
        lines=data.get('line_items',{}).get('data',[])
        if len(lines)!=1 or lines[0].get('quantity')!=1 or lines[0].get('price',{}).get('id')!=self.prices[product]['price_id']:raise PaymentError('Stripe SKU mismatch')
        subscription=data.get('subscription');start=end=None;cancel=False;subscription_id=None
        state='verified' if data.get('payment_status')=='paid' else 'pending';ident=data['id'];amount=data.get('amount_total');currency=data.get('currency','').upper()
        if isinstance(subscription,dict):
            subscription_id=subscription['id'];status=subscription.get('status');cancel=bool(subscription.get('cancel_at_period_end'))
            item=next(iter(subscription.get('items',{}).get('data',[])),{})
            start=timestamp(item.get('current_period_start',subscription.get('current_period_start')));end=timestamp(item.get('current_period_end',subscription.get('current_period_end')))
            invoice=subscription.get('latest_invoice',{})
            if not isinstance(invoice,dict):raise PaymentError('Expanded canonical invoice is required')
            ident=invoice.get('id',ident);amount=invoice.get('amount_paid',amount);currency=invoice.get('currency',currency).upper()
            state='verified' if status=='active' and invoice.get('status')=='paid' else 'grace' if status in {'past_due','unpaid'} else 'expired' if status in {'canceled','incomplete_expired'} else 'pending'
        if isinstance(amount,bool) or not isinstance(amount,int) or amount!=self.prices[product]['amount_minor'] or currency!='USD':raise PaymentError('Canonical amount or currency mismatch')
        related=[data['id'],ident];refunded=0
        if subscription_id:related.append(subscription_id)
        intent=data.get('payment_intent')
        if isinstance(intent,dict):
            related.append(intent['id']);charge=intent.get('latest_charge')
            if isinstance(charge,dict):
                related.append(charge['id']);refunded=charge.get('amount_refunded',0)
                if isinstance(refunded,bool) or not isinstance(refunded,int) or not 0<=refunded<=amount:raise PaymentError('Invalid canonical refund amount')
                if charge.get('disputed') is True:state='revoked'
                elif refunded==amount:state='refunded'
        customer=data.get('customer');customer=customer if isinstance(customer,str) and customer.startswith('cus_') else None
        return CanonicalPurchase('stripe',ident,subscription_id,product,owner,state,amount,currency,start,end,cancel,customer_id=customer,related_ids=tuple(sorted(set(related))),refunded_minor=refunded,revocation_milli_percent=(refunded*100000+amount-1)//amount if amount else 0)

class AppleSandbox:
    def __init__(self,verifier,api,products,bundle_id):
        self.verifier=verifier;self.api=api;self.products=products;self.bundle=bundle_id
    @classmethod
    def configured(cls,products):
        from importlib.metadata import version
        if tuple(int(p) for p in version('app-store-server-library').split('.')[:3])<(3,1,2):raise PaymentError('Patched App Store verifier3.1.2 or newer is required')
        from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier
        from appstoreserverlibrary.api_client import AppStoreServerAPIClient
        from appstoreserverlibrary.models.Environment import Environment
        roots=[Path(p).read_bytes() for p in json.loads(os.environ['APPLE_ROOT_CERT_FILES_JSON'])]
        if not roots:raise PaymentError('Explicit Apple root certificates are required')
        bundle=os.environ['APPLE_BUNDLE_ID']
        verifier=SignedDataVerifier(roots,True,Environment.SANDBOX,bundle)
        api=AppStoreServerAPIClient(Path(os.environ['APPLE_PRIVATE_KEY_FILE']).read_bytes(),os.environ['APPLE_KEY_ID'],os.environ['APPLE_ISSUER_ID'],bundle,Environment.SANDBOX)
        return cls(verifier,api,products,bundle)
    @channel_errors
    def notification(self,signed_payload):
        return self.verifier.verify_and_decode_notification(signed_payload)
    @channel_errors
    def canonical(self,transaction_id,_depth=0):
        if _depth>3:raise PaymentError('Canonical App Store transaction chain did not stabilize')
        response=self.api.get_transaction_info(transaction_id)
        data=self.verifier.verify_and_decode_signed_transaction(response.signedTransactionInfo)
        environment=getattr(data.environment,'value',data.environment)
        if environment!='Sandbox' or data.bundleId!=self.bundle or data.productId not in self.products or not data.appAccountToken:raise PaymentError('App Store environment, SKU or account binding mismatch')
        spec=self.products[data.productId];percentage=getattr(data,'revocationPercentage',None)
        if percentage is not None and (isinstance(percentage,bool) or not isinstance(percentage,int) or not 0<=percentage<=100000):raise PaymentError('Invalid App Store refund percentage')
        partial=data.revocationDate and percentage is not None and percentage<100000
        state='revoked' if data.revocationDate and not partial else 'expired' if data.expiresDate and data.expiresDate<time.time()*1000 else 'verified'
        # Apple reports price in milliunits of currency; convert exactly to cents.
        price=getattr(data,'price',None);currency=getattr(data,'currency',None)
        if not isinstance(price,int) or isinstance(price,bool) or price%10 or price//10!=spec['amount_minor'] or currency!='USD':raise PaymentError('App Store amount/currency does not match configured sandbox SKU')
        end=timestamp(data.expiresDate,True);cancel=False;subscription_id=data.originalTransactionId if spec['product_id'].startswith('plan_') else None
        if subscription_id:
            status_response=self.api.get_all_subscription_statuses(transaction_id)
            observed=[]
            for group in status_response.data or []:
                for item in group.lastTransactions or []:
                    latest=self.verifier.verify_and_decode_signed_transaction(item.signedTransactionInfo)
                    if latest.originalTransactionId==subscription_id:observed.append((item,latest))
            if len(observed)!=1:raise PaymentError('Canonical App Store subscription status is ambiguous')
            item,latest=observed[0]
            if latest.transactionId!=data.transactionId:
                # Follow Apple's canonical latest transaction, never a client
                # supplied stale renewal as a second independent subscription.
                return self.canonical(latest.transactionId,_depth+1)
            status=getattr(item.status,'value',item.status)
            state={1:'verified',2:'expired',3:'expired',4:'grace',5:'verified' if partial else 'revoked'}.get(status,'pending')
            if item.signedRenewalInfo:
                renewal=self.verifier.verify_and_decode_renewal_info(item.signedRenewalInfo)
                if renewal.originalTransactionId!=subscription_id:raise PaymentError('App Store renewal binding mismatch')
                cancel=getattr(renewal.autoRenewStatus,'value',renewal.autoRenewStatus)==0
                if state=='grace':end=timestamp(renewal.gracePeriodExpiresDate,True)
        return CanonicalPurchase('apple',data.transactionId,subscription_id,spec['product_id'],str(data.appAccountToken),state,price//10,currency,timestamp(data.purchaseDate,True),end,cancel,fiat_verified=False,revocation_milli_percent=percentage if percentage is not None else 100000 if data.revocationDate else 0)

class GooglePlaySandbox:
    def __init__(self,package,products,token_provider,*,http=None,push_verifier=None):
        self.package=package;self.products=products;self.token_provider=token_provider;self.push_verifier=push_verifier
        self.http=http or httpx.Client(timeout=15,follow_redirects=False,trust_env=False)
    def request(self,path):
        return _json(self.http.get('https://androidpublisher.googleapis.com/androidpublisher/v3/applications/'+quote(self.package,safe='')+path,headers={'Authorization':'Bearer '+self.token_provider()}))
    @channel_errors
    def notification(self,raw,bearer):
        import base64
        if not self.push_verifier:raise PaymentError('Authenticated Pub/Sub push verification is required')
        self.push_verifier(bearer)
        if len(raw)>1048576:raise PaymentError('Play notification exceeds byte cap')
        try:
            envelope=json.loads(raw);message=envelope['message'];data=json.loads(base64.b64decode(message['data'],validate=True))
            if data['packageName']!=self.package:raise ValueError()
            notice=data.get('subscriptionNotification',data.get('oneTimeProductNotification'))
            if not isinstance(notice,dict) or not isinstance(notice.get('purchaseToken'),str):raise ValueError()
            return {'event_id':message['messageId'],'purchase_token':notice['purchaseToken'],'notification':data}
        except (ValueError,KeyError,TypeError):raise PaymentError('Invalid authenticated Play notification') from None
    @channel_errors
    def canonical(self,purchase_token,product_id):
        if product_id not in self.products or not 1<=len(purchase_token)<=8192:raise PaymentError('Unregistered Play SKU or invalid token')
        spec=self.products[product_id];subscription=spec['product_id'].startswith('plan_')
        path='/purchases/subscriptionsv2/tokens/'+quote(purchase_token,safe='') if subscription else '/purchases/productsv2/tokens/'+quote(purchase_token,safe='')
        data=self.request(path)
        if subscription:
            if data.get('testPurchase') is None:raise PaymentError('Play test purchase required')
            lines=data.get('lineItems',[])
            if len(lines)!=1 or lines[0].get('productId')!=product_id:raise PaymentError('Play SKU mismatch')
            line=lines[0];owner=data.get('externalAccountIdentifiers',{}).get('obfuscatedExternalAccountId','')
            states={'SUBSCRIPTION_STATE_ACTIVE':'verified','SUBSCRIPTION_STATE_IN_GRACE_PERIOD':'grace','SUBSCRIPTION_STATE_CANCELED':'verified','SUBSCRIPTION_STATE_EXPIRED':'expired','SUBSCRIPTION_STATE_ON_HOLD':'expired','SUBSCRIPTION_STATE_PENDING':'pending'}
            state=states.get(data.get('subscriptionState'),'pending');end=line.get('expiryTime');start=data.get('startTime')
            if end and datetime.fromisoformat(end.replace('Z','+00:00'))<=datetime.now(timezone.utc):state='expired'
            ident=line.get('latestSuccessfulOrderId',data.get('latestOrderId'));cancel=data.get('subscriptionState')=='SUBSCRIPTION_STATE_CANCELED'
        else:
            if data.get('testPurchaseContext') is None:raise PaymentError('Play test purchase required')
            lines=data.get('productLineItem',[])
            if len(lines)!=1 or lines[0].get('productId')!=product_id or lines[0].get('productOfferDetails',{}).get('quantity',1)!=1:raise PaymentError('Play SKU mismatch')
            owner=data.get('obfuscatedExternalAccountId','');state={'PURCHASED':'verified','CANCELLED':'revoked','PENDING':'pending'}.get(data.get('purchaseStateContext',{}).get('purchaseState'),'pending')
            ident=data.get('orderId');start=data.get('purchaseCompletionTime');end=None;cancel=False
        if not isinstance(ident,str) or not owner:raise PaymentError('Canonical Play order/account identity missing')
        # Play purchase resources do not authoritatively disclose the charged fiat
        # amount. Keep fiat accounting unqualified until financial-report ingest;
        # configured SKU value is never silently treated as a measured charge.
        return CanonicalPurchase('google',ident,hashlib.sha256(purchase_token.encode()).hexdigest() if subscription else None,spec['product_id'],owner,state,None,None,start,end,cancel,fiat_verified=False)

class GooglePushVerifier:
    def __init__(self,audience,email,*,http=None):
        self.audience=audience;self.email=email;self.http=http or httpx.Client(timeout=10,trust_env=False,follow_redirects=False)
    @channel_errors
    def __call__(self,bearer):
        if not bearer.startswith('Bearer '):raise PaymentError('Authenticated Google Pub/Sub push is required')
        encoded=bearer[7:]
        try:
            header=jwt.get_unverified_header(encoded)
            if header.get('alg')!='RS256':raise ValueError()
            keys=_json(self.http.get('https://www.googleapis.com/oauth2/v3/certs'))['keys']
            matches=[key for key in keys if key.get('kid')==header.get('kid')]
            if len(matches)!=1:raise ValueError()
            claims=jwt.decode(encoded,jwt.PyJWK.from_dict(matches[0]).key,algorithms=['RS256'],audience=self.audience,issuer=['https://accounts.google.com','accounts.google.com'],options={'require':['exp','iat','iss','aud','email','email_verified']})
            if claims['email']!=self.email or claims['email_verified'] is not True:raise ValueError()
            return claims
        except (ValueError,KeyError,jwt.PyJWTError):raise PaymentError('Google push token verification failed') from None

class ServiceAccountToken:
    """Short-lived OAuth token from a mounted workload credential, never a client token."""
    def __init__(self,path,*,http=None):
        self.path=Path(path);self.http=http or httpx.Client(timeout=10,trust_env=False,follow_redirects=False);self.cached=None
    @channel_errors
    def __call__(self):
        if self.cached and self.cached[1]>time.time()+60:return self.cached[0]
        credentials=json.loads(self.path.read_text());stamp=int(time.time())
        if credentials.get('type')!='service_account':raise PaymentError('A Play API service account is required')
        assertion=jwt.encode({'iss':credentials['client_email'],'scope':'https://www.googleapis.com/auth/androidpublisher','aud':'https://oauth2.googleapis.com/token','iat':stamp,'exp':stamp+3600},credentials['private_key'],algorithm='RS256',headers={'kid':credentials.get('private_key_id')})
        data=_json(self.http.post('https://oauth2.googleapis.com/token',data={'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':assertion}))
        self.cached=(data['access_token'],time.time()+min(int(data['expires_in']),3600));return self.cached[0]
