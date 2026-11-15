"""Independent staff controls on disposable PostgreSQL; no optimizer/registry I/O."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import pytest
from services.api.test_operations import environment
from services.api import admin,db,identity,operations,cache_lifecycle
from ml import pretrained_registry,launch_pretrained,experiment

@pytest.fixture
def staff(environment,monkeypatch,tmp_path):
    env=environment;env['client'].app.include_router(admin.router)
    monkeypatch.setattr(admin,'training_snapshot',lambda:{'local_only':True})
    monkeypatch.setattr(admin,'cache_snapshot',lambda:{'configured':False,'profiles':[]})
    monkeypatch.setattr(operations,'readiness',lambda:{'ready':True})
    state={'current':None,'previous':None,'canary':None,'warm':{},'paused':False};calls=[]
    registry=SimpleNamespace(root=tmp_path/'registry',state=lambda:state,pause=lambda value:calls.append(('pause',value)))
    monkeypatch.setattr(pretrained_registry,'configured',lambda:registry)
    class Cache:
        def invalidate(self,*args,**kwargs):return {'retired':0,'cell_ids':[]}
        async def process_pending(self,**kwargs):return []
        def status(self,*args,**kwargs):return []
    monkeypatch.setattr(cache_lifecycle,'store',lambda:Cache())
    env.update(registry=registry,registry_state=state,registry_calls=calls);return env

def post(staff,kind,key='independent',parameters=None):
    return staff['client'].post('/v1/admin/actions',headers={**staff['headers']('operator'),'Idempotency-Key':key},json={'kind':kind,'parameters':parameters or {}})

def test_concurrent_replay_queues_one_action_and_changed_input_conflicts(staff):
    with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:post(staff,'training.verify'),range(4)))
    assert {row.status_code for row in rows}=={202} and len({row.json()['id'] for row in rows})==1
    assert post(staff,'registry.pause').status_code==409
    with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==1

def test_service_header_cannot_escalate_user_or_expired_stepup(staff):
    client=staff['client'];body={'kind':'training.verify'}
    spoof={**staff['headers']('owner',private=True),'X-Staff-Bff-Authorized':'true','Idempotency-Key':'spoof'}
    assert client.post('/v1/admin/actions',headers=spoof,json=body).status_code==403
    with db.transaction() as conn:conn.execute('UPDATE session_stepups SET expires_at=now() WHERE token_hash=%s',(identity.token_hash(staff['sessions']['operator']['token']),))
    assert post(staff,'training.verify').status_code==403
    with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==0

def test_revoked_queued_action_cannot_reach_registry(staff):
    queued=post(staff,'registry.pause').json()
    with db.transaction() as conn:conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
    assert admin.run_once() is False and staff['registry_calls']==[]
    with db.transaction() as conn:row=conn.execute('SELECT state,error_code FROM admin_actions WHERE id=%s',(queued['id'],)).fetchone()
    assert row=={'state':'cancelled','error_code':'authorization_changed'}

def test_running_cancel_does_not_publish_training_result_or_dispatch_again(staff,monkeypatch):
    queued=post(staff,'training.verify').json();calls=[]
    def verify(ident):
        calls.append(ident);cancel=staff['client'].post('/v1/admin/actions/'+ident+'/cancel',headers=staff['headers']('operator'));assert cancel.status_code==200 and cancel.json()['cancel_requested']
        return {'checks_passed':True,'full':{'before':1,'after':.9,'adapter_sha256':'a'*64}}
    monkeypatch.setattr(experiment,'verify',verify)
    assert admin.run_once() is True and admin.run_once() is False and calls==[queued['id']]
    response=staff['client'].get('/v1/admin/actions/'+queued['id'],headers=staff['headers']('operator')).json()
    assert response['state']=='cancelled' and response['result'] is None

def test_queued_warm_revalidates_port_after_another_action_claims_it(staff,monkeypatch):
    release='pretrained-release-'+'a'*16;other='pretrained-release-'+'b'*16
    queued=post(staff,'registry.warm',parameters={'release_id':release,'port':18205});assert queued.status_code==202
    staff['registry_state']['warm'][other]=18205;launches=[]
    monkeypatch.setattr(launch_pretrained,'launch',lambda *args:launches.append(args))
    assert admin.run_once() is True
    assert not launches,'An accepted queued action used a CPU port reassigned after its initial validation'
