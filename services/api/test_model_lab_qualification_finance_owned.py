"""PREPARED actual SQL/crypto/wallet admission controls; no native authority.

Root alone runs this in nonce-owned disposable PostgreSQL. Native/issuer input
resolution is an explicitly inert synthetic boundary; wallet, actor, profile,
immutability, grant admission and transaction ordering remain real production
code. No fake human review, model output or scientific qualification is produced.
"""
from datetime import timedelta
import hashlib,json
from types import SimpleNamespace
import pytest
from . import billing,db,model_lab_qualification_enrollment as enrollment
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create


@pytest.fixture
def candidate(owned,monkeypatch):
 monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED',raising=False)
 env=owned;response=create(env);assert response.status_code==201,response.text
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(response.json()['id'],)).fetchone()
  token=conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
  protocol={'synthetic_native_and_issuer_boundary':True,'qualified':False}
  conn.execute("INSERT INTO model_lab_metric_preregistrations(id,workspace_id,campaign_id,head_epoch,operator_id,dataset_digest,protocol_sha256,issuer_profile_sha256,content,content_sha256)VALUES('synthetic-finance-protocol','workspaceA',%s,%s,'operator',%s,%s,%s,%s,%s)",
   (row['id'],row['head_epoch'],'a'*64,'b'*64,'c'*64,db.jsonb(protocol),db.digest(protocol)))
 profile={'schema_version':enrollment.SCHEMA+'-profile','action_id':'synthetic-finance-original','source_sha256':enrollment.source_digest(),
  'scope':{'workspace_id':'workspaceA','campaign_id':row['id'],'operator_id':'operator','head_epoch':row['head_epoch'],
   'campaign_config_sha256':row['config_sha256'],'dataset_digest':'a'*64,'serving_authority_sha256':'b'*64,'serving_runtime_sha256':'c'*64},
  'preregistration':{'id':'synthetic-finance-protocol','content_sha256':db.digest(protocol)},'source_pair_id':'synthetic-source-pair',
  'host_profile':{'path':'/tmp/synthetic-unused-host-profile','sha256':'d'*64},
  'prompts':[{'sample_id':'scn09600-cam00','seed':42,'prompt':'Original synthetic SQL control; no model is invoked.'}],
  'pair_budget':{'max_credits':630,'max_execution_seconds':300,'max_storage_bytes':1024**2,'retention_days':1},
  'limits':{'max_wall_seconds':1200,'max_credits':630,'max_storage_bytes':8*1024**2,'max_native_operations':2,'max_active_parents':1},
  'expires_at':(db.now()+timedelta(hours=2)).isoformat()}
 path=env['tmp']/'synthetic-qualification-finance-profile.json';raw=json.dumps(profile,sort_keys=True,separators=(',',':')).encode();path.write_bytes(raw);path.chmod(0o600)
 pin=hashlib.sha256(raw).hexdigest();events=[]
 inputs={'synthetic_native_and_issuer_boundary':True,'slots':[{'sample_id':'scn09600-cam00','seed':42}],
  'approval_expires_at':(db.now()+timedelta(hours=1)).isoformat()}
 def full(conn,p):
  assert conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']=='on'
  events.append('full-readonly-preflight');return inputs
 def metadata(conn,actual,p,resolved):
  assert resolved==inputs and actual['status']=='queued'
  assert conn.execute('SELECT config_sha256 FROM '+enrollment.TABLE+' WHERE id=%s',(actual['id'],)).fetchone()['config_sha256']==actual['config_sha256']
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  events.append('locked-metadata-before-commit')
 monkeypatch.setattr(enrollment,'_inputs',full);monkeypatch.setattr(enrollment,'_admission_metadata',metadata)
 def admit(request='synthetic-original-request'):
  return enrollment.admit_from_profile(path,pin,session_hash=token,request_id=request,expected_head_epoch=row['head_epoch'])
 return SimpleNamespace(env=env,profile=profile,path=path,pin=pin,events=events,admit=admit)


def fund(credits,*,lifetime_hours=3):
 with db.transaction()as conn:
  billing.grant(conn,'workspaceA','allowance',credits,'synthetic-enrollment-finance',db.now()+timedelta(hours=lifetime_hours))


def test_actual_funded_admission_commits_once_without_native_jobs(candidate):
 fund(630);first=candidate.admit();again=candidate.admit()
 assert first==again and first['status']=='queued'and first['qualified_metric_issued']is False
 assert candidate.events==['full-readonly-preflight','locked-metadata-before-commit']
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM '+enrollment.TABLE).fetchone()['n']==1
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  assert billing.credits(conn,'workspaceA','creator')['available_credits']==630
  assert not conn.execute('SELECT 1 FROM credit_lots WHERE held<>0').fetchone()


def test_actual_one_credit_short_never_admits_or_spends(candidate):
 fund(629)
 with pytest.raises(ValueError,match='COMPLETE_CREDITS_THROUGH_GRANT'):candidate.admit()
 assert candidate.events==['full-readonly-preflight']
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM '+enrollment.TABLE).fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  assert billing.credits(conn,'workspaceA','creator')['available_credits']==629


def test_actual_expiring_credit_is_not_whole_cohort_funding(candidate):
 fund(630,lifetime_hours=.05)
 with pytest.raises(ValueError,match='COMPLETE_CREDITS_THROUGH_GRANT'):candidate.admit()
 with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM '+enrollment.TABLE).fetchone()['n']==0
