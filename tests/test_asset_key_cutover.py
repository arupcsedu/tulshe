"""Own temporary ciphertext and fake-transaction mechanics, never live SQL/KMS."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import sys

import pytest

PROJECT = next(parent for parent in Path(__file__).resolve().parents
               if (parent / 'services/api/key_migration.py').is_file())
sys.path.insert(0, str(PROJECT))
from services.api import crypto, key_migration as km

SOURCE = Path(__file__).resolve().parents[1] / 'services/api/asset_key_cutover.py'
if SOURCE == PROJECT / 'services/api/asset_key_cutover.py':
    from services.api import asset_key_cutover as m
else:
    spec = importlib.util.spec_from_file_location('services.api.asset_key_cutover_candidate', SOURCE)
    m = importlib.util.module_from_spec(spec); sys.modules[spec.name] = m; spec.loader.exec_module(m)


def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    path.write_bytes(raw); path.chmod(0o600)


class Result:
    def __init__(self, value): self.value = value
    def fetchone(self): return deepcopy(self.value)


class FakeDB:
    def __init__(self, row):
        self.row = deepcopy(row); self.record = None; self.audits = {}
        self.fence = {'active_cell': 'fixture-writer', 'epoch': 7, 'valid': True}
        self.staff = True; self.calls = []; self.fail_update = False

    @contextmanager
    def transaction(self):
        before = deepcopy((self.row, self.record, self.audits))
        try: yield self
        except BaseException:
            self.row, self.record, self.audits = before
            raise

    def execute(self, sql, args=()):
        self.calls.append(sql)
        if sql.startswith('SELECT active_cell'): return Result(self.fence)
        if sql.startswith('SELECT id FROM users'): return Result({'id': args[0]} if self.staff else None)
        if sql.startswith('SELECT id FROM workspaces'): return Result({'id': args[0]})
        if sql.startswith('SELECT * FROM assets'):
            return Result(self.row if self.row and (self.row['id'], self.row['workspace_id']) == args else None)
        if sql.startswith('SELECT * FROM asset_key_cutovers'): return Result(self.record)
        if sql.startswith('SELECT workspace_id,user_id'): return Result(self.audits.get(args[0]))
        if sql.startswith('INSERT INTO asset_key_cutovers'):
            assert self.record is None
            self.record = dict(zip(('id', 'workspace_id', 'asset_id', 'operator_id', 'intent_sha256'), args[:5]))
            self.record.update(intent=deepcopy(args[5].obj), state='prepared', rollback_authorization_sha256=None); return Result(None)
        if sql.startswith('UPDATE assets'):
            before = {k: v for k, v in m.canonical_row(self.row).items() if k not in {'created_at', 'expires_at'}}
            if self.fail_update or args[4].obj != before or self.row['created_at'] != args[5] or self.row['expires_at'] != args[6]:
                return Result(None)
            self.row.update(object_key=args[0], metadata=deepcopy(args[1].obj)); return Result(self.row)
        if sql.startswith('UPDATE asset_key_cutovers'):
            assert self.record['state'] == args[3]
            self.record.update(state=args[0], rollback_authorization_sha256=args[1]); return Result(None)
        if sql.startswith('INSERT INTO audit'):
            assert args[0] not in self.audits
            self.audits[args[0]] = dict(zip(('workspace_id', 'user_id', 'action', 'resource_id'), args[1:5]))
            self.audits[args[0]]['detail'] = deepcopy(args[5].obj); return Result(None)
        raise AssertionError(sql)


@pytest.fixture
def fixture(tmp_path):
    tmp_path.chmod(0o700)
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    objects = tmp_path / 'objects'; objects.mkdir(mode=0o700)
    context = 'artifact:workspaceA:assetA'
    clear = (b'private-real-AES-fixture\x00' * 4096) + b'end'
    old_keys = {'old_key': b'1' * 32}; new_keys = {'new_key': b'2' * 32}
    source = objects / 'original' / 'assetA'; target = objects / 'bundle' / 'objects' / '0000.envelope'
    old_cipher = km.encode(clear, 'envelope', context, 'old_key', old_keys['old_key'])
    new_cipher = km.encode(clear, 'envelope', context, 'new_key', new_keys['new_key'])
    write(source, old_cipher); write(target, new_cipher)
    (objects / 'bundle').chmod(0o700)
    rings = {}; ring_specs = {}
    import base64
    for name, (active, keys) in {'source': ('old_key', old_keys), 'target': ('new_key', new_keys),
                                'serving': ('new_key', {**old_keys, **new_keys})}.items():
        path = tmp_path / 'rings' / (name + '.json')
        write(path, km.packed({'version': 1, 'active': active,
              'keys': {k: base64.b64encode(v).decode() for k, v in keys.items()}}))
        rings[name] = crypto.Keyring(path)
        ring_specs[name] = {'file': str(path), 'sha256': km.sha(path.read_bytes())}
    metadata = {'storage_backend': 'local', 'safety_case_id': 'inert_allow', 'retained': {'x': [1, 2]},
        'encryption': {'algorithm': 'AES-256-GCM-chunked-v1', 'key_id': 'old_key',
            'plaintext_size': len(clear), 'plaintext_sha256': km.sha(clear),
            'ciphertext_size': len(old_cipher), 'ciphertext_sha256': km.sha(old_cipher)}}
    row = {'id': 'assetA', 'workspace_id': 'workspaceA', 'project_id': 'projectA', 'status': 'ready',
        'filename': 'private.png', 'mime_type': 'image/png', 'size_bytes': len(clear),
        'checksum': km.sha(clear), 'object_key': 'original/assetA', 'metadata': metadata,
        'created_at': (now - timedelta(hours=1)).isoformat(), 'expires_at': (now + timedelta(hours=4)).isoformat()}
    receipt = {'schema_version': km.VERSION, 'source_ciphertexts_retained': True,
        'source_keys_retained': True, 'retirement_ready': False,
        'objects': [{'output': target.name, 'kind': 'envelope', 'path': 'original/assetA',
            'context_sha256': crypto._context(context), 'source_ciphertext_sha256': km.sha(old_cipher),
            'destination_ciphertext_sha256': km.sha(new_cipher), 'source_key_id': 'old_key',
            'target_key_id': 'new_key', 'plaintext_sha256': km.sha(clear), 'plaintext_size': len(clear)}]}
    receipt_path = objects / 'bundle' / 'receipt.json'; write(receipt_path, km.packed(receipt))
    profile = {'schema_version': m.VERSION, 'operation_id': 'owned_fixture_1', 'approved': True,
        'source_quiescent': True, 'expires_at': (now + timedelta(hours=2)).isoformat(),
        'operator_id': 'staffA', 'writer': {'cell': 'fixture-writer', 'epoch': 7}, 'object_root': str(objects),
        'copy_receipt': {'file': str(receipt_path), 'sha256': km.sha(receipt_path.read_bytes()), 'output': target.name},
        'asset': row, 'target_object_key': 'bundle/objects/0000.envelope', 'keyrings': ring_specs}
    profile_path = tmp_path / 'approval' / 'profile.json'; write(profile_path, km.packed(profile))
    class State:
        def approval(self):
            return m.Approval(profile_path, km.sha(profile_path.read_bytes()), readers=rings, clock=lambda: self.now,
                              rollback_permit=getattr(self,'permit',None))
        def run(self, phase, **kwargs):
            with self.db.transaction():
                permit=getattr(self,'permit',None)
                if permit is not None:kwargs.setdefault('request_key',permit.value['request_key'])
                return m.transition(self.db, self.approval(), phase, operator_id=kwargs.pop('operator_id',permit.value['operator_id']if permit else'staffA'),
                                    safe=kwargs.pop('safe', lambda *_: None), **kwargs)
        def rewrite(self): write(profile_path, km.packed(self.profile))
    s = State(); s.now = now; s.db = FakeDB(row); s.profile = profile; s.path = profile_path
    s.rings = rings; s.source = source; s.target = target; s.receipt = receipt_path; s.clear = clear
    return s


def test_actual_aes_cutover_rollback_and_recovery_preserve_all_original_bytes(fixture):
    s = fixture; before = {p: p.read_bytes() for p in (s.source, s.target, s.receipt, s.path, *(r.path for r in s.rings.values()))}
    assert s.run('prepared')['state'] == 'prepared'
    assert s.run('prepared')['recovered_commit'] is True
    result = s.run('cutover'); assert result['state'] == 'cutover' and not result['recovered_commit']
    assert s.db.row['object_key'] == s.profile['target_object_key']
    # Ordinary application decryptor accepts the served target with BOTH-key ring.
    out = s.path.parent / 'owned-decrypted-fixture'
    crypto.decrypt_file(s.target, out, context='artifact:workspaceA:assetA', keyring=s.rings['serving'])
    assert out.read_bytes() == s.clear; out.unlink()
    assert s.run('cutover')['recovered_commit'] is True
    assert s.run('rolled_back')['state'] == 'rolled_back'
    assert s.db.row == s.profile['asset'] and s.run('rolled_back')['recovered_commit']
    assert all(p.read_bytes() == raw for p, raw in before.items())
    assert len(s.db.audits) == 3 and not result['retirement_ready'] and not result['managed_kms_qualified']
    assert not any('private-real-AES-fixture' in str(v) for v in s.db.audits.values())


@pytest.mark.parametrize('phase', ['prepared', 'cutover', 'rolled_back'])
def test_lost_commit_ack_resumes_exact_ledger_without_duplicate_audit(fixture, phase):
    s = fixture
    for previous in ['prepared', 'cutover', 'rolled_back']:
        result = s.run(previous)
        if previous == phase: break
    # Lost ACK occurs AFTER the fixture transaction has committed.
    audits = deepcopy(s.db.audits); row = deepcopy(s.db.row)
    replay = s.run(phase)
    assert replay['recovered_commit'] is True and s.db.audits == audits and s.db.row == row


@pytest.mark.parametrize('phase', ['prepared', 'cutover', 'rolled_back'])
def test_exception_after_sql_rolls_back_row_ledger_and_audit(fixture, phase):
    s = fixture
    if phase in {'cutover', 'rolled_back'}: s.run('prepared')
    if phase == 'rolled_back': s.run('cutover')
    before = deepcopy((s.db.row, s.db.record, s.db.audits))
    def fail(where, _):
        if where == 'after_sql': raise RuntimeError('owned injected commit failure')
    with pytest.raises(RuntimeError): s.run(phase, hook=fail)
    assert (s.db.row, s.db.record, s.db.audits) == before


@pytest.mark.parametrize('field,value', [('status','deleted'), ('status','expired'), ('status','rejected'),
    ('project_id','other'), ('object_key','other'), ('checksum','f'*64), ('size_bytes',10),
    ('filename','changed'), ('mime_type','other'), ('expires_at','2027-01-01T00:00:00+00:00')])
@pytest.mark.parametrize('phase', ['cutover','rolled_back'])
def test_cas_never_resurrects_or_overwrites_current_row(fixture, field, value, phase):
    s = fixture; s.run('prepared')
    if phase == 'rolled_back': s.run('cutover')
    s.db.row[field] = value; before = deepcopy(s.db.row)
    with pytest.raises(km.MigrationError, match='asset_compare_and_swap_conflict'): s.run(phase)
    assert s.db.row == before


def test_unrelated_metadata_change_prevents_rollback(fixture):
    s = fixture; s.run('prepared'); s.run('cutover'); s.db.row['metadata']['moderation'] = 'withdrawn'
    with pytest.raises(km.MigrationError, match='asset_compare_and_swap_conflict'): s.run('rolled_back')


@pytest.mark.parametrize('field,value', [('active_cell','other'), ('epoch',8), ('valid',False)])
def test_writer_handoff_blocks_stale_operator_even_when_app_fence_optional(fixture, field, value, monkeypatch):
    monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED', raising=False)
    s = fixture; s.run('prepared'); s.db.fence[field] = value
    with pytest.raises(km.MigrationError, match='writer_fenced'): s.run('cutover')


@pytest.mark.parametrize('change', ['lease','staff','row','file'])
def test_boundary_recheck_after_expensive_safety_or_authentication(fixture, change):
    s = fixture; s.run('prepared')
    def callback(_conn, _row):
        if change == 'lease': s.db.fence['valid'] = False
        elif change == 'staff': s.db.staff = False
        elif change == 'row': s.db.row['metadata']['changed'] = True
        else: s.target.chmod(0o640)
    with pytest.raises(km.MigrationError): s.run('cutover', safe=callback)
    assert s.db.record['state'] == 'prepared'


@pytest.mark.parametrize('name', ['source','target','receipt','profile'])
@pytest.mark.parametrize('kind', ['replace','symlink','mode','corrupt'])
def test_frozen_file_and_namespace_change_refuse_without_cas(fixture, name, kind):
    s = fixture; s.run('prepared')
    path = {'source':s.source, 'target':s.target, 'receipt':s.receipt, 'profile':s.path}[name]
    raw = path.read_bytes()
    if kind == 'replace': path.unlink(); write(path, raw)
    elif kind == 'symlink':
        moved = path.with_name(path.name+'.held'); path.rename(moved); path.symlink_to(moved)
    elif kind == 'mode': path.chmod(0o640)
    else: write(path, raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises((km.MigrationError, OSError)): s.run('cutover')
    assert s.db.record['state'] == 'prepared' and s.db.row == s.profile['asset']


def test_detached_target_directory_cannot_be_accepted_as_original_output(fixture):
    s = fixture; s.run('prepared'); original = s.target.parent; held = original.with_name('held')
    original.rename(held); original.mkdir(mode=0o700); write(s.target, (held/s.target.name).read_bytes())
    with pytest.raises(km.MigrationError, match='operation_intent_conflict'): s.run('cutover')
    assert (held/s.target.name).exists() and s.target.exists()


@pytest.mark.parametrize('which', ['source','target','serving'])
def test_keyring_replacement_with_same_bytes_does_not_adopt_new_inode(fixture, which):
    s=fixture; s.run('prepared'); path=s.rings[which].path; raw=path.read_bytes(); path.unlink(); write(path,raw)
    with pytest.raises(km.MigrationError, match='operation_intent_conflict'): s.run('cutover')


def test_serving_keyring_must_already_have_original_and_new_keys(fixture):
    s=fixture; s.profile['keyrings']['serving']=deepcopy(s.profile['keyrings']['target'])
    s.rings['serving']=s.rings['target']; s.rewrite()
    with pytest.raises(km.MigrationError, match='serving_keys_not_ready'): s.run('prepared')


@pytest.mark.parametrize('change', ['context','source_sha','target_sha','plaintext','target_key'])
def test_copy_receipt_cannot_override_real_aes_row_context_or_bytes(fixture, change):
    s=fixture; receipt=km.strict(s.receipt.read_bytes()); entry=receipt['objects'][0]
    field={'context':'context_sha256','source_sha':'source_ciphertext_sha256','target_sha':'destination_ciphertext_sha256',
           'plaintext':'plaintext_sha256','target_key':'target_key_id'}[change]
    entry[field]='other' if change=='target_key' else 'f'*64
    write(s.receipt,km.packed(receipt)); s.profile['copy_receipt']['sha256']=km.sha(s.receipt.read_bytes()); s.rewrite()
    with pytest.raises(km.MigrationError): s.run('prepared')


def test_genuine_wrong_context_envelopes_rejected_even_with_updated_receipt(fixture):
    s=fixture; receipt=km.strict(s.receipt.read_bytes())
    raw=km.encode(s.clear,'envelope','artifact:workspaceB:assetA','new_key',b'2'*32)
    write(s.target,raw); receipt['objects'][0]['destination_ciphertext_sha256']=km.sha(raw)
    write(s.receipt,km.packed(receipt));s.profile['copy_receipt']['sha256']=km.sha(s.receipt.read_bytes());s.rewrite()
    with pytest.raises(km.MigrationError,match='envelope_header_invalid'):s.run('prepared')


def test_no_rollback_after_retained_original_corruption(fixture):
    s=fixture;s.run('prepared');s.run('cutover');raw=s.source.read_bytes();write(s.source,raw[:-1]+b'X')
    with pytest.raises(km.MigrationError):s.run('rolled_back')
    assert s.db.record['state']=='cutover'


@pytest.mark.parametrize('phase', ['cutover','rolled_back'])
def test_phase_requires_recorded_predecessor(fixture,phase):
    with pytest.raises(km.MigrationError,match='prepare_original_required'):fixture.run(phase)


def test_rollback_is_terminal_no_second_cutover(fixture):
    s=fixture;s.run('prepared');s.run('cutover');s.run('rolled_back')
    with pytest.raises(km.MigrationError,match='transition_not_permitted'):s.run('cutover')


@pytest.mark.parametrize('mutation', ['intent','audit','authority'])
def test_recovery_requires_exact_immutable_intent_and_atomic_audit(fixture,mutation):
    s=fixture;s.run('prepared');s.run('cutover')
    if mutation=='intent':s.db.record['intent']['source_keys_retained']=False
    elif mutation=='authority':s.db.record['operator_id']='other'
    else:s.db.audits.pop(m._audit_id(s.profile['operation_id'],'cutover'))
    with pytest.raises(km.MigrationError):s.run('cutover')


def test_prepared_replay_still_checks_current_safety(fixture):
    s=fixture;s.run('prepared')
    def deny(*_):raise km.MigrationError('actual_safety_changed')
    with pytest.raises(km.MigrationError,match='actual_safety_changed'):s.run('prepared',safe=deny)


def test_approval_and_hosted_asset_expiry_are_bounded_even_on_recovery(fixture):
    s=fixture;s.run('prepared');s.now+=timedelta(hours=3)
    with pytest.raises(km.MigrationError,match='approval_expired_or_unbounded'):s.run('prepared')


def test_sql_cas_failure_is_atomic(fixture):
    s=fixture;s.run('prepared');s.db.fail_update=True
    with pytest.raises(km.MigrationError,match='asset_compare_and_swap_conflict'):s.run('cutover')
    assert s.db.record['state']=='prepared' and len(s.db.audits)==1


def test_lock_order_matches_existing_financial_workspace_then_writer_then_asset(fixture):
    s=fixture;s.run('prepared');calls=s.db.calls
    assert calls[0].startswith('SELECT id FROM users')
    assert next(i for i,q in enumerate(calls)if q.startswith('SELECT id FROM workspaces')) < next(
        i for i,q in enumerate(calls)if q.startswith('SELECT active_cell')) < next(
        i for i,q in enumerate(calls)if q.startswith('SELECT * FROM assets'))


@pytest.mark.parametrize('mode',['truncated','trailing','corrupt_final'])
def test_stream_auth_requires_final_tag_and_no_trailing_bytes(fixture,mode):
    raw=fixture.source.read_bytes()
    raw={'truncated':raw[:-10],'trailing':raw+b'extra','corrupt_final':raw[:-1]+bytes([raw[-1]^1])}[mode]
    with pytest.raises(km.MigrationError):m.envelope_digest(raw,{'old_key':b'1'*32},'artifact:workspaceA:assetA')


def test_unknown_row_column_requires_schema_review(fixture):
    fixture.db.row['future_column']='unreviewed'
    with pytest.raises(km.MigrationError,match='asset_schema_changed'):fixture.run('prepared')


def test_standard_current_asset_guard_receives_database_datetimes(fixture):
    s=fixture
    for key in ('created_at','expires_at'):s.db.row[key]=km.date(s.db.row[key])
    observed=[]
    def guard(_conn,row):
        observed.append(row)
        assert isinstance(row['expires_at'],datetime)
    s.run('prepared',safe=guard)
    assert len(observed)==2


def test_profile_or_source_details_are_not_returned_to_browser(fixture):
    value=fixture.run('prepared');raw=km.packed(value)
    assert b'filename'not in raw and b'workspaceA'not in raw and str(fixture.path).encode()not in raw
    assert fixture.profile['asset']['checksum'].encode()not in raw


def test_web_session_recheck_after_sql_cannot_commit_revoked_authority(fixture):
    s=fixture;s.run('prepared');calls=[]
    def auth(_):
        calls.append(1)
        if len(calls)==4:raise km.MigrationError('operator_session_expired')
    with pytest.raises(km.MigrationError,match='operator_session_expired'):s.run('cutover',reauthorize=auth)
    assert s.db.record['state']=='prepared'and len(s.db.audits)==1


def new_permit(s, **changes):
    from uuid import uuid4
    value={'schema_version':'local-asset-key-rollback-permit-v1','approved':True,'source_quiescent':True,
        'operation_id':s.profile['operation_id'],'original_profile_sha256':km.sha(s.path.read_bytes()),
        'intent_sha256':s.db.record['intent_sha256'],'operator_id':'replacement_staff',
        'writer':{'cell':'replacement-writer','epoch':8},'expires_at':(s.now+timedelta(minutes=30)).isoformat(),
        'request_key':str(uuid4()),**changes}
    path=s.path.parent.parent/'rollback-approval'/'permit.json';write(path,km.packed(value))
    s.permit=m.RollbackPermit(path,km.sha(path.read_bytes()),clock=lambda:s.now)
    return s.permit


def handed_off(s):
    s.run('prepared');s.run('cutover');s.now+=timedelta(hours=3)
    s.db.fence={'active_cell':'replacement-writer','epoch':8,'valid':True}
    return new_permit(s)


def test_separate_finite_permit_authorizes_new_epoch_after_original_expiry(fixture):
    s=fixture;original=s.path.read_bytes();permit=handed_off(s)
    result=s.run('rolled_back')
    assert result['state']=='rolled_back'and s.path.read_bytes()==original
    assert s.db.record['rollback_authorization_sha256']==permit.sha256
    event=s.db.audits[m._audit_id(s.profile['operation_id'],'rolled_back')]
    assert event['user_id']=='replacement_staff'and event['detail']['writer']['epoch']==8
    assert s.run('rolled_back')['recovered_commit']is True
    assert s.db.row==s.profile['asset']


def test_original_profile_does_not_gain_evergreen_authority_after_handoff(fixture):
    s=fixture;handed_off(s);s.permit=None
    with pytest.raises(km.MigrationError):s.run('rolled_back')
    assert s.db.record['state']=='cutover'


@pytest.mark.parametrize('phase',['prepared','cutover'])
def test_rollback_permit_cannot_prepare_or_reactivate_target(fixture,phase):
    s=fixture;handed_off(s)
    with pytest.raises(km.MigrationError,match='rollback_permit_is_not_cutover_authority'):s.run(phase)
    assert s.db.record['state']=='cutover'


@pytest.mark.parametrize('mutation', ['operator','cell','epoch','intent','profile','request','expiry','source','new_metadata','tombstone'])
def test_permit_binds_exact_original_scope_and_current_writer_without_resurrection(fixture,mutation):
    s=fixture;handed_off(s);kwargs={}
    if mutation=='operator':kwargs['operator_id']='staffA'
    elif mutation=='cell':s.db.fence['active_cell']='foreign'
    elif mutation=='epoch':s.db.fence['epoch']=9
    elif mutation=='intent':new_permit(s,intent_sha256='f'*64)
    elif mutation=='profile':new_permit(s,original_profile_sha256='f'*64)
    elif mutation=='request':kwargs['request_key']='not-original'
    elif mutation=='expiry':s.now+=timedelta(minutes=31)
    elif mutation=='source':write(s.source,s.source.read_bytes()[:-1]+b'X')
    elif mutation=='new_metadata':s.db.row['metadata']['moderation']='changed'
    else:s.db.row['status']='deleted'
    with pytest.raises(km.MigrationError):s.run('rolled_back',**kwargs)
    assert s.db.record['state']=='cutover'


def test_new_permit_still_cannot_restore_expired_asset(fixture):
    s=fixture;handed_off(s);s.now+=timedelta(hours=2);new_permit(s)
    with pytest.raises(km.MigrationError,match='asset_expired'):s.run('rolled_back')


def test_lost_rollback_ack_requires_same_original_permit_and_uuid(fixture):
    s=fixture;permit=handed_off(s);s.run('rolled_back');original=permit.path.read_bytes()
    new_permit(s)
    with pytest.raises(km.MigrationError,match='rollback_recovery_authority_changed'):s.run('rolled_back')
    write(permit.path,original)
    # Replacing the old permit inode is deliberately not automatically adopted.
    with pytest.raises(km.MigrationError):s.permit=permit;s.run('rolled_back')


@pytest.mark.parametrize('moment',['after_safety','after_sql'])
def test_permit_changed_at_mutation_boundary_rolls_back_everything(fixture,moment):
    s=fixture;permit=handed_off(s)
    def replace(where,_):
        if where==moment:write(permit.path,permit.path.read_bytes())
    with pytest.raises(km.MigrationError,match='rollback_permit_changed'):s.run('rolled_back',hook=replace)
    assert s.db.record['state']=='cutover'and len(s.db.audits)==2


def synthetic_wrapped_readers(s):
    """Real existing wrapped-reader protocol, explicitly fake cloud authority."""
    import base64
    from services.api import kms_keyring as kms
    arn='arn:aws:kms:us-east-1:123456789012:key/12345678-1234-1234-1234-123456789abc'
    class FakeKMS:
        enabled=True
        def __init__(self):self.calls=[];self.values={}
        def describe_key(self,**kwargs):
            self.calls.append('describe')
            return {'KeyMetadata':{'Arn':arn,'AWSAccountId':'123456789012','KeyManager':'CUSTOMER',
                'Enabled':self.enabled,'KeyState':'Enabled'if self.enabled else'Disabled',
                'KeyUsage':'ENCRYPT_DECRYPT','KeySpec':'SYMMETRIC_DEFAULT'}}
        def decrypt(self,**kwargs):
            self.calls.append('decrypt');name,clear=self.values[kwargs['CiphertextBlob']]
            assert kwargs['KeyId']==arn and kwargs['EncryptionContext']==kms.context('cutover-test',name)
            return {'KeyId':arn,'Plaintext':clear,'EncryptionAlgorithm':'SYMMETRIC_DEFAULT'}
    provider=FakeKMS()
    for role,keys in [('target',{'new_key':b'2'*32}),('serving',{'old_key':b'1'*32,'new_key':b'2'*32})]:
        mapping={}
        for name,clear in keys.items():
            blob=('FAKE-KMS-ONLY-'+role+'-'+name).encode();provider.values[blob]=(name,clear)
            mapping[name]=base64.b64encode(blob).decode()
        path=s.path.parent.parent/'wrapped'/f'{role}.json'
        write(path,km.packed({'version':1,'backend':'aws-kms','region':'us-east-1','key_arn':arn,
            'environment':'cutover-test','active':'new_key','keys':mapping}))
        s.rings[role]=kms.KMSKeyring(path,region='us-east-1',key_arn=arn,environment='cutover-test',client=provider)
        s.profile['keyrings'][role]={'file':str(path),'sha256':km.sha(path.read_bytes())}
    s.rewrite();return provider


def test_real_aes_local_to_wrapped_protocol_cutover_and_rollback_keep_cloud_claim_false(fixture):
    s=fixture;provider=synthetic_wrapped_readers(s)
    for phase in ('prepared','cutover','rolled_back'):
        result=s.run(phase);assert result['managed_kms_qualified']is False
    assert provider.calls.count('describe')==6 and provider.calls.count('decrypt')==9


def test_revoked_synthetic_kms_key_blocks_before_metadata_cutover(fixture):
    s=fixture;provider=synthetic_wrapped_readers(s);s.run('prepared');provider.enabled=False
    with pytest.raises(crypto.EncryptionError):s.run('cutover')
    assert s.db.record['state']=='prepared'and s.db.row==s.profile['asset']


def test_pending_legacy_cleanup_cannot_be_adopted_as_rollback_inventory(fixture):
    s=fixture;s.profile['asset']['metadata']['previous_object_keys']=['legacy']
    s.rewrite()
    with pytest.raises(km.MigrationError,match='legacy_rekey_cleanup_pending'):s.run('prepared')


def test_serving_writer_must_already_encrypt_new_objects_under_target_active_key(fixture):
    s=fixture;path=s.rings['serving'].path;value=km.strict(path.read_bytes());value['active']='old_key'
    write(path,km.packed(value));s.profile['keyrings']['serving']['sha256']=km.sha(path.read_bytes());s.rewrite()
    with pytest.raises(km.MigrationError,match='serving_keys_not_ready'):s.run('prepared')
