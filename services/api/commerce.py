"""Explicitly gated official sandbox purchases and canonical reconciliation."""
import base64,hashlib,json,os
from dataclasses import asdict
from datetime import datetime,timezone
from pathlib import Path
from fastapi import APIRouter,Request
from pydantic import BaseModel,Field,ConfigDict
from cryptography.fernet import Fernet
from . import config,identity,purchases,billing,jobs
from .payment_channels import StripeSandbox,AppleSandbox,GooglePlaySandbox,ServiceAccountToken,GooglePushVerifier,PaymentError,owner_token
from .db import transaction,now,uid,jsonb,digest,audit
from .errors import fail

router=APIRouter()
def policy():
    path=os.getenv('TULSHE_PAYMENT_POLICY_FILE')
    if not path:return {'version':'disabled','channels':{}}
    value=json.loads(Path(path).read_text())
    if not value.get('version') or datetime.fromisoformat(value['effective_from'].replace('Z','+00:00'))>now() or datetime.fromisoformat(value['expires_at'].replace('Z','+00:00'))<=now():raise PaymentError('Payment policy is not currently effective')
    return value
def channel_config(channel):
    value=policy().get('channels',{}).get(channel,{})
    if os.getenv('TULSHE_PAYMENT_SANDBOX_ENABLED')!='1' or value.get('enabled') is not True or value.get('sandbox_qualified') is not True:raise PaymentError('This sandbox channel is awaiting configuration and independent qualification')
    return value
def secret(name):
    return Path(os.environ[name]).read_text().strip()
def adapter(channel):
    spec=channel_config(channel);skus=spec.get('skus',{})
    for sku,row in skus.items():
        product=sku if channel=='stripe' else row['product_id']
        if product not in purchases.PRODUCTS or row['amount_minor']!=purchases.PRODUCTS[product]['amount_minor']:raise PaymentError('Channel SKU policy differs from the versioned product book')
    if channel=='stripe':return StripeSandbox(secret('STRIPE_TEST_SECRET_FILE'),secret('STRIPE_WEBHOOK_SECRET_FILE'),skus)
    if channel=='apple':return AppleSandbox.configured(skus)
    if channel=='google':
        if not Path(os.environ['GOOGLE_PLAY_SERVICE_ACCOUNT_FILE']).is_file():raise PaymentError('Mounted Play workload credentials are missing')
        return GooglePlaySandbox(os.environ['GOOGLE_PLAY_PACKAGE'],skus,ServiceAccountToken(os.environ['GOOGLE_PLAY_SERVICE_ACCOUNT_FILE']),push_verifier=GooglePushVerifier(os.environ['GOOGLE_RTDN_AUDIENCE'],os.environ['GOOGLE_RTDN_SERVICE_EMAIL']))
    raise PaymentError('Unknown payment channel')
def cipher():
    key=secret('TULSHE_PAYMENT_RECORD_KEY_FILE') if os.getenv('TULSHE_PAYMENT_RECORD_KEY_FILE') else base64.urlsafe_b64encode(hashlib.sha256(config.SECRET.encode()).digest()) if config.PROFILE=='cpu-dev' else None
    if key is None:raise PaymentError('A mounted encryption key is required for payment references')
    return Fernet(key)
def bind(conn,channel,reference,workspace,user,product,customer=None):
    hashed=hashlib.sha256(reference.encode()).hexdigest()
    conn.execute('INSERT INTO channel_links(channel,reference_hash,reference_ciphertext,workspace_id,user_id,product_id,customer_id) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(channel,hashed,cipher().encrypt(reference.encode()).decode(),workspace['id'],user['user_id'],product,customer))
    row=conn.execute('SELECT * FROM channel_links WHERE channel=%s AND reference_hash=%s FOR UPDATE',(channel,hashed)).fetchone()
    if row['workspace_id']!=workspace['id'] or row['user_id']!=user['user_id'] or row['product_id']!=product:fail(409,'purchase_ownership_conflict','This purchase is already associated with another account or workspace.')
    return row

def apply_canonical(conn,workspace,user,value,reference_hash=None):
    if value.environment!='sandbox' or value.owner_token!=owner_token(user['user_id'],workspace['id']):fail(409,'purchase_ownership_conflict','The verified store account binding does not match this workspace.')
    if value.product_id not in purchases.PRODUCTS:fail(422,'invalid_product','The store product is not registered.')
    payload=asdict(value);hashed=digest(payload);ident=value.channel+':'+value.transaction_id
    old=conn.execute('SELECT * FROM purchases WHERE transaction_id=%s',(ident,)).fetchone()
    if old and (old['workspace_id']!=workspace['id'] or old['user_id']!=user['user_id']):fail(409,'purchase_ownership_conflict','This store transaction belongs to another account.')
    if old and old.get('canonical_hash')==hashed:return purchases.public_purchase(old)
    spec=purchases.PRODUCTS[value.product_id]
    conn.execute("INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,amount_minor,currency,effective_plan,period_end,subscription_id,fiat_verified,cancel_at_period_end) VALUES(%s,%s,%s,%s,%s,'pending',%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",(ident,workspace['id'],user['user_id'],value.channel,value.product_id,value.amount_minor or 0,value.currency or 'XXX',spec.get('plan'),value.period_end,value.subscription_id,value.fiat_verified,value.cancel_at_period_end))
    conn.execute('INSERT INTO channel_observations(id,channel,transaction_id,workspace_id,snapshot_hash,payload) VALUES(%s,%s,%s,%s,%s,%s)',(uid('observation'),value.channel,ident,workspace['id'],hashed,jsonb(payload)))
    conn.execute('UPDATE purchases SET period_start=%s,period_end=%s,subscription_id=%s,fiat_verified=%s,cancel_at_period_end=%s,canonical_hash=%s WHERE transaction_id=%s',(value.period_start,value.period_end,value.subscription_id,value.fiat_verified,value.cancel_at_period_end,hashed,ident))
    if reference_hash:conn.execute('UPDATE channel_links SET subscription_id=COALESCE(%s,subscription_id),customer_id=COALESCE(%s,customer_id) WHERE channel=%s AND reference_hash=%s AND workspace_id=%s AND user_id=%s',(value.subscription_id,value.customer_id,value.channel,reference_hash,workspace['id'],user['user_id']))
    if reference_hash:
        for related in value.related_ids:
            if not isinstance(related,str) or len(related)>512:raise PaymentError('Invalid canonical reference alias')
            conn.execute('INSERT INTO channel_reference_aliases(channel,remote_id,reference_hash) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(value.channel,related,reference_hash))
            alias=conn.execute('SELECT reference_hash FROM channel_reference_aliases WHERE channel=%s AND remote_id=%s',(value.channel,related)).fetchone()
            if alias['reference_hash']!=reference_hash:fail(409,'purchase_ownership_conflict','The canonical payment reference is already bound to another checkout.')
    row=conn.execute('SELECT * FROM purchases WHERE transaction_id=%s FOR UPDATE',(ident,)).fetchone()
    # Reducer observes a canonical snapshot while the workspace lock is held;
    # notification timestamps never outrank a newer server truth observation.
    event={'event_id':'canonical:'+value.channel+':'+value.transaction_id+':'+hashed+':'+str(row['version']+1),'transaction_id':ident,'version':row['version']+1,'state':value.state,'canonical':True}
    result=purchases.reduce_event(conn,event)['purchase']
    if value.state in {'verified','grace'} and (value.refunded_minor or value.revocation_milli_percent or row['reversed_credits']):
        _partial_refund(conn,workspace,ident,value,row['version']+1)
        result=purchases.public_purchase(conn.execute('SELECT * FROM purchases WHERE transaction_id=%s',(ident,)).fetchone())
    return result

def _partial_refund(conn,workspace,ident,value,version):
    row=conn.execute('SELECT * FROM purchases WHERE transaction_id=%s FOR UPDATE',(ident,)).fetchone()
    if value.refunded_minor and (not value.fiat_verified or not value.amount_minor or not 0<=value.refunded_minor<=value.amount_minor):raise PaymentError('Measured refund amount is required')
    target=(row['credits']*value.refunded_minor+value.amount_minor-1)//value.amount_minor if value.fiat_verified and value.amount_minor else (row['credits']*value.revocation_milli_percent+99999)//100000
    delta=target-row['reversed_credits'];fiat_delta=value.refunded_minor-row['refunded_minor']
    lot=conn.execute('SELECT * FROM credit_lots WHERE origin=%s FOR UPDATE',(f'purchase:{ident}',)).fetchone()
    restorable=row['restorable_credits']
    if delta>0 and lot:
        active=conn.execute("SELECT DISTINCT j.id FROM reservations r JOIN jobs j ON j.id=r.job_id WHERE r.lot_id=%s AND j.charge_state='reserved'",(lot['id'],)).fetchall()
        for job in active:jobs.terminal(conn,workspace['id'],job['id'],'cancelled')
        lot=conn.execute('SELECT * FROM credit_lots WHERE id=%s',(lot['id'],)).fetchone();available=min(delta,lot['available'])
        if available:
            billing.journal(conn,workspace['id'],f'partial-refund:{ident}:{version}','refund',[(lot['id'],'available',-available),(lot['id'],'reversal',available)],metadata={'refunded_minor':value.refunded_minor,'unrecoverable_consumed_credits':delta-available})
            conn.execute('UPDATE credit_lots SET available=available-%s WHERE id=%s',(available,lot['id']))
            restorable+=available
        if delta>available:audit(conn,workspace['id'],None,'purchase.refund_consumed_credit_exception',ident,{'unrecoverable_credits':delta-available})
    elif delta<0 and lot:
        restored=min(-delta,restorable)
        if restored:
            billing.journal(conn,workspace['id'],f'refund-restored:{ident}:{version}','refund_reversal',[(lot['id'],'available',restored),(lot['id'],'reversal',-restored)],metadata={'restored_credits':restored,'original_expiry_preserved':True})
            conn.execute('UPDATE credit_lots SET available=available+%s,frozen=false WHERE id=%s',(restored,lot['id']));restorable-=restored
    if fiat_delta and value.fiat_verified:conn.execute('INSERT INTO fiat_events(id,transaction_id,kind,currency,amount_minor,channel,version) VALUES(%s,%s,%s,%s,%s,%s,%s)',(uid('fiat'),ident,'refund_reversal' if fiat_delta<0 else 'partial_refund',value.currency,-fiat_delta,value.channel,version))
    conn.execute('UPDATE purchases SET refunded_minor=%s,reversed_credits=%s,restorable_credits=%s WHERE transaction_id=%s',(value.refunded_minor,target,restorable,ident))

def verify(conn,workspace,user,body):
    channel=body['channel'];reference=body['receipt'] if channel=='google' else body['transaction_id']
    try:
        service=adapter(channel)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
        vendor=next((key for key,row in service.products.items() if row['product_id']==body['product_id']),None) if channel=='google' else None
        if channel=='google' and vendor is None:raise PaymentError('Unregistered Play product')
        value=service.canonical(reference,vendor) if channel=='google' else service.canonical(reference)
        if value.product_id!=body['product_id']:fail(422,'receipt_mismatch','The canonical store product differs from the requested product.')
        link=bind(conn,channel,reference,workspace,user,value.product_id)
        return apply_canonical(conn,workspace,user,value,link['reference_hash'])
    except (PaymentError,OSError,KeyError,ImportError):fail(409,'channel_unqualified','This sandbox channel is awaiting credentials, product policy or independent verification.')

@router.get('/v1/billing/config')
def billing_config(request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        eligible=workspace['role'] in {'owner','admin','billing_manager'}
        channels={}
        for channel in ('stripe','apple','google'):
            try:
                spec=channel_config(channel);service=adapter(channel);ready=True
                if hasattr(service,'http'):service.http.close()
            except (PaymentError,OSError,ValueError,KeyError,ImportError):spec={};ready=False
            products=[{'product_id':key if channel=='stripe' else row['product_id'],'store_product_id':row.get('price_id',key),'amount_minor':row['amount_minor'],'currency':'USD'} for key,row in spec.get('skus',{}).items()]
            channels[channel]={'enabled':ready and eligible,'environment':'sandbox','production_enabled':False,'products':products if ready else [],'reason':None if ready else 'Awaiting registered credentials, effective product policy and store-sandbox qualification.'}
        return {'fixture_enabled':config.PROFILE=='cpu-dev' and eligible,'channels':channels,'owner_token':owner_token(user['user_id'],workspace['id']),'server_verified_entitlements':True}

class PortalCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    channel:str='stripe'

@router.post('/v1/billing/portal')
def portal(body:PortalCreate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,billing=True)
        if body.channel!='stripe':fail(422,'unsupported_channel','Use the store-native subscription management surface.')
        link=conn.execute("SELECT customer_id FROM channel_links WHERE workspace_id=%s AND channel='stripe' AND customer_id IS NOT NULL ORDER BY created_at DESC LIMIT 1",(workspace['id'],)).fetchone()
        if not link:fail(409,'portal_unavailable','There is no verified Stripe customer for this workspace.')
        try:result=adapter('stripe').portal(link['customer_id'],config.WEB_ORIGIN+'/#/account',uid('portal'))
        except (PaymentError,OSError,KeyError):fail(409,'channel_unqualified','The Stripe sandbox portal is unavailable.')
        return {'url':result['url'],'channel':'stripe','environment':'sandbox'}

def checkout(conn,workspace,user,product,key=None):
    workspace=purchases.billing_scope(conn,workspace,user)
    spec=purchases.PRODUCTS.get(product)
    if not spec:fail(422,'invalid_product','Choose a registered plan or credit pack.')
    if spec['source']=='paid' and workspace['plan']=='free':fail(403,'entitlement_required','Credit packs require an eligible paid plan.')
    if not key or len(key)>128:fail(422,'idempotency_key_required','Keep one stable checkout key until its result is confirmed.')
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
    fingerprint=digest({'user_id':user['user_id'],'channel':'stripe','product_id':product})
    conn.execute('INSERT INTO channel_checkout_attempts(workspace_id,idempotency_key,request_hash) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(workspace['id'],key,fingerprint))
    attempt=conn.execute('SELECT * FROM channel_checkout_attempts WHERE workspace_id=%s AND idempotency_key=%s FOR UPDATE',(workspace['id'],key)).fetchone()
    if attempt['request_hash']!=fingerprint:fail(409,'idempotency_conflict','This checkout key belongs to another product or account.')
    if attempt['response']:return attempt['response']
    try:
        service=adapter('stripe');result=service.checkout(product,owner_token(user['user_id'],workspace['id']),config.WEB_ORIGIN+'/#/account','checkout:'+workspace['id']+':'+hashlib.sha256(key.encode()).hexdigest())
        bind(conn,'stripe',result['id'],workspace,user,product,result.get('customer'))
        response={'transaction_id':result['id'],'product_id':product,'channel':'stripe','status':'pending','url':result['url'],'requires_server_confirmation':True,'environment_profile':'payment-sandbox'}
        conn.execute('UPDATE channel_checkout_attempts SET response=%s WHERE workspace_id=%s AND idempotency_key=%s',(jsonb(response),workspace['id'],key))
        return response
    except (PaymentError,OSError,KeyError):fail(409,'channel_unqualified','Stripe Checkout is awaiting its sandbox configuration and qualification.')

@router.post('/v1/webhooks/{channel}')
async def webhook(channel:str,request:Request):
    from .request_body import read_body
    raw=await read_body(request,max_bytes=1048576,oversize_code='event_size_limit',oversize_message='The payment notification exceeds its byte cap.')
    try:
        service=adapter(channel)
        if channel=='stripe':
            event=service.notification(raw,request.headers.get('stripe-signature',''))
            obj=event.get('data',{}).get('object',{});reference=obj.get('id','') if obj.get('object')=='checkout.session' else None
            subscription=obj.get('id') if obj.get('object')=='subscription' else obj.get('subscription')
            if not subscription:subscription=obj.get('parent',{}).get('subscription_details',{}).get('subscription')
            aliases=[value for value in (obj.get('id'),obj.get('payment_intent'),obj.get('charge')) if isinstance(value,str)]
        elif channel=='google':
            event=service.notification(raw,request.headers.get('authorization',''));reference=event['purchase_token']
        elif channel=='apple':
            event=service.notification(json.loads(raw)['signedPayload']);signed=event.data.signedTransactionInfo
            decoded=service.verifier.verify_and_decode_signed_transaction(signed);reference=decoded.transactionId;subscription=decoded.originalTransactionId
        else:raise PaymentError('Unknown channel')
        # Subscription notifications may name a subscription rather than a
        # checkout. Reconcile only existing bound references, never adopt one
        # based on a notification's arbitrary metadata or email address.
        with transaction() as conn:
            links=conn.execute('SELECT * FROM channel_links WHERE channel=%s AND reference_hash=%s',(channel,hashlib.sha256(reference.encode()).hexdigest())).fetchall() if reference else []
            if not links and channel=='stripe':links=conn.execute('SELECT DISTINCT l.* FROM channel_links l JOIN channel_reference_aliases a ON a.channel=l.channel AND a.reference_hash=l.reference_hash WHERE a.channel=%s AND a.remote_id=ANY(%s)',(channel,aliases)).fetchall()
            if not links and channel in {'stripe','apple'} and subscription:links=conn.execute('SELECT * FROM channel_links WHERE channel=%s AND subscription_id=%s',(channel,subscription)).fetchall()
            for link in links:
                workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(link['workspace_id'],)).fetchone();user={'user_id':link['user_id']}
                ref=cipher().decrypt(link['reference_ciphertext'].encode()).decode()
                if channel=='google':
                    vendor=next((key for key,row in service.products.items() if row['product_id']==link['product_id']),None)
                    if vendor is None:raise PaymentError('Unregistered Play SKU')
                    value=service.canonical(ref,vendor)
                else:value=service.canonical(reference if channel=='apple' else ref)
                apply_canonical(conn,workspace,user,value,link['reference_hash'])
        return {'accepted':True,'reconciled':len(links)}
    except (PaymentError,OSError,KeyError,ImportError,ValueError):fail(401,'invalid_payment_notification','The notification or its canonical purchase state could not be verified.')
