"""Actual isolated PG/API/worker/checkpoints/TextClient; private HTTP is synthetic."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import asyncio
import json
import os
import threading

from fastapi.testclient import TestClient
import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
import pytest
from .fixtures import *

ROOT=Path(__file__).resolve().parents[3]

@pytest.fixture(params=['vllm','sglang'])
def studio(request,tmp_path,monkeypatch):
    base=os.getenv('TULSHE_VERIFY_DATABASE_URL')
    if not base:pytest.skip('Explicit disposable local PG verification DSN required.')
    assert conninfo_to_dict(base).get('host') in {'localhost','127.0.0.1'}
    schema='qa_calculator_'+uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    from services.api import config,db,billing,crypto
    assert config.ROOT==ROOT
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data');monkeypatch.setattr(config,'PROFILE','cpu-dev')
    engine=request.param;sg=engine=='sglang'
    h=SimpleNamespace(engine=engine,cfg=configuration(engine),mode={},arguments=deepcopy(ARGUMENTS),answer=ANSWER,
        overrides={},output_usage={},transform=None,before_tokenize=None,after_checkpoint=None,threads=[],
        release={stage:threading.Event() for stage in (CALL,FINAL)},started={stage:threading.Event() for stage in (CALL,FINAL)},
        calls={'configuration':[],'credentials':[],'health':[],'tokenizer':[],'engine':[],'closed':[],'forbidden':[], 'checkpoints':[], 'deadlines':[]},
        runtime_profile='research' if sg else 'interactive',capability='text-qwen38-27b' if sg else 'text-qwen35-9b',
        queue='research' if sg else 'interactive',db=db,config=config,schema=schema,tmp=tmp_path,job=None)
    for event in h.release.values():event.set()
    clients=[]
    flags={'TULSHE_TEXT_ENABLED':'0' if sg else '1','TULSHE_SGLANG_TEXT_ENABLED':'1' if sg else '0','TULSHE_CALCULATOR_ENABLED':'1',
        'TULSHE_CALCULATOR_FIXTURE_ENABLED':'0','TULSHE_FIXED_JSON_FIXTURE_ENABLED':'0','TULSHE_GPU_PROFILE':'two-a100',
        'TULSHE_OBJECT_ENCRYPTION':'0','TULSHE_SAFETY_MODE':'development','TULSHE_WRITER_FENCE_REQUIRED':'0','TULSHE_DECODE_MODE':'disabled',
        'TULSHE_TEXT_ATTEMPT_DB':str(tmp_path/'attempts.sqlite'),'CUDA_VISIBLE_DEVICES':'','NVIDIA_VISIBLE_DEVICES':'void'}
    for feature in ['IMAGE','MEDIA','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE']:flags['TULSHE_'+feature+'_ENABLED']='0'
    for key,value in flags.items():monkeypatch.setenv(key,value)
    keyring=tmp_path/'keys.json';crypto.create_keyring(keyring);monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(keyring))
    try:
        db.migrate()
        with db.transaction() as conn:
            for user,workspace in [('calculator_owner','calculator_alpha'),('calculator_foreign','calculator_beta')]:
                conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,'Independent calculator fixture',true)",(user,user+'@example.test'))
                conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Independent calculator fixture','creator')",(workspace,))
                conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
                billing.grant(conn,workspace,'allowance',3000,'calculator-independent-'+workspace)
        from services.api.main import app
        h.client=TestClient(app);clients.append(h.client)
        login=h.client.post('/v1/auth/dev-session',json={'user_id':'calculator_owner'});assert login.status_code==200
        h.client.headers.update({'Authorization':'Bearer '+login.json()['token'],'X-Workspace-ID':'calculator_alpha'})
        h.project=h.client.post('/v1/projects',json={'name':'Independent durable calculator'}).json()['id']
        from services.workers import text_registry
        with text_registry._LOCK:text_registry._CACHE.update(at=0.0,value={},stamp=None)
        def configured(profile='interactive'):
            h.calls['configuration'].append(profile)
            return deepcopy(h.cfg) if profile==h.runtime_profile else {**deepcopy(h.cfg),'model_id':'forbidden-decoy','base_url':'http://127.0.0.1:18463','tokenizer_base_url':'http://127.0.0.1:18463'}
        def credential(profile='interactive'):
            h.calls['credentials'].append(profile);return SECRET if profile==h.runtime_profile else DECOY
        monkeypatch.setattr(text_registry,'configuration',configured);monkeypatch.setattr(text_registry,'token',credential)
        from services.api import calculator_checkpoints
        original_session=calculator_checkpoints.open_session
        def open_session(job):
            deadline,intent,result=original_session(job);h.job=job;h.calls['deadlines'].append(deadline)
            def committed(stage,request_hash,pins,value,usage):
                result(stage,request_hash,pins,value,usage)
                h.calls['checkpoints'].append({'stage':stage,'request_hash':request_hash,'value':deepcopy(value),'usage':deepcopy(usage)})
                if h.after_checkpoint:h.after_checkpoint(job,stage,request_hash,pins,value,usage)
            return deadline,intent,committed
        monkeypatch.setattr(calculator_checkpoints,'open_session',open_session)
        original_client=httpx.Client;original_async=httpx.AsyncClient
        def allowed(req):
            if req.url.host!='127.0.0.1' or req.url.port not in {18461,18462}:
                h.calls['forbidden'].append(str(req.url));raise AssertionError('Unexpected native/retrieval/provider HTTP call.')
            assert req.headers.get('authorization')=='Bearer '+SECRET
        def sync(req):
            allowed(req)
            if req.url.path in {'/health','/v1/models'}:
                h.calls['health'].append(req.url.path);return httpx.Response(200,json={'data':[{'id':h.cfg['model_id']}]})
            value=json.loads(req.content);h.calls['tokenizer'].append(value)
            assert req.url.path=='/tokenize/fixed-tool'
            body=value['request'];stage=stage_for(body)
            assert value['stage']==stage and value['tool_profile']==native_profile(h.cfg)
            options=parser_parameters(stage)
            assert all(body[key]==expected for key,expected in options.items())
            expected_receipt=receipt(h.arguments,native_profile(h.cfg)) if stage==FINAL else None
            assert body['messages']==messages(stage,body['messages'][1]['content'],expected_receipt)
            assert body['chat_template_kwargs']=={'enable_thinking':False}
            ids=token_ids(body,h.overrides)
            response={'tokens':ids,'count':len(ids),'max_model_len':h.cfg['context_window'],'request_sha256':digest(body),
                'tool_profile':deepcopy(value['tool_profile']),'stage':stage}
            if h.before_tokenize:h.before_tokenize(stage)
            if h.transform:h.transform(response)
            return httpx.Response(200,json=response)
        class Stream(httpx.AsyncByteStream):
            def __init__(self,body):self.body=body;self.stage=stage_for(body);self.parts=frames(body,arguments=h.arguments,answer=h.answer,mode=h.mode.get(self.stage,'valid'),overrides=h.overrides,output_usage=h.output_usage)
            async def __aiter__(self):
                try:
                    yield self.parts[0];h.started[self.stage].set()
                    while not h.release[self.stage].is_set():await asyncio.sleep(.01)
                    for part in self.parts[1:]:yield part
                finally:h.calls['closed'].append(self.stage)
        def async_handler(req):
            allowed(req);assert req.url.port==18461 and req.url.path=='/v1/chat/completions'
            body=json.loads(req.content);assert body['model']==h.cfg['model_id'];h.calls['engine'].append(body)
            return httpx.Response(200,stream=Stream(body),headers={'content-type':'text/event-stream'})
        def client(*args,**kwargs):
            assert kwargs.pop('transport',None) is None
            return original_client(*args,**kwargs,transport=httpx.MockTransport(sync))
        monkeypatch.setattr(httpx,'Client',client)
        monkeypatch.setattr(httpx,'AsyncClient',lambda *args,**kwargs:original_async(*args,**kwargs,transport=httpx.MockTransport(async_handler)))
        yield h
    finally:
        for event in h.release.values():event.set()
        try:
            for thread in h.threads:thread.join(timeout=12)
            assert not any(thread.is_alive() for thread in h.threads)
            assert not h.calls['forbidden'],'An unexpected private HTTP destination was attempted'
        finally:
            for client in clients:client.close()
            with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
