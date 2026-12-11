"""Generate a private placement-only Maya0 source overlay; never execute it."""
from __future__ import annotations
import argparse,ast,hashlib,json,os,re,stat
from pathlib import Path
HERE=Path(__file__).resolve().parent
ENGINE='services/workers/media/native/maya_engine.py'
CATALOG_SHA='65f047995c861fde36269e27b0d12e666bdd05084c8ab80531d69a4d978debd0'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def read(path):
 path=Path(path);before=path.lstat()
 if path.resolve()!=path or not stat.S_ISREG(before.st_mode)or before.st_uid not in(0,os.getuid())or before.st_nlink!=1 or before.st_size>16*1024**2:raise ValueError('CANONICAL_BOUNDED_SOURCE_REQUIRED')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  with os.fdopen(fd,'rb',closefd=False)as f:raw=f.read(16*1024**2+1)
  after=os.fstat(fd);linked=path.lstat();keys=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
  if len(raw)!=before.st_size or tuple(getattr(before,k)for k in keys)!=tuple(getattr(after,k)for k in keys)or tuple(getattr(after,k)for k in keys)!=tuple(getattr(linked,k)for k in keys):raise ValueError('SOURCE_CHANGED_DURING_READ')
  return raw
 finally:os.close(fd)
def write(path,raw):
 path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as f:f.write(raw);f.flush();os.fsync(f.fileno())
def catalog():
 raw=read(HERE/'stock-source-inputs.json')
 if sha(raw)!=CATALOG_SHA:raise ValueError('EXACT_ORIGINAL_SOURCE_CATALOG_REQUIRED')
 value=json.loads(raw)
 if value['schema_version']!='tulshe-maya-original-source-inputs-v1'or len(value['source_files'])!=26 or value['engine_path']!=ENGINE:raise ValueError('EXACT_SOURCE_CATALOG')
 if sha(packed(value['source_files']))!=value['adapter_digest']:raise ValueError('ORIGINAL_ADAPTER_DIGEST')
 for name,digest in value['source_files'].items():
  if Path(name).is_absolute()or'..'in Path(name).parts or not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('CLOSED_SOURCE_PATH_AND_DIGEST')
 return value
def uuid_scope(gpu_uuid):
 if type(gpu_uuid)is not str or not re.fullmatch('GPU-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',gpu_uuid):raise ValueError('EXPLICIT_FULL_GPU0_UUID_REQUIRED')
 return gpu_uuid
def patch_engine(raw,gpu_uuid):
 gpu_uuid=uuid_scope(gpu_uuid);source=raw.decode('utf8');start=source.index('\ndef _child(output, receipt):');child=source[start:]
 if child.count('/shared/gpu4.lock')!=2 or source[:start].count("'physical_device': 4")!=1:raise ValueError('EXACT_OLD_DEVICE4_CHILD_REQUIRED')
 child=child.replace('/shared/gpu4.lock','/shared/gpu0.lock')
 child=child.replace('def _child(output, receipt):\n','def _child(output, receipt):\n    _device0_benchmark_scope()\n',1)
 child=child.replace("    body = envelope['body']\n","    _device0_benchmark_scope(envelope['gpu_uuid'])\n    body = envelope['body']\n",1)
 prefix=source[:start].replace("'physical_device': 4","'physical_device': 0",1)
 marker='\ndef _generate(body, path, gpu_uuid, cancelled, profiling=None):\n'
 if prefix.count(marker)!=1:raise ValueError('EXACT_GENERATE_ENTRY')
 guard=f'''
def _device0_benchmark_scope(gpu_uuid=None):
    # Isolated device0 placement derivative; production/default device4 stays unchanged.
    maya.need(os.getenv('TULSHE_MAYA_DEVICE0_BENCHMARK') == '1'
              and os.getenv('CUDA_VISIBLE_DEVICES') == '0'
              and os.getenv('NVIDIA_VISIBLE_DEVICES') in ('void', '{gpu_uuid}')
              and os.getenv('TULSHE_MEDIA_GPU_LOCK') == '/shared/gpu0.lock'
              and os.getenv(maya_profiling.FLAG) in (None, '', '0')
              and (gpu_uuid is None or gpu_uuid == '{gpu_uuid}'), 'DEVICE0_BENCHMARK_SCOPE')

'''
 result=(prefix.replace(marker,'\n'+guard+marker+'    _device0_benchmark_scope(gpu_uuid)\n',1)+child).encode()
 placement_only(raw,result)
 return result
def placement_only(original,patched):
 old=ast.parse(original);new=ast.parse(patched);new.body=[n for n in new.body if not(isinstance(n,ast.FunctionDef)and n.name=='_device0_benchmark_scope')];counts={}
 for function in new.body:
  if not isinstance(function,ast.FunctionDef)or function.name not in('_generate','_child'):continue
  before=len(function.body);function.body=[n for n in function.body if not(isinstance(n,ast.Expr)and isinstance(n.value,ast.Call)and isinstance(n.value.func,ast.Name)and n.value.func.id=='_device0_benchmark_scope')];counts[function.name]=before-len(function.body)
  for item in ast.walk(function):
   if function.name=='_child'and isinstance(item,ast.Constant)and isinstance(item.value,str):item.value=item.value.replace('/shared/gpu0.lock','/shared/gpu4.lock')
   if function.name=='_generate'and isinstance(item,ast.Dict):
    for index,key in enumerate(item.keys):
     if isinstance(key,ast.Constant)and key.value=='physical_device':
      if not isinstance(item.values[index],ast.Constant)or item.values[index].value!=0:raise ValueError('TRUTHFUL_PHYSICAL0_RESULT_REQUIRED')
      item.values[index].value=4
 if counts!={'_generate':1,'_child':2}or ast.dump(new)!=ast.dump(old):raise ValueError('PLACEMENT_ONLY_AST_PROOF_FAILED')
 return True
def prepare(project,output,gpu_uuid):
 gpu_uuid=uuid_scope(gpu_uuid);project=Path(project).resolve(strict=True);output=Path(output).absolute();parent=output.parent.lstat()
 if output.resolve()!=output or output.parent.resolve()!=output.parent or not stat.S_ISDIR(parent.st_mode)or parent.st_uid!=os.getuid()or stat.S_IMODE(parent.st_mode)!=0o700:raise ValueError('PRIVATE_CANONICAL_OUTPUT_PARENT')
 if output==project or project in output.parents:raise ValueError('OUTPUT_MUST_NOT_MODIFY_PROJECT')
 inputs=catalog();old=inputs['source_files'];originals={name:read(project/name)for name in old}
 if any(sha(originals[name])!=pin for name,pin in old.items()):raise ValueError('EXACT_ORIGINAL_SOURCE_REQUIRED')
 output.mkdir(mode=0o700,exist_ok=False);new={name:patch_engine(raw,gpu_uuid)if name==ENGINE else raw for name,raw in originals.items()};pins={name:sha(raw)for name,raw in new.items()}
 for name,raw in new.items():write(output/'project'/name,raw)
 result={'schema_version':'tulshe-portable-maya0-overlay-v1','original_source_files':old,'source_files':pins,'original_adapter_digest':inputs['adapter_digest'],'adapter_digest':sha(packed(pins)),'source_count':26,'changed_files':[ENGINE],'source_readonly_mounts':{str(output/'project'/name):'/opt/tulshe/'+name for name in pins},'input_policy':{'exact_fields':['body','gpu_uuid'],'gpu_uuid':gpu_uuid,'body_adapter_digest':sha(packed(pins)),'new_payload_created':False},'physical_device':0,'logical_device':0,'gpu_uuid':gpu_uuid,'canonical_lock':'/shared/gpu0.lock','ordinary_input_fields':['body','gpu_uuid'],'original_device4_profile_unchanged':True,'placement_only_AST_verified':True,'gpu_calls':0,'resource_actions':0,'native_qualified':False,'model_request_qualified':False,'full_request_kernel_time_established':False,'total_physical_gpu_work_established':False}
 write(output/'overlay.json',packed(result)+b'\n')
 if any(sha(read(project/name))!=pin for name,pin in old.items()):raise ValueError('ORIGINAL_SOURCE_CHANGED_DURING_PREPARATION')
 fd=os.open(output,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
 return result
def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project-root',type=Path,required=True);p.add_argument('--output-root',type=Path,required=True);p.add_argument('--gpu0-uuid',required=True);a=p.parse_args();r=prepare(a.project_root,a.output_root,a.gpu0_uuid)
 print(json.dumps({'prepared':True,'adapter_digest':r['adapter_digest'],'source_count':26,'gpu_calls':0,'native_qualified':False},sort_keys=True))
if __name__=='__main__':main()
