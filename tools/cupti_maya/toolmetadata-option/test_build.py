"""Inert additive build controls. No compiler, target output or GPU execution."""
import importlib.util,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location('portable_toolmetadata_build',HERE/'build.py');M=importlib.util.module_from_spec(s);s.loader.exec_module(M)
PROJECT=Path(os.environ.get('TULSHE_MAYA_TEST_PROJECT_ROOT',str(HERE.parents[2]))).resolve()
UUID='GPU-00000000-0000-0000-0000-000000000000'
class ToolMetadataBuild(unittest.TestCase):
 def test_exact_parent_and_five_option_sources_in_source_map(self):
  self.assertEqual(M.digest(M.BASE_PATH.read_bytes()),M.BASE_SHA);self.assertEqual(M.D.B.NAMES[-5:],M.OPTION_NAMES);self.assertEqual(len(M.D.B.NAMES),34)
 def test_wrong_parent_bytes_refused_before_execution(self):
  with tempfile.TemporaryDirectory()as root:
   p=Path(root)/'bad.py';p.write_bytes(b'raise AssertionError("must not execute")')
   with self.assertRaisesRegex(ValueError,'EXACT_PUBLISHED_DIAGNOSTIC_BUILD_REQUIRED'):M.load(p,'not-executed',M.BASE_SHA)
 def test_generator_replacement_refused_before_original_source_read(self):
  original=M.D.B.H.read_owned
  def changed(path,*args):return b'changed'if path==HERE/'prepare_toolmetadata_overlay.py'else original(path,*args)
  with patch.object(M.D.B.H,'read_owned',side_effect=changed),patch.object(M,'BASE_STOCK_SOURCE',side_effect=AssertionError('must not read')),self.assertRaisesRegex(ValueError,'LOADED_TOOL_METADATA_GENERATOR_CHANGED'):M.toolmetadata_stock_source(Path('/not-read'),UUID)
 def test_build_derivative_exactly_matches_standalone_generator(self):
  pins,adapter,constants,payloads=M.toolmetadata_stock_source(PROJECT,UUID);expected,base,inputs=M.G.source_payloads(PROJECT,UUID);self.assertEqual(payloads,expected);self.assertEqual(adapter,M.digest(M.D.B.H.packed(pins)));self.assertEqual(constants,inputs['manifest_constants']);self.assertEqual([n for n in payloads if payloads[n]!=base[n]],[M.G.ENGINE])
if __name__=='__main__':unittest.main()
