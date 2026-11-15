#!/usr/bin/env python3
"""Compile/stage the separate native-audio runtime with no GPU attachment."""
import argparse,hashlib,json,os,shutil,subprocess,time
from pathlib import Path

PROJECT=Path(__file__).resolve().parents[2]
ROOT=PROJECT/'.data/conditioned-analysis'
BASE='tulshe-media:kandinsky6-d043'
BASE_ID='sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1'
SAGE_SHA='eb615cf6cf4d221338033340ee2de1c37fbdba4a'
NATIVE_SHA='73b892b730885e02ab58fbf7fc5cb10b78e1e3da'
IMAGE='tulshe-conditioned:kandinsky6-audio-native-v1'
GIT_DEBS={'git-man_1%3a2.34.1-1ubuntu1.18_all.deb':'342f24d0ef1e546afac4adfca447fb469fed2c091d436e8f6ff8f6609780bf81','git_1%3a2.34.1-1ubuntu1.18_amd64.deb':'9551f894b8acd4a748ecec4a63678e359b9f05d2bbe7227584e2b9e8bb42ef88','liberror-perl_0.17029-1_all.deb':'13c044def376282cd2a6a4b21e5ec829a6ac8aecd745183df22570e320cec08e'}

def run(argv,**kwargs):return subprocess.run([str(x) for x in argv],check=True,**kwargs)
def base():
 actual=subprocess.check_output(['docker','image','inspect',BASE,'--format','{{.Id}}'],text=True).strip()
 if actual!=BASE_ID:raise ValueError('Exact native dependency/compiler base changed')
def source(name,expected):
 path=ROOT/name
 actual=subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD'],text=True).strip()
 dirty=subprocess.check_output(['git','-C',str(path),'status','--porcelain','--untracked-files=all'],text=True)
 if actual!=expected or dirty.strip():raise ValueError('Exact clean staged native source required: '+name)
 return path
def compile_sage():
 base();sage=source('sage-source',SAGE_SHA);source('kandinsky-source',NATIVE_SHA)
 env=ROOT/'native-venv';python=ROOT/'python';wheels=ROOT/'native-wheels';wheels.mkdir(exist_ok=True)
 includes=sorted((env/'lib/python3.13/site-packages/nvidia').glob('*/include'))
 if not any((path/'cusparse.h').is_file() for path in includes):raise ValueError('Exact CUDA13 wheel headers must be staged before compile')
 # Build tools enter only this task's isolated environment, never shared .venv.
 run([ROOT/'build-tools/bin/uv','pip','install','--python',env/'bin/python','setuptools==80.9.0','wheel==0.45.1','ninja==1.13.0'])
 run([ROOT/'build-tools/bin/uv','pip','install','--python',env/'bin/python','-r',PROJECT/'services/workers/media/native/conditioned-audio-requirements.txt'])
 command=['docker','run','--rm','--name','tulshe-conditioned-audio-compile','--network','none','--cpus','4','--memory','24g','--pids-limit','512','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','--tmpfs','/tmp:rw,size=6442450944,mode=1777','-e','HOME=/tmp','-e','TORCH_CUDA_ARCH_LIST=8.0','-e','MAX_JOBS=2','-e','CXX_APPEND_FLAGS=-std=c++20','-e','NVCC_APPEND_FLAGS=-std=c++20 --threads=2','-e','CPATH='+':'.join(map(str,includes)),'-e','CUDA_HOME=/usr/local/cuda','-e','CUDA_VISIBLE_DEVICES=','-v',f'{env}:{env}:ro','-v',f'{python}:{python}:ro','-v',f'{sage}:/sage-source:ro','-v',f'{wheels}:/wheels:rw','--entrypoint','/bin/bash',BASE,'-c',f'cp -a /sage-source /tmp/sage && cd /tmp/sage && {env}/bin/python setup.py bdist_wheel --dist-dir /wheels']
 try:run(command,timeout=1200)
 finally:subprocess.run(['docker','rm','-f','tulshe-conditioned-audio-compile'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 candidates=list(wheels.glob('sageattention-2.2.0-*.whl'))
 if len(candidates)!=1:raise ValueError('One exact compiled Sage2.2.0 wheel required')
 run([ROOT/'build-tools/bin/uv','pip','install','--python',env/'bin/python','--no-deps',candidates[0]])
 print(json.dumps({'sage_source':SAGE_SHA,'wheel_sha256':hashlib.sha256(candidates[0].read_bytes()).hexdigest(),'gpu_attached':False}),flush=True)
def build():
 base();src=source('kandinsky-source',NATIVE_SHA);env=ROOT/'native-venv';context=ROOT/'audio-build-context'
 if context.exists():shutil.rmtree(context)
 context.mkdir()
 # Hard links bound staging disk use. Docker receives an immutable source
 # snapshot; no root/shared environment or active inference cell is modified.
 python=next((ROOT/'python').glob('cpython-3.13.9-linux-x86_64-gnu'))
 for name,path in [('python',python),('env',env),('source',src),('services',PROJECT/'services')]:
  shutil.copytree(path,context/name,copy_function=os.link if name in {'python','env'} else shutil.copy2,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.git') if name!='source' else shutil.ignore_patterns('__pycache__','*.pyc'))
 (context/'sandbox').mkdir()
 for name in ['Dockerfile','fonts.conf']:shutil.copyfile(PROJECT/'infra/sandbox'/name,context/'sandbox'/name)
 debs=sorted((ROOT/'git-debs').glob('*.deb'))
 if {path.name for path in debs}!=set(GIT_DEBS) or any(hashlib.sha256(path.read_bytes()).hexdigest()!=GIT_DEBS[path.name] for path in debs):raise ValueError('Exact checksummed Git runtime prerequisites must be staged before offline build')
 (context/'git-debs').mkdir()
 for path in debs:shutil.copyfile(path,context/'git-debs'/path.name)
 shutil.copyfile(PROJECT/'services/workers/media/native/Dockerfile.conditioned-audio',context/'Dockerfile')
 run(['docker','build','--pull=false','--network=none','-t',IMAGE,context],timeout=600)
 image_id=subprocess.check_output(['docker','image','inspect',IMAGE,'--format','{{.Id}}'],text=True).strip()
 started=time.monotonic()
 run(['docker','run','--rm','--network','none','--cpus','4','--memory','8g','--pids-limit','256','--read-only','--tmpfs','/tmp:rw,size=1073741824','--cap-drop','ALL','--security-opt','no-new-privileges',IMAGE],timeout=120)
 import_seconds=time.monotonic()-started
 gate_program="from pathlib import Path; import os; from services.workers.media.native.conditioned import ConditionedProfile; from services.workers.media.native.conditioned_audio import NativeAudioAdapter; p=ConditionedProfile('kandinsky6-master-audio',Path('/models'),Path('/opt/kandinsky-src'),'621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560',os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],True,True,True,True); NativeAudioAdapter(p,asset_root=Path('/tmp'))._gate(); print('PASS_CPU_SOURCE_WEIGHT_GATE_NO_MODEL_LOAD')"
 gate_started=time.monotonic();model=Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-Lite-distill-5s-Diffusers/4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81')
 run(['docker','run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}','--cpus','4','--memory','8g','--pids-limit','256','--read-only','--tmpfs','/tmp:rw,size=1073741824','--cap-drop','ALL','--security-opt','no-new-privileges','-e','TULSHE_RUNTIME_IMAGE_DIGEST='+image_id,'-v',f'{model}:/models:ro','--entrypoint','/opt/native/bin/python',IMAGE,'-c',gate_program],timeout=120)
 report={'schema_version':'1.0.0','image_id':image_id,'base_image_id':BASE_ID,'native_source':NATIVE_SHA,'sage_source':SAGE_SHA,'python':'3.13.9','attention':'sage','device_preset':'a100-80gb','offload':'module','cpu_import_seconds':time.monotonic()-started,'cpu_import_ready':True,'gpu_attached':False,'model_loads':0,'inference_calls':0,'public_enabled':False,'qualified':False,'upstream_lock_sha256':hashlib.sha256((src/'uv.lock').read_bytes()).hexdigest(),'sage_wheel_sha256':hashlib.sha256(next((ROOT/'native-wheels').glob('sageattention-2.2.0-*.whl')).read_bytes()).hexdigest(),'compiler_flags':{'CXX_APPEND_FLAGS':'-std=c++20','NVCC_APPEND_FLAGS':'-std=c++20 --threads=2','TORCH_CUDA_ARCH_LIST':'8.0'},'source_sha256':{name:hashlib.sha256((PROJECT/'services/workers/media/native'/name).read_bytes()).hexdigest() for name in ['conditioned_audio.py','conditioned_audio_runtime.py','Dockerfile.conditioned-audio','conditioned-audio-requirements.txt']}}
 report['gpu_device_sha256']=hashlib.sha256((PROJECT/'services/workers/gpu_device.py').read_bytes()).hexdigest()
 report.update(cpu_import_seconds=import_seconds,cpu_full_source_weight_gate_seconds=time.monotonic()-gate_started,cpu_full_source_weight_gate_passed=True,gate_gpu_approval_flags='True only to exercise permission/source/hash checks in a container without GPU attachment; not GPU execution or qualification.')
 report['source_sha256']['conditioned_native_runtime.py']=hashlib.sha256((PROJECT/'services/workers/media/native/conditioned_native_runtime.py').read_bytes()).hexdigest()
 (ROOT/'native-build-readiness.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['compile','build']);args=parser.parse_args()
 (compile_sage if args.command=='compile' else build)()
