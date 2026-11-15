"""Bounded, immutable, ungated Diffusers snapshot download with upstream checksums."""
import argparse,concurrent.futures,hashlib,json,os,urllib.parse,urllib.request
from pathlib import Path
MODELS={'flux-klein':('black-forest-labs/FLUX.2-klein-4B','e7b7dc27f91deacad38e78976d1f2b499d76a294',17000000000),'z-turbo':('Tongyi-MAI/Z-Image-Turbo','f332072aa78be7aecdf3ee76d5c247082da564a6',34000000000)}
def download(model,destination):
 repo,revision,cap=MODELS[model]
 meta=json.load(urllib.request.urlopen(f'https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true',timeout=30))
 if meta.get('gated') or meta.get('private') or meta.get('sha')!=revision:raise ValueError('Only the pinned public ungated model is permitted')
 rows=[r for r in meta['siblings'] if r['rfilename'] in ['model_index.json','LICENSE.md','LICENSE','README.md'] or r['rfilename'].split('/')[0] in {'scheduler','text_encoder','tokenizer','transformer','vae'} and r['rfilename'].endswith(('.json','.txt','.jinja','.safetensors'))]
 if sum(r['size'] for r in rows)>cap:raise ValueError('Snapshot exceeds declared download ceiling')
 root=Path(destination).resolve();root.mkdir(parents=True,exist_ok=True)
 def fetch(row):
  target=(root/row['rfilename']).resolve()
  if not target.is_relative_to(root):raise ValueError('Invalid model path')
  target.parent.mkdir(parents=True,exist_ok=True)
  sha=row.get('lfs',{}).get('sha256');git=row.get('blobId')
  def valid():
   if not target.exists() or target.stat().st_size!=row['size']:return False
   if sha:
    with open(target,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==sha
   data=target.read_bytes();return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==git
  if not valid():
   temp=target.with_suffix(target.suffix+'.partial')
   with urllib.request.urlopen(f'https://huggingface.co/{repo}/resolve/{revision}/'+urllib.parse.quote(row['rfilename']),timeout=180) as response,open(temp,'wb') as f:
    total=0
    while block:=response.read(8*1024*1024):
     total+=len(block)
     if total>row['size']:raise ValueError('File exceeds upstream size')
     f.write(block)
   os.replace(temp,target)
   if not valid():target.unlink(missing_ok=True);raise ValueError('Model checksum mismatch')
  with open(target,'rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
  print(json.dumps({'file':row['rfilename'],'bytes':row['size'],'sha256':actual}),flush=True)
  return {'file':row['rfilename'],'size_bytes':row['size'],'sha256':actual}
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:files=list(pool.map(fetch,rows))
 snapshot={'model_id':repo,'upstream_revision':revision,'license':'Apache-2.0','gated':False,'files':sorted(files,key=lambda x:x['file']),'total_bytes':sum(x['size_bytes'] for x in files)}
 snapshot['checkpoint_digest']=hashlib.sha256(json.dumps(snapshot['files'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
 (root/'tulshe-snapshot.json').write_text(json.dumps(snapshot,indent=2)+'\n');return snapshot
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--model',choices=MODELS,required=True);p.add_argument('--destination',required=True);a=p.parse_args();print(json.dumps(download(a.model,a.destination),indent=2))
