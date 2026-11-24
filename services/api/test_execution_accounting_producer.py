"""Actual isolated PostgreSQL lease receipts; no inference or GPU operations."""
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from . import billing,capacity,config,crypto,db,execution_accounting as accounting,jobs,provider_bridge,safety,worker


@pytest.fixture
def lease_actor(tmp_path,monkeypatch,request):
    base=os.getenv('TULSHE_VERIFY_DATABASE_URL')
    if not base:pytest.skip('An explicit disposable PostgreSQL verification DSN is required')
    assert config.ROOT==Path(__file__).resolve().parents[2]
    schema='qa_lease_producer_'+uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    def cleanup():
        with psycopg.connect(base,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
    request.addfinalizer(cleanup)
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data')
    monkeypatch.setattr(config,'PROFILE','cpu-dev')
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED','0')
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.delenv('TULSHE_ALLOCATION_RATES_FILE',raising=False)
    key=tmp_path/'keyring.json';crypto.create_keyring(key)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(key))
    db.migrate()
    with db.transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name) VALUES('lease_user','lease@example.test','Lease fixture')")
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('lease_workspace','Lease fixture','team')")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('lease_project','lease_workspace','Lease fixture')")
        billing.grant(conn,'lease_workspace','allowance',1000,'lease-fixture',db.now()+timedelta(days=1))
    return tmp_path


def queued(route='fixture-vllm'):
    ident=db.uid('lease_job');quote=db.uid('lease_quote')
    q={'id':quote,'workspace_id':'lease_workspace','project_id':'lease_project',
       'capability_id':'synthetic-lease','model_id':'synthetic-model','release_id':'synthetic-release',
       'mode':'text','route':route,'environment_profile':'cpu-dev','price_version':config.PRICE_VERSION,
       'input':{'prompt':'A public synthetic fixture.'},'input_digest':'f'*64,
       'parameters':{'max_output_tokens':32},'limits':{'max_input_tokens':8000,'max_output_tokens':2000},
       'retention_days':7,'max_credits':20}
    if route=='native-vllm-text':q['environment_profile']='gpu-staging'
    if route.startswith('fixture-provider'):
        q.update(mode='video',limits={'duration_seconds':5},parameters={'duration_seconds':5})
    with db.transaction() as conn:
        resource,policy=capacity.check(conn,q)
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,'lease_workspace','lease_user','lease_project',%s,%s)",(quote,db.jsonb(q),db.now()+timedelta(minutes=5)))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES(%s,'lease_workspace','lease_user','lease_project',%s,%s,'synthetic',%s,'queued','reserved',20)",(ident,quote,ident,db.jsonb(q)))
        billing.reserve(conn,'lease_workspace',ident,20)
        conn.execute('INSERT INTO outbox(job_id,task_queue) VALUES(%s,%s)',(ident,resource['task_queue']))
        capacity.reserve(conn,ident,{'id':'lease_workspace','plan':'team'},resource,policy)
    return ident


def rows(ident):
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal',(ident,)).fetchall()


def terminal(ident,state='cancelled'):
    with db.transaction() as conn:return jobs.terminal(conn,'lease_workspace',ident,state,20 if state=='completed' else 0)


def test_claim_renew_and_terminal_preserve_one_immutable_identity(lease_actor):
    ident=queued();job=worker.claim(job_id=ident);first=rows(ident)[0]
    assert first['claim_ordinal']==1 and first['lease_token_sha256']==hashlib.sha256(job['_lease_token'].encode()).hexdigest()
    assert first['placement_status']=='cpu' and first['physical_device'] is None
    assert first['rate_status']=='not_applicable' and first['hourly_usd'] is None
    assert first['last_expires_at']-first['claimed_at']==timedelta(seconds=120)
    with db.transaction() as conn:assert accounting.renew(conn,ident,job['_lease_token'])
    renewed=rows(ident)[0]
    assert renewed['id']==first['id'] and renewed['last_confirmed_at']>=first['last_confirmed_at']
    assert renewed['last_expires_at']>=first['last_expires_at']
    terminal(ident,'completed');closed=rows(ident)[0]
    assert closed['close_reason']=='completed'
    assert first['claimed_at']<=closed['effective_end_at']<=closed['last_expires_at']
    with db.transaction() as conn:
        assert not accounting.renew(conn,ident,job['_lease_token'])
        assert not accounting.close(conn,ident,'failed',expected_token=job['_lease_token'])
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
        assert conn.execute("SELECT sum(held) n FROM credit_lots").fetchone()['n']==0
    terminal(ident)
    assert rows(ident)==[closed]


@pytest.mark.parametrize('state',['completed','partial','failed','cancelled'])
def test_each_terminal_outcome_closes_lease_once(lease_actor,state):
    ident=queued();worker.claim(job_id=ident);terminal(ident,state)
    assert rows(ident)[0]['close_reason']==state


def test_reclaim_clamps_old_deadline_and_fences_stale_renew_or_close(lease_actor):
    ident=queued();old=worker.claim(job_id=ident)
    with db.transaction() as conn:
        expiry=conn.execute('UPDATE outbox SET lease_until=clock_timestamp() WHERE job_id=%s RETURNING lease_until',(ident,)).fetchone()['lease_until']
    current=worker.claim(job_id=ident);old_row,new_row=rows(ident)
    assert old_row['close_reason']=='expired' and old_row['effective_end_at']==expiry
    assert old_row['effective_end_at']<old_row['last_expires_at']
    assert new_row['claim_ordinal']==2 and current['_lease_token']!=old['_lease_token']
    with db.transaction() as conn:
        assert not accounting.renew(conn,ident,old['_lease_token'])
        assert not accounting.close(conn,ident,'failed',expected_token=old['_lease_token'])
        assert accounting.renew(conn,ident,current['_lease_token'])
        assert not worker._owns(conn,old) and worker._owns(conn,current)
    assert rows(ident)[0]==old_row and rows(ident)[1]['closed_at'] is None


def test_claim_clock_is_after_capacity_wait_not_transaction_start(lease_actor,monkeypatch):
    ident=queued();original=capacity.claimable
    def delayed(conn,job,outbox):
        value=original(conn,job,outbox)
        conn.execute('SELECT pg_sleep(0.03)')
        assert accounting.db_clock(conn)>conn.execute('SELECT transaction_timestamp() at').fetchone()['at']+timedelta(milliseconds=20)
        return value
    monkeypatch.setattr(capacity,'claimable',delayed)
    worker.claim(job_id=ident);row=rows(ident)[0]
    assert row['last_expires_at']-row['claimed_at']==timedelta(seconds=120)


def test_safety_hold_closes_without_counting_wait_for_review(lease_actor):
    ident=queued();job=worker.claim(job_id=ident)
    decision=safety.Decision('review','manual_review','synthetic-policy','synthetic-scanner',True)
    with db.transaction() as conn:
        conn.execute("SELECT id FROM workspaces WHERE id='lease_workspace' FOR UPDATE")
        jobs.internal_job(conn,'lease_workspace',ident,True)
        worker._hold_result(conn,job,{'text':'Synthetic held text'},decision)
    closed=rows(ident)[0];assert closed['close_reason']=='safety_hold'
    terminal(ident,'failed')
    assert rows(ident)==[closed]


def test_provider_deferral_closes_before_retry_backoff(lease_actor):
    ident=queued('fixture-provider-test');job=worker.claim(job_id=ident)
    provider_bridge.defer(job)
    closed=rows(ident)[0];assert closed['close_reason']=='provider_deferred'
    with db.transaction() as conn:
        outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(ident,)).fetchone()
        assert outbox['lease_token'] is None and outbox['lease_until']>closed['closed_at']
    assert not worker.claim(job_id=ident)


def test_legacy_missing_history_is_not_backfilled_by_renew_or_terminal(lease_actor):
    ident=queued()
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET attempts=3,lease_token='legacy-private-token',lease_until=clock_timestamp()+interval '120 seconds' WHERE job_id=%s",(ident,))
        assert accounting.renew(conn,ident,'legacy-private-token')
    assert rows(ident)==[]
    terminal(ident)
    assert rows(ident)==[]


def test_receipt_uses_actual_persisted_pool_after_policy_change(lease_actor):
    ident=queued()
    with db.transaction() as conn:
        conn.execute("UPDATE job_capacity SET pool_id='cpu-research' WHERE job_id=%s",(ident,))
    worker.claim(job_id=ident)
    assert rows(ident)[0]['pool_id']=='cpu-research'
    assert capacity.requirements({'route':'fixture-vllm','mode':'text','capability_id':'synthetic-lease',
                                  'limits':{'max_input_tokens':8000},'parameters':{}})['pool_id']=='cpu-interactive'


@pytest.mark.parametrize('closed',[False,True])
def test_live_and_closed_receipts_cannot_be_deleted(lease_actor,closed):
    ident=queued();worker.claim(job_id=ident)
    if closed:terminal(ident)
    original=rows(ident)
    with db.transaction() as conn:
        with pytest.raises(psycopg.Error):
            with conn.transaction():conn.execute('DELETE FROM execution_leases WHERE job_id=%s',(ident,))
    assert rows(ident)==original


@pytest.mark.parametrize('field,value',[
    ('model_id','changed'),('claimed_at','2000-01-01T00:00:00Z'),
    ('hourly_usd','9.0'),('claim_ordinal',9),('pins_sha256','0'*64),
])
def test_identity_and_rate_headers_are_database_immutable(lease_actor,field,value):
    ident=queued();worker.claim(job_id=ident)
    with db.transaction() as conn:
        with pytest.raises(psycopg.Error):
            with conn.transaction():
                conn.execute(sql.SQL('UPDATE execution_leases SET {}=%s WHERE job_id=%s').format(sql.Identifier(field)),(value,ident))
    terminal(ident)
    with db.transaction() as conn:
        with pytest.raises(psycopg.Error):
            with conn.transaction():conn.execute("UPDATE execution_leases SET close_reason='failed' WHERE job_id=%s",(ident,))


def rate_file(path,value):
    path.write_text(json.dumps(value));path.chmod(0o600);return path


def rate_profile():
    return {'version':1,'profile_id':'synthetic-allocation','profile_version':'v1','currency':'USD',
            'hourly_usd_by_device':{'0':'3.60000000','4':'4.20'}}


def test_server_rate_snapshot_is_exact_immutable_and_separate_from_wallet(lease_actor,monkeypatch):
    file=rate_file(lease_actor/'rates.json',rate_profile())
    monkeypatch.setenv('TULSHE_ALLOCATION_RATES_FILE',str(file))
    ident=queued('native-vllm-text');worker.claim(job_id=ident);row=rows(ident)[0]
    assert row['physical_device']==0 and row['placement_status']=='known'
    assert row['rate_status']=='configured' and row['hourly_usd']=='3.60000000' and row['rate_currency']=='USD'
    changed=rate_profile();changed['hourly_usd_by_device']['0']='99';rate_file(file,changed)
    terminal(ident)
    assert rows(ident)[0]['hourly_usd']=='3.60000000'
    with db.transaction() as conn:
        assert conn.execute('SELECT sum(available) available,sum(held) held FROM credit_lots').fetchone()=={'available':1000,'held':0}


@pytest.mark.parametrize('kind',['missing','malformed','version_bool','number','nan','unknown_device','symlink','oversized','writable'])
def test_optional_bad_rate_never_blocks_claim_or_execution_settlement(lease_actor,monkeypatch,kind):
    path=lease_actor/'rates.json';value=rate_profile()
    if kind=='version_bool':value['version']=True
    if kind=='number':value['hourly_usd_by_device']['0']=3.6
    if kind=='nan':value['hourly_usd_by_device']['0']='NaN'
    if kind=='unknown_device':value['hourly_usd_by_device']['1']='1'
    if kind!='missing':rate_file(path,value)
    if kind=='malformed':path.write_text('{')
    if kind=='oversized':path.write_bytes(b'x'*65537)
    if kind=='writable':path.chmod(0o666)
    if kind=='symlink':
        target=lease_actor/'real-rate.json';path.rename(target);path.symlink_to(target)
    monkeypatch.setenv('TULSHE_ALLOCATION_RATES_FILE',str(path))
    ident=queued('native-vllm-text');assert worker.claim(job_id=ident)
    row=rows(ident)[0]
    assert row['rate_status']==('missing' if kind=='missing' else 'invalid') and row['hourly_usd'] is None
    terminal(ident,'completed')
    assert rows(ident)[0]['close_reason']=='completed'


def test_legacy_physical_placement_is_explicitly_unknown_not_cpu(lease_actor,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','legacy-four-a100')
    ident=queued('native-vllm-text');worker.claim(job_id=ident)
    row=rows(ident)[0]
    assert row['gpu_policy_profile']=='legacy-four-a100'
    assert row['placement_status']=='unknown' and row['physical_device'] is None
    assert row['rate_status']=='unknown_placement'
