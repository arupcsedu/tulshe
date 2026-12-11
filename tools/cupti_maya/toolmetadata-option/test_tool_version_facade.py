"""Focused synthetic facade tests. No target/module/compiler execution."""
import base64,copy,hashlib,importlib.util,json,os,stat,subprocess,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
class Delegate:
 STDOUT=-2
 def __init__(self):self.calls=[]
 def check_output(self,*args,**kwargs):self.calls.append((args,kwargs));return b'delegated'
 def run(self,*args,**kwargs):return('ordinary-run',args,kwargs)
class ToolFacade(unittest.TestCase):
 def setUp(self):
  s=importlib.util.spec_from_file_location('synthetic_authentic_tool',ROOT/'tool_version_facade.py');self.m=importlib.util.module_from_spec(s);s.loader.exec_module(self.m);self.fact=json.loads((ROOT/'authentic-tool-fact-v1.json').read_bytes());self.delegate=Delegate();self.raw=base64.b64decode(self.fact['stdout_base64']);self.knobs=types.SimpleNamespace(__file__=self.fact['knobs_path'],subprocess=self.delegate);self.compiler=types.SimpleNamespace(__file__=self.fact['compiler_path'],subprocess=self.delegate)
 def install(self):
  importer=lambda name:self.knobs if name=='triton.knobs'else self.compiler
  with patch.object(self.m,'_authentic_tool_sources')as checked,patch.object(self.m,'_authentic_tool_subprocess',self.delegate),patch.object(self.m._authentic_tool_importlib,'import_module',side_effect=importer):self.m._authentic_tool_install(self.fact)
  return checked
 def test_actual_fact_bytes_are_exact_not_an_assumed_version(self):
  raw,_=self.m._authentic_tool_validate(self.fact);self.assertEqual(len(raw),213);self.assertEqual(hashlib.sha256(raw).hexdigest(),'fa907b5b2170c6af98f25e6f8e79e2d273b0985f604c905a42f2a6607a284912');self.assertEqual(raw,self.raw)
 def test_both_exact_original_version_signatures_use_authentic_bytes(self):
  self.install();facade=self.knobs.subprocess
  with patch.object(self.m,'_authentic_tool_sources')as checked:
   self.assertEqual(facade.check_output([self.fact['tool_path'],'--version']),self.raw);self.assertEqual(facade.check_output([self.fact['tool_path'],'--version'],stderr=-2),self.raw);self.assertEqual(checked.call_count,2)
  self.assertEqual(self.delegate.calls,[])
 def test_all_other_commands_and_options_delegate_unchanged(self):
  self.install();facade=self.knobs.subprocess;variants=[(([self.fact['tool_path'],'--help'],),{}),((['/different/tool','--version'],),{}),(((self.fact['tool_path'],'--version'),),{}),(([self.fact['tool_path'],'--version'],),{'text':True}),(([self.fact['tool_path'],'--version'],),{'stderr':None}),(([self.fact['tool_path'],'--version'],),{'stderr':True}),(([self.fact['tool_path'],'--version'],1),{})]
  for args,kwargs in variants:self.assertEqual(facade.check_output(*args,**kwargs),b'delegated')
  self.assertEqual(self.delegate.calls,variants);self.assertEqual(facade.run('compile'),('ordinary-run',('compile',),{}))
 def test_only_two_module_bindings_change_stdlib_is_untouched_and_repeat_is_bound(self):
  original=subprocess.check_output;self.install();self.assertIs(self.knobs.subprocess,self.compiler.subprocess);self.assertIs(subprocess.check_output,original)
  with patch.object(self.m,'_authentic_tool_sources'),patch.object(self.m._authentic_tool_importlib,'import_module',side_effect=AssertionError('repeat must not import')):self.m._authentic_tool_install(self.fact)
  self.compiler.subprocess=self.delegate
  with patch.object(self.m,'_authentic_tool_sources'),self.assertRaises(RuntimeError):self.m._authentic_tool_install(self.fact)
 def test_self_consistent_but_inauthentic_or_extra_facts_are_refused(self):
  wrong=copy.deepcopy(self.fact);raw=b'fake release 12.8';wrong.update(stdout_base64=base64.b64encode(raw).decode(),stdout_sha256=hashlib.sha256(raw).hexdigest(),stdout_size_bytes=len(raw))
  for value in(wrong,{**self.fact,'extra':'not-authorized'},{**self.fact,'tool_path':'/other'},{**self.fact,'stderr_size_bytes':1}):
   with self.subTest(keys=list(value)),self.assertRaises(RuntimeError):self.m._authentic_tool_validate(value)
 def test_source_authentication_failure_prevents_cache_and_binding_install(self):
  with patch.object(self.m,'_authentic_tool_sources',side_effect=RuntimeError('source drift')),self.assertRaises(RuntimeError):self.m._authentic_tool_install(self.fact)
  self.assertIsNone(self.m._authentic_tool_state);self.assertIs(self.knobs.subprocess,self.delegate)
  self.install()
  with patch.object(self.m,'_authentic_tool_sources',side_effect=RuntimeError('later source drift')),self.assertRaises(RuntimeError):self.knobs.subprocess.check_output([self.fact['tool_path'],'--version'])
 def test_preexisting_unknown_module_binding_is_not_adopted(self):
  self.knobs.subprocess=object();importer=lambda name:self.knobs if name=='triton.knobs'else self.compiler
  with patch.object(self.m,'_authentic_tool_sources'),patch.object(self.m,'_authentic_tool_subprocess',self.delegate),patch.object(self.m._authentic_tool_importlib,'import_module',side_effect=importer),self.assertRaises(RuntimeError):self.m._authentic_tool_install(self.fact)
  self.assertIsNone(self.m._authentic_tool_state);self.assertIs(self.compiler.subprocess,self.delegate)
 def test_file_hash_checker_is_bounded_and_rejects_changed_bytes_or_public_mode(self):
  with tempfile.TemporaryDirectory()as tmp:
   path=Path(tmp)/'source';path.write_bytes(b'abc');path.chmod(0o600);real_fstat=os.fstat;real_lstat=os.lstat
   def root_info(info):return types.SimpleNamespace(**{name:(0 if name=='st_uid'else getattr(info,name))for name in('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')})
   with patch.object(self.m._authentic_tool_os,'fstat',side_effect=lambda fd:root_info(real_fstat(fd))),patch.object(self.m._authentic_tool_os,'lstat',side_effect=lambda p:root_info(real_lstat(p))):
    self.m._authentic_tool_file(str(path),hashlib.sha256(b'abc').hexdigest(),3)
    path.write_bytes(b'xyz')
    with self.assertRaises(RuntimeError):self.m._authentic_tool_file(str(path),hashlib.sha256(b'abc').hexdigest(),3)
    path.chmod(0o660)
    with self.assertRaises(RuntimeError):self.m._authentic_tool_file(str(path),hashlib.sha256(b'xyz').hexdigest(),3)
if __name__=='__main__':unittest.main()
