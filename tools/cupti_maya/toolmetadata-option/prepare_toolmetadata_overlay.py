"""Generate an optional authentic-tool metadata overlay; never run the app."""
from __future__ import annotations
import argparse,ast,copy,hashlib,json,os,stat,types
from pathlib import Path
HERE=Path(__file__).resolve().parent
DIAGNOSTIC_PATH=HERE.parent/'diagnostic-option/prepare_diagnostic_overlay.py'
DIAGNOSTIC_SHA='66848dfe325dbcbfc430aba61b9acb45913072c6d3df675a6dcfbc2a28108c16'
HELPER_SHA='7262e9f5fcddf9b7ff32fd78eec1194f808fa7f14b01c3f4015162a58b3eb2ce'
FACT_SHA='72d802a577bf51888a2d2f7a89c263ac30f97714e2f19f16e527e70802ce39e8'
ENGINE='services/workers/media/native/maya_engine.py'
INSTALL=ast.parse('_authentic_tool_install(_AUTHENTIC_TOOL_FACT)').body[0]
PATH_INSERT=ast.parse("sys.path.insert(0, ROOTS['code'])").body[0]
def need(value,code):
 if not value:raise ValueError(code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def source_bytes(path):
 path=Path(path);before=path.lstat()
 need(path.is_absolute()and path.resolve()==path and stat.S_ISREG(before.st_mode)and before.st_uid in(0,os.getuid())and before.st_nlink==1 and not before.st_mode&0o022 and before.st_size<=1024**2,'OWNED_BOUNDED_OPTION_SOURCE_REQUIRED')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  raw=os.read(fd,1024**2+1);after=os.fstat(fd);linked=path.lstat();keys=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
  need(len(raw)==before.st_size and all(getattr(before,k)==getattr(after,k)==getattr(linked,k)for k in keys),'OPTION_SOURCE_CHANGED');return raw
 finally:os.close(fd)
def load(path,name,wanted):
 raw=source_bytes(path);need(sha(raw)==wanted,'EXACT_PUBLISHED_OPTION_SOURCE_REQUIRED')
 module=types.ModuleType(name);module.__file__=str(path);exec(compile(raw,str(path),'exec'),module.__dict__)
 need(sha(source_bytes(path))==wanted,'OPTION_SOURCE_CHANGED_DURING_IMPORT');return module
D=load(DIAGNOSTIC_PATH,'published_diagnostic_generator',DIAGNOSTIC_SHA)
def helper_bytes():
 raw=source_bytes(HERE/'tool_version_facade.py');need(sha(raw)==HELPER_SHA,'EXACT_TOOL_METADATA_HELPER_REQUIRED');return raw
def catalog():
 raw=source_bytes(HERE/'authentic-tool-fact-v1.json');need(sha(raw)==FACT_SHA,'EXACT_AUTHENTIC_TOOL_CATALOG_REQUIRED')
 module=load(HERE/'tool_version_facade.py','reviewed_toolmetadata_helper',HELPER_SHA)
 value=json.loads(raw);module._authentic_tool_validate(value);return value
def function(tree, name):
    rows = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    need(len(rows) == 1, 'EXACT_FUNCTION_REQUIRED')
    return rows[0]

def dump(node):
    return ast.dump(node, include_attributes=False)

def helper_nodes(raw):
    tree = ast.parse(raw)
    need(isinstance(tree.body[0], ast.Expr) and isinstance(tree.body[0].value, ast.Constant)
         and isinstance(tree.body[0].value.value, str), 'HELPER_DOCSTRING')
    nodes = tree.body[1:]
    need(len(nodes) == 15 and not any(isinstance(n, ast.ImportFrom) for n in nodes),
         'EXACT_PREFIXED_HELPER_SHAPE')
    names = []
    for node in nodes:
        if isinstance(node, ast.Import):
            need(len(node.names) == 1 and node.names[0].asname is not None, 'PREFIXED_IMPORT')
            names.append(node.names[0].asname)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            need(len(node.targets) == 1 and isinstance(node.targets[0], ast.Name), 'PREFIXED_ASSIGN')
            names.append(node.targets[0].id)
        else:
            need(False, 'UNSUPPORTED_HELPER_NODE')
    need(len(set(names)) == len(names) and all(n.startswith('_authentic_tool_') for n in names),
         'HELPER_NAMESPACE_CLOSED')
    return nodes

def transform_engine(engine, helper, fact):
    baseline_tree = ast.parse(engine)
    helper_tree_nodes = helper_nodes(helper)
    forbidden_names = {n.id for n in ast.walk(baseline_tree) if isinstance(n, ast.Name)}
    need(not any(n.startswith('_authentic_tool_') or n == '_AUTHENTIC_TOOL_FACT'
                 for n in forbidden_names), 'BASELINE_HELPER_NAMESPACE_COLLISION')
    generate = function(baseline_tree, '_generate')
    positions = [n for n in generate.body if dump(n) == dump(PATH_INSERT)]
    need(len(positions) == 1, 'EXACT_MODEL_PATH_INSERT')
    roots = [n for n in baseline_tree.body if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == 'ROOTS' for t in n.targets)]
    need(len(roots) == 1, 'EXACT_ROOTS_ASSIGNMENT')
    lines = engine.decode('utf8').splitlines(keepends=True)
    helper_lines = helper.decode('utf8').splitlines(keepends=True)
    start = helper_tree_nodes[0].lineno - 1
    block = ('# Authentic CPU-only PTXAS metadata, source-pinned; no global subprocess replacement.\n'
             + ''.join(helper_lines[start:]).rstrip() + '\n'
             + '_AUTHENTIC_TOOL_FACT = ' + repr(fact) + '\n\n')
    install_line = positions[0].lineno - 1
    indent = lines[install_line][:-len(lines[install_line].lstrip())]
    lines.insert(install_line, indent + '_authentic_tool_install(_AUTHENTIC_TOOL_FACT)\n')
    lines.insert(roots[0].lineno - 1, block)
    result = ''.join(lines).encode()
    tree = ast.parse(result)
    helper_dumps = [dump(n) for n in helper_tree_nodes]
    stripped = copy.deepcopy(tree)
    retained = []
    removed = []
    fact_seen = 0
    for node in stripped.body:
        if dump(node) in helper_dumps:
            removed.append(dump(node))
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == '_AUTHENTIC_TOOL_FACT':
            need(ast.literal_eval(node.value) == fact, 'EXACT_INLINE_FACT')
            fact_seen += 1
        else:
            retained.append(node)
    stripped.body = retained
    need(removed == helper_dumps and fact_seen == 1, 'EXACT_HELPER_AND_FACT_ADDITIONS')
    fn = function(stripped, '_generate')
    matches = [i for i, n in enumerate(fn.body) if dump(n) == dump(INSTALL)]
    need(len(matches) == 1 and matches[0] + 1 < len(fn.body)
         and dump(fn.body[matches[0] + 1]) == dump(PATH_INSERT), 'EXACT_ONCE_INSTALL_PLACEMENT')
    del fn.body[matches[0]]
    need(dump(stripped) == dump(baseline_tree), 'WHOLE_BASELINE_ENGINE_AST_ROUNDTRIP')
    return result

def source_payloads(project,gpu_uuid):
 gpu_uuid=D.BASE.uuid_scope(gpu_uuid);diagnostic,_placement,inputs=D.source_payloads(project,gpu_uuid)
 new=dict(diagnostic);new[ENGINE]=transform_engine(diagnostic[ENGINE],helper_bytes(),catalog());return new,diagnostic,inputs

def write_private_source(output,name,raw):
 target=output/'project'/name;pending=target.parent;missing=[]
 while not pending.exists():missing.append(pending);pending=pending.parent
 need(pending.resolve()==pending and stat.S_ISDIR(pending.lstat().st_mode)and pending.lstat().st_uid==os.getuid()and stat.S_IMODE(pending.lstat().st_mode)==0o700,'PRIVATE_SOURCE_OUTPUT_ANCESTOR_REQUIRED')
 for directory in reversed(missing):directory.mkdir(mode=0o700)
 D.BASE.write(target,raw)

def prepare(project,output,gpu_uuid):
 gpu_uuid=D.BASE.uuid_scope(gpu_uuid);project=Path(project).resolve(strict=True);output=Path(output).absolute();parent=output.parent.lstat()
 need(output.resolve()==output and output.parent.resolve()==output.parent and stat.S_ISDIR(parent.st_mode)and parent.st_uid==os.getuid()and stat.S_IMODE(parent.st_mode)==0o700 and output!=project and project not in output.parents,'PRIVATE_SEPARATE_OUTPUT_PARENT_REQUIRED')
 new,diagnostic,inputs=source_payloads(project,gpu_uuid);pins={name:sha(raw)for name,raw in new.items()};oldpins={name:sha(raw)for name,raw in diagnostic.items()};output.mkdir(mode=0o700,exist_ok=False)
 for name,raw in new.items():write_private_source(output,name,raw)
 fact=catalog();result={'schema_version':'tulshe-portable-maya0-toolmetadata-overlay-v1','source_files':pins,'diagnostic_source_files':oldpins,'original_source_files':inputs['source_files'],'adapter_digest':sha(packed(pins)),'diagnostic_adapter_digest':sha(packed(oldpins)),'source_count':26,'changed_from_diagnostic_baseline':[ENGINE],'gpu_uuid':gpu_uuid,'physical_device':0,'logical_device':0,'pure_tool_helper_sha256':HELPER_SHA,'authentic_tool_catalog_sha256':FACT_SHA,'published_diagnostic_generator_sha256':DIAGNOSTIC_SHA,'catalog_stdout_sha256':fact['stdout_sha256'],'catalog_stdout_size_bytes':213,'catalog_stderr_size_bytes':0,'catalog_version_release':'12.8','AST_difference_only15_helper_nodes_literal_fact_and_one_install_call':True,'original_failure_diagnostic_success_cleanup_and_nofork_unchanged':True,'standard_library_subprocess_unchanged':True,'platform_and_cache_behavior_unchanged':True,'catalog_requires_same_tool_and_installed_source_bytes':True,'catalog_metadata_authority_is_not_native_qualification':True,'model_request_qualified':False,'full_request_kernel_time_established':False,'total_physical_gpu_work_established':False,'native_qualification_inherited':False,'gpu_or_resource_calls':0}
 D.BASE.write(output/'overlay.json',packed(result)+b'\n')
 need(source_payloads(project,gpu_uuid)[0]==new,'PROJECT_OR_OPTION_SOURCE_CHANGED');need(sha(source_bytes(DIAGNOSTIC_PATH))==DIAGNOSTIC_SHA,'PUBLISHED_DIAGNOSTIC_GENERATOR_CHANGED')
 fd=os.open(output,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd);return result

def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project-root',type=Path,required=True);p.add_argument('--output-root',type=Path,required=True);p.add_argument('--gpu0-uuid',required=True);a=p.parse_args();r=prepare(a.project_root,a.output_root,a.gpu0_uuid)
 print(json.dumps({'prepared':True,'adapter_digest':r['adapter_digest'],'native_qualified':False,'model_request_qualified':False,'resource_calls':0},sort_keys=True))
if __name__=='__main__':main()
