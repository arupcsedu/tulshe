"""Browser callback failures retain one-use state and return safe app recovery."""
from datetime import timedelta
from fastapi import HTTPException
import pytest
from .test_operations import environment
from . import db,identity,oidc,config
from .main import oidc_callback,oidc_start

@pytest.fixture
def callback(environment):
    env=environment;env['client'].app.add_api_route('/v1/auth/oidc/callback',oidc_callback,methods=['GET'])
    state='synthetic-browser-state-with-at-least-32-characters'
    with db.transaction() as conn:conn.execute('INSERT INTO oidc_flows(state_hash,nonce,verifier,return_to,expires_at,purpose) VALUES(%s,%s,%s,%s,%s,%s)',(identity.token_hash(state),'nonce-value-at-least-16','a'*64,'/',db.now()+timedelta(minutes=1),'sign_in'))
    env['client'].cookies.set('tulshe_oidc_state',state)
    return env,state

def test_provider_cancellation_returns_editable_app_and_consumes_state(callback):
    env,state=callback;c=env['client']
    response=c.get('/v1/auth/oidc/callback',params={'state':state,'error':'access_denied'},follow_redirects=False)
    assert response.status_code==307 and response.headers['location']==config.WEB_ORIGIN+'/?auth_error=sign_in_interrupted'
    assert 'tulshe_session=' not in response.headers.get('set-cookie','')
    c.cookies.set('tulshe_oidc_state',state)
    assert c.get('/v1/auth/oidc/callback',params={'state':state,'error':'access_denied'},follow_redirects=False).status_code==401

def test_known_exchange_failure_returns_fixed_recovery_code_without_creating_session(callback,monkeypatch):
    env,state=callback;c=env['client']
    class Provider:
        def __init__(self):self.http=self
        def close(self):pass
        def exchange(self,body):raise HTTPException(403,{'code':'strong_authentication_required','message':'Synthetic MFA requirement'})
    monkeypatch.setattr(oidc,'configured',Provider)
    with db.transaction() as conn:before=conn.execute('SELECT count(*) n FROM sessions').fetchone()['n']
    response=c.get('/v1/auth/oidc/callback',params={'state':state,'code':'synthetic-exchange-code'},follow_redirects=False)
    assert response.status_code==307 and response.headers['location']==config.WEB_ORIGIN+'/?auth_error=strong_authentication_required'
    with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM sessions').fetchone()['n']==before

def test_invalid_state_never_redirects_even_with_provider_error(callback):
    env,_=callback
    response=env['client'].get('/v1/auth/oidc/callback',params={'state':'forged-state','error':'access_denied'},follow_redirects=False)
    assert response.status_code==401 and 'location' not in response.headers

def test_expired_link_verification_returns_app_without_starting_provider_flow(environment,monkeypatch):
    env=environment;c=env['client'];c.app.add_api_route('/v1/auth/oidc/start',oidc_start,methods=['GET'])
    class Provider:
        issuer='https://issuer.example.test'
        clients={'web':['http://localhost:5173/callback']}
        def __init__(self):self.http=self
        def close(self):pass
    monkeypatch.setattr(oidc,'configured',Provider)
    monkeypatch.setenv('OIDC_WEB_CLIENT_ID','web');monkeypatch.setenv('OIDC_WEB_REDIRECT_URI','http://localhost:5173/callback');monkeypatch.setenv('OIDC_AUTHORIZATION_ENDPOINT','https://issuer.example.test/auth')
    with db.transaction() as conn:conn.execute("DELETE FROM session_stepups WHERE token_hash=%s",(identity.token_hash(env['sessions']['owner']['token']),))
    response=c.get('/v1/auth/oidc/start?purpose=link',headers=env['headers'](),follow_redirects=False)
    assert response.status_code==307 and response.headers['location']==config.WEB_ORIGIN+'/?auth_error=step_up_required'
    with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM oidc_flows').fetchone()['n']==0
