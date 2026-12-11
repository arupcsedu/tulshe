"""CPU-only custody tests. Execute only an inspected HOST libcrypto substitute.

The authenticated target-image libcrypto is never loaded or executed here.
No GPU, Python model module, service, database or shared deployment path is used.
"""
import ctypes,errno,fcntl,hashlib,os,random,re,stat,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
class InputCustodyTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory(prefix='tulshe-input-cpu-');cls.library=Path(cls.temp.name)/'libinput_cpu.so'
  cls.hostcrypto=Path('/usr/lib/x86_64-linux-gnu/libcrypto.so.3').resolve(strict=True)
  host_dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.hostcrypto)],check=True,capture_output=True,text=True,timeout=5).stdout
  if set(re.findall(r'\(NEEDED\).*\[([^]]+)\]',host_dynamic))!={'libc.so.6'}:raise AssertionError('HOST_CRYPTO_NON_CPU_DEPENDENCY')
  command=['/usr/bin/gcc','-std=c11','-O2','-Wall','-Wextra','-Werror','-fPIC','-shared','-DREQUEST_INPUT_CPU_TEST',str(HERE/'input_custody.c'),str(cls.hostcrypto),'-Wl,-z,defs','-o',str(cls.library)]
  result=subprocess.run(command,capture_output=True,text=True,timeout=30)
  if result.returncode:raise AssertionError(result.stderr[:8000])
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.library)],check=True,capture_output=True,text=True,timeout=5).stdout
  if set(re.findall(r'\(NEEDED\).*\[([^]]+)\]',dynamic))!={'libcrypto.so.3','libc.so.6'}:raise AssertionError('CPU_ONLY_TEST_LIBRARY_CLOSURE_REQUIRED')
  cls.host_handle=ctypes.CDLL(str(cls.hostcrypto));cls.lib=ctypes.CDLL(str(cls.library))
  cls.lib.request_input_seal_v1.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_uint64)];cls.lib.request_input_seal_v1.restype=ctypes.c_int
  cls.lib.request_file_pin_v1.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint64,ctypes.c_int];cls.lib.request_file_pin_v1.restype=ctypes.c_int
  cls.lib.request_gpu0_lock_v1.argtypes=[ctypes.c_char_p,ctypes.POINTER(ctypes.c_int)];cls.lib.request_gpu0_lock_v1.restype=ctypes.c_int
  cls.lib.request_input_test_paths_v1.argtypes=[ctypes.c_char_p,ctypes.c_char_p];cls.lib.request_input_test_paths_v1.restype=ctypes.c_int
  cls.lib.request_input_test_hash_hook_v1.argtypes=[ctypes.c_void_p];cls.lib.request_input_test_hash_hook_v1.restype=None
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def setUp(self):
  self.tempdir=tempfile.TemporaryDirectory(prefix='tulshe-input-files-');self.p=Path(self.tempdir.name);self.p.chmod(0o700)
  self.lock=self.p/'gpu0.lock';self.poison=self.p/'gpu0.lock.poison';self.put(self.lock,b'');self.put(self.poison,b'{"owner":"cpu-only","device":0}')
  self.assertEqual(self.lib.request_input_test_paths_v1(os.fsencode(self.lock),os.fsencode(self.poison)),1);self.lib.request_input_test_hash_hook_v1(None)
 def tearDown(self):self.lib.request_input_test_hash_hook_v1(None);self.tempdir.cleanup()
 @staticmethod
 def put(p,raw,mode=0o600):p.write_bytes(raw);p.chmod(mode);return hashlib.sha256(raw).hexdigest().encode()
 def seal(self,p,sha=None):
  if sha is None:sha=hashlib.sha256(p.read_bytes()).hexdigest().encode()
  fd=ctypes.c_int(123);size=ctypes.c_uint64(999);ok=self.lib.request_input_seal_v1(os.fsencode(p),sha,ctypes.byref(fd),ctypes.byref(size));return ok,fd.value,size.value
 def pin(self,p,sha=None,maximum=16*1024**2,private=1):
  if sha is None:sha=hashlib.sha256(p.read_bytes()).hexdigest().encode()
  return self.lib.request_file_pin_v1(os.fsencode(p),sha,maximum,private)
 def gpu_lock(self,sha=None):
  if sha is None:sha=hashlib.sha256(self.poison.read_bytes()).hexdigest().encode()
  fd=ctypes.c_int(99);ok=self.lib.request_gpu0_lock_v1(sha,ctypes.byref(fd));return ok,fd.value
 def hook(self,callback):
  fn=ctypes.CFUNCTYPE(None)(callback);self.lib.request_input_test_hash_hook_v1(ctypes.cast(fn,ctypes.c_void_p));return fn
 def assert_lock_free(self):
  fd=os.open(self.lock,os.O_RDWR)
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  finally:os.close(fd)
 def test_original_wire_bytes_are_sealed_readonly_rewound_and_cloexec(self):
  raw=b' {"body":{"prompt":"\\u09ac","parameters":{}}, "gpu_uuid":"cpu"}\n';p=self.p/'wire';self.put(p,raw)
  ok,fd,size=self.seal(p);self.assertEqual((ok,size),(1,len(raw)))
  try:
   self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode),0o600);self.assertEqual(fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_ACCMODE,os.O_RDONLY);self.assertTrue(fcntl.fcntl(fd,fcntl.F_GETFD)&fcntl.FD_CLOEXEC)
   self.assertEqual(fcntl.fcntl(fd,fcntl.F_GET_SEALS),fcntl.F_SEAL_WRITE|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SEAL)
   self.assertEqual(os.read(fd,16000),raw)
   with self.assertRaises(OSError):os.write(fd,b'x')
   with self.assertRaises(OSError):os.ftruncate(fd,0)
   rw=os.open('/proc/self/fd/'+str(fd),os.O_RDWR)
   try:
    with self.assertRaises(OSError):os.write(rw,b'x')
   finally:os.close(rw)
   with self.assertRaises(OSError):fcntl.fcntl(fd,fcntl.F_ADD_SEALS,getattr(fcntl,'F_SEAL_FUTURE_WRITE',16))
  finally:os.close(fd)
 def test_openssl_hashlib_standard_and_deterministic_random_oracles(self):
  rng=random.Random(901);p=self.p/'wire'
  vectors=[b'a',b'abc',b'\x00'*55,b'\xff'*56,b'ab'*32,b'x'*16000]+[rng.randbytes(n)for n in (1,2,31,63,64,65,127,128,1023,4096,15999)]
  for raw in vectors:
   with self.subTest(size=len(raw)):
    self.put(p,raw);ok,fd,size=self.seal(p);self.assertEqual((ok,size),(1,len(raw)))
    try:self.assertEqual(os.read(fd,16000),raw)
    finally:os.close(fd)
    self.assertEqual(self.pin(p),1)
 def test_empty_general_file_pin_and_nonempty_input_contract(self):
  p=self.p/'empty';self.put(p,b'');self.assertEqual(self.pin(p),1);self.assertEqual(self.seal(p),(0,-1,0))
 def test_input_bound_and_generic_maximum(self):
  p=self.p/'wire';self.put(p,b'x'*16001);self.assertEqual(self.seal(p),(0,-1,0));self.assertEqual(self.pin(p,maximum=16000),0)
  self.assertEqual(self.pin(p,maximum=16*1024**2+1),0);self.assertEqual(self.pin(p,maximum=0),0)
 def test_private_source_permissions_and_owners_contract(self):
  p=self.p/'wire';self.put(p,b'ordinary',0o644);self.assertEqual(self.seal(p),(0,-1,0));self.assertEqual(self.pin(p,private=1),0);self.assertEqual(self.pin(p,private=0),1)
  for mode in (0o622,0o620,0o666,0o4600):
   p.chmod(mode);self.assertEqual(self.pin(p,private=1),0)
 def test_sha_scope_closed_lowercase_hex(self):
  p=self.p/'wire';self.put(p,b'ordinary')
  for sha in (b'f'*64,b'A'*64,b'0'*63,b'g'*64,b''):
   self.assertEqual(self.seal(p,sha),(0,-1,0));self.assertEqual(self.pin(p,sha=sha),0)
 def test_null_hash_and_invalid_private_selector_refused(self):
  p=self.p/'wire';self.put(p,b'ordinary');fd=ctypes.c_int(99);size=ctypes.c_uint64(99)
  self.assertEqual(self.lib.request_input_seal_v1(os.fsencode(p),None,ctypes.byref(fd),ctypes.byref(size)),0);self.assertEqual((fd.value,size.value),(-1,0))
  self.assertEqual(self.lib.request_file_pin_v1(os.fsencode(p),None,16000,1),0)
  for private in (-1,2):self.assertEqual(self.pin(p,private=private),0)
 def test_final_and_ancestor_symlinks_and_hardlinks_refused(self):
  p=self.p/'wire';self.put(p,b'ordinary');alias=self.p/'alias';alias.symlink_to(p)
  self.assertEqual(self.seal(alias),(0,-1,0));self.assertEqual(self.pin(alias),0)
  hard=self.p/'hard';os.link(p,hard);self.assertEqual(self.seal(p),(0,-1,0));hard.unlink()
  directory=self.p/'real';directory.mkdir(mode=0o700);q=directory/'wire';self.put(q,b'ordinary');link=self.p/'linked';link.symlink_to(directory,target_is_directory=True)
  self.assertEqual(self.seal(link/'wire'),(0,-1,0))
 def test_nonregular_fifo_refused_without_blocking(self):
  p=self.p/'fifo';os.mkfifo(p,0o600);self.assertEqual(self.seal(p,b'a'*64),(0,-1,0));self.assertEqual(self.pin(p,sha=b'a'*64),0)
 def test_file_replacement_during_hash_refused_even_with_same_bytes(self):
  p=self.p/'wire';raw=b'ordinary';self.put(p,raw)
  def replace():
   q=self.p/'replacement';self.put(q,raw);os.replace(q,p)
  keep=self.hook(replace);self.assertEqual(self.seal(p),(0,-1,0));self.assertIsNotNone(keep)
 def test_file_mutation_during_hash_refused(self):
  p=self.p/'wire';self.put(p,b'ordinary');keep=self.hook(lambda:p.write_bytes(b'mutated!'));self.assertEqual(self.seal(p),(0,-1,0));self.assertIsNotNone(keep)
 def test_sealed_bytes_survive_later_original_mutation(self):
  p=self.p/'wire';self.put(p,b'original');ok,fd,size=self.seal(p);self.assertEqual((ok,size),(1,8));p.write_bytes(b'changed!')
  try:self.assertEqual(os.read(fd,16000),b'original')
  finally:os.close(fd)
 def test_lock_acquired_nonblocking_retained_and_cloexec(self):
  before=(self.lock.stat(),self.poison.stat());ok,fd=self.gpu_lock();self.assertEqual(ok,1)
  try:
   self.assertTrue(fcntl.fcntl(fd,fcntl.F_GETFD)&fcntl.FD_CLOEXEC);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
   another=os.open(self.lock,os.O_RDWR)
   try:
    with self.assertRaises(BlockingIOError):fcntl.flock(another,fcntl.LOCK_EX|fcntl.LOCK_NB)
   finally:os.close(another)
  finally:os.close(fd)
  self.assert_lock_free();self.assertEqual((self.lock.stat().st_ino,self.poison.stat().st_ino),(before[0].st_ino,before[1].st_ino))
 def test_busy_existing_lock_never_adopted(self):
  another=os.open(self.lock,os.O_RDWR);fcntl.flock(another,fcntl.LOCK_EX|fcntl.LOCK_NB)
  try:self.assertEqual(self.gpu_lock(),(0,-1))
  finally:os.close(another)
 def test_wrong_poison_hash_releases_only_own_lock_fd(self):
  self.assertEqual(self.gpu_lock(b'f'*64),(0,-1));self.assert_lock_free();self.assertTrue(self.poison.exists())
 def test_lock_and_poison_private_mode_or_symlink_required(self):
  for p in (self.lock,self.poison):
   p.chmod(0o644);self.assertEqual(self.gpu_lock(),(0,-1));p.chmod(0o600);self.assert_lock_free()
  old=self.p/'oldpoison';self.poison.rename(old);self.poison.symlink_to(old);self.assertEqual(self.gpu_lock(),(0,-1));self.assert_lock_free()
 def test_lock_replaced_during_poison_hash_refused(self):
  def replace():
   self.lock.rename(self.p/'oldlock');self.put(self.lock,b'')
  keep=self.hook(replace);self.assertEqual(self.gpu_lock(),(0,-1));self.assert_lock_free();self.assertIsNotNone(keep)
 def test_poison_replaced_during_hash_refused_even_with_same_bytes(self):
  raw=self.poison.read_bytes()
  def replace():
   q=self.p/'newpoison';self.put(q,raw);os.replace(q,self.poison)
  keep=self.hook(replace);self.assertEqual(self.gpu_lock(),(0,-1));self.assert_lock_free();self.assertIsNotNone(keep)
 def test_missing_inputs_never_created_and_output_reset(self):
  p=self.p/'missing';self.assertEqual(self.seal(p,b'a'*64),(0,-1,0));self.assertFalse(p.exists());self.poison.unlink();self.assertEqual(self.gpu_lock(b'a'*64),(0,-1));self.assertFalse(self.poison.exists());self.assert_lock_free()
if __name__=='__main__':unittest.main()
