"""Pinned private moderation boundary, quarantine decisions and review/appeal.

Development bypass is explicit and unqualified. No keyword classifier is treated
as safety evidence. Required mode fails closed on unavailable/unqualified scans.
Only the coordinator's publication callback can release held artifact bytes.
"""
from dataclasses import dataclass,asdict
from datetime import timedelta
import hashlib,json,os,re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
import httpx
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict,Field
from . import config,crypto,identity,operations
from .db import transaction,now,uid,jsonb,audit,digest
from .errors import fail
from observability.telemetry import telemetry

router=APIRouter();_RESOLVE=None
REASONS={'allowed','safety_block','consent_missing','permission_required','identity_risk','scanner_unavailable','unqualified_scanner','integrity_failed','manual_review','review_approved','review_denied'}
@dataclass(frozen=True)
class Decision:
    status:str
    reason_code:str
    policy_version:str
    scanner_release:str|None=None
    qualified:bool=False
    case_id:str|None=None
    def public(self):return asdict(self)

def set_resolution_handler(function):
    global _RESOLVE
    _RESOLVE=function

def _origin(value):
    part=urlsplit(value)
    if part.scheme!='http' or part.hostname not in {'127.0.0.1','localhost','safety-worker','safety-worker.internal'} or part.username or part.password or part.path not in {'','/'} or part.query or part.fragment:raise ValueError('Moderation must use a configured private origin')
    return value.rstrip('/')

def _response(response):
    if response.status_code!=200:raise ValueError('Scanner did not complete')
    raw=bytearray()
    for block in response.iter_bytes():
        raw.extend(block)
        if len(raw)>65536:raise ValueError('Scanner response exceeds its byte cap')
    return json.loads(raw)

def readiness(*,_transport=None):
    mode=os.getenv('TULSHE_SAFETY_MODE','development' if config.PROFILE=='cpu-dev' else 'required')
    if mode=='development' and config.PROFILE=='cpu-dev':return {'ready':True,'mode':'development','qualified':False}
    try:
        origin=_origin(os.environ['TULSHE_SAFETY_URL']);secret=Path(os.environ['TULSHE_SAFETY_TOKEN_FILE']).read_text().strip()
        policy=os.environ['TULSHE_SAFETY_POLICY_VERSION'];release=os.environ['TULSHE_SAFETY_SCANNER_RELEASE']
        if mode!='required' or len(secret)<32:raise ValueError()
        with httpx.Client(timeout=.5,trust_env=False,follow_redirects=False,transport=_transport) as client:
            with client.stream('GET',origin+'/healthz',headers={'Authorization':'Bearer '+secret}) as response:result=_response(response)
        ready=isinstance(result,dict) and result.get('ready') is True and result.get('qualified') is True and result.get('policy_version')==policy and result.get('scanner_release')==release
        return {'ready':ready,'mode':'required','qualified':bool(ready),'policy_version':policy,'scanner_release':release}
    except Exception:return {'ready':False,'mode':'required','qualified':False}

def scan(subject_digest,*,workspace_id,phase,text=None,artifact_path=None,metadata=None,_transport=None):
    mode=os.getenv('TULSHE_SAFETY_MODE','development' if config.PROFILE=='cpu-dev' else 'required')
    if mode=='development' and config.PROFILE=='cpu-dev':return Decision('allow','allowed','development-bypass-v1',qualified=False)
    policy=os.getenv('TULSHE_SAFETY_POLICY_VERSION','policy-unconfigured')
    release=os.getenv('TULSHE_SAFETY_SCANNER_RELEASE')
    if mode!='required' or not release:return Decision('review','unqualified_scanner',policy,release)
    try:
        endpoint=_origin(os.environ['TULSHE_SAFETY_URL']);token=Path(os.environ['TULSHE_SAFETY_TOKEN_FILE']).read_text().strip()
        if len(token)<32:raise ValueError('Missing scanner workload identity')
        envelope={'schema_version':'1.0.0','workspace_id':workspace_id,'phase':phase,'subject_digest':subject_digest,'policy_version':policy,'scanner_release':release,'artifact':{key:value for key,value in (metadata or {}).items() if key in {'sha256','size_bytes','mime_type','duration_ms','width','height','audio_present'}}}
        if text is not None:
            if not isinstance(text,str) or len(text.encode())>128000:raise ValueError('Scanner text exceeds its admitted envelope')
            envelope['text']=text
        with httpx.Client(timeout=httpx.Timeout(45,connect=3),trust_env=False,follow_redirects=False,transport=_transport) as client:
            headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace_id}
            if artifact_path is not None:
                path=Path(artifact_path)
                if not path.is_file() or path.is_symlink() or path.stat().st_size>134217728:raise ValueError('Scanner artifact exceeds its admitted envelope')
                with path.open('rb') as stream:
                    with client.stream('POST',endpoint+'/v1/scan',headers=headers,data={'envelope':json.dumps(envelope,separators=(',',':'))},files={'content':('artifact',stream,(metadata or {}).get('mime_type','application/octet-stream'))}) as response:result=_response(response)
            else:
                with client.stream('POST',endpoint+'/v1/scan',headers=headers,json=envelope) as response:result=_response(response)
        if not isinstance(result,dict) or result.get('subject_digest')!=subject_digest or result.get('policy_version')!=policy or result.get('scanner_release')!=release or result.get('qualified') is not True:return Decision('review','unqualified_scanner',policy,release)
        if result.get('status') not in {'allow','review','block'} or result.get('reason_code') not in REASONS:raise ValueError('Scanner response is unsupported')
        return Decision(result['status'],result['reason_code'],policy,release,True)
    except Exception:return Decision('review','scanner_unavailable',policy,release)

def _event(conn,case_id,actor,action,reason):
    encrypted=crypto.seal_json(reason,context='safety-case:'+case_id)
    conn.execute('INSERT INTO safety_case_events(id,case_id,actor_id,action,reason_ciphertext) VALUES(%s,%s,%s,%s,%s)',(uid('safety_event'),case_id,actor,action,jsonb(encrypted)))

def record(conn,decision,*,workspace_id,phase,subject_digest,job_id=None,asset_id=None):
    if decision.status=='allow' and decision.policy_version=='development-bypass-v1':return decision
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace_id,))
    existing=conn.execute('SELECT * FROM safety_cases WHERE workspace_id=%s AND job_id IS NOT DISTINCT FROM %s AND asset_id IS NOT DISTINCT FROM %s AND phase=%s AND subject_digest=%s AND policy_version=%s AND scanner_release IS NOT DISTINCT FROM %s AND expires_at>now() ORDER BY created_at DESC LIMIT 1',(workspace_id,job_id,asset_id,phase,subject_digest,decision.policy_version,decision.scanner_release)).fetchone()
    if existing and not (existing['status']=='allow' and decision.status!='allow'):
        status='allow' if existing['status']=='released' else existing['status']
        return Decision(status,existing['reason_code'],existing['policy_version'],existing['scanner_release'],existing['qualified'],existing['id'])
    ident=uid('safety')
    conn.execute('INSERT INTO safety_cases(id,workspace_id,job_id,asset_id,phase,status,subject_digest,policy_version,reason_code,scanner_release,qualified,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(ident,workspace_id,job_id,asset_id,phase,decision.status,subject_digest,decision.policy_version,decision.reason_code,decision.scanner_release,decision.qualified,now()+timedelta(hours=1)))
    _event(conn,ident,None,'scanner.'+decision.status,{'reason_code':decision.reason_code,'policy_version':decision.policy_version,'scanner_release':decision.scanner_release})
    telemetry().count('tulshe_safety_decisions',attributes={'stage':'safety','status':decision.status})
    return Decision(decision.status,decision.reason_code,decision.policy_version,decision.scanner_release,decision.qualified,ident)

def check_input(conn,workspace_id,body,capability):
    subject=digest({'input':body['input'],'parameters':body.get('parameters',{}),'capability_id':capability['id']})
    current_policy=os.getenv('TULSHE_SAFETY_POLICY_VERSION','policy-unconfigured');current_scanner=os.getenv('TULSHE_SAFETY_SCANNER_RELEASE')
    prior=conn.execute("SELECT * FROM safety_cases WHERE workspace_id=%s AND phase='input' AND subject_digest=%s AND policy_version=%s AND scanner_release IS NOT DISTINCT FROM %s AND status='released' AND expires_at>now() ORDER BY created_at DESC LIMIT 1",(workspace_id,subject,current_policy,current_scanner)).fetchone()
    if prior:return Decision('allow','review_approved',prior['policy_version'],prior['scanner_release'],prior['qualified'],prior['id'])
    content='\n\n'.join(str(body['input'][key]) for key in ('prompt','lyrics','style') if body['input'].get(key))
    decision=scan(subject,workspace_id=workspace_id,phase='input',text=content)
    return record(conn,decision,workspace_id=workspace_id,phase='input',subject_digest=subject)

def check_output(conn,job,*,artifact_path=None,metadata=None,text=None):
    subject=(metadata or {}).get('sha256') if artifact_path is not None else hashlib.sha256((text or '').encode()).hexdigest()
    if not isinstance(subject,str) or not re.fullmatch('[0-9a-f]{64}',subject):raise ValueError('Output safety must bind a validated content digest')
    decision=scan(subject,workspace_id=job['workspace_id'],phase='output',text=text,artifact_path=artifact_path,metadata=metadata)
    return record(conn,decision,workspace_id=job['workspace_id'],phase='output',subject_digest=subject,job_id=job['id'])

def bind_artifact(conn,decision,asset_id):
    if decision.case_id:conn.execute('UPDATE safety_cases SET asset_id=%s,updated_at=now() WHERE id=%s',(asset_id,decision.case_id))

def _public(row):
    return {key:row[key] for key in ('id','workspace_id','job_id','asset_id','phase','status','created_at','updated_at','expires_at')}

@router.get('/v1/safety/cases/{ident}')
def case_status(ident:str,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        row=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(ident,workspace['id'])).fetchone()
        if not row:fail(404,'not_found','Safety case is unavailable.')
        return _public(row)

class Appeal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reason:str=Field(min_length=10,max_length=2000)

@router.post('/v1/safety/cases/{ident}/appeal')
def appeal(ident:str,body:Appeal,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
        row=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s FOR UPDATE',(ident,workspace['id'])).fetchone()
        if not row:fail(404,'not_found','Safety case is unavailable.')
        if row['expires_at']<=now() or row['status'] in {'expired','cancelled'}:fail(410,'safety_case_expired','This case expired. Start a new request after review.')
        if row['status']=='appealed':return {**_public(row),'duplicate':True}
        if row['status'] not in {'review','block'}:fail(409,'appeal_unavailable','This case is already resolved.')
        _event(conn,ident,user['user_id'],'appeal.created',{'reason':body.reason})
        row=conn.execute("UPDATE safety_cases SET status='appealed',updated_at=now() WHERE id=%s RETURNING *",(ident,)).fetchone()
        audit(conn,workspace['id'],user['user_id'],'safety.appealed',ident)
        return _public(row)

class Resolution(BaseModel):
    model_config=ConfigDict(extra='forbid')
    decision:Literal['allow','block']
    reason:str=Field(min_length=10,max_length=2000)
    evidence_id:str=Field(min_length=4,max_length=128)

@router.post('/internal/operations/safety/{ident}/resolve')
def resolve(ident:str,body:Resolution,request:Request):
    with transaction() as conn:
        user=operations.operator(conn,request)
        candidate=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(ident,)).fetchone()
        if not candidate:fail(404,'not_found','Safety case is unavailable.')
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(candidate['workspace_id'],))
        if candidate['job_id']:conn.execute('SELECT id FROM jobs WHERE id=%s FOR UPDATE',(candidate['job_id'],))
        row=conn.execute('SELECT * FROM safety_cases WHERE id=%s FOR UPDATE',(ident,)).fetchone()
        if row['status'] in {'released','block'} and ((row['status']=='released')==(body.decision=='allow')):return {**_public(row),'duplicate':True}
        if row['expires_at']<=now() or row['status'] in {'expired','cancelled'}:fail(410,'safety_case_expired','This quarantined result expired or was cancelled.')
        if row['status'] not in {'review','appealed','block'}:fail(409,'safety_case_resolved','This case is already resolved.')
        decision={'status':body.decision,'reason_code':'review_approved' if body.decision=='allow' else 'review_denied','policy_version':row['policy_version'],'evidence_id':body.evidence_id,'qualified':True}
        if row['phase']=='output' or (row['phase']=='upload' and row['asset_id']):
            if _RESOLVE is None:fail(503,'safety_resolution_unavailable','The publication resolver is not configured.')
            _RESOLVE(conn,row,decision)
        state='released' if body.decision=='allow' else 'block'
        _event(conn,ident,user['user_id'],'review.'+body.decision,{'reason':body.reason,'evidence_id':body.evidence_id})
        row=conn.execute('UPDATE safety_cases SET status=%s,reason_code=%s,qualified=true,updated_at=now() WHERE id=%s RETURNING *',(state,decision['reason_code'],ident)).fetchone()
        audit(conn,row['workspace_id'],user['user_id'],'safety.resolved',ident,{'decision':body.decision,'evidence_id':body.evidence_id})
        return _public(row)

def expire_cases(conn,*,limit=50):
    rows=conn.execute("SELECT id,workspace_id,job_id FROM safety_cases WHERE status IN ('review','appealed') AND expires_at<=now() ORDER BY expires_at LIMIT %s",(limit,)).fetchall();processed=0
    for candidate in rows:
        if not conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE SKIP LOCKED',(candidate['workspace_id'],)).fetchone():continue
        if candidate['job_id']:conn.execute('SELECT id FROM jobs WHERE id=%s FOR UPDATE',(candidate['job_id'],))
        row=conn.execute("SELECT * FROM safety_cases WHERE id=%s AND status IN ('review','appealed') FOR UPDATE SKIP LOCKED",(candidate['id'],)).fetchone()
        if not row:continue
        if _RESOLVE and (row['job_id'] or row['asset_id']):_RESOLVE(conn,row,{'status':'expired','reason_code':'review_expired'})
        conn.execute("UPDATE safety_cases SET status='expired',updated_at=now() WHERE id=%s",(row['id'],));audit(conn,row['workspace_id'],None,'safety.expired',row['id']);processed+=1
    return processed
