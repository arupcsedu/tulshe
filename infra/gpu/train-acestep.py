#!/usr/bin/env python3
"""Launch only the bounded synthetic ACE LoRA mechanics cell, never app data."""
import argparse,hashlib,json,os,shutil,subprocess,time,re
from pathlib import Path
import sys
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
ROOT=Path(__file__).resolve().parents[2]
IMAGE='sha256:4b4a05a8e8fbaeb6c0d96c9003bd2dab32138990be658543508006043b6d2b01'
MODEL=Path('/raid/arup/.cache/tulshe-models/Ace-Step1.5/19671f406d603126926c1b7e2adc169acbcade22')
def main():
 raise SystemExit('Legacy ACE training custody is retired; use infra.gpu.native_training and the scoped native_training actions.')
 require_device(4)
 parser=argparse.ArgumentParser();parser.add_argument('--name',default='tulshe-ace-training-proof-v2');parser.add_argument('--run-directory',type=Path,default=ROOT/'.data/ace-training-proof/run-v2');parser.add_argument('--wait',action='store_true');parser.add_argument('--action-id');args=parser.parse_args()
 if args.action_id and not re.fullmatch(r'admin_[a-f0-9]{32}',args.action_id):parser.error('A bounded staff action ID is required')
 run=args.run_directory.resolve();run.mkdir(parents=True,exist_ok=False);source=run.parent/(run.name+'-source');package=source/'services/workers/media/native';package.mkdir(parents=True)
 for name in ['__init__.py','train_ace.py','music.py','pins.py','validation.py']:shutil.copy2(ROOT/'services/workers/media/native'/name,package/name)
 source_hashes={str(path.relative_to(source)):hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(source.rglob('*.py'))};(run/'source-manifest.json').write_text(json.dumps(source_hashes,indent=2)+'\n')
 command=['docker','run','-d','--name',args.name,'--network','none','--workdir','/training','--gpus','device=4','--user',f'{os.getuid()}:{os.getgid()}','--cap-drop','ALL','--security-opt','no-new-privileges:true','--pids-limit','128','--cpus','4','--memory','32g','--shm-size','2g','--tmpfs','/tmp:rw,size=2147483648','-v',f'{source}:/proof:ro','-v',f'{run}:/training:rw','-v',f'{MODEL}:/models:ro','-v',f'{ROOT}/.data/media-gpu4:/shared:rw']
 if args.action_id:command+=['--label','com.tulshe.training-action='+args.action_id]
 for key,value in {'PYTHONPATH':'/proof:/opt/acestep','LOGNAME':'tulshe-training','USER':'tulshe-training','TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock','TULSHE_TRAINING_ISOLATED':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HOME':'/training/hf-cache','NUMBA_CACHE_DIR':'/training/numba','TORCHINDUCTOR_CACHE_DIR':'/training/torchinductor','XDG_CACHE_HOME':'/training/xdg','OMP_NUM_THREADS':'4','TULSHE_RUNTIME_IMAGE_DIGEST':IMAGE}.items():command.extend(['-e',key+'='+value])
 command+=['--entrypoint','/usr/bin/timeout',IMAGE,'--kill-after=5s','300s','/usr/bin/python3','-m','services.workers.media.native.train_ace','--model-path','/models','--work-root','/training','--runtime-digest',IMAGE]
 guard_docker(command)
 (run/'command.json').write_text(json.dumps(command,indent=2)+'\n');identifier=subprocess.check_output(command,text=True).strip();print(identifier)
 if args.wait:
  deadline=time.monotonic()+310
  while time.monotonic()<deadline:
   state=json.loads(subprocess.check_output(['docker','inspect',args.name,'--format','{{json .State}}'],text=True))
   if state['Status']=='exited':
    (run/'container-state.json').write_text(json.dumps(state,indent=2)+'\n');(run/'runtime.log').write_bytes(subprocess.check_output(['docker','logs',args.name],stderr=subprocess.STDOUT));print('exit_code',state['ExitCode']);raise SystemExit(state['ExitCode'])
   time.sleep(1)
  subprocess.run(['docker','kill',args.name],check=True);raise SystemExit('Training cell exceeded its external wall deadline')
if __name__=='__main__':main()
