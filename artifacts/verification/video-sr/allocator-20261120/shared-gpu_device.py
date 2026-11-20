"""Cross-process device exclusion, CUDA drain and persistent fault fencing."""
from contextlib import contextmanager
from pathlib import Path
import fcntl,json,os,sys,time
_HELD_FAULT_LOCKS=[]

def fenced(lock_path):
    if not lock_path:return False
    path=Path(str(lock_path)+'.poison')
    return path.exists() or path.is_symlink()
def synchronize_loaded_cuda():
    torch=sys.modules.get('torch')
    if torch is not None and torch.cuda.is_initialized():torch.cuda.synchronize()

@contextmanager
def serial(lock_path,*,cancelled=lambda:False,synchronize=None,timeout=300):
    sync=synchronize or synchronize_loaded_cuda
    if not lock_path:
        try:yield
        finally:sync()
        return
    path=Path(lock_path);path.parent.mkdir(parents=True,exist_ok=True)
    if fenced(path):raise RuntimeError('GPU_DEVICE_FENCED')
    descriptor=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    stream=os.fdopen(descriptor,'a');locked=False;release=True
    try:
        started=time.monotonic()
        while True:
            if cancelled():raise InterruptedError('Work cancelled while waiting for its physical GPU')
            if fenced(path):raise RuntimeError('GPU_DEVICE_FENCED')
            try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);locked=True;break
            except BlockingIOError:
                if time.monotonic()-started>timeout:raise TimeoutError('Physical GPU queue deadline expired')
                time.sleep(.05)
        if fenced(path):raise RuntimeError('GPU_DEVICE_FENCED')
        try:yield
        finally:
            try:sync()
            except BaseException as error:
                try:
                    poison=Path(str(path)+'.poison')
                    fd=os.open(poison,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                    with os.fdopen(fd,'w') as output:
                        json.dump({'version':1,'error_class':type(error).__name__,'created_at':time.time()},output);output.flush();os.fsync(output.fileno())
                except FileExistsError:pass
                except BaseException:
                    # If the filesystem cannot persist a fence, retain the
                    # actual descriptor/lock until this cell is reset.
                    release=False;_HELD_FAULT_LOCKS.append(stream)
                raise RuntimeError('GPU_DEVICE_FENCED') from error
    finally:
        if release:
            if locked:fcntl.flock(stream,fcntl.LOCK_UN)
            stream.close()
