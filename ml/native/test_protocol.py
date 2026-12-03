"""Primitive transport/policy mechanics; no model or GPU imports."""
import base64,hashlib,json,os
from datetime import datetime,timedelta,timezone
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from . import protocol as p
from .profiles import NativeError,packed,digest

def authorization(key,*,allowed=True,epoch=1,subject='ndat_fixture',workspace='alpha',request='a'*64,expires=None):
 claims={'subject_id':subject,'workspace_id':workspace,'profile_id':'qwen35-9b-lora','allowed':allowed,'epoch':epoch,
  'expires_at':expires or(datetime.now(timezone.utc)+timedelta(seconds=300)).isoformat(),'request_sha256':request}
 return {'algorithm':'Ed25519','manifest':claims,'signature':base64.b64encode(key.sign(packed(claims))).decode()}

@pytest.mark.parametrize('name',['../x.json','/x.json','x/../y.json','x//y.json','./x.json','x\\y.json','x.pkl','x.pickle','x.pt','x.bin','x.py','x\x00.json'])
def test_bundle_rejects_paths_code_and_pickle_before_writing(tmp_path,name):
 root=tmp_path/'out'
 with pytest.raises(NativeError):p.unpack_bundle({name:base64.b64encode(b'private').decode()},root)
 assert not root.exists()

def test_bundle_roundtrip_checks_exact_files_links_and_existing_destination(tmp_path):
 source=tmp_path/'source';source.mkdir();(source/'adapter.json').write_text('{"rank":2}')
 (source/'adapter_model.safetensors').write_bytes(b'primitive tensor fixture')
 bundle=p.pack_directory(source,allowed={'adapter.json','adapter_model.safetensors'})
 dest=p.unpack_bundle(bundle,tmp_path/'out',allowed=set(bundle));assert(dest/'adapter.json').read_text()=='{"rank":2}'
 with pytest.raises(NativeError):p.unpack_bundle(bundle,dest)
 (source/'link.json').symlink_to(source/'adapter.json')
 with pytest.raises(NativeError):p.pack_directory(source)
 (source/'link.json').unlink();os.link(source/'adapter.json',source/'copy.json')
 with pytest.raises(NativeError):p.pack_directory(source)

def test_dataset_objects_are_hash_bound_and_root_is_replaced(tmp_path):
 root=tmp_path/'fixture';root.mkdir();raw=b'original fixture pixels';(root/'a.png').write_bytes(raw)
 dataset={'dataset_id':'ndat_fixture','root':str(root),'rows':[{'path':'a.png','sha256':hashlib.sha256(raw).hexdigest()}]}
 bundle=p.pack_dataset(dataset);assert'root'not in bundle['dataset']
 unpacked=p.unpack_dataset(bundle,tmp_path/'isolated');assert unpacked['root']!=str(root)
 assert(Path(unpacked['root'])/'a.png').read_bytes()==raw
 bundle['objects']['a.png']=base64.b64encode(b'changed pixels').decode()
 with pytest.raises(NativeError):p.unpack_dataset(bundle,tmp_path/'changed')
 assert not(tmp_path/'changed').exists()

def test_text_dataset_contains_no_file_objects_and_preserves_digest(tmp_path):
 raw={'dataset_id':'ndat_text','train':[{'text':'original public fixture'}],'dataset_digest':'b'*64}
 bundled=p.pack_dataset(raw);assert bundled['objects']=={}
 unpacked=p.unpack_dataset(bundled,tmp_path/'text');assert unpacked['train']==raw['train']and unpacked['dataset_digest']=='b'*64

def test_ciphertext_requires_exact_scope_and_contains_no_plain_result():
 key=os.urandom(32);result={'operation':'infer','result':{'text':'original private native response'},'bundle':{}}
 encrypted=p.encrypt_result(result,key,'alpha','request','qwen35-9b-lora')
 assert result==p.decrypt_result(encrypted,key,'alpha','request','qwen35-9b-lora')
 for workspace,request,profile in [('beta','request','qwen35-9b-lora'),('alpha','other','qwen35-9b-lora'),('alpha','request','ace15-turbo-lora')]:
  with pytest.raises(NativeError):p.decrypt_result(encrypted,key,workspace,request,profile)
 assert b'private native response'not in base64.b64decode(encrypted)

def test_policy_signature_epoch_expiry_and_sticky_deny(tmp_path):
 key=Ed25519PrivateKey.generate();store=p.Policies(tmp_path/'policies',key.public_key());signed=authorization(key)
 claims=store.apply(signed);assert store.check(claims)
 assert store.apply(signed)==claims
 forged={**signed,'manifest':{**signed['manifest'],'workspace_id':'beta'}}
 with pytest.raises(NativeError):store.apply(forged)
 changed=authorization(key,epoch=1,request='b'*64)
 with pytest.raises(NativeError):store.apply(changed)
 denied=authorization(key,allowed=False,epoch=2);store.apply(denied)
 with pytest.raises(NativeError):store.check(claims)
 for epoch in [1,2,3]:
  with pytest.raises(NativeError):store.apply(authorization(key,epoch=epoch))
 assert p.Policies(store.root,key.public_key()).apply(denied)==denied['manifest']

def test_policy_renewal_requires_new_epoch_and_current_request_binding(tmp_path):
 key=Ed25519PrivateKey.generate();store=p.Policies(tmp_path/'policies',key.public_key());old=store.apply(authorization(key))
 current=store.apply(authorization(key,epoch=2,request='b'*64));assert store.check(current)
 with pytest.raises(NativeError):store.check(old)
 for seconds in [-1,901]:
  signed=authorization(key,epoch=3,expires=(datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat())
  with pytest.raises(NativeError):store.apply(signed)

@pytest.mark.parametrize('raw',[b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":Infinity}',b'[]garbage'])
def test_json_is_closed_and_nonfinite_or_duplicate_keys_fail(raw):
 with pytest.raises(NativeError):p.loads(raw)

def test_base64_is_canonical_and_byte_bounded():
 for value in ['YQ==\n','YQ','YR==',4]:
  with pytest.raises(NativeError):p.b64(value)
 with pytest.raises(NativeError):p.b64(base64.b64encode(b'ab').decode(),1)
