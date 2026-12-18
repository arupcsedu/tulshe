"""Synthetic file-access controls; no original corpus, GPU or CV run."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from . import kubric,kubric_evaluation as evaluator,kubric_validation_scope as scope


def private(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    path.write_bytes(raw);path.chmod(0o600)
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def corpus(tmp_path,monkeypatch):
    root=tmp_path/'synthetic';root.mkdir(mode=0o700)
    importer=kubric.importer_digest()
    ident=kubric.digest({'schema':kubric.SCHEMA,'archive':kubric.ARCHIVE_SHA256,'importer_digest':importer})
    folder=root/'imports'/ident;folder.mkdir(parents=True,mode=0o700)
    documents={}
    for name,url in [('README.md',kubric.README_URL),('CC-BY-4.0.txt',kubric.LICENSE_URL)]:
        relative='source/'+name;sha=private(root/relative,b'SYNTHETIC SOURCE METADATA')
        documents[name]={'path':relative,'url':url,'sha256':sha}
    rows=[]
    for group_index in range(15):
        group=f'scn{group_index:05d}'
        for camera_index in range(16):
            camera=f'cam{camera_index:02d}';sample=group+'-'+camera
            rows.append({'dataset_id':kubric.DATASET_ID,'sample_id':sample,'group_id':group,'split':'validation',
                'video':f'raw/{kubric.TOP}/{group}/rgb/{camera}.mp4',
                'pose':f'raw/{kubric.TOP}/{group}/lowdim/{camera}.npz',
                'reference':f'imports/{ident}/references/{sample}.png','width':576,'height':384,
                'provenance':{'video_sha256':hashlib.sha256(b'SYNTHETIC VIDEO').hexdigest(),
                    'pose_sha256':hashlib.sha256(b'SYNTHETIC POSE').hexdigest(),
                    'reference_sha256':'f'*64,'metadata_sha256':hashlib.sha256(b'SYNTHETIC METADATA').hexdigest()}})
    first=rows[0]
    # All unselected assets deliberately do not exist; reference images never
    # exist. An accidental global verification/open therefore fails the test.
    private(root/first['video'],b'SYNTHETIC VIDEO');private(root/first['pose'],b'SYNTHETIC POSE')
    metadata=f'raw/{kubric.TOP}/{first["group_id"]}/metadata.json';private(root/metadata,b'SYNTHETIC METADATA')
    validation_sha=private(folder/'validation.jsonl',b'\n'.join(kubric.packed(row)for row in rows)+b'\n')
    manifest={'schema_version':kubric.SCHEMA,'dataset_id':kubric.DATASET_ID,'import_id':ident,
        'status':'validated','release_qualified':False,'importer_digest':importer,
        'qualification':{'test_sealed':True},
        'validation':{'all_media_decoded':True,'all_camera_arrays_valid':True,'group_disjoint':True},
        'source':{'url':kubric.BASE_URL+kubric.ARCHIVE,'sha256':kubric.ARCHIVE_SHA256,'size_bytes':kubric.ARCHIVE_SIZE,
            'license':'CC-BY-4.0','repository_revision':kubric.REPOSITORY_REVISION,'documents':documents},
        'splits':{name:{'groups':groups,'records':records,'records_file':f'imports/{ident}/{name}.jsonl',
            'sha256':validation_sha if name=='validation'else'a'*64}
            for name,(groups,records)in scope.SPLITS.items()}}
    def save():
        manifest['splits']['validation']['sha256']=private(folder/'validation.jsonl',b'\n'.join(kubric.packed(row)for row in rows)+b'\n')
        manifest['manifest_digest']=kubric.digest({key:value for key,value in manifest.items()if key!='manifest_digest'})
        private(folder/'manifest.json',kubric.packed(manifest))
    save()
    def forbidden(*_args,**_kwargs):pytest.fail('Corpus-wide or sealed-data verification is forbidden')
    monkeypatch.setattr(kubric,'verify_import',forbidden)
    monkeypatch.setattr(kubric,'_archive',forbidden)
    monkeypatch.setattr(kubric,'_duplicate_audit',forbidden)
    return SimpleNamespace(root=root,folder=folder,ident=ident,rows=rows,manifest=manifest,save=save,
        metadata=metadata,allowed_metadata={folder/'manifest.json',folder/'validation.jsonl',
            root/'source/README.md',root/'source/CC-BY-4.0.txt'},
        allowed_assets={root/first['video'],root/first['pose'],root/metadata})


def prepare_once(*args,**kwargs):
    with scope.prepare(*args,**kwargs)as value:return value


def instrument(corpus,monkeypatch):
    selected=[];opened=[]
    original_select=scope.select_validation_records;original_read=scope._read
    def select(records,maximum):
        result=original_select(records,maximum);selected[:]=[row['sample_id']for row in result];return result
    def read(path,*args,**kwargs):
        path=Path(path)
        if path in corpus.allowed_metadata:pass
        else:
            assert selected==[corpus.rows[0]['sample_id']],'Raw access preceded fixed validation selection'
            assert path in corpus.allowed_assets,'Unselected/train/test/reference/archive access'
        opened.append(path);return original_read(path,*args,**kwargs)
    monkeypatch.setattr(scope,'select_validation_records',select);monkeypatch.setattr(scope,'_read',read)
    return selected,opened


def test_partial_validation_selection_precedes_every_asset_open(corpus,monkeypatch):
    selected,opened=instrument(corpus,monkeypatch)
    prepared=prepare_once(corpus.root,corpus.ident,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1)
    assert len(prepared['validation_records'])==240 and prepared['selected_records']==corpus.rows[:1]
    assert set(opened)==corpus.allowed_metadata|corpus.allowed_assets
    assert selected==[corpus.rows[0]['sample_id']]
    receipt=prepared['input_scope']
    assert receipt['historical_import_validation_reused']is True
    assert receipt['selection_before_asset_verification']is True and receipt['selected_validation_records']==1
    assert receipt['sealed_test_media_accessed']is receipt['train_media_opened']is False
    assert receipt['test_records_opened']is receipt['train_records_opened']is False
    assert receipt['reference_images_opened']==0 and receipt['archive_opened']is False


@pytest.mark.parametrize('change',['train_label','test_label','wrong_video_group','wrong_pose','wrong_reference','duplicate_id'])
def test_bad_validation_metadata_fails_before_any_corpus_asset_access(corpus,monkeypatch,change):
    selected,opened=instrument(corpus,monkeypatch)
    row=corpus.rows[-1] # Even an unselected malicious row cannot redefine the validation cohort.
    if change=='train_label':row['split']='train'
    elif change=='test_label':row['split']='test'
    elif change=='wrong_video_group':row['video']='raw/Kubric5D_tiny/scn00099/rgb/cam15.mp4'
    elif change=='wrong_pose':row['pose']='../outside.npz'
    elif change=='wrong_reference':row['reference']='raw/SEALED_TEST.png'
    elif change=='duplicate_id':row.update(sample_id=corpus.rows[0]['sample_id'],group_id=corpus.rows[0]['group_id'])
    corpus.save()
    with pytest.raises(ValueError):prepare_once(corpus.root,corpus.ident,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1)
    assert selected==[]and set(opened)<=corpus.allowed_metadata


def test_split_file_redirection_cannot_open_sealed_records_or_raw_assets(corpus,monkeypatch):
    _,opened=instrument(corpus,monkeypatch)
    corpus.manifest['splits']['validation']['records_file']='raw/SEALED_TEST.mp4';corpus.save()
    with pytest.raises(ValueError,match='SPLIT_METADATA'):prepare_once(corpus.root,corpus.ident,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1)
    assert set(opened)<=corpus.allowed_metadata


def test_selected_asset_hash_and_symlink_fail_without_opening_other_assets(corpus,monkeypatch):
    _,opened=instrument(corpus,monkeypatch)
    video=corpus.root/corpus.rows[0]['video'];private(video,b'CHANGED')
    with pytest.raises(ValueError,match='SELECTED_ASSET_CHANGED'):prepare_once(corpus.root,corpus.ident,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1)
    assert [path for path in opened if path not in corpus.allowed_metadata]==[video]
    opened.clear();video.unlink();video.symlink_to(corpus.root/corpus.rows[0]['pose'])
    with pytest.raises(ValueError,match='INPUT_PATH'):prepare_once(corpus.root,corpus.ident,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1)
    assert set(opened)<=corpus.allowed_metadata|{video} # NOFOLLOW rejects the selected symlink before reading its target.


@pytest.mark.parametrize('maximum',[0,241,True,-1])
def test_invalid_record_bound_reads_nothing(corpus,monkeypatch,maximum):
    monkeypatch.setattr(scope,'_read',lambda *_args,**_kwargs:pytest.fail('No read before valid bounds'))
    with pytest.raises(ValueError,match='RECORD_BOUNDS'):prepare_once(corpus.root,corpus.ident,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=maximum)


def test_calibrate_uses_selected_scope_and_preserves_unqualified_policy(corpus,monkeypatch,tmp_path):
    instrument(corpus,monkeypatch)
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    observed=[];before=deepcopy(evaluator.POLICY)
    def assess(root,row):
        assert root!=corpus.root and row==corpus.rows[0];observed.append(row['sample_id'])
        assert (root/row['video']).read_bytes()==b'SYNTHETIC VIDEO'
        assert (root/row['pose']).read_bytes()==b'SYNTHETIC POSE'
        return [{'sample_id':row['sample_id'],'group_id':row['group_id'],'frame_count':17,
            'intrinsics_condition':'known_intrinsics','ground_truth_motion':'static','ground_truth_type':{'class':'static'},
            'estimate_type':None,'motion_correct':False,'pose_correct':False,'type_direction_correct':False,
            'focal_changed':False,'recovered':{'status':'unrecoverable','reason':'SYNTHETIC_CONTROL','predicted_motion':None}}]
    monkeypatch.setattr(evaluator,'assess_record',assess)
    output=tmp_path/'new-report.json'
    value=evaluator.calibrate(corpus.root,corpus.ident,output,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1,workers=1)
    assert observed==[corpus.rows[0]['sample_id']]and evaluator.POLICY==before
    assert value['qualification']['qualified']is False and value['partial_run']is True
    assert value['test_records_used']==0 and value['input_scope']['sealed_test_media_accessed']is False
    assert len(value['calibration_groups'])==7 and len(value['assessment_groups'])==8
    assert output.stat().st_mode&0o777==0o600


def test_existing_report_is_rejected_before_any_input_preparation(corpus,monkeypatch,tmp_path):
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setattr(scope,'prepare',lambda *_args,**_kwargs:pytest.fail('Existing reports never trigger input access'))
    output=tmp_path/'old-report.json';output.write_bytes(b'original-failed-report')
    with pytest.raises(ValueError,match='OUTPUT_EXISTS'):evaluator.calibrate(corpus.root,corpus.ident,output,expected_manifest_digest=corpus.manifest['manifest_digest'])
    assert output.read_bytes()==b'original-failed-report'


def test_input_source_change_prevents_a_report_without_rewriting_source(corpus,monkeypatch,tmp_path):
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    original=scope.source_snapshot()
    def assess(_root,_row):
        monkeypatch.setattr(scope,'source_snapshot',lambda:{**original,'kubric_validation_scope.py':'0'*64})
        return []
    monkeypatch.setattr(evaluator,'assess_record',assess)
    output=tmp_path/'source-changed-report.json'
    with pytest.raises(ValueError,match='INPUT_SOURCE_CHANGED'):
        evaluator.calibrate(corpus.root,corpus.ident,output,expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1,workers=1)
    assert not output.exists()


@pytest.mark.parametrize('expected',[None,'','a'*63,'A'*64,1234])
def test_missing_or_malformed_external_manifest_pin_reads_nothing(corpus,monkeypatch,expected):
    monkeypatch.setattr(scope,'_read',lambda *_args,**_kwargs:pytest.fail('No input reads without an external manifest pin'))
    with pytest.raises(ValueError,match='MANIFEST_PIN_REQUIRED'):
        prepare_once(corpus.root,corpus.ident,expected_manifest_digest=expected,maximum_records=1)


def test_omitted_python_and_cli_pin_fail_before_any_input_access(corpus,monkeypatch,tmp_path):
    monkeypatch.setattr(scope,'_read',lambda *_args,**_kwargs:pytest.fail('No input reads without an external manifest pin'))
    with pytest.raises(TypeError):prepare_once(corpus.root,corpus.ident,maximum_records=1)
    with pytest.raises(TypeError):evaluator.calibrate(corpus.root,corpus.ident,tmp_path/'missing-pin.json')
    with pytest.raises(SystemExit)as error:
        evaluator.main(['--root',str(corpus.root),'--import-id',corpus.ident,'--output',str(tmp_path/'missing-pin.json')])
    assert error.value.code==2


@pytest.mark.parametrize('replacement_group',['scn00098','scn00099'])
def test_resigned_cohort_relabelling_is_rejected_against_trusted_pin_before_records_or_assets(corpus,monkeypatch,replacement_group):
    trusted_digest=corpus.manifest['manifest_digest']
    original_import_id=corpus.ident
    for row in corpus.rows[:16]:
        camera=row['sample_id'].split('-')[1];sample=replacement_group+'-'+camera
        row.update(group_id=replacement_group,sample_id=sample,
            video=f'raw/{kubric.TOP}/{replacement_group}/rgb/{camera}.mp4',
            pose=f'raw/{kubric.TOP}/{replacement_group}/lowdim/{camera}.npz',
            reference=f'imports/{corpus.ident}/references/{sample}.png')
        # The malicious metadata still declares validation, with all 16 views,
        # valid paths, valid hashes and unchanged archive/importer identity.
        assert row['split']=='validation'
    corpus.save()
    assert corpus.manifest['manifest_digest']!=trusted_digest and corpus.ident==original_import_id
    original_read=scope._read;opened=[]
    def pin_gate_only(path,*args,**kwargs):
        path=Path(path);assert path==corpus.folder/'manifest.json'
        opened.append(path);return original_read(path,*args,**kwargs)
    monkeypatch.setattr(scope,'_read',pin_gate_only)
    with pytest.raises(ValueError,match='MANIFEST_PIN_MISMATCH'):
        prepare_once(corpus.root,corpus.ident,expected_manifest_digest=trusted_digest,maximum_records=1)
    assert opened==[corpus.folder/'manifest.json']


def test_calibrate_forwards_external_pin_without_deriving_it_from_mutable_metadata(corpus,monkeypatch,tmp_path):
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setattr(evaluator,'assess_record',lambda *_:pytest.fail('A wrong external pin cannot dispatch scoring'))
    output=tmp_path/'wrong-pin-report.json'
    with pytest.raises(ValueError,match='MANIFEST_PIN_MISMATCH'):
        evaluator.calibrate(corpus.root,corpus.ident,output,expected_manifest_digest='0'*64,maximum_records=1)
    assert not output.exists()


@pytest.mark.parametrize('change',['rename','symlink','byteswap'])
def test_scoring_uses_pinned_snapshots_after_original_video_and_pose_change(corpus,monkeypatch,tmp_path,change):
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    roots=[]
    def assess(root,row):
        roots.append(root);assert root!=corpus.root
        for role in ['video','pose']:
            original=corpus.root/row[role]
            if change=='rename':original.rename(original.with_suffix(original.suffix+'.old'))
            elif change=='symlink':
                forbidden=corpus.root/'SEALED_TEST'/original.name;private(forbidden,b'SYNTHETIC SEALED BYTES')
                original.unlink();original.symlink_to(forbidden)
            else:original.write_bytes(b'SYNTHETIC CHANGED BYTES')
        assert (root/row['video']).read_bytes()==b'SYNTHETIC VIDEO'
        assert (root/row['pose']).read_bytes()==b'SYNTHETIC POSE'
        assert (root/row['video']).stat().st_mode&0o777==0o600
        assert root.stat().st_mode&0o777==0o700
        return []
    monkeypatch.setattr(evaluator,'assess_record',assess)
    output=tmp_path/'snapshot-report.json'
    result=evaluator.calibrate(corpus.root,corpus.ident,output,
        expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1,workers=1)
    assert roots and all(not root.exists()for root in roots)
    assert result['input_scope']['snapshot_cleanup_completed']is True
    assert result['input_scope']['snapshot_video_files']==result['input_scope']['snapshot_pose_files']==1
    assert result['input_scope']['snapshot_bytes']==len(b'SYNTHETIC VIDEO')+len(b'SYNTHETIC POSE')


@pytest.mark.parametrize('failure',['before_copy','inside_scoring','snapshot_limit'])
def test_private_snapshots_are_removed_on_preparation_or_scoring_failure(corpus,monkeypatch,tmp_path,failure):
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    created=[];original=scope.tempfile.TemporaryDirectory;scored=[]
    def temporary(*args,**kwargs):
        value=original(*args,**kwargs);created.append(Path(value.name));return value
    monkeypatch.setattr(scope.tempfile,'TemporaryDirectory',temporary)
    if failure=='before_copy':(corpus.root/corpus.rows[0]['video']).write_bytes(b'CHANGED BEFORE COPY')
    elif failure=='snapshot_limit':monkeypatch.setattr(scope,'MAX_SNAPSHOT_BYTES',1)
    def assess(root,row):scored.append(root);raise RuntimeError('SYNTHETIC SCORER FAILURE')
    monkeypatch.setattr(evaluator,'assess_record',assess)
    output=tmp_path/'failed-snapshot-report.json'
    with pytest.raises((ValueError,RuntimeError)):
        evaluator.calibrate(corpus.root,corpus.ident,output,
            expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1,workers=1)
    assert created and all(not root.exists()for root in created)
    assert bool(scored)is(failure=='inside_scoring')and not output.exists()


def test_parent_directory_symlink_after_selection_is_never_followed(corpus,monkeypatch,tmp_path):
    monkeypatch.setitem(sys.modules,'cv2',SimpleNamespace(__version__='synthetic-cpu-test'))
    monkeypatch.setitem(sys.modules,'numpy',SimpleNamespace(__version__='synthetic-cpu-test'))
    original=scope.select_validation_records;scored=[]
    def selected(records,maximum):
        result=original(records,maximum)
        parent=(corpus.root/result[0]['video']).parent;parent.rename(parent.with_name('original-rgb'))
        forbidden=corpus.root/'SEALED_TEST';forbidden.mkdir(mode=0o700)
        private(forbidden/'cam00.mp4',b'SYNTHETIC SEALED BYTES');parent.symlink_to(forbidden,target_is_directory=True)
        return result
    monkeypatch.setattr(scope,'select_validation_records',selected)
    monkeypatch.setattr(evaluator,'assess_record',lambda *_:scored.append(True))
    with pytest.raises(ValueError,match='INPUT_PATH'):
        evaluator.calibrate(corpus.root,corpus.ident,tmp_path/'parent-swap.json',
            expected_manifest_digest=corpus.manifest['manifest_digest'],maximum_records=1,workers=1)
    assert scored==[]
