"""Disposable owned PostgreSQL READONLY proofs; all positive gates are synthetic.

Run only through tests.verification.owned_postgres. No real profile, provider,
model, key, media or main database is involved in these fixture contracts.
"""
from starlette.requests import Request
import pytest
import psycopg
from fastapi import HTTPException
from . import db, model_lab_pipeline as pipeline, model_lab_campaigns as flow
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary
from .test_model_lab_campaigns_owned import campaign, ready, body, post


def request(env):
    return Request({'type':'http','method':'GET','headers':[(k.lower().encode(),v.encode())for k,v in env['headers']('operator').items()]})


class SelectOnly:
    def __init__(self, conn):self.conn=conn;self.queries=[]
    def execute(self, query, args=()):
        self.queries.append(query)
        assert query.lstrip().startswith('SELECT'), query
        assert 'FOR UPDATE'not in query and 'FOR SHARE'not in query and 'pg_advisory'not in query, query
        return self.conn.execute(query,args)


def readonly(conn):
    conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    return SelectOnly(conn)


def no_locks_or_jobs(conn):
    assert conn.execute("SELECT count(*)n FROM pg_locks WHERE pid=pg_backend_pid() AND mode IN('RowShareLock','RowExclusiveLock','ShareRowExclusiveLock','ExclusiveLock','AccessExclusiveLock')AND locktype='relation'").fetchone()['n']==0
    for table in ['jobs','model_lab_campaign_runs','model_lab_campaign_dispatches','model_lab_campaign_attempts']:
        assert conn.execute('SELECT count(*)n FROM '+table).fetchone()['n']==0


@pytest.fixture
def metadata_only(monkeypatch):
    from . import model_lab_campaign_evidence as evidence, model_lab_production as production, model_lab_campaign_final as final
    monkeypatch.setattr(evidence,'_authority',lambda:({'allowed_kinds':['official_evaluation_import','official_evaluation_inventory']},'a'*64))
    monkeypatch.setattr(production,'planning_preflight',lambda *a,**k:None)
    monkeypatch.setattr(final,'metadata_plan',lambda *a,**k:pytest.fail('GET cannot replay media or acquire final authority locks'))
    monkeypatch.setattr(flow.core,'require_training_ready',lambda *a,**k:pytest.fail('GET cannot acquire POST admission/capacity locks'))


def test_real_blocked_get_reads_auth_inventory_and_zero_humans_under_readonly(campaign,metadata_only,monkeypatch):
    env,row=campaign;monkeypatch.setattr(flow,'dispatch_profile',lambda:None)
    with db.transaction()as raw:
        conn=readonly(raw);value=flow.readiness(conn,request(env),row['id'])
        assert value['ready']is False and value['source_review_counts']['approve']==0
        assert value['pipeline']['admission_granted']is False
        assert value['pipeline']['matrix']['registered_complete']==0
        assert any('model_lab_scientific_records'in q for q in conn.queries)
        no_locks_or_jobs(raw)


def test_purchase_history_uses_effective_plan_without_refresh_lock_or_projection(campaign,metadata_only,monkeypatch):
    env,row=campaign;monkeypatch.setattr(flow,'dispatch_profile',lambda:None)
    with db.transaction()as conn:
        conn.execute("INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,credits,effective_plan)VALUES('synthetic-plan-history','workspaceA','owner','fixture','creator','verified',10,'creator')")
        conn.execute("UPDATE workspaces SET plan='free'WHERE id='workspaceA'")
    with db.transaction()as raw:
        conn=readonly(raw);_,workspace=pipeline.readonly_scope(conn,request(env))
        assert workspace['plan']=='creator'
        assert raw.execute("SELECT plan FROM workspaces WHERE id='workspaceA'").fetchone()['plan']=='free'
        assert flow.readiness(conn,request(env),row['id'])['ready']is False
        no_locks_or_jobs(raw)


def test_synthetic_qualified_preview_uses_signed_activation_boundary_but_zero_locks(ready,metadata_only,monkeypatch):
    env,row,matrix=ready
    monkeypatch.setattr(flow.curriculum,'derive',lambda *_:{'closed':False,'dataset_manifest_digest':'b'*64,'prerequisites':[]})
    monkeypatch.setattr(flow,'_source_reviews',lambda *a:{'approve':3,'reject':0,'needs_correction':0,'review_ids':[]})
    runtime={'runtime_image_digest':'sha256:'+'1'*64,'executor_digest':'2'*64,'engine_digest':'3'*64}
    calls=[]
    monkeypatch.setattr(flow.core,'_effective_native_activation',lambda row,receipts,recipe:calls.append(recipe)or{'content_sha256':'f'*64,'content':{'authorization':{'manifest':{'runtime':runtime}}}})
    with db.transaction()as raw:
        conn=readonly(raw);value=flow.readiness(conn,request(env),row['id'])
        assert value['ready']is True and len(calls)==len(matrix['comparisons'])
        assert value['admission_granted']is value['pipeline']['admission_granted']is False
        assert value['pipeline']['matrix']['registered_complete']==0 # Synthetic preview cannot manufacture results.
        no_locks_or_jobs(raw)


def test_actual_scientific_scope_current_head_check_is_select_only(campaign,metadata_only,monkeypatch):
    env,value=campaign
    monkeypatch.setattr(flow,'_source_reviews',lambda *a:{'approve':3,'reject':0,'needs_correction':0,'review_ids':[]})
    with db.transaction()as raw:
        conn=readonly(raw);row=flow.core._find(conn,value['id'],'workspaceA',lock=False)
        # No cohort exists: this must be a typed blocked result, never a SQL
        # READONLY failure from a hidden head/campaign lock.
        with pytest.raises(HTTPException)as error:flow.scientific_scope(conn,row,matrix={'content':{}},lock=False)
        assert error.value.detail['code']=='model_lab_powered_cohort_required'
        no_locks_or_jobs(raw)


def test_post_uses_original_atomic_training_fence_and_propagates_capacity_failure(ready,monkeypatch):
    env,row,matrix=ready;calls=[]
    monkeypatch.setattr(pipeline,'training_preview',lambda *a:pytest.fail('POST cannot use advisory preview'))
    def denied(conn,*args,**kwargs):
        # These actual locks are still legal/required on mutation admission.
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',('workspaceA',))
        calls.append(kwargs)
        raise HTTPException(409,detail={'code':'synthetic_capacity_unavailable','message':'Synthetic closed capacity.'})
    monkeypatch.setattr(flow.core,'require_training_ready',denied)
    response=post(env,row,body(matrix));assert response.status_code==409
    assert response.json()['detail']['code']=='synthetic_capacity_unavailable'and calls
    with db.transaction()as conn:no_locks_or_jobs(conn)
