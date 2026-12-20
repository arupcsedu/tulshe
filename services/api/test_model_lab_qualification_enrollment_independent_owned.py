"""PREPARED independent067 SQL custody controls; root alone executes them.

Use a fresh tests.verification.owned_postgres fixture, never the app database.
Synthetic enrollment/issuer metadata is a labelled SQL boundary, not a genuine
qualification or a scientific record. No source bytes, models or GPU are read.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import psycopg
import pytest

from . import crypto,db,model_lab_qualification_enrollment as enroll
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create


@pytest.fixture
def collection(owned):
    env=owned;response=create(env);assert response.status_code==201,response.text
    with db.transaction()as conn:
        campaign=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(response.json()['id'],)).fetchone()
        token=conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
        protocol={'schema_version':'synthetic-independent-SQL-preregistration-boundary','qualification_issued':False}
        conn.execute("INSERT INTO model_lab_metric_preregistrations(id,workspace_id,campaign_id,head_epoch,operator_id,dataset_digest,protocol_sha256,issuer_profile_sha256,content,content_sha256)VALUES('synthetic-qualification-protocol','workspaceA',%s,%s,'operator',%s,%s,%s,%s,%s)",
            (campaign['id'],campaign['head_epoch'],'a'*64,'b'*64,'c'*64,db.jsonb(protocol),db.digest(protocol)))
        cfg={'schema_version':'synthetic-independent-enrollment-boundary','inputs':{'slots':[{'sample_id':'scn09600-cam00','seed':42}]},
            'limits':{'max_storage_bytes':1024**2},'pair_budget':{'max_execution_seconds':300},
            'execution_expires_at':(db.now()+timedelta(hours=1)).isoformat()}
        row=conn.execute("INSERT INTO model_lab_qualification_collections(id,owner_key,workspace_id,campaign_id,operator_id,owner_id,session_hash,head_epoch,preregistration_id,request_id,profile_sha256,profile,attestation,config,config_sha256)VALUES('synthetic-enrollment','synthetic-enrollment-owner','workspaceA',%s,'operator','owner',%s,%s,'synthetic-qualification-protocol','synthetic-original-request',%s,%s,%s,%s,%s)RETURNING *",
            (campaign['id'],token,campaign['head_epoch'],'d'*64,db.jsonb({'synthetic_profile':True}),
                db.jsonb(crypto.seal_json({'synthetic_profile':True},context='qualification-enrollment:synthetic-enrollment')),
                db.jsonb(cfg),db.digest(cfg))).fetchone()
    return env,row


def read(ident):
    with db.transaction()as conn:return conn.execute('SELECT * FROM '+enroll.TABLE+' WHERE id=%s',(ident,)).fetchone()


def test_owned_only_one_original_can_be_claimed_with_no_reassignment(collection,monkeypatch):
    _,row=collection;monkeypatch.setattr(enroll,'current',lambda conn,subject,**k:subject)
    with ThreadPoolExecutor(max_workers=4)as pool:
        rows=list(pool.map(lambda n:enroll.claim('synthetic-worker-'+str(n),row['id']),range(4)))
    originals=[v for v in rows if v is not None]
    assert len(originals)==1 and originals[0]['status']=='running'
    assert enroll.claim('synthetic-replacement-worker',row['id'])is None
    assert read(row['id'])['lease_token']==originals[0]['lease_token']
    for sql in["UPDATE model_lab_qualification_collections SET worker_id='replacement'",
        "UPDATE model_lab_qualification_collections SET lease_token='replacement'",
        "UPDATE model_lab_qualification_collections SET status='queued'"]:
        with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(sql)


def test_owned_expired_unstarted_original_commits_negative_receipt_and_cannot_requeue(collection,monkeypatch):
    _,row=collection;monkeypatch.setattr(enroll,'now',lambda:db.now()+timedelta(hours=2))
    assert enroll.claim('synthetic-worker',row['id'])is None
    actual=read(row['id']);assert actual['status']=='incomplete'
    receipt=crypto.open_json(actual['receipt'],context='qualification-enrollment-result:'+row['id'])
    assert receipt['native_started']is False and receipt['qualified_metric_issued']is False
    assert 'INSUFFICIENT_REMAINING_GRANT'in receipt['reason_code']
    assert db.digest(receipt)==actual['receipt_sha256']
    assert enroll.claim('synthetic-replacement-worker',row['id'])is None
    with pytest.raises(crypto.EncryptionError):crypto.open_json(actual['receipt'],context='qualification-enrollment-result:foreign')


def test_owned_revoked_unstarted_original_is_status_only_and_allows_later_consideration(collection,monkeypatch):
    _,row=collection
    def revoked(*a,**k):raise ValueError('BOOTSTRAP_QUALIFICATION_SYNTHETIC_REVOKED')
    monkeypatch.setattr(enroll,'current',revoked)
    assert enroll.claim('synthetic-worker',row['id'])is None
    actual=read(row['id']);assert actual['status']=='incomplete'
    receipt=crypto.open_json(actual['receipt'],context='qualification-enrollment-result:'+row['id'])
    assert receipt['native_started']is False and receipt['qualified_metric_issued']is False
    assert enroll.claim('synthetic-next-worker',row['id'])is None


@pytest.mark.parametrize('sql',[
    "UPDATE model_lab_qualification_collections SET config='{}'::jsonb",
    "UPDATE model_lab_qualification_collections SET profile='{}'::jsonb",
    "UPDATE model_lab_qualification_collections SET preregistration_id='another-protocol'",
    "DELETE FROM model_lab_qualification_collections"])
def test_owned_original_grant_and_preregistration_identity_cannot_change(collection,sql):
    _,row=collection
    with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(sql)
    assert read(row['id'])==row


def test_owned_same_preregistration_cannot_be_alias_enrolled(collection):
    _,row=collection
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute("INSERT INTO model_lab_qualification_collections(id,owner_key,workspace_id,campaign_id,operator_id,owner_id,session_hash,head_epoch,preregistration_id,request_id,profile_sha256,profile,attestation,config,config_sha256)SELECT 'alias','alias-owner',workspace_id,campaign_id,operator_id,owner_id,session_hash,head_epoch,preregistration_id,'alias-request',profile_sha256,profile,attestation,config,config_sha256 FROM model_lab_qualification_collections WHERE id=%s",(row['id'],))


def test_owned_pair_original_cannot_reset_or_replace_bound_parent(collection):
    _,row=collection
    with db.transaction()as conn:
        cfg={'schema_version':'synthetic-original-parent-boundary','quality_qualified':False}
        conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES('synthetic-bound-parent','workspaceA','owner','operator',%s,'synthetic-bound-parent','synthetic-bound-parent',%s,%s,%s,'production_evaluation')",
            (row['session_hash'],db.digest(cfg),db.jsonb(cfg),db.digest(cfg)))
        intent={'slot':{'sample_id':'scn09600-cam00','seed':42},'synthetic_not_native_evidence':True}
        conn.execute("INSERT INTO model_lab_qualification_pairs(id,collection_id,slot,intent,intent_sha256)VALUES('synthetic-pair',%s,'synthetic-slot',%s,%s)",(row['id'],db.jsonb(intent),db.digest(intent)))
        conn.execute("UPDATE model_lab_qualification_pairs SET status='queued',experiment_id='synthetic-bound-parent',pair_sha256=%s WHERE id='synthetic-pair'",('e'*64,))
    for sql in["UPDATE model_lab_qualification_pairs SET status='started'",
        "UPDATE model_lab_qualification_pairs SET pair_sha256=repeat('0',64)",
        "UPDATE model_lab_qualification_pairs SET experiment_id=NULL",
        "UPDATE model_lab_qualification_pairs SET intent='{}'::jsonb",
        "DELETE FROM model_lab_qualification_pairs"]:
        with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(sql)
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM model_lab_scientific_records').fetchone()['n']==0
