"""In-process HTTP with own ciphertext fixtures and explicit fake authority/DB.

Not authentic identity, PostgreSQL, IAM/KMS or deployed browser qualification.
"""
from contextlib import contextmanager
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from test_asset_key_cutover import PROJECT, fixture, handed_off, m, km, new_permit, write

path = Path(__file__).resolve().parents[1] / 'services/api/asset_key_cutover_admin.py'
if path == PROJECT / 'services/api/asset_key_cutover_admin.py':
    from services.api import asset_key_cutover_admin as a
else:
    # Only private-candidate execution needs a temporary module binding. The
    # installed test uses normal imports and never replaces application modules.
    sys.modules['services.api.asset_key_cutover'] = m
    spec = importlib.util.spec_from_file_location('services.api.asset_key_cutover_admin_candidate', path)
    a = importlib.util.module_from_spec(spec); sys.modules[spec.name] = a; spec.loader.exec_module(a)


class Rows:
    def __init__(self, rows):self.rows=rows
    def fetchall(self):return deepcopy(self.rows)


@pytest.fixture
def web(fixture, monkeypatch):
    s=fixture;s.requests={};s.operator='staffA';s.session_valid=True;s.staff=True;s.csrf='own-fixture-csrf'
    original=s.db.execute
    def execute(sql,args=()):
        if sql.startswith('SELECT 1 FROM users u JOIN sessions'):
            return type('Result',(),{'fetchone':lambda _: {'ok':1}if s.session_valid and s.staff else None})()
        if sql.startswith('INSERT INTO asset_key_cutover_requests'):
            key,operation,phase,operator,sha,authorization=args
            if key not in s.requests and not any(x['operation_id']==operation and x['phase']==phase for x in s.requests.values()):
                s.requests[key]={'request_key':key,'operation_id':operation,'phase':phase,'operator_id':operator,'profile_sha256':sha,'authorization_sha256':authorization}
            return Rows([])
        if sql.startswith('SELECT request_key::text'):
            return Rows([x for x in s.requests.values()if x['request_key']==args[0]or(x['operation_id']==args[1]and x['phase']==args[2])])
        if sql.startswith('SELECT state,intent_sha256,intent'):
            return type('Result',(),{'fetchone':lambda _: deepcopy(s.db.record)})()
        return original(sql,args)
    monkeypatch.setattr(s.db,'execute',execute)
    @contextmanager
    def transaction():
        before=deepcopy(s.requests)
        try:
            with s.db.transaction():yield s.db
        except BaseException:s.requests=before;raise
    monkeypatch.setattr(a,'transaction',transaction)
    def staff_operator(_conn,request):
        if request.headers.get('x-fixture-user')!='staffA' or not s.staff:
            raise HTTPException(403,detail={'code':'operator_required'})
        if request.method=='POST'and request.headers.get('x-csrf-token')!=s.csrf:
            raise HTTPException(403,detail={'code':'csrf_failed'})
        return {'user_id':s.operator,'token_hash':'own-fixture-session-hash'}
    monkeypatch.setattr(a.operations,'staff_operator',staff_operator)
    monkeypatch.setattr(a,'configured',lambda op:(s.approval(),lambda:None)if op==s.profile['operation_id']else km.need(False,'operation_not_preapproved'))
    from services.api import assets
    monkeypatch.setattr(assets,'assert_safe',lambda *_:None)
    monkeypatch.setenv('TULSHE_ASSET_KEY_CUTOVER_ENABLED','1')
    app=FastAPI();app.include_router(a.router)
    s.client=TestClient(app);s.headers={'x-fixture-user':'staffA','x-csrf-token':s.csrf}
    def post(phase,key=None,**overrides):
        return s.client.post('/v1/admin/asset-key-cutovers/'+s.profile['operation_id'],
            json={'phase':phase},headers={**s.headers,'idempotency-key':key or str(uuid4()),**overrides})
    s.post=post
    yield s
    s.client.close()


def test_http_prepare_cutover_rollback_with_same_original_key_recovery(web):
    s=web
    for phase in ('prepared','cutover','rolled_back'):
        key=str(uuid4());r=s.post(phase,key);assert r.status_code==200,r.text
        assert r.json()['state']==phase
        replay=s.post(phase,key);assert replay.status_code==200 and replay.json()['recovered_commit']is True
    assert len(s.requests) == 3 and len(s.db.audits) == 3
    body=r.json();assert body['retained_originals']and not body['retirement_ready']and not body['managed_kms_qualified']


def test_changed_key_for_same_phase_refused_and_transaction_rolled_back(web):
    s=web;assert s.post('prepared').status_code==200
    r=s.post('prepared');assert r.status_code==409 and r.json()['detail']['code']=='idempotency_conflict'
    assert len(s.requests)==len(s.db.audits)==1


def test_same_key_cannot_change_phase_even_with_valid_writer(web):
    s=web;key=str(uuid4());assert s.post('prepared',key).status_code==200
    r=s.post('cutover',key);assert r.status_code==409
    assert s.db.record['state']=='prepared'and s.db.row==s.profile['asset']and len(s.db.audits)==1


@pytest.mark.parametrize('mode',['missing_csrf','unprivileged','expired_session','revoked_staff','unapproved_operator'])
def test_route_requires_current_operator_csrf_and_stepup_authority(web,mode):
    s=web;overrides={}
    if mode=='missing_csrf':overrides={'x-csrf-token':''}
    elif mode=='unprivileged':overrides={'x-fixture-user':'tenant'}
    elif mode=='expired_session':s.session_valid=False
    elif mode=='revoked_staff':s.staff=False
    else:s.operator='other_staff'
    r=s.post('prepared',**overrides)
    assert r.status_code in {403,409}and s.db.record is None and not s.requests


@pytest.mark.parametrize('body',[{'phase':'prepared','profile':'/arbitrary'}, {'phase':'delete'}, {'phase':'cutover','keys':{'new':'secret'}}])
def test_tenant_cannot_supply_paths_keys_or_other_mutation_verbs(web,body):
    s=web;r=s.client.post('/v1/admin/asset-key-cutovers/'+s.profile['operation_id'],json=body,
        headers={**s.headers,'idempotency-key':str(uuid4())})
    assert r.status_code == 422 and s.db.record is None


def test_default_off_creates_no_operation_or_file_change(web,monkeypatch):
    monkeypatch.delenv('TULSHE_ASSET_KEY_CUTOVER_ENABLED',raising=False)
    assert web.post('prepared').status_code == 404 and web.db.record is None
    assert web.client.get('/v1/admin/asset-key-cutovers',headers=web.headers).status_code==404


def test_unknown_preapproved_id_returns_no_private_details(web):
    r=web.client.post('/v1/admin/asset-key-cutovers/unknown',json={'phase':'prepared'},
        headers={**web.headers,'idempotency-key':str(uuid4())})
    assert r.status_code == 409 and '/raid/' not in r.text and 'filename' not in r.text


@pytest.mark.parametrize('key',['','notuuid','00000000-0000-1000-8000-000000000000','A44D4648-CC43-4088-9D29-26CC0D023D78'])
def test_original_uuid4_key_is_required(web,key):
    r=web.client.post('/v1/admin/asset-key-cutovers/'+web.profile['operation_id'],json={'phase':'prepared'},
        headers={**web.headers,'idempotency-key':key})
    assert r.status_code == 409 and web.db.record is None


def test_historical_status_never_reauthenticates_or_asserts_cloud_acceptance(web,monkeypatch):
    assert web.post('prepared').status_code==200
    monkeypatch.setattr(m.Approval,'authenticate',lambda *_:(_ for _ in()).throw(AssertionError('status must not call KMS/AES')))
    r=web.client.get('/v1/admin/asset-key-cutovers/'+web.profile['operation_id'],headers=web.headers)
    assert r.status_code == 200 and r.json()['historical_status_only'] is True
    assert not r.json()['managed_kms_qualified']and 'intent'not in r.json()


def web_handoff(s):
    assert s.post('prepared').status_code==200
    assert s.post('cutover').status_code==200
    from datetime import timedelta
    s.now+=timedelta(hours=3);s.db.fence={'active_cell':'replacement-writer','epoch':8,'valid':True}
    s.operator='replacement_staff'
    return new_permit(s)


def test_http_new_epoch_expired_original_requires_exact_preapproved_rollback_uuid(web):
    s=web;permit=web_handoff(s)
    status=s.client.get('/v1/admin/asset-key-cutovers/'+s.profile['operation_id'],headers=s.headers)
    assert status.status_code == 200 and status.json()['rollback_request_key'] == permit.value['request_key']
    assert s.post('rolled_back').status_code==409
    key=permit.value['request_key'];result=s.post('rolled_back',key)
    assert result.status_code==200,result.text
    assert s.post('rolled_back',key).json()['recovered_commit']is True
    assert s.requests[key]['authorization_sha256']==permit.sha256
    assert s.db.audits[m._audit_id(s.profile['operation_id'],'rolled_back')]['user_id']=='replacement_staff'


@pytest.mark.parametrize('phase',['prepared','cutover'])
def test_http_rollback_permit_never_reopens_forward_authority(web,phase):
    s=web;permit=web_handoff(s)
    assert s.post(phase,permit.value['request_key']).status_code==409
    assert s.db.record['state']=='cutover'


def test_expired_current_permit_never_falls_back_to_old_approval(web):
    s=web;permit=web_handoff(s)
    from datetime import timedelta
    s.now+=timedelta(minutes=31)
    assert s.post('rolled_back',permit.value['request_key']).status_code==409
    assert s.db.record['state']=='cutover'


@pytest.fixture
def registry(fixture,monkeypatch):
    s=fixture
    from datetime import timedelta
    s.now=km.now();s.profile['expires_at']=(s.now+timedelta(hours=1)).isoformat()
    s.profile['asset']['expires_at']=(s.now+timedelta(hours=4)).isoformat();s.rewrite()
    value={'schema_version':'asset-key-cutover-registry-v1','operations':{s.profile['operation_id']:{
        'profile':str(s.path),'profile_sha256':km.sha(s.path.read_bytes()),'readers':{
            name:{'backend':'local','file':str(s.rings[name].path)}for name in ('source','target')}}}}
    path=s.path.parent.parent/'registry'/'approved.json';write(path,km.packed(value))
    monkeypatch.setenv('TULSHE_ASSET_KEY_CUTOVER_ENABLED','1')
    monkeypatch.setenv('TULSHE_ASSET_KEY_CUTOVER_REGISTRY',str(path))
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND','local');monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1')
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local');monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(s.rings['serving'].path))
    monkeypatch.setattr(a.config,'DATA_ROOT',s.path.parent.parent)
    return s,path,value


def test_actual_server_registry_binds_real_serving_configuration_and_private_profile(registry):
    s,path,value=registry;approval,guard=a.configured(s.profile['operation_id'])
    approval.authenticate();guard()
    assert approval.new['object_key']==s.profile['target_object_key']
    assert approval.readers['serving'].path==s.rings['serving'].path


@pytest.mark.parametrize('change',['registry_inode','serving_path','storage_backend','object_root'])
def test_registry_and_deployment_changes_cannot_pass_after_binding(registry,monkeypatch,change):
    s,path,value=registry;approval,guard=a.configured(s.profile['operation_id'])
    if change=='registry_inode':raw=path.read_bytes();path.unlink();write(path,raw)
    elif change=='serving_path':monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(s.rings['target'].path))
    elif change=='storage_backend':monkeypatch.setenv('TULSHE_STORAGE_BACKEND','s3')
    else:monkeypatch.setattr(a.config,'DATA_ROOT',s.path.parent)
    with pytest.raises(km.MigrationError):guard()


def test_unknown_operation_never_instantiates_arbitrary_reader(registry,monkeypatch):
    monkeypatch.setattr(a,'_load_reader',lambda *_:(_ for _ in()).throw(AssertionError('must not load a reader')))
    with pytest.raises(km.MigrationError,match='operation_not_preapproved'):a.configured('unknown')


@pytest.mark.parametrize('boundary',['after_request_binding','during_final_pins'])
@pytest.mark.parametrize('expiry',['writer','session','approval','asset'])
def test_final_http_boundary_expiry_rolls_back_request_asset_ledger_and_audit(web,monkeypatch,boundary,expiry):
    import inspect
    from datetime import timedelta
    s=web;reached=[]
    def expire():
        reached.append(boundary)
        if expiry=='writer':s.db.fence['valid']=False
        elif expiry=='session':s.session_valid=False
        else:s.now+=timedelta(hours=3 if expiry=='approval'else 5)
    if boundary=='after_request_binding':
        original=a._reserve_request
        def reserve(*args,**kwargs):original(*args,**kwargs);expire()
        monkeypatch.setattr(a,'_reserve_request',reserve)
    else:
        original=m.Approval._pins
        def pins(self,*args,**kwargs):
            value=original(self,*args,**kwargs)
            if inspect.currentframe().f_back.f_code.co_name=='change':expire()
            return value
        monkeypatch.setattr(m.Approval,'_pins',pins)
    result=s.post('prepared')
    assert reached==[boundary]and result.status_code==409
    assert s.db.record is None and not s.db.audits and not s.requests
    assert s.db.row==s.profile['asset']


def test_rollback_permit_expiry_during_final_files_cannot_commit_restore(web,monkeypatch):
    import inspect
    from datetime import timedelta
    s=web;permit=web_handoff(s);original=m.Approval._pins
    def pins(self,*args,**kwargs):
        value=original(self,*args,**kwargs)
        if inspect.currentframe().f_back.f_code.co_name=='change':s.now+=timedelta(minutes=31)
        return value
    monkeypatch.setattr(m.Approval,'_pins',pins)
    response=s.post('rolled_back',permit.value['request_key'])
    assert response.status_code==409 and s.db.record['state']=='cutover'
    assert len(s.requests)==len(s.db.audits)==2
