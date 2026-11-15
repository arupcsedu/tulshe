"""Isolated-schema recovery checks. No public app data or provider network calls."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
import os
import secrets
import uuid
import pytest
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from services.push.config import PushPolicy,PlatformPolicy
from services.push.crypto import TokenVault
from services.push.models import Registration,PushError,SendResult
from services.push.service import PushService
from services.push.store import PostgresStore

class Clock:
    def __init__(self):self.value=datetime.now(timezone.utc)+timedelta(seconds=2)
    def __call__(self):return self.value
    def advance(self,seconds):self.value+=timedelta(seconds=seconds)

class Transport:
    def __init__(self,results=None):self.results=list(results or [SendResult('sent')]);self.payloads=[]
    def send(self,target,token,ttl):
        self.payloads.append((target.payload(),token));return self.results.pop(0) if self.results else SendResult('sent')

@pytest.fixture
def sandbox():
    dsn=os.getenv('PUSH_TEST_DATABASE_URL')
    if not dsn:pytest.skip('Set PUSH_TEST_DATABASE_URL to a disposable PostgreSQL database for isolated-schema checks.')
    schema='push_test_'+uuid.uuid4().hex
    with psycopg.connect(dsn) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    @contextmanager
    def transaction():
        with psycopg.connect(dsn,row_factory=dict_row) as conn:
            conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
            with conn.transaction():yield conn
    clock=Clock()
    try:
        with transaction() as conn:
            conn.execute('CREATE TABLE users(id text primary key,deleted_at timestamptz);CREATE TABLE workspaces(id text primary key);CREATE TABLE sessions(token_hash text primary key,user_id text references users(id),revoked_at timestamptz,expires_at timestamptz);CREATE TABLE memberships(user_id text references users(id),workspace_id text references workspaces(id),primary key(user_id,workspace_id));CREATE TABLE projects(id text primary key,archived boolean default false);CREATE TABLE jobs(id text primary key,user_id text,workspace_id text,project_id text,state text)')
            conn.execute(Path('services/api/migrations/030_push.sql').read_text())
            conn.execute("INSERT INTO users(id) VALUES('alice'),('bob');INSERT INTO workspaces VALUES('alpha'),('beta');INSERT INTO memberships VALUES('alice','alpha'),('bob','beta');INSERT INTO projects(id) VALUES('project_alpha'),('project_beta');INSERT INTO jobs VALUES('job_alpha','alice','alpha','project_alpha','completed'),('job_beta','bob','beta','project_beta','completed')")
            conn.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES('session_alice','alice',%s),('session_bob','bob',%s)",(clock()+timedelta(hours=12),clock()+timedelta(hours=12)))
        policy=PushPolicy(True,True,{'android':PlatformPolicy(True,('com.tulshe.app',),'registered-project','')})
        transport=Transport();service=PushService(transaction,PostgresStore(),policy,TokenVault({'test':b'k'*32},'test'),{'android':transport},clock=clock,jitter=lambda:0)
        request=Registration(str(uuid.uuid4()),secrets.token_urlsafe(32),str(uuid.uuid4()),secrets.token_urlsafe(32),1,'android','com.tulshe.app','opaque-fcm-device-token-not-logged',('alpha',),'granted','push-job-status-v1')
        yield service,transaction,request,transport,clock
    finally:
        with psycopg.connect(dsn) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

def register(service,transaction,request,user='alice',session='session_alice'):
    with transaction() as conn:return service.register(conn,request,user,session)

def enqueue(service,transaction,job='job_alpha',state='completed',seq=1):
    with transaction() as conn:return service.enqueue_job_state(conn,job,seq,state)

def row(transaction,query='SELECT * FROM push_deliveries'):
    with transaction() as conn:return conn.execute(query).fetchone()

def test_registration_encrypts_tokens_and_is_idempotent(sandbox):
    service,transaction,request,transport,clock=sandbox
    first=register(service,transaction,request);second=register(service,transaction,request)
    assert first==second and 'token' not in first and 'secret' not in repr(request)
    saved=row(transaction,'SELECT * FROM push_installations')
    assert request.token not in saved['encrypted_token'] and request.device_secret not in json.dumps(first)
    assert service.vault.open(saved['encrypted_token'],request.installation_id+':android:com.tulshe.app')==request.token

def test_wrong_device_secret_and_foreign_workspace_fail_closed(sandbox):
    service,transaction,request,*_=sandbox;register(service,transaction,request)
    with pytest.raises(PushError,match='installation'):
        register(service,transaction,replace(request,device_secret=secrets.token_urlsafe(32),client_revision=2))
    with pytest.raises(PushError) as error:register(service,transaction,replace(request,workspace_ids=('beta',),client_revision=2))
    assert error.value.code=='workspace_access_removed'

def test_revision_fences_late_registration_and_old_revocation(sandbox):
    service,transaction,request,*_=sandbox;register(service,transaction,request)
    with transaction() as conn:service.revoke(conn,request.installation_id,request.binding_id,request.revocation_secret,2)
    with pytest.raises(PushError) as error:register(service,transaction,request)
    assert error.value.code=='stale_push_intent'
    fresh=replace(request,client_revision=3,binding_id=str(uuid.uuid4()),revocation_secret=secrets.token_urlsafe(32))
    register(service,transaction,fresh)
    with transaction() as conn:service.revoke(conn,request.installation_id,request.binding_id,request.revocation_secret,99)
    assert row(transaction,'SELECT enabled FROM push_installations')['enabled']

def test_only_owner_is_notified_once_and_payload_has_no_private_content(sandbox):
    service,transaction,request,transport,clock=sandbox;register(service,transaction,request)
    assert enqueue(service,transaction)==1 and enqueue(service,transaction)==0
    assert enqueue(service,transaction,'job_beta')==0
    assert service.dispatch_once(allow_network=True)=='sent'
    payload=transport.payloads[0][0]
    assert set(payload)=={'version','event_id','installation_id','binding_id','job_id','workspace_id','state'}
    assert 'alice' not in json.dumps(payload) and 'prompt' not in json.dumps(payload) and 'url' not in json.dumps(payload)
    assert row(transaction)['status']=='sent'

def test_disabled_dispatch_never_claims_or_calls_transport(sandbox):
    service,transaction,request,transport,*_=sandbox;register(service,transaction,request);enqueue(service,transaction)
    assert service.dispatch_once()=='disabled' and not transport.payloads
    assert row(transaction)['attempts']==0

def test_revoked_session_is_rechecked_even_without_logout_hook(sandbox):
    service,transaction,request,transport,clock=sandbox;register(service,transaction,request);enqueue(service,transaction)
    with transaction() as conn:conn.execute("UPDATE sessions SET revoked_at=%s WHERE token_hash='session_alice'",(clock(),))
    assert service.dispatch_once(allow_network=True)=='idle' and not transport.payloads
    assert row(transaction)['status']=='cancelled'
    with pytest.raises(PushError):register(service,transaction,replace(request,client_revision=2))

def test_membership_removal_is_rechecked_before_send(sandbox):
    service,transaction,request,transport,*_=sandbox;register(service,transaction,request);enqueue(service,transaction)
    with transaction() as conn:conn.execute("DELETE FROM memberships WHERE user_id='alice'")
    service.dispatch_once(allow_network=True)
    assert not transport.payloads and row(transaction)['status']=='cancelled'

def test_crashed_lease_recovers_same_event_after_expiry(sandbox):
    service,transaction,request,transport,clock=sandbox;register(service,transaction,request);enqueue(service,transaction)
    with transaction() as conn:leased=service.store.claim(conn,str(uuid.uuid4()),clock(),90)
    transport.send(leased,request.token,3600)  # provider accepted; worker dies before durable acknowledgement
    assert service.dispatch_once(allow_network=True)=='idle'
    clock.advance(91);assert service.dispatch_once(allow_network=True)=='sent'
    assert transport.payloads[0][0]['event_id']==transport.payloads[1][0]['event_id']
    assert row(transaction)['attempts']==2

def test_retry_after_and_attempt_bound_are_durable(sandbox):
    service,transaction,request,transport,clock=sandbox;register(service,transaction,request);enqueue(service,transaction)
    transport.results=[SendResult('retry','UNAVAILABLE',60),SendResult('sent')]
    assert service.dispatch_once(allow_network=True)=='retry'
    assert service.dispatch_once(allow_network=True)=='idle'
    clock.advance(61);assert service.dispatch_once(allow_network=True)=='sent'
    assert row(transaction)['attempts']==2

def test_late_invalid_token_does_not_disable_rotated_token(sandbox):
    service,transaction,request,transport,clock=sandbox;register(service,transaction,request);enqueue(service,transaction)
    with transaction() as conn:target=service.store.claim(conn,str(uuid.uuid4()),clock(),90)
    register(service,transaction,replace(request,token='a-new-opaque-fcm-device-token',client_revision=2))
    with transaction() as conn:service.store.finish(conn,target,SendResult('invalid_token','UNREGISTERED'),clock(),8,1)
    assert row(transaction,'SELECT enabled,token_revision FROM push_installations')=={'enabled':True,'token_revision':2}

def test_account_rebind_cancels_old_queue_and_old_ticket_cannot_revoke_new_owner(sandbox):
    service,transaction,request,transport,clock=sandbox;register(service,transaction,request);enqueue(service,transaction)
    new=replace(request,binding_id=str(uuid.uuid4()),revocation_secret=secrets.token_urlsafe(32),client_revision=3,workspace_ids=('beta',))
    register(service,transaction,new,'bob','session_bob')
    assert row(transaction)['status']=='cancelled'
    with transaction() as conn:service.revoke(conn,request.installation_id,request.binding_id,request.revocation_secret,100)
    assert row(transaction,'SELECT user_id,enabled FROM push_installations')=={'user_id':'bob','enabled':True}
    assert enqueue(service,transaction,'job_beta')==1
    assert service.dispatch_once(allow_network=True)=='sent'
    assert transport.payloads[0][0]['workspace_id']=='beta'
