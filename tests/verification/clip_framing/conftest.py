"""Own isolated PG before app imports; controlled-ready API source metadata."""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import json
import os

import pytest

from .support import child_guard


@pytest.fixture
def studio(monkeypatch):
    if os.environ.get('TULSHE_CLIP_FRAMING_EXECUTION_RELEASE') != '1':
        pytest.skip('Explicit committed owned clip-framing campaign required')
    base, folder, _ = child_guard(os.environ['TULSHE_CLIP_FRAMING_RUN_FOLDER'])
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    schema='qa_clip_framing_'+uuid4().hex[:24]
    case=folder/('api-'+uuid4().hex)
    case.mkdir(mode=0o700)
    dsn=make_conninfo(base,options='-csearch_path='+schema,connect_timeout=5)
    monkeypatch.setenv('DATABASE_URL',dsn)
    monkeypatch.setenv('TULSHE_DATA_ROOT',str(case/'data'))
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(case/'keys'))
    with psycopg.connect(base,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    from services.api import billing,config,crypto,db
    monkeypatch.setattr(config,'DATABASE_URL',dsn)
    monkeypatch.setattr(config,'DATA_ROOT',case/'data')
    client=None
    try:
        crypto.create_keyring(case/'keys')
        db.migrate()
        with db.transaction() as conn:
            conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES('framing_owner','framing@example.test','Independent framing owner',true)")
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('framing_alpha','Independent framing','creator')")
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('framing_alpha','framing_owner','owner')")
            billing.grant(conn,'framing_alpha','allowance',1000,'independent-framing')
        from fastapi.testclient import TestClient
        from services.api.main import app
        client=TestClient(app)
        response=client.post('/v1/auth/dev-session',json={'user_id':'framing_owner'})
        assert response.status_code==200
        client.headers.update({'Authorization':'Bearer '+response.json()['token'],'X-Workspace-ID':'framing_alpha'})
        project=client.post('/v1/projects',json={'name':'Independent clip framing'}).json()['id']
        yield SimpleNamespace(client=client,db=db,project=project,case=case,
            originals=json.loads((folder/'original-manifest.json').read_text()))
    finally:
        if client is not None:client.close()
        with psycopg.connect(base,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
