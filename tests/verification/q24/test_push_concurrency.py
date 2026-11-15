"""No-network PostgreSQL races for revocable notification registration/outbox."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime,timezone
import hashlib,secrets,threading,time
from uuid import uuid4
import pytest
from services.api import worker
from services.push.config import PushPolicy,PlatformPolicy
from services.push.crypto import TokenVault
from services.push.models import Registration,PushError,SendResult
from services.push.service import PushService
from services.push.store import PostgresStore


@pytest.fixture
def push(isolated):
    h=isolated;transport=[]
    class LocalTransport:
        def send(self,target,token,ttl):transport.append((target.payload(),token));return SendResult('sent')
    service=PushService(h.db,PostgresStore(),PushPolicy(True,True,{'android':PlatformPolicy(True,('com.tulshe.app',),'synthetic-private-transport','')}),TokenVault({'qa':b'q'*32},'qa'),{'android':LocalTransport()},jitter=lambda:0)
    request=Registration(str(uuid4()),secrets.token_urlsafe(32),str(uuid4()),secrets.token_urlsafe(32),1,'android','com.tulshe.app','synthetic-opaque-device-token-'+uuid4().hex,(h.workspace_id,),'granted','push-job-status-v1')
    session=hashlib.sha256(h.session['token'].encode()).hexdigest()
    return h,service,request,session,transport


def register(push,request=None):
    h,service,default,session,_=push
    with h.db() as conn:return service.register(conn,request or default,h.user_id,session)


def enqueue(push):
    h,service,_,_,_=push;job=h.queued();worker.execute(job)
    with h.db() as conn:assert service.enqueue_job_state(conn,job['id'],1,'completed')==1
    return job


def test_two_installations_racing_for_one_token_return_one_typed_conflict(push):
    h,service,request,session,_=push;both_read=threading.Event();guard=threading.Lock();arrivals=[0]
    class CoordinatedConnection:
        def __init__(self,conn):self.conn=conn
        def execute(self,query,params=None):
            cursor=self.conn.execute(query,params)
            if isinstance(query,str) and 'SELECT installation_id FROM push_installations' in query and 'token_hash=' in query:
                with guard:
                    arrivals[0]+=1
                    if arrivals[0]>=2:both_read.set()
                both_read.wait(.3)
            return cursor
    requests=[request,replace(request,installation_id=str(uuid4()),binding_id=str(uuid4()),device_secret=secrets.token_urlsafe(32),revocation_secret=secrets.token_urlsafe(32))]
    start=threading.Barrier(2)
    def attempt(item):
        start.wait(timeout=2)
        try:
            with h.db() as conn:return service.register(CoordinatedConnection(conn),item,h.user_id,session)
        except PushError as rejected:return rejected
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,requests))
    assert sum(isinstance(value,dict) for value in results)==1
    rejected=next(value for value in results if isinstance(value,PushError));assert rejected.code=='token_in_use' and rejected.status==409
    with h.db() as conn:assert conn.execute('SELECT count(*) n FROM push_installations WHERE enabled').fetchone()['n']==1


def test_invalid_token_ack_and_concurrent_revoke_follow_one_lock_order(push):
    h,service,request,_,_=push;register(push);enqueue(push)
    with h.db() as conn:target=service.store.claim(conn,str(uuid4()),datetime.now(timezone.utc),90)
    ready=threading.Event();backend=[]
    def finish():
        with h.db() as conn:
            backend.append(conn.execute('SELECT pg_backend_pid() pid').fetchone()['pid']);ready.set()
            service.store.finish(conn,target,SendResult('invalid_token','UNREGISTERED'),datetime.now(timezone.utc),8,1)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with h.db() as conn:
            conn.execute("SET LOCAL lock_timeout='800ms'")
            conn.execute('SELECT installation_id FROM push_installations WHERE installation_id=%s FOR UPDATE',(request.installation_id,))
            pending=pool.submit(finish);assert ready.wait(2)
            deadline=time.monotonic()+2;blocked=[]
            while time.monotonic()<deadline:
                blocked=conn.execute('SELECT pg_blocking_pids(%s) ids',(backend[0],)).fetchone()['ids']
                if blocked:break
                time.sleep(.01)
            assert blocked,'The invalid-token acknowledgement never reached the held installation'
            service.revoke(conn,request.installation_id,request.binding_id,request.revocation_secret,2)
        pending.result(timeout=3)
    with h.db() as conn:
        assert conn.execute('SELECT enabled FROM push_installations').fetchone()['enabled'] is False
        assert conn.execute('SELECT status FROM push_deliveries').fetchone()['status']=='cancelled'


def test_uppercase_native_uuid_context_roundtrips_and_private_payload_is_minimal(push):
    h,service,request,_,transport=push
    upper=replace(request,installation_id=request.installation_id.upper(),binding_id=request.binding_id.upper())
    saved=register(push,upper);assert saved['installation_id']==request.installation_id
    enqueue(push);assert service.dispatch_once()=='disabled' and transport==[]
    assert service.dispatch_once(allow_network=True)=='sent'
    payload,token=transport[0]
    assert token==request.token and set(payload)=={'version','event_id','installation_id','binding_id','job_id','workspace_id','state'}
    assert payload['installation_id']==request.installation_id and payload['binding_id']==request.binding_id
    with h.db() as conn:
        row=conn.execute('SELECT encrypted_token,device_secret_hash,revocation_secret_hash FROM push_installations').fetchone()
        assert request.token not in str(row) and request.device_secret not in str(row) and request.revocation_secret not in str(row)


def test_session_revocation_cancels_queued_notice_without_any_transport(push):
    h,service,request,session,transport=push;register(push);enqueue(push)
    with h.db() as conn:conn.execute('UPDATE sessions SET revoked_at=now() WHERE token_hash=%s',(session,))
    assert service.dispatch_once(allow_network=True) in {'idle','cancelled'} and transport==[]
    with h.db() as conn:assert conn.execute('SELECT status FROM push_deliveries').fetchone()['status']=='cancelled'


def test_late_old_binding_revocation_cannot_disable_a_rebound_account(push):
    h,service,request,_,transport=push;register(push);enqueue(push)
    user,workspace,headers=h.new_actor();session=hashlib.sha256(headers['Authorization'].split(' ',1)[1].encode()).hexdigest()
    rebound=replace(request,client_revision=3,binding_id=str(uuid4()),revocation_secret=secrets.token_urlsafe(32),workspace_ids=(workspace,))
    with h.db() as conn:service.register(conn,rebound,user,session)
    with h.db() as conn:service.revoke(conn,request.installation_id,request.binding_id,request.revocation_secret,999)
    with h.db() as conn:
        row=conn.execute('SELECT user_id,enabled,client_revision FROM push_installations').fetchone()
        assert row=={'user_id':user,'enabled':True,'client_revision':3}
        assert conn.execute('SELECT status FROM push_deliveries').fetchone()['status']=='cancelled'
    assert service.dispatch_once(allow_network=True)=='idle' and transport==[]
