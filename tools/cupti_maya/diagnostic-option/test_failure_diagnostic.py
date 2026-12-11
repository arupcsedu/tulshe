"""Pure CPU privacy/typing/trace bounds. No model, files or resource clients."""
import contextlib,hashlib,importlib.util,io,json,sys,types,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('optional_failure_diagnostic',HERE/'failure_diagnostic.py')
M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
def digest(value):return hashlib.sha256(value.encode('utf8','surrogatepass')if type(value)is str else value).hexdigest()

class FailureDiagnostic(unittest.TestCase):
 def test_closed_keys_and_no_trace_for_unraised_exception(self):
  r=M.failure_record(ValueError('never include this message'))
  self.assertEqual(set(r),{'schema_version','errno','filename_sha256','exception_class_sha256','trace_frames','trace_truncated'})
  self.assertEqual(r['schema_version'],'tulshe-python-failure-diagnostic-v1');self.assertIsNone(r['errno']);self.assertIsNone(r['filename_sha256']);self.assertEqual(r['trace_frames'],[]);self.assertFalse(r['trace_truncated']);self.assertEqual(r['exception_class_sha256'],digest('builtins.ValueError'))
 def test_errno_and_filename_from_oserror_are_typed_and_hashed_only(self):
  r=M.failure_record(FileNotFoundError(2,'private error message','/private/secret/input-request'))
  self.assertEqual(r['errno'],2);self.assertEqual(r['filename_sha256'],digest('/private/secret/input-request'));self.assertNotIn('secret',json.dumps(r));self.assertNotIn('message',json.dumps(r))
 def test_errno_int32_boundaries(self):
  for value in(-2**31,0,2**31-1):self.assertEqual(M.failure_record(OSError(value,'message'))['errno'],value)
 def test_errno_bool_nonint_and_overflow_are_null(self):
  for value in(True,False,1.5,'2',None,2**31,-2**31-1):
   with self.subTest(value=value):self.assertIsNone(M.failure_record(OSError(value,'message'))['errno'])
 def test_bytes_and_unicode_filenames_are_hashed_without_repr(self):
  for filename in(b'/private/\xff', '/private/\u09ac', '/private/\udcff'):
   with self.subTest(filename=filename):self.assertEqual(M.failure_record(OSError(5,'message',filename))['filename_sha256'],digest(filename))
 def test_empty_filename_is_a_hash_not_missing(self):self.assertEqual(M.failure_record(OSError(5,'message',''))['filename_sha256'],digest(''))
 def test_arbitrary_filename_never_coerced(self):
  class CannotCoerce:
   def __str__(self):raise AssertionError('must not coerce filename')
   def __repr__(self):raise AssertionError('must not repr filename')
  self.assertIsNone(M.failure_record(OSError(5,'message',CannotCoerce()))['filename_sha256'])
 def test_instance_overrides_messages_args_and_chains_are_never_accessed(self):
  class Hostile(OSError):
   @property
   def errno(self):raise AssertionError('subclass errno property')
   @property
   def filename(self):raise AssertionError('subclass filename property')
   def __getattribute__(self,name):raise AssertionError('instance dynamic lookup: '+name)
   def __str__(self):raise AssertionError('must not format message')
   def __repr__(self):raise AssertionError('must not format exception')
  error=Hostile(13,'secret','/private/file');r=M.failure_record(error);self.assertEqual(r['errno'],13);self.assertEqual(r['filename_sha256'],digest('/private/file'))
 def test_metaclass_dynamic_module_descriptor_is_not_executed(self):
  class Meta(type):
   @property
   def __module__(cls):raise AssertionError('do not invoke metaclass property')
  class PrivateClass(Exception,metaclass=Meta):pass
  self.assertEqual(M.failure_record(PrivateClass('secret'))['exception_class_sha256'],digest(__name__+'.'+PrivateClass.__qualname__))
 def test_regular_raised_trace_contains_only_hashed_code_metadata(self):
  secret_local='private body prompt token'
  try:raise RuntimeError(secret_local)
  except RuntimeError as error:r=M.failure_record(error);original=error.__traceback__
  self.assertEqual(len(r['trace_frames']),1);frame=r['trace_frames'][0];self.assertEqual(set(frame),{'filename_sha256','function_sha256','line_number'});self.assertEqual(frame['filename_sha256'],digest(__file__));self.assertEqual(frame['function_sha256'],digest('test_regular_raised_trace_contains_only_hashed_code_metadata'));self.assertEqual(frame['line_number'],original.tb_lineno);self.assertNotIn(secret_local,json.dumps(r));self.assertNotIn(__file__,json.dumps(r));self.assertFalse(r['trace_truncated'])
 def synthetic_trace(self,count,line_start=1):
  frame=sys._getframe();tail=None
  for line in range(line_start+count-1,line_start-1,-1):tail=types.TracebackType(tail,frame,frame.f_lasti,line)
  error=RuntimeError('not exported');error.__traceback__=tail;return error
 def test_max24_frames_retains_last_frames_and_marks_truncated(self):
  r=M.failure_record(self.synthetic_trace(30));self.assertEqual(len(r['trace_frames']),24);self.assertEqual([x['line_number']for x in r['trace_frames']],list(range(7,31)));self.assertTrue(r['trace_truncated'])
 def test_exact24_is_complete(self):
  r=M.failure_record(self.synthetic_trace(24));self.assertEqual(len(r['trace_frames']),24);self.assertFalse(r['trace_truncated'])
 def test_1024_traversal_cap_retains_only_visited_tail(self):
  r=M.failure_record(self.synthetic_trace(1100));self.assertEqual(len(r['trace_frames']),24);self.assertEqual([x['line_number']for x in r['trace_frames']],list(range(1001,1025)));self.assertTrue(r['trace_truncated'])
 def test_unknown_or_outofrange_line_number_is_numeric_zero_and_truncated(self):
  r=M.failure_record(self.synthetic_trace(1,-2));self.assertEqual(r['trace_frames'][0]['line_number'],0);self.assertTrue(r['trace_truncated'])
  self.assertEqual(M.failure_record(self.synthetic_trace(1,2**31-1))['trace_frames'][0]['line_number'],2**31-1)
  with self.assertRaises(OverflowError):self.synthetic_trace(1,2**31)
 def test_exception_chain_is_not_traversed_or_serialized(self):
  a=ValueError('outer private');b=OSError(13,'inner private','/inner-secret');a.__cause__=b;a.__context__=self.synthetic_trace(1100);r=M.failure_record(a);self.assertEqual(r['trace_frames'],[]);self.assertIsNone(r['errno']);self.assertNotIn('inner',json.dumps(r))
 def test_hashing_large_strings_is_chunked_and_exact(self):
  text='\u09ac'*20000;self.assertEqual(M.failure_record(OSError(5,'message',text))['filename_sha256'],digest(text))
 def test_deterministic_and_does_not_mutate_exception(self):
  error=self.synthetic_trace(3);before=(error.args,error.__traceback__,error.__cause__,error.__context__);self.assertEqual(M.failure_record(error),M.failure_record(error));self.assertEqual((error.args,error.__traceback__,error.__cause__,error.__context__),before)
 def test_no_stdout_or_stderr_output(self):
  out=io.StringIO();err=io.StringIO()
  with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):M.failure_record(OSError(5,'secret','/secret'))
  self.assertEqual(out.getvalue(),'');self.assertEqual(err.getvalue(),'')
 def test_non_exception_input_is_refused_without_coercion(self):
  for value in(None,{},'secret',123):
   with self.assertRaisesRegex(TypeError,'BASE_EXCEPTION_REQUIRED'):M.failure_record(value)

if __name__=='__main__':unittest.main()
