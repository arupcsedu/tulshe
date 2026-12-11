"""CPU-only optional-overlay invariants; no application or model import."""
import ast,copy,hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location('public_diagnostic_overlay',HERE/'prepare_diagnostic_overlay.py');G=importlib.util.module_from_spec(s);s.loader.exec_module(G)
PROJECT=Path(os.environ.get('TULSHE_MAYA_TEST_PROJECT_ROOT',str(HERE.parents[2]))).resolve()
UUID='GPU-00000000-0000-0000-0000-000000000000'
class DiagnosticOverlay(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.payloads,cls.base,cls.inputs=G.source_payloads(PROJECT,UUID)
 def test_exact26_and25_byte_exact_to_published_device0_derivative(self):
  self.assertEqual(len(self.payloads),26);self.assertEqual([n for n in self.payloads if self.payloads[n]!=self.base[n]],[G.ENGINE])
 def test_full_engine_AST_has_only_diagnostic_helper_and_failure_call(self):self.assertTrue(G.verify_only_diagnostic(self.base[G.ENGINE],self.payloads[G.ENGINE]))
 def test_generation_placement_success_finally_and_return_ast_unchanged(self):
  a,b=ast.parse(self.base[G.ENGINE]),ast.parse(self.payloads[G.ENGINE]);find=lambda tree,name:next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name==name)
  for name in('_generate','_device0_benchmark_scope'):self.assertEqual(ast.dump(find(a,name)),ast.dump(find(b,name)))
  left=next(n for n in find(a,'_child').body if isinstance(n,ast.Try));right=next(n for n in find(b,'_child').body if isinstance(n,ast.Try));self.assertEqual(ast.dump(ast.Module(body=left.body,type_ignores=[])),ast.dump(ast.Module(body=right.body,type_ignores=[])));self.assertEqual(ast.dump(ast.Module(body=left.finalbody,type_ignores=[])),ast.dump(ast.Module(body=right.finalbody,type_ignores=[])));self.assertEqual(ast.dump(find(a,'_child').body[-1]),ast.dump(find(b,'_child').body[-1]))
 def test_inline_helper_alpha_equivalent_to_exact73efe(self):
  old=[n for n in ast.parse(G.helper_bytes()).body if isinstance(n,(ast.Assign,ast.FunctionDef))];inverse={v:k for k,v in G.NAME_MAP.items()}
  class Reverse(ast.NodeTransformer):
   def visit_Name(self,n):n.id=inverse.get(n.id,n.id);return n
   def visit_FunctionDef(self,n):n.name=inverse.get(n.name,n.name);return self.generic_visit(n)
  new=[Reverse().visit(copy.deepcopy(n))for n in G.inline_nodes().body if isinstance(n,(ast.Assign,ast.FunctionDef))];self.assertEqual(ast.dump(ast.Module(body=new,type_ignores=[])),ast.dump(ast.Module(body=old,type_ignores=[])))
 def test_changed_diagnostic_assignment_rhs_is_refused(self):
  bad=self.payloads[G.ENGINE].replace(b"result['failure_diagnostic'] = _failure_diagnostic_record(error)",b"result['failure_diagnostic'] = 0")
  with self.assertRaisesRegex(ValueError,'EXACT_FAILURE_DIAGNOSTIC_CALL_REQUIRED'):G.verify_only_diagnostic(self.base[G.ENGINE],bad)
 def test_output_private_new26_files_adapter_and_no_native_authority(self):
  with tempfile.TemporaryDirectory()as root:
   target=Path(root)/'overlay';m=G.prepare(PROJECT,target,UUID);self.assertEqual(m['adapter_digest'],G.sha(G.packed({n:G.sha(b)for n,b in self.payloads.items()})));self.assertFalse(m['model_request_qualified']);self.assertFalse(m['native_qualification_inherited'])
   for name,pin in m['source_files'].items():self.assertEqual(G.sha((target/'project'/name).read_bytes()),pin);self.assertEqual((target/'project'/name).stat().st_mode&0o777,0o600)
 def test_existing_output_never_adopted_or_overwritten(self):
  with tempfile.TemporaryDirectory()as root:
   target=Path(root)/'overlay';G.prepare(PROJECT,target,UUID);before=(target/'overlay.json').read_bytes()
   with self.assertRaises(FileExistsError):G.prepare(PROJECT,target,UUID)
   self.assertEqual((target/'overlay.json').read_bytes(),before)
 def test_original26_project_and_published_generator_unchanged(self):
  for name,pin in self.inputs['source_files'].items():self.assertEqual(G.sha(G.BASE.read(PROJECT/name)),pin)
  self.assertEqual(G.sha(G.source_bytes(G.BASE_PATH)),G.BASE_SHA)
 def test_full_explicit_uuid_required_before_project_reads(self):
  for value in('all','0','void','GPU-00000000',None):
   with self.subTest(value=value),self.assertRaises(ValueError):G.source_payloads(Path('/not-read'),value)
 def test_modified_helper_refused_without_execution(self):
  original=G.source_bytes
  def changed(path):return b'raise AssertionError("not executed")'if path==HERE/'failure_diagnostic.py'else original(path)
  with patch.object(G,'source_bytes',side_effect=changed),self.assertRaisesRegex(ValueError,'EXACT_PURE_FAILURE_HELPER_REQUIRED'):G.add_diagnostic(self.base[G.ENGINE])

if __name__=='__main__':unittest.main()
