#!/usr/bin/env python3
"""Explicit offline source-layer image build; never attaches a GPU or activates.

The exact existing package/source bases must already be restored locally. Only
services/ enters the context; model files, credentials and private config do not.
Root executes this after the shared source closure is frozen.
"""
from __future__ import annotations
import argparse,json,os,shutil,stat,subprocess,sys
from pathlib import Path
PROJECT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(PROJECT))
from services.workers.media.native import story_video_spec as spec

BASE_IDS={
 'video-ltx25':'sha256:9cd4f8e6b28cf34fcdfb86b0717ae2335ad057654483fac60d5fb6c9673be906',
 'video-wan22':'sha256:811797587d5dba4bf5570019f3ea0a89a6f1bfb2b770c4462ee2fe72486012ff'}
BASE_TAGS={'video-ltx25':'tulshe-conditioned:ltx25-audio-native-v1','video-wan22':'tulshe-conditioned:wan22-s2v-native-v1'}
PYTHONS={'video-ltx25':'/opt/ltx/bin/python','video-wan22':'/opt/wan/bin/python'}
IMAGES={'video-ltx25':'tulshe-story:ltx25-native-v1','video-wan22':'tulshe-story:wan22-ti2v-native-v1'}
WORKDIR='/app'
ENTRYPOINT=[]
CPU_COMMAND={
 'video-ltx25':[PYTHONS['video-ltx25'],'-c',
  'from services.workers.media.native.conditioned_native_runtime import configure_cpu_threads; configure_cpu_threads(); '
  'from services.workers.media.native.story_ltx_binding import native_package_check; print(native_package_check()); '
  "print('STORY_LTX_CPU_PACKAGE_READY_NO_GPU_OR_MODEL_LOAD')"],
 'video-wan22':[PYTHONS['video-wan22'],'-c',
  'from services.workers.media.native.conditioned_native_runtime import configure_cpu_threads; configure_cpu_threads(); '
  'from services.workers.media.native.story_wan import runtime_versions; import flash_attn; print(runtime_versions()); '
  "print('STORY_WAN_CPU_PACKAGE_READY_NO_GPU_OR_MODEL_LOAD')"]}

def metadata(name):
    return json.loads(subprocess.check_output(['docker','image','inspect',name],text=True))[0]

def run(command,*,area,name,timeout=600):
    result=subprocess.run([str(item)for item in command],cwd=PROJECT,capture_output=True,timeout=timeout)
    with(area/name).open('xb')as output:output.write(result.stdout+result.stderr)
    if result.returncode:raise RuntimeError('Story image operator command failed; inspect the retained private '+name)
    return result.stdout

def cpu_command(image):
    return ['docker','run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}',
            '--cpus','4','--memory','12g','--pids-limit','256','--read-only','--cap-drop','ALL',
            '--security-opt','no-new-privileges','--tmpfs','/tmp:rw,nosuid,size=1073741824,mode=1777',
            '-e','CUDA_VISIBLE_DEVICES=','-e','NVIDIA_VISIBLE_DEVICES=void',image]

def build(args):
    capability=args.capability
    if capability not in BASE_IDS:raise ValueError('Choose an exact supported story capability')
    before=spec.source_digest();profile=spec.profile(capability)
    area=Path(args.area).absolute()
    if area.resolve()!=area or area.exists()or not area.parent.is_dir():raise ValueError('A fresh canonical build area is required')
    area.mkdir(mode=0o700)
    info=area.lstat()
    if not stat.S_ISDIR(info.st_mode)or info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError('An owner-private build area is required')
    base=metadata(BASE_TAGS[capability])
    if base['Id']!=BASE_IDS[capability]:raise ValueError('Exact restored story package base image required')
    context=area/'build-context';context.mkdir(mode=0o700)
    shutil.copytree(PROJECT/'services',context/'services',symlinks=True,
                    ignore=shutil.ignore_patterns('__pycache__','*.pyc','.pytest_cache'))
    dockerfile='\n'.join(['FROM '+BASE_TAGS[capability],'COPY services/ /app/services/',
        'RUN chmod -R a+rX /app/services','WORKDIR '+WORKDIR,'ENTRYPOINT []',
        'CMD '+json.dumps(CPU_COMMAND[capability],separators=(',',':')),''])
    (context/'Dockerfile').write_text(dockerfile)
    image_name=getattr(args,'image',None)or IMAGES[capability]
    run(['docker','build','--pull=false','--network=none',
         '--label','com.tulshe.story.source_digest='+before,
         '--label','com.tulshe.story.base_image='+BASE_IDS[capability],
         '--label','com.tulshe.story.capability_id='+capability,'-t',image_name,str(context)],
        area=area,name='image-build.log')
    image=metadata(image_name);cfg=image['Config'];labels=cfg.get('Labels')or{}
    expected={'com.tulshe.story.source_digest':before,'com.tulshe.story.base_image':BASE_IDS[capability],
              'com.tulshe.story.capability_id':capability}
    if (image['RootFS']['Layers'][:len(base['RootFS']['Layers'])]!=base['RootFS']['Layers']
            or cfg.get('WorkingDir')!=WORKDIR or cfg.get('Entrypoint')not in(None,[])
            or cfg.get('Cmd')!=CPU_COMMAND[capability]or any(labels.get(k)!=v for k,v in expected.items())):
        raise ValueError('Built story image does not have the exact base, source labels or CPU entrypoint')
    run(cpu_command(image['Id']),area=area,name='cpu-package-check.log',timeout=180)
    source_code=('from services.workers.media.native.story_video_spec import source_digest; '
                 'assert source_digest()=='+repr(before)+'; '
                 "print('STORY_IMAGE_SOURCE_CLOSURE_MATCHES_REVIEWED_SHA256')")
    command=cpu_command(image['Id'])
    run(command[:-1]+['--entrypoint',PYTHONS[capability],image['Id'],'-c',source_code],
        area=area,name='cpu-app-source-check.log',timeout=60)
    if args.models:
        models=Path(args.models).absolute()
        if models.resolve()!=models or not models.is_dir():raise ValueError('Exact canonical offline model directory required')
        code=('from services.workers.media.native import story_video_spec as s; '
              'from services.workers.media.native.story_video_runtime import verify_snapshot; '
              'verify_snapshot(s.launch_profile('+repr(capability)+')); '
              "print('STORY_EXACT_CPU_SOURCE_AND_WEIGHT_HASH_GATE_NO_GPU_OR_MODEL_LOAD')")
        command=cpu_command(image['Id'])
        command=command[:-1]+['-v',str(models)+':/models:ro','--entrypoint',PYTHONS[capability],image['Id'],'-c',code]
        run(command,area=area,name='cpu-source-weight-gate.log',timeout=300)
    if spec.source_digest()!=before:raise ValueError('Story source changed during build; readiness not published')
    value={'schema_version':'story-video-image-readiness-v1','capability_id':capability,'image_id':image['Id'],
           'base_image_id':BASE_IDS[capability],'source_digest':before,'upstream_git':profile['native_source_revision'],
           'checkpoint_digest':profile['checkpoint_digest'],'cpu_package_ready':True}
    with(area/'image-readiness.json').open('x')as output:json.dump(value,output,indent=2);output.write('\n')
    return value

def main():
    os.umask(0o077);p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--capability',required=True,choices=sorted(BASE_IDS));p.add_argument('--area',required=True)
    p.add_argument('--models');p.add_argument('--image');args=p.parse_args();print(json.dumps(build(args)))

if __name__=='__main__':main()
