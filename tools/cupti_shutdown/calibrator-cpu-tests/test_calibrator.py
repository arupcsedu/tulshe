"""Actual early ELF and calibrator, fake Driver/collector and libc only."""
import fcntl,json,os,re,stat,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;N=HERE.parent;SDK=Path(os.environ['TULSHE_CUPTI_SDK']).resolve()/'site-packages'
class CalibratorTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-shutdown-cpu-');cls.build=Path(cls.tmp.name);cls.early=cls.build/'libshutdown_fake.so';cls.binary=cls.build/'shutdown_fake'
  base=['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include')]
  commands=[base+['-fPIC','-shared',str(N/'early_capture.c'),str(N/'diagnostic.c'),str(HERE/'fake_driver_collector.c'),'-Wl,-z,defs','-o',str(cls.early)],base+['-DREQUEST_SHUTDOWN_CPU_TEST',str(N/'calibrate.c'),'-L'+str(cls.build),'-lshutdown_fake','-Wl,-z,defs','-Wl,-rpath,$ORIGIN','-o',str(cls.binary)]]
  for cmd in commands:
   p=subprocess.run(cmd,capture_output=True,text=True,timeout=30)
   if p.returncode:raise AssertionError(p.stderr)
  allowed={cls.early.name:{'libc.so.6','ld-linux-x86-64.so.2'},cls.binary.name:{'libshutdown_fake.so','libc.so.6'}}
  for binary in (cls.early,cls.binary):
   raw=subprocess.run(['/usr/bin/readelf','-d',str(binary)],capture_output=True,text=True,check=True,timeout=5).stdout;needed=set(re.findall(r'\(NEEDED\).*?\[([^]]+)\]',raw))
   if needed!=allowed[binary.name]:raise AssertionError(('FAKE_ELF_CLOSURE',binary.name,needed))
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def run_case(self,fault='okay',setup=None,env_change=None,args=None,hold_lock=False):
  with tempfile.TemporaryDirectory(prefix='tulshe-shutdown-output-')as temp:
   root=Path(temp);shared=root/'shared';shared.mkdir(mode=0o700);lock=shared/'gpu4.lock';lock.write_bytes(b'');lock.chmod(0o600);poison=shared/'gpu4.lock.poison';poison.write_bytes(b'owned-root-marker');poison.chmod(0o600);out=root/'out';out.mkdir(mode=0o700);final=out/'capture.json'
   if setup:setup(root,shared,out,final)
   env={'PATH':'/usr/bin:/bin','TULSHE_SHUTDOWN_CONTROL_EXECUTE':'GPU4_ONLY','CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':'void','REQUEST_SHUTDOWN_CPU_SHARED':str(shared),'SHUTDOWN_CPU_FAULT':fault}
   if env_change:env.update(env_change)
   owned=lock.open('rb')if hold_lock else None
   if owned:fcntl.flock(owned,fcntl.LOCK_EX|fcntl.LOCK_NB)
   try:p=subprocess.run([str(self.binary),*(args or ['--mode','main_plus_atexit','--gpu4-uuid','GPU-00000000-0000-0000-0000-000000000004','--output',str(final)])],env=env,capture_output=True,timeout=5)
   finally:
    if owned:owned.close()
   raw=final.read_bytes()if final.exists()and not final.is_symlink()else None
   return p,{'raw':raw,'mode':stat.S_IMODE(final.stat().st_mode)if raw else None,'links':final.stat().st_nlink if raw else None,'pending':(out/'capture.json.pending').exists()}
 def test_actual_atexit_before_driver_shutdown_then_early_ELF_CUPTI_only_close(self):
  p,s=self.run_case();self.assertEqual(p.returncode,0,p.stderr);r=json.loads(s['raw']);self.assertEqual(r['stages'],list(range(10,100,10)));self.assertEqual((r['kernels'],r['counter'],r['values'],r['syncs']),(2,2,2,2));self.assertTrue(r['driver_dead']);self.assertEqual((r['primary_references'],r['context_depth'],r['owned_resources']),(0,0,0));self.assertEqual((r['dead_driver_sync_calls'],r['dead_driver_reset_calls']),(0,0));self.assertEqual(r['shutdown_status'],4);self.assertEqual((s['mode'],s['links'],s['pending']),(0o600,1,False));self.assertFalse(r['full_request_kernel_time_established'])
 def test_parent_retains_EX_lock_without_child_competing(self):
  p,s=self.run_case(hold_lock=True);self.assertEqual(p.returncode,0);self.assertTrue(json.loads(s['raw'])['passed'])
 def test_observed_early_driver_shutdown_reproduction_fails_closed(self):
  p,s=self.run_case('shutdown_before_witness');self.assertEqual(p.returncode,73);self.assertIsNone(s['raw']);rows=[json.loads(row)for row in p.stdout.splitlines()];self.assertTrue(any(r['technical_code']==6201 and r['status']==4 for r in rows))
 def test_driver_never_shuts_down_cannot_qualify_scope(self):
  p,s=self.run_case('no_shutdown');self.assertNotEqual(p.returncode,0);self.assertFalse(s['raw']and json.loads(s['raw']).get('passed'))
 def test_canonical_private_markers_required_before_begin(self):
  cases=[lambda r,s,o,f:(s/'gpu4.lock.poison').unlink(),lambda r,s,o,f:(s/'gpu4.lock').chmod(0o644),lambda r,s,o,f:(s/'gpu4.lock.poison').chmod(0o644),lambda r,s,o,f:os.link(s/'gpu4.lock.poison',s/'second-link'),lambda r,s,o,f:((s/'gpu4.lock').unlink(),(s/'gpu4.lock').symlink_to(s/'gpu4.lock.poison'))]
  for setup in cases:
   p,s=self.run_case(setup=setup);self.assertEqual(p.returncode,65);self.assertEqual(p.stdout,b'');self.assertIsNone(s['raw']);self.assertFalse(s['pending'])
 def test_environment_gate_and_actual_uuid_count_guard_remain_closed(self):
  for change in ({'TULSHE_SHUTDOWN_CONTROL_EXECUTE':''},{'CUDA_VISIBLE_DEVICES':'0,1'},{'NVIDIA_VISIBLE_DEVICES':'all'},{'NVIDIA_VISIBLE_DEVICES':'none'},{'NVIDIA_VISIBLE_DEVICES':''},{'NVIDIA_VISIBLE_DEVICES':'GPU-00000000'}):
   p,s=self.run_case(env_change=change);self.assertNotEqual(p.returncode,0);self.assertIsNone(s['raw'])
  for fault in ('driver_uuid','device_count'):
   p,s=self.run_case(fault);self.assertNotEqual(p.returncode,0);self.assertIsNone(s['raw'])
 def test_exact_requested_uuid_remains_supported(self):
  p,s=self.run_case(env_change={'NVIDIA_VISIBLE_DEVICES':'GPU-00000000-0000-0000-0000-000000000004'});self.assertEqual(p.returncode,0);self.assertTrue(json.loads(s['raw'])['passed'])
 def test_bad_cli_does_not_begin(self):
  for args in (['--mode','wrong','--gpu4-uuid','GPU-00000000-0000-0000-0000-000000000004','--output','/bad'],['--mode','main_plus_atexit','--gpu4-uuid','GPU-4','--output','/bad'],['--output','/bad']):
   p,s=self.run_case(args=args);self.assertEqual(p.returncode,64);self.assertEqual(p.stdout,b'');self.assertIsNone(s['raw'])
 def test_existing_output_and_pending_never_adopted(self):
  p,s=self.run_case(setup=lambda r,d,o,f:f.write_bytes(b'original'));self.assertNotEqual(p.returncode,0);self.assertEqual(s['raw'],b'original')
  p,s=self.run_case(setup=lambda r,d,o,f:(o/'capture.json.pending').write_bytes(b'original'));self.assertNotEqual(p.returncode,0);self.assertIsNone(s['raw'])
 def test_write_failure_cannot_publish_positive(self):
  p,s=self.run_case('write');self.assertNotEqual(p.returncode,0);self.assertIsNone(s['raw'])
def refusal(fault):
 def method(self):
  p,s=self.run_case(fault);self.assertNotEqual(p.returncode,0,(fault,p.stderr));self.assertFalse(s['raw']and json.loads(s['raw']).get('passed'))
 return method
for name in ('init','allocate','htod','module','function','stream','push_main','pop_main','launch_main','sync_main','dtoh_main','counter_main','mark20','mark40','push_late','pop_late','launch_late','sync_late','dtoh_late','counter_late','stream_destroy','unload','free','release'):
 setattr(CalibratorTests,'test_refuse_'+name,refusal(name))
if __name__=='__main__':unittest.main()
