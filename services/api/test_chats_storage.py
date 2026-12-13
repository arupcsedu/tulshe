from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path

import pytest

from . import chat_storage as store, chats, crypto

CHAT = 'chat_' + 'a' * 32
SCOPE = 'workspaceA:owner'


def content(text='A conversation. ' * 1000):
    return {'schema_version': 'chat-content-v1', 'chat_id': CHAT,
            'turns': [{'id': 'turn_1', 'prompt': text, 'created_at': '2026-12-12T00:00:00+00:00'}]}


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '0')
    return store.ChatStore(*(tmp_path / name for name in ('hot', 'warm', 'cold')), cache_entries=2)


@pytest.mark.parametrize('tier', store.TIERS)
def test_real_durable_files_roundtrip_and_archives_compress(files, tier):
    payload = content()
    locator = files.write(SCOPE, CHAT, 1, tier, payload)
    assert files.read(SCOPE, CHAT, locator) == payload
    assert (files.roots[tier] / locator['key']).is_file()
    assert locator['bytes'] == len(store.packed(payload))
    assert locator['stored_bytes'] < locator['bytes'] if tier != 'short_term' else locator['stored_bytes'] == locator['bytes']
    assert len(files.cache.entries) == (1 if tier == 'short_term' else 0)
    payload['turns'][0]['prompt'] = 'changed'
    assert files.read(SCOPE, CHAT, locator) == content()


def test_same_filesystem_is_not_claimed_as_qualified_low_cost_storage(files):
    assert files.status()['low_cost_storage_qualified'] is False
    assert files.status()['cold_storage_distinct_device'] is False


def test_memory_cache_evicts_least_recently_read_under_entry_and_byte_bounds():
    cache = store.MemoryLRU(2, 8)
    cache.put(('a',), b'aaa');cache.put(('b',), b'bbb')
    assert cache.get(('a',)) == b'aaa'
    cache.put(('c',), b'ccc')
    assert cache.get(('b',)) is None and list(cache.entries) == [('a',), ('c',)]
    cache.put(('large',), b'123456789')
    assert cache.bytes == 6 and len(cache.entries) == 2
    cache.put(('d',), b'12345678')
    assert cache.bytes == 8 and list(cache.entries) == [('d',)]


def test_same_revision_recovery_verifies_disk_instead_of_overwriting(files):
    payload = content()
    first = files.write(SCOPE, CHAT, 1, 'long_term', payload)
    assert files.write(SCOPE, CHAT, 1, 'long_term', payload) == first
    path = files.roots['long_term'] / first['key']
    path.write_bytes(b'x' * first['stored_bytes'])
    with pytest.raises(store.ChatStorageError):
        files.write(SCOPE, CHAT, 1, 'long_term', payload)


def test_orphan_sweep_keeps_only_authoritative_body_and_removes_crash_plaintext(files):
    current = files.write(SCOPE, CHAT, 1, 'short_term', content())
    orphan = files.write(SCOPE, CHAT, 2, 'short_term', content('A rolled back different message.'))
    temporary = (files.roots['short_term'] / current['key']).parent / '.chat-write-crash'
    temporary.mkdir(mode=0o700);(temporary / 'payload').write_text('An interrupted private write')
    assert files.sweep(SCOPE, CHAT, current) == 2
    assert files.read(SCOPE, CHAT, current) == content()
    assert not (files.roots['short_term'] / orphan['key']).exists()
    assert not temporary.exists()


@pytest.mark.parametrize('change', [
    lambda value: value.update(key='../escape'),
    lambda value: value.update(tier='unknown'),
    lambda value: value.update(version=99),
    lambda value: value.update(sha256='0' * 64),
])
def test_invalid_locator_rejected_without_cross_scope_access(files, change):
    locator = files.write(SCOPE, CHAT, 1, 'intermediate', content())
    bad = deepcopy(locator);change(bad)
    with pytest.raises((store.ChatStorageError, FileNotFoundError)):
        files.read(SCOPE, CHAT, bad)
    with pytest.raises(store.ChatStorageError):
        files.read('workspaceB:owner', CHAT, locator)


def test_symlink_blob_and_parent_are_rejected(files, tmp_path):
    locator = files.write(SCOPE, CHAT, 1, 'long_term', content())
    path = files.roots['long_term'] / locator['key']
    target = tmp_path / 'target';target.write_bytes(path.read_bytes());target.chmod(0o600)
    path.unlink();path.symlink_to(target)
    with pytest.raises(store.ChatStorageError):
        files.read(SCOPE, CHAT, locator)
    with pytest.raises(store.ChatStorageError):
        files.remove(SCOPE, CHAT, locator)
    path.unlink();path.parent.rmdir();path.parent.symlink_to(target.parent)
    with pytest.raises(store.ChatStorageError):
        files.write(SCOPE, CHAT, 2, 'long_term', content('another'))


def test_encryption_binds_chat_and_revision_and_keeps_archive_compressed(tmp_path, monkeypatch):
    ring = tmp_path / 'keyring.json';crypto.create_keyring(ring)
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(ring))
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'local')
    files = store.ChatStore(*(tmp_path / name for name in ('hot', 'warm', 'cold')))
    payload = content('Secret Bengali বাংলা। ' * 500)
    locator = files.write(SCOPE, CHAT, 2, 'long_term', payload)
    raw = (files.roots['long_term'] / locator['key']).read_bytes()
    assert raw.startswith(crypto.MAGIC) and b'Secret' not in raw and locator['encrypted'] is True
    assert files.read(SCOPE, CHAT, locator) == payload
    other = deepcopy(locator);other['version'] = 3;other['key'] = other['key'].replace('/v2-', '/v3-')
    other_path = files.roots['long_term'] / other['key'];other_path.write_bytes(raw);other_path.chmod(0o600)
    with pytest.raises(store.ChatStorageError):
        files.read(SCOPE, CHAT, other)
    assert not list(other_path.parent.glob('.chat-read-*'))


def test_tier_thresholds_and_title_follow_unicode_sentence_boundaries():
    at = datetime(2026, 12, 12, tzinfo=timezone.utc)
    assert chats.tier_for(at-timedelta(days=7), at) == 'short_term'
    assert chats.tier_for(at-timedelta(days=7, microseconds=1), at) == 'intermediate'
    assert chats.tier_for(at-timedelta(days=15), at) == 'intermediate'
    assert chats.tier_for(at-timedelta(days=15, microseconds=1), at) == 'long_term'
    assert chats.first_sentence('বাংলা গল্প বলো। আরেকটি বাক্য।') == 'বাংলা গল্প বলো।'
    assert chats.first_sentence('What is 3.14? Explain it.') == 'What is 3.14?'
    assert chats.first_sentence('Dr. Smith works in the U.S. Army. Explain it.') == 'Dr. Smith works in the U.S. Army.'
    assert chats.first_sentence('A' * 200) == 'A' * 160


def test_private_storage_directory_is_required_without_chmod_of_shared_root(tmp_path):
    shared = tmp_path / 'shared';shared.mkdir(mode=0o755)
    before = shared.stat().st_mode
    with pytest.raises(store.ChatStorageError):
        store.ChatStore(shared, tmp_path / 'warm', tmp_path / 'cold')
    assert shared.stat().st_mode == before


def test_capacity_limit_is_distinct_from_storage_corruption_and_keeps_saved_body(files, monkeypatch):
    locator = files.write(SCOPE, CHAT, 1, 'short_term', content('A saved original.'))
    monkeypatch.setattr(store, 'MAX_BYTES', 256)
    with pytest.raises(store.ChatStorageLimit):
        files.write(SCOPE, CHAT, 2, 'short_term', content('Too large ' * 100))
    assert files.read(SCOPE, CHAT, locator) == content('A saved original.')
