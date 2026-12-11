"""Eight focused CPU controls. Never executes target/extracted PTXAS code."""
import base64,hashlib,importlib.util,os,subprocess,sys,types,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
PROBE_SHA='9e3466dabbf837aa573d6f81f55f384eaf563e61b7772b345d41ca393e0f9dd1'
path=HERE/'probe.py'
if hashlib.sha256(path.read_bytes()).hexdigest()!=PROBE_SHA:raise RuntimeError('FROZEN_PROBE_SOURCE_REQUIRED')
s=importlib.util.spec_from_file_location('fixed_ptxas_probe_under_test',path);M=importlib.util.module_from_spec(s);s.loader.exec_module(M)
ENV={'NVIDIA_VISIBLE_DEVICES':'void','CUDA_VISIBLE_DEVICES':'','LD_PRELOAD':'','LD_AUDIT':'','CUDA_INJECTION64_PATH':'','CUPTI_INJECTION64_PATH':''}
STDOUT=b'SYNTHETIC CPU fixture only\nCuda compilation tools, release 12.8, V12.8.93\n'
def metadata():return {'device':1,'inode':2,'mode_octal':'0755','uid':0,'gid':0,'nlink':1,'size_bytes':M.EXPECTED_SIZE,'mtime_ns':1,'ctime_ns':1}
class OwnedChild:
 def __init__(self,child):self.child=child;self.stdout=child.stdout;self.stderr=child.stderr;self.kills=0;self.waits=0
 def poll(self):return self.child.poll()
 def kill(self):self.kills+=1;self.child.kill()
 def wait(self,timeout=None):self.waits+=1;return self.child.wait(timeout=timeout)
class HostPythonFactory:
 def __init__(self,code):self.code=code;self.children=[];self.argv=[]
 def __call__(self,argv,**kwargs):
  if argv!=[M.TOOL,'--version']:raise AssertionError('UNREVIEWED_TARGET_ARGUMENTS_REFUSED_BEFORE_HOST_FIXTURE')
  if kwargs!={'stdin':subprocess.DEVNULL,'stdout':subprocess.PIPE,'stderr':subprocess.PIPE,'close_fds':True}:raise AssertionError('EXACT_CLOSED_CHILD_IO_REQUIRED')
  self.argv.append(argv)
  # argv[0] is NEVER executed: this is an isolated trusted host-Python fixture.
  child=subprocess.Popen([sys.executable,'-I','-S','-B','-c',self.code],**kwargs);owned=OwnedChild(child);self.children.append(owned);return owned
 def cleanup(self):
  for owned in self.children:
   if owned.child.poll()is None:owned.child.kill()
   owned.child.wait(timeout=2)
   for handle in(owned.stdout,owned.stderr):
    if not handle.closed:handle.close()
class ProbeCPU(unittest.TestCase):
 def setUp(self):self.factories=[]
 def tearDown(self):
  for factory in self.factories:factory.cleanup()
 def fixture(self,code):f=HostPythonFactory(code);self.factories.append(f);return f
 def test_exact_version_argv_and_io_use_only_host_fixture(self):
  f=self.fixture('import os;os.write(1,'+repr(STDOUT)+')');stdout,stderr,elapsed=M.query(popen_factory=f);self.assertEqual(stdout,STDOUT);self.assertEqual(stderr,b'');self.assertGreater(elapsed,0);self.assertEqual(f.argv,[[M.TOOL,'--version']]);self.assertEqual(f.children[0].child.returncode,0);self.assertEqual(f.children[0].kills,0)
  before=len(f.children)
  with self.assertRaises(AssertionError):M.query(tool='/unreviewed-target',popen_factory=f)
  self.assertEqual(len(f.children),before)
 def test_combined16KiB_cap_kills_and_reaps_only_own_child(self):
  self.assertEqual(M.MAX_OUTPUT,16384);f=self.fixture("import os,time;os.write(1,b'x'*9000);os.write(2,b'y'*9000);time.sleep(10)")
  with self.assertRaisesRegex(M.Refused,'TOOL_VERSION_OUTPUT_LIMIT'):M.query(popen_factory=f)
  self.assertEqual(len(f.children),1);self.assertEqual(f.children[0].kills,1);self.assertIsNotNone(f.children[0].child.returncode);self.assertGreaterEqual(f.children[0].waits,1)
 def test_timeout_kills_and_reaps_only_own_child(self):
  self.assertEqual(M.TIMEOUT,5);f=self.fixture('import time;time.sleep(10)')
  with self.assertRaisesRegex(M.Refused,'TOOL_VERSION_TIMEOUT'):M.query(popen_factory=f,timeout=.05)
  self.assertEqual(f.children[0].kills,1);self.assertIsNotNone(f.children[0].child.returncode);self.assertGreaterEqual(f.children[0].waits,1)
 def test_nonzero_exit_is_reaped_without_signalling_any_other_process(self):
  f=self.fixture('raise SystemExit(7)')
  with self.assertRaisesRegex(M.Refused,'TOOL_VERSION_EXIT_NONZERO'):M.query(popen_factory=f)
  self.assertEqual(f.children[0].child.returncode,7);self.assertEqual(f.children[0].kills,0)
 def test_collect_prequery_postauth_and_parse_preserve_actual_bytes(self):
  order=[]
  def auth():order.append('authenticate');return metadata()
  def query():order.append('query');return STDOUT,b'',123
  with patch.dict(os.environ,ENV,clear=True),patch.object(M,'authenticate',side_effect=auth),patch.object(M,'query',side_effect=query):r=M.collect()
  self.assertEqual(order,['authenticate','query','authenticate']);self.assertEqual(r['version_release'],'12.8');self.assertEqual(base64.b64decode(r['stdout_base64']),STDOUT);self.assertEqual(r['stdout_sha256'],hashlib.sha256(STDOUT).hexdigest());self.assertEqual(r['stdout_size_bytes'],len(STDOUT));self.assertEqual(r['stderr_size_bytes'],0);self.assertEqual(r['argv'],[M.TOOL,'--version']);self.assertTrue(r['child_reaped']);self.assertEqual(r['cuda_api_calls'],r['model_calls']);self.assertEqual(r['model_calls'],0)
 def test_environment_refused_before_authentication_or_child(self):
  for change in({'NVIDIA_VISIBLE_DEVICES':'all'},{'CUDA_VISIBLE_DEVICES':'0'},{'LD_PRELOAD':'bad'},{'LD_AUDIT':'bad'},{'CUDA_INJECTION64_PATH':'bad'},{'CUPTI_INJECTION64_PATH':'bad'}):
   with self.subTest(change=change),patch.dict(os.environ,{**ENV,**change},clear=True),patch.object(M,'authenticate',side_effect=AssertionError('must not authenticate')),patch.object(M,'query',side_effect=AssertionError('must not spawn')),self.assertRaises(M.Refused):M.collect()
 def test_empty_stderr_and_version_shape_are_required(self):
  for stdout,stderr,exception in((STDOUT,b'warning',M.Refused),(b'',b'',M.Refused),(b'unknown format',b'',M.Refused),(b'\xff',b'',UnicodeDecodeError)):
   with self.subTest(stdout=stdout,stderr=stderr),patch.dict(os.environ,ENV,clear=True),patch.object(M,'authenticate',return_value=metadata())as auth,patch.object(M,'query',return_value=(stdout,stderr,1)),self.assertRaises(exception):M.collect()
   self.assertEqual(auth.call_count,2)
 def test_tool_identity_change_after_query_is_refused(self):
  before=metadata();after={**before,'inode':3}
  with patch.dict(os.environ,ENV,clear=True),patch.object(M,'authenticate',side_effect=[before,after])as auth,patch.object(M,'query',return_value=(STDOUT,b'',1))as query,self.assertRaisesRegex(M.Refused,'TOOL_IDENTITY_CHANGED_ACROSS_VERSION_QUERY'):M.collect()
  self.assertEqual(auth.call_count,2);query.assert_called_once_with()

if __name__=='__main__':unittest.main()
