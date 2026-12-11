"""Compile-only private TinyTorch/indexed-tail candidate. Never runs outputs."""
from __future__ import annotations
import argparse,hashlib,json,os,stat,subprocess,types
from pathlib import Path
ROOT=Path(__file__).resolve().parent
HELPER=ROOT.parent/'cupti_control/build.py'
HELPER_SHA='99416c51a39200453324a0400b6ec124874fffca404013adcaad5cc90038ebf8'
CATALOG_SHA='01db7267bef746864dc83f5b10be7f859744a35f98406389e109e79b5f1b9801'
NAMES=('build.py','compiler-inputs.json','extract_inputs.py','request_capture.h','collector.h','collector.c','early_capture.c','native_entry.c',
 'request_index.c','request_index.h','resource_nodes.c','resource_nodes.h','numeric_map.h',
 'fixtures/late_witness.c','fixtures/late_witness.h','fixtures/tiny_torch_fixture.py','diagnostic.c','diagnostic.h')
def digest(b):return hashlib.sha256(b).hexdigest()
def helper():
 raw=HELPER.read_bytes()
 if digest(raw)!=HELPER_SHA:raise ValueError('SEALED_HELPER_REQUIRED_BEFORE_EXEC')
 m=types.ModuleType('sealed_control_helper');m.__file__=str(HELPER)
 exec(compile(raw,str(HELPER),'exec'),m.__dict__)
 return m
H=helper()
def authenticate_python(sdk):
 catalog_raw=H.read_owned(ROOT/'compiler-inputs.json')
 if digest(catalog_raw)!=CATALOG_SHA:raise ValueError('EXACT_INSTALLED_INPUT_CATALOG_REQUIRED')
 catalog=json.loads(catalog_raw);raw=H.read_owned(sdk/'verified.json');manifest=json.loads(raw)
 if manifest['image']!=H.IMAGE or manifest['gpu_calls']!=0 or manifest['container_stopped']is not True or manifest['container_preserved']is not True:raise ValueError('STOPPED_IMAGE_CPYTHON_CLOSURE')
 expected={name.removeprefix('python/'):{k:pin[k]for k in('sha256','size_bytes')}for name,pin in catalog['files'].items()if name.startswith('python/')}
 if len(expected)!=192 or manifest['files']!=expected:raise ValueError('EXACT_INSTALLED_PYTHON_FILE_CLOSURE')
 for name,pin in expected.items():
  if Path(name).is_absolute()or'..'in Path(name).parts:raise ValueError('CLOSED_PYTHON_PATH')
  payload=H.read_owned(sdk/name)
  if digest(payload)!=pin['sha256']or len(payload)!=pin['size_bytes']:raise ValueError('PYTHON_EXTRACTION_CHANGED')
 return manifest,digest(raw)

def system_input(path):
 path=path.resolve(strict=True);before=path.stat()
 if not stat.S_ISREG(before.st_mode)or before.st_uid!=0 or before.st_mode&0o022:raise ValueError('ROOT_OWNED_SYSTEM_DRIVER_REQUIRED')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  with os.fdopen(fd,'rb',closefd=False)as f:raw=f.read(256*1024*1024)
  after=os.fstat(fd);linked=path.stat()
  if len(raw)!=before.st_size or any(getattr(before,k)!=getattr(after,k)or getattr(after,k)!=getattr(linked,k)for k in('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')):raise ValueError('SYSTEM_LINK_INPUT_CHANGED')
  return path,{'sha256':digest(raw),'size_bytes':len(raw),'provenance':'host-installed NVIDIA Driver API shared object; not a CUDA toolkit or bundled substitute'}
 finally:os.close(fd)

def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--sdk',type=Path,required=True);p.add_argument('--python-sdk',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--driver-library',type=Path,required=True);a=p.parse_args()
 sdk=a.sdk.resolve();py=a.python_sdk.resolve();out=a.output.absolute()
 sdk_sha,sdk_files=H.authenticate(sdk)
 crt_sha=digest(H.read_owned(sdk/'verified-crt-supplement.json'))
 python,python_sha=authenticate_python(py);driver,driver_pin=system_input(a.driver_library)
 sources={name:digest(H.read_owned(ROOT/name))for name in NAMES};source_sha=digest(H.packed(sources))
 compiler=Path('/usr/bin/gcc').resolve(strict=True);compiler_pin=digest(compiler.read_bytes());version=subprocess.run([str(compiler),'--version'],capture_output=True,text=True,check=True,timeout=10,env={'PATH':'/usr/bin:/bin','LANG':'C'}).stdout.splitlines()[0]
 identity={'schema_version':'tulshe-indexed-torch-cpu-build-v1','source_files':sources,'source_sha256':source_sha,'build_helper_sha256':HELPER_SHA,'sdk_verified_sha256':sdk_sha,'crt_supplement_sha256':crt_sha,'python_verified_sha256':python_sha,'runtime_image_digest':H.IMAGE,'authenticated_sdk_files':sdk_files,'python_file_count':192,'python_provenance':python['provenance'],'driver_link_input':driver_pin,'compiler_sha256':compiler_pin,'compiler_version':version,'gpu_calls':0,'compiled_outputs_executed':False,'request_mode':'torch_atexit_probe','model_admission_provided':False,'native_request_qualification_pending':True}
 build_id=digest(H.packed(identity));identity['build_id']=build_id
 out.mkdir(mode=0o700,parents=False,exist_ok=False)
 pins=''.join('#define '+name+' "'+value+'"\n'for name,value in(('CAPTURE_BUILD_ID',build_id),('CAPTURE_SOURCE_SHA256',source_sha),('CAPTURE_SDK_SHA256',sdk_sha),('CAPTURE_CRT_SHA256',crt_sha)))
 H.write_new(out/'build_pins.h',pins.encode())
 n=sdk/'site-packages/nvidia';inc=[n/'cuda_cupti/include',n/'cuda_runtime/include',sdk/'site-packages/triton/backends/nvidia/include',ROOT,out]
 common=[str(compiler),'-std=c11','-O2','-Wall','-Wextra','-Werror','-fno-common','-pthread',*['-I'+str(x)for x in inc]]
 secure=['-Wl,-rpath-link,'+str(n/'cuda_cupti/lib'),'-Wl,-z,relro,-z,now','-Wl,-rpath,$ORIGIN','-Wl,-rpath,/opt/conda/lib/python3.11/site-packages/nvidia/cuda_cupti/lib']
 early=out/'libtulshe_request_capture.so';late=out/'libtulshe_request_late.so';entry=out/'request_entry'
 commands=[common+['-fPIC','-shared',*[str(ROOT/x)for x in('collector.c','request_index.c','resource_nodes.c','early_capture.c','diagnostic.c')],str(n/'cuda_cupti/lib/libcupti.so.12'),'-Wl,--no-as-needed',str(driver),'-Wl,--as-needed','-ldl','-Wl,-soname,libtulshe_request_capture.so',*secure,'-o',str(early)],
  common+['-fPIC','-shared',str(ROOT/'fixtures/late_witness.c'),str(early),'-ldl','-Wl,-soname,libtulshe_request_late.so',*secure,'-o',str(late)],
  common+['-I'+str(py/'include/python3.11'),str(ROOT/'native_entry.c'),str(early),str(py/'lib/libpython3.11.so.1.0'),'-ldl','-Wl,-rpath,/opt/conda/lib',*secure,'-o',str(entry)]]
 identity['commands']=commands;H.write_new(out/'intent.json',H.packed(identity)+b'\n');logs=[]
 for command in commands:
  r=subprocess.run(command,capture_output=True,timeout=60,env={'PATH':'/usr/bin:/bin','LANG':'C'});logs.append(r.stdout+r.stderr)
  if r.returncode:H.write_new(out/'compiler.log',b'\n'.join(logs));raise ValueError('COMPILE_FAILED_NO_OUTPUT_EXECUTED')
 H.write_new(out/'compiler.log',b'\n'.join(logs));outputs={}
 for binary in(early,late,entry):
  mode=0o700 if binary==entry else 0o600
  binary.chmod(mode);needed=subprocess.run(['/usr/bin/readelf','-d',str(binary)],capture_output=True,check=True,timeout=10).stdout
  versions=subprocess.run(['/usr/bin/readelf','--version-info',str(binary)],capture_output=True,check=True,timeout=10).stdout
  if b'libcudart'in needed or b'libcuda.so.13'in needed:raise ValueError('EARLY_RUNTIME_DEPENDENCY_FORBIDDEN')
  if binary==late and b'libtulshe_request_capture.so'not in needed:raise ValueError('LATE_EARLY_NEEDED_EDGE_REQUIRED')
  if binary==entry and(b'libtulshe_request_capture.so'not in needed or b'libpython3.11.so.1.0'not in needed):raise ValueError('ENTRY_DEPENDENCY_REQUIRED')
  H.write_new(out/(binary.name+'.dynamic.txt'),needed);H.write_new(out/(binary.name+'.versions.txt'),versions)
  outputs[binary.name]={'mode_octal':format(mode,'04o'),'sha256':digest(H.read_owned(binary)),'size_bytes':binary.stat().st_size,'dynamic_sha256':digest(needed),'version_info_sha256':digest(versions)}
 if H.authenticate(sdk)[0]!=sdk_sha:raise ValueError('SDK_CHANGED_DURING_BUILD')
 authenticate_python(py)
 if system_input(driver)[1]!=driver_pin or sources!={name:digest(H.read_owned(ROOT/name))for name in NAMES}or digest(H.read_owned(HELPER))!=HELPER_SHA:raise ValueError('SOURCE_OR_LINK_INPUT_CHANGED')
 identity['outputs']=outputs;H.write_new(out/'build.json',H.packed(identity)+b'\n')
 print(json.dumps({'compiled':True,'build_id':build_id,'source_sha256':source_sha,'outputs':{k:v['sha256']for k,v in outputs.items()},'gpu_calls':0,'outputs_executed':False}))
if __name__=='__main__':main()
