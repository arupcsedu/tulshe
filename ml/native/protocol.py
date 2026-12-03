"""Closed, bounded primitive transport and expiring signed subject authority."""
import base64,fcntl,hashlib,json,os,re,secrets,stat,threading,time
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path,PurePosixPath
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .profiles import NativeError,require,digest,packed,profile

MAX_BYTES=192*1024*1024
ARTIFACT_FILES={'manifest.json','state.safetensors','adapter.json','adapter_model.safetensors'}
SUFFIXES={'.json','.safetensors','.png','.jpg','.jpeg','.wav','.txt'}
FIELDS={'schema_version','request_id','workspace_id','profile_id','operation','runtime_image_digest','executor_digest','response_key','payload','authorization'}
CLAIMS={'subject_id','workspace_id','profile_id','allowed','epoch','expires_at','request_sha256'}
def ident(value):return type(value)is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',value)is not None
def _pairs(items):
 value={}
 for key,item in items:require(key not in value,'DUPLICATE_JSON_KEY');value[key]=item
 return value
def loads(raw,limit=MAX_BYTES):
 require(isinstance(raw,(str,bytes,bytearray))and len(raw)<=limit,'BODY_LIMIT')
 try:return json.loads(raw,object_pairs_hook=_pairs,parse_constant=lambda _v:(_ for _ in()).throw(ValueError()))
 except (ValueError,UnicodeError,RecursionError):raise NativeError('INVALID_JSON')from None
def b64(value,limit=MAX_BYTES):
 require(type(value)is str and len(value)<=4*((limit+2)//3),'BLOB_LIMIT')
 try:raw=base64.b64decode(value,validate=True)
 except (ValueError,TypeError):raise NativeError('INVALID_BASE64')from None
 require(len(raw)<=limit and base64.b64encode(raw).decode()==value,'INVALID_BASE64');return raw
def relative(value):
 require(type(value)is str and len(value)<=512 and '\\'not in value and '\x00'not in value,'BUNDLE_PATH')
 parts=PurePosixPath(value).parts
 require(parts and '/'.join(parts)==value and not value.startswith('/')and all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',p)and p not in{'.','..'}for p in parts),'BUNDLE_PATH')
 require(PurePosixPath(value).suffix.lower()in SUFFIXES,'BUNDLE_FORMAT');return value
def _directory(root):
 root=Path(root);require(root.is_dir()and not root.is_symlink(),'BUNDLE_SCOPE');return root.resolve()
def pack_directory(root,allowed=None):
 root=_directory(root);result={};total=0
 for path in sorted(root.rglob('*')):
  require(not path.is_symlink(),'BUNDLE_LINK')
  if path.is_dir():continue
  info=path.stat();name=relative(path.relative_to(root).as_posix())
  require(stat.S_ISREG(info.st_mode)and info.st_nlink==1 and(allowed is None or name in allowed),'BUNDLE_FILE')
  total+=info.st_size;require(total<=MAX_BYTES and len(result)<256,'BUNDLE_LIMIT');result[name]=base64.b64encode(path.read_bytes()).decode()
 require(allowed is None or set(result)==set(allowed),'BUNDLE_FILES');return result
def unpack_bundle(bundle,root,allowed=None):
 require(type(bundle)is dict and len(bundle)<=256 and(allowed is None or set(bundle)==set(allowed)),'BUNDLE_FILES')
 decoded={};total=0
 for name,value in bundle.items():
  relative(name);raw=b64(value);total+=len(raw);require(total<=MAX_BYTES,'BUNDLE_LIMIT');decoded[name]=raw
 root=Path(root);require(not root.is_symlink()and(not root.exists()or root.is_dir()and not any(root.iterdir())),'BUNDLE_SCOPE')
 root.mkdir(parents=True,exist_ok=True,mode=0o700);root.chmod(0o700);root=root.resolve()
 for name,raw in decoded.items():
  target=root/name;target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
  require(target.resolve().is_relative_to(root),'BUNDLE_SCOPE')
  fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'wb')as stream:stream.write(raw)
 return root
def _dataset_objects(value):
 rows=value.get('rows',[]);require(type(rows)is list and len(rows)<=128,'DATASET_OBJECTS');objects={}
 for row in rows:
  require(type(row)is dict and type(row.get('sha256'))is str and re.fullmatch('[a-f0-9]{64}',row['sha256']),'DATASET_OBJECTS')
  name=relative(row.get('path'));require(name not in objects,'DATASET_DUPLICATE');objects[name]=row['sha256']
 return objects
def pack_dataset(raw):
 require(type(raw)is dict,'DATASET_SCHEMA');data={k:v for k,v in raw.items()if k not in{'root','objects'}};objects=_dataset_objects(data);bundle={}
 if objects:
  root=_directory(raw.get('root',''));total=0
  for name,expected in objects.items():
   target=root/name;require(not target.is_symlink()and target.resolve().is_relative_to(root)and target.is_file()and target.stat().st_nlink==1,'DATASET_SCOPE')
   content=target.read_bytes();total+=len(content);require(total<=MAX_BYTES and hashlib.sha256(content).hexdigest()==expected,'DATASET_INTEGRITY');bundle[name]=base64.b64encode(content).decode()
 return {'dataset':data,'objects':bundle}
def unpack_dataset(value,root):
 require(type(value)is dict and set(value)=={'dataset','objects'}and type(value['dataset'])is dict,'DATASET_SCHEMA')
 data=value['dataset'];require(not{'root','objects'}&set(data),'DATASET_SCOPE');expected=_dataset_objects(data)
 require(type(value['objects'])is dict and set(value['objects'])==set(expected),'DATASET_OBJECTS')
 for name,checksum in expected.items():require(hashlib.sha256(b64(value['objects'][name])).hexdigest()==checksum,'DATASET_INTEGRITY')
 target=unpack_bundle(value['objects'],root,allowed=set(expected));return {**data,'root':str(target)}
def aad(workspace_id,request_id,profile_id):return digest({'workspace_id':workspace_id,'request_id':request_id,'profile_id':profile_id}).encode('ascii')
def encrypt_result(value,key,workspace_id,request_id,profile_id):
 require(isinstance(key,bytes)and len(key)==32,'RESPONSE_KEY');nonce=os.urandom(12);raw=packed(value);require(len(raw)<=MAX_BYTES,'RESULT_LIMIT')
 return base64.b64encode(nonce+AESGCM(key).encrypt(nonce,raw,aad(workspace_id,request_id,profile_id))).decode()
def decrypt_result(value,key,workspace_id,request_id,profile_id):
 raw=b64(value,MAX_BYTES+28);require(len(key)==32 and len(raw)>=28,'RESULT_CIPHER')
 try:return loads(AESGCM(key).decrypt(raw[:12],raw[12:],aad(workspace_id,request_id,profile_id)))
 except Exception:raise NativeError('RESULT_CIPHER')from None
def public_key(value):
 if isinstance(value,Ed25519PublicKey):return value
 try:key=serialization.load_pem_public_key(value)
 except (ValueError,TypeError):raise NativeError('POLICY_KEY')from None
 require(isinstance(key,Ed25519PublicKey),'POLICY_KEY');return key
def verify_authorization(envelope,key,*,now=None,check_expiry=True):
 require(type(envelope)is dict and set(envelope)=={'algorithm','manifest','signature'}and envelope['algorithm']=='Ed25519','POLICY_SIGNATURE')
 value=envelope['manifest'];require(type(value)is dict and set(value)==CLAIMS,'POLICY_CLAIMS')
 try:public_key(key).verify(b64(envelope['signature'],64),packed(value))
 except Exception:raise NativeError('POLICY_SIGNATURE')from None
 require(all(ident(value[k])for k in('subject_id','workspace_id','profile_id'))and type(value['allowed'])is bool and type(value['epoch'])is int and 1<=value['epoch']<=2**53-1,'POLICY_CLAIMS')
 require(type(value['request_sha256'])is str and re.fullmatch('[a-f0-9]{64}',value['request_sha256']),'POLICY_CLAIMS');profile(value['profile_id'])
 try:expiry=datetime.fromisoformat(value['expires_at'].replace('Z','+00:00'));require(expiry.tzinfo is not None,'POLICY_EXPIRY')
 except (ValueError,AttributeError,TypeError):raise NativeError('POLICY_EXPIRY')from None
 instant=time.time()if now is None else now
 if check_expiry and value['allowed']:require(instant<expiry.timestamp()<=instant+900,'POLICY_EXPIRED')
 return value

class Policies:
 def __init__(self,root,key):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700);require(not self.root.is_symlink(),'POLICY_SCOPE');self.key=public_key(key)
 def path(self,workspace,subject):return self.root/(digest({'workspace':workspace,'subject':subject})+'.json')
 @contextmanager
 def locked(self):
  fd=os.open(self.root/'.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  try:fcntl.flock(fd,fcntl.LOCK_EX);yield
  finally:os.close(fd)
 def apply(self,envelope):
  value=verify_authorization(envelope,self.key);path=self.path(value['workspace_id'],value['subject_id'])
  with self.locked():
   if path.exists():
    require(not path.is_symlink(),'POLICY_SCOPE');old=loads(path.read_bytes(),16384);prior=verify_authorization(old,self.key,check_expiry=False)
    require(prior['workspace_id']==value['workspace_id']and prior['subject_id']==value['subject_id']and prior['profile_id']==value['profile_id'],'POLICY_SCOPE')
    require(prior['allowed']or not value['allowed'],'POLICY_DENIED');require(value['epoch']>=prior['epoch'],'POLICY_EPOCH')
    require(value['epoch']!=prior['epoch']or digest(envelope)==digest(old)or prior['allowed']and not value['allowed'],'POLICY_EPOCH')
   temporary=path.with_name(path.name+'.'+secrets.token_hex(8));fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
   with os.fdopen(fd,'wb')as stream:stream.write(packed(envelope));stream.flush();os.fsync(stream.fileno())
   os.replace(temporary,path)
   fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
   try:os.fsync(fd)
   finally:os.close(fd)
  return value
 def check(self,claims):
  path=self.path(claims['workspace_id'],claims['subject_id']);require(path.is_file()and not path.is_symlink(),'POLICY_UNAVAILABLE')
  current=verify_authorization(loads(path.read_bytes(),16384),self.key)
  require(current['allowed'],'POLICY_DENIED');require(current==claims,'POLICY_CHANGED');return True

def validate_request(body,profile_id,runtime_digest,executor_digest,key):
 require(type(body)is dict and set(body)==FIELDS and body['schema_version']=='1.0.0','REQUEST_FIELDS')
 require(ident(body['request_id'])and ident(body['workspace_id'])and body['profile_id']==profile_id,'REQUEST_SCOPE')
 require(body['runtime_image_digest']==runtime_digest and body['executor_digest']==executor_digest,'EXECUTOR_PINS');response_key=b64(body['response_key'],32);require(len(response_key)==32,'RESPONSE_KEY')
 op=body['operation'];p=body['payload'];require(type(op)is str and op in{'train','evaluate','infer'}and type(p)is dict,'OPERATION')
 fields={'train':{'dataset','steps','seed'},'evaluate':{'dataset','adapter_bundle'},'infer':{'adapter_bundle','prompt','parameters'}}[op]
 require(set(p)==fields or op=='train'and set(p)==fields|{'checkpoint_bundle'},'PAYLOAD_FIELDS')
 if op=='train':require(type(p['steps'])is int and 1<=p['steps']<=4 and type(p['seed'])is int and p['seed']==42,'TRAINING_BUDGET')
 if op=='infer':require(type(p['prompt'])is str and 1<=len(p['prompt'].encode())<=8192 and '\x00'not in p['prompt']and type(p['parameters'])is dict,'INFERENCE_INPUT')
 checksum=digest({k:v for k,v in body.items()if k!='authorization'});claims=verify_authorization(body['authorization'],key)
 require(claims['allowed']and claims['workspace_id']==body['workspace_id']and claims['profile_id']==profile_id and claims['request_sha256']==checksum,'POLICY_BINDING')
 return claims,checksum,response_key
