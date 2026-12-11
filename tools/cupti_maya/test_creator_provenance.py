"""Creator binding protocol and finite hash quotas, CPU only, libc ELF checked."""
import json,re,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
class CreatorProvenanceTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temporary=tempfile.TemporaryDirectory(prefix='tulshe-creator-cpu-');cls.binary=Path(cls.temporary.name)/'creator-test'
  p=subprocess.run(['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror',str(ROOT/'creator_provenance.c'),str(ROOT/'test_creator_provenance.c'),'-o',str(cls.binary)],capture_output=True,text=True,timeout=30)
  if p.returncode:raise AssertionError(p.stderr)
  p=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,text=True,check=True,timeout=10)
  if set(re.findall(r'\(NEEDED\).*?\[([^]]+)\]',p.stdout))!={'libc.so.6'}:raise AssertionError('CPU_CREATOR_ELF_CLOSURE')
 @classmethod
 def tearDownClass(cls):cls.temporary.cleanup()
 def case(self,name):
  p=subprocess.run([str(self.binary),name],capture_output=True,text=True,timeout=10)
  self.assertEqual(p.returncode,0,(name,p.stdout,p.stderr));rows=[json.loads(x)for x in p.stdout.splitlines()];self.assertTrue(rows[-1]['passed']);self.assertEqual(rows[-1]['cuda_calls'],0);self.assertFalse(rows[-1]['native_qualification']);return rows
 def test_maximum65536_frames_have_bounded_memory_and_hash_work(self):
  rows=self.case('volume65536');self.assertEqual(rows[0]['frames'],65536);self.assertLess(rows[0]['memory_bytes'],64*1024**2);self.assertLess(rows[0]['probes'],40*65536)
 def test_128_real_production_bucket_collisions_keep_correct_lookup(self):self.case('collisions128')
 def test_129th_real_bucket_collision_refuses_all_type_authority(self):self.case('collisions129')

CASES=('positive','interleaved_threads','unassigned_extras','ordinary_kernel','multiple_queries','historical_closed_binding','unsupported_captured','invalid_limits','frame_quota','thread_quota','zero_thread','zero_context','zero_correlation','zero_enter_sequence','bad_capture_boolean','exit_without_enter','correlation_reused','sequence_reused','duplicate_node','node_id_other_graph','late_after_finish','double_finish','query_required','extra_query_cannot_validate_source','query_mismatch','query_failure','query_early_sequence','query_reuse','unclosed','nested_supported','nested_unsupported','nested_noncaptured','missing_node','failed_without_node','wrong_created_context','zero_graph','zero_node','early_created_sequence','other_thread_cannot_bind','ambiguous_created','query_before_close','wrong_exit_context','wrong_exit_stream','wrong_exit_correlation','wrong_exit_cbid','early_exit_sequence','exit_capture_false','failed_api')
def scenario(name):
 def test(self):self.case(name)
 return test
for name in CASES:setattr(CreatorProvenanceTests,'test_'+name,scenario(name))
if __name__=='__main__':unittest.main()
