"""Private selected-video inputs for operator-only Kubric resource probes.

Historical import validation is reused under an external trusted manifest pin.
No test records, archive, poses or reference images are opened. Snapshots stay
available if the original CUDA operation's drain remains uncertain.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from ml.ltx_lab import kubric,kubric_validation_scope as scope

SCHEMA='kubric-resource-probe-inputs-v1'
MAX_SNAPSHOT_BYTES=1024**3


def require(value,code):
    if not value:raise ValueError(code)


def _write(path,value):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb')as stream:
        stream.write(kubric.packed(value));stream.flush();os.fsync(stream.fileno())
    directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(directory)
    finally:os.close(directory)


def _training_records(root,root_fd,manifest,validation):
    relative=manifest['splits']['train']['records_file']
    raw,observed=scope._read(root/relative,64*1024**2,root=root,root_fd=root_fd)
    require(observed==manifest['splits']['train']['sha256'],'PROBE_TRAIN_RECORDS_CHANGED')
    records=[json.loads(line)for line in raw.splitlines()]
    require(len(records)==1120,'PROBE_TRAIN_RECORD_COUNT')
    seen=set();groups={}
    for row in records:
        match=scope.SAMPLE.fullmatch(str(row.get('sample_id','')))
        require(match is not None and row.get('split')=='train'
                and row.get('dataset_id')==kubric.DATASET_ID,'PROBE_TRAIN_ONLY')
        group,camera=match.groups();sample=row['sample_id']
        require(row.get('group_id')==group and sample not in seen,'PROBE_TRAIN_IDENTITIES')
        require(row.get('video')==f'raw/{kubric.TOP}/{group}/rgb/{camera}.mp4'
                and row.get('pose')==f'raw/{kubric.TOP}/{group}/lowdim/{camera}.npz'
                and row.get('reference')==f'imports/{manifest["import_id"]}/references/{sample}.png',
                'PROBE_TRAIN_PATH_BINDING')
        require(all(kubric.HEX.fullmatch(str(row.get('provenance',{}).get(key)))
                for key in ['video_sha256','pose_sha256','reference_sha256','metadata_sha256']),
                'PROBE_TRAIN_PROVENANCE')
        seen.add(sample);groups.setdefault(group,set()).add(camera)
    require(len(groups)==70 and all(len(cameras)==16 for cameras in groups.values()),
            'PROBE_TRAIN_GROUP_COUNT')
    require(set(groups).isdisjoint(row['group_id']for row in validation),'PROBE_SPLIT_GROUP_OVERLAP')
    return records,{relative:observed}


def select_records(training,validation):
    """Exactly the historical resource-probe selection, without raw reads."""
    selected=[]
    for records in [training,validation]:
        groups=set()
        for row in sorted(records,key=lambda row:row['sample_id']):
            if row['group_id']in groups:continue
            selected.append(row);groups.add(row['group_id'])
            if len(groups)==2:break
        require(len(groups)==2,'PROBE_SELECTED_GROUP_COUNT')
    return selected


def verify_snapshot(root,records,input_scope):
    """Rehash all four mounted videos before child CUDA admission/model work."""
    require(type(records)is list and len(records)==4,'PROBE_SNAPSHOT_RECORDS')
    require(input_scope.get('schema_version')==SCHEMA
            and input_scope.get('records_digest')==kubric.digest(records),
            'PROBE_SNAPSHOT_RECORDS_CHANGED')
    expected=[{'sample_id':r['sample_id'],'group_id':r['group_id'],'split':r['split'],
        'video':r['video'],'video_sha256':r['provenance']['video_sha256']}for r in records]
    require(input_scope.get('selected_records')==expected
            and input_scope.get('selected_input_digest')==kubric.digest(expected),
            'PROBE_SNAPSHOT_SCOPE_CHANGED')
    root=Path(root);root_fd=scope._root_descriptor(root);total=0
    try:
        for row in records:
            relative=Path(row['video'])
            require(not relative.is_absolute()and '..'not in relative.parts,'PROBE_SNAPSHOT_PATH')
            _,observed=scope._read(root/relative,256*1024**2,private=True,content=False,
                root=root,root_fd=root_fd)
            require(observed==row['provenance']['video_sha256'],'PROBE_SNAPSHOT_VIDEO_CHANGED')
            total+=1
    finally:os.close(root_fd)
    return {'schema_version':SCHEMA+'-child-verification','verified_video_files':total,
        'input_scope_digest':kubric.digest(input_scope),'cuda_calls':0}


def _private_parent(path):
    path=Path(path)
    require(path.is_absolute()and path.resolve()==path and path.is_dir()
            and not any(p.is_symlink()for p in [path,*path.parents])
            and path.stat().st_uid==os.getuid()and not path.stat().st_mode&0o077,
            'PROBE_SNAPSHOT_PRIVATE_PARENT')
    return path


def prepare(root,import_id,*,expected_manifest_digest,snapshot_parent,operation_state,cleanup_receipt):
    require(type(expected_manifest_digest)is str and kubric.HEX.fullmatch(expected_manifest_digest),
            'PROBE_MANIFEST_PIN_REQUIRED')
    require(type(operation_state)is dict and operation_state.get('start_sent')is False
            and operation_state.get('drained')is False,'PROBE_INITIAL_CUSTODY_STATE')
    parent=_private_parent(snapshot_parent);receipt=Path(cleanup_receipt)
    require(receipt.parent==parent and receipt.name=='dataset-input-cleanup.json'
            and not receipt.exists()and not receipt.is_symlink(),'PROBE_CLEANUP_RECEIPT_SCOPE')
    return _prepared(Path(root),import_id,expected_manifest_digest,parent,operation_state,receipt)


@contextmanager
def _prepared(root,import_id,expected_manifest_digest,parent,state,cleanup_receipt):
    sources=scope.source_snapshot();root_fd=scope._root_descriptor(root)
    temporary=None;yielded=False;scope_receipt=None
    try:
        root,manifest,validation,metadata=scope._metadata(root,root_fd,import_id,expected_manifest_digest)
        training,training_metadata=_training_records(root,root_fd,manifest,validation)
        metadata.update(training_metadata)
        selected=select_records(training,validation)
        temporary=Path(tempfile.mkdtemp(prefix='dataset-snapshot-',dir=parent))
        require(temporary.stat().st_uid==os.getuid()and temporary.stat().st_mode&0o777==0o700,
                'PROBE_SNAPSHOT_PRIVATE_DIRECTORY')
        budget={'remaining':MAX_SNAPSHOT_BYTES};verified=[]
        for row in selected:
            destination=scope._snapshot_path(temporary,row['video'])
            _,observed=scope._read(root/row['video'],256*1024**2,private=False,content=False,
                root=root,root_fd=root_fd,destination=destination,copy_budget=budget)
            require(observed==row['provenance']['video_sha256'],'PROBE_SELECTED_VIDEO_CHANGED')
            verified.append({'sample_id':row['sample_id'],'group_id':row['group_id'],
                'split':row['split'],'video':row['video'],'video_sha256':observed})
        scope.assert_sources(sources)
        scope_receipt={'schema_version':SCHEMA,'dataset_manifest_digest':manifest['manifest_digest'],
            'expected_manifest_digest':expected_manifest_digest,'external_manifest_pin_required':True,
            'manifest_pin_source':'trusted-registered-import-receipt-or-independent-operator-pin',
            'source_sha256':sources,'helper_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'historical_import_validation_reused':True,'full_corpus_revalidation_performed':False,
            'metadata_hashes':metadata,'selected_records':verified,
            'selected_input_digest':kubric.digest(verified),'records_digest':kubric.digest(selected),
            'selection_before_media_access':True,'train_records_opened':True,'validation_records_opened':True,
            'test_records_opened':False,'sealed_test_media_accessed':False,'archive_opened':False,
            'pose_files_opened':0,'reference_images_opened':0,'source_scene_metadata_opened':0,
            'snapshot_video_files':4,'snapshot_bytes':MAX_SNAPSHOT_BYTES-budget['remaining'],
            'snapshot_byte_limit':MAX_SNAPSHOT_BYTES,'root_component_nofollow':True,
            'native_mount_policy':'selected-video-snapshot-only-readonly',
            'resource_qualification_only':True,'quality_qualified':False,'techniques_completed':False}
        yielded=True
        yield {'manifest':manifest,'selected_records':selected,'snapshot_root':temporary,'input_scope':scope_receipt}
    finally:
        os.close(root_fd)
        if temporary is not None:
            # No automatic deletion while an admitted original operation may
            # still decode these paths. An uncertain receipt is status-only.
            safe=(not yielded or state.get('start_sent')is False or state.get('drained')is True)
            if safe:shutil.rmtree(temporary)
            _write(cleanup_receipt,{'schema_version':SCHEMA+'-cleanup',
                'state':'removed_after_drain_or_before_admission'if safe else'retained_pending_original_cuda_drain',
                'snapshot_path':str(temporary),'snapshot_removed':safe,
                'original_start_sent':state.get('start_sent')is True,
                'original_drain_confirmed':state.get('drained')is True,
                'native_action_id':state.get('native_action_id'),
                'input_scope_digest':kubric.digest(scope_receipt)if scope_receipt is not None else None,
                'status_only':not safe,'quality_qualified':False,'techniques_completed':False})
