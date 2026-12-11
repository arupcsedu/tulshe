"""Optional hashed failure metadata overlay; never imports or runs the app."""
from __future__ import annotations
import argparse,ast,copy,hashlib,json,os,stat,types
from pathlib import Path
HERE=Path(__file__).resolve().parent
BASE_PATH=HERE.parent/'prepare_overlay.py'
BASE_SHA='41bd29e989efe7ad62f4e3441b0b5935af1e991de84c470e71b00a2025b91627'
HELPER_SHA='73efe126aecf2b8ebb5eb66b4104a176dd13cb4a9e84b44ae2ae0d8c4dc0df0d'
ENGINE='services/workers/media/native/maya_engine.py'
NAME_MAP={'deque':'_failure_diagnostic_deque','SCHEMA_VERSION':'_FAILURE_DIAGNOSTIC_SCHEMA_VERSION','MAX_TRACE_FRAMES':'_FAILURE_DIAGNOSTIC_MAX_TRACE_FRAMES','MAX_TRACE_TRAVERSAL':'_FAILURE_DIAGNOSTIC_MAX_TRACE_TRAVERSAL','_INT32_MIN':'_FAILURE_DIAGNOSTIC_INT32_MIN','_INT32_MAX':'_FAILURE_DIAGNOSTIC_INT32_MAX','_hash_string':'_failure_diagnostic_hash_string','_exception_class_hash':'_failure_diagnostic_exception_class_hash','failure_record':'_failure_diagnostic_record'}
def sha(raw):return hashlib.sha256(raw).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def source_bytes(path):
 path=Path(path);before=path.lstat()
 if path.resolve()!=path or not stat.S_ISREG(before.st_mode)or before.st_uid not in(0,os.getuid())or before.st_nlink!=1 or before.st_mode&0o022 or before.st_size>1024**2:raise ValueError('OWNED_BOUNDED_OPTION_SOURCE_REQUIRED')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  raw=os.read(fd,1024**2+1);after=os.fstat(fd);linked=path.lstat();keys=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
  if len(raw)!=before.st_size or tuple(getattr(before,k)for k in keys)!=tuple(getattr(after,k)for k in keys)or tuple(getattr(after,k)for k in keys)!=tuple(getattr(linked,k)for k in keys):raise ValueError('OPTION_SOURCE_CHANGED')
  return raw
 finally:os.close(fd)
def baseline():
 raw=source_bytes(BASE_PATH)
 if sha(raw)!=BASE_SHA:raise ValueError('EXACT_PUBLISHED_BASE_OVERLAY_REQUIRED')
 module=types.ModuleType('published_maya_overlay');module.__file__=str(BASE_PATH);exec(compile(raw,str(BASE_PATH),'exec'),module.__dict__)
 if sha(source_bytes(BASE_PATH))!=BASE_SHA:raise ValueError('BASE_OVERLAY_CHANGED_DURING_IMPORT')
 return module
BASE=baseline()
def helper_bytes():
 raw=source_bytes(HERE/'failure_diagnostic.py')
 if sha(raw)!=HELPER_SHA:raise ValueError('EXACT_PURE_FAILURE_HELPER_REQUIRED')
 return raw
def inline_nodes():
 class Prefix(ast.NodeTransformer):
  def visit_Name(self,node):node.id=NAME_MAP.get(node.id,node.id);return node
  def visit_FunctionDef(self,node):node.name=NAME_MAP.get(node.name,node.name);return self.generic_visit(node)
 nodes=[]
 for node in ast.parse(helper_bytes()).body:
  if isinstance(node,ast.ImportFrom)and node.module=='collections':nodes.append(ast.ImportFrom(module='collections',names=[ast.alias(name='deque',asname=NAME_MAP['deque'])],level=0))
  elif isinstance(node,(ast.Assign,ast.FunctionDef)):nodes.append(Prefix().visit(node))
 if len(nodes)!=9:raise ValueError('EXACT_INLINE_HELPER_NODES_REQUIRED')
 return ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[]))
def add_diagnostic(base_engine):
 source=base_engine.decode('utf8');tree=ast.parse(source);existing={n.name for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef))}|{t.id for n in tree.body if isinstance(n,ast.Assign)for t in n.targets if isinstance(t,ast.Name)}
 if existing.intersection(NAME_MAP.values()):raise ValueError('DIAGNOSTIC_NAMES_ALREADY_PRESENT')
 inline=ast.unparse(inline_nodes())+'\n';marker='\ndef _device0_benchmark_scope(gpu_uuid=None):'
 if source.count(marker)!=1:raise ValueError('EXACT_BASE_DEVICE0_GUARD_REQUIRED')
 source=source.replace(marker,'\n# Inlined numeric-only failure diagnostic; frozen helper SHA256 '+HELPER_SHA+'.\n'+inline+'\n'+marker,1)
 needle="                      error_class=type(error).__name__, error_code=getattr(error, 'code', 'NATIVE_GENERATION_FAILED'))\n        output.unlink(missing_ok=True)"
 if source.count(needle)!=1:raise ValueError('EXACT_EXISTING_CHILD_FAILURE_BRANCH_REQUIRED')
 source=source.replace(needle,needle.replace('\n        output.unlink',"\n        result['failure_diagnostic'] = _failure_diagnostic_record(error)\n        output.unlink"),1);result=source.encode();verify_only_diagnostic(base_engine,result)
 return result
def diagnostic_assignment(node):
 return isinstance(node,ast.Assign)and len(node.targets)==1 and isinstance(node.targets[0],ast.Subscript)and isinstance(node.targets[0].value,ast.Name)and node.targets[0].value.id=='result'and isinstance(node.targets[0].slice,ast.Constant)and node.targets[0].slice.value=='failure_diagnostic'
def verify_only_diagnostic(base_engine,modified):
 old=ast.parse(base_engine);tree=ast.parse(modified);names=set(NAME_MAP.values());removed=0
 def helper_node(node):
  return(isinstance(node,ast.FunctionDef)and node.name in names)or(isinstance(node,ast.Assign)and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)and node.targets[0].id in names)or(isinstance(node,ast.ImportFrom)and node.module=='collections'and[(a.name,a.asname)for a in node.names]==[('deque',NAME_MAP['deque'])])
 kept=[]
 for node in tree.body:
  if helper_node(node):removed+=1
  else:kept.append(node)
 tree.body=kept;child=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name=='_child');statement=next(n for n in child.body if isinstance(n,ast.Try));handler=statement.handlers[0];assignments=[n for n in handler.body if diagnostic_assignment(n)]
 if removed!=9 or len(assignments)!=1 or handler.name!='error'or not isinstance(handler.type,ast.Name)or handler.type.id!='BaseException':raise ValueError('EXACT_METADATA_ONLY_DIFFERENCE_REQUIRED')
 expected=ast.parse("result['failure_diagnostic'] = _failure_diagnostic_record(error)").body[0]
 if ast.dump(assignments[0])!=ast.dump(expected):raise ValueError('EXACT_FAILURE_DIAGNOSTIC_CALL_REQUIRED')
 handler.body=[n for n in handler.body if not diagnostic_assignment(n)]
 if ast.dump(tree)!=ast.dump(old):raise ValueError('EXISTING_GENERATION_SUCCESS_CLEANUP_CHANGED')
 return True
def source_payloads(project,gpu_uuid):
 gpu_uuid=BASE.uuid_scope(gpu_uuid);inputs=BASE.catalog();originals={name:BASE.read(project/name)for name in inputs['source_files']}
 if any(sha(originals[name])!=pin for name,pin in inputs['source_files'].items()):raise ValueError('EXACT_ORIGINAL_SOURCE_REQUIRED')
 base={name:BASE.patch_engine(raw,gpu_uuid)if name==ENGINE else raw for name,raw in originals.items()};new=dict(base);new[ENGINE]=add_diagnostic(base[ENGINE]);return new,base,inputs
def prepare(project,output,gpu_uuid):
 project=Path(project).resolve(strict=True);output=Path(output).absolute();parent=output.parent.lstat()
 if output.resolve()!=output or output.parent.resolve()!=output.parent or not stat.S_ISDIR(parent.st_mode)or parent.st_uid!=os.getuid()or stat.S_IMODE(parent.st_mode)!=0o700 or output==project or project in output.parents:raise ValueError('PRIVATE_SEPARATE_OUTPUT_PARENT_REQUIRED')
 new,base,inputs=source_payloads(project,gpu_uuid);pins={name:sha(raw)for name,raw in new.items()};basepins={name:sha(raw)for name,raw in base.items()};output.mkdir(mode=0o700,exist_ok=False)
 for name,raw in new.items():BASE.write(output/'project'/name,raw)
 result={'schema_version':'tulshe-portable-maya0-diagnostic-overlay-v1','source_files':pins,'base_device0_source_files':basepins,'original_source_files':inputs['source_files'],'adapter_digest':sha(packed(pins)),'base_adapter_digest':sha(packed(basepins)),'source_count':26,'changed_from_device0_baseline':[ENGINE],'gpu_uuid':gpu_uuid,'physical_device':0,'logical_device':0,'pure_helper_sha256':HELPER_SHA,'published_base_overlay_sha256':BASE_SHA,'diagnostic_name_map':NAME_MAP,'diagnostic_result_key':'failure_diagnostic','AST_difference_only_nine_helper_nodes_and_one_failure_assignment':True,'model_request_qualified':False,'full_request_kernel_time_established':False,'total_physical_gpu_work_established':False,'native_qualification_inherited':False,'gpu_or_resource_calls':0}
 BASE.write(output/'overlay.json',packed(result)+b'\n')
 if any(sha(BASE.read(project/name))!=pin for name,pin in inputs['source_files'].items()):raise ValueError('ORIGINAL_PROJECT_CHANGED')
 if sha(source_bytes(BASE_PATH))!=BASE_SHA:raise ValueError('PUBLISHED_BASE_CHANGED')
 helper_bytes();fd=os.open(output,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd);return result
def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project-root',type=Path,required=True);p.add_argument('--output-root',type=Path,required=True);p.add_argument('--gpu0-uuid',required=True);a=p.parse_args();r=prepare(a.project_root,a.output_root,a.gpu0_uuid);print(json.dumps({'prepared':True,'adapter_digest':r['adapter_digest'],'native_qualified':False,'model_request_qualified':False,'resource_calls':0},sort_keys=True))
if __name__=='__main__':main()
