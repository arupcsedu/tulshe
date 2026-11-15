"""Server-truth purchase reducer and signed deterministic checkout sandbox.

Fixture signatures are deliberately local-only. Live vendor receipt verification
is delegated to channel adapters, never inferred from a client success response.
"""
import hashlib
import hmac
import json
import os
from datetime import timedelta
import jwt
from . import config,billing,jobs
from .db import now,uid,jsonb,audit
from .errors import fail

PRODUCTS={**{f"plan_{p}":{"credits":v["credits"],"amount_minor":v["price_minor"],"plan":p,"source":"allowance"} for p,v in config.PLANS.items() if p not in {"free","enterprise"}},"pack_1000":{"credits":1000,"amount_minor":1000,"source":"paid"},"pack_3000":{"credits":3000,"amount_minor":3000,"source":"paid"}}

def billing_scope(conn,workspace,user):
    row=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],)).fetchone()
    member=conn.execute('SELECT role FROM memberships WHERE workspace_id=%s AND user_id=%s',(workspace['id'],user['user_id'])).fetchone()
    if not member or member['role'] not in {'owner','admin','billing_manager'}:fail(403,'permission_denied','Billing access changed before this request completed.')
    if user.get('token_hash') and not conn.execute('SELECT 1 FROM sessions WHERE token_hash=%s AND revoked_at IS NULL AND expires_at>now()',(user['token_hash'],)).fetchone():fail(401,'unauthenticated','Sign in again before changing billing.')
    return refresh_plan(conn,row)

def refresh_plan(conn,workspace):
    history=conn.execute('SELECT 1 FROM purchases WHERE workspace_id=%s AND effective_plan IS NOT NULL AND credits>0 LIMIT 1',(workspace['id'],)).fetchone()
    if not history:return workspace
    current=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],)).fetchone()
    active=conn.execute("SELECT effective_plan FROM purchases WHERE workspace_id=%s AND status IN ('verified','grace') AND credits>0 AND effective_plan IS NOT NULL AND (period_end IS NULL OR period_end>now()) ORDER BY COALESCE(period_start,created_at) DESC,created_at DESC,transaction_id DESC LIMIT 1",(workspace['id'],)).fetchone()
    plan=active['effective_plan'] if active else 'free'
    if current['plan']!=plan:
        conn.execute('UPDATE workspaces SET plan=%s WHERE id=%s',(plan,workspace['id']))
        audit(conn,workspace['id'],None,'entitlement.projected',detail={'previous_plan':current['plan'],'plan':plan})
    workspace['plan']=plan
    return workspace

def public_purchase(row):
    return {"id":row["transaction_id"],"transaction_id":row["transaction_id"],"channel":row["channel"],"product_id":row["sku"],"status":row["status"],"credits_granted":row["credits"],"workspace_id":row["workspace_id"],'period_end':row.get('period_end'),'cancel_at_period_end':row.get('cancel_at_period_end',False),'fiat_verified':row.get('fiat_verified',True)}

def checkout(conn,workspace,user,product_id):
    workspace=billing_scope(conn,workspace,user)
    if config.PROFILE!="cpu-dev":fail(409,"checkout_disabled","Configure and qualify a payment channel first.")
    product=PRODUCTS.get(product_id)
    if not product:fail(422,"invalid_product","Choose a configured plan or credit pack.")
    if product["source"]=="paid" and workspace["plan"]=="free":fail(403,"entitlement_required","Credit packs require an eligible paid plan.")
    ident=uid("purchase")
    receipt=jwt.encode({"iss":"tulshe-fixture-checkout","aud":"tulshe-purchase-verification","sub":user["user_id"],"workspace_id":workspace["id"],"transaction_id":ident,"product_id":product_id,"exp":now()+timedelta(hours=1)},config.SECRET,algorithm="HS256")
    conn.execute("INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,credits,amount_minor,receipt_hash,effective_plan) VALUES(%s,%s,%s,'fixture',%s,'pending',0,%s,%s,%s)",(ident,workspace["id"],user["user_id"],product_id,product["amount_minor"],hashlib.sha256(receipt.encode()).hexdigest(),product.get("plan")))
    audit(conn,workspace["id"],user["user_id"],"checkout.created",ident)
    return {"transaction_id":ident,"product_id":product_id,"channel":"fixture","status":"pending","receipt":receipt,"currency":"USD","amount_minor":product["amount_minor"],"requires_server_confirmation":True,"environment_profile":"cpu-dev"}

def verify(conn,workspace,user,body):
    workspace=billing_scope(conn,workspace,user)
    if body["channel"]!="fixture":
        from .commerce import verify as verify_channel
        return verify_channel(conn,workspace,user,body)
    if config.PROFILE!="cpu-dev":fail(404,"not_found","Fixture verification unavailable.")
    try:
        claims=jwt.decode(body["receipt"],config.SECRET,algorithms=["HS256"],audience="tulshe-purchase-verification",issuer="tulshe-fixture-checkout",options={"require":["exp","sub","workspace_id","transaction_id","product_id"]})
    except jwt.PyJWTError:fail(422,"invalid_receipt","The server could not verify this receipt.")
    if claims["sub"]!=user["user_id"] or claims["workspace_id"]!=workspace["id"]:fail(409,"purchase_ownership_conflict","This purchase belongs to another account or workspace.")
    if claims["transaction_id"]!=body["transaction_id"] or claims["product_id"]!=body["product_id"]:fail(422,"receipt_mismatch","The receipt does not match this transaction and product.")
    row=conn.execute("SELECT * FROM purchases WHERE transaction_id=%s AND workspace_id=%s AND user_id=%s",(body["transaction_id"],workspace["id"],user["user_id"])).fetchone()
    if not row:fail(404,"not_found","Purchase is unavailable.")
    if row["receipt_hash"]!=hashlib.sha256(body["receipt"].encode()).hexdigest():fail(422,"invalid_receipt","Receipt integrity check failed.")
    return public_purchase(row)

def signature(raw,timestamp):
    key=os.getenv("TULSHE_FIXTURE_WEBHOOK_SECRET","fixture-webhook-secret-local-only")
    return hmac.new(key.encode(),str(timestamp).encode()+b"."+raw,hashlib.sha256).hexdigest()

def authenticate_webhook(raw,header):
    if config.PROFILE!="cpu-dev":fail(404,"not_found","Fixture webhook unavailable.")
    try:
        parts=dict(p.split("=",1) for p in header.split(","))
        stamp=int(parts["t"])
        if abs(int(now().timestamp())-stamp)>300 or not hmac.compare_digest(parts["v1"],signature(raw,stamp)):raise ValueError()
    except (ValueError,KeyError):fail(401,"invalid_signature","Webhook signature or timestamp is invalid.")
    try:return json.loads(raw)
    except ValueError:fail(422,"invalid_event","Webhook payload is invalid.")

def reduce_event(conn,event):
    from .operations import assert_writer
    assert_writer(conn)
    for field in ("event_id","transaction_id","version","state"):
        if field not in event:fail(422,"invalid_event","Webhook event is missing a required field.")
    if isinstance(event["version"],bool) or not isinstance(event["version"],int) or event["version"]<1:fail(422,"invalid_event","Invalid event version.")
    if event["state"] not in {"pending","verified","grace","expired","refunded","revoked","failed"}:fail(422,"invalid_event","Unsupported purchase state.")
    row=conn.execute("SELECT * FROM purchases WHERE transaction_id=%s",(event["transaction_id"],)).fetchone()
    if not row:fail(404,"not_found","Unknown purchase transaction.")
    workspace=conn.execute("SELECT * FROM workspaces WHERE id=%s FOR UPDATE",(row["workspace_id"],)).fetchone()
    row=conn.execute("SELECT * FROM purchases WHERE transaction_id=%s FOR UPDATE",(event["transaction_id"],)).fetchone()
    prior=conn.execute("SELECT * FROM purchase_events WHERE event_id=%s",(event["event_id"],)).fetchone()
    if prior:
        if prior["transaction_id"]!=event["transaction_id"] or prior["payload"]!=event:fail(409,"event_conflict","Event ID belongs to a different payload.")
        return {"accepted":True,"duplicate":True,"purchase":public_purchase(row)}
    conn.execute("INSERT INTO purchase_events(event_id,transaction_id,version,state,payload) VALUES(%s,%s,%s,%s,%s)",(event["event_id"],event["transaction_id"],event["version"],event["state"],jsonb(event)))
    if event["version"]<=row["version"] or (row["status"] in {"refunded","revoked"} and not event.get('canonical')):
        return {"accepted":True,"stale":True,"purchase":public_purchase(row)}
    state=event["state"];product=PRODUCTS[row["sku"]]
    granted=row["credits"]
    if state=="verified" and not granted:
        if product.get("plan"):
            conn.execute("UPDATE workspaces SET plan=%s WHERE id=%s",(product["plan"],workspace["id"]))
        billing.grant(conn,workspace["id"],product["source"],product["credits"],f"purchase:{row['transaction_id']}",(row['period_end'] or now()+timedelta(days=30)) if product["source"]=="allowance" else None)
        granted=product["credits"]
        if row.get('fiat_verified',True):conn.execute("INSERT INTO fiat_events(id,transaction_id,kind,currency,amount_minor,channel,version) VALUES(%s,%s,'sale',%s,%s,%s,%s)",(uid("fiat"),row["transaction_id"],row["currency"],row["amount_minor"],row["channel"],event["version"]))
    elif state in {"refunded","revoked"} and granted and row['status'] not in {'refunded','revoked'}:
        lot=conn.execute("SELECT * FROM credit_lots WHERE origin=%s FOR UPDATE",(f"purchase:{row['transaction_id']}",)).fetchone()
        if lot:
            active=conn.execute("SELECT DISTINCT j.id FROM reservations r JOIN jobs j ON j.id=r.job_id WHERE r.lot_id=%s AND j.charge_state='reserved'",(lot["id"],)).fetchall()
            for job in active:jobs.terminal(conn,workspace["id"],job["id"],"cancelled")
            lot=conn.execute("SELECT * FROM credit_lots WHERE id=%s",(lot["id"],)).fetchone()
            if lot["available"]:
                billing.journal(conn,workspace["id"],f"reversal:{row['transaction_id']}:{event['version']}","refund",[(lot["id"],"available",-lot["available"]),(lot["id"],"reversal",lot["available"])],metadata={"currency":row["currency"],"amount_minor":row["amount_minor"]})
            conn.execute('UPDATE purchases SET reversed_credits=credits,restorable_credits=restorable_credits+%s,refunded_minor=CASE WHEN fiat_verified THEN amount_minor ELSE 0 END WHERE transaction_id=%s',(lot['available'],row['transaction_id']))
            conn.execute("UPDATE credit_lots SET available=0,frozen=true WHERE id=%s",(lot["id"],))
        if product.get("plan"):
            # Refunding a replaced plan cannot revoke a later verified upgrade.
            active_plan=conn.execute("SELECT effective_plan FROM purchases WHERE workspace_id=%s AND transaction_id<>%s AND status='verified' AND effective_plan IS NOT NULL AND (period_end IS NULL OR period_end>now()) ORDER BY created_at DESC,transaction_id DESC LIMIT 1",(workspace["id"],row["transaction_id"])).fetchone()
            conn.execute("UPDATE workspaces SET plan=%s WHERE id=%s",(active_plan["effective_plan"] if active_plan else "free",workspace["id"]))
        if row.get('fiat_verified',True):conn.execute("INSERT INTO fiat_events(id,transaction_id,kind,currency,amount_minor,channel,version) VALUES(%s,%s,%s,%s,%s,%s,%s)",(uid("fiat"),row["transaction_id"],state,row["currency"],-(row["amount_minor"]-row.get('refunded_minor',0)),row["channel"],event["version"]))
    # A pending/failed notification cannot erase a verified canonical grant.
    if row["status"] in {'verified','grace'} and state in {"pending","failed"}:state=row['status']
    updated=conn.execute("UPDATE purchases SET status=%s,version=%s,credits=%s WHERE transaction_id=%s RETURNING *",(state,event["version"],granted,row["transaction_id"])).fetchone()
    if product.get("plan"):
        # Project every transition from canonical purchase order rather than
        # webhook arrival order, including late verification of an older plan.
        active_plan=conn.execute("SELECT effective_plan FROM purchases WHERE workspace_id=%s AND status IN ('verified','grace') AND credits>0 AND effective_plan IS NOT NULL AND (period_end IS NULL OR period_end>now()) ORDER BY COALESCE(period_start,created_at) DESC,created_at DESC,transaction_id DESC LIMIT 1",(workspace["id"],)).fetchone()
        conn.execute("UPDATE workspaces SET plan=%s WHERE id=%s",(active_plan["effective_plan"] if active_plan else "free",workspace["id"]))
    audit(conn,workspace["id"],row["user_id"],f"purchase.{state}",row["transaction_id"],{"event_id":event["event_id"],"version":event["version"]})
    return {"accepted":True,"duplicate":False,"purchase":public_purchase(updated)}
