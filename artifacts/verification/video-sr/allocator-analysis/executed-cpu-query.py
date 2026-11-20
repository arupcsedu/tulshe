import torch,json,hashlib,ast
from pathlib import Path
import torch._dynamo,torch._inductor.config
assert not Path("/dev/nvidia0").exists() and not torch.cuda.is_initialized()
torch._inductor.config.max_autotune=True
torch._dynamo.config.suppress_errors=False
v={"torch":torch.__version__,"cuda_initialized_before":torch.cuda.is_initialized(),"allocator_backend":torch.cuda.memory.get_allocator_backend(),"max_autotune":torch._inductor.config.max_autotune,"triton_cudagraphs":torch._inductor.config.triton.cudagraphs,"triton_cudagraph_trees":torch._inductor.config.triton.cudagraph_trees,"autotune_in_subproc":torch._inductor.config.autotune_in_subproc,"compile_threads":torch._inductor.config.compile_threads,"dynamo_suppress_errors":torch._dynamo.config.suppress_errors}
v["cuda_initialized_after"]=torch.cuda.is_initialized()
files={}
for name in ["torch/_inductor/config.py","torch/nn/functional.py","torch/version.py","diffusers/models/modeling_utils.py"]:
 p=Path("/usr/local/lib/python3.12/dist-packages")/name
 text=p.read_text();entry={"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
 if name.endswith("functional.py"):
  lines=text.splitlines();entry["normalize_allocation_lines"]=[{"line":n,"text":lines[n-1]}for n in range(5687,5701)]
 if name.endswith("modeling_utils.py"):
  tree=ast.parse(text);fn=next(n for n in ast.walk(tree)if isinstance(n,ast.FunctionDef)and n.name=="compile_repeated_blocks");entry["compile_repeated_blocks"]={"line":fn.lineno,"end_line":fn.end_lineno,"source":ast.get_source_segment(text,fn)}
 if name.endswith("version.py"):
  entry["git_version"]=next(l for l in text.splitlines()if l.startswith("git_version"))
 files[name]=entry
v["installed_files"]=files
print(json.dumps(v))