"""Guarded disposable PostgreSQL + actual local AES + staff HTTP mechanics.

AUTHORED ONLY until root explicitly supplies/runs the owned cpu_qa database.
No real issuer/IAM/KMS/cloud/deployment qualification is inferred. Importing the
existing guard rejects the main/default DSN before it exposes an SQL fixture.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import importlib.util
from pathlib import Path
from threading import Event
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from .test_image_edit_publication import environment
from . import asset_key_cutover as core, asset_key_cutover_admin as api, assets, config, db


@pytest.fixture
def owned(environment, tmp_path, monkeypatch):
    # Reuse only the closed own-file AES fixture builder, never its fake DB.
    source = config.ROOT / 'tests/test_asset_key_cutover.py'
    spec = importlib.util.spec_from_file_location('asset_key_owned_fixture', source)
    fixture_module = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture_module)
    files = fixture_module.fixture.__wrapped__(tmp_path)
    files.now = db.now()
    files.profile['expires_at'] = (files.now + timedelta(hours=2)).isoformat()
    files.profile['operator_id'] = 'operator'
    files.profile['asset']['created_at'] = (files.now - timedelta(minutes=5)).isoformat()
    files.profile['asset']['expires_at'] = (files.now + timedelta(hours=4)).isoformat()
    row = files.profile['asset']
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('projectA','workspaceA','Key fixture')")
        conn.execute('INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,'
            'object_key,metadata,expires_at,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
            tuple(row[k] if k != 'metadata' else db.jsonb(row[k]) for k in
            ('id','workspace_id','project_id','status','filename','mime_type','size_bytes','checksum',
             'object_key','metadata','expires_at','created_at')))
        conn.execute("UPDATE operations_writer_fence SET active_cell='fixture-writer',epoch=7,"
                     "lease_until=clock_timestamp()+interval '10 minutes' WHERE id=1")
        files.profile['asset'] = core.canonical_row(conn.execute("SELECT * FROM assets WHERE id='assetA'").fetchone())
    files.rewrite()
    registry = tmp_path / 'registry' / 'operations.json'
    fixture_module.write(registry, core.km.packed({'schema_version': 'asset-key-cutover-registry-v1',
        'operations': {files.profile['operation_id']: {'profile': str(files.path),
            'profile_sha256': core.km.sha(files.path.read_bytes()), 'readers': {
                name: {'backend': 'local', 'file': str(files.rings[name].path)} for name in ('source','target')}}}}))
    monkeypatch.setattr(config, 'DATA_ROOT', tmp_path)
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND', 'local')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'local')
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(files.rings['serving'].path))
    monkeypatch.setenv('TULSHE_PLAINTEXT_TMPDIR', str(tmp_path / 'own-plaintext'))
    monkeypatch.setenv('TULSHE_ASSET_KEY_CUTOVER_ENABLED', '1')
    monkeypatch.setenv('TULSHE_ASSET_KEY_CUTOVER_REGISTRY', str(registry))
    app = FastAPI(); app.include_router(api.router)
    files.client = TestClient(app); files.keys = {}; files.env = environment; files.registry = registry
    def request(phase, key=None, headers=None):
        original = key or files.keys.setdefault(phase, str(uuid4()))
        return files.client.post('/v1/admin/asset-key-cutovers/' + files.profile['operation_id'],
            json={'phase': phase}, headers={**(headers or environment['headers']('operator')), 'Idempotency-Key': original})
    files.request = request
    yield files
    files.client.close()


def test_owned_http_cas_and_rollback_real_application_reads_and_atomic_evidence(owned):
    s = owned; originals = {p: p.read_bytes() for p in (s.source, s.target, s.receipt)}
    for phase in ('prepared', 'cutover', 'rolled_back'):
        response = s.request(phase); assert response.status_code == 200, response.text
        assert s.request(phase).json()['recovered_commit'] is True
        with db.transaction() as conn:
            row = assets.get_asset(conn, 'workspaceA', 'assetA')
            with assets.plaintext(row) as clear: assert clear.read_bytes() == s.clear
            assert conn.execute('SELECT state FROM asset_key_cutovers').fetchone()['state'] == phase
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM audit WHERE action LIKE 'operations.asset_key_%%'").fetchone()['n'] == 3
        assert conn.execute('SELECT count(*) n FROM asset_key_cutover_requests').fetchone()['n'] == 3
    assert all(p.read_bytes() == raw for p, raw in originals.items())


@pytest.mark.parametrize('mutation', [
    "UPDATE assets SET status='deleted' WHERE id='assetA'",
    "UPDATE assets SET status='rejected' WHERE id='assetA'",
    "UPDATE assets SET metadata=metadata||jsonb_build_object('revoked',true) WHERE id='assetA'",
    "UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id='assetA'",
])
def test_owned_rollback_never_resurrects_or_overwrites_changed_current_asset(owned, mutation):
    s=owned; assert s.request('prepared').status_code == s.request('cutover').status_code == 200
    with db.transaction() as conn: conn.execute(mutation)
    assert s.request('rolled_back').status_code == 409
    with db.transaction() as conn:
        assert conn.execute('SELECT state FROM asset_key_cutovers').fetchone()['state'] == 'cutover'
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='operations.asset_key_rolled_back'").fetchone()['n'] == 0


@pytest.mark.parametrize('mutation', [
    "UPDATE operations_writer_fence SET epoch=8 WHERE id=1",
    "UPDATE operations_writer_fence SET lease_until=clock_timestamp()-interval '1 second' WHERE id=1",
    "UPDATE users SET is_staff=false WHERE id='operator'",
    "UPDATE session_stepups SET expires_at=clock_timestamp()-interval '1 second'",
    "UPDATE sessions SET revoked_at=clock_timestamp() WHERE user_id='operator'",
])
def test_owned_current_authority_revocation_blocks_cutover(owned, mutation):
    s=owned; assert s.request('prepared').status_code == 200
    with db.transaction() as conn: conn.execute(mutation)
    assert s.request('cutover').status_code in {401,403,409}
    with db.transaction() as conn:
        assert conn.execute('SELECT state FROM asset_key_cutovers').fetchone()['state'] == 'prepared'


def test_owned_cookie_request_requires_real_csrf_and_recent_staff_stepup(owned):
    s=owned; session=s.env['sessions']['operator']; s.client.cookies.set('tulshe_session', session['token'])
    path='/v1/admin/asset-key-cutovers/'+s.profile['operation_id']
    key=str(uuid4())
    response=s.client.post(path,json={'phase':'prepared'},headers={'Idempotency-Key':key})
    assert response.status_code == 403
    response=s.client.post(path,json={'phase':'prepared'},headers={'Idempotency-Key':key,'X-CSRF-Token':session['csrf_token']})
    assert response.status_code == 200, response.text


def test_owned_conflicting_request_key_rolls_back_entire_cutover(owned):
    s=owned; key=str(uuid4()); assert s.request('prepared',key).status_code == 200
    assert s.request('cutover',key).status_code == 409
    with db.transaction() as conn:
        assert conn.execute("SELECT object_key FROM assets WHERE id='assetA'").fetchone()['object_key'] == s.profile['asset']['object_key']
        assert conn.execute('SELECT state FROM asset_key_cutovers').fetchone()['state'] == 'prepared'
        assert conn.execute('SELECT count(*) n FROM asset_key_cutover_requests').fetchone()['n'] == 1


def test_owned_ledger_trigger_rejects_before_image_change_and_retirement_deletion(owned):
    s=owned; assert s.request('prepared').status_code == 200
    import psycopg
    for query in ["UPDATE asset_key_cutovers SET intent=intent||jsonb_build_object('tampered',true)",
                  "UPDATE asset_key_cutovers SET state='rolled_back'", "DELETE FROM asset_key_cutovers"]:
        with pytest.raises(psycopg.Error), db.transaction() as conn: conn.execute(query)


def test_owned_writer_promotion_waits_for_authenticated_cas_transaction(owned):
    s=owned; assert s.request('prepared').status_code == 200
    approval,_=api.configured(s.profile['operation_id']); ready=Event(); release=Event(); promoted=Event()
    def cutover():
        with db.transaction() as conn:
            def hold(where,_phase):
                if where=='after_sql': ready.set(); assert release.wait(10)
            core.transition(conn,approval,'cutover',operator_id='operator',hook=hold)
    def promote():
        assert ready.wait(10)
        with db.transaction() as conn:
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("UPDATE operations_writer_fence SET epoch=8 WHERE id=1")
        promoted.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        one=pool.submit(cutover); two=pool.submit(promote)
        try:
            assert ready.wait(10)
            # PostgreSQL proves the blocked writer through a short owned
            # negative wait; no arbitrary sleep or unrelated process access.
            assert not promoted.wait(0.1)
        finally: release.set()
        one.result(10); two.result(10)
    assert promoted.is_set()


def owned_permit(s):
    with db.transaction() as conn:
        intent=conn.execute('SELECT intent_sha256 FROM asset_key_cutovers').fetchone()['intent_sha256']
        conn.execute("UPDATE operations_writer_fence SET active_cell='replacement-writer',epoch=8,"
                     "lease_until=clock_timestamp()+interval '10 minutes' WHERE id=1")
        conn.execute("UPDATE users SET is_staff=true WHERE id='other'")
    permit={'schema_version':'local-asset-key-rollback-permit-v1','approved':True,'source_quiescent':True,
        'operation_id':s.profile['operation_id'],'original_profile_sha256':core.km.sha(s.path.read_bytes()),
        'intent_sha256':intent,'operator_id':'other','writer':{'cell':'replacement-writer','epoch':8},
        'expires_at':(db.now()+timedelta(minutes=20)).isoformat(),'request_key':str(uuid4())}
    path=s.path.parent.parent/'rollback'/'permit.json';path.parent.mkdir(mode=0o700)
    path.write_bytes(core.km.packed(permit));path.chmod(0o600)
    registry=core.km.strict(s.registry.read_bytes())
    registry['operations'][s.profile['operation_id']]['rollback_permit']={'file':str(path),'sha256':core.km.sha(path.read_bytes())}
    s.registry.write_bytes(core.km.packed(registry))
    return permit


def test_owned_new_epoch_staff_permit_and_original_uuid_rollback_ack_recovery(owned):
    s=owned;assert s.request('prepared').status_code==s.request('cutover').status_code==200
    permit=owned_permit(s);headers=s.env['headers']('other')
    assert s.request('rolled_back',headers=headers).status_code==409
    result=s.request('rolled_back',key=permit['request_key'],headers=headers)
    assert result.status_code==200,result.text
    assert s.request('rolled_back',key=permit['request_key'],headers=headers).json()['recovered_commit']is True
    with db.transaction() as conn:
        event=conn.execute("SELECT user_id,detail FROM audit WHERE action='operations.asset_key_rolled_back'").fetchone()
        assert event['user_id']=='other'and event['detail']['writer']['epoch']==8
        row=assets.get_asset(conn,'workspaceA','assetA')
        with assets.plaintext(row)as clear:assert clear.read_bytes()==s.clear


@pytest.mark.parametrize('phase',['prepared','cutover'])
def test_owned_current_rollback_permit_cannot_be_forward_authority(owned,phase):
    s=owned;assert s.request('prepared').status_code==s.request('cutover').status_code==200
    permit=owned_permit(s)
    assert s.request(phase,key=permit['request_key'],headers=s.env['headers']('other')).status_code==409
    with db.transaction()as conn:assert conn.execute('SELECT state FROM asset_key_cutovers').fetchone()['state']=='cutover'


@pytest.mark.parametrize('expiry',['writer','session'])
def test_owned_final_http_authority_expiry_after_request_binding_cannot_commit(owned,monkeypatch,expiry):
    s=owned;original=api._reserve_request
    def expire(conn,*args,**kwargs):
        original(conn,*args,**kwargs)
        if expiry=='writer':conn.execute("UPDATE operations_writer_fence SET lease_until=clock_timestamp()-interval '1 second' WHERE id=1")
        else:conn.execute("UPDATE session_stepups SET expires_at=clock_timestamp()-interval '1 second'")
    monkeypatch.setattr(api,'_reserve_request',expire)
    assert s.request('prepared').status_code in ({409} if expiry=='writer' else {403,409})
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM asset_key_cutovers').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM asset_key_cutover_requests').fetchone()['n']==0
        assert conn.execute("SELECT count(*) n FROM audit WHERE action LIKE 'operations.asset_key_%%'").fetchone()['n']==0
