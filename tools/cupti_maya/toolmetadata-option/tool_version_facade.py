"""Closed authentic PTXAS metadata cache. No global subprocess replacement."""
import base64 as _authentic_tool_base64
import hashlib as _authentic_tool_hashlib
import importlib as _authentic_tool_importlib
import json as _authentic_tool_json
import os as _authentic_tool_os
import re as _authentic_tool_re
import stat as _authentic_tool_stat
import subprocess as _authentic_tool_subprocess
_authentic_tool_state=None
def _authentic_tool_need(value,code):
 if not value:raise RuntimeError(code)
def _authentic_tool_validate(fact):
 keys=('schema_version','runtime_image_digest','tool_path','tool_sha256','tool_size_bytes','stdout_base64','stdout_sha256','stdout_size_bytes','stderr_size_bytes','version_release','knobs_path','knobs_sha256','compiler_path','compiler_sha256','probe_proof_sha256','probe_packet_sha256','installed_record_sha256')
 _authentic_tool_need(type(fact)is dict and set(fact)==set(keys),'CLOSED_AUTHENTIC_TOOL_FACT')
 fixed={'schema_version':'tulshe-authentic-ptxas-inline-fact-v1','runtime_image_digest':'sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6','tool_path':'/opt/conda/lib/python3.11/site-packages/triton/backends/nvidia/bin/ptxas','tool_sha256':'c960a4f238b17d5c5d3c01ad2bbc1ebd2c5aecc459cb4d223bff10b45f9b8fca','tool_size_bytes':31912192,'knobs_path':'/opt/conda/lib/python3.11/site-packages/triton/knobs.py','knobs_sha256':'eefd57a5e1c9b49b13e6ab2138554711fedb6283325839f692063493c8cdaaad','compiler_path':'/opt/conda/lib/python3.11/site-packages/triton/backends/nvidia/compiler.py','compiler_sha256':'703cffec3481886c30dc5993abcc425dff6d2fdfcce2528b7ccc996099c4a11a','probe_proof_sha256':'18fb5fad9bc33b991fd083bed78eed2525068a93cf752de16ab6f3a7165d32db','probe_packet_sha256':'3813cc4fd6b8c7f3a608146c396d977255dea9026ead440b1d170e55c3961ad4','installed_record_sha256':'65daf0b7f1372395025753a6436534675c0206ef14f258ca90a89c843648b387'}
 fixed.update(stdout_sha256='fa907b5b2170c6af98f25e6f8e79e2d273b0985f604c905a42f2a6607a284912',stdout_size_bytes=213,version_release='12.8')
 _authentic_tool_need(all(type(fact[k])is type(v)and fact[k]==v for k,v in fixed.items()),'EXACT_INSTALLED_TOOL_AND_SOURCE_AUTHORITY')
 _authentic_tool_need(type(fact['stdout_base64'])is str and type(fact['stdout_sha256'])is str and type(fact['stdout_size_bytes'])is int and 0<fact['stdout_size_bytes']<=16384 and type(fact['stderr_size_bytes'])is int and fact['stderr_size_bytes']==0,'BOUNDED_AUTHENTIC_VERSION_STDOUT')
 raw=_authentic_tool_base64.b64decode(fact['stdout_base64'],validate=True)
 _authentic_tool_need(len(raw)==fact['stdout_size_bytes']and _authentic_tool_hashlib.sha256(raw).hexdigest()==fact['stdout_sha256'],'AUTHENTIC_VERSION_BYTES_SHA256')
 match=_authentic_tool_re.search(r'.*release (\d+\.\d+).*',raw.decode('utf8','strict'),flags=_authentic_tool_re.MULTILINE)
 _authentic_tool_need(match is not None and type(fact['version_release'])is str and fact['version_release']==match.group(1),'AUTHENTIC_PARSED_VERSION_RELEASE')
 return raw,_authentic_tool_hashlib.sha256(_authentic_tool_json.dumps(fact,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def _authentic_tool_file(path,wanted,size=None,executable=False):
 _authentic_tool_need(_authentic_tool_os.path.realpath(path)==path,'CANONICAL_AUTHENTIC_TOOL_SOURCE');fd=_authentic_tool_os.open(path,_authentic_tool_os.O_RDONLY|_authentic_tool_os.O_NOFOLLOW|_authentic_tool_os.O_NONBLOCK)
 try:
  before=_authentic_tool_os.fstat(fd);_authentic_tool_need(_authentic_tool_stat.S_ISREG(before.st_mode)and before.st_uid==0 and before.st_nlink>=1 and not before.st_mode&0o022 and 0<before.st_size<=64*1024**2 and(size is None or before.st_size==size)and(not executable or before.st_mode&0o111),'ROOT_IMMUTABLE_AUTHENTIC_TOOL_SOURCE')
  digest=_authentic_tool_hashlib.sha256();total=0
  while True:
   data=_authentic_tool_os.read(fd,min(65536,before.st_size-total+1))
   if not data:break
   total+=len(data);_authentic_tool_need(total<=before.st_size,'AUTHENTIC_TOOL_SOURCE_GREW');digest.update(data)
  after=_authentic_tool_os.fstat(fd);linked=_authentic_tool_os.lstat(path);fields=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
  _authentic_tool_need(total==before.st_size and digest.hexdigest()==wanted and all(getattr(before,k)==getattr(after,k)==getattr(linked,k)for k in fields),'AUTHENTIC_TOOL_SOURCE_BYTES_CHANGED')
 finally:_authentic_tool_os.close(fd)
def _authentic_tool_sources(fact):
 _authentic_tool_file(fact['tool_path'],fact['tool_sha256'],fact['tool_size_bytes'],True)
 _authentic_tool_file(fact['knobs_path'],fact['knobs_sha256'])
 _authentic_tool_file(fact['compiler_path'],fact['compiler_sha256'])
class _authentic_tool_facade:
 def __init__(self,delegate,fact,raw):self._delegate=delegate;self._fact=dict(fact);self._raw=raw
 def __getattr__(self,name):return getattr(self._delegate,name)
 def check_output(self,*args,**kwargs):
  known=len(args)==1 and type(args[0])is list and len(args[0])==2 and all(type(v)is str for v in args[0])and args[0]==[self._fact['tool_path'],'--version']
  options=not kwargs or(set(kwargs)=={'stderr'}and type(kwargs['stderr'])is int and kwargs['stderr']==self._delegate.STDOUT)
  if known and options:_authentic_tool_sources(self._fact);return self._raw
  return self._delegate.check_output(*args,**kwargs)
def _authentic_tool_install(fact):
 global _authentic_tool_state
 raw,fingerprint=_authentic_tool_validate(fact);_authentic_tool_sources(fact)
 if _authentic_tool_state is not None:
  state=_authentic_tool_state;_authentic_tool_need(state['fingerprint']==fingerprint and state['knobs'].subprocess is state['facade']and state['compiler'].subprocess is state['facade'],'AUTHENTIC_TOOL_BINDING_CHANGED');return
 knobs=_authentic_tool_importlib.import_module('triton.knobs');compiler=_authentic_tool_importlib.import_module('triton.backends.nvidia.compiler')
 _authentic_tool_need(knobs.__file__==fact['knobs_path']and compiler.__file__==fact['compiler_path']and knobs.subprocess is _authentic_tool_subprocess and compiler.subprocess is _authentic_tool_subprocess,'CANONICAL_UNMODIFIED_TRITON_SUBPROCESS_BINDINGS')
 facade=_authentic_tool_facade(_authentic_tool_subprocess,fact,raw);knobs.subprocess=facade;compiler.subprocess=facade
 _authentic_tool_state={'fingerprint':fingerprint,'knobs':knobs,'compiler':compiler,'facade':facade}
