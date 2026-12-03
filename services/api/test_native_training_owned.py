"""Owned PostgreSQL authority tests; native/model/controller work is forbidden.

The shared operations fixture creates an isolated disposable schema. Dataset
fixture custody uses the real signed/encrypted file registry. No training output
in this module is a claim of optimizer, inference or quality qualification.
"""
from pathlib import Path
import json,threading
import pytest
from fastapi import HTTPException
from .test_operations import environment
from . import admin,capacity,config,db,identity,native_training as native
from ml.native import registry as store
from ml.native.profiles import NativeError,profile

PROFILE='qwen35-9b-lora'
REAL_BEGIN_GPU=native.begin_gpu

@pytest.fixture
def owned(environment,monkeypatch):
    env=environment;env['client'].app.include_router(admin.router)
    monkeypatch.setattr(config,'PROFILE','cpu-dev');monkeypatch.setenv('TULSHE_NATIVE_TRAINING_ENABLED','1')
    monkeypatch.setenv('TULSHE_NATIVE_REGISTRY_ROOT',str(env['tmp']/'native-training-registry'))
    registry=store.configured();monkeypatch.setattr(store,'configured',lambda:registry)
    monkeypatch.setattr(native,'stage',lambda ident:{'profile_id':ident,'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64})
    with db.transaction()as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','operator','editor')")
    calls=[]
    def no_native(*args,**kwargs):calls.append((args,kwargs));pytest.fail('Owned authority test reached GPU execution')
    monkeypatch.setattr(native,'begin_gpu',no_native)
    from infra.gpu import two_a100 as gpu
    monkeypatch.setattr(gpu,'Docker',lambda:pytest.fail('Owned test reached Docker'))
    return {**env,'registry':registry,'native_calls':calls}


def enqueue(env,kind='native_training.dataset_fixture',parameters=None,*,key='fixture-action',workspace='workspaceA'):
    parameters={'profile_id':PROFILE}if parameters is None else parameters
    headers={**env['headers']('operator',workspace),'Idempotency-Key':key}
    if workspace is None:headers.pop('X-Workspace-ID',None)
    return env['client'].post('/v1/admin/actions',headers=headers,json={'kind':kind,'parameters':parameters})


def row(ident):
    with db.transaction()as conn:return conn.execute('SELECT * FROM admin_actions WHERE id=%s',(ident,)).fetchone()


def fixture_action(env,key='fixture-action'):
    response=enqueue(env,key=key);assert response.status_code==202,response.text
    ident=response.json()['id'];assert admin.run_once()is True
    value=row(ident);assert value['state']=='completed',value
    return ident,value['result']


def test_enqueue_requires_workspace_membership_and_rejects_caller_authority(owned):
    missing=enqueue(owned,workspace=None);assert missing.status_code==400 and missing.json()['detail']['code']=='workspace_required'
    assert enqueue(owned,workspace='workspaceB',key='foreign').status_code==404
    for field in('workspace_id','owner_id','account_id','runtime_image_digest','rights_approved'):
        response=enqueue(owned,parameters={'profile_id':PROFILE,field:'caller-controlled'},key='injected-'+field)
        assert response.status_code==422,response.text
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM native_training_actions').fetchone()['n']==0
    assert owned['native_calls']==[]


def test_context_is_server_derived_and_completed_fixture_has_no_plaintext_corpus_or_service_keys(owned):
    ident,data=fixture_action(owned)
    with db.transaction()as conn:
        ctx=conn.execute('SELECT workspace_id,owner_id,device,execution_state FROM native_training_actions WHERE action_id=%s',(ident,)).fetchone()
        assert ctx=={'workspace_id':'workspaceA','owner_id':'owner','device':None,'execution_state':'planned'}
        source=native.completed_source(conn,'workspaceA',ident,{'native_training.dataset_fixture'});assert source['dataset_id']==data['dataset_id']
    assert data['workspace_namespace']=='workspaceA'and data['owner_id']=='owner'
    assert owned['registry'].dataset('workspaceA',data['dataset_id'])['action_id']==ident
    metadata=json.dumps(row(ident),default=str)
    for secret in('The original studio color','The original project marker','synthetic-operations-service-key',owned['sessions']['operator']['token']):assert secret not in metadata
    for file in owned['registry'].root.rglob('*'):
        if file.is_file():
            assert file.stat().st_mode&0o077==0
            assert b'The original studio color is amber.'not in file.read_bytes()
    assert owned['native_calls']==[]


def test_idempotency_is_namespace_bound_and_replay_rechecks_current_workspace_role(owned):
    first=enqueue(owned);assert first.status_code==202,first.text
    replay=enqueue(owned);assert replay.status_code==202 and replay.json()['id']==first.json()['id']
    with db.transaction()as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceB','operator','editor')")
    conflict=enqueue(owned,workspace='workspaceB');assert conflict.status_code==409 and conflict.json()['detail']['code']=='idempotency_conflict'
    with db.transaction()as conn:conn.execute("DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='operator'")
    assert enqueue(owned).status_code==404
    assert enqueue(owned,key='fresh-after-loss').status_code==404
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==1


@pytest.mark.parametrize('mutation,expected_state',[
    ("UPDATE users SET is_staff=false WHERE id='operator'",'cancelled'),
    ("UPDATE sessions SET revoked_at=now() WHERE user_id='operator'",'cancelled'),
    ("UPDATE session_stepups SET expires_at=now() WHERE token_hash IN (SELECT token_hash FROM sessions WHERE user_id='operator')",'cancelled'),
    ("DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='operator'",'failed'),
])
def test_current_staff_session_stepup_and_membership_are_rechecked_before_dispatch(owned,mutation,expected_state):
    response=enqueue(owned);assert response.status_code==202,response.text;ident=response.json()['id']
    with db.transaction()as conn:conn.execute(mutation)
    admin.run_once();value=row(ident)
    assert value['state']==expected_state and value['result']is None
    assert owned['registry'].status('workspaceA')['datasets']==[]and owned['native_calls']==[]
    with db.transaction()as conn,pytest.raises(NativeError):native.completed_source(conn,'workspaceA',ident)


def test_recorded_owner_change_before_dispatch_invalidates_context(owned):
    response=enqueue(owned);assert response.status_code==202,response.text;ident=response.json()['id']
    with db.transaction()as conn:
        conn.execute("UPDATE memberships SET role='editor' WHERE workspace_id='workspaceA' AND user_id='owner'")
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','owner')")
    assert admin.run_once()is True
    value=row(ident);assert value['state']=='failed'and value['error_code']=='native_owner_changed'and value['result']is None
    assert owned['registry'].status('workspaceA')['datasets']==[]and owned['native_calls']==[]


@pytest.mark.parametrize('failure',['staff','session','membership','cancel'])
def test_final_commit_loss_leaves_existing_fixture_artifact_unapproved_for_use(owned,monkeypatch,failure):
    response=enqueue(owned);assert response.status_code==202,response.text;ident=response.json()['id'];original=native.authority;holds=[]
    def authority(conn,current,lost,*,hold=False):
        if hold:
            holds.append(current['id'])
            if failure=='staff':conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
            elif failure=='session':conn.execute("UPDATE sessions SET revoked_at=now() WHERE user_id='operator'")
            elif failure=='membership':conn.execute("DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='operator'")
            else:conn.execute('UPDATE admin_actions SET cancel_requested=true WHERE id=%s',(current['id'],))
        return original(conn,current,lost,hold=hold)
    monkeypatch.setattr(native,'authority',authority)
    assert admin.run_once()is True and holds==[ident]
    value=row(ident);assert value['state']in{'failed','cancelled'}and value['result']is None
    datasets=owned['registry'].status('workspaceA')['datasets'];assert len(datasets)==1
    with db.transaction()as conn,pytest.raises(NativeError)as caught:native.dataset_authority(conn,owned['registry'],'workspaceA',datasets[0]['id'])
    assert caught.value.code=='NATIVE_SOURCE_ACTION_INCOMPLETE'
    assert owned['native_calls']==[]


def test_failure_after_file_creation_and_queued_cancel_never_create_completed_sources(owned,monkeypatch):
    original=owned['registry'].fixture
    def fail_after_creation(*args,**kwargs):original(*args,**kwargs);raise NativeError('SYNTHETIC_FIXTURE_INTERRUPTED')
    monkeypatch.setattr(owned['registry'],'fixture',fail_after_creation)
    response=enqueue(owned);ident=response.json()['id'];assert admin.run_once()is True
    value=row(ident);assert value['state']=='failed'and value['error_code']=='SYNTHETIC_FIXTURE_INTERRUPTED'and value['result']is None
    with db.transaction()as conn,pytest.raises(NativeError):native.completed_source(conn,'workspaceA',ident)
    second=enqueue(owned,key='cancel-before-dispatch');assert second.status_code==202,second.text;second_id=second.json()['id']
    cancelled=owned['client'].post('/v1/admin/actions/'+second_id+'/cancel',headers=owned['headers']('operator'))
    assert cancelled.status_code==200 and cancelled.json()['state']=='cancelled'
    assert admin.run_once()is False
    with db.transaction()as conn,pytest.raises(NativeError):native.completed_source(conn,'workspaceA',second_id)
    assert owned['native_calls']==[]


def test_completed_fixture_cannot_cross_workspace_and_pause_blocks_training_before_gpu(owned):
    ident,data=fixture_action(owned)
    with db.transaction()as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceB','operator','editor')")
        with pytest.raises(NativeError):native.completed_source(conn,'workspaceB',ident)
    foreign=enqueue(owned,'native_training.train',{'profile_id':PROFILE,'dataset_id':data['id'],'steps':2,'seed':42},key='cross-workspace',workspace='workspaceB')
    assert foreign.status_code==202,foreign.text;assert admin.run_once()is True
    assert row(foreign.json()['id'])['state']=='failed'and owned['native_calls']==[]
    pause=enqueue(owned,'native_training.pause',{'paused':True},key='pause-training');assert pause.status_code==202,pause.text;assert admin.run_once()is True
    assert owned['registry'].status('workspaceA')['paused']is True
    train=enqueue(owned,'native_training.train',{'profile_id':PROFILE,'dataset_id':data['id'],'steps':2,'seed':42},key='paused-training')
    assert train.status_code==202,train.text;assert admin.run_once()is True
    assert row(train.json()['id'])['error_code']=='TRAINING_PAUSED'and owned['native_calls']==[]


@pytest.mark.parametrize('execution_state',['preparing','running','uncertain'])
def test_native_device_reservation_blocks_new_training_and_regular_job_admission(owned,execution_state):
    _,data=fixture_action(owned);hold_id='admin_'+'f'*32
    with db.transaction()as conn:
        conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state) VALUES(%s,'operator',%s,'synthetic-device-hold',%s,'native_training.train',%s,'failed')",
            (hold_id,identity.token_hash(owned['sessions']['operator']['token']),'c'*64,db.jsonb({'profile_id':PROFILE,'dataset_id':data['id'],'steps':2,'seed':42})))
        conn.execute("INSERT INTO native_training_actions(action_id,workspace_id,owner_id,device,execution_state) VALUES(%s,'workspaceA','owner',0,%s)",(hold_id,execution_state))
        assert capacity.training_busy(conn,0)is True and capacity.training_busy(conn,4)is False
        accepted={'route':'native-vllm-text','mode':'text','capability_id':'text-standard','limits':{'max_input_tokens':128,'max_output_tokens':12},'parameters':{}}
        with pytest.raises(HTTPException)as caught:capacity.check(conn,accepted)
        assert caught.value.status_code==503 and caught.value.detail['code']=='capacity_unavailable'
    response=enqueue(owned,'native_training.train',{'profile_id':PROFILE,'dataset_id':data['id'],'steps':2,'seed':42},key='busy-native-training')
    assert response.status_code==202,response.text;claimed=admin.claim();assert claimed and claimed['id']==response.json()['id']
    with pytest.raises(NativeError)as caught:REAL_BEGIN_GPU(claimed,threading.Event(),profile(PROFILE))
    assert caught.value.code=='NATIVE_DEVICE_BUSY'and owned['native_calls']==[]
    with db.transaction()as conn:
        assert conn.execute('SELECT execution_state FROM native_training_actions WHERE action_id=%s',(claimed['id'],)).fetchone()['execution_state']=='planned'
