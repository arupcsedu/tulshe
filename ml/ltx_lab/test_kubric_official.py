"""Synthetic archive/metadata tests; no network, models or source media."""
from copy import deepcopy
import io
import json
from pathlib import Path
import tarfile

import pytest

from . import kubric_official as k


def archive(path, entries):
    with tarfile.open(path, 'w:gz') as stream:
        for name, raw, kind in entries:
            member = tarfile.TarInfo(name); member.type = kind; member.size = len(raw)
            if kind == tarfile.SYMTYPE: member.linkname = '/outside'
            stream.addfile(member, io.BytesIO(raw) if kind == tarfile.REGTYPE else None)


@pytest.mark.parametrize('name,kind', [('../outside',tarfile.REGTYPE),
    ('/Kubric5D_val/scn09600/metadata.json',tarfile.REGTYPE),
    ('Kubric5D_val/scn00000/metadata.json',tarfile.REGTYPE),
    ('Kubric5D_test/scn09800/metadata.json',tarfile.REGTYPE),
    ('Kubric5D_val/scn09600/rgb/cam16.mp4',tarfile.REGTYPE),
    ('Kubric5D_val/scn09600/rgb/cam00.mp4',tarfile.SYMTYPE),
    ('Kubric5D_val/scn09600/rgb/cam00.mp4',tarfile.LNKTYPE),
    ('Kubric5D_val/./scn09600/metadata.json',tarfile.REGTYPE),
    ('Kubric5D_val/scn09600/extra.bin',tarfile.REGTYPE)])
def test_unsafe_or_wrong_split_members_never_survive(tmp_path,name,kind):
    incoming=tmp_path/'bad.gz';archive(incoming,[(name,b'x',kind)])
    target=tmp_path/'extracted'
    with pytest.raises(ValueError):k.extract_validation(incoming,target)
    assert not target.exists() and not (tmp_path/'outside').exists()


def test_duplicate_and_expansion_limits_remove_only_new_staging(tmp_path,monkeypatch):
    incoming=tmp_path/'duplicate.gz';member=('Kubric5D_val/scn09600/metadata.json',b'abc',tarfile.REGTYPE)
    archive(incoming,[member,member]);target=tmp_path/'new'
    with pytest.raises(ValueError,match='UNSAFE_ARCHIVE'):k.extract_validation(incoming,target)
    assert not target.exists()
    archive(incoming,[member]);monkeypatch.setitem(k.CAPS,'expanded_bytes',2)
    with pytest.raises(ValueError,match='EXPANSION_CAP'):k.extract_validation(incoming,target)
    assert not target.exists()


def test_existing_or_linked_target_is_never_overwritten(tmp_path):
    target=tmp_path/'original';target.mkdir();(target/'preserved').write_bytes(b'original')
    with pytest.raises(ValueError,match='TARGET_EXISTS'):k.extract_validation(tmp_path/'absent',target)
    link=tmp_path/'link';link.symlink_to(target,target_is_directory=True)
    with pytest.raises(ValueError,match='TARGET_EXISTS'):k.extract_validation(tmp_path/'absent',link)
    assert (target/'preserved').read_bytes()==b'original'


@pytest.mark.parametrize('bad',[b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":Infinity}',b'[]'])
def test_ambiguous_or_nonfinite_json_rejected(bad):
    with pytest.raises(ValueError):k.document(bad)


@pytest.mark.parametrize('rate',[10,24])
def test_source_metadata_clock_is_preserved_instead_of_replaced_by_readme(rate):
    value={'cameras':[f'cam{i:02d}'for i in range(16)],'resolution':[384,576],
        'framerate':rate,'num_frames':60,'info':{'raw_id':'scn09600'},
        'extrinsics':{'transform':'cam2world','metric':False}}
    assert k.scene_metadata(k.tiny.packed(value),'scn09600')['framerate']==rate
    value['framerate']=True
    with pytest.raises(ValueError,match='METADATA_SCHEMA'):k.scene_metadata(k.tiny.packed(value),'scn09600')


def test_metadata_reader_rejects_public_hardlinked_symlinked_files(tmp_path):
    path=tmp_path/'private';path.write_bytes(b'{}');path.chmod(0o600)
    assert k.read_private(path)==b'{}'
    link=tmp_path/'symlink';link.symlink_to(path)
    with pytest.raises(ValueError):k.read_private(link)
    hard=tmp_path/'hard';hard.hardlink_to(path)
    with pytest.raises(ValueError):k.read_private(path)
    hard.unlink();path.chmod(0o644)
    with pytest.raises(ValueError):k.read_private(path)


class Response(io.BytesIO):
    status=200
    def __init__(self,raw,url,*,length=None):
        super().__init__(raw);self.url=url;self.headers={'Content-Length':str(len(raw))if length is None else length}
    def geturl(self):return self.url


@pytest.mark.parametrize('fault',['overflow','wrong_length','wrong_hash','redirect'])
def test_fetch_enforces_size_sha_and_origin_before_acceptance(tmp_path,monkeypatch,fault):
    url='https://publisher.example/file';raw=b'1234'
    response=Response(raw,'https://other.example/file'if fault=='redirect'else url,
        length='3'if fault=='wrong_length'else'4')
    monkeypatch.setattr(k,'_open',lambda *_a,**_kw:response)
    with pytest.raises(ValueError):k._fetch(url,3 if fault=='overflow'else 4,
        expected_sha='a'*64 if fault=='wrong_hash'else k._sha(raw),expected_size=4)


def test_no_test_download_or_import_without_canonical_callback(tmp_path,monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(k,'snapshot_sources',lambda _: {})
    monkeypatch.setattr(k,'_fetch',lambda *_a,**_kw:pytest.fail('No test archive request'))
    with pytest.raises(ValueError,match='CANONICAL_ADMISSION_REQUIRED'):k._download_split(tmp_path,'test')
    with pytest.raises(ValueError,match='CANONICAL_ADMISSION_REQUIRED'):k.import_sealed_test(tmp_path,authorize_test={})
    with pytest.raises(ValueError,match='CANONICAL_ADMISSION_BINDING'):k._test_admission(lambda **_: {'approved':True},{})
    inventory=k.test_inventory({})
    assert len(inventory['group_ids'])==200 and inventory['media_accessed']is False
    assert inventory['archive_bytes_verified']is False and inventory['final_cohort_frozen']is False


def test_exact_canonical_admission_is_required_before_test_body_fetch(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);sources={};seen=[]
    monkeypatch.setattr(k,'snapshot_sources',lambda _:sources)
    def authorize(**pins):
        seen.append('canonical_lookup')
        return {'schema_version':'ltx-canonical-heldout-read-admission-v1',**pins,
            'recorded_before_read':True,'cohort_digest':'a'*64,'receipt_sha256':'b'*64,
            'campaign_id':'campaign','head_epoch':1}
    def stop(*_a,**_kw):
        assert seen==['canonical_lookup'];seen.append('body_fetch');raise RuntimeError('synthetic bound')
    monkeypatch.setattr(k,'_fetch',stop)
    monkeypatch.setattr(k.shutil,'disk_usage',lambda _:type('Space',(),{'free':30*1024**3})())
    with pytest.raises(RuntimeError,match='synthetic bound'):k._download_split(tmp_path,'test',authorize_test=authorize)
    assert seen==['canonical_lookup','body_fetch']


def test_training_inventory_never_opens_any_training_media(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);ident='a'*64;folder=tmp_path/'imports'/ident;folder.mkdir(parents=True,mode=0o700)
    splits={}
    for split,start,count in [('train',0,70),('validation',70,15),('test',85,15)]:
        rows=[{'group_id':f'scn{i:05d}','split':split,'dataset_id':k.tiny.DATASET_ID,
            'sample_id':f'scn{i:05d}-cam00','provenance':{'metadata_sha256':k.tiny.digest({'scene':i}),
                'video_sha256':k.tiny.digest({'video':i}),'reference_dhash64':f'{i:016x}'},'video':'NEVER_OPEN'}for i in range(start,start+count)]
        raw=b''.join(k.tiny.packed(x)+b'\n'for x in rows);k.tiny._write(folder/(split+'.jsonl'),raw)
        splits[split]={'records_file':f'imports/{ident}/{split}.jsonl','sha256':k._sha(raw),'groups':count,'records':count}
    manifest={'dataset_id':k.tiny.DATASET_ID,'import_id':ident,'source':{'sha256':k.tiny.ARCHIVE_SHA256},'splits':splits}
    manifest['manifest_digest']=k.tiny.digest(manifest);k._new(folder/'manifest.json',manifest)
    monkeypatch.setattr(k.tiny,'verify_import',lambda *_:pytest.fail('Never reopen Tiny media'))
    got=k.training_inventory(tmp_path,ident,manifest['manifest_digest'])
    assert len(got['all_previously_designated_groups'])==100 and got['training_media_opened']is False


def test_revocation_is_append_only_and_separate_from_imported_bytes(tmp_path):
    tmp_path.chmod(0o700)
    first=k.revoke(tmp_path,'a'*64,'RIGHTS_REVIEW_PENDING',notice_url='https://publisher.example/notice')
    records=list((tmp_path/'revocations').iterdir());assert len(records)==1
    assert k.document(k.read_private(records[0]))==first
    assert first['future_use_blocked']is True
    with pytest.raises(ValueError):k.revoke(tmp_path,'a'*64,'private text',notice_url='file:///bad')


def test_redirect_handler_does_not_follow_an_unapproved_origin():
    assert k.NoRedirect().redirect_request(None,None,302,'found',{},'https://other.example')is None


def test_cross_import_overlap_uses_recorded_hashes_without_opening_pixels(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);path=tmp_path/'validation.jsonl'
    rows=[{'sample_id':'scn09600-cam00','provenance':{'video_sha256':'a'*64,'reference_dhash64':'0000000000000001'}}]
    k.tiny._write(path,b''.join(k.tiny.packed(x)+b'\n'for x in rows))
    training={'all_previously_designated_groups':['scn00000'],'source_fingerprints':['b'*64],
        'video_sha256':['a'*64],'perceptual_fingerprints':[{'sample_id':'scn00000-cam00',
            'group_id':'scn00000','split':'train','dhash64':'0000000000000000'}]}
    evaluation={'evaluation':{'records_file':'validation.jsonl','sha256':k._sha(path.read_bytes()),
        'group_ids':['scn09600'],'source_fingerprints':['c'*64]}}
    monkeypatch.setattr(k,'training_inventory',lambda *_:training)
    monkeypatch.setattr(k,'verify_manifest',lambda *_a,**_k:evaluation)
    got=k.audit_cross_import_overlap(tmp_path,'d'*64,'e'*64,tmp_path,'f'*64,'1'*64)
    assert got['exact_rgb_file_overlap_count']==1 and got['perceptual_candidate_pairs']==1
    assert got['candidate_examples'][0]['hamming_distance']==1
    assert got['tiny_media_reopened']is got['independence_from_tiny_verified']is got['perceptual_review_complete']is False
