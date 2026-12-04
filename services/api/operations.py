"""Private, audited operations controls and tenant-free health/metric snapshots."""
from datetime import timedelta
import copy,hmac,os,re
import subprocess
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel,ConfigDict,Field
from . import config,identity
from .db import transaction,now,audit
from .errors import fail
from observability.telemetry import telemetry

router=APIRouter()

def assert_writer(conn):
    if os.getenv('TULSHE_WRITER_FENCE_REQUIRED')!='1':return
    try:
        cell=os.environ['TULSHE_WRITER_CELL'];epoch=int(os.environ['TULSHE_WRITER_EPOCH'])
        check_writer(conn,cell,epoch)
    except Exception:fail(503,'financial_writer_fenced','Financial writes are paused while this deployment cell is reconciled.')

def check_writer(conn,cell,epoch):
    if not isinstance(cell,str) or not re.fullmatch('[a-zA-Z0-9_.-]{1,80}',cell) or isinstance(epoch,bool) or not isinstance(epoch,int) or epoch<1:fail(503,'financial_writer_fenced','The writer cell identity is invalid.')
    row=conn.execute('SELECT active_cell,epoch,lease_until>clock_timestamp() valid FROM operations_writer_fence WHERE id=1 FOR SHARE').fetchone()
    if not row or row['active_cell']!=cell or row['epoch']!=epoch or not row['valid']:fail(503,'financial_writer_fenced','This writer cell has expired or was superseded.')

def writer_snapshot(conn):
    row=conn.execute('SELECT active_cell,epoch,lease_until,lease_until>clock_timestamp() valid,updated_at FROM operations_writer_fence WHERE id=1').fetchone()
    return row or {'valid':False}

def promote_writer(conn,*,cell,expected_epoch,minutes,operator_id):
    current=conn.execute('SELECT * FROM operations_writer_fence WHERE id=1 FOR UPDATE').fetchone()
    if not current or current['epoch']!=expected_epoch:fail(409,'writer_epoch_conflict','Reload the current writer epoch before promotion.')
    row=conn.execute("UPDATE operations_writer_fence SET active_cell=%s,epoch=epoch+1,lease_until=clock_timestamp()+%s*interval '1 minute',updated_by=%s,updated_at=now() WHERE id=1 RETURNING active_cell,epoch,lease_until,updated_at",(cell,minutes,operator_id)).fetchone()
    audit(conn,None,operator_id,'operations.writer_promoted',cell,{'previous_cell':current['active_cell'],'previous_epoch':current['epoch'],'epoch':row['epoch']})
    return row

class WriterPromotion(BaseModel):
    model_config=ConfigDict(extra='forbid')
    active_cell:str=Field(min_length=1,max_length=80,pattern=r'^[a-zA-Z0-9_.-]+$')
    expected_epoch:int=Field(strict=True,ge=1)
    minutes:int=Field(default=5,strict=True,ge=1,le=60)

@router.get('/internal/operations/writer')
def writer_status(request:Request):
    require_service(request)
    with transaction() as conn:return writer_snapshot(conn)

@router.post('/internal/operations/writer/promote')
def writer_promote(body:WriterPromotion,request:Request):
    with transaction() as conn:
        user=operator(conn,request)
        return promote_writer(conn,cell=body.active_cell,expected_epoch=body.expected_epoch,minutes=body.minutes,operator_id=user['user_id'])

@router.post('/internal/operations/writer/renew')
def writer_renew(request:Request):
    require_service(request)
    try:cell=os.environ['TULSHE_WRITER_CELL'];epoch=int(os.environ['TULSHE_WRITER_EPOCH'])
    except (KeyError,ValueError):fail(503,'financial_writer_fenced','The writer cell and epoch are not configured.')
    with transaction() as conn:
        row=conn.execute("UPDATE operations_writer_fence SET lease_until=clock_timestamp()+interval '5 minutes',updated_at=now() WHERE id=1 AND active_cell=%s AND epoch=%s AND lease_until>clock_timestamp() RETURNING active_cell,epoch,lease_until,updated_at",(cell,epoch)).fetchone()
        if not row:fail(409,'writer_lease_lost','An expired or superseded writer cannot renew; operator promotion is required.')
        return row

def require_service(request):
    path=os.getenv('TULSHE_OPERATIONS_TOKEN_FILE','')
    try:secret=Path(path).read_text().strip() if path else ''
    except OSError:secret=''
    supplied=request.headers.get('x-operations-token','')
    if len(secret)<32 or not hmac.compare_digest(supplied,secret):fail(401,'operations_auth_required','Private operations authentication is required.')

def operator(conn,request):
    # Only the server-owned staff BFF dependency can establish this state.
    # Ordinary HTTP headers/JSON cannot opt out of private service auth.
    if not (request.url.path.startswith('/v1/admin/') and getattr(request.state,'staff_bff_authorized',False)):
        require_service(request)
    return staff_operator(conn,request)

def staff_operator(conn,request):
    user=identity.authenticate(conn,request)
    from .teams import require_stepup
    require_stepup(conn,user)
    if not conn.execute('SELECT 1 FROM users WHERE id=%s AND is_staff=true AND deleted_at IS NULL',(user['user_id'],)).fetchone():fail(403,'operator_required','A current operations role is required.')
    return user

def control(conn,cap,*,accepted=False):
    scopes=[('capability',cap.get('capability_id',cap.get('id'))),('model',cap.get('model_id')),('provider',cap.get('provider') or cap.get('provider_id') or (cap.get('consent') or {}).get('provider'))]
    for scope,ident in scopes:
        if not ident:continue
        row=conn.execute('SELECT * FROM operations_controls WHERE scope=%s AND resource_id=%s AND paused=true AND (expires_at IS NULL OR expires_at>now())',(scope,ident)).fetchone()
        if row and (not accepted or row['unsafe']):return row
    return None

def assert_route(conn,cap,*,accepted=False):
    from .rights import assert_allowed
    assert_allowed(conn,cap)
    if control(conn,cap,accepted=accepted):fail(503,'route_suspended','This model or provider is temporarily unavailable. No alternate route was submitted.')

def filter_capabilities(conn,payload):
    from .routing import preview
    from .capacity import device_unavailable
    from services.workers.gpu_policy import physical_device,GPUProfileError
    value=copy.deepcopy(payload)
    from .rights import withdrawn
    for cap in value['capabilities']:
        if cap.get('available') is not False:
            try:device=physical_device(cap)
            except GPUProfileError:
                cap.update(available=False,unavailable_code='route_unavailable',
                           unavailable_reason='This model is unavailable in the configured deployment profile.')
            else:
                if device is not None and device_unavailable(device):
                    cap.update(available=False,unavailable_code='route_unavailable',
                               unavailable_reason='Temporarily unavailable during model maintenance or recovery.')
        if config.PROFILE!='cpu-dev' and cap.get('environment_profile')=='cpu-dev' and cap.get('route')!='editor-export':
            cap.update(available=False,unavailable_code='fixture_profile_disabled',unavailable_reason='This development fixture is unavailable in this deployment.')
        if control(conn,cap):cap.update(available=False,unavailable_code='route_suspended',unavailable_reason='Temporarily unavailable while this route is reviewed.')
        if withdrawn(conn,cap):cap.update(available=False,unavailable_code='release_retired',unavailable_reason='A source or consent for this release was withdrawn.')
    value['routing']=preview(value['capabilities'])
    return value

class ControlUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    scope:Literal['capability','model','provider']
    resource_id:str=Field(min_length=1,max_length=200)
    paused:bool=Field(strict=True)
    unsafe:bool=Field(default=False,strict=True)
    reason_code:Literal['incident','safety','quality','cost','maintenance','recovered']
    expires_minutes:int|None=Field(default=60,strict=True,ge=1,le=1440)

@router.put('/internal/operations/controls')
def set_control(body:ControlUpdate,request:Request):
    if body.unsafe and (not body.paused or body.expires_minutes is not None):fail(422,'invalid_control','Unsafe quarantine must remain paused until an explicit operator resolution.')
    with transaction() as conn:
        user=operator(conn,request)
        expires=now()+timedelta(minutes=body.expires_minutes) if body.paused and body.expires_minutes else None
        row=conn.execute('INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(scope,resource_id) DO UPDATE SET paused=excluded.paused,unsafe=excluded.unsafe,reason_code=excluded.reason_code,operator_id=excluded.operator_id,expires_at=excluded.expires_at,updated_at=now() RETURNING scope,resource_id,paused,unsafe,reason_code,expires_at,updated_at',(body.scope,body.resource_id,body.paused,body.unsafe,body.reason_code,user['user_id'],expires)).fetchone()
        audit(conn,None,user['user_id'],'operations.route_control',body.resource_id,{'scope':body.scope,'paused':body.paused,'unsafe':body.unsafe,'reason_code':body.reason_code})
        return row

@router.get('/internal/operations/controls')
def controls(request:Request):
    with transaction() as conn:
        operator(conn,request)
        return {'items':conn.execute('SELECT scope,resource_id,paused,unsafe,reason_code,expires_at,updated_at FROM operations_controls ORDER BY scope,resource_id').fetchall()}

def database_metrics(conn):
    from .capacity import snapshot as capacity_snapshot
    rows=conn.execute("SELECT o.task_queue,count(*) pending,COALESCE(max(extract(epoch FROM now()-o.created_at)),0) oldest_seconds,count(*) FILTER(WHERE o.lease_until<now()) expired_leases FROM outbox o JOIN jobs j ON j.id=o.job_id WHERE NOT o.done AND j.state NOT IN ('completed','partial','failed','cancelled') GROUP BY o.task_queue").fetchall()
    allowed={'interactive','research','image','short-media','long-media','media','provider','encoding','training'}
    result={
      'resource_pools':capacity_snapshot(conn),
      'queues':[{'queue':row['task_queue'] if row['task_queue'] in allowed else 'unknown','pending':row['pending'],'oldest_seconds':float(row['oldest_seconds']),'expired_leases':row['expired_leases']} for row in rows],
      'unbalanced_journals':conn.execute('SELECT count(*) n FROM (SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING COALESCE(sum(p.credits),0)<>0 OR count(p.id)<2) x').fetchone()['n'],
      'wallet_projection_drift':conn.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n'],
      'terminal_unsettled':conn.execute("SELECT count(*) n FROM jobs WHERE state IN ('completed','partial','failed','cancelled') AND charge_state='reserved'").fetchone()['n'],
      'oldest_held_seconds':float(conn.execute("SELECT COALESCE(max(extract(epoch FROM now()-created_at)),0) n FROM jobs WHERE charge_state='reserved'").fetchone()['n']),
      'provider_unknown_seconds':float(conn.execute("SELECT COALESCE(max(extract(epoch FROM now()-updated_at)),0) n FROM jobs WHERE reconciling=true AND state NOT IN ('completed','partial','failed','cancelled')").fetchone()['n']),
      'deletion_backlog':conn.execute("SELECT count(*) n FROM assets WHERE (status IN ('deleted','expired') OR expires_at<=now()) AND COALESCE(metadata->>'cleaned','false')<>'true'").fetchone()['n'],
      'deletion_backlog_age_seconds':max(0,float(conn.execute("SELECT COALESCE(max(extract(epoch FROM now()-COALESCE((metadata->>'deleted_at')::timestamptz,expires_at))),0) n FROM assets WHERE (status IN ('deleted','expired') OR expires_at<=now()) AND COALESCE(metadata->>'cleaned','false')<>'true'").fetchone()['n'])),
      'safety_pending':conn.execute("SELECT count(*) n FROM safety_cases WHERE status IN ('review','appealed')").fetchone()['n'],
      'safety_pending_age_seconds':float(conn.execute("SELECT COALESCE(max(extract(epoch FROM now()-created_at)),0) n FROM safety_cases WHERE status IN ('review','appealed')").fetchone()['n']),
      'runtime_purge_pending':conn.execute("SELECT count(*) n FROM runtime_purges WHERE state='pending'").fetchone()['n'],
      'runtime_purge_age_seconds':float(conn.execute("SELECT COALESCE(max(extract(epoch FROM now()-j.updated_at)),0) n FROM runtime_purges r JOIN jobs j ON j.id=r.job_id WHERE r.state='pending'").fetchone()['n']),
    }
    return result

def prometheus_database(snapshot):
    lines=[]
    for name in ('unbalanced_journals','wallet_projection_drift','terminal_unsettled','oldest_held_seconds','provider_unknown_seconds','deletion_backlog','deletion_backlog_age_seconds','safety_pending','safety_pending_age_seconds','runtime_purge_pending','runtime_purge_age_seconds'):lines.append('tulshe_'+name+' '+str(snapshot[name]))
    for row in snapshot['queues']:
        for name in ('pending','oldest_seconds','expired_leases'):lines.append(f'tulshe_queue_{name}{{queue="{row["queue"]}"}} {row[name]}')
    for row in snapshot.get('resource_pools',[]):
        for name in ('admitted_jobs','admitted_tokens','admitted_estimated_gpu_millis','max_admitted_jobs','max_admitted_tokens','max_running_jobs','max_running_tokens','max_admitted_gpu_millis'):
            lines.append(f'tulshe_capacity_{name}{{pool="{row["id"]}"}} {row[name]}')
    return '\n'.join(lines)+'\n'

def gpu_metrics():
    if os.getenv('TULSHE_GPU_METRICS')!='1':return ''
    try:
        response=subprocess.run(['nvidia-smi','--query-gpu=index,name,utilization.gpu,memory.used,memory.total','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3,check=True)
        lines=[]
        for row in response.stdout.splitlines():
            index,name,utilization,used,total=[value.strip() for value in row.split(',')]
            if index not in {'0','1','2','4'} or 'A100' not in name:continue
            for metric,value in [('utilization_ratio',float(utilization)/100),('memory_used_bytes',float(used)*1048576),('memory_total_bytes',float(total)*1048576)]:lines.append(f'tulshe_gpu_{metric}{{device="{index}",family="A100"}} {value}')
        return '\n'.join(lines)+'\n'
    except Exception:return '' # Unavailable measurement is omitted, never synthesized aszero.

@router.get('/internal/operations/metrics')
def metrics(request:Request):
    require_service(request)
    with transaction() as conn:current=database_metrics(conn)
    return PlainTextResponse(telemetry().prometheus()+prometheus_database(current)+gpu_metrics(),media_type='text/plain; version=0.0.4')

def readiness():
    from . import crypto,database_security
    checks={'database_security':database_security.unavailable()};problems=[]
    try:
        with transaction() as conn:
            conn.execute('SELECT 1')
            checks['database']='ready';checks['ledger_drift']=database_metrics(conn)['wallet_projection_drift']
            checks['database_security']=database_security.observe(conn,config.DATABASE_URL)
            if os.getenv('TULSHE_WRITER_FENCE_REQUIRED')=='1':
                try:assert_writer(conn);checks['writer_fence']='active'
                except Exception:checks['writer_fence']='fenced';problems.append('financial_writer_fenced')
        if checks['ledger_drift']:problems.append('wallet_projection_drift')
    except Exception:checks['database']='unavailable';problems.append('database')
    checks['profile']=config.PROFILE
    if crypto.enabled():
        try:checks['object_encryption']=crypto.configured().status()
        except Exception:checks['object_encryption']='unavailable';problems.append('encryption_keyring')
    else:
        checks['object_encryption']='disabled'
        if config.PROFILE!='cpu-dev':problems.append('encryption_required')
    from . import safety
    checks['moderation']=safety.readiness()
    checks['moderation_mode']=checks['moderation']['mode']
    if not checks['moderation']['ready']:problems.append('moderation_unavailable')
    from services.asset_processing.client import readiness as media_readiness
    checks['media_processing']=media_readiness()
    if not checks['media_processing'].get('ready'):problems.append('media_processor_unavailable')
    if config.PROFILE!='cpu-dev':
        if checks['moderation_mode']!='required' or not os.getenv('TULSHE_SAFETY_URL'):problems.append('moderation_required')
        # A deployment flag is not storage proof. This remains closed until a
        # reviewed external platform-attestation verifier is implemented.
        if not checks['database_security']['storage_encryption_verified']:problems.append('database_storage_encryption_unverified')
        if not checks['database_security']['tls_verified']:problems.append('database_tls_required')
        encryption=checks['object_encryption']
        if not isinstance(encryption,dict) or encryption.get('backend')!='aws-kms':problems.append('managed_keyring_required')
    return {'ready':not problems,'checks':checks,'problems':problems,'production_qualified':False}

@router.get('/internal/operations/readiness')
def ready(request:Request):
    require_service(request)
    from fastapi.responses import JSONResponse
    value=readiness();return JSONResponse(value,status_code=200 if value['ready'] else 503)
