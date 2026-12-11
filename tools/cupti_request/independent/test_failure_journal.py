"""Fake journal records only; no producer/GPU/container execution."""
import copy,importlib.util,json,os,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location('failure_journal_test',HERE/'failure_journal.py');v=importlib.util.module_from_spec(s);s.loader.exec_module(v)
def record(event='journal_started',ordinal=0):
 return {'schema_version':'tulshe-cupti-failure-journal-v1','event':event,'ordinal':ordinal,'monotonic_ns':1000+ordinal,
  'code':None,'technical_code':0,'status':0,'detail':0,'callback_domain':0,'callback_id':0,'callback_sequence':0,'host_thread_id':1,'process_id':1,
  'first_collector_error':False,'qualification_relaxed':False}
def raw(rows):return b''.join((json.dumps(r,separators=(',',':'))+'\n').encode()for r in rows)
class JournalTests(unittest.TestCase):
 def test_first_actual_reason_preserved_before_late_cascade(self):
  start=record();first=record('collector_error',1);first.update(code='UNSUPPORTED_TYPED_ENQUEUE',callback_domain=1,callback_id=307,callback_sequence=123,first_collector_error=True)
  later=record('technical_failure',2);later.update(technical_code=4201,status=1)
  result=v.verify_bytes(raw([start,first,later]));self.assertEqual(result['first_collector_error_record'],first);self.assertEqual(result['first_failure_record'],first)
  self.assertFalse(result['native_success_established_by_journal']);self.assertFalse(result['full_request_kernel_time_established'])
 def test_well_formed_success_journal_does_not_qualify_native_work(self):
  result=v.verify_bytes(raw([record()]));self.assertTrue(result['well_formed']);self.assertIsNone(result['first_failure_record']);self.assertFalse(result['model_request_qualified'])
 def test_signed_original_CUDA_status_retained(self):
  row=record('cuda_failure',1);row.update(status=-(1<<31),technical_code=4210,detail=(1<<64)-1)
  self.assertEqual(v.verify_bytes(raw([record(),row]))['first_failure_record']['status'],-(1<<31))
 def test_multiple_threads_one_process_permitted(self):
  row=record('lifecycle',1);row['host_thread_id']=19;self.assertTrue(v.verify_bytes(raw([record(),row]))['well_formed'])
 def test_contiguous_ordinal_required(self):
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),record('lifecycle',2)]))
 def test_backward_monotonic_clock_refused(self):
  row=record('lifecycle',1);row['monotonic_ns']=999
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),row]))
 def test_unknown_event_refused(self):
  row=record();row['event']='model_prompt'
  with self.assertRaises(ValueError):v.verify_bytes(raw([row]))
 def test_nonstatic_code_refused(self):
  row=record('collector_error',1);row['code']='prompt: private words'
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),row]))
 def test_extra_key_refused(self):
  row=record();row['prompt']='private'
  with self.assertRaises(ValueError):v.verify_bytes(raw([row]))
 def test_duplicate_key_refused(self):
  r=raw([record()]).replace(b'"ordinal":0',b'"ordinal":0,"ordinal":0')
  with self.assertRaises(ValueError):v.verify_bytes(r)
 def test_missing_terminal_newline_refused(self):
  with self.assertRaises(ValueError):v.verify_bytes(raw([record()])[:-1])
 def test_changed_process_refused(self):
  row=record('lifecycle',1);row['process_id']=2
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),row]))
 def test_relaxed_qualification_refused(self):
  row=record();row['qualification_relaxed']=True
  with self.assertRaises(ValueError):v.verify_bytes(raw([row]))
 def test_boolean_numeric_value_refused(self):
  row=record();row['callback_id']=True
  with self.assertRaises(ValueError):v.verify_bytes(raw([row]))
 def test_signed_status_overflow_refused(self):
  row=record();row['status']=1<<31
  with self.assertRaises(ValueError):v.verify_bytes(raw([row]))
 def test_record_count_overflow_refused(self):
  with self.assertRaises(ValueError):v.verify_bytes(raw([record('journal_started'if i==0 else'lifecycle',i)for i in range(2049)]))
 def test_duplicate_start_refused(self):
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),record('journal_started',1)]))
 def test_private_evidence_permissions(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d)/'journal.jsonl';p.write_bytes(raw([record()]));p.chmod(0o600);self.assertEqual(v.private_bytes(p),p.read_bytes())
   p.chmod(0o644)
   with self.assertRaises(ValueError):v.private_bytes(p)
 def test_first_collector_error_requires_first_true_flag(self):
  row=record('collector_error',1);row['code']='STATIC_ERROR'
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),row]))
 def test_collector_flag_cannot_be_sticky_on_other_events(self):
  row=record('lifecycle',1);row['first_collector_error']=True
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),row]))
 def test_technical_code_is_unsigned32(self):
  row=record('technical_failure',1);row['technical_code']=1<<32
  with self.assertRaises(ValueError):v.verify_bytes(raw([record(),row]))
if __name__=='__main__':unittest.main()
