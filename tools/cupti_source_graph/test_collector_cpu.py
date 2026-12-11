"""Pure fake CUPTI activity/clone/copy joins; no GPU libraries are executed."""
import json,os,re,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
if not os.getenv('TULSHE_CUPTI_TEST_SDK'):raise RuntimeError('SET_TULSHE_CUPTI_TEST_SDK_TO_AUTHENTICATED_EXTRACTION')
SDK=Path(os.environ['TULSHE_CUPTI_TEST_SDK']).resolve()/'site-packages'
class Collector(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temporary=tempfile.TemporaryDirectory(prefix='tulshe-source-collector-cpu-');cls.binary=Path(cls.temporary.name)/'test-mixed'
  (Path(cls.temporary.name)/'build_pins.h').write_text(''.join('#define '+key+' '+chr(34)+'0'*64+chr(34)+chr(10)for key in('CAPTURE_BUILD_ID','CAPTURE_SOURCE_SHA256','CAPTURE_SDK_SHA256','CAPTURE_CRT_SHA256')))
  cmd=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-I'+cls.temporary.name,'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),*[str(ROOT/n)for n in('collector.c','resource_nodes.c','request_index.c','mock_mixed.c','diagnostic.c','creator_provenance.c')],'-Wl,--wrap=posix_memalign','-o',str(cls.binary)]
  subprocess.run(cmd,check=True,capture_output=True,timeout=30)
  needed=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,text=True,check=True,timeout=10).stdout
  if re.findall(r'Shared library: \[(.*?)\]',needed)!=['libc.so.6']:raise AssertionError('FAKE_CPU_ELF_CLOSURE')
 @classmethod
 def tearDownClass(cls):cls.temporary.cleanup()
 def case(self,name,status):
  r=subprocess.run([str(self.binary),name],capture_output=True,timeout=10);self.assertEqual(r.returncode,status,(name,r.stdout[-500:],r.stderr[:500]));return json.loads(r.stderr)if r.stderr else None
 def test_exact_mixed_graph_positive(self):
  x=self.case('positive',0);self.assertEqual(x['hardware']['physical_device'],0);self.assertEqual(x['readbacks']['a'],4);self.assertEqual(x['readbacks']['b'],5)
  self.assertEqual(len(x['kernels']),8);self.assertEqual(len(x['copy_activities']),8);self.assertEqual(len(x['copy_calls']),5)
  self.assertEqual(x['index']['kernel_union_ns'],16);self.assertEqual(x['control_graph']['kernel_nodes'],2);self.assertEqual(x['control_graph']['memcpy_nodes'],1)
  self.assertTrue(x['copy_intervals_excluded_from_kernel_union']);self.assertFalse(x['full_request_kernel_time_established'])
 def test_authoritative_queries_preserve_raw_mismatch_and_creator_frames(self):
  x=self.case('positive',0)
  self.assertEqual(len(x['driver_node_type_queries']),15)
  self.assertEqual(len(x['pre_replay_type_snapshots']),4)
  self.assertEqual({n['node_id']for n in x['driver_node_type_queries']},{100,101,102})
  copy=next(n for n in x['graph_nodes']if n['node_id']==101)
  self.assertEqual((copy['raw_created_node_type'],copy['node_type']),(0,1))
  c=x['creator_provenance'];self.assertTrue(c['complete']);self.assertEqual((c['frame_count'],c['binding_count']),(3,3))
  self.assertEqual([f['driver_cbid']for f in c['frames']],[307,281,307]);self.assertEqual([f['query_checks']for f in c['frames']],[5,5,5])
  for f in c['frames']:self.assertLess(f['enter_sequence'],f['created_sequence']);self.assertLess(f['created_sequence'],f['exit_sequence'])
 def test_live_query_authority_survives_observed_cleanup(self):
  x=self.case('positive_lifetime',0)
  self.assertTrue(all(n['destroyed_sequence']>n['type_query_sequence'] for n in x['graph_nodes']))
  raw=[r for r in x['raw_resource_observations']if r['callback_id']==10]
  self.assertEqual({r['graph_id']for r in raw},{7,8});self.assertTrue(all(r['raw_node_type']is None and r['node_id']==0 for r in raw))
 def test_unproved_query_stops_before_any_replay(self):
  for name in('missing_type_exit','other_thread_type_exit','expired_source','creator_query_type_mismatch'):
   with self.subTest(name=name):
    x=self.case(name,2);self.assertEqual(x['kernels'],[]);self.assertEqual(len(x['copy_activities']),2)
    self.assertFalse(x['supported_control_kernel_trace_complete']);self.assertIsNone(x['index']['kernel_union_ns'])
 def test_opaque_extras_never_supply_types_or_receive_driver_queries(self):
  for name in('positive','expired_extra','unsupported_extra','authoritative_handle_differs','destroyed_clone','representative'):
   with self.subTest(name=name):
    x=self.case(name,0);self.assertEqual(len(x['driver_node_type_queries']),15)
    self.assertEqual({q['node_id']for q in x['driver_node_type_queries']},{100,101,102})
    extras=[n for n in x['graph_nodes']if n['node_id']in(203,204)]
    self.assertTrue(all(n['node_type']is None and not n['source_budget_admitted'] and n['type_authority']=='unassigned_resource_only'for n in extras))
    self.assertTrue(all(o['node_id']==o['graph_id']==0 and not o['identity_bound']for o in x['raw_resource_observations']if o['callback_id']==12))
    self.assertTrue(all(s['queried_nodes']==3 and s['clone_derived_nodes']==3 and s['unassigned_nodes']==2 for s in x['pre_replay_type_snapshots']))
 def test_destroyed_clone_logical_identity_still_joins_executable_activity(self):
  x=self.case('destroyed_clone',0);node=next(n for n in x['graph_nodes']if n['node_id']==201)
  self.assertLess(node['destroyed_sequence'],x['control_graph']['sequence']);self.assertEqual(node['node_type'],1)
  self.assertEqual(sum(c['graph_node_id']==201 for c in x['copy_activities']),4)
 def test_closed_source_membership_rejects_initial_or_later_mutation(self):
  a=self.case('source_extra',2);self.assertEqual(a['kernels'],[])
  b=self.case('source_late_mutation',2);self.assertEqual(len(b['kernels']),2)
  for x in(a,b):self.assertFalse(x['supported_control_kernel_trace_complete']);self.assertIsNone(x['index']['kernel_union_ns'])
 def test_copy_or_kernel_coverage_cannot_be_inferred(self):
  for name in('extra_copy','extra_kernel','unmatched_copy','wrong_copy_node','copy_wrong_bytes','copy_wrong_count','duplicate_copy','copy_after_readback','copy_runtime_alias','kernel_for_copy','unmatched_kernel','node_type_unknown','drop_positive','drop_query_failure','flush_failure','parser_failure','outstanding_buffer','late_launch'):
   with self.subTest(name=name):
    x=self.case(name,2);self.assertIsNone(x['index']['kernel_union_ns']);self.assertFalse(x['supported_control_kernel_trace_complete']);self.assertTrue(x['errors'])
 def test_known_copy_memory_kinds_and_interrupt_metadata(self):
  for name in('wrong_host_memory_kind','wrong_graph_copy_memory_kind','handled_interrupt'):
   with self.subTest(name=name):
    x=self.case(name,2);self.assertFalse(x['supported_control_kernel_trace_complete']);self.assertIsNone(x['index']['kernel_union_ns'])
    if name=='handled_interrupt':self.assertTrue(x['lifecycle']['cancelled'])
 def test_post_close_guards(self):
  for name in('post_guard_copy','post_guard_kernel','post_guard_context','post_guard_buffer'):
   with self.subTest(name=name):self.assertIsNone(self.case(name,78))
 def test_allocation_failure(self):self.assertIsNone(self.case('allocator_failure',65))
if __name__=='__main__':unittest.main()
