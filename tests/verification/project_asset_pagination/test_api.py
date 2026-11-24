"""Independent real-PostgreSQL/API acceptance for complete project source lists.

Each case owns a fresh schema; synthetic ready metadata never claims an uploaded
or generated output. No live application rows, model runtimes or GPUs are used.
"""
from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest


@pytest.fixture
def owner(tmp_path, monkeypatch, request):
    from services.api import config, db
    dsn = os.getenv('TULSHE_VERIFY_DATABASE_URL', config.DATABASE_URL)
    namespace = 'qa_asset_pages_' + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(namespace)))
    def cleanup():
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(namespace)))
    request.addfinalizer(cleanup)
    monkeypatch.setattr(config, 'DATABASE_URL', make_conninfo(dsn, options='-csearch_path=' + namespace))
    monkeypatch.setattr(config, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '0')
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED', '0')
    db.migrate()
    user, workspace = 'asset_page_owner', 'asset_page_workspace'
    with db.transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name) VALUES(%s,'asset-pages@example.test','Independent pagination verifier')", (user,))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Independent source library','creator')", (workspace,))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')", (workspace, user))
    from services.api.main import app
    client = TestClient(app)
    request.addfinalizer(client.close)
    login = client.post('/v1/auth/dev-session', json={'user_id': user})
    assert login.status_code == 200
    client.headers.update({'Authorization': 'Bearer ' + login.json()['token'], 'X-Workspace-ID': workspace})
    project = client.post('/v1/projects', json={'name': 'Complete source library'}).json()['id']
    yield {'client': client, 'project': project, 'workspace': workspace, 'user': user, 'db': db}


def sources(owner, count, *, project=None, workspace=None, prefix='source', status='ready', manifest=None):
    project = project or owner['project']; workspace = workspace or owner['workspace']
    moment = datetime.now(timezone.utc) - timedelta(days=1)
    identifiers = []
    with owner['db'].transaction() as conn:
        for index in range(count):
            ident = f'{prefix}_{index:04d}'
            metadata = {'width': 320, 'height': 256, **({'manifest': manifest} if manifest else {})}
            conn.execute("""INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,
                checksum,object_key,metadata,expires_at,created_at)
                VALUES(%s,%s,%s,%s,%s,'image/png',64,%s,%s,%s,now()+interval '1 day',%s)""",
                (ident, workspace, project, status, ident + '.png', '0' * 64, 'synthetic/' + ident,
                 owner['db'].jsonb(metadata), moment - timedelta(seconds=index // 7)))
            identifiers.append(ident)
    return identifiers


def page(owner, **params):
    response = owner['client'].get(f"/v1/projects/{owner['project']}/assets", params=params)
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'private, no-store'
    return response.json()


def traverse(owner, **params):
    seen = []; cursors = set(); pages = []
    for _ in range(1000):
        body = page(owner, **params)
        pages.append(body)
        assert len(body['items']) <= params.get('limit', 100)
        seen.extend(item['id'] for item in body['items'])
        cursor = body['next_cursor']
        if cursor is None:
            return seen, pages
        assert cursor not in cursors, 'A cursor repeated without making progress.'
        cursors.add(cursor); params['cursor'] = cursor
    raise AssertionError('Pagination did not terminate within the bounded fixture.')


def test_default_page_exposes_a_real_continuation_beyond_100(owner):
    expected = sources(owner, 237)
    first = page(owner)
    assert [item['id'] for item in first['items']] == expected[:100]
    assert first['next_cursor'], 'The original implementation silently hid 137 valid assets.'
    actual, pages = traverse(owner)
    assert actual == expected and len(actual) == len(set(actual))
    assert len(pages) == 3


@pytest.mark.parametrize('limit', [1, 7, 37, 100])
def test_chronology_and_equal_timestamp_ties_have_no_duplicates_or_omissions(owner, limit):
    expected = sources(owner, 113)
    actual, _ = traverse(owner, limit=limit)
    assert actual == expected and len(actual) == len(set(actual))


@pytest.mark.parametrize('limit', ['0', '-1', '101', '1.5', 'true'])
def test_invalid_page_sizes_are_rejected(owner, limit):
    response = owner['client'].get(f"/v1/projects/{owner['project']}/assets", params={'limit': limit})
    assert response.status_code == 422, response.text


def test_scope_filtering_and_unready_metadata_remain_explicit(owner):
    expected = sources(owner, 117)
    other_project = owner['client'].post('/v1/projects', json={'name': 'Other source library'}).json()['id']
    sources(owner, 8, project=other_project, prefix='other_project')
    with owner['db'].transaction() as conn:
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('foreign_workspace','Foreign','creator')")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('foreign_project','foreign_workspace','Foreign sources')")
    sources(owner, 8, project='foreign_project', workspace='foreign_workspace', prefix='foreign')
    for state in ['uploading', 'scanning', 'rejected', 'deleted', 'expired']:
        sources(owner, 1, prefix=state, status=state)
    sources(owner, 1, prefix='elapsed_retention')
    with owner['db'].transaction() as conn:
        conn.execute("UPDATE assets SET expires_at=now()-interval '1 second' WHERE id='elapsed_retention_0000'")
    actual, _ = traverse(owner, limit=31)
    assert set(actual) == set(expected)
    explicit, _ = traverse(owner, limit=31, include_unready='true')
    assert set(explicit) == set(expected) | {'uploading_0000', 'scanning_0000', 'rejected_0000'}
    assert owner['client'].get('/v1/projects/foreign_project/assets').status_code == 404


def test_cursor_is_bound_to_project_workspace_mode_and_opaque_integrity(owner):
    sources(owner, 5)
    cursor = page(owner, limit=2)['next_cursor']
    other = owner['client'].post('/v1/projects', json={'name': 'Other project'}).json()['id']
    endpoint = f"/v1/projects/{owner['project']}/assets"
    variants = [None, '', 'bad!', 'a' * 9000, cursor[:len(cursor)//2] + '!' + cursor[len(cursor)//2+1:]]
    for value in variants[2:]:
        response = owner['client'].get(endpoint, params={'cursor': value})
        assert response.status_code == 400 and response.json()['error']['code'] == 'invalid_cursor', response.text
    changed_mode = owner['client'].get(endpoint, params={'cursor': cursor, 'include_unready': 'true'})
    assert changed_mode.status_code == 400 and changed_mode.json()['error']['code'] == 'invalid_cursor'
    changed_project = owner['client'].get(f'/v1/projects/{other}/assets', params={'cursor': cursor})
    assert changed_project.status_code == 400 and changed_project.json()['error']['code'] == 'invalid_cursor'
    with owner['db'].transaction() as conn:
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('second_workspace','Second','creator')")
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('second_workspace',%s,'owner')", (owner['user'],))
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('second_project','second_workspace','Second')")
    cross_workspace = owner['client'].get('/v1/projects/second_project/assets', params={'cursor': cursor}, headers={'X-Workspace-ID': 'second_workspace'})
    assert cross_workspace.status_code == 400 and cross_workspace.json()['error']['code'] == 'invalid_cursor'
    unauthorized = owner['client'].get(endpoint, params={'cursor': 'bad!'}, headers={'X-Workspace-ID': 'second_workspace'})
    assert unauthorized.status_code == 404, 'Object authorization must precede cursor validation.'


@pytest.mark.parametrize('remove', ['delete', 'expire'])
def test_position_survives_removed_boundary_and_newer_inserts(owner, remove):
    expected = sources(owner, 33)
    first = page(owner, limit=10)
    boundary = first['items'][-1]['id']
    with owner['db'].transaction() as conn:
        if remove == 'delete':
            conn.execute('DELETE FROM assets WHERE id=%s', (boundary,))
        else:
            conn.execute("UPDATE assets SET expires_at=now()-interval '1 second' WHERE id=%s", (boundary,))
    sources(owner, 1, prefix='concurrent_new')
    with owner['db'].transaction() as conn:
        conn.execute("UPDATE assets SET created_at=now() WHERE id='concurrent_new_0000'")
    tail, _ = traverse(owner, limit=10, cursor=first['next_cursor'])
    assert [item['id'] for item in first['items']] + tail == expected
    assert 'concurrent_new_0000' not in tail


def test_filtered_empty_page_retains_progress_without_exposing_suspended_sources(owner):
    blocked = sources(owner, 4, prefix='blocked', manifest={'model_id': 'synthetic-suspended-model'})
    visible = sources(owner, 4, prefix='visible')
    with owner['db'].transaction() as conn:
        conn.execute("UPDATE assets SET created_at=now() WHERE id=ANY(%s)", (blocked,))
        conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('model','synthetic-suspended-model',true,true,'synthetic-verifier-hold',%s)", (owner['user'],))
    first = page(owner, limit=2)
    assert first['items'] == [] and first['next_cursor']
    actual, pages = traverse(owner, limit=2)
    assert actual == visible and len(pages) == 4


def test_saved_timeline_and_older_audio_master_remain_authorized_beyond_first_page(owner):
    expected = sources(owner, 130)
    older_clip, master = expected[-2:]
    with owner['db'].transaction() as conn:
        conn.execute("UPDATE assets SET mime_type='audio/wav',filename='older-original-master.wav',metadata=%s WHERE id=%s",
                     (owner['db'].jsonb({'manifest': {'duration_ms': 5000}}), master))
    assert older_clip not in [row['id'] for row in page(owner)['items']]
    assert owner['client'].get('/v1/assets/' + master).status_code == 200
    body = {'base_revision': 1, 'timeline': {'clips': [{'asset_id': older_clip, 'duration_ms': 1000}],
            'master_asset_id': master, 'master_offset_ms': 100, 'width': 320, 'height': 256, 'captions': []}}
    response = owner['client'].put(f"/v1/projects/{owner['project']}/timeline", json=body)
    assert response.status_code == 200, response.text
    actual, _ = traverse(owner, include_unready='true')
    assert older_clip in actual and master in actual
    restored = owner['client'].get(f"/v1/projects/{owner['project']}/timeline").json()
    assert restored['timeline']['master_asset_id'] == master
    assert restored['timeline']['clips'][0]['asset_id'] == older_clip
    with owner['db'].transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0


def test_archived_project_preserves_reading_but_deleted_project_returns_404(owner):
    expected = sources(owner, 3)
    archived = owner['client'].post(f"/v1/projects/{owner['project']}/archive", json={'archived': True})
    assert archived.status_code == 200
    assert [row['id'] for row in page(owner)['items']] == expected
    with owner['db'].transaction() as conn:
        conn.execute('UPDATE projects SET archived=true WHERE id=%s', (owner['project'],))
    assert owner['client'].get(f"/v1/projects/{owner['project']}/assets").status_code == 404
