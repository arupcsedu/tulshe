"""Portable build authentication with synthetic payloads; no compiler/GPU calls."""
import hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('portable_request_build',HERE/'build.py');M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
class BuildInputs(unittest.TestCase):
 def synthetic(self,ident):
  files={};payloads={}
  for i in range(192):
   name='include/file'+str(i)+'.h';data=('synthetic:'+name).encode();files[name]={'sha256':hashlib.sha256(data).hexdigest(),'size_bytes':len(data)};payloads[name]=data
  catalog={'files':{'python/'+n:v for n,v in files.items()}}
  manifest={'image':M.H.IMAGE,'gpu_calls':0,'container_stopped':True,'container_preserved':True,'container_id':ident,'files':files,'provenance':'Synthetic test only'}
  packed=json.dumps(catalog).encode();data={'catalog':packed,'verified.json':json.dumps(manifest).encode(),**payloads}
  def read(path,*args):return data['catalog']if Path(path).name=='compiler-inputs.json'else data[str(path.relative_to(Path('/synthetic')))]
  return data,read,hashlib.sha256(packed).hexdigest()
 def test_different_receipt_container_ids_keep_same_payload_authority(self):
  results=[]
  for ident in ('a'*64,'b'*64):
   _,read,wanted=self.synthetic(ident)
   with patch.object(M,'CATALOG_SHA',wanted),patch.object(M.H,'read_owned',side_effect=read):results.append(M.authenticate_python(Path('/synthetic')))
  self.assertEqual(results[0][0]['files'],results[1][0]['files']);self.assertNotEqual(results[0][1],results[1][1])
 def test_payload_substitution_is_refused(self):
  data,read,wanted=self.synthetic('a'*64);data['include/file0.h']=b'changed'
  with patch.object(M,'CATALOG_SHA',wanted),patch.object(M.H,'read_owned',side_effect=read):
   with self.assertRaisesRegex(ValueError,'PYTHON_EXTRACTION_CHANGED'):M.authenticate_python(Path('/synthetic'))
 def test_missing_file_closure_is_refused(self):
  data,read,wanted=self.synthetic('a'*64);x=json.loads(data['verified.json']);x['files'].pop('include/file0.h');data['verified.json']=json.dumps(x).encode()
  with patch.object(M,'CATALOG_SHA',wanted),patch.object(M.H,'read_owned',side_effect=read):
   with self.assertRaisesRegex(ValueError,'EXACT_INSTALLED_PYTHON_FILE_CLOSURE'):M.authenticate_python(Path('/synthetic'))
 def test_git_source_modes_and_writable_source_refusal(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d)/'source.py';p.write_bytes(b'x');p.chmod(0o644);self.assertEqual(M.H.read_owned(p),b'x');p.chmod(0o666)
   with self.assertRaisesRegex(ValueError,'UNTRUSTED_PRIVATE_BUILD_INPUT'):M.H.read_owned(p)
if __name__=='__main__':unittest.main()
