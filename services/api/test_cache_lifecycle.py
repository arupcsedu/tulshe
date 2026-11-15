"""Real disposable PostgreSQL cache outbox and immediate local-fence tests."""
import json,uuid
import psycopg,pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from services.api import config,cache_lifecycle,rights
from services.api.db import transaction,migrate

@pytest.fixture
def scope(monkeypatch):
 base=config.DATABASE_URL;name='cache_outbox_'+uuid.uuid4().hex
 with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(name)))
 monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+name));migrate()
 class Store:
  fenced=[];purged=True
  def invalidate(self,workspace_id=None,**kwargs):self.fenced.append((workspace_id,kwargs));return {'retired':1}
  async def process_pending(self,**kwargs):return []
  def status(self,workspace_id=None):return [{'release_id':'release_one','purge_verified':self.purged}]
 store=Store();monkeypatch.setattr(cache_lifecycle,'store',lambda:store)
 try:yield store
 finally:
  with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(name)))

def test_transactional_idempotent_outbox_and_rollback_overinvalidates_safely(scope):
 with transaction() as conn:
  ident=cache_lifecycle.enqueue(conn,'workspace_one',event_key='asset:one',reason='deletion');assert cache_lifecycle.enqueue(conn,'workspace_one',event_key='asset:one',reason='deletion')==ident
 assert len(scope.fenced)==2
 with pytest.raises(RuntimeError),transaction() as conn:
  cache_lifecycle.enqueue(conn,'workspace_two',event_key='rollback',reason='deletion');raise RuntimeError('Synthetic rollback')
 with transaction() as conn:assert conn.execute('SELECT count(*) n FROM cache_invalidations').fetchone()['n']==1
 assert any(workspace=='workspace_two' for workspace,_ in scope.fenced)
 with pytest.raises(ValueError),transaction() as conn:cache_lifecycle.enqueue(conn,'different_workspace',event_key='asset:one',reason='deletion')

def test_asset_and_account_hooks_capture_all_memberships_before_removal(scope):
 with transaction() as conn:
  conn.execute("INSERT INTO users(id,email,name) VALUES('user_one','cache-fixture@example.test','Cache fixture')")
  for workspace in ['workspace_one','workspace_two']:
   conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Cache synthetic','free')",(workspace,));conn.execute("INSERT INTO memberships VALUES(%s,'user_one','owner')",(workspace,))
  rights.enqueue_asset(conn,'workspace_one',['asset_one']);rights.enqueue_account(conn,'user_one');conn.execute("DELETE FROM memberships WHERE user_id='user_one'")
 with transaction() as conn:
  rows=conn.execute('SELECT workspace_id,reason FROM cache_invalidations').fetchall();assert len(rows)==3;assert {row['workspace_id'] for row in rows}=={'workspace_one','workspace_two'}
 assert len(scope.fenced)==3

def test_failed_purge_remains_pending_then_completes_and_global_release_scope(scope):
 with transaction() as conn:cache_lifecycle.enqueue(conn,release_id='release_one',event_key='release:one',reason='release_changed')
 scope.purged=False;assert cache_lifecycle.process_pending()==0
 with transaction() as conn:row=conn.execute('SELECT * FROM cache_invalidations').fetchone();assert row['state']=='pending' and row['attempts']==1
 scope.purged=True;assert cache_lifecycle.process_pending()==1
 with transaction() as conn:row=conn.execute('SELECT * FROM cache_invalidations').fetchone();assert row['state']=='done' and row['attempts']==2 and row['last_error_class'] is None
 assert scope.fenced[0][0] is None

def test_release_retirement_outbox_can_reconcile_after_post_file_pg_rollback(scope):
 releases=['release_retired_one','release_retired_two']
 with pytest.raises(RuntimeError),transaction() as conn:
  rights._enqueue_retired_caches(conn,releases);raise RuntimeError('Synthetic crash after signed retirement but before PG commit')
 with transaction() as conn:assert conn.execute('SELECT count(*) n FROM cache_invalidations').fetchone()['n']==0
 with transaction() as conn:rights._enqueue_retired_caches(conn,releases);rights._enqueue_retired_caches(conn,releases)
 with transaction() as conn:
  rows=conn.execute('SELECT * FROM cache_invalidations').fetchall();assert len(rows)==2 and all(row['workspace_id'] is None and row['reason']=='release_retired' for row in rows)
 assert {kwargs['release_id'] for _,kwargs in scope.fenced}==set(releases)
