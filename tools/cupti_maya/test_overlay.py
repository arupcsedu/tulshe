"""CPU-only placement/custody proof. Never imports Torch or the Maya module."""
import ast,copy,hashlib,json,os,stat,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
loader=types.ModuleType('overlay_preparation');loader.__file__=str(HERE/'prepare_overlay.py');exec(compile((HERE/'prepare_overlay.py').read_bytes(),loader.__file__,'exec'),loader.__dict__)
REPO=HERE.parents[1];UUID0='GPU-00000000-0000-0000-0000-000000000000'
TMP=tempfile.TemporaryDirectory(prefix='tulshe-portable-overlay-tests-');target=Path(TMP.name)/'overlay'
manifest=loader.prepare(REPO,target,UUID0);engine=target/'project'/loader.ENGINE
class ScopeError(Exception):pass
class Marker(Exception):pass
class MayaFake:
 def need(self,value,code):
  if not value:raise ScopeError(code)
 def runtime_toolchain(self):raise Marker('runtime_toolchain_not_executed')
def functions():
 tree=ast.parse(engine.read_bytes());wanted={'_device0_benchmark_scope','_generate','_child'};module=ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name in wanted],type_ignores=[])
 scope={'os':os,'maya':MayaFake(),'maya_profiling':types.SimpleNamespace(FLAG='TULSHE_MAYA_KERNEL_PROFILE_ENABLED')}
 exec(compile(module,str(engine),'exec'),scope);return scope
ENV={'TULSHE_MAYA_DEVICE0_BENCHMARK':'1','CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':'void','TULSHE_MEDIA_GPU_LOCK':'/shared/gpu0.lock'}
class Overlay(unittest.TestCase):
 def test_void_positive_exact_device0_scope(self):
  with patch.dict(os.environ,ENV,clear=True):self.assertIsNone(functions()['_device0_benchmark_scope'](UUID0))
 def test_exact_uuid0_positive(self):
  with patch.dict(os.environ,{**ENV,'NVIDIA_VISIBLE_DEVICES':UUID0},clear=True):self.assertIsNone(functions()['_device0_benchmark_scope'](UUID0))
 def test_profiler_empty_zero_or_absent_only(self):
  for value in ('','0'):
   with patch.dict(os.environ,{**ENV,'TULSHE_MAYA_KERNEL_PROFILE_ENABLED':value},clear=True):self.assertIsNone(functions()['_device0_benchmark_scope']())
 def test_wrong_envelope_uuid_rejected(self):
  with patch.dict(os.environ,ENV,clear=True):
   for value in ('GPU-00000000-0000-0000-0000-000000000004','',0,False):
    with self.assertRaises(ScopeError):functions()['_device0_benchmark_scope'](value)
 def test_generate_scope_precedes_runtime_setup_and_gpu_import(self):
  scope=functions()
  with patch.dict(os.environ,{},clear=True),self.assertRaises(ScopeError):scope['_generate']({},None,UUID0,None)
  with patch.dict(os.environ,ENV,clear=True),self.assertRaises(Marker):scope['_generate']({},None,UUID0,None)
 def test_child_scope_precedes_paths_locks_or_input(self):
  class NoIO:
   @property
   def parent(self):raise Marker('no_file_access')
  with patch.dict(os.environ,{},clear=True),self.assertRaises(ScopeError):functions()['_child'](NoIO(),NoIO())
  with patch.dict(os.environ,ENV,clear=True),self.assertRaises(Marker):functions()['_child'](NoIO(),NoIO())
 def test_all26_overlay_hashes_private_readonly_mount_destinations(self):
  self.assertEqual(len(manifest['source_files']),26)
  for name,digest in manifest['source_files'].items():
   p=target/'project'/name;self.assertEqual(loader.sha(loader.read(p)),digest);self.assertEqual(manifest['source_readonly_mounts'][str(p)],'/opt/tulshe/'+name);self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
 def test_exactly_one_changed_file_and25_byte_exact(self):
  self.assertEqual([s for s in manifest['source_files']if manifest['source_files'][s]!=manifest['original_source_files'][s]],[loader.ENGINE])
 def test_adapter_digest_independently_recomputed(self):
  raw=json.dumps(manifest['source_files'],sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode();self.assertEqual(hashlib.sha256(raw).hexdigest(),manifest['adapter_digest']);self.assertNotEqual(manifest['adapter_digest'],manifest['original_adapter_digest'])
 def test_original26_app_sources_unchanged(self):
  repo=REPO
  for name,digest in manifest['original_source_files'].items():self.assertEqual(hashlib.sha256((repo/name).read_bytes()).hexdigest(),digest)
 def test_exactly_placement_and_scope_changes_in_engine_ast(self):
  baseline=REPO/loader.ENGINE
  original=ast.parse(baseline.read_bytes());new=ast.parse(engine.read_bytes());new.body=[n for n in new.body if not(isinstance(n,ast.FunctionDef)and n.name=='_device0_benchmark_scope')]
  counts={}
  for function in new.body:
   if not isinstance(function,ast.FunctionDef)or function.name not in('_generate','_child'):continue
   old=len(function.body);function.body=[n for n in function.body if not(isinstance(n,ast.Expr)and isinstance(n.value,ast.Call)and isinstance(n.value.func,ast.Name)and n.value.func.id=='_device0_benchmark_scope')];counts[function.name]=old-len(function.body)
   for item in ast.walk(function):
    if function.name=='_child'and isinstance(item,ast.Constant)and isinstance(item.value,str):item.value=item.value.replace('/shared/gpu0.lock','/shared/gpu4.lock')
    if function.name=='_generate'and isinstance(item,ast.Dict):
     for index,key in enumerate(item.keys):
      if isinstance(key,ast.Constant)and key.value=='physical_device':self.assertEqual(item.values[index].value,0);item.values[index].value=4
  self.assertEqual(counts,{'_generate':1,'_child':2});self.assertEqual(ast.dump(new),ast.dump(original))
 def test_input_policy_ordinary_two_keys_and_truthful0(self):
  self.assertEqual(manifest['input_policy']['exact_fields'],['body','gpu_uuid']);self.assertEqual(manifest['input_policy']['gpu_uuid'],UUID0);self.assertEqual(manifest['input_policy']['body_adapter_digest'],manifest['adapter_digest']);self.assertFalse(manifest['input_policy']['new_payload_created']);self.assertEqual(manifest['physical_device'],0);self.assertFalse(manifest['native_qualified'])
 def test_private_reader_refuses_symlink_hardlink_and_public_mode(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d)/'source';p.write_bytes(b'source');p.chmod(0o600);link=Path(d)/'link';link.symlink_to(p)
   with self.assertRaises(ValueError):loader.read(link)
   link.unlink();os.link(p,link)
   with self.assertRaises(ValueError):loader.read(p)
   link.unlink();p.chmod(0o644)
   self.assertEqual(loader.read(p),b'source')
 def test_no_overwrite_existing_source_or_manifest(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d)/'original';loader.write(p,b'original')
   with self.assertRaises(FileExistsError):loader.write(p,b'replacement')
   self.assertEqual(p.read_bytes(),b'original')
 def test_incompatible_source_cannot_be_patched_silently(self):
  with self.assertRaises(ValueError):loader.patch_engine(b'def _child(output, receipt):\n    pass\n',UUID0)
def negative(key,value):
 def test(self):
  env=dict(ENV)
  if value is None:env.pop(key,None)
  else:env[key]=value
  with patch.dict(os.environ,env,clear=True),self.assertRaises(ScopeError):functions()['_device0_benchmark_scope']()
 return test
for name,key,value in [('absent_optin','TULSHE_MAYA_DEVICE0_BENCHMARK',None),('wrong_optin','TULSHE_MAYA_DEVICE0_BENCHMARK','true'),('logical4','CUDA_VISIBLE_DEVICES','4'),('logical_multiple','CUDA_VISIBLE_DEVICES','0,4'),('all_devices','NVIDIA_VISIBLE_DEVICES','all'),('none_devices','NVIDIA_VISIBLE_DEVICES','none'),('empty_devices','NVIDIA_VISIBLE_DEVICES',''),('prefix_uuid','NVIDIA_VISIBLE_DEVICES','GPU-00000000'),('wrong_uuid','NVIDIA_VISIBLE_DEVICES','GPU-00000000-0000-0000-0000-000000000004'),('gpu4_lock','TULSHE_MEDIA_GPU_LOCK','/shared/gpu4.lock'),('missing_lock','TULSHE_MEDIA_GPU_LOCK',None),('legacy_profiler_on','TULSHE_MAYA_KERNEL_PROFILE_ENABLED','1'),('legacy_profiler_unknown','TULSHE_MAYA_KERNEL_PROFILE_ENABLED','yes')]:setattr(Overlay,'test_refuse_'+name,negative(key,value))
if __name__=='__main__':unittest.main()
