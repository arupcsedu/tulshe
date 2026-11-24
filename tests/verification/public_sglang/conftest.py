"""Actual ASGI/PG/control-plane with private tokenizer/engine mock transports."""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import threading

from fastapi.testclient import TestClient
import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from .fixtures import configuration,tokens,chunks,CAPABILITY,SECRET,DECOY_SECRET


@pytest.fixture
def studio(tmp_path,monkeypatch):
    base=os.getenv('TULSHE_VERIFY_DATABASE_URL')
    if not base:pytest.skip('An explicit disposable PostgreSQL verification DSN is required.')
    schema='qa_public_sg_'+uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    from services.api import config,db,billing
    assert config.ROOT==Path(__file__).resolve().parents[3]
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data');monkeypatch.setattr(config,'PROFILE','cpu-dev')
    flags={'TULSHE_SGLANG_TEXT_ENABLED':'1','TULSHE_GPU_PROFILE':'two-a100','TULSHE_OBJECT_ENCRYPTION':'0',
        'TULSHE_SAFETY_MODE':'development','TULSHE_WRITER_FENCE_REQUIRED':'0','CUDA_VISIBLE_DEVICES':'','NVIDIA_VISIBLE_DEVICES':'void',
        'TULSHE_TEXT_ATTEMPT_DB':str(tmp_path/'attempts.sqlite')}
    for name in ['TEXT','FIXED_JSON_FIXTURE','IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:flags['TULSHE_'+name+'_ENABLED']='0'
    for key,value in flags.items():monkeypatch.setenv(key,value)
    threads=[];clients=[]
    h=SimpleNamespace(cfg=configuration(),override=None,mode='valid',health=True,release=threading.Event(),started=threading.Event(),
        calls={'config':[],'token':[],'health':[],'tokenizer':[],'engine':[],'forbidden':[],'closed':[]},db=db,config=config,schema=schema,threads=threads)
    h.release.set()
    try:
        db.migrate()
        with db.transaction() as conn:
            for user,workspace in [('sg_owner','sg_alpha'),('sg_foreign','sg_beta')]:
                conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,'SG independent fixture',true)",(user,user+'@example.test'))
                conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'SG independent fixture','creator')",(workspace,))
                conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
                billing.grant(conn,workspace,'allowance',1000,'sg-independent-'+workspace)
        from services.api.main import app
        h.app=app;h.client=TestClient(app);clients.append(h.client)
        login=h.client.post('/v1/auth/dev-session',json={'user_id':'sg_owner'});assert login.status_code==200
        h.client.headers.update({'Authorization':'Bearer '+login.json()['token'],'X-Workspace-ID':'sg_alpha'})
        h.project=h.client.post('/v1/projects',json={'name':'Independent SG project'}).json()['id']
        from services.workers import text_registry
        def configured(profile='interactive'):
            h.calls['config'].append(profile)
            if profile=='research':return deepcopy(h.cfg)
            return {**deepcopy(h.cfg),'model_id':'interactive-decoy','base_url':'http://127.0.0.1:18433','tokenizer_base_url':'http://127.0.0.1:18433'}
        def token(profile='interactive'):
            h.calls['token'].append(profile);return SECRET if profile=='research' else DECOY_SECRET
        monkeypatch.setattr(text_registry,'configuration',configured);monkeypatch.setattr(text_registry,'token',token)
        original_client=httpx.Client;original_async=httpx.AsyncClient
        def request(request):
            if request.url.port not in {18431,18432}:
                h.calls['forbidden'].append(str(request.url));raise AssertionError('Unexpected external/interactive/retrieval call.')
            assert request.headers.get('authorization')=='Bearer '+SECRET
            if request.url.path in {'/health','/v1/models'}:
                h.calls['health'].append(request.url.path)
                return httpx.Response(200 if h.health else 503,json={'data':[{'id':h.cfg['model_id']}]})
            value=json.loads(request.content)
            if request.url.path=='/tokenize':
                h.calls['tokenizer'].append(value);assert value['model']==h.cfg['model_id']
                ids=tokens(value['messages'],override=h.override)
                return httpx.Response(200,json={'tokens':ids,'count':len(ids),'max_model_len':h.cfg['context_window']})
            if request.url.path=='/tokenize/fixed-json':
                from services.workers import fixed_json
                fixed_json.validate_tokenizer_request(value['request'],h.cfg,value['output_profile'])
                h.calls['tokenizer'].append(value)
                ids=tokens(value['request']['messages'],body=value['request'],override=h.override)
                return httpx.Response(200,json={'tokens':ids,'count':len(ids),'max_model_len':h.cfg['context_window'],
                    'request_sha256':fixed_json.digest(value['request']),'output_profile':value['output_profile']})
            h.calls['forbidden'].append(str(request.url));raise AssertionError('Unapproved private request.')
        class Stream(httpx.AsyncByteStream):
            def __init__(self,body):self.body=body;self.mode=h.mode;self.override=h.override
            async def __aiter__(self):
                frames=chunks(self.body,invalid=self.mode=='invalid',truncated=self.mode=='truncated',override=self.override)
                try:
                    yield frames[0];h.started.set()
                    while not h.release.is_set():await asyncio.sleep(.01)
                    for frame in frames[1:]:yield frame
                finally:h.calls['closed'].append(True)
        def engine(request):
            assert request.url.port==18431 and request.url.path=='/v1/chat/completions'
            assert request.headers.get('authorization')=='Bearer '+SECRET
            body=json.loads(request.content);assert body['model']==h.cfg['model_id']
            h.calls['engine'].append(body)
            return httpx.Response(200,stream=Stream(body),headers={'content-type':'text/event-stream'})
        def client(*args,**kwargs):
            assert kwargs.pop('transport',None) is None
            return original_client(*args,**kwargs,transport=httpx.MockTransport(request))
        monkeypatch.setattr(httpx,'Client',client)
        monkeypatch.setattr(httpx,'AsyncClient',lambda *args,**kwargs:original_async(*args,**kwargs,transport=httpx.MockTransport(engine)))
        yield h
    finally:
        h.release.set()
        for thread in threads:thread.join(timeout=10);assert not thread.is_alive()
        for client in clients:client.close()
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
