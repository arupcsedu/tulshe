"""Synthetic CPU fixtures only; no native/model/provider or production approval."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace
import pytest

from . import crypto,model_lab_coordinator_timing as clock
from .db import digest,now
from .test_model_lab_phase_timing import Result,LeaseDB


def profile():
 return {'schema_version':clock.SCHEMA+'-profile','scope':{'kind':'private_case',
  'workspace_id':'synthetic-workspace','operator_id':'synthetic-operator','campaign_id':'synthetic-campaign',
  'head_epoch':1,'budget_scope_digest':'c'*64,'experiment_id':'synthetic-parent',
  'config_sha256':'a'*64,'pair_digest':'b'*64},'source_sha256':clock.source_digest(),
  'expires_at':(now()+timedelta(hours=1)).isoformat(),'max_wall_seconds':3600,
  'cleanup_wait_seconds':0,'max_jobs':11,'max_quoted_credits':630}


def subject():
 return {'id':'synthetic-parent','workspace_id':'synthetic-workspace','operator_id':'synthetic-operator',
  'config_sha256':'a'*64,'lease_token':'original-token','worker_id':'original-worker','attempt':1}


def work():
 return {'case_kind':'paired','max_jobs':11,'max_quoted_credits':630,'max_wall_seconds':7200,
  'accepted_credit_ceiling':630,'parent_units':1,'training_actions':0}


@pytest.fixture
def encryption(tmp_path,monkeypatch):
 path=tmp_path/'synthetic-keyring.json';crypto.create_keyring(path)
 monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(path));monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local')


@pytest.mark.parametrize('field,value', [('max_jobs',True),('max_jobs',200001),('max_quoted_credits',-1),
 ('max_wall_seconds',float('nan')),('max_wall_seconds',0),('cleanup_wait_seconds',61),
 ('source_sha256','0'*64),('expires_at','2000-01-01T00:00:00Z'),('expires_at','2030-01-01')])
def test_profile_bounds_source_and_expiry_are_real_closed_inputs(field,value):
 data=profile();data[field]=value
 with pytest.raises(ValueError):clock.validate_profile(data)


def test_profile_is_not_compute_science_or_admission_authority():
 data=profile();assert clock.validate_profile(data)==data
 for key in ['qualified','funded','release_qualified','second_experiment_id']:
  changed=deepcopy(data);changed[key]=True
  with pytest.raises(ValueError,match='SCHEMA'):clock.validate_profile(changed)
 data['scope']['arbitrary_path']='/untrusted'
 with pytest.raises(ValueError,match='SCOPE'):clock.validate_profile(data)


def test_unset_profile_and_changed_private_file_are_not_measurements(tmp_path,monkeypatch):
 monkeypatch.delenv(clock.PROFILE_ENV,raising=False);monkeypatch.delenv(clock.PROFILE_SHA_ENV,raising=False)
 assert clock._profile_document()is None
 path=tmp_path/'profile.json';raw=json.dumps(profile()).encode();path.write_bytes(raw);path.chmod(0o600)
 monkeypatch.setenv(clock.PROFILE_ENV,str(path));monkeypatch.setenv(clock.PROFILE_SHA_ENV,hashlib.sha256(raw).hexdigest())
 assert clock._profile_document()[1]['max_jobs']==11
 path.write_bytes(raw+b' ')
 with pytest.raises(ValueError,match='PIN_CHANGED'):clock._profile_document()
 path.write_bytes(raw);path.chmod(0o644)
 with pytest.raises(ValueError):clock._profile_document()


class ClockDB:
 """Fake storage only; actual constraints/commit visibility need owned PG."""
 def __init__(self):self.records={};self.collections={};self.depth=0;self.zero_update=False
 def execute(self,sql,args=()):
  if sql.startswith('SELECT id FROM model_lab_coordinator_intents'):
   return Result([r for r in self.records.values()if r['owner_key']==args[0]])
  if sql.startswith('SELECT 1 FROM model_lab_coordinator_intents'):
   return Result([r for r in self.records.values()if r['owner_key']==args[0]])
  if sql.startswith('SELECT * FROM model_lab_coordinator_intents'):
   return Result([self.records[args[0]]]if args[0]in self.records else[])
  if sql.startswith('SELECT * FROM model_lab_coordinator_collections'):
   return Result([self.collections[args[0]]]if args[0]in self.collections else[])
  if sql.startswith('INSERT INTO model_lab_coordinator_collections'):
   pin,owner,workspace,p,attestation=args
   self.collections[pin]={'profile_sha256':pin,'owner_key':owner,'workspace_id':workspace,
    'profile':p.obj,'attestation':attestation.obj};return Result([])
  if sql.startswith('INSERT INTO model_lab_coordinator_intents'):
   ident,pin,workspace,owner,phase,intent,checksum=args
   self.records[ident]={'id':ident,'profile_sha256':pin,'workspace_id':workspace,'owner_key':owner,'phase':phase,
    'intent':intent.obj,'intent_sha256':checksum,'status':'started','created_at':now()};return Result([])
  if sql.startswith('SELECT id FROM workspaces'):return Result([{'id':'synthetic-workspace'}])
  if sql.startswith('UPDATE model_lab_coordinator_intents'):
   sealed,checksum,ident,expected=args;record=self.records[ident]
   changed=record['status']=='started'and record['intent_sha256']==expected and not self.zero_update
   if changed:record.update(status='completed'if "status='completed'"in sql else'incomplete',
    receipt=sealed.obj,receipt_sha256=checksum)
   return SimpleNamespace(rowcount=int(changed))
  pytest.fail('Unexpected synthetic SQL '+sql)


@pytest.fixture
def world(encryption,monkeypatch):
 data=profile();pin='d'*64;db=ClockDB();state={'scope':deepcopy(data['scope']),'work':work(),
  'prior':False,'jobs':[],'fingerprint':'e'*64,'proof_ready':True}
 @contextmanager
 def tx():
  db.depth+=1
  try:yield db
  finally:db.depth-=1
 monkeypatch.setattr(clock,'transaction',tx)
 monkeypatch.setattr(clock,'_profile_document',lambda:(pin,deepcopy(data)))
 monkeypatch.setattr(clock,'_snapshot',lambda *a,**k:(deepcopy(state['scope']),deepcopy(state['work'])))
 monkeypatch.setattr(clock,'_jobs',lambda *a:deepcopy(state['jobs']))
 monkeypatch.setattr(clock,'_prior_work',lambda *a:state['prior'])
 monkeypatch.setattr(clock,'_subject',lambda *a,**k:(subject(),None))
 monkeypatch.setattr(clock,'_fingerprint',lambda *a:state['fingerprint'])
 monkeypatch.setattr(clock,'_canonical',lambda *a:{'canonical_fingerprint':state['fingerprint'],
  'coverage':{'case_kind':'paired'},'quality_evaluation_bundle_included':False}if state['proof_ready']else None)
 return SimpleNamespace(data=data,pin=pin,db=db,state=state)


def test_real_begin_commits_identity_before_callback_and_rejects_reentry_without_env(world):
 ticket=clock.begin_private_case(subject());assert ticket is not None
 assert world.db.records[ticket.id]['status']=='started'and world.db.depth==0
 assert clock._collection(world.db,world.db.records[ticket.id])['profile']==world.data
 # Existing original is observed before even consulting current process env.
 with pytest.raises(clock.StatusOnly):clock.begin_private_case(subject())
 assert len(world.db.records)==1


@pytest.mark.parametrize('change',['prior','jobs','wrong_scope','low_jobs','high_jobs','credits','wall','expired','source'])
def test_no_retrospective_misbinding_or_cap_raise_can_create_clock(world,change):
 if change=='prior':world.state['prior']=True
 elif change=='jobs':world.state['jobs']=[{'id':'already-admitted'}]
 elif change=='wrong_scope':world.state['scope']['config_sha256']='0'*64
 elif change=='low_jobs':world.data['max_jobs']=10
 elif change=='high_jobs':world.data['max_jobs']=12
 elif change=='credits':world.state['work']['accepted_credit_ceiling']=629
 elif change=='wall':world.data['max_wall_seconds']=7201
 elif change=='expired':world.data['expires_at']='2000-01-01T00:00:00Z'
 else:world.data['source_sha256']='0'*64
 assert clock.begin_private_case(subject())is None and not world.db.records


def test_unrelated_expired_profile_is_noop_not_admission_or_failure(world):
 world.data['scope']['experiment_id']='different-original'
 world.data['expires_at']='2000-01-01T00:00:00Z'
 assert clock.begin_private_case(subject())is None and not world.db.records


def test_encrypted_completed_clock_has_no_GPU_quality_or_funding_claim(world):
 ticket=clock.begin_private_case(subject());receipt=clock.finish(ticket)
 assert receipt and receipt['status']=='completed'and 0<receipt['wall_seconds']<=3600
 assert receipt['quality_qualified']is receipt['release_qualified']is False
 assert receipt['gpu_seconds']is receipt['operating_cost_usd']is None
 assert clock._open(world.db.records[ticket.id],'interval',ticket.id)==receipt
 with pytest.raises(crypto.EncryptionError):clock._open(world.db.records[ticket.id],'interval','different-clock')


@pytest.mark.parametrize('fault',['failed','lost','heartbeat','clock','process','profile','source','unknown_ACK','zero_update'])
def test_original_uncertainty_never_produces_completed_receipt(world,monkeypatch,fault):
 ticket=clock.begin_private_case(subject());kwargs={}
 if fault in{'failed','lost'}:kwargs[fault]=True
 elif fault=='heartbeat':kwargs['heartbeat_alive']=True
 elif fault=='clock':monkeypatch.setattr(clock.time,'monotonic_ns',lambda:ticket.intent['start_ns']-1)
 elif fault=='process':monkeypatch.setattr(clock,'process_identity',lambda:{'pid':'replacement'})
 elif fault=='profile':world.data['max_wall_seconds']=1
 elif fault=='source':monkeypatch.setattr(clock,'source_digest',lambda:'0'*64)
 elif fault=='unknown_ACK':world.state['proof_ready']=False
 else:world.db.zero_update=True
 assert clock.finish(ticket,**kwargs)is None
 if not world.db.zero_update:
  row=world.db.records[ticket.id];assert row['status']=='incomplete'
  assert clock._open(row,'interval',ticket.id)['wall_seconds']is None


def test_post_IO_source_fingerprint_change_rejected_and_proof_io_has_no_workspace_lock(world,monkeypatch):
 ticket=clock.begin_private_case(subject());observed=[]
 def proof(conn,record):
  observed.append(conn.depth);world.state['fingerprint']='changed'
  return {'canonical_fingerprint':'original'}
 monkeypatch.setattr(clock,'_canonical',proof)
 assert clock.finish(ticket)is None and observed==[1]
 assert world.db.records[ticket.id]['status']=='incomplete'


def test_regular_jobs_never_touch_optional_collector_database(monkeypatch):
 monkeypatch.setattr(clock,'transaction',lambda:pytest.fail('Unrelated job touched collector DB'))
 assert clock.worker_begin({'payload':{'internal_purpose':'ordinary-user'}})is None


@pytest.mark.parametrize('change',['second_claim','wrong_token','anomaly','newer_lease'])
def test_worker_original_lease_rules_are_not_relaxed(change):
 db=LeaseDB();job={'id':'job','_lease_token':'token'}
 if change=='second_claim':db.lease['claim_ordinal']=2
 elif change=='wrong_token':job['_lease_token']='different'
 elif change=='anomaly':db.lease['clock_anomaly']=True
 else:db.extra=[deepcopy(db.lease)]
 with pytest.raises(ValueError,match='PHASE_'):clock._lease(db,job,completed=False)


def calibration(phase='case_coordinator',kind='paired'):
 return {'phase':phase,'method_id':clock.PHASE_METHODS[phase][0],'unit_scope':clock.PHASE_METHODS[phase][1],
  'coverage':{'case_kind':kind,'covered_parent_units':200,'covered_outer_agent_calls':16,
   'covered_training_actions':1,'covered_inner_agent_calls':9,'covered_video_requests':2,
   'covered_critical_scanner_calls':2 if kind=='critical_safety'else 0}}


def test_case_kinds_are_distinct_and_caps_do_not_imply_executed_coverage():
 schedule={'validation':{'sample_seed_units':200},'final':{'matched_pairs':200}}
 assert clock.budget_coverage(calibration(),schedule)=='paired'
 assert clock.budget_coverage(calibration(kind='critical_safety'),schedule)=='critical_safety'
 assert clock.budget_coverage(calibration('comparison_coordinator',None),schedule)is None
 for key,value in [('covered_parent_units',199),('covered_outer_agent_calls',9),('covered_training_actions',0)]:
  actual=calibration('comparison_coordinator',None);actual['coverage'][key]=value
  with pytest.raises(ValueError,match='FULL_COMPARISON'):clock.budget_coverage(actual,schedule)


@pytest.mark.parametrize('value',[None,0,1,True])
def test_unknown_or_partial_critical_scanner_coverage_is_not_two_calls(value):
 actual=calibration(kind='critical_safety');actual['coverage']['covered_critical_scanner_calls']=value
 with pytest.raises(ValueError,match='CRITICAL_CASE_COVERAGE'):clock.budget_coverage(actual,{})


def test_historical_campaign_lease_can_advance_without_retiming_original_interval(monkeypatch):
 record={'id':'original-run','lease_token':'later-lease','worker_id':'later-worker'}
 class DB:
  def execute(self,sql,args):return Result([record])
 intent={'scope':{'kind':'safety_case','run_id':'original-run','case_id':'fixed'},
  'parent_lease_sha256':digest('original-lease'),'parent_worker_id':'original-worker'}
 with pytest.raises(ValueError,match='ORIGINAL_LEASE_CHANGED'):clock._subject(DB(),intent)
 assert clock._subject(DB(),intent,historical=True)==(record,'fixed')


def test_entry_clock_includes_prospective_preflight_and_persistence(world,monkeypatch):
 ticks=iter([1_000_000_000,3_000_000_000,5_000_000_000])
 monkeypatch.setattr(clock.time,'monotonic_ns',lambda:next(ticks))
 ticket=clock.begin_private_case(subject());assert ticket.intent['start_ns']==1_000_000_000
 assert clock.finish(ticket)['wall_seconds']==4


def test_locked_final_reread_rejects_concurrent_incomplete_without_publishing_completion(world,monkeypatch):
 ticket=clock.begin_private_case(subject())
 def original_proof(conn,record):
  # Synthetic interleaving: another original observer closes the interval
  # after proof I/O and before the final workspace/intent-row lock.
  clock.incomplete(ticket,'COORDINATOR_SYNTHETIC_CONCURRENT_INTERRUPTION')
  return {'canonical_fingerprint':world.state['fingerprint']}
 monkeypatch.setattr(clock,'_canonical',original_proof)
 assert clock.finish(ticket)is None
 stored=clock._open(world.db.records[ticket.id],'interval',ticket.id)
 assert stored['status']=='incomplete'and stored['reason']=='COORDINATOR_SYNTHETIC_CONCURRENT_INTERRUPTION'


class WorkerDB(ClockDB):
 """Synthetic rows; actual lease/membership/crypto/ACK functions remain real."""
 def __init__(self,parent,job):
  super().__init__();self.parent=parent;self.job=job;self.workers={};self.lease=LeaseDB()
  self.attempt={'state':'processing','lease_token':'token'};self.capacity={'released_at':None}
  self.call={'job_id':job['id'],'role':'master','round':0,'quote_id':'quote','credits':20,'body_hash':'f'*64}
  self.event=True
 def execute(self,sql,args=()):
  if sql.startswith('SELECT * FROM model_lab_coordinator_intents WHERE workspace_id='):
   return Result([r for r in self.records.values()if r['workspace_id']==args[0]and r['status']=='started'])
  if sql.startswith('SELECT * FROM jobs WHERE id='):return Result([self.job])
  if sql.startswith('SELECT * FROM model_lab_experiments WHERE id='):return Result([self.parent])
  if sql.startswith('SELECT * FROM model_lab_agent_calls'):return Result([self.call])
  if sql.startswith('SELECT 1 FROM model_lab_coordinator_worker_receipts')or sql.startswith('SELECT * FROM model_lab_coordinator_worker_receipts'):
   return Result([self.workers[args[0]]]if args[0]in self.workers else[])
  if sql.startswith('INSERT INTO model_lab_coordinator_worker_receipts'):
   ident,workspace,intent,checksum=args
   self.workers[ident]={'job_id':ident,'workspace_id':workspace,'intent':intent.obj,
    'intent_sha256':checksum,'status':'started'};return Result([])
  if sql.startswith('UPDATE model_lab_coordinator_worker_receipts'):
   status,sealed,checksum,ident,expected=args;row=self.workers[ident]
   changed=row['status']=='started'and row['intent_sha256']==expected
   if changed:row.update(status=status,receipt=sealed.obj,receipt_sha256=checksum)
   return SimpleNamespace(rowcount=int(changed))
  if 'FROM execution_leases'in sql or 'FROM outbox'in sql or 'AS live'in sql:return self.lease.execute(sql,args)
  if 'FROM inference_attempts'in sql:return Result([self.attempt])
  if 'FROM job_capacity'in sql:return Result([self.capacity])
  if 'FROM job_events'in sql:return Result([{'yes':1}]if self.event else[])
  return super().execute(sql,args)
 def complete(self):
  self.job.update(state='completed',charge_state='settled',charged_credits=20,released_credits=0,
   result={'synthetic_retained':True},output_text='synthetic retained output')
  self.lease.lease.update(closed_at=now(),close_reason='completed')
  self.lease.outbox.update(done=True,lease_token=None);self.attempt['state']='completed';self.capacity['released_at']=now()


@pytest.fixture
def worker_world(world,monkeypatch,tmp_path):
 from . import worker
 parent=subject()|{'config':{'production':{'pair_digest':'b'*64}}}
 parent['config_sha256']=digest(parent['config']);world.data['scope']['config_sha256']=parent['config_sha256']
 world.state['scope']=deepcopy(world.data['scope'])
 job={'id':'synthetic-job','workspace_id':'synthetic-workspace','user_id':'synthetic-operator',
  'quote_id':'quote','max_credits':20,'state':'processing','charge_state':'reserved',
  'charged_credits':0,'released_credits':0,'result':None,'output_text':'','error':None,
  'reconciling':False,'cancel_requested':False,'_lease_token':'token',
  'payload':{'internal_purpose':'model_lab','model_lab_context':{'experiment_id':parent['id'],
   'slot':'master-plan','role':'master','round':0,'config_sha256':parent['config_sha256']}},'created_at':now()}
 db=WorkerDB(parent,job)
 @contextmanager
 def tx():yield db
 monkeypatch.setattr(clock,'transaction',tx)
 # _snapshot remains an explicitly labelled canonical-fixture seam. The
 # original owner insert/lease/membership/worker ACK and re-verifier are real.
 ticket=clock.begin_private_case(parent);assert ticket
 job['created_at']=now()
 missing=tmp_path/'original-scratch-absent';monkeypatch.setattr(worker,'attempt_folder',lambda _:missing)
 return SimpleNamespace(db=db,job=job,parent=parent,ticket=ticket,scratch=missing)


def test_original_worker_ack_binds_live_first_lease_then_closed_canonical_job(worker_world):
 w=worker_world;intent=clock.worker_begin(w.job)
 assert intent and w.db.workers[w.job['id']]['status']=='started'
 assert intent['members'][0]['member']['kind']=='inner_agent'
 w.db.complete();clock.worker_finish(w.job,intent,lost=False,heartbeat_alive=False,failed=False)
 row=w.db.workers[w.job['id']];assert row['status']=='completed'
 proof=clock._open(row,'worker',w.job['id'])
 assert proof['local_scratch_absent']is proof['heartbeat_stopped']is True
 assert proof['worker_wall_seconds']>0
 record=w.db.records[w.ticket.id]
 assert clock._worker_proof(w.db,record,w.job)['receipt_sha256']==row['receipt_sha256']
 with pytest.raises(ValueError,match='PROCESSING'):clock.worker_begin(w.job)


@pytest.mark.parametrize('fault',['lease_replaced','payload','scratch','lost','heartbeat','failed','capacity',
 'terminal','process','source','clock','outbox','lease_anomaly','attempt_token'])
def test_worker_uncertainty_cannot_publish_original_cleanup_ack(worker_world,monkeypatch,fault):
 w=worker_world;intent=clock.worker_begin(w.job);w.db.complete();kwargs={'lost':False,'heartbeat_alive':False,'failed':False}
 if fault=='lease_replaced':w.db.lease.extra=[deepcopy(w.db.lease.lease)]
 elif fault=='payload':w.job['payload']['changed_after_acceptance']=True
 elif fault=='scratch':w.scratch.mkdir()
 elif fault in{'lost','failed'}:kwargs[fault]=True
 elif fault=='heartbeat':kwargs['heartbeat_alive']=True
 elif fault=='capacity':w.db.capacity['released_at']=None
 elif fault=='terminal':w.db.event=False
 elif fault=='process':monkeypatch.setattr(clock,'process_identity',lambda:{'replacement':True})
 elif fault=='source':monkeypatch.setattr(clock,'source_digest',lambda:'0'*64)
 elif fault=='clock':monkeypatch.setattr(clock.time,'monotonic_ns',lambda:intent['start_ns'])
 elif fault=='outbox':w.db.lease.outbox['lease_token']='replacement'
 elif fault=='lease_anomaly':w.db.lease.lease['clock_anomaly']=True
 else:w.db.attempt['lease_token']='replacement'
 clock.worker_finish(w.job,intent,**kwargs)
 row=w.db.workers[w.job['id']];assert row['status']=='incomplete'
 assert clock._open(row,'worker',w.job['id'])['worker_wall_seconds']is None
 with pytest.raises(ValueError,match='WORKER_INCOMPLETE'):clock._worker_proof(w.db,w.db.records[w.ticket.id],w.job)


@pytest.mark.parametrize('fault',['quote','role','config','operator','old_job','replacement_lease'])
def test_worker_begin_never_accepts_unrelated_or_replayed_request(worker_world,fault):
 w=worker_world
 if fault=='quote':w.db.call['quote_id']='different'
 elif fault=='role':w.db.call['role']='data_developer'
 elif fault=='config':w.job['payload']['model_lab_context']['config_sha256']='0'*64
 elif fault=='operator':w.job['user_id']='different-operator'
 elif fault=='old_job':w.job['created_at']=w.db.records[w.ticket.id]['created_at']-timedelta(seconds=1)
 else:w.db.lease.lease['claim_ordinal']=2
 if fault=='operator':assert clock.worker_begin(w.job)is None
 else:
  with pytest.raises(ValueError):clock.worker_begin(w.job)
 assert not w.db.workers


def test_sealed_worker_ack_cannot_be_replaced_and_reverification_detects_changed_terminal(worker_world):
 w=worker_world;intent=clock.worker_begin(w.job);w.db.complete()
 clock.worker_finish(w.job,intent,lost=False,heartbeat_alive=False,failed=False)
 original=deepcopy(w.db.workers[w.job['id']])
 clock.worker_finish(w.job,intent,lost=True,heartbeat_alive=False,failed=False)
 assert w.db.workers[w.job['id']]==original
 w.job['result']={'changed':True}
 with pytest.raises(ValueError,match='PROOF_CHANGED'):clock._worker_proof(w.db,w.db.records[w.ticket.id],w.job)


@pytest.mark.parametrize('fault',[None,'source_config','reference','closed_failed','attempt','lease'])
def test_private_snapshot_derives_actual_scope_and_workload_not_profile_flags(monkeypatch,fault):
 from . import model_lab as lab,model_lab_production as production
 cfg={'production':{'campaign_id':'canonical-campaign','head_epoch':2,'pair_digest':'b'*64},
  'policy':{'max_wall_seconds':7200},'parameters':{'max_credits':630}}
 current=subject()|{'operation':'production_evaluation','config':cfg,'status':'completed',
  'cancel_requested':False,'recovery_required':False}
 current['config_sha256']=digest(cfg);original=deepcopy(current);seen=[]
 if fault=='source_config':current['config']['parameters']['max_credits']=999
 elif fault=='reference':
  current['config']['production']['reference_asset_id']='unapproved-reference'
  current['config_sha256']=digest(current['config']);original=deepcopy(current)
 elif fault=='closed_failed':current['status']='failed'
 elif fault=='attempt':current['attempt']=2
 elif fault=='lease':current['lease_token']='replacement'
 class DB:
  def execute(self,sql,args=()):return Result([current])
 monkeypatch.setattr(production,'authority_readonly',lambda *a:seen.append('current-private-authority')or True)
 if fault:
  with pytest.raises(ValueError):clock._snapshot(DB(),'private_case',original,active=False)
 else:
  scope,actual=clock._snapshot(DB(),'private_case',original,active=False)
  assert scope['experiment_id']==current['id']and scope['campaign_id']=='canonical-campaign'and scope['head_epoch']==2
  assert actual['max_jobs']==11 and actual['max_quoted_credits']==630 and actual['training_actions']==0
  assert actual['case_kind']=='paired'and actual['expected_video_requests']==2
  assert scope['budget_scope_digest']is None and seen==['current-private-authority']
