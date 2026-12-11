"""CPU-only public source/evidence/build boundary checks."""
import copy,hashlib,importlib.util,json,os,re,stat,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
B=load(HERE/'build.py','public_maya_build_tests')
V=load(HERE/'independent/maya_verification.py','public_maya_verifier_tests')
T=load(HERE/'independent/test_maya_verification.py','public_maya_synthetic_tests')

class Portability(unittest.TestCase):
 def test_source23_preserves_algorithms_with_only_recorded_trailing_whitespace(self):
  value=json.loads((HERE/'native-source-map.json').read_bytes());self.assertEqual(len(value['files']),23)
  for name,pin in value['files'].items():
   raw=(HERE/name).read_bytes();self.assertEqual(hashlib.sha256(raw).hexdigest(),pin['public_sha256']);self.assertFalse(pin['algorithm_changes']);self.assertFalse(re.search(rb'[ \t]+$',raw,re.M))
 def test_no_private_paths_real_gpu_ids_captured_logs_or_executable_artifacts(self):
  for path in HERE.rglob('*'):
   if not path.is_file()or'__pycache__'in path.parts:continue
   raw=path.read_bytes();self.assertNotIn(b'\x00',raw);self.assertNotIn(b'/'+b'raid/',raw);self.assertNotIn(b'/'+b'home/',raw);self.assertNotIn(path.suffix,('.so','.pyc','.wav','.mp4'))
   for match in re.findall(rb'GPU-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',raw):self.assertTrue(match.startswith(b'GPU-00000000-0000-0000-0000-0000000000')or match==b'GPU-ffffffff-ffff-ffff-ffff-ffffffffffff')
 def test_build_refuses_nonprivate_parent_before_authentication(self):
  with tempfile.TemporaryDirectory()as root:
   parent=Path(root);parent.chmod(0o755)
   args=['build.py','--sdk','/cpu-only','--python-sdk','/cpu-only','--crypto-library','/cpu-only','--manifest-root','/cpu-only','--project-root','/cpu-only','--gpu0-uuid','GPU-00000000-0000-0000-0000-000000000000','--driver-library','/cpu-only','--output',str(parent/'build')]
   with patch.object(B.os,'umask'),patch('sys.argv',args),patch.object(B.H,'authenticate',side_effect=AssertionError('must not authenticate')):
    with self.assertRaisesRegex(ValueError,'OWNED_PRIVATE_CANONICAL_BUILD_PARENT_REQUIRED'):B.main()
 def test_public_build_has_no_historical_host_extraction_receipt_requirement(self):
  source=(HERE/'build.py').read_text();self.assertIn('REQUEST.authenticate_python',source);self.assertIn('REQUEST.CATALOG_SHA',source);self.assertNotIn('EXACT_SDK_RECEIPTS_REQUIRED',source);self.assertNotIn('PYTHON_SHA=',source);self.assertNotIn('CRYPTO_RECEIPT_SHA=',source)
 def test_loaded_overlay_generator_substitution_refused_before_source_use(self):
  original=B.H.read_owned
  def changed(path,*args):
   if Path(path)==HERE/'prepare_overlay.py':return b'changed after import'
   return original(path,*args)
  with patch.object(B.H,'read_owned',side_effect=changed),self.assertRaisesRegex(ValueError,'LOADED_OVERLAY_SOURCE_CHANGED'):B.stock_source(Path('/not-read'),'GPU-00000000-0000-0000-0000-000000000000')
 def installed_fixture(self):
  payloads={name:('synthetic:'+name).encode()for name in('crypto/libcrypto.so.3','manifests/maya-wheel-manifest.json','manifests/maya-system-packages.json')}
  catalog=json.dumps({'files':{name:{'sha256':B.digest(raw),'size_bytes':len(raw)}for name,raw in payloads.items()}}).encode()
  def read(path):
   if Path(path).name=='compiler-inputs.json':return catalog
   return payloads[str(Path(path).relative_to('/synthetic'))]
  return payloads,catalog,read
 def test_authenticated_installed_payloads_support_distinct_python_receipts(self):
  _,catalog,read=self.installed_fixture();results=[]
  for name in ('a','b'):
   with patch.object(B.REQUEST,'authenticate_python',return_value=({'provenance':'synthetic','container_id':name*64},name*64)),patch.object(B.REQUEST,'CATALOG_SHA',B.digest(catalog)),patch.object(B.H,'read_owned',side_effect=read):results.append(B.authenticate_installed(Path('/synthetic/python'),Path('/synthetic/crypto/libcrypto.so.3'),Path('/synthetic/manifests')))
  self.assertNotEqual(results[0][1],results[1][1]);self.assertEqual(results[0][2:],results[1][2:])
 def test_crypto_or_manifest_payload_substitution_refused(self):
  for key in ('crypto/libcrypto.so.3','manifests/maya-wheel-manifest.json','manifests/maya-system-packages.json'):
   payloads,catalog,read=self.installed_fixture();payloads[key]=b'substitution'
   with self.subTest(key=key),patch.object(B.REQUEST,'authenticate_python',return_value=({},'0'*64)),patch.object(B.REQUEST,'CATALOG_SHA',B.digest(catalog)),patch.object(B.H,'read_owned',side_effect=read),self.assertRaisesRegex(ValueError,'INSTALLED_CRYPTO_OR_MANIFEST_CHANGED'):B.authenticate_installed(Path('/synthetic/python'),Path('/synthetic/crypto/libcrypto.so.3'),Path('/synthetic/manifests'))
 def private_bundle(self,folder):
  r,e,o,x=T.bundle();values=[r,e,o,x];names=['receipt','expected','root-run','input-expected'];args=[]
  raw=[V.packed(v)for v in values];o['receipt_sha256']=V.sha(raw[0]);raw[2]=V.packed(o)
  for name,data in zip(names,raw):
   path=folder/(name+'.json');path.write_bytes(data);path.chmod(0o600);args+=['--'+name,str(path),'--'+name+'-sha256',V.sha(data)]
  return args+['--output',str(folder/'verified.json')]
 def test_cli_accepts0644_git_sources_and0600_private_evidence(self):
  with tempfile.TemporaryDirectory()as root:
   folder=Path(root);folder.chmod(0o700);args=self.private_bundle(folder);V.main(args);out=json.loads((folder/'verified.json').read_bytes());self.assertTrue(out['passed']);self.assertFalse(out['model_request_qualified']);self.assertEqual(stat.S_IMODE((folder/'verified.json').stat().st_mode),0o600)
 def test_cli_public_evidence_is_refused_and_not_rewritten(self):
  with tempfile.TemporaryDirectory()as root:
   folder=Path(root);folder.chmod(0o700);args=self.private_bundle(folder);path=folder/'receipt.json';before=path.read_bytes();path.chmod(0o644)
   with self.assertRaises(ValueError):V.main(args)
   self.assertEqual(path.read_bytes(),before);self.assertFalse((folder/'verified.json').exists())
 def test_cli_output_is_exclusive(self):
  with tempfile.TemporaryDirectory()as root:
   folder=Path(root);folder.chmod(0o700);args=self.private_bundle(folder);out=folder/'verified.json';out.write_bytes(b'original');out.chmod(0o600)
   with self.assertRaises((ValueError,FileExistsError)):V.main(args)
   self.assertEqual(out.read_bytes(),b'original')

if __name__=='__main__':unittest.main()
