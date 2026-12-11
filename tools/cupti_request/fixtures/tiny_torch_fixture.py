"""PRIVATE finite Torch fixture; import is CPU-only and does not import torch.

Only a reviewed root wrapper may execute this on its sole physical A1004.
This workload emits numeric readbacks, not process-capture qualification.
"""
from __future__ import annotations
import argparse,hashlib,json,os,stat,sys,time
from pathlib import Path

class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def source_sha():return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
def execute_workload(torch,witness=None):
 """Known additions are16 eager +1 warmup +12 replays. Capture is a definition."""
 start=time.monotonic_ns()
 def value(slot,expected,observed):
  if witness is not None:need(witness.value(slot,expected,observed)==1,'NATIVE_WITNESS_VALUE_REJECTED')
 need(torch.__version__=='2.8.0+cu128'and torch.version.cuda=='12.8','EXACT_TORCH280_CUDA128_REQUIRED')
 need(torch.cuda.device_count()==1,'SOLE_LOGICAL_GPU_REQUIRED')
 properties=torch.cuda.get_device_properties(0)
 need(properties.major==8 and properties.minor==0 and 'A100'in properties.name,'EXACT_A100_COMPUTE80_REQUIRED')
 values={}
 with torch.no_grad():
  zero=torch.tensor([0],dtype=torch.int32,device='cpu')
  counter=zero.to(device='cuda:0',non_blocking=False)
  need(counter.is_cuda and counter.dtype==torch.int32,'CUDA_INT32_COUNTER_REQUIRED')
  for _ in range(16):counter.add_(1)
  torch.cuda.synchronize();values['eager_value']=int(counter.item());need(values['eager_value']==16,'EAGER_DEVICE_COUNTER_MISMATCH');value(1,16,values['eager_value'])
  stream=torch.cuda.Stream(device=0)
  stream.wait_stream(torch.cuda.current_stream(0))
  with torch.cuda.stream(stream):counter.add_(1)
  stream.synchronize();values['warmup_value']=int(counter.item());need(values['warmup_value']==17,'WARMUP_DEVICE_COUNTER_MISMATCH');value(2,17,values['warmup_value'])
  counter.copy_(zero,non_blocking=False);torch.cuda.synchronize()
  values['reset_value']=int(counter.item());need(values['reset_value']==0,'RESET_DEVICE_COUNTER_MISMATCH');value(3,0,values['reset_value'])
  graph=torch.cuda.CUDAGraph()
  with torch.cuda.graph(graph,stream=stream):
   for _ in range(3):counter.add_(1)
  values['capture_value_before_replay']=int(counter.item());need(values['capture_value_before_replay']==0,'CAPTURE_DEFINITION_EXECUTED_UNEXPECTEDLY')
  for _ in range(4):graph.replay()
  torch.cuda.synchronize();values['final_value']=int(counter.item());need(values['final_value']==12,'REPLAY_DEVICE_COUNTER_MISMATCH');value(4,12,values['final_value'])
  del graph,counter,zero,stream
  torch.cuda.synchronize()
 return {'schema_version':'tiny-torch-workload-v1','torch_version':'2.8.0+cu128','cuda_runtime_version_text':'12.8',
  'logical_device_count':1,'logical_device':0,'compute_major':8,'compute_minor':0,'observed_device_class':'A100',
  'eager_additions':16,'warmup_additions':1,'capture_definition_additions':3,'graph_replays':4,
  'known_executed_torch_additions':29,**values,'synchronized':True,'python_workload_completed':True,
  'wall_start_ns':start,'wall_finish_ns':time.monotonic_ns(),'errors':[],
  'full_request_kernel_time_established':False,'whole_process_qualified':False}

def native_witness():
 import ctypes
 Mark=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_uint32)
 Value=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_uint32,ctypes.c_uint64,ctypes.c_uint64)
 class API(ctypes.Structure):
  _fields_=[('abi_version',ctypes.c_uint32),('struct_size',ctypes.c_uint32),('mark',Mark),('value',Value),('fail',Mark)]
 library=ctypes.CDLL(None);factory=library.request_capture_witness_api_v1;factory.restype=ctypes.POINTER(API);factory.argtypes=[]
 pointer=factory();need(bool(pointer),'NATIVE_CAPTURE_FACTORY_UNAVAILABLE')
 api=pointer.contents;need(api.abi_version==1 and api.struct_size==ctypes.sizeof(API)and bool(api.mark)and bool(api.value)and bool(api.fail),'EXACT_NATIVE_WITNESS_ABI_REQUIRED')
 return api

def parent_identity(info):return(info.st_dev,info.st_ino,info.st_uid,info.st_mode)
def check_output_parent(path,fd,pin):
 opened=os.fstat(fd);linked=path.parent.lstat()
 need(path.parent.resolve()==path.parent and stat.S_ISDIR(opened.st_mode)and stat.S_ISDIR(linked.st_mode)and parent_identity(opened)==parent_identity(linked)==pin,'PRIVATE_OUTPUT_PARENT_CHANGED')

def output_handle(path):
 need(path.is_absolute()and path.parent.resolve()==path.parent and path.name not in('.','..'),'CANONICAL_NEW_PRIVATE_OUTPUT_REQUIRED')
 s=path.parent.lstat();need(stat.S_ISDIR(s.st_mode)and s.st_uid==os.getuid()and stat.S_IMODE(s.st_mode)==0o700,'OWNED_PRIVATE_OUTPUT_PARENT_REQUIRED')
 parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC);pin=parent_identity(s);fd=None
 try:
  check_output_parent(path,parent,pin)
  try:os.stat(path.name,dir_fd=parent,follow_symlinks=False)
  except FileNotFoundError:pass
  else:raise Refused('OUTPUT_ALREADY_EXISTS')
  pending=path.name+'.pending';fd=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent);os.fsync(parent)
  check_output_parent(path,parent,pin)
  return parent,fd,pending,pin
 except BaseException:
  if fd is not None:os.close(fd)
  os.close(parent);raise

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args(argv)
 need(os.environ.get('TULSHE_TINY_TORCH_EXECUTE')=='GPU4_ONLY'and os.environ.get('CUDA_VISIBLE_DEVICES')=='0','ROOT_GPU4_EXECUTION_CUSTODY_REQUIRED')
 os.umask(0o077);before=source_sha();parent,fd,pending,parent_pin=output_handle(args.output)
 try:
  witness=native_witness()
  import torch
  record=execute_workload(torch,witness);need(source_sha()==before,'FIXTURE_SOURCE_CHANGED_DURING_EXECUTION');record['fixture_source_sha256']=before
  raw=json.dumps(record,sort_keys=True,separators=(',',':'),allow_nan=False).encode()+b'\n'
  with os.fdopen(fd,'wb')as output:fd=-1;output.write(raw);output.flush();os.fsync(output.fileno())
  check_output_parent(args.output,parent,parent_pin)
  os.link(pending,args.output.name,src_dir_fd=parent,dst_dir_fd=parent,follow_symlinks=False);os.unlink(pending,dir_fd=parent);os.fsync(parent)
  check_output_parent(args.output,parent,parent_pin)
 finally:
  if fd>=0:os.close(fd)
  os.close(parent)

if __name__=='__main__':
 try:main()
 except BaseException as error:
  code=str(error)if isinstance(error,Refused)else'FIXTURE_OPERATION_FAILED'
  print(json.dumps({'passed':False,'reason':code,'full_request_kernel_time_established':False,'existing_evidence_preserved':True}),file=sys.stderr);raise SystemExit(1)
