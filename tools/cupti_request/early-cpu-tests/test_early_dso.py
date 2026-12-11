"""Execute real ELF finalizer order with fake collectors/Driver/libc only."""
import hashlib,json,os,stat,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;NATIVE=HERE.parent;SDK=Path(os.environ['TULSHE_CUPTI_SDK']).resolve()/'site-packages'
class EarlyDSOTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-early-dso-cpu-');cls.build=Path(cls.tmp.name);cls.early=cls.build/'libearly_cpu.so';cls.late=cls.build/'liblate_cpu.so';cls.binary=cls.build/'native_cpu'
  include=['-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include')]
  base=['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror',*include]
  commands=[base+['-fPIC','-shared','-DREQUEST_EARLY_CPU_TEST','-DREQUEST_WITNESS_CPU_TEST',str(NATIVE/'early_capture.c'),str(NATIVE/'diagnostic.c'),str(HERE/'fake_collector_driver.c'),'-Wl,-z,defs','-Wl,--wrap=linkat','-o',str(cls.early)],
            base+['-fPIC','-shared','-DREQUEST_WITNESS_CPU_TEST',str(NATIVE/'fixtures/late_witness.c'),'-L'+str(cls.build),'-learly_cpu','-Wl,-z,defs','-Wl,-rpath,$ORIGIN','-o',str(cls.late)],
            base+[str(HERE/'fake_native_main.c'),'-L'+str(cls.build),'-learly_cpu','-Wl,-z,defs','-Wl,-rpath,$ORIGIN','-o',str(cls.binary)]]
  for command in commands:
   result=subprocess.run(command,capture_output=True,text=True,timeout=30)
   if result.returncode:raise AssertionError(result.stderr[:12000])
  allowed={cls.early.name:{'libc.so.6','ld-linux-x86-64.so.2'},cls.late.name:{'libearly_cpu.so','libc.so.6'},cls.binary.name:{'libearly_cpu.so','libc.so.6'}}
  import re
  for binary in (cls.early,cls.late,cls.binary):
   dynamic=subprocess.run(['/usr/bin/readelf','-d',str(binary)],check=True,capture_output=True,text=True,timeout=5).stdout
   needed=set(re.findall(r'\(NEEDED\).*\[([^]]+)\]',dynamic))
   if needed!=allowed[binary.name]:raise AssertionError(('FAKE_ELF_DEPENDENCY_CLOSURE_REFUSED',binary.name,needed))
  cls.dependency_verified=True
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def run_case(self,fault,setup=None,env_change=None):
  with tempfile.TemporaryDirectory(prefix='tulshe-early-output-')as d:
   parent=Path(d)/'owned';parent.mkdir(mode=0o700);output=parent/'capture.json'
   if setup:setup(parent,output)
   env={'PATH':'/usr/bin:/bin','TULSHE_TINY_TORCH_EXECUTE':'GPU4_ONLY','CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':'GPU-00000000-0000-0000-0000-000000000004','EARLY_CPU_FAULT':fault}
   if env_change:env.update(env_change)
   p=subprocess.run([str(self.binary),str(output),str(self.late),'unused'],capture_output=True,text=True,env=env,timeout=5)
   raw=output.read_bytes()if output.exists()and not output.is_symlink()else None
   snapshot={'raw':raw,'mode':stat.S_IMODE(output.stat().st_mode)if raw else None,'links':output.stat().st_nlink if raw else None,
    'pending':(parent/'capture.json.pending').exists(),'moved_pending':Path(str(parent)+'.moved/capture.json.pending').exists()}
   return p,snapshot
 def test_real_elf_late_before_early_order_and_owned_reference_cleanup(self):
  p,s=self.run_case('okay');self.assertEqual(p.returncode,0,p.stderr);self.assertTrue(self.dependency_verified)
  r=json.loads(s['raw']);self.assertEqual(r['stages'],[10,20,30,40,50,60,70,80,90]);self.assertEqual(r['values'],[16,17,0,12,1]);self.assertEqual(r['context_references_after_close'],0);self.assertTrue(r['passed']);self.assertTrue(r['all_cuda_is_fake']);self.assertFalse(r['full_request_kernel_time_established']);self.assertEqual((s['mode'],s['links'],s['pending']),(0o600,1,False))
 def test_cdi_void_uses_actual_verified_uuid_and_preserves_complete_elf_order(self):
  p,s=self.run_case('okay',env_change={'NVIDIA_VISIBLE_DEVICES':'void'});self.assertEqual(p.returncode,0,p.stderr)
  r=json.loads(s['raw']);self.assertEqual(r['stages'],[10,20,30,40,50,60,70,80,90]);self.assertEqual(r['values'],[16,17,0,12,1]);self.assertEqual(r['context_references_after_close'],0);self.assertTrue(r['passed'])
 def test_cdi_void_still_requires_one_device_and_exact_actual_driver_uuid(self):
  for fault in ('device_count','driver_uuid'):
   with self.subTest(fault=fault):
    p,s=self.run_case(fault,env_change={'NVIDIA_VISIBLE_DEVICES':'void'});self.assertNotEqual(p.returncode,0);self.assertIsNone(s['raw'])
 def test_all_other_physical_environment_forms_refuse_before_capture(self):
  for physical in ('all','none','','0','4','void ','VOID','GPU-00000000','GPU-00000000-0000-0000-0000-000000000005','GPU-00000000-0000-0000-0000-000000000004,all'):
   with self.subTest(physical=physical):
    p,s=self.run_case('okay',env_change={'NVIDIA_VISIBLE_DEVICES':physical});self.assertEqual(p.returncode,74);self.assertIsNone(s['raw']);self.assertFalse(s['pending'])
 def test_original_collector_failure_survives_late_technical_cascade(self):
  p,s=self.run_case('prior_collector');self.assertEqual(p.returncode,73);self.assertIsNone(s['raw'])
  rows=[json.loads(line)for line in p.stdout.splitlines()]
  first=next(r for r in rows if r['event']=='collector_error')
  self.assertEqual(first['code'],'UNCALIBRATED_RUNTIME_CORRELATION_ALIAS');self.assertTrue(first['first_collector_error'])
  cascade=next(r for r in rows if r['event']=='technical_failure')
  self.assertLess(first['ordinal'],cascade['ordinal']);self.assertFalse(cascade['qualification_relaxed'])
 def test_runtime_version_and_original_status_are_numeric_and_visible(self):
  for fault,version,status in (('runtime_version',13000,0),('runtime_status',12080,1)):
   with self.subTest(fault=fault):
    p,s=self.run_case(fault);self.assertNotEqual(p.returncode,0);self.assertIsNone(s['raw'])
    rows=[json.loads(line)for line in p.stdout.splitlines()];row=next(r for r in rows if r['event']=='runtime_version')
    self.assertEqual((row['status'],row['detail']),(status,version))
 def test_incomplete_journal_cannot_accept_positive_native_result(self):
  p,s=self.run_case('journal_bad');self.assertEqual(p.returncode,75);self.assertFalse(s['raw']and json.loads(s['raw']).get('passed'))
 def test_reference_ledger_registration_and_Driver_shutdown_are_explicit(self):
  p,s=self.run_case('okay');self.assertEqual(p.returncode,0,p.stderr);r=json.loads(s['raw'])
  self.assertEqual(r['reference_ledger_count'],4);self.assertTrue(r['registration_after_python']);self.assertEqual(r['driver_shutdown_status'],4);self.assertEqual(r['dead_driver_calls'],0);self.assertEqual(r['dead_driver_sync_reset_calls'],0)
 def test_runtime_owned_reference_is_not_released_by_the_observer(self):
  p,s=self.run_case('runtime_owned_reference');self.assertEqual(p.returncode,0,p.stderr);r=json.loads(s['raw']);self.assertTrue(r['passed']);self.assertEqual(r['context_references_after_close'],0);self.assertEqual(r['reference_ledger_count'],4)
 def test_observed_Driver4_before_witness_regression_cannot_qualify(self):
  p,s=self.run_case('driver_shutdown_before_witness');self.assertEqual(p.returncode,73);self.assertIsNone(s['raw']);rows=[json.loads(x)for x in p.stdout.splitlines()]
  first=next(r for r in rows if r['event']=='cuda_failure');self.assertEqual((first['technical_code'],first['status']),(4202,4))
 def test_obsolete_dead_Driver_sync_reset_state_paths_are_never_called(self):
  for fault in ('reset','inactive','synchronize'):
   p,s=self.run_case(fault);self.assertEqual(p.returncode,0,p.stderr);r=json.loads(s['raw']);self.assertEqual(r['dead_driver_calls'],0);self.assertEqual(r['dead_driver_sync_reset_calls'],0)
 def test_wrong_late_order_forces_exit73(self):
  p,s=self.run_case('late_before_main');self.assertEqual(p.returncode,73);self.assertIsNone(s['raw'])
 def test_existing_output_never_overwritten(self):
  p,s=self.run_case('okay',lambda parent,out:out.write_bytes(b'original'))
  self.assertEqual(p.returncode,74);self.assertEqual(s['raw'],b'original')
 def test_existing_pending_never_adopted(self):
  p,s=self.run_case('okay',lambda parent,out:(parent/'capture.json.pending').write_bytes(b'original'))
  self.assertEqual(p.returncode,74);self.assertIsNone(s['raw']);self.assertTrue(s['pending'])
 def test_dangling_final_symlink_never_overwritten(self):
  p,s=self.run_case('okay',lambda parent,out:out.symlink_to(parent/'missing'))
  self.assertEqual(p.returncode,74);self.assertIsNone(s['raw'])
 def test_nonprivate_parent_refused(self):
  p,s=self.run_case('okay',lambda parent,out:parent.chmod(0o755));self.assertEqual(p.returncode,74);self.assertIsNone(s['raw'])
 def test_replaced_parent_refuses_publication(self):
  p,s=self.run_case('parent_swap');self.assertEqual(p.returncode,75);self.assertIsNone(s['raw']);self.assertTrue(s['moved_pending'])
 def test_missing_root_execution_gate_refused(self):
  p,s=self.run_case('okay',env_change={'TULSHE_TINY_TORCH_EXECUTE':''});self.assertEqual(p.returncode,74);self.assertIsNone(s['raw'])
 def test_default_signal_during_link_cannot_return_success(self):
  for fault in ('signal_at_link','signal_after_link'):
   p,s=self.run_case(fault);self.assertEqual(p.returncode,-15,(fault,p.stderr));self.assertFalse(s['raw']and json.loads(s['raw']).get('passed')and p.returncode==0)

def refusal_case(fault):
 def run(self):
  p,s=self.run_case(fault);self.assertNotEqual(p.returncode,0,(fault,p.stderr,s));self.assertFalse(p.returncode==0 and s['raw']and json.loads(s['raw']).get('passed'))
 return run
for fault in ('mark70','release','push','pop','runtime_version','runtime_status','skip_late','signal_before_return','finish_signal','finish_false','write_signal','write_false','link_false','witness_retain_hook','witness_release_hook','observer_release','observer_reference_hook','registration_hook','skip_registration','duplicate_registration','register_before_python','registration_failure','no_driver_shutdown'):
 setattr(EarlyDSOTests,'test_refuse_'+fault,refusal_case(fault))
if __name__=='__main__':unittest.main()
