from __future__ import annotations
import random
from dataclasses import replace
import uuid
import httpx
from .models import JobNotice, PushError, SendResult, now, uuid_string, SECRET
from .providers import CredentialUnavailable

class PushService:
    def __init__(self,transaction,store,policy,vault,transports=None,*,clock=now,jitter=lambda:random.uniform(0,1)):
        self.transaction,self.store,self.policy,self.vault=transaction,store,policy,vault
        self.transports=transports or {};self.clock,self.jitter=clock,jitter

    def register(self,conn,request,user_id,session_hash):
        request.validate();request=replace(request,installation_id=uuid_string(request.installation_id),binding_id=uuid_string(request.binding_id),token=request.token.lower() if request.platform=="ios" else request.token);setting=self.policy.platforms.get(request.platform)
        if not self.vault or not self.policy.registration_enabled or not setting or not setting.enabled or request.app_id not in setting.app_ids:
            raise PushError('push_unavailable','Notifications are unavailable until this app and provider are qualified.',409)
        return self.store.register(conn,request,user_id,session_hash,self.vault,self.clock())

    def revoke(self,conn,installation_id,binding_id,secret,revision,workspace_id=None):
        installation_id=uuid_string(installation_id);binding_id=uuid_string(binding_id)
        if not isinstance(secret,str) or not SECRET.fullmatch(secret) or isinstance(revision,bool) or not isinstance(revision,int) or not 1<=revision<=2**63-1:
            raise PushError('invalid_push_request','The revocation credential is invalid.')
        if workspace_id is not None:
            from .models import IDENTIFIER
            if not isinstance(workspace_id,str) or not IDENTIFIER.fullmatch(workspace_id):raise PushError('invalid_push_request','The workspace identifier is invalid.')
        self.store.revoke_secret(conn,installation_id,binding_id,secret,revision,workspace_id)

    def enqueue_job_state(self,conn,job_id,sequence,state):
        if not self.policy.registration_enabled:return 0
        notice=self.store.notice_from_job(conn,job_id,sequence,state)
        if notice is None:return 0
        notice.validate();return self.store.enqueue(conn,notice,self.clock(),self.policy.ttl_seconds)

    def dispatch_once(self,*,allow_network=False):
        # The dedicated sender must opt in in addition to configured/qualified
        # transports. Default execution does not claim work or contact a vendor.
        if not allow_network or not self.policy.delivery_enabled or not self.vault:return 'disabled'
        owner=str(uuid.uuid4())
        with self.transaction() as conn:
            self.store.expire(conn,self.clock())
            target=self.store.claim(conn,owner,self.clock(),self.policy.lease_seconds)
        if target is None:return 'idle'
        with self.transaction() as conn:target=self.store.recheck(conn,target,self.clock())
        if target is None:return 'cancelled'
        setting=self.policy.platforms.get(target.platform);transport=self.transports.get(target.platform)
        if not setting or not setting.enabled or target.app_id not in setting.app_ids or transport is None:result=SendResult('retry','transport_unavailable',300)
        else:
            try:
                token=self.vault.open(target.encrypted_token,target.installation_id+':'+target.platform+':'+target.app_id)
                result=transport.send(target,token,self.policy.ttl_seconds)
            except (httpx.HTTPError,CredentialUnavailable):result=SendResult('retry','transport_unavailable',60)
            except Exception:result=SendResult('permanent','credential_or_transport_error')
        delay=result.retry_after or min(3600,int(2**min(target.attempts,10)+self.jitter()*10))
        with self.transaction() as conn:self.store.finish(conn,target,result,self.clock(),self.policy.max_attempts,delay)
        return result.kind
