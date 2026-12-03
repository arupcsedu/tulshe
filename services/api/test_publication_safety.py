"""Integrated held-output resolution uses existing bytes and one wallet settlement."""
from datetime import timedelta
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from . import config,safety,jobs,worker
from .db import transaction,uid,now
from .billing import grant
from .crypto import create_keyring
from .main import app
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

@pytest.fixture
def actor(tmp_path,monkeypatch):
    original_dsn=config.DATABASE_URL;schema='qa_publication_safety_'+uid('schema').replace('schema_','')
    with psycopg.connect(original_dsn) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(original_dsn,options='-csearch_path='+schema))
    from .db import migrate
    migrate()
    key=tmp_path/'keyring.json';create_keyring(key)
    token=tmp_path/'ops.token';token.write_text('synthetic-private-operations-token-32chars');token.chmod(0o600)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(key));monkeypatch.setenv('TULSHE_OPERATIONS_TOKEN_FILE',str(token));monkeypatch.setenv('TULSHE_SAFETY_MODE','required')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-policy-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner-v1')
    monkeypatch.setenv('TULSHE_TEXT_CACHE_ROOT',str(tmp_path/'cache'))
    monkeypatch.setenv('TULSHE_TEXT_CACHE_PUBLIC_KEY_FILE',str(tmp_path/'cache/authority-public.pem'))
    monkeypatch.setenv('TULSHE_TRAINED_REGISTRY',str(tmp_path/'public-registry'))
    monkeypatch.setenv('TULSHE_PRIVATE_REGISTRY_ROOT',str(tmp_path/'private-registry'))
    monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(tmp_path/'lineage'))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data')
    user=uid('qa_user');workspace=uid('qa_workspace')
    with transaction() as conn:
        conn.execute('INSERT INTO users(id,email,name,is_staff) VALUES(%s,%s,%s,true)',(user,user+'@example.test','Synthetic safety publisher'))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Synthetic safety publisher','creator')",(workspace,))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
        grant(conn,workspace,'allowance',1000,'qa-safety:'+workspace,now()+timedelta(days=1))
    try:
        with TestClient(app) as client:
            login=client.post('/v1/auth/dev-session',json={'user_id':user}).json();client.headers.update({'Authorization':'Bearer '+login['token'],'X-Workspace-ID':workspace,'X-Operations-Token':token.read_text()})
            assert client.post('/v1/auth/step-up').status_code==200
            yield client,login,workspace
    finally:
        with psycopg.connect(original_dsn) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

def queued_fixture(client,login,workspace):
    project=client.post('/v1/projects',json={'name':'Safety publication proof'}).json()
    quote=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-standard','input':{'prompt':'A public synthetic sentence.'},'parameters':{'max_output_tokens':64}}).json()
    with transaction() as conn:
        user={'user_id':login['user']['id'],'token_hash':__import__('services.api.identity',fromlist=['token_hash']).token_hash(login['token'])}
        ws=conn.execute('SELECT * FROM workspaces WHERE id=%s',(workspace,)).fetchone()
        job=jobs.admit(conn,ws,user,quote['id'],uid('safety_key'))
        conn.execute("UPDATE outbox SET task_queue='qa-safety' WHERE job_id=%s",(job['id'],))
    return worker.claim(queue='qa-safety',job_id=job['id'])

def test_review_buffers_text_then_private_resolution_settles_once(actor,monkeypatch):
    client,login,workspace=actor
    def scan(*args,phase,**kwargs):return safety.Decision('allow' if phase=='input' else 'review','allowed' if phase=='input' else 'manual_review','synthetic-policy-v1','synthetic-scanner-v1',True)
    monkeypatch.setattr(safety,'scan',scan)
    job=queued_fixture(client,login,workspace);worker.execute(job)
    held=client.get('/v1/jobs/'+job['id']).json()
    assert held['state']=='validating' and held['charge_state']=='reserved' and held['output_text']=='' and held['result'] is None
    with transaction() as conn:
        event_types=[row['type'] for row in conn.execute('SELECT type FROM job_events WHERE job_id=%s',(job['id'],)).fetchall()]
        assert 'token' not in event_types and 'result' not in event_types
        encrypted=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()
        assert 'Welcome' not in str(encrypted)
    case=held['error']['details']['case_id'];body={'decision':'allow','reason':'Synthetic independent review approved this fixture.','evidence_id':'synthetic-evaluation-001'}
    approved=client.post('/internal/operations/safety/'+case+'/resolve',json=body)
    assert approved.status_code==200,approved.text
    assert client.post('/internal/operations/safety/'+case+'/resolve',json=body).status_code==200
    result=client.get('/v1/jobs/'+job['id']).json()
    assert result['state']=='completed' and result['charged_credits']==20 and result['result']['text']==result['output_text']
    with transaction() as conn:assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']==1

def test_cancelled_review_never_reopens_and_releases_hold(actor,monkeypatch):
    client,login,workspace=actor
    monkeypatch.setattr(safety,'scan',lambda *args,phase,**kwargs:safety.Decision('allow' if phase=='input' else 'review','allowed' if phase=='input' else 'manual_review','synthetic-policy-v1','synthetic-scanner-v1',True))
    job=queued_fixture(client,login,workspace);worker.execute(job)
    held=client.get('/v1/jobs/'+job['id']).json();case=held['error']['details']['case_id']
    assert client.post('/v1/jobs/'+job['id']+'/cancel').json()['state']=='cancelled'
    response=client.post('/internal/operations/safety/'+case+'/resolve',json={'decision':'allow','reason':'Synthetic decision after cancellation must not reopen.','evidence_id':'synthetic-evaluation-002'})
    assert response.status_code==410,response.text
    assert response.json()['error']['code']=='safety_case_expired'
    result=client.get('/v1/jobs/'+job['id']).json()
    assert result['state']=='cancelled' and result['charged_credits']==0 and result['result'] is None
