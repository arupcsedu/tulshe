"""Stage only explicit ungated immutable safetensors/tokenizer files."""
import argparse,concurrent.futures,hashlib,json,os
from pathlib import Path
import urllib.request,urllib.parse
from .pins import MODELS

def stage(profile,destination,max_bytes=1400000000):
 pin=MODELS[profile];repo=pin['model_id'];revision=pin['revision'];encoded=urllib.parse.quote(repo,safe='/')
 with urllib.request.urlopen(f'https://huggingface.co/api/models/{encoded}/revision/{revision}?blobs=true',timeout=30) as response:metadata=json.load(response)
 if metadata.get('sha')!=revision or metadata.get('gated') or metadata.get('private'):raise ValueError('Only the pinned public ungated model may be staged')
 rows=[r for r in metadata['siblings'] if '/' not in r['rfilename'] and (r['rfilename'].endswith(('.safetensors','.json','.txt','.jinja')) or r['rfilename'] in {'README.md','LICENSE'})]
 if sum(r['size'] for r in rows)>max_bytes:raise ValueError('Model exceeds the approved download bound')
 destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
 def fetch(row):
  name=row['rfilename']
  if '..' in name or '\\' in name:raise ValueError('Unexpected model filename')
  path=destination/name
  def verified():
   if not path.is_file() or path.stat().st_size!=row['size']:return False
   with path.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
   expected=row.get('lfs',{}).get('sha256')
   if expected:return sha==expected
   data=path.read_bytes();return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==row.get('blobId')
  if not verified():
   temp=path.with_name(path.name+'.partial')
   req=urllib.request.Request(f'https://huggingface.co/{encoded}/resolve/{revision}/'+urllib.parse.quote(name),headers={'User-Agent':'Tulshe-isolated-retrieval-staging/1.0'})
   with urllib.request.urlopen(req,timeout=120) as incoming,temp.open('wb') as outgoing:
    size=0
    while block:=incoming.read(4*1024*1024):
     size+=len(block)
     if size>row['size']:raise ValueError('Model file exceeds declared size')
     outgoing.write(block)
   os.replace(temp,path)
   if not verified():path.unlink(missing_ok=True);raise ValueError('Model hash verification failed')
  with path.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
  return {'file':name,'size_bytes':path.stat().st_size,'sha256':sha}
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:files=sorted(pool.map(fetch,rows),key=lambda x:x['file'])
 result={'model_id':repo,'upstream_revision':revision,'files':files,'total_bytes':sum(x['size_bytes'] for x in files),'license':pin['license']}
 result['checkpoint_digest']=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 (destination/'snapshot-manifest.json').write_text(json.dumps(result,indent=2)+'\n');return result
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('profile',choices=MODELS);p.add_argument('--destination',required=True);a=p.parse_args()
 result=stage(a.profile,a.destination);print(json.dumps({k:v for k,v in result.items() if k!='files'},indent=2))
