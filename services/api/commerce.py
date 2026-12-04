"""Explicitly gated official sandbox purchases and canonical reconciliation."""
import base64,hashlib,json,os,re,secrets,stat,hmac
from urllib.parse import urlsplit
from dataclasses import asdict
from datetime import datetime,timezone,timedelta
from pathlib import Path
from fastapi import APIRouter,Request,HTTPException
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
def bind(conn,channel,reference,workspace,user,product,customer=None,*,intent_id=None):
    hashed=hashlib.sha256(reference.encode()).hexdigest()
    if intent_id is not None:_bind_intent_reference(conn,intent_id,hashed,workspace['id'],user['user_id'],product)
    conn.execute('INSERT INTO channel_links(channel,reference_hash,reference_ciphertext,workspace_id,user_id,product_id,customer_id) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(channel,hashed,cipher().encrypt(reference.encode()).decode(),workspace['id'],user['user_id'],product,customer))
    row=conn.execute('SELECT * FROM channel_links WHERE channel=%s AND reference_hash=%s FOR UPDATE',(channel,hashed)).fetchone()
    if row['workspace_id']!=workspace['id'] or row['user_id']!=user['user_id'] or row['product_id']!=product:fail(409,'purchase_ownership_conflict','This purchase is already associated with another account or workspace.')
    if intent_id is not None:
        if row.get('checkout_intent_id') not in (None,intent_id):fail(409,'purchase_ownership_conflict','This purchase belongs to another checkout intent.')
        conn.execute('UPDATE channel_links SET checkout_intent_id=%s WHERE channel=%s AND reference_hash=%s',(intent_id,channel,hashed))
        row=conn.execute('SELECT * FROM channel_links WHERE channel=%s AND reference_hash=%s',(channel,hashed)).fetchone()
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
        link=conn.execute('SELECT * FROM channel_links WHERE channel=%s AND reference_hash=%s AND workspace_id=%s',(channel,hashlib.sha256(reference.encode()).hexdigest(),workspace['id'])).fetchone()
        intent=_link_intent(conn,link) if link else None
        if intent is None and channel=='stripe' and isinstance(body.get('receipt'),str) and body['receipt'].startswith('checkout_'):
            intent=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s AND workspace_id=%s AND user_id=%s AND product_id=%s',(body['receipt'],workspace['id'],user['user_id'],body['product_id'])).fetchone()
            if not intent or intent['state'] not in {'dispatching','unknown','accepted'}:raise PaymentError('Unknown original checkout intent')
        if intent and intent['scope']['kind']=='canary_unqualified':_canary_database(conn,intent['scope']['canary'])
        service=_intent_service(intent) if intent else adapter(channel)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
        vendor=next((key for key,row in service.products.items() if row['product_id']==body['product_id']),None) if channel=='google' else None
        if channel=='google' and vendor is None:raise PaymentError('Unregistered Play product')
        value=_canonical_intent(service,reference,intent) if intent else service.canonical(reference,vendor) if channel=='google' else service.canonical(reference)
        if value.product_id!=body['product_id']:fail(422,'receipt_mismatch','The canonical store product differs from the requested product.')
        link=bind(conn,channel,reference,workspace,user,value.product_id,intent_id=intent['id'] if intent else None)
        if intent:conn.execute("UPDATE channel_checkout_intents SET state='accepted',response=COALESCE(response,%s),updated_at=now() WHERE id=%s",(jsonb(_reconciled_response(intent,reference)),intent['id']))
        return apply_canonical(conn,workspace,user,value,link['reference_hash'])
    except (PaymentError,OSError,KeyError,ImportError):fail(409,'channel_unqualified','This sandbox channel is awaiting credentials, product policy or independent verification.')

@router.get('/v1/billing/config')
def billing_config(request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        eligible=workspace['role'] in {'owner','admin','billing_manager'}
        channels={};canary=None;canary_restricted=bool(os.getenv('TULSHE_PAYMENT_CANARY_POLICY_FILE'))
        try:
            found=canary_policy()
            if found and found['workspace_id']==workspace['id'] and user['user_id'] in found['user_ids']:canary=found
        except (PaymentError,OSError,ValueError,KeyError):pass
        for channel in ('stripe','apple','google'):
            try:
                spec=channel_config(channel);service=adapter(channel);ready=True
                if hasattr(service,'http'):service.http.close()
            except (PaymentError,OSError,ValueError,KeyError,ImportError):spec={};ready=False
            canary_active=channel=='stripe' and canary is not None
            if canary_active:
                budget=conn.execute('SELECT * FROM payment_canary_authorizations WHERE id=%s',(canary['authorization_id'],)).fetchone()
                spec={'skus':{key:row for key,row in canary['skus'].items() if budget is None or budget['used_minor']+row['amount_minor']<=budget['max_minor']}}
                ready=bool(spec['skus']) and (budget is None or budget['policy_hash']==digest(canary) and budget['used_calls']<budget['max_calls'])
                canary_reason='Operator-approved bounded sandbox canary; independently unqualified.' if ready else 'Sandbox canary execution budget is unavailable or exhausted.'
                try:_canary_database(conn,canary);_canary_credentials_ready()
                except (PaymentError,OSError,ValueError,KeyError):ready=False;canary_reason='Sandbox canary namespace or mounted test credentials are unavailable.'
            if channel=='stripe' and canary_restricted and not canary_active:spec={};ready=False
            products=[{'product_id':key if channel=='stripe' else row['product_id'],'store_product_id':row.get('price_id',key),'amount_minor':row['amount_minor'],'currency':'USD'} for key,row in spec.get('skus',{}).items()]
            channels[channel]={'enabled':ready and eligible,'environment':'sandbox-canary' if canary_active else 'sandbox','sandbox_qualified':False if canary_active else ready,'production_enabled':False,'products':products if ready else [],'reason':canary_reason if canary_active else None if ready else 'Awaiting registered credentials, effective product policy and store-sandbox qualification.'}
        return {'fixture_enabled':config.PROFILE=='cpu-dev' and eligible and not canary_restricted,'channels':channels,'owner_token':owner_token(user['user_id'],workspace['id']),'server_verified_entitlements':True}

class PortalCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    channel:str='stripe'

@router.post('/v1/billing/portal')
def portal(body:PortalCreate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,billing=True)
        try:canary=canary_policy(current=False)
        except (PaymentError,OSError,ValueError,KeyError):canary=None
        if canary and canary['workspace_id']==workspace['id']:fail(409,'portal_unavailable','The bounded canary supports one-time purchases, not subscription management.')
        if body.channel!='stripe':fail(422,'unsupported_channel','Use the store-native subscription management surface.')
        link=conn.execute("SELECT customer_id FROM channel_links WHERE workspace_id=%s AND channel='stripe' AND customer_id IS NOT NULL ORDER BY created_at DESC LIMIT 1",(workspace['id'],)).fetchone()
        if not link:fail(409,'portal_unavailable','There is no verified Stripe customer for this workspace.')
        try:result=adapter('stripe').portal(link['customer_id'],config.WEB_ORIGIN+'/#/account',uid('portal'))
        except (PaymentError,OSError,KeyError):fail(409,'channel_unqualified','The Stripe sandbox portal is unavailable.')
        return {'url':result['url'],'channel':'stripe','environment':'sandbox'}

@router.post('/v1/webhooks/{channel}')
async def webhook(channel:str,request:Request):
    from .request_body import read_body
    raw=await read_body(request,max_bytes=1048576,oversize_code='event_size_limit',oversize_message='The payment notification exceeds its byte cap.')
    try:
        service=_notification_service(channel)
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
            if not links and channel=='stripe' and reference:
                recovered=_recover_checkout_notice(conn,obj)
                if recovered:links=[recovered]
            notification_service=service
            for link in links:
                workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(link['workspace_id'],)).fetchone();user={'user_id':link['user_id']}
                ref=cipher().decrypt(link['reference_ciphertext'].encode()).decode()
                intent=_link_intent(conn,link)
                service=_intent_service(intent) if intent else notification_service
                if channel=='google':
                    vendor=next((key for key,row in service.products.items() if row['product_id']==link['product_id']),None)
                    if vendor is None:raise PaymentError('Unregistered Play SKU')
                    value=service.canonical(ref,vendor)
                else:value=_canonical_intent(service,ref,intent) if intent else service.canonical(reference if channel=='apple' else ref)
                apply_canonical(conn,workspace,user,value,link['reference_hash'])
        return {'accepted':True,'reconciled':len(links)}
    except (PaymentError,OSError,KeyError,ImportError,ValueError):fail(401,'invalid_payment_notification','The notification or its canonical purchase state could not be verified.')

CANARY_SCHEMA='payment-sandbox-canary-v1'
CANARY_FIELDS={'schema_version','approved','fixture_only','authorization_id','approval_receipt_sha256','deployment_id','data_root_sha256','database_namespace_sha256','web_origin','workspace_id','user_ids','channel','stripe_account_id','approved_at','expires_at','deadline_seconds','max_checkout_calls','max_nominal_spend_minor','skus'}

def _utc(value):
    if not isinstance(value,str):raise PaymentError('Invalid sandbox canary timestamp')
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset().total_seconds()!=0:raise ValueError()
        return parsed
    except (ValueError,AttributeError):raise PaymentError('Invalid sandbox canary timestamp') from None

def _id(value):
    return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',value) is not None

def validate_canary(value,*,current=True):
    """Execution approval is explicitly unqualified and fixture-namespace only."""
    if not isinstance(value,dict) or set(value)!=CANARY_FIELDS:raise PaymentError('Invalid sandbox canary fields')
    if value['schema_version']!=CANARY_SCHEMA or value['approved'] is not True or value['fixture_only'] is not True or value['channel']!='stripe':raise PaymentError('Invalid sandbox canary execution scope')
    if config.PROFILE!='cpu-dev' or value['deployment_id']!=os.getenv('TULSHE_PAYMENT_CANARY_DEPLOYMENT_ID') or not _id(value['deployment_id']):raise PaymentError('Wrong sandbox canary deployment')
    if value['data_root_sha256']!=hashlib.sha256(str(config.DATA_ROOT).encode()).hexdigest() or value['web_origin']!=config.WEB_ORIGIN:raise PaymentError('Wrong sandbox canary namespace')
    if not isinstance(value['database_namespace_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['database_namespace_sha256']):raise PaymentError('Invalid sandbox canary database namespace')
    if not _id(value['authorization_id']) or not _id(value['workspace_id']) or not isinstance(value['user_ids'],list) or not 1<=len(value['user_ids'])<=8 or any(not _id(v) for v in value['user_ids']) or len(set(value['user_ids']))!=len(value['user_ids']):raise PaymentError('Invalid sandbox canary actors')
    if not isinstance(value['approval_receipt_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['approval_receipt_sha256']) or not isinstance(value['stripe_account_id'],str) or not re.fullmatch('acct_[A-Za-z0-9]{1,128}',value['stripe_account_id']):raise PaymentError('Invalid sandbox canary approval/account')
    approved=_utc(value['approved_at']);expiry=_utc(value['expires_at'])
    if expiry<=approved or type(value['deadline_seconds']) is not int or not 30<=value['deadline_seconds']<=120 or type(value['max_checkout_calls']) is not int or not 1<=value['max_checkout_calls']<=5 or type(value['max_nominal_spend_minor']) is not int or not 1<=value['max_nominal_spend_minor']<=50000:raise PaymentError('Invalid sandbox canary bounds')
    if current and (approved>now() or expiry<now()+timedelta(seconds=value['deadline_seconds'])):raise PaymentError('Sandbox canary approval expired')
    skus=value['skus']
    if not isinstance(skus,dict) or not 1<=len(skus)<=2:raise PaymentError('Invalid sandbox canary products')
    for product,row in skus.items():
        if product not in purchases.PRODUCTS or purchases.PRODUCTS[product]['source']!='paid' or product.startswith('plan_') or not isinstance(row,dict) or set(row)!={'price_id','amount_minor'}:raise PaymentError('Canary supports registered one-time credit packs only')
        if not isinstance(row['price_id'],str) or not re.fullmatch('price_[A-Za-z0-9]{1,128}',row['price_id']) or type(row['amount_minor']) is not int or row['amount_minor']!=purchases.PRODUCTS[product]['amount_minor'] or row['amount_minor']>value['max_nominal_spend_minor']:raise PaymentError('Canary product differs from the price book')
    return value

def canary_policy(*,current=True):
    path=os.getenv('TULSHE_PAYMENT_CANARY_POLICY_FILE')
    if not path:return None
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise PaymentError('Duplicate sandbox canary fields')
            result[key]=value
        return result
    source=Path(path)
    if not source.is_absolute():raise PaymentError('Private absolute sandbox canary file required')
    descriptor=os.open(source,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(descriptor,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>65536:raise PaymentError('Private sandbox canary file required')
        raw=stream.read(65537)
        if len(raw)>65536:raise PaymentError('Sandbox canary file exceeds its bound')
    try:value=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(PaymentError('Nonfinite sandbox canary value')))
    except (ValueError,TypeError):raise PaymentError('Invalid sandbox canary JSON') from None
    return validate_canary(value,current=current)

def _qualified_skus():return channel_config('stripe')['skus']
def _qualified_policy_hash():return digest(policy())

def _canary_database(conn,value):
    row=conn.execute('SELECT current_database() AS database_name,current_schema() AS schema_name').fetchone()
    if digest({'database_name':row['database_name'],'schema_name':row['schema_name']})!=value['database_namespace_sha256']:raise PaymentError('Wrong sandbox canary database namespace')

def _stripe_service(skus):return StripeSandbox(secret('STRIPE_TEST_SECRET_FILE'),secret('STRIPE_WEBHOOK_SECRET_FILE'),skus)

def _canary_credentials_ready():
    for name,prefix in [('STRIPE_TEST_SECRET_FILE','sk_test_'),('STRIPE_WEBHOOK_SECRET_FILE','whsec_')]:
        source=Path(os.environ[name])
        if not source.is_absolute():raise PaymentError('Private absolute sandbox credential file required')
        descriptor=os.open(source,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(descriptor,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>8192:raise PaymentError('Private sandbox credential file required')
            value=stream.read(8193).decode('ascii').strip()
            if not value.startswith(prefix) or len(value)>8192:raise PaymentError('Scoped sandbox test credential required')

def _intent_service(intent,*,dispatch=False):
    scope=intent['scope']
    if scope['kind']=='canary_unqualified':
        frozen=validate_canary(scope['canary'],current=False)
        _canary_credentials_ready()
        service=_stripe_service(scope['skus'])
        try:
            if service.request('GET','/account').get('id')!=frozen['stripe_account_id']:raise PaymentError('Sandbox canary account changed')
            if dispatch:
                row=scope['skus'][intent['product_id']];price=service.request('GET','/prices/'+row['price_id'])
                if price.get('id')!=row['price_id'] or price.get('active') is not True or price.get('type')!='one_time' or price.get('recurring') is not None or price.get('currency')!='usd' or type(price.get('unit_amount')) is not int or price['unit_amount']!=row['amount_minor']:raise PaymentError('Sandbox canary registered price changed')
        except BaseException:
            service.http.close()
            raise
        return service
    if dispatch:
        if _qualified_policy_hash()!=scope['qualified_policy_hash']:raise PaymentError('Qualified checkout policy changed')
        service=adapter('stripe')
        if isinstance(service,StripeSandbox) and service.prices!=scope['skus']:raise PaymentError('Qualified checkout prices changed')
        return service
    try:
        service=adapter('stripe')
        if not isinstance(service,StripeSandbox) or service.prices==scope['skus']:return service
    except (PaymentError,OSError,KeyError,ValueError):pass
    return _stripe_service(scope['skus'])

def _canonical_intent(service,reference,intent):
    if intent.get('reference_hash') is not None and intent['reference_hash']!=hashlib.sha256(reference.encode()).hexdigest():raise PaymentError('Different session for the original checkout intent')
    if not isinstance(service,StripeSandbox):
        if intent['scope']['kind']=='canary_unqualified':raise PaymentError('Canary requires the official sandbox adapter')
        return service.canonical(reference)
    try:return service.canonical(reference,intent_id=intent['id'],intent_nonce=intent['scope']['nonce'],expected_mode=intent['request_body']['mode'])
    finally:service.http.close()

def _intent_response(intent):
    if intent['response']:return intent['response']
    return {'transaction_id':intent['id'],'checkout_intent_id':intent['id'],'product_id':intent['product_id'],'channel':'stripe','status':'reconciling' if intent['state']!='failed' else 'failed','reconciling':intent['state']!='failed','environment_profile':'payment-sandbox-canary' if intent['scope']['kind']=='canary_unqualified' else 'payment-sandbox','sandbox_qualified':intent['scope']['kind']!='canary_unqualified'}

def _reconciled_response(intent,reference):
    return {'transaction_id':reference,'checkout_intent_id':intent['id'],'receipt':intent['id'],'product_id':intent['product_id'],'channel':'stripe','status':'confirmed','reconciling':False,'environment_profile':'payment-sandbox-canary' if intent['scope']['kind']=='canary_unqualified' else 'payment-sandbox','sandbox_qualified':intent['scope']['kind']!='canary_unqualified'}

def _bind_intent_reference(conn,ident,hashed,workspace_id,user_id,product):
    frozen=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s FOR UPDATE',(ident,)).fetchone()
    if not frozen or frozen['workspace_id']!=workspace_id or frozen['user_id']!=user_id or frozen['product_id']!=product:fail(409,'purchase_ownership_conflict','The original checkout scope differs.')
    if frozen['reference_hash'] not in (None,hashed):fail(409,'purchase_ownership_conflict','The original checkout already has a different session.')
    conn.execute('UPDATE channel_checkout_intents SET reference_hash=%s WHERE id=%s',(hashed,ident))

def _checkout_url(value):
    if not isinstance(value,str) or len(value)>8192 or any(ord(c)<32 or ord(c)==127 for c in value):raise PaymentError('Invalid sandbox checkout URL')
    part=urlsplit(value)
    if part.scheme!='https' or part.hostname!='checkout.stripe.com' or part.port not in (None,443) or part.username or part.password:raise PaymentError('Invalid sandbox checkout URL')
    return value

def _checkout_body(ident,nonce,product,owner,skus):
    body={'mode':'subscription' if product.startswith('plan_') else 'payment','line_items[0][price]':skus[product]['price_id'],'line_items[0][quantity]':'1','client_reference_id':owner,'metadata[tulshe_owner]':owner,'metadata[tulshe_product]':product,'metadata[tulshe_checkout_intent]':ident,'metadata[tulshe_checkout_nonce]':nonce,'success_url':config.WEB_ORIGIN+'/#/account','cancel_url':config.WEB_ORIGIN+'/#/account'}
    if product.startswith('plan_'):body.update({'subscription_data[metadata][tulshe_owner]':owner,'subscription_data[metadata][tulshe_product]':product})
    return body

def checkout_durable(request,product,key=None):
    """Commit exact intent and any canary budget before the one upstream POST."""
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,billing=True);workspace=purchases.billing_scope(conn,workspace,user)
        spec=purchases.PRODUCTS.get(product)
        if not spec:fail(422,'invalid_product','Choose a registered plan or credit pack.')
        if not key:
            if spec['source']=='paid' and workspace['plan']=='free':fail(403,'entitlement_required','Credit packs require an eligible paid plan.')
            fail(422,'idempotency_key_required','Keep one stable checkout key until its result is confirmed.')
        if len(key)>128:fail(422,'idempotency_key_required','Keep one stable checkout key until its result is confirmed.')
        fingerprint=digest({'user_id':user['user_id'],'channel':'stripe','product_id':product})
        legacy=conn.execute('SELECT * FROM channel_checkout_attempts WHERE workspace_id=%s AND idempotency_key=%s',(workspace['id'],key)).fetchone()
        if legacy:
            if legacy['request_hash']!=fingerprint:fail(409,'idempotency_conflict','This checkout key belongs to another product or account.')
            if legacy['response']:return legacy['response']
            fail(409,'checkout_reconciling','The original legacy checkout outcome needs reconciliation. Keep its key.')
        old=conn.execute('SELECT * FROM channel_checkout_intents WHERE workspace_id=%s AND idempotency_key=%s',(workspace['id'],key)).fetchone()
        if old:
            if old['request_hash']!=fingerprint:fail(409,'idempotency_conflict','This checkout key belongs to another product or account.')
            return _intent_response(old)
        if not re.fullmatch(r'checkout-v2:[A-Za-z0-9_-]{16,96}',key):fail(409,'legacy_checkout_reconciliation_required','This pre-durability key has no recorded outcome. Keep it and reconcile the original account operation before explicitly starting a fresh checkout.')
        if spec['source']=='paid' and workspace['plan']=='free':fail(403,'entitlement_required','Credit packs require an eligible paid plan.')
        try:
            approved=canary_policy()
            if approved is not None:
                if approved['workspace_id']!=workspace['id'] or user['user_id'] not in approved['user_ids'] or product not in approved['skus']:raise PaymentError('Sandbox canary scope does not permit this checkout')
                _canary_database(conn,approved)
                _canary_credentials_ready()
                hashed=digest(approved)
                conn.execute('INSERT INTO payment_canary_authorizations(id,policy_hash,policy,max_calls,max_minor) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(approved['authorization_id'],hashed,jsonb(approved),approved['max_checkout_calls'],approved['max_nominal_spend_minor']))
                authority=conn.execute('SELECT * FROM payment_canary_authorizations WHERE id=%s FOR UPDATE',(approved['authorization_id'],)).fetchone()
                if authority['policy_hash']!=hashed:raise PaymentError('Sandbox canary authorization cannot change')
                if authority['used_calls']>=authority['max_calls'] or authority['used_minor']+spec['amount_minor']>authority['max_minor']:raise PaymentError('Sandbox canary execution budget exhausted')
                conn.execute('UPDATE payment_canary_authorizations SET used_calls=used_calls+1,used_minor=used_minor+%s WHERE id=%s',(spec['amount_minor'],authority['id']))
                skus=approved['skus'];scope={'kind':'canary_unqualified','canary':approved,'authorization_id':authority['id']};deadline=min(_utc(approved['expires_at']),now()+timedelta(seconds=approved['deadline_seconds']))
            else:skus=_qualified_skus();scope={'kind':'qualified_sandbox','qualified_policy_hash':_qualified_policy_hash()};deadline=now()+timedelta(seconds=30)
            if product not in skus:raise PaymentError('Product is not enabled')
        except (PaymentError,OSError,ValueError,KeyError):fail(409,'channel_unqualified','This checkout needs an active scoped sandbox policy and execution budget.')
        ident=uid('checkout');nonce=secrets.token_hex(24);owner=owner_token(user['user_id'],workspace['id']);body=_checkout_body(ident,nonce,product,owner,skus)
        scope.update(skus=skus,nonce=nonce,owner_token=owner)
        upstream_key='checkout-intent:'+ident
        conn.execute("INSERT INTO channel_checkout_intents(id,workspace_id,user_id,product_id,idempotency_key,request_hash,request_body,body_hash,upstream_key,scope,state,deadline) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'dispatching',%s)",(ident,workspace['id'],user['user_id'],product,key,fingerprint,jsonb(body),digest(body),upstream_key,jsonb(scope),deadline))
        audit(conn,workspace['id'],user['user_id'],'checkout.intent_admitted',ident,{'canary_unqualified':approved is not None})
    # A replay never dispatches this intent, including a crash before this point.
    started=False;service=None
    try:
        with transaction() as conn:
            user,current=identity.scoped(conn,request,billing=True);current=purchases.billing_scope(conn,current,user)
            intent=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s FOR UPDATE',(ident,)).fetchone()
            if current['id']!=intent['workspace_id'] or user['user_id']!=intent['user_id'] or current['plan']=='free' and spec['source']=='paid':raise PaymentError('Checkout billing authority changed')
            if intent['state']!='dispatching':return _intent_response(intent)
            if now()>=intent['deadline'] or digest(intent['request_body'])!=intent['body_hash']:raise PaymentError('Checkout dispatch deadline or intent changed')
            if intent['scope']['kind']=='canary_unqualified':
                fresh=canary_policy()
                if fresh is None or digest(fresh)!=digest(intent['scope']['canary']):raise PaymentError('Sandbox canary execution approval changed')
                _canary_database(conn,fresh)
            service=_intent_service(intent,dispatch=True)
            if now()>=intent['deadline']:raise PaymentError('Checkout dispatch deadline expired')
            started=True
            if isinstance(service,StripeSandbox):result=service.request('POST','/checkout/sessions',headers={'Idempotency-Key':intent['upstream_key']},data=intent['request_body'],timeout=max(.1,min(15,(intent['deadline']-now()).total_seconds())))
            elif intent['scope']['kind']=='qualified_sandbox':result=service.checkout(product,owner,config.WEB_ORIGIN+'/#/account',intent['upstream_key'])
            else:raise PaymentError('Canary requires the official sandbox adapter')
            _checkout_url(result.get('url'))
            if not isinstance(result.get('id'),str) or not re.fullmatch('cs_test_[A-Za-z0-9_]{1,200}',result['id']):raise PaymentError('Invalid sandbox checkout receipt')
            bind(conn,'stripe',result['id'],current,user,product,result.get('customer'),intent_id=ident)
            response={'transaction_id':result['id'],'checkout_intent_id':ident,'receipt':ident,'product_id':product,'channel':'stripe','status':'pending','url':result['url'],'requires_server_confirmation':True,'environment_profile':'payment-sandbox-canary' if approved is not None else 'payment-sandbox','sandbox_qualified':approved is None}
            conn.execute("UPDATE channel_checkout_intents SET state='accepted',response=%s,updated_at=now() WHERE id=%s",(jsonb(response),ident))
        return response
    except BaseException as error:
        # This is a separate transaction: rollback of a failed vendor request must
        # never erase the committed intent or return its consumed canary budget.
        try:
            with transaction() as conn:
                conn.execute("UPDATE channel_checkout_intents SET state=%s,updated_at=now() WHERE id=%s AND state='dispatching'",('unknown' if started else 'failed',ident))
                intent=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s',(ident,)).fetchone()
        except Exception:raise error
        if not isinstance(error,Exception) or isinstance(error,HTTPException):raise
        return _intent_response(intent)
    finally:
        if isinstance(service,StripeSandbox):service.http.close()

def _notification_service(channel):
    try:return adapter(channel)
    except (PaymentError,OSError,KeyError,ValueError):
        if channel!='stripe':raise
        # Signature verification alone authorizes no purchase. Existing intent
        # lookup + canonical exact binding are still mandatory below.
        return _stripe_service({})

def _link_intent(conn,link):
    if not link.get('checkout_intent_id'):return None
    intent=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s AND workspace_id=%s',(link['checkout_intent_id'],link['workspace_id'])).fetchone()
    if intent is None:raise PaymentError('Original checkout intent scope changed')
    if intent['scope']['kind']=='canary_unqualified':_canary_database(conn,intent['scope']['canary'])
    return intent

def _recover_checkout_notice(conn,obj):
    if not isinstance(obj,dict):return None
    metadata=obj.get('metadata',{})
    if not isinstance(metadata,dict) or not _id(metadata.get('tulshe_checkout_intent')):return None
    intent=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s',(metadata['tulshe_checkout_intent'],)).fetchone()
    if not intent or intent['state'] not in {'dispatching','unknown','accepted'} or not isinstance(metadata.get('tulshe_checkout_nonce'),str) or not re.fullmatch('[0-9a-f]{48}',metadata['tulshe_checkout_nonce']) or not hmac.compare_digest(metadata['tulshe_checkout_nonce'],intent['scope']['nonce']):return None
    workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(intent['workspace_id'],)).fetchone()
    intent=conn.execute('SELECT * FROM channel_checkout_intents WHERE id=%s FOR UPDATE',(intent['id'],)).fetchone()
    if intent['state'] not in {'dispatching','unknown','accepted'}:return None
    if intent['scope']['kind']=='canary_unqualified':_canary_database(conn,intent['scope']['canary'])
    service=_intent_service(intent);value=_canonical_intent(service,obj['id'],intent)
    if value.product_id!=intent['product_id'] or value.owner_token!=intent['scope']['owner_token']:raise PaymentError('Canonical checkout intent binding changed')
    link=bind(conn,'stripe',obj['id'],workspace,{'user_id':intent['user_id']},intent['product_id'],value.customer_id,intent_id=intent['id'])
    response=_reconciled_response(intent,obj['id'])
    conn.execute("UPDATE channel_checkout_intents SET state='accepted',response=COALESCE(response,%s),updated_at=now() WHERE id=%s",(jsonb(response),intent['id']))
    return link
