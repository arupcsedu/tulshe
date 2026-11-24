"""Bounded staff snapshots of recorded allocation leases, never kernel/billing data.

Capture uses its own fresh repeatable-read, read-only transaction. Pages never
consult live jobs/leases: the durable admin action contains one immutable cohort.
Expired actions retain a small idempotency tombstone, not their row contents.
"""
import base64
import binascii
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import hmac
import json
import math
import re

from . import config, operations
from .db import transaction, digest, jsonb, audit, now
from .errors import fail

KIND = 'operations.execution_report'
TTL_SECONDS = 86400
MAX_ROWS = 10000
MAX_BYTES = 8 * 1024 * 1024
MAX_ROW_BYTES = 8192
MAX_RETAINED = 16
MAX_RETAINED_BYTES = 64 * 1024 * 1024
PAGE_MAX = 200
QUERY_TIMEOUT_MS = 3000
CURSOR_SECONDS = 900
REPORT_LOCK = 7092135
ID_PATTERN = r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}'
FIELDS = ('id', 'job_id', 'workspace_id', 'claim_ordinal', 'route', 'capability_id',
          'model_id', 'release_id', 'pins_sha256', 'task_queue', 'pool_id',
          'gpu_policy_profile', 'physical_device', 'placement_status', 'claimed_at',
          'last_confirmed_at', 'last_expires_at', 'closed_at', 'effective_end_at',
          'close_reason', 'clock_anomaly', 'rate_status', 'rate_profile_id',
          'rate_profile_version', 'rate_profile_sha256', 'rate_currency', 'hourly_usd')
DESCRIPTOR_FIELDS = ('report_version', 'snapshot_id', 'as_of', 'window_start',
                     'expires_at', 'scope', 'row_count', 'summary', 'expired')
ERRORS = {'authorization_changed', 'report_overflow', 'report_query_timeout',
          'report_budget_exceeded', 'invalid_execution_report', 'execution_report_failed',
          'interrupted_unknown'}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('Invalid report timestamp')
    return value.astimezone(timezone.utc)


def timestamp(value):
    return instant(value).isoformat()


def parameters(value):
    if not isinstance(value, dict) or set(value) - {'lookback_hours', 'workspace_id', 'pool_id'}:
        fail(422, 'invalid_action', 'Choose only a lookback, workspace or resource pool.')
    hours = value.get('lookback_hours', 24)
    if type(hours) is not int or not 1 <= hours <= 168:
        fail(422, 'invalid_action', 'Choose a lookback between 1 and 168 hours.')
    for key in ('workspace_id', 'pool_id'):
        if key in value and (not isinstance(value[key], str) or not re.fullmatch(ID_PATTERN, value[key])):
            fail(422, 'invalid_action', 'Choose a valid workspace or resource pool.')
    return {'lookback_hours': hours, **{key: value[key] for key in ('workspace_id', 'pool_id') if key in value}}


def _decimal(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,8})?', value):
        raise ValueError('Invalid declared rate')
    result = Decimal(value)
    if not result.is_finite() or result < 0:
        raise ValueError('Invalid declared rate')
    return result


def _money(value):
    return format(value.quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP), 'f')


def _seconds(start, end):
    delta = end - start
    return Decimal(delta.days * 86400 + delta.seconds) + Decimal(delta.microseconds) / 1000000


def _union(intervals):
    total = Decimal(0)
    edge = None
    for start, end in sorted(intervals):
        if edge is None or start > edge:
            total += _seconds(start, end)
        elif end > edge:
            total += _seconds(edge, end)
        edge = max(edge, end) if edge is not None else end
    return total


def _item(raw, start, as_of):
    if not isinstance(raw, dict) or set(raw) != {*FIELDS, 'job_state'}:
        raise ValueError('Unexpected lease fields')
    for key in FIELDS:
        value = raw[key]
        if isinstance(value, str) and (len(value) > 512 or any(ord(c) < 32 for c in value)):
            raise ValueError('Unbounded lease field')
    for key in ('id', 'job_id', 'workspace_id', 'route', 'capability_id', 'task_queue', 'pool_id', 'gpu_policy_profile'):
        if not isinstance(raw[key], str) or not re.fullmatch(ID_PATTERN, raw[key]):
            raise ValueError('Invalid lease field')
    if raw['model_id'] is not None and (not isinstance(raw['model_id'], str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:@+\-]{0,511}', raw['model_id'])):
        raise ValueError('Invalid model ID')
    for key in ('release_id', 'rate_profile_id', 'rate_profile_version'):
        if raw[key] is not None and (not isinstance(raw[key], str) or not re.fullmatch(ID_PATTERN, raw[key])):
            raise ValueError('Invalid optional lease field')
    if not isinstance(raw['pins_sha256'], str) or not re.fullmatch('[a-f0-9]{64}', raw['pins_sha256']):
        raise ValueError('Invalid pin hash')
    if type(raw['claim_ordinal']) is not int or raw['claim_ordinal'] < 1 or type(raw['clock_anomaly']) is not bool:
        raise ValueError('Invalid lease identity')
    if raw['placement_status'] not in {'cpu', 'known', 'unknown'} or raw['job_state'] not in {'queued', 'processing', 'validating', 'completed', 'partial', 'failed', 'cancelled'}:
        raise ValueError('Invalid lease placement/state')
    if raw['physical_device'] is not None and (type(raw['physical_device']) is not int or raw['physical_device'] not in (0, 4)):
        raise ValueError('Invalid physical device')
    if raw['placement_status'] == 'known' and raw['physical_device'] is None:
        raise ValueError('Missing physical device')
    if raw['close_reason'] not in {None, 'completed', 'partial', 'failed', 'cancelled', 'safety_hold', 'provider_deferred', 'expired', 'superseded'}:
        raise ValueError('Invalid closure')
    if raw['rate_status'] not in {'configured', 'missing', 'invalid', 'not_applicable', 'unknown_placement'}:
        raise ValueError('Invalid rate status')
    value = dict(raw)
    for key in ('claimed_at', 'last_confirmed_at', 'last_expires_at', 'closed_at', 'effective_end_at'):
        if raw[key] is not None:
            value[key] = timestamp(raw[key])
    begin = max(start, instant(raw['claimed_at']))
    end = min(as_of, instant(raw['last_expires_at']))
    if raw['effective_end_at'] is not None:
        end = min(end, instant(raw['effective_end_at']))
    anomaly = (raw['clock_anomaly'] or end < begin
               or not instant(raw['claimed_at']) <= instant(raw['last_confirmed_at']) <= as_of
               or raw['closed_at'] is not None and instant(raw['closed_at']) > as_of)
    value['clock_anomaly'] = anomaly
    value['interval_start'] = timestamp(begin)
    value['interval_end'] = timestamp(max(begin, end))
    value['allocation_seconds'] = (None if anomaly or raw['placement_status'] == 'unknown'
                                   else float(_seconds(begin, end)))
    if raw['rate_status'] == 'configured':
        if (raw['placement_status'] != 'known' or raw['rate_currency'] != 'USD'
                or not all(isinstance(raw[k], str) and raw[k] for k in ('rate_profile_id', 'rate_profile_version', 'rate_profile_sha256'))
                or not re.fullmatch('[a-f0-9]{64}', raw['rate_profile_sha256'])):
            raise ValueError('Invalid configured rate')
        _decimal(raw['hourly_usd'])
    return value


def summarize(items, jobs):
    states = [job['state'] for job in jobs]
    missing = sum(job['attempts'] < 0 or job['attempts'] > job['recorded_claims'] for job in jobs)
    summary = {
        'coverage': 'recorded_leases_only', 'lease_count': len(items),
        'open_lease_count': sum(i['closed_at'] is None for i in items),
        'closed_lease_count': sum(i['closed_at'] is not None for i in items),
        'failed_lease_count': sum(i['close_reason'] == 'failed' for i in items),
        'cancelled_lease_count': sum(i['close_reason'] == 'cancelled' for i in items),
        'expired_lease_count': sum(i['close_reason'] == 'expired' or (i['closed_at'] is None and instant(i['last_expires_at']) <= instant(i['interval_end'])) for i in items),
        'cpu_lease_count': sum(i['placement_status'] == 'cpu' for i in items),
        'unknown_placement_lease_count': sum(i['placement_status'] == 'unknown' for i in items),
        'anomalous_lease_count': sum(i['clock_anomaly'] for i in items),
        'missing_history_job_count': missing,
        'recorded_job_count': len({i['job_id'] for i in items}),
        'completed_job_count': states.count('completed'), 'partial_job_count': states.count('partial'),
        'failed_job_count': states.count('failed'), 'cancelled_job_count': states.count('cancelled'),
        'active_job_count': sum(s in {'queued', 'processing', 'validating'} for s in states),
        'held_job_count': sum(job['held'] for job in jobs),
        'never_dispatched_job_count': sum(job['attempts'] == 0 and job['recorded_claims'] == 0 for job in jobs),
        'allocation_seconds': 0, 'estimated_usd': None, 'estimated_usd_per_completed_job': None,
        'estimate_status': 'not_applicable', 'native_kernel_seconds': None, 'actual_fiat_usd': None, 'devices': []}
    total = Decimal(0)
    for device in (0, 4):
        rows = [i for i in items if i['placement_status'] == 'known' and i['physical_device'] == device]
        if not rows:
            continue
        valid = [i for i in rows if not i['clock_anomaly']]
        seconds = _union([(instant(i['interval_start']), instant(i['interval_end'])) for i in valid])
        status = 'configured'
        if len(valid) != len(rows):
            status = 'anomalous'
        elif any(i['rate_status'] != 'configured' for i in rows):
            status = 'unrated'
        elif len({(i['rate_profile_sha256'], i['hourly_usd'], i['rate_currency']) for i in rows}) != 1:
            status = 'mixed'
        estimate = _decimal(rows[0]['hourly_usd']) * seconds / 3600 if status == 'configured' else None
        summary['devices'].append({'physical_device': device, 'allocation_seconds': float(seconds),
                                   'estimated_usd': _money(estimate) if estimate is not None else None, 'rate_status': status})
        summary['allocation_seconds'] += float(seconds)
        if estimate is not None:
            total += estimate
    incomplete = missing or summary['unknown_placement_lease_count'] or summary['anomalous_lease_count']
    if incomplete or any(i['rate_status'] != 'configured' for i in summary['devices']):
        summary['estimate_status'] = 'unavailable'
    elif summary['devices']:
        summary['estimate_status'] = 'available'
        summary['estimated_usd'] = _money(total)
        if summary['completed_job_count']:
            summary['estimated_usd_per_completed_job'] = _money(total / summary['completed_job_count'])
    return summary


def capture(value):
    """Fresh bounded RR/RO snapshot. No job locks, GPU calls or mutable cache."""
    p = parameters(value)
    try:
        with transaction() as conn:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            conn.execute(f"SET LOCAL statement_timeout = '{QUERY_TIMEOUT_MS}ms'")
            conn.execute("SET LOCAL lock_timeout = '1000ms'")
            as_of = conn.execute('SELECT clock_timestamp() AS as_of').fetchone()['as_of']
            start = as_of - timedelta(hours=p['lookback_hours'])
            where = ['e.claimed_at<=%s', '(e.claimed_at>=%s OR COALESCE(e.effective_end_at,e.last_expires_at)>=%s)']
            args = [as_of, start, start]
            for key in ('workspace_id', 'pool_id'):
                if key in p:
                    where.append('e.' + key + '=%s'); args.append(p[key])
            columns = ','.join('e.' + name for name in FIELDS)
            # A corrupt/oversized producer field must not be transferred or truncated.
            rows = conn.execute(f"""WITH selected AS (
                SELECT {columns},j.state AS job_state FROM execution_leases e JOIN jobs j ON j.id=e.job_id
                WHERE {' AND '.join(where)} ORDER BY e.claimed_at DESC,e.id ASC LIMIT %s)
                SELECT CASE WHEN octet_length(row_to_json(selected)::text)<=%s
                THEN row_to_json(selected)::jsonb ELSE NULL END AS item FROM selected""",
                (*args, MAX_ROWS + 1, MAX_ROW_BYTES)).fetchall()
            if len(rows) > MAX_ROWS or any(row['item'] is None for row in rows):
                fail(422, 'report_overflow', 'The requested report exceeds its row or byte limit. Choose a narrower scope.')
            items = [_item(row['item'], start, as_of) for row in rows]
            # Broader job denominator includes unclaimed jobs and known missing history.
            # The bounded cohort and lease rows share exactly the same MVCC snapshot.
            conditions = ['j.created_at<=%s', '''(j.created_at>=%s OR j.updated_at>=%s OR o.lease_until>=%s OR EXISTS
                (SELECT 1 FROM execution_leases x WHERE x.job_id=j.id AND x.claimed_at<=%s
                 AND (x.claimed_at>=%s OR COALESCE(x.effective_end_at,x.last_expires_at)>=%s)))''']
            job_args = [as_of, start, start, start, as_of, start, start]
            if 'workspace_id' in p:
                conditions.append('j.workspace_id=%s'); job_args.append(p['workspace_id'])
            if 'pool_id' in p:
                conditions.append('(c.pool_id=%s OR EXISTS(SELECT 1 FROM execution_leases x WHERE x.job_id=j.id AND x.pool_id=%s))')
                job_args.extend([p['pool_id'], p['pool_id']])
            jobs = conn.execute(f"""SELECT j.id,j.state,COALESCE(o.attempts,-1) AS attempts,
                (SELECT count(*) FROM execution_leases x WHERE x.job_id=j.id AND x.claimed_at<=%s) AS recorded_claims,
                EXISTS(SELECT 1 FROM quarantined_results q WHERE q.job_id=j.id) AS held
                FROM jobs j LEFT JOIN outbox o ON o.job_id=j.id LEFT JOIN job_capacity c ON c.job_id=j.id
                WHERE {' AND '.join(conditions)} ORDER BY j.id LIMIT %s""", (as_of, *job_args, MAX_ROWS + 1)).fetchall()
            if len(jobs) > MAX_ROWS:
                fail(422, 'report_overflow', 'The requested job cohort exceeds its limit. Choose a narrower scope.')
        result = {'report_version': 1, 'as_of': timestamp(as_of), 'window_start': timestamp(start),
                  'expires_at': timestamp(as_of + timedelta(seconds=TTL_SECONDS)),
                  'scope': {'lookback_hours': p['lookback_hours'], 'workspace_id': p.get('workspace_id'), 'pool_id': p.get('pool_id')},
                  'row_count': len(items), 'summary': summarize(items, jobs), 'expired': False, 'items': items}
        result['snapshot_id'] = digest(result)
        if len(encoded(result)) > MAX_BYTES:
            fail(422, 'report_overflow', 'The requested report exceeds its byte limit. Choose a narrower scope.')
        return result
    except Exception as exc:
        if getattr(exc, 'sqlstate', None) in {'57014', '55P03'}:
            fail(422, 'report_query_timeout', 'The report exceeded its bounded query time. Choose a narrower scope.')
        raise


COUNT_FIELDS = ('lease_count', 'open_lease_count', 'closed_lease_count', 'failed_lease_count',
                'cancelled_lease_count', 'expired_lease_count', 'cpu_lease_count',
                'unknown_placement_lease_count', 'anomalous_lease_count', 'missing_history_job_count',
                'recorded_job_count', 'completed_job_count', 'partial_job_count', 'failed_job_count',
                'cancelled_job_count', 'active_job_count', 'held_job_count', 'never_dispatched_job_count')
SUMMARY_FIELDS = {*COUNT_FIELDS, 'coverage', 'allocation_seconds', 'estimated_usd',
                  'estimated_usd_per_completed_job', 'estimate_status', 'native_kernel_seconds',
                  'actual_fiat_usd', 'devices'}


def _valid_amount(value):
    return value is None or isinstance(value, str) and re.fullmatch(r'(?:0|[1-9][0-9]{0,19})\.[0-9]{8}', value)


def _valid_seconds(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 2 * 168 * 3600


def _validate_descriptor(value):
    if set(value) != set(DESCRIPTOR_FIELDS):
        raise ValueError('Unexpected descriptor fields')
    scope = value['scope']
    if (not isinstance(scope, dict) or set(scope) != {'lookback_hours', 'workspace_id', 'pool_id'}
            or type(scope['lookback_hours']) is not int or not 1 <= scope['lookback_hours'] <= 168
            or any(scope[key] is not None and (not isinstance(scope[key], str) or not re.fullmatch(ID_PATTERN, scope[key])) for key in ('workspace_id', 'pool_id'))):
        raise ValueError('Invalid scope')
    as_of = instant(value['as_of'])
    if (as_of - instant(value['window_start']) != timedelta(hours=scope['lookback_hours'])
            or not 0 < (instant(value['expires_at']) - as_of).total_seconds() <= 86400):
        raise ValueError('Invalid snapshot window')
    summary = value['summary']
    if (not isinstance(summary, dict) or set(summary) != SUMMARY_FIELDS
            or any(type(summary[key]) is not int or not 0 <= summary[key] <= MAX_ROWS for key in COUNT_FIELDS)
            or summary['lease_count'] != value['row_count']
            or summary['open_lease_count'] + summary['closed_lease_count'] != value['row_count']
            or summary['coverage'] != 'recorded_leases_only' or summary['native_kernel_seconds'] is not None
            or summary['actual_fiat_usd'] is not None or not _valid_seconds(summary['allocation_seconds'])
            or not _valid_amount(summary['estimated_usd']) or not _valid_amount(summary['estimated_usd_per_completed_job'])
            or summary['estimate_status'] not in {'available', 'unavailable', 'not_applicable'}
            or not isinstance(summary['devices'], list) or len(summary['devices']) > 2):
        raise ValueError('Invalid report summary')
    seen = set()
    for device in summary['devices']:
        if (not isinstance(device, dict) or set(device) != {'physical_device', 'allocation_seconds', 'estimated_usd', 'rate_status'}
                or type(device['physical_device']) is not int or device['physical_device'] not in (0, 4)
                or device['physical_device'] in seen or not _valid_seconds(device['allocation_seconds'])
                or not _valid_amount(device['estimated_usd']) or device['rate_status'] not in {'configured', 'unrated', 'mixed', 'anomalous'}):
            raise ValueError('Invalid device summary')
        seen.add(device['physical_device'])
    if summary['estimate_status'] != 'available' and (summary['estimated_usd'] is not None or summary['estimated_usd_per_completed_job'] is not None):
        raise ValueError('Unqualified estimate')


def _descriptor(result, *, expired=None):
    value = {key: result[key] for key in DESCRIPTOR_FIELDS}
    if expired is not None:
        value['expired'] = expired
    return value


def description(row):
    """Small safe public action result; never return copied lease rows here."""
    result = row.get('result')
    if result is None:
        return None
    try:
        if set(result) == {'descriptor'}:
            result = result['descriptor']
        value = _descriptor(result)
        _validate_descriptor(value)
        if (value['report_version'] != 1 or type(value['report_version']) is not int
                or not re.fullmatch('[a-f0-9]{64}', value['snapshot_id'])
                or type(value['row_count']) is not int or not 0 <= value['row_count'] <= MAX_ROWS
                or type(value['expired']) is not bool or len(encoded(value)) > 8192):
            raise ValueError
        value['expired'] = value['expired'] or instant(value['expires_at']) <= now()
        return value
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def validate_snapshot(result):
    if (not isinstance(result, dict) or set(result) != {*DESCRIPTOR_FIELDS, 'items'}
            or result['expired'] is not False or not isinstance(result['items'], list)
            or len(result['items']) != result['row_count'] or not description({'result': result})
            or len(encoded(result)) > MAX_BYTES):
        raise ValueError('Invalid execution report')
    start, as_of = instant(result['window_start']), instant(result['as_of'])
    previous = None
    for item in result['items']:
        if not isinstance(item, dict) or set(item) != {*FIELDS, 'job_state', 'interval_start', 'interval_end', 'allocation_seconds'}:
            raise ValueError('Unexpected report row fields')
        raw = {key: item[key] for key in (*FIELDS, 'job_state')}
        if _item(raw, start, as_of) != item:
            raise ValueError('Invalid report row')
        key = (-instant(item['claimed_at']).timestamp(), item['id'])
        if previous is not None and key <= previous:
            raise ValueError('Invalid report ordering')
        previous = key
    content = dict(result); accepted = content.pop('snapshot_id')
    if digest(content) != accepted:
        raise ValueError('Changed execution snapshot')
    return result


def _expire(conn, limit):
    rows = conn.execute("""SELECT id,result-'items' AS result FROM admin_actions WHERE kind=%s AND state='completed'
        AND result ? 'items' AND (result->>'expires_at')::timestamptz<=clock_timestamp()
        ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED""", (KIND, limit)).fetchall()
    for row in rows:
        descriptor = description(row)
        if descriptor is None:
            descriptor = {'expired': True}
        descriptor['expired'] = True
        conn.execute('UPDATE admin_actions SET result=%s WHERE id=%s', (jsonb({'descriptor': descriptor}), row['id']))
    return len(rows)


def _check_budget(conn, *, result=None, exclude_id=None):
    if not conn.execute('SELECT pg_try_advisory_xact_lock(%s) AS acquired', (REPORT_LOCK,)).fetchone()['acquired']:
        fail(429, 'report_budget_exceeded', 'The bounded report budget is being updated. Retry with the same action key.')
    _expire(conn, limit=MAX_RETAINED + 4)
    rows = conn.execute("""SELECT id,state,CASE WHEN result ? 'items' THEN octet_length(result::text) ELSE 0 END AS bytes
        FROM admin_actions WHERE kind=%s AND id<>%s
        AND (state IN ('queued','running') OR (state='completed' AND result ? 'items')) LIMIT %s""",
        (KIND, exclude_id or '', MAX_RETAINED + 1)).fetchall()
    added = conn.execute('SELECT octet_length(%s::jsonb::text) AS bytes', (jsonb(result),)).fetchone()['bytes'] if result is not None else MAX_BYTES
    if added > MAX_BYTES:
        fail(422, 'report_overflow', 'The stored report exceeds its byte limit. Choose a narrower scope.')
    # Pending captures reserve their entire byte ceiling.
    used = sum(MAX_BYTES if row['state'] in {'queued', 'running'} else row['bytes'] for row in rows)
    if len(rows) >= MAX_RETAINED or used + added > MAX_RETAINED_BYTES:
        fail(429, 'report_budget_exceeded', 'Retained reports reached their bounded storage budget. Wait for expiry.')


def _bounded(conn, callback):
    # A timeout rolls back this savepoint, leaving final action failure writable.
    try:
        with conn.transaction():
            conn.execute(f"SET LOCAL statement_timeout = '{QUERY_TIMEOUT_MS}ms'")
            conn.execute("SET LOCAL lock_timeout = '1000ms'")
            return callback()
    except Exception as exc:
        if getattr(exc, 'sqlstate', None) in {'57014', '55P03'}:
            fail(422, 'report_query_timeout', 'The bounded report query timed out. Retry with the same action key.')
        raise


def expire(conn, limit=100):
    """Erase expired row bytes only; retain the original action/idempotency identity."""
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        raise ValueError('Invalid expiry batch size')
    return _bounded(conn, lambda: _expire(conn, limit))


def check_budget(conn, *, result=None, exclude_id=None):
    """No silent eviction of unexpired snapshots; serialize admission/publication."""
    return _bounded(conn, lambda: _check_budget(conn, result=result, exclude_id=exclude_id))


def _signature(raw):
    return hmac.new(config.SECRET.encode(), b'execution-report-v1\0' + raw, hashlib.sha256).hexdigest()


def _cursor(action, snapshot, reader, index):
    expiry = min(int(instant(snapshot['expires_at']).timestamp()), int(now().timestamp()) + CURSOR_SECONDS)
    value = {'v': 1, 'action': action, 'snapshot': snapshot['snapshot_id'], 'reader': reader,
             'scope': digest(snapshot['scope']), 'index': index,
             'key': [snapshot['items'][index - 1]['claimed_at'], snapshot['items'][index - 1]['id']], 'exp': expiry}
    raw = encoded(value)
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode() + '.' + _signature(raw)


def _position(token, action, snapshot, reader):
    try:
        if not isinstance(token, str) or len(token) > 2048:
            raise ValueError
        body, signature = token.split('.')
        if not re.fullmatch('[A-Za-z0-9_-]+', body) or not re.fullmatch('[a-f0-9]{64}', signature):
            raise ValueError
        raw = base64.b64decode(body + '=' * (-len(body) % 4), altchars=b'-_', validate=True)
        if not hmac.compare_digest(signature, _signature(raw)):
            raise ValueError
        value = json.loads(raw)
        if (not isinstance(value, dict) or set(value) != {'v', 'action', 'snapshot', 'reader', 'scope', 'index', 'key', 'exp'}
                or type(value['v']) is not int or value['v'] != 1 or value['action'] != action
                or value['snapshot'] != snapshot['snapshot_id'] or value['reader'] != reader
                or value['scope'] != digest(snapshot['scope']) or type(value['exp']) is not int
                or value['exp'] <= now().timestamp() or value['exp'] > instant(snapshot['expires_at']).timestamp()
                or type(value['index']) is not int or not 1 <= value['index'] < len(snapshot['items'])
                or value['key'] != [snapshot['items'][value['index'] - 1]['claimed_at'], snapshot['items'][value['index'] - 1]['id']]):
            raise ValueError
        return value['index']
    except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, RecursionError):
        fail(400, 'invalid_cursor', 'This report position is invalid or expired. Reload its first page.')


def _read(conn, ident):
    row = conn.execute('SELECT id,kind,state,result FROM admin_actions WHERE id=%s', (ident,)).fetchone()
    if not row or row['kind'] != KIND:
        fail(404, 'not_found', 'Execution report is unavailable.')
    if row['state'] != 'completed':
        fail(409, 'report_not_ready', 'The execution report has not completed.')
    descriptor = description(row)
    if descriptor and descriptor['expired']:
        fail(410, 'report_expired', 'This report expired. Create a new action with a new key.')
    try:
        return validate_snapshot(row['result'])
    except (TypeError, ValueError, KeyError):
        fail(409, 'invalid_execution_report', 'The stored execution report is unavailable.')


def _final_reader(conn, user, snapshot):
    # Read committed, wall-clock authority after any blocked/large report read.
    # The shared locks linearize successful delivery with staff/session withdrawal.
    current = conn.execute("""SELECT clock_timestamp() AS at FROM users u
        JOIN sessions s ON s.user_id=u.id JOIN session_stepups p ON p.token_hash=s.token_hash
        WHERE u.id=%s AND s.token_hash=%s AND u.is_staff=true AND u.deleted_at IS NULL
        AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp() AND p.expires_at>clock_timestamp()
        FOR SHARE OF u,s,p""", (user['user_id'], user['token_hash'])).fetchone()
    if not current:
        fail(403, 'authorization_changed', 'Staff access or fresh identity verification changed. Sign in again.')
    if instant(snapshot['expires_at']) <= current['at']:
        fail(410, 'report_expired', 'This report expired. Create a new action with a new key.')


def report_page(ident, request, cursor=None, limit=100):
    if type(limit) is not int or not 1 <= limit <= PAGE_MAX:
        fail(422, 'invalid_limit', 'Choose a page size between 1 and 200.')
    with transaction() as conn:
        user = operations.staff_operator(conn, request)
        snapshot = _read(conn, ident)
        position = _position(cursor, ident, snapshot, user['user_id']) if cursor is not None else 0
        items = snapshot['items'][position:position + limit]
        next_index = position + len(items)
        next_cursor = _cursor(ident, snapshot, user['user_id'], next_index) if next_index < len(snapshot['items']) else None
        audit(conn, None, user['user_id'], 'admin.execution_report_read', ident)
        _final_reader(conn, user, snapshot)
        return {'schema_version': '1.0.0', 'action_id': ident, **_descriptor(snapshot), 'items': items, 'next_cursor': next_cursor}


def report_export(ident, request):
    with transaction() as conn:
        user = operations.staff_operator(conn, request)
        snapshot = _read(conn, ident)
        audit(conn, None, user['user_id'], 'admin.execution_report_export', ident)
        _final_reader(conn, user, snapshot)
        return {'schema_version': '1.0.0', 'action_id': ident, **_descriptor(snapshot), 'items': snapshot['items']}
