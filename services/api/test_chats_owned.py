"""Disposable CPU PostgreSQL only; no main database, models or source calls."""
from copy import deepcopy
from datetime import timedelta
import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
import pytest

from .test_operations import environment
from . import chats, chat_storage, config, db
from .chats_api import router


@pytest.fixture(autouse=True)
def owned_boundary():
    supplied = os.getenv('DATABASE_URL')
    if not supplied:
        pytest.skip('Run through explicit disposable owned_postgres custody.')
    for value in (conninfo_to_dict(supplied), conninfo_to_dict(config.DATABASE_URL)):
        assert value.get('host') == '127.0.0.1' and value.get('port') not in (None, '', '55432', '5432')
        assert value.get('dbname') == value.get('user') == 'cpu_qa'


@pytest.fixture
def world(environment, monkeypatch):
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    for key in ('TULSHE_CHAT_HOT_DIR', 'TULSHE_CHAT_INTERMEDIATE_DIR', 'TULSHE_CHAT_COLD_DIR'):
        monkeypatch.delenv(key, raising=False)
    app = FastAPI();app.include_router(router)
    client = TestClient(app)
    yield {**environment, 'client': client}
    client.close()


def new(world, key='new-chat-original-key', body=None):
    result = world['client'].post('/v1/chats', headers={**world['headers'](), 'Idempotency-Key': key}, json=body or {})
    assert result.status_code == 201, result.text
    return result.json()


def turn(world, chat, prompt='First sentence. Next sentence.', key='original-message-key', **changes):
    return world['client'].post('/v1/chats/' + chat['id'] + '/turns',
        headers={**world['headers'](), 'Idempotency-Key': key},
        json={'prompt': prompt, 'mode': 'text', 'capability_id': 'auto', **changes})


def get(world, chat, touch=False):
    method = world['client'].post if touch else world['client'].get
    return method('/v1/chats/' + chat['id'] + ('/open' if touch else ''), headers=world['headers']())


def row(chat):
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM chat_sessions WHERE id=%s', (chat['id'],)).fetchone()


def test_create_has_durable_unique_id_own_project_and_idempotent_recovery(world):
    assert world['client'].post('/v1/chats', json={}).status_code == 401
    first = new(world)
    assert first['id'].startswith('chat_') and first['project_id'].startswith('project_')
    assert first['title'] == 'New chat' and first['turn_count'] == 0
    assert new(world)['id'] == first['id']
    second = new(world, key='another-chat-original-key')
    assert second['id'] != first['id'] and second['project_id'] != first['project_id']
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM projects').fetchone()['n'] == 2
    foreign = world['client'].get('/v1/chats/' + first['id'], headers=world['headers']('other', 'workspaceB'))
    assert foreign.status_code == 404
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','editor')")
    assert world['client'].get('/v1/chats/' + first['id'], headers=world['headers']('other', 'workspaceA')).status_code == 404


def test_user_title_first_sentence_manual_rename_and_turn_replay_do_not_duplicate(world):
    chat = new(world)
    first = turn(world, chat, prompt='একটি গল্প বলো। তারপর আরেকটি।')
    assert first.status_code == 201 and first.json()['chat']['title'] == 'একটি গল্প বলো।'
    replay = turn(world, chat, prompt='একটি গল্প বলো। তারপর আরেকটি।')
    assert replay.json() == first.json()
    assert turn(world, chat, prompt='Different input.').status_code == 409
    title = world['client'].patch('/v1/chats/' + chat['id'], headers=world['headers'](), json={'title': 'My renamed chat'})
    assert title.status_code == 200 and title.json()['title_source'] == 'custom'
    assert turn(world, chat, key='second-message-key').json()['chat']['title'] == 'My renamed chat'
    detail = get(world, chat).json()
    assert len(detail['turns']) == 2 and detail['turns'][0]['prompt'] == 'একটি গল্প বলো। তারপর আরেকটি।'
    assert all(item['job_id'] is None for item in detail['turns'])


def test_recent_seven_are_lru_all_history_paginates_and_reads_do_not_touch(world):
    values = [new(world, key='chat-original-key-' + str(i)) for i in range(9)]
    with db.transaction() as conn:
        for index, chat in enumerate(values):
            conn.execute('UPDATE chat_sessions SET last_used_at=%s WHERE id=%s', (db.now() - timedelta(hours=9-index), chat['id']))
    before = {value['id']: row(value)['last_used_at'] for value in values}
    page = world['client'].get('/v1/chats?limit=7', headers=world['headers']()).json()
    assert [item['id'] for item in page['items']] == [value['id'] for value in reversed(values)][0:7]
    rest = world['client'].get('/v1/chats?limit=7&cursor=' + page['next_cursor'], headers=world['headers']()).json()
    assert len(rest['items']) == 2 and rest['next_cursor'] is None
    assert get(world, values[0]).status_code == 200
    world['client'].patch('/v1/chats/' + values[0]['id'], headers=world['headers'](), json={'title': 'Rename without opening'})
    assert {value['id']: row(value)['last_used_at'] for value in values} == before
    assert get(world, values[0], touch=True).status_code == 200
    assert world['client'].get('/v1/chats?limit=7', headers=world['headers']()).json()['items'][0]['id'] == values[0]['id']
    tampered = world['client'].get('/v1/chats?cursor=' + page['next_cursor'][:-1] + 'x', headers=world['headers']())
    assert tampered.status_code == 422


def test_actual_compressed_tiers_rehydrate_and_user_prompts_survive_normal_job_retention(world):
    chat = new(world);assert turn(world, chat, prompt='A retained original user message. ' * 500).status_code == 201
    original = get(world, chat).json()['turns']
    with db.transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='free' WHERE id='workspaceA'")
        conn.execute("UPDATE chat_sessions SET last_used_at=now()-interval '8 days' WHERE id=%s", (chat['id'],))
    assert chats.cleanup()['chat_bodies_moved'] == 1
    intermediate = row(chat)
    assert intermediate['memory_tier'] == 'intermediate' and intermediate['storage_locator']['encrypted'] is True
    assert intermediate['storage_locator']['stored_bytes'] < intermediate['storage_locator']['bytes']
    assert get(world, chat).json()['turns'] == original
    assert row(chat)['memory_tier'] == 'intermediate'  # A status read does not promote.
    with db.transaction() as conn:
        conn.execute("UPDATE chat_sessions SET last_used_at=now()-interval '16 days' WHERE id=%s", (chat['id'],))
    assert chats.cleanup()['chat_bodies_moved'] == 1
    cold = row(chat)
    assert cold['memory_tier'] == 'long_term'
    assert get(world, chat).json()['turns'] == original
    assert get(world, chat, touch=True).json()['chat']['memory_tier'] == 'short_term'
    assert chats.cleanup()['chat_obsolete_bodies_removed'] >= 1
    assert get(world, chat).json()['turns'] == original


def test_failed_db_pointer_update_keeps_original_and_same_archive_write_can_recover(world):
    chat = new(world);assert turn(world, chat).status_code == 201
    before = row(chat);body = get(world, chat).json()
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            locked = chats._row(conn, {'user_id': 'owner'}, {'id': 'workspaceA'}, chat['id'], write=True)
            chats._replace_body(conn, locked, chats._body(locked), 'intermediate')
            raise RuntimeError('Synthetic transaction failure after fsync')
    assert row(chat)['storage_locator'] == before['storage_locator'] and get(world, chat).json() == body
    with db.transaction() as conn:
        conn.execute("UPDATE chat_sessions SET last_used_at=now()-interval '8 days' WHERE id=%s", (chat['id'],))
    assert chats.cleanup()['chat_bodies_moved'] == 1
    assert get(world, chat).json()['turns'] == body['turns']


@pytest.mark.parametrize('reason', ['chat', 'project', 'account'])
def test_deleted_content_is_inaccessible_immediately_and_all_tier_copies_are_removed(world, reason):
    chat = new(world);assert turn(world, chat).status_code == 201
    if reason == 'chat':
        assert world['client'].delete('/v1/chats/' + chat['id'], headers=world['headers']()).status_code == 200
    else:
        with db.transaction() as conn:
            if reason == 'project':
                conn.execute('UPDATE projects SET archived=true WHERE id=%s', (chat['project_id'],))
            else:
                conn.execute("UPDATE users SET deleted_at=now() WHERE id='owner'")
    assert get(world, chat).status_code in (401, 404)
    chats.cleanup()
    assert row(chat)['deleted_at'] is not None and row(chat)['storage_locator'] is None
    files = chat_storage.configured()
    assert not any(path.name.endswith('.chat') for root in files.roots.values() for path in root.rglob('*'))
    assert not files.cache.entries


def test_quote_binding_context_is_exact_private_and_prior_turns_and_export_do_not_touch_lru(world):
    chat = new(world);first = turn(world, chat).json()['turn']
    second = turn(world, chat, prompt='A second message.', key='second-message-key').json()['turn']
    before = row(chat)['last_used_at']
    body = {'project_id': chat['project_id'], 'capability_id': 'text-standard', 'mode_group': 'text', 'input': {'prompt': first['prompt']}}
    with db.transaction() as conn:
        binding = chats.bind_quote(conn, {'user_id': 'owner'}, {'id': 'workspaceA'}, chat['id'], first['id'], body)
        assert binding['prompt_sha256'] and binding['turn_id'] == first['id']
        prior = chats.prior_turns(conn, {'user_id': 'owner'}, {'id': 'workspaceA'}, chat['id'], second['id'])
        assert [item['id'] for item in prior] == [first['id']]
        exported = chats.export_chats(conn, 'owner')
        assert exported[0]['turns'][0]['prompt'] == first['prompt']
    assert row(chat)['last_used_at'] == before
    with db.transaction() as conn, pytest.raises(HTTPException):
        chats.bind_quote(conn, {'user_id': 'owner'}, {'id': 'workspaceA'}, chat['id'], first['id'], {**body, 'input': {'prompt': 'Changed'}})
    with db.transaction() as conn, pytest.raises(HTTPException):
        chats.export_chats(conn, 'owner', max_bytes=20)


def test_account_erasure_withdraws_private_chats_in_shared_workspace_before_membership_removal(world):
    first = new(world);second = new(world, key='second-private-chat-key')
    assert turn(world, first).status_code == 201 and turn(world, second).status_code == 201
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','owner')")
        assert chats.erase_user(conn, 'owner') == 2
        conn.execute("DELETE FROM memberships WHERE user_id='owner'")
    assert row(first)['deleted_at'] is not None and row(second)['deleted_at'] is not None
    assert not chat_storage.configured().cache.entries
    assert get(world, first).status_code == 404
    chats.cleanup()
    assert not any(path.name.endswith('.chat') for root in chat_storage.configured().roots.values() for path in root.rglob('*'))
