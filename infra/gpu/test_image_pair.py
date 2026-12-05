"""Pure CPU stopped-cell transactions; fake Docker/checkpoints, no native calls."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import pytest

from infra.gpu import advanced_media as shared, image_pair as install, two_a100 as ctl
from infra.gpu.test_advanced_media import world, files_under


@pytest.fixture
def pair_world(world,monkeypatch):
    world.installer().stage(['image-reference'])
    world.docker.operations.clear();world.builds.clear();world.snapshots.clear()
    monkeypatch.setattr(install,'ROOT',world.root)
    monkeypatch.setattr(install,'DIRECTORY',world.root/'.data/image-pair')
    monkeypatch.setattr(install.pair,'source_digest',lambda:install.SOURCE)
    world.docker.images['/images/'+install.IMAGE+'/json']={'Id':install.IMAGE,'Config':{
        'Entrypoint':list(install.ENTRYPOINT),'Cmd':[],'WorkingDir':'/opt/tulshe','Labels':{
        'com.tulshe.image-pair.source_digest':install.SOURCE,'com.tulshe.image-pair.base_image':install.BASE}}}
    world.pair=lambda:install.Installer(world.docker,world.cache)
    return world


def journal():return json.loads((install.DIRECTORY/'stage.json').read_text())
def row(world):return world.docker.inspect(ctl.CELLS[install.KEY].name)


def test_controller_registers_only_explicit_new_static_cell(pair_world):
    cell=ctl.CELLS[install.KEY]
    assert(cell.name,cell.device,cell.port,cell.upstream,cell.free_mib)==('tulshe-image-pair-gpu0',0,18118,18118,32768)
    assert install.KEY not in ctl.layout()['groups']['0']
    assert install.KEY not in ctl.applied(pair_world.docker)['cells']


def test_plan_is_read_only_and_validates_prebuilt_and_existing_snapshot(pair_world):
    before=files_under(pair_world.root);containers=deepcopy(pair_world.docker.rows)
    value=pair_world.pair().plan()
    assert value['image']==install.IMAGE and value['source_digest']==install.SOURCE
    assert value['generation_calls']==value['model_starts']==value['build_calls']==0
    assert files_under(pair_world.root)==before and pair_world.docker.rows==containers
    assert not pair_world.docker.operations and not pair_world.builds
    assert pair_world.snapshots==[pair_world.pair().checkpoint]


def test_stage_exact_stopped_scope_unique_token_disabled_config_and_existing_cells_preserved(pair_world):
    before=deepcopy(pair_world.docker.rows);old=deepcopy(ctl.applied(pair_world.docker))
    template=pair_world.docker.inspect(old['cells']['image-reference']['id'])
    result=pair_world.pair().stage();created=row(pair_world)
    assert result['enabled']is False and result['api_flags_changed']is False
    assert result['build_calls']==result['generation_calls']==result['model_starts']==0
    assert created['State']['Running']is False and ctl.device_ids(created)==[0]
    assert created['Config']['Entrypoint']==['python3','-m','services.workers.image.pair_server']
    assert created['Config']['Cmd']==install.COMMAND and '-m'not in created['Config']['Cmd']
    assert created['Config']['User']in{'1006','1006:1006'}
    mounts={m['Destination']:m for m in created['Mounts']}
    assert set(mounts)=={'/runtime','/shared','/models/flux-klein','/run/pair.token'}
    assert mounts['/models/flux-klein']['Source']==str(pair_world.pair().checkpoint)
    assert mounts['/models/flux-klein']['RW']is False and mounts['/run/pair.token']['RW']is False
    assert mounts['/runtime']['Source']==str(install.DIRECTORY/'cell')and mounts['/runtime']['RW']
    assert mounts['/shared']['Source']==str(ctl.STATE/'devices/0')and mounts['/shared']['RW']
    secret=install.private_read(install.DIRECTORY/'service.token')
    old_token=next(m for m in template['Mounts']if m['Destination']=='/run/cell.token')
    assert secret.strip()!=Path(old_token['Source']).read_bytes().strip()
    assert str(old_token['Source'])not in {m['Source']for m in created['Mounts']}
    env=dict(item.split('=',1)for item in created['Config']['Env'])
    assert env['TULSHE_IMAGE_TOKEN_FILE']=='/run/pair.token'
    assert not any(k.endswith('TOKEN_FILE') and k!='TULSHE_IMAGE_TOKEN_FILE' and value for k,value in env.items())
    assert env['CUDA_VISIBLE_DEVICES']==env['NVIDIA_VISIBLE_DEVICES']=='0'
    assert env['TULSHE_IMAGE_GPU_LOCK']=='/shared/gpu0.lock'
    host=created['HostConfig']
    assert host['Memory']==host['MemorySwap']==64*1024**3 and host['PidsLimit']==512
    assert host['ReadonlyRootfs']is True and host['Privileged']is False and not host['PortBindings']
    assert host['CapDrop']==['ALL']and not host['CapAdd']and not host['Devices']
    assert host['RestartPolicy']['Name']=='no'and not host['AutoRemove']
    config=json.loads((install.DIRECTORY/'runtime.json').read_text())
    assert config==install.configuration(install.DIRECTORY/'service.token')and config['enabled']is False
    assert secret.strip().decode()not in json.dumps(journal())and secret.strip().decode()not in json.dumps(created)
    for name in ('','requests','home','hf','cache/xdg','cache/triton','cache/inductor'):
        assert(install.DIRECTORY/'cell'/name).stat().st_mode&0o777==0o700
    for ident,value in before.items():assert pair_world.docker.rows[ident]==value
    after=ctl.applied(pair_world.docker)
    assert all(after['cells'][key]==record for key,record in old['cells'].items())
    assert after['retained']==old['retained']and install.KEY in ctl.layout()['groups']['0']
    assert after['layout_sha256']==hashlib.sha256(ctl.LAYOUT.read_bytes()).hexdigest()
    assert journal()['phase']=='published'


@pytest.mark.parametrize('empty_cmd',[None,[]])
def test_empty_image_default_command_normalization_is_accepted(pair_world,empty_cmd):
    pair_world.docker.images['/images/'+install.IMAGE+'/json']['Config']['Cmd']=empty_cmd
    pair_world.pair().plan()


@pytest.mark.parametrize('change',['id','source-label','base-label','entrypoint','command','workdir','source-closure'])
def test_image_or_source_substitution_fails_before_creating_any_state(pair_world,monkeypatch,change):
    metadata=pair_world.docker.images['/images/'+install.IMAGE+'/json']
    if change=='id':metadata['Id']='sha256:'+'a'*64
    elif change=='source-label':metadata['Config']['Labels']['com.tulshe.image-pair.source_digest']='b'*64
    elif change=='base-label':metadata['Config']['Labels']['com.tulshe.image-pair.base_image']='sha256:'+'c'*64
    elif change=='entrypoint':metadata['Config']['Entrypoint']=['python3','-m','services.workers.image.server']
    elif change=='command':metadata['Config']['Cmd']=['--unreviewed']
    elif change=='workdir':metadata['Config']['WorkingDir']='/tmp'
    else:monkeypatch.setattr(install.pair,'source_digest',lambda:'d'*64)
    with pytest.raises(RuntimeError):pair_world.pair().stage()
    assert not install.DIRECTORY.exists()and not pair_world.docker.operations


def test_external_template_network_and_root_user_are_rejected(pair_world,monkeypatch):
    monkeypatch.setattr(pair_world.docker,'network',lambda _name:{'Internal':False})
    with pytest.raises(RuntimeError,match='INTERNAL_TEMPLATE'):pair_world.pair().stage()
    assert not install.DIRECTORY.exists()
    template=pair_world.docker.inspect(ctl.CELLS['image-reference'].name)
    monkeypatch.setattr(install.os,'getuid',lambda:0)
    with pytest.raises(RuntimeError,match='NONROOT_OWNER'):
        install.cell_body(template,pair_world.pair().checkpoint,install.DIRECTORY/'service.token','a'*32,pair_world.docker.images['/images/'+install.IMAGE+'/json'])


@pytest.mark.parametrize('failure',['before','after'])
def test_uncertain_create_retries_same_intent_token_and_at_most_one_effective_cell(pair_world,failure):
    pair_world.docker.failure=failure
    with pytest.raises(TimeoutError):pair_world.pair().stage()
    original=journal()['intents'];secret=(install.DIRECTORY/'service.token').read_bytes()
    assert row(pair_world)is not None if failure=='after'else row(pair_world)is None
    pair_world.docker.failure=None;pair_world.pair().stage()
    assert journal()['intents']==original and(install.DIRECTORY/'service.token').read_bytes()==secret
    assert len(pair_world.docker.operations)==1 and journal()['phase']=='published'
    before=deepcopy(pair_world.docker.rows);pair_world.pair().stage()
    assert pair_world.docker.rows==before and len(pair_world.docker.operations)==1


def test_unknown_canonical_name_and_unknown_installer_files_are_preserved(pair_world):
    foreign=deepcopy(pair_world.docker.inspect(ctl.CELLS['image-reference'].name))
    foreign.update(Id='1'*64,Name='/'+ctl.CELLS[install.KEY].name)
    pair_world.docker.rows[foreign['Id']]=foreign
    with pytest.raises(RuntimeError,match='UNKNOWN_CANONICAL'):pair_world.pair().stage()
    assert not install.DIRECTORY.exists()and pair_world.docker.rows[foreign['Id']]==foreign
    del pair_world.docker.rows[foreign['Id']]
    install.DIRECTORY.mkdir(mode=0o700);unknown=install.DIRECTORY/'unknown';unknown.write_bytes(b'preserve-unknown')
    with pytest.raises(RuntimeError,match='UNKNOWN_INSTALLER'):pair_world.pair().stage()
    assert unknown.read_bytes()==b'preserve-unknown'and not pair_world.docker.operations


@pytest.mark.parametrize('change',['owner','running','image','entrypoint','command','env','mount','device','memory','pids'])
def test_lost_ack_cannot_adopt_changed_or_running_cell(pair_world,change):
    pair_world.docker.failure='after'
    with pytest.raises(TimeoutError):pair_world.pair().stage()
    pair_world.docker.failure=None;created=next(r for r in pair_world.docker.rows.values()if r['Name']=='/'+ctl.CELLS[install.KEY].name)
    if change=='owner':created['Config']['Labels'][install.LABEL]='f'*32
    elif change=='running':created['State']['Running']=True
    elif change=='image':created['Image']='sha256:'+'0'*64
    elif change=='entrypoint':created['Config']['Entrypoint']=['sh']
    elif change=='command':created['Config']['Cmd'].append('--unreviewed')
    elif change=='env':created['Config']['Env'].append('UNREVIEWED=1')
    elif change=='mount':created['Mounts'][0]['Source']='/unowned-runtime'
    elif change=='device':created['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['4']
    elif change=='memory':created['HostConfig']['Memory']+=1024
    else:created['HostConfig']['PidsLimit']+=1
    before=deepcopy(pair_world.docker.rows)
    with pytest.raises(RuntimeError):pair_world.pair().stage()
    assert pair_world.docker.rows==before and len(pair_world.docker.operations)==1


@pytest.mark.parametrize('change',['token','token-mode','token-link','config-enabled','unknown-entry','journal','journal-phase','journal-token-hash','journal-publication'])
def test_unknown_private_state_is_never_overwritten(pair_world,change):
    pair_world.pair().stage();token=install.DIRECTORY/'service.token';config=install.DIRECTORY/'runtime.json'
    if change=='token':token.write_bytes(b'foreign-service-token-long-enough-to-preserve')
    elif change=='token-mode':token.chmod(0o644)
    elif change=='token-link':
        raw=token.read_bytes();token.unlink();(install.DIRECTORY/'foreign-token').write_bytes(raw);token.symlink_to(install.DIRECTORY/'foreign-token')
    elif change=='config-enabled':
        value=json.loads(config.read_text());value['enabled']=True;config.write_text(json.dumps(value))
    elif change=='unknown-entry':(install.DIRECTORY/'unknown').write_bytes(b'unknown')
    else:
        value=journal()
        if change=='journal':value['owner']='f'*32
        elif change=='journal-phase':value['phase']='unrecognized'
        elif change=='journal-token-hash':value['token_sha256']='unrecognized'
        else:value['publication']['unrecognized']='preserve'
        (install.DIRECTORY/'stage.json').write_text(json.dumps(value))
    before=files_under(install.DIRECTORY);containers=deepcopy(pair_world.docker.rows)
    with pytest.raises(RuntimeError):pair_world.pair().stage()
    assert files_under(install.DIRECTORY)==before and pair_world.docker.rows==containers


def test_recorded_missing_cell_is_not_recreated(pair_world):
    pair_world.docker.failure='after'
    with pytest.raises(TimeoutError):pair_world.pair().stage()
    del pair_world.docker.rows[pair_world.docker.operations[-1][-1]];pair_world.docker.failure=None
    with pytest.raises(RuntimeError,match='RECORDED_CELL_MISSING'):pair_world.pair().stage()
    assert len(pair_world.docker.operations)==1


@pytest.mark.parametrize('crash',['layout','applied','published-journal'])
def test_interrupted_publication_resumes_existing_exact_stopped_cell(pair_world,monkeypatch,crash):
    original=ctl.private;fired=[]
    def interrupted(path,value):
        target=Path(path)
        selected=(crash=='layout'and target==ctl.LAYOUT)or(crash=='applied'and target==ctl.STATE/'applied.json')or(
            crash=='published-journal'and target==install.DIRECTORY/'stage.json'and value.get('phase')=='published')
        if selected and not fired:fired.append(True);raise OSError('inert-publication-interruption')
        return original(path,value)
    monkeypatch.setattr(ctl,'private',interrupted)
    with pytest.raises(OSError):pair_world.pair().stage()
    assert row(pair_world)['State']['Running']is False and len(pair_world.docker.operations)==1
    monkeypatch.setattr(ctl,'private',original)
    pair_world.pair().stage()
    assert len(pair_world.docker.operations)==1 and journal()['phase']=='published'
    assert ctl.applied(pair_world.docker)['cells'][install.KEY]==journal()['records'][install.KEY]


def test_resume_merges_current_optional_metadata_and_never_replaces_old_records(pair_world):
    pair_world.docker.failure='after'
    with pytest.raises(TimeoutError):pair_world.pair().stage()
    pair_world.docker.failure=None;pair_world.installer().stage(['zimage'])
    prior=ctl.applied(pair_world.docker);prior['fresh-metadata']='preserved-current-value';ctl.private(ctl.STATE/'applied.json',prior)
    pair_world.pair().stage();after=ctl.applied(pair_world.docker)
    assert all(after['cells'][key]==value for key,value in prior['cells'].items())
    assert after['fresh-metadata']=='preserved-current-value'and install.KEY in after['cells']
    assert len(pair_world.docker.operations)==2


def test_journal_compare_and_swap_preserves_external_change(pair_world):
    def alter(_name,_body):
        value=journal();value['unknown-external']='preserve';ctl.private(install.DIRECTORY/'stage.json',value)
    pair_world.docker.before_create=alter
    with pytest.raises(RuntimeError,match='JOURNAL_CAS_CHANGED'):pair_world.pair().stage()
    assert journal()['unknown-external']=='preserve'and len(pair_world.docker.operations)==1


def test_controller_publication_compare_and_swap_preserves_external_layout_change(pair_world,monkeypatch):
    original=ctl.private
    def alter(path,value):
        original(path,value)
        if Path(path)==install.DIRECTORY/'stage.json'and value.get('phase')=='publication_prepared':
            layout=json.loads(ctl.LAYOUT.read_text());layout['unknown-external']='preserve';original(ctl.LAYOUT,layout)
    monkeypatch.setattr(ctl,'private',alter)
    with pytest.raises(RuntimeError,match='outside its lock'):pair_world.pair().stage()
    assert json.loads(ctl.LAYOUT.read_text())['unknown-external']=='preserve'
    assert install.KEY not in ctl.applied(pair_world.docker)['cells']and len(pair_world.docker.operations)==1


def test_token_intent_before_any_create_can_resume_without_secret_reuse(pair_world,monkeypatch):
    original=install.new_file
    def interrupted(path,raw):
        if Path(path).name=='service.token':raise OSError('inert-token-write-interruption')
        return original(path,raw)
    monkeypatch.setattr(install,'new_file',interrupted)
    with pytest.raises(OSError):pair_world.pair().stage()
    assert journal()['token_sha256']and not journal()['intents']and not pair_world.docker.operations
    assert not(install.DIRECTORY/'service.token').exists()
    monkeypatch.setattr(install,'new_file',original);pair_world.pair().stage()
    assert len(pair_world.docker.operations)==1


@pytest.mark.parametrize('change',['gated','license','corrupt'])
def test_real_snapshot_verifier_refuses_unapproved_or_corrupt_weights(pair_world,monkeypatch,change):
    instance=pair_world.pair();snapshot=instance.checkpoint;snapshot.mkdir(parents=True)
    data=b'CPU-only synthetic checkpoint content'
    files=[{'file':'weights.safetensors','size_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}]
    instance.spec['checkpoint_digest']=hashlib.sha256(ctl.packed(files)).hexdigest()
    manifest={**{k:instance.spec[k]for k in ('model_id','checkpoint_digest','license')},
              'upstream_revision':instance.spec['revision'],'gated':False,'private':False,'files':files}
    (snapshot/'weights.safetensors').write_bytes(data)
    if change=='gated':manifest['gated']=True
    elif change=='license':manifest['license']='unapproved'
    else:(snapshot/'weights.safetensors').write_bytes(b'x'*len(data))
    (snapshot/'tulshe-snapshot.json').write_text(json.dumps(manifest))
    monkeypatch.setattr(shared,'verify_snapshot',pair_world.real_verify)
    with pytest.raises(RuntimeError):instance.stage()
    assert not pair_world.docker.operations and not install.DIRECTORY.exists()


def test_image_defaults_are_frozen_without_reintroducing_legacy_credential_selectors(pair_world,monkeypatch):
    image=pair_world.docker.images['/images/'+install.IMAGE+'/json']['Config']
    image['Env']=['DEFAULT_CUDA_CONSTANT=preserved-image-default','TULSHE_CELL_TOKEN_FILE=/run/old.token']
    image['Labels']['public-base-label']='preserved-image-label'
    image['ExposedPorts']={'8000/tcp':{}}
    original=pair_world.docker.create
    def merged(name,body):
        ident=original(name,body);config=pair_world.docker.rows[ident]['Config']
        # Simulate daemon merge of immutable image defaults and explicit config.
        env=dict(item.split('=',1)for item in image['Env']);env.update(dict(item.split('=',1)for item in config['Env']))
        config['Env']=[key+'='+value for key,value in sorted(env.items())]
        config['Labels']={**image['Labels'],**config['Labels']}
        config['ExposedPorts']={**image['ExposedPorts'],**config['ExposedPorts']}
        return ident
    monkeypatch.setattr(pair_world.docker,'create',merged)
    pair_world.pair().stage();created=row(pair_world)
    env=dict(item.split('=',1)for item in created['Config']['Env'])
    assert env['DEFAULT_CUDA_CONSTANT']=='preserved-image-default'and env['TULSHE_CELL_TOKEN_FILE']==''
    assert env['TULSHE_IMAGE_TOKEN_FILE']=='/run/pair.token'
    assert created['Config']['Labels']['public-base-label']=='preserved-image-label'
    assert set(created['Config']['ExposedPorts'])=={'8000/tcp','18118/tcp'}
    assert created['HostConfig']['PortBindings']=={}
    assert ctl.private_token(created)==(install.DIRECTORY/'service.token').read_text().strip()


def test_declared_image_volume_is_rejected_before_unknown_mount_creation(pair_world):
    pair_world.docker.images['/images/'+install.IMAGE+'/json']['Config']['Volumes']={'/unreviewed':{}}
    with pytest.raises(RuntimeError,match='IMAGE_DEFAULTS_OR_VOLUMES'):pair_world.pair().stage()
    assert not pair_world.docker.operations and not install.DIRECTORY.exists()


@pytest.mark.parametrize('interrupted_file',['layout','applied'])
@pytest.mark.parametrize('changed_file',['layout','applied'])
def test_prepared_publication_never_replans_from_changed_controller_bytes(pair_world,monkeypatch,interrupted_file,changed_file):
    original=ctl.private;fired=[]
    def interrupted(path,value):
        target=ctl.LAYOUT if interrupted_file=='layout'else ctl.STATE/'applied.json'
        if Path(path)==target and not fired:fired.append(True);raise OSError('inert-prepared-interruption')
        return original(path,value)
    monkeypatch.setattr(ctl,'private',interrupted)
    with pytest.raises(OSError):pair_world.pair().stage()
    monkeypatch.setattr(ctl,'private',original)
    prepared=deepcopy(journal()['publication']);assert journal()['phase']=='publication_prepared'
    target=ctl.LAYOUT if changed_file=='layout'else ctl.STATE/'applied.json'
    changed=json.loads(target.read_bytes());changed['unknown-external-prepared-change']='preserve'
    original(target,changed)
    before_layout,before_applied=ctl.LAYOUT.read_bytes(),(ctl.STATE/'applied.json').read_bytes()
    with pytest.raises(RuntimeError,match='PREPARED_PUBLICATION_STATE_CHANGED'):pair_world.pair().stage()
    assert ctl.LAYOUT.read_bytes()==before_layout and(ctl.STATE/'applied.json').read_bytes()==before_applied
    assert journal()['publication']==prepared and journal()['phase']=='publication_prepared'
    assert len(pair_world.docker.operations)==1 and row(pair_world)['State']['Running']is False


def test_prepared_publication_rejects_reverse_order_state_without_overwrite(pair_world,monkeypatch):
    original=ctl.private;fired=[];old_layout=ctl.LAYOUT.read_bytes()
    def interrupted(path,value):
        if Path(path)==ctl.LAYOUT and not fired:fired.append(True);raise OSError('inert-prepared-interruption')
        return original(path,value)
    monkeypatch.setattr(ctl,'private',interrupted)
    with pytest.raises(OSError):pair_world.pair().stage()
    monkeypatch.setattr(ctl,'private',original)
    publication=deepcopy(journal()['publication'])
    original(ctl.STATE/'applied.json',publication['new_applied'])
    assert ctl.LAYOUT.read_bytes()==old_layout
    before=(ctl.STATE/'applied.json').read_bytes()
    with pytest.raises(RuntimeError,match='PREPARED_PUBLICATION_STATE_CHANGED'):pair_world.pair().stage()
    assert ctl.LAYOUT.read_bytes()==old_layout and(ctl.STATE/'applied.json').read_bytes()==before
    assert journal()['publication']==publication and len(pair_world.docker.operations)==1
