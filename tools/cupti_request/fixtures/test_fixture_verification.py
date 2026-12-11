"""Synthetic CPU fixture parser tests only; no Torch/CUDA imports."""
import copy,importlib.util,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fixture_parser_cpu',HERE/'fixture_verification.py');v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
def fixture():
 return {'schema_version':'tiny-torch-workload-v1','fixture_source_sha256':'a'*64,'torch_version':'2.8.0+cu128','cuda_runtime_version_text':'12.8','observed_device_class':'A100',
         **v.NUMERIC,'synchronized':True,'python_workload_completed':True,'wall_start_ns':100,'wall_finish_ns':200,'errors':[],'full_request_kernel_time_established':False,'whole_process_qualified':False}
class VerificationTests(unittest.TestCase):
 def test_exact_fixture(self):
  r=fixture();before=copy.deepcopy(r);result=v.verify_fixture(r,'a'*64);self.assertTrue(result['passed']);self.assertFalse(result['full_request_kernel_time_established']);self.assertEqual(r,before)
 def test_every_numeric_value_bool_or_wrong_number_rejected(self):
  for field in v.NUMERIC:
   for wrong in (True,-1,v.NUMERIC[field]+1,1.0):
    with self.subTest(field=field,wrong=wrong):
     r=fixture();r[field]=wrong
     with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
 def test_every_field_is_required_and_no_extras(self):
  for field in v.FIXTURE_KEYS:
   r=fixture();r.pop(field)
   with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
  r=fixture();r['raw_prompt']='forbidden'
  with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
 def test_flags_and_errors(self):
  for field in ('synchronized','python_workload_completed','full_request_kernel_time_established','whole_process_qualified'):
   for wrong in (0,1,None):
    r=fixture();r[field]=wrong
    with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
  r=fixture();r['errors']=['FAILED']
  with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
 def test_wrong_source_pin(self):
  for pin in ('b'*64,'a'*63,True):
   with self.assertRaises(v.Refused):v.verify_fixture(fixture(),pin)
 def test_wrong_clock(self):
  for start,end in ((200,100),(0,200),(1,180*10**9+2),(True,200)):
   r=fixture();r.update(wall_start_ns=start,wall_finish_ns=end)
   with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
 def test_wrong_abi_and_versions(self):
  for key,wrong in (('torch_version','2.9.0+cu128'),('cuda_runtime_version_text','13.0'),('schema_version','other'),('observed_device_class','H100')):
   r=fixture();r[key]=wrong
   with self.assertRaises(v.Refused):v.verify_fixture(r,'a'*64)
 def test_strict_json(self):
  for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b'[]\xff',b'',b'['):
   with self.assertRaises(v.Refused):v.strict(raw)
if __name__=='__main__':unittest.main()
