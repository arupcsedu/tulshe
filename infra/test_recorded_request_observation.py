"""Own CPU source-produced packet fixtures only; never native evidence/authority."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib,importlib.util,io,json,os
from pathlib import Path
import pytest
from infra import performance_report as p,recorded_request_observation as o
from infra.gpu import request_kernel as producer

CLOCK='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
GPU='GPU-44444444-4444-4444-4444-444444444444'

def utc(seconds):return(datetime(2026,12,5,tzinfo=timezone.utc)+timedelta(seconds=seconds)).isoformat()

def write(path,raw):path.write_bytes(raw);path.chmod(0o600)

def fixture(root):
    """Synthetic original CPU cohort, unrelated to every real/main database."""
    root.chmod(0o700);directory=root/'cpu-original';directory.mkdir(mode=0o700)
    q={'id':'quote-cpu-original','workspace_id':'workspace-cpu-original','model_id':o.MODEL,'release_id':o.RELEASE,
       'runtime_image_digest':'sha256:'+'b'*64,'checkpoint_digest':'c'*64,'adapter_digest':'d'*64,'tokenizer_digest':'e'*64,
       'template_digest':'f'*64,'route':'native-maya-tts','capability_id':'speech-maya-bn','max_credits':60,
       'input':{'prompt':'PRIVATE_CPU_FIXTURE_NOT_MAIN'},'parameters':{'voice':'Ahana','language':'bn','duration_seconds':3,'seed':42}}
    body={'schema_version':'1.0.0','request_id':'job-cpu-original','job_id':'job-cpu-original','workspace_id':q['workspace_id'],
          **{k:q[k]for k in('model_id','release_id','runtime_image_digest','checkpoint_digest','adapter_digest','capability_id')},'prompt':q['input']['prompt'],'parameters':q['parameters']}
    policy={'schema_version':'maya-exclusive-kernel-profile-v1','approved':True,'physical_device':4,'campaign_sha256':'a'*64,
            'job_sha256':o.sha(body['job_id'].encode()),'request_sha256':o.sha(body['job_id'].encode()),'workspace_sha256':o.sha(body['workspace_id'].encode()),
            'wire_body_sha256':o.digest(body),'runtime_image_digest':q['runtime_image_digest'],'adapter_digest':q['adapter_digest'],
            'wheel_manifest_sha256':'1'*64,'toolchain_manifest_sha256':'2'*64,'assets_sha256':'3'*64,'physical_gpu_uuid':GPU,'expires_at':'2026-12-06T00:00:00Z'}
    raw={'quote':o.packed(q,False)+b'\n','wire_body':o.packed(body,False)+b'\n','policy':o.packed(policy,False)+b'\n','verification_source':b'# INERT CPU source fixture; no actual verifier/resources/approval\n'}
    claim={'wire_body_sha256':o.digest(body),'profile_sha256':o.sha(raw['policy']),'run_uuid':'11111111-2222-3333-4444-555555555555',
           'claim_id':o.digest({'campaign':policy['campaign_sha256'],'job':policy['job_sha256']}),'root_identity':[1,2,os.getuid(),0o700]}
    selection={**claim,'wire_body':body};envelope={'body':{**body,**{k:q[k]for k in('checkpoint_digest','tokenizer_digest','template_digest')},
        'asset_approval_digest':policy['assets_sha256'],'wheel_manifest_sha256':policy['wheel_manifest_sha256']},'gpu_uuid':GPU,'profiling':selection}
    claim['child_scope_sha256']=o.digest(envelope,False);raw['claim']=o.packed(claim,False)+b'\n'
    intent={'schema_version':'exclusive-request-recorded-kernels-v1',**{k:policy[k]for k in('campaign_sha256','job_sha256','request_sha256','workspace_sha256','wire_body_sha256','wheel_manifest_sha256','toolchain_manifest_sha256','assets_sha256')},
        'child_scope_sha256':claim['child_scope_sha256'],'runtime_image_sha256':q['runtime_image_digest'][7:],'adapter_sha256':q['adapter_digest'],'profile_sha256':claim['profile_sha256'],
        'physical_gpu_uuid':GPU,'physical_device':4,'logical_device':0,'child_run_uuid':claim['run_uuid'],'child_pid':123,'child_start_ticks':456,
        'host_clock_id':CLOCK,'exclusive_one_shot':True,'expected_child_launches':1}
    names=producer.marker_names(intent)
    events=[{'cat':'user_annotation','name':names['outer'],'ph':'X','ts':0,'dur':5000000}]
    for phase,start,duration in[('load',0,1000000),('warmup',1000000,1000000),('generation',2000000,2000000),('teardown',4000000,1000000)]:events.append({'cat':'user_annotation','name':names[phase],'ph':'X','ts':start,'dur':duration})
    events += [{'cat':'kernel','ph':'X','ts':start,'dur':duration,'args':{'device':0,'private-name':'OMITTED'}}for start,duration in[(1100000,400000),(2100000,500000),(2200000,500000)]]
    projected,measurement=producer.capture_projection(io.BytesIO(json.dumps({'traceEvents':events}).encode()),intent)
    measurement.update(profiler_drained=True,cuda_drained=True,profiled_elapsed_seconds=10.)
    raw.update(intent=o.packed(intent)+b'\n',measurement=o.packed(measurement)+b'\n',projected=projected)
    state={'run_uuid':claim['run_uuid'],'profile_sha256':claim['profile_sha256'],'wire_body_sha256':claim['wire_body_sha256'],'child_scope_sha256':claim['child_scope_sha256'],
        'child_pid':123,'child_start_ticks':456,'profiler_drained':True,'cuda_drained':True,'measurement_sha256':o.sha(raw['measurement']),'measurement_status':'CAPTURED','measurement_errors':[]}
    metadata={'asset_approval_digest':policy['assets_sha256'],'sha256':'9'*64,'size_bytes':48044,'physical_device':4,'physical_gpu_uuid':GPU}
    projection={'scope_sha256':claim['child_scope_sha256'],'adapter_digest':q['adapter_digest'],'state':'completed','cuda_synchronized_before_exit':True,'kernel_profile':state,'metadata':metadata}
    parent={'schema_version':'maya-profile-parent-outcome-v1','claim_id':claim['claim_id'],'claim_sha256':o.sha(raw['claim']),'run_uuid':claim['run_uuid'],
        'profile_sha256':claim['profile_sha256'],'wire_body_sha256':claim['wire_body_sha256'],'child_scope_sha256':claim['child_scope_sha256'],'adapter_digest':q['adapter_digest'],
        'kind':'validated_child_result','child_identity':{'pid':123,'start_ticks':'456'},'reaped':True,'forced':False,'supervision_reason':None,'original_child_result_sha256':'8'*64,
        'validated_child_result':projection,'projection_sha256':o.digest(projection,False),'artifact':{'sha256':metadata['sha256'],'size_bytes':metadata['size_bytes']},'cuda_drain_confirmed':True,
        'export_progress':None,'raw_child_bytes_retained':False,'independent_raw_reconstruction_verified':False,'measurement_qualified':False,'production_qualified':False}
    raw['parent_result']=o.packed(parent,False)+b'\n'
    measured={**o.intervals(projected,intent),'measurement_status':'CAPTURED','measurement_passed':True,'independent_phase_union_recomputed':True,
        'measurement_sha256':o.sha(raw['measurement']),'projected_sha256':o.sha(projected),'intent_sha256':o.digest(intent),'child_scope_sha256':claim['child_scope_sha256']}
    report={'schema_version':'maya-retained-native-verification-v1','passed':True,'artifact_passed':True,'phase':'profile','physical_device':4,'measurement_qualified':True,
        'source_head':'4'*40,'verifier_sha256':o.sha(raw['verification_source']),'human_quality_qualified':False,'actual_cost_qualified':False,'lossless_capture_verified':False,'main_database_touched':False,
        'model_posts':0,'sql_mutations':0,'docker_mutations':0,'job_sha256':o.sha(body['job_id'].encode()),'quote_sha256':o.sha(q['id'].encode()),'runtime_image':q['runtime_image_digest'],'source_digest':q['adapter_digest'],
        'original_native_attempts':1,'closed_execution_leases':1,'charged_credits':60,'released_credits':0,'native_ascii_body_sha256':o.digest(body),'original_child_result_sha256':parent['original_child_result_sha256'],'wav_sha256':metadata['sha256'],
        'parent_result':{'parent_result_sha256':o.sha(raw['parent_result']),'projection_sha256':parent['projection_sha256'],'child_scope_sha256':claim['child_scope_sha256'],'original_child_result_sha256':parent['original_child_result_sha256']},'measurement':measured}
    raw['verification']=o.packed(report)+b'\n'
    case={'case_id':'cpu-original','cohort':'cpu-exclusive-fixture','mode':'speech','offered_at':0.,'submitted_at':1.,'first_output_at':5.,'finished_at':10.,'first_output_kind':'asset_ready','admission':'accepted','outcome':'completed','quote_posts':1,'job_posts':1,'job_id':body['job_id'],
        'pins_sha256':p.quote_pins_sha256(q),'model_id':q['model_id'],'release_id':q['release_id'],'runtime_image_digest':q['runtime_image_digest'],'checkpoint_digest':q['checkpoint_digest'],
        'canonical':{'state':'completed','charge_state':'settled','max_credits':60,'charged_credits':60,'released_credits':0},'usage':None,'mechanical_valid':True,'targets':{'ttft_seconds':None,'end_to_end_seconds':20}}
    leases=[{'id':'lease-cpu-original','job_id':body['job_id'],'claim_ordinal':1,'physical_device':4,'placement_status':'known','pins_sha256':case['pins_sha256'],'interval_start':utc(0),'interval_end':utc(10),'closed':True,'clock_anomaly':False,'close_reason':'completed'}]
    value={'schema_version':'1.1.0','campaign_id':'cpu-original-fixture','source_head':'4'*40,'clock_id':CLOCK,'started_monotonic':0.,'finished_monotonic':20.,'cases':[case],'execution_leases':leases,'hardware':[],'kernel_traces':[],'economic_evidence':None,'recorded_request_observations':[]}
    item={'case_id':case['case_id'],'packet_directory':directory.name,'manifest_sha256':None,'verification_sha256':None,'verification_source_sha256':o.sha(raw['verification_source'])}
    def publish():
        for key,data in raw.items():write(directory/o.FILES[key],data)
        manifest=o.packed({'schema_version':o.SCHEMA,'files':{k:o.sha(v)for k,v in raw.items()}})+b'\n';write(directory/'manifest.json',manifest)
        item.update(manifest_sha256=o.sha(manifest),verification_sha256=o.sha(raw['verification']))
    publish();value['recorded_request_observations']=[item]
    return value,raw,item,publish,directory


def test_source_produced_packet_recomputes_observations_without_full_gpu_or_authority(tmp_path):
    value,raw,item,publish,directory=fixture(tmp_path);report=p.summarize(value,observation_root=tmp_path);record=report['records'][0];obs=record['recorded_kernel_observation']
    assert report['schema_version']=='1.1.0'and report['recorded_request_observation_count']==1
    assert obs['recorded_kernel_union_seconds']==1. and obs['recorded_kernel_duration_sum_seconds']==1.4 and obs['kernel_events']==3
    assert obs['coverage']=='recorded_observations_only'and obs['independent_projected_intervals_recomputed']
    assert record['request_kernel_seconds']is report['native_kernel_seconds']is report['economics']['actual_fiat_usd']is None
    assert not any(obs[k]for k in('cryptographic_origin_authenticated','lossless_capture_verified','full_request_kernel_time_established','batched_request_attribution','financial_authority','human_quality_authority','external_authority','actual_operating_cost_verified','production_qualified'))
    public=json.dumps(report);assert 'PRIVATE_CPU_FIXTURE_NOT_MAIN'not in public and 'workspace-cpu-original'not in public and str(directory)not in public and GPU not in public and 'child_pid'not in public


def test_old_v1_contract_is_exactly_unchanged(tmp_path):
    value,*_=fixture(tmp_path);value.pop('recorded_request_observations');value['schema_version']='1.0.0'
    # Golden canonical bytes captured from the unchanged version1.0 reporter.
    assert hashlib.sha256(p.packed(p.summarize(value))).hexdigest()=='aa9287263419d353575b105b2ef8c59bd19e8448009e831db60527fb4ae16490'
    assert 'recorded_kernel_observation'not in p.summarize(value)['records'][0]


def test_empty_v11_does_not_read_any_files(tmp_path,monkeypatch):
    value,*_=fixture(tmp_path);value['recorded_request_observations']=[]
    monkeypatch.setattr(o,'read_packet',lambda *_:pytest.fail('empty observations must perform no file read'))
    assert p.summarize(value)['recorded_request_observation_count']==0


@pytest.mark.parametrize('change',['source','clock','job','pins','model','device','open','second-lease','main-case','numeric-only','case-repeat','unknown-key'])
def test_foreign_or_unbound_cohorts_never_adopt_observations(tmp_path,change):
    value,raw,item,publish,directory=fixture(tmp_path)
    if change=='source':value['source_head']='5'*40
    elif change=='clock':value['clock_id']='11111111-2222-3333-4444-555555555555'
    elif change in{'job','main-case'}:value['cases'][0]['job_id']='main-alice-job'
    elif change=='pins':value['cases'][0]['pins_sha256']='a'*64
    elif change=='model':value['cases'][0]['model_id']='Qwen/Qwen3.5-9B'
    elif change=='device':value['execution_leases'][0]['physical_device']=0
    elif change=='open':value['execution_leases'][0].update(closed=False,close_reason=None)
    elif change=='second-lease':other=deepcopy(value['execution_leases'][0]);other.update(id='second',claim_ordinal=2);value['execution_leases'].append(other)
    elif change=='numeric-only':value['recorded_request_observations']=[{'case_id':'cpu-original','recorded_kernel_union_seconds':1.0}]
    elif change=='case-repeat':value['recorded_request_observations'].append(deepcopy(item))
    else:item['unexpected']='private'
    with pytest.raises(p.ReportError):p.summarize(value,observation_root=tmp_path)


@pytest.mark.parametrize('key,field,new',[
    ('verification','passed',False),('verification','artifact_passed',False),('verification','phase','ordinary'),('verification','main_database_touched',True),
    ('verification','verifier_sha256','0'*64),('verification','native_ascii_body_sha256','0'*64),
    ('parent_result','forced',True),('parent_result','kind','parent_supervision'),('parent_result','cuda_drain_confirmed',False),
    ('claim','root_identity',[99,99,99,0o700]),('policy','assets_sha256','0'*64),('intent','expected_child_launches',2),('intent','logical_device',1),
    ('measurement','lossless_capture_verified',True),('measurement','actual_operating_cost_verified',True),('measurement','coverage','full'),
    ('measurement','recorded_kernel_union_seconds',999.)])
def test_even_rehashed_manifest_cannot_replace_independent_packet_joins(tmp_path,key,field,new):
    value,raw,item,publish,directory=fixture(tmp_path);data=o.strict(raw[key]);data[field]=new;raw[key]=o.packed(data)+b'\n';publish()
    with pytest.raises(p.ReportError):p.summarize(value,observation_root=tmp_path)


@pytest.mark.parametrize('change',['root','packet','leaf','hardlink','unknown-file','wrong-manifest','wrong-file','missing-root','traversal','changed-source','unknown-sibling'])
def test_private_packet_custody_and_fixed_namespace(tmp_path,change):
    value,raw,item,publish,directory=fixture(tmp_path);root=tmp_path
    if change=='root':other=tmp_path.parent/(tmp_path.name+'-alias');other.symlink_to(tmp_path,target_is_directory=True);root=other
    elif change=='packet':directory.rename(tmp_path/'held-original');directory.symlink_to(tmp_path/'held-original',target_is_directory=True)
    elif change=='leaf':(directory/'quote.json').unlink();(directory/'quote.json').symlink_to(tmp_path/'outside')
    elif change=='hardlink':os.link(directory/'quote.json',tmp_path/'hardlink')
    elif change=='unknown-file':write(directory/'unreviewed.json',b'{}')
    elif change=='wrong-manifest':item['manifest_sha256']='0'*64
    elif change=='wrong-file':write(directory/'quote.json',b'{}')
    elif change=='missing-root':root=None
    elif change=='traversal':item['packet_directory']='../escape'
    elif change=='changed-source':write(directory/'verification.py',b'# changed')
    else:item['packet_directory']='other-owned-packet'
    with pytest.raises(p.ReportError):p.summarize(value,observation_root=root)


@pytest.mark.parametrize('change',['duplicate-marker','wrong-device','outside','cross-phase','zero-kernel','missing-warmup','extra-event-fields','nan','negative','trailing'])
def test_independent_intervals_reject_invalid_projected_capture(tmp_path,change):
    value,raw,item,publish,directory=fixture(tmp_path);intent=o.strict(raw['intent']);data=o.strict(raw['projected'])
    if change=='duplicate-marker':data['traceEvents'].append(deepcopy(data['traceEvents'][0]))
    elif change=='wrong-device':data['traceEvents'][-1]['args']['device']=4
    elif change=='outside':data['traceEvents'][-1]['ts']=5000001
    elif change=='cross-phase':data['traceEvents'][-1].update(ts=1900000,dur=200000)
    elif change=='zero-kernel':data['traceEvents'][-1]['dur']=0
    elif change=='missing-warmup':data['traceEvents']=[e for e in data['traceEvents']if not(e.get('cat')=='kernel'and e['ts']==1100000)]
    elif change=='extra-event-fields':data['traceEvents'][-1]['name']='PRIVATE'
    elif change=='nan':data['traceEvents'][-1]['dur']=float('nan')
    elif change=='negative':data['traceEvents'][-1]['ts']=-1
    elif change=='trailing':
        with pytest.raises(o.ObservationError):o.intervals(raw['projected']+b'{}',intent)
        return
    with pytest.raises(o.ObservationError):o.intervals(json.dumps(data).encode(),intent)


@pytest.mark.parametrize('change',['leaf-replace-same-bytes','root-replace','packet-replace','new-entry-after-read','manifest-replace'])
def test_read_snapshot_rejects_replacement_and_preserves_unknown_bytes(tmp_path,monkeypatch,change):
    value,raw,item,publish,directory=fixture(tmp_path);original=o._read;once=False
    def read(fd,name,maximum):
        nonlocal once
        result=original(fd,name,maximum)
        if name=='quote.json'and not once:
            once=True
            if change=='leaf-replace-same-bytes':
                (directory/'quote.json').rename(directory/'held-quote');write(directory/'quote.json',result)
            elif change=='root-replace':
                tmp_path.rename(tmp_path.parent/(tmp_path.name+'-original'));tmp_path.mkdir(mode=0o700);write(tmp_path/'foreign',b'preserve')
            elif change=='packet-replace':directory.rename(tmp_path/'held-packet');directory.mkdir(mode=0o700);write(directory/'foreign',b'preserve')
            elif change=='new-entry-after-read':write(directory/'foreign',b'preserve')
            else:
                (directory/'manifest.json').rename(directory/'held-manifest');write(directory/'manifest.json',(directory/'held-manifest').read_bytes())
        return result
    monkeypatch.setattr(o,'_read',read)
    with pytest.raises(p.ReportError):p.summarize(value,observation_root=tmp_path)
    for path in tmp_path.rglob('foreign'):assert path.read_bytes()==b'preserve'


def test_recorded_observations_do_not_enter_declared_rate_math(tmp_path):
    value,*_=fixture(tmp_path);value['economic_evidence']={'declared_rate':{'kind':'planning_tariff','currency':'USD','hourly_usd':'3.60','source_sha256':'f'*64},'electricity_rate':None,'hardware_invoice':None,'allocation_evidence_sha256':None}
    with_obs=p.summarize(value,observation_root=tmp_path);value['recorded_request_observations']=[];without_obs=p.summarize(value)
    assert with_obs['economics']==without_obs['economics']and with_obs['economics']['actual_fiat_usd']is None
    assert with_obs['records'][0]['request_kernel_seconds']is with_obs['native_kernel_seconds']is None
