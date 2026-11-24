"""Real PostgreSQL and ASGI clients; explicit disposable database custody only."""
from __future__ import annotations
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import os

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import pytest

ROOT=Path(__file__).resolve().parents[3]

@pytest.fixture
def studio(tmp_path,monkeypatch):
    base=os.getenv('TULSHE_VERIFY_DATABASE_URL')
    if not base:pytest.skip('Explicit disposable local PostgreSQL verification DSN required.')
    parsed=conninfo_to_dict(base)
    assert parsed.get('host') in {'127.0.0.1','localhost'}, 'Verification requires an explicit loopback PostgreSQL service.'
    schema='qa_execution_leases_'+uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    from services.api import config,db
    assert config.ROOT==ROOT
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data')
    monkeypatch.setattr(config,'PROFILE','cpu-dev')
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','0')
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND','local')
    monkeypatch.setenv('TULSHE_DECODE_MODE','disabled')
    monkeypatch.setenv('TULSHE_SAFETY_MODE','development')
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED','0')
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES','')
    monkeypatch.setenv('NVIDIA_VISIBLE_DEVICES','void')
    monkeypatch.delenv('TULSHE_ALLOCATION_RATES_FILE',raising=False)
    from services.api import crypto
    keyring=tmp_path/'keys.json';crypto.create_keyring(keyring)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(keyring))
    for feature in ['TEXT','SGLANG_TEXT','FIXED_JSON_FIXTURE','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:
        monkeypatch.setenv('TULSHE_'+feature+'_ENABLED','0')
    client=None
    try:
        from services.api.seed import seed
        seed()
        from services.api.main import app
        from services.api import worker,identity
        client=TestClient(app)
        sessions={}
        for name in ['user_alice','user_bob','user_operator']:
            response=client.post('/v1/auth/dev-session',json={'user_id':name})
            assert response.status_code==200,response.text
            sessions[name]=response.json()
        with db.transaction() as conn:
            for session in sessions.values():
                conn.execute("INSERT INTO session_stepups(token_hash,expires_at,method) VALUES(%s,clock_timestamp()+interval '5 minutes','fixture') ON CONFLICT(token_hash) DO UPDATE SET expires_at=excluded.expires_at",(identity.token_hash(session['token']),))
        def headers(user='user_alice',workspace='workspace_alpha'):
            return {'Authorization':'Bearer '+sessions[user]['token'],'X-Workspace-ID':workspace}
        project=client.post('/v1/projects',headers=headers(),json={'name':'Independent lease lifecycle'}).json()['id']
        def create(prompt='An independent CPU lease verification prompt.'):
            quote=client.post('/v1/quotes',headers=headers(),json={'project_id':project,'capability_id':'text-standard','input':{'prompt':prompt},'parameters':{}})
            assert quote.status_code==201,quote.text
            response=client.post('/v1/jobs',headers={**headers(),'Idempotency-Key':uuid4().hex},json={'quote_id':quote.json()['id']})
            assert response.status_code==202,response.text
            return response.json()
        def rows(ident):
            with db.transaction() as conn:
                return conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal',(ident,)).fetchall()
        def run_job(job):
            claimed=worker.claim('interactive',job['id'])
            assert claimed and claimed['id']==job['id']
            worker.execute(claimed)
            return claimed
        yield SimpleNamespace(db=db,config=config,client=client,headers=headers,sessions=sessions,
            project=project,create=create,rows=rows,run_job=run_job,schema=schema,tmp=tmp_path,monkeypatch=monkeypatch)
    finally:
        if client:client.close()
        with psycopg.connect(base,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
