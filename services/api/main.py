"""Public control plane. All wallet/job mutations share one PostgreSQL transaction."""
import asyncio
import hashlib
import json
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Literal
from fastapi import FastAPI, Request, Response, Query, Body
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from . import config, identity, billing, jobs, assets
from .db import transaction, migrate, now, uid, jsonb, audit
from .seed import seed
from .errors import fail
from .catalog import capabilities
from .catalog_terms import apply_workspace_retention
from . import purchases,object_store,oidc
from .editing import router as editing_router
from observability.telemetry import TelemetryMiddleware

class StrictModel(BaseModel):
    model_config=ConfigDict(extra="forbid")

class DevSession(StrictModel):
    user_id: str=Field(min_length=1,max_length=128)

class ProjectCreate(StrictModel):
    name: str=Field(min_length=1,max_length=160)

class PerformerConsent(StrictModel):
    accepted:Literal[True]
    purpose:Literal['performer-animation']
    version:Literal['performer-animation-v1']
    subject_id:str=Field(min_length=1,max_length=128)
    reference_asset_id:str=Field(min_length=1,max_length=160)
    evidence_id:str=Field(min_length=1,max_length=160)
    accepted_at:str=Field(min_length=1,max_length=64)

class JobInput(StrictModel):
    prompt:str=Field(min_length=1,max_length=262144) # Route-aware legacy/64K bounds run before any quote mutation.
    asset_ids:list[str]=Field(default_factory=list,max_length=20)
    lyrics:str|None=Field(default=None,max_length=16000)
    style:str|None=Field(default=None,max_length=2000)
    master_asset_id:str|None=None
    master_offset_ms:int|None=Field(default=None,strict=True,ge=0)
    reference_asset_id:str|None=Field(default=None,min_length=1,max_length=160)
    performer_consent:PerformerConsent|None=None

class QuoteCreate(StrictModel):
    project_id: str
    capability_id: str
    input: JobInput
    parameters: dict[str,Any]=Field(default_factory=dict)
    consent: dict[str,Any]|None=None
    mode_group: Literal['text','image','music','video','research']|None=None
    task_type: Literal['text','image','song','speech','effects','video','research']|None=None
    difficulty: Literal['simple','standard','advanced']='standard'
    selection: Literal['auto','explicit']|None=None
    parent_job_id: str|None=Field(default=None,min_length=1,max_length=160)

    video_plan_id:str|None=Field(default=None,min_length=1,max_length=160)
    video_approval_id:str|None=Field(default=None,min_length=1,max_length=160)
    chat_id:str|None=Field(default=None,min_length=1,max_length=160)
    chat_turn_id:str|None=Field(default=None,min_length=1,max_length=160)

class JobCreate(StrictModel):
    quote_id: str

class VideoPromptAnalysis(StrictModel):
    prompt:str=Field(max_length=32000)
    has_reference:bool=Field(default=False,strict=True)
    has_master:bool=Field(default=False,strict=True)

class UploadCreate(StrictModel):
    project_id:str
    filename:str=Field(min_length=1,max_length=240)
    mime_type:str
    size_bytes:int=Field(strict=True,gt=0,le=assets.MAX_UPLOAD)
    sha256:str=Field(pattern=r"^[0-9a-f]{64}$")
    multipart:bool=False

class UploadPartCompletion(StrictModel):
    part_number:int=Field(strict=True,ge=1,le=10000)
    etag:str=Field(min_length=1,max_length=128)

class UploadComplete(StrictModel):
    sha256:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')
    parts:list[UploadPartCompletion]|None=Field(default=None,max_length=10000)

class PurchaseVerify(StrictModel):
    channel:str
    transaction_id:str
    product_id:str
    receipt:str=Field(min_length=1,max_length=100000)

class CheckoutCreate(StrictModel):
    product_id:str
    channel:Literal['fixture','stripe']='fixture'

class OIDCExchange(StrictModel):
    code:str=Field(min_length=1,max_length=8192)
    code_verifier:str
    nonce:str
    redirect_uri:str
    client_id:str

@asynccontextmanager
async def lifespan(app):
    config.assert_profile()
    from . import safety
    from .worker import resolve_quarantined
    safety.set_resolution_handler(resolve_quarantined)
    migrate()
    if config.PROFILE=="cpu-dev": seed()
    if object_store.enabled():object_store.S3Store().ensure_bucket()
    if config.PROFILE!='cpu-dev':
        from .operations import readiness
        if not readiness()['ready']:raise RuntimeError('The deployment has unmet private readiness gates')
    yield

app=FastAPI(title="Tulshe",version="0.1.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=[config.WEB_ORIGIN,"http://127.0.0.1:5173"],allow_credentials=True,allow_methods=["GET","POST","PUT","PATCH","DELETE"],allow_headers=["Authorization","Content-Type","X-Workspace-ID","X-CSRF-Token","Idempotency-Key","Last-Event-ID"])
app.add_middleware(TelemetryMiddleware)

@app.middleware("http")
async def privacy_headers(request,call_next):
    response=await call_next(request)
    response.headers["Cache-Control"]="private, no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    return response

@app.exception_handler(HTTPException)
async def http_error(request,exc):
    error=exc.detail if isinstance(exc.detail,dict) else {"code":"request_failed","message":str(exc.detail)}
    return JSONResponse({"error":error},status_code=exc.status_code,headers=exc.headers)

@app.exception_handler(RequestValidationError)
async def validation_error(request,exc):
    return JSONResponse({"error":{"code":"invalid_request","message":"Some request fields are invalid.","details":{"fields":[".".join(map(str,e["loc"])) for e in exc.errors()]}}},status_code=422)

@app.get("/healthz")
def health():
    with transaction() as conn: conn.execute("SELECT 1")
    return {"status":"ok","profile":config.PROFILE,"version":"0.1.0"}

@app.post("/v1/auth/dev-session")
def dev_session(body:DevSession,response:Response):
    if config.PROFILE!="cpu-dev": fail(404,"not_found","Endpoint unavailable.")
    with transaction() as conn: result=identity.create_session(conn,body.user_id)
    response.set_cookie("tulshe_session",result["token"],httponly=True,samesite="lax",secure=False,max_age=43200)
    return result

@app.post("/v1/auth/oidc/exchange")
def oidc_exchange(body:OIDCExchange,response:Response):
    provider=oidc.configured()
    try:claims=provider.exchange(body.model_dump())
    finally:provider.http.close()
    with transaction() as conn:result=oidc.bind_identity(conn,claims,body.code)
    # Native exchange returns a bearer session. Browser cookies are established
    # only by the server-owned state/nonce flow below, preventing login CSRF.
    return result

@app.get("/v1/auth/oidc/start")
def oidc_start(request:Request,return_to:str="/",purpose:Literal['sign_in','step_up','link']='sign_in'):
    import base64,os
    from urllib.parse import urlencode,urlsplit
    provider=oidc.configured()
    client=os.getenv("OIDC_WEB_CLIENT_ID","");redirect=os.getenv("OIDC_WEB_REDIRECT_URI","")
    endpoint=os.getenv("OIDC_AUTHORIZATION_ENDPOINT","")
    part=urlsplit(endpoint)
    if client not in provider.clients or redirect not in provider.clients[client] or part.scheme!="https" or part.hostname!=urlsplit(provider.issuer).hostname:
        provider.http.close();fail(503,"identity_not_configured","Browser sign-in is awaiting registered issuer and callback settings.")
    provider.http.close()
    if not return_to.startswith("/") or return_to.startswith("//") or "\\" in return_to or urlsplit(return_to).netloc:fail(422,"invalid_return_route","Choose a route inside the app.")
    state=secrets.token_urlsafe(32);nonce=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(48)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    try:
        with transaction() as conn:
            session=identity.authenticate(conn,request) if purpose in {'step_up','link'} else None
            if purpose=='link':
                from .teams import require_stepup
                require_stepup(conn,session)
            conn.execute("INSERT INTO oidc_flows(state_hash,nonce,verifier,return_to,expires_at,purpose,session_hash) VALUES(%s,%s,%s,%s,%s,%s,%s)",(identity.token_hash(state),nonce,verifier,return_to,now()+timedelta(minutes=5),purpose,session['token_hash'] if session else None))
    except HTTPException as exc:
        code=exc.detail.get('code') if isinstance(exc.detail,dict) else None
        if code not in {'step_up_required','unauthenticated'}:raise
        response=RedirectResponse(config.WEB_ORIGIN+'/?auth_error='+code)
        response.delete_cookie('tulshe_oidc_state')
        return response
    params={"response_type":"code","client_id":client,"redirect_uri":redirect,"scope":"openid profile email","state":state,"nonce":nonce,"code_challenge":challenge,"code_challenge_method":"S256"}
    if purpose=='step_up':params.update(prompt='login',max_age='0',acr_values=os.getenv('OIDC_STEP_UP_ACR','urn:mace:incommon:iap:silver'))
    if purpose=='link':params.update(prompt='login',max_age='0')
    response=RedirectResponse(endpoint+"?"+urlencode(params))
    response.set_cookie("tulshe_oidc_state",state,httponly=True,samesite="lax",secure=config.PROFILE!="cpu-dev",max_age=300)
    return response

@app.get('/v1/auth/oidc/step-up/start')
def web_stepup_start(request:Request,return_to:str='/#/account'):
    return oidc_start(request,return_to,'step_up')

@app.get("/v1/auth/oidc/callback")
def oidc_callback(request:Request,state:str,code:str|None=None,error:str|None=None):
    import os
    if not secrets.compare_digest(state,request.cookies.get("tulshe_oidc_state","")):fail(401,"invalid_oidc_state","Restart sign-in from the app.")
    with transaction() as conn:
        flow=conn.execute("SELECT * FROM oidc_flows WHERE state_hash=%s AND consumed=false AND expires_at>now() FOR UPDATE",(identity.token_hash(state),)).fetchone()
        if not flow:fail(401,"invalid_oidc_state","This sign-in expired or was already used. Start again.")
        conn.execute("UPDATE oidc_flows SET consumed=true WHERE state_hash=%s",(identity.token_hash(state),))
    if error is not None or not code:
        response=RedirectResponse(config.WEB_ORIGIN+'/?auth_error=sign_in_interrupted')
        response.delete_cookie('tulshe_oidc_state')
        return response
    try:
        provider=oidc.configured()
        try:claims=provider.exchange({"client_id":os.getenv("OIDC_WEB_CLIENT_ID",""),"redirect_uri":os.getenv("OIDC_WEB_REDIRECT_URI",""),"code":code,"code_verifier":flow["verifier"],"nonce":flow["nonce"]})
        finally:provider.http.close()
        with transaction() as conn:
            if flow['purpose'] in {'step_up','link'}:
                current=identity.authenticate(conn,request)
                if current['token_hash']!=flow['session_hash']:fail(403,'session_changed','Restart identity verification from your current session.')
                if flow['purpose']=='step_up':
                    from .teams import record_oidc_stepup
                    record_oidc_stepup(conn,current,claims,code)
                else:
                    from .teams import require_stepup
                    require_stepup(conn,current)
                    oidc.bind_identity(conn,claims,code,current['user_id'])
                result=None
            else:result=oidc.bind_identity(conn,claims,code)
    except HTTPException as exc:
        known={'strong_authentication_required','identity_mismatch','session_changed','step_up_required','identity_link_required','identity_link_conflict','verified_email_required','account_deleted','invalid_identity_token','oidc_exchange_failed','identity_unavailable'}
        error_code=exc.detail.get('code') if isinstance(exc.detail,dict) else None
        if error_code not in known:raise
        response=RedirectResponse(config.WEB_ORIGIN+'/?auth_error='+error_code)
        response.delete_cookie('tulshe_oidc_state')
        return response
    response=RedirectResponse(config.WEB_ORIGIN+flow["return_to"])
    if result:response.set_cookie("tulshe_session",result["token"],httponly=True,samesite="lax",secure=config.PROFILE!="cpu-dev",max_age=43200)
    response.delete_cookie("tulshe_oidc_state")
    return response

@app.post("/v1/auth/oidc/link")
def oidc_link(body:OIDCExchange,request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        if (now()-user["auth_time"]).total_seconds()>300:fail(403,"reauthentication_required","Sign in again before linking an identity.")
        from .teams import require_stepup
        require_stepup(conn,user)
    provider=oidc.configured()
    try:claims=provider.exchange(body.model_dump())
    finally:provider.http.close()
    with transaction() as conn:
        current=identity.authenticate(conn,request)
        oidc.bind_identity(conn,claims,body.code,current["user_id"])
    return {"linked":True}

@app.get("/v1/me")
def me(request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        return {"user":{"id":user["user_id"],"email":user["email"],"name":user["name"],"is_staff":user['is_staff']},"csrf_token":user["csrf_token"],"workspaces":identity.workspaces(conn,user["user_id"])}

@app.get("/v1/workspaces")
def workspace_list(request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        return {"items":identity.workspaces(conn,user["user_id"]),"next_cursor":None}

@app.post("/v1/workspaces",status_code=201)
def create_workspace(body:ProjectCreate,request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        subject=conn.execute("SELECT allowance_issued FROM users WHERE id=%s FOR UPDATE",(user["user_id"],)).fetchone()
        ident=uid("workspace")
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'free')",(ident,body.name.strip()))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(ident,user["user_id"]))
        # One promotional grant per verified identity, serialized across all its workspaces.
        if not subject["allowance_issued"]:
            billing.grant(conn,ident,"allowance",100,f"onboarding:{user['user_id']}",now()+timedelta(days=30))
            conn.execute("UPDATE users SET allowance_issued=true WHERE id=%s",(user["user_id"],))
        audit(conn,ident,user["user_id"],"workspace.created",ident)
        return {"id":ident,"name":body.name.strip(),"plan":"free","role":"owner"}

@app.post("/v1/auth/logout")
def logout(request:Request,response:Response):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        conn.execute("UPDATE sessions SET revoked_at=now() WHERE token_hash=%s",(user["token_hash"],))
        from .notifications import service as notification_service
        notification_service().store.revoke_session(conn,user['token_hash'])
        audit(conn,None,user["user_id"],"session.revoked")
    response.delete_cookie("tulshe_session")
    return {"signed_out":True}

@app.post("/v1/auth/refresh")
def refresh(request:Request,response:Response):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        conn.execute("SELECT token_hash FROM sessions WHERE token_hash=%s FOR UPDATE",(user["token_hash"],))
        current=conn.execute("SELECT revoked_at FROM sessions WHERE token_hash=%s",(user["token_hash"],)).fetchone()
        if current["revoked_at"]: fail(401,"session_replayed","This session was already rotated.")
        conn.execute("UPDATE sessions SET revoked_at=now() WHERE token_hash=%s",(user["token_hash"],))
        from .notifications import service as notification_service
        notification_service().store.revoke_session(conn,user['token_hash'])
        result=identity.create_session(conn,user["user_id"],auth_time=user['auth_time'],amr=user['amr'])
    response.set_cookie("tulshe_session",result["token"],httponly=True,samesite="lax",secure=config.PROFILE!="cpu-dev",max_age=43200)
    return result

@app.get("/v1/capabilities")
def catalog(request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        from .operations import filter_capabilities
        from .model_preparation import decorate
        result=apply_workspace_retention(decorate(conn,workspace,filter_capabilities(conn,capabilities(workspace["plan"],workspace_id=workspace['id']))),workspace.get('retention_days'))
        result['chat']={'enabled':True,'version':'chat-v1'}
        return result

@app.get("/v1/projects")
def projects_list(request:Request,cursor:str|None=None,limit:int=Query(30,ge=1,le=100),include_archived:bool=False):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        rows=conn.execute("SELECT * FROM projects WHERE workspace_id=%s AND archived=false AND (%s=true OR is_archived=false) AND (%s::text IS NULL OR id>%s) ORDER BY id LIMIT %s",(workspace["id"],include_archived,cursor,cursor,limit+1)).fetchall()
        return {"items":rows[:limit],"next_cursor":rows[limit-1]["id"] if len(rows)>limit else None}

@app.post("/v1/projects",status_code=201)
def project_create(body:ProjectCreate,request:Request):
    if not body.name.strip(): fail(422,"invalid_name","Enter a project name.")
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        ident=uid("project")
        row=conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,%s) RETURNING *",(ident,workspace["id"],body.name.strip())).fetchone()
        conn.execute("INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,1,%s)",(ident,jsonb({"name":row["name"],'timeline':row['timeline'],'is_archived':row['is_archived']})))
        audit(conn,workspace["id"],user["user_id"],"project.created",ident)
        return row

@app.get("/v1/projects/{ident}")
def project_get(ident:str,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        return jobs.project(conn,workspace["id"],ident)

@app.patch("/v1/projects/{ident}")
def project_edit(ident:str,body:ProjectCreate,request:Request):
    if not body.name.strip():fail(422,'invalid_name','Enter a project name.')
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request,write=True)
        jobs.project(conn,workspace["id"],ident)
        row=conn.execute("UPDATE projects SET name=%s,revision=revision+1,updated_at=now() WHERE id=%s RETURNING *",(body.name.strip(),ident)).fetchone()
        conn.execute("INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,%s,%s)",(ident,row["revision"],jsonb({"name":row["name"],'timeline':row['timeline'],'is_archived':row['is_archived']})))
        return row

@app.get("/v1/projects/{ident}/history")
def project_history(ident:str,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        jobs.project(conn,workspace["id"],ident)
        return {"items":conn.execute("SELECT * FROM project_history WHERE project_id=%s ORDER BY revision DESC",(ident,)).fetchall(),"next_cursor":None}

@app.delete("/v1/projects/{ident}")
def project_delete(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
        jobs.project(conn,workspace["id"],ident)
        from .cache_lifecycle import enqueue as invalidate_cache
        invalidate_cache(conn,workspace['id'],event_key='cache:project:'+ident,reason='project_deleted')
        for asset in conn.execute('SELECT id FROM assets WHERE project_id=%s AND workspace_id=%s',(ident,workspace['id'])).fetchall():
            assets.tombstone(conn,workspace['id'],asset['id'])
        for job in conn.execute("SELECT id FROM jobs WHERE project_id=%s AND state NOT IN ('completed','partial','failed','cancelled')",(ident,)).fetchall():
            jobs.terminal(conn,workspace["id"],job["id"],"cancelled")
        conn.execute("UPDATE projects SET archived=true,updated_at=now() WHERE id=%s",(ident,))
        audit(conn,workspace["id"],user["user_id"],"project.deleted",ident)
        return {"deleted":True}

@app.post("/v1/quotes",status_code=201)
def create_quote(body:QuoteCreate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        raw=body.model_dump(exclude_none=True)
        for ident in set([*raw['input'].get('asset_ids',[]),*(raw['input'].get(k)for k in ('reference_asset_id','master_asset_id')if raw['input'].get(k))]):_chat_asset(conn,user,workspace['id'],ident)
        if raw.get('parent_job_id'):_chat_job(conn,user,workspace['id'],raw['parent_job_id'])
        try:return jobs.quote(conn,workspace,user,raw)
        except jobs.SafetyInputDenied as error:return error.response()

@app.post('/v1/video-prompts/analyze')
def analyze_video_prompt(body:VideoPromptAnalysis,request:Request):
    # No plan refresh, source lookup, preparation, moderation or quote mutation.
    # Source booleans are advisory; accepted source authority is checked later.
    from .video_prompt_guidance import analyze_video_prompt as analyze
    with transaction() as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        identity.authenticate(conn,request)
        try:return analyze(body.prompt,has_reference=body.has_reference,has_master=body.has_master)
        except ValueError:fail(422,'invalid_input','Enter a valid UTF-8 video prompt.')

@app.post("/v1/jobs",status_code=202)
def create_job(body:JobCreate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        try:return jobs.admit(conn,workspace,user,body.quote_id,request.headers.get("idempotency-key"))
        except jobs.SafetyInputDenied as error:return error.response()

def _chat_job(conn,user,workspace_id,ident,lock=False):
    from .chat_access import assert_job
    return assert_job(conn,workspace_id,user['user_id'],jobs.get_job(conn,workspace_id,ident,lock))

def _chat_asset(conn,user,workspace_id,ident):
    from .chat_access import assert_asset
    assert_asset(conn,workspace_id,user['user_id'],ident)
    return assets.get_asset(conn,workspace_id,ident)

@app.get("/v1/jobs")
def list_jobs(request:Request,project_id:str|None=None,cursor:str|None=None,limit:int=Query(30,ge=1,le=100)):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        from .chat_access import visible_job_sql
        rows=conn.execute("SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id AND p.workspace_id=j.workspace_id WHERE j.workspace_id=%s AND p.archived=false AND "+visible_job_sql('j')+" AND COALESCE(j.payload->>'internal_purpose','')<>'model_lab' AND NOT EXISTS (SELECT 1 FROM video_prompt_plan_stages vps WHERE vps.job_id=j.id) AND (%s::text IS NULL OR j.project_id=%s) AND (%s::text IS NULL OR j.id>%s) ORDER BY j.id LIMIT %s",(workspace["id"],user['user_id'],project_id,project_id,cursor,cursor,limit+1)).fetchall()
        return {"items":[jobs.public_job(j,conn=conn) for j in rows[:limit]],"next_cursor":rows[limit-1]["id"] if len(rows)>limit else None}

@app.get("/v1/jobs/{ident}")
def job_get(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        return jobs.public_job(_chat_job(conn,user,workspace["id"],ident),conn=conn)

@app.get('/v1/jobs/{ident}/draft')
def job_input_draft(ident:str,request:Request,response:Response):
    response.headers['Cache-Control']='no-store'
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        _chat_job(conn,user,workspace['id'],ident)
        return jobs.input_draft(conn,workspace['id'],ident)

@app.post("/v1/jobs/{ident}/cancel")
def job_cancel(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(workspace["id"],))
        job=_chat_job(conn,user,workspace["id"],ident,True)
        if job["state"] in config.TERMINAL:return jobs.public_job(job,conn=conn)
        conn.execute("UPDATE jobs SET cancel_requested=true WHERE id=%s",(ident,))
        if job["reconciling"]:
            jobs.emit(conn,ident,"state",{"cancel_requested":True,"reconciling":True})
            return jobs.public_job(_chat_job(conn,user,workspace["id"],ident),conn=conn)
        return jobs.terminal(conn,workspace["id"],ident,"cancelled")

@app.post("/v1/jobs/{ident}/stop")
def job_stop(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(workspace["id"],))
        job=_chat_job(conn,user,workspace["id"],ident,True)
        if job["payload"]["mode"]!="text": fail(422,"unsupported_action","Stop is only available for text streams.")
        if job["state"] in config.TERMINAL:return jobs.public_job(job,conn=conn)
        if job['payload']['route']=='trained-private-smollm-cpu':
            from .private_adapter import publishable
            if not publishable(conn,job):return jobs.public_job(jobs.internal_job(conn,workspace['id'],ident),conn=conn)
        native=job['payload']['route'] in {'native-vllm-text','native-sglang-text','native-dedicated-text','trained-smollm-cpu','trained-private-smollm-cpu','native-sglang-text-64k-bf16'}
        charged=max(1,min(job["max_credits"],len(job["output_text"])*job["max_credits"]//400)) if job["output_text"] and not native else 0
        return jobs.terminal(conn,workspace["id"],ident,"partial" if job["output_text"] else "cancelled",charged,{"text":job["output_text"],"provenance":{"synthetic":not native,'environment_profile':job['payload']['environment_profile'],'model_id':job['payload']['model_id'],'release_id':job['payload']['release_id']}})

@app.get("/v1/jobs/{ident}/events")
def events(ident:str,request:Request,follow:bool=True):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        job=_chat_job(conn,user,workspace["id"],ident)
        from .chat_jobs import assert_context
        assert_context(conn,job['payload'])
        from .retention import expired
        if job['payload'].get('content_removed') or expired(job):fail(410,'job_content_expired','Hosted job content has expired. Charge history remains available.')
        from .document_lifecycle import assert_live as assert_document_live
        assert_document_live(conn,job['payload'])
        from .operations import assert_route
        assert_route(conn,job['payload'],accepted=True)
        cursor=request.headers.get("last-event-id",f"{ident}:0")
        try:
            prefix,seq=cursor.rsplit(":",1)
            after=int(seq)
        except (ValueError,AttributeError): fail(400,"invalid_cursor","Use the last server event ID or reload the job snapshot.")
        if prefix!=ident or after<0: fail(400,"invalid_cursor","This cursor does not belong to the job.")
        if after>job["event_cursor"] or after<max(0,job["event_cursor"]-1000): fail(410,"replay_gap","Reload the job snapshot and resume at its event cursor.")
    async def stream():
        nonlocal after
        heartbeat=0
        for _ in range(120 if follow else 1):
            if await request.is_disconnected():return
            with transaction() as conn:
                current_user,current_ws=identity.scoped(conn,request)
                current=_chat_job(conn,current_user,current_ws["id"],ident)
                from .chat_jobs import context_live
                if not context_live(conn,current['payload']):return
                from .document_lifecycle import live as documents_live
                if not documents_live(conn,current['payload']):return
                from .operations import control
                from .rights import withdrawn
                if withdrawn(conn,current['payload']) or control(conn,current['payload'],accepted=True) or current['payload'].get('content_removed') or expired(current):return
                rows=conn.execute("SELECT * FROM job_events WHERE job_id=%s AND sequence>%s ORDER BY sequence LIMIT 1000",(ident,after)).fetchall()
            for row in rows:
                after=row["sequence"]
                if row['type'] in {'token','result'} and not jobs.text_events_allowed(current):continue
                if row['type']=='activity':
                    from . import activity
                    if not activity.visible(current) or not activity.valid_event(row):continue
                payload={"id":f"{ident}:{after}","job_id":ident,"sequence":after,"type":row["type"],"data":row["data"],"created_at":row["created_at"].isoformat()}
                yield f"id: {ident}:{after}\nevent: {row['type']}\ndata: {json.dumps(payload)}\n\n"
            if current["state"] in config.TERMINAL or not follow:return
            heartbeat+=1
            if heartbeat%10==0:yield ": heartbeat\n\n"
            await asyncio.sleep(.25)
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"X-Accel-Buffering":"no"})

@app.get("/v1/billing/credits")
def balance(request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        return billing.credits(conn,workspace["id"],workspace["plan"])

@app.get("/v1/billing/plans")
def plans(request:Request):
    with transaction() as conn: identity.scoped(conn,request)
    return {"price_version":config.PRICE_VERSION,"currency":"USD","plans":config.PLANS,"packs":[{"id":"pack_1000","amount_minor":1000,"credits":1000},{"id":"pack_3000","amount_minor":3000,"credits":3000}],"live_checkout_enabled":False}

@app.post("/v1/assets/uploads",status_code=201)
def upload_reserve(body:UploadCreate,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request,write=True)
        if body.multipart:
            from .multipart import reserve
            return reserve(conn,workspace,body.model_dump(),str(request.base_url).rstrip('/'))
        return assets.reserve_upload(conn,workspace,body.model_dump(),str(request.base_url).rstrip("/"))

@app.put("/v1/assets/{ident}/content")
async def upload_content(ident:str,request:Request,expires:int,token:str):
    assets.check_signature(ident,"upload",expires,token)
    with transaction() as conn:
        row=conn.execute("SELECT * FROM assets WHERE id=%s",(ident,)).fetchone()
        if not row or row["status"]!="uploading": fail(409,"upload_unavailable","This upload is no longer writable.")
        path=assets.path_for(row)
    if request.headers.get("content-type","").split(";")[0]!=row["mime_type"]: fail(422,"asset_type_mismatch","The upload type differs from its reservation.")
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(f"{ident}.{secrets.token_hex(8)}.upload")
    count=0
    try:
        with temp.open("xb") as output:
            async for chunk in request.stream():
                count+=len(chunk)
                if count>row["size_bytes"]:fail(413,"asset_size_limit","The uploaded content exceeds its reservation.")
                output.write(chunk)
        if count!=row["size_bytes"]: fail(422,"asset_size_mismatch","The upload was incomplete. Retry the reserved upload.")
        with transaction() as conn:
            locked=conn.execute("SELECT status FROM assets WHERE id=%s FOR UPDATE",(ident,)).fetchone()
            if locked["status"]!="uploading": fail(409,"upload_unavailable","This upload is no longer writable.")
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return {"uploaded":True,"size_bytes":count}

@app.post("/v1/assets/{ident}/complete")
def upload_complete(ident:str,request:Request,completion:UploadComplete|None=Body(default=None)):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request,write=True)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
        conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s FOR UPDATE",(ident,workspace["id"]))
        row=assets.get_asset(conn,workspace["id"],ident)
        if completion and completion.sha256 and completion.sha256!=row['checksum']:fail(422,'checksum_conflict','Completion checksum differs from the reserved object.')
        if row["status"] in {"ready","rejected"}:return assets.public_asset(row)
        if row['status']=='scanning' and row['metadata'].get('safety_case_id'):return assets.public_asset(row)
        from .multipart import complete as complete_parts
        complete_parts(conn,row,[part.model_dump() for part in completion.parts] if completion and completion.parts is not None else None)
        conn.execute("UPDATE assets SET status='scanning' WHERE id=%s",(ident,))
        metadata={}
        try:
            if object_store.enabled():object_store.S3Store().materialize(row,assets.path_for(row))
            metadata=assets.validate_content(row,assets.path_for(row))
            from . import safety
            decision=safety.scan(row['checksum'],workspace_id=workspace['id'],phase='upload',artifact_path=assets.path_for(row),metadata={'sha256':row['checksum'],'size_bytes':row['size_bytes'],'mime_type':row['mime_type'],**metadata})
            decision=safety.record(conn,decision,workspace_id=workspace['id'],phase='upload',subject_digest=row['checksum'],asset_id=ident)
            metadata.update(safety=decision.public(),safety_case_id=decision.case_id)
            if decision.status=='block':raise ValueError('Upload safety validation failed')
            row['metadata']={**row['metadata'],**metadata}
            _,sealed,metadata=assets.persist_validated(row,assets.path_for(row))
            row['object_key']=sealed
            conn.execute('UPDATE assets SET object_key=%s WHERE id=%s',(sealed,ident))
            state='ready' if decision.status=='allow' else 'scanning'
        except (ValueError,UnicodeError,FileNotFoundError,RuntimeError,Exception) as exc:
            # Diagnostic bodies and decoder stderr never leave the quarantine boundary.
            metadata={**metadata,"rejection_reason":"The file failed integrity, format or safety validation.",'rejected_at':now().isoformat()}
            state="rejected"
        conn.execute("UPDATE assets SET status=%s,metadata=%s WHERE id=%s",(state,jsonb({**row['metadata'],**metadata}),ident))
        return assets.public_asset(assets.get_asset(conn,workspace["id"],ident))

@app.post('/v1/assets/{ident}/reference-copy')
def asset_reference_copy(ident:str,request:Request):
    from .reference_copy import create
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        return create(conn,user,workspace,ident)

@app.post('/v1/assets/{ident}/image-reference-copy')
def asset_image_reference_copy(ident:str,request:Request):
    from .reference_copy import create, IMAGE_POLICY
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        return create(conn,user,workspace,ident,policy=IMAGE_POLICY)

@app.get('/v1/assets/uploads')
def asset_pending_uploads(request:Request):
    from .multipart import pending_uploads
    return pending_uploads(request)

@app.get("/v1/assets/{ident}")
def asset_get(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        return assets.public_asset(_chat_asset(conn,user,workspace["id"],ident))

@app.get("/v1/assets/{ident}/download")
def asset_download(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        _chat_asset(conn,user,workspace["id"],ident)
        return assets.download(conn,workspace["id"],ident,str(request.base_url).rstrip("/"),user=user)

@app.get('/v1/artifact-signing-key')
def artifact_signing_key():
    from .artifact_signing import public_key
    return {'keys':[public_key()]}

@app.get('/v1/assets/{ident}/manifest')
def artifact_manifest(ident:str,request:Request):
    from .artifact_signing import manifest
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        row=_chat_asset(conn,user,workspace['id'],ident)
        if row['status']!='ready':fail(409,'asset_not_ready','A manifest is available after artifact validation.')
        return manifest(row)

@app.get("/v1/assets/{ident}/download-content")
def download_content(ident:str,expires:int,token:str,sid:str=Query(min_length=64,max_length=64,pattern=r'^[0-9a-f]{64}$')):
    assets.check_signature(ident,'download:'+sid,expires,token)
    with transaction() as conn:
        row=conn.execute("SELECT * FROM assets WHERE id=%s AND status='ready' AND expires_at>now()",(ident,)).fetchone()
        if not row:fail(404,"not_found","Asset is unavailable.")
        signed=conn.execute('SELECT s.user_id FROM sessions s JOIN memberships m ON m.user_id=s.user_id JOIN users u ON u.id=s.user_id WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now() AND m.workspace_id=%s AND u.deleted_at IS NULL',(sid,row['workspace_id'])).fetchone()
        if not signed:fail(403,'asset_link_revoked','This download permission was revoked. Request a fresh authorized link.')
        from .chat_access import assert_asset
        assert_asset(conn,row['workspace_id'],signed['user_id'],row)
        assets.assert_safe(conn,row)
    from starlette.background import BackgroundTask
    context=assets.plaintext(row)
    try:path=context.__enter__()
    except (ValueError,OSError):fail(404,'not_found','Asset content is unavailable or failed integrity verification.')
    try:return FileResponse(path,media_type=row['mime_type'],filename=row['filename'],background=BackgroundTask(context.__exit__,None,None,None))
    except BaseException:context.__exit__(None,None,None);raise

@app.delete("/v1/assets/{ident}")
def asset_delete(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace['id'],))
        row=_chat_asset(conn,user,workspace["id"],ident)
        removed=assets.tombstone(conn,workspace['id'],ident)
        audit(conn,workspace["id"],user["user_id"],"asset.deleted",ident,{'assets_revoked':len(removed)})
    assets.path_for(row).unlink(missing_ok=True)
    if object_store.enabled():object_store.S3Store().delete(row["object_key"])
    return {"deleted":True}

@app.post("/v1/billing/checkout")
def checkout(body:CheckoutCreate,request:Request):
    if body.channel=='stripe':
        from .commerce import checkout_durable
        return checkout_durable(request,body.product_id,request.headers.get('idempotency-key'))
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,billing=True)
        return purchases.checkout(conn,workspace,user,body.product_id)

@app.post("/v1/purchases/verify")
def purchase_verify(body:PurchaseVerify,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,billing=True)
        return purchases.verify(conn,workspace,user,body.model_dump())

@app.get("/v1/purchases")
def purchase_list(request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,billing=True)
        rows=conn.execute("SELECT * FROM purchases WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100",(workspace["id"],)).fetchall()
        return {"items":[purchases.public_purchase(row) for row in rows],"next_cursor":None}

@app.post("/webhooks/fixture")
@app.post("/v1/webhooks/fixture")
async def fixture_webhook(request:Request):
    from .request_body import read_body
    raw=await read_body(request,max_bytes=100000,oversize_code="invalid_event",oversize_message="Webhook is too large.")
    event=purchases.authenticate_webhook(raw,request.headers.get("x-fixture-signature",""))
    with transaction() as conn:return purchases.reduce_event(conn,event)

@app.post("/v1/reports",status_code=201)
def report_output(body:dict,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        ident=body.get("resource_id","")
        if conn.execute('SELECT 1 FROM jobs WHERE id=%s AND workspace_id=%s',(ident,workspace['id'])).fetchone():_chat_job(conn,user,workspace['id'],ident)
        else:_chat_asset(conn,user,workspace['id'],ident)
        reason=body.get("reason","")
        if not isinstance(reason,str) or not 1<=len(reason)<=2000:fail(422,"invalid_report","Describe the issue in up to 2,000 characters.")
        report_id=uid("report")
        conn.execute("INSERT INTO policy_reports(id,workspace_id,user_id,resource_id,reason) VALUES(%s,%s,%s,%s,%s)",(report_id,workspace["id"],user["user_id"],ident,reason))
        return {"id":report_id,"status":"received"}

@app.get("/v1/account/export/archive")
def account_export_archive(request:Request,workspace_id:str|None=None,project_id:str|None=None):
    from .data_export import prepare
    from starlette.background import BackgroundTask
    import shutil
    path,directory=prepare(request,workspace_id=workspace_id,project_id=project_id)
    return FileResponse(path,media_type='application/zip',filename='tulshe-account.zip',background=BackgroundTask(shutil.rmtree,directory,ignore_errors=True),headers={'Cache-Control':'no-store'})

@app.get("/v1/account/export")
def account_export(request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        from .teams import require_stepup
        require_stepup(conn,user)
        from .data_export import snapshot
        content,_=snapshot(conn,user)
        audit(conn,None,user['user_id'],'account.exported')
        return {**content,'archive_url':str(request.base_url).rstrip('/')+'/v1/account/export/archive','archive_limits':{'max_bytes':536870912,'max_entries_per_section':1000,'deadline_seconds':120,'storage':'memory-backed; removed after response or bounded crash cleanup'}}

@app.delete("/v1/account")
def account_delete(request:Request):
    with transaction() as conn:
        user=identity.authenticate(conn,request)
        from .teams import require_stepup
        require_stepup(conn,user)
        conn.execute('SELECT id FROM workspaces WHERE id IN (SELECT workspace_id FROM memberships WHERE user_id=%s UNION SELECT workspace_id FROM chat_sessions WHERE user_id=%s) ORDER BY id FOR UPDATE',(user['user_id'],user['user_id'])).fetchall()
        for workspace in sorted(identity.workspaces(conn,user["user_id"]),key=lambda value:value['id']):
            if workspace["role"]=="owner":
                conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(workspace["id"],))
                counts=conn.execute("SELECT count(*) members,count(*) FILTER (WHERE role='owner') owners FROM memberships WHERE workspace_id=%s",(workspace['id'],)).fetchone()
                if counts['owners']>1:continue
                if counts['members']>1:fail(409,'ownership_transfer_required','Assign another workspace owner or remove its other members before deleting your account.')
                for job in conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND state NOT IN ('completed','partial','failed','cancelled')",(workspace["id"],)).fetchall():jobs.terminal(conn,workspace["id"],job["id"],"cancelled")
                from .rights import enqueue_asset
                affected=conn.execute("UPDATE assets SET status='deleted',metadata=metadata||jsonb_build_object('deleted_at',now()::text) WHERE workspace_id=%s RETURNING id",(workspace["id"],)).fetchall()
                enqueue_asset(conn,workspace['id'],[row['id'] for row in affected])
                conn.execute("UPDATE projects SET archived=true WHERE workspace_id=%s",(workspace["id"],))
        from .chats import erase_user
        erase_user(conn,user['user_id'])
        conn.execute("UPDATE users SET deleted_at=now(),email=%s,name='Deleted account' WHERE id=%s",(f"deleted-{uid('subject')}@example.invalid",user["user_id"]))
        conn.execute("UPDATE sessions SET revoked_at=now() WHERE user_id=%s",(user["user_id"],))
        from .notifications import service as notification_service
        notification_service().store.revoke_user(conn,user['user_id'])
        from .rights import enqueue_account
        enqueue_account(conn,user['user_id'])
        conn.execute("DELETE FROM memberships WHERE user_id=%s",(user["user_id"],))
        audit(conn,None,user["user_id"],"account.deleted",user["user_id"])
        return {"deleted":True,"cleanup_scheduled":True,"financial_records_retained":True}

# Versioned modules use the same session/tenant/transaction boundaries.
from services.push.routes import create_router as create_push_router
from .notifications import service as notification_service
app.include_router(create_push_router(notification_service(),identity.authenticate,transaction,fail))
from .teams import router as team_router
app.include_router(team_router)
from .multipart import router as multipart_router
app.include_router(multipart_router)
app.include_router(editing_router)
from .branching import router as branching_router
app.include_router(branching_router)
from .provider_reconciliation import router as provider_reconciliation_router
app.include_router(provider_reconciliation_router)
from .commerce import router as commerce_router
app.include_router(commerce_router)
from .operations import router as operations_router
app.include_router(operations_router)
from .admin import router as admin_router
app.include_router(admin_router)
from .asset_key_cutover_admin import router as asset_key_cutover_router
app.include_router(asset_key_cutover_router)
from . import safety
from .worker import resolve_quarantined
safety.set_resolution_handler(resolve_quarantined)
app.include_router(safety.router)
from observability.error_boundary import SafeErrorBoundary
app.add_middleware(SafeErrorBoundary)

from .model_preparation import router as model_preparation_router
app.include_router(model_preparation_router)

# Factual prompt planning is a separate, explicitly approved pre-generation flow.
from .video_planning_api import router as video_planning_router
app.include_router(video_planning_router)
from .chats_api import router as chats_router
app.include_router(chats_router)
from .model_lab_api import router as model_lab_router
app.include_router(model_lab_router)
