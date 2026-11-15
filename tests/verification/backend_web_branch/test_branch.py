"""Independent public API prompt lineage; real disposable PostgreSQL, no models."""
import uuid

import pytest

from services.api import safety,worker
from services.api.db import transaction,uid
from services.api.test_publication_safety import actor


@pytest.fixture
def branch_world(actor,monkeypatch):
    client,login,workspace=actor
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','branch-policy','branch-scanner',True))
    project=client.post('/v1/projects',json={'name':'Independent original prompt history'}).json()
    def create(mode='text-standard',prompt='Original public synthetic prompt A.'):
        body={'project_id':project['id'],'capability_id':mode,'input':{'prompt':prompt,'asset_ids':[]},'parameters':{'max_output_tokens':64} if mode=='text-standard' else {}}
        quoted=client.post('/v1/quotes',json=body);assert quoted.status_code==201,quoted.text
        admitted=client.post('/v1/jobs',json={'quote_id':quoted.json()['id']},headers={'Idempotency-Key':uuid.uuid4().hex});assert admitted.status_code in {200,201,202},admitted.text
        job=admitted.json();worker.execute(worker.claim(job_id=job['id']))
        return client.get('/v1/jobs/'+job['id']).json(),body
    return client,workspace,project,create


@pytest.mark.parametrize('mode',['text-standard','research-brief','research-deep'])
def test_original_input_reopens_without_reusing_quote_or_hold_and_new_job_binds_parent(branch_world,mode):
    client,workspace,project,create=branch_world;parent,original=create(mode)
    with transaction() as conn:
        before=conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']
        original_payload=conn.execute('SELECT payload FROM jobs WHERE id=%s',(parent['id'],)).fetchone()['payload']
    response=client.get('/v1/jobs/'+parent['id']+'/draft');assert response.status_code==200,response.text
    assert 'no-store' in {value.strip() for value in response.headers['cache-control'].split(',')}
    draft=response.json();assert draft['input']==original['input']
    assert draft['parent_job_id']==parent['id'] and draft['project_id']==project['id'] and draft['selection']=='explicit'
    assert not {'quote_id','idempotency_key','consent','token','csrf_token'}&set(draft)
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==before
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(workspace,)).fetchone()['n']==0
    child={**original,'parent_job_id':parent['id'],'input':{**draft['input'],'prompt':'Edited public synthetic prompt B.'}}
    quote=client.post('/v1/quotes',json=child);assert quote.status_code==201,quote.text
    assert quote.json()['parent_job_id']==parent['id'] and quote.json()['id']!=original_payload['id']
    accepted=client.post('/v1/jobs',json={'quote_id':quote.json()['id']},headers={'Idempotency-Key':uuid.uuid4().hex});assert accepted.status_code in {200,201,202},accepted.text
    assert accepted.json()['parent_job_id']==parent['id'] and accepted.json()['id']!=parent['id']
    with transaction() as conn:
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s',(parent['id'],)).fetchone()['payload']==original_payload
        saved=conn.execute('SELECT payload FROM jobs WHERE id=%s',(accepted.json()['id'],)).fetchone()['payload']
        assert saved['input']['prompt']==child['input']['prompt'] and saved['parent_job_id']==parent['id']
    assert client.post('/v1/jobs/'+accepted.json()['id']+'/cancel').json()['charge_state']=='released'


@pytest.mark.parametrize('change',['removed','expired','withdrawn'])
def test_ineligible_parent_never_returns_original_input_or_creates_a_new_hold(branch_world,change):
    client,workspace,project,create=branch_world;parent,body=create()
    with transaction() as conn:
        if change=='removed':conn.execute("UPDATE jobs SET payload=payload||'{\"content_removed\":true}'::jsonb WHERE id=%s",(parent['id'],))
        elif change=='expired':conn.execute("UPDATE jobs SET created_at=now()-interval '400 days' WHERE id=%s",(parent['id'],))
    if change=='withdrawn':
        response=client.put('/v1/admin/controls',json={'scope':'capability','resource_id':'text-standard','paused':True,'unsafe':True,'reason_code':'safety','expires_minutes':None})
        assert response.status_code==200,response.text
    response=client.get('/v1/jobs/'+parent['id']+'/draft');assert response.status_code==410,response.text
    assert body['input']['prompt'] not in response.text
    with transaction() as conn:assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(workspace,)).fetchone()['n']==0


def test_parent_revoked_after_quote_is_rechecked_before_child_reservation(branch_world):
    client,workspace,project,create=branch_world;parent,body=create()
    quote=client.post('/v1/quotes',json={**body,'parent_job_id':parent['id']});assert quote.status_code==201,quote.text
    with transaction() as conn:
        conn.execute("UPDATE jobs SET payload=payload||'{\"content_removed\":true}'::jsonb WHERE id=%s",(parent['id'],))
        before=conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']
    denied=client.post('/v1/jobs',json={'quote_id':quote.json()['id']},headers={'Idempotency-Key':uuid.uuid4().hex});assert denied.status_code==410,denied.text
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==before
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(workspace,)).fetchone()['n']==0


def test_viewer_foreign_project_and_missing_parent_cannot_branch(branch_world):
    client,workspace,project,create=branch_world;parent,body=create()
    other=client.post('/v1/projects',json={'name':'Different target'}).json()
    response=client.post('/v1/quotes',json={**body,'project_id':other['id'],'parent_job_id':parent['id']});assert response.status_code==422,response.text
    assert client.get('/v1/jobs/no_such_private_job/draft').status_code==404
    foreign=uid('branch_workspace')
    with transaction() as conn:
        user=conn.execute('SELECT user_id FROM jobs WHERE id=%s',(parent['id'],)).fetchone()['user_id']
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Other branch tenant','creator')",(foreign,))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(foreign,user))
    denied=client.get('/v1/jobs/'+parent['id']+'/draft',headers={'X-Workspace-ID':foreign})
    assert denied.status_code==404 and body['input']['prompt'] not in denied.text
    with transaction() as conn:conn.execute("UPDATE memberships SET role='viewer' WHERE workspace_id=%s",(workspace,))
    denied=client.get('/v1/jobs/'+parent['id']+'/draft');assert denied.status_code==403,denied.text
    assert body['input']['prompt'] not in denied.text
