"""Finite inert transactions for the optional 64K cell and CPU companion."""
from copy import deepcopy
import hashlib,json
import pytest
from infra.gpu import research64k as install,two_a100 as ctl
from infra.gpu.test_advanced_media import world,files_under

@pytest.fixture
def long_world(world,monkeypatch):
    monkeypatch.setattr(install,'ROOT',world.root)
    monkeypatch.setattr(install,'DIRECTORY',world.root/'.data/research64k-bf16')
    deployment=ctl.applied(world.docker);record=deployment['cells']['research'];row=world.docker.rows[record['id']]
    row['Image']=row['Config']['Image']=install.IMAGE
    row['Config']['Entrypoint']=list(install.ENTRYPOINT)
    command=list(install.COMMAND)
    command[command.index('--context-length')+1]='32768'
    command[command.index('--max-total-tokens')+1]='32768'
    row['Config']['Cmd']=command
    for key in ('Memory','MemorySwap','PidsLimit','CapAdd'):row['HostConfig'].setdefault(key,None)
    record.update(image=install.IMAGE,fingerprint=ctl.fingerprint(row))
    ctl.private(ctl.STATE/'applied.json',deployment)
    world.docker.images['/images/'+install.IMAGE+'/json']={'Id':install.IMAGE,'Config':{'Env':[],'Volumes':None}}
    world.long=lambda:install.Installer(world.docker,world.cache)
    return world

def read(name='stage.json'):return json.loads((install.DIRECTORY/name).read_bytes())

def test_plan_has_no_resource_or_file_effects(long_world):
    before=files_under(long_world.root);rows=deepcopy(long_world.docker.rows)
    result=long_world.long().plan()
    assert result['physical_gpu']==0 and result['port']==18011
    assert result['model_starts']==result['generation_calls']==result['build_calls']==0
    assert long_world.docker.rows==rows and files_under(long_world.root)==before
    assert not long_world.docker.operations

def test_stage_preserves_all_old_cells_and_has_no_public_authority(long_world):
    old=deepcopy(long_world.docker.rows);result=long_world.long().stage()
    record=ctl.applied(long_world.docker)['cells'][install.KEY];row=long_world.docker.inspect(record['id'])
    assert ctl.device_ids(row)==[0]and row['State']['Running']is False
    assert row['Config']['Cmd']==install.COMMAND
    assert result['enabled']is result['api_flags_changed']is False
    config=read('runtime.json')
    assert config['enabled']is False and 'public_text_profile'not in config
    assert config['max_input_tokens']+config['max_output_tokens']+config['reserved_context_tokens']==65536
    assert config['cache_mode']=='disabled'and config['chat_template_kwargs']=={'enable_thinking':False}
    assert all(long_world.docker.rows[key]==value for key,value in old.items())
    mounts={m['Destination']:m for m in row['Mounts']}
    assert mounts['/models']['RW']is False and mounts['/run/cell.token']['RW']is False
    assert mounts['/shared']['Source']==str(ctl.STATE/'devices/0')
    assert install.KEY in ctl.layout()['groups']['0']

@pytest.mark.parametrize('change',['image','entrypoint','context','fp8','external-network'])
def test_wrong_ancestor_is_refused_before_any_installer_files(long_world,monkeypatch,change):
    record=ctl.applied(long_world.docker)['cells']['research'];row=long_world.docker.rows[record['id']]
    if change=='image':row['Image']='sha256:'+'a'*64;record['image']=row['Image']
    elif change=='entrypoint':row['Config']['Entrypoint']=['other']
    elif change=='context':row['Config']['Cmd'][-1]='bad'
    elif change=='fp8':row['Config']['Env'].append('SGLANG_FORCE_FP8_MARLIN=1')
    else:monkeypatch.setattr(long_world.docker,'network',lambda _: {'Internal':False})
    record['fingerprint']=ctl.fingerprint(row)
    deployment=json.loads((ctl.STATE/'applied.json').read_bytes());deployment['cells']['research']=record;ctl.private(ctl.STATE/'applied.json',deployment)
    with pytest.raises(RuntimeError):long_world.long().stage()
    assert not install.DIRECTORY.exists()and not long_world.docker.operations

@pytest.mark.parametrize('failure',['before','after'])
def test_gpu_create_uses_original_frozen_intent_on_ack_loss(long_world,failure):
    long_world.docker.failure=failure
    with pytest.raises(TimeoutError):long_world.long().stage()
    original=deepcopy(read()['intents']);token=(install.DIRECTORY/'service.token').read_bytes()
    long_world.docker.failure=None;long_world.long().stage()
    assert read()['intents']==original and(install.DIRECTORY/'service.token').read_bytes()==token
    assert len([r for r in long_world.docker.rows.values()if r['Name']=='/'+ctl.CELLS[install.KEY].name])==1

def test_cpu_tokenizer_is_separate_stopped_and_has_no_gpu_or_shared_mount(long_world):
    installer=long_world.long();installer.stage();before=deepcopy(long_world.docker.rows)
    plan=install.stage_tokenizer(installer,plan_only=True)
    assert plan['physical_devices']==[]and plan['generation_calls']==0
    assert long_world.docker.rows==before
    result=install.stage_tokenizer(installer);row=long_world.docker.inspect(install.TOKENIZER_NAME)
    assert row['State']['Running']is False and result['physical_devices']==[]
    host=row['HostConfig'];env=dict(x.split('=',1)for x in row['Config']['Env'])
    assert host['Runtime']=='runc'and host['DeviceRequests']==[]and host['Devices']==[]
    assert host['ReadonlyRootfs']is True and not host['PortBindings']and host['RestartPolicy']['Name']=='no'
    assert env['CUDA_VISIBLE_DEVICES']==''and env['NVIDIA_VISIBLE_DEVICES']=='void'
    assert '/shared'not in {m['Destination']for m in row['Mounts']}
    assert row['Config']['Cmd']==install.TOKENIZER_COMMAND
    assert all(long_world.docker.rows[key]==value for key,value in before.items())
    count=len(long_world.docker.operations);install.stage_tokenizer(installer)
    assert len(long_world.docker.operations)==count

@pytest.mark.parametrize('failure',['before','after'])
def test_cpu_tokenizer_unknown_create_is_observed_never_resubmitted(long_world,failure):
    installer=long_world.long();installer.stage();long_world.docker.failure=failure
    with pytest.raises(TimeoutError):install.stage_tokenizer(installer)
    long_world.docker.failure=None;count=len(long_world.docker.operations)
    if failure=='before':
        with pytest.raises(RuntimeError,match='UNCERTAIN_NO_REPLAY'):install.stage_tokenizer(installer)
    else:install.stage_tokenizer(installer)
    assert len(long_world.docker.operations)==count

def test_unknown_tokenizer_name_and_changed_original_are_never_adopted(long_world):
    installer=long_world.long();installer.stage()
    fake=deepcopy(next(iter(long_world.docker.rows.values())))
    fake.update(Id='f'*64,Name='/'+install.TOKENIZER_NAME);long_world.docker.rows[fake['Id']]=fake
    with pytest.raises(RuntimeError,match='UNKNOWN_TOKENIZER_HISTORY'):install.stage_tokenizer(installer)
    assert long_world.docker.rows[fake['Id']]==fake


def test_actual_docker_empty_exposed_ports_normalization_preserves_original_intent(long_world,monkeypatch):
    create=long_world.docker.create
    def actual(name,body):
        ident=create(name,body)
        if name==ctl.CELLS[install.KEY].name:long_world.docker.rows[ident]['Config']['ExposedPorts']=None
        return ident
    monkeypatch.setattr(long_world.docker,'create',actual)
    installer=long_world.long();installer.stage()
    original=deepcopy(read()['intents']);count=len(long_world.docker.operations)
    installer.stage()
    assert read()['intents']==original and len(long_world.docker.operations)==count
    assert original[install.KEY]['body']['ExposedPorts']=={}


def test_companion_cannot_substitute_cache_root_after_gpu_stage(long_world):
    installer=long_world.long();installer.stage();before=deepcopy(long_world.docker.rows)
    wrong=install.Installer(long_world.docker,long_world.cache/'another-root')
    with pytest.raises(RuntimeError,match='CHECKPOINT_SUBSTITUTION_REFUSED'):install.stage_tokenizer(wrong)
    assert long_world.docker.rows==before and not(install.DIRECTORY/'tokenizer').exists()


@pytest.mark.parametrize('v2',[False,True])
def test_fresh_companion_requires_exact_v2_plan_and_does_not_adopt_installer_journal(long_world,monkeypatch,v2):
    from tools import native_host
    installer=long_world.long();installer.stage();deployment=ctl.applied(long_world.docker)
    old_directory=install.DIRECTORY;fresh=old_directory.with_name('fresh-companion')
    monkeypatch.setattr(install,'DIRECTORY',fresh)
    plan_dir=long_world.root/'.data/fake-fresh-control';plan_dir.mkdir()
    (plan_dir/'plan.json').write_text('inert-original-fresh-plan')
    monkeypatch.setattr(native_host,'store',lambda:plan_dir)
    calls=[]
    def authority(docker,controller,*,stopped):
        assert docker is long_world.docker and controller is ctl and stopped is True
        calls.append('strict-native-authority')
        return {'nonce':'f'*32,'cells':dict.fromkeys(ctl.REBUILD_V2_CELLS if v2 else ctl.REBUILD_V1_CELLS)},deployment
    monkeypatch.setattr(native_host,'native_authority',authority)
    before=deepcopy(long_world.docker.rows)
    if not v2:
        with pytest.raises(RuntimeError,match='EXACT_FRESH_V2'):install.stage_tokenizer(installer,fresh=True)
        assert not fresh.exists()and long_world.docker.rows==before
    else:
        result=install.stage_tokenizer(installer,fresh=True)
        assert result['generation_calls']==0 and result['physical_devices']==[]
        assert not(fresh/'stage.json').exists()
        row=long_world.docker.inspect(install.TOKENIZER_NAME)
        assert row['Config']['Labels'][install.LABEL]=='f'*32
        assert row['HostConfig']['DeviceRequests']==[]and row['State']['Running']is False
        assert all(long_world.docker.rows[key]==value for key,value in before.items())
        journal=json.loads((fresh/'tokenizer/stage.json').read_bytes())
        assert journal['authority_sha256']==hashlib.sha256((plan_dir/'plan.json').read_bytes()).hexdigest()
    assert calls==['strict-native-authority']


@pytest.mark.parametrize('unknown',[False,True])
def test_cpu_actual_image_label_merge_retains_original_body_and_rejects_unknown(long_world,monkeypatch,unknown):
    installer=long_world.long();installer.stage()
    labels={'ai.sglang.version':'inert','maintainer':'public-immutable-image'}
    long_world.docker.images['/images/'+install.IMAGE+'/json']['Config']['Labels']=labels
    create=long_world.docker.create
    def actual(name,body):
        ident=create(name,body)
        if name==install.TOKENIZER_NAME:
            long_world.docker.rows[ident]['Config']['Labels']={**labels,**body['Labels'],**({'unrelated':'refuse'}if unknown else{})}
        return ident
    monkeypatch.setattr(long_world.docker,'create',actual)
    original_plan=install.stage_tokenizer(installer,plan_only=True)
    if unknown:
        with pytest.raises(RuntimeError,match='TOKENIZER_CONFIGURATION_CHANGED'):install.stage_tokenizer(installer)
        assert json.loads((install.DIRECTORY/'tokenizer/stage.json').read_bytes())['record']is None
    else:
        install.stage_tokenizer(installer)
        state=json.loads((install.DIRECTORY/'tokenizer/stage.json').read_bytes())
        assert state['body_sha256']==original_plan['body_sha256']and state['record']is not None
        count=len(long_world.docker.operations);install.stage_tokenizer(installer)
        assert len(long_world.docker.operations)==count


def test_main_companion_staging_preserves_exact_running_gpu_cell(long_world):
    installer=long_world.long();installer.stage()
    record=ctl.applied(long_world.docker)['cells'][install.KEY]
    gpu=long_world.docker.rows[record['id']];gpu['State']['Running']=True
    before=deepcopy(gpu)
    install.stage_tokenizer(installer)
    assert long_world.docker.rows[record['id']]==before
    cpu=long_world.docker.inspect(install.TOKENIZER_NAME)
    assert cpu['State']['Running']is False and cpu['HostConfig']['DeviceRequests']==[]
