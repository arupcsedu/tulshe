"""Chunk-authenticated object/backup encryption with mounted, versioned keys.

Keys are never returned by health/telemetry. Context binds ciphertext to its
tenant/resource purpose. This is application envelope encryption; database and
collector storage encryption remain deployment controls, not inferred facts.
"""
import base64,hashlib,json,os,re,secrets,struct,fcntl
from contextlib import contextmanager
import tempfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from . import config

MAGIC=b'TULSHEE1';CHUNK=65536;MAX_HEADER=4096
class EncryptionError(ValueError):pass

def _packed(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode()
def _atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+secrets.token_hex(8))
    descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(descriptor,'wb') as stream:stream.write(_packed(value)+b'\n')
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)

def create_keyring(path,*,replace=False):
    path=Path(path)
    if path.exists() and not replace:raise EncryptionError('Refusing to replace an existing encryption keyring')
    key_id='key-'+secrets.token_hex(8)
    value={'version':1,'active':key_id,'keys':{key_id:base64.b64encode(secrets.token_bytes(32)).decode()}}
    if replace:_atomic_json(path,value)
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_name(path.name+'.'+secrets.token_hex(8));_atomic_json(temporary,value)
        try:
            try:os.link(temporary,path)
            except FileExistsError:raise EncryptionError('Refusing to replace an existing encryption keyring') from None
        finally:temporary.unlink(missing_ok=True)
    return {'active_key_id':key_id,'key_count':1}

class Keyring:
    def __init__(self,path):self.path=Path(path)
    def read(self):
        try:
            if self.path.stat().st_mode & 0o027:raise EncryptionError('Keyring must not be group-writable or world-accessible')
            value=json.loads(self.path.read_text())
        except (OSError,ValueError):raise EncryptionError('Encryption keyring is unavailable or invalid') from None
        if value.get('version')!=1 or not isinstance(value.get('keys'),dict) or not 1<=len(value['keys'])<=32:raise EncryptionError('Unsupported encryption keyring')
        keys={}
        for name,encoded in value['keys'].items():
            if not isinstance(name,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',name):raise EncryptionError('Invalid encryption key identifier')
            try:raw=base64.b64decode(encoded,validate=True)
            except (ValueError,TypeError):raise EncryptionError('Invalid encryption key material') from None
            if len(raw)!=32:raise EncryptionError('AES256 keys must contain exactly32bytes')
            keys[name]=raw
        if value.get('active') not in keys:raise EncryptionError('Active encryption key is unavailable')
        return value['active'],keys
    def status(self):
        active,keys=self.read();return {'active_key_id':active,'retained_key_ids':sorted(keys),'algorithm':'AES-256-GCM-chunked-v1'}
    def rotate(self):
        descriptor=os.open(self.path.with_name(self.path.name+'.lock'),os.O_RDWR|os.O_CREAT,0o600)
        with os.fdopen(descriptor,'r+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            active,keys=self.read();new='key-'+secrets.token_hex(8)
            if len(keys)>=32:raise EncryptionError('Re-encrypt and retire old data before adding more keys')
            keys[new]=secrets.token_bytes(32)
            _atomic_json(self.path,{'version':1,'active':new,'keys':{name:base64.b64encode(raw).decode() for name,raw in keys.items()}})
            return {'previous_key_id':active,'active_key_id':new,'retained_key_ids':sorted(keys)}
    def retire(self,key_id,*,verified_no_references=False):
        descriptor=os.open(self.path.with_name(self.path.name+'.lock'),os.O_RDWR|os.O_CREAT,0o600)
        with os.fdopen(descriptor,'r+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            active,keys=self.read()
            if key_id==active or key_id not in keys or verified_no_references is not True:raise EncryptionError('Retirement requires an inactive key and verified absence of object/backup references')
            del keys[key_id]
            _atomic_json(self.path,{'version':1,'active':active,'keys':{name:base64.b64encode(raw).decode() for name,raw in keys.items()}})
            return self.status()

def configured():
    backend=os.getenv('TULSHE_CRYPTO_BACKEND','local')
    if backend=='aws-kms':
        from .kms_keyring import configured as kms_configured
        return kms_configured()
    if backend!='local':raise EncryptionError('Unsupported encryption keyring backend')
    path=os.getenv('TULSHE_CRYPTO_KEYRING_FILE')
    if not path:raise EncryptionError('A mounted object encryption keyring is required')
    return Keyring(path)

def enabled():return os.getenv('TULSHE_OBJECT_ENCRYPTION')=='1'
def _context(value):
    if not isinstance(value,str) or not 1<=len(value.encode())<=1024:raise EncryptionError('An explicit bounded tenant/resource context is required')
    return hashlib.sha256(value.encode()).hexdigest()
def _digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def encrypt_file(source,destination,*,context,keyring=None):
    source=Path(source);destination=Path(destination);ring=keyring or configured();active,keys=ring.read()
    header={'version':1,'algorithm':'AES-256-GCM-chunked-v1','key_id':active,'context_sha256':_context(context),'plaintext_size':source.stat().st_size,'plaintext_sha256':_digest(source),'chunk_size':CHUNK,'nonce_prefix':base64.b64encode(secrets.token_bytes(8)).decode()}
    packed=_packed(header);aad=hashlib.sha256(packed).digest();nonce=base64.b64decode(header['nonce_prefix']);cipher=AESGCM(keys[active]);counter=0
    destination.parent.mkdir(parents=True,exist_ok=True);temporary=destination.with_name(destination.name+'.'+secrets.token_hex(8));descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    checksum=hashlib.sha256();size=0
    try:
        with source.open('rb') as incoming,os.fdopen(descriptor,'wb') as outgoing:
            outgoing.write(MAGIC+struct.pack('>I',len(packed))+packed)
            while True:
                clear=incoming.read(CHUNK)
                sealed=cipher.encrypt(nonce+struct.pack('>I',counter),clear,aad+struct.pack('>I',counter))
                outgoing.write(struct.pack('>I',len(sealed))+sealed)
                if not clear:break
                checksum.update(clear);size+=len(clear);counter+=1
                if counter>=2**32-1:raise EncryptionError('Object exceeds the encryption counter envelope')
            if size!=header['plaintext_size'] or checksum.hexdigest()!=header['plaintext_sha256']:raise EncryptionError('Source changed during encryption')
        os.replace(temporary,destination)
    finally:temporary.unlink(missing_ok=True)
    return {'key_id':active,'algorithm':header['algorithm'],'plaintext_size':size,'plaintext_sha256':checksum.hexdigest(),'ciphertext_size':destination.stat().st_size,'ciphertext_sha256':_digest(destination)}

def decrypt_file(source,destination,*,context,keyring=None,max_bytes=256*1024*1024):
    source=Path(source);destination=Path(destination);ring=keyring or configured();_,keys=ring.read()
    destination.parent.mkdir(parents=True,exist_ok=True);temporary=destination.with_name(destination.name+'.'+secrets.token_hex(8));descriptor=None
    try:
        with source.open('rb') as incoming:
            if incoming.read(8)!=MAGIC:raise EncryptionError('Object is not a Tulshe encrypted envelope')
            length_raw=incoming.read(4)
            if len(length_raw)!=4:raise EncryptionError('Encrypted header is truncated')
            length=struct.unpack('>I',length_raw)[0]
            if not 1<=length<=MAX_HEADER:raise EncryptionError('Encrypted header exceeds its bound')
            packed=incoming.read(length);header=json.loads(packed)
            if header.get('version')!=1 or header.get('algorithm')!='AES-256-GCM-chunked-v1' or header.get('chunk_size')!=CHUNK or header.get('context_sha256')!=_context(context):raise EncryptionError('Encrypted context or format does not match this resource')
            size=header.get('plaintext_size')
            if isinstance(size,bool) or not isinstance(size,int) or not 0<=size<=max_bytes or header.get('key_id') not in keys:raise EncryptionError('Encrypted size or key exceeds its policy')
            nonce=base64.b64decode(header['nonce_prefix'],validate=True)
            if len(nonce)!=8:raise EncryptionError('Invalid encryption nonce')
            cipher=AESGCM(keys[header['key_id']]);aad=hashlib.sha256(packed).digest();count=0;counter=0;checksum=hashlib.sha256()
            descriptor=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(descriptor,'wb') as outgoing:
                descriptor=None
                while True:
                    frame=incoming.read(4)
                    if len(frame)!=4:raise EncryptionError('Encrypted object is truncated')
                    length=struct.unpack('>I',frame)[0]
                    if not 16<=length<=CHUNK+16:raise EncryptionError('Encrypted frame exceeds its bound')
                    sealed=incoming.read(length)
                    if len(sealed)!=length:raise EncryptionError('Encrypted frame is truncated')
                    clear=cipher.decrypt(nonce+struct.pack('>I',counter),sealed,aad+struct.pack('>I',counter))
                    if not clear:
                        if count!=size or checksum.hexdigest()!=header['plaintext_sha256'] or incoming.read(1):raise EncryptionError('Encrypted object length/digest mismatch or trailing data')
                        break
                    count+=len(clear)
                    if count>size:raise EncryptionError('Decrypted object exceeds its admitted size')
                    outgoing.write(clear);checksum.update(clear);counter+=1
            os.replace(temporary,destination)
        return {'key_id':header['key_id'],'plaintext_size':count,'plaintext_sha256':checksum.hexdigest()}
    except EncryptionError:raise
    except Exception:raise EncryptionError('Encrypted object authentication failed') from None
    finally:
        if descriptor is not None:os.close(descriptor)
        temporary.unlink(missing_ok=True)

def seal_json(value,*,context,keyring=None):
    active,keys=(keyring or configured()).read();nonce=secrets.token_bytes(12)
    sealed=AESGCM(keys[active]).encrypt(nonce,_packed(value),_context(context).encode())
    return {'version':1,'key_id':active,'nonce':base64.b64encode(nonce).decode(),'ciphertext':base64.b64encode(sealed).decode()}
def open_json(value,*,context,keyring=None):
    _,keys=(keyring or configured()).read()
    try:
        if value.get('version')!=1:raise ValueError()
        clear=AESGCM(keys[value['key_id']]).decrypt(base64.b64decode(value['nonce'],validate=True),base64.b64decode(value['ciphertext'],validate=True),_context(context).encode())
        return json.loads(clear)
    except Exception:raise EncryptionError('Encrypted record authentication failed') from None

def decrypted_path(source,*,context,keyring=None,max_bytes=256*1024*1024):
    """Caller owns unlink; useful with a FileResponse background cleanup task."""
    root=Path(os.getenv('TULSHE_PLAINTEXT_TMPDIR','/dev/shm/tulshe'))
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if root.stat().st_mode & 0o077:raise EncryptionError('Plaintext scratch directory must be private to its workload')
    descriptor,name=tempfile.mkstemp(prefix='artifact-',dir=root);os.close(descriptor)
    path=Path(name)
    try:decrypt_file(source,path,context=context,keyring=keyring,max_bytes=max_bytes)
    except BaseException:path.unlink(missing_ok=True);raise
    return path

@contextmanager
def plaintext_temp(source,*,context,keyring=None,max_bytes=256*1024*1024):
    path=decrypted_path(source,context=context,keyring=keyring,max_bytes=max_bytes)
    try:yield path
    finally:path.unlink(missing_ok=True)
