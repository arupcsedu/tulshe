"""Real local AES migrations with an injected KMS protocol, never AWS/SQL/GPU."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

import pytest

from services.api import crypto, kms_keyring as kms

MODULE = Path(__file__).resolve().parents[1] / 'services/api/key_migration.py'
spec = importlib.util.spec_from_file_location('services.api.key_migration', MODULE)
migration = importlib.util.module_from_spec(spec); sys.modules[spec.name] = migration; spec.loader.exec_module(migration)
REGION = 'us-east-1'
ARN = 'arn:aws:kms:us-east-1:123456789012:key/12345678-1234-1234-1234-123456789abc'
PINS = {'region': REGION, 'key_arn': ARN, 'environment': 'migration-test'}


class FakeKMS:
    """Explicit synthetic provider authority; encryption under test is genuine."""
    def __init__(self): self.values = {}; self.calls = []; self.failure = False
    def describe_key(self, **kwargs):
        self.calls.append('describe')
        if self.failure: raise RuntimeError('PRIVATE_VENDOR_ERROR')
        return {'KeyMetadata': {'Arn': ARN, 'AWSAccountId': '123456789012', 'KeyManager': 'CUSTOMER',
                 'Enabled': True, 'KeyState': 'Enabled', 'KeyUsage': 'ENCRYPT_DECRYPT', 'KeySpec': 'SYMMETRIC_DEFAULT'}}
    def generate_data_key(self, **kwargs):
        clear = os.urandom(32); wrapped = b'FAKE-KMS-ONLY-' + os.urandom(20)
        self.values[wrapped] = (kwargs['EncryptionContext'], clear)
        return {'KeyId': ARN, 'Plaintext': clear, 'CiphertextBlob': wrapped}
    def decrypt(self, **kwargs):
        self.calls.append('decrypt')
        if self.failure: raise RuntimeError('PRIVATE_VENDOR_ERROR')
        context, clear = self.values[kwargs['CiphertextBlob']]
        assert kwargs['EncryptionContext'] == context and kwargs['KeyId'] == ARN
        return {'KeyId': ARN, 'Plaintext': clear, 'EncryptionAlgorithm': 'SYMMETRIC_DEFAULT'}


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def private(path, raw): path.write_bytes(raw); path.chmod(0o600); return path

def write_profile(path, value):
    return private(path, json.dumps(value, sort_keys=True).encode() + b'\n')


@pytest.fixture
def world(tmp_path, monkeypatch):
    tmp_path.chmod(0o700); source = tmp_path / 'source'; source.mkdir(mode=0o700)
    crypto.create_keyring(tmp_path / 'local.json'); source_ring = crypto.Keyring(tmp_path / 'local.json')
    clear = b'Original private fixture, no customer data.\n' * 2500
    plain = private(tmp_path / 'fixture', clear)
    context = 'artifact:fixture-workspace:fixture-object'
    crypto.encrypt_file(plain, source / 'object.enc', context=context, keyring=source_ring)
    record_context = 'research-stage:fixture:job:source'
    record = crypto.seal_json({'unicode': '\u09ac\u09be\u0982\u09b2\u09be', 'facts': [1, 2, 3]}, context=record_context, keyring=source_ring)
    private(source / 'record.json', json.dumps(record).encode())
    provider = FakeKMS(); kms.provision(tmp_path / 'wrapped.json', client=provider, **PINS); provider.calls.clear()
    entries = [{'path': name, 'kind': kind, 'context': ctx, 'sha256': digest(source / name)}
               for name, kind, ctx in [('object.enc', 'envelope', context), ('record.json', 'sealed-json', record_context)]]
    value = {'schema_version': migration.VERSION, 'approved': True, 'source_quiescent': True,
             'migration_id': 'fixture-migration', 'expires_at': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
             'source_root': str(source), 'source_keyring_file': str(tmp_path / 'local.json'),
             'source_keyring_sha256': digest(tmp_path / 'local.json'),
             'target': {'file': str(tmp_path / 'wrapped.json'), 'sha256': digest(tmp_path / 'wrapped.json'), **PINS},
             'destination': str(tmp_path / 'migration'), 'max_object_bytes': 2 * 1024**2,
             'max_total_bytes': 4 * 1024**2, 'max_kms_sdk_calls': 64, 'entries': entries}
    approval = write_profile(tmp_path / 'approval.json', value)
    monkeypatch.setenv('TULSHE_KEY_MIGRATION_ENABLED', '1')
    return {'root': tmp_path, 'source': source, 'provider': provider, 'profile': approval, 'value': value,
            'clear': clear, 'context': context, 'record_context': record_context,
            'source_bytes': {p.name: p.read_bytes() for p in source.iterdir()},
            'key_bytes': (tmp_path / 'local.json').read_bytes(), 'target_bytes': (tmp_path / 'wrapped.json').read_bytes()}


def run(world, **kwargs): return migration.migrate(world['profile'], client=world['provider'], **kwargs)
def receipt(world): return json.loads((world['root'] / 'migration/receipt.json').read_bytes())

def assert_originals(world):
    assert {p.name: p.read_bytes() for p in world['source'].iterdir()} == world['source_bytes']
    assert (world['root'] / 'local.json').read_bytes() == world['key_bytes']
    assert (world['root'] / 'wrapped.json').read_bytes() == world['target_bytes']


def test_genuine_file_and_record_reencryption_preserves_originals_and_private_plaintext(world):
    result = run(world); report = receipt(world)
    assert result['status'] == 'COPIED_AND_VERIFIED' and result['objects'] == 2
    assert not any(result[k] for k in ('source_overwritten', 'plaintext_written', 'deployment_switched', 'retirement_ready', 'managed_kms_qualified', 'production_eligible'))
    target = kms.KMSKeyring(world['root'] / 'wrapped.json', client=world['provider'], **PINS)
    for row in report['objects']:
        path = world['root'] / 'migration/objects' / row['output']
        assert path.stat().st_mode & 0o777 == 0o600
        if row['kind'] == 'envelope':
            dest = world['root'] / 'manual-authorized-decode'
            crypto.decrypt_file(path, dest, context=world['context'], keyring=target)
            assert dest.read_bytes() == world['clear']
        else:
            assert crypto.open_json(json.loads(path.read_bytes()), context=world['record_context'], keyring=target) == {'unicode': '\u09ac\u09be\u0982\u09b2\u09be', 'facts': [1, 2, 3]}
    assert report['source_ciphertexts_retained'] and report['source_keys_retained'] and report['source_keys_must_be_retained']
    assert report['global_no_references_verified'] is report['retirement_ready'] is False
    for path in (world['root'] / 'migration').rglob('*'):
        if path.is_file(): assert world['clear'] not in path.read_bytes()
    assert_originals(world)


@pytest.mark.parametrize('size', [0, 1, 65535, 65536, 65537, 196609])
def test_chunk_boundaries_preserve_exact_bytes_including_empty_and_tail(world, size):
    plain = os.urandom(size); active, keys, _ = migration.local_keys(world['root'] / 'local.json', world['value']['source_keyring_sha256'])
    encoded = migration.encode(plain, 'envelope', world['context'], active, keys[active])
    decoded, selected = migration.decode(encoded, 'envelope', world['context'], keys, 2 * 1024**2)
    assert decoded == plain and selected == active


@pytest.mark.parametrize('change', ['append', 'truncate', 'bitflip', 'context'])
def test_full_source_authentication_before_any_destination_object(world, change):
    path = world['source'] / 'object.enc'; raw = bytearray(path.read_bytes())
    if change == 'append': raw += b'x'
    elif change == 'truncate': raw = raw[:-1]
    elif change == 'bitflip': raw[-25] ^= 1
    else: world['value']['entries'][0]['context'] = 'different:approved-context'
    private(path, bytes(raw)); world['value']['entries'][0]['sha256'] = digest(path); write_profile(world['profile'], world['value'])
    with pytest.raises(migration.MigrationError): run(world)
    assert not list((world['root'] / 'migration/objects').iterdir())
    assert not (world['root'] / 'migration/receipt.json').exists()


@pytest.mark.parametrize('change', ['extra-file', 'symlink', 'hardlink', 'public-source', 'public-key', 'relative', 'traversal', 'same-destination', 'expiry', 'unapproved', 'no-quiescence', 'target-sha', 'source-sha', 'insufficient-budget'])
def test_closed_scope_and_explicit_approval_fail_before_provider(world, change):
    value = world['value']
    if change == 'extra-file': private(world['source'] / 'unknown', b'unknown')
    elif change == 'symlink': (world['source'] / 'object.enc').rename(world['source'] / 'other'); (world['source'] / 'object.enc').symlink_to(world['source'] / 'other')
    elif change == 'hardlink': os.link(world['source'] / 'object.enc', world['root'] / 'outside-alias')
    elif change == 'public-source': (world['source'] / 'object.enc').chmod(0o644)
    elif change == 'public-key': (world['root'] / 'local.json').chmod(0o644)
    elif change == 'relative': value['source_root'] = 'relative'
    elif change == 'traversal': value['entries'][0]['path'] = '../object.enc'
    elif change == 'same-destination': value['destination'] = str(world['source'])
    elif change == 'expiry': value['expires_at'] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    elif change == 'unapproved': value['approved'] = False
    elif change == 'no-quiescence': value['source_quiescent'] = False
    elif change == 'target-sha': value['target']['sha256'] = '0' * 64
    elif change == 'source-sha': value['source_keyring_sha256'] = '0' * 64
    else: value['max_kms_sdk_calls'] = 4
    write_profile(world['profile'], value)
    with pytest.raises((migration.MigrationError, OSError)): run(world)
    assert world['provider'].calls == []


def test_no_implicit_environment_keyring_or_opt_in(world, monkeypatch):
    monkeypatch.delenv('TULSHE_KEY_MIGRATION_ENABLED')
    with pytest.raises(migration.MigrationError, match='explicit_migration_opt_in_required'): run(world)
    assert world['provider'].calls == [] and not (world['root'] / 'migration').exists()


@pytest.mark.parametrize('stage', ['after_prepared', 'after_link', 'after_complete', 'before_seal', 'after_seal'])
def test_original_prepared_bytes_reconcile_after_process_loss_without_reencryption(world, stage, monkeypatch):
    count = 0
    def loss(at, _):
        nonlocal count
        if at == stage:
            count += 1
            if count == 1: raise SystemExit('simulated-owned-process-loss')
    with pytest.raises(SystemExit): run(world, hook=loss)
    if stage in {'before_seal', 'after_seal'}:
        def must_not_encode(*_): raise AssertionError('Completed output must not be reencrypted')
        monkeypatch.setattr(migration, 'encode', must_not_encode)
    result = run(world, resume=True)
    assert result['status'] == 'COPIED_AND_VERIFIED'; assert_originals(world)


def test_incomplete_unsealed_output_is_fenced_and_never_auto_discarded(world):
    def loss(at, _):
        if at == 'after_write': raise SystemExit()
    with pytest.raises(SystemExit): run(world, hook=loss)
    before = {p.name: p.read_bytes() for p in (world['root'] / 'migration/objects').iterdir()}
    with pytest.raises(migration.MigrationError, match='partial_output_requires_reconciliation'): run(world, resume=True)
    assert {p.name: p.read_bytes() for p in (world['root'] / 'migration/objects').iterdir()} == before
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_changed_source_on_resume_never_adopts_a_new_original(world):
    def loss(at, _):
        if at == 'after_complete': raise SystemExit()
    with pytest.raises(SystemExit): run(world, hook=loss)
    path = world['source'] / 'record.json'; private(path, path.read_bytes() + b' ')
    with pytest.raises(migration.MigrationError): run(world, resume=True)
    assert not (world['root'] / 'migration/receipt.json').exists()


def test_output_mutation_and_unknown_destination_block_sealing(world):
    def mutate(at, _):
        if at == 'after_complete': private(world['root'] / 'migration/objects/unknown', b'preserve-me')
    with pytest.raises(migration.MigrationError, match='unrecognized_destination_entry'): run(world, hook=mutate)
    assert (world['root'] / 'migration/objects/unknown').read_bytes() == b'preserve-me'
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_late_kms_failure_preserves_originals_and_does_not_seal(world):
    def revoke(at, _):
        if at == 'after_complete': world['provider'].failure = True
    with pytest.raises(migration.MigrationError): run(world, hook=revoke)
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_completed_output_tamper_is_not_rewritten_or_adopted(world):
    run(world); report = receipt(world); path = world['root'] / 'migration/objects' / report['objects'][0]['output']
    raw = path.read_bytes(); private(path, raw[:-1] + bytes([raw[-1] ^ 1])); changed = path.read_bytes()
    with pytest.raises(migration.MigrationError): run(world, resume=True)
    assert path.read_bytes() == changed; assert_originals(world)


def test_approval_change_mid_migration_blocks_publication(world):
    def withdraw(at, _):
        if at == 'after_prepared': world['value']['approved'] = False; write_profile(world['profile'], world['value'])
    with pytest.raises(migration.MigrationError): run(world, hook=withdraw)
    folder = world['root'] / 'migration/objects'
    assert len(list(folder.iterdir())) == 1 and next(folder.iterdir()).name.startswith('.partial-')
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_new_run_never_overwrites_existing_destination(world):
    run(world); original = (world['root'] / 'migration/receipt.json').read_bytes()
    with pytest.raises(migration.MigrationError): run(world)
    assert (world['root'] / 'migration/receipt.json').read_bytes() == original; assert_originals(world)


def test_receipt_never_claims_global_key_retirement_or_managed_qualification(world):
    run(world); report = receipt(world)
    assert report['source_ciphertexts_retained'] and report['source_keys_must_be_retained']
    assert not any(report[field] for field in ['deployment_switched', 'global_no_references_verified', 'retirement_ready', 'managed_kms_qualified', 'production_eligible'])
    assert report['kms_read_sdk_calls_consumed_at_seal_plan'] == 8


def test_network_free_plan_authenticates_sources_without_creating_destination(world, monkeypatch):
    monkeypatch.delenv('TULSHE_KEY_MIGRATION_ENABLED')
    monkeypatch.setattr(kms, 'client_for', lambda *_: (_ for _ in ()).throw(AssertionError('No AWS in plan')))
    result = migration.plan(world['profile'])
    assert result['status'] == 'PLANNED' and result['source_plaintext_authenticated']
    assert result['target_kms_authentication_pending'] and result['minimum_new_run_kms_read_sdk_calls'] == 8
    assert not (world['root'] / 'migration').exists() and not world['provider'].calls; assert_originals(world)


def test_partial_journal_line_is_fenced_without_rewriting_it(world):
    def loss(at, _):
        if at == 'after_complete': raise SystemExit()
    with pytest.raises(SystemExit): run(world, hook=loss)
    journal = world['root'] / 'migration/journal.ndjson'
    with journal.open('ab') as stream: stream.write(b'{"partial":')
    before = journal.read_bytes()
    with pytest.raises(migration.MigrationError, match='journal_incomplete'): run(world, resume=True)
    assert journal.read_bytes() == before and not (world['root'] / 'migration/receipt.json').exists()


def test_in_process_journal_tamper_fails_before_final_seal(world):
    def tamper(at, _):
        if at == 'after_complete':
            path = world['root'] / 'migration/journal.ndjson'
            with path.open('ab') as stream: stream.write(b'{}\n')
    with pytest.raises(migration.MigrationError, match='journal_changed'): run(world, hook=tamper)
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_unknown_prepared_output_name_is_preserved(world):
    def plant(at, name):
        if at == 'after_prepared': private(world['root'] / 'migration/objects' / name, b'unknown-existing')
    with pytest.raises(migration.MigrationError): run(world, hook=plant)
    outputs = list((world['root'] / 'migration/objects').iterdir())
    assert any(p.read_bytes() == b'unknown-existing' for p in outputs)
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_source_change_after_first_completed_copy_prevents_any_bundle_seal(world):
    def change(at, _):
        if at == 'after_complete':
            source = world['source'] / 'record.json'
            private(source, source.read_bytes() + b' ')
    with pytest.raises(migration.MigrationError): run(world, hook=change)
    assert not (world['root'] / 'migration/receipt.json').exists()


def test_provider_plaintext_key_change_is_not_silently_used(world):
    def change(at, _):
        if at == 'after_complete':
            for blob, (context, clear) in list(world['provider'].values.items()):
                world['provider'].values[blob] = context, bytes([clear[0] ^ 1]) + clear[1:]
    with pytest.raises(migration.MigrationError, match='target_key_material_changed'): run(world, hook=change)
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_destination_directory_replacement_does_not_receive_original_output(world):
    moved = world['root'] / 'preserved-original-destination'
    def replace(at, _):
        if at == 'after_prepared':
            destination = world['root'] / 'migration'; destination.rename(moved); destination.mkdir(mode=0o700)
            private(destination / 'unknown', b'keep-new-directory')
    with pytest.raises(migration.MigrationError, match='destination_directory_changed'): run(world, hook=replace)
    assert (world['root'] / 'migration/unknown').read_bytes() == b'keep-new-directory'
    assert len(list((moved / 'objects').iterdir())) == 1


def test_source_empty_directory_change_is_part_of_closed_inventory(world):
    (world['source'] / 'empty').mkdir(mode=0o700)
    def change(at, _):
        if at == 'after_prepared': (world['source'] / 'empty').rmdir()
    with pytest.raises(migration.MigrationError): run(world, hook=change)
    assert not (world['root'] / 'migration/receipt.json').exists()


def test_cli_sanitizes_provider_details_and_never_prints_context_or_plaintext(world, monkeypatch, capsys):
    world['provider'].failure = True
    monkeypatch.setattr(kms, 'client_for', lambda *_: world['provider'])
    monkeypatch.setattr(sys, 'argv', ['key_migration', 'migrate', '--profile', str(world['profile'])])
    assert migration.main() == 2
    output = capsys.readouterr().out
    assert 'PRIVATE_VENDOR_ERROR' not in output and world['context'] not in output
    assert str(world['profile']) not in output and world['clear'].decode() not in output
    assert json.loads(output)['retirement_ready'] is False


def test_original_sdk_budget_is_not_renewed_after_lost_seal_ack(world):
    world['value']['max_kms_sdk_calls'] = 8; write_profile(world['profile'], world['value'])
    def loss(at, _):
        if at == 'before_seal': raise SystemExit()
    with pytest.raises(SystemExit): run(world, hook=loss)
    original = {p.name: p.read_bytes() for p in (world['root'] / 'migration/objects').iterdir()}
    with pytest.raises(migration.MigrationError, match='kms_sdk_call_budget_exhausted'): run(world, resume=True)
    assert {p.name: p.read_bytes() for p in (world['root'] / 'migration/objects').iterdir()} == original
    assert not (world['root'] / 'migration/receipt.json').exists()


def test_lock_path_replacement_is_preserved_and_blocks_publication(world):
    def replace(at, _):
        if at == 'after_prepared':
            path = world['root'] / 'migration/.lock'; path.rename(world['root'] / 'original-lock')
            private(path, b'unknown-lock')
    with pytest.raises(migration.MigrationError, match='migration_lock_changed'): run(world, hook=replace)
    assert (world['root'] / 'migration/.lock').read_bytes() == b'unknown-lock'
    assert not (world['root'] / 'migration/receipt.json').exists()


def test_key_identifier_collision_fails_before_provider_or_destination(world):
    target = json.loads((world['root'] / 'wrapped.json').read_bytes())
    source_key = json.loads(world['key_bytes'])['active']; blob = target['keys'][target['active']]
    target['active'] = source_key; target['keys'] = {source_key: blob}
    private(world['root'] / 'wrapped.json', json.dumps(target).encode()); world['value']['target']['sha256'] = digest(world['root'] / 'wrapped.json')
    write_profile(world['profile'], world['value'])
    with pytest.raises(migration.MigrationError, match='key_identifier_collision'): run(world)
    assert world['provider'].calls == [] and not (world['root'] / 'migration').exists()


@pytest.mark.parametrize('field,value', [('KeyId', ARN[:-1] + 'd'), ('Plaintext', b'x' * 31), ('EncryptionAlgorithm', 'RSAES_OAEP_SHA_256')])
def test_invalid_target_decrypt_response_cannot_create_objects(world, field, value):
    old = world['provider'].decrypt
    def invalid(**kwargs):
        response = old(**kwargs); response[field] = value; return response
    world['provider'].decrypt = invalid
    with pytest.raises(migration.MigrationError, match='target_authentication_failed'): run(world)
    assert not list((world['root'] / 'migration/objects').iterdir())


def test_approval_expiry_after_preparation_blocks_even_known_output(world, monkeypatch):
    original = migration.now()
    def expire(at, _):
        if at == 'after_prepared': monkeypatch.setattr(migration, 'now', lambda: original + timedelta(hours=2))
    with pytest.raises(migration.MigrationError, match='approval_expired_or_unbounded'): run(world, hook=expire)
    assert not (world['root'] / 'migration/receipt.json').exists(); assert_originals(world)


def test_retained_old_and_new_source_keys_are_both_recorded_for_rollback(world):
    source_ring = crypto.Keyring(world['root'] / 'local.json'); source_ring.rotate()
    sealed = crypto.seal_json({'unicode': '\u09ac\u09be\u0982\u09b2\u09be', 'facts': [1, 2, 3]}, context=world['record_context'], keyring=source_ring)
    private(world['source'] / 'record.json', json.dumps(sealed).encode())
    world['key_bytes'] = (world['root'] / 'local.json').read_bytes()
    world['source_bytes'] = {p.name: p.read_bytes() for p in world['source'].iterdir()}
    world['value']['source_keyring_sha256'] = digest(world['root'] / 'local.json')
    world['value']['entries'][1]['sha256'] = digest(world['source'] / 'record.json'); write_profile(world['profile'], world['value'])
    run(world); result = receipt(world)
    assert len(result['source_keys_must_be_retained']) == 2 and not result['retirement_ready']; assert_originals(world)


def test_existing_rotated_wrapped_target_uses_active_key_and_accounts_all_reads(world):
    target = world['root'] / 'wrapped-rotated.json'
    kms.provision(target, previous=world['root'] / 'wrapped.json', client=world['provider'], **PINS)
    world['value']['target']['file'] = str(target); world['value']['target']['sha256'] = digest(target)
    write_profile(world['profile'], world['value']); world['provider'].calls.clear()
    result = run(world); final = receipt(world); active = json.loads(target.read_bytes())['active']
    assert all(row['target_key_id'] == active for row in final['objects'])
    assert result['kms_read_sdk_calls_consumed'] == 12
    assert (world['root'] / 'local.json').read_bytes() == world['key_bytes']


def test_same_aes_key_under_a_new_label_does_not_count_as_rekeying(world):
    _, source_keys, _ = migration.local_keys(world['root'] / 'local.json', world['value']['source_keyring_sha256'])
    for blob, (context, _) in list(world['provider'].values.items()):
        world['provider'].values[blob] = context, next(iter(source_keys.values()))
    with pytest.raises(migration.MigrationError, match='target_reuses_original_key_material'): run(world)
    assert not list((world['root'] / 'migration/objects').iterdir()); assert_originals(world)


@pytest.mark.parametrize('stage', ['before_write', 'after_write', 'after_prepared', 'after_link', 'after_complete', 'before_seal', 'after_seal'])
@pytest.mark.parametrize('replacement', ['empty', 'unknown', 'symlink'])
def test_objects_directory_replacement_is_never_adopted_or_sealed(world, stage, replacement):
    moved = world['root'] / 'detached-original-objects'
    snapshot = {}
    def replace(at, _):
        if at != stage or moved.exists(): return
        objects = world['root'] / 'migration/objects'; objects.rename(moved)
        snapshot.update({p.name: p.read_bytes() for p in moved.iterdir()})
        if replacement == 'symlink': objects.symlink_to(moved, target_is_directory=True)
        else:
            objects.mkdir(mode=0o700)
            if replacement == 'unknown': private(objects / 'unknown', b'preserve-replacement')
    with pytest.raises(migration.MigrationError, match='objects_directory_changed'): run(world, hook=replace)
    assert moved.is_dir() and {p.name: p.read_bytes() for p in moved.iterdir()} == snapshot
    if replacement == 'symlink': assert (world['root'] / 'migration/objects').is_symlink()
    elif replacement == 'unknown': assert (world['root'] / 'migration/objects/unknown').read_bytes() == b'preserve-replacement'
    else: assert list((world['root'] / 'migration/objects').iterdir()) == []
    journal = [json.loads(line)['event'] for line in (world['root'] / 'migration/journal.ndjson').read_bytes().splitlines()]
    assert not any(event['type'] == 'migration-complete' for event in journal)
    # An interruption after receipt publication can leave historical evidence;
    # it must never be returned or journaled as a successful current bundle.
    assert (world['root'] / 'migration/receipt.json').exists() is (stage == 'after_seal')
    world['provider'].calls.clear()
    with pytest.raises(migration.MigrationError): run(world, resume=True)
    assert world['provider'].calls == []
    assert {p.name: p.read_bytes() for p in moved.iterdir()} == snapshot; assert_originals(world)


@pytest.mark.parametrize('stage', ['before_write', 'after_write', 'after_prepared', 'after_link', 'after_complete', 'before_seal', 'after_seal'])
def test_objects_directory_permission_change_blocks_success_without_cleanup(world, stage):
    def change(at, _):
        if at == stage: (world['root'] / 'migration/objects').chmod(0o755)
    with pytest.raises(migration.MigrationError, match='objects_directory_changed'): run(world, hook=change)
    objects = world['root'] / 'migration/objects'
    assert objects.stat().st_mode & 0o777 == 0o755
    journal = [json.loads(line)['event'] for line in (world['root'] / 'migration/journal.ndjson').read_bytes().splitlines()]
    assert not any(event['type'] == 'migration-complete' for event in journal)
    assert (world['root'] / 'migration/receipt.json').exists() is (stage == 'after_seal')
    assert_originals(world)


@pytest.mark.parametrize('stage', ['after_prepared', 'after_complete', 'after_seal'])
@pytest.mark.parametrize('change', ['objects', 'bundle', 'lock', 'missing-lock'])
def test_resume_requires_original_persisted_destination_custody_before_provider(world, stage, change):
    def loss(at, _):
        if at == stage: raise SystemExit('original-owned-process-loss')
    with pytest.raises(SystemExit): run(world, hook=loss)
    bundle = world['root'] / 'migration'; moved = world['root'] / 'preserved-custody-original'
    if change == 'objects':
        (bundle / 'objects').rename(moved); (bundle / 'objects').mkdir(mode=0o700)
    elif change == 'bundle':
        bundle.rename(moved); bundle.mkdir(mode=0o700)
        for path in list(moved.iterdir()): path.rename(bundle / path.name)
    else:
        (bundle / '.lock').rename(moved)
        if change == 'lock': private(bundle / '.lock', b'')
    before = {str(p.relative_to(world['root'])): p.read_bytes() for p in world['root'].rglob('*') if p.is_file()}
    world['provider'].calls.clear()
    with pytest.raises(migration.MigrationError): run(world, resume=True)
    assert world['provider'].calls == []
    assert {str(p.relative_to(world['root'])): p.read_bytes() for p in world['root'].rglob('*') if p.is_file()} == before
    if change == 'missing-lock': assert not (bundle / '.lock').exists()
    assert_originals(world)
