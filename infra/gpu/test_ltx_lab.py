"""CPU-only lab JIT recipe and stopped-revision upgrade custody."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import ltx_lab as lab,two_a100 as ctl
from infra.gpu.test_advanced_media import world as media_world,digest
from ml.ltx_lab import spec
from ml.native.profiles import NativeError


@pytest.fixture
def world(media_world,monkeypatch):
    w=media_world;directory=w.root/'.data/ltx-lab/profile';directory.mkdir(parents=True,mode=0o700)
    monkeypatch.setattr(lab,'DIRECTORY',directory)
    image='sha256:'+digest('new-jit-image');old_image='sha256:'+digest('old-noexec-image')
    files=lab.source_files();recipe=lab.build_recipe(files)
    w.docker.images['/images/'+image+'/json']={'Id':image,'Config':{'Labels':{
        lab.LABEL:spec.digest(recipe),lab.RECIPE_LABEL:lab.RECIPE_VERSION,
        'com.tulshe.ltx-lab.executor_digest':spec.source_digest()},'Env':['PATH=/usr/bin',*[k+'='+v for k,v in lab.JIT_ENV.items()]]}}
    template=w.docker.inspect(w.records['conditioned-image']['id'])
    story_id=w.docker.create(ctl.CELLS[lab.TEMPLATE].name,ctl.creation_body(lab.TEMPLATE,template))
    story=w.docker.inspect(story_id)
    records={**w.records,lab.TEMPLATE:{'id':story_id,'image':story['Image'],'original_id':template['Id'],
        'assigned_device':4,'fingerprint':ctl.fingerprint(story)}}
    uuid='GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    installer=lab.Installer(w.docker,w.cache/'ltx',uuid)
    for name,raw in {'service.token':b't'*48,'transport.key':b'k'*32,'signing-private.pem':b'p'*64,'signing-public.pem':b'q'*64}.items():
        (directory/name).write_bytes(raw);(directory/name).chmod(0o600)
    owner='a'*32;body=installer.body(story,image,owner);body['Image']=old_image
    body['Labels'].pop(lab.RECIPE_LABEL)
    env=dict(row.split('=',1)for row in body['Env']);env.update(TMPDIR='/scratch',TORCHINDUCTOR_CACHE_DIR='/scratch/inductor',TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST=old_image)
    env.pop('TRITON_CACHE_DIR');body['Env']=[k+'='+v for k,v in env.items()]
    body['HostConfig']['Tmpfs'].pop('/jit')
    old_id=w.docker.create(ctl.CELLS[spec.CELL].name,body);old=w.docker.inspect(old_id)
    records[spec.CELL]={'id':old_id,'image':old_image,'original_id':story_id,'original_name':ctl.CELLS[lab.TEMPLATE].name,
        'assigned_device':4,'fingerprint':ctl.fingerprint(old)}
    definition=json.loads(ctl.LAYOUT.read_bytes());definition['groups']['4'] += [lab.TEMPLATE,spec.CELL]
    ctl.private(ctl.LAYOUT,definition)
    applied={'profile':'two-a100','cells':records,'layout_sha256':hashlib.sha256(ctl.LAYOUT.read_bytes()).hexdigest(),'retained':'unit'}
    ctl.private(ctl.STATE/'applied.json',applied)
    stage={'schema_version':'ltx-lab-stage-v1','profile_id':spec.PROFILE_ID,'container_id':old_id,
        'runtime_image_digest':old_image,'executor_digest':spec.source_digest(),
        'base_checkpoint_digest':spec.base.CHECKPOINT_DIGEST,'enabled':False,'qualified':False}
    stage['stage_digest']=spec.digest(stage);ctl.private(directory/'stage.json',stage)
    ctl.private(directory/'installer.json',{'owner':owner,'phase':'published'})
    ready={'schema_version':'ltx-lab-image-readiness-v1','runtime_image_digest':image,
        'executor_digest':spec.source_digest(),'source_sha256':files,'runtime_recipe_version':lab.RECIPE_VERSION,
        'recipe_sha256':spec.digest(recipe),'dockerfile_sha256':recipe['dockerfile_sha256'],'jit_env':dict(lab.JIT_ENV),
        'cpu_package_ready':True,'cpu_jit_exec_ready':True}
    ctl.private(directory/'image-readiness.json',ready)
    (directory/'runtime/keep.txt').write_bytes(b'original runtime receipt')
    state={'active':None,'job':False,'locked':False,'queries':[]}
    class Result:
        def __init__(self,one=None,many=None):self.one=one;self.many=many or[]
        def fetchone(self):return self.one
        def fetchall(self):return self.many
    class Conn:
        def execute(self,sql,params=()):
            assert state['locked'];state['queries'].append((sql,params))
            if 'to_regclass'in sql:return Result({'name':params[0]})
            if sql.startswith('SELECT payload FROM jobs'):
                return Result(many=[{'payload':{'route':'native-story-video','resource_pool_id':'gpu-media'}}]if state['job']else[])
            if 'FROM model_lab_native_actions'in sql:return Result({'active':1}if state['active']in {'planned','preparing','running','restoring','uncertain'}else None)
            if 'FROM native_training_actions'in sql:return Result({'active':1}if state['active']=='legacy-running'else None)
            if 'FROM admin_actions'in sql:return Result({'active':1}if state['active']=='music-running'else None)
            raise AssertionError(sql)
    @contextmanager
    def transaction():
        state['locked']=False
        try:yield Conn()
        finally:state['locked']=False
    from services.api import db,capacity
    monkeypatch.setattr(db,'transaction',transaction)
    monkeypatch.setattr(capacity,'lock',lambda _conn:state.update(locked=True))
    def rename(ident,name):
        assert state['locked']and w.docker.inspect(name)is None
        w.docker.rows[ident]['Name']='/'+name;w.docker.operations.append(('rename',ident,name))
    monkeypatch.setattr(w.docker,'rename',rename)
    w.docker.before_create=lambda *_:(_ for _ in()).throw(AssertionError('Missing SQL admission lock'))if not state['locked']else None
    w.docker.operations=[]
    return SimpleNamespace(**w.__dict__,lab_installer=installer,lab_directory=directory,old_id=old_id,
        old_image=old_image,new_image=image,lab_state=state,applied=applied)


def test_recipe_identity_binds_version_and_dockerfile_without_changing_executor(monkeypatch):
    files=lab.source_files();recipe=lab.build_recipe(files)
    legacy={'base_image':spec.BASE_IMAGE,'source_sha256':files,'native_source_revision':spec.base.NATIVE_SOURCE_REVISION,'python':'/opt/ltx/bin/python'}
    assert spec.digest(recipe)!=spec.digest(legacy)
    assert recipe['runtime_recipe_version']==lab.RECIPE_VERSION
    before=spec.source_digest();original=lab.dockerfile()
    monkeypatch.setattr(lab,'dockerfile',lambda:original+'ENV DIFFERENT=1\n')
    assert spec.digest(lab.build_recipe(files))!=spec.digest(recipe)
    assert spec.source_digest()==before


def test_jit_execution_is_confined_to_bounded_tmpfs(world):
    row=world.docker.inspect(world.applied['cells'][lab.TEMPLATE]['id'])
    body=world.lab_installer.body(row,world.new_image,'b'*32)
    env=dict(x.split('=',1)for x in body['Env']);tmpfs=body['HostConfig']['Tmpfs']
    assert all(env[k]==v for k,v in lab.JIT_ENV.items())
    assert 'noexec'in tmpfs['/scratch']and'size=8g'in tmpfs['/scratch']
    assert 'exec'in tmpfs['/jit'].split(',')and'noexec'not in tmpfs['/jit']and'size=1g'in tmpfs['/jit']
    assert set(tmpfs)=={'/scratch','/jit'}
    assert all('signing-private'not in m['Source']for m in body['HostConfig']['Mounts'])
    assert ctl.device_ids({'HostConfig':body['HostConfig']})==[4]


def test_upgrade_only_replaces_lab_and_retains_original_revision_keys_and_runtime(world):
    before=deepcopy(world.docker.rows);keys={name:(world.lab_directory/name).read_bytes()for name in ['service.token','transport.key','signing-private.pem','signing-public.pem']}
    layout=ctl.LAYOUT.read_bytes();result=world.lab_installer.upgrade(world.old_image)
    assert result['runtime_image_digest']==world.new_image and result['old_revision_preserved_stopped']
    assert result['model_starts']==result['generation_calls']==0
    assert world.docker.rows[world.old_id]['Name']=='/'+result['retired_container_name']and not world.docker.rows[world.old_id]['State']['Running']
    for ident,row in before.items():
        if ident!=world.old_id:assert world.docker.rows[ident]==row
    after=ctl.applied(world.docker)
    assert {k:v for k,v in after['cells'].items()if k!=spec.CELL}=={k:v for k,v in world.applied['cells'].items()if k!=spec.CELL}
    assert ctl.LAYOUT.read_bytes()==layout
    assert {name:(world.lab_directory/name).read_bytes()for name in keys}==keys
    assert (world.lab_directory/'runtime/keep.txt').read_bytes()==b'original runtime receipt'
    assert (world.lab_directory/'revisions'/world.old_id/'stage.json').exists()
    assert all(op[0]in {'rename','create'}for op in world.docker.operations)
    count=len(world.docker.operations);assert world.lab_installer.upgrade(world.old_image)['already_upgraded']
    assert len(world.docker.operations)==count


@pytest.mark.parametrize('state',['planned','preparing','running','restoring','uncertain','legacy-running','music-running'])
def test_unresolved_native_actions_block_before_container_changes(world,state):
    world.lab_state['active']=state
    with pytest.raises(NativeError)as error:world.lab_installer.upgrade(world.old_image)
    assert error.value.code=='LAB_UPGRADE_NATIVE_UNRESOLVED'and not world.docker.operations


def test_admitted_gpu4_job_blocks_upgrade(world):
    world.lab_state['job']=True
    with pytest.raises(NativeError)as error:world.lab_installer.upgrade(world.old_image)
    assert error.value.code=='LAB_UPGRADE_GPU_JOB_ACTIVE'and not world.docker.operations


@pytest.mark.parametrize('expected',[None,'sha256:'+'f'*64])
def test_explicit_original_image_is_required(world,expected):
    with pytest.raises(NativeError):world.lab_installer.upgrade(expected)
    assert not world.docker.operations


def test_running_lab_is_never_stopped_by_upgrade(world):
    world.docker.rows[world.old_id]['State']['Running']=True
    with pytest.raises(NativeError)as error:world.lab_installer.upgrade(world.old_image)
    assert error.value.code=='LAB_UPGRADE_STOPPED_REQUIRED'and not world.docker.operations


def test_changed_owner_is_not_replaced(world):
    world.docker.rows[world.old_id]['Config']['Labels'][lab.LABEL]='unowned'
    # Refreshing a fake controller seal does not establish installer ownership.
    current=json.loads((ctl.STATE/'applied.json').read_bytes());current['cells'][spec.CELL]['fingerprint']=ctl.fingerprint(world.docker.rows[world.old_id]);ctl.private(ctl.STATE/'applied.json',current)
    with pytest.raises(NativeError)as error:world.lab_installer.upgrade(world.old_image)
    assert error.value.code=='LAB_UPGRADE_OWNER_CHANGED'and not world.docker.operations


@pytest.mark.parametrize('failure',['before','after'])
def test_create_failures_restore_old_canonical_name_without_deleting_a_revision(world,failure):
    before=(ctl.STATE/'applied.json').read_bytes();stage=(world.lab_directory/'stage.json').read_bytes()
    world.docker.failure=failure
    with pytest.raises(TimeoutError):world.lab_installer.upgrade(world.old_image)
    assert world.docker.inspect(ctl.CELLS[spec.CELL].name)['Id']==world.old_id
    assert (ctl.STATE/'applied.json').read_bytes()==before and(world.lab_directory/'stage.json').read_bytes()==stage
    journal=json.loads(next(world.lab_directory.glob('upgrade-*.json')).read_bytes());assert journal['phase']=='rolled_back'
    assert all(not row['State']['Running']for row in world.docker.rows.values()if row['Name'].startswith('/'+ctl.CELLS[spec.CELL].name))
    assert not any(op[0]in {'remove','stop','start'}for op in world.docker.operations)


def set_prior_executor(world,value,*,container_value=None):
    row=world.docker.rows[world.old_id]
    row['Config']['Labels']['com.tulshe.ltx-lab.executor_digest']=container_value or value
    stage=json.loads((world.lab_directory/'stage.json').read_bytes());stage['executor_digest']=value
    stage['stage_digest']=spec.digest({k:v for k,v in stage.items()if k!='stage_digest'})
    ctl.private(world.lab_directory/'stage.json',stage)
    current=json.loads((ctl.STATE/'applied.json').read_bytes())
    current['cells'][spec.CELL]['fingerprint']=ctl.fingerprint(row);ctl.private(ctl.STATE/'applied.json',current)


def test_reviewed_executor_change_requires_explicit_matching_prior_digest(world):
    old_executor='e'*64;set_prior_executor(world,old_executor)
    with pytest.raises(NativeError)as error:world.lab_installer.upgrade(world.old_image)
    assert error.value.code=='LAB_UPGRADE_EXPLICIT_OLD_EXECUTOR_REQUIRED'and not world.docker.operations
    value=world.lab_installer.upgrade(world.old_image,old_executor)
    assert value['executor_digest']==spec.source_digest()and value['executor_digest']!=old_executor
    row=world.docker.inspect(value['container_id'])
    assert row['Config']['Labels']['com.tulshe.ltx-lab.executor_digest']==spec.source_digest()
    assert world.lab_installer.upgrade(world.old_image,old_executor)['already_upgraded']


@pytest.mark.parametrize('flag',[None,'f'*64,'bad-digest'])
def test_unreviewed_or_mismatched_prior_executor_never_renames_a_cell(world,flag):
    set_prior_executor(world,'e'*64)
    with pytest.raises(NativeError):world.lab_installer.upgrade(world.old_image,flag)
    assert not world.docker.operations


def test_container_label_and_stage_must_agree_on_original_executor(world):
    set_prior_executor(world,'e'*64,container_value='d'*64)
    with pytest.raises(NativeError)as error:world.lab_installer.upgrade(world.old_image,'e'*64)
    assert error.value.code=='LAB_UPGRADE_EXECUTOR_CHANGED'and not world.docker.operations
