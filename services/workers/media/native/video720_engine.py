"""Public user-prompt execution for the frozen audiovisual SR math profile.

No qualifier request, fixture prompt, fixture license, or training use is imported.
Only one serialized chain runs; every model is offloaded and released per attempt.
"""
import gc,hashlib,json,os,re,sys,threading,time,traceback,signal,subprocess,fcntl,secrets
from contextlib import contextmanager
from pathlib import Path
from .video720 import (MODEL,REVISION,BASE_CHECKPOINT,SR_MODEL,SR_REVISION,SR_CHECKPOINT,
    COMPONENT_PINS,CHECKPOINT,CAPABILITY,RELEASE,EXECUTION_SECONDS,MAX_TORCH_BYTES,
    MIN_FREE_BYTES,settings,source_digest,validate_video)
from .validation import MediaError
from .pins import verify_snapshot

def sha(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def require(value,code):
    if not value:raise MediaError(code,'The exact upscaled720 execution guard rejected this attempt.')
class CompatibilityError(MediaError):
    def __init__(self,code,details):
        super().__init__(code,'The pinned SR components are incompatible.');self.details=details


def physical_uuid(properties):
    value = str(properties.uuid)
    value = value if value.startswith('GPU-') else 'GPU-' + value
    require(re.fullmatch(r'GPU-[a-f0-9-]{36}', value), 'PHYSICAL_GPU_UUID_FORMAT')
    return value

def load_sr(folder):
    """Strict CPU state-dict gate; no missing/random or mismatched parameters."""
    import torch
    from diffusers import (Kandinsky6SRPipeline, Kandinsky6SRTransformer3DModel,
                           Kandinsky6SRVAE, Kandinsky6SRLatentUpscalerBank, PiflowScheduler)
    components = {}; information = {}
    for name, klass in [('transformer', Kandinsky6SRTransformer3DModel),
                        ('vae', Kandinsky6SRVAE), ('latent_upscaler', Kandinsky6SRLatentUpscalerBank)]:
        model, detail = klass.from_pretrained(str(Path(folder) / name), torch_dtype=torch.bfloat16,
                                             local_files_only=True, output_loading_info=True)
        problems = {key: detail.get(key, []) for key in ('missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs')}
        if any(problems.values()):
            raise CompatibilityError('SR_COMPONENT_KEYS_' + name.upper(),
                                     {'component': name, 'counts': {k: len(v) for k, v in problems.items()},
                                      'samples': {k: [str(item)[:200] for item in v[:32]] for k, v in problems.items()}})
        information[name] = {'class': klass.__name__, 'loading_info': problems,
                             'parameters': sum(p.numel() for p in model.parameters()),
                             'parameter_bytes': sum(p.numel() * p.element_size() for p in model.parameters()),
                             'effective_config': dict(model.config)}
        components[name] = model
    scheduler = PiflowScheduler.from_pretrained(str(Path(folder) / 'scheduler'), local_files_only=True)
    require(scheduler.config.nfe == 2 and scheduler.config.shift == 3.5, 'SR_SCHEDULER_CHANGED')
    scheduler.set_timesteps(2, device='cpu')
    require(len(scheduler.timesteps) == 2, 'SR_SCHEDULER_EVALUATIONS')
    pipe = Kandinsky6SRPipeline(**components, scheduler=scheduler)
    require(pipe.vae_scale_factor_spatial == 16 and pipe.vae_scale_factor_temporal == 4 and
            tuple(pipe.transformer_tile_sizes) == ((512, 512), (512, 768), (768, 512)), 'SR_GEOMETRY_CHANGED')
    information['scheduler'] = {'class': type(scheduler).__name__, 'evaluations': 2, 'shift': 3.5}
    return pipe, information

def install_compile_guard(torch_module=None, module=None):
    if torch_module is None:
        import torch as torch_module
    if module is None:
        from diffusers.models.transformers import transformer_kandinsky6_sr as module
    torch_module._dynamo.config.suppress_errors = False
    def forbidden():
        raise RuntimeError('SR_DENSE_EAGER_FORBIDDEN')
    module._warn_uncompiled_flex_attention = forbidden

def allocator_configuration(torch_module=None):
    """Bind the separately authorized allocator experiment before CUDA work."""
    require(os.environ.get('PYTORCH_ALLOC_CONF') == 'expandable_segments:True', 'ALLOCATOR_ENV_CHANGED')
    require(not os.environ.get('PYTORCH_CUDA_ALLOC_CONF'), 'AMBIGUOUS_ALLOCATOR_ENV')
    if torch_module is None:
        import torch as torch_module
        import torch._inductor.config
    require(torch_module.cuda.memory.get_allocator_backend() == 'native', 'NATIVE_ALLOCATOR_REQUIRED')
    # FX fullgraph compilation remains enabled; CUDA graph capture is a separate
    # setting and must stay off, as in the original executed image defaults.
    torch_module._inductor.config.triton.cudagraphs = False
    require(torch_module._inductor.config.triton.cudagraphs is False, 'CUDA_GRAPHS_FORBIDDEN')
    return {'environment': os.environ['PYTORCH_ALLOC_CONF'], 'backend': 'native', 'cuda_graphs': False}

def allocator_diagnostics(torch_module=None):
    """No device initialization, tensor operations, addresses or prompt data."""
    torch_module = torch_module or sys.modules.get('torch')
    result = {'environment': os.environ.get('PYTORCH_ALLOC_CONF'), 'cuda_initialized': False}
    if torch_module is None or not torch_module.cuda.is_initialized():
        return result
    result['cuda_initialized'] = True
    try:
        result['backend'] = torch_module.cuda.memory.get_allocator_backend()
        result['cuda_graphs'] = torch_module._inductor.config.triton.cudagraphs
        statistics = torch_module.cuda.memory_stats()
        fields = [name + '.' + suffix for name in ('allocated_bytes.all', 'reserved_bytes.all',
                  'inactive_split_bytes.all', 'active_bytes.all', 'requested_bytes.all')
                  for suffix in ('current', 'peak')] + ['num_alloc_retries', 'num_ooms']
        result['statistics'] = {key: int(statistics[key]) for key in fields if key in statistics}
        snapshot = torch_module.cuda.memory._snapshot()
        settings = snapshot.get('allocator_settings', {})
        result['allocator_settings'] = {key: settings[key] for key in
            ('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments', 'max_split_size', 'garbage_collection_threshold')
            if key in settings}
        result['segment_count'] = len(snapshot.get('segments', []))
        result['expandable_segment_count'] = sum(s.get('is_expandable') is True for s in snapshot.get('segments', []))
    except Exception as error:
        result['diagnostic_error_class'] = type(error).__name__
    return result

def require_effective_allocator(torch_module=None):
    configuration = allocator_configuration(torch_module)
    diagnostics = allocator_diagnostics(torch_module)
    require(diagnostics.get('backend') == 'native' and diagnostics.get('cuda_graphs') is False and
            diagnostics.get('allocator_settings', {}).get('expandable_segments') is True,
            'EXPANDABLE_ALLOCATOR_NOT_EFFECTIVE')
    return {**configuration, 'effective_settings': diagnostics['allocator_settings']}

def frame_signature(array):
    import numpy as np
    value = np.ascontiguousarray(array)
    return {'shape': list(value.shape), 'dtype': str(value.dtype),
            'sha256': hashlib.sha256(memoryview(value).cast('B')).hexdigest()}

def encode_generated_video(frames, audio, sample_rate, path):
    """The pinned encoder requires Torch audio even for NumPy pipeline output."""
    import numpy as np
    import torch
    from diffusers.utils import encode_video
    samples = torch.from_numpy(np.ascontiguousarray(audio)).float()
    if samples.ndim == 1:
        samples = samples[None]
    encode_video(frames, fps=24, output_path=str(path), audio=samples, audio_sample_rate=sample_rate)

def _generate(prompt, path, gpu_uuid, cancelled):
    request = {'prompt': prompt, 'gpu_uuid': gpu_uuid, 'maximum_seconds': 825, 'maximum_torch_bytes': MAX_TORCH_BYTES, 'minimum_live_free_bytes': MIN_FREE_BYTES}
    GPU_PROGRESS = {'generation_chains_started': 0, 'base_evaluations': 0, 'sr_evaluations': 0}
    import gc
    import numpy as np
    import torch
    from PIL import Image
    from diffusers import Kandinsky6TI2VAPipeline

    started = time.monotonic(); telemetry = []; calls = {'base': 0, 'sr': 0}
    def guard(phase):
        
        if cancelled(): raise InterruptedError('Upscaled720 attempt cancelled')
        require(time.monotonic() - started < request['maximum_seconds'], 'CHAIN_DEADLINE')
        free, total = torch.cuda.mem_get_info()
        require(free >= request['minimum_live_free_bytes'], 'DEVICE_HEADROOM')
        require(torch.cuda.memory_reserved() <= request['maximum_torch_bytes'], 'TORCH_CAP_EXCEEDED')
        if len(telemetry) < 512:
            telemetry.append({'phase': phase, 'seconds': time.monotonic() - started,
                              'device_free_bytes': int(free), 'torch_allocated_bytes': torch.cuda.memory_allocated(),
                              'torch_reserved_bytes': torch.cuda.memory_reserved()})
        GPU_PROGRESS.update(phase=phase, seconds=time.monotonic() - started, observations=telemetry)
    def forward_guard(phase):
        def hook(_module, _args):
            guard(phase)
            if phase in calls:
                calls[phase] += 1
                GPU_PROGRESS[phase + '_evaluations'] = calls[phase]
                require(calls[phase] <= (10 if phase == 'base' else 12), 'UNEXPECTED_MODEL_EVALUATIONS')
        return hook

    require(torch.cuda.device_count() == 1, 'ONE_VISIBLE_GPU_REQUIRED')
    props = torch.cuda.get_device_properties(0)
    require(physical_uuid(props).lower() == request['gpu_uuid'].lower() and 'A100' in props.name, 'PHYSICAL_GPU_CHANGED')
    require(torch.cuda.mem_get_info()[0] >= 34 * 1024 ** 3, 'INITIAL_34GIB_HEADROOM_REQUIRED')
    torch.cuda.set_per_process_memory_fraction(request['maximum_torch_bytes'] / props.total_memory, device=0)
    torch.cuda.reset_peak_memory_stats()
    allocation = require_effective_allocator()
    GPU_PROGRESS['allocator_configuration'] = allocation
    guard('before_model_load')
    base = Kandinsky6TI2VAPipeline.from_pretrained('/models/base', torch_dtype=torch.bfloat16, local_files_only=True)
    base.enable_model_cpu_offload(gpu_id=0)
    hooks = [base.transformer.register_forward_pre_hook(forward_guard('base'))]
    for name in ('text_encoder', 'text_encoder_2', 'vocoder'):
        hooks.append(getattr(base, name).register_forward_pre_hook(forward_guard('base_' + name)))
    hooks.append(base.vae.decoder.register_forward_pre_hook(forward_guard('base_decode')))
    def step(_pipe, index, _time, values):
        guard('base_step_' + str(index)); return values
    guard('base_ready')
    GPU_PROGRESS['generation_chains_started'] = 1
    output = base(prompt=request['prompt'], width=768, height=432, num_frames=121, frame_rate=24,
                  num_inference_steps=10, guidance_scale=1.0, sample_audio=True, expand_prompts=False,
                  output_type='np',
                  generator=torch.Generator(device='cuda').manual_seed(42), callback_on_step_end=step)
    frames, audio, sample_rate = output.frames[0], np.ascontiguousarray(output.audio[0]), base.audio_sample_rate
    require(len(frames) == 121 and tuple(frames.shape[1:3]) == (432, 768), 'BASE_GEOMETRY')
    require(np.isfinite(audio).all() and audio.size > 1000 and float(np.square(audio.astype(np.float64)).mean()) > 1e-10, 'BASE_AUDIO')
    source_audio_sha256 = hashlib.sha256(audio.tobytes()).hexdigest()
    base_frame_signature = frame_signature(frames)
    for hook in hooks:
        hook.remove()
    del output, base; gc.collect(); torch.cuda.empty_cache()
    guard('base_offloaded')
    
    sr, loading = load_sr('/models/sr')
    sr.enable_model_cpu_offload(gpu_id=0)
    install_compile_guard(torch)
    torch._inductor.config.max_autotune = True
    sr.transformer.set_attention_backend('flex')
    sr.transformer.compile_repeated_blocks(fullgraph=True)
    compiled_blocks = sum(callable(getattr(block, '_compiled_call_impl', None)) for block in sr.transformer.visual_transformer_blocks)
    require(compiled_blocks == len(sr.transformer.visual_transformer_blocks) == 32, 'SR_BLOCKS_NOT_COMPILED')
    hooks = [sr.transformer.register_forward_pre_hook(forward_guard('sr')),
             sr.vae.encoder.register_forward_pre_hook(forward_guard('sr_encode')),
             sr.vae.decoder.register_forward_pre_hook(forward_guard('sr_decode')),
             sr.latent_upscaler.register_forward_pre_hook(forward_guard('sr_latent_upscale'))]
    guard('sr_ready')
    refined = sr(video=frames, resolution_scale=2, num_inference_steps=2, lq_noise_scale=.7,
                 min_overlap=.2, tiles_batch_size=1, output_type='np',
                 generator=torch.Generator(device='cuda').manual_seed(42)).frames[0]
    require(len(refined) == 121 and tuple(refined.shape[1:3]) == (864, 1536), 'SR_GEOMETRY')
    require(calls == {'base': 10, 'sr': 12}, 'MODEL_EVALUATION_COUNT')
    sr_frame_signature = frame_signature(refined)
    for hook in hooks:
        hook.remove()
    del sr; gc.collect(); torch.cuda.empty_cache(); guard('sr_offloaded')
    final = []
    for frame in refined:
        require(np.isfinite(frame).all(), 'NONFINITE_SR_FRAME')
        image = Image.fromarray((np.clip(frame, 0, 1) * 255).round().astype(np.uint8))
        final.append(image.resize((1280, 720), resample=Image.Resampling.LANCZOS))
    path = Path(path)
    final_frame_signature = frame_signature(np.stack([np.asarray(frame) for frame in final]))
    encode_generated_video(final, audio, sample_rate, path)
    require(1024 <= path.stat().st_size <= 20 * 1024 ** 2, 'OUTPUT_SIZE')
    guard('encoded')
    result = {'state': 'completed', 'generation_chains': 1, 'base_transformer_evaluations': calls['base'],
              'sr_transformer_evaluations': calls['sr'], 'sr_tiles': 6, 'sr_steps_per_tile': 2,
              'base_geometry': [768, 432], 'raw_sr_geometry': [1536, 864], 'final_geometry': [1280, 720],
              'final_resize': 'Pillow Lanczos CPU downsample; no crop', 'native_720_generation': False,
              'audio_source': 'Base-generated samples; pinned encoder duplicates mono to stereo before AAC encoding',
              'source_audio_sha256': source_audio_sha256, 'source_audio_samples': int(audio.size),
              'source_audio_dtype': str(audio.dtype), 'encoder_input_dtype': 'torch.float32',
              'encoder_channel_policy': 'Pinned encoder duplicates mono to stereo; AAC encodes two channels',
              'source_audio_channels': 1 if audio.ndim == 1 else int(audio.shape[0]),
              'source_audio_samples_per_channel': int(audio.shape[-1]),
              'base_frames': base_frame_signature, 'raw_sr_frames': sr_frame_signature,
              'final_720_frames': final_frame_signature, 'compiled_sr_blocks': compiled_blocks,
              'sample_rate': sample_rate, 'frame_count': 121, 'fps': 24,
              'output_sha256': sha(path), 'output_bytes': path.stat().st_size,
              'component_loading': loading, 'observations': telemetry,
              'torch_peak_allocated_bytes': torch.cuda.max_memory_allocated(),
              'torch_peak_reserved_bytes': torch.cuda.max_memory_reserved(),
              'allocator_configuration': allocation,
              'kernel_gpu_seconds': None, 'wall_seconds': time.monotonic() - started}
    return result



@contextmanager
def _device_custody(cancelled,drained):
    """Inherited OFD plus durable owner fence survive parent/container loss.

    Other canonical cells already honor this exact shared fence. This private
    engineering profile conservatively blocks new device admission while active.
    """
    from services.workers.gpu_device import fenced
    path=Path('/shared/gpu4.lock');poison=Path(str(path)+'.poison')
    require(not fenced(path),'GPU_DEVICE_FENCED')
    descriptor=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600);locked=False;marker=None
    try:
        started=time.monotonic()
        while True:
            if cancelled():raise InterruptedError('Cancelled before physical GPU custody')
            require(not fenced(path),'GPU_DEVICE_FENCED')
            try:fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB);locked=True;break
            except BlockingIOError:
                require(time.monotonic()-started<3,'GPU_QUEUE_TIMEOUT');time.sleep(.05)
        require(not fenced(path),'GPU_DEVICE_FENCED')
        marker=json.dumps({'version':1,'error_class':'ActiveVideo720Custody','owner':secrets.token_hex(16),'created_at':time.time()},sort_keys=True).encode()
        fd=os.open(poison,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb')as stream:stream.write(marker);stream.flush();os.fsync(stream.fileno())
        try:yield descriptor
        finally:
            drained()
            require(not poison.is_symlink()and poison.read_bytes()==marker,'DEVICE_CUSTODY_FENCE_CHANGED')
            poison.unlink()
    finally:
        # An unconfirmed child keeps the poison; its inherited description keeps
        # the actual flock until child exit even after the parent's fd is closed.
        if locked:os.close(descriptor)
        else:os.close(descriptor)


def _identity(process):
    require(process.poll()is None,'CHILD_NOT_RUNNING')
    ticks=Path(f'/proc/{process.pid}/stat').read_text().rsplit(')',1)[1].split()[19]
    require(os.getpgid(process.pid)==process.pid,'CHILD_SESSION_CHANGED')
    return {'pid':process.pid,'start_ticks':ticks}


def _signal_owned(process,identity,value):
    if process.poll()is not None:return
    require(_identity(process)==identity,'CHILD_IDENTITY_CHANGED')
    os.killpg(process.pid,value)


class NativeVideo720Generator:
    capability_id=CAPABILITY
    suffix='.mp4'
    def __init__(self,base_path,sr_path,runtime_digest):
        require(str(base_path)=='/models/base'and str(sr_path)=='/models/sr','MODEL_MOUNT_SCOPE')
        self.base_manifest=verify_snapshot(base_path,MODEL,REVISION,BASE_CHECKPOINT)
        self.sr_manifest=verify_snapshot(sr_path,SR_MODEL,SR_REVISION,SR_CHECKPOINT)
        require(re.fullmatch(r'sha256:[a-f0-9]{64}',runtime_digest),'RUNTIME_PIN')
        self.runtime_digest=runtime_digest;self.lock=threading.Lock();self.active=False
    @staticmethod
    def validate(body):
        if body.get('lyrics')or body.get('style'):raise MediaError('UNSUPPORTED_OPTION','This video profile accepts only the user text prompt.')
        return settings(body.get('prompt'),body.get('parameters'))
    def health(self):
        from services.workers.gpu_device import fenced
        blocked=fenced('/shared/gpu4.lock')
        return {'ready':not blocked,'device_fenced':blocked,'capability_id':CAPABILITY,'model_id':MODEL,'upstream_revision':REVISION,
            'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':self.runtime_digest,
            'adapter_digest':source_digest(),'resource_pool_id':'gpu-media','max_execution_seconds':EXECUTION_SECONDS,
            'max_duration_seconds':5,'qualified':False,'native_720_generation':False,
            'component_pins':COMPONENT_PINS,'sr_model_id':SR_MODEL,'sr_revision':SR_REVISION,
            'sr_checkpoint_digest':SR_CHECKPOINT,'resident_model_loads':0,'models_loaded':False,
            'active_child':self.active,'input_training_included':False,'allocator_conf':'expandable_segments:True','cuda_graphs':False}
    def generate_job(self,body,path,*,cancelled):
        self.validate(body)
        from services.workers import gpu_device
        require(os.getenv('TULSHE_MEDIA_GPU_LOCK')=='/shared/gpu4.lock','DEVICE_LOCK_SCOPE')
        uuid=os.getenv('TULSHE_VIDEO_720_GPU_UUID','')
        require(re.fullmatch(r'GPU-[a-f0-9-]{36}',uuid),'PHYSICAL_GPU_IDENTITY_REQUIRED')
        require('torch'not in sys.modules,'PARENT_TORCH_FORBIDDEN')
        if not self.lock.acquire(blocking=False):raise MediaError('GPU_BUSY','Another upscaled720 attempt is active.')
        self.active=True;process=None;identity=None;child_result={};reaped=False;forced=False;sent=False;started=time.monotonic()
        try:
            path=Path(path);raw=path.parent/('raw-'+path.stem);raw.mkdir(mode=0o700,exist_ok=False)
            output=raw/'output.mp4';receipt=raw/'result.json';cancel_file=raw/'cancel'
            envelope={'body':body,'gpu_uuid':uuid,'adapter_digest':source_digest(),'runtime_image_digest':self.runtime_digest}
            payload=json.dumps(envelope,sort_keys=True,separators=(',',':')).encode();require(len(payload)<=16000,'CHILD_INPUT_BOUND')
            scope=hashlib.sha256(payload).hexdigest()
        except BaseException:
            self.active=False;self.lock.release();raise
        def drained():
            require(reaped and child_result.get('scope_sha256')==scope and child_result.get('adapter_digest')==source_digest()and
                child_result.get('cuda_synchronized_before_exit')is True,'CHILD_CUDA_DRAIN_UNCONFIRMED')
        try:
            with _device_custody(cancelled,drained)as device_descriptor:
                try:
                    if cancelled():raise InterruptedError('Cancelled before native video dispatch')
                    process=subprocess.Popen([sys.executable,'-m','services.workers.media.native.video720_engine','--child',
                        '--output',str(output),'--result',str(receipt)],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                        start_new_session=True,close_fds=True,pass_fds=(device_descriptor,),
                        env={**os.environ,'TULSHE_VIDEO_720_LOCK_FD':str(device_descriptor)})
                    identity=_identity(process)
                    process.stdin.write(payload);process.stdin.close()
                    while process.poll()is None:
                        elapsed=time.monotonic()-started
                        if not sent and(cancelled()or elapsed>=825):
                            cancel_file.touch()
                            if(raw/'ready').is_file()or elapsed>=825:
                                sent=True;_signal_owned(process,identity,signal.SIGINT)
                        if elapsed>=850:
                            forced=True;_signal_owned(process,identity,signal.SIGKILL);break
                        time.sleep(.1)
                    process.wait(timeout=10);reaped=True
                finally:
                    if process is not None and process.poll()is None:
                        forced=True
                        try:_signal_owned(process,identity,signal.SIGKILL)
                        finally:
                            try:process.wait(timeout=10);reaped=True
                            except subprocess.TimeoutExpired:pass
                    if receipt.is_file()and not receipt.is_symlink()and receipt.stat().st_size<=262144:
                        try:child_result=json.loads(receipt.read_text())
                        except(ValueError,OSError):pass
                    # No child was launched, hence this scope performed no CUDA.
                    if process is None:
                        reaped=True;child_result={'scope_sha256':scope,'adapter_digest':source_digest(),'cuda_synchronized_before_exit':True}
                drained()
                if cancelled()or child_result.get('state')=='cancelled':raise InterruptedError('Native video generation cancelled')
                require(not forced and process is not None and process.returncode==0 and child_result.get('state')=='completed','NATIVE_GENERATION_FAILED')
                metadata=child_result.get('metadata');require(isinstance(metadata,dict),'CHILD_METADATA_MISSING')
                checked=validate_video(output,expected=metadata)
                if cancelled():raise InterruptedError('Cancelled before video quarantine')
                output.replace(path)
                metadata.update(checked,child_execution={'pid':identity['pid'],'start_ticks':identity['start_ticks'],
                    'reaped':True,'cuda_synchronized_before_exit':True,'forced':False,'wall_seconds':time.monotonic()-started},
                    cuda_synchronized_before_release=True)
                return metadata
        finally:
            self.active=False;self.lock.release()


def _child(output,receipt):
    from services.workers.isolated_entrypoint import THREAD_ENV
    os.environ.update(THREAD_ENV)
    require(output.parent==receipt.parent and re.fullmatch(r'raw-[a-f0-9]{64}',output.parent.name)and
        output.name=='output.mp4'and receipt.name=='result.json'and output.parent.parent==Path('/runtime/attempts'),'CHILD_PATH_SCOPE')
    descriptor=int(os.environ['TULSHE_VIDEO_720_LOCK_FD'])
    require(Path(f'/proc/self/fd/{descriptor}').resolve()==Path('/shared/gpu4.lock'),'INHERITED_DEVICE_LOCK_REQUIRED')
    fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
    require(Path('/shared/gpu4.lock.poison').is_file(),'DURABLE_DEVICE_CUSTODY_REQUIRED')
    raw=sys.stdin.buffer.read(16001);require(len(raw)<=16000,'CHILD_INPUT_BOUND');body=json.loads(raw)
    require(isinstance(body,dict)and set(body)=={'body','gpu_uuid','adapter_digest','runtime_image_digest'},'CHILD_REQUEST_FIELDS')
    scope=hashlib.sha256(raw).hexdigest();request=body['body'];settings(request.get('prompt'),request.get('parameters'))
    require(body['adapter_digest']==source_digest()and request.get('adapter_digest')==source_digest(),'CHILD_ADAPTER_CHANGED')
    require(request.get('model_id')==MODEL and request.get('release_id')==RELEASE and request.get('checkpoint_digest')==CHECKPOINT and
        request.get('runtime_image_digest')==body['runtime_image_digest'],'CHILD_RELEASE_CHANGED')
    result={'scope_sha256':scope,'adapter_digest':source_digest(),'state':'failed','cuda_synchronized_before_exit':False}
    (output.parent/'ready').write_text(scope)
    cuda_entered=False
    try:
        if(output.parent/'cancel').exists():raise InterruptedError('Cancelled before CUDA initialization')
        import torch
        torch.set_num_threads(4);torch.set_num_interop_threads(1)
        cuda_entered=True
        generated=_generate(request['prompt'],output,body['gpu_uuid'],lambda:(output.parent/'cancel').exists())
        checked=validate_video(output)
        result.update(state='completed',metadata={**generated,**checked,'schema_version':'1.0.0','model_id':MODEL,'upstream_revision':REVISION,
            'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':body['runtime_image_digest'],
            'adapter_digest':source_digest(),'capability_id':CAPABILITY,'component_pins':COMPONENT_PINS,
            'duration_limit_seconds':5,'num_inference_steps':10,'sr_evaluations':12,'sr_tiles':6,'sr_steps_per_tile':2,
            'seed':42,'environment_profile':'gpu-staging','engine':'diffusers-kandinsky6-native-sr','synthetic':False,
            'qualified':False,'native_720_generation':False,'input_training_included':False,
            'license':'MIT model components; user prompt retains its own rights; no training inclusion',
            'allocator_diagnostics':allocator_diagnostics(),'completion_seconds':generated['wall_seconds']})
    except BaseException as error:
        result.update(state='cancelled'if isinstance(error,(InterruptedError,KeyboardInterrupt))else'failed',
            error_class=type(error).__name__,error_code=getattr(error,'code','NATIVE_GENERATION_FAILED'))
        if cuda_entered:
            try:result['allocator_diagnostics']=allocator_diagnostics()
            except Exception as diagnostic:result['allocator_diagnostic_error']=type(diagnostic).__name__
        traceback.clear_frames(error.__traceback__);output.unlink(missing_ok=True)
    finally:
        gc.collect()
        try:
            if cuda_entered and torch.cuda.is_initialized():torch.cuda.empty_cache();torch.cuda.synchronize()
            result['cuda_synchronized_before_exit']=True
        except BaseException:result['cuda_synchronized_before_exit']=False
        receipt.write_text(json.dumps(result,default=str));receipt.chmod(0o600)
    return result['cuda_synchronized_before_exit']


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--child',action='store_true',required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--result',type=Path,required=True)
    args=parser.parse_args();sys.exit(0 if _child(args.output,args.result)else 1)
