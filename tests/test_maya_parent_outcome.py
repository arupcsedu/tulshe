"""Newly owned files and inert parent subprocess fakes only; never Torch/CUDA."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib,importlib.util,io,json,os,shutil,sys,threading,wave
from pathlib import Path
from types import SimpleNamespace
import pytest

PROJECT=Path('/raid/arup/tulshe');BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(PROJECT))
from services.workers.media.native import maya
from services.workers.media.native.validation import MediaError,validate_wav

spec=importlib.util.spec_from_file_location('services.workers.media.native._outcome_control',BASE/'services/workers/media/native/maya_profiling.py')
control=importlib.util.module_from_spec(spec);spec.loader.exec_module(control)
SOURCE=hashlib.sha256(b'approved-fixture-source').hexdigest();IMAGE='sha256:'+hashlib.sha256(b'approved-fixture-image').hexdigest()
GPU='GPU-00000000-0000-0000-0000-000000000004';SECRET='PRIVATE_PROMPT_MUST_NOT_SURVIVE'


def private(path,raw):path.write_bytes(raw);path.chmod(0o600)


@pytest.fixture
def world(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);measure=tmp_path/'measurements';measure.mkdir(mode=0o700)
    monkeypatch.setattr(control,'MEASUREMENT_ROOT',measure);monkeypatch.setattr(control,'PROFILE_FILE',tmp_path/'profile.json')
    monkeypatch.setattr(maya,'source_digest',lambda:SOURCE);monkeypatch.setenv(control.FLAG,'1')
    pins={key:hashlib.sha256(key.encode()).hexdigest()for key in('checkpoint_digest','tokenizer_digest','template_digest','asset_approval_digest')}
    toolchain={'system_manifest_sha256':maya.SYSTEM_MANIFEST_SHA256}
    body={'schema_version':'1.0.0','request_id':'job-original','job_id':'job-original','workspace_id':'workspace-original',
        'capability_id':maya.CAPABILITY,'model_id':maya.MODEL,'release_id':maya.RELEASE,'checkpoint_digest':pins['checkpoint_digest'],
        'runtime_image_digest':IMAGE,'adapter_digest':SOURCE,'prompt':SECRET,'parameters':{'voice':'Ahana','language':'bn','duration_seconds':3,'seed':42}}
    policy={'schema_version':control.SCHEMA,'approved':True,'expires_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
        'campaign_sha256':'a'*64,**{key+'_sha256':control.identifier(body[key+'_id'])for key in('job','request','workspace')},
        'wire_body_sha256':control.wire_hash(body),'runtime_image_digest':IMAGE,'adapter_digest':SOURCE,'wheel_manifest_sha256':maya.WHEEL_SHA256,
        'toolchain_manifest_sha256':maya.SYSTEM_MANIFEST_SHA256,'assets_sha256':pins['asset_approval_digest'],'physical_gpu_uuid':GPU,'physical_device':4}
    private(control.PROFILE_FILE,maya.packed(policy))
    clear=io.BytesIO()
    with wave.open(clear,'wb')as output:output.setnchannels(1);output.setsampwidth(2);output.setframerate(24000);output.writeframes(b'\x80\0'*2400)
    data=clear.getvalue();artifact=tmp_path/'original.wav';private(artifact,data)
    metadata={**validate_wav(data,duration_seconds=3),**pins,'schema_version':'1.0.0','model_id':maya.MODEL,'release_id':maya.RELEASE,
        'upstream_revision':maya.REVISION,'capability_id':maya.CAPABILITY,'runtime_image_digest':IMAGE,'adapter_digest':SOURCE,
        'wheel_manifest_sha256':maya.WHEEL_SHA256,'toolchain_manifest_sha256':maya.SYSTEM_MANIFEST_SHA256,'compiler_sha256':'c'*64,
        'physical_gpu_uuid':GPU,'physical_device':4,'logical_cuda_device':0,'voice':'Ahana','language':'bn','seed':42,'duration_limit_seconds':3,
        'engineering_only':True,'human_reviewed':False,'quality_qualified':False,'stock_named_voice':True,'speaker_embedding_used':False,
        'reference_audio_used':False,'input_training_included':False,'generation_chains':1,'text_completion_qualified':False,
        'engine':'maya3-native-stock','synthetic':False,'qualified':False,'environment_profile':'gpu-staging','completion_seconds':1.0,
        'torch_peak_allocated_bytes':1234,'torch_peak_reserved_bytes':5678,
        'license':SECRET,'native_finish_reason':SECRET,'unreviewed_extra':{'prompt':SECRET}}
    return SimpleNamespace(root=tmp_path,measure=measure,pins=pins,toolchain=toolchain,body=body,policy=policy,artifact=artifact,data=data,metadata=metadata)


def claimed(world):
    selection=control.select(world.body,GPU,IMAGE,world.pins,world.toolchain)
    payload=maya.packed({'body':{**world.body,**world.pins,'wheel_manifest_sha256':maya.WHEEL_SHA256},'gpu_uuid':GPU,'profiling':selection})
    control.claim(selection,payload)
    return selection,control.sha(payload)


def result(world,selection,scope,state='completed',measurement='FAILED'):
    outcome={'run_uuid':selection['run_uuid'],'profile_sha256':selection['profile_sha256'],'wire_body_sha256':selection['wire_body_sha256'],
        'child_scope_sha256':scope,'child_pid':123,'child_start_ticks':456,'profiler_drained':True,'cuda_drained':True,
        'measurement_status':measurement,'measurement_sha256':'f'*64 if measurement=='CAPTURED'else None,
        'measurement_errors':[]if measurement=='CAPTURED'else['TRACE_FORMAT']}
    value={'scope_sha256':scope,'adapter_digest':SOURCE,'state':state,'cuda_synchronized_before_exit':True,'kernel_profile':outcome,'untrusted_message':SECRET}
    if state=='completed':value['metadata']=deepcopy(world.metadata)
    else:value.update(error_class='RuntimeError',error_code='NATIVE_GENERATION_FAILED')
    return value


def retain(world,selection,scope,value,**kwargs):
    return control.retain_result(selection,value,{'pid':123,'start_ticks':'456'},scope,original_raw=maya.packed(value),
        artifact=world.artifact,reaped=True,drain_confirmed=True,**kwargs)


@pytest.mark.parametrize('state,measurement',[('completed','CAPTURED'),('completed','FAILED'),('failed','FAILED'),('cancelled','FAILED')])
def test_exact_outcome_survives_raw_purge_without_prompt_names_or_audio(world,state,measurement):
    selection,scope=claimed(world);value=result(world,selection,scope,state,measurement);receipt=retain(world,selection,scope,value)
    path=world.measure/('result-'+selection['claim_id']+'.json');raw=path.read_bytes();saved=json.loads(raw)
    assert receipt['sha256']==control.sha(raw)and saved['kind']=='validated_child_result'and saved['cuda_drain_confirmed']is True
    assert saved['original_child_result_sha256']==control.sha(maya.packed(value))and saved['projection_sha256']==control.sha(maya.packed(saved['validated_child_result']))
    assert saved['validated_child_result']['kernel_profile']==value['kernel_profile']and saved['validated_child_result']['state']==state
    assert saved['artifact']=={'sha256':world.metadata['sha256'],'size_bytes':len(world.data)}if state=='completed'else saved['artifact']is None
    assert SECRET.encode()not in raw and world.data not in raw and b'license'not in raw and b'native_finish_reason'not in raw
    assert not saved['measurement_qualified']and not saved['independent_raw_reconstruction_verified']
    world.artifact.unlink();assert path.read_bytes()==raw


@pytest.mark.parametrize('reason',[None,'finalization_deadline','native_deadline','cancel','signal','source-error'])
def test_missing_child_is_explicit_unknown_parent_supervision_not_a_drain(world,reason,monkeypatch):
    selection,scope=claimed(world)
    monkeypatch.setattr(control,'_artifact_digest',lambda *_:pytest.fail('unknown result cannot read/claim an artifact'))
    receipt=control.retain_result(selection,{'untrusted':SECRET},{'pid':123,'start_ticks':'456'},scope,
        reaped=True,forced=True,supervision_reason=reason,drain_confirmed=False)
    saved=json.loads((world.measure/('result-'+selection['claim_id']+'.json')).read_bytes())
    assert receipt['kind']=='parent_supervision'and saved['validated_child_result']is None and saved['projection_sha256']is None
    assert saved['original_child_result_sha256']is None and saved['cuda_drain_confirmed']is False and saved['artifact']is None
    assert saved['forced']and saved['reaped']and saved['supervision_reason']==reason
    assert SECRET not in json.dumps(saved)


@pytest.mark.parametrize('change',['scope','claim','root','profile','raw','pid','ticks','drain','kernel-extra','kernel-code','wav','metadata'])
def test_known_result_binding_or_custody_change_is_never_accepted(world,change):
    selection,scope=claimed(world);value=result(world,selection,scope)
    if change=='scope':value['scope_sha256']='b'*64
    elif change=='claim':private(world.measure/('claim-'+selection['claim_id']+'.json'),b'{}')
    elif change=='root':world.measure.rename(world.root/'old');world.measure.mkdir(mode=0o700)
    elif change=='profile':private(control.PROFILE_FILE,b'{}')
    elif change=='raw':
        with pytest.raises(MediaError):control.retain_result(selection,value,{'pid':123,'start_ticks':'456'},scope,
            original_raw=b'{}',artifact=world.artifact,reaped=True,drain_confirmed=True)
        return
    elif change=='pid':value['kernel_profile']['child_pid']=124
    elif change=='ticks':value['kernel_profile']['child_start_ticks']=457
    elif change=='drain':value['kernel_profile']['cuda_drained']=False
    elif change=='kernel-extra':value['kernel_profile']['prompt']=SECRET
    elif change=='kernel-code':value['kernel_profile']['measurement_errors']=[SECRET]
    elif change=='wav':world.artifact.write_bytes(world.data+b'wrong')
    else:value['metadata']['physical_device']=0
    with pytest.raises((MediaError,ValueError,OSError)):retain(world,selection,scope,value)
    assert not(world.measure/('result-'+selection['claim_id']+'.json')).exists()


def test_unknown_result_hash_is_provenance_only_and_default_off_never_reads_files(world,monkeypatch):
    selection,scope=claimed(world);raw=maya.packed({'secret':SECRET})
    control.retain_result(selection,{},None,scope,original_raw=raw,reaped=False,forced=False,supervision_reason='source-error')
    saved=json.loads((world.measure/('result-'+selection['claim_id']+'.json')).read_bytes())
    assert saved['original_child_result_sha256']==control.sha(raw)and saved['validated_child_result']is None and not saved['cuda_drain_confirmed']
    monkeypatch.setattr(control,'root_identity',lambda:pytest.fail('ordinary mode cannot inspect profile files'))
    assert control.retain_result(None,None,None,None)is None


def test_exclusive_receipt_never_overwrites_existing_or_partial_diagnostic(world):
    selection,scope=claimed(world);path=world.measure/('result-'+selection['claim_id']+'.json');private(path,b'preserve-unknown')
    with pytest.raises(FileExistsError):retain(world,selection,scope,result(world,selection,scope))
    assert path.read_bytes()==b'preserve-unknown'


def test_freeform_child_exception_identifiers_are_not_retained_even_for_known_drained_failure(world):
    selection,scope=claimed(world);value=result(world,selection,scope,state='failed')
    value['error_class']=SECRET;value['error_code']=SECRET
    retain(world,selection,scope,value)
    saved=(world.measure/('result-'+selection['claim_id']+'.json')).read_bytes()
    assert SECRET.encode()not in saved and json.loads(saved)['validated_child_result']['failure_reported']is True


@pytest.mark.parametrize('change',[None,'scope','pid','raw-size'])
def test_parent_progress_is_exact_scoped_sealed_export_observation_only(world,change):
    selection,scope=claimed(world)
    shared={'run_uuid':selection['run_uuid'],'profile_sha256':selection['profile_sha256'],'child_scope_sha256':scope,
        'child_pid':123,'child_start_ticks':456,'intent_sha256':'d'*64}
    control.new_file('finalizing-'+selection['claim_id']+'.json',{**shared,'started_monotonic':1},selection['root_identity'])
    progress={'schema_version':'maya-profile-export-progress-v1','stage':'sealed-export',**shared,'raw_size_bytes':12345,'export_elapsed_seconds':3.5}
    if change=='scope':progress['child_scope_sha256']='e'*64
    elif change=='pid':progress['child_pid']=124
    elif change=='raw-size':progress['raw_size_bytes']=True
    control.new_file('progress-'+selection['claim_id']+'.json',progress,selection['root_identity'])
    if change:
        with pytest.raises(MediaError):retain(world,selection,scope,result(world,selection,scope))
    else:
        retain(world,selection,scope,result(world,selection,scope));saved=json.loads((world.measure/('result-'+selection['claim_id']+'.json')).read_bytes())
        assert saved['export_progress']['value']==progress and not saved['measurement_qualified']


@pytest.mark.parametrize('scenario',['completed','retention-failure','finalizer-kill','primary-error',
    'primary-error-bad-result','primary-error-cleanup-error','primary-error-retention-error','ordinary'])
def test_real_parent_orchestration_retains_before_publication_and_preserves_errors_fence_and_ordinary(world,monkeypatch,scenario,capsys):
    spec=importlib.util.spec_from_file_location('services.workers.media.native._outcome_engine',BASE/'services/workers/media/native/maya_engine.py')
    engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine);engine.maya_profiling=control
    monkeypatch.setenv('TULSHE_MEDIA_GPU_LOCK','/shared/gpu4.lock');monkeypatch.setenv('TULSHE_MAYA_GPU_UUID',GPU)
    if scenario=='ordinary':monkeypatch.setenv(control.FLAG,'0')
    state={'fence':True,'retention_calls':0,'waited':False};primary=RuntimeError('original-parent-error-'+SECRET)
    class Process:
        pid=123
        def __init__(self,args,**kwargs):
            self.output=Path(args[args.index('--output')+1]);self.receipt=Path(args[args.index('--result')+1])
            self.returncode=None if scenario=='finalizer-kill'or scenario.startswith('primary-error')else 0
            self.stdin=SimpleNamespace(write=self.write,close=lambda:None)
        def write(self,payload):
            if scenario.startswith('primary-error'):
                if scenario=='primary-error-bad-result':private(self.receipt,SECRET.encode())
                raise primary
            if scenario=='finalizer-kill':return
            envelope=json.loads(payload);self.output.write_bytes(world.data)
            selection=envelope.get('profiling');scope=control.sha(payload)
            value=result(world,selection,scope)if selection else{'scope_sha256':scope,'adapter_digest':SOURCE,'state':'completed',
                'cuda_synchronized_before_exit':True,'metadata':deepcopy(world.metadata)}
            private(self.receipt,maya.packed(value))
        def poll(self):return self.returncode
        def wait(self,timeout):
            state['waited']=True
            if scenario=='primary-error-cleanup-error':raise RuntimeError('secondary-cleanup-error')
            return self.returncode
    monkeypatch.setattr(engine.subprocess,'Popen',Process)
    monkeypatch.setattr(engine,'_identity',lambda process:{'pid':123,'start_ticks':'456'})
    monkeypatch.setattr(engine,'_signal_owned',lambda process,*_:setattr(process,'returncode',-9))
    monkeypatch.setattr(control,'finalization_expired',lambda *_:scenario=='finalizer-kill')
    @contextmanager
    def custody(cancelled,drained):
        try:yield 777
        finally:
            drained()
            if scenario=='completed':assert len(list(world.measure.glob('result-*.json')))==1
            state['fence']=False
    monkeypatch.setattr(engine,'_device_custody',custody)
    monkeypatch.setattr(maya,'validate_audio',lambda path,**kwargs:validate_wav(path.read_bytes(),duration_seconds=3))
    if scenario in('retention-failure','ordinary','primary-error-retention-error'):
        def fail(*args,**kwargs):
            state['retention_calls']+=1
            if scenario=='ordinary':pytest.fail('ordinary must not invoke optional retention')
            raise OSError(SECRET)
        monkeypatch.setattr(control,'retain_result',fail)
    generator=engine.NativeMayaGenerator.__new__(engine.NativeMayaGenerator)
    generator.runtime_digest=IMAGE;generator.pins=world.pins;generator.wheel_sha=maya.WHEEL_SHA256
    generator.toolchain=world.toolchain;generator.lock=threading.Lock();generator.active=False
    attempts=world.root/'attempts';attempts.mkdir(mode=0o700);output=attempts/('a'*64+'.wav')
    if scenario=='finalizer-kill':
        with pytest.raises(MediaError)as error:generator.generate_job(world.body,output,cancelled=lambda:False)
        assert error.value.code=='CHILD_CUDA_DRAIN_UNCONFIRMED'
        assert error.value.details=={'child_reaped':True,'forced_exit':True,'cuda_synchronized_before_exit':False,'parent_supervision_reason':'finalization_deadline'}
        saved=json.loads(next(world.measure.glob('result-*.json')).read_bytes())
        assert saved['kind']=='parent_supervision'and saved['validated_child_result']is None and saved['forced']and not saved['cuda_drain_confirmed']
        assert saved['supervision_reason']=='finalization_deadline'and state['fence']is True
    elif scenario.startswith('primary-error'):
        with pytest.raises(RuntimeError)as error:generator.generate_job(world.body,output,cancelled=lambda:False)
        assert error.value is primary and primary.details['parent_supervision_reason']=='source-error'and state['fence']is True
        if scenario=='primary-error-retention-error':assert not list(world.measure.glob('result-*.json'))
        else:
            saved=json.loads(next(world.measure.glob('result-*.json')).read_bytes());assert saved['kind']=='parent_supervision'
            assert SECRET not in json.dumps(saved)
    else:
        value=generator.generate_job(world.body,output,cancelled=lambda:False)
        assert value['child_execution']['reaped']and value['cuda_synchronized_before_release']and output.read_bytes()==world.data
        assert state['fence']is False
        if scenario=='retention-failure':
            assert state['retention_calls']==1 and 'MAYA_PROFILE_PARENT_RESULT_RETENTION_FAILED'in capsys.readouterr().out
            assert not list(world.measure.glob('result-*.json'))
        if scenario=='ordinary':assert list(world.measure.iterdir())==[]and state['retention_calls']==0
    assert state['waited']and generator.active is False and not generator.lock.locked()
