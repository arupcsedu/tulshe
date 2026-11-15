"""Owned P5 integration tests in a disposable PostgreSQL schema."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from pathlib import Path
import secrets
import httpx,psycopg,pytest
from psycopg import sql
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from . import config,crypto,db,identity,operations,safety
from .safety import Decision

@pytest.fixture
def environment(tmp_path,monkeypatch):
    original=config.DATABASE_URL;schema='ops_test_'+secrets.token_hex(8)
    with psycopg.connect(original,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    dsn=psycopg.conninfo.make_conninfo(original,options='-csearch_path='+schema)
    monkeypatch.setattr(config,'DATABASE_URL',dsn);monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(tmp_path/'keys'));crypto.create_keyring(tmp_path/'keys')
    monkeypatch.setenv('TULSHE_OPERATIONS_TOKEN_FILE',str(tmp_path/'ops.token'));(tmp_path/'ops.token').write_text('synthetic-operations-service-key-32-characters')
    monkeypatch.setenv('TULSHE_SAFETY_MODE','required');monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','policy-v1');monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','scanner-v1')
    monkeypatch.setenv('TULSHE_SAFETY_URL','http://safety-worker');monkeypatch.setenv('TULSHE_SAFETY_TOKEN_FILE',str(tmp_path/'scan.token'));(tmp_path/'scan.token').write_text('synthetic-scanner-service-key-32-characters')
    db.migrate()
    with db.transaction() as conn:
        for user,staff in [('operator',True),('owner',False),('other',False)]:conn.execute('INSERT INTO users(id,email,name,is_staff) VALUES(%s,%s,%s,%s)',(user,user+'@example.test',user,staff))
        for workspace,user in [('workspaceA','owner'),('workspaceB','other')]:
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'creator')",(workspace,workspace));conn.execute("INSERT INTO memberships VALUES(%s,%s,'owner',NULL)",(workspace,user))
        sessions={user:identity.create_session(conn,user) for user in ('operator','owner','other')}
        for value in sessions.values():conn.execute("INSERT INTO session_stepups VALUES(%s,now()+interval '5 minutes','fixture')",(identity.token_hash(value['token']),))
    app=FastAPI();app.include_router(operations.router);app.include_router(safety.router)
    client=TestClient(app)
    def headers(user='owner',workspace='workspaceA',private=False):
        result={'Authorization':'Bearer '+sessions[user]['token'],'X-Workspace-ID':workspace}
        if private:result['X-Operations-Token']='synthetic-operations-service-key-32-characters'
        return result
    yield {'client':client,'headers':headers,'sessions':sessions,'tmp':tmp_path,'monkeypatch':monkeypatch}
    safety.set_resolution_handler(None);client.close()
    with psycopg.connect(original,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

def test_ops_private_auth_role_stepup_and_route_specific_quarantine(environment):
    env=environment;client=env['client'];headers=env['headers'];body={'scope':'capability','resource_id':'text-standard','paused':True,'reason_code':'maintenance'}
    assert client.get('/internal/operations/metrics').status_code==401
    assert client.put('/internal/operations/controls',headers=headers(private=True),json=body).status_code==403
    assert client.put('/internal/operations/controls',headers=headers('operator',private=True),json=body).status_code==200
    from .catalog import capabilities
    with db.transaction() as conn:
        feed=operations.filter_capabilities(conn,capabilities('creator'));rows={cap['id']:cap for cap in feed['capabilities']}
        assert rows['text-standard']['available'] is False and rows['song-standard']['available'] is True
        operations.assert_route(conn,rows['text-standard'],accepted=True)
    body.update(unsafe=True,expires_minutes=None,reason_code='safety')
    assert client.put('/internal/operations/controls',headers=headers('operator',private=True),json=body).status_code==200
    with db.transaction() as conn,pytest.raises(HTTPException):operations.assert_route(conn,{'capability_id':'text-standard'},accepted=True)
    with db.transaction() as conn:conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
    assert client.put('/internal/operations/controls',headers=headers('operator',private=True),json=body).status_code==403

def test_ops_metrics_and_readiness_never_expose_tenant_ids_or_wallet_contents(environment):
    env=environment;response=env['client'].get('/internal/operations/metrics',headers=env['headers']('operator',private=True))
    assert response.status_code==200 and 'tulshe_wallet_projection_drift 0' in response.text
    for value in ('workspaceA','workspaceB','owner@example.test','synthetic-operations-service-key'):assert value not in response.text
    env['monkeypatch'].setattr(config,'PROFILE','staging')
    ready=operations.readiness();assert ready['ready'] is False and 'encryption_required' in ready['problems'] and 'database_tls_required' in ready['problems']

def test_safety_record_is_policy_bound_serialized_and_appeal_reasons_are_encrypted(environment):
    env=environment;body={'input':{'prompt':'Synthetic request'},'parameters':{}};cap={'id':'text-standard'}
    env['monkeypatch'].setattr(safety,'scan',lambda *a,**k:Decision('review','manual_review','policy-v1','scanner-v1',True))
    def check(_):
        with db.transaction() as conn:return safety.check_input(conn,'workspaceA',body,cap).case_id
    with ThreadPoolExecutor(max_workers=4) as pool:ids=list(pool.map(check,range(4)))
    assert len(set(ids))==1;ident=ids[0]
    client=env['client'];headers=env['headers']
    assert client.get('/v1/safety/cases/'+ident,headers=headers('other','workspaceB')).status_code==404
    response=client.post('/v1/safety/cases/'+ident+'/appeal',headers=headers(),json={'reason':'Please reconsider this synthetic safety decision.'})
    assert response.status_code==200 and response.json()['status']=='appealed'
    with db.transaction() as conn:
        event=conn.execute("SELECT * FROM safety_case_events WHERE case_id=%s AND action='appeal.created'",(ident,)).fetchone()
        assert 'reconsider' not in json.dumps(event['reason_ciphertext'])
        assert crypto.open_json(event['reason_ciphertext'],context='safety-case:'+ident)['reason'].startswith('Please reconsider')
    resolution={'decision':'allow','reason':'Approved after an independent synthetic evidence review.','evidence_id':'fixture-review-1'}
    approved=client.post('/internal/operations/safety/'+ident+'/resolve',headers=headers('operator',private=True),json=resolution)
    assert approved.status_code==200 and approved.json()['status']=='released'
    env['monkeypatch'].setattr(safety,'scan',lambda *a,**k:(_ for _ in ()).throw(AssertionError('approved current policy should be cached')))
    with db.transaction() as conn:assert safety.check_input(conn,'workspaceA',body,cap).status=='allow'
    env['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','policy-v2');env['monkeypatch'].setenv('TULSHE_SAFETY_SCANNER_RELEASE','scanner-v2')
    env['monkeypatch'].setattr(safety,'scan',lambda *a,**k:Decision('review','manual_review','policy-v2','scanner-v2',True))
    with db.transaction() as conn:assert safety.check_input(conn,'workspaceA',body,cap).case_id!=ident

@pytest.mark.parametrize('result',[None,[],{'status':'allow','qualified':False},{'status':'allow','qualified':True,'policy_version':'wrong','scanner_release':'scanner-v1'},{'status':'invalid','qualified':True,'policy_version':'policy-v1','scanner_release':'scanner-v1'}])
def test_scanner_invalid_unqualified_or_changed_response_never_allows(environment,result):
    def response(request):
        assert request.url.host=='safety-worker'
        return httpx.Response(200,json=result)
    decision=safety.scan('a'*64,workspace_id='workspaceA',phase='input',text='Synthetic request',_transport=httpx.MockTransport(response))
    assert decision.status=='review' and decision.qualified is False

def test_pinned_scanner_decision_and_private_url_policy(environment):
    def response(request):
        envelope=json.loads(request.content);assert envelope['text']=='Synthetic request'
        assert request.headers['authorization'].startswith('Bearer synthetic-scanner')
        return httpx.Response(200,json={'subject_digest':'a'*64,'policy_version':'policy-v1','scanner_release':'scanner-v1','qualified':True,'status':'allow','reason_code':'allowed'})
    decision=safety.scan('a'*64,workspace_id='workspaceA',phase='input',text='Synthetic request',_transport=httpx.MockTransport(response));assert decision.status=='allow' and decision.qualified
    environment['monkeypatch'].setenv('TULSHE_SAFETY_URL','https://unapproved.example')
    decision=safety.scan('a'*64,workspace_id='workspaceA',phase='input',text='Synthetic request',_transport=httpx.MockTransport(lambda request:(_ for _ in ()).throw(AssertionError('no egress'))));assert decision.status=='review'

def test_upload_review_resolution_and_expiry_invoke_publication_callback(environment):
    env=environment;calls=[]
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('projectA','workspaceA','Synthetic')")
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at) VALUES('assetA','workspaceA','projectA','scanning','synthetic.txt','text/plain',1,%s,'workspaceA/assetA',now()+interval '1 day')",('a'*64,))
        decision=safety.record(conn,Decision('review','manual_review','policy-v1','scanner-v1',True),workspace_id='workspaceA',phase='upload',subject_digest='a'*64,asset_id='assetA')
    safety.set_resolution_handler(lambda conn,case,value:calls.append((case['asset_id'],value['status'])))
    response=env['client'].post('/internal/operations/safety/'+decision.case_id+'/resolve',headers=env['headers']('operator',private=True),json={'decision':'allow','reason':'Reviewed the exact synthetic file bytes.','evidence_id':'upload-review-1'})
    assert response.status_code==200 and calls==[('assetA','allow')]
    with db.transaction() as conn:
        second=safety.record(conn,Decision('review','manual_review','policy-v2','scanner-v2',True),workspace_id='workspaceA',phase='upload',subject_digest='b'*64,asset_id='assetA')
        conn.execute("UPDATE safety_cases SET expires_at=now()-interval '1 second' WHERE id=%s",(second.case_id,))
        assert safety.expire_cases(conn)==1
    assert calls[-1]==('assetA','expired')

def test_new_stricter_scanner_decision_cannot_reuse_an_old_allow(environment):
    with db.transaction() as conn:
        first=safety.record(conn,Decision('allow','allowed','policy-v1','scanner-v1',True),workspace_id='workspaceA',phase='input',subject_digest='d'*64)
        second=safety.record(conn,Decision('block','safety_block','policy-v1','scanner-v1',True),workspace_id='workspaceA',phase='input',subject_digest='d'*64)
    assert first.status=='allow' and second.status=='block' and first.case_id!=second.case_id
