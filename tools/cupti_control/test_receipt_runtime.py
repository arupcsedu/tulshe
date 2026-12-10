"""Synthetic CPU fixtures only. No actual CUDA or operator custody authority."""
import copy,hashlib,importlib.util,json,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('runtime_candidate',HERE/'receipt_runtime.py');v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)

spec=importlib.util.spec_from_file_location('public_profile_synthetic_fixtures',HERE/'_synthetic_profile_fixtures.py');synthetic=importlib.util.module_from_spec(spec);spec.loader.exec_module(synthetic)

def fixture(mode='eager'):
 record,expected,outcome=synthetic.runtime_fixture(mode);checksum=v.sha(v.packed(record));outcome['receipt_sha256']=checksum
 return record,expected,outcome,checksum

def verify(record,expected=None,outcome=None):
 _r,e,o,_sha=fixture('captured_graph'if record['mode']=='captured_graph'else'eager');o['mode']=record['mode'];checksum=v.sha(v.packed(record));o['receipt_sha256']=checksum
 return v.verify_record(record,expected or e,outcome or o,checksum)

class RuntimeVerifier(unittest.TestCase):
 def test_cpu_samples_all_frozen_checks(self):
  for mode,count in (('eager',16),('captured_graph',12)):
   with self.subTest(mode=mode):
    r,e,o,s=fixture(mode);before=copy.deepcopy(r);result=v.verify_record(r,e,o,s)
    self.assertTrue(result['passed']);self.assertTrue(result['control_capture_complete']);self.assertFalse(result['full_request_kernel_time_established'])
    self.assertEqual(result['metrics']['kernel_events'],count);self.assertEqual(r,before)
    self.assertEqual(result['schema_version'],'independent-cupti-runtime-control-verification-v1')
    self.assertIn('frozen_v1_evaluation_of_normalized_runtime_view',result);self.assertNotIn('frozen_v1_evaluation_of_original_record',result)
 def test_runtime_only_aliases(self):
  for mode in ('eager','captured_graph'):
   r,_,_,_=fixture(mode);mapping={}
   for row in r['launches']:
    mapping[(row['context_id'],row['driver_correlation_id'])]=row['runtime_correlation_id'];row.update(correlation_id=row['runtime_correlation_id'],driver_correlation_id=0,driver_cbid=0,driver_exit_sequence=0)
   for kernel in r['kernels']:kernel['correlation_id']=mapping[(kernel['context_id'],kernel['correlation_id'])]
   result=verify(r);self.assertEqual(result['runtime_alias_validation']['runtime_only_logical_launches'],len(r['launches']))
 def test_runtime_correlation_activity(self):
  r,_,_,_=fixture('captured_graph');mapping={(l['context_id'],l['driver_correlation_id']):l['runtime_correlation_id']for l in r['launches']}
  for k in r['kernels']:k['correlation_id']=mapping[(k['context_id'],k['correlation_id'])]
  result=verify(r);self.assertEqual(result['runtime_alias_validation']['kernel_records_requiring_alias_normalization'],12)
 def test_context_helper_status(self):
  r,_,_,_=fixture();r['api_results'].insert(15,{'ordinal':0,'operation':'RUNTIME_CONTEXT_ID_ERROR','status':0})
  for i,row in enumerate(r['api_results']):row['ordinal']=i
  self.assertEqual(verify(r)['runtime_alias_validation']['runtime_context_resolutions'],1)
 def test_frozen_sources_are_unchanged(self):
  self.assertEqual(v.sha((HERE/'receipt.py').read_bytes()),v.V1_SHA);self.assertEqual(v.sha((HERE/'receipt_v2.py').read_bytes()),v.V2_SHA)

# Each mutation is a distinct unittest, so all reject paths appear in counts.
def mutate_test(mode,change):
 def case(self):
  r,_,_,_=fixture(mode);change(r)
  with self.assertRaises(v.Refused):verify(r)
 return case

def launch(key,value,index=0):return lambda r:r['launches'][index].__setitem__(key,value)
def field(parent,key,value):return lambda r:r[parent].__setitem__(key,value)
def top(key,value):return lambda r:r.__setitem__(key,value)
CASES={
 'wrong_native_schema':top('schema_version','tulshe-cupti-control-v1'),
 'unknown_mode':top('mode','tail'),
 'missing_runtime':lambda r:r.pop('runtime_api'),
 'extra_top':top('prompt','forbidden'),
 'wrong_runtime_version':field('runtime_api','version',13000),
 'bool_runtime_version':field('runtime_api','version',True),
 'bool_callback_count':field('runtime_api','entry_callbacks',True),
 'missing_runtime_exit':field('runtime_api','exit_callbacks',15),
 'extra_runtime_pairs':lambda r:r['runtime_api'].update(entry_callbacks=17,exit_callbacks=17),
 'context_not_reset':field('runtime_api','context_reset_confirmed',False),
 'integer_context_reset':field('runtime_api','context_reset_confirmed',1),
 'runtime_extra_field':field('runtime_api','kernel_name','forbidden'),
 'instantiate_eager':lambda r:r['graph_instantiation'].update(calls=1,flags=1),
 'bool_instantiate':field('graph_instantiation','calls',False),
 'instantiate_unknown_field':field('graph_instantiation','anything',1),
 'no_runtime_alias':launch('runtime_correlation_id',0),
 'runtime_alias_bool':launch('runtime_correlation_id',True),
 'runtime_alias_abi_overflow':launch('runtime_correlation_id',1<<32),
 'canonical_not_driver':launch('correlation_id',1000),
 'wrong_runtime_cbid':launch('runtime_cbid',311),
 'wrong_driver_cbid':launch('driver_cbid',514),
 'missing_driver_sequence':launch('driver_exit_sequence',0),
 'driver_before_runtime':lambda r:r['launches'][0].__setitem__('driver_exit_sequence',r['launches'][0]['runtime_entry_sequence']-1),
 'driver_after_runtime':lambda r:r['launches'][0].__setitem__('driver_exit_sequence',r['launches'][0]['runtime_exit_sequence']+1),
 'runtime_reverse':lambda r:r['launches'][0].__setitem__('runtime_exit_sequence',r['launches'][0]['runtime_entry_sequence']),
 'runtime_sequence_bool':launch('runtime_entry_sequence',True),
 'sequence_reused':lambda r:r['launches'][1].__setitem__('runtime_entry_sequence',r['launches'][0]['runtime_entry_sequence']),
 'alias_reused':lambda r:r['launches'][1].__setitem__('runtime_correlation_id',r['launches'][0]['runtime_correlation_id']),
 'cross_domain_alias_ambiguous':lambda r:r['launches'][1].__setitem__('runtime_correlation_id',r['launches'][0]['driver_correlation_id']),
 'driverless_nonzero_cbid':lambda r:r['launches'][0].update(driver_correlation_id=0,correlation_id=1000,driver_exit_sequence=0),
 'driverless_nonzero_sequence':lambda r:r['launches'][0].update(driver_correlation_id=0,correlation_id=1000,driver_cbid=0),
 'launch_extra':launch('function_name','forbidden'),
 'missing_launch':lambda r:r['launches'].pop(),
 'extra_launch':lambda r:r['launches'].append(copy.deepcopy(r['launches'][0])),
 'unmatched_kernel':lambda r:r['kernels'][0].__setitem__('correlation_id',999999),
 'wrong_kernel_context':lambda r:r['kernels'][0].__setitem__('context_id',77),
 'kernel_bad_clock':lambda r:r['kernels'][0].__setitem__('end_ns',999999),
 'kernel_wrong_stream':lambda r:r['kernels'][0].__setitem__('stream_id',77),
 'nonzero_drops':lambda r:r['drop_reads'][0].__setitem__('value',1),
 'missing_drop_read':lambda r:r['drop_reads'].pop(),
 'unclosed_buffer':field('buffers','outstanding',1),
 'producer_false':top('control_passed',False),
 'claim_full_request':top('full_request_kernel_time_established',True),
 'declared_union_false':top('qualified_control_kernel_union_ns',999999),
 'late_launch':top('late_launches',1),
 'interrupted':field('lifecycle','cancelled',True),
 'not_synced':field('lifecycle','native_sync_confirmed',False),
 'inexact_sdk_abi':field('sdk','header_api_version',27),
 'wrong_gpu':field('hardware','physical_device',0),
 'api_failure':lambda r:r['api_results'][5].__setitem__('status',1),
 'api_unknown':lambda r:r['api_results'][5].__setitem__('operation','UNKNOWN'),
 'api_ordinal':lambda r:r['api_results'][5].__setitem__('ordinal',4),
 'api_missing_runtime_enable':lambda r:r['api_results'][5].__setitem__('operation','RUNTIME_STREAM_ID_ERROR'),
 'api_duplicate_runtime_enable':lambda r:r['api_results'][6].__setitem__('operation','ENABLE_RUNTIME_CALLBACKS_FAILED'),
 'api_wrong_runtime_order':lambda r:r['api_results'][5].__setitem__('operation','DISABLE_RUNTIME_CALLBACKS_FAILED'),
}
for name,change in CASES.items():setattr(RuntimeVerifier,'test_refuse_'+name,mutate_test('eager',change))
GRAPH={
 'no_autofree':field('graph_instantiation','flags',0),
 'wrong_autofree2':field('graph_instantiation','flags',2),
 'duplicate_instantiation':field('graph_instantiation','calls',2),
 'instantiation_error':field('graph_instantiation','result',1),
 'graph_callback_count':field('runtime_api','entry_callbacks',7),
 'wrong_graph_runtime_cbid':launch('runtime_cbid',211,3),
 'wrong_graph_driver_cbid':launch('driver_cbid',307,3),
 'duplicate_graph_grid':lambda r:r['kernels'][1].__setitem__('grid_id',r['kernels'][0]['grid_id']),
 'wrong_graph_resource':lambda r:r['kernels'][0].__setitem__('graph_id',999),
 'missing_node':lambda r:r['graph_nodes'].pop(0),
 'reversed_refinement':lambda r:r['graph_nodes'].__setitem__(slice(3,5),list(reversed(r['graph_nodes'][3:5]))),
 'replay_duplicate_node':lambda r:r['kernels'][1].__setitem__('graph_node_id',r['kernels'][0]['graph_node_id']),
}
for name,change in GRAPH.items():setattr(RuntimeVerifier,'test_refuse_graph_'+name,mutate_test('captured_graph',change))
if __name__=='__main__':unittest.main()
