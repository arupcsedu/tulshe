"""Pure mock API harness; verify ELF has no GPU/Python dependency before runs."""
import hashlib,json,os,re,subprocess,unittest,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
SDK=Path(os.environ['TULSHE_CUPTI_SDK']).resolve()/'site-packages'
class Collector(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-v4-collector-cpu-');cls.output=Path(cls.tmp.name);cls.binary=cls.output/'test-request'
  (cls.output/'build_pins.h').write_text(''.join('#define '+key+' '+chr(34)+'0'*64+chr(34)+'\n'for key in ('CAPTURE_BUILD_ID','CAPTURE_SOURCE_SHA256','CAPTURE_SDK_SHA256','CAPTURE_CRT_SHA256')))
  command=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-I'+str(cls.output),'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),*[str(ROOT/name)for name in('collector.c','resource_nodes.c','request_index.c','mock_request.c','diagnostic.c')],'-Wl,--wrap=posix_memalign','-o',str(cls.binary)]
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
  x=self.run_case('positive',0);self.assertTrue(x['index']['qualified']);self.assertEqual(len(x['kernels']),30);self.assertEqual(len(x['launches']),25);self.assertEqual(len(x['graph_nodes']),7);self.assertEqual([s['stage']for s in x['stages']],list(range(10,91,10)));self.assertEqual([v['observed']for v in x['values']],[16,17,0,12,1]);self.assertFalse(x['full_request_kernel_time_established']);self.assertEqual([r['owner_id']for r in x['observer_references']],[1,2,2,1]);self.assertEqual(x['closing']['driver_probe_status'],4)
 def test_callback_drain(self):
  x=self.run_case('drain_inflight',0);self.assertTrue(x['index']['qualified']);self.assertEqual(len(x['graph_nodes']),8);self.assertGreaterEqual(x['lifecycle']['monotonic_finish_ns']-x['lifecycle']['monotonic_start_ns'],20000000)
 def test_first_original_callback_error_keeps_numeric_context(self):
  r=subprocess.run([str(self.binary),'unqualified_launch_variant'],capture_output=True,timeout=10)
  self.assertEqual(r.returncode,2)
  rows=[json.loads(line)for line in r.stdout.splitlines()]
  self.assertEqual([x['ordinal']for x in rows],list(range(len(rows))))
  first=[x for x in rows if x['first_collector_error']]
  self.assertEqual(len(first),1)
  self.assertEqual(first[0]['code'],'UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE')
  self.assertEqual(first[0]['callback_domain'],1)
  self.assertGreater(first[0]['callback_id'],0)
  self.assertGreater(first[0]['callback_sequence'],0)
  self.assertTrue(all(x['qualification_relaxed']is False for x in rows))
 def test_failures(self):
  for mode in('unmatched_kernel','duplicate_kernel','wrong_graph','kernel_past_final_sync','drop_positive','reference_missing_release','driver_not_shutdown','late_graph_node','parser_failure','drop_query_failure','flush_failure','outstanding_buffer','late_launch','runtime_wrong_stream','runtime_multiple_drivers','runtime_missing_exit','runtime_only_alias','different_runtime_correlation','node_type_unknown','unqualified_launch_variant','python_error'):
   with self.subTest(mode=mode):
    x=self.run_case(mode,2);self.assertFalse(x['index']['qualified']);self.assertIsNone(x['index']['kernel_union_ns']);self.assertTrue(x['errors'])
 def test_atexit_registration_reference_and_late_completion_guards(self):
  for mode in('reference_wrong_owner','registration_before_python','duplicate_registration','late_kernel_before_marker','late_kernel_after_readback'):
   with self.subTest(mode=mode):
    x=self.run_case(mode,2);self.assertFalse(x['index']['qualified']);self.assertIsNone(x['index']['kernel_union_ns']);self.assertTrue(x['errors'])
 def test_post_guard(self):
  for mode in('post_guard_kernel','post_guard_context','post_guard_node','post_guard_buffer','post_guard_completion','post_guard_api'):
   with self.subTest(mode=mode):self.assertIsNone(self.run_case(mode,78))
 def test_allocation_refusal(self):self.assertIsNone(self.run_case('allocator_failure',65))
if __name__=='__main__':unittest.main()
