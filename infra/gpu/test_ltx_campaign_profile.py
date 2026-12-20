"""Portable profile creation controls; no Docker/DB/GPU or dataset reads."""
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import ltx_campaign_profile as cli


def private(path,value):
    path.write_bytes(value);path.chmod(0o600);return path


@pytest.fixture
def setup(tmp_path,monkeypatch):
    dirs={}
    for name in ['deployment','dataset','weights','shared']:
        path=tmp_path/name;path.mkdir(mode=0o755 if name=='shared'else 0o700);dirs[name]=path
    forbidden=private(dirs['dataset']/'unopened.mp4',b'not media');forbidden.chmod(0)
    ffmpeg=private(tmp_path/'ffmpeg',b'fixture binary identity only')
    sources={'ml/source.py':'a'*64}
    monkeypatch.setattr(cli.probe,'source_files',lambda:dict(sources))
    monkeypatch.setattr(cli.spec,'source_digest',lambda:'b'*64)
    image={'schema_version':cli.probe.SCHEMA+'-image-v1','base_image':cli.probe.BASE_IMAGE,
        'sources':sources,'dockerfile_sha256':'c'*64}
    image.update(recipe_digest=cli.spec.digest(image),image_digest='sha256:'+'d'*64,
        executor_digest=cli.spec.digest(sources),
        engine_digest=cli.spec.file_sha(cli.spec.ROOT/'ml/ltx_lab/campaign_engine.py'),
        cpu_import_ready=True,gpu_calls=0)
    image_path=private(tmp_path/'image.json',cli.spec.packed(image))
    calls=[];real_read=cli.host._raw
    def bounded_read(path,*args,**kwargs):
        path=Path(path)
        assert not path.is_relative_to(dirs['dataset'])and not path.is_relative_to(dirs['weights'])
        calls.append(path)
        return real_read(path,*args,**kwargs)
    monkeypatch.setattr(cli.host,'_raw',bounded_read)
    def forbidden_native(*args,**kwargs):raise AssertionError('No Docker or GPU query belongs in profile creation')
    monkeypatch.setattr(cli.probe,'verify_physical_uuid',forbidden_native)
    monkeypatch.setattr(cli.probe,'_deployment',forbidden_native)
    args={'deployment_root':dirs['deployment'],'dataset_root':dirs['dataset'],'import_id':'e'*64,
        'dataset_digest':'f'*64,'weights':dirs['weights'],'ffmpeg':ffmpeg,'image_record':image_path,
        'expected_image_record_sha256':cli.spec.file_sha(image_path),'device':0,
        'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}
    return SimpleNamespace(args=args,dirs=dirs,image=image,image_path=image_path,calls=calls,
        output=dirs['shared']/'fresh',tmp=tmp_path)


@pytest.mark.parametrize('device',[0,4])
def test_create_exact_profile_and_fresh_private_keys_without_native_actions(setup,device):
    args={**setup.args,'device':device};before=setup.dirs['shared'].stat().st_mode
    receipt=cli.create_profile(setup.output,**args)
    loaded=cli.host.load_profile(setup.output/'profile.json');p=loaded['value']
    assert set(p)==cli.host.PROFILE_FIELDS and p['device']==device
    assert p['max_steps']==2 and p['max_wall_seconds']==600
    assert p['max_pipeline_wall_seconds']==600
    assert p['telemetry_source_sha256']==cli.spec.file_sha(cli.host.telemetry.__file__)
    assert receipt['resource_time_scopes']['training_gpu_seconds']=='controller_admission_reserved_device_seconds'
    assert p['max_output_bytes']==8*1024**3 and p['max_snapshot_bytes']==64*1024**2
    assert len(Path(p['signing_public_key_file']).read_bytes())==32
    assert Path(p['signing_private_key_file']).read_bytes().startswith(b'-----BEGIN PRIVATE KEY-----')
    assert p['public_key_sha256']==cli.spec.file_sha(p['signing_public_key_file'])
    assert receipt['gpu_calls']==receipt['docker_calls']==receipt['native_operations_executed']==0
    assert receipt['dataset_records_or_media_opened']is False
    assert receipt['deployment_settings_changed']is False
    assert not receipt['quality_qualified']and not receipt['release_qualified']
    assert not any(Path(p['operation_root']).iterdir())
    assert setup.dirs['shared'].stat().st_mode==before
    for path in setup.output.rglob('*'):
        assert path.stat().st_mode&0o777==(0o700 if path.is_dir()else 0o600)
    assert setup.output.stat().st_mode&0o777==0o700


@pytest.mark.parametrize('patch',[
    {'device':True},{'device':1},{'gpu_uuid':'GPU-unverified'},{'max_steps':True},{'max_steps':0},
    {'max_steps':2001},{'max_wall_seconds':59},{'max_wall_seconds':7201},
    {'max_output_bytes':0},{'max_output_bytes':257*1024**3},{'max_snapshot_bytes':True},
    {'max_snapshot_bytes':257*1024**3},{'import_id':'wrong'},{'dataset_digest':'wrong'},
    {'max_pipeline_wall_seconds':True},{'max_pipeline_wall_seconds':599},{'max_pipeline_wall_seconds':18001},
    {'max_pipeline_wall_seconds':600.0},
    {'expected_image_record_sha256':None},{'expected_image_record_sha256':'0'*64},
])
def test_bad_pins_devices_or_caps_fail_before_namespace_creation(setup,patch):
    with pytest.raises((ValueError,TypeError)):
        cli.create_profile(setup.output,**{**setup.args,**patch})
    assert not setup.output.exists()


@pytest.mark.parametrize('change',[
    lambda i:i.update(cpu_import_ready=False),lambda i:i.update(gpu_calls=False),
    lambda i:i.update(gpu_calls=1),lambda i:i.update(base_image='sha256:'+'0'*64),
    lambda i:i.update(sources={}),lambda i:i.update(engine_digest='0'*64),
    lambda i:i.update(recipe_digest='0'*64),lambda i:i.update(image_digest='mutable-tag'),
])
def test_authenticated_but_incompatible_image_record_never_creates_keys(setup,change):
    image=deepcopy(setup.image);change(image)
    private(setup.image_path,cli.spec.packed(image))
    args={**setup.args,'expected_image_record_sha256':cli.spec.file_sha(setup.image_path)}
    with pytest.raises(ValueError):cli.create_profile(setup.output,**args)
    assert not setup.output.exists()


@pytest.mark.parametrize('kind',['empty','partial','symlink'])
def test_existing_or_replaced_namespace_never_reused(setup,kind):
    if kind=='symlink':setup.output.symlink_to(setup.dirs['dataset'],target_is_directory=True)
    else:
        setup.output.mkdir(mode=0o700)
        if kind=='partial':private(setup.output/'original',b'preserve')
    before=(setup.output/'original').read_bytes()if kind=='partial'else None
    with pytest.raises(ValueError,match='FRESH_NAMESPACE'):
        cli.create_profile(setup.output,**setup.args)
    if kind=='partial':assert(setup.output/'original').read_bytes()==before


def test_incomplete_creation_preserves_original_namespace_and_disallows_retry(setup,monkeypatch):
    monkeypatch.setattr(cli.host,'load_profile',lambda _:(_ for _ in()).throw(ValueError('injected final check')))
    with pytest.raises(ValueError):cli.create_profile(setup.output,**setup.args)
    assert(setup.output/'keys/operator-private.pem').is_file()
    failure=json.loads((setup.output/'creation-failure.json').read_bytes())
    assert failure['partial_namespace_retained']is True and failure['automatic_retry_allowed']is False
    with pytest.raises(ValueError,match='FRESH_NAMESPACE'):cli.create_profile(setup.output,**setup.args)


def test_cap_boundaries_are_explicit_metadata_and_never_dispatch(setup):
    cli.create_profile(setup.output,**setup.args,max_steps=2000,max_wall_seconds=7200,
        max_output_bytes=256*1024**3,max_snapshot_bytes=256*1024**3,max_pipeline_wall_seconds=18000)
    loaded=cli.host.load_profile(setup.output/'profile.json')
    assert loaded['value']['max_steps']==2000
    assert loaded['value']['max_wall_seconds']==7200
    assert loaded['value']['max_pipeline_wall_seconds']==18000
    assert not list((setup.output/'operations').iterdir())


def test_verify_cli_reports_no_dispatch_and_does_not_modify_existing_profile(setup,capsys):
    cli.create_profile(setup.output,**setup.args)
    before={str(p.relative_to(setup.output)):p.read_bytes()for p in setup.output.rglob('*')if p.is_file()}
    result=cli.main(['verify','--profile',str(setup.output/'profile.json')])
    assert result['profile_valid']is True and result['dispatch']is False
    assert json.loads(capsys.readouterr().out)['gpu_calls']==0
    assert before=={str(p.relative_to(setup.output)):p.read_bytes()for p in setup.output.rglob('*')if p.is_file()}


def test_create_cli_requires_independent_image_record_pin(setup):
    with pytest.raises(SystemExit):cli.main(['create','--output',str(setup.output)])
    assert not setup.output.exists()


def test_private_cpu_receipt_permissions_are_enforced(setup):
    setup.image_path.chmod(0o644)
    with pytest.raises(ValueError):cli.create_profile(setup.output,**setup.args)
    assert not setup.output.exists()


def test_explicit_pipeline_cap_is_written_to_new_source_pinned_profile(setup):
    receipt=cli.create_profile(setup.output,**setup.args,max_pipeline_wall_seconds=1200)
    loaded=cli.host.load_profile(setup.output/'profile.json')
    assert loaded['value']['max_wall_seconds']==600 and loaded['value']['max_pipeline_wall_seconds']==1200
    assert receipt['max_pipeline_wall_seconds']==1200
    assert receipt['telemetry_source_sha256']==loaded['value']['telemetry_source_sha256']
    assert receipt['gpu_calls']==receipt['docker_calls']==0


def test_verify_cli_accepts_original_ac55_profile_only_as_historical_readonly(capsys):
    root=Path('/raid/arup/tulshe/.data/ltx-qualification-20261219/campaign-native-gpu0-rank8-v1')
    if not(root/'profile.json').exists():pytest.skip('Private original profile is unavailable on this machine')
    original=(root/'profile.json').read_bytes()
    value=cli.main(['verify','--profile',str(root/'profile.json')])
    assert value['historical_verification_only']is True and value['dispatch']is False
    assert value['gpu_calls']==value['docker_calls']==0 and(root/'profile.json').read_bytes()==original
