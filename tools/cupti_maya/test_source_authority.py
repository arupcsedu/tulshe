"""CPU numeric authority/quotas; fake ELF dependency closure checked first."""
import json,re,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
class SourceAuthorityTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temporary=tempfile.TemporaryDirectory(prefix='tulshe-source-authority-cpu-');cls.binary=Path(cls.temporary.name)/'source-authority'
  result=subprocess.run(['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror',str(ROOT/'test_source_authority.c'),str(ROOT/'creator_provenance.c'),'-o',str(cls.binary)],capture_output=True,text=True,timeout=30)
  if result.returncode:raise AssertionError(result.stderr)
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,text=True,check=True,timeout=10).stdout
  if set(re.findall(r'\(NEEDED\).*?\[([^]]+)\]',dynamic))!={'libc.so.6'}:raise AssertionError('SOURCE_AUTHORITY_CPU_ELF_CLOSURE')
 @classmethod
 def tearDownClass(cls):cls.temporary.cleanup()
 def case(self,name):
  p=subprocess.run([str(self.binary),name],capture_output=True,text=True,timeout=15);self.assertEqual(p.returncode,0,(name,p.stdout,p.stderr));rows=[json.loads(x)for x in p.stdout.splitlines()];self.assertTrue(rows[-1]['passed']);self.assertEqual(rows[-1]['cuda_calls'],0);self.assertFalse(rows[-1]['model_request_qualified']);return rows
 def test_volume65536_nodes8192_graphs_is_bounded(self):
  row=self.case('volume65536')[0];self.assertEqual((row['nodes'],row['graphs']),(65536,8192));self.assertLess(row['memory_bytes'],64*1024**2);self.assertLess(row['probes'],40*65536)
CASES=('positive','extras','unknown_clone','earliest_instantiation','empty_authority','copy_only_source','invalid_limits','creator_unclosed','creator_failed','creator_type_unknown','creator_wrong_api','creator_not_captured','creator_zero_thread','creator_zero_context','creator_zero_correlation','creator_wrong_created','creator_wrong_graph','creator_wrong_node','creator_enter_after_created','creator_exit_before_created','creator_exit_after_instantiate','created_after_instantiate','source_unassigned','zero_graph','zero_node','zero_created','original_has_clone_fields','original_has_original_graph','register_zero_graph','register_zero_sequence','null_node','creator_sticky_error','source_empty_graph','graph_quota','node_quota','node_duplicate','node_id_other_graph','register_after_resource','original_after_clone','same_graph_clone','clone_early_refinement','clone_zero_original_graph','clone_before_original_creation','clone_chain','clone_in_registered_source','finish_twice','mutate_after_finish','creator_error_after_finish','collisions_nodes128','collisions_nodes129','collisions_graphs128','collisions_graphs129')
def scenario(name):
 def test(self):self.case(name)
 return test
for name in CASES:setattr(SourceAuthorityTests,'test_'+name,scenario(name))
if __name__=='__main__':unittest.main()
