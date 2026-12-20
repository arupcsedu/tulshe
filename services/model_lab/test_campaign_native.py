"""CPU mocks exercise the real host bridge; no CUDA/native qualification."""
from contextlib import contextmanager
import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import fcntl
from types import SimpleNamespace

import pytest

from ml.ltx_lab import campaign, spec
from ml.ltx_lab.test_campaign import record
from . import campaign_native as n


def engine_adapter_filename():
    """Read the real frozen exporter contract independently of host constants."""
    source=ast.parse((spec.ROOT/'ml/ltx_lab/campaign_engine.py').read_text())
    values=[node.value.right.value for node in ast.walk(source)
        if isinstance(node,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='adapter'for t in node.targets)
        and isinstance(node.value,ast.BinOp)and isinstance(node.value.op,ast.Div)
        and isinstance(node.value.right,ast.Constant)and isinstance(node.value.right.value,str)]
    assert len(values)==1
    return values[0]


def private(path, raw):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    path.write_bytes(raw);path.chmod(0o600)
    return path


def json_file(path,value):return private(path,spec.packed(value))


def adapter_file(path,config):
    rows={};payload=bytearray();rank=config['recipe']['rank']
    targets=campaign.target_names(48,config['recipe']['modules'])
    for target in targets:
        for letter,shape in [('A',[rank,2]),('B',[2,rank])]:
            start=len(payload);payload.extend(b'\0'*(shape[0]*shape[1]*4))
            rows['diffusion_model.'+target+'.lora_'+letter+'.weight']={
                'dtype':'F32','shape':shape,'data_offsets':[start,len(payload)]}
    header=spec.packed(rows);private(path,struct.pack('<Q',len(header))+header+payload)
    manifest={'schema_version':'ltx-kubric-adapter-v1','base':spec.base.snapshot_manifest(),
        **{key:config[key]for key in ['config_digest','dataset_digest','records_digest','recipe_digest','recipe']},
        'targets':sorted(targets),'adapter_sha256':spec.file_sha(path),
        'format':'upstream-Comfy-diffusion_model-lora_A-B-weight','alpha':rank,
        'adapter_scale':1.0,'public_release_approved':False,'quality_qualified':False}
    json_file(path.parent/'adapter.json',manifest)
    return manifest


@pytest.fixture
def world(tmp_path,monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    dirs={}
    for name in ['deployment','operations','dataset','weights','state']:
        path=tmp_path/name;path.mkdir(mode=0o700);dirs[name]=path
    key=Ed25519PrivateKey.generate()
    private_key=private(tmp_path/'private.pem',key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    public_key=private(tmp_path/'public.key',key.public_key().public_bytes(
        serialization.Encoding.Raw,serialization.PublicFormat.Raw))
    ffmpeg=private(tmp_path/'ffmpeg',b'CPU fixture; never executed')
    sources={'ml/fixture.py':'a'*64};engine=spec.file_sha(spec.ROOT/'ml/ltx_lab/campaign_engine.py')
    monkeypatch.setattr(n.probe,'source_files',lambda:dict(sources))
    monkeypatch.setattr(spec,'source_digest',lambda:'c'*64)
    image={'schema_version':n.probe.SCHEMA+'-image-v1','base_image':n.probe.BASE_IMAGE,
        'sources':sources,'dockerfile_sha256':'b'*64}
    image.update(recipe_digest=spec.digest(image),image_digest='sha256:'+'d'*64,
        executor_digest=spec.digest(sources),engine_digest=engine,cpu_import_ready=True,gpu_calls=0)
    image_path=json_file(tmp_path/'image.json',image)
    p={'schema_version':n.SCHEMA+'-profile','deployment_root':str(dirs['deployment']),
        'operation_root':str(dirs['operations']),'dataset_root':str(dirs['dataset']),
        'import_id':'e'*64,'dataset_digest':'f'*64,'weights':str(dirs['weights']),
        'ffmpeg':str(ffmpeg),'ffmpeg_sha256':spec.file_sha(ffmpeg),'ffmpeg_size_bytes':ffmpeg.stat().st_size,
        'image_record':str(image_path),'image_record_sha256':spec.file_sha(image_path),
        'source_sha256':sources,'host_source_sha256':spec.file_sha(n.__file__),
        'executor_digest':'c'*64,'engine_digest':engine,'device':0,
        'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        'signing_private_key_file':str(private_key),'signing_public_key_file':str(public_key),
        'public_key_sha256':spec.file_sha(public_key),'max_steps':4,'max_wall_seconds':300,
        'max_output_bytes':4*1024**2,'max_snapshot_bytes':1024**2,'max_agent_calls':16,
        'max_pipeline_wall_seconds':600,'telemetry_source_sha256':spec.file_sha(n.telemetry.__file__)}
    path=json_file(tmp_path/'profile.json',p)
    records=[record(0),record(1),record(2,split='validation'),record(3,split='validation')]
    for row in records:row['video']='videos/'+row['sample_id']+'.mp4'
    config=campaign.freeze_run('S00',records,p['dataset_digest'],steps=2,
        validation_ids=[records[-1]['sample_id']],max_wall_seconds=60,
        max_output_bytes=1024**2,physical_device=0)
    w=SimpleNamespace(p=p,path=path,dirs=dirs,image=image,records=records,config=config,
        key=key,calls=[],fences=[],snapshots=[],input_guards=[],mutation=None,
        start_error=False,loop=False,complete_on_cancel=False)
    w.real_inputs=n._inputs
    @contextmanager
    def inputs(p,config,directory,state,guard,*,engineering,approved_record_ids):
        guard();w.input_guards.append(engineering)
        snapshot=directory/'snapshot';snapshot.mkdir(mode=0o700);w.snapshots.append(snapshot)
        scope={'schema_version':'ltx-campaign-training-inputs-v1','records_digest':config['records_digest'],
            'dataset_digest':config['dataset_digest'],'videos':{},'test_media_opened':False}
        scope['scope_digest']=spec.digest(scope)
        try:yield {'snapshot_root':snapshot,'records':records,'scope':scope}
        finally:
            if not state['start_sent']or state['drained']:shutil.rmtree(snapshot)
    monkeypatch.setattr(n,'_inputs',inputs)
    monkeypatch.setattr(spec,'verify_base',lambda path:w.calls.append(('verify_base',str(path))))
    @contextmanager
    def exclusive():
        descriptor=os.open(dirs['state']/'controller.lock',os.O_CREAT|os.O_RDWR,0o600)
        try:
            fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
        finally:os.close(descriptor)
    @contextmanager
    def maintained(gpu,state):
        parent=dirs['state']/'maintenance';parent.mkdir(mode=0o700,exist_ok=True)
        marker=json_file(parent/(str(state['device'])+'.json'),{'owner':'1'*32,'device':state['device'],'profile':'synthetic-controller-fixture'})
        try:yield
        except BaseException:
            if state.get('start_sent')and not state.get('drained'):w.fences.append(state['device'])
            raise
        finally:marker.unlink()
    monkeypatch.setattr(n.probe,'maintained',maintained)
    def prepare(gpu,docker,directory,deployed,intent,state):
        w.calls.append(('prepare',intent['device']));assert intent['device']==0
        state['prior_drained']=True
        return {'prior_profile':None,'prior_record':None}
    monkeypatch.setattr(n.probe,'prepare_peer',prepare)
    monkeypatch.setattr(n.probe,'verify_physical_uuid',lambda device,uuid:w.calls.append(('uuid',device)))
    class Docker:
        def __init__(self):self.client=SimpleNamespace(close=lambda:None);self.rows={};w.docker=self
        def call(self,method,path,**kwargs):return {'Id':image['image_digest'],'Config':{'Labels':{n.probe.LABEL:image['recipe_digest']}}}
        def create(self,name,body):
            w.calls.append(('create',name));self.body=deepcopy(body)
            self.rows['original']={'Id':'original','Image':body['Image'],'State':{'Running':False},
                'Config':{k:deepcopy(body[k])for k in ['Env','Labels','Cmd','Entrypoint','User','WorkingDir']},
                'HostConfig':deepcopy(body['HostConfig']),
                'Mounts':[{'Type':'bind','Source':m['Source'],'Destination':m['Target'],'RW':not m['ReadOnly']}
                    for m in body['HostConfig']['Mounts']]}
            return 'original'
        def inspect(self,cid):
            if self.rows[cid]['State']['Running']and w.complete_on_cancel:
                output=Path(next(m['Source']for m in self.body['HostConfig']['Mounts']if m['Target']=='/output'))
                if(output/'cancel').exists():self.complete();self.rows[cid]['State']['Running']=False
            return deepcopy(self.rows[cid])
        def start(self,cid):
            w.calls.append(('start',cid))
            if w.start_error:raise TimeoutError('acknowledgment lost')
            if w.loop:self.rows[cid]['State']['Running']=True
            else:self.complete()
        def stop(self,cid):w.calls.append(('stop',cid));self.rows[cid]['State']['Running']=False
        def complete(self):
            mounts={m['Target']:Path(m['Source'])for m in self.body['HostConfig']['Mounts']}
            output=mounts['/output'];intent=json.loads((mounts['/probe']/'intent.json').read_bytes())
            config=json.loads((mounts['/probe']/'config.json').read_bytes());training=output/'training';training.mkdir(mode=0o700)
            manifest=adapter_file(training/engine_adapter_filename(),config)
            result={'schema_version':'ltx-kubric-training-result-v1','state':'completed',
                **{k:config[k]for k in ['config_digest','dataset_digest','matrix_digest','recipe_digest','records_digest']},
                'physical_device':intent['device'],'physical_uuid':intent['gpu_uuid'],
                'adapter_sha256':manifest['adapter_sha256'],'resumed_from':None,
                'training':{'updates':2,'optimizer_steps':2,'new_updates':2,'grad_norms':[.5,.4],
                    'losses':[1.,.9],'trainable_parameters':256,
                    'adapter_delta_l2':.2,'peak_vram_bytes':1024},'timing':{'executor_wall_seconds':.000001}}
            if w.mutation:w.mutation(result)
            json_file(training/'result.json',result)
            shared={'state':'completed','native_action_id':intent['native_action_id'],'device':intent['device'],
                'gpu_uuid':intent['gpu_uuid'],'intent_sha256':spec.file_sha(mounts['/probe']/'intent.json'),
                'cuda_synchronized_before_exit':True,'qualification_only':intent['qualification_only']}
            json_file(output/'child-receipt.json',{'schema_version':n.SCHEMA+'-child',**shared,
                'result_sha256':spec.file_sha(training/'result.json')})
            json_file(output/'container-receipt.json',{'schema_version':n.SCHEMA+'-container',**shared,
                'child_reaped':True,'forced_termination':False,'mutex_held_through_cuda_drain':True})
    gpu=SimpleNamespace(STATE=dirs['state'],Docker=Docker,exclusive=exclusive,
        applied=lambda docker:{'cells':{}},assert_activation_faults_clear=lambda device:None,
        drained=lambda device:w.calls.append(('drained',device)))
    monkeypatch.setattr(n.probe,'_deployment',lambda root:gpu)
    return w


def test_profile_load_pins_source_image_keys_and_caps_without_native_actions(world):
    loaded=n.load_profile(world.path)
    assert loaded['value']==world.p and loaded['image']==world.image and world.calls==[]


def test_host_filename_matches_actual_engine_export_contract():
    assert engine_adapter_filename()==n.ADAPTER_FILENAME=='adapter_model.safetensors'


def test_namespace_and_cancel_parent_entries_are_fsynced(tmp_path,monkeypatch):
    parents=[];monkeypatch.setattr(n,'_fsync_directory',lambda path:parents.append(path))
    directory=tmp_path/'original';n._mkdir(directory);n._cancel(directory)
    assert parents==[tmp_path,directory]
    # Observing an existing original cancellation never overwrites its bytes.
    before=(directory/'cancel').stat().st_ino;n._cancel(directory)
    assert(directory/'cancel').stat().st_ino==before and parents==[tmp_path,directory]


@pytest.mark.parametrize('field,value',[
    ('device',True),('device',1),('gpu_uuid','GPU-unbound'),('max_steps',True),
    ('max_wall_seconds',7201),('max_agent_calls',15),('host_source_sha256','0'*64),
    ('executor_digest','0'*64),('source_sha256',{}),('image_record_sha256','0'*64),
    ('public_key_sha256','0'*64),('ffmpeg_sha256','0'*64),('unknown',0),
    ('telemetry_source_sha256','0'*64),('max_pipeline_wall_seconds',True),
    ('max_pipeline_wall_seconds',299),('max_pipeline_wall_seconds',18001)])
def test_profile_corruption_blocks_before_dataset_or_docker(world,field,value):
    p=deepcopy(world.p);p[field]=value;json_file(world.path,p)
    with pytest.raises(ValueError):n.load_profile(world.path)
    assert world.calls==[] and world.input_guards==[]


def test_engineering_uses_real_host_path_signs_and_preserves_cold0(world):
    result=n.execute_engineering(world.path,world.config,native_action_id='engineering_A')
    assert result['state']=='completed'and result['qualification_only']is True
    assert result['device']==0 and result['execution']['updates']==2
    assert not result['quality_qualified']and not result['release_qualified']
    envelope=json.loads(Path(result['receipt_path']).read_bytes())
    world.key.public_key().verify(__import__('base64').b64decode(envelope['signature']),spec.packed(envelope['claims']))
    mounts=world.docker.body['HostConfig']['Mounts']
    assert not any('private.pem'in m['Source']for m in mounts)
    assert all(m['ReadOnly']for m in mounts if m['Target']in{'/dataset','/models','/probe','/run/campaign-public.key'})
    assert world.docker.body['Cmd']==['-B','-m','ml.ltx_lab.campaign_runtime','parent']
    assert world.docker.body['HostConfig']['DeviceRequests'][0]['DeviceIDs']==['0']
    assert not any(call[0]=='stop'for call in world.calls)and world.fences==[]
    assert not world.snapshots[0].exists()
    resources=n.verified_resource_measurements(result,profile_path=world.path)
    assert result['host_receipt_version']==2
    assert resources['pipeline_wall_seconds']>=resources['allocated_gpu_seconds']>=result['elapsed_seconds']
    assert resources['gpu_measurement_scope']=='controller_admission_reserved_device_seconds'
    assert resources['kernel_busy_seconds']is None
    assert not(world.dirs['state']/'maintenance/0.json').exists()


def test_empty_fake_controller_context_cannot_produce_reserved_gpu_telemetry(world,monkeypatch):
    @contextmanager
    def no_exclusion():yield
    world_gpu=n.probe._deployment(world.dirs['deployment'])
    world_gpu.exclusive=no_exclusion
    with pytest.raises((ValueError,OSError)):
        n.execute_engineering(world.path,world.config,native_action_id='missing_real_controller_lock')
    assert not any(call[0]in{'create','start'}for call in world.calls)
    assert not(world.dirs['operations']/'missing_real_controller_lock/receipt.json').exists()


def test_input_cleanup_failure_never_gets_a_completed_resource_receipt(world,monkeypatch):
    original=n._inputs
    @contextmanager
    def failed_cleanup(*args,**kwargs):
        with original(*args,**kwargs)as value:yield value
        raise ValueError('synthetic input cleanup failure')
    monkeypatch.setattr(n,'_inputs',failed_cleanup)
    with pytest.raises(ValueError,match='input cleanup failure'):
        n.execute_engineering(world.path,world.config,native_action_id='cleanup_failed')
    path=world.dirs['operations']/'cleanup_failed'
    assert not(path/'receipt.json').exists()and not(path/'resource-telemetry.json').exists()
    assert not world.snapshots[0].exists()and not(world.dirs['state']/'maintenance/0.json').exists()


@pytest.mark.parametrize('preexisting',['empty','partial'])
def test_any_original_namespace_is_status_only_and_never_replayed(world,preexisting):
    d=world.dirs['operations']/'original_A';d.mkdir(mode=0o700)
    if preexisting=='partial':private(d/'partial',b'old')
    with pytest.raises(ValueError,match='ORIGINAL_STATUS_ONLY'):
        n.execute_engineering(world.path,world.config,native_action_id='original_A')
    assert world.calls==[] and world.input_guards==[]


def test_unknown_start_ack_retains_snapshot_and_fence_without_retry(world):
    world.start_error=True
    with pytest.raises(n.NativeUncertain)as captured:n.execute_engineering(world.path,world.config,native_action_id='unknown_A')
    assert captured.value.native_terminal is False and captured.value.status_only is True
    assert world.fences==[0]and world.snapshots[0].exists()
    before=list(world.calls)
    with pytest.raises(ValueError,match='ORIGINAL_STATUS_ONLY'):
        n.execute_engineering(world.path,world.config,native_action_id='unknown_A')
    assert world.calls==before
    failure=json.loads((world.dirs['operations']/'unknown_A/failure.json').read_bytes())
    assert failure['status_only']is True and failure['drained']is False


@pytest.mark.parametrize('change',[
    lambda r:r.update(physical_device=4),lambda r:r['training'].update(new_updates=1),
    lambda r:r['training'].update(grad_norms=[-1.,.1]),
    lambda r:r['training'].update(peak_vram_bytes=81*1024**3),
    lambda r:r.update(records_digest='0'*64),lambda r:r.update(adapter_sha256='0'*64),
    lambda r:r.update(resumed_from={'step':1,'manifest_sha256':'0'*64}),
])
def test_wrong_actual_result_cannot_receive_signed_success(world,change):
    world.mutation=change
    with pytest.raises(ValueError):n.execute_engineering(world.path,world.config,native_action_id='bad_A')
    assert not(world.dirs['operations']/'bad_A/receipt.json').exists()
    assert world.fences==[]and not world.snapshots[0].exists()


def test_revoked_guard_writes_only_original_cancel_then_observes_drain(world,monkeypatch):
    world.loop=True;world.complete_on_cancel=True
    def guard():
        if any(c[0]=='start'for c in world.calls):raise PermissionError('revoked')
    monkeypatch.setattr(n.time,'sleep',lambda _:None)
    scope={'native_action_id':'revoked_A','max_storage_bytes':5*1024**2,'runtime':None}
    with pytest.raises(PermissionError):n._execute(world.path,world.config,scope,guard,None,engineering=True)
    assert(world.dirs['operations']/'revoked_A/output/cancel').is_file()
    assert not any(c[0]=='stop'for c in world.calls)and world.fences==[]
    assert not world.snapshots[0].exists()


def test_guard_runs_immediately_before_each_peer_side_effect():
    calls=[]
    class Docker:
        def stop(self,value):calls.append(('stop',value))
        def create(self,*args):calls.append(('create',args))
        def start(self,value):calls.append(('start',value))
    wrapped=n._GuardedDocker(Docker(),lambda:(_ for _ in()).throw(PermissionError()))
    for operation,args in [('stop',('old',)),('create',('new',{})),('start',('new',))]:
        with pytest.raises(PermissionError):getattr(wrapped,operation)(*args)
    assert calls==[]


def test_wrong_actual_dataset_mount_rejected_before_start(world,monkeypatch):
    original=n._attest
    def damaged(row,body,intent,state):
        next(m for m in row['Mounts']if m['Destination']=='/dataset')['Source']='/another-dataset'
        original(row,body,intent,state)
    monkeypatch.setattr(n,'_attest',damaged)
    with pytest.raises(ValueError,match='MOUNTS_CHANGED'):
        n.execute_engineering(world.path,world.config,native_action_id='mount_A')
    assert not any(c[0]=='start'for c in world.calls)


def test_insufficient_output_disk_reservation_never_admits_cuda(world,monkeypatch):
    monkeypatch.setattr(n.shutil,'disk_usage',lambda _:SimpleNamespace(free=1))
    with pytest.raises(ValueError,match='DISK_RESERVATION'):
        n.execute_engineering(world.path,world.config,native_action_id='disk_A')
    assert not any(c[0]in{'create','start','stop'}for c in world.calls)
    assert world.fences==[]and not world.snapshots[0].exists()


def test_scientific_entry_rejects_changed_server_context_before_native(world,monkeypatch):
    monkeypatch.setenv(n.CONFIG_ENV,str(world.path))
    with pytest.raises(ValueError,match='SCOPE'):
        n.execute({'id':'run_A'},{'run_id':'other'},lambda:None)
    assert world.calls==[]


def test_engineering_receipt_cannot_be_registered_as_scientific(world,monkeypatch):
    monkeypatch.setenv(n.CONFIG_ENV,str(world.path))
    result=n.execute_engineering(world.path,world.config,native_action_id='engineering_A')
    before=list(world.calls)
    with pytest.raises(ValueError,match='RECEIPT_STATE'):
        n.verify_host_receipt(result,{}, {'native_action_id':'engineering_A'})
    assert world.calls==before


def test_scientific_entry_binds_actual_frozen_run_and_authorization(world,monkeypatch):
    from ml.ltx_lab.campaign_runtime import verify_authorization
    monkeypatch.setenv(n.CONFIG_ENV,str(world.path))
    config={'dataset_digest':world.config['dataset_digest'],'device':0,'matrix_digest':'9'*64,
        'runtime':{'runtime_image_digest':world.image['image_digest'],
            'executor_digest':world.p['executor_digest'],'engine_digest':world.p['engine_digest']},
        'execution_envelope':{'max_wall_seconds':world.config['max_wall_seconds'],'max_pipeline_wall_seconds':600},
        'budget':{'max_wall_seconds':600,'max_storage_bytes':5*1024**2}}
    run={'id':'run_A','campaign_id':'campaign_A','workspace_id':'workspace_A','head_epoch':3,
        'config':config,'config_sha256':spec.digest(config)}
    comparison={'native_config':world.config,'recipe_digest':world.config['recipe_digest']}
    attempt={'id':'attempt_A','run_id':'run_A','campaign_id':'campaign_A',
        'native_action_id':'scientific_A','config':comparison,'config_sha256':spec.digest(comparison)}
    guards=[]
    result=n.execute(run,attempt,lambda:guards.append('authority'))
    assert result['qualification_only']is False and result['head_epoch']==3
    assert result['campaign_matrix_digest']=='9'*64 and result['matrix_digest']==world.config['matrix_digest']
    assert world.input_guards==[False]and len(guards)>10
    intent=json.loads(Path(result['intent_path']).read_bytes())
    raw=Path(world.p['signing_public_key_file']).read_bytes()
    assert verify_authorization(intent,public_key=raw,environ={})['intent_digest']==spec.digest(
        {key:value for key,value in intent.items()if key!='authorization'})
    assert not any('TULSHE_CAMPAIGN_ENGINEERING_QUALIFICATION='in item for item in world.docker.body['Env'])
    assert n.verify_host_receipt(result,run,attempt)['container_id']==result['container_id']
    before=list(world.calls)
    for key,value in [('training_directory','/another/training'),('intent_path','/another/intent.json'),
            ('public_key_sha256','0'*64),('elapsed_seconds',999.),('head_epoch',False)]:
        altered=deepcopy(result);altered[key]=value
        with pytest.raises(ValueError,match='RETURN_CHANGED'):n.verify_host_receipt(altered,run,attempt)
    altered=deepcopy(result);altered['execution']['new_updates']=999
    with pytest.raises(ValueError,match='RETURN_CHANGED'):n.verify_host_receipt(altered,run,attempt)
    changed=deepcopy(run);changed['head_epoch']=4
    with pytest.raises(ValueError,match='RECEIPT_SCOPE'):n.verify_host_receipt(result,changed,attempt)
    assert world.calls==before  # verification never contacts Docker/NVML
    private(Path(result['training_directory'])/engine_adapter_filename(),b'changed after original completion')
    with pytest.raises(ValueError):n.verify_host_receipt(result,run,attempt)
    assert world.calls==before


def test_qualification_runtime_change_is_rejected_before_any_dataset_access(world):
    scope={'native_action_id':'wrong_runtime_A','runtime':{'runtime_image_digest':'sha256:'+'0'*64}}
    with pytest.raises(ValueError,match='QUALIFIED_RUNTIME_CHANGED'):
        n._execute(world.path,world.config,scope,lambda:None,None,engineering=False)
    assert world.input_guards==[]and world.calls==[]and not list(world.dirs['operations'].iterdir())


@pytest.mark.parametrize('bad_value',[float('nan'),float('inf'),True,0])
def test_nonfinite_or_boolean_gradients_cannot_validate_completed_proof(world,bad_value):
    result=n.execute_engineering(world.path,world.config,native_action_id='finite_A')
    output=Path(result['training_directory']).parent
    actual=json.loads((output/'training/result.json').read_bytes())
    actual['training']['grad_norms'][0]=bad_value
    intent=json.loads(Path(result['intent_path']).read_bytes())
    with pytest.raises(ValueError,match='UPDATES'):
        n._verify_result(actual,n._json(output/'child-receipt.json'),n._json(output/'container-receipt.json'),
            intent,world.config,output,spec.file_sha(result['intent_path']))


def test_real_engineering_conversion_uses_same_authenticated_four_video_scope(world,monkeypatch,tmp_path):
    # Exercise the real conversion, with only the lower-level input transport
    # mocked. No dataset metadata/media is opened by this CPU fixture.
    conversion=world.real_inputs;calls=[]
    @contextmanager
    def transport(root,import_id,**kwargs):
        calls.append(kwargs)
        yield {'selected_records':world.records,'snapshot_root':tmp_path,
            'input_scope':{'snapshot_bytes':100,'authenticated':True}}
    monkeypatch.setattr(n.ltx_probe_inputs,'prepare',transport)
    ids=[row['sample_id']for row in world.records]
    with conversion(world.p,world.config,tmp_path,{},lambda:None,
            engineering=True,approved_record_ids=ids)as selected:
        assert selected['scope']['records_digest']==world.config['records_digest']
        assert selected['scope']['test_media_opened']is False
        assert len(selected['scope']['videos'])==4
        assert selected['scope']['scope_digest']==spec.digest({k:v for k,v in selected['scope'].items()if k!='scope_digest'})
    assert calls[0]['expected_manifest_digest']==world.p['dataset_digest']
    assert calls[0]['cleanup_receipt'].name=='dataset-input-cleanup.json'
    with pytest.raises(ValueError,match='ENGINEERING_SELECTION'):
        with conversion(world.p,world.config,tmp_path,{},lambda:None,
                engineering=True,approved_record_ids=ids[:3]):pass
