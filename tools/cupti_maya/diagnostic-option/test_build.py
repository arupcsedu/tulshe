"""Inert additive-build provenance controls. Never compiles or runs outputs."""
import hashlib,importlib.util,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location('public_diagnostic_build',HERE/'build.py');M=importlib.util.module_from_spec(s);s.loader.exec_module(M)
PROJECT=Path(os.environ.get('TULSHE_MAYA_TEST_PROJECT_ROOT',str(HERE.parents[2]))).resolve()
UUID='GPU-00000000-0000-0000-0000-000000000000'
class DiagnosticBuild(unittest.TestCase):
 def test_published_build_source_is_exact_and_three_option_sources_are_recorded(self):
  self.assertEqual(M.digest(M.BASE_PATH.read_bytes()),M.BASE_SHA);self.assertEqual(M.B.NAMES[-3:],('diagnostic-option/build.py','diagnostic-option/prepare_diagnostic_overlay.py','diagnostic-option/failure_diagnostic.py'))
 def test_wrong_base_bytes_refused_before_execution(self):
  with tempfile.TemporaryDirectory()as root:
   p=Path(root)/'base.py';p.write_bytes(b'raise AssertionError("must not execute")')
   with self.assertRaisesRegex(ValueError,'EXACT_PUBLISHED_BASE_BUILD_REQUIRED'):M.load(p,'not-executed',M.BASE_SHA)
 def test_generator_replacement_refused_before_stock_source_use(self):
  original=M.B.H.read_owned
  def changed(path,*args):return b'changed generator'if path==HERE/'prepare_diagnostic_overlay.py'else original(path,*args)
  with patch.object(M.B.H,'read_owned',side_effect=changed),patch.object(M,'BASE_STOCK_SOURCE',side_effect=AssertionError('must not read stock')),self.assertRaisesRegex(ValueError,'LOADED_DIAGNOSTIC_GENERATOR_CHANGED'):M.diagnostic_stock_source(Path('/not-read'),UUID)
 def test_diagnostic_build_derivative_matches_standalone_generator(self):
  pins,adapter,constants,payloads=M.diagnostic_stock_source(PROJECT,UUID);expected,base,inputs=M.G.source_payloads(PROJECT,UUID);self.assertEqual(payloads,expected);self.assertEqual(adapter,M.digest(M.B.H.packed(pins)));self.assertEqual(constants,inputs['manifest_constants']);self.assertEqual([n for n in payloads if payloads[n]!=base[n]],[M.G.ENGINE])

if __name__=='__main__':unittest.main()
