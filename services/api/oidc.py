"""Configured OIDC code+PKCE verification. No caller-selected issuer or endpoints."""
import base64
import hashlib
import os
import re
import secrets
from urllib.parse import urlencode,urlsplit
import httpx
import jwt
from .db import now,uid,audit
from .errors import fail
from . import config,identity

class OIDCAdapter:
    def __init__(self,*,issuer,token_endpoint,jwks_url,clients,client_secret=None,http=None):
        self.issuer=issuer;self.token_endpoint=token_endpoint;self.jwks_url=jwks_url;self.clients=clients;self.client_secret=client_secret
        allowed=set(os.getenv("OIDC_ENDPOINT_HOSTS",urlsplit(issuer).hostname or "").split(","))
        for url in (issuer,token_endpoint,jwks_url):
            part=urlsplit(url)
            if part.scheme!="https" or part.hostname not in allowed or part.username or part.password or part.fragment:raise ValueError("OIDC endpoints must use approved HTTPS hosts")
        import ssl
        ca=os.getenv('OIDC_CA_BUNDLE_FILE')
        self.http=http or httpx.Client(timeout=10,follow_redirects=False,trust_env=False,verify=ssl.create_default_context(cafile=ca) if ca else True)

    def exchange(self,body):
        client=body["client_id"];redirect=body["redirect_uri"]
        if client not in self.clients or redirect not in self.clients[client]:fail(422,"invalid_redirect","This client and callback are not registered.")
        if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}",body["code_verifier"]) or not 16<=len(body["nonce"])<=256:fail(422,"invalid_pkce","The sign-in verifier is invalid.")
        data={"grant_type":"authorization_code","client_id":client,"code":body["code"],"code_verifier":body["code_verifier"],"redirect_uri":redirect}
        if self.client_secret:data["client_secret"]=self.client_secret
        try:response=self.http.post(self.token_endpoint,data=data)
        except httpx.HTTPError:fail(503,"identity_unavailable","The identity provider is temporarily unavailable. Try again.")
        if response.status_code!=200:fail(401,"oidc_exchange_failed","Sign-in could not be completed. Try again.")
        try:
            tokens=response.json();encoded=tokens["id_token"];header=jwt.get_unverified_header(encoded)
            if header.get("alg") not in {"RS256","ES256"}:raise ValueError("Unsupported signing algorithm")
            try:jwks=self.http.get(self.jwks_url)
            except httpx.HTTPError:fail(503,"identity_unavailable","The identity provider keys are temporarily unavailable. Try again.")
            if jwks.status_code!=200:raise ValueError("Issuer keys unavailable")
            keys=[k for k in jwks.json()["keys"] if k.get("kid")==header.get("kid") and k.get("use","sig")=="sig"]
            if len(keys)!=1:raise ValueError("Unknown signing key")
            key=jwt.PyJWK.from_dict(keys[0],algorithm=header["alg"]).key
            claims=jwt.decode(encoded,key,algorithms=[header["alg"]],issuer=self.issuer,audience=client,options={"require":["exp","iat","iss","aud","sub","nonce"]})
            if not secrets.compare_digest(claims["nonce"],body["nonce"]):raise ValueError("Nonce mismatch")
            audiences=claims["aud"] if isinstance(claims["aud"],list) else [claims["aud"]]
            if (len(audiences)>1 or "azp" in claims) and claims.get("azp")!=client:raise ValueError("Authorized party mismatch")
            if "at_hash" in claims:
                expected=base64.urlsafe_b64encode(hashlib.sha256(tokens["access_token"].encode()).digest()[:16]).rstrip(b"=").decode()
                if not secrets.compare_digest(claims["at_hash"],expected):raise ValueError("Access-token hash mismatch")
            if not isinstance(claims["sub"],str) or not claims["sub"] or len(claims["sub"])>255:raise ValueError("Invalid subject")
        except (KeyError,TypeError,ValueError,jwt.PyJWTError):fail(401,"invalid_identity_token","The server could not verify the sign-in identity.")
        return claims

def configured():
    required=["OIDC_ISSUER","OIDC_TOKEN_ENDPOINT","OIDC_JWKS_URL","OIDC_CLIENTS_JSON"]
    if any(not os.getenv(key) for key in required):fail(503,"identity_not_configured","Live sign-in is awaiting an OIDC issuer and registered clients.")
    import json
    return OIDCAdapter(issuer=os.environ["OIDC_ISSUER"],token_endpoint=os.environ["OIDC_TOKEN_ENDPOINT"],jwks_url=os.environ["OIDC_JWKS_URL"],clients=json.loads(os.environ["OIDC_CLIENTS_JSON"]),client_secret=os.getenv("OIDC_CLIENT_SECRET"))

def bind_identity(conn,claims,code,link_user=None):
    from datetime import datetime,timezone
    timestamp=claims.get('auth_time',claims.get('iat'))
    auth_time=datetime.fromtimestamp(timestamp,tz=timezone.utc) if isinstance(timestamp,(int,float)) and not isinstance(timestamp,bool) and 0<timestamp<=now().timestamp()+60 else None
    # Missing authentication time cannot be promoted to a fresh strong-auth claim.
    if auth_time is None:auth_time=datetime.fromtimestamp(0,tz=timezone.utc)
    amr=claims.get('amr',[])
    if not isinstance(amr,list) or any(not isinstance(item,str) for item in amr):amr=[]
    if link_user:conn.execute('SELECT id FROM users WHERE id=%s FOR UPDATE',(link_user,))
    code_hash=hashlib.sha256(code.encode()).hexdigest()
    if not conn.execute("INSERT INTO oidc_code_uses(code_hash) VALUES(%s) ON CONFLICT DO NOTHING RETURNING code_hash",(code_hash,)).fetchone():fail(409,"authorization_code_replayed","Restart sign-in; this code was already used.")
    existing=conn.execute("SELECT e.user_id,u.deleted_at FROM external_identities e JOIN users u ON u.id=e.user_id WHERE e.issuer=%s AND e.subject=%s",(claims["iss"],claims["sub"])).fetchone()
    if existing:
        if existing["deleted_at"]:fail(401,"account_deleted","This account has been deleted.")
        if link_user and existing["user_id"]!=link_user:fail(409,"identity_link_conflict","This identity belongs to another account.")
        return {"linked":True} if link_user else identity.create_session(conn,existing["user_id"],auth_time=auth_time,amr=amr)
    user_id=link_user
    if not user_id:
        if claims.get("email_verified") is not True or not isinstance(claims.get("email"),str):fail(401,"verified_email_required","Verify your email address with the identity provider.")
        if conn.execute("SELECT id FROM users WHERE email=%s",(claims["email"],)).fetchone():fail(409,"identity_link_required","Sign in to the existing account and link this identity after reauthentication.")
        user_id=uid("user")
        from psycopg.errors import UniqueViolation
        try:
            with conn.transaction():conn.execute("INSERT INTO users(id,email,name) VALUES(%s,%s,%s)",(user_id,claims["email"],str(claims.get("name","Tulshe creator"))[:200]))
        except UniqueViolation:fail(409,'identity_link_required','Sign in to the existing account and link this identity after verification.')
    inserted=conn.execute("INSERT INTO external_identities(issuer,subject,user_id) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING user_id",(claims["iss"],claims["sub"],user_id)).fetchone()
    if not inserted:
        winner=conn.execute('SELECT user_id FROM external_identities WHERE issuer=%s AND subject=%s',(claims['iss'],claims['sub'])).fetchone()
        if winner['user_id']!=user_id:fail(409,'identity_link_conflict','This identity was linked to another account. Restart sign-in.')
    audit(conn,None,user_id,"identity.linked")
    return {"linked":True} if link_user else identity.create_session(conn,user_id,auth_time=auth_time,amr=amr)
