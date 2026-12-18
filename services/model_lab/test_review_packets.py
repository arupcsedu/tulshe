import hashlib
import json
from pathlib import Path
import zipfile
import pytest
from ml.ltx_lab.kubric import digest,packed
from . import review_packets as r

def packet(tmp_path,*,extra=None,patch=None):
 tmp_path.chmod(0o700);folder=tmp_path/r.NAME;folder.mkdir(mode=0o700)
 data=b'Blank source review form; no human decisions.'
 payloads={'review-blank.json':data,'NOTICE.md':b'Synthetic attribution fixture.','Licenses/CC-BY-4.0.txt':b'Synthetic license fixture.','source-provenance.json':b'{}'}
 files={name:{'sha256':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw)}for name,raw in payloads.items()}
 notices={}
 for key,name in [('attribution','NOTICE.md'),('license','Licenses/CC-BY-4.0.txt'),('provenance','source-provenance.json')]:notices.update({key+'_path':name,key+'_sha256':files[name]['sha256']})
 value={'schema_version':'kubric-camera-caption-review-packet-v1','dataset_manifest_digest':'a'*64,'source_split':'validation_only','test_examples':0,'human_verdicts_supplied':0,'examples':12,'review_windows':24,'files':files,'notices':notices,**(patch or {})}
 value['packet_digest']=digest(value);meta=packed(value);(folder/'packet.json').write_bytes(meta);(folder/'packet.json').chmod(0o600)
 with zipfile.ZipFile(tmp_path/(r.NAME+'.zip'),'w')as z:
  z.writestr('packet.json',meta)
  for name,raw in payloads.items():z.writestr(name,raw)
  if extra:z.writestr(*extra)
 (tmp_path/(r.NAME+'.zip')).chmod(0o600)
 return value

def test_private_packet_is_dataset_bound_checksums_all_files_and_records_no_human_approval(tmp_path):
 value=packet(tmp_path);entry,raw=r.read(tmp_path,'a'*64)
 assert entry['human_reviews']==0 and entry['packet_digest']==value['packet_digest']
 assert entry['sha256']==hashlib.sha256(raw).hexdigest()
 assert r.summary(tmp_path,'a'*64,'campaign_1')['url']=='/v1/model-lab/curriculum/campaigns/campaign_1/review-packet'
 assert r.summary(tmp_path,'b'*64,'campaign_1')is None

@pytest.mark.parametrize('patch',[{'source_split':'test'},{'test_examples':1},{'human_verdicts_supplied':1},{'examples':True},{'review_windows':[17,49]},{'review_windows':0}])
def test_packet_cannot_smuggle_test_data_or_claim_supplied_human_verdicts(tmp_path,patch):
 packet(tmp_path,patch=patch)
 assert r.summary(tmp_path,'a'*64,'campaign_1')is None

@pytest.mark.parametrize('name',['extra.txt','../secret','/absolute'])
def test_extra_archive_members_are_never_downloaded(tmp_path,name):
 packet(tmp_path,extra=(name,b'not-in-manifest'))
 with pytest.raises(ValueError):r.read(tmp_path,'a'*64)

def test_public_or_replaced_archive_is_unavailable(tmp_path):
 packet(tmp_path);archive=tmp_path/(r.NAME+'.zip');archive.chmod(0o644)
 assert r.summary(tmp_path,'a'*64,'campaign_1')is None
 archive.chmod(0o600);archive.write_bytes(b'corrupted')
 assert r.summary(tmp_path,'a'*64,'campaign_1')is None

def test_symlinked_archive_is_unavailable(tmp_path):
 packet(tmp_path);archive=tmp_path/(r.NAME+'.zip');saved=tmp_path/'saved.zip';archive.rename(saved);archive.symlink_to(saved)
 assert r.summary(tmp_path,'a'*64,'campaign_1')is None

def test_packet_without_attribution_and_license_inventory_is_unavailable(tmp_path):
 packet(tmp_path,patch={'notices':{}})
 assert r.summary(tmp_path,'a'*64,'campaign_1')is None
