"""Synthetic rights lineage, real signature retirement and safe import tests."""
import base64,copy,hashlib,json,os,struct,tempfile,unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
from .lineage import LineageStore,LineageError,scan_safetensors
from .pipeline import digest,packed,TrainingError,write_json
from .pretrained_registry import Registry
from .pretrained import MODEL,BASE_DIGEST

TARGET='model.layers.0.self_attn.q_proj'
def adapter(value=.1,dtype='F32',overlap=False):
 width={'F32':4,'F16':2,'BF16':2}[dtype];blob=struct.pack('<f' if dtype=='F32' else '<e',value) if dtype!='BF16' else struct.pack('<H',0x3f80)
 count=2*576;data=blob*(count*2);header={TARGET+'.lora_A':{'dtype':dtype,'shape':[2,576],'data_offsets':[0,width*count]},TARGET+'.lora_B':{'dtype':dtype,'shape':[576,2],'data_offsets':[0 if overlap else width*count,width*count*2]}}
 encoded=packed(header);return struct.pack('<Q',len(encoded))+encoded+data

class LineageTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.store=LineageStore(self.root/'lineage')
 def tearDown(self):self.temp.cleanup()
 def dataset(self,namespace='public-synthetic',source='asset_synthetic',account=None):
  private=namespace!='public-synthetic';manifest={'dataset_id':'synthetic_'+source,'version':'1.0.0','license':'CC0-1.0','purpose':'training','rights_approved':True,'consent_required':private,'consent_granted':private,'region':'us','retention':'explicit-per-object','workspace_namespace':namespace,'provenance':'Synthetic test bytes only','train':['synthetic train '+source],'evaluation':['synthetic heldout '+source]}
  objects=[{'object_id':'object_'+source,'source_id':source,'account_id':account,'sha256':hashlib.sha256(('synthetic source '+source).encode()).hexdigest(),'sample_sha256':[hashlib.sha256(value.encode()).hexdigest() for value in manifest['train']+manifest['evaluation']],'workspace_namespace':namespace,'region':'us','retain_until':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),'license':'CC0-1.0','rights_approved':True,'rights_evidence':'rights_synthetic','training_consent':private,'consent_required':private,'consent_evidence':'consent_synthetic' if private else None}]
  return manifest,objects
 def registered(self,registry,data,ident):
  manifest={'release_id':ident,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,'dataset_digest':data,'workspace_namespace':'public-synthetic','adapter_sha256':hashlib.sha256(adapter()).hexdigest()}
  folder=registry.path(ident);folder.mkdir(parents=True);(folder/'adapter.safetensors').write_bytes(adapter());write_json(folder/'manifest.json',{'manifest':manifest,'signature':base64.b64encode(registry.key.sign(packed(manifest))).decode(),'algorithm':'Ed25519'})
  return manifest
 def test_source_to_real_signed_release_retirement_and_unrelated_release_survives(self):
  registry=Registry(self.root/'registry');manifest,objects=self.dataset();dataset=self.store.register_dataset(manifest,objects)
  related='pretrained-release-'+'1'*16;unrelated='pretrained-release-'+'2'*16
  self.registered(registry,dataset,related);self.registered(registry,'e'*64,unrelated)
  self.store.index_release(registry,related,dataset,'public-synthetic')
  self.assertEqual(self.store.dependencies(related)['source_ids'],['asset_synthetic']);self.assertFalse(self.store.is_withdrawn(related))
  withdrawn=self.store.withdraw_source(source_id='asset_synthetic',event_id='asset-delete-synthetic')
  self.assertEqual(withdrawn['affected_dataset_digests'],[dataset]);self.assertTrue(self.store.is_withdrawn(related));self.assertFalse(self.store.is_withdrawn(unrelated))
  self.assertEqual(self.store.withdraw_source(source_id='asset_synthetic',event_id='asset-delete-synthetic'),withdrawn)
  self.assertEqual(self.store.apply_withdrawals(registry)['retired_releases'],[related])
  with self.assertRaises(TrainingError):registry.read(related)
  self.assertEqual(registry.read(unrelated)['release_id'],unrelated);self.assertFalse(self.store.dependencies(unrelated)['indexed'])
  self.assertEqual(self.store.apply_withdrawals(registry)['pending'],[]);self.assertEqual(LineageStore(self.store.root).retired_release_ids(),[related])
 def test_per_object_rights_consent_namespace_region_retention_and_exact_sample_mapping(self):
  manifest,objects=self.dataset('workspace_one',account='account_one')
  for field,value in [('rights_approved',False),('rights_evidence',None),('training_consent',False),('consent_evidence',None),('region','eu'),('workspace_namespace','workspace_other'),('retain_until','2000-01-01T00:00:00Z'),('sample_sha256',['0'*64])]:
   bad=copy.deepcopy(objects);bad[0][field]=value
   with self.subTest(field=field),self.assertRaises(LineageError):self.store.register_dataset(manifest,bad)
  ident=self.store.register_dataset(manifest,objects);self.assertEqual(ident,digest(manifest))
  bad=copy.deepcopy(objects);bad[0]['sha256']='f'*64
  with self.assertRaises(LineageError):self.store.register_dataset(manifest,bad)
  another=copy.deepcopy(manifest);another['version']='2.0.0'
  with self.assertRaises(LineageError):self.store.register_dataset(another,bad)
  serialized=(self.store.root/'index.json').read_text();self.assertNotIn(manifest['train'][0],serialized);self.assertNotIn(manifest['evaluation'][0],serialized)
 def test_account_withdrawal_failed_registry_retry_and_future_enrollment_denied(self):
  manifest,objects=self.dataset('workspace_one',account='account_one');ident=self.store.register_dataset(manifest,objects)
  result=self.store.withdraw_account('account_one',event_id='delete-account-synthetic');self.assertEqual(result['affected_dataset_digests'],[ident])
  class Broken:
   def retire_dataset(self,value):raise RuntimeError('Synthetic retry condition')
  with self.assertRaises(RuntimeError):self.store.apply_withdrawals(Broken())
  self.assertEqual(self.store._state()['pending'],[ident])
  with self.assertRaises(LineageError):self.store.register_dataset(manifest,objects)
  class Recovery:
   def retire_dataset(self,value):return []
  self.assertFalse(self.store.apply_withdrawals(Recovery())['pending'])
  with self.assertRaises(LineageError):self.store.withdraw_source(source_id='different_source',event_id='delete-account-synthetic')
 def test_retention_expiry_and_signed_index_tamper(self):
  manifest,objects=self.dataset();ident=self.store.register_dataset(manifest,objects)
  self.assertEqual(self.store.expire(datetime.now(timezone.utc)+timedelta(days=2))[0]['affected_dataset_digests'],[ident])
  path=self.store.root/'index.json';value=json.loads(path.read_text());value['manifest']['datasets'][ident]['retired']=False;path.write_text(json.dumps(value))
  with self.assertRaises(LineageError):self.store.dependencies('unknown')
 def test_safetensor_header_shape_payload_finiteness_and_no_pickle(self):
  for dtype in ['F32','F16','BF16']:self.assertEqual(scan_safetensors(adapter(dtype=dtype),rank=2,targets=[TARGET])['tensor_count'],2)
  for data in [b'\x80\x04pickle-not-allowed',adapter(float('nan')),adapter(float('inf')),adapter(overlap=True),adapter()+b'trailing',struct.pack('<Q',1048577)+b'{}']:
   with self.subTest(length=len(data)),self.assertRaises(LineageError):scan_safetensors(data,rank=2,targets=[TARGET])
  with self.assertRaises(LineageError):scan_safetensors(adapter(),rank=4,targets=[TARGET])
  with self.assertRaises(LineageError):scan_safetensors(adapter(),rank=2,targets=['unapproved_target'])
 def test_private_encrypted_quarantine_default_disabled_promotion_namespace_and_withdrawal(self):
  manifest,objects=self.dataset('workspace_one',account='account_one');dataset=self.store.register_dataset(manifest,objects)
  path=self.root/'adapter.safetensors';path.write_bytes(adapter());metadata={'schema_version':'1.0.0','workspace_namespace':'workspace_one','dataset_digest':dataset,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,'license':'CC0-1.0','rights_evidence':'rights_synthetic','rank':2,'targets':[TARGET],'adapter_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
  record=self.store.quarantine_adapter('workspace_one',path,metadata);self.assertEqual(record['state'],'quarantined')
  encrypted=list((self.store.root/'private').rglob('adapter.encrypted'));self.assertEqual(len(encrypted),1);self.assertNotIn(path.read_bytes(),encrypted[0].read_bytes());self.assertFalse(list((self.store.root/'private').rglob('*.safetensors')))
  self.assertEqual(self.store.quarantine_adapter('workspace_one',path,metadata),record)
  with self.assertRaises(LineageError):self.store.promote_private(record['import_id'],'workspace_one',approved=True)
  with patch.dict(os.environ,{'TULSHE_PRIVATE_ADAPTER_PROMOTION':'1'}):
   with self.assertRaises(LineageError):self.store.promote_private(record['import_id'],'workspace_other',approved=True)
   release=self.store.promote_private(record['import_id'],'workspace_one',approved=True)
   self.assertFalse(release['serve_enabled']);self.assertFalse(release['production_eligible']);self.assertEqual(self.store.dependencies(release['release_id'])['account_ids'],['account_one'])
   self.store.withdraw_account('account_one',event_id='delete-account')
   self.assertTrue(self.store.is_withdrawn(release['release_id']))
   with self.assertRaises(LineageError):self.store.promote_private(record['import_id'],'workspace_one',approved=True)
  pickle=self.root/'weights.pkl';pickle.write_bytes(b'unsafe')
  with self.assertRaises(LineageError):self.store.quarantine_adapter('workspace_one',pickle,metadata)
 def test_atomic_parallel_idempotent_registration_and_no_orphan_candidates(self):
  manifest,objects=self.dataset()
  with ThreadPoolExecutor(4) as pool:results=list(pool.map(lambda _:LineageStore(self.store.root).register_dataset(manifest,objects),range(12)))
  self.assertEqual(len(set(results)),1);self.assertEqual(len(self.store._state()['datasets']),1)
  self.assertFalse(list(self.store.root.rglob('*.tmp')));self.assertFalse(list(self.store.root.rglob('candidate-*')))

if __name__=='__main__':unittest.main()
