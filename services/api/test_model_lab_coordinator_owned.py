"""Actual062 SQL/crypto in nonce-owned PG, with synthetic authority seams.

These tests never produce real worker, model, native, science or budget
qualification. The scope/proof snapshots are explicitly synthetic; commit
visibility, uniqueness, encrypted authentication and one-way SQL guards are real.
Root executes through tests.verification.owned_postgres, never the app DB.
"""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest
import psycopg

from . import crypto, db, model_lab_coordinator_timing as clock
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned_boundary


@pytest.fixture
def world(environment, monkeypatch):
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local')
    scope={'kind':'private_case','workspace_id':'workspaceA','operator_id':'operator',
        'campaign_id':'synthetic-campaign','head_epoch':1,'budget_scope_digest':'c'*64,
        'experiment_id':'synthetic-parent','config_sha256':'a'*64,'pair_digest':'b'*64}
    profile={'schema_version':clock.SCHEMA+'-profile','scope':scope,'source_sha256':clock.source_digest(),
        'expires_at':(db.now()+timedelta(hours=1)).isoformat(),'max_wall_seconds':3600,
        'cleanup_wait_seconds':0,'max_jobs':11,'max_quoted_credits':630}
    subject={'id':'synthetic-parent','workspace_id':'workspaceA','operator_id':'operator',
        'config_sha256':'a'*64,'lease_token':'synthetic-original-token','worker_id':'synthetic-worker','attempt':1}
    work={'case_kind':'paired','max_jobs':11,'max_quoted_credits':630,'max_wall_seconds':7200,
        'accepted_credit_ceiling':630,'parent_units':1,'training_actions':0}
    state={'scope':scope,'work':work,'fingerprint':'e'*64,'proof_calls':0}
    monkeypatch.setattr(clock,'_profile_document',lambda:('d'*64,deepcopy(profile)))
    monkeypatch.setattr(clock,'_snapshot',lambda *a,**k:(deepcopy(state['scope']),deepcopy(state['work'])))
    monkeypatch.setattr(clock,'_jobs',lambda *a:[])
    monkeypatch.setattr(clock,'_prior_work',lambda *a:False)
    monkeypatch.setattr(clock,'_subject',lambda *a,**k:(deepcopy(subject),None))
    monkeypatch.setattr(clock,'_fingerprint',lambda *a:state['fingerprint'])
    def canonical(conn, record):
        # Independent connection proves that the real intent transaction ended
        # before any proof work; expensive proof I/O owns no workspace lock.
        with db.transaction()as observer:
            actual=observer.execute('SELECT * FROM model_lab_coordinator_intents WHERE id=%s',(record['id'],)).fetchone()
            assert actual and actual['intent_sha256']==record['intent_sha256']
            observer.execute("SELECT id FROM workspaces WHERE id='workspaceA' FOR UPDATE NOWAIT")
        state['proof_calls']+=1
        return {'canonical_fingerprint':state['fingerprint'],'coverage':{'case_kind':'paired',
            'covered_parent_units':1,'covered_outer_agent_calls':0,'covered_inner_agent_calls':9,
            'covered_video_requests':2,'covered_training_actions':0,'covered_critical_scanner_calls':0},
            'quality_evaluation_bundle_included':False,'human_review_wait_included':False}
    monkeypatch.setattr(clock,'_canonical',canonical)
    return SimpleNamespace(profile=profile,subject=subject,state=state,env=environment,
        row={'id':'synthetic-campaign','workspace_id':'workspaceA','head_epoch':1})


def read(ticket):
    with db.transaction()as conn:
        return conn.execute('SELECT * FROM model_lab_coordinator_intents WHERE id=%s',(ticket.id,)).fetchone()


def test_intent_and_authenticated_profile_are_committed_before_work(world):
    ticket=clock.begin_private_case(world.subject);assert ticket
    # Fresh transaction, with no job/provider/model body ever invoked.
    with db.transaction()as observer:
        row=observer.execute('SELECT * FROM model_lab_coordinator_intents WHERE id=%s',(ticket.id,)).fetchone()
        assert row['status']=='started'and row['receipt']is None
        collection=clock._collection(observer,row)
        assert collection['profile']==world.profile and row['intent_sha256']==db.digest(ticket.intent)
        assert observer.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
        assert observer.execute('SELECT count(*)n FROM model_lab_campaign_runs').fetchone()['n']==0


def test_unique_owner_and_profile_cannot_restart_with_current_profile_unset(world,monkeypatch):
    ticket=clock.begin_private_case(world.subject);assert ticket
    monkeypatch.setattr(clock,'_profile_document',lambda:pytest.fail('Existing owner must be checked first'))
    with pytest.raises(clock.StatusOnly):clock.begin_private_case(world.subject)
    with pytest.raises(psycopg.errors.UniqueViolation),db.transaction()as conn:
        conn.execute('INSERT INTO model_lab_coordinator_collections(profile_sha256,owner_key,workspace_id,profile,attestation)SELECT %s,owner_key,workspace_id,profile,attestation FROM model_lab_coordinator_collections',('f'*64,))
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM model_lab_coordinator_intents').fetchone()['n']==1
        assert conn.execute('SELECT count(*)n FROM model_lab_coordinator_collections').fetchone()['n']==1


@pytest.mark.parametrize('mutation',[
    "UPDATE model_lab_coordinator_collections SET profile='{}'::jsonb",
    "DELETE FROM model_lab_coordinator_collections",
    "UPDATE model_lab_coordinator_intents SET intent='{}'::jsonb",
])
def test_original_collection_and_intent_cannot_be_rewritten(world,mutation):
    ticket=clock.begin_private_case(world.subject)
    with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(mutation)
    assert read(ticket)['intent']==ticket.intent


def test_completed_receipt_authenticates_original_scope_and_is_readonly_resolvable(world):
    ticket=clock.begin_private_case(world.subject);receipt=clock.finish(ticket)
    assert receipt and receipt['status']=='completed'and world.state['proof_calls']==1
    stored=read(ticket);assert clock._open(stored,'interval',ticket.id)==receipt
    with pytest.raises(crypto.EncryptionError):clock._open(stored,'interval','another-original')
    reference={'receipt_id':ticket.id,'receipt_sha256':stored['receipt_sha256']}
    with db.transaction()as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        actual=clock.resolve(conn,reference,row=world.row,scope_digest='c'*64)
        assert actual['value']>0 and actual['phase']=='case_coordinator'
        assert actual['quality_qualified']is actual['release_qualified']is False
    before=stored['receipt_sha256'];assert clock.finish(ticket)is None
    assert read(ticket)['receipt_sha256']==before
    with pytest.raises(ValueError,match='BUDGET_SCOPE_CHANGED'),db.transaction()as conn:
        clock.resolve(conn,reference,row=world.row,scope_digest='0'*64)


def test_terminal_uncertainty_is_immutable_and_never_backfilled(world):
    ticket=clock.begin_private_case(world.subject)
    assert clock.finish(ticket,lost=True)is None
    stored=read(ticket);assert stored['status']=='incomplete'
    receipt=clock._open(stored,'interval',ticket.id);assert receipt['wall_seconds']is None
    assert clock.finish(ticket)is None and read(ticket)['receipt_sha256']==stored['receipt_sha256']
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute("UPDATE model_lab_coordinator_intents SET status='completed'WHERE id=%s",(ticket.id,))
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute('DELETE FROM model_lab_coordinator_intents WHERE id=%s',(ticket.id,))


def test_incomplete_winning_during_unlocked_proof_io_prevents_completed_return(world,monkeypatch):
    ticket=clock.begin_private_case(world.subject)
    def raced(conn,record):
        clock.incomplete(ticket,'COORDINATOR_SYNTHETIC_CONCURRENT_INTERRUPTION')
        return {'canonical_fingerprint':world.state['fingerprint']}
    monkeypatch.setattr(clock,'_canonical',raced)
    assert clock.finish(ticket)is None
    stored=read(ticket);assert stored['status']=='incomplete'
    assert clock._open(stored,'interval',ticket.id)['reason']=='COORDINATOR_SYNTHETIC_CONCURRENT_INTERRUPTION'


def test_worker_ack_sql_allows_one_terminal_encrypted_record_only(world):
    """Only SQL ACK custody; this DTO cannot pass real canonical worker checks."""
    with db.transaction()as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('ack-project','workspaceA','Synthetic ACK custody')")
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)VALUES('ack-quote','workspaceA','operator','ack-project','{}',now()+interval '1 hour')")
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits)VALUES('ack-job','workspaceA','operator','ack-project','ack-quote','ack-key','synthetic','{}','queued','reserved',0)")
        intent={'schema_version':'synthetic-sql-ack-only','job_id':'ack-job'}
        conn.execute('INSERT INTO model_lab_coordinator_worker_receipts(job_id,workspace_id,intent,intent_sha256)VALUES(%s,%s,%s,%s)',
            ('ack-job','workspaceA',db.jsonb(intent),db.digest(intent)))
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute("UPDATE model_lab_coordinator_worker_receipts SET intent='{}'WHERE job_id='ack-job'")
    proof={'schema_version':'synthetic-sql-ack-only','quality_qualified':False,'release_qualified':False}
    sealed,checksum=clock._seal('worker','ack-job',proof)
    with db.transaction()as conn:
        conn.execute("UPDATE model_lab_coordinator_worker_receipts SET status='completed',receipt=%s,receipt_sha256=%s WHERE job_id='ack-job'",(sealed,checksum))
    with db.transaction()as conn:
        stored=conn.execute("SELECT * FROM model_lab_coordinator_worker_receipts WHERE job_id='ack-job'").fetchone()
        assert clock._open(stored,'worker','ack-job')==proof
    for query in ["UPDATE model_lab_coordinator_worker_receipts SET status='incomplete'WHERE job_id='ack-job'",
                  "DELETE FROM model_lab_coordinator_worker_receipts WHERE job_id='ack-job'"]:
        with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(query)
