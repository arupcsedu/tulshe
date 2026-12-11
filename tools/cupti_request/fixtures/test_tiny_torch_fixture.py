"""Pure Python fake tensors only; never imports or loads actual Torch/CUDA."""
import importlib.util,json,os,stat,sys,tempfile,types,unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('tiny_torch_fixture_cpu',HERE/'tiny_torch_fixture.py');f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
class Counter:
 def __init__(self,t,device,value=0):self.t=t;self.device=device;self.value=value;self.dtype=t.int32;self.is_cuda=device=='cuda:0'
 def to(self,device,non_blocking=False):self.t.operations.append(('to',device));return Counter(self.t,device,self.value)
 def add_(self,value):
  self.t.operations.append(('add_definition'if self.t.capture is not None else'add_execute',value))
  if self.t.capture is not None:self.t.capture.append((self,value))
  else:self.value+=value
  return self
 def copy_(self,other,non_blocking=False):self.t.operations.append(('copy',));self.value=other.value;return self
 def item(self):self.t.operations.append(('readback',self.value));return self.value
class Stream:
 def __init__(self,t,device):self.t=t;self.device=device
 def wait_stream(self,other):self.t.operations.append(('stream_wait',))
 def synchronize(self):self.t.operations.append(('stream_sync',))
class Graph:
 def __init__(self,t):self.t=t;self.rows=[]
 def replay(self):
  self.t.operations.append(('graph_replay',))
  for counter,value in self.rows:counter.value+=value
class FakeTorch:
 def __init__(self):
  self.__version__='2.8.0+cu128';self.version=types.SimpleNamespace(cuda='12.8');self.int32=object();self.operations=[];self.capture=None
  self.properties=types.SimpleNamespace(major=8,minor=0,name='NVIDIA A100-SXM4-80GB');self.count=1
  self.cuda=types.SimpleNamespace(device_count=lambda:self.count,get_device_properties=lambda i:self.properties,synchronize=lambda:self.operations.append(('sync',)),
   Stream=lambda device:Stream(self,device),current_stream=lambda i:0,stream=self.stream,CUDAGraph=lambda:Graph(self),graph=self.graph)
 @contextmanager
 def no_grad(self):yield
 @contextmanager
 def stream(self,stream):yield
 @contextmanager
 def graph(self,graph,stream):
  self.capture=graph.rows
  try:yield
  finally:self.capture=None
 def tensor(self,values,dtype,device):self.operations.append(('tensor',device));return Counter(self,device,values[0])
class Tests(unittest.TestCase):
 def test_finite_workload_numeric_readbacks(self):
  t=FakeTorch();r=f.execute_workload(t)
  self.assertEqual([r[k]for k in ('eager_value','warmup_value','reset_value','capture_value_before_replay','final_value')],[16,17,0,0,12])
  self.assertEqual(sum(v[0]=='add_execute'for v in t.operations),17);self.assertEqual(sum(v[0]=='add_definition'for v in t.operations),3);self.assertEqual(sum(v[0]=='graph_replay'for v in t.operations),4)
  self.assertEqual(r['known_executed_torch_additions'],29);self.assertFalse(r['full_request_kernel_time_established']);self.assertFalse(r['whole_process_qualified'])
 def test_native_slots_emitted_exactly_once(self):
  values=[];w=types.SimpleNamespace(value=lambda *args:(values.append(args),1)[1])
  f.execute_workload(FakeTorch(),w);self.assertEqual(values,[(1,16,16),(2,17,17),(3,0,0),(4,12,12)])
 def test_native_slot_rejection_refuses_fixture(self):
  for rejected in (1,2,3,4):
   w=types.SimpleNamespace(value=lambda slot,*args:0 if slot==rejected else 1)
   with self.assertRaisesRegex(f.Refused,'NATIVE_WITNESS_VALUE_REJECTED'):f.execute_workload(FakeTorch(),w)
 def test_import_does_not_import_torch(self):
  self.assertNotIn('torch',f.__dict__)
 def test_wrong_torch_version(self):
  t=FakeTorch();t.__version__='2.8.1+cu128'
  with self.assertRaisesRegex(f.Refused,'EXACT_TORCH280'):f.execute_workload(t)
 def test_wrong_cuda_version(self):
  t=FakeTorch();t.version.cuda='13.0'
  with self.assertRaisesRegex(f.Refused,'EXACT_TORCH280'):f.execute_workload(t)
 def test_ambiguous_devices(self):
  for count in (0,2):
   t=FakeTorch();t.count=count
   with self.assertRaisesRegex(f.Refused,'SOLE_LOGICAL_GPU'):f.execute_workload(t)
 def test_wrong_hardware(self):
  for major,minor,name in ((9,0,'A100'),(8,1,'A100'),(8,0,'H100')):
   t=FakeTorch();t.properties=types.SimpleNamespace(major=major,minor=minor,name=name)
   with self.assertRaisesRegex(f.Refused,'EXACT_A100'):f.execute_workload(t)
 def test_wrong_eager_value(self):
  t=FakeTorch();original=Counter.add_
  def broken(counter,value):return original(counter,2*value)
  with patch.object(Counter,'add_',broken),self.assertRaisesRegex(f.Refused,'EAGER_DEVICE_COUNTER'):f.execute_workload(t)
 def test_missing_graph_replay(self):
  with patch.object(Graph,'replay',lambda self:None),self.assertRaisesRegex(f.Refused,'REPLAY_DEVICE_COUNTER'):f.execute_workload(FakeTorch())
 def test_missing_reset(self):
  with patch.object(Counter,'copy_',lambda self,other,non_blocking=False:self),self.assertRaisesRegex(f.Refused,'RESET_DEVICE_COUNTER'):f.execute_workload(FakeTorch())
 def test_no_execution_without_explicit_root_gate(self):
  with tempfile.TemporaryDirectory()as d,patch.dict(os.environ,{},clear=True),self.assertRaisesRegex(f.Refused,'ROOT_GPU4_EXECUTION_CUSTODY'):
   f.main(['--output',str(Path(d)/'proof.json')])
 def test_existing_output_and_dangling_symlink_refused_before_torch(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d);p.chmod(0o700)
   for name in ('ordinary','dangling'):
    output=p/name
    if name=='ordinary':output.write_text('original')
    else:output.symlink_to(p/'absent')
    with self.assertRaisesRegex(f.Refused,'OUTPUT_ALREADY_EXISTS'):f.output_handle(output)
 def test_main_publishes_only_private_numeric_fixture_using_fake_torch(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d);p.chmod(0o700);output=p/'fixture.json';w=types.SimpleNamespace(value=lambda *args:1)
   with patch.dict(os.environ,{'TULSHE_TINY_TORCH_EXECUTE':'GPU4_ONLY','CUDA_VISIBLE_DEVICES':'0'}),patch.dict(sys.modules,{'torch':FakeTorch()}),patch.object(f,'native_witness',return_value=w):
    f.main(['--output',str(output)])
   r=json.loads(output.read_bytes());self.assertEqual(r['final_value'],12);self.assertEqual(r['fixture_source_sha256'],f.source_sha());self.assertEqual(stat.S_IMODE(output.stat().st_mode),0o600);self.assertFalse((p/'fixture.json.pending').exists())
 def test_changed_source_preserves_pending_and_does_not_publish(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d);p.chmod(0o700);output=p/'fixture.json';w=types.SimpleNamespace(value=lambda *args:1)
   with patch.dict(os.environ,{'TULSHE_TINY_TORCH_EXECUTE':'GPU4_ONLY','CUDA_VISIBLE_DEVICES':'0'}),patch.dict(sys.modules,{'torch':FakeTorch()}),patch.object(f,'native_witness',return_value=w),patch.object(f,'source_sha',side_effect=['a'*64,'b'*64]):
    with self.assertRaisesRegex(f.Refused,'FIXTURE_SOURCE_CHANGED'):f.main(['--output',str(output)])
   self.assertFalse(output.exists());self.assertTrue((p/'fixture.json.pending').exists())
 def test_parent_replacement_between_stat_and_open_refused(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);parent=root/'owned';parent.mkdir(mode=0o700);moved=root/'moved';real_open=os.open
   def swapping_open(path,*args,**kwargs):
    if path==parent:parent.rename(moved);parent.mkdir(mode=0o700)
    return real_open(path,*args,**kwargs)
   with patch.object(f.os,'open',side_effect=swapping_open),self.assertRaisesRegex(f.Refused,'PRIVATE_OUTPUT_PARENT_CHANGED'):f.output_handle(parent/'fixture.json')
   self.assertEqual(list(parent.iterdir()),[]);self.assertEqual(list(moved.iterdir()),[])
 def test_parent_replacement_before_publication_refused(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);parent=root/'owned';parent.mkdir(mode=0o700);moved=root/'moved';output=parent/'fixture.json';w=types.SimpleNamespace(value=lambda *args:1);real_execute=f.execute_workload
   def swapping_execute(*args):
    result=real_execute(*args);parent.rename(moved);parent.mkdir(mode=0o700);return result
   with patch.dict(os.environ,{'TULSHE_TINY_TORCH_EXECUTE':'GPU4_ONLY','CUDA_VISIBLE_DEVICES':'0'}),patch.dict(sys.modules,{'torch':FakeTorch()}),patch.object(f,'native_witness',return_value=w),patch.object(f,'execute_workload',side_effect=swapping_execute):
    with self.assertRaisesRegex(f.Refused,'PRIVATE_OUTPUT_PARENT_CHANGED'):f.main(['--output',str(output)])
   self.assertFalse(output.exists());self.assertFalse((moved/'fixture.json').exists());self.assertTrue((moved/'fixture.json.pending').exists())
 def test_nonprivate_parent_refused(self):
  with tempfile.TemporaryDirectory()as d:
   p=Path(d);p.chmod(0o755)
   with self.assertRaisesRegex(f.Refused,'OWNED_PRIVATE_OUTPUT_PARENT'):f.output_handle(p/'proof.json')
if __name__=='__main__':unittest.main()
