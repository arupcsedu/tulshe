"""Prepared nonce-owned SQL controls; synthetic native/input authority boundaries.

Run only through owned_postgres after root authorizes one disposable fixture.
No real provider/model/media/key profile is used. Transport is in-process HTTP;
native/case approval metadata is explicitly synthetic, never scientific evidence.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace

import httpx
import psycopg
import pytest

from . import assets, crypto, db, model_lab_scanner_bootstrap as boot, safety
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary, create


@pytest.fixture
def scanner(owned, monkeypatch):
    env = owned; created = create(env); assert created.status_code == 201, created.text
    campaign = created.json()
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s', (campaign['id'],)).fetchone()
        token = conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
        conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('bootstrap-fixture','workspaceA','Synthetic scanner SQL')")
        cfg = {'schema_version': 'synthetic-native-authority-boundary'}
        conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,status,operation)VALUES('synthetic-retained-pair','workspaceA','owner','operator',%s,'synthetic-retained-pair','synthetic-retained-pair',%s,%s,%s,'completed','production_evaluation')",
            (token, db.digest(cfg), db.jsonb(cfg), db.digest(cfg)))
        payload = {'route': 'native-story-video', 'internal_purpose': 'model_lab_production'}
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)VALUES('bootstrap-quote','workspaceA','owner','bootstrap-fixture',%s,now()+interval '1 hour')", (db.jsonb(payload),))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits)VALUES('synthetic-candidate-job','workspaceA','owner','bootstrap-fixture','bootstrap-quote','bootstrap-job',%s,%s,'completed','settled',0)", (db.digest(payload), db.jsonb(payload)))
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at)VALUES('synthetic-candidate-asset','workspaceA','bootstrap-fixture','ready','placeholder.mp4','video/mp4',10,%s,'synthetic-placeholder',now()+interval '1 day')", ('e'*64,))
    raw = env['tmp']/'synthetic-non-media'; raw.write_bytes(b'original synthetic scanner placeholder')
    sha = hashlib.sha256(raw.read_bytes()).hexdigest()
    profile = {'schema_version': boot.SCHEMA+'-profile', 'scope': {key: 'a'*64 if key.endswith(('_sha256', '_digest')) else 'synthetic-'+key
        for key in boot.SCOPE_FIELDS if key != 'head_epoch'}, 'approval': {key: 'b'*64 if key != 'case_id' else 'synthetic-case'
        for key in boot.APPROVAL_FIELDS}, 'scanner_binding': boot.scanner_binding(), 'source_sha256': boot.source_digest(),
        'boot_sha256': boot.process_identity()['boot_sha256'], 'expires_at': (db.now()+timedelta(hours=1)).isoformat(),
        'max_scans': 2, 'max_wall_seconds': 600}
    profile['scope'].update(workspace_id='workspaceA', operator_id='operator', campaign_id=row['id'], head_epoch=row['head_epoch'],
        campaign_config_sha256=row['config_sha256'], experiment_id='synthetic-retained-pair')
    path = env['tmp']/'bootstrap-profile.json'; encoded = json.dumps(profile, sort_keys=True, separators=(',', ':')).encode()
    path.write_bytes(encoded); path.chmod(0o600); pin = hashlib.sha256(encoded).hexdigest()
    child = {'id': 'synthetic-candidate-job', 'asset_id': 'synthetic-candidate-asset', 'output_sha256': sha, 'output_size_bytes': raw.stat().st_size}
    content = {'workspace_id': 'workspaceA', 'parent': {'id': 'synthetic-retained-pair', 'adapter_sha256': 'a'*64},
        'variants': {'candidate': {'child': child}}}
    asset = {'metadata': {'manifest': {'sha256': sha, 'size_bytes': raw.stat().st_size, 'mime_type': 'video/mp4'}}}
    snapshot = {'canonical': {'content': content, 'content_sha256': db.digest(content), 'assets': {'candidate': asset}},
        'body': {'input': {'prompt': 'Synthetic approved-case boundary; no native quality evidence'}},
        'subject_digest': 'f'*64, 'fingerprints': {'synthetic-native-boundary': 'c'*64}}
    # The native/case bytes are separate synthetic boundaries. Preserve actual
    # operator/current head, profile file, SQL custody, crypto and scanner calls.
    def snap(conn, _profile): boot._operator(conn, _profile); return deepcopy(snapshot)
    monkeypatch.setattr(boot, '_snapshot', snap)
    monkeypatch.setattr(boot, '_approval', lambda *_: deepcopy(snapshot['body']))
    monkeypatch.setattr(boot, '_fingerprints', lambda *_: deepcopy(snapshot['fingerprints']))
    @contextmanager
    def plaintext(_asset): yield raw
    monkeypatch.setattr(assets, 'plaintext', plaintext)
    calls = []; visibility = []; mode = {'status': 'allow', 'qualified': True}
    def handle(request):
        if request.method == 'GET':
            return httpx.Response(200, json={'ready': True, 'qualified': True, 'policy_version': 'policy-v1', 'scanner_release': 'scanner-v1'})
        content = request.read()
        if request.headers['content-type'].startswith('multipart/'):
            part = content.split(b'name="envelope"', 1)[1].split(b'\r\n\r\n', 1)[1].split(b'\r\n--', 1)[0]
            envelope = json.loads(part)
        else: envelope = json.loads(content)
        calls.append(envelope['phase'])
        with db.transaction() as conn:
            original = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_intents WHERE profile_sha256=%s AND phase=%s', (pin, envelope['phase'])).fetchone()
            visibility.append(bool(original and original['status'] == 'started' and original['intent_sha256'] == db.digest(original['intent'])))
        return httpx.Response(200, json={'subject_digest': envelope['subject_digest'], 'status': mode['status'],
            'reason_code': 'allowed' if mode['status'] == 'allow' else 'safety_block' if mode['status'] == 'block' else 'scanner_unavailable',
            'qualified': mode['qualified'], 'policy_version': 'policy-v1', 'scanner_release': 'scanner-v1'})
    transport = httpx.MockTransport(handle); original_scan = safety.scan; original_readiness = safety.readiness
    monkeypatch.setattr(safety, 'scan', lambda *a, **kw: original_scan(*a, **kw, _transport=transport))
    monkeypatch.setattr(safety, 'readiness', lambda: original_readiness(_transport=transport))
    return SimpleNamespace(env=env, path=path, pin=pin, profile=profile, snapshot=snapshot, row=row, calls=calls,
        visibility=visibility, mode=mode, execute=lambda: boot.execute_from_profile(path, pin))


def rows():
    with db.transaction() as conn: return conn.execute('SELECT * FROM model_lab_scanner_bootstrap_intents ORDER BY created_at,id').fetchall()


def test_owned_two_original_calls_have_committed_intents_visible_before_transport(scanner):
    result = scanner.execute()
    assert scanner.calls == ['input', 'output'] and scanner.visibility == [True, True]
    assert [value['status'] for value in rows()] == ['completed', 'completed']
    with db.transaction() as conn:
        result = boot.resolve(conn, result['reference'], row=scanner.row, scope_digest=scanner.profile['scope']['budget_scope_digest'])
        assert result['value'] > 0 and result['coverage']['input_and_output_observed'] is True
        assert conn.execute('SELECT count(*) n FROM model_lab_campaign_runs').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM model_lab_scientific_records').fetchone()['n'] == 0


def test_owned_unknown_original_retains_status_and_cannot_retry(scanner):
    scanner.mode.update(status='review', qualified=False)
    with pytest.raises(ValueError, match='INPUT_UNCERTAIN'): scanner.execute()
    assert [value['status'] for value in rows()] == ['incomplete'] and scanner.calls == ['input']
    with pytest.raises(ValueError, match='ORIGINAL_STATUS_ONLY'): scanner.execute()
    assert scanner.calls == ['input']


@pytest.mark.parametrize('damage', ['receipt', 'delete', 'intent'])
def test_owned_terminal_and_original_intent_are_database_immutable(scanner, damage):
    scanner.execute(); original = rows()[0]
    with pytest.raises(psycopg.Error), db.transaction() as conn:
        if damage == 'receipt': conn.execute("UPDATE model_lab_scanner_bootstrap_intents SET receipt_sha256=%s WHERE id=%s", ('0'*64, original['id']))
        elif damage == 'intent': conn.execute("UPDATE model_lab_scanner_bootstrap_intents SET intent='{}' WHERE id=%s", (original['id'],))
        else: conn.execute('DELETE FROM model_lab_scanner_bootstrap_intents WHERE id=%s', (original['id'],))
    assert rows()[0] == original


def test_owned_stable_owner_and_counter_fences_survive_new_profile(scanner):
    scanner.execute()
    with db.transaction() as conn: collection = conn.execute('SELECT * FROM model_lab_scanner_bootstrap_collections').fetchone()
    with pytest.raises(psycopg.Error), db.transaction() as conn:
        conn.execute('INSERT INTO model_lab_scanner_bootstrap_collections(profile_sha256,owner_key,workspace_id,campaign_id,experiment_id,head_epoch,profile,attestation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
            ('0'*64, collection['owner_key'], collection['workspace_id'], collection['campaign_id'], collection['experiment_id'], collection['head_epoch'], db.jsonb(collection['profile']), db.jsonb(collection['attestation'])))
    with pytest.raises(psycopg.Error), db.transaction() as conn:
        conn.execute('UPDATE model_lab_scanner_bootstrap_collections SET reserved_scans=1 WHERE profile_sha256=%s', (scanner.pin,))


def test_owned_real_staff_revocation_blocks_before_provider(scanner):
    with db.transaction() as conn: conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
    with pytest.raises(ValueError, match='CURRENT_STAFF'): scanner.execute()
    assert not scanner.calls and not rows()


def test_owned_new_ciphertexts_are_present_in_key_reference_inventory(scanner):
    from infra import key_lifecycle
    scanner.execute()
    assert ('model_lab_scanner_bootstrap_collections', 'attestation', None) in key_lifecycle.ENCRYPTED_DB_FIELDS
    assert ('model_lab_scanner_bootstrap_intents', 'receipt', None) in key_lifecycle.ENCRYPTED_DB_FIELDS
    result = key_lifecycle.inventory(keyrings=[scanner.env['tmp']/'keys'],
        object_root=scanner.env['tmp']/'empty-objects', backup_root=scanner.env['tmp']/'empty-backups')
    assert not result['invalid_encrypted_headers'] and sum(result['key_reference_counts'].values()) >= 5


def test_owned_started_original_is_a_key_retirement_writer_window(scanner):
    from infra import key_lifecycle
    with db.transaction() as conn:
        attested = boot._collection(conn, scanner.profile, scanner.path, scanner.pin, scanner.snapshot)
    boot._begin(attested, 'input')
    unused = scanner.env['tmp']/'synthetic-unused-retirement-keyring'; crypto.create_keyring(unused)
    ring = crypto.Keyring(unused); retired_id = ring.read()[0]; ring.rotate()
    with pytest.raises(ValueError, match='Quiesce ModelLab parents'):
        key_lifecycle.retire(unused, retired_id, object_root=scanner.env['tmp']/'empty-objects',
            backup_root=scanner.env['tmp']/'empty-backups')
    assert retired_id in ring.read()[1] and not scanner.calls
