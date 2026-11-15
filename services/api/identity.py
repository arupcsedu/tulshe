import hashlib
import secrets
from datetime import timedelta
from fastapi import Request
from . import config
from .db import now, audit
from .errors import fail

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def workspaces(conn,user_id):
    return conn.execute("SELECT w.id,w.name,w.plan,m.role FROM workspaces w JOIN memberships m ON m.workspace_id=w.id WHERE m.user_id=%s ORDER BY w.id",(user_id,)).fetchall()

def authenticate(conn,request:Request):
    auth=request.headers.get("authorization","")
    bearer=auth.startswith("Bearer ")
    token=auth[7:] if bearer else request.cookies.get("tulshe_session","")
    row=conn.execute("SELECT s.*,u.email,u.name,u.is_staff FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now() AND u.deleted_at IS NULL",(token_hash(token),)).fetchone()
    if not row:
        fail(401,"unauthenticated","Sign in to continue.")
    if not bearer and request.method not in ("GET","HEAD","OPTIONS"):
        origin=request.headers.get("origin")
        if origin and origin not in {config.WEB_ORIGIN,"http://localhost:5173","http://127.0.0.1:5173"}:
            fail(403,"invalid_origin","Request origin is not allowed.")
        if not secrets.compare_digest(request.headers.get("x-csrf-token",""),row["csrf_token"]):
            fail(403,"csrf_failed","Refresh your session before retrying.")
    return row

def scoped(conn,request,write=False,billing=False):
    session=authenticate(conn,request)
    workspace=request.headers.get("x-workspace-id")
    if not workspace:
        fail(400,"workspace_required","Choose a workspace.")
    if write or billing:
        # Re-read identity and membership after a possibly blocked mutation lock.
        # A role/session snapshot taken before waiting must not authorize writes.
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,)).fetchone()
        session=authenticate(conn,request)
    row=conn.execute("SELECT w.*,m.role FROM workspaces w JOIN memberships m ON m.workspace_id=w.id WHERE w.id=%s AND m.user_id=%s",(workspace,session["user_id"])).fetchone()
    if not row:
        fail(404,"workspace_access_removed","Workspace access is unavailable. Choose another workspace.")
    from .purchases import refresh_plan
    row=refresh_plan(conn,row)
    if write and row["role"] not in {"owner","admin","editor"}:
        fail(403,"permission_denied","Your workspace role cannot create or change this resource.")
    if billing and row["role"] not in {"owner","admin","billing_manager"}:
        fail(403,"permission_denied","Billing access is required.")
    return session,row

def create_session(conn,user_id,*,auth_time=None,amr=None):
    user=conn.execute("SELECT id,email,name,is_staff FROM users WHERE id=%s AND deleted_at IS NULL",(user_id,)).fetchone()
    if not user:
        fail(401,"invalid_identity","The fixture identity is unavailable.")
    token=secrets.token_urlsafe(40)
    csrf=secrets.token_urlsafe(32)
    from .db import jsonb
    conn.execute("INSERT INTO sessions(token_hash,user_id,csrf_token,expires_at,auth_time,amr) VALUES(%s,%s,%s,%s,%s,%s)",(token_hash(token),user_id,csrf,now()+timedelta(hours=12),auth_time or now(),jsonb(amr or [])))
    audit(conn,None,user_id,"session.created")
    return {"user":user,"token":token,"csrf_token":csrf,"workspaces":workspaces(conn,user_id)}
