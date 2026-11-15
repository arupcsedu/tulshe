"""PostgreSQL repository. Caller owns each transaction, including job transitions."""
from __future__ import annotations
from datetime import timedelta
import secrets
import uuid
from .models import DeliveryTarget, JobNotice, PushError, Registration, digest, CONSENT_VERSION

class PostgresStore:
    def register(self, conn, request: Registration, user_id: str, session_hash: str, vault, instant):
        # Cross-module order agreed with account deletion and logout:
        # push-user advisory -> sorted workspaces -> user -> session -> memberships -> device/token.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 332))",(user_id,))
        workspaces=conn.execute("SELECT id FROM workspaces WHERE id=ANY(%s) ORDER BY id FOR SHARE",(list(request.workspace_ids),)).fetchall()
        if {row['id'] for row in workspaces}!=set(request.workspace_ids):raise PushError("workspace_access_removed","Choose authorized workspaces for notifications.",404)
        user=conn.execute("SELECT id FROM users WHERE id=%s AND deleted_at IS NULL FOR SHARE",(user_id,)).fetchone()
        if not user:raise PushError("unauthenticated","Sign in before registering notifications.",401)
        session=conn.execute("SELECT token_hash FROM sessions WHERE token_hash=%s AND user_id=%s AND revoked_at IS NULL AND expires_at>%s FOR SHARE",(session_hash,user_id,instant)).fetchone()
        if not session:raise PushError("unauthenticated","Sign in before registering notifications.",401)
        memberships=conn.execute("SELECT workspace_id FROM memberships WHERE user_id=%s AND workspace_id=ANY(%s) ORDER BY workspace_id FOR SHARE",(user_id,list(request.workspace_ids))).fetchall()
        if {row['workspace_id'] for row in memberships}!=set(request.workspace_ids):raise PushError("workspace_access_removed","Choose authorized workspaces for notifications.",404)
        # Serializes the first registration too; the UUID is not itself a secret.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 330))", (request.installation_id,))
        current = conn.execute("SELECT * FROM push_installations WHERE installation_id=%s FOR UPDATE", (request.installation_id,)).fetchone()
        request_digest = request.request_digest(user_id,session_hash)
        if current:
            if not secrets.compare_digest(current['device_secret_hash'],digest(request.device_secret)):
                raise PushError("installation_conflict", "This installation could not be verified.", 409)
            if request.client_revision < current['client_revision']:
                raise PushError("stale_push_intent", "A newer notification preference is already saved.", 409)
            if request.client_revision == current['client_revision']:
                if current['request_digest'] != request_digest or not current['enabled']:
                    raise PushError("stale_push_intent", "A newer notification preference is already saved.", 409)
                return self.public(current,request.workspace_ids)
        active=conn.execute("SELECT count(*) n FROM push_installations WHERE user_id=%s AND enabled AND installation_id<>%s",(user_id,request.installation_id)).fetchone()['n']
        if active>=20:raise PushError("push_device_limit","Remove an existing device before enabling another.",409)
        token_hash = digest(request.token)
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 331))",(request.platform+':'+request.app_id+':'+token_hash,))
        conflict = conn.execute("SELECT installation_id FROM push_installations WHERE platform=%s AND app_id=%s AND token_hash=%s AND enabled AND installation_id<>%s",(request.platform,request.app_id,token_hash,request.installation_id)).fetchone()
        if conflict: raise PushError("token_in_use", "This device token is already registered to another installation.", 409)
        revision = (current['token_revision'] if current else 0) + (1 if not current or current['token_hash'] != token_hash else 0)
        encrypted = vault.seal(request.token,request.installation_id+":"+request.platform+":"+request.app_id)
        if current and current['user_id'] != user_id:
            conn.execute("UPDATE push_deliveries SET status='cancelled',last_error='account_changed',lease_owner=NULL,lease_until=NULL WHERE installation_id=%s AND status IN ('pending','retry','leased')",(request.installation_id,))
        conn.execute("""INSERT INTO push_installations(installation_id,device_secret_hash,binding_id,revocation_secret_hash,client_revision,request_digest,user_id,session_hash,platform,app_id,encrypted_token,token_hash,token_revision,consent_version,enabled,token_expires_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s)
        ON CONFLICT(installation_id) DO UPDATE SET binding_id=excluded.binding_id,revocation_secret_hash=excluded.revocation_secret_hash,client_revision=excluded.client_revision,request_digest=excluded.request_digest,user_id=excluded.user_id,session_hash=excluded.session_hash,platform=excluded.platform,app_id=excluded.app_id,encrypted_token=excluded.encrypted_token,token_hash=excluded.token_hash,token_revision=excluded.token_revision,consent_version=excluded.consent_version,enabled=true,token_expires_at=excluded.token_expires_at,updated_at=now()""",
        (request.installation_id,digest(request.device_secret),request.binding_id,digest(request.revocation_secret),request.client_revision,request_digest,user_id,session_hash,request.platform,request.app_id,encrypted,token_hash,revision,request.consent_version,instant+timedelta(days=30)))
        conn.execute("DELETE FROM push_scopes WHERE installation_id=%s",(request.installation_id,))
        for workspace in request.workspace_ids:
            conn.execute("INSERT INTO push_scopes(installation_id,workspace_id) VALUES(%s,%s)",(request.installation_id,workspace))
        conn.execute("UPDATE push_deliveries SET status='cancelled',last_error='scope_revoked',lease_owner=NULL,lease_until=NULL WHERE installation_id=%s AND workspace_id<>ALL(%s) AND status IN ('pending','retry','leased')",(request.installation_id,list(request.workspace_ids)))
        return {"installation_id":request.installation_id,"binding_id":request.binding_id,"client_revision":request.client_revision,"token_revision":revision,"platform":request.platform,"enabled":True,"workspace_ids":list(request.workspace_ids)}

    def public(self,row,workspaces):
        return {"installation_id":str(row['installation_id']),"binding_id":str(row['binding_id']),"client_revision":row['client_revision'],"token_revision":row['token_revision'],"platform":row['platform'],"enabled":row['enabled'],"workspace_ids":list(workspaces)}

    def revoke_secret(self,conn,installation_id,binding_id,secret,revision,workspace_id=None):
        row=conn.execute("SELECT * FROM push_installations WHERE installation_id=%s FOR UPDATE",(installation_id,)).fetchone()
        if not row or str(row['binding_id'])!=binding_id or not secrets.compare_digest(row['revocation_secret_hash'],digest(secret)) or revision<=row['client_revision']: return
        if workspace_id:
            conn.execute("DELETE FROM push_scopes WHERE installation_id=%s AND workspace_id=%s",(installation_id,workspace_id))
            conn.execute("UPDATE push_installations SET client_revision=%s,updated_at=now() WHERE installation_id=%s",(revision,installation_id))
            conn.execute("UPDATE push_deliveries SET status='cancelled',last_error='scope_revoked',lease_owner=NULL,lease_until=NULL WHERE installation_id=%s AND workspace_id=%s AND status IN ('pending','retry','leased')",(installation_id,workspace_id))
        else:
            self._disable(conn,installation_id,'consent_revoked')
            conn.execute("UPDATE push_installations SET client_revision=%s WHERE installation_id=%s",(revision,installation_id))

    def revoke_owned(self,conn,installation_id,user_id):
        row=conn.execute("SELECT installation_id FROM push_installations WHERE installation_id=%s AND user_id=%s FOR UPDATE",(installation_id,user_id)).fetchone()
        if row: self._disable(conn,installation_id,'consent_revoked')

    def _disable(self,conn,installation_id,reason):
        conn.execute("UPDATE push_installations SET enabled=false,encrypted_token=NULL,token_hash=NULL,updated_at=now() WHERE installation_id=%s",(installation_id,))
        conn.execute("DELETE FROM push_scopes WHERE installation_id=%s",(installation_id,))
        conn.execute("UPDATE push_deliveries SET status='cancelled',last_error=%s,lease_owner=NULL,lease_until=NULL WHERE installation_id=%s AND status IN ('pending','retry','leased')",(reason,installation_id))

    def revoke_session(self,conn,session_hash):
        for row in conn.execute("SELECT installation_id FROM push_installations WHERE session_hash=%s ORDER BY installation_id FOR UPDATE",(session_hash,)).fetchall(): self._disable(conn,row['installation_id'],'session_revoked')

    def revoke_user(self,conn,user_id):
        for row in conn.execute("SELECT installation_id FROM push_installations WHERE user_id=%s ORDER BY installation_id FOR UPDATE",(user_id,)).fetchall(): self._disable(conn,row['installation_id'],'account_revoked')

    def enqueue(self,conn,notice:JobNotice,instant,ttl_seconds):
        rows=conn.execute("""SELECT i.installation_id FROM push_installations i JOIN push_scopes p USING(installation_id)
        JOIN sessions s ON s.token_hash=i.session_hash AND s.user_id=i.user_id
        JOIN memberships m ON m.user_id=i.user_id AND m.workspace_id=p.workspace_id
        JOIN users u ON u.id=i.user_id
        WHERE i.enabled AND i.consent_version=%s AND i.user_id=%s AND p.workspace_id=%s AND i.token_expires_at>%s
        AND s.revoked_at IS NULL AND s.expires_at>%s AND u.deleted_at IS NULL""",(CONSENT_VERSION,notice.user_id,notice.workspace_id,instant,instant)).fetchall()
        inserted=0
        for row in rows:
            saved=conn.execute("INSERT INTO push_deliveries(id,installation_id,user_id,workspace_id,job_id,sequence,state,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(installation_id,job_id,sequence) DO NOTHING RETURNING id",(str(uuid.uuid4()),row['installation_id'],notice.user_id,notice.workspace_id,notice.job_id,notice.sequence,notice.state,instant+timedelta(seconds=ttl_seconds))).fetchone()
            inserted+=int(saved is not None)
        return inserted

    def notice_from_job(self,conn,job_id,sequence,state):
        row=conn.execute("SELECT id,user_id,workspace_id,state FROM jobs WHERE id=%s",(job_id,)).fetchone()
        if not row or row['state']!=state:return None
        return JobNotice(row['id'],row['workspace_id'],row['user_id'],sequence,state)

    def claim(self,conn,owner,instant,lease_seconds):
        row=conn.execute("""SELECT * FROM push_deliveries WHERE expires_at>%s AND
          ((status IN ('pending','retry') AND available_at<=%s) OR(status='leased' AND lease_until<=%s))
          ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1""",(instant,instant,instant)).fetchone()
        if not row:return None
        conn.execute("UPDATE push_deliveries SET status='leased',lease_owner=%s,lease_until=%s,attempts=attempts+1 WHERE id=%s",(owner,instant+timedelta(seconds=lease_seconds),row['id']))
        row['attempts']+=1;row['lease_owner']=owner
        return self.target(conn,row,instant)

    def target(self,conn,row,instant):
        current=conn.execute("""SELECT i.* FROM push_installations i JOIN push_scopes p USING(installation_id)
          JOIN sessions s ON s.token_hash=i.session_hash AND s.user_id=i.user_id
          JOIN users u ON u.id=i.user_id JOIN memberships m ON m.user_id=i.user_id AND m.workspace_id=p.workspace_id
          JOIN jobs j ON j.id=%s AND j.user_id=i.user_id AND j.workspace_id=p.workspace_id
          JOIN projects project ON project.id=j.project_id
          WHERE i.installation_id=%s AND i.user_id=%s AND p.workspace_id=%s AND i.enabled AND i.consent_version=%s AND i.token_expires_at>%s
          AND s.revoked_at IS NULL AND s.expires_at>%s AND u.deleted_at IS NULL AND NOT project.archived AND j.state=%s""",(row['job_id'],row['installation_id'],row['user_id'],row['workspace_id'],CONSENT_VERSION,instant,instant,row['state'])).fetchone()
        if not current:
            conn.execute("UPDATE push_deliveries SET status='cancelled',last_error='access_or_state_changed',lease_owner=NULL,lease_until=NULL WHERE id=%s",(row['id'],));return None
        return DeliveryTarget(str(row['id']),str(current['installation_id']),str(current['binding_id']),current['token_revision'],current['platform'],current['app_id'],current['encrypted_token'],current['token_hash'],row['job_id'],row['workspace_id'],row['state'],row['attempts'],str(row['lease_owner']))

    def recheck(self,conn,target,instant):
        row=conn.execute("SELECT * FROM push_deliveries WHERE id=%s AND status='leased' AND lease_owner=%s AND lease_until>%s FOR UPDATE",(target.event_id,target.lease_owner,instant)).fetchone()
        return self.target(conn,row,instant) if row else None

    def finish(self,conn,target,result,instant,max_attempts,retry_seconds):
        # All mutations that touch both objects lock installation before delivery.
        current=conn.execute("SELECT token_revision,token_hash FROM push_installations WHERE installation_id=%s FOR UPDATE",(target.installation_id,)).fetchone() if result.kind=='invalid_token' else None
        row=conn.execute("SELECT id FROM push_deliveries WHERE id=%s AND status='leased' AND lease_owner=%s FOR UPDATE",(target.event_id,target.lease_owner)).fetchone()
        if not row:return
        status='sent' if result.kind=='sent' else 'retry' if result.kind=='retry' and target.attempts<max_attempts else 'dead'
        conn.execute("UPDATE push_deliveries SET status=%s,last_error=%s,provider_message_id=%s,available_at=%s,sent_at=%s,lease_owner=NULL,lease_until=NULL WHERE id=%s",(status,result.code[:80],(result.provider_message_id or '')[:512] or None,instant+timedelta(seconds=retry_seconds),instant if status=='sent' else None,target.event_id))
        if result.kind=='invalid_token':
            # A delayed410 must never revoke a freshly rotated token.
            if current and current['token_revision']==target.token_revision and current['token_hash']==target.token_hash:self._disable(conn,target.installation_id,'invalid_token')

    def expire(self,conn,instant):
        # Acquire every installation lock up front, without waiting on an owner
        # that may itself be mutating deliveries. Never acquire an installation
        # lock after touching the outbox in this transaction.
        cutoff=instant-timedelta(days=30)
        rows=conn.execute("SELECT installation_id,enabled FROM push_installations WHERE (enabled AND token_expires_at<=%s) OR(NOT enabled AND updated_at<%s) ORDER BY installation_id FOR UPDATE SKIP LOCKED LIMIT 100",(instant,cutoff)).fetchall()
        for row in rows:
            if row['enabled']:self._disable(conn,row['installation_id'],'token_expired')
            else:conn.execute("DELETE FROM push_installations WHERE installation_id=%s",(row['installation_id'],))
        conn.execute("UPDATE push_deliveries SET status='dead',last_error='expired',lease_owner=NULL,lease_until=NULL WHERE expires_at<=%s AND status IN ('pending','retry','leased')",(instant,))
        conn.execute("DELETE FROM push_deliveries WHERE created_at<%s",(cutoff,))
