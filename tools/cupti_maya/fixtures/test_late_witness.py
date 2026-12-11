"""Fake-driver CPU finalizers only; actual driver loader is compiled out."""
import json,os,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
if not os.getenv('TULSHE_CUPTI_TEST_SDK'):raise RuntimeError('SET_TULSHE_CUPTI_TEST_SDK_TO_AUTHENTICATED_EXTRACTION')
SDK=Path(os.environ['TULSHE_CUPTI_TEST_SDK']).resolve()/'site-packages'
class LateWitnessTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-fake-late-');cls.binary=Path(cls.tmp.name)/'fake-late'
  command=['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror','-DREQUEST_WITNESS_CPU_TEST',
   '-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),
   str(HERE/'late_witness.c'),str(HERE/'test_late_witness_fake.c'),'-o',str(cls.binary)]
  result=subprocess.run(command,text=True,capture_output=True,timeout=30)
  if result.returncode:raise AssertionError(result.stderr[:8000])
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,text=True,check=True,timeout=5).stdout
  if any(value in dynamic.lower()for value in ('libcuda','libcupti','libtorch','libpython')):raise AssertionError('GPU_OR_PYTHON_LIBRARY_IN_FAKE_ELF')
  needed=[line for line in dynamic.splitlines()if '(NEEDED)'in line]
  if not needed or any('[libc.so.6]'not in line for line in needed):raise AssertionError('FAKE_ELF_MUST_LINK_LIBC_ONLY')
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def run_case(self,case,extra_env=None):
  env={'PATH':'/usr/bin:/bin','TULSHE_MAYA_CUPTI_EXECUTE':'GPU0_ONLY','CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':'GPU-00000000-0000-0000-0000-000000000000'}
  if extra_env:env.update(extra_env)
  result=subprocess.run([str(self.binary),case],capture_output=True,text=True,env=env,timeout=5)
  return result,[json.loads(line)for line in result.stdout.splitlines()]
 def test_one_kernel_only_in_ordinary_atexit_before_CPU_only_ELF_audit(self):
  process,rows=self.run_case('okay');self.assertEqual(process.returncode,0,process.stderr)
  self.assertEqual(next(r for r in rows if 'arm'in r),{'arm':1,'launches_before_atexit':0,'retains':1})
  self.assertEqual([r['stage']for r in rows if 'stage'in r],[40,50,60])
  self.assertEqual([r for r in rows if 'slot'in r],[{'slot':5,'expected':1,'observed':1}])
  self.assertEqual([r for r in rows if 'release'in r],[{'release':1,'launches':1}]);self.assertFalse(any('fail'in r for r in rows))
 def test_diagnostic_is_absent_for_success_and_contains_no_dynamic_strings(self):
  p,rows=self.run_case('okay');self.assertEqual(p.returncode,0);self.assertFalse(any(r.get('diagnostic')for r in rows))
 def test_cuda_failure_preserves_original_status_before_technical_cascade(self):
  for fault,code in (('init',4104),('launch',4203),('sync',4204),('dtoh',4205),('stream_destroy',4211),('unload',4212),('free',4213),('release',4215)):
   with self.subTest(fault=fault):
    p,rows=self.run_case(fault);self.assertEqual(p.returncode,73)
    diagnostics=[r for r in rows if r.get('diagnostic')]
    expected=[{'diagnostic':True,'event':2,'technical_code':code,'status':999,'detail':0},{'diagnostic':True,'event':1,'technical_code':code,'status':0,'detail':0}]
    self.assertEqual(diagnostics[:2],expected)
    self.assertLess(rows.index(expected[0]),rows.index(expected[1]));self.assertLess(rows.index(expected[1]),next(i for i,r in enumerate(rows)if r.get('fail')==code))
    self.assertTrue(all(type(v)is int for r in diagnostics for k,v in r.items()if k!='diagnostic'))
 def test_previous_collector_mark_rejection_remains_a_technical_failure(self):
  p,rows=self.run_case('closed');self.assertEqual(p.returncode,73)
  self.assertEqual(next(r for r in rows if r.get('diagnostic')),{'diagnostic':True,'event':1,'technical_code':4201,'status':0,'detail':0})
  self.assertTrue(any(r.get('fail')==4201 for r in rows));self.assertFalse(any(r.get('stage')==60 for r in rows))
 def test_unbound_invalid_factory_does_not_emit_late_diagnostic(self):
  for fault in ('factory_null','abi','struct_size'):
   with self.subTest(fault=fault):
    p,rows=self.run_case(fault);self.assertEqual(p.returncode,73);self.assertFalse(any(r.get('diagnostic')for r in rows));self.assertEqual(next(r for r in rows if 'arm'in r)['retains'],0)
 def test_witness_reference_and_observer_release_are_ordered_before_driver_shutdown(self):
  p,rows=self.run_case('okay');self.assertEqual(p.returncode,0)
  retain=next(i for i,r in enumerate(rows)if r.get('witness_reference')==1);release=next(i for i,r in enumerate(rows)if r.get('witness_reference')==0)
  owner=next(i for i,r in enumerate(rows)if r.get('owner_release'));stage60=next(i for i,r in enumerate(rows)if r.get('stage')==60);shutdown=next(i for i,r in enumerate(rows)if r.get('driver_shutdown'))
  self.assertLess(retain,release);self.assertLess(release,owner);self.assertLess(owner,stage60);self.assertLess(stage60,shutdown)
  self.assertEqual(next(r for r in rows if 'post_shutdown_driver_calls'in r)['post_shutdown_driver_calls'],0)
 def test_no_kernel_is_run_at_registration_or_main_return(self):
  p,rows=self.run_case('okay');self.assertEqual(p.returncode,0)
  self.assertEqual(next(r for r in rows if 'registration'in r),{'registration':1,'launches_before_return':0})
 def test_missing_registration_cannot_silently_succeed_at_ELF_finalizer(self):
  p,rows=self.run_case('skip_register');self.assertEqual(p.returncode,73);self.assertFalse(any(r.get('slot')==5 for r in rows))
 def test_failed_registration_never_runs_a_late_kernel(self):
  p,rows=self.run_case('registration_failure');self.assertEqual(p.returncode,73);self.assertFalse(any(r.get('slot')==5 for r in rows))
 def test_rejected_late_mark_forces_process_exit73(self):
  p,r=self.run_case('closed');self.assertEqual(p.returncode,73);self.assertTrue(any(x.get('fail')==4201 for x in r));self.assertNotIn(60,[x.get('stage')for x in r])
 def test_missing_explicit_root_gate_is_nonzero_and_no_kernel(self):
  p,r=self.run_case('okay',{'TULSHE_MAYA_CUPTI_EXECUTE':''});self.assertEqual(p.returncode,73);self.assertEqual(next(x for x in r if 'arm'in x)['arm'],0);self.assertFalse(any(x.get('launches')for x in r))
 def test_wrong_visible_physical_uuid_refuses_arm(self):
  p,r=self.run_case('okay',{'NVIDIA_VISIBLE_DEVICES':'GPU-00000000-0000-0000-0000-000000000005'});self.assertEqual(p.returncode,73);self.assertTrue(any(x.get('fail')==4102 for x in r))
 def test_cdi_void_uses_armed_driver_uuid_and_preserves_late_witness(self):
  p,rows=self.run_case('okay',{'NVIDIA_VISIBLE_DEVICES':'void'});self.assertEqual(p.returncode,0,p.stderr)
  self.assertEqual(next(r for r in rows if 'arm'in r),{'arm':1,'launches_before_atexit':0,'retains':1})
  self.assertEqual([r['stage']for r in rows if 'stage'in r],[40,50,60]);self.assertEqual([r for r in rows if 'release'in r],[{'release':1,'launches':1}])
 def test_cdi_void_still_rejects_wrong_actual_driver_uuid(self):
  p,r=self.run_case('uuid',{'NVIDIA_VISIBLE_DEVICES':'void'});self.assertEqual(p.returncode,73);self.assertTrue(any(x.get('fail')==4104 for x in r));self.assertFalse(any(x.get('retains')for x in r))
 def test_cdi_void_still_rejects_mismatched_early_driver_uuid(self):
  p,r=self.run_case('getter_mismatch',{'NVIDIA_VISIBLE_DEVICES':'void'});self.assertEqual(p.returncode,73);self.assertTrue(any(x.get('fail')==4104 for x in r));self.assertFalse(any(x.get('retains')for x in r))
 def test_all_other_physical_environment_forms_refuse_before_driver_retain(self):
  for physical in ('all','none','','0','4','void ','VOID','GPU-00000000','GPU-00000000-0000-0000-0000-000000000005','GPU-00000000-0000-0000-0000-000000000000,all'):
   with self.subTest(physical=physical):
    p,r=self.run_case('okay',{'NVIDIA_VISIBLE_DEVICES':physical});self.assertEqual(p.returncode,73);self.assertTrue(any(x.get('fail')==4102 for x in r));self.assertFalse(any(x.get('retains')for x in r))
 def test_ambiguous_cuda_namespace_refuses_arm(self):
  p,r=self.run_case('okay',{'CUDA_VISIBLE_DEVICES':'0,1'});self.assertEqual(p.returncode,73);self.assertTrue(any(x.get('fail')==4102 for x in r))

def rejected_case(case):
 def run(self):
  p,rows=self.run_case(case);self.assertEqual(p.returncode,73,(case,p.stderr,rows));self.assertTrue(any('fail'in r for r in rows)or case in ('abi','struct_size','factory_null','register_before_arm'))
 return run
for case in ('init','version','count','name','uuid','minor','retain','push','pop','wrong_pop','allocate','htod','module','function','stream','launch','sync','dtoh','counter','value','mark50','mark60','stream_destroy','unload','free','release','abi','struct_size','factory_null','foreign_api','duplicate_arm','getter_null','getter_short','getter_mismatch','witness_retain_hook','witness_release_hook','observer_release','registration_hook','duplicate_register','register_before_python','register_before_arm'):
 setattr(LateWitnessTests,'test_refuse_'+case,rejected_case(case))
if __name__=='__main__':unittest.main()
