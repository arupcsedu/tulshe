"""CPU source/AST controls; never imports the app, installed Triton or CUDA."""
import ast,base64,copy,hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location('portable_toolmetadata_generator',HERE/'prepare_toolmetadata_overlay.py');G=importlib.util.module_from_spec(s);s.loader.exec_module(G)
PROJECT=Path(os.environ.get('TULSHE_MAYA_TEST_PROJECT_ROOT',str(HERE.parents[2]))).resolve()
UUID='GPU-00000000-0000-0000-0000-000000000000'
def module(nodes):return ast.Module(body=nodes,type_ignores=[])
def strip(tree,helper):
 tree=copy.deepcopy(tree);dumps={G.dump(n)for n in G.helper_nodes(helper)}
 tree.body=[n for n in tree.body if G.dump(n)not in dumps and not(isinstance(n,ast.Assign)and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)and n.targets[0].id=='_AUTHENTIC_TOOL_FACT')]
 f=G.function(tree,'_generate');f.body=[n for n in f.body if G.dump(n)!=G.dump(G.INSTALL)];return tree
class ToolMetadataOverlay(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.payloads,cls.baseline,cls.inputs=G.source_payloads(PROJECT,UUID);cls.helper=G.helper_bytes();cls.fact=G.catalog();cls.old=ast.parse(cls.baseline[G.ENGINE]);cls.new=ast.parse(cls.payloads[G.ENGINE])
 def test_exact26_and25_byte_exact_to_published_diagnostic_derivative(self):
  self.assertEqual(len(self.payloads),26);self.assertEqual([n for n in self.payloads if self.payloads[n]!=self.baseline[n]],[G.ENGINE])
 def test_exact15_prefixed_helper_nodes_and_literal_catalog(self):
  expected=G.helper_nodes(self.helper);dumps={G.dump(n)for n in expected};actual=[n for n in self.new.body if G.dump(n)in dumps];self.assertEqual(G.dump(module(actual)),G.dump(module(expected)));self.assertEqual(len(actual),15)
  facts=[n for n in self.new.body if isinstance(n,ast.Assign)and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)and n.targets[0].id=='_AUTHENTIC_TOOL_FACT'];self.assertEqual(len(facts),1);self.assertEqual(ast.literal_eval(facts[0].value),self.fact)
 def test_whole_diagnostic_engine_AST_roundtrip(self):
  self.assertEqual(G.dump(strip(self.new,self.helper)),G.dump(self.old));self.assertEqual(G.transform_engine(self.baseline[G.ENGINE],self.helper,self.fact),self.payloads[G.ENGINE])
 def test_once_init_is_adjacent_to_model_path_under_existing_child_try(self):
  calls=[n for n in ast.walk(self.new)if isinstance(n,ast.Call)and isinstance(n.func,ast.Name)and n.func.id=='_authentic_tool_install'];self.assertEqual(len(calls),1)
  body=G.function(self.new,'_generate').body;at=[i for i,n in enumerate(body)if G.dump(n)==G.dump(G.INSTALL)];self.assertEqual(len(at),1);self.assertEqual(G.dump(body[at[0]+1]),G.dump(G.PATH_INSERT));self.assertEqual(G.dump(G.function(self.new,'_child')),G.dump(G.function(self.old,'_child')))
 def test_other_functions_failure_diagnostic_success_and_cleanup_unchanged(self):
  for node in self.old.body:
   if isinstance(node,ast.FunctionDef)and node.name!='_generate':self.assertEqual(G.dump(G.function(self.new,node.name)),G.dump(node),node.name)
 def test_authentic_catalog_and_new_output_carry_no_native_authority(self):
  raw=base64.b64decode(self.fact['stdout_base64'],validate=True);self.assertEqual(len(raw),213);self.assertEqual(G.sha(raw),'fa907b5b2170c6af98f25e6f8e79e2d273b0985f604c905a42f2a6607a284912');self.assertEqual(self.fact['stderr_size_bytes'],0);self.assertEqual(self.fact['version_release'],'12.8')
  with tempfile.TemporaryDirectory()as root:
   m=G.prepare(PROJECT,Path(root)/'new',UUID)
   for k in('model_request_qualified','full_request_kernel_time_established','total_physical_gpu_work_established','native_qualification_inherited'):self.assertIs(m[k],False)
   self.assertEqual(m['gpu_or_resource_calls'],0);self.assertTrue(m['catalog_metadata_authority_is_not_native_qualification'])
 def test_adapter_uses_original_pure_source_digest(self):
  tree=ast.parse(self.payloads['services/workers/media/native/maya.py']);nodes=[copy.deepcopy(n)for n in tree.body if isinstance(n,ast.FunctionDef)and n.name in{'packed','digest','source_digest'}];self.assertEqual(len(nodes),3)
  with tempfile.TemporaryDirectory()as root:
   output=Path(root)/'new';m=G.prepare(PROJECT,output,UUID);scope={'hashlib':hashlib,'json':json,'ROOT':output/'project','SOURCE_FILES':list(m['source_files'])};exec(compile(ast.fix_missing_locations(module(nodes)),'<pure-source-digest>','exec'),scope);self.assertEqual(scope['source_digest'](),m['adapter_digest'])
 def test_modified_catalog_or_helper_refused_before_output(self):
  original=G.source_bytes
  for name,code in [('authentic-tool-fact-v1.json','EXACT_AUTHENTIC_TOOL_CATALOG_REQUIRED'),('tool_version_facade.py','EXACT_TOOL_METADATA_HELPER_REQUIRED')]:
   def changed(p):return original(p)+b' 'if p==HERE/name else original(p)
   with tempfile.TemporaryDirectory()as root,patch.object(G,'source_bytes',side_effect=changed),self.assertRaisesRegex(ValueError,code):G.prepare(PROJECT,Path(root)/'absent',UUID)
 def test_new_private_output_exact_files_and_existing_output_never_overwritten(self):
  with tempfile.TemporaryDirectory()as root:
   output=Path(root)/'new';m=G.prepare(PROJECT,output,UUID);before=(output/'overlay.json').read_bytes()
   for n,h in m['source_files'].items():self.assertEqual(G.sha((output/'project'/n).read_bytes()),h)
   for p in output.rglob('*'):self.assertFalse(p.is_symlink());self.assertEqual(p.stat().st_mode&0o777,0o700 if p.is_dir()else 0o600)
   with self.assertRaises(FileExistsError):G.prepare(PROJECT,output,UUID)
   self.assertEqual((output/'overlay.json').read_bytes(),before)
 def test_source_symlink_hardlink_and_group_write_are_refused(self):
  with tempfile.TemporaryDirectory()as root:
   p=Path(root)/'source';p.write_bytes(b'x');p.chmod(0o644);self.assertEqual(G.source_bytes(p),b'x');link=Path(root)/'link';link.symlink_to(p)
   with self.assertRaises(ValueError):G.source_bytes(link)
   link.unlink();os.link(p,link)
   with self.assertRaises(ValueError):G.source_bytes(p)
   link.unlink();p.chmod(0o666)
   with self.assertRaises(ValueError):G.source_bytes(p)
 def test_missing_duplicate_path_or_helper_namespace_refused(self):
  source=self.baseline[G.ENGINE];line=b"    sys.path.insert(0, ROOTS['code'])\n";self.assertEqual(source.count(line),1)
  for bad in(source.replace(line,b''),source.replace(line,line*2)):
   with self.assertRaisesRegex(ValueError,'EXACT_MODEL_PATH_INSERT'):G.transform_engine(bad,self.helper,self.fact)
  with self.assertRaisesRegex(ValueError,'BASELINE_HELPER_NAMESPACE_COLLISION'):G.transform_engine(source+b'\n_authentic_tool_state = None\n',self.helper,self.fact)
 def test_explicit_full_UUID_before_project_reads_and_baselines_unchanged(self):
  for value in('all','0','void','GPU-00000000',None):
   with self.subTest(value=value),self.assertRaises(ValueError):G.source_payloads(Path('/not-read'),value)
  for name,pin in self.inputs['source_files'].items():self.assertEqual(G.sha(G.D.BASE.read(PROJECT/name)),pin)
  self.assertEqual(G.sha(G.source_bytes(G.DIAGNOSTIC_PATH)),G.DIAGNOSTIC_SHA)
if __name__=='__main__':unittest.main()
