"""Durable dispatcher lease allocation receipts; never a GPU or billing meter.

All changes share the caller's transaction. Missing legacy receipts stay missing;
optional rate configuration cannot affect customer execution or financial rules.
"""
from datetime import timedelta
from decimal import Decimal
import hashlib
import json
import os
import re
import stat

from services.workers.gpu_policy import physical_device, profile_name, GPUProfileError
from .db import uid

CLOSE_REASONS = frozenset({'completed','partial','failed','cancelled','safety_hold',
                           'provider_deferred','expired','superseded'})
_RATE_FIELDS = ('rate_profile_id','rate_profile_version','rate_profile_sha256','rate_currency','hourly_usd')
_PIN_FIELDS = ('model_id','release_id','checkpoint_digest','runtime_image_digest',
               'tokenizer_digest','template_digest','upstream_revision','cache_profile_digest',
               'deployment_cell_id','text_profile_sha256','output_profile')


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _digest(value):
    return _sha(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False))


def db_clock(conn):
    return conn.execute('SELECT clock_timestamp() AS instant').fetchone()['instant']


def _null_rate(status):
    return {'rate_status':status,**{field:None for field in _RATE_FIELDS}}


def _pairs(rows):
    value={}
    for key,item in rows:
        if key in value:raise ValueError('Duplicate rate key')
        value[key]=item
    return value


def allocation_rate(physical,placement_status):
    """Capture only an optional, server-owned declared allocation-rate snapshot."""
    if placement_status=='cpu':return _null_rate('not_applicable')
    if placement_status!='known':return _null_rate('unknown_placement')
    path=os.getenv('TULSHE_ALLOCATION_RATES_FILE')
    if not path:return _null_rate('missing')
    try:
        descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(descriptor,'rb') as stream:
            info=os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_mode&0o022
                    or info.st_uid not in {0,os.getuid()} or info.st_size>65536):raise ValueError('Invalid rate file')
            raw=stream.read(65537)
        if len(raw)>65536:raise ValueError('Rate file is too large')
        value=json.loads(raw,object_pairs_hook=_pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
        if (not isinstance(value,dict) or set(value)!={'version','profile_id','profile_version','currency','hourly_usd_by_device'}
                or type(value['version']) is not int or value['version']!=1 or value['currency']!='USD'
                or any(not isinstance(value[key],str) or not re.fullmatch('[A-Za-z0-9_.:-]{1,64}',value[key])
                       for key in ('profile_id','profile_version'))):raise ValueError('Invalid rate profile')
        rates=value['hourly_usd_by_device']
        if not isinstance(rates,dict) or not rates or set(rates)-{'0','4'}:raise ValueError('Invalid device rates')
        for rate in rates.values():
            if (not isinstance(rate,str) or not re.fullmatch(r'(0|[1-9][0-9]{0,5})(\.[0-9]{1,8})?',rate)
                    or not Decimal(0)<=Decimal(rate)<=Decimal(100000)):raise ValueError('Invalid decimal rate')
        if str(physical) not in rates:return _null_rate('missing')
        return {'rate_status':'configured','rate_profile_id':value['profile_id'],
                'rate_profile_version':value['profile_version'],'rate_profile_sha256':_digest(value),
                'rate_currency':'USD','hourly_usd':rates[str(physical)]}
    except FileNotFoundError:return _null_rate('missing')
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):return _null_rate('invalid')


def _locked_outbox(conn,job_id):
    scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(job_id,)).fetchone()
    if not scope:return None
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
    conn.execute('SELECT id FROM jobs WHERE id=%s FOR UPDATE',(job_id,))
    return conn.execute('SELECT * FROM outbox WHERE job_id=%s FOR UPDATE',(job_id,)).fetchone()


def _close_token(conn,job_id,token,reason,instant,expires_at=None):
    if not token:return False
    row=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s AND lease_token_sha256=%s FOR UPDATE',
                     (job_id,_sha(token))).fetchone()
    if not row or row['closed_at'] is not None:return False
    deadline=min(row['last_expires_at'],expires_at) if expires_at is not None else row['last_expires_at']
    anomaly=instant<row['last_confirmed_at'] or deadline<row['claimed_at']
    end=max(row['claimed_at'],min(instant,deadline))
    actual_reason='expired' if deadline<=instant and reason!='superseded' else reason
    conn.execute('UPDATE execution_leases SET closed_at=%s,effective_end_at=%s,close_reason=%s,clock_anomaly=clock_anomaly OR %s WHERE id=%s',
                 (instant,end,actual_reason,anomaly,row['id']))
    return True


def grant(conn,job,previous_outbox,*,start_before=None):
    """After capacity/job/outbox locks, atomically grant and record one lease."""
    from .capacity import requirements
    token=uid('lease')
    updated=conn.execute("""WITH instant AS MATERIALIZED (SELECT clock_timestamp() AS at)
        UPDATE outbox o SET lease_until=instant.at+interval '120 seconds',lease_token=%s,attempts=o.attempts+1
        FROM instant WHERE o.job_id=%s AND o.done=false
        AND o.lease_token IS NOT DISTINCT FROM %s AND o.attempts=%s
        AND (o.lease_until IS NULL OR o.lease_until<=instant.at)
        AND (%s::timestamptz IS NULL OR instant.at<%s::timestamptz)
        RETURNING o.*,instant.at AS claimed_at""",
        (token,job['id'],previous_outbox.get('lease_token'),previous_outbox['attempts'],start_before,start_before)).fetchone()
    if not updated:return None
    old_token=previous_outbox.get('lease_token')
    if old_token:
        reason='expired' if previous_outbox.get('lease_until') is not None and previous_outbox['lease_until']<=updated['claimed_at'] else 'superseded'
        _close_token(conn,job['id'],old_token,reason,updated['claimed_at'],previous_outbox.get('lease_until'))
    q=job['payload']
    stored=conn.execute('SELECT pool_id FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()
    pool=stored['pool_id'] if stored else requirements(q)['pool_id']
    policy=profile_name()
    placement='unknown';device=None
    try:
        selected=physical_device(q)
        if selected is None:placement='cpu'
        elif policy=='two-a100' and selected in (0,4):device=selected;placement='known'
    except GPUProfileError:pass
    rate=allocation_rate(device,placement)
    values={'id':uid('execution_lease'),'job_id':job['id'],'workspace_id':job['workspace_id'],
        'claim_ordinal':updated['attempts'],'lease_token_sha256':_sha(token),
        'route':q['route'],'capability_id':q.get('capability_id','unknown'),
        'model_id':q.get('model_id'),'release_id':q.get('release_id'),
        'pins_sha256':_digest({field:q[field] for field in _PIN_FIELDS if field in q}),
        'task_queue':updated['task_queue'],'pool_id':pool,
        'gpu_policy_profile':policy,'physical_device':device,'placement_status':placement,
        'claimed_at':updated['claimed_at'],'last_confirmed_at':updated['claimed_at'],
        'last_expires_at':updated['lease_until'],**rate}
    fields=list(values)
    conn.execute('INSERT INTO execution_leases('+','.join(fields)+') VALUES('+','.join(['%s']*len(fields))+')',
                 tuple(values[field] for field in fields))
    return dict(updated)


def renew(conn,job_id,token):
    """Renew only the current unexpired fenced grant; never invent old history."""
    if not isinstance(token,str) or not token:return False
    outbox=_locked_outbox(conn,job_id)
    if not outbox:return False
    instant=db_clock(conn)
    if (outbox['done'] or outbox['lease_token']!=token or outbox['lease_until'] is None
            or outbox['lease_until']<=instant):return False
    expiry=max(outbox['lease_until'],instant+timedelta(seconds=120))
    conn.execute('UPDATE outbox SET lease_until=%s WHERE job_id=%s AND lease_token=%s',(expiry,job_id,token))
    conn.execute('''UPDATE execution_leases SET last_confirmed_at=GREATEST(last_confirmed_at,%s),
        last_expires_at=GREATEST(last_expires_at,%s),clock_anomaly=clock_anomaly OR %s<last_confirmed_at
        WHERE job_id=%s AND lease_token_sha256=%s AND closed_at IS NULL''',
        (instant,expiry,instant,job_id,_sha(token)))
    return True


def close(conn,job_id,reason,*,expected_token=None):
    """Record an authoritative logical release before its outbox token clears."""
    if reason not in CLOSE_REASONS:raise ValueError('Unknown execution lease close reason')
    outbox=_locked_outbox(conn,job_id)
    if not outbox or not outbox['lease_token']:return False
    if expected_token is not None and outbox['lease_token']!=expected_token:return False
    return _close_token(conn,job_id,outbox['lease_token'],reason,db_clock(conn),outbox['lease_until'])
