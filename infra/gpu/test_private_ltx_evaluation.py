"""New private serving installer preserves all prior cells; Docker is fake."""
from copy import deepcopy
import os

import pytest

from infra.gpu import private_ltx_evaluation as install, two_a100 as ctl
from infra.gpu.test_advanced_media import world, files_under
from infra.gpu.test_story_video import story_world


@pytest.fixture
def private_world(story_world,monkeypatch):
    w=story_world;p=install.profile
    sources={'services/workers/media/native/private_ltx_runtime.py':'a'*64}
    source=p.digest(sources);image='sha256:'+'d'*64;recipe='e'*64
    monkeypatch.setattr(p,'source_files',lambda:dict(sources))
    monkeypatch.setattr(p,'source_digest',lambda:source)
    ready={'schema_version':p.SCHEMA,'base_image_id':p.BASE_IMAGE,'sources':sources,
           'executor_digest':source,'runtime_image_digest':image,'recipe_digest':recipe,
           'cpu_package_ready':True,'model_starts':0,'gpu_calls':0}
    path=w.root/'.data/private-image.json';install.new_file(path,p.packed(ready))
    w.docker.images['/images/'+image+'/json']={'Id':image,'Config':{
        'Entrypoint':[],'Cmd':list(install.CPU_COMMAND),'WorkingDir':'/app',
        'Env':['PATH=/usr/bin','CUDA_VERSION=13.0','HF_TOKEN=synthetic-never-copied'],
        'Labels':{install.LABEL:recipe,install.LABEL+'.source':source}}}
    adapters=w.root/'.data/private-adapter-registry-v2';adapters.mkdir(mode=0o700)
    w.private=lambda:install.Installer(w.docker,project_root=w.root,weights=w.weights['video-ltx25'],
        image_record=path,adapter_store=adapters,gpu_uuid='GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
    w.private_image=image;w.private_readiness=path
    return w


def test_private_plan_is_readonly_and_never_activates_peer(private_world):
    w=private_world;before=files_under(w.root);rows=deepcopy(w.docker.rows)
    result=w.private().plan()
    assert result['profile']=='private-ltx-eval'and result['model_starts']==0
    assert files_under(w.root)==before and w.docker.rows==rows and w.docker.operations==[]


@pytest.mark.parametrize('device',[0,4])
def test_fresh_revision_profile_does_not_reuse_prior_keys_requests_or_journal(tmp_path,device):
    original=install.profile_directory(tmp_path,device)
    revision=install.profile_directory(tmp_path,device,'r2')
    assert original.parent!=revision.parent and original.name==revision.name=='profile'
    assert revision.parent.name==original.parent.name+'-r2'
    for child in ['keys','requests','native-stage.json','client.json']:
        assert original.parent/child!=revision.parent/child


@pytest.mark.parametrize('namespace',['','../old','a/b','/absolute','Upper','x'*33,True,0])
def test_install_namespace_rejects_path_redirection_or_ambiguous_identifiers(tmp_path,namespace):
    with pytest.raises(install.profile.MediaError,match='PRIVATE_LTX_INSTALL_NAMESPACE'):
        install.profile_directory(tmp_path,0,namespace)


def test_private_stage_adds_only_one_stopped_cell_and_private_keys(private_world):
    w=private_world;prior=deepcopy(w.docker.rows);installer=w.private()
    result=installer.stage();row=w.docker.inspect(ctl.CELLS['private-ltx-eval'].name)
    assert result['model_starts']==result['generation_calls']==0
    assert row['State']['Running']is False and row['Image']==w.private_image
    assert row['HostConfig']['DeviceRequests']==[{'Driver':'nvidia','Count':0,'DeviceIDs':['4'],'Capabilities':[['gpu']],'Options':{}}]
    assert row['HostConfig']['ReadonlyRootfs']is True
    assert all(w.docker.rows[ident]==value for ident,value in prior.items())
    assert len(w.docker.rows)==len(prior)+1
    mounts={m['Destination']:m for m in row['Mounts']}
    assert mounts['/registry']['RW']is False and mounts['/run/signing-public.pem']['RW']is False
    assert mounts['/run/receipt-private.pem']['RW']is False
    assert not any('signing-private'in name for name in mounts)
    env=dict(item.split('=',1)for item in row['Config']['Env'])
    assert env['HF_TOKEN']==''and env['CUDA_VISIBLE_DEVICES']=='0'and env['NVIDIA_VISIBLE_DEVICES']=='4'
    assert env['TULSHE_PRIVATE_LTX_TOKEN_FILE']=='/run/service.token'
    launch=install.profile.load(installer.directory/'profile.json')
    assert launch['story_profile']['max_execution_seconds']==1800
    assert launch['story_profile']['enabled']is True
    assert launch['runtime_image_digest']==w.private_image
    for key in installer.keys.iterdir():assert key.stat().st_mode&0o777==0o600
    assert not any(operation[0]in {'start','stop','remove'}for operation in w.docker.operations)


def test_repeated_stopped_stage_reuses_exact_original_identity_and_keys(private_world):
    w=private_world;installer=w.private();installer.stage()
    rows=deepcopy(w.docker.rows);keys=files_under(installer.keys)
    assert w.private().stage()['already_installed']is True
    assert w.docker.rows==rows and files_under(installer.keys)==keys
    assert len(w.docker.operations)==1


def test_lost_create_ack_recovers_original_stopped_cell_without_replacement(private_world):
    w=private_world;installer=w.private();w.docker.failure='after'
    with pytest.raises(TimeoutError):installer.stage()
    original=w.docker.inspect(ctl.CELLS['private-ltx-eval'].name)
    assert original and not original['State']['Running']
    w.docker.failure=None;w.private().stage()
    assert w.docker.inspect(ctl.CELLS['private-ltx-eval'].name)['Id']==original['Id']
    assert len(w.docker.operations)==1


def test_runtime_scoped_store_is_a_new_mount_without_old_store_mutation(private_world):
    w=private_world;old=w.root/'.data/old-approval';old.mkdir(mode=0o700)
    install.new_file(old/'approval.json',b'{"historical":true}')
    before=files_under(old);w.private().stage()
    assert files_under(old)==before


def test_readiness_checks_keys_and_source_without_contacting_docker_or_gpu(private_world,monkeypatch):
    from services.workers.media.native import private_ltx_client as client
    w=private_world;installer=w.private();result=installer.stage()
    monkeypatch.setenv(install.profile.CONFIG_ENV,result['client_config'])
    operations=list(w.docker.operations)
    assert client.readiness()['available']is True
    assert w.docker.operations==operations
    key=installer.keys/'receipt-public.pem';old=key.read_bytes();key.write_bytes(b'changed');key.chmod(0o600)
    assert client.readiness()['available']is False
    key.write_bytes(old);key.chmod(0o600)
    monkeypatch.setattr(install.profile,'source_digest',lambda:'f'*64)
    assert client.readiness()['available']is False


def test_private_build_context_has_no_credential_or_weight_paths():
    sources=install.profile.source_files()
    assert not any(name.startswith('.data/')or '.cache/'in name or 'credential'in name for name in sources)
    assert install.profile.BASE_IMAGE in install.dockerfile()
    assert 'ENTRYPOINT []'in install.dockerfile()


def test_gpu0_stage_is_a_distinct_stopped_cell_with_exact_selected_mounts(private_world,monkeypatch):
    from services.workers.media.native import private_ltx_client
    w=private_world;legacy=w.private();before=deepcopy(w.docker.rows)
    installer=install.Installer(w.docker,project_root=w.root,weights=legacy.checkpoint,
        image_record=legacy.readiness_path,adapter_store=legacy.adapter_store,
        gpu_uuid='GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',device=0)
    result=installer.stage();row=w.docker.inspect(ctl.CELLS['private-ltx-eval-gpu0'].name)
    assert result['physical_gpu']==0 and result['model_starts']==0 and row['State']['Running']is False
    assert row['HostConfig']['DeviceRequests'][0]['DeviceIDs']==['0']
    env=dict(item.split('=',1)for item in row['Config']['Env'])
    assert env['NVIDIA_VISIBLE_DEVICES']=='0' and env['TULSHE_STORY_PHYSICAL_DEVICE']=='0'
    assert env['TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE']=='0' and env['TULSHE_MEDIA_GPU_LOCK']=='/shared/gpu0.lock'
    assert env['TULSHE_STORY_RESOURCE_POOL_ID']=='gpu-image'
    shared=next(m for m in row['Mounts']if m['Destination']=='/shared')
    assert shared['Source']==str(ctl.STATE/'devices/0') and shared['RW']is True
    assert all(w.docker.rows[ident]==value for ident,value in before.items())
    assert ctl.applied(w.docker)['cells']['private-ltx-eval-gpu0']['assigned_device']==0
    monkeypatch.setenv(install.profile.CONFIG_ENV,result['client_config'])
    assert private_ltx_client.readiness()['available']is True
    assert private_ltx_client.readiness()['physical_device']==0
    assert install.profile.load(result['client_config'])['base_url']=='http://127.0.0.1:18129'
    assert not any(op[0]in{'start','stop','remove'}for op in w.docker.operations)
