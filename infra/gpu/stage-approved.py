"""Stage fixed, explicitly approved public snapshots; never accepts arbitrary repos."""
import argparse,concurrent.futures,hashlib,json,os,shutil,urllib.request
from pathlib import Path
PROFILES={
 'moss-effects':('OpenMOSS-Team/MOSS-SoundEffect','1cc77ff2357c8aa8f95fd0c6512cf3cf65860d6e','apache-2.0',17_000_000_000),
 'moss-codec':('OpenMOSS-Team/MOSS-Audio-Tokenizer','3cd226ba2947efa357ef453bcad111b6eafba782','apache-2.0',7_200_000_000),
 'qwen38-27b-fp8':('Qwen/Qwen3.8-27B-FP8','c3a462cc3d38cf351f3b26cbd763469eeb74ef81','apache-2.0',31_000_000_000),
 'qwen38-27b':('Qwen/Qwen3.8-27B','37561816e66b5b9153b1b64c10968c18c1e6f4a0','apache-2.0',60_000_000_000),
 'acestep15':('ACE-Step/Ace-Step1.5','19671f406d603126926c1b7e2adc169acbcade22','mit',7_000_000_000),
 'kandinsky6-lite':('kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers','4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81','mit',28_000_000_000),
}
ROOT=Path('/raid/arup/.cache/tulshe-models')
def main(profile):
 repo,revision,license_,cap=PROFILES[profile]
 metadata=json.load(urllib.request.urlopen('https://huggingface.co/api/models/'+repo+'/revision/'+revision+'?blobs=true',timeout=30))
 if metadata['sha']!=revision or metadata.get('gated') or metadata.get('cardData',{}).get('license')!=license_:raise ValueError('Checkpoint rights/access mismatch')
 rows=[r for r in metadata['siblings'] if not r['rfilename'].startswith(('assets/','.gitattributes')) and (profile!='acestep15' or not r['rfilename'].startswith('acestep-5Hz-lm-'))]
 total=sum(r['size'] for r in rows)
 if total>cap:raise ValueError('Explicit staging byte cap exceeded')
 folder=ROOT/repo.split('/')[-1]/revision;folder.mkdir(parents=True,exist_ok=True)
 if shutil.disk_usage(folder).free<total+10_000_000_000:raise ValueError('Insufficient reserved staging disk')
 def download(row):
  name=row['rfilename'];target=folder/name
  if not target.resolve().is_relative_to(folder.resolve()):raise ValueError('Unsafe snapshot path')
  target.parent.mkdir(parents=True,exist_ok=True);expected=row.get('lfs',{}).get('sha256')
  def verify(path):
   sha=hashlib.sha256();git=hashlib.sha1(b'blob '+str(row['size']).encode()+b'\0');size=0
   with path.open('rb') as stream:
    for data in iter(lambda:stream.read(4*1024*1024),b''):sha.update(data);git.update(data);size+=len(data)
   if size!=row['size'] or (expected and sha.hexdigest()!=expected) or (not expected and git.hexdigest()!=row['blobId']):raise ValueError('Pinned file digest mismatch: '+name)
   return {'path':name,'size_bytes':size,'sha256':sha.hexdigest(),'upstream_sha256':expected,'git_blob':row['blobId']}
  if target.exists():return verify(target)
  partial=target.with_suffix(target.suffix+'.partial');offset=partial.stat().st_size if partial.exists() else 0
  request=urllib.request.Request('https://huggingface.co/'+repo+'/resolve/'+revision+'/'+name,headers={'Range':'bytes='+str(offset)+'-'} if offset else {})
  with urllib.request.urlopen(request,timeout=180) as response:
   append=offset and response.status==206
   with partial.open('ab' if append else 'wb') as stream:
    for chunk in iter(lambda:response.read(4*1024*1024),b''):stream.write(chunk)
  result=verify(partial);os.replace(partial,target);return result
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:records=list(pool.map(download,rows))
 records.sort(key=lambda r:r['path']);digest=hashlib.sha256(json.dumps(records,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 manifest={'profile':profile,'model_id':repo,'upstream_revision':revision,'license':license_,'gated':False,'files':records,'bytes':total,'checkpoint_digest':digest}
 (folder/'snapshot-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 print(json.dumps({k:v for k,v in manifest.items() if k!='files'},indent=2),flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('profile',choices=list(PROFILES));main(p.parse_args().profile)
