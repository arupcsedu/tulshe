"""Labelled CPU controls; no native execution or scientific qualification."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import hashlib
import json
import pytest

from . import crypto, model_lab_phase_timing as timing
from .db import digest, now


def settings():
    return {'schema_version': timing.PROFILE_SCHEMA, 'scope': {'workspace_id':'synthetic-workspace',
        'operator_id':'synthetic-operator', 'campaign_id':'synthetic-campaign', 'head_epoch':1,
        'config_sha256':'a'*64, 'experiment_id':'synthetic-experiment', 'pair_digest':'b'*64},
        'source_sha256':timing.source_digest(), 'expires_at':(now()+timedelta(hours=1)).isoformat(),
        'max_jobs':11, 'max_quoted_credits':630, 'max_phase_wall_seconds':3600, 'cleanup_wait_seconds':1}


@pytest.mark.parametrize('field,value,code', [('max_jobs',12,'FINITE_BUDGET'),('max_jobs',True,'FINITE_BUDGET'),
    ('max_quoted_credits',631,'FINITE_BUDGET'),('max_phase_wall_seconds',float('nan'),'FINITE_TIME'),
    ('cleanup_wait_seconds',61,'FINITE_TIME'),('source_sha256','f'*64,'SOURCE'),
    ('expires_at','2020-01-01T00:00:00Z','EXPIRY'),('expires_at','2030-01-01','EXPIRY')])
def test_profile_rejects_unbounded_or_unpinned_authority(field,value,code):
    data=settings();data[field]=value
    with pytest.raises(ValueError,match=code):timing.validate_profile(data)


def test_profile_exact_scope_and_positive_finite_limits():
    data=settings();assert timing.validate_profile(data)==data
    data['scope']['second_experiment_id']='unbounded'
    with pytest.raises(ValueError,match='SCOPE'):timing.validate_profile(data)


def test_private_file_pin_duplicate_keys_permissions_and_no_unset_activation(tmp_path,monkeypatch):
    monkeypatch.delenv('TULSHE_MODEL_LAB_PHASE_PROFILE',raising=False)
    monkeypatch.delenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256',raising=False)
    assert timing.profile()is None
    path=tmp_path/'profile.json';raw=json.dumps(settings()).encode();path.write_bytes(raw);path.chmod(0o600)
    monkeypatch.setenv('TULSHE_MODEL_LAB_PHASE_PROFILE',str(path));monkeypatch.setenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256',hashlib.sha256(raw).hexdigest())
    assert timing.profile()[1]['max_jobs']==11
    path.write_bytes(raw+b' ')
    with pytest.raises(ValueError,match='PIN_CHANGED'):timing.profile()
    path.write_bytes(raw);path.chmod(0o644)
    with pytest.raises(ValueError,match='PRIVATE_FILE'):timing.profile()
    path.chmod(0o600);raw=b'{"max_jobs":1,"max_jobs":2}';path.write_bytes(raw)
    monkeypatch.setenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256',hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError,match='DUPLICATE'):timing.profile()


class Result:
    def __init__(self,rows):self.rows=rows
    def fetchone(self):return self.rows[0]if self.rows else None
    def fetchall(self):return self.rows


class LeaseDB:
    def __init__(self):
        self.lease={'id':'synthetic-lease','claim_ordinal':1,'lease_token_sha256':hashlib.sha256(b'token').hexdigest(),
            'clock_anomaly':False,'closed_at':None,'close_reason':None}
        self.outbox={'done':False,'lease_token':'token','lease_until':now()+timedelta(seconds=120)}
        self.extra=[]
    def execute(self,sql,args=()):
        if 'FROM execution_leases'in sql:return Result([self.lease]+self.extra)
        if 'FROM outbox'in sql:return Result([self.outbox])
        if 'AS live'in sql:return Result([{'live':True}])
        pytest.fail('Unexpected CPU query '+sql)


@pytest.mark.parametrize('mutation', ['second_claim','second_lease','wrong_token','clock_anomaly','closed_live','no_token'])
def test_original_worker_lease_no_replacements_or_legacy(mutation):
    conn=LeaseDB();job={'id':'job','_lease_token':'token'}
    if mutation=='second_claim':conn.lease['claim_ordinal']=2
    elif mutation=='second_lease':conn.extra=[deepcopy(conn.lease)]
    elif mutation=='wrong_token':conn.lease['lease_token_sha256']='f'*64
    elif mutation=='clock_anomaly':conn.lease['clock_anomaly']=True
    elif mutation=='closed_live':conn.lease['closed_at']=now()
    else:job.pop('_lease_token')
    with pytest.raises(ValueError,match='PHASE_'):timing._lease(conn,job,completed=False)


def test_terminal_cleared_token_uses_retained_original_lease():
    conn=LeaseDB();conn.lease.update(closed_at=now(),close_reason='completed');conn.outbox.update(done=True,lease_token=None)
    assert timing._lease(conn,{'id':'job','_lease_token':'token'},completed=True)['id']=='synthetic-lease'
    conn.lease['close_reason']='safety_hold'
    with pytest.raises(ValueError,match='NOT_COMPLETED'):timing._lease(conn,{'id':'job','_lease_token':'token'},completed=True)


@pytest.fixture
def encrypted(tmp_path,monkeypatch):
    path=tmp_path/'keyring.json';crypto.create_keyring(path)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(path));monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local')


def test_authenticated_proof_rejects_tamper_and_cross_job_context(encrypted):
    receipt={'status':'completed','pipeline_wall_seconds':12.5}
    sealed,checksum=timing._seal('phase','original',receipt)
    record={'receipt':sealed.obj,'receipt_sha256':checksum}
    assert timing._open(record,'phase','original')==receipt
    with pytest.raises(crypto.EncryptionError):timing._open(record,'phase','replacement')
    bad=deepcopy(record);bad['receipt']['ciphertext']='AAAA'
    with pytest.raises(crypto.EncryptionError):timing._open(bad,'phase','original')
    record['receipt_sha256']='f'*64
    with pytest.raises(ValueError,match='DIGEST_CHANGED'):timing._open(record,'phase','original')


class ClockDB:
    """Only CPU synthetic parent state; canonical job proof is separately tested."""
    def __init__(self,ticket):
        self.row={'id':ticket.id,'intent':ticket.intent,'intent_sha256':digest(ticket.intent),'status':'started','phase':'agent'}
        self.updates=[]
    def execute(self,sql,args=()):
        if sql.startswith('SELECT * FROM model_lab_phase_intents'):return Result([self.row])
        if sql.startswith('SELECT * FROM jobs'):return Result([{'id':'synthetic-job','state':'completed'}])
        if sql.startswith('UPDATE model_lab_phase_intents'):
            self.updates.append(args);return Result([])
        pytest.fail('Unexpected clock query '+sql)


def clock_case(monkeypatch,encrypted):
    data=settings();intent={'profile_sha256':'a'*64,'scope':data['scope'],'process':timing.process_identity(),
        'source_sha256':timing.source_digest(),'start_ns':1_000_000_000,'phase':'agent',
        'parent_lease_sha256':digest('synthetic-parent-lease'),'parent_worker_id':'synthetic-parent-worker'}
    ticket=timing.Ticket('synthetic-intent',intent,intent['start_ns'],data,{'lease_token':'synthetic-parent-lease','worker_id':'synthetic-parent-worker'})
    conn=ClockDB(ticket)
    @contextmanager
    def transaction():yield conn
    monkeypatch.setattr(timing,'transaction',transaction);monkeypatch.setattr(timing,'_authority',lambda *_:None)
    monkeypatch.setattr(timing,'profile',lambda:('a'*64,data));monkeypatch.setattr(timing,'_completed_unit',lambda *_:{'cpu_fixture':True})
    monkeypatch.setattr(timing.time,'monotonic_ns',lambda:3_000_000_000)
    return ticket,conn


def test_full_parent_clock_includes_two_seconds_without_gpu_or_quality_claim(monkeypatch,encrypted):
    ticket,conn=clock_case(monkeypatch,encrypted)
    result=timing.finish(ticket,'synthetic-job',lambda:None)
    assert result['pipeline_wall_seconds']==2 and result['end_ns']==3_000_000_000
    assert result['gpu_seconds']is None and result['operating_cost_usd']is None
    assert result['quality_qualified']is False and result['includes_queue_cpu_idle']is True
    assert len(conn.updates)==1


@pytest.mark.parametrize('mutation', ['backwards','over_cap','process','source','profile','closed_intent','guard_lost','purge_pending'])
def test_unknown_clock_context_or_cleanup_never_gets_measured_wall(monkeypatch,encrypted,mutation):
    ticket,conn=clock_case(monkeypatch,encrypted)
    if mutation=='backwards':monkeypatch.setattr(timing.time,'monotonic_ns',lambda:0)
    elif mutation=='over_cap':ticket.profile['max_phase_wall_seconds']=1
    elif mutation=='process':ticket.intent['process']={'pid':-1}
    elif mutation=='source':ticket.intent['source_sha256']='f'*64
    elif mutation=='profile':monkeypatch.setattr(timing,'profile',lambda:None)
    elif mutation=='closed_intent':conn.row['status']='completed'
    elif mutation=='purge_pending':
        monkeypatch.setattr(timing,'_completed_unit',lambda *_:None);ticket.profile['cleanup_wait_seconds']=0
    guard=(lambda:(_ for _ in()).throw(ValueError('lost')))if mutation=='guard_lost'else(lambda:None)
    assert timing.finish(ticket,'synthetic-job',guard)is None
    args=conn.updates[-1];proof=crypto.open_json(args[0].obj,context='model-lab-phase:phase:'+ticket.id)
    assert proof['status']=='incomplete'and proof['pipeline_wall_seconds']is None


def test_worker_return_with_lost_lease_cannot_publish_completed_cleanup(monkeypatch,encrypted):
    writes=[]
    class Conn:
        def execute(self,sql,args=()):writes.append(args);return Result([])
    @contextmanager
    def tx():yield Conn()
    monkeypatch.setattr(timing,'transaction',tx)
    job={'id':'job'};intent={'source_sha256':timing.source_digest(),'start_ns':0,'process':timing.process_identity()}
    timing.worker_finish(job,intent,lost=True,heartbeat_alive=False,failed=False)
    assert writes[-1][0]=='incomplete'
    proof=crypto.open_json(writes[-1][1].obj,context='model-lab-phase:worker:job')
    assert proof['worker_wall_seconds']is None and 'INTERRUPTED'in proof['reason']


def test_missing_cleanup_does_not_admit_next_variant(monkeypatch):
    ticket=SimpleNamespace(intent={'expected':{'variant':'baseline'}})
    monkeypatch.setattr(timing,'finish',lambda *_:None)
    with pytest.raises(ValueError,match='CLEANUP_NOT_ACKNOWLEDGED'):
        timing.finish_media({'baseline':ticket},{'jobs':{'baseline':{'id':'original','state':'completed'}}},lambda:None)


@pytest.mark.parametrize('operation,damage',[('production_evaluation','expired'),('production_evaluation','source'),
    ('train_evaluate','expired')])
def test_actual_agent_wrapper_collector_failure_cannot_abort_original_call(tmp_path,monkeypatch,operation,damage):
    from services.model_lab.agent_jobs import Client
    data=settings()
    if damage=='expired':data['expires_at']='2020-01-01T00:00:00Z'
    else:data['source_sha256']='f'*64
    path=tmp_path/'unrelated-profile.json';raw=json.dumps(data).encode();path.write_bytes(raw);path.chmod(0o600)
    monkeypatch.setenv('TULSHE_MODEL_LAB_PHASE_PROFILE',str(path));monkeypatch.setenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256',hashlib.sha256(raw).hexdigest())
    row={'id':'other-original-experiment','operation':operation,'workspace_id':'workspace','operator_id':'operator',
        'config_sha256':'c'*64,'config':{'production':{'campaign_id':'campaign','head_epoch':1,'pair_digest':'d'*64}}}
    client=Client(row,lambda:None);calls=[]
    monkeypatch.setattr(client,'_body',lambda *_:{'synthetic':True})
    monkeypatch.setattr(client,'_call',lambda *_:calls.append('original')or{'evidence':{'canonical_job_id':'original-job'}})
    monkeypatch.setattr(timing,'transaction',lambda:pytest.fail('Invalid/unrelated collector must not mutate DB'))
    result=client.call('master','original-slot',0,{})
    assert result['evidence']['canonical_job_id']=='original-job'and calls==['original']


def test_actual_worker_hook_preserves_lost_event_even_when_body_returns(monkeypatch):
    from . import worker
    from observability import telemetry
    captured=[]
    monkeypatch.setattr(timing,'worker_begin',lambda _: {'synthetic':True})
    monkeypatch.setattr(timing,'worker_finish',lambda *a,**kw:captured.append(kw))
    monkeypatch.setattr(telemetry,'job_started',lambda _:None)
    monkeypatch.setattr(worker,'_execute',lambda job,lost:lost.set())
    monkeypatch.setattr(worker,'transaction',lambda:(_ for _ in()).throw(ValueError('no live DB')))
    worker.execute({'id':'synthetic','workspace_id':'workspace','payload':{}})
    assert captured==[{'lost':True,'heartbeat_alive':False,'failed':False}]


@pytest.mark.parametrize('changed',['profile','source','process','parent_authority','canonical'])
def test_post_artifact_io_rechecks_authority_source_and_canonical_state(monkeypatch,encrypted,changed):
    ticket,conn=clock_case(monkeypatch,encrypted)
    def io(*_):
        if changed=='profile':monkeypatch.setattr(timing,'profile',lambda:None)
        elif changed=='source':monkeypatch.setattr(timing,'source_digest',lambda:'f'*64)
        elif changed=='process':monkeypatch.setattr(timing,'process_identity',lambda:{'pid':-1})
        elif changed=='parent_authority':monkeypatch.setattr(timing,'_authority',lambda *_:(_ for _ in()).throw(ValueError('PHASE_TEST_PARENT_EXPIRED')))
        else:monkeypatch.setattr(timing,'_completed_unit',lambda *_:{'changed':True})
    monkeypatch.setattr(timing,'_verify_retained_output',io)
    assert timing.finish(ticket,'synthetic-job',lambda:None)is None
    proof=crypto.open_json(conn.updates[-1][0].obj,context='model-lab-phase:phase:'+ticket.id)
    assert proof['pipeline_wall_seconds']is None


def test_scoped_safety_parent_is_unsupported_and_never_creates_collection(monkeypatch):
    monkeypatch.setattr(timing,'profile',lambda:pytest.fail('Unsupported safety scope must not load/activate profile'))
    assert timing.begin_agent({'operation':'production_evaluation','config':{'campaign_safety':{'case':'synthetic'}}},'slot','master',0,'a'*64)is None


def test_worker_cleanup_ack_is_last_after_existing_observability_postlude(monkeypatch):
    from . import worker
    from observability import telemetry
    order=[]
    monkeypatch.setattr(timing,'worker_begin',lambda _: {'synthetic':True})
    monkeypatch.setattr(timing,'worker_finish',lambda *a,**kw:order.append('cleanup-ack'))
    monkeypatch.setattr(telemetry,'job_started',lambda _:order.append('begin'))
    monkeypatch.setattr(telemetry,'job_finished',lambda *a,**kw:order.append('observability-finally'))
    monkeypatch.setattr(worker,'_execute',lambda *_:order.append('work'))
    class Conn:
        def execute(self,*_):return Result([{'state':'completed','charged_credits':20,'result':{}}])
    @contextmanager
    def tx():yield Conn()
    monkeypatch.setattr(worker,'transaction',tx)
    worker.execute({'id':'synthetic','workspace_id':'workspace','payload':{}})
    assert order==['begin','work','observability-finally','cleanup-ack']


def summary_case(monkeypatch,encrypted):
    from .model_lab_budget_schedule import PHASE_METHODS
    profile=settings();scope=profile['scope'];pin='a'*64
    intent={'scope':scope,'phase':'agent','expected':{'role':'master'},'owner_key':'experiment:'+scope['experiment_id'],
        'profile_content_sha256':digest(profile),'source_sha256':profile['source_sha256'],
        'process':timing.process_identity(),'start_ns':1_000_000_000,'max_phase_wall_seconds':3600}
    receipt={'status':'completed','intent_sha256':digest(intent),'profile_sha256':pin,
        'source_sha256':profile['source_sha256'],'scope':scope,'job_id':'job','phase':'agent',
        'method_id':PHASE_METHODS['agent'][0],'unit_scope':PHASE_METHODS['agent'][1],
        'pipeline_wall_seconds':2.,'start_ns':1_000_000_000,'end_ns':3_000_000_000,
        'process':intent['process'],'evidence':{'worker':{'cpu_fixture':True}}}
    sealed,sha=timing._seal('phase','phase',receipt)
    record={'id':'phase','phase':'agent','intent':intent,'intent_sha256':digest(intent),'status':'completed',
        'profile_sha256':pin,'owner_key':intent['owner_key'],'job_id':'job','receipt':sealed.obj,'receipt_sha256':sha}
    collection={'profile':profile,'attestation':crypto.seal_json({'profile_sha256':pin,'profile':profile},context='model-lab-phase-profile:'+pin)}
    row={'id':scope['experiment_id'],'workspace_id':scope['workspace_id'],'operator_id':scope['operator_id'],
        'config_sha256':scope['config_sha256'],'config':{'production':{k:scope[k]for k in ['campaign_id','head_epoch','pair_digest']}},'status':'running'}
    class SummaryDB:
        def __init__(self):self.records=[record];self.job={'id':'job','state':'completed','created_at':now(),'payload':{'retention_days':1}}
        def execute(self,sql,args=()):
            assert 'FOR UPDATE'not in sql
            if 'FROM model_lab_phase_intents'in sql:return Result(self.records)
            if 'FROM model_lab_phase_collections'in sql:return Result([collection])
            if 'FROM jobs'in sql:return Result([self.job])
            pytest.fail('Unexpected public projection query '+sql)
    conn=SummaryDB()
    monkeypatch.setattr(timing,'_worker_proof',lambda *_:{'cpu_fixture':True})
    monkeypatch.setattr(timing,'_verify_retained_output',lambda *_:pytest.fail('Public GET must not read artifact bytes'))
    return conn,row,record


def test_public_summary_is_authenticated_bounded_and_has_no_private_execution_metadata(monkeypatch,encrypted):
    conn,row,_=summary_case(monkeypatch,encrypted)
    value=timing.public_summary(conn,row)
    item=value['records'][0];assert item['status']=='measured'and item['wall_seconds']==2.
    assert item['role']=='master'and item['variant']is None and not item['budget_qualified']
    assert value['quality_qualified']is False and value['gpu_busy_measured']is False
    text=json.dumps(value)
    assert all(word not in text for word in ['boot_sha256','start_ns','end_ns','start_ticks','profile_sha256','intent_sha256','pid','lease','/raid/'])
    conn.records*=20;assert len(timing.public_summary(conn,row)['records'])==11


@pytest.mark.parametrize('mutation',['expired','redacted','failed','ciphertext','receipt_digest','worker'])
def test_public_damaged_or_expired_evidence_is_unavailable_never_zero(monkeypatch,encrypted,mutation):
    conn,row,record=summary_case(monkeypatch,encrypted)
    if mutation=='expired':conn.job['created_at']=now()-timedelta(days=3)
    elif mutation=='redacted':conn.job['payload']['content_removed']=True
    elif mutation=='failed':conn.job['state']='failed'
    elif mutation=='ciphertext':record['receipt']['ciphertext']='AAAA'
    elif mutation=='receipt_digest':record['receipt_sha256']='f'*64
    else:monkeypatch.setattr(timing,'_worker_proof',lambda *_:None)
    item=timing.public_summary(conn,row)['records'][0]
    assert item['status']=='unavailable'and item['wall_seconds']is None


def test_public_legacy_and_pending_are_explicit_without_imputed_duration(monkeypatch,encrypted):
    conn,row,record=summary_case(monkeypatch,encrypted)
    record['status']='started';conn.job['state']='processing'
    item=timing.public_summary(conn,row)['records'][0]
    assert item['status']=='pending'and item['wall_seconds']is None
    conn.records=[];value=timing.public_summary(conn,row)
    assert value['status']=='unrecorded'and value['records']==[]


def test_historical_completed_clock_survives_new_source_without_promoting_unknown(monkeypatch,encrypted):
    conn,row,record=summary_case(monkeypatch,encrypted)
    old_source=record['intent']['source_sha256']
    monkeypatch.setattr(timing,'source_digest',lambda:'f'*64 if old_source!='f'*64 else'e'*64)
    row['status']='failed'
    item=timing.public_summary(conn,row)['records'][0]
    assert item['status']=='measured'and item['wall_seconds']==2. and item['budget_qualified']is False
    record['status']='incomplete'
    item=timing.public_summary(conn,row)['records'][0]
    assert item['status']=='unavailable'and item['wall_seconds']is None
