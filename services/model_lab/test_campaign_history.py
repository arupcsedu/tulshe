"""Public-evidence history controls; synthetic transport makes no GPU calls."""
from copy import deepcopy
from pathlib import Path
from types import ModuleType

import pytest

from . import campaign_native as host, campaign_history as history
from .test_campaign_native import world, json_file
from services.api.model_lab_engineering_calibration import verify_engineering_result


def historical_profile(w, version=2):
    # Reconstruct the exact trusted old public code map, excluding only the
    # subsequently added CPU camera module. No original secret/data is needed.
    sources = {name:host.spec.file_sha(host.spec.ROOT/name) for name in host.spec.source_files()}
    sources.pop('ml/ltx_lab/kubric_track_evaluation.py',None)
    for name in ['infra/gpu/ltx_campaign_probe.py','infra/gpu/ltx_probe_inputs.py']:
        sources[name]=host.spec.file_sha(host.spec.ROOT/name)
    assert host.spec.digest(sources)==history.CLOSURE
    p=deepcopy(w.p)
    p.update(host_source_sha256=host.LEGACY_HOST_SHA256 if version==1 else host.TELEMETRY_V2_HOST_SHA256,
        source_sha256=sources,executor_digest=history.EXECUTOR,engine_digest=history.ENGINE)
    if version==1:
        p.pop('max_pipeline_wall_seconds');p.pop('telemetry_source_sha256')
    image={'schema_version':host.probe.SCHEMA+'-image-v1','base_image':host.probe.BASE_IMAGE,
        'sources':sources,'dockerfile_sha256':'bbb2d0a3b2066a66d1b51483e3c7071b2f2931316b97eda988909ec92719a8b5'}
    assert host.spec.digest(image)==history.RECIPE
    image.update(recipe_digest=history.RECIPE,image_digest=history.IMAGE,executor_digest=history.CLOSURE,
        engine_digest=history.ENGINE,cpu_import_ready=True,gpu_calls=0)
    image_path=json_file(w.path.parent/f'history-image-v{version}.json',image)
    p['image_record']=str(image_path);p['image_record_sha256']=host._sha(image_path)
    profile_path=json_file(w.path.parent/f'history-profile-v{version}.json',p)
    return profile_path,p,image


@pytest.mark.parametrize('version',[1,2])
def test_known_history_is_readonly_public_key_only_and_ignores_new_glob_entries(world,monkeypatch,version):
    path,p,_=historical_profile(world,version)
    # Actual private-key material is execution-only, never needed by history.
    p['signing_private_key_file']=str(world.path.parent/'offline-unavailable-private-key.pem');json_file(path,p)
    verifier=host.verification_host(path)
    monkeypatch.setattr(host.probe,'source_files',lambda:pytest.fail("history must not compare today's expanded glob"))
    monkeypatch.setattr(host.spec,'source_digest',lambda:pytest.fail('history must use exact old executor digest'))
    loaded=verifier.load_profile(path)
    assert loaded['historical_verification_only']is True and loaded['key']is None
    assert loaded['value']==p and len(loaded['public_key'])==32
    for name in ['execute','execute_engineering','execute_prospective_calibration','_execute','_inputs','_signed','_cancel']:
        assert not hasattr(verifier,name)
    assert not hasattr(verifier.probe,'Docker')and not world.calls


@pytest.mark.parametrize('damage',['source-map','executor','engine','image','recipe','telemetry','dataset-pin','cap','host'])
def test_history_refuses_unsupported_or_changed_pins(world,damage):
    path,p,image=historical_profile(world,2)
    if damage=='source-map':p['source_sha256']['ml/ltx_lab/campaign.py']='0'*64
    elif damage=='executor':p['executor_digest']='0'*64
    elif damage=='engine':p['engine_digest']='0'*64
    elif damage=='telemetry':p['telemetry_source_sha256']='0'*64
    elif damage=='dataset-pin':p['dataset_digest']='not-a-digest'
    elif damage=='cap':p['max_steps']=True
    elif damage=='host':p['host_source_sha256']='0'*64
    else:
        image['image_digest'if damage=='image'else'recipe_digest']='sha256:'+'0'*64 if damage=='image'else'0'*64
        json_file(Path(p['image_record']),image);p['image_record_sha256']=host._sha(p['image_record'])
    json_file(path,p)
    with pytest.raises(ValueError):host.verification_host(path).load_profile(path)
    assert not world.calls


def test_any_changed_old_source_file_fails_even_when_old_manifest_is_unchanged(world,monkeypatch):
    path,_,_=historical_profile(world,2);original=host.spec.file_sha
    target=host.spec.ROOT/'ml/ltx_lab/campaign.py'
    monkeypatch.setattr(host.spec,'file_sha',lambda p:'0'*64 if Path(p)==target else original(p))
    with pytest.raises(ValueError,match='HISTORICAL_SOURCE_CHANGED'):
        host.verification_host(path).load_profile(path)
    assert not world.calls


def test_current_execution_loader_never_accepts_archived_profiles(world):
    for version in [1,2]:
        path,_,_=historical_profile(world,version)
        with pytest.raises(ValueError):host.load_profile(path)
    assert not world.calls


def test_wrong_cached_history_module_origin_cannot_call_a_verifier(world,monkeypatch):
    import services.model_lab as package
    path,_,_=historical_profile(world,2)
    foreign=ModuleType('synthetic.wrong_history');foreign.__file__=str(world.path.parent/'wrong.py')
    foreign.Verifier=lambda *_:pytest.fail('wrong origin must not run')
    monkeypatch.setattr(package,'campaign_history',foreign)
    with pytest.raises(ValueError,match='VERIFIER_ORIGIN'):host.verification_host(path)
    assert not world.calls


@pytest.mark.parametrize('version',[1,2])
def test_wrong_cached_archive_origin_fails_before_any_archive_helper(world,monkeypatch,version):
    import services.model_lab as package
    path,_,_=historical_profile(world,version)
    foreign=ModuleType('synthetic.wrong_archive');foreign.__file__=str(world.path.parent/'copied-archive.py')
    foreign.load_profile=lambda *_:pytest.fail('foreign archive must not run')
    monkeypatch.setattr(package,'campaign_native_v'+str(version),foreign)
    with pytest.raises(ValueError,match='ARCHIVED_HOST_ORIGIN'):host.verification_host(path)
    assert not world.calls


def test_known_v2_signed_synthetic_receipt_preserves_telemetry_after_glob_growth(world,monkeypatch):
    """Simulate the old CPU closure; all native transport remains synthetic."""
    from . import campaign_native_v2 as archive
    w=world;path,p,image=historical_profile(w,2)
    w.image.clear();w.image.update(image)
    with monkeypatch.context()as past:
        past.setattr(host.probe,'source_files',lambda:deepcopy(p['source_sha256']))
        past.setattr(host.spec,'source_digest',lambda:history.EXECUTOR)
        past.setattr(archive,'_inputs',host._inputs)
        result=archive.execute_engineering(path,w.config,native_action_id='synthetic_historical_v2')
    # Historical loader now uses fixed pins and old file hashes, not that test
    # simulation or today's expanded source glob. It exposes no execution API.
    measured=host.verified_resource_measurements(result,profile_path=path)
    assert measured['pipeline_wall_seconds']>=measured['allocated_gpu_seconds']>=result['elapsed_seconds']>0
    verified=verify_engineering_result(result,profile_path=path)
    assert verified['measured_resources']['pipeline_wall_seconds']==measured['pipeline_wall_seconds']
    assert verified['coverage']['max_pipeline_wall_seconds']==p['max_pipeline_wall_seconds']
    assert verified['scientific_training_admitted']is False
