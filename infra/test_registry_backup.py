"""Bounded custody integrity tests, including actual signed private quarantine."""
import base64,copy,hashlib,io,json,os,tarfile,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from services.api.crypto import Keyring,create_keyring,encrypt_file
from ml.pipeline import digest,packed,write_json
from ml.pretrained_registry import Registry
from ml.pretrained import MODEL,BASE_DIGEST
from ml.lineage import LineageStore
from ml.test_lineage import adapter,TARGET
from . import registry_backup as custody

class CustodyTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(dir='/dev/shm');self.root=Path(self.temp.name);self.registry=Registry(self.root/'registry');self.lineage=LineageStore(self.root/'lineage')
  with self.lineage.locked():self.lineage._save(self.lineage._state())
  self.keyring=self.root/'keyring';create_keyring(self.keyring);self.ring=Keyring(self.keyring);self.ident='f'*32;self.archive=self.root/'archive.enc';self.release='pretrained-release-'+'a'*16
  folder=self.registry.path(self.release);folder.mkdir(parents=True);(folder/'adapter.safetensors').write_bytes(adapter())
  code=folder/'code'/'ml';code.mkdir(parents=True)
  for name in custody.CODE:(code/name).write_bytes((Path('ml')/name).read_bytes())
  manifest={'release_id':self.release,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,'dataset_digest':'0'*64,'workspace_namespace':'public-synthetic','rank':2,'targets':[TARGET],'adapter_sha256':hashlib.sha256(adapter()).hexdigest(),'runtime_code_digest':digest({name:custody.checksum(code/name) for name in ['serve_pretrained.py','pretrained.py','pipeline.py']})}
  write_json(folder/'manifest.json',{'algorithm':'Ed25519','manifest':manifest,'signature':base64.b64encode(self.registry.key.sign(packed(manifest))).decode()})
  (self.registry.root/'public-key.pem').write_bytes(self.registry.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo));(self.registry.root/'.service-token').write_text('x'*48);(self.registry.root/'.service-token').chmod(0o600)
  state=self.registry.state();state.update(current=self.release,warm={self.release:18200});write_json(self.registry.root/'routing.json',state)
 def tearDown(self):self.temp.cleanup()
 def save(self):return custody.backup(self.registry.root,self.lineage.root,self.archive,keyring=self.ring,backup_id=self.ident)
 def test_actual_roundtrip_keys_signed_code_and_pins_survive_routing_stays_cold(self):
  # Deliberate prompt/log/runtime bait is excluded from the archive.
  excluded=self.registry.root/'cells'/'test';excluded.mkdir(parents=True);(excluded/'attempts.sqlite').write_bytes(b'private prompt sentinel');(self.registry.root/'weights.bin').write_bytes(b'model weights sentinel')
  saved=self.save();restored=custody.restore(self.archive,self.root/'restored-registry',self.root/'restored-lineage',keyring=self.ring,backup_id=self.ident)
  registry=Registry(self.root/'restored-registry');lineage=LineageStore(self.root/'restored-lineage')
  self.assertEqual(registry.read(self.release)['release_id'],self.release);self.assertEqual(registry.state()['warm'],{});self.assertTrue(registry.state()['paused'])
  self.assertEqual((registry.root/'.signing-key.pem').read_bytes(),(self.registry.root/'.signing-key.pem').read_bytes());self.assertEqual(lineage.encryption_key,self.lineage.encryption_key)
  self.assertFalse((registry.root/'cells').exists());self.assertFalse((registry.root/'weights.bin').exists());self.assertEqual(saved['release_ids_digest'],restored['release_ids_digest'])
  self.assertEqual(self.registry.state()['warm'],{self.release:18200});self.assertFalse(self.registry.state()['paused'])
 def test_wrong_key_context_tamper_and_nonempty_target_rejected_without_publish(self):
  self.save();target=self.root/'restore';lineage=self.root/'restore-lineage'
  with self.assertRaises(Exception):custody.restore(self.archive,target,lineage,keyring=self.ring,backup_id='e'*32)
  self.assertFalse(target.exists());other=self.root/'other-key';create_keyring(other)
  with self.assertRaises(Exception):custody.restore(self.archive,target,lineage,keyring=Keyring(other),backup_id=self.ident)
  raw=bytearray(self.archive.read_bytes());raw[-20]^=255;self.archive.write_bytes(raw)
  with self.assertRaises(Exception):custody.restore(self.archive,target,lineage,keyring=self.ring,backup_id=self.ident)
  self.assertFalse(target.exists());target.mkdir(mode=0o700);(target/'untouched').write_text('existing data')
  with self.assertRaises(custody.CustodyError):custody.restore(self.archive,target,lineage,keyring=self.ring,backup_id=self.ident)
  self.assertEqual((target/'untouched').read_text(),'existing data')
 def test_symlink_special_file_code_and_signature_corruption_fail_closed(self):
  source=self.registry.path(self.release)/'adapter.safetensors';real=self.root/'real';source.rename(real);source.symlink_to(real)
  with self.assertRaises(custody.CustodyError):self.save()
  source.unlink();real.rename(source)
  code=self.registry.path(self.release)/'code'/'ml'/'serve_pretrained.py';original=code.read_bytes();code.write_bytes(original+b'\n# synthetic unauthorized edit\n')
  with self.assertRaises(custody.CustodyError):self.save()
  code.write_bytes(original)
  manifest=self.registry.path(self.release)/'manifest.json';data=json.loads(manifest.read_text());data['signature']='invalid';manifest.write_text(json.dumps(data))
  with self.assertRaises(Exception):self.save()
  self.assertFalse(self.archive.exists())
 def test_authenticated_archive_traversal_hardlink_and_digest_attacks_rejected(self):
  for kind in ['traversal','hardlink','digest']:
   with self.subTest(kind=kind):
    archive=self.root/(kind+'.tar');name='../escape' if kind=='traversal' else 'registry/.signing-key.pem';payload=b'synthetic'
    entry={'path':name,'bytes':len(payload),'sha256':('0'*64 if kind=='digest' else hashlib.sha256(payload).hexdigest())};manifest={'version':1,'backup_id':self.ident,'files':[entry],'total_bytes':len(payload),'counts':{}}
    with tarfile.open(archive,'w') as tar:
     encoded=packed(manifest);info=tarfile.TarInfo('custody-manifest.json');info.size=len(encoded);tar.addfile(info,io.BytesIO(encoded))
     info=tarfile.TarInfo(name)
     if kind=='hardlink':info.type=tarfile.LNKTYPE;info.linkname='/etc/passwd';tar.addfile(info)
     else:info.size=len(payload);tar.addfile(info,io.BytesIO(payload))
    encrypted=self.root/(kind+'.enc');encrypt_file(archive,encrypted,context='registry-lineage-custody:'+self.ident,keyring=self.ring)
    with self.assertRaises(custody.CustodyError):custody.restore(encrypted,self.root/('out-'+kind),self.root/('lineage-'+kind),keyring=self.ring,backup_id=self.ident)
    self.assertFalse((self.root/'escape').exists());self.assertFalse((self.root/('out-'+kind)).exists())
 def test_entry_size_limits_and_deadline_policy(self):
  with patch.object(custody,'MAX_ENTRIES',1),self.assertRaises(custody.CustodyError):self.save()
  with patch.object(custody,'MAX_BYTES',1024),self.assertRaises(custody.CustodyError):self.save()
  with self.assertRaises(custody.CustodyError):custody.backup(self.registry.root,self.lineage.root,self.archive,keyring=self.ring,timeout=121)
  with patch.object(custody,'encrypt_file',side_effect=lambda *a,**kw:time.sleep(2)),self.assertRaises(custody.CustodyError):custody.backup(self.registry.root,self.lineage.root,self.archive,keyring=self.ring,timeout=.05)
  self.assertFalse(self.archive.exists())
 def test_encrypted_private_import_roundtrip_preserves_namespace_and_withdrawal(self):
  from ml.test_lineage import LineageTests
  fixture=LineageTests();manifest,objects=fixture.dataset('workspace_synthetic',account='account_synthetic');dataset=self.lineage.register_dataset(manifest,objects)
  source=self.root/'private.safetensors';source.write_bytes(adapter());metadata={'schema_version':'1.0.0','workspace_namespace':'workspace_synthetic','dataset_digest':dataset,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,'license':'CC0-1.0','rights_evidence':'rights_synthetic','rank':2,'targets':[TARGET],'adapter_sha256':hashlib.sha256(adapter()).hexdigest()};record=self.lineage.quarantine_adapter('workspace_synthetic',source,metadata)
  with patch.dict(os.environ,{'TULSHE_PRIVATE_ADAPTER_PROMOTION':'1'}):release=self.lineage.promote_private(record['import_id'],'workspace_synthetic',approved=True)
  self.lineage.withdraw_account('account_synthetic',event_id='synthetic-delete');self.save();custody.restore(self.archive,self.root/'out-registry',self.root/'out-lineage',keyring=self.ring,backup_id=self.ident)
  recovered=LineageStore(self.root/'out-lineage');self.assertTrue(recovered.is_withdrawn(release['release_id']));self.assertEqual(recovered.dependencies(release['release_id'])['account_ids'],['account_synthetic']);self.assertFalse(list((self.root/'out-lineage'/'private').rglob('*.safetensors')))

if __name__=='__main__':unittest.main()
