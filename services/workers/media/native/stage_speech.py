"""Stage only the fixed ungated Apache2 Qwen stock-voice checkpoint."""
import concurrent.futures,hashlib,json,os,urllib.request
from pathlib import Path
MODEL='Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice'
REVISION='85e237c12c027371202489a0ec509ded67b5e4b5'
DEST=Path('/raid/arup/.cache/tulshe-models/Qwen3-TTS-0.6B-CustomVoice')/REVISION

def main():
 metadata=json.load(urllib.request.urlopen('https://huggingface.co/api/models/'+MODEL+'/revision/'+REVISION+'?blobs=true',timeout=30))
 if metadata['sha']!=REVISION or metadata.get('gated') or metadata.get('cardData',{}).get('license')!='apache-2.0':raise ValueError('Checkpoint rights/access changed')
 files=[row for row in metadata['siblings'] if row['rfilename'] not in {'.gitattributes'}]
 if sum(f['size'] for f in files)>3_000_000_000:raise ValueError('Download cap exceeded')
 DEST.mkdir(parents=True,exist_ok=True)
 def download(row):
  name=row['rfilename'];target=DEST/name;target.parent.mkdir(parents=True,exist_ok=True)
  expected=row.get('lfs',{}).get('sha256');blob=row['blobId']
  def check(path):
   sha=hashlib.sha256();git=hashlib.sha1(b'blob '+str(row['size']).encode()+b'\0');size=0
   with path.open('rb') as stream:
    for data in iter(lambda:stream.read(4*1024*1024),b''):sha.update(data);git.update(data);size+=len(data)
   if size!=row['size'] or (expected and sha.hexdigest()!=expected) or (not expected and git.hexdigest()!=blob):raise ValueError('Pinned file digest mismatch: '+name)
   return {'path':name,'size_bytes':size,'sha256':sha.hexdigest(),'upstream_sha256':expected,'git_blob':blob}
  if target.exists():return check(target)
  tmp=target.with_suffix(target.suffix+'.partial')
  with urllib.request.urlopen('https://huggingface.co/'+MODEL+'/resolve/'+REVISION+'/'+name,timeout=120) as source,tmp.open('wb') as out:
   for data in iter(lambda:source.read(4*1024*1024),b''):out.write(data)
  record=check(tmp);os.replace(tmp,target);return record
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:records=list(pool.map(download,files))
 records.sort(key=lambda row:row['path']);digest=hashlib.sha256(json.dumps(records,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 manifest={'model_id':MODEL,'upstream_revision':REVISION,'license':'Apache-2.0','gated':False,'files':records,'checkpoint_digest':digest,'bytes':sum(r['size_bytes'] for r in records)}
 (DEST/'snapshot-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps({k:v for k,v in manifest.items() if k!='files'},indent=2))
if __name__=='__main__':main()
