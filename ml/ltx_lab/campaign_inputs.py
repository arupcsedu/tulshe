"""Full frozen train/validation-only inputs for the separate campaign runtime."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from . import kubric_validation_scope as paths, spec, campaign


def require(value,code):
    if not value:raise ValueError(code)


@contextmanager
def prepare(root,import_id,*,dataset_digest,records_digest,private_parent,max_bytes,guard=lambda:None):
    """Never open test media, references or poses; copy only declared videos."""
    from infra.gpu.ltx_probe_inputs import _training_records
    root=Path(root);parent=Path(private_parent)
    require(parent.is_absolute()and parent.resolve()==parent and parent.is_dir()
            and parent.stat().st_uid==os.getuid()and not parent.stat().st_mode&0o077,'CAMPAIGN_INPUT_PARENT')
    require(type(max_bytes)is int and 1024**2<=max_bytes<=256*1024**3,'CAMPAIGN_INPUT_BUDGET')
    descriptor=paths._root_descriptor(root);snapshot=None;state={'drained':False,'started':False}
    try:
        root,manifest,validation,metadata=paths._metadata(root,descriptor,import_id,dataset_digest)
        training,train_metadata=_training_records(root,descriptor,manifest,validation)
        records=sorted([*training,*validation],key=lambda row:(row['split'],row['sample_id']))
        require(len(records)<=4096 and spec.digest(records)==records_digest,'CAMPAIGN_FULL_RECORDS_CHANGED')
        snapshot=Path(tempfile.mkdtemp(prefix='campaign-inputs-',dir=parent));snapshot.chmod(0o700)
        budget={'remaining':max_bytes};videos={}
        for row in records:
            guard();relative=Path(row['video'])
            require(row['split']in{'train','validation'}and not relative.is_absolute()and'..'not in relative.parts,
                    'CAMPAIGN_INPUT_SPLIT')
            target=paths._snapshot_path(snapshot,str(relative))
            _,observed=paths._read(root/relative,256*1024**2,private=False,content=False,
                root=root,root_fd=descriptor,destination=target,copy_budget=budget)
            require(observed==row['provenance']['video_sha256'],'CAMPAIGN_INPUT_SOURCE_CHANGED')
            videos[str(relative)]=observed
        scope={'schema_version':'ltx-campaign-training-inputs-v1','dataset_digest':dataset_digest,
               'records_digest':records_digest,'videos':videos,'snapshot_bytes':max_bytes-budget['remaining'],
               'test_media_opened':False,'reference_images_opened':0,'pose_files_opened':0,
               'metadata_hashes':{**metadata,**train_metadata}}
        scope['scope_digest']=spec.digest(scope)
        yield {'snapshot_root':snapshot,'records':records,'scope':scope,'state':state}
    finally:
        os.close(descriptor)
        # Original snapshots are never removed if CUDA custody is uncertain.
        if snapshot is not None and(not state['started']or state['drained']):shutil.rmtree(snapshot)


def metadata_records(root,import_id,dataset_digest):
    """Verify full bound metadata only; never opens train/test media."""
    from infra.gpu.ltx_probe_inputs import _training_records
    root=Path(root);fd=paths._root_descriptor(root)
    try:
        root,manifest,validation,_=paths._metadata(root,fd,import_id,dataset_digest)
        training,_=_training_records(root,fd,manifest,validation)
        return sorted([*training,*validation],key=lambda row:(row['split'],row['sample_id']))
    finally:os.close(fd)
