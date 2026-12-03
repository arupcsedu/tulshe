"""Owned-PG curated source mechanics; all supplied page bytes are synthetic.

These tests grant no source approval and never call a live source or model.
"""
from copy import deepcopy
from datetime import timedelta
import json
from urllib.parse import urlsplit
import pytest
from .test_operations import environment
from .test_web_research import configure_web_profile
from . import billing,db,jobs,safety,worker
from .db import now
from services.research import web
from services.research.engine import ResearchError


@pytest.fixture
def primary_world(environment,monkeypatch):
 env=environment;path,raw=configure_web_profile(env['tmp']/'curated-fixture')
 raw.pop('search_origin');raw.update(schema_version='2.0.0',id='curated-synthetic',label='Original synthetic source collection',search_recipients=[],discovery={'kind':'curated-primary-v1','entries':[{'title':'Original solar control','url':'https://source-a.example.test/docs/solar','topics':['solar','energy']} ]})
 path.write_text(json.dumps(raw));path.chmod(0o600)
 for key,value in {'TULSHE_RESEARCH_WEB_ENABLED':'1','TULSHE_RESEARCH_WEB_PROFILE_FILE':str(path),'TULSHE_RESEARCH_MODEL_ENABLED':'0','TULSHE_RESEARCH_WEB_REASONING_ENABLED':'0','TULSHE_SAFETY_POLICY_VERSION':'policy-v1','TULSHE_SAFETY_SCANNER_RELEASE':'scanner-v1'}.items():monkeypatch.setenv(key,value)
 monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','synthetic','policy-v1','scanner-v1',True))
 with db.transaction()as conn:
  conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('primary_project','workspaceA','Original curated control')")
  billing.grant(conn,'workspaceA','allowance',1000,'primary-fixture-funding')
 seen=[];run=web.run_web_research
 def request(url,**kwargs):
  seen.append(url)
  assert urlsplit(url).hostname=='source-a.example.test'
  if urlsplit(url).path=='/robots.txt':return 404,{'content-type':'text/plain'},b''
  assert url=='https://source-a.example.test/docs/solar'
  return 200,{'content-type':'text/html'},b'<main><p>Original solar collectors convert sunlight into usable energy.</p></main>'
 monkeypatch.setattr(web,'run_web_research',lambda *a,**kw:run(*a,**kw,_request=request))
 def quote():
  with db.transaction()as conn:
   workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
   return jobs.quote(conn,workspace,{'user_id':'owner'},{'project_id':'primary_project','capability_id':'research-primary-brief','mode_group':'research','task_type':'research','selection':'explicit','input':{'prompt':'How do original solar collectors use energy?'},'parameters':{'max_searches':1,'max_pages':1}})
 def admit(q):
  with db.transaction()as conn:
   workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
   return jobs.admit(conn,workspace,{'user_id':'owner'},q['id'],'primary-'+q['id'])
 return {**env,'file':path,'raw':raw,'seen':seen,'quote':quote,'admit':admit}


def test_primary_quote_freezes_local_discovery_scope_and_source_retention(primary_world):
 env=primary_world;q=env['quote']();assert env['seen']==[]
 assert q['capability_id']=='research-primary-brief'and q['route']=='approved-web-readonly'and q['retention_days']==2
 assert q['research_web_pins']==web.component_pins(web.load_profile())
 terms=q['data_handling_terms'].lower();assert 'not sent'in terms or 'no external'in terms
 assert q['limits']['max_searches']==1 and q['limits']['max_pages']==1


def test_primary_usable_report_publishes_exact_source_policy_and_settles_once(primary_world):
 env=primary_world;q=env['quote']();job=env['admit'](q);assert worker.run_once('research')
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
  assert row['state']=='partial'and row['charged_credits']==80 and row['released_credits']==0
  report=row['result']['report'];assert report['qualification']['synthetic_corpus']is False and report['qualification']['live_search']is False and report['qualification']['live_capture']is True
  assert report['claims']and all(c['text']in report['sources'][0]['passage']for c in report['claims'])
  assert report['sources'][0]['license']=='CC0-1.0 synthetic test fixture'and report['sources'][0]['retention_days']==2
  assert conn.execute('SELECT count(*)n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1
 assert set(env['seen'])=={'https://source-a.example.test/robots.txt','https://source-a.example.test/docs/solar'}
 assert not worker.run_once('research')


def test_primary_withdrawal_before_dispatch_refunds_without_any_fetch(primary_world):
 env=primary_world;q=env['quote']();job=env['admit'](q);raw=deepcopy(env['raw']);raw['version']='withdrawn-fixture';env['file'].write_text(json.dumps(raw))
 assert worker.run_once('research')
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
  assert row['state']=='failed'and row['charged_credits']==0 and row['released_credits']==80 and row['result']is None
 assert env['seen']==[]
