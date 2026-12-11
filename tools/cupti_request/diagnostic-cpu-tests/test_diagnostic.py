"""Real numeric stdout sink, libc-only fake process; no target libraries."""
import importlib.util,json,re,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;N=HERE.parent
path=N/'independent/failure_journal.py'
spec=importlib.util.spec_from_file_location('independent_failure_journal_cpu',path);journal=importlib.util.module_from_spec(spec);spec.loader.exec_module(journal)
class DiagnosticTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory(prefix='tulshe-numeric-journal-cpu-');cls.binary=Path(cls.temp.name)/'fake-journal'
  command=['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread',str(N/'diagnostic.c'),str(HERE/'fake_journal_main.c'),'-Wl,--wrap=poll','-Wl,--wrap=write','-o',str(cls.binary)]
  done=subprocess.run(command,capture_output=True,text=True,timeout=30)
  if done.returncode:raise AssertionError(done.stderr)
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,text=True,check=True,timeout=5).stdout
  if re.findall(r'\(NEEDED\).*?\[([^]]+)\]',dynamic)!=['libc.so.6']:raise AssertionError('FAKE_JOURNAL_ELF_LIBC_ONLY')
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def run_case(self,mode):return subprocess.run([str(self.binary),mode],capture_output=True,stdin=subprocess.DEVNULL,timeout=10)
 def rows(self,process):return [json.loads(line)for line in process.stdout.splitlines()]
 def test_preserved_original_stdout_after_quiet_and_first_reason_before_cascade(self):
  p=self.run_case('positive');self.assertEqual(p.returncode,0,p.stderr);r=journal.verify_bytes(p.stdout)
  self.assertEqual(r['records'],4);self.assertEqual(r['first_collector_error_record']['code'],'UNSUPPORTED_RUNTIME_LAUNCH_OR_GRAPH_MODE')
  rows=self.rows(p);self.assertEqual([r['event']for r in rows],['journal_started','collector_error','technical_failure','cuda_failure'])
  self.assertEqual(rows[1]['callback_id'],307);self.assertEqual(rows[1]['callback_sequence'],123);self.assertEqual(rows[2]['technical_code'],4201);self.assertEqual(rows[3]['status'],201)
 def test_idempotent_start_produces_one_start(self):
  p=self.run_case('ordinary');self.assertEqual(p.returncode,0);self.assertEqual(journal.verify_bytes(p.stdout)['records'],2)
 def test_multiple_threads_have_contiguous_atomic_records_and_private_context(self):
  p=self.run_case('threads');self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(journal.verify_bytes(p.stdout)['records'],129)
  rows=self.rows(p)[1:];self.assertEqual(len({r['host_thread_id']for r in rows}),8)
  for row in rows:self.assertEqual(row['callback_id'],307+row['detail']//16);self.assertEqual(row['callback_sequence'],100+row['detail']//16)
 def test_record_quota_failure_is_sticky_and_nonzero(self):
  p=self.run_case('quota');self.assertEqual(p.returncode,81);self.assertEqual(journal.verify_bytes(p.stdout)['records'],2048);self.assertLessEqual(len(p.stdout),1024**2)
 def test_long_static_codes_remain_within_both_quotas(self):
  p=self.run_case('byte_quota');self.assertEqual(p.returncode,81);r=journal.verify_bytes(p.stdout);self.assertLessEqual(r['records'],2048);self.assertLessEqual(len(p.stdout),1024**2)
 def test_dynamic_code_cannot_enter_log(self):
  p=self.run_case('bad_code');self.assertEqual(p.returncode,81);self.assertNotIn(b'private',p.stdout);self.assertEqual(journal.verify_bytes(p.stdout)['records'],1)
 def test_unknown_event_refuses(self):
  p=self.run_case('unknown_event');self.assertEqual(p.returncode,81);self.assertEqual(journal.verify_bytes(p.stdout)['records'],1)
 def test_missing_start_refuses_without_adopting_quiet_stdout(self):
  p=self.run_case('before_start');self.assertEqual(p.returncode,81);self.assertEqual(p.stdout,b'')
 def test_readonly_stdout_refuses(self):
  p=self.run_case('readonly_stdout');self.assertEqual(p.returncode,81);self.assertEqual(p.stdout,b'')
 def test_regular_stdout_refuses(self):
  with tempfile.TemporaryFile()as output:
   p=subprocess.run([str(self.binary),'ordinary'],stdout=output,stderr=subprocess.PIPE,timeout=5);self.assertEqual(p.returncode,81);output.seek(0);self.assertEqual(output.read(),b'')
 def test_incorrect_first_error_flag_refuses(self):
  for mode in ('false_first','repeated_first'):
   p=self.run_case(mode);self.assertEqual(p.returncode,81);journal.verify_bytes(p.stdout)
 def test_second_distinct_error_preserves_first(self):
  p=self.run_case('second_error');self.assertEqual(p.returncode,0);self.assertEqual(journal.verify_bytes(p.stdout)['collector_error_records'],2)
 def test_poll_timeout_and_write_error_are_nonzero(self):
  for mode in ('poll_timeout','write_error','write_eagain'):
   p=self.run_case(mode);self.assertEqual(p.returncode,81);self.assertEqual(journal.verify_bytes(p.stdout)['records'],1)
 def test_partial_write_remains_visible_and_cannot_parse_as_complete(self):
  p=self.run_case('write_short');self.assertEqual(p.returncode,81)
  with self.assertRaises(ValueError):journal.verify_bytes(p.stdout)
if __name__=='__main__':unittest.main()
