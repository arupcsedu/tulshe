"""Artifact custody tests use tiny CPU bytes, not native model outputs."""
import hashlib
import json
from pathlib import Path
import pytest
from fastapi import HTTPException
from . import model_lab_artifacts as a, config

@pytest.fixture
def artifact(tmp_path,monkeypatch):
 monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
 row={'id':'lab-test','workspace_id':'workspace','config_sha256':'c'*64,'config':{'evaluation':{'samples':[{'id':'heldout-0-seed-42','seed':42}]},'parameters':{'max_storage_bytes':1024*1024}}}
 root=tmp_path/'model-lab';root.mkdir(mode=0o700);folder=root/row['id'];folder.mkdir(mode=0o700);folder=folder/'artifacts';folder.mkdir(mode=0o700)
 raw=b'GIF89a CPU custody fixture';filename='baseline.gif';file=folder/filename;file.write_bytes(raw);file.chmod(0o600)
 entry={'filename':filename,'sha256':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw),'mime_type':'image/gif','role':'baseline-preview','variant':'baseline','sample_id':'heldout-0-seed-42','seed':42}
 manifest={'schema_version':'ltx-model-lab-artifacts-v1','experiment_id':row['id'],'workspace_id':row['workspace_id'],'config_sha256':row['config_sha256'],'files':[entry]}
 path=folder/'manifest.json';path.write_text(json.dumps(manifest));path.chmod(0o600)
 return row,folder,manifest,raw

def save(folder,value):
 path=folder/'manifest.json';path.write_text(json.dumps(value));path.chmod(0o600)

def test_metadata_exposes_only_relative_authenticated_urls_and_hash(artifact):
 row,folder,manifest,raw=artifact;public=a.public(row)
 assert public[0]['url']=='/v1/model-lab/experiments/lab-test/artifacts/baseline.gif'
 assert str(folder)not in json.dumps(public)
 entry,result=a.read(row,'baseline.gif');assert result==raw and entry['sha256']==hashlib.sha256(raw).hexdigest()

@pytest.mark.parametrize('field,value',[('workspace_id','foreign'),('config_sha256','f'*64),('experiment_id','lab-unrelated')])
def test_manifest_cannot_cross_workspace_or_experiment(artifact,field,value):
 row,folder,manifest,_=artifact;manifest[field]=value;save(folder,manifest)
 assert a.public(row)==[]
 with pytest.raises(HTTPException):a.read(row,'baseline.gif')

@pytest.mark.parametrize('field,value',[('sample_id','foreign-sample'),('seed',43),('variant','unrelated'),('filename','../secret'),('mime_type','text/html'),('size_bytes',a.MAX_FILE+1)])
def test_unsafe_or_unpaired_artifact_rejected(artifact,field,value):
 row,folder,manifest,_=artifact;manifest['files'][0][field]=value;save(folder,manifest)
 assert a.public(row)==[]

def test_original_file_or_symlink_substitution_cannot_be_served(artifact,tmp_path):
 row,folder,_,_=artifact;(folder/'baseline.gif').write_bytes(b'GIF89a changed fixture')
 with pytest.raises(HTTPException):a.read(row,'baseline.gif')
 (folder/'baseline.gif').unlink();target=tmp_path/'outside';target.write_bytes(b'private secret');(folder/'baseline.gif').symlink_to(target)
 assert a.public(row)==[]
 with pytest.raises(HTTPException):a.read(row,'baseline.gif')

def test_group_readable_artifacts_and_symlinked_directories_are_rejected(artifact,tmp_path):
 row,folder,_,_=artifact;(folder/'baseline.gif').chmod(0o644)
 assert a.public(row)==[]
 (folder/'baseline.gif').chmod(0o600);folder.rename(folder.with_name('real-artifacts'));folder.symlink_to(folder.with_name('real-artifacts'),target_is_directory=True)
 assert a.public(row)==[]

def test_checksum_change_same_length_is_checked_on_download(artifact):
 row,folder,_,raw=artifact;(folder/'baseline.gif').write_bytes(b'x'*len(raw))
 with pytest.raises(HTTPException):a.read(row,'baseline.gif')
