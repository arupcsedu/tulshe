"""One accepted LTX native process; exact CPU limits, A100 gate and final drain."""
import gc,json,os,re,runpy,sys,traceback
from pathlib import Path
from .conditioned_ltx import DIAGNOSTIC_PREFIX,native_package_check,placement_environment,validate_diagnostic
from .conditioned_native_runtime import configure_cpu_threads
from .validation import MediaError

def safe_diagnostic(error):
    def name(value,fallback):
        value=str(value)
        return value if re.fullmatch(r'[A-Za-z0-9_.<>-]{1,120}',value)else fallback
    frames=[{'file':name(Path(frame.filename).name,'native.py'),'function':name(frame.name,'native'),
             'line':min(10000000,max(1,frame.lineno))}for frame in traceback.extract_tb(error.__traceback__,limit=16)]
    klass=type(error).__name__
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}',klass):klass='NativeError'
    value={'schema_version':'ltx-native-failure-v1','error_class':klass,'frames':frames}
    # Bound even unusually long trusted function/file names without exposing
    # any exception message, traceback source line, absolute path or locals.
    while frames and validate_diagnostic(value)is None:frames.pop(0)
    return value

def run():
    placement_environment();configure_cpu_threads();native_package_check()
    import torch
    if (not torch.cuda.is_available()or torch.cuda.device_count()!=1
            or torch.cuda.get_device_capability(0)!=(8,0)or 'A100'not in torch.cuda.get_device_name(0)):
        raise MediaError('GPU_PROFILE_MISMATCH','LTX requires one namespace-visible A100 at logical0, assigned to physical4')
    try:runpy.run_module('ltx_pipelines.a2vid_two_stage',run_name='__main__')
    finally:
        gc.collect()
        if torch.cuda.is_initialized():torch.cuda.synchronize();torch.cuda.empty_cache();torch.cuda.synchronize()

def main():
    # Reserve an inherited stderr duplicate for our closed diagnostic only.
    # Native Python/C-extension logs go to /dev/null, so a prompt containing
    # our prefix cannot forge a diagnostic through ordinary upstream logging.
    safe_fd=os.dup(2)
    try:
        with open(os.devnull,'wb')as discard:os.dup2(discard.fileno(),2)
        try:run();return 0
        except BaseException as error:
            os.write(safe_fd,b'\n'+DIAGNOSTIC_PREFIX+json.dumps(safe_diagnostic(error),separators=(',',':')).encode()+b'\n')
            return 1
    finally:os.close(safe_fd)

if __name__=='__main__':raise SystemExit(main())
