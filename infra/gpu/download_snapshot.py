#!/usr/bin/env python3
"""Download only an explicit ungated immutable snapshot with checksum+size caps."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import urllib.parse
import urllib.request

def download(repo,revision,destination,max_bytes=21000000000):
    if len(revision)!=40 or any(c not in '0123456789abcdef' for c in revision):raise ValueError('An immutable upstream commit is required')
    encoded=urllib.parse.quote(repo,safe='/')
    metadata=json.load(urllib.request.urlopen(f'https://huggingface.co/api/models/{encoded}/revision/{revision}?blobs=true',timeout=30))
    if metadata.get('sha')!=revision or metadata.get('gated') or metadata.get('private'):raise ValueError('Only the explicitly pinned ungated public snapshot is allowed')
    rows=[row for row in metadata['siblings'] if row['rfilename'].endswith(('.safetensors','.json','.txt','.jinja')) or row['rfilename'] in ['LICENSE','README.md']]
    if sum(row['size'] for row in rows)>max_bytes:raise ValueError('Snapshot exceeds bounded download budget')
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    def fetch(row):
        name=row['rfilename']
        if '/' in name or '..' in name:raise ValueError('Unexpected nested model path')
        target=destination/name;expected=row.get('lfs',{}).get('sha256');expected_git=row.get('blobId')
        def verify():
            if not target.exists() or target.stat().st_size!=row['size']:return False
            if expected:
                with open(target,'rb') as file:return hashlib.file_digest(file,'sha256').hexdigest()==expected
            data=target.read_bytes()
            return expected_git is not None and hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==expected_git
        if not verify():
            temp=target.with_suffix(target.suffix+'.partial')
            request=urllib.request.Request(f'https://huggingface.co/{encoded}/resolve/{revision}/'+urllib.parse.quote(name),headers={'User-Agent':'Tulshe-local-qualification/1.0'})
            with urllib.request.urlopen(request,timeout=120) as response,open(temp,'wb') as output:
                total=0
                while block:=response.read(8*1024*1024):
                    total+=len(block)
                    if total>row['size']:raise ValueError('Upstream file exceeds declared size')
                    output.write(block)
            os.replace(temp,target)
            if not verify():target.unlink(missing_ok=True);raise ValueError('Snapshot integrity check failed: '+name)
        with open(target,'rb') as file:
            checksum=hashlib.file_digest(file,'sha256').hexdigest()
        print(json.dumps({'file':name,'bytes':row['size'],'sha256':checksum,'verified':True}),flush=True)
        return {'file':name,'size_bytes':row['size'],'sha256':checksum}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(fetch,rows))
    manifest={'model_id':repo,'upstream_revision':revision,'gated':False,'files':sorted(results,key=lambda x:x['file']),'total_bytes':sum(x['size_bytes'] for x in results)}
    manifest['checkpoint_digest']=hashlib.sha256(json.dumps(manifest['files'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    (destination/'tulshe-snapshot.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--repo',required=True);p.add_argument('--revision',required=True);p.add_argument('--destination',required=True);p.add_argument('--max-bytes',type=int,default=21000000000);a=p.parse_args()
    print(json.dumps(download(a.repo,a.revision,a.destination,a.max_bytes),indent=2))
