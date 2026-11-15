"""Verify exact staged file hashes before any native model import/load."""
import hashlib,json
from pathlib import Path
from .validation import MediaError
def verify_snapshot(path,model_id,revision,expected_digest=None):
 path=Path(path);m=json.loads((path/'snapshot-manifest.json').read_text())
 digest=hashlib.sha256(json.dumps(m['files'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
 if m['model_id']!=model_id or m['upstream_revision']!=revision or digest!=m['checkpoint_digest'] or (expected_digest and digest!=expected_digest):raise MediaError('CHECKPOINT_MISMATCH','Native snapshot manifest pin mismatch')
 for row in m['files']:
  file=path/row['path']
  if not file.resolve().is_relative_to(path.resolve()) or not file.is_file() or file.stat().st_size!=row['size_bytes']:raise MediaError('CHECKPOINT_MISMATCH','Pinned file is missing or outside snapshot')
  sha=hashlib.sha256()
  with file.open('rb') as stream:
   for data in iter(lambda:stream.read(4*1024*1024),b''):sha.update(data)
  if sha.hexdigest()!=row['sha256']:raise MediaError('CHECKPOINT_MISMATCH','Pinned native file digest mismatch')
 return m

from contextlib import contextmanager
@contextmanager
def gpu_serial(cancelled=lambda:False):
 """A shared private bind-mounted lock serializes heavy cells on one GPU."""
 import fcntl,os,time
 lock_path=os.getenv('TULSHE_MEDIA_GPU_LOCK')
 if not lock_path:
  yield;return # Direct isolated smoke; resident launchers set the shared lock.
 file=Path(lock_path);file.parent.mkdir(parents=True,exist_ok=True)
 with file.open('a') as stream:
  started=time.monotonic()
  while True:
   if cancelled():raise InterruptedError('Native media cancelled while queued for its GPU')
   try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);break
   except BlockingIOError:
    if time.monotonic()-started>300:raise MediaError('GPU_QUEUE_TIMEOUT','Native GPU serial queue deadline expired')
    time.sleep(.05)
  try:yield
  finally:fcntl.flock(stream,fcntl.LOCK_UN)
