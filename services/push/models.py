from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import re
import uuid

CONSENT_VERSION = "push-job-status-v1"
STATES = frozenset({"completed", "partial", "failed", "cancelled"})
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SECRET = re.compile(r"^[A-Za-z0-9_-]{43,128}$")

class PushError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

def now() -> datetime:
    return datetime.now(timezone.utc)

def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()

def uuid_string(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise PushError("invalid_push_request", "An installation or notification identifier is invalid.") from None

@dataclass(frozen=True)
class Registration:
    installation_id: str
    device_secret: str = field(repr=False)
    binding_id: str
    revocation_secret: str = field(repr=False)
    client_revision: int
    platform: str
    app_id: str
    token: str = field(repr=False)
    workspace_ids: tuple[str, ...]
    permission: str
    consent_version: str

    def validate(self) -> None:
        if any(not isinstance(value,str) for value in (self.installation_id,self.binding_id,self.device_secret,self.revocation_secret,self.platform,self.app_id,self.token,self.permission,self.consent_version)):
            raise PushError("invalid_push_request", "The notification request is invalid.")
        uuid_string(self.installation_id); uuid_string(self.binding_id)
        if self.platform not in {"ios", "android"} or self.permission != "granted" or self.consent_version != CONSENT_VERSION:
            raise PushError("push_consent_required", "Allow notifications for this account before registering this device.")
        if any(not SECRET.fullmatch(value) for value in (self.device_secret, self.revocation_secret)):
            raise PushError("invalid_push_request", "A device credential is invalid.")
        if isinstance(self.client_revision, bool) or not isinstance(self.client_revision, int) or not 1 <= self.client_revision <= 2**63 - 1:
            raise PushError("invalid_push_request", "The device intent revision is invalid.")
        if not 1 <= len(self.workspace_ids) <= 100 or len(set(self.workspace_ids)) != len(self.workspace_ids) or any(not IDENTIFIER.fullmatch(value) for value in self.workspace_ids):
            raise PushError("invalid_push_request", "Choose authorized workspaces for notifications.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,255}", self.app_id):
            raise PushError("invalid_push_request", "The app registration is invalid.")
        if self.platform == "ios":
            if not re.fullmatch(r"[0-9a-fA-F]{32,512}", self.token) or len(self.token) % 2:
                raise PushError("invalid_push_token", "The APNs device token is invalid.")
        elif not 16 <= len(self.token) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in self.token):
            raise PushError("invalid_push_token", "The FCM registration token is invalid.")

    def request_digest(self, user_id: str, session_hash: str) -> str:
        value = {"installation_id": self.installation_id, "binding_id": self.binding_id,
                 "client_revision": self.client_revision, "platform": self.platform, "app_id": self.app_id,
                 "token_hash": digest(self.token), "workspaces": sorted(self.workspace_ids),
                 "device_secret_hash": digest(self.device_secret), "revocation_secret_hash": digest(self.revocation_secret),
                 "user_id": user_id, "session_hash": session_hash, "consent_version": self.consent_version}
        return digest(json.dumps(value, sort_keys=True, separators=(",", ":")))

@dataclass(frozen=True)
class JobNotice:
    job_id: str
    workspace_id: str
    user_id: str
    sequence: int
    state: str

    def validate(self) -> None:
        if self.state not in STATES or isinstance(self.sequence,bool) or not isinstance(self.sequence,int) or any(not IDENTIFIER.fullmatch(value) for value in (self.job_id, self.workspace_id, self.user_id)) or self.sequence < 1:
            raise PushError("invalid_push_event", "Only authoritative terminal job states can be notified.")

@dataclass(frozen=True)
class DeliveryTarget:
    event_id: str
    installation_id: str
    binding_id: str
    token_revision: int
    platform: str
    app_id: str
    encrypted_token: str = field(repr=False)
    token_hash: str = field(repr=False)
    job_id: str
    workspace_id: str
    state: str
    attempts: int
    lease_owner: str

    def payload(self) -> dict[str, str]:
        # This exact allowlist deliberately has no prompt, title, user/email,
        # output, source passage, download URL, bearer token or provider token.
        return {"version": "1", "event_id": self.event_id, "installation_id": self.installation_id,
                "binding_id": self.binding_id, "job_id": self.job_id,
                "workspace_id": self.workspace_id, "state": self.state}

@dataclass(frozen=True)
class SendResult:
    kind: str  # sent, retry, invalid_token, permanent
    code: str = ""
    retry_after: int | None = None
    provider_message_id: str | None = None
