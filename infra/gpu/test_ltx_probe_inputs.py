"""Synthetic subset/custody controls; never reads a real corpus or starts CUDA."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import ltx_campaign_probe as probe,ltx_probe_inputs as inputs
from ml.ltx_lab import campaign,kubric,kubric_validation_scope as scope
from ml.ltx_lab.test_kubric_validation_scope import corpus as validation_corpus


def write(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    path.write_bytes(raw);path.chmod(0o600)
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def corpus(validation_corpus,tmp_path):
    c=validation_corpus
    for row in c.rows:
        row.update(caption_minimal='Original synthetic scene.',caption_structured='Original scene and fixed camera.',
            camera={'motion_class':'static'},camera_windows={str(n):{'motion_class':'static','caption':'Camera stays fixed.'}for n in [17,49,60]})
    training=[]
    for group_index in range(15,85):
        for camera_index in range(16):
            row=deepcopy(c.rows[camera_index]);group=f'scn{group_index:05d}';camera=f'cam{camera_index:02d}'
            row.update(sample_id=group+'-'+camera,group_id=group,split='train',
                video=f'raw/{kubric.TOP}/{group}/rgb/{camera}.mp4',
                pose=f'raw/{kubric.TOP}/{group}/lowdim/{camera}.npz',
                reference=f'imports/{c.ident}/references/{group}-{camera}.png')
            training.append(row)
    c.training=training
    c.manifest['splits']['train']['sha256']=write(c.folder/'train.jsonl',b'\n'.join(kubric.packed(r)for r in training)+b'\n')
    c.save()
    c.selected=inputs.select_records(training,c.rows)
    for row in c.selected:write(c.root/row['video'],b'SYNTHETIC VIDEO')
    c.parent=tmp_path/'probe';c.parent.mkdir(mode=0o700)
    c.cleanup=c.parent/'dataset-input-cleanup.json'
    c.state={'start_sent':False,'drained':False}
    c.allowed_metadata={c.folder/'manifest.json',c.folder/'validation.jsonl',c.folder/'train.jsonl',
        c.root/'source/README.md',c.root/'source/CC-BY-4.0.txt'}
    c.allowed_videos={c.root/r['video']for r in c.selected}
    return c


def prepare(c,**kwargs):
    return inputs.prepare(c.root,c.ident,expected_manifest_digest=c.manifest['manifest_digest'],
        snapshot_parent=c.parent,operation_state=c.state,cleanup_receipt=c.cleanup,**kwargs)


def instrument(c,monkeypatch):
    opened=[];selection=[];read=scope._read;select=inputs.select_records
    def selected(*args):
        rows=select(*args);selection[:]=[r['sample_id']for r in rows];return rows
    def guarded(path,*args,**kwargs):
        path=Path(path)
        assert path in c.allowed_metadata|c.allowed_videos,'Forbidden sealed/unselected/pose/ref/archive read'
        if path in c.allowed_videos:assert selection==[r['sample_id']for r in c.selected]
        opened.append(path);return read(path,*args,**kwargs)
    monkeypatch.setattr(inputs,'select_records',selected);monkeypatch.setattr(scope,'_read',guarded)
    return opened


def test_only_four_fixed_videos_are_hashed_copied_and_exposed(corpus,monkeypatch):
    c=corpus;opened=instrument(c,monkeypatch)
    with prepare(c)as selected:
        snap=selected['snapshot_root']
        assert selected['selected_records']==c.selected
        assert [(r['split'],r['group_id'])for r in c.selected]==[
            ('train','scn00015'),('train','scn00016'),('validation','scn00000'),('validation','scn00001')]
        assert snap!=c.root and snap.parent==c.parent and snap.stat().st_mode&0o777==0o700
        files=[p for p in snap.rglob('*')if p.is_file()]
        assert {str(p.relative_to(snap))for p in files}=={r['video']for r in c.selected}
        assert all(p.stat().st_mode&0o777==0o600 for p in files)
        assert all(p.read_bytes()==b'SYNTHETIC VIDEO'for p in files)
        s=selected['input_scope']
        assert s['test_records_opened']is s['sealed_test_media_accessed']is s['archive_opened']is False
        assert s['pose_files_opened']==s['reference_images_opened']==s['source_scene_metadata_opened']==0
        assert s['snapshot_video_files']==4 and s['snapshot_bytes']==4*len(b'SYNTHETIC VIDEO')
        assert not c.cleanup.exists()
    assert set(opened)==c.allowed_metadata|c.allowed_videos
    assert not snap.exists()
    cleanup=probe.load(c.cleanup)
    assert cleanup['snapshot_removed']is True and cleanup['original_start_sent']is False


def test_same_record_bytes_and_configuration_digest_as_legacy_selection(corpus):
    c=corpus
    original=[]
    for rows in [c.training,c.rows]:
        groups=set()
        for row in sorted(rows,key=lambda r:r['sample_id']):
            if row['group_id']in groups:continue
            original.append(row);groups.add(row['group_id'])
            if len(groups)==2:break
    with prepare(c)as prepared:
        assert kubric.packed(prepared['selected_records'])==kubric.packed(original)
        options=dict(steps=2,validation_ids=[r['sample_id']for r in original if r['split']=='validation'],
            max_wall_seconds=300,max_output_bytes=8*1024**3)
        assert campaign.freeze_run('S15',original,c.manifest['manifest_digest'],**options)==campaign.freeze_run(
            'S15',prepared['selected_records'],c.manifest['manifest_digest'],**options)


@pytest.mark.parametrize('pin',[None,'bad','0'*64])
def test_missing_or_untrusted_manifest_pin_cannot_open_media(corpus,monkeypatch,pin):
    c=corpus;opened=instrument(c,monkeypatch)
    with pytest.raises(ValueError):
        with inputs.prepare(c.root,c.ident,expected_manifest_digest=pin,snapshot_parent=c.parent,
            operation_state=c.state,cleanup_receipt=c.cleanup):pass
    assert set(opened)<={c.folder/'manifest.json'}
    assert not list(c.parent.iterdir())


def test_changed_train_jsonl_is_rejected_before_media(corpus,monkeypatch):
    c=corpus;opened=instrument(c,monkeypatch)
    write(c.folder/'train.jsonl',b'{}\n')
    with pytest.raises(ValueError,match='TRAIN_RECORDS_CHANGED'):
        with prepare(c):pass
    assert set(opened)<=c.allowed_metadata


@pytest.mark.parametrize('mutation',['test_label','wrong_path','duplicate_id','group_overlap'])
def test_malformed_or_cross_split_train_metadata_fails_before_media(corpus,monkeypatch,mutation):
    c=corpus;opened=instrument(c,monkeypatch);row=c.training[-1]
    if mutation=='test_label':row['split']='test'
    elif mutation=='wrong_path':row['video']=c.rows[0]['video']
    elif mutation=='duplicate_id':row.update(c.training[0])
    else:
        for index in range(16):
            original=c.training[index];new=deepcopy(c.rows[index]);new['split']='train';original.clear();original.update(new)
    c.manifest['splits']['train']['sha256']=write(c.folder/'train.jsonl',b'\n'.join(kubric.packed(r)for r in c.training)+b'\n');c.save()
    with pytest.raises(ValueError):
        with prepare(c):pass
    assert set(opened)<=c.allowed_metadata


@pytest.mark.parametrize('change',['hash','symlink','parent_symlink','hardlink'])
def test_changed_selected_video_or_link_is_rejected_and_partial_snapshot_removed(corpus,monkeypatch,change):
    c=corpus;opened=instrument(c,monkeypatch);video=c.root/c.selected[0]['video']
    if change=='hash':write(video,b'CHANGED')
    elif change=='symlink':video.unlink();video.symlink_to(c.root/c.selected[-1]['video'])
    elif change=='hardlink':os.link(video,c.root/'extra.mp4')
    else:
        parent=video.parent;moved=parent.with_name('moved');parent.rename(moved);parent.symlink_to(moved,target_is_directory=True)
    with pytest.raises(ValueError):
        with prepare(c):pass
    assert not list(c.parent.glob('dataset-snapshot-*'))
    assert probe.load(c.cleanup)['snapshot_removed']is True


def test_source_swaps_after_snapshot_do_not_redirect_engine_reads(corpus):
    from ml.ltx_lab import campaign_engine
    c=corpus
    with prepare(c)as prepared:
        for row in c.selected:
            original=c.root/row['video'];original.unlink();original.symlink_to('/unavailable-sealed-test')
            video=campaign_engine.source_video(prepared['snapshot_root'],row)
            assert video.read_bytes()==b'SYNTHETIC VIDEO'


@pytest.mark.parametrize('start,drained',[(False,False),(True,True)])
def test_cleanup_follows_original_drain_or_pre_admission(corpus,start,drained):
    c=corpus
    with pytest.raises(RuntimeError):
        with prepare(c)as prepared:
            snapshot=prepared['snapshot_root'];c.state.update(start_sent=start,drained=drained)
            raise RuntimeError('Synthetic original operation failure')
    assert not snapshot.exists()and probe.load(c.cleanup)['snapshot_removed']is True


def test_uncertain_original_cuda_retains_snapshot_and_status_only_receipt(corpus):
    c=corpus
    with pytest.raises(RuntimeError):
        with prepare(c)as prepared:
            snapshot=prepared['snapshot_root'];c.state.update(start_sent=True,drained=False,native_action_id='original')
            raise RuntimeError('Uncertain original CUDA operation')
    assert snapshot.exists()and len(list(snapshot.rglob('*.mp4')))==4
    receipt=probe.load(c.cleanup)
    assert receipt['state']=='retained_pending_original_cuda_drain'
    assert receipt['status_only']is True and receipt['snapshot_removed']is False
    assert receipt['native_action_id']=='original'
    with pytest.raises(ValueError,match='INITIAL_CUSTODY_STATE'):prepare(c)
    c.state.update(start_sent=False,drained=False)
    with pytest.raises(ValueError,match='CLEANUP_RECEIPT_SCOPE'):prepare(c)


def test_copy_budget_failure_removes_partial_files_before_admission(corpus,monkeypatch):
    c=corpus;monkeypatch.setattr(inputs,'MAX_SNAPSHOT_BYTES',1)
    with pytest.raises(ValueError,match='SNAPSHOT_SIZE'):
        with prepare(c):pass
    assert not list(c.parent.glob('dataset-snapshot-*'))
    assert probe.load(c.cleanup)['snapshot_removed']is True


def test_existing_namespace_prevents_any_new_input_reads(corpus,monkeypatch):
    c=corpus;write(c.parent/'partial-original.json',b'{}')
    monkeypatch.setattr(inputs,'prepare',lambda *a,**kw:pytest.fail('Never prepare a replacement original'))
    with pytest.raises(ValueError,match='ORIGINAL_INTENT_EXISTS_STATUS_ONLY'):
        probe.run(SimpleNamespace(output=c.parent))


def test_scope_helper_enters_probe_source_closure():
    assert 'infra/gpu/ltx_probe_inputs.py'in probe.source_files()


@pytest.mark.parametrize('device',[0,4])
def test_real_probe_body_mounts_only_private_snapshot_readonly_without_start(corpus,monkeypatch,tmp_path,device):
    from ml.ltx_lab import spec
    c=corpus;captured={}
    ffmpeg=tmp_path/'ffmpeg';write(ffmpeg,b'CPU-ONLY SYNTHETIC EXECUTABLE IDENTITY')
    source=probe.source_files();image={'sources':source,'executor_digest':probe.checksum(source),
        'cpu_import_ready':True,'engine_digest':source['ml/ltx_lab/campaign_engine.py'],
        'image_digest':'sha256:'+'a'*64,'recipe_digest':'b'*64}
    image_path=tmp_path/'image.json';write(image_path,probe.packed(image))
    class Docker:
        client=SimpleNamespace(close=lambda:None)
        def call(self,*_):return {'Config':{'Labels':{probe.LABEL:image['recipe_digest']}}}
        def create(self,name,body):
            captured['body']=body
            mount=next(m for m in body['HostConfig']['Mounts']if m['Target']=='/dataset')
            snap=Path(mount['Source']);captured['snapshot']=snap
            assert mount['ReadOnly']is True and snap!=c.root and snap.parent==c.parent
            assert {str(p.relative_to(snap))for p in snap.rglob('*.mp4')}=={r['video']for r in c.selected}
            raise ValueError('SYNTHETIC_STOP_BEFORE_CREATE')
        def start(self,*_):pytest.fail('Synthetic mount check must never start a model')
    class GPU:
        STATE=tmp_path
        @contextmanager
        def exclusive(self):yield
        @contextmanager
        def admission_maintenance(self,_):yield
        def applied(self,_):return {'cells':{}}
        def foreign_allocations(self,*_):return False
        def assert_activation_faults_clear(self,_):pass
        def fence_controller(self,*_):pytest.fail('No CUDA was admitted; do not create a false fence')
    GPU.Docker=Docker
    monkeypatch.setattr(spec,'verify_base',lambda *_:None)
    uuid=probe.GPU_UUID if device==4 else 'GPU-00000000-0000-0000-0000-000000000000'
    monkeypatch.setattr(probe.subprocess,'check_output',lambda *a,**kw:uuid+'\n')
    monkeypatch.setattr(probe,'_deployment',lambda *_:GPU())
    monkeypatch.setattr(probe,'prepare_peer',lambda *a,**kw:{'prior_profile':None,'container_name':'never-created'})
    args=SimpleNamespace(output=c.parent,dataset_root=c.root,import_id=c.ident,
        expected_manifest_digest=c.manifest['manifest_digest'],image_record=image_path,
        weights=tmp_path,gpu_uuid=uuid,device=device,ffmpeg=ffmpeg,trial='S15',steps=2,
        max_wall_seconds=300,deterministic=False,resume_from=None,deployment_root=tmp_path)
    with pytest.raises(ValueError,match='SYNTHETIC_STOP_BEFORE_CREATE'):probe.run(args)
    assert captured['body']['HostConfig']['NetworkMode']=='none'
    assert captured['body']['HostConfig']['DeviceRequests']==[{'Driver':'nvidia','DeviceIDs':[str(device)],'Capabilities':[['gpu']]}]
    assert next(m for m in captured['body']['HostConfig']['Mounts']if m['Target']=='/shared')['Source']==str(tmp_path/'devices'/str(device))
    env=dict(v.split('=',1)for v in captured['body']['Env'])
    assert env['NVIDIA_VISIBLE_DEVICES']==str(device)and env['TULSHE_NATIVE_GPU_LOCK']==f'/shared/gpu{device}.lock'
    assert not captured['snapshot'].exists()
    intent=probe.load(c.parent/'inputs/intent.json');receipt=probe.load(c.parent/'inputs/dataset-input-scope.json')
    assert intent['device']==probe.load(c.parent/'inputs/config.json')['physical_device']==device
    assert intent['dataset_input_scope_digest']==probe.checksum(receipt)
    assert probe.load(c.parent/'dataset-input-cleanup.json')['snapshot_removed']is True


def test_child_rehashes_all_four_snapshots_before_any_cuda_work(corpus):
    from ml.ltx_lab import campaign_engine
    c=corpus
    with prepare(c)as prepared:
        receipt=inputs.verify_snapshot(prepared['snapshot_root'],prepared['selected_records'],prepared['input_scope'])
        assert receipt['verified_video_files']==4 and receipt['cuda_calls']==0
        # Change even the last selected input; it cannot hide behind an update
        # order that happens not to train on one of the selected examples.
        last=prepared['snapshot_root']/c.selected[-1]['video'];write(last,b'MUTATED AFTER PREPARE')
        with pytest.raises(ValueError,match='SNAPSHOT_VIDEO_CHANGED'):
            inputs.verify_snapshot(prepared['snapshot_root'],prepared['selected_records'],prepared['input_scope'])
        with pytest.raises(ValueError,match='CAMPAIGN_VIDEO_CHANGED'):
            campaign_engine.source_video(prepared['snapshot_root'],c.selected[-1])


def test_child_scope_cannot_silently_replace_or_drop_records(corpus):
    c=corpus
    with prepare(c)as prepared:
        changed=deepcopy(prepared['selected_records']);changed[-1]['sample_id']='scn99999-cam00'
        with pytest.raises(ValueError,match='SNAPSHOT_RECORDS_CHANGED'):
            inputs.verify_snapshot(prepared['snapshot_root'],changed,prepared['input_scope'])


def test_child_stops_on_mutated_snapshot_before_cuda_identity_or_model_calls(corpus,monkeypatch):
    import io
    from ml.native import custody
    from ml.ltx_lab import campaign_engine
    c=corpus;events=[];receipts={};verify=inputs.verify_snapshot
    with prepare(c)as prepared:
        write(prepared['snapshot_root']/c.selected[-1]['video'],b'MUTATED SNAPSHOT')
        intent={'config_digest':'a'*64,'dataset_digest':'b'*64,
            'dataset_input_scope_digest':probe.checksum(prepared['input_scope'])}
        bodies={'/probe/intent.json':intent,'/probe/config.json':{'config_digest':'a'*64,'dataset_digest':'b'*64},
            '/probe/records.json':prepared['selected_records'],'/probe/dataset-input-scope.json':prepared['input_scope']}
        monkeypatch.setattr(probe,'load',lambda p,*a,**kw:bodies[str(p)])
        monkeypatch.setattr(probe,'file_sha',lambda *_:'c'*64)
        monkeypatch.setattr(probe.sys,'stdin',SimpleNamespace(buffer=io.BytesIO(b'{}')))
        monkeypatch.setattr(probe,'write',lambda p,value:receipts.update({str(p):value}))
        monkeypatch.setattr(inputs,'verify_snapshot',lambda root,records,scope_receipt:verify(
            prepared['snapshot_root'],records,scope_receipt))
        monkeypatch.setattr(custody,'inherited_descriptor',lambda *a,**kw:events.append('custody'))
        monkeypatch.setattr(custody,'verify_cuda',lambda *a,**kw:events.append('cuda'))
        monkeypatch.setattr(campaign_engine,'run',lambda *a,**kw:events.append('model'))
        probe.child()
        assert events==[]
        assert receipts['/output/child-receipt.json']['error_code']=='PROBE_SNAPSHOT_VIDEO_CHANGED'
