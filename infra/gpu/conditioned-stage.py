#!/usr/bin/env python3
"""Stage the approved full public Wan snapshot; never executes model code."""
import concurrent.futures,hashlib,json,os,shutil,time,urllib.parse,urllib.request
from pathlib import Path

REPO='Wan-AI/Wan2.2-S2V-14B'
REVISION='dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b'
ROOT=Path('/raid/arup/.cache/tulshe-models/Wan2.2-S2V-14B')/REVISION
MAX_BYTES=50_000_000_000

def stage():
 started=time.monotonic()
 metadata=json.load(urllib.request.urlopen(f'https://huggingface.co/api/models/{REPO}/revision/{REVISION}?blobs=true',timeout=30))
 if metadata.get('sha')!=REVISION or metadata.get('private') or metadata.get('gated') or metadata.get('cardData',{}).get('license')!='apache-2.0':raise ValueError('Exact public snapshot rights/access mismatch')
 rows=metadata['siblings'];total=sum(row['size'] for row in rows)
 ROOT.mkdir(parents=True,exist_ok=True)
 if total>MAX_BYTES or shutil.disk_usage(ROOT).free<total+10_000_000_000:raise ValueError('Bounded full snapshot disk budget exceeded')
 def fetch(row):
  name=row['rfilename'];target=ROOT/name
  if not isinstance(name,str) or Path(name).is_absolute() or '..' in Path(name).parts or not target.resolve().is_relative_to(ROOT.resolve()):raise ValueError('Unsafe snapshot file path')
  target.parent.mkdir(parents=True,exist_ok=True)
  expected=row.get('lfs',{}).get('sha256')
  def verify(path):
   size=0;sha=hashlib.sha256();git=hashlib.sha1(b'blob '+str(row['size']).encode()+b'\0')
   with path.open('rb') as stream:
    for data in iter(lambda:stream.read(8*1024*1024),b''):size+=len(data);sha.update(data);git.update(data)
   if size!=row['size'] or expected and sha.hexdigest()!=expected or not expected and git.hexdigest()!=row['blobId']:raise ValueError('Exact upstream file checksum mismatch: '+name)
   return {'path':name,'size_bytes':size,'sha256':sha.hexdigest(),'upstream_sha256':expected,'git_blob':row['blobId']}
  if target.exists():return verify(target)
  partial=target.with_suffix(target.suffix+'.partial');offset=partial.stat().st_size if partial.exists() else 0
  if offset>row['size']:raise ValueError('Partial file exceeds declared byte bound')
  if partial.exists() and offset==row['size']:
   result=verify(partial);os.replace(partial,target);return result
  url=f'https://huggingface.co/{REPO}/resolve/{REVISION}/'+urllib.parse.quote(name,safe='/')
  request=urllib.request.Request(url,headers={'Range':f'bytes={offset}-'} if offset else {})
  with urllib.request.urlopen(request,timeout=180) as response:
   append=offset and response.status==206;written=offset if append else 0
   with partial.open('ab' if append else 'wb') as stream:
    for data in iter(lambda:response.read(8*1024*1024),b''):
     written+=len(data)
     if written>row['size']:raise ValueError('Upstream file exceeds declared byte bound')
     stream.write(data)
    stream.flush();os.fsync(stream.fileno())
  result=verify(partial);os.replace(partial,target)
  print(json.dumps({'file':name,'bytes':result['size_bytes'],'verified':True}),flush=True)
  return result
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:files=list(pool.map(fetch,rows))
 files.sort(key=lambda row:row['path'])
 manifest={'profile':'wan22-performer-full','model_id':REPO,'upstream_revision':REVISION,'license':'apache-2.0','gated':False,'full_snapshot':True,'files':files,'bytes':total,'checkpoint_digest':hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'staging_seconds':time.monotonic()-started}
 (ROOT/'snapshot-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 print(json.dumps({key:value for key,value in manifest.items() if key!='files'},indent=2),flush=True)
 return manifest

if __name__=='__main__':stage()
