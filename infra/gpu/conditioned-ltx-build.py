#!/usr/bin/env python3
"""Build the isolated LTX image from an already staged offline overlay.

Only an explicit operator invocation builds/runs CPU-only containers. This tool
never logs in, downloads model weights, attaches GPUs or enables an app model.
Stage the CP312 --system-site-packages environment at /opt/ltx against BASE first,
install the seven-package hash lock with --no-deps --require-hashes, then supply
its bind directory with --env. Build context excludes every credential/model.
"""
import argparse,hashlib,json,os,shutil,subprocess,sys
from pathlib import Path
PROJECT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(PROJECT))
from services.workers.media.native import conditioned_ltx_profile as spec
from services.workers.media.native.conditioned_ltx_runtime import source_digest
BASE='tulshe-media:kandinsky6-d043'
BASE_ID='sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1'
IMAGE='tulshe-conditioned:ltx25-audio-native-v1'
GIT_DEBS={'git-man_1%3a2.34.1-1ubuntu1.18_all.deb':'342f24d0ef1e546afac4adfca447fb469fed2c091d436e8f6ff8f6609780bf81',
          'git_1%3a2.34.1-1ubuntu1.18_amd64.deb':'9551f894b8acd4a748ecec4a63678e359b9f05d2bbe7227584e2b9e8bb42ef88',
          'liberror-perl_0.17029-1_all.deb':'13c044def376282cd2a6a4b21e5ec829a6ac8aecd745183df22570e320cec08e'}

def checksum(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def run(command,*,area,name,timeout=600):
    result=subprocess.run([str(x)for x in command],cwd=PROJECT,capture_output=True,timeout=timeout)
    with(area/name).open('xb')as output:output.write(result.stdout+result.stderr)
    if result.returncode:raise RuntimeError('LTX operator command failed; inspect the private '+name)
    return result.stdout.decode()
def metadata(name):return json.loads(subprocess.check_output(['docker','image','inspect',name],text=True))[0]

def context(args):
    area=Path(args.area).resolve();area.mkdir(parents=True,exist_ok=True,mode=0o700)
    base=metadata(BASE)
    if base['Id']!=BASE_ID:raise ValueError('Exact installed immutable LTX base image required')
    source=Path(args.source).resolve();env=Path(args.env).resolve();debs=Path(args.git_debs).resolve()
    if (subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()!=spec.NATIVE_SOURCE_REVISION
            or subprocess.check_output(['git','-C',str(source),'status','--porcelain','--untracked-files=all'],text=True).strip()):
        raise ValueError('Exact clean upstream LTX source is required')
    if not(env/'pyvenv.cfg').is_file()or not(env/'bin/python').exists():raise ValueError('Stage the isolated /opt/ltx overlay before building')
    if 'include-system-site-packages = true'not in(env/'pyvenv.cfg').read_text():raise ValueError('The exact base Torch/CUDA packages must be inherited')
    target=area/'build-context';target.mkdir(mode=0o700)
    for name,path in [('env',env),('source',source),('services',PROJECT/'services')]:
        shutil.copytree(path,target/name,symlinks=True,copy_function=shutil.copy2,
            ignore=shutil.ignore_patterns('__pycache__','*.pyc','.pytest_cache'))
    (target/'sandbox').mkdir();(target/'git-debs').mkdir()
    for name in('Dockerfile','fonts.conf'):shutil.copyfile(PROJECT/'infra/sandbox'/name,target/'sandbox'/name)
    for name,digest in GIT_DEBS.items():
        path=debs/name
        if checksum(path)!=digest:raise ValueError('Exact offline Git runtime dependency mismatch')
        shutil.copyfile(path,target/'git-debs'/name)
    shutil.copyfile(PROJECT/'services/workers/media/native/Dockerfile.conditioned-ltx',target/'Dockerfile')
    return area,target,base

def build(args):
    before=source_digest();area,target,base=context(args)
    run(['docker','build','--pull=false','--network=none',
         '--label','com.tulshe.ltx25.source_digest='+before,
         '--label','com.tulshe.ltx25.base_image='+BASE_ID,
         '--label','com.tulshe.ltx25.upstream_git='+spec.NATIVE_SOURCE_REVISION,
         '-t',args.image,target],area=area,name='image-build.log')
    image=metadata(args.image)
    if image['RootFS']['Layers'][:len(base['RootFS']['Layers'])]!=base['RootFS']['Layers']:raise ValueError('Built LTX layers do not derive from exact installed base')
    run(['docker','run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}','--cpus','4','--memory','12g','--pids-limit','256',
         '--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
         '--tmpfs','/tmp:rw,nosuid,size=1073741824,mode=1777',image['Id']],area=area,name='cpu-package-check.log',timeout=180)
    help_text=run(['docker','run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}','--cpus','4','--memory','12g','--pids-limit','256',
         '--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
         '--tmpfs','/tmp:rw,nosuid,size=1073741824,mode=1777','--entrypoint','/opt/ltx/bin/python',
         image['Id'],'-m','ltx_pipelines.a2vid_two_stage','--help'],area=area,name='cpu-native-cli-help.log',timeout=180)
    if not all(flag in help_text for flag in('--transformer-path','--text-encoder-path','--audio-path','--offload','--max-batch-size','--diffvae-optimization')):
        raise ValueError('Pinned native A2V CLI does not expose the accepted exact flags')
    if args.models:
        models=Path(args.models).resolve()
        code="from pathlib import Path; import os; from services.workers.media.native.conditioned import ConditionedProfile; from services.workers.media.native import conditioned_ltx_profile as s; from services.workers.media.native.conditioned_ltx import NativeLTXAdapter; p=ConditionedProfile(s.TARGET,Path('/models'),Path('/opt/ltx-src'),s.CHECKPOINT_DIGEST,os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],True,True,True,True,s.COMPONENT_FILES,'/opt/ltx/bin/python'); NativeLTXAdapter(p,asset_root=Path('/tmp'))._gate(); print('CPU_EXACT_SOURCE_AND_SIX_WEIGHT_HASH_GATE_NO_GPU_MODEL_LOAD_OR_INFERENCE')"
        run(['docker','run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}',
             '--cpus','4','--memory','12g','--pids-limit','256','--read-only','--cap-drop','ALL',
             '--security-opt','no-new-privileges','--tmpfs','/tmp:rw,nosuid,size=1073741824,mode=1777',
             '-e','TULSHE_RUNTIME_IMAGE_DIGEST='+image['Id'],'-v',str(models)+':/models:ro',
             '--entrypoint','/opt/ltx/bin/python',image['Id'],'-c',code],area=area,name='cpu-source-weight-gate.log',timeout=300)
    if source_digest()!=before:raise ValueError('LTX source changed during image build; do not publish readiness')
    value={'schema_version':'ltx25-image-readiness-v1','image_id':image['Id'],'base_image_id':BASE_ID,
           'source_digest':before,'upstream_git':spec.NATIVE_SOURCE_REVISION,
           'checkpoint_digest':spec.CHECKPOINT_DIGEST,'cpu_package_ready':True}
    with(area/'image-readiness.json').open('x')as output:json.dump(value,output,indent=2);output.write('\n')
    print(json.dumps(value))

if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--area',required=True);parser.add_argument('--source',required=True)
    parser.add_argument('--env',required=True);parser.add_argument('--git-debs',required=True);parser.add_argument('--models');parser.add_argument('--image',default=IMAGE)
    build(parser.parse_args())
