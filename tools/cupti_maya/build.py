"""Portable compile-only Maya0 observer. Never runs or loads target outputs."""
from __future__ import annotations
import argparse,ast,hashlib,json,os,stat,subprocess,types
from pathlib import Path
ROOT=Path(__file__).resolve().parent
PUBLIC_REQUEST=ROOT.parent/'cupti_request/build.py'
PUBLIC_REQUEST_SHA='6f2899580a9e37ed98ca92be781ec76b8461c8f5d94672b43bf97806316a3bbc'
HELPER_SHA='99416c51a39200453324a0400b6ec124874fffca404013adcaad5cc90038ebf8'
NAMES=('build.py','request_capture.h','collector.h','collector.c','early_capture.c','native_entry.c',
 'request_index.c','request_index.h','resource_nodes.c','resource_nodes.h','numeric_map.h','diagnostic.c','diagnostic.h',
 'fixtures/late_witness.c','fixtures/late_witness.h','process_scope.c','process_scope.h',
 'input-cpu/input_custody.c','input-cpu/input_custody.h','source_pin_preflight.c','creator_provenance.c','creator_provenance.h','source_authority.c','source_authority.h','prepare_overlay.py','stock-source-inputs.json')
def digest(b):return hashlib.sha256(b).hexdigest()
def request_helper():
 raw=PUBLIC_REQUEST.read_bytes()
 if digest(raw)!=PUBLIC_REQUEST_SHA:raise ValueError('APPROVED_PORTABLE_REQUEST_HELPER_REQUIRED')
 m=types.ModuleType('approved_portable_request_build');m.__file__=str(PUBLIC_REQUEST)
 exec(compile(raw,str(PUBLIC_REQUEST),'exec'),m.__dict__)
 return m
REQUEST=request_helper();H=REQUEST.H

def overlay_helper():
 raw=H.read_owned(ROOT/'prepare_overlay.py');m=types.ModuleType('portable_maya_overlay');m.__file__=str(ROOT/'prepare_overlay.py')
 exec(compile(raw,m.__file__,'exec'),m.__dict__)
 m.__loaded_source_sha256__=digest(raw)
 if digest(H.read_owned(ROOT/'prepare_overlay.py'))!=m.__loaded_source_sha256__:raise ValueError('OVERLAY_SOURCE_CHANGED_DURING_IMPORT')
 return m
OVERLAY=overlay_helper()

def authenticate_installed(python_sdk,crypto,manifests):
 python,python_sha=REQUEST.authenticate_python(python_sdk)
 catalog_raw=H.read_owned(PUBLIC_REQUEST.parent/'compiler-inputs.json')
 if digest(catalog_raw)!=REQUEST.CATALOG_SHA:raise ValueError('EXACT_INSTALLED_INPUT_CATALOG_REQUIRED')
 catalog=json.loads(catalog_raw);pins={}
 for key,path in [('crypto/libcrypto.so.3',crypto),('manifests/maya-wheel-manifest.json',manifests/'maya-wheel-manifest.json'),('manifests/maya-system-packages.json',manifests/'maya-system-packages.json')]:
  wanted=catalog['files'][key];payload=H.read_owned(path)
  if len(payload)!=wanted['size_bytes']or digest(payload)!=wanted['sha256']:raise ValueError('INSTALLED_CRYPTO_OR_MANIFEST_CHANGED')
  pins[key]={'sha256':digest(payload),'size_bytes':len(payload)}
 return python,python_sha,pins,digest(catalog_raw)

def stock_source(project,gpu_uuid):
 if digest(H.read_owned(ROOT/'prepare_overlay.py'))!=OVERLAY.__loaded_source_sha256__:raise ValueError('LOADED_OVERLAY_SOURCE_CHANGED')
 inputs=OVERLAY.catalog();original={name:OVERLAY.read(project/name)for name in inputs['source_files']}
 if any(digest(original[name])!=wanted for name,wanted in inputs['source_files'].items()):raise ValueError('EXACT_ORIGINAL_STOCK_SOURCE_REQUIRED')
 payloads={name:OVERLAY.patch_engine(raw,gpu_uuid)if name==OVERLAY.ENGINE else raw for name,raw in original.items()}
 pins={name:digest(raw)for name,raw in payloads.items()}
 return pins,digest(H.packed(pins)),inputs['manifest_constants'],payloads


def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--sdk',type=Path,required=True);p.add_argument('--python-sdk',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--driver-library',type=Path,required=True);p.add_argument('--crypto-library',type=Path,required=True);p.add_argument('--manifest-root',type=Path,required=True);p.add_argument('--project-root',type=Path,required=True);p.add_argument('--gpu0-uuid',required=True);a=p.parse_args()
 sdk=a.sdk.resolve();py=a.python_sdk.resolve();out=a.output.absolute()
 parent=out.parent.lstat()
 if out.parent.resolve()!=out.parent or not stat.S_ISDIR(parent.st_mode)or parent.st_uid!=os.getuid()or stat.S_IMODE(parent.st_mode)!=0o700:raise ValueError('OWNED_PRIVATE_CANONICAL_BUILD_PARENT_REQUIRED')
 sdk_sha,sdk_files=H.authenticate(sdk);crt_sha=digest(H.read_owned(sdk/'verified-crt-supplement.json'))
 driver,driver_pin=REQUEST.system_input(a.driver_library);crypto=a.crypto_library.resolve(strict=True);manifests=a.manifest_root.resolve(strict=True)
 python,python_sha,installed_pins,catalog_sha=authenticate_installed(py,crypto,manifests)
 project=a.project_root.resolve(strict=True);gpu_uuid=OVERLAY.uuid_scope(a.gpu0_uuid);stock_pins,adapter,constants,stock_payloads=stock_source(project,gpu_uuid)
 sources={name:digest(H.read_owned(ROOT/name))for name in NAMES}
 if sources['prepare_overlay.py']!=OVERLAY.__loaded_source_sha256__:raise ValueError('LOADED_OVERLAY_SOURCE_MAP_MISMATCH')
 source_sha=digest(H.packed(sources))
 compiler=Path('/usr/bin/gcc').resolve(strict=True);compiler_pin=digest(compiler.read_bytes());version=subprocess.run([str(compiler),'--version'],capture_output=True,text=True,check=True,timeout=10,env={'PATH':'/usr/bin:/bin','LANG':'C'}).stdout.splitlines()[0]
 identity={'schema_version':'tulshe-portable-maya-source-gpu0-cpu-build-v1','source_files':sources,'source_sha256':source_sha,'build_helper_sha256':HELPER_SHA,'sdk_verified_sha256':sdk_sha,'crt_supplement_sha256':crt_sha,'python_verified_sha256':python_sha,'runtime_image_digest':H.IMAGE,'authenticated_sdk_files':sdk_files,'python_file_count':192,'python_provenance':python['provenance'],'driver_link_input':driver_pin,'compiler_sha256':compiler_pin,'compiler_version':version,'gpu_calls':0,'compiled_outputs_executed':False,'request_mode':'maya_creator_gpu0_probe','stock_source_files':stock_pins,'stock_adapter_digest':adapter,'stock_manifest_constants':constants,'installed_input_catalog_sha256':catalog_sha,'installed_input_files':installed_pins,'crypto_library_sha256':installed_pins['crypto/libcrypto.so.3']['sha256'],'stock_gpu0_uuid':gpu_uuid,'native_qualification_authority_inherited':False,'model_request_qualified':False,'full_request_kernel_time_established':False,'total_physical_gpu_work_established':False,'model_admission_provided':False,'native_request_qualification_pending':True,'physical_device':0,'required_source_control_mode':'mixed_source_graph_gpu0','required_source_control_native_passed':False}
 build_id=digest(H.packed(identity));identity['build_id']=build_id
 out.mkdir(mode=0o700,parents=False,exist_ok=False)
 pins=''.join('#define '+name+' "'+value+'"\n'for name,value in(('CAPTURE_BUILD_ID',build_id),('CAPTURE_SOURCE_SHA256',source_sha),('CAPTURE_SDK_SHA256',sdk_sha),('CAPTURE_CRT_SHA256',crt_sha),('CAPTURE_ADAPTER_SHA256',adapter)))
 H.write_new(out/'build_pins.h',pins.encode())
 header='#ifndef MAYA_STOCK_SOURCE_PINS_H\n#define MAYA_STOCK_SOURCE_PINS_H\n#define MAYA_SOURCE_COUNT 26u\n'
 header+='#define MAYA_WHEEL_SHA256 "'+constants['WHEEL_SHA256']+'"\n#define MAYA_SYSTEM_SHA256 "'+constants['SYSTEM_MANIFEST_SHA256']+'"\n'
 header+='static const struct{const char*path;const char*sha256;}maya_source_pins[MAYA_SOURCE_COUNT]={\n'
 header+=''.join('{"/opt/tulshe/'+name+'","'+pin+'"},\n'for name,pin in stock_pins.items())+'};\n#endif\n'
 H.write_new(out/'maya_source_pins.h',header.encode())
 stock_snapshot=out/'stock-source';stock_snapshot.mkdir(mode=0o700)
 identity['stock_source_readonly_mounts']={}
 for name,pin in stock_pins.items():
  target=stock_snapshot/name;target.parent.mkdir(mode=0o700,parents=True,exist_ok=True);content=stock_payloads[name]
  if digest(content)!=pin:raise ValueError('STOCK_SOURCE_CHANGED_BEFORE_SNAPSHOT')
  H.write_new(target,content);identity['stock_source_readonly_mounts'][str(target)]='/opt/tulshe/'+name
 n=sdk/'site-packages/nvidia';inc=[n/'cuda_cupti/include',n/'cuda_runtime/include',sdk/'site-packages/triton/backends/nvidia/include',ROOT,out]
 common=[str(compiler),'-std=c11','-O2','-Wall','-Wextra','-Werror','-fno-common','-pthread',*['-I'+str(x)for x in inc]]
 secure=['-Wl,-rpath-link,'+str(n/'cuda_cupti/lib'),'-Wl,-z,relro,-z,now','-Wl,-rpath,$ORIGIN','-Wl,-rpath,/opt/conda/lib/python3.11/site-packages/nvidia/cuda_cupti/lib','-Wl,-rpath,/opt/conda/lib']
 early=out/'libtulshe_request_capture.so';late=out/'libtulshe_request_late.so';entry=out/'request_entry';preflight=out/'source_pin_preflight'
 commands=[common+['-fPIC','-shared',*[str(ROOT/x)for x in('collector.c','request_index.c','resource_nodes.c','early_capture.c','diagnostic.c','process_scope.c','input-cpu/input_custody.c','creator_provenance.c','source_authority.c')],str(n/'cuda_cupti/lib/libcupti.so.12'),str(crypto),'-Wl,--no-as-needed',str(driver),'-Wl,--as-needed','-ldl','-Wl,-soname,libtulshe_request_capture.so',*secure,'-o',str(early)],
  common+['-fPIC','-shared',str(ROOT/'fixtures/late_witness.c'),str(early),'-ldl','-Wl,-soname,libtulshe_request_late.so',*secure,'-o',str(late)],
  common+['-I'+str(py/'include/python3.11'),str(ROOT/'native_entry.c'),str(early),str(py/'lib/libpython3.11.so.1.0'),'-ldl','-Wl,-rpath,/opt/conda/lib',*secure,'-o',str(entry)],
  common+[str(ROOT/'source_pin_preflight.c'),str(ROOT/'input-cpu/input_custody.c'),str(crypto),'-Wl,-rpath,/opt/conda/lib','-Wl,-z,relro,-z,now','-o',str(preflight)]]
 identity['commands']=commands;H.write_new(out/'intent.json',H.packed(identity)+b'\n');logs=[]
 for command in commands:
  r=subprocess.run(command,capture_output=True,timeout=60,env={'PATH':'/usr/bin:/bin','LANG':'C'});logs.append(r.stdout+r.stderr)
  if r.returncode:H.write_new(out/'compiler.log',b'\n'.join(logs));raise ValueError('COMPILE_FAILED_NO_OUTPUT_EXECUTED')
 H.write_new(out/'compiler.log',b'\n'.join(logs));outputs={}
 for binary in(early,late,entry,preflight):
  mode=0o700 if binary in(entry,preflight)else 0o600
  binary.chmod(mode);needed=subprocess.run(['/usr/bin/readelf','-d',str(binary)],capture_output=True,check=True,timeout=10).stdout
  versions=subprocess.run(['/usr/bin/readelf','--version-info',str(binary)],capture_output=True,check=True,timeout=10).stdout
  if b'libcudart'in needed or b'libcuda.so.13'in needed:raise ValueError('EARLY_RUNTIME_DEPENDENCY_FORBIDDEN')
  if binary==late and b'libtulshe_request_capture.so'not in needed:raise ValueError('LATE_EARLY_NEEDED_EDGE_REQUIRED')
  if binary==entry and(b'libtulshe_request_capture.so'not in needed or b'libpython3.11.so.1.0'not in needed):raise ValueError('ENTRY_DEPENDENCY_REQUIRED')
  H.write_new(out/(binary.name+'.dynamic.txt'),needed);H.write_new(out/(binary.name+'.versions.txt'),versions)
  outputs[binary.name]={'mode_octal':format(mode,'04o'),'sha256':digest(H.read_owned(binary)),'size_bytes':binary.stat().st_size,'dynamic_sha256':digest(needed),'version_info_sha256':digest(versions)}
 if H.authenticate(sdk)[0]!=sdk_sha or digest(H.read_owned(sdk/'verified-crt-supplement.json'))!=crt_sha:raise ValueError('SDK_CHANGED_DURING_BUILD')
 if authenticate_installed(py,crypto,manifests)!=(python,python_sha,installed_pins,catalog_sha)or stock_source(project,gpu_uuid)!=(stock_pins,adapter,constants,stock_payloads):raise ValueError('INSTALLED_INPUT_OR_STOCK_SOURCE_CHANGED')
 if REQUEST.system_input(driver)[1]!=driver_pin or sources!={name:digest(H.read_owned(ROOT/name))for name in NAMES}or digest(PUBLIC_REQUEST.read_bytes())!=PUBLIC_REQUEST_SHA:raise ValueError('SOURCE_OR_LINK_INPUT_CHANGED')
 identity['outputs']=outputs;H.write_new(out/'build.json',H.packed(identity)+b'\n')
 print(json.dumps({'compiled':True,'build_id':build_id,'source_sha256':source_sha,'outputs':{k:v['sha256']for k,v in outputs.items()},'gpu_calls':0,'outputs_executed':False}))
if __name__=='__main__':main()
