"""Inherited GPU4 custody, exact child identity and durable fail-closed fence."""
import fcntl,json,os,secrets,signal,time
from pathlib import Path
from contextlib import contextmanager
from .maya import need as require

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
        marker=json.dumps({'version':1,'error_class':'ActiveMayaBengaliCustody','owner':secrets.token_hex(16),'created_at':time.time()},sort_keys=True).encode()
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
