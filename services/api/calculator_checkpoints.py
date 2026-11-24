"""One calculator intent/deadline and encrypted, fenced two-phase checkpoints."""
from datetime import timedelta
import json
import re

from . import config, crypto, jobs, fixed_tools
from .db import transaction, digest, jsonb

CALL = 'calculator.call.v1'
FINAL = 'calculator.final.v1'
STAGES = (CALL, FINAL)


class StageUncertain(ValueError):
    code = 'TOOL_STAGE_UNCERTAIN'


class StageConflict(ValueError):
    code = 'TOOL_STAGE_CONFLICT'


def _clock(conn):
    return conn.execute('SELECT clock_timestamp() AS at').fetchone()['at']


def _workflow_hash(q, origin):
    return digest({'input_digest': q['input_digest'], 'tool_profile': q['tool_profile'],
                   'tool_profile_sha256': q['tool_profile_sha256'], 'parameters': q['parameters'],
                   'limits': fixed_tools.limits(q), 'origin': origin.isoformat()})


def _principal(conn, current):
    if not conn.execute("""SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id
        WHERE u.id=%s AND m.workspace_id=%s AND u.deleted_at IS NULL
        AND m.role IN ('owner','admin','editor') FOR SHARE OF u,m""",
        (current['user_id'], current['workspace_id'])).fetchone():
        raise fixed_tools.protocol.FixedToolError('TOOL_AUTHORITY_CHANGED')


def _locked(conn, job, *, require_lease=True):
    from .operations import assert_writer
    from .worker import _owns, LeaseLost
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
    current = jobs.internal_job(conn, job['workspace_id'], job['id'], True)
    assert_writer(conn)  # Fresh wall-clock writer authority after lock waits.
    if current['state'] in config.TERMINAL or current['cancel_requested']:
        raise InterruptedError('Calculator work was cancelled')
    if require_lease and (not job.get('_lease_token') or not _owns(conn, job)):
        raise LeaseLost('Calculator workflow lease was superseded')
    _principal(conn, current)
    from .operations import assert_route
    from .rights import withdrawn
    assert_route(conn,current['payload'],accepted=True)
    if withdrawn(conn,current['payload']):raise fixed_tools.protocol.FixedToolError('TOOL_AUTHORITY_CHANGED')
    fixed_tools.assert_current(current['payload'])
    if digest(current['payload']) != digest(job['payload']):
        raise StageConflict('Accepted calculator inputs changed')
    # Principal/route checks may wait for independently locked authority rows.
    # The writer row is already held: these are fresh wall-clock observations.
    assert_writer(conn)
    if require_lease and not _owns(conn,job):raise LeaseLost('Calculator workflow lease expired during authority checks')
    return current


def _session(conn, current):
    row = conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s FOR UPDATE', (current['id'],)).fetchone()
    if not row or row['workspace_id'] != current['workspace_id'] or row['route'] != current['payload']['route']:
        raise StageConflict('Calculator workflow intent is unavailable')
    if row['request_hash'] != _workflow_hash(current['payload'], row['created_at']):
        raise StageConflict('Calculator workflow intent changed')
    clock = _clock(conn)
    deadline = row['created_at'] + timedelta(seconds=fixed_tools.protocol.BUDGET_POLICY['max_execution_seconds'])
    if not row['created_at'] <= clock < deadline:
        raise fixed_tools.protocol.FixedToolError('TOOL_DEADLINE_EXCEEDED')
    return row, deadline


def _context(job, stage):
    return 'calculator-stage:' + job['workspace_id'] + ':' + job['id'] + ':' + stage


def _read_completed(conn, job, stage):
    row = conn.execute('SELECT * FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE', (job['id'], stage)).fetchone()
    if not row or row['state'] != 'completed' or not row['result_ciphertext']:
        raise StageUncertain('Only a proven completed calculator stage can be resumed')
    if row['workspace_id'] != job['workspace_id'] or row['pins'] != job['payload']['tool_profile']:
        raise StageConflict('Calculator checkpoint profile changed')
    value = crypto.open_json(row['result_ciphertext'], context=_context(job, stage))
    previous = _read_completed(conn, job, CALL) if stage == FINAL else None
    fixed_tools.protocol.validate_stage_result(stage, value, row['usage'],
        tool_profile=job['payload']['tool_profile'], limits=fixed_tools.limits(job['payload']), previous=previous)
    return {'value': value, 'usage': row['usage']}


def open_session(job):
    with transaction() as conn:
        current = _locked(conn, job)
        row = conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s FOR UPDATE', (job['id'],)).fetchone()
        if row is None:
            origin = _clock(conn)
            conn.execute("""INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token,created_at,updated_at)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""", (job['id'], job['workspace_id'], job['payload']['route'],
                _workflow_hash(job['payload'], origin), job['_lease_token'], origin, origin))
        _row, deadline = _session(conn, current)
        _locked(conn,job)

    def identity(stage, request_hash, pins):
        if (stage not in STAGES or not isinstance(request_hash, str) or not re.fullmatch('[a-f0-9]{64}', request_hash)
                or not isinstance(pins, dict) or digest(pins) != job['payload']['tool_profile_sha256']):
            raise StageConflict('Calculator stage identity changed')

    def intent(stage, request_hash, pins):
        identity(stage, request_hash, pins)
        with transaction() as conn:
            current = _locked(conn, job); _session(conn, current)
            if stage == FINAL:_read_completed(conn, job, CALL)
            row = conn.execute('SELECT * FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE', (job['id'], stage)).fetchone()
            if row:
                if row['request_hash'] != request_hash or row['pins'] != pins:
                    raise StageConflict('A calculator stage belongs to changed inputs')
                completed = _read_completed(conn, job, stage)
                _locked(conn,job); _session(conn,current)
                return {'state': 'completed', 'result': completed['value'], 'usage': completed['usage']}
            if stage == CALL and conn.execute('SELECT 1 FROM research_stages WHERE job_id=%s AND stage_id=%s', (job['id'], FINAL)).fetchone():
                raise StageConflict('Calculator final stage has no matching call proof')
            conn.execute("""INSERT INTO research_stages(job_id,workspace_id,stage_id,request_hash,pins,state)
                VALUES(%s,%s,%s,%s,%s,'dispatching')""", (job['id'], job['workspace_id'], stage, request_hash, jsonb(pins)))
            _locked(conn,job); _session(conn,current)
            return {'state': 'new'}

    def result(stage, request_hash, pins, value, usage):
        identity(stage, request_hash, pins)
        if not isinstance(value, dict) or len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > 32768:
            raise StageConflict('Calculator checkpoint exceeds its envelope')
        with transaction() as conn:
            current = _locked(conn, job); _session(conn, current)
            previous = _read_completed(conn, job, CALL) if stage == FINAL else None
            fixed_tools.protocol.validate_stage_result(stage, value, usage, tool_profile=pins,
                limits=fixed_tools.limits(job['payload']), previous=previous)
            row = conn.execute('SELECT * FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE', (job['id'], stage)).fetchone()
            if not row or row['request_hash'] != request_hash or row['pins'] != pins:
                raise StageConflict('No matching original calculator stage intent exists')
            if row['state'] == 'completed':
                old = _read_completed(conn, job, stage)
                if old != {'value': value, 'usage': usage}:raise StageConflict('A completed checkpoint cannot be replaced')
                _locked(conn,job); _session(conn,current)
                return
            _locked(conn,job); _session(conn,current)
            sealed = crypto.seal_json(value, context=_context(job, stage))
            conn.execute("""UPDATE research_stages SET state='completed',result_ciphertext=%s,usage=%s,
                updated_at=clock_timestamp() WHERE job_id=%s AND stage_id=%s""", (jsonb(sealed), jsonb(usage), job['id'], stage))
            _locked(conn,job); _session(conn,current)
    return deadline, intent, result


def validate_publication(conn, current, result):
    """Prove final bytes/usage from durable checkpoints before any publication."""
    from .operations import assert_writer
    assert_writer(conn); _principal(conn, current)
    fixed_tools.validate_publication(current['payload'], result)
    _session(conn, current)
    call = _read_completed(conn, current, CALL); final = _read_completed(conn, current, FINAL)
    if result['text'] != final['value']['answer'] or result['tool_result'] != call['value']['tool_result']:
        raise StageConflict('Calculator publication differs from its completed proof')
    total = {key: call['usage'][key] + final['usage'][key] for key in ('input_tokens', 'output_tokens', 'cached_tokens')}
    total['authoritative'] = True
    if result.get('usage') != total:raise StageConflict('Calculator aggregate usage changed')

    # Checkpoint row locks above can wait. Refresh all time-sensitive authority
    # after them; completed safety holds have no active worker lease to renew.
    outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s FOR UPDATE',(current['id'],)).fetchone()
    if not outbox:raise StageConflict('Calculator publication has no dispatcher receipt')
    if outbox['done']:
        if current['state']!='validating' or not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(current['id'],)).fetchone():
            raise StageConflict('Only a verified held result can publish after its lease closes')
    else:
        from .worker import _owns,LeaseLost
        if not outbox['lease_token'] or not _owns(conn,{**current,'_lease_token':outbox['lease_token']}):
            raise LeaseLost('Calculator publication lease expired while reading checkpoints')
    fixed_tools.assert_current(current['payload'])
    if not outbox['done'] and not _owns(conn,{**current,'_lease_token':outbox['lease_token']}):
        raise LeaseLost('Calculator publication lease expired during its final authority checks')
    _session(conn,current)
    assert_writer(conn)
