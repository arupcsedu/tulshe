from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import hashlib,os,shutil,sys
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from q0.conftest import verification_dsn


@dataclass
class Harness:
    client:object
    dsn:str
    root:Path
    clear_root:Path
    user_id:str
    workspace_id:str
    session:dict
    ops_secret:str

    @contextmanager
    def db(self):
        with psycopg.connect(self.dsn,row_factory=dict_row) as conn:yield conn

    def project(self):
        response=self.client.post('/v1/projects',json={'name':'Independent Q19 synthetic project'})
        assert response.status_code==201,response.text
        return response.json()

    def quote(self,project=None,capability='text-standard',prompt='Q19 private synthetic publication marker.',parameters=None):
        return self.client.post('/v1/quotes',json={'project_id':(project or self.project())['id'],'capability_id':capability,'input':{'prompt':prompt},'parameters':parameters or {'max_output_tokens':96} if capability=='text-standard' else parameters or {'duration_seconds':1}})

    def queued(self,capability='text-standard'):
        from services.api import jobs,worker
        quoted=self.quote(capability=capability);assert quoted.status_code==201,quoted.text
        quote=quoted.json();queue='qa-publication-'+uuid4().hex
        with self.db() as conn:
            workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(self.workspace_id,)).fetchone()
            user={'user_id':self.user_id,'token_hash':hashlib.sha256(self.session['token'].encode()).hexdigest()}
            admitted=jobs.admit(conn,workspace,user,quote['id'],'q19-'+uuid4().hex)
            conn.execute('UPDATE outbox SET task_queue=%s,workflow_id=%s,dispatched_at=now() WHERE job_id=%s',(queue,'qa-controlled:'+admitted['id'],admitted['id']))
        return worker.claim(queue=queue,job_id=admitted['id'])

    def new_actor(self,*,staff=False,member=False):
        suffix=uuid4().hex;user='qa_user_'+suffix;workspace='qa_workspace_'+suffix
        with self.db() as conn:
            conn.execute('INSERT INTO users(id,email,name,is_staff) VALUES(%s,%s,%s,%s)',(user,user+'@example.test','Independent QA',staff))
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Independent QA','team')",(workspace,))
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
            if member:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'viewer')",(self.workspace_id,user))
        session=self.client.post('/v1/auth/dev-session',json={'user_id':user}).json()
        return user,workspace,{'Authorization':'Bearer '+session['token'],'X-Workspace-ID':workspace,'X-Operations-Token':self.ops_secret}


@pytest.fixture
def isolated(verification_dsn,tmp_path,monkeypatch):
    from services.api import config,crypto,safety
    from services.api.db import migrate
    from services.api.main import app
    schema='qa_independent_publication_'+uuid4().hex
    with psycopg.connect(verification_dsn) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    dsn=make_conninfo(verification_dsn,options='-csearch_path='+schema)
    monkeypatch.setattr(config,'DATABASE_URL',dsn);monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data')
    monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(tmp_path/'lineage'))
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND','local');monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1')
    monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED',raising=False)
    monkeypatch.setenv('TULSHE_SAFETY_MODE','development');monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','qa-policy-v1');monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','qa-scanner-v1')
    key=tmp_path/'keyring.json';crypto.create_keyring(key);monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(key))
    clear_root=Path('/dev/shm')/('tulshe-independent-'+uuid4().hex);clear_root.mkdir(mode=0o700);monkeypatch.setenv('TULSHE_PLAINTEXT_TMPDIR',str(clear_root))
    ops=tmp_path/'ops.token';secret='synthetic-independent-ops-token-'+uuid4().hex;ops.write_text(secret);ops.chmod(0o600);monkeypatch.setenv('TULSHE_OPERATIONS_TOKEN_FILE',str(ops))
    migrate();suffix=uuid4().hex;user='qa_user_'+suffix;workspace='qa_workspace_'+suffix
    with psycopg.connect(dsn) as conn:
        conn.execute('INSERT INTO users(id,email,name,is_staff) VALUES(%s,%s,%s,true)',(user,user+'@example.test','Independent publication operator'))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Independent QA','team')",(workspace,))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
        lot='qa_lot_'+suffix;journal='qa_journal_'+suffix
        conn.execute("INSERT INTO credit_lots(id,workspace_id,source,available,origin,expires_at) VALUES(%s,%s,'allowance',1000,%s,now()+interval '30 days')",(lot,workspace,'independent:'+suffix))
        conn.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES(%s,%s,%s,'grant')",(journal,workspace,'independent:'+suffix))
        conn.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES(%s,%s,'available',1000),(%s,%s,'issuance',-1000)",(journal,lot,journal,lot))
    original_resolver=safety._RESOLVE
    try:
        with TestClient(app) as client:
            login=client.post('/v1/auth/dev-session',json={'user_id':user});assert login.status_code==200,login.text
            session=login.json();client.headers.update({'Authorization':'Bearer '+session['token'],'X-Workspace-ID':workspace,'X-Operations-Token':secret})
            assert client.post('/v1/auth/step-up').status_code==200
            yield Harness(client,dsn,config.DATA_ROOT,clear_root,user,workspace,session,secret)
    finally:
        safety.set_resolution_handler(original_resolver);shutil.rmtree(clear_root,ignore_errors=True)
        with psycopg.connect(verification_dsn) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
