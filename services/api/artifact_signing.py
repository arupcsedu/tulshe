"""Digest-bound downloadable manifests with a separately published public key."""
import base64,hashlib,os,secrets
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import jwt
from . import config,assets
from .db import now

def key():
    configured=os.getenv('TULSHE_ARTIFACT_SIGNING_KEY_FILE')
    if not configured and config.PROFILE!='cpu-dev':raise ValueError('An explicit artifact-signing key mount is required')
    path=Path(configured) if configured else config.DATA_ROOT/'artifact-signing-key.pem'
    if not path.exists():
        if configured:raise ValueError('The artifact signing key is unavailable')
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_name(path.name+'.'+secrets.token_hex(8));private=Ed25519PrivateKey.generate()
        raw=private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
        descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        try:
            with os.fdopen(descriptor,'wb') as output:output.write(raw)
            try:os.link(temporary,path)
            except FileExistsError:pass
        finally:temporary.unlink(missing_ok=True)
    private=serialization.load_pem_private_key(path.read_bytes(),password=None)
    if not isinstance(private,Ed25519PrivateKey):raise ValueError('The artifact key must be Ed25519')
    return private

def public_key():
    public=key().public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
    kid=hashlib.sha256(public).hexdigest()[:24]
    return {'kty':'OKP','crv':'Ed25519','alg':'EdDSA','use':'sig','kid':kid,'x':base64.urlsafe_b64encode(public).rstrip(b'=').decode(),'qualification':'local-development' if config.PROFILE=='cpu-dev' else 'deployment-managed'}

def manifest(row):
    if row['status']!='ready' or row['expires_at']<=now():raise ValueError('Only ready unexpired artifacts have downloadable manifests')
    public=assets.public_asset(row)
    for field in ('created_at','expires_at'):
        if hasattr(public[field],'isoformat'):public[field]=public[field].isoformat()
    stamp=int(now().timestamp());kid=public_key()['kid']
    payload={'iss':'tulshe-artifacts-v1','aud':'tulshe-artifact-manifest','iat':stamp,'exp':stamp+300,'sub':row['id'],'asset':public}
    encoded=jwt.encode(payload,key(),algorithm='EdDSA',headers={'kid':kid})
    return {'asset':public,'signed_manifest':encoded,'algorithm':'EdDSA','key_id':kid,'signature_expires_at':stamp+300}
