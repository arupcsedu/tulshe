"""Disposable HTTP/SQL broker checks; executors are explicitly synthetic stubs."""
from types import SimpleNamespace
import pytest
from . import db, model_lab_bootstrap_api as api
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from services.model_lab import bootstrap_worker as worker


@pytest.fixture
def broker(owned,monkeypatch):
    calls=[]
    def catalog(conn,w,u):
        assert conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']=='on'
        return {'profiles':[],'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}
    def admit(conn,user,workspace,body):
        assert conn is None
        calls.append((user['user_id'],workspace['id'],body))
        return {'id':'synthetic_original','request_id':body['request_id'],'scientific_training_admitted':False}
    monkeypatch.setattr(api,'_backend',lambda kind:SimpleNamespace(catalog_status=catalog,admit_catalog=admit))
    monkeypatch.delenv(worker.ENABLED_ENV,raising=False)
    return owned,calls


def test_catalog_is_readonly_and_default_flag_never_admits(broker):
    env,calls=broker
    path='/v1/model-lab/engineering-bootstrap'
    response=env['client'].get(path+'/schema',headers=env['headers']('operator'))
    assert response.status_code==200 and response.json()['execution_enabled']is False
    body={'request_id':'original','profile_id':'approved','expected_head_epoch':1}
    post=env['client'].post(path+'/comparison',headers={**env['headers']('operator'),'Idempotency-Key':'original'},json=body)
    assert post.status_code==409 and post.json()['detail']['code']=='model_lab_engineering_disabled'
    assert calls==[]
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0


def test_admit_broker_requires_real_current_staff_role_and_stepup(broker,monkeypatch):
    env,calls=broker;monkeypatch.setenv(worker.ENABLED_ENV,'1')
    path='/v1/model-lab/engineering-bootstrap/comparison';body={'request_id':'original','profile_id':'approved','expected_head_epoch':1}
    for who in ['owner','other']:
        response=env['client'].post(path,headers={**env['headers'](who),'Idempotency-Key':'original'},json=body)
        assert response.status_code in {403,404}
    response=env['client'].post(path,headers={**env['headers']('operator'),'Idempotency-Key':'original'},json=body)
    assert response.status_code==202 and len(calls)==1
    with db.transaction()as conn:
        conn.execute("UPDATE session_stepups SET expires_at=now()-interval '1 second' WHERE token_hash IN(SELECT token_hash FROM sessions WHERE user_id='operator')")
    response=env['client'].post(path,headers={**env['headers']('operator'),'Idempotency-Key':'original'},json=body)
    assert response.status_code==403 and len(calls)==1


def test_cookie_csrf_is_checked_before_any_engineering_adapter(broker,monkeypatch):
    env,calls=broker;monkeypatch.setenv(worker.ENABLED_ENV,'1')
    env['client'].cookies.set('tulshe_session',env['sessions']['operator']['token'])
    body={'request_id':'original','profile_id':'approved','expected_head_epoch':1}
    response=env['client'].post('/v1/model-lab/engineering-bootstrap/comparison',headers={'X-Workspace-ID':'workspaceA','Idempotency-Key':'original'},json=body)
    assert response.status_code==403 and calls==[]
