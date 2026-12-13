"""Owner-private conversations; user-authored text has its own durable policy.

Assistant output is never copied from the browser or extended by this archive.
Turns refer to ordinary jobs whose canonical public projection enforces their
accepted retention, source access, safety and media availability rules.
"""
import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re

from . import chat_storage, config
from .db import audit, digest, jsonb, now, transaction, uid
from .errors import fail

MODES = {'text', 'music', 'image', 'video', 'research'}
MAX_TURNS = 2000
MAX_PROMPT = 262144


def policy():
    try:
        storage = chat_storage.configured().status()
    except (OSError, ValueError):
        storage = {'cold_storage_configured': False, 'cold_storage_distinct_device': False,
                   'low_cost_storage_qualified': False, 'storage_method': 'unavailable'}
    return {'version': 'chat-memory-v1', 'short_term_idle_days': 7,
            'long_term_idle_days': 15, 'eviction': 'least_recently_used',
            'access_updates': ['explicit_open', 'user_turn'],
            'user_authored_retention': 'until_chat_account_or_project_deletion',
            'generated_output_retention': 'accepted_job_and_source_policy', **storage}


def tier_for(last_used_at, at=None):
    at = at or now()
    idle = at - last_used_at
    if idle > timedelta(days=15):
        return 'long_term'
    if idle > timedelta(days=7):
        return 'intermediate'
    return 'short_term'


def scope(row):
    return row['workspace_id'] + ':' + row['user_id']


def _summary(row):
    return {key: (row[key].isoformat() if isinstance(row[key], datetime) else row[key])
            for key in ('id', 'workspace_id', 'user_id', 'project_id', 'title', 'title_source',
                        'created_at', 'updated_at', 'last_used_at', 'memory_tier', 'turn_count', 'revision')}


def _row(conn, user, workspace, ident, *, write=False):
    # Workspace mutations are serialized before chat locks throughout this API.
    if write:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (workspace['id'],))
    row = conn.execute("""SELECT c.* FROM chat_sessions c
        JOIN users u ON u.id=c.user_id AND u.deleted_at IS NULL
        JOIN memberships m ON m.workspace_id=c.workspace_id AND m.user_id=c.user_id
        LEFT JOIN projects p ON p.id=c.project_id AND p.workspace_id=c.workspace_id
        WHERE c.id=%s AND c.workspace_id=%s AND c.user_id=%s AND c.deleted_at IS NULL
          AND (c.project_id IS NULL OR p.archived=false)""" +
        (' FOR UPDATE OF c' if write else ' FOR SHARE OF c'),
        (ident, workspace['id'], user['user_id'])).fetchone()
    if not row:
        fail(404, 'chat_not_found', 'This chat is unavailable in the selected account and workspace.')
    return row


def _storage_failure(error):
    if isinstance(error, chat_storage.ChatStorageLimit):
        fail(409, 'chat_content_limit', 'Start a new chat to continue. This saved conversation remains available.')
    fail(503, 'chat_storage_unavailable', 'The saved conversation could not be verified. Retry opening this same chat.')


def _key(value):
    if not isinstance(value, str) or not 8 <= len(value) <= 128 or '\0' in value:
        fail(422, 'idempotency_key_required', 'Provide a stable key for this chat request.')
    try:
        value.encode('utf-8', 'strict')
    except UnicodeError:
        fail(422, 'idempotency_key_required', 'Use a valid stable key for this chat request.')


def _body(row):
    if row['storage_locator'] is None:
        fail(410, 'chat_removed', 'This conversation has been removed.')
    try:
        return chat_storage.configured().read(scope(row), row['id'], row['storage_locator'])
    except (OSError, ValueError) as error:
        _storage_failure(error)


def _queue_old(conn, row):
    if row['storage_locator'] is not None:
        conn.execute('INSERT INTO chat_storage_garbage(workspace_id,user_id,chat_id,storage_locator) VALUES(%s,%s,%s,%s)',
                     (row['workspace_id'], row['user_id'], row['id'], jsonb(row['storage_locator'])))


def _replace_body(conn, row, body, tier):
    revision = row['content_revision'] + 1
    try:
        locator = chat_storage.configured().write(scope(row), row['id'], revision, tier, body)
    except (OSError, ValueError) as error:
        _storage_failure(error)
    _queue_old(conn, row)
    conn.execute('UPDATE chat_sessions SET storage_locator=%s,content_revision=%s,memory_tier=%s WHERE id=%s',
                 (jsonb(locator), revision, tier, row['id']))


def first_sentence(prompt):
    # Keep the first actual sentence, including Bengali danda. An unpunctuated
    # prompt uses its first line; display length is bounded in Unicode points.
    line = prompt.strip().splitlines()[0].strip()
    scanned = re.sub(r'(?<!\w)(?:[A-Za-z]\.){2,}',
                     lambda item: item.group().replace('.', '\uff0e'), line)
    scanned = re.sub(r'\b(?:Mr|Mrs|Ms|Dr|Prof|St)\.',
                     lambda item: item.group().replace('.', '\uff0e'), scanned)
    match = re.search(r'[!?।。！？]|\.(?=\s|$)', scanned)
    title = line[:match.end()] if match else line
    return title[:160] or 'New chat'


def create(conn, user, workspace, body, key):
    _key(key)
    project_id = body.get('project_id')
    if project_id is not None and (not isinstance(project_id, str) or re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}', project_id) is None):
        fail(422, 'invalid_project', 'Choose an available project.')
    request_hash = digest(body)
    old = conn.execute('SELECT * FROM chat_sessions WHERE workspace_id=%s AND user_id=%s AND idempotency_key=%s',
                       (workspace['id'], user['user_id'], key)).fetchone()
    if old:
        if old['request_hash'] != request_hash:
            fail(409, 'idempotency_conflict', 'This key belongs to a different new chat.')
        return _summary(_row(conn, user, workspace, old['id']))
    if project_id:
        from .jobs import project
        project(conn, workspace['id'], project_id)
    else:
        project_id = uid('project')
        project = conn.execute('INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,%s) RETURNING *',
                               (project_id, workspace['id'], 'New chat')).fetchone()
        conn.execute('INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,1,%s)',
                     (project_id, jsonb({'name': project['name'], 'timeline': project['timeline'], 'is_archived': project['is_archived']})))
    ident = uid('chat')
    row = conn.execute('''INSERT INTO chat_sessions(id,workspace_id,user_id,project_id,idempotency_key,request_hash)
                          VALUES(%s,%s,%s,%s,%s,%s) RETURNING *''',
                       (ident, workspace['id'], user['user_id'], project_id, key, request_hash)).fetchone()
    try:
        locator = chat_storage.configured().write(scope(row), ident, 1, 'short_term',
                    {'schema_version': 'chat-content-v1', 'chat_id': ident, 'turns': []})
    except (OSError, ValueError) as error:
        _storage_failure(error)
    conn.execute('UPDATE chat_sessions SET storage_locator=%s WHERE id=%s', (jsonb(locator), ident))
    audit(conn, workspace['id'], user['user_id'], 'chat.created', ident)
    return _summary(row)


def _cursor(value, user, workspace):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    secret = config.SECRET.encode()
    signature = hmac.new(secret, (workspace['id'] + ':' + user['user_id'] + ':').encode() + raw, hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(raw).decode().rstrip('=') + '.' + signature


def _decode_cursor(value, user, workspace):
    if not isinstance(value, str) or len(value) > 2048:
        fail(422, 'invalid_cursor', 'Refresh the chat history list.')
    try:
        encoded, signature = value.split('.')
        raw = base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4))
        result = json.loads(raw)
        if not hmac.compare_digest(_cursor(result, user, workspace), value):
            raise ValueError()
        if type(result) is not dict or set(result) != {'last_used_at', 'id'}:
            raise ValueError()
        return datetime.fromisoformat(result['last_used_at']), result['id']
    except (ValueError, TypeError, KeyError, UnicodeError):
        fail(422, 'invalid_cursor', 'Refresh the chat history list.')


def list_chats(conn, user, workspace, *, limit=30, cursor=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        fail(422, 'invalid_limit', 'Choose at most 100 chats per page.')
    boundary = _decode_cursor(cursor, user, workspace) if cursor else None
    rows = conn.execute("""SELECT c.* FROM chat_sessions c
        JOIN users u ON u.id=c.user_id AND u.deleted_at IS NULL
        LEFT JOIN projects p ON p.id=c.project_id AND p.workspace_id=c.workspace_id
        WHERE c.workspace_id=%s AND c.user_id=%s AND c.deleted_at IS NULL
        AND (c.project_id IS NULL OR p.archived=false)
        AND (%s::timestamptz IS NULL OR (c.last_used_at,c.id)<(%s::timestamptz,%s::text))
        ORDER BY c.last_used_at DESC,c.id DESC LIMIT %s""",
        (workspace['id'], user['user_id'], boundary[0] if boundary else None,
         boundary[0] if boundary else None, boundary[1] if boundary else None, limit + 1)).fetchall()
    more = len(rows) > limit;rows = rows[:limit]
    next_cursor = _cursor({'last_used_at': rows[-1]['last_used_at'].isoformat(), 'id': rows[-1]['id']}, user, workspace) if more else None
    return {'items': [_summary(row) for row in rows], 'next_cursor': next_cursor, 'policy': policy()}


def _turns(conn, row, body):
    prompts = {entry['id']: entry['prompt'] for entry in body['turns']
               if type(entry) is dict and type(entry.get('id')) is str and type(entry.get('prompt')) is str}
    rows = conn.execute('SELECT * FROM chat_turns WHERE chat_id=%s ORDER BY ordinal', (row['id'],)).fetchall()
    result = []
    for turn in rows:
        prompt = prompts.get(turn['id'])
        if prompt is None or hashlib.sha256(prompt.encode()).hexdigest() != turn['prompt_sha256']:
            fail(503, 'chat_storage_unavailable', 'The saved conversation could not be verified.')
        result.append({'id': turn['id'], 'ordinal': turn['ordinal'], 'prompt': prompt,
                       'mode': turn['mode'], 'capability_id': turn['capability_id'], 'job_id': turn['job_id'],
                       'created_at': turn['created_at'].isoformat(), 'content_state': 'available'})
    if len(result) != row['turn_count'] or len(prompts) != len(result):
        fail(503, 'chat_storage_unavailable', 'The saved conversation index could not be verified.')
    return result


def get(conn, user, workspace, ident, *, touch=False):
    row = _row(conn, user, workspace, ident, write=touch)
    body = _body(row)
    if touch:
        if row['memory_tier'] != 'short_term':
            _replace_body(conn, row, body, 'short_term')
        conn.execute('UPDATE chat_sessions SET last_used_at=now(),updated_at=now(),revision=revision+1,memory_tier=%s WHERE id=%s',
                     ('short_term', ident))
        row = conn.execute('SELECT * FROM chat_sessions WHERE id=%s', (ident,)).fetchone()
    return {'chat': _summary(row), 'turns': _turns(conn, row, body)}


def rename(conn, user, workspace, ident, title):
    row = _row(conn, user, workspace, ident, write=True)
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 160 or '\0' in title:
        fail(422, 'invalid_chat_title', 'Enter a title of 1–160 characters.')
    try:
        title.encode('utf-8', 'strict')
    except UnicodeError:
        fail(422, 'invalid_chat_title', 'Use valid text for the chat title.')
    row = conn.execute("UPDATE chat_sessions SET title=%s,title_source='custom',updated_at=now(),revision=revision+1 WHERE id=%s RETURNING *",
                       (title.strip(), ident)).fetchone()
    audit(conn, workspace['id'], user['user_id'], 'chat.renamed', ident)
    return _summary(row)


def delete(conn, user, workspace, ident):
    row = _row(conn, user, workspace, ident, write=True)
    _cancel_jobs(conn, row)
    _queue_old(conn, row)
    conn.execute("UPDATE chat_sessions SET deleted_at=now(),title='Deleted chat',storage_locator=NULL,updated_at=now(),revision=revision+1 WHERE id=%s", (ident,))
    chat_storage.configured().cache.forget_chat(scope(row), ident)
    audit(conn, workspace['id'], user['user_id'], 'chat.deleted', ident)
    return {'deleted': True, 'id': ident}


def _cancel_jobs(conn, row):
    from . import chat_jobs, jobs
    chat_jobs.cancel_plans(conn, row['id'])
    # Foreign derivations are invalidated by runtime/source checks. Do not lock
    # their job rows while holding this source workspace and chat: a second
    # deleter could otherwise acquire the two workspaces' jobs in reverse order.
    bound = conn.execute("""SELECT j.id AS job_id FROM jobs j WHERE j.user_id=%s AND j.workspace_id=%s AND
        (EXISTS(SELECT 1 FROM chat_turns t WHERE t.chat_id=%s AND t.job_id=j.id)
          OR (jsonb_typeof(j.payload->'private_chat_ids')='array'
            AND j.payload->'private_chat_ids' @> jsonb_build_array(%s::text)))
        ORDER BY j.id""", (row['user_id'],row['workspace_id'],row['id'],row['id'])).fetchall()
    for item in bound:
        job = conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE', (item['job_id'],)).fetchone()
        if job is not None and job['state'] not in config.TERMINAL:
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s', (job['id'],))
            if job['state'] == 'queued':
                jobs.terminal(conn, row['workspace_id'], job['id'], 'cancelled')


def erase_user(conn, user_id):
    """Account deletion withdraws private chats even in multi-owner workspaces.

    The account operation acquires all affected workspace locks in ascending
    order before calling this helper. Reacquisition here is safe for direct
    internal callers, and chat/job lock order matches ordinary chat mutations.
    """
    spaces = conn.execute('SELECT DISTINCT workspace_id FROM chat_sessions WHERE user_id=%s ORDER BY workspace_id',
                          (user_id,)).fetchall()
    for item in spaces:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (item['workspace_id'],))
    rows = conn.execute('SELECT * FROM chat_sessions WHERE user_id=%s AND deleted_at IS NULL ORDER BY workspace_id,id FOR UPDATE',
                        (user_id,)).fetchall()
    for row in rows:
        _cancel_jobs(conn, row)
        _queue_old(conn, row)
        conn.execute("UPDATE chat_sessions SET deleted_at=now(),title='Deleted chat',storage_locator=NULL,updated_at=now(),revision=revision+1 WHERE id=%s", (row['id'],))
        chat_storage.configured().cache.forget_chat(scope(row), row['id'])
    return len(rows)


def add_turn(conn, user, workspace, ident, body, key):
    row = _row(conn, user, workspace, ident, write=True)
    _key(key)
    prompt = body.get('prompt');mode = body.get('mode');capability = body.get('capability_id')
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT or '\0' in prompt or type(mode) is not str or mode not in MODES:
        fail(422, 'invalid_chat_message', 'Enter a prompt and choose a supported task.')
    try:
        prompt.encode('utf-8', 'strict')
    except UnicodeError:
        fail(422, 'invalid_chat_message', 'Use valid text for this message.')
    if capability is not None and (not isinstance(capability, str) or re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,159}', capability) is None):
        fail(422, 'invalid_chat_message', 'Choose a supported model.')
    request_hash = digest(body)
    previous = conn.execute('SELECT * FROM chat_turns WHERE chat_id=%s AND idempotency_key=%s', (ident, key)).fetchone()
    content = _body(row)
    if previous:
        if previous['request_hash'] != request_hash:
            fail(409, 'idempotency_conflict', 'This message key belongs to another prompt.')
        turn = next(item for item in _turns(conn, row, content) if item['id'] == previous['id'])
        return {'chat': _summary(row), 'turn': turn}
    if row['turn_count'] >= MAX_TURNS:
        fail(409, 'chat_turn_limit', 'Start a new chat to continue; this conversation remains available.')
    turn_id = uid('turn');ordinal = row['turn_count'] + 1
    at = now()
    content['turns'].append({'id': turn_id, 'prompt': prompt, 'created_at': at.isoformat()})
    _replace_body(conn, row, content, 'short_term')
    conn.execute('''INSERT INTO chat_turns(id,chat_id,ordinal,idempotency_key,request_hash,prompt_sha256,mode,capability_id,created_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                 (turn_id, ident, ordinal, key, request_hash, hashlib.sha256(prompt.encode()).hexdigest(), mode, capability, at))
    title = first_sentence(prompt) if row['turn_count'] == 0 and row['title_source'] == 'automatic' else row['title']
    conn.execute('''UPDATE chat_sessions SET title=%s,turn_count=turn_count+1,last_used_at=now(),updated_at=now(),
                    revision=revision+1,memory_tier='short_term' WHERE id=%s''', (title, ident))
    row = conn.execute('SELECT * FROM chat_sessions WHERE id=%s', (ident,)).fetchone()
    return {'chat': _summary(row), 'turn': _turns(conn, row, content)[-1]}


def _turn(conn, row, turn_id):
    turn = conn.execute('SELECT * FROM chat_turns WHERE id=%s AND chat_id=%s FOR UPDATE', (turn_id, row['id'])).fetchone()
    if not turn:
        fail(404, 'chat_turn_not_found', 'This message is unavailable in the chat.')
    return turn


def bound_job(conn, user, workspace, chat_id, turn_id):
    row = _row(conn, user, workspace, chat_id, write=True)
    return _turn(conn, row, turn_id)['job_id']


def bind_quote(conn, user, workspace, chat_id, turn_id, body, *, approved_original_prompt=None):
    row = _row(conn, user, workspace, chat_id, write=True)
    turn = _turn(conn, row, turn_id)
    actual = next(item for item in _turns(conn, row, _body(row)) if item['id'] == turn_id)
    supplied = body.get('input', {}).get('prompt')
    if approved_original_prompt is not None:
        supplied = approved_original_prompt
    if (supplied != actual['prompt'] or body.get('project_id') != row['project_id'] or
            body.get('mode_group', turn['mode']) != turn['mode'] or
            turn['capability_id'] not in (None, 'auto', body.get('capability_id'))):
        fail(409, 'chat_turn_changed', 'The selected chat message, task or model changed; send a new message.')
    return {'chat_id': row['id'], 'turn_id': turn['id'], 'prompt_sha256': turn['prompt_sha256']}


def validate_admission(conn, user, workspace, quote):
    binding = quote.get('chat')
    if binding is None:
        return
    if type(binding) is not dict:
        fail(409, 'chat_turn_changed', 'The accepted chat binding is unavailable.')
    row = _row(conn, user, workspace, binding.get('chat_id'), write=True)
    turn = _turn(conn, row, binding.get('turn_id'))
    if row['project_id'] != quote.get('project_id') or turn['prompt_sha256'] != binding.get('prompt_sha256'):
        fail(409, 'chat_turn_changed', 'The accepted chat binding changed.')


def bind_job(conn, quote, job_id):
    binding = quote.get('chat')
    if not binding:
        return
    row = conn.execute('SELECT * FROM chat_sessions WHERE id=%s FOR UPDATE', (binding['chat_id'],)).fetchone()
    if not row or row['deleted_at'] is not None:
        fail(409, 'chat_removed', 'This chat has been removed.')
    turn = _turn(conn, row, binding['turn_id'])
    if turn['job_id'] is not None and turn['job_id'] != job_id:
        fail(409, 'chat_turn_already_submitted', 'This message already has its original job.')
    if turn['prompt_sha256'] != binding.get('prompt_sha256'):
        fail(409, 'chat_turn_changed', 'This message does not match its accepted prompt.')
    job = conn.execute('SELECT id,workspace_id,user_id,project_id,quote_id,payload FROM jobs WHERE id=%s', (job_id,)).fetchone()
    if not job or (job['workspace_id'], job['user_id'], job['project_id']) != (row['workspace_id'], row['user_id'], row['project_id']):
        fail(409, 'chat_turn_changed', 'This job does not belong to the chat message.')
    if job['payload'].get('chat') != binding or job['quote_id'] != quote.get('id'):
        fail(409, 'chat_turn_changed', 'This job does not match the accepted chat quote.')
    conn.execute('UPDATE chat_turns SET job_id=%s WHERE id=%s', (job_id, turn['id']))
    conn.execute('UPDATE chat_sessions SET updated_at=now(),revision=revision+1 WHERE id=%s', (row['id'],))


def prior_turns(conn, user, workspace, chat_id, before_turn_id, limit=6):
    if type(limit) is not int or not 0 <= limit <= 20:
        fail(422, 'invalid_limit', 'Choose a bounded conversation context.')
    row = _row(conn, user, workspace, chat_id)
    all_turns = _turns(conn, row, _body(row))
    selected = next((item for item in all_turns if item['id'] == before_turn_id), None)
    if selected is None:
        fail(404, 'chat_turn_not_found', 'This message is unavailable in the chat.')
    return [item for item in all_turns if item['ordinal'] < selected['ordinal']][-limit:] if limit else []


def export_chats(conn, user_id, workspace_id=None, project_id=None, limit=1000, max_bytes=16 * 1024 * 1024):
    rows = conn.execute('''SELECT c.id,c.workspace_id FROM chat_sessions c JOIN users u ON u.id=c.user_id AND u.deleted_at IS NULL
        JOIN projects p ON p.id=c.project_id AND p.workspace_id=c.workspace_id AND p.archived=false
        JOIN memberships m ON m.workspace_id=c.workspace_id AND m.user_id=c.user_id
        WHERE c.user_id=%s AND c.deleted_at IS NULL AND (%s::text IS NULL OR c.workspace_id=%s)
        AND (%s::text IS NULL OR c.project_id=%s) ORDER BY c.workspace_id,c.id LIMIT %s''',
        (user_id, workspace_id, workspace_id, project_id, project_id, limit + 1)).fetchall()
    if len(rows) > limit:
        fail(413, 'export_too_large', 'Export a smaller project or workspace.')
    result = [];used = 2
    for row in rows:
        item = get(conn, {'user_id': user_id}, {'id': row['workspace_id']}, row['id'])
        used += len(chat_storage.packed(item)) + 1
        if used > max_bytes:
            fail(413, 'export_too_large', 'Export a smaller project or workspace.')
        result.append(item)
    return result


def cleanup(limit=100):
    """Move actual bodies by inactivity, then remove committed obsolete files."""
    moved = removed = 0
    with transaction() as conn:
        candidates = conn.execute('''SELECT c.id,c.workspace_id FROM chat_sessions c
            LEFT JOIN users u ON u.id=c.user_id LEFT JOIN projects p ON p.id=c.project_id
            WHERE (c.deleted_at IS NULL AND (u.deleted_at IS NOT NULL OR p.archived=true OR
               (c.last_used_at<now()-interval '15 days' AND c.memory_tier<>'long_term') OR
               (c.last_used_at<now()-interval '7 days' AND c.last_used_at>=now()-interval '15 days' AND c.memory_tier<>'intermediate')))
            ORDER BY c.last_used_at LIMIT %s''', (limit,)).fetchall()
        for candidate in sorted(candidates, key=lambda item: (item['workspace_id'], item['id'])):
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (candidate['workspace_id'],))
            row = conn.execute('''SELECT c.*,u.deleted_at AS user_deleted,p.archived AS project_deleted FROM chat_sessions c
                LEFT JOIN users u ON u.id=c.user_id LEFT JOIN projects p ON p.id=c.project_id
                WHERE c.id=%s FOR UPDATE OF c''', (candidate['id'],)).fetchone()
            if row['deleted_at'] is not None:
                continue
            if row['user_deleted'] is not None or row['project_deleted'] is True:
                _cancel_jobs(conn, row)
                _queue_old(conn, row)
                conn.execute("UPDATE chat_sessions SET deleted_at=now(),title='Deleted chat',storage_locator=NULL,updated_at=now(),revision=revision+1 WHERE id=%s", (row['id'],))
                chat_storage.configured().cache.forget_chat(scope(row), row['id'])
            else:
                tier = tier_for(row['last_used_at'])
                if tier != row['memory_tier']:
                    _replace_body(conn, row, _body(row), tier)
                    conn.execute('UPDATE chat_sessions SET updated_at=now(),revision=revision+1 WHERE id=%s', (row['id'],))
                    moved += 1
    # Pointer updates above have committed. No rollback can restore a locator
    # whose file this phase removes. Readers hold a share lock until body read.
    with transaction() as conn:
        garbage = conn.execute('SELECT * FROM chat_storage_garbage ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED', (limit,)).fetchall()
        for item in garbage:
            chat_storage.configured().remove(item['workspace_id'] + ':' + item['user_id'], item['chat_id'], item['storage_locator'])
            conn.execute('DELETE FROM chat_storage_garbage WHERE id=%s', (item['id'],))
            removed += 1
    # Known chat locks prove that no writer/read-side decryption is still using
    # an orphan left by a process/transaction failure. This runs in a separate
    # committed-pointer phase, never alongside a rollbackable pointer update.
    sweep_ids = {item['chat_id'] for item in garbage} | {item['id'] for item in candidates}
    with transaction() as conn:
        rows = conn.execute('SELECT id,workspace_id FROM chat_sessions WHERE id=ANY(%s) ORDER BY workspace_id,id',
                            (list(sweep_ids),)).fetchall()
        for item in rows:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (item['workspace_id'],))
            row = conn.execute('SELECT * FROM chat_sessions WHERE id=%s FOR UPDATE', (item['id'],)).fetchone()
            removed += chat_storage.configured().sweep(scope(row), row['id'], row['storage_locator'])
    return {'chat_bodies_moved': moved, 'chat_obsolete_bodies_removed': removed}
