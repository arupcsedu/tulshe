"""CPU-only inherited-lock and persistent-fence mechanics; no CUDA calls."""
import fcntl,os,signal,subprocess,sys
from pathlib import Path
import pytest
from . import custody
from .profiles import NativeError

UUID='GPU-12345678-1234-1234-1234-123456789abc'
@pytest.mark.parametrize(('profile','path'),[('qwen35-9b-lora','/shared/gpu0.lock'),('ace15-turbo-lora','/shared/gpu4.lock'),('flux2-klein4b-lora','/shared/gpu0.lock')])
def test_only_exact_physical_profile_lock_and_uuid_are_accepted(profile,path):
 assert custody.configuration(profile,{'TULSHE_NATIVE_GPU_LOCK':path,'TULSHE_NATIVE_GPU_UUID':UUID})['path']==path
 for invalid in ['/shared/gpu1.lock','/shared/gpu2.lock','/tmp/gpu0.lock','']:
  with pytest.raises(NativeError):custody.configuration(profile,{'TULSHE_NATIVE_GPU_LOCK':invalid,'TULSHE_NATIVE_GPU_UUID':UUID})
 with pytest.raises(NativeError):custody.configuration(profile,{'TULSHE_NATIVE_GPU_LOCK':path,'TULSHE_NATIVE_GPU_UUID':'GPU-unknown'})

def test_unconfirmed_drain_and_replaced_owner_marker_keep_device_fenced(tmp_path):
 path=tmp_path/'gpu4.lock'
 with pytest.raises(NativeError):
  with custody.owned_lock(path,lambda:False):assert custody.fenced(path)
 assert custody.fenced(path)
 with pytest.raises(NativeError):
  with custody.owned_lock(path,lambda:True):raise AssertionError('Fenced device must not enter')
 Path(str(path)+'.poison').unlink()
 with pytest.raises(NativeError):
  with custody.owned_lock(path,lambda:True):Path(str(path)+'.poison').write_text('replaced ownership')
 assert custody.fenced(path)

def test_known_reaped_and_drained_scope_clears_only_its_own_fence(tmp_path):
 path=tmp_path/'gpu0.lock'
 with custody.owned_lock(path,lambda:True)as(fd,marker):
  assert os.fstat(fd).st_ino==path.stat().st_ino and Path(str(path)+'.poison').read_bytes()==marker
 assert not custody.fenced(path)

def test_inherited_descriptor_retains_mutex_after_parent_description_is_closed(tmp_path):
 path=tmp_path/'gpu4.lock';fd=os.open(path,os.O_CREAT|os.O_RDWR,0o600);fcntl.flock(fd,fcntl.LOCK_EX)
 child=subprocess.Popen([sys.executable,'-B','-c','import sys;sys.stdin.buffer.read(1)'],stdin=subprocess.PIPE,pass_fds=(fd,),start_new_session=True)
 owner=custody.identity(child);os.close(fd);probe=os.open(path,os.O_RDWR)
 try:
  with pytest.raises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
  child.stdin.write(b'x');child.stdin.close();child.wait(timeout=3)
  assert owner['pid']==child.pid and owner['start_ticks'].isdigit()
  fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
 finally:
  os.close(probe)
  if child.poll()is None:custody.signal_owned(child,owner,signal.SIGKILL);child.wait(timeout=3)
