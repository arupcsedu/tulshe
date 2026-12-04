"""CPU-only approval/adapter contracts. No database or vendor requests."""
from copy import deepcopy
from datetime import timedelta
import hashlib,json,os
from pathlib import Path
import httpx,pytest
from services.api import commerce,config
from services.api.payment_channels import StripeSandbox,PaymentError

def approved(monkeypatch,tmp_path):
 monkeypatch.setattr(config,'PROFILE','cpu-dev');monkeypatch.setattr(config,'DATA_ROOT',tmp_path);monkeypatch.setattr(config,'WEB_ORIGIN','http://localhost:5194');monkeypatch.setenv('TULSHE_PAYMENT_CANARY_DEPLOYMENT_ID','isolated_fixture')
 return {'schema_version':commerce.CANARY_SCHEMA,'approved':True,'fixture_only':True,'authorization_id':'test_canary','approval_receipt_sha256':'a'*64,'deployment_id':'isolated_fixture','data_root_sha256':hashlib.sha256(str(tmp_path).encode()).hexdigest(),'database_namespace_sha256':'d'*64,'web_origin':config.WEB_ORIGIN,'workspace_id':'qa_workspace','user_ids':['qa_user'],'channel':'stripe','stripe_account_id':'acct_test','approved_at':(commerce.now()-timedelta(minutes=1)).isoformat(),'expires_at':(commerce.now()+timedelta(minutes=10)).isoformat(),'deadline_seconds':60,'max_checkout_calls':1,'max_nominal_spend_minor':1000,'skus':{'pack_1000':{'price_id':'price_test','amount_minor':1000}}}

def test_canary_is_execution_only_and_binds_exact_namespace(monkeypatch,tmp_path):
 value=approved(monkeypatch,tmp_path)
 assert commerce.validate_canary(value)==value
 assert 'sandbox_qualified' not in value
 for name,other in [('PROFILE','staging'),('DATA_ROOT',tmp_path/'foreign'),('WEB_ORIGIN','https://foreign.example.test')]:
  previous=getattr(config,name);monkeypatch.setattr(config,name,other)
  with pytest.raises(PaymentError):commerce.validate_canary(value)
  monkeypatch.setattr(config,name,previous)
 monkeypatch.setenv('TULSHE_PAYMENT_CANARY_DEPLOYMENT_ID','other')
 with pytest.raises(PaymentError):commerce.validate_canary(value)

@pytest.mark.parametrize('key,value',[('approved',False),('approved',1),('fixture_only',False),('channel','apple'),('max_checkout_calls',True),('max_checkout_calls',1.0),('max_checkout_calls',0),('max_checkout_calls',6),('max_nominal_spend_minor',True),('deadline_seconds',29),('deadline_seconds',121),('user_ids',['qa_user','qa_user']),('stripe_account_id','cus_test'),('approval_receipt_sha256','fake')])
def test_canary_rejects_unapproved_or_unbounded_inputs(monkeypatch,tmp_path,key,value):
 policy=approved(monkeypatch,tmp_path);policy[key]=value
 with pytest.raises(PaymentError):commerce.validate_canary(policy)

def test_canary_rejects_subscriptions_wrong_price_extra_fields_and_stale_admission(monkeypatch,tmp_path):
 value=approved(monkeypatch,tmp_path)
 for skus in [{'plan_creator':{'price_id':'price_test','amount_minor':1999}},{'pack_1000':{'price_id':'price_test','amount_minor':999}},{'pack_1000':{'price_id':'price_test','amount_minor':1000,'currency':'USD'}}]:
  other=deepcopy(value);other['skus']=skus
  with pytest.raises(PaymentError):commerce.validate_canary(other)
 other=deepcopy(value);other['sandbox_qualified']=True
 with pytest.raises(PaymentError):commerce.validate_canary(other)
 value['expires_at']=(commerce.now()-timedelta(seconds=1)).isoformat()
 with pytest.raises(PaymentError):commerce.validate_canary(value)
 assert commerce.validate_canary(value,current=False)==value

def test_mounted_canary_requires_private_regular_json_without_duplicate_keys(monkeypatch,tmp_path):
 value=approved(monkeypatch,tmp_path);path=tmp_path/'policy.json';path.write_text(json.dumps(value));path.chmod(0o600);monkeypatch.setenv('TULSHE_PAYMENT_CANARY_POLICY_FILE',str(path))
 assert commerce.canary_policy()==value
 path.chmod(0o644)
 with pytest.raises(PaymentError):commerce.canary_policy()
 path.chmod(0o600);path.write_text(json.dumps(value)[:-1]+',"approved":true}')
 with pytest.raises(PaymentError):commerce.canary_policy()
 link=tmp_path/'link.json';link.symlink_to(path);monkeypatch.setenv('TULSHE_PAYMENT_CANARY_POLICY_FILE',str(link))
 with pytest.raises(OSError):commerce.canary_policy()

def test_checkout_payload_binds_exact_price_owner_intent_nonce_and_origin(monkeypatch,tmp_path):
 value=approved(monkeypatch,tmp_path);body=commerce._checkout_body('checkout_original','unpredictable_nonce','pack_1000','owner_bound',value['skus'])
 assert body['mode']=='payment' and body['line_items[0][price]']=='price_test'
 assert body['metadata[tulshe_checkout_intent]']=='checkout_original' and body['metadata[tulshe_checkout_nonce]']=='unpredictable_nonce'
 assert body['metadata[tulshe_owner]']==body['client_reference_id']=='owner_bound'
 assert body['success_url']==body['cancel_url']==config.WEB_ORIGIN+'/#/account'

def canonical_payload():
 return {'id':'cs_test_original','livemode':False,'mode':'payment','subscription':None,'metadata':{'tulshe_owner':'owner','tulshe_product':'pack_1000','tulshe_checkout_intent':'checkout_original','tulshe_checkout_nonce':'nonce_original'},'client_reference_id':'owner','line_items':{'data':[{'quantity':1,'price':{'id':'price_test'}}]},'amount_total':1000,'currency':'usd','payment_status':'paid'}

@pytest.mark.parametrize('change',[{'id':'cs_test_other'},{'mode':'subscription'},{'subscription':{'id':'sub_wrong'}},{'livemode':True},{'metadata':{'tulshe_checkout_intent':'checkout_original','tulshe_checkout_nonce':'forged','tulshe_product':'pack_1000','tulshe_owner':'owner'}}])
def test_canonical_get_rejects_cross_session_or_forged_late_binding(change):
 payload=canonical_payload();payload.update(change)
 with httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(200,json=payload))) as http:
  service=StripeSandbox('sk_test_fixture','whsec_fixture',{'pack_1000':{'price_id':'price_test','amount_minor':1000}},http=http)
  with pytest.raises(PaymentError):service.canonical('cs_test_original',intent_id='checkout_original',intent_nonce='nonce_original',expected_mode='payment')

def test_canonical_get_accepts_exact_original_late_binding():
 with httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(200,json=canonical_payload()))) as http:
  service=StripeSandbox('sk_test_fixture','whsec_fixture',{'pack_1000':{'price_id':'price_test','amount_minor':1000}},http=http)
  value=service.canonical('cs_test_original',intent_id='checkout_original',intent_nonce='nonce_original',expected_mode='payment')
  assert value.owner_token=='owner' and value.product_id=='pack_1000' and value.amount_minor==1000


def test_canary_credential_preflight_rejects_live_insecure_and_linked_files(monkeypatch,tmp_path):
 for name,value in [('STRIPE_TEST_SECRET_FILE','sk_test_fixture'),('STRIPE_WEBHOOK_SECRET_FILE','whsec_fixture')]:
  path=tmp_path/name;path.write_text(value);path.chmod(0o600);monkeypatch.setenv(name,str(path))
 commerce._canary_credentials_ready()
 path=tmp_path/'STRIPE_TEST_SECRET_FILE';path.write_text('sk_live_disallowed')
 with pytest.raises(PaymentError):commerce._canary_credentials_ready()
 path.write_text('sk_test_fixture');path.chmod(0o644)
 with pytest.raises(PaymentError):commerce._canary_credentials_ready()
 path.chmod(0o600);link=tmp_path/'linked-key';link.symlink_to(path);monkeypatch.setenv('STRIPE_TEST_SECRET_FILE',str(link))
 with pytest.raises(OSError):commerce._canary_credentials_ready()


def test_database_namespace_is_derived_from_current_session_not_an_environment_flag():
 class Result:
  def fetchone(self):return {'database_name':'owned_fixture','schema_name':'public'}
 class Connection:
  def execute(self,query):
   assert 'current_database()' in query and 'current_schema()' in query
   return Result()
 value={'database_namespace_sha256':commerce.digest({'database_name':'owned_fixture','schema_name':'public'})}
 commerce._canary_database(Connection(),value)
 value['database_namespace_sha256']=commerce.digest({'database_name':'foreign','schema_name':'public'})
 with pytest.raises(PaymentError):commerce._canary_database(Connection(),value)


@pytest.mark.parametrize('url',['https://checkout.stripe.com/c/pay/original#opaque-fragment','https://checkout.stripe.com:443/c/pay/original'])
def test_checkout_navigation_accepts_only_bounded_stripe_hosted_links_including_opaque_fragments(url):
 assert commerce._checkout_url(url)==url

@pytest.mark.parametrize('url',['https://checkout.stripe.com.evil.example/c/pay/x','https://user:pass@checkout.stripe.com/c/pay/x','http://checkout.stripe.com/c/pay/x','https://checkout.stripe.com:8443/c/pay/x','https://checkout.stripe.com/c/pay/x\n','javascript:alert(1)',None])
def test_checkout_navigation_rejects_cross_origin_credentials_ports_controls_and_nonurls(url):
 with pytest.raises((PaymentError,ValueError)):commerce._checkout_url(url)
