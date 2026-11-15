"""Workspace administration, step-up and temporary support access.

Invites are returned as one-use links; this module never sends email. All shared
mutations serialize on the workspace before touching memberships or wallet state.
"""
from datetime import timedelta
import hashlib
import re
import secrets
from typing import Literal
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel,ConfigDict,Field
from . import config,identity,oidc
from .db import transaction,now,uid,audit,jsonb
from .errors import fail

router=APIRouter()

class Body(BaseModel):
    model_config=ConfigDict(extra="forbid")

class InviteCreate(Body):
    role:Literal['admin','editor','viewer','billing_manager']='editor'
    email:str|None=Field(default=None,max_length=254)
    expires_hours:int=Field(default=72,strict=True,ge=1,le=168)

class InviteAccept(Body):
    token:str=Field(min_length=32,max_length=256)

class MembershipUpdate(Body):
    role:Literal['owner','admin','editor','viewer','billing_manager']|None=None
    daily_spend_ceiling:int|None=Field(default=None,strict=True,ge=0,le=10000000)

class WorkspaceUpdate(Body):
    name:str|None=Field(default=None,min_length=1,max_length=160)
    spend_ceiling:int|None=Field(default=None,strict=True,ge=0,le=10000000)
    monthly_spend_ceiling:int|None=Field(default=None,strict=True,ge=0,le=100000000)
    per_job_spend_ceiling:int|None=Field(default=None,strict=True,ge=0,le=1000000)
    retention_days:int|None=Field(default=None,strict=True,ge=1,le=3650)
    provider_allowlist:list[str]|None=Field(default=None,max_length=20)
    training_opt_in:bool|None=None

class SupportCreate(Body):
    operator_id:str
    purpose:str=Field(min_length=10,max_length=500)
    minutes:int=Field(default=30,strict=True,ge=1,le=60)

def admin(conn,request,workspace_id,*,stepup=False):
    user,workspace=identity.scoped(conn,request)
    if workspace['id']!=workspace_id:fail(404,'not_found','Workspace is unavailable.')
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace_id,))
    current=conn.execute('SELECT role FROM memberships WHERE workspace_id=%s AND user_id=%s',(workspace_id,user['user_id'])).fetchone()
    if not current or current['role'] not in {'owner','admin'}:fail(403,'permission_denied','Workspace administrator access is required.')
    if stepup:require_stepup(conn,user)
    workspace['role']=current['role']
    return user,workspace

def require_stepup(conn,user):
    if not conn.execute('SELECT 1 FROM session_stepups WHERE token_hash=%s AND expires_at>now()',(user['token_hash'],)).fetchone():
        fail(403,'step_up_required','Verify your identity before changing sensitive account settings.')

def _member(conn,workspace,user_id):
    row=conn.execute('SELECT m.workspace_id,m.user_id,m.role,m.daily_spend_ceiling,u.name,u.email FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.user_id=%s',(workspace,user_id)).fetchone()
    if not row:fail(404,'not_found','Workspace member is unavailable.')
    return row

def _protect_owner(conn,workspace,target,new_role):
    if target['role']=='owner' and new_role!='owner':
        owners=conn.execute("SELECT count(*) n FROM memberships WHERE workspace_id=%s AND role='owner'",(workspace,)).fetchone()['n']
        if owners<=1:fail(409,'last_owner','Assign another owner before removing the last workspace owner.')

@router.get('/v1/auth/config')
def auth_config():
    import os,json
    from urllib.parse import urlsplit
    enabled=all(os.getenv(k) for k in ['OIDC_ISSUER','OIDC_TOKEN_ENDPOINT','OIDC_JWKS_URL','OIDC_CLIENTS_JSON','OIDC_AUTHORIZATION_ENDPOINT'])
    platforms={}
    hosts=set(os.getenv('OIDC_ENDPOINT_HOSTS',urlsplit(os.getenv('OIDC_ISSUER','')).hostname or '').split(','))
    try:
        clients=json.loads(os.getenv('OIDC_CLIENTS_JSON','{}'))
        configured=json.loads(os.getenv('OIDC_PLATFORM_CLIENTS_JSON','{}'))
        endpoint=os.getenv('OIDC_AUTHORIZATION_ENDPOINT','');url=urlsplit(endpoint)
        hosts=set(os.getenv('OIDC_ENDPOINT_HOSTS',urlsplit(os.getenv('OIDC_ISSUER','')).hostname or '').split(','))
        if url.scheme=='https' and url.hostname in hosts and not url.username and not url.password and not url.fragment:
            for platform,row in configured.items():
                if platform in {'ios','android','web'} and isinstance(row,dict) and row.get('client_id') in clients and row.get('redirect_uri') in clients[row['client_id']]:
                    platforms[platform]={'client_id':row['client_id'],'redirect_uri':row['redirect_uri'],'authorization_endpoint':endpoint,'scope':'openid profile email','response_type':'code','code_challenge_method':'S256'}
    except (ValueError,TypeError,KeyError):enabled=False
    recovery=os.getenv('OIDC_RECOVERY_URL')
    recovery_url=urlsplit(recovery or '')
    if recovery_url.scheme!='https' or recovery_url.hostname not in hosts or recovery_url.username or recovery_url.password:recovery=None
    return {'fixture_login_enabled':config.PROFILE=='cpu-dev','oidc_enabled':bool(enabled),'web_sign_in_url':'/v1/auth/oidc/start','web_step_up_url':'/v1/auth/oidc/step-up/start','web_link_url':'/v1/auth/oidc/start?purpose=link','account_recovery_url':recovery,'platforms':platforms,'step_up_methods':['fixture'] if config.PROFILE=='cpu-dev' else ['oidc'],'session_refresh_url':'/v1/auth/refresh'}

@router.get('/v1/auth/identities')
def identities(request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        rows=conn.execute('SELECT issuer,subject,created_at FROM external_identities WHERE user_id=%s ORDER BY issuer,subject',(user['user_id'],)).fetchall()
        return {'items':rows,'recovery_method':'identity_provider','next_cursor':None}

class IdentityUnlink(Body):
    issuer:str=Field(min_length=1,max_length=2048)
    subject:str=Field(min_length=1,max_length=255)

@router.post('/v1/auth/identities/unlink')
def unlink_identity(body:IdentityUnlink,request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request);require_stepup(conn,user)
        conn.execute('SELECT id FROM users WHERE id=%s FOR UPDATE',(user['user_id'],))
        rows=conn.execute('SELECT issuer,subject FROM external_identities WHERE user_id=%s',(user['user_id'],)).fetchall()
        if not any(row['issuer']==body.issuer and row['subject']==body.subject for row in rows):fail(404,'not_found','Linked identity is unavailable.')
        if len(rows)<=1:fail(409,'last_identity','Link another verified sign-in identity before removing your last sign-in method.')
        conn.execute('DELETE FROM external_identities WHERE user_id=%s AND issuer=%s AND subject=%s',(user['user_id'],body.issuer,body.subject))
        conn.execute('UPDATE sessions SET revoked_at=now() WHERE user_id=%s AND token_hash<>%s AND revoked_at IS NULL',(user['user_id'],user['token_hash']))
        audit(conn,None,user['user_id'],'identity.unlinked',detail={'issuer':body.issuer})
        return {'unlinked':True,'other_sessions_revoked':True}

@router.post('/v1/auth/step-up')
def fixture_stepup(request:Request):
    if config.PROFILE!='cpu-dev':fail(404,'not_found','Use the configured identity provider to verify your identity.')
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        if (now()-user['auth_time']).total_seconds()>300:fail(403,'reauthentication_required','Sign in again before verifying this sensitive action.')
        expires=now()+timedelta(minutes=5)
        conn.execute("INSERT INTO session_stepups(token_hash,expires_at,method) VALUES(%s,%s,'fixture') ON CONFLICT(token_hash) DO UPDATE SET expires_at=excluded.expires_at,method=excluded.method",(user['token_hash'],expires))
        audit(conn,None,user['user_id'],'session.step_up',detail={'profile':'cpu-dev'})
        return {'verified':True,'expires_at':expires,'method':'fixture','production_qualified':False}

class OIDCStepup(Body):
    client_id:str=Field(min_length=1,max_length=255)
    redirect_uri:str=Field(min_length=1,max_length=2048)
    code:str=Field(min_length=1,max_length=4096)
    code_verifier:str=Field(min_length=43,max_length=128)
    nonce:str=Field(min_length=16,max_length=256)

def record_oidc_stepup(conn,current,claims,code):
    import os
    allowed=set(os.getenv('OIDC_STEP_UP_AMR','mfa,hwk,otp').split(','))
    amr=claims.get('amr',[]);auth_time=claims.get('auth_time',0)
    if not isinstance(amr,list) or not all(isinstance(value,str) for value in amr) or not allowed.intersection(amr) or not isinstance(auth_time,(int,float)) or isinstance(auth_time,bool) or not 0<=now().timestamp()-auth_time<=300:
        fail(403,'strong_authentication_required','Complete recent multi-factor authentication with your identity provider.')
    linked=conn.execute('SELECT user_id FROM external_identities WHERE issuer=%s AND subject=%s',(claims['iss'],claims['sub'])).fetchone()
    if not linked or linked['user_id']!=current['user_id']:fail(403,'identity_mismatch','Verify the identity already linked to this account.')
    code_hash=hashlib.sha256(code.encode()).hexdigest()
    if not conn.execute('INSERT INTO oidc_code_uses(code_hash) VALUES(%s) ON CONFLICT DO NOTHING RETURNING code_hash',(code_hash,)).fetchone():fail(409,'authorization_code_replayed','Restart identity verification.')
    expires=now()+timedelta(minutes=5)
    conn.execute("INSERT INTO session_stepups VALUES(%s,%s,'oidc') ON CONFLICT(token_hash) DO UPDATE SET expires_at=excluded.expires_at,method=excluded.method",(current['token_hash'],expires))
    audit(conn,None,current['user_id'],'session.step_up',detail={'method':'oidc'})
    return {'verified':True,'expires_at':expires,'method':'oidc'}

@router.post('/v1/auth/step-up/oidc')
def oidc_stepup(body:OIDCStepup,request:Request):
    with transaction() as conn:user=identity.authenticate(conn,request)
    provider=oidc.configured()
    try:claims=provider.exchange(body.model_dump())
    finally:provider.http.close()
    with transaction() as conn:
        current=identity.authenticate(conn,request)
        return record_oidc_stepup(conn,current,claims,body.code)

@router.get('/v1/auth/sessions')
def sessions(request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        rows=conn.execute('SELECT substring(token_hash,1,20) id,created_at,expires_at,revoked_at FROM sessions WHERE user_id=%s ORDER BY created_at DESC LIMIT 100',(user['user_id'],)).fetchall()
        for row in rows:row['current']=row['id']==user['token_hash'][:20]
        return {'items':rows,'next_cursor':None}

@router.delete('/v1/auth/sessions/{session_id}')
def revoke_session(session_id:str,request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request);require_stepup(conn,user)
        result=conn.execute('UPDATE sessions SET revoked_at=COALESCE(revoked_at,now()) WHERE user_id=%s AND substring(token_hash,1,20)=%s RETURNING token_hash',(user['user_id'],session_id)).fetchone()
        if not result:fail(404,'not_found','Session is unavailable.')
        audit(conn,None,user['user_id'],'session.revoked',session_id)
        return {'revoked':True}

@router.post('/v1/auth/logout-all')
def logout_all(request:Request,response:Response):
    with transaction() as conn:
        user=identity.authenticate(conn,request);require_stepup(conn,user)
        conn.execute('UPDATE sessions SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL',(user['user_id'],))
        audit(conn,None,user['user_id'],'session.revoke_all')
    response.delete_cookie('tulshe_session')
    return {'signed_out':True}

@router.get('/v1/workspaces/{workspace_id}/members')
def members(workspace_id:str,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        if workspace['id']!=workspace_id:fail(404,'not_found','Workspace is unavailable.')
        rows=conn.execute('SELECT m.user_id,m.role,m.daily_spend_ceiling,u.name FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND u.deleted_at IS NULL ORDER BY m.user_id',(workspace_id,)).fetchall()
        return {'items':rows,'next_cursor':None}

@router.patch('/v1/workspaces/{workspace_id}/members/{user_id}')
def change_member(workspace_id:str,user_id:str,body:MembershipUpdate,request:Request):
    with transaction() as conn:
        user,workspace=admin(conn,request,workspace_id,stepup=True)
        target=_member(conn,workspace_id,user_id)
        role=body.role or target['role']
        if workspace['role']!='owner' and (target['role'] in {'owner','admin'} or role in {'owner','admin'}):fail(403,'permission_denied','Only an owner can assign or change administrator access.')
        _protect_owner(conn,workspace_id,target,role)
        updates=body.model_dump(exclude_unset=True)
        if 'daily_spend_ceiling' in updates:
            conn.execute('UPDATE memberships SET role=%s,daily_spend_ceiling=%s WHERE workspace_id=%s AND user_id=%s',(role,body.daily_spend_ceiling,workspace_id,user_id))
        else:conn.execute('UPDATE memberships SET role=%s WHERE workspace_id=%s AND user_id=%s',(role,workspace_id,user_id))
        audit(conn,workspace_id,user['user_id'],'membership.changed',user_id,updates)
        return _member(conn,workspace_id,user_id)

@router.delete('/v1/workspaces/{workspace_id}/members/{user_id}')
def remove_member(workspace_id:str,user_id:str,request:Request):
    with transaction() as conn:
        user,workspace=admin(conn,request,workspace_id,stepup=True);target=_member(conn,workspace_id,user_id)
        if workspace['role']!='owner' and target['role'] in {'owner','admin'}:fail(403,'permission_denied','Only an owner can remove an administrator.')
        _protect_owner(conn,workspace_id,target,None)
        conn.execute('DELETE FROM memberships WHERE workspace_id=%s AND user_id=%s',(workspace_id,user_id))
        audit(conn,workspace_id,user['user_id'],'membership.revoked',user_id)
        return {'removed':True}

@router.post('/v1/workspaces/{workspace_id}/invites',status_code=201)
def invite(workspace_id:str,body:InviteCreate,request:Request):
    with transaction() as conn:
        user,workspace=admin(conn,request,workspace_id,stepup=True)
        if body.role=='admin' and workspace['role']!='owner':fail(403,'permission_denied','Only owners can invite administrators.')
        count=conn.execute('SELECT count(*) n FROM memberships WHERE workspace_id=%s',(workspace_id,)).fetchone()['n']
        pending=conn.execute('SELECT count(*) n FROM workspace_invites WHERE workspace_id=%s AND revoked_at IS NULL AND accepted_by IS NULL AND expires_at>now()',(workspace_id,)).fetchone()['n']
        seats=1000 if workspace['plan']=='enterprise' else 3 if workspace['plan']=='team' else 1
        if count+pending>=seats:fail(403,'seat_limit','The workspace has reached the seat limit for its current plan.')
        email=body.email.strip().lower() if body.email else None
        if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):fail(422,'invalid_email','Enter a valid invite email.')
        token=secrets.token_urlsafe(40);ident=uid('invite');expires=now()+timedelta(hours=body.expires_hours)
        conn.execute('INSERT INTO workspace_invites(id,workspace_id,token_hash,email,role,created_by,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s)',(ident,workspace_id,identity.token_hash(token),email,body.role,user['user_id'],expires))
        audit(conn,workspace_id,user['user_id'],'invite.created',ident,{'role':body.role})
        return {'id':ident,'workspace_id':workspace_id,'email':email,'role':body.role,'expires_at':expires,'token':token,'invite_url':f'{config.WEB_ORIGIN}/#/account/invite/{token}','delivery':'copy_link'}

@router.get('/v1/workspaces/{workspace_id}/invites')
def invitations(workspace_id:str,request:Request):
    with transaction() as conn:
        admin(conn,request,workspace_id)
        rows=conn.execute('SELECT id,workspace_id,email,role,expires_at,accepted_by,accepted_at,revoked_at,created_at FROM workspace_invites WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100',(workspace_id,)).fetchall()
        return {'items':rows,'next_cursor':None}

@router.delete('/v1/workspaces/{workspace_id}/invites/{invite_id}')
def revoke_invite(workspace_id:str,invite_id:str,request:Request):
    with transaction() as conn:
        user,_=admin(conn,request,workspace_id,stepup=True)
        row=conn.execute('UPDATE workspace_invites SET revoked_at=COALESCE(revoked_at,now()) WHERE id=%s AND workspace_id=%s RETURNING id',(invite_id,workspace_id)).fetchone()
        if not row:fail(404,'not_found','Invite is unavailable.')
        audit(conn,workspace_id,user['user_id'],'invite.revoked',invite_id)
        return {'revoked':True}

@router.post('/v1/invites/accept')
def accept_invite(body:InviteAccept,request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        candidate=conn.execute('SELECT workspace_id FROM workspace_invites WHERE token_hash=%s',(identity.token_hash(body.token),)).fetchone()
        if not candidate:fail(404,'not_found','Invite is unavailable.')
        workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(candidate['workspace_id'],)).fetchone()
        row=conn.execute('SELECT * FROM workspace_invites WHERE token_hash=%s FOR UPDATE',(identity.token_hash(body.token),)).fetchone()
        if row['revoked_at'] or row['expires_at']<=now():fail(410,'invite_expired','This invite expired or was revoked.')
        if row['email'] and row['email']!=user['email'].lower():fail(403,'invite_identity_mismatch','Sign in with the email invited to this workspace.')
        if row['accepted_by']:
            if row['accepted_by']!=user['user_id']:fail(409,'invite_already_used','This invite was already accepted.')
            return _member(conn,row['workspace_id'],user['user_id'])
        existing=conn.execute('SELECT role FROM memberships WHERE workspace_id=%s AND user_id=%s',(row['workspace_id'],user['user_id'])).fetchone()
        if not existing:
            count=conn.execute('SELECT count(*) n FROM memberships WHERE workspace_id=%s',(row['workspace_id'],)).fetchone()['n']
            seats=1000 if workspace['plan']=='enterprise' else 3 if workspace['plan']=='team' else 1
            if count>=seats:fail(403,'seat_limit','The workspace has no available seats under its current plan.')
            conn.execute('INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s)',(row['workspace_id'],user['user_id'],row['role']))
        conn.execute('UPDATE workspace_invites SET accepted_by=%s,accepted_at=now() WHERE id=%s',(user['user_id'],row['id']))
        audit(conn,row['workspace_id'],user['user_id'],'invite.accepted',row['id'])
        return _member(conn,row['workspace_id'],user['user_id'])

@router.get('/v1/workspaces/{workspace_id}/settings')
def settings(workspace_id:str,request:Request):
    with transaction() as conn:
        _,workspace=admin(conn,request,workspace_id)
        return workspace

@router.patch('/v1/workspaces/{workspace_id}/settings')
def update_settings(workspace_id:str,body:WorkspaceUpdate,request:Request):
    from psycopg import sql
    values=body.model_dump(exclude_unset=True)
    if not values:fail(422,'invalid_request','Choose a workspace setting to change.')
    with transaction() as conn:
        user,workspace=admin(conn,request,workspace_id,stepup=True)
        if any(value is None for value in values.values()):fail(422,'invalid_request','Workspace settings cannot be null.')
        if body.name is not None and not body.name.strip():fail(422,'invalid_name','Enter a workspace name.')
        if body.retention_days and body.retention_days>config.PLANS[workspace['plan']]['retention_days']:fail(422,'retention_limit','Retention cannot exceed the current plan.')
        if body.provider_allowlist is not None and any(not re.fullmatch(r'[a-z0-9_-]{1,80}',value) for value in body.provider_allowlist):fail(422,'invalid_provider','Use registered provider identifiers.')
        for key,value in values.items():
            conn.execute(sql.SQL('UPDATE workspaces SET {}=%s WHERE id=%s').format(sql.Identifier(key)),(jsonb(value) if key=='provider_allowlist' else value.strip() if key=='name' else value,workspace_id))
        if body.retention_days:
            conn.execute("UPDATE assets SET expires_at=LEAST(expires_at,now()+%s*interval '1 day') WHERE workspace_id=%s",(body.retention_days,workspace_id))
        audit(conn,workspace_id,user['user_id'],'workspace.settings_changed',workspace_id,values)
        return conn.execute('SELECT * FROM workspaces WHERE id=%s',(workspace_id,)).fetchone()

@router.get('/v1/workspaces/{workspace_id}/audit')
def audit_history(workspace_id:str,request:Request):
    with transaction() as conn:
        admin(conn,request,workspace_id)
        return {'items':conn.execute('SELECT id,user_id,action,resource_id,detail,created_at FROM audit WHERE workspace_id=%s ORDER BY created_at DESC,id LIMIT 100',(workspace_id,)).fetchall(),'next_cursor':None}

@router.get('/v1/workspaces/{workspace_id}/support-grants')
def support_grants(workspace_id:str,request:Request):
    with transaction() as conn:
        admin(conn,request,workspace_id)
        rows=conn.execute('SELECT id,workspace_id,operator_id,approved_by,purpose,expires_at,revoked_at FROM support_grants WHERE workspace_id=%s ORDER BY expires_at DESC,id LIMIT 100',(workspace_id,)).fetchall()
        return {'items':[{**row,'scope':'redacted_diagnostics_read_only'} for row in rows],'next_cursor':None}

@router.post('/v1/workspaces/{workspace_id}/support-grants',status_code=201)
def support_grant(workspace_id:str,body:SupportCreate,request:Request):
    with transaction() as conn:
        user,_=admin(conn,request,workspace_id,stepup=True)
        operator=conn.execute('SELECT id FROM users WHERE id=%s AND is_staff=true AND deleted_at IS NULL',(body.operator_id,)).fetchone()
        if not operator:fail(422,'invalid_operator','Choose a registered support operator.')
        ident=uid('support');expires=now()+timedelta(minutes=body.minutes)
        conn.execute('INSERT INTO support_grants(id,workspace_id,operator_id,approved_by,purpose,expires_at) VALUES(%s,%s,%s,%s,%s,%s)',(ident,workspace_id,body.operator_id,user['user_id'],body.purpose,expires))
        audit(conn,workspace_id,user['user_id'],'support.access_granted',ident,{'operator_id':body.operator_id,'expires_at':expires.isoformat()})
        return {'id':ident,'workspace_id':workspace_id,'operator_id':body.operator_id,'expires_at':expires,'scope':'redacted_diagnostics_read_only'}

@router.delete('/v1/workspaces/{workspace_id}/support-grants/{grant_id}')
def revoke_support(workspace_id:str,grant_id:str,request:Request):
    with transaction() as conn:
        user,_=admin(conn,request,workspace_id,stepup=True)
        row=conn.execute('UPDATE support_grants SET revoked_at=COALESCE(revoked_at,now()) WHERE id=%s AND workspace_id=%s RETURNING id',(grant_id,workspace_id)).fetchone()
        if not row:fail(404,'not_found','Support access is unavailable.')
        audit(conn,workspace_id,user['user_id'],'support.access_revoked',grant_id)
        return {'revoked':True}

@router.get('/internal/support/{workspace_id}/diagnostics')
def support_diagnostics(workspace_id:str,request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request);require_stepup(conn,user)
        if not conn.execute('SELECT 1 FROM users WHERE id=%s AND is_staff=true AND deleted_at IS NULL',(user['user_id'],)).fetchone():fail(403,'support_access_denied','Current support operator access is required.')
        grant=conn.execute('SELECT id FROM support_grants WHERE workspace_id=%s AND operator_id=%s AND revoked_at IS NULL AND expires_at>now()',(workspace_id,user['user_id'])).fetchone()
        if not grant:fail(403,'support_access_denied','Time-bounded workspace approval is required for support diagnostics.')
        rows=conn.execute('SELECT state,charge_state,count(*) jobs FROM jobs WHERE workspace_id=%s GROUP BY state,charge_state',(workspace_id,)).fetchall()
        audit(conn,workspace_id,user['user_id'],'support.diagnostics_viewed',grant['id'])
        return {'workspace_id':workspace_id,'jobs':rows,'redacted':True,'prompts_included':False,'media_included':False,'payment_details_included':False}
