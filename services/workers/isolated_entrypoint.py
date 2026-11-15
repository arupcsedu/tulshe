"""Source-only resident bootstrap: file credentials, bounded threads and device custody.

Media core files remain byte-identical. The wrapper installs the shared device
boundary before importing them, holds it across initialization, and releases it
only after CUDA drains immediately before the private HTTP server starts.
"""
import argparse,contextlib,io,os,runpy,sys,threading
from pathlib import Path
from . import gpu_device

MODULES={'media':'services.workers.media.native.server','conditioned':'services.workers.media.native.conditioned_server','vllm':'vllm.entrypoints.openai.api_server','sglang':'sglang.launch_server','tokenizer':'services.workers.text_tokenizer'}
_INITIALIZING=threading.local()
THREAD_ENV={'OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'1','BLIS_NUM_THREADS':'1','VECLIB_MAXIMUM_THREADS':'1','NUMEXPR_NUM_THREADS':'4','NUMBA_NUM_THREADS':'4','MAX_JOBS':'2','TOKENIZERS_PARALLELISM':'false'}

class BootstrapError(RuntimeError):pass

def private_token(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode&0o077 or path.stat().st_size>4096:raise BootstrapError('PRIVATE_CELL_TOKEN_REQUIRED')
    value=path.read_text().strip()
    if not 32<=len(value)<=4096:raise BootstrapError('PRIVATE_CELL_TOKEN_REQUIRED')
    return value

class Redacted(io.TextIOBase):
    def __init__(self,stream,secret):self.stream=stream;self.secret=secret
    def write(self,value):return self.stream.write(value.replace(self.secret,'[REDACTED]'))
    def flush(self):return self.stream.flush()
    @property
    def encoding(self):return self.stream.encoding
    def isatty(self):return False

def install_media_serialization():
    """Patch before profile import; never change its signed source files."""
    from .media.native import pins
    @contextlib.contextmanager
    def serialized(cancelled=lambda:False):
        path=os.getenv('TULSHE_MEDIA_GPU_LOCK')
        if not path or not Path(path).is_absolute():raise BootstrapError('EXPLICIT_DEVICE_LOCK_REQUIRED')
        if getattr(_INITIALIZING,'path',None)==path:
            if cancelled():raise InterruptedError('Cancelled during private cell initialization')
            if gpu_device.fenced(path):raise BootstrapError('GPU_DEVICE_FENCED')
            yield
        else:
            with gpu_device.serial(path,cancelled=cancelled):yield
    pins.gpu_serial=serialized

def thread_bounds(torch_module=None):
    for key,value in THREAD_ENV.items():os.environ[key]=value
    if torch_module is None:
        import torch as torch_module
    torch_module.set_num_threads(4)
    torch_module.set_num_interop_threads(1)

def fence_health(app,path):
    generator=app.state.store.generator;original=generator.health
    def health():
        value=dict(original());blocked=gpu_device.fenced(path)
        return {**value,'ready':value.get('ready') is True and not blocked,'device_fenced':blocked}
    generator.health=health

def run(target,flags,*,invoke=runpy.run_module,uvicorn_module=None,torch_module=None):
    if target not in MODULES or any(value=='--api-key' or value.startswith('--api-key=') for value in flags):raise BootstrapError('FIXED_PRIVATE_PROFILE_REQUIRED')
    token_path=os.environ.get('TULSHE_CELL_TOKEN_FILE','/run/cell.token');secret=private_token(token_path)
    for key,value in THREAD_ENV.items():os.environ[key]=value
    if target in {'media','conditioned'}:
        lock=os.getenv('TULSHE_MEDIA_GPU_LOCK')
        if not lock or not Path(lock).is_absolute():raise BootstrapError('EXPLICIT_DEVICE_LOCK_REQUIRED')
        if os.getenv('TULSHE_DECODE_MODE')!='broker':raise BootstrapError('PRIVATE_DECODE_BROKER_REQUIRED')
        from services.asset_processing.client import readiness
        if readiness().get('ready') is not True:raise BootstrapError('PRIVATE_DECODE_BROKER_UNAVAILABLE')
        install_media_serialization()
    else:lock=os.getenv('TULSHE_DEVICE_LOCK') if target!='tokenizer' else None
    if target!='tokenizer' and (not lock or not Path(lock).is_absolute()):raise BootstrapError('EXPLICIT_DEVICE_LOCK_REQUIRED')
    if lock and gpu_device.fenced(lock):raise BootstrapError('GPU_DEVICE_FENCED')
    for key in ['TULSHE_MEDIA_TOKEN_FILE','TULSHE_CONDITIONED_TOKEN_FILE','TULSHE_ENGINE_TOKEN_FILE','TULSHE_TOKENIZER_TOKEN_FILE']:os.environ[key]=token_path
    module=MODULES[target];args=[module,*flags]
    if target in {'vllm','sglang'}:args+=['--api-key',secret]
    previous_argv=sys.argv;previous_stdout=sys.stdout;previous_stderr=sys.stderr
    stack=contextlib.ExitStack();original_run=None
    try:
        sys.argv=args;sys.stdout=Redacted(previous_stdout,secret);sys.stderr=Redacted(previous_stderr,secret)
        if lock:stack.enter_context(gpu_device.serial(lock))
        if target!='tokenizer':thread_bounds(torch_module)
        if target in {'media','conditioned'}:
            if uvicorn_module is None:import uvicorn as uvicorn_module
            original_run=uvicorn_module.run;_INITIALIZING.path=lock
            def serve(app,*args,**kwargs):
                _INITIALIZING.path=None;stack.close();fence_health(app,lock)
                uvicorn_module.run=original_run
                return original_run(app,*args,**kwargs)
            uvicorn_module.run=serve
        # Canonical text engines own their exclusive physical device for their
        # whole lifetime. Their CPU tokenizer companion receives no GPU lock.
        return invoke(module,run_name='__main__')
    finally:
        _INITIALIZING.path=None
        if original_run is not None:uvicorn_module.run=original_run
        try:stack.close()
        finally:sys.argv=previous_argv;sys.stdout=previous_stdout;sys.stderr=previous_stderr

def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--target',choices=list(MODULES),required=True);args,flags=parser.parse_known_args(argv)
    if flags[:1]==['--']:flags=flags[1:]
    run(args.target,flags)
if __name__=='__main__':main()
