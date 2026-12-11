"""Production mixed calibrator, CPU fake Driver/collector; ELF checked first."""
import fcntl,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
if not os.getenv('TULSHE_CUPTI_TEST_SDK'):raise RuntimeError('SET_TULSHE_CUPTI_TEST_SDK_TO_AUTHENTICATED_EXTRACTION')
SDK=Path(os.environ['TULSHE_CUPTI_TEST_SDK']).resolve()/'site-packages'
UUID='GPU-00000000-0000-0000-0000-000000000000'
class MixedCalibrator(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temporary=tempfile.TemporaryDirectory(prefix='tulshe-mixed-calibrator-cpu-');cls.binary=Path(cls.temporary.name)/'mixed_fake'
  command=['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-DREQUEST_MIXED_CPU_TEST','-I'+str(ROOT),'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),str(ROOT/'calibrate.c'),str(HERE/'fake_driver.c'),'-Wl,-z,defs','-o',str(cls.binary)]
  result=subprocess.run(command,capture_output=True,text=True,timeout=30)
  if result.returncode:raise AssertionError(result.stderr)
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,text=True,check=True,timeout=10).stdout
  if set(re.findall(r'\(NEEDED\).*?\[([^]]+)\]',dynamic))!={'libc.so.6'}:raise AssertionError('CPU_FAKE_ELF_CLOSURE_REQUIRED')
 @classmethod
 def tearDownClass(cls):cls.temporary.cleanup()
 def run_case(self,fault='okay',setup=None,env_change=None,args=None,hold_lock=False):
  with tempfile.TemporaryDirectory(prefix='tulshe-mixed-output-cpu-')as d:
   root=Path(d);shared=root/'shared';shared.mkdir(mode=0o700);lock=shared/'gpu0.lock';lock.write_bytes(b'');lock.chmod(0o600);poison=shared/'gpu0.lock.poison';poison.write_bytes(b'owned-root-marker');poison.chmod(0o600);out=root/'output';out.mkdir(mode=0o700);final=out/'capture.json'
   if setup:setup(root,shared,out,final)
   env={'PATH':'/usr/bin:/bin','TULSHE_MIXED_GRAPH_EXECUTE':'GPU0_ONLY','CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':'void','REQUEST_MIXED_CPU_SHARED':str(shared),'MIXED_CPU_FAULT':fault}
   if env_change:env.update(env_change)
   owned=lock.open('rb')if hold_lock else None
   if owned:fcntl.flock(owned,fcntl.LOCK_EX|fcntl.LOCK_NB)
   try:result=subprocess.run([str(self.binary),*(args or ['--mode','mixed_source_graph_gpu0','--gpu0-uuid',UUID,'--output',str(final)])],capture_output=True,timeout=5,env=env)
   finally:
    if owned:owned.close()
   raw=final.read_bytes()if final.exists()and not final.is_symlink()else None
   return result,{'raw':raw,'pending':(out/'capture.json.pending').exists(),'mode':final.stat().st_mode&0o777 if raw else None,'links':final.stat().st_nlink if raw else None}
 def test_captured_two_kernels_one_copy_four_replays_and_truthful_copy_denominator(self):
  result,state=self.run_case();self.assertEqual(result.returncode,0,result.stderr);r=json.loads(state['raw']);self.assertTrue(r['passed']);self.assertEqual(r['live_queries'],4);self.assertEqual((r['a'],r['b']),(4,5));self.assertEqual((r['kernel_definitions'],r['copy_definitions'],r['replays']),(2,1,4));self.assertEqual((r['kernel_executions'],r['copy_records'],r['htod'],r['dtoh']),(8,8,2,2));self.assertTrue(r['final_sync']);self.assertEqual((r['context_destroyed'],r['owned_resources']),(1,0));self.assertEqual((state['mode'],state['links'],state['pending']),(0o600,1,False));self.assertFalse(r['full_request_kernel_time_established'])
 def test_parent_keeps_EX_without_competing_child_flock(self):
  result,state=self.run_case(hold_lock=True);self.assertEqual(result.returncode,0);self.assertTrue(json.loads(state['raw'])['passed'])
 def test_exact_uuid_environment_and_observed_void_both_supported(self):
  result,state=self.run_case(env_change={'NVIDIA_VISIBLE_DEVICES':UUID});self.assertEqual(result.returncode,0);self.assertTrue(json.loads(state['raw'])['passed'])
 def test_bad_gpu_environment_rejected_before_capture(self):
  for change in ({'NVIDIA_VISIBLE_DEVICES':'all'},{'NVIDIA_VISIBLE_DEVICES':'none'},{'NVIDIA_VISIBLE_DEVICES':''},{'NVIDIA_VISIBLE_DEVICES':'GPU-0000'},{'CUDA_VISIBLE_DEVICES':'0,1'},{'TULSHE_MIXED_GRAPH_EXECUTE':''}):
   with self.subTest(change=change):
    result,state=self.run_case(env_change=change);self.assertEqual(result.returncode,64);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])
 def test_bad_cli_never_opens_pending_or_runs_GPU(self):
  for args in (['--mode','other','--gpu0-uuid',UUID,'--output','/bad'],['--mode','mixed_source_graph_gpu0','--gpu0-uuid','GPU-4','--output','/bad'],['--output','/bad']):
   result,state=self.run_case(args=args);self.assertEqual(result.returncode,64);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])
 def test_private_canonical_markers_required(self):
  for setup in (lambda r,s,o,f:(s/'gpu0.lock.poison').unlink(),lambda r,s,o,f:(s/'gpu0.lock').chmod(0o644),lambda r,s,o,f:os.link(s/'gpu0.lock.poison',s/'extra'),lambda r,s,o,f:((s/'gpu0.lock').unlink(),(s/'gpu0.lock').symlink_to(s/'gpu0.lock.poison'))):
   result,state=self.run_case(setup=setup);self.assertEqual(result.returncode,65);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])
 def test_output_parent_private_and_no_existing_final_or_pending_adoption(self):
  for setup in (lambda r,s,o,f:o.chmod(0o755),lambda r,s,o,f:f.write_bytes(b'original'),lambda r,s,o,f:(o/'capture.json.pending').write_bytes(b'original'),lambda r,s,o,f:f.symlink_to(o/'missing')):
   result,state=self.run_case(setup=setup);self.assertEqual(result.returncode,66);self.assertFalse(state['raw']and state['raw']!=b'original')
 def test_interrupted_control_cannot_qualify_even_after_some_replays(self):
  result,state=self.run_case('signal');self.assertNotEqual(result.returncode,0);self.assertFalse(state['raw']and json.loads(state['raw'])['passed'])
 def test_write_refusal_never_publishes_final(self):
  result,state=self.run_case('write');self.assertNotEqual(result.returncode,0);self.assertIsNone(state['raw']);self.assertTrue(state['pending'])


 def test_each_failed_live_query_prevents_that_replay_and_all_later_work(self):
  for ordinal in range(1,5):
   with self.subTest(query=ordinal):
    result,state=self.run_case(env_change={'MIXED_CPU_QUERY_FAILURE_AT':str(ordinal)});self.assertNotEqual(result.returncode,0);r=json.loads(state['raw']);self.assertFalse(r['passed']);self.assertEqual(r['live_queries'],ordinal);self.assertEqual(r['replays'],ordinal-1);self.assertEqual(r['kernel_executions'],2*(ordinal-1));self.assertEqual(r['copy_records'],2+ordinal-1);self.assertEqual(r['dtoh'],0);self.assertEqual(r['owned_resources'],0)
 def test_interruption_during_query_prevents_first_replay(self):
  result,state=self.run_case('query_signal');self.assertNotEqual(result.returncode,0);r=json.loads(state['raw']);self.assertFalse(r['passed']);self.assertEqual((r['live_queries'],r['replays'],r['kernel_executions']),(1,0,0));self.assertEqual(r['owned_resources'],0)
 def test_old_untyped_mode_refused_before_pending_or_capture(self):
  for mode in ('mixed_captured_graph','mixed_typed_graph','mixed_source_graph'):
   result,state=self.run_case(args=['--mode',mode,'--gpu0-uuid',UUID,'--output','/bad']);self.assertEqual(result.returncode,64);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])
 def test_registered_source_roles_are_exact_enumerated_owned_source_handles(self):
  result,state=self.run_case();self.assertEqual(result.returncode,0);r=json.loads(state['raw']);self.assertEqual((r['source_registration'],r['enumerated_mask'],r['typed_mask']),(1,7,7));self.assertEqual((r['snapshot_source_queries'],r['query_before_replay_mask']),(12,15))
 def test_source_enumeration_order_does_not_change_registered_topology_roles(self):
  result,state=self.run_case('permuted_nodes');self.assertEqual(result.returncode,0);r=json.loads(state['raw']);self.assertTrue(r['passed']);self.assertEqual((r['source_registration'],r['snapshot_source_queries'],r['query_before_replay_mask']),(1,12,15))

 def test_device4_optin_or_cli_refused_before_pending_or_cuda(self):
  result,state=self.run_case(env_change={'TULSHE_MIXED_GRAPH_EXECUTE':'GPU4_ONLY'});self.assertEqual(result.returncode,64);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])
  result,state=self.run_case(args=['--mode','mixed_source_graph_gpu0','--gpu4-uuid',UUID,'--output','/bad']);self.assertEqual(result.returncode,64);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])
 def test_device4_marker_names_cannot_substitute_for_canonical_device0(self):
  def old_markers(r,s,o,f):
   (s/'gpu0.lock').rename(s/'gpu4.lock');(s/'gpu0.lock.poison').rename(s/'gpu4.lock.poison')
  result,state=self.run_case(setup=old_markers);self.assertEqual(result.returncode,65);self.assertIsNone(state['raw']);self.assertFalse(state['pending'])

def refused(fault):
 def test(self):
  result,state=self.run_case(fault);self.assertNotEqual(result.returncode,0,(fault,result.stderr));self.assertFalse(state['raw']and json.loads(state['raw'])['passed'])
 return test
for fault in ('capture_start','setup_log','init','version','device_count','device','device_name','not_a100','attribute','uuid','context_create','allocate_a','allocate_b','initialize_a','initialize_b','module','function','stream','capture_begin','capture_kernel_a','capture_copy','capture_kernel_b','capture_end','nodes','node_count','node_type','unsupported_node','edges','edge_count','wrong_topology','copy_params','wrong_copy_size','instantiate','register_graph','replay','stream_sync','readback_a','readback_b','wrong_a','wrong_b','counters','exec_destroy','graph_destroy','stream_destroy','unload','free_a','free_b','context_sync','context_destroy'):
 setattr(MixedCalibrator,'test_refuse_'+fault,refused(fault))
if __name__=='__main__':unittest.main()
