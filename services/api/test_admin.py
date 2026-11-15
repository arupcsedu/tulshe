"""Actual PostgreSQL checks for the browser staff boundary and durable actions."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from .test_operations import environment
from . import admin,db,identity

@pytest.fixture
def browser(environment,monkeypatch):
    env=environment;env['client'].app.include_router(admin.router)
    monkeypatch.setattr(admin,'training_snapshot',lambda:{'available':True,'local_only':True,'production_eligible':False,'releases':[]})
    monkeypatch.setattr(admin,'cache_snapshot',lambda:{'configured':False,'profiles':[]})
    return env

def test_staff_browser_has_no_service_key_and_ordinary_user_cannot_escalate(browser):
    c=browser['client'];h=browser['headers']
    assert c.get('/v1/admin/overview').status_code==401
    assert c.get('/v1/admin/overview',headers=h()).status_code==403
    response=c.get('/v1/admin/overview',headers=h('operator'))
    assert response.status_code==200,response.text
    for secret in ['synthetic-operations-service-key',browser['sessions']['operator']['token']]:assert secret not in response.text
    body={'scope':'capability','resource_id':'text-standard','paused':True,'reason_code':'maintenance'}
    assert c.put('/v1/admin/controls',headers=h('operator'),json=body).status_code==200
    assert c.put('/internal/operations/controls',headers=h('operator'),json=body).status_code==401
    with db.transaction() as conn:conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
    assert c.get('/v1/admin/overview',headers=h('operator')).status_code==403

def test_staff_cookie_mutation_checks_csrf_and_fresh_stepup(browser):
    c=browser['client'];session=browser['sessions']['operator'];c.cookies.set('tulshe_session',session['token'])
    value={'kind':'training.verify','parameters':{}}
    assert c.post('/v1/admin/actions',json=value,headers={'Idempotency-Key':'first'}).status_code==403
    headers={'X-CSRF-Token':session['csrf_token'],'Idempotency-Key':'first'}
    assert c.post('/v1/admin/actions',json=value,headers=headers).status_code==202
    with db.transaction() as conn:conn.execute('UPDATE session_stepups SET expires_at=now() WHERE token_hash=%s',(identity.token_hash(session['token']),))
    assert c.get('/v1/admin/overview').status_code==403

def test_action_replay_conflict_cancel_and_invalid_parameters(browser):
    c=browser['client'];h={**browser['headers']('operator'),'Idempotency-Key':'stable'}
    body={'kind':'training.verify','parameters':{}}
    first=c.post('/v1/admin/actions',json=body,headers=h)
    assert first.status_code==202,first.text
    assert c.post('/v1/admin/actions',json=body,headers=h).json()['id']==first.json()['id']
    assert c.post('/v1/admin/actions',json={'kind':'registry.pause'},headers=h).status_code==409
    assert c.post('/v1/admin/actions',json={'kind':'training.register','parameters':{'source_action_id':123}},headers={**h,'Idempotency-Key':'invalid'}).status_code==422
    ident=first.json()['id'];assert c.post('/v1/admin/actions/'+ident+'/cancel',headers=h).json()['state']=='cancelled'
    assert c.post('/v1/admin/actions/'+ident+'/cancel',headers=h).json()['state']=='cancelled'
    assert admin.claim() is None

def test_controller_claim_is_serial_and_revoked_queued_action_is_never_dispatched(browser):
    c=browser['client'];h=browser['headers']('operator')
    for key in ['one','two']:assert c.post('/v1/admin/actions',json={'kind':'training.verify'},headers={**h,'Idempotency-Key':key}).status_code==202
    with ThreadPoolExecutor(max_workers=2) as pool:claimed=list(pool.map(lambda _:admin.claim(),range(2)))
    assert sum(value is not None for value in claimed)==1
    with db.transaction() as conn:
        conn.execute("UPDATE admin_actions SET lease_until=now() WHERE state='running'")
        conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
    assert admin.claim() is None
    with db.transaction() as conn:
        rows=conn.execute('SELECT state,error_code FROM admin_actions').fetchall()
    assert {row['error_code'] for row in rows}=={'interrupted_unknown','authorization_changed'}

def test_local_billing_events_apply_one_canonical_credit_grant_and_reject_live_channel(browser):
    c=browser['client'];h=browser['headers']('operator')
    with db.transaction() as conn:
        conn.execute("INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,credits,amount_minor,receipt_hash) VALUES('purchase_test','workspaceA','owner','fixture','pack_1000','pending',0,1000,'synthetic')")
    event={'event_id':'event_one','transaction_id':'purchase_test','version':1,'state':'verified'}
    response=c.post('/v1/admin/billing/events',json=event,headers=h)
    assert response.status_code==200,response.text
    assert response.json()['local_only'] and response.json()['vendor_verified'] is False
    assert c.post('/v1/admin/billing/events',json=event,headers=h).json()['duplicate'] is True
    event.update(event_id='event_two',version=2,state='refunded')
    assert c.post('/v1/admin/billing/events',json=event,headers=h).json()['purchase']['status']=='refunded'
    purchases=c.get('/v1/admin/billing/purchases?workspace_id=workspaceA',headers=h).json()
    assert purchases['items'][0]['version']==2
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM credit_lots WHERE origin='purchase:purchase_test'").fetchone()['n']==1
        conn.execute("UPDATE purchases SET channel='stripe' WHERE transaction_id='purchase_test'")
    assert c.post('/v1/admin/billing/events',json=event,headers=h).status_code==404

def test_staff_cache_snapshot_reads_actual_controller_status(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_TEXT_CACHE_ROOT',str(tmp_path/'cache'))
    result=admin.cache_snapshot()
    assert result=={'configured':True,'profiles':[]}

def test_cache_reason_limit_rejected_before_queue(browser):
    c=browser['client'];headers={**browser['headers']('operator'),'Idempotency-Key':'cache-reason-limit'}
    response=c.post('/v1/admin/actions',json={'kind':'cache.invalidate','parameters':{'workspace_id':'workspaceA','reason':'a'*65}},headers=headers)
    assert response.status_code==422
    with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==0
