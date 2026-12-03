"""Staff browser BFF and durable bounded local training/release actions.

No service credential enters browser state. Every staff operation checks the
current session, fresh step-up and current staff role. This does not grant
production launch approval or vendor spending authority.
"""
import argparse,json,os,re,secrets,subprocess,threading,time
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,Depends,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from . import config,identity,operations
from .db import transaction,uid,digest,jsonb,audit,now
from .errors import fail

def authorize(request:Request):
    with transaction() as conn:operations.staff_operator(conn,request)
    request.state.staff_bff_authorized=True

router=APIRouter(prefix='/v1/admin',dependencies=[Depends(authorize)])

class ActionCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind:Literal['native_training.dataset_fixture','native_training.train','native_training.resume','native_training.evaluate','native_training.register','native_training.deploy','native_training.withdraw','native_training.pause','training.verify','training.music_verify','training.register','private.verify_fixture','registry.warm','registry.pause','registry.resume','registry.promote','registry.rollback','cache.invalidate','operations.backup_verify','operations.registry_backup_verify','operations.key_inventory','operations.gpu_snapshot','operations.execution_report']
    parameters:dict=Field(default_factory=dict)

def public_action(row):
    value={key:row[key] for key in ('id','kind','parameters','state','cancellable','cancel_requested','result','error_code','created_at','updated_at')}
    if value['kind']=='operations.gpu_snapshot':
        value['parameters']={}
        if value['error_code'] not in {None,'authorization_changed','gpu_snapshot_failed','invalid_gpu_snapshot','interrupted_unknown'}:
            value['error_code']='gpu_snapshot_failed'
        if value['result'] is not None:
            from services.workers.gpu_snapshot import sanitize_snapshot
            try:value['result']=sanitize_snapshot(value['result'])
            except (ValueError,TypeError,KeyError):
                value.update(result=None,error_code='invalid_gpu_snapshot')
    if value['kind']=='operations.execution_report':
        from .execution_reports import description,ERRORS
        value['result']=description(row)
        if value['error_code'] not in ERRORS|{None}:value['error_code']='execution_report_failed'
    return value

def action_columns():
    # List views/status/replay must not transfer copied report rows from PostgreSQL.
    return "id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state,cancellable,cancel_requested,lease_token,lease_until,created_at,updated_at,error_code,CASE WHEN kind='operations.execution_report' AND result ? 'items' THEN jsonb_build_object('descriptor',result-'items') ELSE result END AS result"

def gpu_deployment_overview(conn):
    """Only read durable sanitized observations; API processes never inspect GPUs."""
    latest=conn.execute("SELECT * FROM admin_actions WHERE kind='operations.gpu_snapshot' ORDER BY created_at DESC,id DESC LIMIT 1").fetchone()
    completed=conn.execute("SELECT * FROM admin_actions WHERE kind='operations.gpu_snapshot' AND state='completed' AND result IS NOT NULL ORDER BY updated_at DESC,id DESC LIMIT 1").fetchone()
    return {'latest_action':public_action(latest) if latest else None,
            'snapshot':public_action(completed)['result'] if completed else None}

def training_snapshot():
    from ml.pretrained_registry import configured
    from ml.pipeline import TrainingError
    registry=configured();state=registry.state();releases=[]
    for path in sorted((registry.root/'releases').glob('pretrained-release-*'))[:100]:
        try:
            m=registry.read(path.name,allow_retired=True)
            releases.append({key:m.get(key) for key in ['release_id','model_id','checkpoint_digest','adapter_sha256','dataset_id','dataset_digest','evaluation','quality_qualified','production_eligible']})
        except (TrainingError,OSError,ValueError):continue
    profiles=json.loads((config.ROOT/'ml/modality-profiles.json').read_text())['profiles']
    from ml.private_registry import configured as private_registry,enabled as private_enabled
    private=private_registry().snapshot()
    return {'available':config.PROFILE=='cpu-dev','local_only':True,'production_eligible':False,'profiles':profiles,'routing':{**state,'warm':list(state['warm'])},'warm_cells':[{'release_id':ident,'port':port} for ident,port in state['warm'].items()],'releases':releases,'private_registry':{**private,'enabled':private_enabled()}}

def cache_snapshot():
    try:
        from services.workers.text_cache import configured
        store=configured()
        return {'configured':True,'profiles':store.status()}
    except (ImportError,AttributeError,OSError,ValueError):
        return {'configured':False,'profiles':[],'reason':'No dedicated cache controller is configured.'}

@router.get('/overview')
def overview(request:Request):
    with transaction() as conn:
        user=operations.staff_operator(conn,request)
        cases=conn.execute("SELECT id,workspace_id,job_id,asset_id,phase,status,created_at,updated_at,expires_at FROM safety_cases ORDER BY created_at DESC LIMIT100".replace('LIMIT100','LIMIT 100')).fetchall()
        controls=conn.execute('SELECT scope,resource_id,paused,unsafe,reason_code,expires_at,updated_at FROM operations_controls ORDER BY scope,resource_id').fetchall()
        workspaces=conn.execute('SELECT id,name,plan FROM workspaces ORDER BY id LIMIT 200').fetchall()
        actions=conn.execute('SELECT '+action_columns()+" FROM admin_actions WHERE kind NOT LIKE 'native_training.%%' OR id IN (SELECT n.action_id FROM native_training_actions n JOIN memberships m ON m.workspace_id=n.workspace_id WHERE n.workspace_id=%s AND m.user_id=%s AND m.role IN ('owner','admin','editor')) ORDER BY created_at DESC LIMIT 100",(request.headers.get('x-workspace-id'),user['user_id'])).fetchall()
        metrics=operations.database_metrics(conn)
        gpu=gpu_deployment_overview(conn)
        audit(conn,None,user['user_id'],'admin.overview_read')
    return {'schema_version':'1.0.0','readiness':operations.readiness(),'metrics':metrics,'controls':controls,'safety_cases':cases,'workspaces':workspaces,'actions':[public_action(row) for row in actions],'training':training_snapshot(),'cache':cache_snapshot(),'gpu_deployment':gpu,'provider_reconciliation_configured':bool(os.getenv('TULSHE_PROVIDER_EVIDENCE_DB'))}

@router.put('/controls')
def controls(body:operations.ControlUpdate,request:Request):
    return operations.set_control(body,request)

@router.post('/safety/{ident}/resolve')
def resolve(ident:str,body:dict,request:Request):
    from .safety import Resolution,resolve as handler
    try:value=Resolution.model_validate(body)
    except ValueError:fail(422,'invalid_resolution','Provide a decision, reason and evidence ID.')
    return handler(ident,value,request)

@router.get('/provider-reconciliation')
def reconciliation(request:Request,cursor:str|None=None,limit:int=100):
    from .provider_reconciliation import reconcile
    if not 1<=limit<=1000:fail(422,'invalid_limit','Choose a limit between1and1000.')
    return reconcile(request,cursor,limit)

@router.get('/support/{workspace_id}/diagnostics')
def support_diagnostics(workspace_id:str,request:Request):
    from .teams import support_diagnostics as handler
    return handler(workspace_id,request)

class SandboxBillingEvent(BaseModel):
    model_config=ConfigDict(extra='forbid')
    event_id:str=Field(min_length=1,max_length=128,pattern=r'^[A-Za-z0-9_-]+$')
    transaction_id:str=Field(min_length=1,max_length=160)
    version:int=Field(strict=True,ge=1,le=2147483647)
    state:Literal['pending','verified','grace','expired','refunded','revoked','failed']

@router.get('/billing/purchases')
def billing_purchases(workspace_id:str,request:Request):
    if config.PROFILE!='cpu-dev':fail(404,'not_found','Local billing simulation is disabled.')
    from .purchases import public_purchase
    with transaction() as conn:
        user=operations.staff_operator(conn,request)
        rows=conn.execute("SELECT * FROM purchases WHERE workspace_id=%s AND channel='fixture' ORDER BY created_at DESC LIMIT 100",(workspace_id,)).fetchall()
        audit(conn,workspace_id,user['user_id'],'admin.billing_sandbox_read')
        return {'items':[{**public_purchase(row),'version':row['version']} for row in rows],'next_cursor':None,'local_only':True}

@router.post('/billing/events')
def billing_event(body:SandboxBillingEvent,request:Request):
    if config.PROFILE!='cpu-dev':fail(404,'not_found','Local billing simulation is disabled.')
    from .purchases import reduce_event
    with transaction() as conn:
        user=operations.staff_operator(conn,request)
        row=conn.execute("SELECT workspace_id,channel FROM purchases WHERE transaction_id=%s",(body.transaction_id,)).fetchone()
        if not row or row['channel']!='fixture':fail(404,'not_found','Choose an existing local fixture purchase.')
        result=reduce_event(conn,body.model_dump())
        audit(conn,row['workspace_id'],user['user_id'],'admin.billing_sandbox_event',body.transaction_id,{'event_id':body.event_id,'state':body.state,'version':body.version})
        return {**result,'local_only':True,'vendor_verified':False}

@router.get('/writer')
def writer(request:Request):
    with transaction() as conn:
        operations.staff_operator(conn,request)
        return operations.writer_snapshot(conn)

@router.post('/writer/promote')
def writer_promote(body:operations.WriterPromotion,request:Request):
    return operations.writer_promote(body,request)

def validate_action(body):
    p=body.parameters;kind=body.kind
    if kind=='training.music_verify':fail(503,'legacy_training_retired','Use the native ACE training controls, which share canonical A100 custody and support full-state resume.')
    if kind.startswith('native_training.'):
        from .native_training_contract import validate
        return validate(kind,p)
    allowed={'training.verify':set(),'training.music_verify':set(),'training.register':{'source_action_id'},'private.verify_fixture':{'workspace_id','source_release_id'},'registry.warm':{'release_id','port'},'registry.pause':set(),'registry.resume':set(),'registry.promote':{'release_id','percentage'},'registry.rollback':set(),'cache.invalidate':{'workspace_id','release_id','reason'},'operations.backup_verify':set(),'operations.registry_backup_verify':set(),'operations.key_inventory':set(),'operations.gpu_snapshot':set(),'operations.execution_report':{'lookback_hours','workspace_id','pool_id'}}
    if set(p)-allowed[kind]:fail(422,'invalid_action','This action contains unsupported parameters.')
    if kind=='training.register' and (not isinstance(p.get('source_action_id'),str) or not re.fullmatch(r'admin_[a-f0-9]{32}',p['source_action_id'])):fail(422,'invalid_action','Choose a completed training action.')
    if kind=='private.verify_fixture':
        from ml.private_registry import enabled
        if not enabled():fail(503,'private_fixture_disabled','The local private adapter deployment fixture is disabled.')
        if not isinstance(p.get('workspace_id'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',p['workspace_id']):fail(422,'invalid_workspace','Choose an existing eligible workspace.')
        if not isinstance(p.get('source_release_id'),str) or not re.fullmatch(r'pretrained-release-[a-f0-9]{16}',p['source_release_id']):fail(422,'invalid_release','Choose a registered original CC0 fixture release.')
    if kind in {'registry.warm','registry.promote'} and (not isinstance(p.get('release_id'),str) or not re.fullmatch(r'pretrained-release-[a-f0-9]{16}',p['release_id'])):fail(422,'invalid_release','Choose a registered release.')
    if kind=='registry.warm':
        if type(p.get('port')) is not int or not 18200<=p['port']<=18209:fail(422,'invalid_port','Choose a reserved local CPU cell port.')
        from ml.pretrained_registry import configured
        warm=configured().state()['warm']
        if p['release_id'] in warm and warm[p['release_id']]!=p['port']:fail(409,'cell_port_pinned','This existing cell is bound to its recorded port.')
        if p['port']<18204 and warm.get(p['release_id'])!=p['port']:fail(422,'invalid_port','Ports18200through18203 are reserved for their existing releases.')
        if any(ident!=p['release_id'] and port==p['port'] for ident,port in warm.items()):fail(409,'port_in_use','This CPU cell port belongs to a different release.')
    if kind=='registry.promote' and (type(p.get('percentage',100)) is not int or p.get('percentage',100) not in {1,5,25,50,100}):fail(422,'invalid_percentage','Choose an approved local canary percentage.')
    if kind=='cache.invalidate':
        if not p.get('workspace_id') and not p.get('release_id'):fail(422,'invalid_scope','Choose a workspace or release.')
        if any(not isinstance(p[k],str) or not 1<=len(p[k])<=160 for k in p):fail(422,'invalid_scope','Invalid cache scope or reason.')
        if len(p.get('reason',''))>64:fail(422,'invalid_scope','Cache reasons are limited to64characters.')
    if kind=='operations.execution_report':
        from .execution_reports import parameters
        return parameters(p)
    return p

def private_workspace_owner(conn,workspace_id):
    """A server-derived grant principal, never an arbitrary caller account ID."""
    workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(workspace_id,)).fetchone()
    if not workspace or workspace['plan'] not in config.PLANS or (workspace.get('retention_days') is not None and workspace['retention_days']<1):fail(422,'private_workspace_ineligible','Choose an existing workspace with valid local retention.')
    owners=conn.execute("SELECT u.id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.role='owner' AND u.deleted_at IS NULL ORDER BY u.id FOR SHARE OF u",(workspace_id,)).fetchall()
    if len(owners)!=1:fail(409,'private_workspace_owner_ambiguous','The local fixture requires exactly one active workspace owner.')
    owner=owners[0]['id']
    if conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account' AND subject_id=%s LIMIT 1",(owner,)).fetchone():fail(409,'private_owner_withdrawn','The selected workspace owner has withdrawn deployment rights.')
    return owner

def private_action_authority(conn,row,lost,*,hold=False):
    if lost.is_set():fail(409,'private_action_authorization_changed','The recorded staff action lost its execution authority.')
    query="""SELECT 1 FROM admin_actions a JOIN users u ON u.id=a.operator_id
      JOIN sessions s ON s.token_hash=a.session_hash AND s.user_id=u.id
      JOIN session_stepups p ON p.token_hash=s.token_hash
      WHERE a.id=%s AND a.state='running' AND a.lease_token=%s AND a.lease_until>clock_timestamp()
      AND a.cancel_requested=false AND u.is_staff=true AND u.deleted_at IS NULL
      AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp() AND p.expires_at>clock_timestamp()"""
    if hold:query+=' FOR SHARE OF u,s,p'
    if not conn.execute(query,(row['id'],row['lease_token'])).fetchone():fail(409,'private_action_authorization_changed','The recorded staff action lost its execution authority.')

def retire_private_fixture(registry,manifest,event_id):
    # Retire only this deployment grant. Never withdraw the staff account,
    # original public source, or another workspace's grants.
    dependencies=registry.lineage.dependencies(manifest['release_id'])
    if dependencies.get('workspace_namespace')!=manifest['workspace_namespace']:raise ValueError('Private deployment dependency namespace changed')
    for source in dependencies['source_ids']:
        registry.lineage.withdraw_source(source_id=source,event_id='failed-staff-fixture:'+event_id+':'+source)
    registry.reconcile()

def verify_private_fixture(row,lost):
    from ml.private_registry import configured
    registry=configured();manifest=None
    try:
        with transaction() as conn:
            private_action_authority(conn,row,lost)
            owner=private_workspace_owner(conn,row['parameters']['workspace_id'])
            manifest=registry.create_fixture(row['parameters']['workspace_id'],row['parameters']['source_release_id'],actor_id=row['operator_id'],account_id=owner,event_id=row['id'])
            receipt=registry.qualify_fixture(manifest['release_id'],row['parameters']['workspace_id'],event_id=row['id'])
            private_action_authority(conn,row,lost)
        return {**receipt,'checkpoint_digest':manifest['checkpoint_digest']}
    except BaseException:
        if manifest:retire_private_fixture(registry,manifest,row['id'])
        raise

def gpu_snapshot_authority(conn,row,lost,*,hold=False):
    try:private_action_authority(conn,row,lost,hold=hold)
    except HTTPException:fail(409,'authorization_changed','The GPU observation action lost its execution authority.')

@router.post('/actions',status_code=202)
def action_create(body:ActionCreate,request:Request):
    if config.PROFILE!='cpu-dev':fail(503,'local_actions_disabled','Local training and release actions are disabled in this deployment.')
    p=validate_action(body);key=request.headers.get('idempotency-key','')
    if not 1<=len(key)<=128:fail(422,'idempotency_key_required','Keep one action key until its result is confirmed.')
    fingerprint=digest({**body.model_dump(),**({'workspace_id':request.headers.get('x-workspace-id')} if body.kind.startswith('native_training.') else {})})
    with transaction() as conn:
        user=operations.staff_operator(conn,request)
        conn.execute('SELECT id FROM users WHERE id=%s FOR UPDATE',(user['user_id'],))
        user=operations.staff_operator(conn,request)
        native_scope=None
        if body.kind.startswith('native_training.'):
            from .native_training import scope
            native_scope=scope(conn,request)
        old=conn.execute('SELECT '+action_columns()+' FROM admin_actions WHERE operator_id=%s AND idempotency_key=%s',(user['user_id'],key)).fetchone()
        if old:
            if old['request_hash']!=fingerprint:fail(409,'idempotency_conflict','This action key belongs to different inputs.')
            return public_action(old)
        if body.kind=='private.verify_fixture':private_workspace_owner(conn,p['workspace_id'])
        conn.execute('SELECT pg_advisory_xact_lock(7092124)')
        if conn.execute("SELECT count(*) n FROM admin_actions WHERE state IN ('queued','running')").fetchone()['n']>=4:fail(429,'admin_overloaded','The local staff action queue is full.')
        if body.kind=='operations.execution_report':
            from .execution_reports import check_budget
            check_budget(conn)
        ident=uid('admin')
        row=conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state) VALUES(%s,%s,%s,%s,%s,%s,%s,'queued') RETURNING *",(ident,user['user_id'],user['token_hash'],key,fingerprint,body.kind,jsonb(p))).fetchone()
        if native_scope:conn.execute('INSERT INTO native_training_actions(action_id,workspace_id,owner_id) VALUES(%s,%s,%s)',(ident,*native_scope))
        audit(conn,None,user['user_id'],'admin.action_queued',ident,{'kind':body.kind})
        return public_action(row)

@router.get('/actions/{ident}')
def action_status(ident:str,request:Request):
    with transaction() as conn:
        operations.staff_operator(conn,request)
        row=conn.execute('SELECT '+action_columns()+' FROM admin_actions WHERE id=%s',(ident,)).fetchone()
        if not row:fail(404,'not_found','Action is unavailable.')
        if row['kind'].startswith('native_training.'):
            from .native_training import scope,context
            workspace,_=scope(conn,request)
            if context(conn,row)['workspace_id']!=workspace:fail(404,'not_found','Action is unavailable in this workspace.')
        return public_action(row)

@router.get('/actions/{ident}/execution-report')
def execution_report_page(ident:str,request:Request,cursor:str|None=None,limit:int=100):
    from .execution_reports import report_page
    return report_page(ident,request,cursor,limit)

@router.get('/actions/{ident}/execution-report/export')
def execution_report_export(ident:str,request:Request):
    from .execution_reports import report_export
    return report_export(ident,request)

@router.post('/actions/{ident}/cancel')
def cancel(ident:str,request:Request):
    with transaction() as conn:
        user=operations.staff_operator(conn,request)
        row=conn.execute('SELECT '+action_columns()+' FROM admin_actions WHERE id=%s FOR UPDATE',(ident,)).fetchone()
        if not row:fail(404,'not_found','Action is unavailable.')
        if row['kind'].startswith('native_training.'):
            from .native_training import scope,context
            workspace,_=scope(conn,request)
            if context(conn,row)['workspace_id']!=workspace:fail(404,'not_found','Action is unavailable in this workspace.')
        if row['state'] not in {'queued','running'}:return public_action(row)
        if not row['cancellable']:fail(409,'action_committing','This action has reached its commit point.')
        state='cancelled' if row['state']=='queued' else row['state']
        row=conn.execute('UPDATE admin_actions SET state=%s,cancel_requested=true,updated_at=now() WHERE id=%s RETURNING *',(state,ident)).fetchone()
        audit(conn,None,user['user_id'],'admin.action_cancelled',ident)
        return public_action(row)

def claim():
    if config.PROFILE!='cpu-dev':return None
    with transaction() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(7092124)')
        # A process crash cannot dispatch another optimizer/inference attempt.
        conn.execute("UPDATE admin_actions SET state='failed',error_code='interrupted_unknown',lease_until=NULL,updated_at=now() WHERE state='running' AND lease_until<=now()")
        if conn.execute("SELECT 1 FROM admin_actions WHERE state='running'").fetchone():return None
        row=conn.execute("SELECT * FROM admin_actions WHERE state='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
        if not row:return None
        authorized=conn.execute("SELECT 1 FROM users u JOIN sessions s ON s.user_id=u.id JOIN session_stepups p ON p.token_hash=s.token_hash WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now() AND p.expires_at>now()",(row['operator_id'],row['session_hash'])).fetchone()
        if not authorized:
            conn.execute("UPDATE admin_actions SET state='cancelled',error_code='authorization_changed',updated_at=now() WHERE id=%s",(row['id'],));return None
        token=secrets.token_hex(20)
        conn.execute("UPDATE admin_actions SET state='running',cancellable=%s,lease_token=%s,lease_until=now()+interval '120 seconds',updated_at=now() WHERE id=%s",(row['kind'].startswith('native_training.') or row['kind'] in {'training.verify','training.music_verify','operations.gpu_snapshot','operations.execution_report'},token,row['id']))
        return {**row,'lease_token':token}

def run_once():
    row=claim()
    if not row:return False
    stop=threading.Event();lost=threading.Event()
    def heartbeat():
        while not stop.wait(10):
            try:
                with transaction() as conn:
                    found=conn.execute("UPDATE admin_actions SET lease_until=now()+interval '120 seconds' WHERE id=%s AND lease_token=%s AND state='running' RETURNING cancel_requested",(row['id'],row['lease_token'])).fetchone()
                if not found:lost.set();return
                if found['cancel_requested'] and row['kind'] in {'training.verify','training.music_verify'}:
                    prefix='tulshe-pretrained-' if row['kind']=='training.verify' else 'tulshe-music-'
                    subprocess.run(['docker','stop','-t','2',prefix+row['id']],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
            except Exception:lost.set();return
    thread=threading.Thread(target=heartbeat,daemon=True);thread.start();result=None;error=None
    try:
        p=row['parameters'];kind=row['kind']
        registry=None
        if not kind.startswith('native_training.') and kind not in {'operations.gpu_snapshot','operations.execution_report'}:
            from ml.pretrained_registry import configured
            registry=configured()
        validate_action(ActionCreate(kind=kind,parameters=p))
        if kind.startswith('registry.'):
            from .cache_lifecycle import enqueue
            state=registry.state()
            releases={value for value in [state.get('current'),state.get('previous'),state.get('canary'),p.get('release_id'),*state.get('warm',{})] if value}
            with transaction() as conn:
                for release in releases:enqueue(conn,release_id=release,event_key=row['id']+':'+release,reason='registry_change')
        if kind.startswith('native_training.'):
            from .native_training import perform
            result=perform(row,lost)
        elif kind=='operations.gpu_snapshot':
            with transaction() as conn:gpu_snapshot_authority(conn,row,lost)
            from services.workers.gpu_snapshot import collect_snapshot,sanitize_snapshot
            result=sanitize_snapshot(collect_snapshot(data_root=config.DATA_ROOT))
        elif kind=='operations.execution_report':
            with transaction() as conn:gpu_snapshot_authority(conn,row,lost)
            from .execution_reports import capture,validate_snapshot
            result=validate_snapshot(capture(p))
        elif kind=='training.verify':
            from ml.experiment import verify
            value=verify(row['id'])
            result={'checks_passed':value['checks_passed'],'before':value['full']['before'],'after':value['full']['after'],'adapter_sha256':value['full']['adapter_sha256'],'quality_qualified':False,'production_eligible':False}
        elif kind=='training.music_verify':result=verify_music(row['id'])
        elif kind=='private.verify_fixture':
            result=verify_private_fixture(row,lost)
        elif kind=='training.register':
            with transaction() as conn:source=conn.execute("SELECT * FROM admin_actions WHERE id=%s AND kind='training.verify' AND state='completed'",(p['source_action_id'],)).fetchone()
            if not source:raise ValueError('Training source is incomplete')
            m=registry.register(config.ROOT/'.data/pretrained-smoke'/source['id']/'full');result=m
        elif kind=='registry.warm':
            from ml.launch_pretrained import launch
            launch(p['release_id'],Path(os.getenv('TULSHE_TRAINING_BASE_PATH','/raid/arup/.cache/tulshe-models/SmolLM2-135M')),p['port']);result={'release_id':p['release_id'],'warm':True,'production_eligible':False}
        elif kind in {'registry.pause','registry.resume'}:registry.pause(kind=='registry.pause');result=registry.state()
        elif kind=='registry.promote':result=registry.rollout(p['release_id'],p.get('percentage',100))
        elif kind=='registry.rollback':result=registry.rollback()
        elif kind=='cache.invalidate':
            from .cache_lifecycle import enqueue,process_pending
            with transaction() as conn:enqueue(conn,workspace_id=p.get('workspace_id'),release_id=p.get('release_id'),event_key=row['id'],reason=p.get('reason','staff_requested'))
            process_pending();result={'invalidated':True}
        elif kind.startswith('operations.'):result=verify_operations(kind,row['id'])
        else:raise ValueError('Unsupported staff action')
    except Exception as exc:
        error=type(exc).__name__
        if row['kind']=='operations.gpu_snapshot':
            detail=getattr(exc,'detail',None)
            error='authorization_changed' if isinstance(detail,dict) and detail.get('code')=='authorization_changed' else 'gpu_snapshot_failed'
        if row['kind']=='operations.execution_report':
            from .execution_reports import ERRORS
            detail=getattr(exc,'detail',None)
            code=detail.get('code') if isinstance(detail,dict) else None
            error=code if code in ERRORS else 'execution_report_failed'
        if row['kind']=='private.verify_fixture' or row['kind'].startswith('native_training.'):
            detail=getattr(exc,'detail',None);code=getattr(exc,'code',None) or (detail.get('code') if isinstance(detail,dict) else None)
            if isinstance(code,str) and re.fullmatch(r'[A-Za-z0-9_]{1,80}',code):error=code
    finally:
        stop.set();thread.join(timeout=1)
    with transaction() as conn:
        current=conn.execute('SELECT * FROM admin_actions WHERE id=%s FOR UPDATE',(row['id'],)).fetchone()
        if row['kind']=='operations.gpu_snapshot' and result is not None:
            try:gpu_snapshot_authority(conn,row,lost,hold=True)
            except Exception:error='authorization_changed'
        if row['kind']=='operations.execution_report' and result is not None:
            try:
                gpu_snapshot_authority(conn,row,lost,hold=True)
                from .execution_reports import check_budget,validate_snapshot
                validate_snapshot(result)
                check_budget(conn,result=result,exclude_id=row['id'])
                gpu_snapshot_authority(conn,row,lost,hold=True)
            except Exception as exc:
                from .execution_reports import ERRORS
                detail=getattr(exc,'detail',None)
                code=detail.get('code') if isinstance(detail,dict) else None
                error=code if code in ERRORS else 'execution_report_failed'
        if row['kind'].startswith('native_training.') and result is not None:
            try:
                from .native_training import authority
                authority(conn,row,lost,hold=True)
            except Exception:error='native_action_authorization_changed'
        if row['kind']=='private.verify_fixture' and result:
            try:private_action_authority(conn,row,lost,hold=True)
            except Exception:
                from ml.private_registry import configured as private_registry
                registry=private_registry();manifest=registry.read(result['release_id'],row['parameters']['workspace_id'],allow_retired=True)
                retire_private_fixture(registry,manifest,row['id']);error='private_action_authorization_changed'
        if current['state']=='running' and current['lease_token']==row['lease_token'] and not lost.is_set():
            state='cancelled' if current['cancel_requested'] else 'failed' if error else 'completed'
            conn.execute('UPDATE admin_actions SET state=%s,result=%s,error_code=%s,lease_until=NULL,updated_at=now() WHERE id=%s',(state,jsonb(result) if state=='completed' else None,error,row['id']))
            audit(conn,None,row['operator_id'],'admin.action_'+state,row['id'],{'kind':row['kind']})
    return True

def verify_music(ident):
    """Fixed public CC0 two-step exercise, never a user dataset or promotion."""
    fail(503,'legacy_training_retired','Use the native ACE training controls with canonical GPU custody.')
    run=config.DATA_ROOT/'admin-music'/ident;run.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    name='tulshe-music-'+ident
    command=[str(config.ROOT/'.venv/bin/python'),str(config.ROOT/'infra/gpu/train-acestep.py'),'--name',name,'--run-directory',str(run),'--action-id',ident,'--wait']
    try:
        subprocess.run(command,cwd=config.ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=330)
        value=json.loads((run/'result.json').read_text())
        if value['state']!='completed' or len(value['history'])!=2 or value.get('promotion_allowed') is not False:raise ValueError('Music training did not satisfy its fixed mechanics envelope')
        return {key:value[key] for key in ['state','model_id','upstream_revision','checkpoint_digest','runtime_image_digest','history','heldout_latent_loss_before','heldout_latent_loss_after','adapter_artifacts','completion_seconds','peak_allocated_bytes','full_state_resume_supported','promotion_allowed']}|{'quality_qualified':False,'production_eligible':False}
    finally:
        attested=subprocess.run(['docker','container','inspect',name,'--format','{{index .Config.Labels "com.tulshe.training-action"}}'],capture_output=True,text=True)
        if attested.returncode==0 and attested.stdout.strip()==ident:subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)

def verify_operations(kind,ident):
    """Server-owned fixed local drills; restore targets are disposable only."""
    output=config.DATA_ROOT/'admin-operations'/ident;output.mkdir(parents=True,exist_ok=False,mode=0o700)
    if kind=='operations.key_inventory':
        from infra.key_lifecycle import inventory
        rings=[Path(os.getenv('TULSHE_CRYPTO_KEYRING_FILE',str(config.DATA_ROOT/'encryption-keyring.json'))),config.DATA_ROOT/'backup-keyring.json']
        return inventory(keyrings=[p for p in rings if p.is_file()])
    if kind=='operations.backup_verify':
        command=[str(config.ROOT/'.venv/bin/python'),'-m','infra.backup_restore','--output',str(output)]
        subprocess.run(command,cwd=config.ROOT,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180)
        value=json.loads((output/'backup-restore.json').read_text())
        return {key:value[key] for key in ['status','unbalanced_journals','wallet_projection_drift','jobs_missing_pins','source_modified','plaintext_persisted_on_disk','restore_wall_seconds','regional_rpo_rto_qualified']}|{'tables_verified':len(value['expected_counts'])}
    if kind=='operations.registry_backup_verify':
        from ml.pretrained_registry import configured as registry
        from ml.lineage import configured as lineage
        keyring=Path(os.getenv('TULSHE_CRYPTO_KEYRING_FILE',str(config.DATA_ROOT/'encryption-keyring.json')))
        command=[str(config.ROOT/'.venv/bin/python'),'-m','infra.registry_backup','exercise','--registry',str(registry().root),'--lineage',str(lineage().root),'--keyring',str(keyring),'--output',str(output)]
        subprocess.run(command,cwd=config.ROOT,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=150)
        value=json.loads((output/'registry-custody.json').read_text())
        return {key:value[key] for key in ['status','qualification','source_inventory_unchanged','wall_seconds']}
    raise ValueError('Unsupported fixed operation')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args()
    while True:
        worked=run_once()
        if args.once:break
        if not worked:time.sleep(.5)

@router.get('/native-training')
def native_training_status(request:Request):
    from .native_training import snapshot
    return snapshot(request)
