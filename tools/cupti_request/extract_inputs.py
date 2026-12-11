#!/usr/bin/env python3
"""GET-only installed-image compiler inputs. Never starts a container or CUDA."""
from __future__ import annotations
import argparse,hashlib,json,os,re,stat,types
from pathlib import Path
from urllib.parse import urlencode
HERE=Path(__file__).resolve().parent
HELPER=HERE.parent/'cupti_control/extract_sdk.py'
HELPER_SHA='7f878b8152bda3144c2a4140c202063bd78c01417971f7b55de711388aa49db9'
CATALOG_SHA='01db7267bef746864dc83f5b10be7f859744a35f98406389e109e79b5f1b9801'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def source_file(path,maximum=4*1024**2):
 info=path.lstat()
 if path.resolve()!=path or not stat.S_ISREG(info.st_mode)or info.st_uid!=os.getuid()or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>maximum:raise ValueError('OWNED_SOURCE_FILE_REQUIRED')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  raw=os.read(fd,maximum+1);after=os.fstat(fd);linked=path.lstat()
  if len(raw)!=info.st_size or any(getattr(info,k)!=getattr(after,k)or getattr(after,k)!=getattr(linked,k)for k in('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')):raise ValueError('SOURCE_FILE_CHANGED')
  return raw
 finally:os.close(fd)
def helper():
 raw=source_file(HELPER)
 if sha(raw)!=HELPER_SHA:raise ValueError('AUTHENTICATED_READONLY_HELPER_REQUIRED')
 module=types.ModuleType('authenticated_extract_sdk');module.__file__=str(HELPER)
 exec(compile(raw,str(HELPER),'exec'),module.__dict__);return module
E=helper()
def catalog():
 raw=source_file(HERE/'compiler-inputs.json')
 E.need(sha(raw)==CATALOG_SHA,'EXACT_INSTALLED_INPUT_CATALOG_REQUIRED');value=json.loads(raw)
 E.need(value['image']==E.IMAGE and value['payload_count']==195 and value['python_payload_count']==192 and len(value['files'])==195,'CLOSED_INSTALLED_INPUT_CATALOG_REQUIRED')
 for name,pin in value['files'].items():
  E.relative(name);target=pin['container_path']
  E.need(target.startswith('/opt/')and '..'not in Path(target).parts and str(Path(target))==target and re.fullmatch('[0-9a-f]{64}',pin['sha256'])and type(pin['size_bytes'])is int and 0<pin['size_bytes']<=E.MAX_FILE,'CLOSED_CATALOG_FILE_REQUIRED')
 return value
class ReadOnlyInputs(E.ReadOnlyDocker):
 def payload(self,ident,target):
  E.need(target.startswith('/opt/')and '..'not in Path(target).parts,'EXPLICIT_INSTALLED_PATH_REQUIRED')
  archive=self.get('/containers/'+ident+'/archive?'+urlencode({'path':target}),E.MAX_FILE+1024**2)
  return E.one_tar_file(archive,Path(target).name)
def extract(docker,ident,output):
 E.need(re.fullmatch('[0-9a-f]{64}',ident),'EXPLICIT_FULL_CONTAINER_ID_REQUIRED')
 inputs=catalog();source_sha=sha(source_file(Path(__file__).resolve()));E.private_directory(output.parent)
 before=E.stopped_identity(docker.inspect(ident),ident);output.mkdir(mode=0o700,exist_ok=False);E.private_directory(output)
 E.write_new(output/'extraction-intent.json',E.packed({'schema_version':'tulshe-installed-input-extraction-intent-v1','container':before,'catalog_sha256':CATALOG_SHA,'gpu_calls':0,'docker_mutation_calls':0}))
 for name,pin in inputs['files'].items():
  raw=docker.payload(ident,pin['container_path'])
  E.need(len(raw)==pin['size_bytes']and sha(raw)==pin['sha256'],'EXACT_INSTALLED_INPUT_PAYLOAD_REQUIRED');E.store(output,name,raw)
 after=E.stopped_identity(docker.inspect(ident),ident);E.need(before==after,'STOPPED_CONTAINER_EPOCH_CHANGED')
 E.need(sha(source_file(Path(__file__).resolve()))==source_sha and sha(source_file(HELPER))==HELPER_SHA,'EXTRACTOR_SOURCE_CHANGED')
 python_files={name.removeprefix('python/'):{k:pin[k]for k in('sha256','size_bytes')}for name,pin in inputs['files'].items()if name.startswith('python/')}
 E.store(output,'python/verified.json',E.packed({'schema_version':'tulshe-installed-python-inputs-v1','image':E.IMAGE,'catalog_sha256':CATALOG_SHA,'files':python_files,'container_stopped':True,'container_preserved':True,'gpu_calls':0,'provenance':'Exact installed-image bytes, not upstream rebuild equivalence.'}))
 E.write_new(output/'verified.json',E.packed({'schema_version':'tulshe-installed-compiler-input-extraction-v1','image':E.IMAGE,'container_before':before,'container_after':after,'catalog_sha256':CATALOG_SHA,'payload_count':195,'docker_mutation_calls':0,'gpu_calls':0,'source_sha256':source_sha,'hardware_qualification':False}))
 return {'passed':True,'payloads':195,'gpu_calls':0,'docker_mutation_calls':0,'hardware_qualification':False}
def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--container-id',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--docker-socket',default='/var/run/docker.sock');a=p.parse_args()
 print(json.dumps(extract(ReadOnlyInputs(a.docker_socket),a.container_id,a.output.absolute()),sort_keys=True))
if __name__=='__main__':
 try:main()
 except Exception as error:
  reason=str(error)if isinstance(error,ValueError)and re.fullmatch('[A-Z0-9_]+',str(error))else type(error).__name__
  print(json.dumps({'passed':False,'reason':reason,'partial_outputs_retained':True,'gpu_calls':0,'docker_mutation_calls':0}),flush=True);raise SystemExit(2)
