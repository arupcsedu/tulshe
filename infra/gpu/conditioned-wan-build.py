#!/usr/bin/env python3
"""Freeze a Wan CPU runtime overlay; no GPU attachment or model execution."""
import argparse,hashlib,importlib.util,json,os,shutil,subprocess,time
from pathlib import Path
SPEC=importlib.util.spec_from_file_location('conditioned_native_build',Path(__file__).with_name('conditioned-native-build.py'));native=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(native)
ROOT=native.ROOT;PROJECT=native.PROJECT
IMAGE='tulshe-conditioned:wan22-s2v-native-v1'
WHEEL='flash_attn-2.8.3+cu13torch2.10cxx11abiTRUE-cp312-cp312-linux_x86_64.whl'
WHEEL_SHA='910d8db9def162de5b7c15474b933e7e2371e93733b980e9d3c07cd3bf2f568e'
SOURCE='1ea34ff48f87168174e12956e200b1d908b1c5ff'

def stage():
 native.base()
 if hashlib.sha256((ROOT/WHEEL).read_bytes()).hexdigest()!=WHEEL_SHA:raise ValueError('Exact official FlashAttention2 ABI wheel must be staged')
 (ROOT/'wan-env').mkdir(exist_ok=True);(ROOT/'wan-uv-cache').mkdir(exist_ok=True)
 # The explicit overlay lock excludes Torch/CUDA/Triton: those are supplied
 # by the exact immutable base. --no-deps prevents resolver upgrades.
 command=['docker','run','--rm','--network','none','--cpus','4','--memory','8g','--pids-limit','256','--read-only','--user',f'{os.getuid()}:{os.getgid()}','--tmpfs','/tmp:rw,size=2147483648,mode=1777','-e','HOME=/tmp','-e','USER=tulshe-conditioning','-e','LOGNAME=tulshe-conditioning','-e','UV_LINK_MODE=copy','-v',f'{ROOT}/wan-env:/opt/wan:rw','-v',f'{ROOT}/wan-uv-cache:/cache:rw','-v',f'{ROOT}/build-tools/bin/uv:/uv:ro','-v',f'{ROOT}/{WHEEL}:/{WHEEL}:ro','-v',f'{PROJECT}/services/workers/media/native/conditioned-wan-overlay.lock:/overlay.lock:ro','--entrypoint','/bin/bash',native.BASE,'-c',f'/uv venv --allow-existing --system-site-packages --python /usr/bin/python3 /opt/wan && /uv pip install --python /opt/wan/bin/python --cache-dir /cache --no-deps -r /overlay.lock /{WHEEL}']
 # Offline replay requires the previously staged UV cache; missing artifacts
 # fail instead of fetching a replacement or touching the shared API .venv.
 native.run(command,timeout=300)

def build():
 native.base();source=native.source('wan-source',SOURCE);context=ROOT/'wan-build-context'
 if context.exists():shutil.rmtree(context)
 context.mkdir()
 for name,path in [('env',ROOT/'wan-env'),('source',source),('services',PROJECT/'services')]:shutil.copytree(path,context/name,copy_function=os.link if name=='env' else shutil.copy2,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
 (context/'sandbox').mkdir();(context/'git-debs').mkdir()
 for name in ['Dockerfile','fonts.conf']:shutil.copyfile(PROJECT/'infra/sandbox'/name,context/'sandbox'/name)
 for name,expected in native.GIT_DEBS.items():
  path=ROOT/'git-debs'/name
  if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('Exact offline Git dependency mismatch')
  shutil.copyfile(path,context/'git-debs'/name)
 shutil.copyfile(PROJECT/'services/workers/media/native/Dockerfile.conditioned-wan',context/'Dockerfile');native.run(['docker','build','--pull=false','--network=none','-t',IMAGE,context],timeout=600)
 image=subprocess.check_output(['docker','image','inspect',IMAGE,'--format','{{.Id}}'],text=True).strip();started=time.monotonic()
 native.run(['docker','run','--rm','--network','none','--cpus','4','--memory','8g','--pids-limit','256','--read-only','--tmpfs','/tmp:rw,size=1073741824','--cap-drop','ALL','--security-opt','no-new-privileges',IMAGE],timeout=120)
 import_seconds=time.monotonic()-started
 gate="from pathlib import Path; import os; from services.workers.media.native.conditioned import ConditionedProfile; from services.workers.media.native.conditioned_wan import NativeWanAdapter; p=ConditionedProfile('wan22-performer',Path('/models'),Path('/opt/wan-src'),'bf8c28cad9bf25401a3faf449ed0038476f402830beaee67b74c36d58373c260',os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],True,True,True,True); NativeWanAdapter(p,asset_root=Path('/tmp'))._gate();print('PASS_WAN_CPU_FULL_SOURCE_AND_WEIGHT_GATE_NO_MODEL_LOAD')"
 gate_started=time.monotonic();model=Path('/raid/arup/.cache/tulshe-models/Wan2.2-S2V-14B/dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b')
 native.run(['docker','run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}','--cpus','4','--memory','8g','--read-only','--tmpfs','/tmp:rw,size=1073741824','-e','TULSHE_RUNTIME_IMAGE_DIGEST='+image,'-v',f'{model}:/models:ro','--entrypoint','/opt/wan/bin/python',IMAGE,'-c',gate],timeout=180)
 report={'schema_version':'1.0.0','image_id':image,'base_image_id':native.BASE_ID,'native_source':SOURCE,'flash_wheel_sha256':WHEEL_SHA,'overlay_lock_sha256':hashlib.sha256((PROJECT/'services/workers/media/native/conditioned-wan-overlay.lock').read_bytes()).hexdigest(),'cpu_package_import_ready':True,'native_source_import_requires_cuda':True,'cpu_package_import_seconds':time.monotonic()-started,'gpu_attached':False,'model_loads':0,'inference_calls':0,'public_enabled':False,'qualified':False,'source_sha256':{name:hashlib.sha256((context/'services/workers/media/native'/name).read_bytes()).hexdigest() for name in ['conditioned_wan.py','conditioned_wan_runtime.py','conditioned_native_runtime.py']},'gpu_device_sha256':hashlib.sha256((context/'services/workers/gpu_device.py').read_bytes()).hexdigest()}
 report.update(cpu_package_import_seconds=import_seconds,cpu_full_source_weight_gate_passed=True,cpu_full_source_weight_gate_seconds=time.monotonic()-gate_started,gate_gpu_approval_flags='True only for no-GPU permission/source/hash checks, not hardware execution or qualification.')
 (ROOT/'wan-build-readiness.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['stage','build']);args=p.parse_args();(stage if args.command=='stage' else build)()
