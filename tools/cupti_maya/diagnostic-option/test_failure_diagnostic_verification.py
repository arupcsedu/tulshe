"""Inert privacy/provenance boundary controls for the technical failure DTO."""
import copy,importlib.util,unittest
from pathlib import Path
p=Path(__file__).with_name('failure_diagnostic_verification.py');s=importlib.util.spec_from_file_location('diagnostic_reader',p);M=importlib.util.module_from_spec(s);s.loader.exec_module(M)
def sample():return {'schema_version':'tulshe-python-failure-diagnostic-v1','errno':1,'filename_sha256':'a'*64,'exception_class_sha256':'b'*64,'trace_frames':[{'filename_sha256':'c'*64,'function_sha256':'d'*64,'line_number':42}],'trace_truncated':False}
def result():return {'scope_sha256':'1'*64,'adapter_digest':'2'*64,'state':'failed','cuda_synchronized_before_exit':True,'error_class':'PermissionError','error_code':'NATIVE_GENERATION_FAILED','failure_diagnostic':sample()}
class FailureDTO(unittest.TestCase):
 def test_valid_hash_only_diagnostic_retains_no_success_authority(self):
  record=sample();before=copy.deepcopy(record);v=M.verify_diagnostic(record);self.assertEqual(record,before);self.assertEqual(v['errno'],1);self.assertFalse(v['native_model_success']);self.assertFalse(v['failure_origin_established']);self.assertFalse(v['maximum_traversal_inferred_from_dto'])
 def test_empty_trace_is_valid(self):
  x=sample();x['trace_frames']=[];self.assertEqual(M.verify_diagnostic(x)['retained_frames'],0)
 def test_exact24_frames_can_be_complete_or_truncated(self):
  for flag in (False,True):
   x=sample();x['trace_frames']*=24;x['trace_truncated']=flag;self.assertEqual(M.verify_diagnostic(x)['retained_frames'],24)
 def test_25_frames_refused(self):
  x=sample();x['trace_frames']*=25
  with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_null_oserror_fields_allowed(self):
  x=sample();x['errno']=x['filename_sha256']=None;self.assertIsNone(M.verify_diagnostic(x)['errno'])
 def test_errno_signed32_endpoints(self):
  for value in (-2**31,2**31-1):
   x=sample();x['errno']=value;self.assertEqual(M.verify_diagnostic(x)['errno'],value)
 def test_errno_overflow_and_bool_refused(self):
  for value in (-2**31-1,2**31,True,1.0,'1'):
   x=sample();x['errno']=value
   with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_wrong_schema_and_raw_message_refused(self):
  for change in ({'schema_version':'v2'},{'message':'secret'}):
   x=sample();x.update(change)
   with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_hash_cannot_be_uppercase_short_or_nonhex(self):
  for key in ('filename_sha256','exception_class_sha256'):
   for value in ('A'*64,'a'*63,'g'*64,5):
    x=sample();x[key]=value
    with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_exception_class_hash_must_not_be_null(self):
  x=sample();x['exception_class_sha256']=None
  with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_frame_raw_filename_function_or_locals_refused(self):
  for key in ('filename','function','locals','message'):
   x=sample();x['trace_frames'][0][key]='private'
   with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_missing_frame_fields_refused(self):
  x=sample();del x['trace_frames'][0]['function_sha256']
  with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_nonlist_or_nondict_frames_refused(self):
  for value in ((),None,[None]):
   x=sample();x['trace_frames']=value
   with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_line_number_zero_and_int32_max_allowed(self):
  for value in (0,2**31-1):
   x=sample();x['trace_frames'][0]['line_number']=value;M.verify_diagnostic(x)
 def test_line_number_negative_overflow_or_bool_refused(self):
  for value in (-1,2**31,False,1.0):
   x=sample();x['trace_frames'][0]['line_number']=value
   with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_truncation_requires_bool(self):
  x=sample();x['trace_truncated']=0
  with self.assertRaises(ValueError):M.verify_diagnostic(x)
 def test_failed_result_matches_external_input_and_adapter(self):
  x=M.verify_failed_result(result(),'1'*64,'2'*64);self.assertTrue(x['externally_pinned_input']);self.assertFalse(x['native_model_success'])
 def test_stale_input_or_adapter_refused(self):
  for a,b in (('3'*64,'2'*64),('1'*64,'3'*64)):
   with self.assertRaises(ValueError):M.verify_failed_result(result(),a,b)
 def test_completed_state_and_metadata_do_not_pass_failure_reader(self):
  for change in ({'state':'completed'},{'metadata':{}},{'cuda_synchronized_before_exit':1}):
   x=result();x.update(change)
   with self.assertRaises(ValueError):M.verify_failed_result(x,'1'*64,'2'*64)
 def test_error_fields_cannot_contain_messages_paths_or_huge_strings(self):
  for key in ('error_class','error_code'):
   for value in ('/private/file','message secret','A'*129,1):
    x=result();x[key]=value
    with self.assertRaises(ValueError):M.verify_failed_result(x,'1'*64,'2'*64)
 def test_cancelled_result_is_diagnostic_only(self):
  x=result();x['state']='cancelled';x['cuda_synchronized_before_exit']=False;self.assertFalse(M.verify_failed_result(x,'1'*64,'2'*64)['native_model_success'])
if __name__=='__main__':unittest.main()
