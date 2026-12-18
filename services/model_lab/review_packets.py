"""Bounded, checksum-verified source-review downloads; no human decisions."""
import hashlib
import io
import json
import os
from pathlib import Path,PurePosixPath
import stat
import zipfile

NAME='review-packet-camera-v3'
LIMIT=64*1024**2

def _read(path,maximum):
 path=Path(path)
 if any(p.is_symlink()for p in [path,*path.parents]):raise ValueError('REVIEW_PACKET_SCOPE')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,'rb')as stream:
  before=os.fstat(stream.fileno())
  if not stat.S_ISREG(before.st_mode)or before.st_uid!=os.getuid()or before.st_mode&0o077 or before.st_nlink!=1 or not 0<before.st_size<=maximum:raise ValueError('REVIEW_PACKET_PRIVATE_FILE')
  raw=stream.read(maximum+1);after=os.fstat(stream.fileno())
 if len(raw)!=before.st_size or(before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('REVIEW_PACKET_CHANGED')
 return raw

def read(root,dataset_digest):
 from ml.ltx_lab.kubric import digest
 root=Path(root)
 if not root.is_absolute():raise ValueError('REVIEW_PACKET_SCOPE')
 metadata=_read(root/NAME/'packet.json',1024**2);packet=json.loads(metadata)
 if (type(packet)is not dict or packet.get('schema_version')!='kubric-camera-caption-review-packet-v1'
  or packet.get('dataset_manifest_digest')!=dataset_digest or packet.get('source_split')!='validation_only'
  or packet.get('test_examples')!=0 or packet.get('human_verdicts_supplied')!=0
  or type(packet.get('examples'))is not int or not 1<=packet['examples']<=128
  or type(packet.get('review_windows'))is not int or not 1<=packet['review_windows']<=256
  or packet.get('packet_digest')!=digest({k:v for k,v in packet.items()if k!='packet_digest'})
  or type(packet.get('files'))is not dict or not 1<=len(packet['files'])<=127):raise ValueError('REVIEW_PACKET_MANIFEST')
 notices=packet.get('notices',{})
 if type(notices)is not dict:raise ValueError('REVIEW_PACKET_NOTICES')
 for key,name in [('attribution','NOTICE.md'),('license','Licenses/CC-BY-4.0.txt'),('provenance','source-provenance.json')]:
  if name not in packet['files']or notices.get(key+'_path')!=name or notices.get(key+'_sha256')!=packet['files'][name].get('sha256'):raise ValueError('REVIEW_PACKET_NOTICES')
 raw=_read(root/(NAME+'.zip'),LIMIT)
 with zipfile.ZipFile(io.BytesIO(raw))as zipped:
  entries=zipped.infolist();expected=set(packet['files'])|{'packet.json'}
  if len(entries)!=len(expected)or {x.filename for x in entries}!=expected or sum(x.file_size for x in entries)>LIMIT:raise ValueError('REVIEW_PACKET_FILES')
  for entry in entries:
   rel=PurePosixPath(entry.filename)
   if rel.is_absolute()or '..'in rel.parts or entry.is_dir()or entry.flag_bits&1 or stat.S_ISLNK(entry.external_attr>>16):raise ValueError('REVIEW_PACKET_MEMBER')
   data=zipped.read(entry)
   if entry.filename=='packet.json':
    if data!=metadata:raise ValueError('REVIEW_PACKET_MANIFEST_CHANGED')
   else:
    claimed=packet['files'][entry.filename]
    if len(data)!=claimed['size_bytes']or hashlib.sha256(data).hexdigest()!=claimed['sha256']:raise ValueError('REVIEW_PACKET_CHECKSUM')
 entry={'filename':NAME+'.zip','mime_type':'application/zip','size_bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'packet_digest':packet['packet_digest'],'examples':packet['examples'],'review_windows':packet['review_windows'],'human_reviews':0,'purpose':'Source camera/caption/timing review; not model-quality approval.'}
 return entry,raw

def summary(root,dataset_digest,campaign_id):
 try:
  entry,_=read(root,dataset_digest)
 except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile):return None
 return {**entry,'url':'/v1/model-lab/curriculum/campaigns/'+campaign_id+'/review-packet'}
