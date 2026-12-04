"""Owned PostgreSQL/ASGI canary qualification mechanics; vendor transport is fake.

These tests do not establish authentic vendor execution or qualification.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib,hmac,json,time
from urllib.parse import parse_qs
from uuid import uuid4
import httpx,psycopg,pytest
from fastapi.testclient import TestClient
from services.api import commerce,config
from services.api.main import app
from services.api.payment_channels import StripeSandbox
from q0.test_ledger_integration import reconcile

def headers(owner,key='checkout-v2:original_canary_key_42'):
 return {'Authorization':owner.client.headers['Authorization'],'X-Workspace-ID':owner.workspace_id,'Idempotency-Key':key}

@pytest.fixture
def canary(wallet_factory,verification_dsn,tmp_path,monkeypatch):
 owner=wallet_factory(allowance=10,paid=0,plan='pro');suffix=uuid4().hex
 monkeypatch.setattr(config,'DATA_ROOT',tmp_path);monkeypatch.setenv('TULSHE_PAYMENT_CANARY_DEPLOYMENT_ID','owned_payment_fixture')
 monkeypatch.delenv('TULSHE_PAYMENT_SANDBOX_ENABLED',raising=False);monkeypatch.delenv('TULSHE_PAYMENT_POLICY_FILE',raising=False)
 with psycopg.connect(verification_dsn) as conn:
  database_name,schema_name=conn.execute('SELECT current_database(),current_schema()').fetchone()
 database_hash=commerce.digest({'database_name':database_name,'schema_name':schema_name})
 policy={'schema_version':commerce.CANARY_SCHEMA,'approved':True,'fixture_only':True,'authorization_id':'qa_canary_'+suffix,'approval_receipt_sha256':'a'*64,'deployment_id':'owned_payment_fixture','data_root_sha256':hashlib.sha256(str(tmp_path).encode()).hexdigest(),'database_namespace_sha256':database_hash,'web_origin':config.WEB_ORIGIN,'workspace_id':owner.workspace_id,'user_ids':[owner.user_id],'channel':'stripe','stripe_account_id':'acct_fixture','approved_at':(commerce.now()-timedelta(minutes=1)).isoformat(),'expires_at':(commerce.now()+timedelta(minutes=10)).isoformat(),'deadline_seconds':60,'max_checkout_calls':1,'max_nominal_spend_minor':1000,'skus':{'pack_1000':{'price_id':'price_fixture','amount_minor':1000}}}
 for name,value in [('STRIPE_TEST_SECRET_FILE','sk_test_fixture'),('STRIPE_WEBHOOK_SECRET_FILE','whsec_fixture')]:
  secret=tmp_path/name;secret.write_text(value);secret.chmod(0o600);monkeypatch.setenv(name,str(secret))
 path=tmp_path/'approved-fixture-canary.json';path.write_text(json.dumps(policy));path.chmod(0o600);monkeypatch.setenv('TULSHE_PAYMENT_CANARY_POLICY_FILE',str(path))
 state={'posts':[],'lost':False,'payload':None,'wrong_account':False,'wrong_price':False,'bad_url':False,'extra_sessions':{}}
 def vendor(request):
  if request.url.path=='/v1/account':return httpx.Response(200,json={'id':'acct_other' if state['wrong_account'] else 'acct_fixture'})
  if request.url.path.startswith('/v1/prices/'):return httpx.Response(200,json={'id':'price_fixture','active':True,'type':'one_time','recurring':None,'currency':'usd','unit_amount':1001 if state['wrong_price'] else 1000})
  if request.method=='POST':
   body={key:values[0] for key,values in parse_qs(request.content.decode()).items()};state['posts'].append(body)
   # A different real connection must observe admission before the vendor POST.
   with psycopg.connect(verification_dsn) as conn:
    intent=conn.execute('SELECT state,body_hash FROM channel_checkout_intents WHERE id=%s',(body['metadata[tulshe_checkout_intent]'],)).fetchone()
    budget=conn.execute('SELECT used_calls,used_minor FROM payment_canary_authorizations WHERE id=%s',(policy['authorization_id'],)).fetchone()
   assert intent[0]=='dispatching' and intent[1]==commerce.digest(body) and budget==(1,1000)
   metadata={key[9:-1]:value for key,value in body.items() if key.startswith('metadata[')}
   state['payload']={'id':'cs_test_'+suffix,'livemode':False,'mode':'payment','subscription':None,'metadata':metadata,'client_reference_id':body['client_reference_id'],'line_items':{'data':[{'quantity':1,'price':{'id':'price_fixture'}}]},'amount_total':1000,'currency':'usd','payment_status':'paid','customer':'cus_fixture','payment_intent':{'id':'pi_'+suffix,'latest_charge':{'id':'ch_'+suffix,'amount_refunded':0,'disputed':False}}}
   if state['lost']:raise httpx.ReadTimeout('synthetic lost acknowledgement',request=request)
   return httpx.Response(200,json={'id':state['payload']['id'],'url':'https://evil.example.test/fake' if state['bad_url'] else 'https://checkout.stripe.com/c/pay/fixture'})
  assert state['payload'] is not None
  return httpx.Response(200,json=deepcopy(state['extra_sessions'].get(request.url.path.rsplit('/',1)[-1],state['payload'])))
 clients=[]
 def service(skus):
  client=httpx.Client(transport=httpx.MockTransport(vendor));clients.append(client);return StripeSandbox('sk_test_fixture','whsec_fixture',skus,http=client)
 monkeypatch.setattr(commerce,'_stripe_service',service)
 yield owner,policy,path,state
 for client in clients:client.close()

def post(client,owner,key='checkout-v2:original_canary_key_42',product='pack_1000'):
 return client.post('/v1/billing/checkout',headers=headers(owner,key),json={'channel':'stripe','product_id':product})

def notice(client,state,*,metadata=None,reference=None):
 payload=state['payload'];obj={'object':'checkout.session','id':reference or payload['id'],'metadata':deepcopy(payload['metadata']) if metadata is None else metadata}
 raw=json.dumps({'id':'evt_fixture','livemode':False,'type':'checkout.session.completed','data':{'object':obj}},separators=(',',':')).encode();stamp=int(time.time());mac=hmac.new(b'whsec_fixture',str(stamp).encode()+b'.'+raw,hashlib.sha256).hexdigest()
 return client.post('/v1/webhooks/stripe',content=raw,headers={'Stripe-Signature':f't={stamp},v1={mac}'})

def test_real_contract_canary_is_visible_unqualified_commits_once_and_cannot_exceed_budget(canary,verification_dsn):
 owner,policy,path,state=canary
 with TestClient(app) as client:
  discovery=client.get('/v1/billing/config',headers=headers(owner)).json()
  channel=discovery['channels']['stripe'];assert channel['enabled'] and channel['environment']=='sandbox-canary' and channel['sandbox_qualified'] is False and channel['production_enabled'] is False
  assert discovery['fixture_enabled'] is False
  first=post(client,owner);assert first.status_code==200 and first.json()['sandbox_qualified'] is False and first.json()['status']=='pending',first.text
  assert post(client,owner).json()==first.json() and len(state['posts'])==1
  denied=post(client,owner,key='checkout-v2:another_unique_key_42');assert denied.status_code==409 and len(state['posts'])==1
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==0
  exhausted=client.get('/v1/billing/config',headers=headers(owner)).json();assert not exhausted['channels']['stripe']['enabled'] and not exhausted['fixture_enabled']
 with psycopg.connect(verification_dsn) as conn:assert conn.execute('SELECT count(*) FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]==1

def test_lost_acknowledgement_never_reposts_and_late_callback_after_policy_removal_grants_once(canary,verification_dsn,monkeypatch):
 owner,policy,path,state=canary;state['lost']=True
 with TestClient(app) as client:
  first=post(client,owner);assert first.status_code==200 and first.json()['status']=='reconciling',first.text
  assert len(state['posts'])==1
  path.unlink();later=commerce.now()+timedelta(hours=1);monkeypatch.setattr(commerce,'now',lambda:later)
  assert post(client,owner).json()==first.json() and len(state['posts'])==1
  for _ in range(2):
   callback=notice(client,state);assert callback.status_code==200 and callback.json()['reconciled']==1,callback.text
  replay=post(client,owner);assert replay.status_code==200 and replay.json()['status']=='confirmed' and replay.json()['sandbox_qualified'] is False
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==1000
  state['payload']['payment_intent']['latest_charge']['amount_refunded']=1000
  for _ in range(2):assert notice(client,state).status_code==200
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==0
 assert len(state['posts'])==1
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT used_calls,used_minor FROM payment_canary_authorizations WHERE id=%s',(policy['authorization_id'],)).fetchone()==(1,1000)
  assert conn.execute('SELECT count(*) FROM channel_links WHERE checkout_intent_id=%s',(replay.json()['checkout_intent_id'],)).fetchone()[0]==1
 reconcile(verification_dsn,owner.workspace_id)

@pytest.mark.parametrize('tamper',['canonical_nonce','canonical_id','canonical_mode','account','notice_nonce'])
def test_signed_notification_cannot_adopt_unbound_or_cross_session_purchase(canary,tamper):
 owner,policy,path,state=canary;state['lost']=True
 with TestClient(app) as client:
  assert post(client,owner).json()['status']=='reconciling';metadata=None;reference=state['payload']['id']
  if tamper=='canonical_nonce':metadata=deepcopy(state['payload']['metadata']);state['payload']['metadata']['tulshe_checkout_nonce']='0'*48
  elif tamper=='canonical_id':state['payload']['id']='cs_test_wrong';metadata=deepcopy(state['payload']['metadata'])
  elif tamper=='canonical_mode':state['payload']['mode']='subscription';state['payload']['subscription']={'id':'sub_wrong'}
  elif tamper=='account':state['wrong_account']=True
  elif tamper=='notice_nonce':metadata=deepcopy(state['payload']['metadata']);metadata['tulshe_checkout_nonce']='0'*48
  callback=notice(client,state,metadata=metadata,reference=reference)
  assert callback.status_code in (200,401)
  if callback.status_code==200:assert callback.json()['reconciled']==0
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==0
 assert len(state['posts'])==1

@pytest.mark.parametrize('wrong',['account','price','url'])
def test_mismatched_account_price_or_checkout_url_never_returns_navigation(canary,wrong):
 owner,policy,path,state=canary;state['wrong_'+wrong if wrong!='url' else 'bad_url']=True
 with TestClient(app) as client:
  result=post(client,owner);assert result.status_code==200 and 'url' not in result.json()
  assert result.json()['status']==('reconciling' if wrong=='url' else 'failed')
  assert post(client,owner).json()==result.json()
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==0
 assert len(state['posts'])==(1 if wrong=='url' else 0)

def test_forbidden_workspace_sku_actor_and_cookie_csrf_make_no_intent_or_vendor_call(canary,wallet_factory,verification_dsn):
 owner,policy,path,state=canary;foreign=wallet_factory(plan='pro')
 with TestClient(app) as client:
  assert post(client,foreign).status_code==409
  assert post(client,owner,product='plan_creator').status_code==409
  with psycopg.connect(verification_dsn) as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'billing_manager')",(owner.workspace_id,foreign.user_id))
  actor=client.post('/v1/billing/checkout',headers={**headers(foreign),'X-Workspace-ID':owner.workspace_id},json={'channel':'stripe','product_id':'pack_1000'})
  assert actor.status_code==409
  token=owner.client.headers['Authorization'][7:];client.cookies.set('tulshe_session',token)
  denied=client.post('/v1/billing/checkout',headers={'X-Workspace-ID':owner.workspace_id,'Origin':config.WEB_ORIGIN},json={'channel':'stripe','product_id':'pack_1000'})
  assert denied.status_code==403 and denied.json()['error']['code']=='csrf_failed'
 with psycopg.connect(verification_dsn) as conn:assert conn.execute('SELECT count(*) FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]==0
 assert not state['posts']

def test_billing_role_is_rechecked_after_durable_admission_before_vendor_side_effect(canary,monkeypatch,verification_dsn):
 owner,policy,path,state=canary;original=commerce.audit
 def withdraw_membership(conn,workspace,user,action,*args,**kwargs):
  original(conn,workspace,user,action,*args,**kwargs)
  if action=='checkout.intent_admitted':conn.execute("UPDATE memberships SET role='viewer' WHERE workspace_id=%s AND user_id=%s",(workspace,user))
 monkeypatch.setattr(commerce,'audit',withdraw_membership)
 with TestClient(app) as client:assert post(client,owner).status_code==403
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT state FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]=='failed'
  assert conn.execute('SELECT used_calls FROM payment_canary_authorizations WHERE id=%s',(policy['authorization_id'],)).fetchone()[0]==1
 assert not state['posts']


def test_original_checkout_can_be_rechecked_after_canary_expiry_without_another_post(canary):
 owner,policy,path,state=canary
 with TestClient(app) as client:
  first=post(client,owner);assert first.status_code==200 and first.json()['receipt']==first.json()['checkout_intent_id']
  path.unlink()
  body={'channel':'stripe','transaction_id':first.json()['transaction_id'],'product_id':'pack_1000','receipt':first.json()['receipt']}
  for _ in range(2):
   result=client.post('/v1/purchases/verify',headers=headers(owner),json=body);assert result.status_code==200 and result.json()['status']=='verified',result.text
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==1000
 assert len(state['posts'])==1


def test_nominal_spend_bound_is_independent_of_checkout_call_bound(canary):
 owner,policy,path,state=canary;policy['max_checkout_calls']=2;path.write_text(json.dumps(policy))
 with TestClient(app) as client:
  assert post(client,owner).status_code==200
  denied=post(client,owner,key='checkout-v2:over_nominal_spend_key_42');assert denied.status_code==409
 assert len(state['posts'])==1


def test_committed_intent_that_outlives_dispatch_deadline_never_posts(canary,monkeypatch,verification_dsn):
 owner,policy,path,state=canary;original=commerce.audit;clock=commerce.now()
 def advance(conn,workspace,user,action,*args,**kwargs):
  original(conn,workspace,user,action,*args,**kwargs)
  if action=='checkout.intent_admitted':monkeypatch.setattr(commerce,'now',lambda:clock+timedelta(seconds=121))
 monkeypatch.setattr(commerce,'audit',advance)
 with TestClient(app) as client:
  result=post(client,owner);assert result.status_code==200 and result.json()['status']=='failed'
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT state FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]=='failed'
 assert not state['posts']


def test_known_original_session_cannot_be_replaced_by_another_session_with_same_metadata(canary,verification_dsn):
 owner,policy,path,state=canary
 with TestClient(app) as client:
  first=post(client,owner).json();original=deepcopy(state['payload']);other=deepcopy(original);other['id']='cs_test_second'
  state['extra_sessions'][other['id']]=other
  denied=notice(client,state,reference=other['id']);assert denied.status_code==401
  body={'channel':'stripe','transaction_id':other['id'],'product_id':'pack_1000','receipt':first['receipt']}
  assert client.post('/v1/purchases/verify',headers=headers(owner),json=body).status_code==409
  assert notice(client,state).status_code==200
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==1000
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT reference_hash FROM channel_checkout_intents WHERE id=%s',(first['checkout_intent_id'],)).fetchone()[0]==hashlib.sha256(original['id'].encode()).hexdigest()
  assert conn.execute('SELECT count(*) FROM channel_links WHERE checkout_intent_id=%s',(first['checkout_intent_id'],)).fetchone()[0]==1
 assert len(state['posts'])==1


def test_unknown_manual_recheck_persists_original_session_and_response_without_repost(canary):
 owner,policy,path,state=canary;state['lost']=True
 with TestClient(app) as client:
  first=post(client,owner).json();assert first['status']=='reconciling' and 'receipt' not in first
  body={'channel':'stripe','transaction_id':state['payload']['id'],'product_id':'pack_1000','receipt':first['checkout_intent_id']}
  checked=client.post('/v1/purchases/verify',headers=headers(owner),json=body);assert checked.status_code==200,checked.text
  replay=post(client,owner).json();assert replay['status']=='confirmed' and replay['transaction_id']==state['payload']['id'] and replay['receipt']==first['checkout_intent_id']
  assert notice(client,state).status_code==200
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==1000
 assert len(state['posts'])==1


def test_racing_unknown_callbacks_atomically_bind_only_one_original_session(canary,verification_dsn):
 from concurrent.futures import ThreadPoolExecutor
 owner,policy,path,state=canary;state['lost']=True
 with TestClient(app) as client:
  intent=post(client,owner).json()['checkout_intent_id'];first_id=state['payload']['id'];second=deepcopy(state['payload']);second['id']='cs_test_competing';state['extra_sessions'][second['id']]=second
  with ThreadPoolExecutor(max_workers=2) as executor:
   results=list(executor.map(lambda reference:notice(client,state,reference=reference),[first_id,second['id']]))
  assert sorted(row.status_code for row in results)==[200,401]
  assert client.get('/v1/billing/credits',headers=headers(owner)).json()['paid_credits']==1000
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT count(*) FROM channel_links WHERE checkout_intent_id=%s',(intent,)).fetchone()[0]==1
  reference,response=conn.execute('SELECT reference_hash,response FROM channel_checkout_intents WHERE id=%s',(intent,)).fetchone()
  assert reference==hashlib.sha256(response['transaction_id'].encode()).hexdigest()
 assert len(state['posts'])==1


def test_historical_acknowledged_checkout_replays_exactly_after_policy_and_plan_expiry(canary,verification_dsn,monkeypatch,wallet_factory):
 owner,policy,path,state=canary;key='historical-checkout-key';saved={'transaction_id':'cs_test_historical','product_id':'pack_1000','channel':'stripe','status':'pending','url':'https://checkout.stripe.com/c/pay/historical#original','requires_server_confirmation':True,'environment_profile':'payment-sandbox','original_fixture_marker':'retained-exactly'}
 fingerprint=commerce.digest({'user_id':owner.user_id,'channel':'stripe','product_id':'pack_1000'})
 other=wallet_factory(plan='pro')
 with psycopg.connect(verification_dsn) as conn:
  conn.execute("INSERT INTO channel_checkout_attempts(workspace_id,idempotency_key,request_hash,response,created_at) VALUES(%s,%s,%s,%s,now()-interval '40 days')",(owner.workspace_id,key,fingerprint,commerce.jsonb(saved)))
  conn.execute("UPDATE workspaces SET plan='free' WHERE id=%s",(owner.workspace_id,))
  conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'billing_manager')",(owner.workspace_id,other.user_id))
 path.unlink();future=commerce.now()+timedelta(days=7);monkeypatch.setattr(commerce,'now',lambda:future)
 with TestClient(app) as client:
  for _ in range(2):
   result=post(client,owner,key=key);assert result.status_code==200 and result.json()==saved,result.text
  changed=post(client,owner,key=key,product='pack_3000');assert changed.status_code==409
  other_actor=client.post('/v1/billing/checkout',headers={**headers(other,key),'X-Workspace-ID':owner.workspace_id},json={'channel':'stripe','product_id':'pack_1000'})
  assert other_actor.status_code==409
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT count(*) FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]==0
  assert conn.execute('SELECT count(*) FROM payment_canary_authorizations WHERE id=%s',(policy['authorization_id'],)).fetchone()[0]==0
 assert not state['posts']


def test_historical_unacknowledged_row_is_unknown_not_a_new_checkout_or_fabricated_success(canary,verification_dsn):
 owner,policy,path,state=canary;key='historical-unknown-key'
 fingerprint=commerce.digest({'user_id':owner.user_id,'channel':'stripe','product_id':'pack_1000'})
 with psycopg.connect(verification_dsn) as conn:conn.execute('INSERT INTO channel_checkout_attempts(workspace_id,idempotency_key,request_hash) VALUES(%s,%s,%s)',(owner.workspace_id,key,fingerprint))
 with TestClient(app) as client:
  result=post(client,owner,key=key);assert result.status_code==409 and result.json()['error']['code']=='checkout_reconciling'
 with psycopg.connect(verification_dsn) as conn:assert conn.execute('SELECT count(*) FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]==0
 assert not state['posts']


def test_unrecorded_pre_durability_key_is_not_reposted_or_treated_as_accepted(canary,verification_dsn):
 owner,policy,path,state=canary;key='unrecorded-legacy-outcome'
 with TestClient(app) as client:
  for _ in range(2):
   result=post(client,owner,key=key);assert result.status_code==409 and result.json()['error']['code']=='legacy_checkout_reconciliation_required'
   assert 'reconcile the original account operation' in result.json()['error']['message']
 with psycopg.connect(verification_dsn) as conn:
  assert conn.execute('SELECT count(*) FROM channel_checkout_intents WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]==0
  assert conn.execute('SELECT count(*) FROM payment_canary_authorizations WHERE id=%s',(policy['authorization_id'],)).fetchone()[0]==0
 assert not state['posts']
