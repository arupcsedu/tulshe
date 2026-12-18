"""Private immutable model-lab artifact reads, without user-selected paths."""
from contextlib import contextmanager
import hashlib
import json
import os
import re
import stat
from . import config
from .errors import fail
from fastapi import HTTPException

NAME=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,159}$')
SHA=re.compile(r'^[0-9a-f]{64}$')
MAX_FILE=64*1024*1024
TYPES={'.gif':'image/gif','.json':'application/json','.safetensors':'application/octet-stream','.zip':'application/zip'}

@contextmanager
def directory(row):
 descriptors=[]
 try:
  if not NAME.fullmatch(row['id']):raise ValueError('MODEL_LAB_ARTIFACT_SCOPE')
  for index,name in enumerate((str(config.DATA_ROOT),'model-lab',row['id'],'artifacts')):
   fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=descriptors[-1]if descriptors else None);descriptors.append(fd)
   if index and os.fstat(fd).st_mode&0o077:raise ValueError('MODEL_LAB_ARTIFACT_PERMISSIONS')
  yield descriptors[-1]
 finally:
  for fd in reversed(descriptors):os.close(fd)

def _read(fd,name,maximum):
 handle=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
 with os.fdopen(handle,'rb')as stream:
  info=os.fstat(stream.fileno())
  if not stat.S_ISREG(info.st_mode)or info.st_mode&0o077 or info.st_size>maximum:raise ValueError('MODEL_LAB_ARTIFACT_FILE')
  raw=stream.read(maximum+1)
  if len(raw)>maximum:raise ValueError('MODEL_LAB_ARTIFACT_SIZE')
  return raw

def _manifest(fd,row):
 value=json.loads(_read(fd,'manifest.json',256*1024))
 expected={'schema_version':'ltx-model-lab-artifacts-v1','experiment_id':row['id'],'workspace_id':row['workspace_id'],'config_sha256':row['config_sha256']}
 if type(value)is not dict or any(value.get(k)!=v for k,v in expected.items())or type(value.get('files'))is not list or len(value['files'])>64:raise ValueError('MODEL_LAB_ARTIFACT_MANIFEST')
 rows=[];names=set();total=0
 allowed={'filename','sha256','size_bytes','mime_type','role','variant','sample_id','seed'}
 samples={r['id']:r for r in row['config']['evaluation']['samples']}
 for item in value['files']:
  if type(item)is not dict or set(item)-allowed or not {'filename','sha256','size_bytes','mime_type','role'}<=set(item):raise ValueError('MODEL_LAB_ARTIFACT_MANIFEST')
  name=item['filename']
  if not isinstance(name,str)or not NAME.fullmatch(name)or name=='manifest.json'or name in names or not isinstance(item['sha256'],str)or not SHA.fullmatch(item['sha256'])or type(item['size_bytes'])is not int or not 0<item['size_bytes']<=MAX_FILE:raise ValueError('MODEL_LAB_ARTIFACT_ENTRY')
  suffix='.'+name.rsplit('.',1)[-1]
  if TYPES.get(suffix)!=item['mime_type']or not isinstance(item['role'],str)or not NAME.fullmatch(item['role']):raise ValueError('MODEL_LAB_ARTIFACT_TYPE')
  if suffix=='.gif':
   sample=samples.get(item.get('sample_id'))
   if item.get('variant')not in {'baseline','candidate'}or not sample or type(item.get('seed'))is not int or item['seed']!=sample['seed']:raise ValueError('MODEL_LAB_ARTIFACT_PAIRING')
  info=os.stat(name,dir_fd=fd,follow_symlinks=False)
  if not stat.S_ISREG(info.st_mode)or info.st_mode&0o077 or info.st_size!=item['size_bytes']:raise ValueError('MODEL_LAB_ARTIFACT_FILE')
  total+=item['size_bytes'];names.add(name);rows.append(item)
 if total>row['config']['parameters']['max_storage_bytes']:raise ValueError('MODEL_LAB_ARTIFACT_STORAGE')
 return rows

def _production_files(conn,row):
 """Project actual retained canonical MP4s; never copy or invent previews."""
 from . import assets,model_lab_production_jobs
 from services.workers.media.native.story_video_spec import MAX_BYTES
 jobs=conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND state='completed'AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s ORDER BY id LIMIT 3",(row['workspace_id'],row['id'])).fetchall()
 if len(jobs)>2:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_DUPLICATE')
 samples=row['config']['evaluation']['samples']
 if len(samples)!=1:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_COHORT')
 sample=samples[0];result=[];seen=set()
 for job in jobs:
  proof=model_lab_production_jobs.canonical_child_receipt(conn,job['id'],row['workspace_id'])
  if proof['experiment_id']!=row['id']or proof['experiment_config_sha256']!=row['config_sha256']:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_SCOPE')
  variant=proof['variant']
  if variant not in {'baseline','candidate'}or variant in seen:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_VARIANT')
  asset=assets.get_asset(conn,row['workspace_id'],proof['asset_id'])
  limit=min(MAX_BYTES,row['config']['parameters']['max_storage_bytes']//2)
  if(asset['status']!='ready'or asset['project_id']!=row['config']['project_id']or asset['mime_type']!='video/mp4'
   or not 1024<=asset['size_bytes']<=limit or asset['size_bytes']!=proof['output_size_bytes']or asset['checksum']!=proof['output_sha256']):
   raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_CHANGED')
  entry={'filename':variant+'.mp4','sha256':asset['checksum'],'size_bytes':asset['size_bytes'],'mime_type':'video/mp4',
   'role':variant+'-preview','variant':variant,'sample_id':sample['id'],'seed':sample['seed']}
  result.append((entry,asset));seen.add(variant)
 return sorted(result,key=lambda item:item[0]['variant'])


def public(row,*,conn=None):
 if row.get('operation')=='production_evaluation':
  if conn is None:return []
  try:rows=[entry for entry,_ in _production_files(conn,row)]
  except(HTTPException,OSError,ValueError,KeyError,TypeError):return []
  return [{**item,'url':'/v1/model-lab/experiments/'+row['id']+'/artifacts/'+item['filename']}for item in rows]
 try:
  with directory(row)as fd:rows=_manifest(fd,row)
 except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError):return []
 return [{**item,'url':'/v1/model-lab/experiments/'+row['id']+'/artifacts/'+item['filename']}for item in rows]

def read(row,filename,*,conn=None):
 if not NAME.fullmatch(filename):fail(404,'model_lab_artifact_unavailable','This artifact is unavailable.')
 if row.get('operation')=='production_evaluation':
  try:
   if conn is None or filename not in {'baseline.mp4','candidate.mp4'}:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_NAME')
   selected=next((item for item in _production_files(conn,row)if item[0]['filename']==filename),None)
   if selected is None:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_UNAVAILABLE')
   entry,asset=selected
   from .assets import plaintext
   with plaintext(asset)as path:
    with path.open('rb')as stream:raw=stream.read(entry['size_bytes']+1)
   if len(raw)!=entry['size_bytes']or hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise ValueError('MODEL_LAB_PRODUCTION_ARTIFACT_BYTES')
   return entry,raw
  except(HTTPException,OSError,ValueError,KeyError,TypeError):fail(404,'model_lab_artifact_unavailable','This retained private MP4 is unavailable or its immutable proof changed.')
 try:
  with directory(row)as fd:
   entry=next((item for item in _manifest(fd,row)if item['filename']==filename),None)
   if not entry:raise ValueError('MODEL_LAB_ARTIFACT_UNKNOWN')
   raw=_read(fd,filename,MAX_FILE)
   if len(raw)!=entry['size_bytes']or hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise ValueError('MODEL_LAB_ARTIFACT_CHANGED')
 except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError):fail(404,'model_lab_artifact_unavailable','This artifact is unavailable or its immutable checksum changed.')
 return entry,raw
