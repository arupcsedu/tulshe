"""Optional pure numeric exception diagnostic. Not integrated into an observer.

Never accesses exception messages, args, locals, chains, source lines or files.
Only immutable code metadata and builtin exception slots are inspected. All
string/bytes values leave this function solely as SHA256 digests.
"""
from __future__ import annotations
from collections import deque
import hashlib

SCHEMA_VERSION='tulshe-python-failure-diagnostic-v1'
MAX_TRACE_FRAMES=24
MAX_TRACE_TRAVERSAL=1024
_INT32_MIN=-(2**31)
_INT32_MAX=2**31-1

def _hash_string(value):
 """Hash exact strings/bytes without invoking arbitrary coercion methods."""
 if type(value)not in(str,bytes):return None
 digest=hashlib.sha256()
 for offset in range(0,len(value),4096):
  piece=value[offset:offset+4096]
  digest.update(piece.encode('utf8','surrogatepass')if type(piece)is str else piece)
 return digest.hexdigest()

def _exception_class_hash(error):
 cls=type(error)
 # Bypass an exception instance's __getattribute__, __str__ and __repr__.
 module=type.__dict__['__module__'].__get__(cls,type(cls))
 qualified=type.__dict__['__qualname__'].__get__(cls,type(cls))
 if type(module)is not str or type(qualified)is not str:
  return hashlib.sha256(b'unknown-exception-class').hexdigest()
 return _hash_string(module+'.'+qualified)

def failure_record(error):
 """Return the closed technical DTO; never writes, imports models or calls IO.

 The traceback is traversed outer-to-inner at most1024 times. At most the last24
 frames of that bounded traversal are retained. `trace_truncated` is true if
 any earlier frame was omitted or an unvisited/cyclic tail remains. No claim
 is made about the origin of a traceback beyond that explicit boundary.
 """
 if not isinstance(error,BaseException):raise TypeError('BASE_EXCEPTION_REQUIRED')
 number=None;filename=None
 if isinstance(error,OSError):
  # The base descriptors bypass subclass properties and do not read args.
  value=OSError.errno.__get__(error,OSError)
  if type(value)is int and _INT32_MIN<=value<=_INT32_MAX:number=value
  filename=_hash_string(OSError.filename.__get__(error,OSError))
 cursor=BaseException.__traceback__.__get__(error,BaseException)
 frames=deque(maxlen=MAX_TRACE_FRAMES);visited=set();traversed=0;truncated=False
 while cursor is not None and traversed<MAX_TRACE_TRAVERSAL:
  identity=id(cursor)
  if identity in visited:truncated=True;break
  visited.add(identity);traversed+=1
  code=cursor.tb_frame.f_code
  line=cursor.tb_lineno
  if type(line)is not int or not 0<=line<=_INT32_MAX:
   line=0;truncated=True
  frames.append({'filename_sha256':_hash_string(code.co_filename),
                 'function_sha256':_hash_string(code.co_name),'line_number':line})
  cursor=cursor.tb_next
 if cursor is not None or traversed>MAX_TRACE_FRAMES:truncated=True
 return {'schema_version':SCHEMA_VERSION,'errno':number,'filename_sha256':filename,
         'exception_class_sha256':_exception_class_hash(error),
         'trace_frames':list(frames),'trace_truncated':truncated}
