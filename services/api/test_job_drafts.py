"""Retained input branching: real scoped PostgreSQL/API, no worker inference."""
from copy import deepcopy
import json
from pathlib import Path
import jsonschema,pytest
from . import jobs,safety
from .db import transaction,uid
from .identity import create_session
from .test_publication_safety import actor

@pytest.fixture
def studio(actor,monkeypatch):
    client,login,workspace=actor
    caps=json.loads((Path(__file__).parents[2]/'contracts/fixtures/capabilities.json').read_text())['capabilities']
    caps=[deepcopy(cap) for cap in caps if cap['id'] in {'text-standard','research-brief','research-deep','speech-standard'}]
    for cap in caps:
        cap['available']=True
        if 'research' in cap['mode']:cap['limits'].update(max_searches=12 if cap['mode']=='research_brief' else 60,max_pages=10 if cap['mode']=='research_brief' else 20)
    monkeypatch.setattr(jobs,'capabilities',lambda *a,**k:{'capabilities':caps})
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','draft-fixture-v1','synthetic-scanner-v1',True))
    project=client.post('/v1/projects',json={'name':'Input versions'}).json()
    def quote(cap='text-standard',parent=None,project_id=None,prompt='Original question about stars.',parameters=None):
        body={'project_id':project_id or project['id'],'capability_id':cap,'input':{'prompt':prompt},'parameters':parameters or {}}
        if parent:body['parent_job_id']=parent
        return client.post('/v1/quotes',json=body)
    def parent(cap='text-standard'):
        q=quote(cap).json();r=client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':uid('draft_key')});assert r.status_code==202,r.text
        return q,r.json()
    return client,workspace,project,quote,parent

def test_original_input_restores_explicit_model_without_creating_quote_job_or_hold(studio):
    client,workspace,project,quote,parent=studio;q,job=parent()
    with transaction() as conn:
        before=(conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'],conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'],conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n'])
    result=client.get('/v1/jobs/'+job['id']+'/draft');assert result.status_code==200,result.text
    draft=result.json();assert 'no-store' in result.headers['cache-control']
    assert draft['parent_job_id']==job['id'] and draft['project_id']==project['id']
    assert draft['input']==q['input'] and draft['parameters']==q['parameters'] and draft['capability_id']==q['capability_id']
    assert draft['selection']=='explicit' and draft['model_id']==q['model_id'] and draft['release_id']==q['release_id']
    assert not {'quote_id','consent','token','idempotency_key'}&draft.keys()
    from tools.contracts import schemas
    jsonschema.validate(draft,{'$ref':'#/components/schemas/JobDraft','components':{'schemas':schemas}})
    with transaction() as conn:
        after=(conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'],conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'],conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n'])
        assert before==after

def test_fresh_text_to_research_quote_and_job_keep_parent_lineage(studio):
    client,workspace,project,quote,parent=studio;_,old=parent()
    fresh=quote('research-brief',old['id'],prompt='A deliberate new research question.');assert fresh.status_code==201,fresh.text
    assert fresh.json()['parent_job_id']==old['id'] and fresh.json()['input']['prompt']!='Original question about stars.'
    key=uid('branch_submit');response=client.post('/v1/jobs',json={'quote_id':fresh.json()['id']},headers={'Idempotency-Key':key});assert response.status_code==202,response.text
    child=response.json();assert child['parent_job_id']==old['id']
    assert client.get('/v1/jobs/'+child['id']).json()['parent_job_id']==old['id']
    assert client.post('/v1/jobs',json={'quote_id':fresh.json()['id']},headers={'Idempotency-Key':key}).json()['id']==child['id']

@pytest.mark.parametrize('change,code',[('expired',410),('removed',410),('archive',409),('unsafe',410),('deleted',404)])
def test_parent_ineligibility_is_rechecked_before_admission(studio,change,code):
    client,workspace,project,quote,parent=studio;_,old=parent();fresh=quote(parent=old['id']).json()
    with transaction() as conn:
        if change=='expired':conn.execute("UPDATE jobs SET created_at=now()-interval '181 days' WHERE id=%s",(old['id'],))
        elif change=='removed':conn.execute("UPDATE jobs SET payload=jsonb_set(payload,'{content_removed}','true') WHERE id=%s",(old['id'],))
        elif change=='archive':conn.execute('UPDATE projects SET is_archived=true WHERE id=%s',(project['id'],))
        elif change=='deleted':conn.execute('UPDATE projects SET archived=true WHERE id=%s',(project['id'],))
        else:conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) SELECT 'capability','text-standard',true,true,'safety',user_id FROM memberships WHERE workspace_id=%s AND role='owner' LIMIT 1",(workspace,))
    draft=client.get('/v1/jobs/'+old['id']+'/draft');assert draft.status_code==code,draft.text
    response=client.post('/v1/jobs',json={'quote_id':fresh['id']},headers={'Idempotency-Key':uid('blocked_branch')});assert response.status_code==code,response.text
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==1

def test_foreign_viewer_and_wrong_project_cannot_reuse_inputs(studio):
    client,workspace,project,quote,parent=studio;_,old=parent()
    foreign=client.get('/v1/jobs/'+old['id']+'/draft',headers={'X-Workspace-ID':'workspace_beta'});assert foreign.status_code==404
    with transaction() as conn:
        user=uid('draft_viewer');conn.execute('INSERT INTO users(id,email,name) VALUES(%s,%s,%s)',(user,user+'@example.test','Synthetic viewer'))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'viewer')",(workspace,user));viewer=create_session(conn,user)
    assert client.get('/v1/jobs/'+old['id']+'/draft',headers={'Authorization':'Bearer '+viewer['token']}).status_code==403
    other=client.post('/v1/projects',json={'name':'Another project'}).json()
    assert quote(parent=old['id'],project_id=other['id']).status_code==422

def test_unsupported_parent_or_child_mode_and_safe_unavailable_model(studio):
    client,workspace,project,quote,parent=studio;_,speech=parent('speech-standard')
    assert client.get('/v1/jobs/'+speech['id']+'/draft').status_code==422
    # Release the synthetic reservation so the independent text fixture fits.
    with transaction() as conn:jobs.terminal(conn,workspace,speech['id'],'cancelled')
    _,text=parent();assert quote('speech-standard',text['id']).status_code==422
    with transaction() as conn:conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) SELECT 'capability','text-standard',true,false,'maintenance',user_id FROM memberships WHERE workspace_id=%s AND role='owner' LIMIT 1",(workspace,))
    draft=client.get('/v1/jobs/'+text['id']+'/draft');assert draft.status_code==200 and draft.json()['capability_id']=='text-standard'
    assert quote(parent=text['id']).status_code in {403,503}
