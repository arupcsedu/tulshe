"""Pure mock API harness; verify ELF has no GPU/Python dependency before runs."""
import hashlib,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
if not os.getenv('TULSHE_CUPTI_TEST_SDK'):raise RuntimeError('SET_TULSHE_CUPTI_TEST_SDK_TO_AUTHENTICATED_EXTRACTION')
SDK=Path(os.environ['TULSHE_CUPTI_TEST_SDK']).resolve()/'site-packages'
class Collector(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-maya-collector-fake-');cls.binary=Path(cls.tmp.name)/'test-model'
  (Path(cls.tmp.name)/'build_pins.h').write_text(''.join('#define '+key+' '+chr(34)+'0'*64+chr(34)+chr(10)for key in('CAPTURE_BUILD_ID','CAPTURE_SOURCE_SHA256','CAPTURE_SDK_SHA256','CAPTURE_CRT_SHA256','CAPTURE_ADAPTER_SHA256')))
  command=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-I'+cls.tmp.name,'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),*[str(ROOT/name)for name in('collector.c','resource_nodes.c','request_index.c','mock_model.c','diagnostic.c','creator_provenance.c','source_authority.c')],'-Wl,--wrap=posix_memalign','-Wl,--wrap=getpid','-o',str(cls.binary)]
  subprocess.run(command,check=True,capture_output=True,timeout=30)
  needed=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],check=True,capture_output=True,text=True,timeout=10).stdout
  if re.findall(r'Shared library: \[(.*?)\]',needed)!=['libc.so.6']:raise AssertionError('CPU_ONLY_ELF_GUARD')
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def run_case(self,name,exitcode):
  r=subprocess.run([str(self.binary),name],capture_output=True,timeout=10)
  self.assertEqual(r.returncode,exitcode,(name,r.stderr[:300]))
  return json.loads(r.stderr)if r.stderr else None
 def test_positive(self):
  x=self.run_case('positive',0);self.assertTrue(x['index']['qualified']);self.assertEqual(len(x['kernels']),30);self.assertEqual([v['slot']for v in x['values']],[5]);self.assertEqual(x['model_attribution']['diagnostic_kernel_events'],1);self.assertEqual(x['model_attribution']['model_kernel_union_ns'],58);self.assertFalse(x['model_attribution']['known_model_additions_assumed']);self.assertFalse(x['full_request_kernel_time_established'])
 def test_captured_copy_type_comes_from_creator_and_not_raw_zero(self):
  x=self.run_case('mixed_copy',0);self.assertEqual(len(x['kernels']),26)
  n=next(n for n in x['graph_nodes']if n['node_id']==101);self.assertEqual((n['raw_created_node_type'],n['node_type']),(0,1));self.assertTrue(n['source_budget_admitted'])
  self.assertEqual([n['driver_cbid']for n in x['creator_provenance']['frames']],[307,281,307]);self.assertFalse(x['copy_activity_collected'])
 def test_raw_callback_disagreement_and_unassigned_resources_have_no_budget_authority(self):
  x=self.run_case('raw_type_disagreement',0);self.assertTrue(x['index']['qualified'])
  extras=[n for n in x['graph_nodes']if n['node_id']==203];self.assertTrue(all(n['node_type']is None and not n['source_budget_admitted']for n in extras))
  self.assertTrue(all(n['node_type']==0 for n in x['graph_nodes']if n['source_budget_admitted']))
 def test_unknown_generic_copy_is_refused_with_original_numeric_callback(self):
  x=self.run_case('unknown_captured_copy',2);self.assertIn('UNQUALIFIED_CAPTURED_COPY_CREATOR_CALLBACK',x['errors']);self.assertIsNone(x['index']['kernel_union_ns'])
  q=[n for n in x['raw_resource_observations']if n['callback_id']==13 and n['node_id']==101];self.assertEqual(q[0]['driver_origin_cbid'],306)
 def test_model_union_overlap_is_recomputed(self):
  x=self.run_case('model_overlap',0);a=x['model_attribution'];self.assertEqual(a['overlap_ns'],1);self.assertNotEqual(a['model_kernel_union_ns'],x['index']['kernel_union_ns']-a['diagnostic_kernel_union_ns'])
 def test_extra_model_startup_cleanup_is_counted(self):
  x=self.run_case('extra_model',0);self.assertEqual(len(x['kernels']),31);self.assertTrue(x['index']['qualified']);self.assertEqual(x['expected_kernel_executions'],31)
 def test_diagnostic_misattribution_is_refused(self):
  for mode in('diagnostic_runtime','diagnostic_extra','diagnostic_early'):
   with self.subTest(mode=mode):
    x=self.run_case(mode,2);self.assertIsNone(x['model_attribution']['model_kernel_union_ns']);self.assertIsNone(x['model_attribution']['diagnostic_kernel_union_ns'])
 def test_callback_drain(self):
  x=self.run_case('drain_inflight',0);self.assertTrue(x['index']['qualified']);self.assertEqual(len(x['graph_nodes']),8);self.assertGreaterEqual(x['lifecycle']['monotonic_finish_ns']-x['lifecycle']['monotonic_start_ns'],20000000)
 def test_failures(self):
  for mode in('unmatched_kernel','duplicate_kernel','wrong_graph','kernel_past_final_sync','drop_positive','reference_missing_release','driver_not_shutdown','late_graph_node','parser_failure','drop_query_failure','flush_failure','outstanding_buffer','late_launch','runtime_wrong_stream','runtime_multiple_drivers','runtime_missing_exit','runtime_only_alias','different_runtime_correlation','node_type_unknown','unqualified_launch_variant','python_error'):
   with self.subTest(mode=mode):
    x=self.run_case(mode,2);self.assertFalse(x['index']['qualified']);self.assertIsNone(x['index']['kernel_union_ns']);self.assertTrue(x['errors'])
 def test_post_guard(self):
  for mode in('post_guard_copy','post_guard_kernel','post_guard_context','post_guard_node','post_guard_buffer','post_guard_completion','post_guard_api'):
   with self.subTest(mode=mode):self.assertIsNone(self.run_case(mode,78))
 def test_allocation_refusal(self):self.assertIsNone(self.run_case('allocator_failure',65));self.assertIsNone(self.run_case('mode4',65))
if __name__=='__main__':unittest.main()
