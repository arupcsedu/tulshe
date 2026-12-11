"""Portable source/build custody checks; no GPU libraries are loaded."""
import importlib.util,os,re,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('portable_source_build',ROOT/'build.py');builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
class Portability(unittest.TestCase):
 def test_private_build_parent_required_before_sdk_or_compiler(self):
  with tempfile.TemporaryDirectory()as d:
   parent=Path(d);parent.chmod(0o755)
   with patch.object(sys,'argv',['build.py','--sdk',str(parent/'sdk'),'--output',str(parent/'build'),'--driver-library',str(parent/'driver')]),patch.object(builder.H,'authenticate')as authenticate,self.assertRaises(ValueError):builder.main()
   authenticate.assert_not_called();self.assertFalse((parent/'build').exists())
 def test_helper_bytes_are_pinned_before_any_execution(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d)/'untrusted.py';p.write_text("raise AssertionError('must never execute')\n");p.chmod(0o600)
   with patch.object(builder,'HELPER',p),self.assertRaisesRegex(ValueError,'SEALED_HELPER_REQUIRED_BEFORE_EXEC'):builder.helper()
 def test_writable_driver_link_input_refused(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d)/'not-a-driver.so';p.write_bytes(b'not an ELF');p.chmod(0o666)
   with self.assertRaises(ValueError):builder.system_input(p)
 def test_production_source_has_no_host_paths_real_gpu_ids_or_historical_receipt_pins(self):
  files=[ROOT/name for name in builder.NAMES]+[ROOT/'independent/mixed_numeric.py',ROOT/'independent/mixed_verification.py']
  for path in files:
   raw=path.read_bytes();self.assertNotIn(b'/'+b'raid/',raw);self.assertNotIn(b'.data/'+b'remaining-',raw)
   for identifier in re.findall(rb'GPU-[a-fA-F0-9-]{36}',raw):self.assertTrue(identifier.startswith(b'GPU-00000000-0000-0000-0000-'),path.name)
  source=(ROOT/'build.py').read_text();self.assertNotIn('CUPTI_SHA=',source);self.assertNotIn('CRT_SHA=',source)
if __name__=='__main__':unittest.main()
