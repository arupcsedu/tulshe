"""One fixed authentic tool-version query. No model, CUDA or filesystem writes."""
import base64,hashlib,json,os,re,selectors,stat,subprocess,sys,time
TOOL='/opt/conda/lib/python3.11/site-packages/triton/backends/nvidia/bin/ptxas'
EXPECTED_SHA='c960a4f238b17d5c5d3c01ad2bbc1ebd2c5aecc459cb4d223bff10b45f9b8fca'
EXPECTED_SIZE=31912192
MAX_OUTPUT=16384
TIMEOUT=5
SCHEMA='tulshe-authentic-ptxas-version-cpu-output-v1'
class Refused(RuntimeError):pass
def need(value,code):
 if not value:raise Refused(code)
def metadata(info):
 return{'device':info.st_dev,'inode':info.st_ino,'mode_octal':format(stat.S_IMODE(info.st_mode),'04o'),'uid':info.st_uid,'gid':info.st_gid,'nlink':info.st_nlink,'size_bytes':info.st_size,'mtime_ns':info.st_mtime_ns,'ctime_ns':info.st_ctime_ns}
def authenticate(path=TOOL,wanted_sha=EXPECTED_SHA,wanted_size=EXPECTED_SIZE):
 need(os.path.realpath(path)==path,'CANONICAL_TOOL_PATH_REQUIRED');fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 try:
  before=os.fstat(fd);need(stat.S_ISREG(before.st_mode)and before.st_uid==0 and before.st_nlink>=1 and not before.st_mode&0o022 and before.st_mode&0o111 and before.st_size==wanted_size,'EXACT_ROOT_OWNED_EXECUTABLE_TOOL_REQUIRED')
  digest=hashlib.sha256();total=0
  while True:
   chunk=os.read(fd,min(65536,wanted_size-total+1))
   if not chunk:break
   total+=len(chunk);need(total<=wanted_size,'TOOL_GREW_DURING_AUTHENTICATION');digest.update(chunk)
  need(total==wanted_size and digest.hexdigest()==wanted_sha,'EXACT_INSTALLED_TOOL_HASH_REQUIRED');after=os.fstat(fd);linked=os.lstat(path);need(metadata(before)==metadata(after)==metadata(linked),'TOOL_CHANGED_DURING_AUTHENTICATION');return metadata(before)
 finally:os.close(fd)
def query(tool=TOOL,popen_factory=subprocess.Popen,timeout=TIMEOUT,maximum=MAX_OUTPUT):
 started=time.monotonic_ns();process=popen_factory([tool,'--version'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,close_fds=True)
 streams={1:bytearray(),2:bytearray()};selector=selectors.DefaultSelector();deadline=time.monotonic()+timeout;reaped=False
 try:
  for identity,handle in((1,process.stdout),(2,process.stderr)):
   os.set_blocking(handle.fileno(),False);selector.register(handle,selectors.EVENT_READ,identity)
  while selector.get_map():
   remaining=deadline-time.monotonic();need(remaining>0,'TOOL_VERSION_TIMEOUT')
   for key,_ in selector.select(min(remaining,.1)):
    chunk=os.read(key.fd,min(4096,maximum-sum(map(len,streams.values()))+1))
    if not chunk:selector.unregister(key.fileobj);continue
    streams[key.data].extend(chunk);need(sum(map(len,streams.values()))<=maximum,'TOOL_VERSION_OUTPUT_LIMIT')
  remaining=deadline-time.monotonic();need(remaining>0,'TOOL_VERSION_TIMEOUT');code=process.wait(timeout=remaining);reaped=True
  need(type(code)is int and code==0,'TOOL_VERSION_EXIT_NONZERO');return bytes(streams[1]),bytes(streams[2]),time.monotonic_ns()-started
 except BaseException:
  # This reference is solely the one child created above. Never signal a
  # container, parent, service or arbitrary PID.
  if process.poll()is None:process.kill()
  process.wait(timeout=2);reaped=True;raise
 finally:
  selector.close()
  for handle in(process.stdout,process.stderr):handle.close()
def collect():
 need(os.getenv('NVIDIA_VISIBLE_DEVICES')=='void'and not os.getenv('CUDA_VISIBLE_DEVICES'),'CPU_ONLY_DEVICE_ENV_REQUIRED')
 need(all(not os.getenv(k)for k in('LD_PRELOAD','LD_AUDIT','CUDA_INJECTION64_PATH','CUPTI_INJECTION64_PATH')),'NO_INJECTION_ENV_REQUIRED')
 before=authenticate();stdout,stderr,elapsed=query();after=authenticate();need(before==after,'TOOL_IDENTITY_CHANGED_ACROSS_VERSION_QUERY')
 need(stdout and not stderr,'STDOUT_ONLY_TOOL_VERSION_REQUIRED')
 text=stdout.decode('utf8','strict');match=re.search(r'.*release (\d+\.\d+).*',text,flags=re.MULTILINE);need(match is not None,'AUTHENTIC_TOOL_VERSION_FORMAT_REQUIRED')
 encode=lambda data:base64.b64encode(data).decode('ascii');sha=lambda data:hashlib.sha256(data).hexdigest()
 return{'schema_version':SCHEMA,'passed':True,'tool_path':TOOL,'tool_sha256':EXPECTED_SHA,'tool_size_bytes':EXPECTED_SIZE,'tool_metadata_before':before,'tool_metadata_after':after,'argv':[TOOL,'--version'],'exit_code':0,'timed_out':False,'output_limit_exceeded':False,'stdout_base64':encode(stdout),'stdout_sha256':sha(stdout),'stdout_size_bytes':len(stdout),'stderr_base64':encode(stderr),'stderr_sha256':sha(stderr),'stderr_size_bytes':len(stderr),'version_release':match.group(1),'elapsed_ns':elapsed,'child_reaped':True,'binary_identity_and_hash_preserved':True,'cuda_api_calls':0,'model_calls':0,'filesystem_writes':0,'process_id':os.getpid()}
def main():
 try:result=collect()
 except BaseException as error:
  code=str(error)if type(error)is Refused else type(error).__name__
  print(json.dumps({'schema_version':SCHEMA,'passed':False,'error_code':code,'cuda_api_calls':0,'model_calls':0,'filesystem_writes':0},sort_keys=True),flush=True);return 1
 print(json.dumps(result,sort_keys=True),flush=True);return 0
if __name__=='__main__':raise SystemExit(main())
