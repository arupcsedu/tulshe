"""Actual disposable PostgreSQL/HTTP controls; controller and health are fakes.

AUTHORED ONLY. Root supplies an owned_postgres custody receipt and executes this
after integrating migration039 + the frozen cold-preparation V2 feature. No
main inventory is forged: its main-only eligibility/binding boundary is replaced
explicitly. No native/GPU/model/deployment qualification follows from this suite.
"""
import json
import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest

if os.getenv('TULSHE_MODEL_PREPARATION_OWNED_TEST') != '1':
    pytest.skip('Explicit owned cold-preparation test opt-in required', allow_module_level=True)

# This existing guard rejects default/main55432, non-loopback, non-cpu_qa and
# alternate libpq routing before it exposes the schema-creating environment.
from .test_image_edit_publication import environment
from . import capacity, config, db, model_preparation as prep, model_preparation_worker as consumer
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors
from psycopg.conninfo import conninfo_to_dict

SHA = 'a' * 64
PINNED_PG_IMAGE = 'sha256:d741b376874687de90374fd34f55c6b2760e8f7bd7e4ae5cd47f50757fc08cf8'
NO_GENERATION_TABLES = ('quotes', 'jobs', 'inference_attempts', 'execution_leases',
    'job_capacity', 'outbox', 'credit_lots', 'reservations', 'journals', 'postings', 'purchases')


@pytest.fixture(autouse=True)
def owned_custody():
    """Fail before the environment fixture can create any schema on unknown PG."""
    if any(os.getenv(k) for k in ('PGHOSTADDR', 'PGOPTIONS', 'PGSERVICE',
            'PGSERVICEFILE', 'PGHOST', 'PGPORT', 'PGDATABASE', 'PGUSER')):
        raise RuntimeError('Alternate PostgreSQL route forbidden')
    path = Path(os.environ['TULSHE_VERIFY_PG_CUSTODY_FILE'])
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        assert (path.is_absolute() and path.resolve() == path and stat.S_ISREG(before.st_mode)
            and stat.S_IMODE(before.st_mode) == 0o600 and before.st_uid == os.getuid()
            and before.st_nlink == 1 and 0 < before.st_size <= 32768)
        raw = stream.read(32769)
        after = os.fstat(stream.fileno()); linked = path.lstat()
        seal = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        assert seal(before) == seal(after) == seal(linked) and len(raw) == before.st_size
    receipt = json.loads(raw)
    info = conninfo_to_dict(config.DATABASE_URL)
    assert (receipt['ready'] is True and receipt['main_database_touched'] is False
        and receipt['observed_loopback_binding_verified'] is True
        and receipt['image_id'] == PINNED_PG_IMAGE
        and re.fullmatch('[a-f0-9]{24}', receipt['nonce'])
        and receipt['name'] == 'tulshe-cpu-pg-' + receipt['nonce']
        and all(receipt[k] is False for k in ('container_removed', 'volume_removed', 'network_removed'))
        and info['host'] in {'127.0.0.1', 'localhost'}
        and info['port'] == str(receipt['loopback_port']) != '55432'
        and info['user'] == info['dbname'] == 'cpu_qa'
        and re.fullmatch('[a-f0-9]{64}', receipt['container_id'])
        and re.fullmatch('[0-9]+', receipt['system_identifier']))
    with db.transaction() as conn:
        conn.execute("SET LOCAL statement_timeout='5s'")
        row = conn.execute('SELECT current_database() database,current_user owner,'
            '(SELECT system_identifier::text FROM pg_control_system()) system_identifier').fetchone()
        assert row == {'database': 'cpu_qa', 'owner': 'cpu_qa',
            'system_identifier': receipt['system_identifier']}
    return receipt


def profile(capability='text-qwen35-9b'):
    name, key, route = prep.PROFILES[capability]
    return {'profile_id': name, 'capability_id': capability, 'controller_key': key,
        'physical_device': prep.DEVICES[capability], 'route': route,
        'pins': {'model_id': 'synthetic-' + key, 'release_id': 'synthetic-v1',
            'runtime_image_digest': 'sha256:' + SHA},
        'cell': {'id': {'text':'a','image-pair':'b','research64k-bf16':'e','image':'1','image-reference':'6','music':'2','video':'3','video-native720':'4','wan':'9','ltx25':'d','story-ltx':'8','story-wan':'c'}[key] * 64,
            'image': 'sha256:' + SHA, 'fingerprint': {'text':'c','image-pair':'d','research64k-bf16':'f','image':'5','image-reference':'7','music':'6','video':'7','video-native720':'8','wan':'a','ltx25':'b','story-ltx':'1','story-wan':'2'}[key] * 64}}


def zero_generation_snapshot():
    with db.transaction() as conn:
        return {name: conn.execute('SELECT count(*) n FROM ' + name).fetchone()['n']
            for name in NO_GENERATION_TABLES}


@pytest.fixture
def cold(owned_custody, environment, monkeypatch):
    # Keep all SQL real and bounded, including worker transactions/lock waits.
    original_transaction = db.transaction
    @contextmanager
    def bounded():
        with original_transaction() as conn:
            conn.execute("SET LOCAL lock_timeout='2s'")
            conn.execute("SET LOCAL statement_timeout='5s'")
            yield conn
    monkeypatch.setattr(db, 'transaction', bounded)
    monkeypatch.setattr(prep, 'transaction', bounded)
    monkeypatch.setattr(consumer, 'transaction', bounded)
    state = SimpleNamespace(enabled=True, live=False, activation_error=None,
        activations=[], observed_intents=[], gate_error=None, on_activate=None,
        on_health=None, on_gate=None, faults=False, busy=False, env=environment,
        synthetic_cleanup_seeds=0)
    # Explicit synthetic deployment boundary. Production main_identity/inventory
    # are neither called with ownPG nor changed to accept it.
    monkeypatch.setattr(prep, 'enabled', lambda: state.enabled)
    monkeypatch.setattr(prep, 'operator_settings', lambda: {})
    monkeypatch.delenv(prep.RATE_KEY, raising=False)
    def resolve(_conn, _workspace, capability):
        if not state.enabled:
            prep.fail(503, 'model_preparation_disabled', 'Synthetic closed profile withdrawn.')
        return deepcopy(profile(capability)), SHA
    monkeypatch.setattr(prep, 'resolve', resolve)
    def live(_profile):
        if state.on_health:
            state.on_health()
        return state.live
    monkeypatch.setattr(prep, 'live', live)
    monkeypatch.setattr(capacity, 'device_unavailable', lambda device: state.busy or state.faults)
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED', '1')
    monkeypatch.setenv('TULSHE_WRITER_CELL', 'owned-cold-writer')
    monkeypatch.setenv('TULSHE_WRITER_EPOCH', '7')
    with db.transaction() as conn:
        conn.execute("UPDATE operations_writer_fence SET active_cell='owned-cold-writer',epoch=7,"
            "lease_until=clock_timestamp()+interval '10 minutes' WHERE id=1")
        conn.execute("INSERT INTO memberships VALUES('workspaceA','operator','editor',NULL)")
        conn.execute("INSERT INTO memberships VALUES('workspaceB','owner','editor',NULL)")
    baseline = zero_generation_snapshot()
    assert not any(baseline.values()), 'This suite requires an unfunded, generation-free own-schema fixture'
    app = FastAPI(); app.include_router(prep.router)
    state.client = TestClient(app)
    state.headers = environment['headers']
    def post(key=None, capability='text-qwen35-9b', user='owner', workspace='workspaceA'):
        return state.client.post('/v1/model-preparations',
            headers={**state.headers(user, workspace), 'Idempotency-Key': key or str(uuid4())},
            json={'capability_id': capability})
    state.post = post
    state.get = lambda ident, user='owner', workspace='workspaceA': state.client.get(
        '/v1/model-preparations/' + ident, headers=state.headers(user, workspace))
    state.rows = lambda: rows()

    class FakeController:
        DEFAULT_PROFILE = 'two-a100'
        CELLS = {values[1]:SimpleNamespace(device=prep.DEVICES[ident]) for ident,values in prep.PROFILES.items()}
        def status(self, docker): return None
        def applied(self, docker): return {'cells': {profile(c)['controller_key']: profile(c)['cell'] for c in prep.PROFILES}}
        def attest_clone(self, key, inspected, record):
            assert inspected['Id'] == record['id'] and inspected['Image'] == record['image']
        def require(self, value, message):
            if not value: raise ValueError(message)
        def require_device(self, device, selected): assert type(device)is int and device in {0,4} and selected == 'two-a100'
        def foreign_allocations(self, *args): return []
        def assert_activation_faults_clear(self, device):
            assert type(device)is int and device in {0,4}
            if state.faults: raise ValueError('synthetic_fault')
        @contextmanager
        def admission_maintenance(self, device):
            assert type(device)is int and device in {0,4}
            if state.gate_error: raise state.gate_error
            if state.on_gate: state.on_gate()
            yield
        @contextmanager
        def exclusive(self): yield
        def activate_owned(self, docker, key, deployment):
            # A separate real connection must see the committed, exact intent
            # BEFORE this fake handoff. This catches missing transaction commit.
            original = rows()
            assert len(original) == 1 and original[0]['state'] == 'preparing'
            row = original[0]
            assert row['activation_intent'] == consumer.activation_identity(
                row, row['profile'], row['activation_token'])
            state.observed_intents.append(deepcopy(row))
            state.activations.append(key)
            if state.on_activate: state.on_activate(row)
            if state.activation_error: raise state.activation_error
            state.live = True
    class FakeDocker:
        def inspect(self, ident):
            return {'Id': ident, 'Image': 'sha256:' + SHA, 'State': {'Running': state.live}}
    state.worker = object.__new__(consumer.Consumer)
    state.worker.ctl = FakeController(); state.worker.docker = FakeDocker()
    state.worker.owned_docker = False; state.worker.database_url = config.DATABASE_URL
    bound_dsn = config.DATABASE_URL
    def binding(conn):
        assert config.DATABASE_URL == bound_dsn
        actual = conn.execute('SELECT current_database() database,current_user owner').fetchone()
        assert actual == {'database': 'cpu_qa', 'owner': 'cpu_qa'}
        if not state.enabled: raise ValueError('preparation_flag_withdrawn')
    state.worker.binding = binding
    try:
        yield state
    finally:
        try:
            expected = dict(baseline)
            # Only the explicit cleanup regressions seed terminal synthetic SQL
            # rows. No generation, admission or billing path creates these.
            for name in ('quotes', 'jobs'): expected[name] += state.synthetic_cleanup_seeds
            assert zero_generation_snapshot() == expected, 'Readiness must not create jobs, native intents or money movements'
        finally:
            state.client.close()


def rows():
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM model_preparations ORDER BY created_at,id').fetchall()


def seed(workspace='workspaceA', user='owner', state='queued', *, capability='text-qwen35-9b',
        created=None, queued_until=None, key=None):
    p = profile(capability); now = db.now(); token = 'original-' + uuid4().hex if state in {'preparing', 'uncertain'} else None
    row = {'inventory_sha256': SHA}
    intent = consumer.activation_identity(row, p, token) if token else None
    ident = 'prepare_' + uuid4().hex
    with db.transaction() as conn:
        return conn.execute('INSERT INTO model_preparations(id,workspace_id,user_id,idempotency_key,'
            'request_hash,capability_id,profile_id,physical_device,inventory_sha256,profile,state,'
            'created_at,queued_until,started_at,activation_token,activation_intent,ready_until,finished_at) '
            'VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
            (ident, workspace, user, key or str(uuid4()), db.digest({'capability_id': capability}),
             capability, p['profile_id'], p['physical_device'], SHA, db.jsonb(p), state, created or now,
             queued_until or now + timedelta(minutes=5), now if token else None, token,
             db.jsonb(intent) if intent else None, now + timedelta(seconds=30) if state == 'ready' else None,
             now if state in {'ready', 'failed', 'expired'} else None)).fetchone()


def add_workspace(name):
    with db.transaction() as conn:
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'creator')", (name, name))
        conn.execute("INSERT INTO memberships VALUES(%s,'owner','owner',NULL)", (name,))


def problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()['detail']['code'] == code


def assert_one_ready_audit(original):
    with db.transaction() as conn:
        events = conn.execute("SELECT workspace_id,user_id,resource_id,detail FROM audit "
            "WHERE action='model.preparation_ready' ORDER BY id").fetchall()
        assert events == [{'workspace_id': original['workspace_id'], 'user_id': original['user_id'],
            'resource_id': original['id'],
            'detail': {'profile_id': original['profile_id'], 'generation_calls': 0}}]


def seed_cleanup_job(cold, capability):
    """Own-schema terminal synthetic row only; no model, assets or money calls."""
    p = profile(capability); project_id = 'cleanup_project_' + uuid4().hex
    quote_id = 'quote_' + uuid4().hex; job_id = 'job_' + uuid4().hex
    payload = {'capability_id': capability, 'route': p['route'], **prep.public_pins(p['pins']),
        'input': {'prompt': 'Synthetic cleanup SQL control; never dispatched.'}}
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,'workspaceA','Synthetic cleanup SQL control')", (project_id,))
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) "
            "VALUES(%s,'workspaceA','owner',%s,%s,now()+interval '5 minutes')",
            (quote_id, project_id, db.jsonb(payload)))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,"
            "request_hash,payload,state,charge_state,max_credits) "
            "VALUES(%s,'workspaceA','owner',%s,%s,%s,%s,%s,'completed','released',0)",
            (job_id, project_id, quote_id, str(uuid4()), db.digest({'quote_id': quote_id}), db.jsonb(payload)))
        conn.execute("INSERT INTO runtime_purges(job_id,workspace_id,route) VALUES(%s,'workspaceA',%s)",
            (job_id, p['route']))
    cold.synthetic_cleanup_seeds += 1
    return job_id, payload


@pytest.mark.parametrize('pending,target',[
    ('image-flux-klein','text-qwen35-9b'),
    ('video-kandinsky-native720','song-acestep15')])
def test_owned_completed_runtime_payload_requires_real_cleanup_ack_before_switch(cold, monkeypatch, pending, target):
    from . import runtime_cleanup, video_hd
    from services.workers.image import client as image_client
    ack = {'value': False}; calls = []
    def purge(*args, **kwargs):
        calls.append((args, kwargs)); return ack['value']
    if pending == 'image-flux-klein': monkeypatch.setattr(image_client, 'purge_image', purge)
    else: monkeypatch.setattr(video_hd, 'purge', purge)
    job_id, payload = seed_cleanup_job(cold, pending)
    original = cold.post(capability=target); assert original.status_code == 202
    before = zero_generation_snapshot()
    assert cold.worker.once() is False
    assert rows()[0]['state'] == 'queued' and rows()[0]['activation_token'] is None
    assert cold.activations == [] and runtime_cleanup.cleanup() == 0
    assert cold.worker.once() is False and cold.activations == []
    with db.transaction() as conn:
        purge_row = conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s', (job_id,)).fetchone()
        assert purge_row['state'] == 'pending' and purge_row['attempts'] == 1
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s', (job_id,)).fetchone()['payload'] == payload
    ack['value'] = True
    assert runtime_cleanup.cleanup() == 1 and len(calls) == 2
    assert cold.worker.once() is True and rows()[0]['state'] == 'ready'
    assert cold.activations == [prep.PROFILES[target][1]]
    assert zero_generation_snapshot() == before


@pytest.mark.parametrize('pending,target',[
    ('image-flux-klein','song-acestep15'),
    ('video-kandinsky-native720','text-qwen35-9b')])
def test_owned_other_device_pending_payload_does_not_block_or_change_cleanup(cold, pending, target):
    job_id, payload = seed_cleanup_job(cold, pending)
    assert cold.post(capability=target).status_code == 202
    assert cold.worker.once() is True and cold.activations == [prep.PROFILES[target][1]]
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s', (job_id,)).fetchone()
        assert row['state'] == 'pending' and row['attempts'] == 0
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s', (job_id,)).fetchone()['payload'] == payload


@pytest.mark.parametrize('capability',['image-flux-klein','video-kandinsky-native720'])
def test_owned_exact_original_cleanup_endpoint_can_be_restored_without_deadlock(cold, capability):
    job_id, _ = seed_cleanup_job(cold, capability)
    assert cold.post(capability=capability).status_code == 202
    assert cold.worker.once() is True and cold.activations == [prep.PROFILES[capability][1]]
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s', (job_id,)).fetchone()
        assert row['state'] == 'pending' and row['attempts'] == 0


def test_owned_cleanup_intent_committed_inside_maintenance_blocks_before_activation_token(cold):
    assert cold.post().status_code == 202
    cold.on_gate = lambda: seed_cleanup_job(cold, 'image-flux-klein')
    assert cold.worker.once() is False
    row = rows()[0]
    assert row['state'] == 'queued' and row['activation_token'] is None
    assert row['activation_intent'] is None and cold.activations == []
    assert cold.synthetic_cleanup_seeds == 1
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM runtime_purges WHERE state='pending'").fetchone()['n'] == 1


def test_owned_migration042_rerun_and_only_two_devices(cold):
    db.migrate(); db.migrate()
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM schema_migrations WHERE version='039_model_preparations.sql'").fetchone()['n'] == 1
        assert conn.execute("SELECT count(*) n FROM schema_migrations WHERE version='043_model_preparations_wan.sql'").fetchone()['n'] == 1
        assert conn.execute("SELECT count(*) n FROM schema_migrations WHERE version='044_model_preparations_ltx25.sql'").fetchone()['n'] == 1
        assert conn.execute('SELECT * FROM model_preparation_device ORDER BY physical_device').fetchall() == [
            {'physical_device': 0, 'profile_id': None, 'protected_until': None},
            {'physical_device': 4, 'profile_id': None, 'protected_until': None}]
    with pytest.raises(errors.CheckViolation):
        with db.transaction() as conn:
            conn.execute('INSERT INTO model_preparation_device(physical_device) VALUES(1)')


def test_owned_http_authentication_role_and_closed_input(cold):
    assert cold.client.post('/v1/model-preparations', json={'capability_id': 'text-qwen35-9b'}).status_code == 401
    with db.transaction() as conn:
        conn.execute("UPDATE memberships SET role='viewer' WHERE workspace_id='workspaceA' AND user_id='operator'")
    problem(cold.post(user='operator'), 403, 'permission_denied')
    headers = {**cold.headers(), 'Idempotency-Key': str(uuid4())}
    for body in ({'capability_id': 'speech-maya-bn'}, {'capability_id': 'text-qwen35-9b', 'device': 4}):
        assert cold.client.post('/v1/model-preparations', headers=headers, json=body).status_code == 422
    assert not rows()


def test_owned_cookie_mutation_requires_original_csrf_token(cold):
    headers = {'X-Workspace-ID': 'workspaceA', 'Idempotency-Key': str(uuid4())}
    token = cold.env['sessions']['owner']['token']
    cold.client.cookies.set('tulshe_session', token)
    problem(cold.client.post('/v1/model-preparations', headers=headers,
        json={'capability_id': 'text-qwen35-9b'}), 403, 'csrf_failed')
    assert not rows()


def test_owned_same_original_http_retry_is_one_receipt_and_audit(cold):
    key = str(uuid4()); first = cold.post(key); assert first.status_code == 202
    cold.enabled = False  # Original recovery precedes new eligibility checks.
    again = cold.post(key); assert again.status_code == 202 and again.json() == first.json()
    assert first.json()['generation_calls'] == first.json()['credits_reserved'] == 0
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='model.preparation_requested'").fetchone()['n'] == 1
    assert len(rows()) == 1


def test_owned_public64k_closed_database_allowlist_and_original_activation(cold):
    capability='text-qwen38-27b-64k-bf16';key=str(uuid4())
    first=cold.post(key,capability=capability)
    assert first.status_code==202 and first.json()['capability_id']==capability
    again=cold.post(key,capability=capability)
    assert again.status_code==202 and again.json()==first.json()
    assert cold.worker.locked_once()is True
    final=cold.get(first.json()['id']).json()
    assert final['state']=='ready'and final['generation_calls']==final['credits_reserved']==0
    assert cold.activations==['research64k-bf16']and len(cold.observed_intents)==1
    with db.transaction()as conn:
        definition=conn.execute("SELECT pg_get_constraintdef(oid) definition,convalidated FROM pg_constraint WHERE conrelid='model_preparations'::regclass AND conname='model_preparations_capability_id_check'").fetchone()
        assert definition['convalidated']is True and capability in definition['definition']
        for unsupported in ('text-qwen38-27b-64k-fp8','speech-maya-bn','video-ltx'):
            with pytest.raises(errors.CheckViolation),conn.transaction():
                conn.execute("INSERT INTO model_preparations(id,workspace_id,user_id,idempotency_key,request_hash,capability_id,profile_id,physical_device,inventory_sha256,profile,state) VALUES(%s,'workspaceB','owner',%s,%s,%s,'unqualified',0,%s,'{}','queued')",('prepare_'+uuid4().hex,str(uuid4()),SHA,unsupported,SHA))
    assert len(rows())==1


@pytest.mark.parametrize('capability,device',[
    ('image-flux-klein',0),('image-flux-klein-edit',0),('song-acestep15',4),
    ('video-kandinsky6-lite',4),('video-kandinsky-native720',4),('video-wan22-performer',4),('video-ltx25-audio',4),('video-ltx25',4),('video-wan22',4)])
def test_owned_media_http_receipt_activation_and_device_specific_protection(cold,capability,device):
    original=cold.post(capability=capability)
    assert original.status_code==202
    assert rows()[0]['physical_device']==device
    assert cold.worker.locked_once()is True
    current=rows()[0]
    assert current['state']=='ready'and current['activation_intent']['physical_device']==device
    assert cold.get(current['id']).json()['generation_calls']==0
    assert cold.get(current['id']).json()['credits_reserved']==0
    assert cold.activations==[prep.PROFILES[capability][1]]
    with db.transaction()as conn:
        protection=conn.execute('SELECT * FROM model_preparation_device WHERE physical_device=%s',(device,)).fetchone()
        other=conn.execute('SELECT * FROM model_preparation_device WHERE physical_device=%s',(4 if device==0 else 0,)).fetchone()
        assert protection['profile_id']==current['profile_id']and protection['protected_until']==current['ready_until']
        assert other['profile_id']is None and other['protected_until']is None
        with pytest.raises(errors.CheckViolation),conn.transaction():
            conn.execute("INSERT INTO model_preparations(id,workspace_id,user_id,idempotency_key,request_hash,capability_id,profile_id,physical_device,inventory_sha256,profile,state) VALUES(%s,'workspaceB','owner',%s,%s,%s,'wrong-device',%s,%s,'{}','queued')",('prepare_'+uuid4().hex,str(uuid4()),SHA,capability,4 if device==0 else 0,SHA))


def test_owned_parallel_original_http_requests_commit_one_receipt(cold):
    key = str(uuid4()); barrier = Barrier(4)
    def request(_):
        barrier.wait(timeout=5)
        return cold.post(key)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(request, range(4)))
    assert all(r.status_code == 202 for r in results), [r.status_code for r in results]
    assert len({r.json()['id'] for r in results}) == 1 and len(rows()) == 1
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='model.preparation_requested'").fetchone()['n'] == 1


def test_owned_key_conflict_user_hiding_and_workspace_independence(cold):
    key = str(uuid4()); a = cold.post(key); assert a.status_code == 202
    problem(cold.post(key, capability='image-flux-klein-pair-edit'), 409, 'idempotency_conflict')
    problem(cold.post(key, user='operator'), 404, 'not_found')
    problem(cold.get(a.json()['id'], user='operator'), 404, 'not_found')
    problem(cold.get(a.json()['id'], workspace='workspaceB'), 404, 'not_found')
    b = cold.post(key, workspace='workspaceB'); assert b.status_code == 202 and b.json()['id'] != a.json()['id']
    assert len(rows()) == 2


def test_owned_new_key_cannot_replace_pending_or_uncertain_original(cold):
    original = seed(state='uncertain')
    problem(cold.post(), 409, 'model_preparation_pending')
    recovered = cold.post(original['idempotency_key'])
    assert recovered.status_code == 202 and recovered.json()['id'] == original['id']
    assert rows()[0]['activation_intent'] == original['activation_intent'] and not cold.activations


def test_owned_global_queue_limit_at16_and_no_partial_audit(cold):
    for n in range(prep.MAX_PENDING):
        name = 'queue-' + str(n); add_workspace(name); seed(workspace=name)
    problem(cold.post(), 429, 'model_preparation_overloaded')
    assert len(rows()) == 16
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='model.preparation_requested'").fetchone()['n'] == 0


def test_owned_concurrent_different_workspaces_cannot_overbook_last_global_slot(cold):
    for n in range(prep.MAX_PENDING - 1):
        name = 'queue-' + str(n); add_workspace(name); seed(workspace=name)
    barrier = Barrier(2)
    def request(workspace):
        barrier.wait(timeout=5)
        return cold.post(workspace=workspace)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(request, ('workspaceA', 'workspaceB')))
    assert sorted(r.status_code for r in results) == [202, 429]
    problem(next(r for r in results if r.status_code == 429), 429, 'model_preparation_overloaded')
    assert len(rows()) == prep.MAX_PENDING
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='model.preparation_requested'").fetchone()['n'] == 1


def test_owned_hourly_limit_and_old_receipt_window(cold):
    for _ in range(8): seed(state='failed')
    problem(cold.post(), 429, 'model_preparation_rate_limited')
    add_workspace('old-history')
    for _ in range(8): seed(workspace='old-history', state='failed', created=db.now()-timedelta(hours=2))
    assert cold.post(workspace='old-history').status_code == 202


def test_owned_expired_queue_is_observed_without_get_write_then_retired_on_new_key(cold):
    old = seed(queued_until=db.now()-timedelta(seconds=2))
    got = cold.get(old['id']); assert got.status_code == 200 and got.json()['state'] == 'expired'
    assert rows()[0]['state'] == 'queued'
    assert cold.post().status_code == 202
    assert {r['state'] for r in rows()} == {'queued', 'expired'}


def test_owned_consumer_retires_expired_queue_without_activation_intent(cold):
    original = seed(queued_until=db.now()-timedelta(seconds=2))
    assert cold.worker.once() is False
    retired = rows()[0]
    assert retired['id'] == original['id'] and retired['state'] == 'expired'
    assert retired['finished_at'] is not None and retired['activation_token'] is None
    assert retired['error']['code'] == 'preparation_expired' and cold.activations == []


@pytest.mark.parametrize('mutation', [
    "UPDATE model_preparations SET request_hash=repeat('b',64) WHERE id=%s",
    "UPDATE model_preparations SET queued_until=queued_until+interval '1 minute' WHERE id=%s",
    "DELETE FROM model_preparations WHERE id=%s",
])
def test_owned_original_identity_and_receipt_deletion_rejected_by_trigger(cold, mutation):
    original = seed()
    with pytest.raises(errors.RaiseException):
        with db.transaction() as conn: conn.execute(mutation, (original['id'],))
    assert rows() == [original]


@pytest.mark.parametrize('column,expression', [
    ('activation_token', "'replacement'"), ('activation_intent', "'{}'::jsonb"),
    ('started_at', "started_at+interval '1 second'"), ('state', "'queued'"),
])
def test_owned_committed_activation_identity_cannot_be_replaced_or_requeued(cold, column, expression):
    original = seed(state='preparing')
    with pytest.raises(errors.RaiseException):
        with db.transaction() as conn:
            conn.execute('UPDATE model_preparations SET ' + column + '=' + expression + ' WHERE id=%s', (original['id'],))
    assert rows() == [original]


def test_owned_schema_uniqueness_and_activation_null_checks(cold):
    original = seed()
    with pytest.raises(errors.UniqueViolation): seed()
    with pytest.raises(errors.CheckViolation):
        with db.transaction() as conn:
            conn.execute("UPDATE model_preparations SET state='preparing' WHERE id=%s", (original['id'],))
    assert rows() == [original]


def test_owned_activation_sees_original_intent_committed_before_fake_controller(cold):
    admitted = cold.post(); assert admitted.status_code == 202
    assert cold.worker.once() is True
    current = rows()[0]
    assert current['state'] == 'ready' and cold.activations == ['text']
    assert current['activation_intent'] == cold.observed_intents[0]['activation_intent']
    assert current['activation_token'] == cold.observed_intents[0]['activation_token']
    assert cold.worker.once() is False and cold.activations == ['text']
    with db.transaction() as conn:
        device = conn.execute('SELECT * FROM model_preparation_device WHERE physical_device=0').fetchone()
        assert device['profile_id'] == current['profile_id'] and device['protected_until'] == current['ready_until']
        assert conn.execute("SELECT count(*) n FROM audit WHERE action='model.preparation_ready'").fetchone()['n'] == 1


def test_owned_lost_controller_ack_is_uncertain_then_observed_ready_without_replay(cold):
    assert cold.post().status_code == 202
    cold.activation_error = RuntimeError('synthetic_lost_controller_ack')
    with pytest.raises(RuntimeError, match='synthetic_lost_controller_ack'): cold.worker.once()
    uncertain = rows()[0]
    assert uncertain['state'] == 'uncertain' and cold.activations == ['text']
    assert cold.worker.once() is False and rows()[0] == uncertain
    cold.live = True
    assert cold.worker.once() is True
    ready = rows()[0]
    assert ready['state'] == 'ready' and cold.activations == ['text']
    assert ready['activation_intent'] == uncertain['activation_intent']
    assert ready['activation_token'] == uncertain['activation_token']
    assert cold.worker.once() is False
    assert_one_ready_audit(ready)


@pytest.mark.parametrize('state', ['preparing', 'uncertain'])
def test_owned_consumed_original_ready_recovery_never_activates(cold, state):
    original = seed(state=state); cold.live = True
    assert cold.worker.once() is True
    ready = rows()[0]
    assert ready['state'] == 'ready' and ready['activation_intent'] == original['activation_intent']
    assert ready['activation_token'] == original['activation_token'] and cold.activations == []
    assert cold.worker.once() is False
    assert_one_ready_audit(original)


def test_owned_queued_already_running_records_one_ready_audit_without_activation(cold):
    original = seed(); cold.live = True
    assert cold.worker.once() is True and cold.worker.once() is False
    assert rows()[0]['state'] == 'ready' and rows()[0]['activation_token'] is None
    assert cold.activations == []
    assert_one_ready_audit(original)


def test_owned_consumed_not_ready_requires_reconciliation_without_replay(cold):
    original = seed(state='preparing')
    assert cold.worker.once() is True
    uncertain = rows()[0]; assert uncertain['state'] == 'uncertain'
    assert cold.worker.once() is False
    assert rows()[0] == uncertain and uncertain['activation_intent'] == original['activation_intent']
    assert cold.activations == []


@pytest.mark.parametrize('mutation', [
    "DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='owner'",
    "UPDATE users SET deleted_at=now() WHERE id='owner'",
])
def test_owned_actual_user_or_membership_withdrawal_fails_unconsumed_request(cold, mutation):
    original = seed()
    with db.transaction() as conn: conn.execute(mutation)
    assert cold.worker.once() is False
    row = rows()[0]; assert row['state'] == 'failed' and row['activation_token'] is None
    assert row['error']['code'] == 'preparation_withdrawn' and cold.activations == []
    assert row['id'] == original['id']


def test_owned_expired_writer_rejects_api_and_consumed_ready_recovery(cold):
    original = seed(state='uncertain'); cold.live = True
    with db.transaction() as conn:
        conn.execute("UPDATE operations_writer_fence SET lease_until=clock_timestamp()-interval '1 second' WHERE id=1")
    assert cold.worker.once() is False and rows()[0] == original
    problem(cold.post(workspace='workspaceB'), 503, 'financial_writer_fenced')
    assert cold.activations == []


def test_owned_rejected_authoritative_idle_gate_consumes_no_intent(cold):
    original = seed(); cold.gate_error = RuntimeError('synthetic_admitted_work')
    assert cold.worker.once() is False
    assert rows() == [original] and cold.activations == []


@pytest.mark.parametrize('state', ['queued', 'preparing', 'uncertain'])
def test_owned_fault_arrives_during_health_never_promotes_ready(cold, state):
    original = seed(state=state); cold.live = True
    cold.on_health = lambda: setattr(cold, 'faults', True)
    cold.worker.once()
    row = rows()[0]
    assert row['state'] != 'ready' and row['activation_intent'] == original['activation_intent']
    assert row['activation_token'] == original['activation_token'] and cold.activations == []


def test_owned_other_profile_grace_and_busy_device_do_not_consume_intent(cold):
    original = seed()
    with db.transaction() as conn:
        conn.execute("UPDATE model_preparation_device SET profile_id='flux-klein-pair-v1',"
            "protected_until=now()+interval '30 seconds' WHERE physical_device=0")
    assert cold.worker.once() is False and rows() == [original]
    with db.transaction() as conn:
        conn.execute('UPDATE model_preparation_device SET protected_until=NULL WHERE physical_device=0')
    cold.busy = True
    assert cold.worker.once() is False and rows() == [original] and cold.activations == []


def test_owned_consumer_session_advisory_lock_excludes_second_consumer(cold):
    original = seed()
    # This is a genuine separate PG session, not a fake connection/lock result.
    with db.psycopg.connect(config.DATABASE_URL, autocommit=True) as owner:
        assert owner.execute('SELECT pg_try_advisory_lock(%s)', (consumer.SESSION_LOCK,)).fetchone()[0]
        try:
            assert cold.worker.once() is False and rows() == [original] and cold.activations == []
        finally:
            assert owner.execute('SELECT pg_advisory_unlock(%s)', (consumer.SESSION_LOCK,)).fetchone()[0]


def test_owned_terminal_ready_is_immutable_in_actual_database(cold):
    original = seed(state='ready')
    with pytest.raises(errors.RaiseException):
        with db.transaction() as conn:
            conn.execute("UPDATE model_preparations SET state='failed' WHERE id=%s", (original['id'],))
    assert rows() == [original]
