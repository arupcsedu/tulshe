"""Released fresh-schema research publication fixture, explicit PG before imports."""
from copy import deepcopy
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest

from .fixtures import original
from .support import child_custody, disposable_dsn, released, run_folder


@pytest.fixture
def studio(monkeypatch):
    if os.environ.get('TULSHE_WORKSPACE_DOCUMENTS_EXECUTION_RELEASE') != '1':
        pytest.skip('Explicit owned workspace-documents PostgreSQL release required')
    released()
    base, receipt = disposable_dsn()
    folder = run_folder(os.environ['TULSHE_WORKSPACE_DOCUMENTS_RUN_FOLDER'])
    child_custody(folder)
    case = folder / ('publication-' + uuid4().hex)
    case.mkdir(mode=0o700)
    schema = 'qa_workspace_documents_' + uuid4().hex
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    dsn = make_conninfo(base, options='-csearch_path=' + schema)
    # Bind all paths/DB before the first application import, then explicitly
    # replace cached config attributes if another independent case imported it.
    monkeypatch.setenv('DATABASE_URL', dsn)
    monkeypatch.setenv('TULSHE_DATA_ROOT', str(case / 'data'))
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(case / 'keys.json'))
    monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB', str(case / 'attempts.sqlite'))
    for name, leaf in (('TULSHE_TRAINED_REGISTRY', 'public'),
                       ('TULSHE_PRIVATE_REGISTRY_ROOT', 'private'),
                       ('TULSHE_LINEAGE_ROOT', 'lineage')):
        monkeypatch.setenv(name, str(case / leaf))
    with psycopg.connect(base, autocommit=True) as conn:
        assert conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0] == receipt['system_identifier']
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    from services.api import billing, config, crypto, db
    monkeypatch.setattr(config, 'DATABASE_URL', dsn)
    monkeypatch.setattr(config, 'DATA_ROOT', case / 'data')
    client = None
    try:
        crypto.create_keyring(case / 'keys.json')
        db.migrate()
        with db.transaction() as conn:
            conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES('sections_owner','sections@example.test','Independent sections owner',true)")
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('sections_alpha','Independent sections','creator')")
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('sections_alpha','sections_owner','owner')")
            billing.grant(conn, 'sections_alpha', 'allowance', 1000, 'independent-workspace-documents')
        from fastapi.testclient import TestClient
        from services.api.main import app
        client = TestClient(app)
        login = client.post('/v1/auth/dev-session', json={'user_id': 'sections_owner'})
        assert login.status_code == 200, login.text
        client.headers.update({'Authorization': 'Bearer ' + login.json()['token'], 'X-Workspace-ID': 'sections_alpha'})
        project = client.post('/v1/projects', json={'name': 'Research publication fences'}).json()['id']
        yield SimpleNamespace(client=client, project=project, db=db, case=case, schema=schema)
    finally:
        if client is not None:
            client.close()
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
