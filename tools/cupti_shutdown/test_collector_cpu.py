"""CPU fake CUPTI; ELF dependency closure checked before executing the harness."""
import json,re,subprocess,unittest,os,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
SDK=Path(os.environ['TULSHE_CUPTI_SDK']).resolve()/'site-packages'
class Collector(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-shutdown-collector-cpu-');cls.output=Path(cls.tmp.name);cls.binary=cls.output/'test-control'
  (cls.output/'build_pins.h').write_text(''.join('#define '+k+' '+chr(34)+'0'*64+chr(34)+'\n'for k in ('CAPTURE_BUILD_ID','CAPTURE_SOURCE_SHA256','CAPTURE_SDK_SHA256','CAPTURE_CRT_SHA256')))
  cmd=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-I'+str(cls.output),'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),*[str(ROOT/n)for n in('collector.c','resource_nodes.c','request_index.c','mock_control.c','diagnostic.c')],'-Wl,--wrap=posix_memalign','-o',str(cls.binary)]
  subprocess.run(cmd,check=True,capture_output=True,timeout=30)
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],check=True,capture_output=True,text=True,timeout=10).stdout
  if re.findall(r'Shared library: \[(.*?)\]',dynamic)!=['libc.so.6']:raise AssertionError('FAKE_CPU_ELF_CLOSURE')
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def case(self,name,exitcode):
  r=subprocess.run([str(self.binary),name],capture_output=True,timeout=10)
  self.assertEqual(r.returncode,exitcode,(name,r.stdout[-300:],r.stderr[:300]))
  return json.loads(r.stderr)if r.stderr else None
 def test_positive(self):
  x=self.case('positive',0)
  self.assertEqual(x['schema_version'],'tulshe-cupti-driver-shutdown-control-v1')
  self.assertEqual(x['expected_kernel_executions'],2);self.assertEqual(x['observed_kernel_events'],2)
  self.assertTrue(x['supported_control_kernel_trace_complete'])
  self.assertFalse(x['full_request_kernel_time_established']);self.assertFalse(x['model_request_qualified'])
  self.assertEqual([v['observed']for v in x['values']],[1,2])
  self.assertEqual(x['closing']['driver_probe_status'],4)
  self.assertFalse(x['closing']['dead_driver_sync_reset_attempted'])
  self.assertEqual(x['index']['kernel_union_ns'],4)
 def test_no_loss_inference_from_failure(self):
  for mode in('unmatched_kernel','duplicate_kernel','main_kernel_after_readback','late_kernel_before_atexit','kernel_past_shutdown','missing_kernel','drop_positive','drop_query_failure','flush_failure','outstanding_buffer','parser_failure','late_launch','driver_not_shutdown','primary_not_released','main_sync_failed','atexit_sync_failed','wrong_value','missing_context_destroy','unqualified_launch_variant'):
   with self.subTest(mode=mode):
    x=self.case(mode,2);self.assertFalse(x['supported_control_kernel_trace_complete']);self.assertIsNone(x['index']['kernel_union_ns']);self.assertTrue(x['errors'])
 def test_post_close_guards(self):
  for mode in('post_guard_kernel','post_guard_context','post_guard_buffer','post_guard_completion','post_guard_api'):
   with self.subTest(mode=mode):self.assertIsNone(self.case(mode,78))
 def test_allocator_refusal(self):self.assertIsNone(self.case('allocator_failure',65))
if __name__=='__main__':unittest.main()
