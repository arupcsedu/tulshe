"""CPU-only stopped native installer transactions, with fake Docker and bases."""
from copy import deepcopy
import hashlib,json,os
from pathlib import Path
from types import SimpleNamespace
import pytest
from infra.gpu import native_training as native,two_a100 as ctl
from infra.gpu.test_advanced_media import world as media_world,files_under,digest
from ml.native import profiles

@pytest.fixture
def world(media_world,monkeypatch):
    w=media_world;extra=dict(ctl.OPTIONAL_CELLS)
    for ident,p in profiles.PROFILES.items():
        extra[p['cell']]=ctl.Cell('tulshe-'+p['cell']+'-gpu'+str(p['device']),p['device'],p['port'],p['port'],65536,600)
    monkeypatch.setattr(ctl,'OPTIONAL_CELLS',extra);monkeypatch.setattr(ctl,'CELLS',{**ctl.BASE_CELLS,**extra})
    monkeypatch.setattr(native,'ROOT',w.root);monkeypatch.setattr(native,'INSTALL_DIR',w.root/'.data/native-training/profiles')
    public=w.root/'.data/native-training-registry/public-key.pem';public.parent.mkdir(parents=True);public.write_bytes(b'synthetic-public-key');public.chmod(0o600)
    monkeypatch.setattr(native,'PUBLIC_KEY',public)
    monkeypatch.setattr(native,'source_files',lambda ident:{'ml/native/'+profiles.profile(ident)['module']+'.py':digest(ident)})
    monkeypatch.setattr(profiles,'source_digest',lambda ident:profiles.digest(native.source_files(ident)))
    snapshots=[];builds=[]
    monkeypatch.setattr(profiles,'verify_base',lambda path,ident:snapshots.append((path,ident)))
    def build(files,journal):
        builds.append(deepcopy(files));image='sha256:'+digest(journal['profile_id'])
        w.docker.images['/images/'+image+'/json']={'Id':image,'Config':{'Env':['NVARCH=x86_64','UV_LINK_MODE=copy','VLLM_USAGE_SOURCE=production','TOKENIZERS_PARALLELISM=false']}}
        return image
    def installer(ident='qwen35-9b-lora',gpu_uuid='GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'):
        return native.Installer(w.docker,ident,w.cache/ident,gpu_uuid=gpu_uuid,build=build)
    return SimpleNamespace(**w.__dict__,native_builds=builds,native_snapshots=snapshots,native_installer=installer,public=public)


def test_plan_has_no_files_processes_builds_credentials_or_runtime_changes(world):
    files=files_under(world.root);rows=deepcopy(world.docker.rows)
    result=world.native_installer().plan()
    assert result['installed']is False and result['physical_gpu']==0 and result['port']==18130
    assert result['generation_calls']==result['model_starts']==0
    assert files_under(world.root)==files and world.docker.rows==rows
    assert world.docker.operations==world.native_builds==world.native_snapshots==[]


@pytest.mark.parametrize('ident',list(profiles.PROFILES))
def test_only_one_missing_executor_created_stopped_and_all_originals_preserved(world,ident):
    before=deepcopy(world.docker.rows);result=world.native_installer(ident).stage();p=profiles.profile(ident)
    assert result['installed_stopped']==[p['cell']]and len(world.docker.operations)==1
    row=world.docker.inspect(ctl.CELLS[p['cell']].name);host=row['HostConfig'];mounts={m['Destination']:m for m in row['Mounts']}
    assert not row['State']['Running']and ctl.device_ids(row)==[p['device']]and host['PortBindings']=={}
    assert host['ReadonlyRootfs']is True and host['RestartPolicy']['Name']=='no'and host['Memory']==96*1024**3
    assert set(host['Tmpfs'])=={'/scratch'}and'noexec'in host['Tmpfs']['/scratch']
    assert mounts['/runtime']['RW']and mounts['/shared']['RW']and not mounts['/models']['RW']
    assert mounts['/shared']['Source']==str(ctl.STATE/'devices'/str(p['device']))
    assert not mounts['/run/native.token']['RW']and not mounts['/run/native-public.pem']['RW']
    env=dict(value.split('=',1)for value in row['Config']['Env'])
    assert env['TULSHE_NATIVE_GPU_LOCK']==f"/shared/gpu{p['device']}.lock"and env['CUDA_VISIBLE_DEVICES']=='0'
    assert env['CUBLAS_WORKSPACE_CONFIG']==':4096:8'and env['HF_HUB_OFFLINE']==env['TRANSFORMERS_OFFLINE']=='1'
    assert env['NVARCH']=='x86_64'and env['UV_LINK_MODE']=='copy'and env['TOKENIZERS_PARALLELISM']=='false'
    assert env['USER']==env['LOGNAME']=='tulshe-training'
    assert env['PYTHONPATH']==('/opt/tulshe:/opt/acestep'if p['module']=='ace'else'/opt/tulshe')
    assert env['TORCHINDUCTOR_CACHE_DIR']=='/scratch/torchinductor'and env['NUMBA_CACHE_DIR']=='/scratch/numba'
    if p['mode']!='text':assert mounts['/broker']['RW']is False and env['TULSHE_DECODE_MODE']=='broker'
    else:assert'/broker'not in mounts
    folder=native.INSTALL_DIR/ident;record=json.loads((folder/'stage.json').read_text())
    assert record['executor_digest']==profiles.source_digest(ident)and record['container_id']==row['Id']
    assert record['stage_digest']==profiles.digest({k:v for k,v in record.items()if k!='stage_digest'})
    assert record['enabled']is record['qualified']is False
    assert(folder/'service.token').stat().st_mode&0o777==0o600
    assert all(world.docker.rows[k]==v for k,v in before.items())
    applied=ctl.applied(world.docker);assert applied['retained']=='unit'
    assert applied['layout_sha256']==hashlib.sha256(ctl.LAYOUT.read_bytes()).hexdigest()


def test_all_three_profiles_merge_without_clobbering_prior_layout_or_seals(world):
    for ident in profiles.PROFILES:world.native_installer(ident).stage()
    deployment=ctl.applied(world.docker)
    assert all(p['cell']in deployment['cells']for p in profiles.PROFILES.values())
    assert all(deployment['cells'][key]==value for key,value in world.records.items())
    assert len(world.docker.operations)==3
    before=files_under(world.root);rows=deepcopy(world.docker.rows);world.native_builds.clear();world.native_snapshots.clear()
    for ident in profiles.PROFILES:
        assert world.native_installer(ident).stage()['already_installed']is True
    assert files_under(world.root)==before and world.docker.rows==rows
    assert world.native_builds==world.native_snapshots==[]


def test_unknown_canonical_name_is_not_adopted_and_does_not_build(world):
    installer=world.native_installer();row=deepcopy(next(iter(world.docker.rows.values())))
    row.update(Id=digest('unknown-native'),Name='/'+ctl.CELLS[installer.key].name);world.docker.rows[row['Id']]=row
    before=deepcopy(world.docker.rows)
    with pytest.raises(RuntimeError):installer.stage()
    assert world.docker.rows==before and world.docker.operations==world.native_builds==[]


def test_lost_create_ack_reconciles_only_exact_owned_stopped_record(world):
    installer=world.native_installer();world.docker.failure='after'
    with pytest.raises(TimeoutError):installer.stage()
    journal=json.loads(installer.journal_path.read_text());assert journal['record']['id']==world.docker.operations[0][-1]
    assert journal['intent']['body_sha256']==hashlib.sha256(ctl.packed(journal['intent']['body'])).hexdigest()
    world.docker.failure=None;result=installer.stage()
    assert result['installed_stopped']==[installer.key]and len(world.docker.operations)==1


@pytest.mark.parametrize('mutation',['running','owner','image','cmd','scratch'])
def test_uncertain_create_refuses_changed_cell_without_recreation(world,mutation):
    installer=world.native_installer();world.docker.failure='after'
    with pytest.raises(TimeoutError):installer.stage()
    row=world.docker.rows[world.docker.operations[0][-1]]
    if mutation=='running':row['State']['Running']=True
    elif mutation=='owner':row['Config']['Labels'][native.OWNER_LABEL]='0'*32
    elif mutation=='image':row['Image']='sha256:'+'0'*64
    elif mutation=='scratch':row['HostConfig']['Tmpfs']['/scratch']='rw,size=32g'
    else:row['Config']['Cmd'].append('--changed')
    world.docker.failure=None
    with pytest.raises(RuntimeError):installer.stage()
    assert len(world.docker.operations)==1


@pytest.mark.parametrize('mutation',['public-key','uuid','source','base'])
def test_stage_failures_do_not_start_or_reconfigure_any_original(world,monkeypatch,mutation):
    installer=world.native_installer();before=deepcopy(world.docker.rows)
    if mutation=='public-key':world.public.chmod(0o644)
    elif mutation=='uuid':installer.gpu_uuid='GPU-wrong'
    elif mutation=='source':monkeypatch.setattr(native,'source_files',lambda *_:(_ for _ in()).throw(RuntimeError('changed sources')))
    else:monkeypatch.setattr(profiles,'verify_base',lambda *_:(_ for _ in()).throw(RuntimeError('changed base')))
    with pytest.raises(RuntimeError):installer.stage()
    assert world.docker.rows==before and world.docker.operations==[]


def test_build_only_commits_pinned_image_without_cell_or_runtime_record(world):
    installer=world.native_installer();before=deepcopy(world.docker.rows);result=installer.build()
    assert result['container_creations']==0 and result['model_starts']==0 and result['runtime_image_digest'].startswith('sha256:')
    assert world.docker.rows==before and world.docker.operations==[]
    assert not(installer.directory/'stage.json').exists()and not(installer.directory/'service.token').exists()


def test_inherited_service_secrets_and_model_commands_are_not_copied(world):
    installer=world.native_installer();row=world.docker.rows[world.records['text']['id']]
    row['Config']['Env']+=['HF_TOKEN=synthetic-private-secret','TULSHE_OTHER_TOKEN=synthetic-other-secret','VLLM_API_KEY=synthetic-vllm-secret']
    world.records['text']['fingerprint']=ctl.fingerprint(row)
    deployment=json.loads((ctl.STATE/'applied.json').read_text());deployment['cells']['text']=world.records['text'];ctl.private(ctl.STATE/'applied.json',deployment)
    installer.stage();env=world.docker.operations[0][2]['Env']
    assert all('synthetic-private-secret'not in v and'synthetic-other-secret'not in v and'synthetic-vllm-secret'not in v for v in env)


def test_flux_build_rejects_unpinned_peft_wheel_before_host_build(world,tmp_path):
    installer=world.native_installer('flux2-klein4b-lora');installer.builder=installer.build_image
    installer.peft_wheel=tmp_path/native.PEFT_NAME;installer.peft_wheel.write_bytes(b'wrong wheel')
    world.docker.images['/images/'+installer.p['base_image']+'/json']={'Id':installer.p['base_image']}
    with pytest.raises(RuntimeError,match='PEFT'):installer.build()
    assert world.docker.operations==[]

@pytest.mark.parametrize('changed',[False,True])
def test_actual_build_uses_closed_context_offline_and_rejects_racing_source(world,monkeypatch,changed):
    installer=world.native_installer();installer.builder=installer.build_image
    names=['ml/native/qwen.py','services/workers/gpu_device.py']
    for name in names:
        file=world.root/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('# bounded installer test source\n')
    monkeypatch.setattr(native,'source_files',lambda _: {name:native.file_sha(world.root/name)for name in names})
    files=native.source_files(installer.ident);fingerprint=hashlib.sha256(ctl.packed({'base':installer.p['base_image'],'files':files,'wheels':{}})).hexdigest()
    image='sha256:'+digest('closed-offline-build');tag='tulshe/native-training:'+fingerprint[:20]
    world.docker.images['/images/'+installer.p['base_image']+'/json']={'Id':installer.p['base_image']}
    world.docker.images['/images/'+tag+'/json']={'Id':image,'Config':{'Labels':{native.OWNER_LABEL:fingerprint}}}
    calls=[]
    def build(command,**kwargs):
        calls.append(command)
        assert command[:6]==['docker','build','--network','none','--pull=false','--label']
        context=Path(command[-1]);assert set(files_under(context))==set(names)|{'Dockerfile'}
        dockerfile=(context/'Dockerfile').read_text();assert dockerfile.startswith('FROM '+installer.p['base_image']+'\n')
        assert'pip install'not in dockerfile and'https://'not in dockerfile
        if changed:(world.root/names[0]).write_text('# racing source edit\n')
        return SimpleNamespace(stdout='synthetic offline build',stderr='')
    monkeypatch.setattr(native.subprocess,'run',build)
    if changed:
        with pytest.raises(RuntimeError,match='sources changed'):installer.build()
    else:assert installer.build()['runtime_image_digest']==image
    assert len(calls)==1 and world.docker.operations==[]

@pytest.mark.parametrize('name,value',[('HF_TOKEN','synthetic-credential'),('TOKENIZERS_PARALLELISM','unexpected-value')])
def test_image_credentials_are_rejected_while_exact_boolean_tokenizer_setting_is_allowed(world,name,value):
    installer=world.native_installer('ace15-turbo-lora');original=installer.builder
    def build(files,journal):
        image=original(files,journal);env=world.docker.images['/images/'+image+'/json']['Config']['Env']
        env[:]=[row for row in env if not row.startswith(name+'=')];env.append(name+'='+value);return image
    installer.builder=build
    with pytest.raises(RuntimeError,match='credential environment'):installer.stage()
    assert world.docker.operations==[]


def test_nonroot_user_without_passwd_entry_resolves_identity_from_staged_environment(world,monkeypatch):
    import getpass,pwd
    installer=world.native_installer();installer.stage()
    env=dict(item.split('=',1)for item in world.docker.operations[0][2]['Env'])
    for name in('LOGNAME','USER','LNAME','USERNAME'):monkeypatch.delenv(name,raising=False)
    def absent_user(_uid):raise KeyError('Synthetic arbitrary non-root container UID')
    monkeypatch.setattr(pwd,'getpwuid',absent_user)
    with pytest.raises(KeyError):getpass.getuser()
    monkeypatch.setenv('LOGNAME',env['LOGNAME']);monkeypatch.setenv('USER',env['USER'])
    assert getpass.getuser()=='tulshe-training'
    assert env['TORCHINDUCTOR_CACHE_DIR'].startswith('/scratch/')and env['NUMBA_CACHE_DIR'].startswith('/scratch/')


@pytest.mark.parametrize('ident,pids',[
    ('qwen35-9b-lora',2048),('ace15-turbo-lora',128),('flux2-klein4b-lora',256)])
def test_flux_numeric_threads_bounded_without_changing_pid_or_nonflux_configuration(world,ident,pids):
    installer=world.native_installer(ident);template_key=installer.p['template']
    template=world.docker.rows[world.records[template_key]['id']]
    template['HostConfig']['PidsLimit']=pids
    world.records[template_key]['fingerprint']=ctl.fingerprint(template)
    applied=json.loads((ctl.STATE/'applied.json').read_text());applied['cells'][template_key]=world.records[template_key]
    ctl.private(ctl.STATE/'applied.json',applied)
    numerical={'OPENBLAS_NUM_THREADS':'64','OMP_NUM_THREADS':'32','MKL_NUM_THREADS':'16','NUMEXPR_NUM_THREADS':'8'}
    original=installer.builder
    def build(files,journal):
        image=original(files,journal);world.docker.images['/images/'+image+'/json']['Config']['Env'] +=[name+'='+value for name,value in numerical.items()]
        return image
    installer.builder=build;before=deepcopy(world.docker.rows)
    installer.stage();body=world.docker.operations[0][2];env=dict(item.split('=',1)for item in body['Env'])
    assert {name:env[name]for name in numerical}==({name:'1'for name in numerical}if ident=='flux2-klein4b-lora'else numerical)
    assert body['HostConfig']['PidsLimit']==pids and world.docker.rows[template['Id']]==before[template['Id']]
    assert body['HostConfig']['DeviceRequests']==[{'Driver':'nvidia','Count':0,'DeviceIDs':[str(installer.p['device'])],'Capabilities':[['gpu']],'Options':{}}]
    assert env['TULSHE_NATIVE_GPU_LOCK']==f"/shared/gpu{installer.p['device']}.lock"
    assert env['TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST']=='sha256:'+digest(ident)
    assert env['CUBLAS_WORKSPACE_CONFIG']==':4096:8'and body['Cmd'][2:4]==['ml.native.worker','--profile-id']
    assert all(world.docker.rows[key]==value for key,value in before.items())


@pytest.mark.parametrize('ident',['qwen35-9b-lora','ace15-turbo-lora'])
def test_nonflux_build_recipe_and_saved_journal_remain_byte_compatible(world,ident):
    installer=world.native_installer(ident);files=native.source_files(ident)
    expected={'base':installer.p['base_image'],'files':files,'wheels':{}}
    assert installer.build_recipe(files)==expected
    journal={'schema_version':'1.0.0','profile_id':ident,'owner':'a'*32,'phase':'prepared',
        'build':{'source_sha256':files,'image':'sha256:'+digest('preserved-nonflux-image')}}
    ctl.private(installer.journal_path,journal);before=installer.journal_path.read_bytes()
    assert installer.build()['runtime_image_digest']==journal['build']['image']
    assert installer.journal_path.read_bytes()==before and world.native_builds==[]
    assert'OPENBLAS_NUM_THREADS'not in ctl.packed(expected).decode()


@pytest.mark.parametrize('mutation',['legacy','missing_env','changed_env','missing_recipe','changed_recipe'])
def test_flux_rejects_saved_build_without_exact_current_runtime_recipe(world,mutation):
    installer=world.native_installer('flux2-klein4b-lora');files=native.source_files(installer.ident)
    record={'source_sha256':files,'image':'sha256:'+digest('prior-flux-image'),'runtime_env':dict(native.FLUX_RUNTIME_ENV),
        'recipe_sha256':hashlib.sha256(ctl.packed(installer.build_recipe(files))).hexdigest()}
    if mutation=='legacy':record.pop('runtime_env');record.pop('recipe_sha256')
    elif mutation=='missing_env':record.pop('runtime_env')
    elif mutation=='changed_env':record['runtime_env']['OPENBLAS_NUM_THREADS']='64'
    elif mutation=='missing_recipe':record.pop('recipe_sha256')
    else:record['recipe_sha256']='0'*64
    ctl.private(installer.journal_path,{'schema_version':'1.0.0','profile_id':installer.ident,'owner':'b'*32,'phase':'prepared','build':record})
    before=installer.journal_path.read_bytes()
    with pytest.raises(RuntimeError,match='saved Flux build recipe changed'):installer.build()
    assert installer.journal_path.read_bytes()==before and world.native_builds==world.docker.operations==[]


@pytest.mark.parametrize('image_policy',['correct','missing','changed'])
def test_flux_image_binds_exact_numerical_policy_in_dockerfile_fingerprint_and_journal(world,monkeypatch,image_policy):
    installer=world.native_installer('flux2-klein4b-lora');installer.builder=installer.build_image
    names=['ml/native/flux.py','services/workers/gpu_device.py']
    for name in names:
        file=world.root/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('# synthetic closed Flux build source\n')
    monkeypatch.setattr(native,'source_files',lambda _: {name:native.file_sha(world.root/name)for name in names})
    wheel=world.root/native.PEFT_NAME;wheel.write_bytes(b'explicit-synthetic-wheel-for-mocked-build-only')
    monkeypatch.setattr(native,'PEFT_SHA',native.file_sha(wheel));installer.peft_wheel=wheel
    files=native.source_files(installer.ident);recipe=installer.build_recipe(files)
    assert recipe['runtime_env']=={'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1','NUMEXPR_NUM_THREADS':'1'}
    fingerprint=hashlib.sha256(ctl.packed(recipe)).hexdigest()
    assert fingerprint!=hashlib.sha256(ctl.packed({key:value for key,value in recipe.items()if key!='runtime_env'})).hexdigest()
    image='sha256:'+digest('flux-env-image');tag='tulshe/native-training:'+fingerprint[:20]
    world.docker.images['/images/'+installer.p['base_image']+'/json']={'Id':installer.p['base_image']}
    effective=dict(native.FLUX_RUNTIME_ENV)
    if image_policy=='missing':effective.pop('NUMEXPR_NUM_THREADS')
    elif image_policy=='changed':effective['OPENBLAS_NUM_THREADS']='64'
    world.docker.images['/images/'+tag+'/json']={'Id':image,'Config':{'Labels':{native.OWNER_LABEL:fingerprint},
        'Env':[key+'='+value for key,value in effective.items()]}}
    calls=[]
    def build(command,**kwargs):
        calls.append(command);assert command[:6]==['docker','build','--network','none','--pull=false','--label']
        context=Path(command[-1]);text=(context/'Dockerfile').read_text()
        assert set(files_under(context))==set(names)|{native.PEFT_NAME,'Dockerfile'}
        assert 'ENV '+' '.join(key+'='+value for key,value in native.FLUX_RUNTIME_ENV.items())+'\n'in text
        assert '--no-index --no-deps'in text
        journal=json.loads(installer.journal_path.read_text())['build']
        assert journal['runtime_env']==native.FLUX_RUNTIME_ENV and journal['recipe_sha256']==fingerprint
        return SimpleNamespace(stdout='synthetic no-network image build',stderr='')
    monkeypatch.setattr(native.subprocess,'run',build)
    if image_policy=='correct':
        assert installer.build()['runtime_image_digest']==image
        record=json.loads(installer.journal_path.read_text())['build'];assert record['runtime_env']==native.FLUX_RUNTIME_ENV
    else:
        with pytest.raises(RuntimeError,match='immutable Flux image numerical thread policy changed'):installer.build()
    assert len(calls)==1 and world.docker.operations==[]
