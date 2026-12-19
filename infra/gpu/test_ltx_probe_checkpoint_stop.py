"""CPU-only cancellation/durability tests; checkpoint tensors are opaque fixtures."""
from pathlib import Path
from types import SimpleNamespace
import os
import random

import pytest

from infra.gpu import ltx_campaign_probe as probe
from infra.gpu.test_ltx_campaign_probe import checkpoint_fixture
from ml.ltx_lab import campaign,spec


@pytest.fixture
def checkpoint(tmp_path):
    tmp_path.chmod(0o700)
    old,_,records=checkpoint_fixture(tmp_path)
    config=campaign.freeze_run('S02',records,'a'*64,steps=4,
        validation_ids=[records[-1]['sample_id']],max_wall_seconds=300,
        max_output_bytes=8*1024**3,deterministic=True)
    output=tmp_path/'output';root=output/'training/checkpoints';root.mkdir(parents=True,mode=0o700)
    path=root/'step-00002';old.rename(path)
    manifest=probe.load(path/'manifest.json');manifest.update({k:config[k]for k in
        ['config_digest','recipe_digest','dataset_digest','records_digest']})
    manifest.update(step=2,sample_order_digest=spec.digest(campaign.training_order(records,config['recipe'],4)))
    (path/'manifest.json').unlink();probe.write(path/'manifest.json',manifest)
    intent={'native_action_id':'original-kprobe','stop_after_checkpoint':True,
        'stop_after_checkpoint_step':2,'resume_checkpoint':None}
    intent_path=tmp_path/'intent.json';probe.write(intent_path,intent)
    return SimpleNamespace(output=output,path=path,config=config,records=records,intent=intent,intent_path=intent_path)


def stop(c):return probe.CheckpointStop(c.output,c.intent,c.config,c.records,c.intent_path)


def test_midpoint_payloads_and_ancestor_dirs_are_fsynced_before_exclusive_trigger(checkpoint,monkeypatch):
    c=checkpoint;events=[];fsync=os.fsync;write=probe.write
    def sync(fd):
        events.append(('fsync',os.readlink(f'/proc/self/fd/{fd}')));fsync(fd)
    def commit(path,value):
        required={str(c.path/name)for name in ['weights.safetensors','state.pt','manifest.json']}
        required|={str(c.path),str(c.path.parent),str(c.path.parent.parent),str(c.output)}
        assert required<={p for kind,p in events if kind=='fsync'}
        events.append(('trigger',str(path)));write(path,value)
    monkeypatch.setattr(probe.os,'fsync',sync);monkeypatch.setattr(probe,'write',commit)
    callback=stop(c);assert callback()is True
    marker=probe.load(c.output/'checkpoint-interruption.json')
    assert marker['checkpoint']==probe.resume_identity(c.path,c.config,c.records)
    assert marker['intent_sha256']==probe.file_sha(c.intent_path)
    assert marker['all_checkpoint_files_and_directories_fsynced']is True
    before=(c.output/'checkpoint-interruption.json').read_bytes()
    assert callback()is True and(c.output/'checkpoint-interruption.json').read_bytes()==before
    assert sum(kind=='trigger'for kind,_ in events)==1


def test_pending_checkpoint_does_not_cancel_or_reuse_progress_notification(checkpoint):
    c=checkpoint;c.path.rename(c.path.with_name('.step-00002.pending'))
    callback=stop(c)
    assert callback()is False and callback.trigger is None
    assert not(c.output/'checkpoint-interruption.json').exists()


def test_committed_directory_missing_manifest_fails_instead_of_training_past_it(checkpoint):
    c=checkpoint;(c.path/'manifest.json').unlink()
    with pytest.raises(ValueError,match='CHECKPOINT_INCOMPLETE'):stop(c)()
    assert not(c.output/'checkpoint-interruption.json').exists()


@pytest.mark.parametrize('name',['weights.safetensors','state.pt','manifest.json'])
def test_corrupt_midpoint_cannot_trigger_planned_interruption(checkpoint,name):
    c=checkpoint;(c.path/name).write_bytes(b'Changed synthetic checkpoint')
    with pytest.raises((ValueError,KeyError)):stop(c)()
    assert not(c.output/'checkpoint-interruption.json').exists()


def test_fsync_failure_cannot_publish_stop_evidence(checkpoint,monkeypatch):
    c=checkpoint
    def fail(_):raise OSError('Synthetic disk barrier failure')
    monkeypatch.setattr(probe.os,'fsync',fail)
    with pytest.raises(OSError):stop(c)()
    assert not(c.output/'checkpoint-interruption.json').exists()


def test_external_cancel_before_checkpoint_is_not_expected_stop_evidence(checkpoint):
    c=checkpoint;(c.output/'cancel').touch(mode=0o600)
    callback=stop(c);assert callback()is True and callback.trigger is None
    assert not(c.output/'checkpoint-interruption.json').exists()


def test_cooperative_guard_contract_raises_interrupted_error_after_trigger(checkpoint):
    c=checkpoint;callback=stop(c)
    def original_guard():
        if callback():raise InterruptedError('LTX campaign cancelled')
    with pytest.raises(InterruptedError):original_guard()
    child={'error_class':'InterruptedError','error_code':'PROBE_EXPECTED_CHECKPOINT_INTERRUPTION',
        'checkpoint_interruption_sha256':probe.file_sha(c.output/'checkpoint-interruption.json')}
    trigger=probe.validate_interruption(c.output,c.intent,c.config,c.records,child,c.intent_path)
    assert trigger['step']==2
    child['error_class']='RuntimeError'
    with pytest.raises(ValueError,match='INTERRUPT_EVIDENCE'):
        probe.validate_interruption(c.output,c.intent,c.config,c.records,child,c.intent_path)


@pytest.mark.parametrize('kwargs',[
    {'steps':1,'stop_after_checkpoint':True},
    {'steps':4,'stop_after_checkpoint':True,'resume_from':Path('/original-checkpoint')},
    {'steps':4,'stop_after_checkpoint':1},
    {'steps':True}, {'training_seed':True}, {'training_seed':41}, {'training_seed':45},
])
def test_invalid_stop_seed_or_resume_mix_is_rejected_before_eviction(kwargs):
    args={'steps':4,'training_seed':None,'stop_after_checkpoint':False,'resume_from':None,**kwargs}
    with pytest.raises(ValueError):probe.validate_probe_options(SimpleNamespace(**args))


def test_run_rejects_stop_resume_mix_before_dataset_or_gpu_preflight(tmp_path,monkeypatch):
    from infra.gpu import ltx_probe_inputs
    tmp_path.chmod(0o700)
    monkeypatch.setattr(ltx_probe_inputs,'prepare',lambda *a,**kw:pytest.fail('No input or GPU admission'))
    args=SimpleNamespace(output=tmp_path,steps=4,stop_after_checkpoint=True,resume_from=Path('/checkpoint'))
    with pytest.raises(ValueError,match='INTERRUPT_MIDPOINT_ONLY'):probe.run(args)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('seed',[None,42,43,44])
def test_optional_training_seeds_are_closed_and_defaults_preserve_config(checkpoint,seed):
    c=checkpoint;args=SimpleNamespace(steps=4,training_seed=seed,stop_after_checkpoint=False,resume_from=None)
    assert probe.validate_probe_options(args)==(seed,False)
    options=dict(steps=4,validation_ids=[c.records[-1]['sample_id']],max_wall_seconds=300,max_output_bytes=8*1024**3,deterministic=True)
    config=campaign.freeze_run('S17',c.records,'a'*64,training_seed=seed,**options)
    if seed in {None,42}:assert spec.packed(config)==spec.packed(campaign.freeze_run('S17',c.records,'a'*64,**options))
    else:assert config['recipe']['training_seed']==seed
    if seed==43:assert random.Random(seed).random()<config['recipe']['caption_dropout']
