"""Disposable real PostgreSQL schema; no GPU inference in checkpoint tests."""
from uuid import uuid4
import hashlib
import pytest
from q19.conftest import isolated,verification_dsn
from q0.conftest import api_url,api_factory,wallet_factory


@pytest.fixture
def model_job(isolated,monkeypatch):
    from services.api import jobs,worker
    from services.research import registry
    original=registry.model_capabilities
    monkeypatch.setattr(registry,'model_capabilities',lambda plan,retention_days:original(plan,retention_days,enabled=True))
    h=isolated
    quoted=h.quote(capability='research-model-brief',parameters={'max_searches':1,'max_pages':2})
    assert quoted.status_code==201,quoted.text
    queue='qa-research-'+uuid4().hex
    with h.db() as conn:
        workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(h.workspace_id,)).fetchone()
        actor={'user_id':h.user_id,'token_hash':hashlib.sha256(h.session['token'].encode()).hexdigest()}
        admitted=jobs.admit(conn,workspace,actor,quoted.json()['id'],'q21-'+uuid4().hex)
        conn.execute('UPDATE outbox SET task_queue=%s,workflow_id=%s,dispatched_at=now() WHERE job_id=%s',(queue,'qa-controlled:'+admitted['id'],admitted['id']))
    job=worker.claim(queue,admitted['id']);assert job
    return h,job,queue
