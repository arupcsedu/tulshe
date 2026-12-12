"""Exact offline BF16 LTX2.5 audio-driven binding, separate from old closures."""
from importlib import import_module
from importlib.metadata import version
from pathlib import Path
import json,logging,os,re,signal,subprocess,sys,threading,time
from . import conditioned_ltx_profile as spec
from .conditioned import NativeConditionedAdapter
from .validation import MediaError

PACKAGES={'torch':'2.10.0+cu130','torchvision':'0.25.0+cu130','torchaudio':'2.10.0+cu130',
          'triton':'3.6.0','numpy':'2.2.6','scipy':'1.15.3','safetensors':'0.8.0',
          'transformers':'5.14.1','tokenizers':'0.22.2','huggingface-hub':'1.33.0',
          'Pillow':'12.2.0','av':'16.1.0','accelerate':'1.13.0','einops':'0.8.2',
          'colour-science':'0.4.6','OpenImageIO':'3.0.6.1','cloudpickle':'3.1.2'}
DIAGNOSTIC_PREFIX=b'TULSHE_LTX_DIAGNOSTIC='

def validate_diagnostic(value):
    """Only bounded code identities, never exception messages/locals/source text."""
    if type(value)is not dict or set(value)!={'schema_version','error_class','frames'}or value['schema_version']!='ltx-native-failure-v1':return None
    if not isinstance(value['error_class'],str)or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}',value['error_class']):return None
    if not isinstance(value['frames'],list)or len(value['frames'])>16:return None
    for frame in value['frames']:
        if type(frame)is not dict or set(frame)!={'file','function','line'}:return None
        if not isinstance(frame['file'],str)or not re.fullmatch(r'[A-Za-z0-9_.<>-]{1,120}',frame['file']):return None
        if not isinstance(frame['function'],str)or not re.fullmatch(r'[A-Za-z0-9_.<>-]{1,120}',frame['function']):return None
        if type(frame['line'])is not int or not 1<=frame['line']<=10000000:return None
    if len(json.dumps(value,separators=(',',':')).encode())>4096:return None
    return value

def runtime_versions():
    values={name:version(name)for name in PACKAGES}
    if sys.version_info[:2]!=(3,12)or values!=PACKAGES:
        raise MediaError('RUNTIME_MISMATCH','LTX requires its exact isolated CP312 BF16 package stack')
    return {'python':sys.version.split()[0],**values}

def native_package_check():
    """CPU import checks only; this must never instantiate or run a model."""
    versions=runtime_versions()
    import_module('ltx_pipelines.a2vid_two_stage')
    return versions

def placement_environment():
    expected={'TULSHE_GPU_PROFILE':'two-a100','TULSHE_LTX_PHYSICAL_DEVICE':'4',
              'CUDA_VISIBLE_DEVICES':'0',
              'TULSHE_CONDITIONED_RESOURCE_POOL_ID':spec.RESOURCE_POOL_ID,
              'TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock',
              'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}
    # CDI may normalize this variable to 'void' after the controller's exact
    # DeviceRequests4 attestation. It is not physical-device evidence itself;
    # the fixed controller assignment and worker's one-A100 CUDA gate remain.
    visible=os.getenv('NVIDIA_VISIBLE_DEVICES')
    if visible not in {'4','void'}or any(os.getenv(key)!=value for key,value in expected.items()):
        raise MediaError('GPU_PROFILE_MISMATCH','LTX requires its explicitly assigned physical A1004 namespace and lock')
    return {**expected,'NVIDIA_VISIBLE_DEVICES':visible}

class NativeLTXAdapter(NativeConditionedAdapter):
    def __init__(self,profile,*,asset_root,runner=None):
        if profile.target!=spec.TARGET:raise MediaError('UNSUPPORTED_PROFILE','LTX adapter serves only its exact audio-driven profile')
        self.cleanup_failed=False;self._injected_runner=runner
        super().__init__(profile,asset_root=asset_root,runner=self._run)
    def _gate(self):
        if self.profile.checkpoint_digest!=spec.CHECKPOINT_DIGEST or self.profile.component_files!=spec.COMPONENT_FILES:
            raise MediaError('CHECKPOINT_MISMATCH','LTX requires all six exact component roles and checkpoint pins')
        import json
        try:manifest=json.loads((self.profile.model_path/'snapshot-manifest.json').read_text())
        except (OSError,ValueError):raise MediaError('CHECKPOINT_MISMATCH','The approved six-file LTX manifest is unavailable')from None
        if manifest!=spec.snapshot_manifest():raise MediaError('CHECKPOINT_MISMATCH','LTX manifest differs from its approved exact files')
        super()._gate()
    def load(self):
        self._gate();self.versions=native_package_check()
        return self
    def command(self,prompt,audio,image,output,seed):
        if image is not None:raise MediaError('UNSUPPORTED_CONDITIONING','This LTX profile accepts audio, not image conditioning')
        command=[self.profile.python_path,'-m','services.workers.media.native.conditioned_ltx_worker']
        for key,flag in [('transformer','--transformer-path'),('text_encoder','--text-encoder-path'),
                         ('video_vae','--video-vae-path'),('audio_vae','--audio-vae-path'),
                         ('spatial_upsampler','--spatial-upsampler-path'),('distilled_lora','--distilled-lora')]:
            command.extend([flag,self._component(key)])
        return command+['--prompt',prompt,'--audio-path',str(audio),'--audio-start-time','0',
                        '--num-frames',str(spec.FRAME_COUNT),'--width',str(spec.WIDTH),'--height',str(spec.HEIGHT),
                        '--frame-rate',str(spec.FRAME_RATE),'--num-inference-steps',str(spec.INFERENCE_STEPS),
                        '--seed',str(seed),'--offload','cpu','--max-batch-size','1',
                        '--diffvae-optimization','chunked_eager','--output-path',str(output)]
    def _run(self,command,*,cwd,cancelled,timeout_seconds):
        # The unchanged generic adapter supplies its historical600s default.
        # Only this trusted target's immutable3000s release envelope is used.
        if self._injected_runner is not None:
            return self._injected_runner(command,cwd=cwd,cancelled=cancelled,timeout_seconds=spec.MAX_EXECUTION_SECONDS)
        placement_environment()
        environment={key:value for key,value in os.environ.items()if key in{
            'PATH','LD_LIBRARY_PATH','CUDA_VISIBLE_DEVICES','NVIDIA_VISIBLE_DEVICES',
            'TULSHE_RUNTIME_IMAGE_DIGEST','HF_HOME','XDG_CACHE_HOME','TRITON_CACHE_DIR',
            'FLASHINFER_WORKSPACE_BASE','TULSHE_GPU_PROFILE','TULSHE_LTX_PHYSICAL_DEVICE',
            'TULSHE_MEDIA_GPU_LOCK','TULSHE_CONDITIONED_RESOURCE_POOL_ID'}}
        environment.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
            WANDB_DISABLED='true',DO_NOT_TRACK='1',TOKENIZERS_PARALLELISM='false',
            PYTHONDONTWRITEBYTECODE='1',PYTHONUNBUFFERED='1',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',
            OPENBLAS_NUM_THREADS='4',NUMEXPR_NUM_THREADS='4',TULSHE_TORCH_NUM_THREADS='4',
            TULSHE_TORCH_INTEROP_THREADS='2',USER='tulshe-ltx25',LOGNAME='tulshe-ltx25',TORCHINDUCTOR_CACHE_DIR='/tmp/inductor',
            PYTHONPATH=os.pathsep.join(['/app',str(cwd),str(Path(cwd)/'packages/ltx-core/src'),str(Path(cwd)/'packages/ltx-pipelines/src')]))
        if cancelled():raise InterruptedError('LTX cancelled before native process dispatch')
        process=subprocess.Popen(command,cwd=cwd,env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,start_new_session=True)
        diagnostics=[]
        def read_diagnostics():
            # Native logs can contain prompts. Discard all ordinary output and
            # retain only one exact closed code-location record, capped at4KiB.
            try:
                while True:
                    line=process.stderr.readline(8193)
                    if not line:break
                    if len(line)>8192 or not line.startswith(DIAGNOSTIC_PREFIX):continue
                    try:value=validate_diagnostic(json.loads(line[len(DIAGNOSTIC_PREFIX):]))
                    except (ValueError,UnicodeError,TypeError):continue
                    if value is not None:diagnostics[:]=[value]
            except (OSError,ValueError,AttributeError):pass
        reader=threading.Thread(target=read_diagnostics,daemon=True);reader.start()
        started=time.monotonic()
        try:
            while process.poll()is None:
                if cancelled():raise InterruptedError('LTX native generation cancelled')
                if time.monotonic()-started>spec.MAX_EXECUTION_SECONDS:
                    raise MediaError('INFERENCE_TIMEOUT','LTX exceeded its accepted native execution envelope')
                time.sleep(.025)
            if process.returncode:
                reader.join(timeout=2)
                if diagnostics:logging.getLogger(__name__).error('LTX native diagnostic %s',json.dumps(diagnostics[-1],separators=(',',':')))
                else:logging.getLogger(__name__).error('LTX native process failed with exit code %s',process.returncode)
                raise MediaError('NATIVE_FAILURE','LTX native audio-driven generation failed; no inference retry or substitution')
        finally:
            if process.poll()is None:
                try:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=10)
                except BaseException:self.cleanup_failed=True;raise
            reader.join(timeout=2)
            if process.stderr is not None:process.stderr.close()
    def generate(self,*args,**kwargs):
        value=super().generate(*args,**kwargs)
        value.update(model_conditions_on_audio=True,native_audio_policy='The accepted five-second master excerpt conditions the native LTX audio VAE and denoising pipeline. Output audio is not asserted to be byte-identical or lip-sync qualified.',
                     native_source_revision=spec.NATIVE_SOURCE_REVISION)
        return value
