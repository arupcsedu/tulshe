"""Release routing transitions, independent of model loading/evaluation tests."""
import pytest
from pathlib import Path
from .pretrained_registry import Registry
from .pipeline import write_json

@pytest.mark.parametrize('current',[False,True])
def test_signed_public_snapshot_keeps_exact_legacy_or_helper_format(tmp_path,monkeypatch,current):
    import base64,hashlib
    from .pipeline import digest,packed,TrainingError
    from .pretrained import MODEL,BASE_DIGEST
    from .serving_http import PUBLIC_SOURCES,LEGACY_PUBLIC_SOURCES,source_hashes
    value=Registry(tmp_path/'registry');ident='pretrained-release-'+'a'*16
    folder=value.path(ident);code=folder/'code/ml';code.mkdir(parents=True)
    names=PUBLIC_SOURCES if current else LEGACY_PUBLIC_SOURCES
    for name in names:(code/name).write_text('frozen '+name)
    (code/'__init__.py').write_bytes(Path(__file__).with_name('__init__.py').read_bytes())
    (folder/'adapter.safetensors').write_bytes(b'unit adapter, never loaded')
    manifest={'release_id':ident,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,
        'adapter_sha256':hashlib.sha256((folder/'adapter.safetensors').read_bytes()).hexdigest(),
        'runtime_code_digest':digest(source_hashes(code))}
    signed={'manifest':manifest,'signature':base64.b64encode(value.key.sign(packed(manifest))).decode(),'algorithm':'Ed25519'}
    write_json(folder/'manifest.json',signed)
    assert value.read(ident)==manifest
    initializer=code/'__init__.py';original=initializer.read_bytes()
    initializer.write_bytes(original+b'\nraise RuntimeError("unbound initializer")\n')
    from unittest.mock import Mock
    from . import launch_pretrained
    monkeypatch.setattr(launch_pretrained,'configured',lambda:value)
    process=Mock();monkeypatch.setattr(launch_pretrained.subprocess,'run',process)
    with pytest.raises(TrainingError):launch_pretrained.launch(ident,tmp_path/'unused-model',18200)
    process.assert_not_called()
    initializer.write_bytes(original)
    if current:(code/'serving_http.py').unlink()
    else:(code/'serving_http.py').write_text('unbound helper')
    with pytest.raises(TrainingError):value.read(ident)

def test_public_registration_copies_closed_five_file_snapshot_without_model_evaluation(tmp_path,monkeypatch):
    import hashlib,json
    from .pipeline import digest
    from .pretrained import MODEL,REVISION,BASE_DIGEST
    from .serving_http import PUBLIC_SOURCES,source_hashes
    experiment=tmp_path/'experiment';experiment.mkdir()
    data=json.loads(Path(__file__).with_name('fixtures').joinpath('dataset.json').read_text())
    adapter=b'unit adapter bytes; model evaluation is an explicit fixture'
    (experiment/'adapter.safetensors').write_bytes(adapter);adapter_sha=hashlib.sha256(adapter).hexdigest()
    config={'model_id':MODEL,'upstream_revision':REVISION,'base_checkpoint_digest':BASE_DIGEST,
        'dataset_digest':digest(data),'rank':2,'targets':['model.layers.0.self_attn.q_proj'],'max_sequence_tokens':128}
    checkpoint={'dataset_manifest':data,'config':config,'tensor_file':'adapter.safetensors','tensor_sha256':adapter_sha}
    checkpoint['checkpoint_digest']=digest(checkpoint)
    write_json(experiment/'checkpoint.json',checkpoint)
    write_json(experiment/'metrics.json',{'adapter_sha256':adapter_sha,'checkpoint_digest':checkpoint['checkpoint_digest'],
        'total_steps':1,'state':'completed','after':{'loss':1.0}})
    value=Registry(tmp_path/'registry')
    monkeypatch.setattr(value,'evaluate',lambda path:{'adapter_sha256':adapter_sha,'checkpoint_digest':checkpoint['checkpoint_digest'],
        'dataset_digest':digest(data),'before':{'loss':2.0},'after':{'loss':1.0,'sequences':2}})
    manifest=value.register(experiment);code=value.path(manifest['release_id'])/'code/ml'
    assert set(path.name for path in code.iterdir())==set(PUBLIC_SOURCES)
    assert len(PUBLIC_SOURCES)==5 and manifest['runtime_code_digest']==digest(source_hashes(code,closed=True))
    assert manifest['quality_qualified'] is False and manifest['production_eligible'] is False
    assert value.read(manifest['release_id'])==manifest


@pytest.fixture
def registry(tmp_path,monkeypatch):
    value=Registry(tmp_path)
    # This packet tests routing state only. Separate registry suites verify
    # signatures, actual checkpoint evaluation and live warm-cell health.
    monkeypatch.setattr(value,'read',lambda ident:{'release_id':ident})
    write_json(tmp_path/'routing.json',{'current':'release_A','previous':'release_B','canary':None,'percentage':0,'paused':False,'retired':[],'warm':{'release_A':18200,'release_B':18201},'last_action':'promote'})
    return value

def test_rollback_of_canary_preserves_current_and_its_previous_target(registry):
    registry.rollout('release_B',1)
    result=registry.rollback()
    assert (result['current'],result['previous'],result['canary'],result['percentage'])==('release_A','release_B',None,0)
    assert registry.rollback()==result

def test_promote_current_clears_candidate_and_rollback_does_not_switch_baseline(registry):
    registry.rollout('release_B',25)
    result=registry.rollout('release_A',100)
    assert result['current']=='release_A' and result['canary'] is None and result['percentage']==0
    assert registry.rollback()==result

def test_full_promotion_rollback_restores_previous_once(registry):
    registry.rollout('release_B',1)
    promoted=registry.rollout('release_B',100)
    assert promoted['current']=='release_B' and promoted['previous']=='release_A'
    result=registry.rollback()
    assert result['current']=='release_A' and result['canary'] is None
    assert registry.rollback()==result

def test_first_canary_can_be_abandoned_without_previous_full_release(registry):
    state=registry.state();state['previous']=None;write_json(registry.root/'routing.json',state)
    registry.rollout('release_B',5)
    assert registry.rollback()['current']=='release_A'
