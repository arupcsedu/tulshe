"""Versioned token encryption. Device/transport secrets are never public DTOs."""
import base64
import json
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

class TokenVault:
    def __init__(self, keys: dict[str, bytes], active_id: str):
        if active_id not in keys or any(len(key) != 32 for key in keys.values()):
            raise ValueError("A configured32-byte push token key is required")
        self._keys, self._active_id = keys, active_id

    @classmethod
    def from_env(cls):
        try:
            keys = {key: base64.b64decode(value, validate=True) for key, value in json.loads(os.environ["PUSH_TOKEN_KEYS_JSON"]).items()}
            return cls(keys, os.environ["PUSH_TOKEN_ACTIVE_KEY_ID"])
        except (KeyError, ValueError, TypeError):
            return None

    def seal(self, token: str, context: str) -> str:
        nonce = os.urandom(12)
        encrypted = AESGCM(self._keys[self._active_id]).encrypt(nonce, token.encode(), ("tulshe-push-v1:" + context).encode())
        return json.dumps({"v":1,"kid":self._active_id,"n":base64.b64encode(nonce).decode(),"ct":base64.b64encode(encrypted).decode()}, separators=(",", ":"))

    def open(self, envelope: str, context: str) -> str:
        value = json.loads(envelope)
        if value.get("v") != 1: raise ValueError("Unsupported push token envelope")
        return AESGCM(self._keys[value["kid"]]).decrypt(base64.b64decode(value["n"], validate=True), base64.b64decode(value["ct"], validate=True), ("tulshe-push-v1:" + context).encode()).decode()
