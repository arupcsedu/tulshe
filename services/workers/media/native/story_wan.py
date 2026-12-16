"""Exact WAN2.2 TI2V binding for newly generated prompt-based video shots.

The parent story service owns admission, physical-device exclusion, immutable
source authorization and full final decode. This binding owns one private native
process and never substitutes an S2V model or fabricated audio.
"""
from importlib.metadata import version
from pathlib import Path
import hashlib,json,logging,os,re,signal,stat,subprocess,tempfile,threading,time
from .validation import MediaError

MODEL_ID='Wan-AI/Wan2.2-TI2V-5B'
REVISION='921dbaf3f1674a56f47e83fb80a34bac8a8f203e'
NATIVE_SOURCE='1ea34ff48f87168174e12956e200b1d908b1c5ff'
WIDTH=1280
HEIGHT=704
FPS=24
MAX_SECONDS=30
MAX_SHOT_SECONDS=5
EXECUTION_SECONDS=10800
COMPONENT_FILES={'transformer':'diffusion_pytorch_model.safetensors.index.json',
                 'text_encoder':'models_t5_umt5-xxl-enc-bf16.pth',
                 'video_vae':'Wan2.2_VAE.pth','tokenizer':'google/umt5-xxl/tokenizer.json'}
PACKAGES={'torch':'2.10.0+cu130','transformers':'4.51.3','numpy':'1.26.4',
          'diffusers':'0.35.1','flash-attn':'2.8.3'}
MANIFEST=Path(__file__).with_name('story_wan_manifest.json')
DIAGNOSTIC_PREFIX=b'TULSHE_WAN_STORY_DIAGNOSTIC='
FILE_NAMES=frozenset({'config.json','configuration.json','diffusion_pytorch_model.safetensors.index.json',
    'Wan2.2_VAE.pth','diffusion_pytorch_model-00001-of-00003.safetensors',
    'diffusion_pytorch_model-00002-of-00003.safetensors','diffusion_pytorch_model-00003-of-00003.safetensors',
    'models_t5_umt5-xxl-enc-bf16.pth','google/umt5-xxl/special_tokens_map.json',
    'google/umt5-xxl/spiece.model','google/umt5-xxl/tokenizer.json','google/umt5-xxl/tokenizer_config.json'})

def value(profile,key,default=None):
    return profile.get(key,default)if isinstance(profile,dict)else getattr(profile,key,default)

def file_sha(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def manifest():
    result=json.loads(MANIFEST.read_text())
    files=result['files']
    if (set(result)!={'model_id','upstream_revision','checkpoint_digest','files'}
            or result['model_id']!=MODEL_ID or result['upstream_revision']!=REVISION
            or type(files)is not list or len(files)!=12
            or any(type(row)is not dict or set(row)!={'path','size_bytes','sha256'}
                   or row['path']not in FILE_NAMES or type(row['size_bytes'])is not int or row['size_bytes']<1
                   or not isinstance(row['sha256'],str)or re.fullmatch('[0-9a-f]{64}',row['sha256'])is None for row in files)
            or {row['path']for row in files}!=FILE_NAMES
            or files!=sorted(files,key=lambda row:row['path'])
            or hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=result['checkpoint_digest']):
        raise MediaError('CHECKPOINT_MISMATCH','WAN story authority differs from its pinned twelve-file snapshot')
    return result

def runtime_versions():
    import sys
    result={name:version(name)for name in PACKAGES}
    if sys.version_info[:2]!=(3,12)or result!=PACKAGES:
        raise MediaError('RUNTIME_MISMATCH','WAN story requires its exact isolated CP312 BF16/FA2 stack')
    return {'python':sys.version.split()[0],**result}

def validate_request(prompt,parameters,scene_plan):
    if not isinstance(prompt,str)or not 1<=len(prompt.strip())<=2000:
        raise MediaError('INVALID_INPUT','A bounded original prompt is required')
    if type(parameters)is not dict or set(parameters)-{'width','height','duration_seconds','num_inference_steps','seed','frame_rate','resolution','aspect_ratio'}:
        raise MediaError('UNSUPPORTED_OPTION','Only the exact WAN story settings are accepted')
    if 'resolution' in parameters or 'aspect_ratio' in parameters:
        from . import story_video_spec as spec
        if type(parameters.get('frame_rate',FPS))is not int or parameters.get('frame_rate',FPS)!=FPS:
            raise MediaError('UNSUPPORTED_OPTION','The WAN story frame rate is fixed')
        accepted={**spec.settings('video-wan22',prompt,{key:value for key,value in parameters.items()if key!='frame_rate'}),'frame_rate':FPS}
        fixed={key:accepted[key]for key in('width','height','num_inference_steps','frame_rate')}
        seconds,seed=accepted['duration_seconds'],accepted['seed']
    else:
        fixed={'width':WIDTH,'height':HEIGHT,'num_inference_steps':50,'frame_rate':FPS}
        for key,expected in fixed.items():
            got=parameters.get(key,expected)
            if type(got)is not int or got!=expected:raise MediaError('UNSUPPORTED_OPTION','The WAN story geometry, frame rate and step count are fixed')
        seconds=parameters.get('duration_seconds',5);seed=parameters.get('seed',42)
        accepted={**fixed,'duration_seconds':seconds,'seed':seed}
    if type(seconds)is not int or not 1<=seconds<=MAX_SECONDS or type(seed)is not int or not 0<=seed<=2147483647:
        raise MediaError('INVALID_LIMIT','Select one to thirty whole seconds and an allowed seed')
    if (type(scene_plan)is not dict or scene_plan.get('schema_version')!='video-scene-plan-v1'
            or scene_plan.get('method')!='source-bound-shot-plan-v1'
            or scene_plan.get('source_prompt_sha256')!=hashlib.sha256(prompt.encode()).hexdigest()
            or type(scene_plan.get('duration_seconds'))is not int or scene_plan['duration_seconds']!=seconds):
        raise MediaError('INVALID_INPUT','The shot plan must remain bound to the accepted original prompt and duration')
    shots=scene_plan.get('shots')
    if type(shots)is not list or not 1<=len(shots)<=6:raise MediaError('INVALID_INPUT','The WAN story shot count is outside the fixed envelope')
    elapsed=0
    for index,shot in enumerate(shots):
        if (type(shot)is not dict or set(shot)!={'index','start_ms','duration_seconds','prompt','seed'}
                or type(shot['index'])is not int or shot['index']!=index
                or type(shot['start_ms'])is not int or shot['start_ms']!=elapsed*1000
                or type(shot['duration_seconds'])is not int or not 1<=shot['duration_seconds']<=MAX_SHOT_SECONDS
                or not isinstance(shot['prompt'],str)or not 1<=len(shot['prompt'].strip())<=3000
                or type(shot['seed'])is not int or shot['seed']!=(seed+index)%2147483648):
            raise MediaError('INVALID_INPUT','Each native shot must have its exact index, offset, prompt, duration and seed')
        elapsed+=shot['duration_seconds']
    if elapsed!=seconds:raise MediaError('INVALID_INPUT','Native shot durations must sum to the accepted duration')
    return accepted,shots

class NativeWANStoryBinding:
    def __init__(self,profile,*,asset_root):
        self.profile=profile;self.root=Path(asset_root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.cleanup_failed=False;self.versions={}
    def _gate(self):
        wanted=manifest();models=Path(value(self.profile,'model_path',''));source=Path(value(self.profile,'source_path',''))
        if (not models.is_absolute()or models.resolve()!=models or not source.is_absolute()or source.resolve()!=source
                or value(self.profile,'checkpoint_digest')!=wanted['checkpoint_digest']
                or value(self.profile,'component_files',COMPONENT_FILES)!=COMPONENT_FILES
                or value(self.profile,'max_execution_seconds',EXECUTION_SECONDS)!=EXECUTION_SECONDS):
            raise MediaError('CHECKPOINT_MISMATCH','WAN story requires its exact snapshot, native source and execution envelope')
        try:
            actual=json.loads((models/'snapshot-manifest.json').read_text())
            if actual!=wanted:raise ValueError()
            for row in wanted['files']:
                path=models/row['path'];info=path.lstat()
                if (path.resolve()!=path or not stat.S_ISREG(info.st_mode)or info.st_nlink!=1 or info.st_uid!=os.getuid()
                        or info.st_size!=row['size_bytes']or file_sha(path)!=row['sha256']):raise ValueError()
            revision=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],stderr=subprocess.DEVNULL,text=True).strip()
            dirty=subprocess.check_output(['git','-C',str(source),'status','--porcelain','--untracked-files=all'],stderr=subprocess.DEVNULL,text=True)
            if revision!=NATIVE_SOURCE or dirty.strip():raise ValueError()
        except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError):
            raise MediaError('CHECKPOINT_MISMATCH','WAN story component or upstream source integrity check failed')from None
    def load(self):
        self._gate();self.versions=runtime_versions();return self
    def generate(self,prompt,parameters,output,*,reference_path=None,master_path=None,master_offset_ms=0,scene_plan,cancelled=lambda:False):
        accepted,shots=validate_request(prompt,parameters,scene_plan)
        from . import story_video_spec as spec
        geometry=spec.geometry('video-wan22',{key:value for key,value in accepted.items()if key!='frame_rate'})
        selected_format=geometry['resolution']!='legacy'
        if type(master_offset_ms)is not int or not 0<=master_offset_ms<=120000 or master_path is None and master_offset_ms:
            raise MediaError('INVALID_LIMIT','An allowed master offset requires the selected master audio')
        self._gate()
        if cancelled():raise InterruptedError('WAN story cancelled before native dispatch')
        with tempfile.TemporaryDirectory(prefix='wan-story-',dir=self.root)as temporary:
            folder=Path(temporary);folder.chmod(0o700);request=folder/'native-request.json'
            body={'schema_version':'wan-story-native-v1','model_path':str(value(self.profile,'model_path')),
                  'source_path':str(value(self.profile,'source_path')),'checkpoint_digest':value(self.profile,'checkpoint_digest'),
                  'parameters':accepted,'prompt':prompt,'scene_plan':scene_plan,
                  'output':str(Path(output).absolute()),'work_directory':str(folder),
                  'reference_path':str(Path(reference_path).absolute())if reference_path is not None else None,
                  'master_path':str(Path(master_path).absolute())if master_path is not None else None,
                  'master_offset_ms':master_offset_ms}
            fd=os.open(request,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w')as stream:json.dump(body,stream,separators=(',',':'));stream.flush();os.fsync(stream.fileno())
            started=time.monotonic();self._run(request,cancelled=cancelled)
            if cancelled():raise InterruptedError('WAN story cancelled before native publication')
            if not Path(output).is_file():raise MediaError('ARTIFACT_MISSING','The native WAN story did not produce an output')
            output_geometry={**geometry,'output_geometry_policy':'native-64-grid-center-crop-no-rescale'}if selected_format else{}
            return {**output_geometry,'engine':'native-wan22-ti2v-story','model_id':MODEL_ID,'upstream_revision':REVISION,
                    'checkpoint_digest':value(self.profile,'checkpoint_digest'),'native_source_revision':NATIVE_SOURCE,
                    'synthetic':False,'qualified':False,'width':accepted['width'],'height':accepted['height'],'frame_rate':FPS,
                    'frame_count':accepted['duration_seconds']*FPS,'duration_ms':accepted['duration_seconds']*1000,
                    'num_inference_steps':50,'seed':accepted['seed'],'completion_seconds':time.monotonic()-started,
                    'generated_segments':len(shots),'native_generation_frames':[shot['duration_seconds']*FPS+1 for shot in shots],
                    'output_frames_per_segment':[shot['duration_seconds']*FPS for shot in shots],
                    'continuity_method':'Initial optional user image; subsequent shots use the preceding generated final frame as I2V conditioning.',
                    'reference_geometry_policy':f"Conditioning image fitted to {geometry['native_width']}x{geometry['native_height']} using aspect-preserving Lanczos resizing and a centered crop; the accepted original file remains unchanged.",
                    'composition_method':'New native shots concatenated at 24fps; one terminal grid frame removed per shot. No repeated or interpolated footage.',
                    'video_encoding_policy':'H264 RGB8/yuv420p, CRF20 with 3.5Mbit/s maximum and one-second VBV per shot; exact 24fps frame timestamps.',
                    'model_conditions_on_audio':False,'model_conditions_on_image':reference_path is not None or len(shots)>1,
                    'master_audio_role':'composition-only'if master_path is not None else'absent',
                    'audio_generated':False,'audio_present':master_path is not None,'master_audio_preserved':False,
                    'audio_policy':'Optional accepted PCM WAV excerpt is AAC encoded during composition; native WAN TI2V does not consume audio or generate speech/music.'}
    def _run(self,request,*,cancelled):
        environment={k:v for k,v in os.environ.items()if k in{'PATH','LD_LIBRARY_PATH','CUDA_VISIBLE_DEVICES','NVIDIA_VISIBLE_DEVICES','TULSHE_GPU_PROFILE','TULSHE_STORY_PHYSICAL_DEVICE','TULSHE_STORY_RESOURCE_POOL_ID','TULSHE_MEDIA_GPU_LOCK','TULSHE_RUNTIME_IMAGE_DIGEST','HF_HOME','XDG_CACHE_HOME','TRITON_CACHE_DIR'}}
        environment.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
            WANDB_DISABLED='true',DO_NOT_TRACK='1',TOKENIZERS_PARALLELISM='false',PYTHONDONTWRITEBYTECODE='1',
            PYTHONUNBUFFERED='1',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',OPENBLAS_NUM_THREADS='4',
            USER='tulshe-wan-story',LOGNAME='tulshe-wan-story',TORCHINDUCTOR_CACHE_DIR='/tmp/inductor',
            PYTHONPATH='/app:'+str(value(self.profile,'source_path')))
        command=[str(value(self.profile,'python_path','/opt/wan/bin/python')),'-m','services.workers.media.native.story_wan_worker','--request-file',str(request)]
        process=subprocess.Popen(command,cwd=str(value(self.profile,'source_path')),env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,start_new_session=True)
        diagnostics=[]
        def capture():
            try:
                while True:
                    line=process.stderr.readline(8193)
                    if not line:break
                    if line.startswith(DIAGNOSTIC_PREFIX)and len(line)<=4096 and not diagnostics:
                        try:
                            v=json.loads(line[len(DIAGNOSTIC_PREFIX):])
                            if type(v)is dict and set(v)=={'schema_version','error_class','frames'}and v['schema_version']=='wan-story-native-failure-v1'and re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,79}',v['error_class'])and type(v['frames'])is list and len(v['frames'])<=12:
                                safe=all(type(f)is dict and set(f)=={'file','function','line'}and isinstance(f['file'],str)and re.fullmatch('[A-Za-z0-9_.<>-]{1,120}',f['file'])and isinstance(f['function'],str)and re.fullmatch('[A-Za-z0-9_.<>-]{1,120}',f['function'])and type(f['line'])is int and 1<=f['line']<=10000000 for f in v['frames'])
                                if safe:diagnostics.append(v)
                        except (ValueError,TypeError,KeyError):pass
            finally:process.stderr.close()
        reader=threading.Thread(target=capture,daemon=True);reader.start();started=time.monotonic()
        try:
            while process.poll()is None:
                if cancelled():raise InterruptedError('WAN story cancellation requested')
                if time.monotonic()-started>EXECUTION_SECONDS:raise MediaError('INFERENCE_TIMEOUT','WAN story exceeded its declared execution window')
                time.sleep(.2)
            reader.join(timeout=2)
            if process.returncode:
                if diagnostics:logging.getLogger(__name__).error('WAN story native failure: %s',json.dumps(diagnostics[0],separators=(',',':')))
                raise MediaError('NATIVE_GENERATION_FAILED','The native WAN story process did not complete')
        finally:
            if process.poll()is None:
                try:os.killpg(process.pid,signal.SIGTERM);process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL)
                    try:process.wait(timeout=15)
                    except subprocess.TimeoutExpired:self.cleanup_failed=True
            reader.join(timeout=2)

NativeWanStoryAdapter=NativeWANStoryBinding
