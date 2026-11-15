from dataclasses import dataclass, field
import importlib.util
import json
import os
import re
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric import ec,rsa
from cryptography.exceptions import UnsupportedAlgorithm
from pathlib import Path
from .models import CONSENT_VERSION, STATES

def flag(name: str) -> bool:
    return os.getenv(name) == "1"

@dataclass(frozen=True)
class PlatformPolicy:
    enabled: bool = False
    app_ids: tuple[str, ...] = ()
    environment: str = "unconfigured"
    reason: str = "Awaiting credentials, provider terms and independent device qualification."
    credentials: dict = field(default_factory=dict, repr=False)

@dataclass(frozen=True)
class PushPolicy:
    registration_enabled: bool = False
    delivery_enabled: bool = False
    platforms: dict[str, PlatformPolicy] = field(default_factory=dict)
    max_attempts: int = 8
    lease_seconds: int = 90
    ttl_seconds: int = 3600

    @classmethod
    def from_env(cls, *, token_vault_ready: bool):
        configured = {}
        terms = flag("PUSH_PROVIDER_TERMS_ACCEPTED")
        for platform, prefix in (("ios", "APNS"), ("android", "FCM")):
            ready, config = False, {}
            try:
                config = json.loads(os.environ[f"PUSH_{prefix}_CONFIG_JSON"])
                path = Path(config["key_file"] if platform == "ios" else config["service_account_file"])
                if not path.is_file() or path.stat().st_size > 65536: raise ValueError()
                if platform == "ios":
                    if config["environment"] not in {"sandbox", "production"} or not all(config.get(key) for key in ("team_id", "key_id", "topic")) or importlib.util.find_spec("h2") is None: raise ValueError()
                    if not re.fullmatch(r'[A-Z0-9]{10}',config['team_id']) or not re.fullmatch(r'[A-Z0-9]{10}',config['key_id']) or not re.fullmatch(r'[A-Za-z0-9.-]{1,255}',config['topic']): raise ValueError()
                    key=load_pem_private_key(path.read_bytes(),password=None)
                    if not isinstance(key,ec.EllipticCurvePrivateKey) or not isinstance(key.curve,ec.SECP256R1): raise ValueError()
                    apps = (config["topic"],)
                else:
                    if not config.get("project_id") or not isinstance(config.get("app_ids"),list) or not 1<=len(config["app_ids"])<=100: raise ValueError()
                    account=json.loads(path.read_text())
                    if account.get('type')!='service_account' or account.get('project_id')!=config['project_id'] or account.get('token_uri','https://oauth2.googleapis.com/token')!='https://oauth2.googleapis.com/token' or not re.fullmatch(r'[^\s@]+@[^\s@]+\.iam\.gserviceaccount\.com',account.get('client_email','')) or not re.fullmatch(r'[a-z][a-z0-9-]{4,62}',config['project_id']): raise ValueError()
                    key=load_pem_private_key(account['private_key'].encode(),password=None)
                    if not isinstance(key,rsa.RSAPrivateKey): raise ValueError()
                    apps = tuple(config["app_ids"])
                    if not all(isinstance(app,str) and re.fullmatch(r'[A-Za-z0-9._-]{1,255}',app) for app in apps): raise ValueError()
                ready = token_vault_ready and terms and flag(f"PUSH_{prefix}_QUALIFIED")
                configured[platform] = PlatformPolicy(ready, apps, config.get("environment", "registered-project"), "" if ready else PlatformPolicy().reason, config)
            except (KeyError, ValueError, TypeError, OSError, UnsupportedAlgorithm):
                configured[platform] = PlatformPolicy()
        return cls(flag("PUSH_REGISTRATION_ENABLED") and any(value.enabled for value in configured.values()), flag("PUSH_DELIVERY_ENABLED") and any(value.enabled for value in configured.values()), configured)

    def public(self):
        return {"schema_version":"1.0.0", "enabled":self.registration_enabled,
                "delivery_enabled":self.delivery_enabled, "consent_version":CONSENT_VERSION,
                "notify_states":sorted(STATES), "payload_version":"1", "token_max_age_days":30,
                "platforms":{key:{"enabled":self.registration_enabled and value.enabled,
                                  "app_ids":list(value.app_ids), "provider":"apns" if key == "ios" else "fcm",
                                  "environment":value.environment, "reason":value.reason or None}
                             for key,value in self.platforms.items()}}
