"""CPU-only stopped LTX installer transactions, fake Docker and tiny files."""
from copy import deepcopy
import hashlib
import json
import os

import pytest

from infra.gpu import advanced_media as shared,ltx25 as install,two_a100 as ctl
from infra.gpu.test_advanced_media import world,files_under

IMAGE='sha256:'+'b'*64
BASE='sha256:'+'c'*64
SOURCE='a'*64


@pytest.fixture
def ltx_world(world,monkeypatch):
    cell=ctl.Cell('tulshe-conditioned-ltx25-gpu4',4,18119,18119,73728,1200)
    monkeypatch.setattr(ctl,'OPTIONAL_CELLS',{**ctl.OPTIONAL_CELLS,install.KEY:cell})
    monkeypatch.setattr(ctl,'CELLS',{**ctl.CELLS,install.KEY:cell})
    monkeypatch.setattr(install,'ROOT',world.root)
    monkeypatch.setattr(install,'DIRECTORY',world.root/'.data/conditioned-ltx25')
    monkeypatch.setattr(install,'READINESS',world.root/'.data/ltx25-image-readiness.json')
    monkeypatch.setattr(install,'runtime_source_digest',lambda:SOURCE)
    weights=world.cache/'approved-ltx25';weights.mkdir(parents=True)
    rows=[]
    for role,path in install.profile.COMPONENT_FILES.items():
        data=('Synthetic tiny '+role+' weight fixture.').encode();target=weights/path
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        rows.append({'path':path,'sha256':hashlib.sha256(data).hexdigest(),'size_bytes':len(data)})
    rows.sort(key=lambda r:r['path']);checkpoint=hashlib.sha256(ctl.packed(rows)).hexdigest()
    monkeypatch.setattr(install.profile,'FILES',rows)
    monkeypatch.setattr(install.profile,'CHECKPOINT_DIGEST',checkpoint)
    (weights/'snapshot-manifest.json').write_bytes(ctl.packed(install.profile.snapshot_manifest()))
    ready={'schema_version':'ltx25-image-readiness-v1','image_id':IMAGE,'base_image_id':BASE,
        'source_digest':SOURCE,'upstream_git':install.profile.NATIVE_SOURCE_REVISION,
        'checkpoint_digest':checkpoint,'cpu_package_ready':True}
    install.new_file(install.READINESS,ctl.packed(ready)+b'\n')
    world.docker.images['/images/'+IMAGE+'/json']={'Id':IMAGE,'Config':{
        'Entrypoint':[],'Cmd':list(install.CPU_COMMAND),'WorkingDir':install.WORKDIR,
        'Env':['PATH=/opt/ltx/bin:/usr/bin','HF_TOKEN=synthetic-must-never-mount',
               'TULSHE_CELL_TOKEN_FILE=/run/old-wan.token'],
        'Labels':{'com.tulshe.ltx25.source_digest':SOURCE,
                  'com.tulshe.ltx25.base_image':BASE,
                  'com.tulshe.ltx25.upstream_git':install.profile.NATIVE_SOURCE_REVISION}}}
    template=next(row for row in world.docker.rows.values()if row['Name']=='/'+ctl.CELLS['wan'].name)
    for source,destination in [('/private-approved-broker','/broker'),('/private-approved-decode.json','/run/decode-runtime.json')]:
        template['HostConfig']['Mounts'].append({'Type':'bind','Source':source,'Target':destination,'ReadOnly':True})
        template['Mounts'].append({'Type':'bind','Source':source,'Destination':destination,'RW':False})
    template['State'].update(Running=True,Pid=4242,StartedAt='synthetic-running-wan-before')
    applied=json.loads((ctl.STATE/'applied.json').read_text())
    applied['cells']['wan']['fingerprint']=ctl.fingerprint(template)
    ctl.private(ctl.STATE/'applied.json',applied)
    world.ltx=lambda:install.Installer(world.docker,weights,install.READINESS)
    world.weights=weights;world.ready=ready
    return world


def current(world):return world.docker.inspect(ctl.CELLS[install.KEY].name)
def journal():return json.loads((install.DIRECTORY/'stage.json').read_text())


def test_plan_reads_exact_image_and_six_files_without_runtime_or_controller_changes(ltx_world):
    before=files_under(ltx_world.root);old=deepcopy(ltx_world.docker.rows)
    plan=ltx_world.ltx().plan()
    assert plan['physical_gpu']==4 and plan['port']==18119
    assert plan['model_starts']==plan['generation_calls']==plan['build_calls']==0
    assert plan['image']==IMAGE and plan['source_digest']==SOURCE
    assert files_under(ltx_world.root)==before and ltx_world.docker.rows==old
    assert not ltx_world.docker.operations


def test_stage_one_stopped_cell_preserves_running_wan_and_never_mounts_hf_credentials(ltx_world):
    before=deepcopy(ltx_world.docker.rows);old=deepcopy(ctl.applied(ltx_world.docker))
    result=ltx_world.ltx().stage();created=current(ltx_world)
    assert result['physical_gpu']==4 and result['enabled']is False
    assert result['model_starts']==result['generation_calls']==result['build_calls']==0
    assert created['State']['Running']is False and ctl.device_ids(created)==[4]
    assert created['Config']['Entrypoint']==install.ENTRYPOINT and created['Config']['Cmd']==install.COMMAND
    mounts={m['Destination']:m for m in created['Mounts']}
    assert set(mounts)=={'/models','/runtime','/shared','/run/service.token','/run/profile.json','/broker','/run/decode-runtime.json'}
    assert mounts['/models']['Source']==str(ltx_world.weights)and mounts['/models']['RW']is False
    assert mounts['/shared']['Source']==str(ctl.STATE/'devices/4')and mounts['/shared']['RW']is True
    assert mounts['/broker']['Source']=='/private-approved-broker'and mounts['/broker']['RW']is False
    assert mounts['/run/profile.json']['RW']is False and mounts['/run/service.token']['RW']is False
    assert not any('/credentials/'in m['Source']or m['Destination']=='/opt/wan-src'for m in mounts.values())
    env=dict(item.split('=',1)for item in created['Config']['Env'])
    assert env['TULSHE_GPU_PROFILE']=='two-a100'and env['TULSHE_LTX_PHYSICAL_DEVICE']=='4'
    assert env['NVIDIA_VISIBLE_DEVICES']=='4'and env['CUDA_VISIBLE_DEVICES']=='0'
    assert env['TULSHE_MEDIA_GPU_LOCK']=='/shared/gpu4.lock'and env['TULSHE_CONDITIONED_RESOURCE_POOL_ID']=='gpu-image'
    assert env['HF_TOKEN']==env['TULSHE_CELL_TOKEN_FILE']==''
    assert env['HF_HUB_OFFLINE']==env['TRANSFORMERS_OFFLINE']=='1'
    assert env['TULSHE_CONDITIONED_TOKEN_FILE']=='/run/service.token'
    assert env['PYTHONPATH']==install.PYTHONPATH and created['Config']['WorkingDir']==install.WORKDIR
    host=created['HostConfig']
    assert host['Memory']==host['MemorySwap']==192*1024**3 and host['NanoCpus']==8*10**9 and host['PidsLimit']==512
    assert host['CpuQuota']==host['CpuPeriod']==0
    assert host['ReadonlyRootfs']is True and host['CapDrop']==['ALL']and not host['PortBindings']and not host['Privileged']
    assert host['Tmpfs']=={'/tmp':'rw,nosuid,size=2g'}and host['RestartPolicy']['Name']=='no'
    token=(install.DIRECTORY/'service.token').read_text().strip()
    assert token not in json.dumps(created)and token not in json.dumps(journal())
    assert (install.DIRECTORY/'profile.json').read_bytes()==ctl.packed(install.launch_profile())+b'\n'
    cfg=json.loads((install.DIRECTORY/'runtime.json').read_text())
    assert cfg['targets'][install.profile.TARGET]['enabled']is False
    # The staged file must satisfy the main registry's exact geometry/source
    # contract after the operator enables its copied target.
    target=cfg['targets'][install.profile.TARGET]
    expected=install.profile.health_fields()
    assert all(type(target[key])is type(expected[key])and target[key]==expected[key]
               for key in ('physical_device','native_source_revision','width','height','frame_count','frame_rate'))
    assert journal()['phase']=='published'and journal()['readiness_sha256']==install.digest(install.private_read(install.READINESS))
    for ident,row in before.items():assert ltx_world.docker.rows[ident]==row
    after=ctl.applied(ltx_world.docker)
    assert all(after['cells'][key]==value for key,value in old['cells'].items())
    assert after['retained']==old['retained']and install.KEY in ctl.layout()['groups']['4']
    assert install.KEY not in ctl.layout()['groups']['0']


@pytest.mark.parametrize('which',['image','source-label','base-label','git-label','entrypoint','command','workdir','volume','duplicate-env','source-closure'])
def test_unreviewed_image_or_source_is_refused_before_state_or_create(ltx_world,monkeypatch,which):
    image=ltx_world.docker.images['/images/'+IMAGE+'/json'];cfg=image['Config']
    if which=='image':image['Id']='sha256:'+'d'*64
    elif which=='source-label':cfg['Labels']['com.tulshe.ltx25.source_digest']='f'*64
    elif which=='base-label':cfg['Labels']['com.tulshe.ltx25.base_image']='sha256:'+'d'*64
    elif which=='git-label':cfg['Labels']['com.tulshe.ltx25.upstream_git']='f'*40
    elif which=='entrypoint':cfg['Entrypoint']=['python3']
    elif which=='command':cfg['Cmd']=['unreviewed']
    elif which=='workdir':cfg['WorkingDir']='/tmp'
    elif which=='volume':cfg['Volumes']={'/anonymous-unreviewed':{}}
    elif which=='duplicate-env':cfg['Env']+=['HF_TOKEN=duplicate']
    else:monkeypatch.setattr(install,'runtime_source_digest',lambda:'f'*64)
    with pytest.raises(RuntimeError):ltx_world.ltx().stage()
    assert not install.DIRECTORY.exists()and not ltx_world.docker.operations


@pytest.mark.parametrize('change',[{'cpu_package_ready':False},{'cpu_package_ready':1},{'upstream_git':'f'*40},
    {'checkpoint_digest':'f'*64},{'source_digest':'not-a-digest'},{'image_id':'mutable:tag'},
    {'base_image_id':'mutable:tag'},{'unexpected':'extra'}])
def test_private_ready_record_is_closed_and_does_not_treat_boolean_as_number(ltx_world,change):
    install.READINESS.write_bytes(ctl.packed({**ltx_world.ready,**change}))
    with pytest.raises(RuntimeError):ltx_world.ltx()
    assert not install.DIRECTORY.exists()and not ltx_world.docker.operations


@pytest.mark.parametrize('change',['corrupt','truncated','file-symlink','hardlink','manifest-extra','manifest-revision'])
def test_exact_checkpoint_rejection_keeps_other_cells_untouched(ltx_world,change):
    before=deepcopy(ltx_world.docker.rows);file=ltx_world.weights/install.profile.FILES[0]['path']
    if change=='corrupt':file.write_bytes(b'x'*file.stat().st_size)
    elif change=='truncated':file.write_bytes(b'x')
    elif change=='file-symlink':
        data=file.read_bytes();file.unlink();other=file.with_suffix('.other');other.write_bytes(data);file.symlink_to(other)
    elif change=='hardlink':os.link(file,file.with_suffix('.duplicate'))
    else:
        m=install.profile.snapshot_manifest()
        if change=='manifest-extra':m['gated']=False
        else:m['upstream_revision']='f'*40
        (ltx_world.weights/'snapshot-manifest.json').write_bytes(ctl.packed(m))
    with pytest.raises(RuntimeError):ltx_world.ltx().stage()
    assert ltx_world.docker.rows==before and not ltx_world.docker.operations and not install.DIRECTORY.exists()


@pytest.mark.parametrize('failure',['before','after'])
def test_lost_create_ack_reconciles_original_owned_stopped_cell_once(ltx_world,failure):
    ltx_world.docker.failure=failure
    with pytest.raises(TimeoutError):ltx_world.ltx().stage()
    intent=deepcopy(journal()['intents']);token=(install.DIRECTORY/'service.token').read_bytes()
    ltx_world.docker.failure=None;ltx_world.ltx().stage()
    assert journal()['intents']==intent and(install.DIRECTORY/'service.token').read_bytes()==token
    assert len(ltx_world.docker.operations)==1 and journal()['phase']=='published'
    original=deepcopy(ltx_world.docker.rows);ltx_world.ltx().stage()
    assert ltx_world.docker.rows==original and len(ltx_world.docker.operations)==1


@pytest.mark.parametrize('change',['owner','running','image','env','mount','device','memory','command'])
def test_lost_ack_never_adopts_changed_or_running_cell(ltx_world,change):
    ltx_world.docker.failure='after'
    with pytest.raises(TimeoutError):ltx_world.ltx().stage()
    ltx_world.docker.failure=None
    created=next(row for row in ltx_world.docker.rows.values()if row['Name']=='/'+ctl.CELLS[install.KEY].name)
    if change=='owner':created['Config']['Labels'][install.LABEL]='f'*32
    elif change=='running':created['State']['Running']=True
    elif change=='image':created['Image']='sha256:'+'f'*64
    elif change=='env':created['Config']['Env'].append('UNREVIEWED=1')
    elif change=='mount':created['Mounts'][0]['Source']='/foreign-runtime'
    elif change=='device':created['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['0']
    elif change=='memory':created['HostConfig']['Memory']+=1024
    else:created['Config']['Cmd'].append('--unreviewed')
    before=deepcopy(ltx_world.docker.rows)
    with pytest.raises(RuntimeError):ltx_world.ltx().stage()
    assert ltx_world.docker.rows==before and len(ltx_world.docker.operations)==1


@pytest.mark.parametrize('change',['token','token-mode','profile','config','unknown','readiness','journal'])
def test_foreign_private_state_is_preserved_without_replacement(ltx_world,change):
    ltx_world.ltx().stage()
    if change=='token':(install.DIRECTORY/'service.token').write_bytes(b'foreign-private-token-do-not-overwrite-123456')
    elif change=='token-mode':(install.DIRECTORY/'service.token').chmod(0o644)
    elif change=='profile':
        p=install.DIRECTORY/'profile.json';v=json.loads(p.read_text());v['component_files']={};p.write_bytes(ctl.packed(v))
    elif change=='config':
        p=install.DIRECTORY/'runtime.json';v=json.loads(p.read_text());v['targets'][install.profile.TARGET]['enabled']=True;p.write_bytes(ctl.packed(v))
    elif change=='unknown':(install.DIRECTORY/'foreign').write_bytes(b'preserve')
    elif change=='readiness':install.READINESS.write_bytes(install.private_read(install.READINESS)+b'\n')
    else:
        p=install.DIRECTORY/'stage.json';v=json.loads(p.read_text());v['readiness_sha256']='f'*64;p.write_bytes(ctl.packed(v))
    before=files_under(ltx_world.root);containers=deepcopy(ltx_world.docker.rows)
    with pytest.raises(RuntimeError):ltx_world.ltx().stage()
    assert files_under(ltx_world.root)==before and ltx_world.docker.rows==containers


@pytest.mark.parametrize('interrupted',['layout','applied'])
def test_known_publication_prefix_resumes_without_second_create(ltx_world,monkeypatch,interrupted):
    original=ctl.private;fired=[]
    def stop_once(path,value):
        target=ctl.LAYOUT if interrupted=='layout'else ctl.STATE/'applied.json'
        if path==target and not fired:fired.append(True);raise OSError('synthetic-publication-interruption')
        return original(path,value)
    monkeypatch.setattr(ctl,'private',stop_once)
    with pytest.raises(OSError):ltx_world.ltx().stage()
    assert journal()['phase']=='publication_prepared'
    monkeypatch.setattr(ctl,'private',original);ltx_world.ltx().stage()
    assert journal()['phase']=='published'and len(ltx_world.docker.operations)==1


def test_unrecognized_publication_change_is_never_replanned_or_overwritten(ltx_world,monkeypatch):
    original=ctl.private;fired=[]
    def stop_once(path,value):
        if path==ctl.LAYOUT and not fired:fired.append(True);raise OSError('synthetic-publication-interruption')
        return original(path,value)
    monkeypatch.setattr(ctl,'private',stop_once)
    with pytest.raises(OSError):ltx_world.ltx().stage()
    monkeypatch.setattr(ctl,'private',original)
    prepared=deepcopy(journal()['publication']);v=json.loads(ctl.LAYOUT.read_text());v['unknown-external-change']='preserve'
    original(ctl.LAYOUT,v);before_layout=ctl.LAYOUT.read_bytes();before_applied=(ctl.STATE/'applied.json').read_bytes()
    with pytest.raises(RuntimeError):ltx_world.ltx().stage()
    assert ctl.LAYOUT.read_bytes()==before_layout and(ctl.STATE/'applied.json').read_bytes()==before_applied
    assert journal()['publication']==prepared and current(ltx_world)['State']['Running']is False
