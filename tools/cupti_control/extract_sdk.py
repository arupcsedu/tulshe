#!/usr/bin/env python3
"""Read-only Docker archive extraction of authenticated CUDA12.8 build inputs.

No CUDA loading, GPU/model/process start, external network, Docker mutation,
credential-store access or container cleanup is implemented. Supply an already
stopped explicit container from the exact image. All outputs remain private.
"""
from __future__ import annotations
import argparse,base64,csv,hashlib,http.client,io,json,os,re,socket,stat,tarfile
from pathlib import Path
from urllib.parse import urlencode

IMAGE='sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6'
SITE='/opt/conda/lib/python3.11/site-packages'
PACKAGES={
 'nvidia_cuda_cupti_cu12-12.8.90.dist-info':('e57e4d0f88f0d99b2e7c821aad5765e263b30f25b2529751f70acf305e72ad15','09e77d128dda359554c8763781f7bc28ceb8b171c988518a10735141b1006f2e',51),
 'nvidia_cuda_runtime_cu12-12.8.90.dist-info':('6507d050124cdd85c17fa25ee2777880b1b356b731e5ccd11d1870b43252e94d','39ce4c2e0abd753a3ad9a4b74532107341f968fb0bb7d52637a2223e29250e64',105)}
CRT_PACKAGE='triton-3.4.0.dist-info'
CRT_RAW_SHA='65daf0b7f1372395025753a6436534675c0206ef14f258ca90a89c843648b387'
CRT_TEXT_SHA='10c0cfdd31a77525d3eaac37fe96f71bfde39821940178446b2e6ab45da4e167'
MAX_FILE=64*1024**2

def need(ok,code):
 if not ok:raise ValueError(code)
def sha(value):return hashlib.sha256(value).hexdigest()
def packed(value):return (json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def relative(value):
 need(type(value)is str and '\\'not in value and '\x00'not in value,'SAFE_PACKAGE_PATH_REQUIRED')
 path=Path(value);need(not path.is_absolute()and path.parts and all(p not in('','..','.')for p in path.parts)
  and str(path)==value,'SAFE_PACKAGE_PATH_REQUIRED');return path
def private_directory(path):
 info=path.lstat();need(path.is_absolute()and path.resolve()==path and stat.S_ISDIR(info.st_mode)
  and info.st_uid==os.getuid()and stat.S_IMODE(info.st_mode)==0o700,'PRIVATE_CANONICAL_DIRECTORY_REQUIRED')
def fsync_directory(path):
 fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)
def write_new(path,data):
 private_directory(path.parent);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  offset=0
  while offset<len(data):
   n=os.write(fd,data[offset:]);need(n>0,'COMPLETE_WRITE_REQUIRED');offset+=n
  os.fsync(fd)
 finally:os.close(fd)
 fsync_directory(path.parent)
def store(root,name,data):
 path=root/relative(name);chain=path.parent.relative_to(root);current=root
 for part in chain.parts:
  current=current/part
  try:current.mkdir(mode=0o700)
  except FileExistsError:pass
  private_directory(current)
 if path.exists():
  info=path.lstat();need(stat.S_ISREG(info.st_mode)and info.st_uid==os.getuid()and info.st_nlink==1
   and stat.S_IMODE(info.st_mode)==0o600 and path.read_bytes()==data,'SHARED_NAMESPACE_FILE_CHANGED')
 else:write_new(path,data)

class Connection(http.client.HTTPConnection):
 def __init__(self,address):super().__init__('docker',timeout=20);self.address=address
 def connect(self):
  self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.settimeout(20);self.sock.connect(self.address)
class ReadOnlyDocker:
 def __init__(self,address='/var/run/docker.sock'):self.address=address
 def get(self,path,maximum):
  need(path.startswith('/containers/')and ('/json' in path or '/archive?'in path),'READONLY_CONTAINER_ENDPOINT_REQUIRED')
  connection=Connection(self.address)
  try:
   connection.request('GET',path);response=connection.getresponse();raw=response.read(maximum+1)
   need(len(raw)<=maximum,'BOUNDED_DOCKER_RESPONSE_REQUIRED');need(response.status==200,'DOCKER_READ_STATUS_'+str(response.status))
   return raw
  finally:connection.close()
 def inspect(self,ident):return json.loads(self.get('/containers/'+ident+'/json',8*1024**2))
 def file(self,ident,name):
  relative(name);archive=self.get('/containers/'+ident+'/archive?'+urlencode({'path':SITE+'/'+name}),MAX_FILE+1024**2)
  return one_tar_file(archive,Path(name).name)

def one_tar_file(archive,name):
 need(type(archive)is bytes and len(archive)<=MAX_FILE+1024**2,'BOUNDED_ARCHIVE_REQUIRED')
 with tarfile.open(fileobj=io.BytesIO(archive),mode='r:')as bundle:
  entries=bundle.getmembers();need(len(entries)==1,'ONE_EXPLICIT_PACKAGE_FILE_REQUIRED');entry=entries[0]
  need(entry.name==name and entry.isfile()and not entry.issparse()and 0<=entry.size<=MAX_FILE,'REGULAR_UNLINKED_PACKAGE_FILE_REQUIRED')
  stream=bundle.extractfile(entry);need(stream is not None,'REGULAR_PACKAGE_CONTENT_REQUIRED');data=stream.read(MAX_FILE+1)
  need(len(data)==entry.size,'COMPLETE_BOUNDED_PACKAGE_FILE_REQUIRED');return data

def record_rows(raw,raw_sha,text_sha,count,prefix=None):
 need(type(raw)is bytes and 0<len(raw)<=4*1024**2 and sha(raw)==raw_sha,'EXACT_INSTALLED_RECORD_BYTES_REQUIRED')
 text=raw.decode('utf-8','strict').replace('\r\n','\n').replace('\r','\n')
 need(sha(text.encode())==text_sha,'EXACT_NORMALIZED_INSTALLED_RECORD_REQUIRED')
 result=[];seen=set()
 for fields in csv.reader(text.splitlines()):
  need(len(fields)==3,'THREE_RECORD_FIELDS_REQUIRED');name,encoded,size=fields
  if prefix is not None and not name.startswith(prefix):continue
  relative(name)
  if not encoded:continue
  need(name not in seen and encoded.startswith('sha256=')and re.fullmatch('[0-9]+',size),'UNIQUE_SHA256_RECORD_ENTRY_REQUIRED');seen.add(name)
  digest=base64.urlsafe_b64decode(encoded[7:]+'='*(-len(encoded[7:])%4))
  need(len(digest)==32 and int(size)<=MAX_FILE,'BOUNDED_SHA256_RECORD_ENTRY_REQUIRED')
  result.append((name,digest.hex(),int(size)))
 need(len(result)==count,'EXACT_AUTHENTICATED_RECORD_CLOSURE_REQUIRED');return result
def canonical_mounts(rows):
 need(type(rows)is list and len(rows)<=1024,'BOUNDED_ACTUAL_MOUNT_LIST_REQUIRED')
 destinations=set()
 for row in rows:
  need(type(row)is dict and type(row.get('Destination'))is str and row['Destination'].startswith('/')
   and len(row['Destination'])<=4096,'ACTUAL_MOUNT_DESTINATION_REQUIRED')
  need(row['Destination']not in destinations,'DUPLICATE_ACTUAL_MOUNT_DESTINATION_REFUSED');destinations.add(row['Destination'])
 return sorted(rows,key=lambda row:(row['Destination'],packed(row)))
def stopped_identity(row,ident):
 need(row['Id']==ident and row['Image']==IMAGE and row['State']['Running']is False
  and row['State']['Paused']is False and type(row['State']['Pid'])is int and row['State']['Pid']==0
  and type(row['RestartCount'])is int and row['RestartCount']>=0,'EXACT_ALREADY_STOPPED_IMAGE_CONTAINER_REQUIRED')
 # Includes the full configuration only as a hash, never as logged contents.
 return {'id':ident,'image':IMAGE,'state_sha256':sha(packed(row['State'])),'restart_count':row['RestartCount'],
  'configuration_sha256':sha(packed({'config':row['Config'],'host_config':row['HostConfig'],'mounts':canonical_mounts(row['Mounts'])}))}

def extract(docker,ident,output):
 need(re.fullmatch('[0-9a-f]{64}',ident),'EXPLICIT_FULL_CONTAINER_ID_REQUIRED')
 source_sha256=sha(Path(__file__).read_bytes())
 private_directory(output.parent);before=stopped_identity(docker.inspect(ident),ident)
 output.mkdir(mode=0o700,exist_ok=False);private_directory(output)
 write_new(output/'extraction-intent.json',packed({'schema_version':'cuda12_8-readonly-extraction-intent-v1',
  'container':before,'image':IMAGE,'docker_mutation_calls':0,'gpu_calls':0,'output_is_not_hardware_qualification':True}))
 site=output/'site-packages';site.mkdir(mode=0o700);package_reports=[];all_files={}
 packages=[(name,*pins,None)for name,pins in PACKAGES.items()]
 packages.append((CRT_PACKAGE,CRT_RAW_SHA,CRT_TEXT_SHA,160,'triton/backends/nvidia/include/'))
 for package,raw_sha,text_sha,count,prefix in packages:
  record_name=package+'/RECORD';raw=docker.file(ident,record_name)
  rows=record_rows(raw,raw_sha,text_sha,count,prefix);store(site,record_name,raw)
  for name,wanted,size in rows:
   data=docker.file(ident,name);need(len(data)==size and sha(data)==wanted,'AUTHENTICATED_PACKAGE_FILE_MISMATCH')
   store(site,name,data);all_files[name]={'sha256':wanted,'size_bytes':size}
  package_reports.append({'package':package,'record_raw_sha256':raw_sha,'record_normalized_text_sha256':text_sha,
   'hashed_files_verified':[name for name,_,_ in rows]})
 after=stopped_identity(docker.inspect(ident),ident);need(before==after,'SOURCE_CONTAINER_EPOCH_OR_CONFIGURATION_CHANGED')
 need(sha(Path(__file__).read_bytes())==source_sha256,'EXTRACTION_SOURCE_CHANGED')
 headers=package_reports[-1]['hashed_files_verified']
 write_new(output/'verified-crt-supplement.json',packed({'image':IMAGE,'gpu_calls':0,'container_unchanged':True,
  'verified_header_files':headers,'scope':'Authenticated Triton3.4.0 CUDA12.8 CRT include subtree only; never the host CUDA13 SDK.'}))
 write_new(output/'verified.json',packed({'schema_version':'cuda12_8-readonly-extraction-verification-v1','container_id':ident,
  'image':IMAGE,'gpu_calls':0,'container_preserved':True,'container_state_and_configuration_before':before,
  'container_state_and_configuration_after':after,'docker_mutation_calls':0,'no_host_CUDA13_substitution':True,
  'packages':package_reports,'verified_unique_file_count':len(all_files),'extractor_source_sha256':source_sha256,
  'output_is_not_hardware_qualification':True}))
 return {'passed':True,'image':IMAGE,'verified_unique_files':len(all_files),'docker_mutation_calls':0,'gpu_calls':0,
  'sdk_verification_sha256':sha((output/'verified.json').read_bytes()),'hardware_qualification':False}
def main():
 os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--container-id',required=True)
 parser.add_argument('--output',type=Path,required=True);parser.add_argument('--docker-socket',default='/var/run/docker.sock');args=parser.parse_args()
 print(json.dumps(extract(ReadOnlyDocker(args.docker_socket),args.container_id,args.output.absolute()),sort_keys=True))
if __name__=='__main__':
 try:main()
 except Exception as error:
  code=str(error)if isinstance(error,ValueError)and re.fullmatch('[A-Z0-9_]+',str(error))else type(error).__name__
  print(json.dumps({'passed':False,'reason':code,'partial_output_retained':True,'docker_mutation_calls':0,'gpu_calls':0}),flush=True);raise SystemExit(2)
