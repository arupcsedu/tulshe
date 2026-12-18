"""Select Kubric validation metadata before opening any corpus asset.

Historical import validation is reused. This module never reopens the archive,
train/test records, reference images or unselected validation media. It does not
qualify a camera estimator, modify the importer or change its content identity.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from . import kubric

SCHEMA='kubric-validation-input-scope-v1'
SAMPLE=re.compile(r'^(scn[0-9]{5})-(cam(?:0[0-9]|1[0-5]))$')
SPLITS={'train':(70,1120),'validation':(15,240),'test':(15,240)}
MAX_SNAPSHOT_BYTES=4*1024**3


def source_snapshot():
    paths={'kubric_validation_scope.py':Path(__file__),'kubric.py':Path(kubric.__file__),
           'kubric_camera.py':Path(kubric.__file__).with_name('kubric_camera.py')}
    return {name:hashlib.sha256(path.read_bytes()).hexdigest()for name,path in paths.items()}


def assert_sources(expected):
    if source_snapshot()!=expected:raise ValueError('EVALUATOR_INPUT_SOURCE_CHANGED')


def require(value,code):
    if not value:raise ValueError(code)


def _path(root,relative):
    path=root/relative
    require(path.is_absolute()and path.resolve()==path and path.is_relative_to(root),
            'EVALUATOR_INPUT_PATH')
    return path


def _root_descriptor(root):
    require(root.is_absolute()and root.resolve()==root,'EVALUATOR_INPUT_ROOT')
    fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        for part in root.parts[1:]:
            next_fd=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=next_fd
        metadata=os.fstat(fd)
        require(metadata.st_uid==os.getuid()and not metadata.st_mode&0o077,'EVALUATOR_INPUT_ROOT')
        return fd
    except BaseException:
        os.close(fd);raise


def _anchored_descriptor(root,root_fd,path):
    relative=path.relative_to(root)
    require(relative.parts and all(part not in {'..','.'}for part in relative.parts),'EVALUATOR_INPUT_PATH')
    parent=os.dup(root_fd)
    try:
        for part in relative.parts[:-1]:
            next_fd=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
            os.close(parent);parent=next_fd
        fd=os.open(relative.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
        return fd,parent,relative.name
    except OSError:
        os.close(parent);raise ValueError('EVALUATOR_INPUT_PATH')from None


def _read(path,maximum,*,private=True,content=True,root=None,root_fd=None,destination=None,copy_budget=None):
    require(root is not None and root_fd is not None,'EVALUATOR_ROOT_ANCHOR_REQUIRED')
    fd,parent,name=_anchored_descriptor(root,root_fd,path)
    target=None
    try:
      with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
                and (not private or not before.st_mode&0o077)and 0<before.st_size<=maximum,
                'EVALUATOR_INPUT_FILE')
        if content:raw=stream.read(maximum+1);result=hashlib.sha256(raw).hexdigest()
        else:
            raw=None;checksum=hashlib.sha256();count=0
            if destination is not None:
                target=os.fdopen(os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),'wb')
            for block in iter(lambda:stream.read(1024*1024),b''):
                count+=len(block);require(count<=maximum,'EVALUATOR_INPUT_SIZE');checksum.update(block)
                if target is not None:
                    copy_budget['remaining']-=len(block)
                    require(copy_budget['remaining']>=0,'EVALUATOR_SNAPSHOT_SIZE')
                    target.write(block)
            require(count==before.st_size,'EVALUATOR_INPUT_CHANGED');result=checksum.hexdigest()
            if target is not None:target.flush();os.fsync(target.fileno())
        after=os.fstat(stream.fileno())
        linked=os.stat(name,dir_fd=parent,follow_symlinks=False)
        seal=lambda row:(row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns)
        require(seal(before)==seal(after)==seal(linked)and(not content or len(raw)==before.st_size),
                'EVALUATOR_INPUT_CHANGED')
        return raw,result
    finally:
        if target is not None:target.close()
        os.close(parent)


def _metadata(root,root_fd,import_id,expected_manifest_digest):
    root=Path(root)
    require(root.is_absolute()and root.resolve()==root and root.is_dir()
            and root.stat().st_uid==os.getuid()and not root.stat().st_mode&0o077,
            'EVALUATOR_INPUT_ROOT')
    require(type(import_id)is str and kubric.HEX.fullmatch(import_id),'EVALUATOR_IMPORT_ID')
    relative=f'imports/{import_id}/manifest.json';raw,manifest_sha=_read(root/relative,1024**2,root=root,root_fd=root_fd)
    manifest=json.loads(raw);unsigned={key:value for key,value in manifest.items()if key!='manifest_digest'}
    # This pin comes from a trusted registered receipt/operator record. Neither
    # the import ID nor a recomputed self-hash authenticates a rewritten cohort.
    # Reject before source documents, validation JSONL or corpus assets open.
    require(manifest.get('manifest_digest')==expected_manifest_digest,'EVALUATOR_MANIFEST_PIN_MISMATCH')
    require(manifest.get('manifest_digest')==kubric.digest(unsigned)
            and manifest.get('schema_version')==kubric.SCHEMA and manifest.get('dataset_id')==kubric.DATASET_ID
            and manifest.get('import_id')==import_id and manifest.get('status')=='validated'
            and manifest.get('release_qualified')is False
            and manifest.get('importer_digest')==kubric.importer_digest()
            and import_id==kubric.digest({'schema':kubric.SCHEMA,'archive':kubric.ARCHIVE_SHA256,
                                         'importer_digest':manifest.get('importer_digest')}),
            'EVALUATOR_IMPORT_METADATA_CHANGED')
    source=manifest.get('source',{})
    require(source.get('url')==kubric.BASE_URL+kubric.ARCHIVE and source.get('sha256')==kubric.ARCHIVE_SHA256
            and source.get('size_bytes')==kubric.ARCHIVE_SIZE and source.get('license')=='CC-BY-4.0'
            and source.get('repository_revision')==kubric.REPOSITORY_REVISION,
            'EVALUATOR_IMPORT_SOURCE_CHANGED')
    require(manifest.get('qualification',{}).get('test_sealed')is True
            and all(manifest.get('validation',{}).get(key)is True
                    for key in ['all_media_decoded','all_camera_arrays_valid','group_disjoint']),
            'EVALUATOR_HISTORICAL_IMPORT_UNVERIFIED')
    metadata_hashes={relative:manifest_sha}
    documents=source.get('documents',{})
    expected={'README.md':kubric.README_URL,'CC-BY-4.0.txt':kubric.LICENSE_URL}
    require(type(documents)is dict and set(documents)==set(expected),'EVALUATOR_SOURCE_DOCUMENTS')
    for name,url in expected.items():
        entry=documents[name];relative='source/'+name
        require(entry.get('path')==relative and entry.get('url')==url,'EVALUATOR_SOURCE_DOCUMENTS')
        _,observed=_read(root/relative,1024**2,root=root,root_fd=root_fd)
        require(observed==entry.get('sha256'),'EVALUATOR_SOURCE_DOCUMENT_CHANGED');metadata_hashes[relative]=observed
    splits=manifest.get('splits',{})
    require(type(splits)is dict and set(splits)==set(SPLITS),'EVALUATOR_SPLIT_METADATA')
    for split,(groups,records)in SPLITS.items():
        entry=splits[split]
        require(entry.get('records_file')==f'imports/{import_id}/{split}.jsonl'
                and type(entry.get('groups'))is int and entry['groups']==groups
                and type(entry.get('records'))is int and entry['records']==records
                and kubric.HEX.fullmatch(str(entry.get('sha256'))),'EVALUATOR_SPLIT_METADATA')
    # Only validation JSONL is opened. Other split hashes are bound by the
    # immutable historical manifest and are neither recomputed nor parsed.
    relative=f'imports/{import_id}/validation.jsonl';raw,observed=_read(root/relative,64*1024**2,root=root,root_fd=root_fd)
    require(observed==splits['validation']['sha256'],'EVALUATOR_VALIDATION_RECORDS_CHANGED')
    metadata_hashes[relative]=observed
    records=[json.loads(line)for line in raw.splitlines()]
    require(len(records)==240,'EVALUATOR_VALIDATION_RECORD_COUNT')
    seen=set();groups={}
    for row in records:
        match=SAMPLE.fullmatch(str(row.get('sample_id','')))
        require(match is not None and row.get('split')=='validation'and row.get('dataset_id')==kubric.DATASET_ID,
                'EVALUATOR_VALIDATION_ONLY')
        group,camera=match.groups();sample=row['sample_id']
        require(row.get('group_id')==group and sample not in seen,'EVALUATOR_VALIDATION_IDENTITIES')
        require(row.get('video')==f'raw/{kubric.TOP}/{group}/rgb/{camera}.mp4'
                and row.get('pose')==f'raw/{kubric.TOP}/{group}/lowdim/{camera}.npz'
                and row.get('reference')==f'imports/{import_id}/references/{sample}.png',
                'EVALUATOR_VALIDATION_PATH_BINDING')
        require(all(kubric.HEX.fullmatch(str(row.get('provenance',{}).get(key)))
                    for key in ['video_sha256','pose_sha256','reference_sha256','metadata_sha256']),
                'EVALUATOR_VALIDATION_PROVENANCE')
        seen.add(sample);groups.setdefault(group,set()).add(camera)
    require(len(groups)==15 and all(len(cameras)==16 for cameras in groups.values()),
            'EVALUATOR_VALIDATION_GROUP_COUNT')
    return root,manifest,records,metadata_hashes


def select_validation_records(records,maximum_records):
    if maximum_records is not None:
        require(type(maximum_records)is int and 1<=maximum_records<=240,'EVALUATOR_RECORD_BOUNDS')
    return records if maximum_records is None else records[:maximum_records]


def _snapshot_path(snapshot_root,relative):
    path=snapshot_root/relative
    require(path.is_relative_to(snapshot_root),'EVALUATOR_SNAPSHOT_PATH')
    parent=snapshot_root
    for part in Path(relative).parts[:-1]:
        require(part not in {'..','.'},'EVALUATOR_SNAPSHOT_PATH')
        parent=parent/part;parent.mkdir(mode=0o700,exist_ok=True)
        require(not parent.is_symlink()and parent.stat().st_uid==os.getuid()and not parent.stat().st_mode&0o077,
                'EVALUATOR_SNAPSHOT_PATH')
    return path


def verify_selected_assets(root,root_fd,records,snapshot_root):
    """Only this function opens assets, after the complete selection is fixed."""
    receipts=[];budget={'remaining':MAX_SNAPSHOT_BYTES}
    for row in records:
        verified={}
        for field,hash_field,maximum in [('video','video_sha256',256*1024**2),('pose','pose_sha256',2*1024**2)]:
            destination=_snapshot_path(snapshot_root,row[field])
            _,observed=_read(root/row[field],maximum,private=False,content=False,root=root,root_fd=root_fd,
                             destination=destination,copy_budget=budget)
            require(observed==row['provenance'][hash_field],'EVALUATOR_SELECTED_ASSET_CHANGED');verified[field]=observed
        relative=f'raw/{kubric.TOP}/{row["group_id"]}/metadata.json'
        _,observed=_read(root/relative,1024**2,private=False,content=False,root=root,root_fd=root_fd)
        require(observed==row['provenance']['metadata_sha256'],'EVALUATOR_SELECTED_METADATA_CHANGED')
        receipts.append({'sample_id':row['sample_id'],'group_id':row['group_id'],**verified,'metadata':observed})
    return receipts,MAX_SNAPSHOT_BYTES-budget['remaining']


def prepare(root,import_id,*,expected_manifest_digest,maximum_records=None):
    require(type(expected_manifest_digest)is str and kubric.HEX.fullmatch(expected_manifest_digest),
            'EVALUATOR_MANIFEST_PIN_REQUIRED')
    if maximum_records is not None:
        require(type(maximum_records)is int and 1<=maximum_records<=240,'EVALUATOR_RECORD_BOUNDS')
    return _prepared(Path(root),import_id,expected_manifest_digest,maximum_records)


@contextmanager
def _prepared(root,import_id,expected_manifest_digest,maximum_records):
  sources=source_snapshot();root_fd=_root_descriptor(root)
  try:
    root,manifest,all_records,metadata_hashes=_metadata(root,root_fd,import_id,expected_manifest_digest)
    selected=select_validation_records(all_records,maximum_records)
    with tempfile.TemporaryDirectory(prefix='tulshe-kubric-validation-')as temporary:
      snapshot_root=Path(temporary)
      require(snapshot_root.stat().st_uid==os.getuid()and snapshot_root.stat().st_mode&0o777==0o700,
              'EVALUATOR_SNAPSHOT_ROOT')
      verified,snapshot_bytes=verify_selected_assets(root,root_fd,selected,snapshot_root)
      assert_sources(sources)
      scope={'schema_version':SCHEMA,'dataset_manifest_digest':manifest['manifest_digest'],
        'expected_manifest_digest':expected_manifest_digest,'external_manifest_pin_required':True,
        'manifest_pin_source':'caller-must-use-trusted-registered-receipt-or-operator-record','source_sha256':sources,
        'historical_import_validation_reused':True,'full_corpus_revalidation_performed':False,
        'selection_before_asset_verification':True,'total_validation_records':len(all_records),
        'selected_validation_records':len(selected),'selected_input_digest':kubric.digest(verified),
        'metadata_hashes':metadata_hashes,'selected_video_files_hashed':len(selected),
        'selected_pose_files_hashed':len(selected),'selected_source_metadata_files_hashed':len(selected),
        'reference_images_opened':0,'train_records_opened':False,'test_records_opened':False,
        'train_media_opened':False,'sealed_test_media_accessed':False,'archive_opened':False,
        'pixel_duplicate_audit_performed':False,'qualified':False,
        'assessment_inputs':'owner-private-hash-verified-video-pose-snapshots',
        'snapshot_input_digest':kubric.digest([{key:row[key]for key in ['sample_id','group_id','video','pose']}for row in verified]),
        'snapshot_video_files':len(selected),'snapshot_pose_files':len(selected),'snapshot_bytes':snapshot_bytes,
        'snapshot_byte_limit':MAX_SNAPSHOT_BYTES,'root_component_nofollow':True}
      yield {'manifest':manifest,'validation_records':all_records,'selected_records':selected,
             'input_scope':scope,'assessment_root':snapshot_root}
  finally:os.close(root_fd)
