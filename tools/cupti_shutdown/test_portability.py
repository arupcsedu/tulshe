"""Portable source/custody boundaries only; no native resource work."""
import hashlib,importlib.util,json,os,re,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent

def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

class PortabilityTests(unittest.TestCase):
 def test_c_and_headers_match_declared_public_source_pins(self):
  doc=json.loads((ROOT/'calibrated-source.json').read_bytes())
  self.assertEqual(len(doc['calibrated_c_h_files_sha256']),13)
  self.assertEqual(doc['unchanged_calibrated_c_h_files'],12);self.assertEqual(doc['normalizations']['early_capture.c']['removed_bytes'],27)
  self.assertEqual(sum(doc['public_c_h_files_sha256'][k]!=v for k,v in doc['calibrated_c_h_files_sha256'].items()),1)
  for name,wanted in doc['public_c_h_files_sha256'].items():
   with self.subTest(name=name):self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),wanted)
 def test_existing_public_helpers_stay_pinned(self):
  for name,wanted in {'build.py':'99416c51a39200453324a0400b6ec124874fffca404013adcaad5cc90038ebf8','receipt.py':'a8439230f76f754ee037ab7719fa8676bcee6c013fc97a0ec6d9439514578048','extract_sdk.py':'7f878b8152bda3144c2a4140c202063bd78c01417971f7b55de711388aa49db9'}.items():
   self.assertEqual(hashlib.sha256((ROOT.parent/'cupti_control'/name).read_bytes()).hexdigest(),wanted)
 def test_public_summary_is_narrow_numeric_metadata(self):
  raw=(ROOT/'native-control-summary.json').read_bytes();d=json.loads(raw)
  self.assertEqual((d['kernel_events'],d['main_readback'],d['atexit_readback'],d['qualified_control_kernel_union_ns']),(2,1,2,214432))
  self.assertEqual(d['dropped_total'],0);self.assertFalse(d['full_request_kernel_time_established']);self.assertFalse(d['model_request_qualified']);self.assertIsNone(d['actual_fiat_cost']);self.assertFalse(d['fresh_public_build_native_qualified'])
  for forbidden in (b'/raid/',b'GPU-',b'process_id',b'PID',b'owner',b'container_id'):
   self.assertNotIn(forbidden,raw)
 def test_new_tree_contains_no_binaries_caches_or_raw_receipts(self):
  for p in ROOT.rglob('*'):
   if p.is_file():
    self.assertFalse(p.read_bytes().startswith(b'\x7fELF'),str(p));self.assertNotIn(p.suffix,('.so','.pyc','.jsonl'));self.assertNotEqual(p.name,'capture.json')
 def test_0644_source_cli_and_0600_evidence_work_from_another_directory(self):
  test=load(ROOT/'independent/test_shutdown_verification.py','portable_shutdown_fake_bundle');r,e,o=test.bundle()
  with tempfile.TemporaryDirectory()as d:
   parent=Path(d);args=[]
   for name,value in [('receipt',r),('expected',e),('root-run',o)]:
    p=parent/(name+'.json');p.write_bytes(test.v.packed(value));p.chmod(0o600);args+=['--'+name,str(p),'--'+name+'-sha256',test.v.sha(p.read_bytes())]
   out=parent/'verified.json';cmd=[sys.executable,'-B',str(ROOT/'independent/shutdown_verification.py'),*args,'--output',str(out)]
   result=subprocess.run(cmd,cwd='/tmp',capture_output=True,text=True,timeout=10)
   self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertTrue(json.loads(out.read_text())['passed']);self.assertEqual(out.stat().st_mode&0o777,0o600)
   repeat=subprocess.run(cmd,cwd='/tmp',capture_output=True,text=True,timeout=10);self.assertNotEqual(repeat.returncode,0)
   (parent/'receipt.json').chmod(0o644);out.unlink();bad=subprocess.run(cmd,cwd='/tmp',capture_output=True,text=True,timeout=10);self.assertNotEqual(bad.returncode,0);self.assertFalse(out.exists())
 def test_generic_builder_uses_fresh_authenticated_receipts(self):
  b=load(ROOT/'build.py','portable_shutdown_build_source')
  self.assertEqual(b.HELPER,ROOT.parent/'cupti_control/build.py');self.assertNotIn('CUPTI_SHA',b.__dict__);self.assertNotIn('CRT_SHA',b.__dict__)
  text=(ROOT/'build.py').read_text();self.assertIn('crt_sha=digest(H.read_owned',text);self.assertIn('H.authenticate(sdk)',text);self.assertIn('compiled_outputs_executed',text)
 def test_nonprivate_output_parent_refused_before_any_compiler_execution(self):
  b=load(ROOT/'build.py','portable_shutdown_private_output')
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);sdk=root/'sdk';sdk.mkdir();(sdk/'verified-crt-supplement.json').write_bytes(b'{}');(sdk/'verified-crt-supplement.json').chmod(0o600);bad=root/'bad';bad.mkdir(mode=0o755)
   with patch.object(sys,'argv',['build.py','--sdk',str(sdk),'--driver-library','/system-driver','--output',str(bad/'build')]),patch.object(b.H,'authenticate',return_value=('a'*64,{})),patch.object(b,'system_input',return_value=(Path('/system-driver'),{})),patch.object(b.subprocess,'run',return_value=type('Version',(),{'stdout':'fake compiler\n'})())as command:
    with self.assertRaisesRegex(ValueError,'PRIVATE_CANONICAL_OUTPUT_PARENT_REQUIRED'):b.main()
    self.assertEqual(command.call_count,1);self.assertFalse((bad/'build').exists())
if __name__=='__main__':unittest.main()
