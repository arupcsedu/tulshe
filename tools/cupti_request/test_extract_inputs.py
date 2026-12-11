"""Synthetic Docker data only; no daemon, CUDA or installed library execution."""
import hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('installed_input_extractor',HERE/'extract_inputs.py');M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
class FakeDocker:
 def __init__(self,ident):
  self.ident=ident;self.calls=[];self.changed=False;self.running=False;self.wrong=False;self.corrupt=False
  self.rows={};self.payloads={}
  names=['python/include/file'+str(i)+'.h'for i in range(191)]+['python/lib/libpython3.11.so.1.0','crypto/libcrypto.so.3','manifests/maya-wheel-manifest.json','manifests/maya-system-packages.json']
  for name in names:
   data=('synthetic:'+name).encode();target='/opt/synthetic/'+name
   self.rows[name]={'container_path':target,'sha256':hashlib.sha256(data).hexdigest(),'size_bytes':len(data)};self.payloads[target]=data
 def inspect(self,ident):
  self.calls.append(('GET','inspect',ident));epoch=2 if self.changed and len([x for x in self.calls if x[1]=='inspect'])>1 else 1
  return {'Id':ident,'Image':('sha256:'+'0'*64)if self.wrong else M.E.IMAGE,'State':{'Running':self.running,'Paused':False,'Pid':0,'FinishedAt':epoch},'RestartCount':0,'Config':{},'HostConfig':{},'Mounts':[]}
 def payload(self,ident,target):
  self.calls.append(('GET','archive',ident));return b'changed'if self.corrupt else self.payloads[target]
class Extraction(unittest.TestCase):
 def run_fake(self,fake,root):
  with patch.object(M,'catalog',return_value={'files':fake.rows}):return M.extract(fake,fake.ident,root/'output')
 def test_catalog_closes_exact_installed_image_payloads(self):
  c=M.catalog();self.assertEqual(len(c['files']),195);self.assertEqual(sum(n.startswith('python/')for n in c['files']),192)
  self.assertNotIn('container_id',c);self.assertNotIn('verified_sha256',c)
 def test_new_stopped_container_ids_of_same_image_are_accepted(self):
  for ident in ('a'*64,'b'*64):
   with tempfile.TemporaryDirectory()as d:
    root=Path(d);root.chmod(0o700);fake=FakeDocker(ident);x=self.run_fake(fake,root)
    self.assertTrue(x['passed']);self.assertEqual(x['payloads'],195);self.assertTrue(all(c[0]=='GET'for c in fake.calls))
    self.assertEqual(json.loads((root/'output/verified.json').read_text())['container_before']['id'],ident)
    self.assertEqual((root/'output/python/lib/libpython3.11.so.1.0').stat().st_mode&0o777,0o600)
 def test_stable_stopped_identity_is_required(self):
  for attr,code in [('running','EXACT_ALREADY_STOPPED_IMAGE_CONTAINER_REQUIRED'),('wrong','EXACT_ALREADY_STOPPED_IMAGE_CONTAINER_REQUIRED'),('changed','STOPPED_CONTAINER_EPOCH_CHANGED'),('corrupt','EXACT_INSTALLED_INPUT_PAYLOAD_REQUIRED')]:
   with self.subTest(attr=attr),tempfile.TemporaryDirectory()as d:
    root=Path(d);root.chmod(0o700);fake=FakeDocker('a'*64);setattr(fake,attr,True)
    with self.assertRaisesRegex(ValueError,code):self.run_fake(fake,root)
    self.assertFalse((root/'output/verified.json').exists())
 def test_existing_output_is_never_adopted(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);root.chmod(0o700);(root/'output').mkdir(mode=0o700)
   with self.assertRaises(FileExistsError):self.run_fake(FakeDocker('a'*64),root)
 def test_partial_id_is_rejected_before_docker(self):
  with tempfile.TemporaryDirectory()as d:
   fake=FakeDocker('a'*12)
   with self.assertRaisesRegex(ValueError,'EXPLICIT_FULL_CONTAINER_ID_REQUIRED'):self.run_fake(fake,Path(d))
   self.assertFalse(fake.calls)
 def test_readonly_endpoint_closure(self):
  with self.assertRaisesRegex(ValueError,'READONLY_CONTAINER_ENDPOINT_REQUIRED'):M.ReadOnlyInputs().get('/images/json',1)
 def test_extracted_verified_receipt_does_not_supply_payload_authority(self):
  c=M.catalog();name=next(iter(c['files']));self.assertRegex(c['files'][name]['sha256'],'^[a-f0-9]{64}$')
  self.assertTrue(all(set(p)=={'container_path','sha256','size_bytes'}for p in c['files'].values()))
if __name__=='__main__':unittest.main()
