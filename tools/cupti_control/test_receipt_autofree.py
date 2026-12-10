"""Fake CPU fixture acceptance/refusal; never GPU evidence."""
import copy,importlib.util,json,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('autofree_candidate',HERE/'receipt_autofree.py');v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
spec=importlib.util.spec_from_file_location('public_profile_synthetic_fixtures',HERE/'_synthetic_profile_fixtures.py');synthetic=importlib.util.module_from_spec(spec);spec.loader.exec_module(synthetic)

def fixture():
 r,e,o=synthetic.autofree_fixture();checksum=v.sha(v.packed(r));o['receipt_sha256']=checksum
 return r,e,o,checksum

class AutoFreeVerifier(unittest.TestCase):
 def test_fake_positive(self):
  r,e,o,s=fixture();before=copy.deepcopy(r);result=v.verify_record(r,e,o,s)
  self.assertTrue(result['passed']);self.assertTrue(result['control_capture_complete']);self.assertFalse(result['full_request_kernel_time_established']);self.assertEqual(result['metrics']['kernel_events'],12)
  self.assertEqual(r,before);self.assertEqual(result['schema_version'],'independent-cupti-autofree-control-verification-v1')
 def test_original_flag_zero_refused(self):
  r,e,o,_=fixture();r['graph_instantiation']['flags']=0;s=v.sha(v.packed(r));o['receipt_sha256']=s
  with self.assertRaises(v.Refused):v.verify_record(r,e,o,s)
 def test_frozen_sources(self):
  self.assertEqual(v.sha((HERE/'receipt.py').read_bytes()),v.V1_SHA);self.assertEqual(v.sha((HERE/'receipt_v2.py').read_bytes()),v.V2_SHA)
def mutation_case(change):
 def case(self):
  r,e,o,_=fixture();change(r);s=v.sha(v.packed(r));o['receipt_sha256']=s
  with self.assertRaises(v.Refused):v.verify_record(r,e,o,s)
 return case
cases={
 'wrong_schema':lambda r:r.__setitem__('schema_version','tulshe-cupti-control-v1'),
 'wrong_mode':lambda r:r.__setitem__('mode','eager'),
 'extra_top':lambda r:r.__setitem__('prompt','forbidden'),
 'missing_observation':lambda r:r.pop('graph_instantiation'),
 'extra_instantiation':lambda r:r['graph_instantiation'].__setitem__('name','forbidden'),
 'zero_calls':lambda r:r['graph_instantiation'].__setitem__('calls',0),
 'twice_calls':lambda r:r['graph_instantiation'].__setitem__('calls',2),
 'bool_calls':lambda r:r['graph_instantiation'].__setitem__('calls',True),
 'flag_zero':lambda r:r['graph_instantiation'].__setitem__('flags',0),
 'flag_two':lambda r:r['graph_instantiation'].__setitem__('flags',2),
 'bool_flag':lambda r:r['graph_instantiation'].__setitem__('flags',True),
 'failed_instantiation':lambda r:r['graph_instantiation'].__setitem__('result',1),
 'bool_result':lambda r:r['graph_instantiation'].__setitem__('result',False),
 'wrong_graph':lambda r:r['kernels'][0].__setitem__('graph_id',900),
 'missing_kernel':lambda r:r['kernels'].pop(),
 'wrong_device':lambda r:r['kernels'][0].__setitem__('device_id',1),
 'dropped_records':lambda r:r['drop_reads'][0].__setitem__('value',1),
 'outstanding_buffer':lambda r:r['buffers'].__setitem__('outstanding',1),
 'cancelled':lambda r:r['lifecycle'].__setitem__('cancelled',True),
 'incorrect_union':lambda r:r.__setitem__('qualified_control_kernel_union_ns',9999),
 'full_request_claim':lambda r:r.__setitem__('full_request_kernel_time_established',True),
 'source_unpinned':lambda r:r.__setitem__('source_sha256','f'*64),
}
for name,change in cases.items():setattr(AutoFreeVerifier,'test_refuse_'+name,mutation_case(change))
if __name__=='__main__':unittest.main()
