"""Offline integrity joins for one observed exclusive Maya request.

No HTTP, DB, hardware, model, subprocess or application mutation is available.
Root-supplied hashes/source bytes are integrity bookkeeping, not signatures,
financial authority, human review, full GPU attribution or production approval.
"""
from __future__ import annotations
from decimal import Decimal
import hashlib,json,math,os,re,stat,uuid
from pathlib import Path

SCHEMA='recorded-request-observation-packet-v1'
MODEL='maya-research/maya2-native'
RELEASE='maya2-bn-87a83efd-c6b37686-v1'
FILES={'verification':'verification.json','verification_source':'verification.py','quote':'quote.json','wire_body':'wire-body.json',
       'parent_result':'parent-result.json','claim':'claim.json','policy':'policy.json','intent':'intent.json',
       'measurement':'measurement.json','projected':'projected.json'}
PHASES=('load','warmup','generation','teardown')
HASHES=('campaign_sha256','job_sha256','request_sha256','workspace_sha256','wire_body_sha256','child_scope_sha256',
        'runtime_image_sha256','adapter_sha256','wheel_manifest_sha256','toolchain_manifest_sha256','assets_sha256','profile_sha256')
PROJECTION_POLICY='Only exact declared request/phase markers and kernel cat/ph/ts/dur/device JSON tokens; names/other args/shapes/stacks/CPU operators/root metadata omitted.'

class ObservationError(ValueError):pass

def need(value,code):
    if not value:raise ObservationError(code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def checksum(value):return type(value)is str and re.fullmatch('[a-f0-9]{64}',value)is not None
def packed(value,ascii=True):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=ascii,allow_nan=False).encode()
def digest(value,ascii=True):return sha(packed(value,ascii))
def strict(raw,*,decimals=False):
    def pairs(rows):
        value={}
        for k,v in rows:need(k not in value,'OBSERVATION_DUPLICATE_JSON_KEY');value[k]=v
        return value
    try:return json.loads(raw,object_pairs_hook=pairs,parse_float=Decimal if decimals else float,
        parse_constant=lambda _:(_ for _ in()).throw(ObservationError('OBSERVATION_NONFINITE_JSON')))
    except(UnicodeError,ValueError,RecursionError):raise ObservationError('OBSERVATION_INVALID_JSON')from None

def _identity(s):return(s.st_dev,s.st_ino,s.st_uid,stat.S_IMODE(s.st_mode))
def _file_identity(s):return tuple(getattr(s,k)for k in('st_dev','st_ino','st_uid','st_nlink','st_mode','st_size','st_mtime_ns','st_ctime_ns'))
def _private_dir(path):
    path=Path(path);need(path.is_absolute()and path.resolve()==path,'OBSERVATION_CANONICAL_ROOT')
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        value=os.fstat(fd);need(stat.S_ISDIR(value.st_mode)and value.st_uid==os.getuid()and stat.S_IMODE(value.st_mode)==0o700,'OBSERVATION_PRIVATE_ROOT')
        need(_identity(value)==_identity(path.lstat()),'OBSERVATION_ROOT_CHANGED');return fd,_identity(value)
    except BaseException:os.close(fd);raise

def _guard(path,fd,identity):
    need(Path(path).resolve()==Path(path)and _identity(os.fstat(fd))==identity==_identity(Path(path).lstat()),'OBSERVATION_ROOT_CHANGED')

def _read(fd,name,maximum):
    file=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    with os.fdopen(file,'rb')as stream:
        before=os.fstat(stream.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
            and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=maximum,'OBSERVATION_PRIVATE_FILE')
        raw=stream.read(maximum+1);after=os.fstat(stream.fileno());linked=os.stat(name,dir_fd=fd,follow_symlinks=False)
        fields=('st_dev','st_ino','st_uid','st_nlink','st_mode','st_size','st_mtime_ns','st_ctime_ns')
        need(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)==tuple(getattr(linked,k)for k in fields)
            and len(raw)==before.st_size,'OBSERVATION_FILE_CHANGED');return raw

def read_packet(root,item):
    """Only a fixed ten-file packet in a direct private child may be opened."""
    need(type(item)is dict and set(item)=={'case_id','packet_directory','manifest_sha256','verification_sha256','verification_source_sha256'}
        and type(item['packet_directory'])is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',item['packet_directory'])
        and all(checksum(item[k])for k in('manifest_sha256','verification_sha256','verification_source_sha256')),'OBSERVATION_ITEM')
    root=Path(root);parent,identity=_private_dir(root);directory=None
    try:
        _guard(root,parent,identity);directory=os.open(item['packet_directory'],os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
        path=root/item['packet_directory'];current=os.fstat(directory);seal=_identity(current)
        need(current.st_uid==os.getuid()and stat.S_IMODE(current.st_mode)==0o700,'OBSERVATION_PRIVATE_PACKET');_guard(path,directory,seal)
        manifest_seal=_file_identity(os.stat('manifest.json',dir_fd=directory,follow_symlinks=False));manifest_raw=_read(directory,'manifest.json',65536);need(_file_identity(os.stat('manifest.json',dir_fd=directory,follow_symlinks=False))==manifest_seal,'OBSERVATION_PACKET_CHANGED');need(sha(manifest_raw)==item['manifest_sha256'],'OBSERVATION_MANIFEST_SHA');manifest=strict(manifest_raw)
        need(type(manifest)is dict and set(manifest)=={'schema_version','files'}and manifest['schema_version']==SCHEMA
            and type(manifest['files'])is dict and set(manifest['files'])==set(FILES)
            and all(checksum(v)for v in manifest['files'].values()),'OBSERVATION_MANIFEST')
        need(set(os.listdir(directory))=={'manifest.json',*FILES.values()},'OBSERVATION_CLOSED_PACKET')
        raw={};seals={}
        for key,name in FILES.items():
            _guard(root,parent,identity);_guard(path,directory,seal)
            seals[key]=_file_identity(os.stat(name,dir_fd=directory,follow_symlinks=False))
            raw[key]=_read(directory,name,64*1024**2 if key=='projected'else 1024*1024)
            need(_file_identity(os.stat(name,dir_fd=directory,follow_symlinks=False))==seals[key],'OBSERVATION_PACKET_CHANGED')
            need(sha(raw[key])==manifest['files'][key],'OBSERVATION_FILE_SHA')
        need(manifest['files']['verification']==item['verification_sha256']and manifest['files']['verification_source']==item['verification_source_sha256'],'OBSERVATION_EXPECTED_VERIFICATION')
        _guard(root,parent,identity);_guard(path,directory,seal)
        need(set(os.listdir(directory))=={'manifest.json',*FILES.values()}and _read(directory,'manifest.json',65536)==manifest_raw,'OBSERVATION_PACKET_CHANGED')
        for key,name in FILES.items():
            need(_file_identity(os.stat(name,dir_fd=directory,follow_symlinks=False))==seals[key]and _read(directory,name,64*1024**2 if key=='projected'else 1024*1024)==raw[key]and _file_identity(os.stat(name,dir_fd=directory,follow_symlinks=False))==seals[key],'OBSERVATION_PACKET_CHANGED')
        _guard(root,parent,identity);_guard(path,directory,seal)
        need(set(os.listdir(directory))=={'manifest.json',*FILES.values()}and _file_identity(os.stat('manifest.json',dir_fd=directory,follow_symlinks=False))==manifest_seal and _read(directory,'manifest.json',65536)==manifest_raw,'OBSERVATION_PACKET_CHANGED')
        _guard(root,parent,identity);_guard(path,directory,seal)
        need(_file_identity(os.stat('manifest.json',dir_fd=directory,follow_symlinks=False))==manifest_seal,'OBSERVATION_PACKET_CHANGED')
        return raw
    except OSError:raise ObservationError('OBSERVATION_FILE_UNAVAILABLE')from None
    finally:
        if directory is not None:os.close(directory)
        os.close(parent)


def intervals(raw,intent):
    """Independent Decimal interval/phase union; no producer summarizer import."""
    value=strict(raw,decimals=True);need(type(value)is dict and set(value)=={'traceEvents'}and type(value['traceEvents'])is list
        and 0<len(value['traceEvents'])<=500000,'OBSERVATION_PROJECTED_EVENTS')
    outer='tulshe.request.'+digest(intent);names={p:outer+'.phase.'+p for p in PHASES};markers={};kernels=[]
    def span(event):
        a,b=event['ts'],event['dur'];need(type(a)in(int,Decimal)and type(b)in(int,Decimal)and Decimal(a).is_finite()and Decimal(b).is_finite()
            and 0<=a<=Decimal('1e18')and 0<=b<=Decimal('1e18')and event['ph']=='X','OBSERVATION_INTERVAL');return Decimal(a),Decimal(a)+Decimal(b)
    for event in value['traceEvents']:
        need(type(event)is dict,'OBSERVATION_EVENT')
        if event.get('cat')=='kernel':
            need(set(event)=={'cat','ph','ts','dur','args'}and type(event['args'])is dict and set(event['args'])=={'device'}
                and type(event['args']['device'])is int and event['args']['device']==0,'OBSERVATION_KERNEL_DEVICE')
            start,end=span(event);need(end>start,'OBSERVATION_EMPTY_KERNEL');kernels.append((start,end))
        else:
            need(set(event)=={'cat','name','ph','ts','dur'}and event['cat']=='user_annotation'and event['name']in[outer,*names.values()]
                and event['name']not in markers,'OBSERVATION_PHASE_MARKER');markers[event['name']]=span(event)
    need(set(markers)=={outer,*names.values()},'OBSERVATION_COMPLETE_PHASES');begin,finish=markers[outer]
    need(0<finish-begin<=900000000,'OBSERVATION_REQUEST_BUDGET');previous=begin;phases={p:[]for p in PHASES}
    for p,name in names.items():
        start,end=markers[name];need(previous<=start<=end<=finish,'OBSERVATION_PHASE_ORDER');previous=end
    for start,end in kernels:
        need(begin<=start<end<=finish,'OBSERVATION_KERNEL_OUTSIDE_REQUEST');matches=[p for p,name in names.items()if markers[name][0]<=start<end<=markers[name][1]]
        need(len(matches)==1,'OBSERVATION_KERNEL_CROSSES_PHASE');phases[matches[0]].append(((start-begin)/1000000,(end-begin)/1000000))
    need(phases['warmup']and phases['generation'],'OBSERVATION_WARMUP_GENERATION_REQUIRED')
    def metrics(rows):
        total=Decimal(0);edge=None
        for a,b in sorted(rows):
            if edge is None:current=[a,b];edge=b
            elif a>edge:total+=current[1]-current[0];current=[a,b];edge=b
            else:current[1]=max(current[1],b);edge=current[1]
        if edge is not None:total+=current[1]-current[0]
        return {'kernel_events':len(rows),'recorded_kernel_union_seconds':float(total),
            'recorded_kernel_duration_sum_seconds':float(sum((b-a for a,b in rows),Decimal(0)))}
    allrows=[r for rows in phases.values()for r in rows]
    return {**metrics(allrows),'phases':{p:metrics(rows)for p,rows in phases.items()},'measured_span_seconds':float((finish-begin)/1000000),'selected_event_count':len(value['traceEvents'])}


def verify_packet(raw,case,campaign,leases,quote_pins):
    values={key:strict(value)for key,value in raw.items()if key not in{'projected','verification_source'}}
    v,q,body,parent,claim,policy,intent,measurement=(values[k]for k in('verification','quote','wire_body','parent_result','claim','policy','intent','measurement'))
    need(type(v)is dict and v.get('schema_version')=='maya-retained-native-verification-v1'and v.get('passed')is True and v.get('artifact_passed')is True
        and v.get('phase')=='profile'and v.get('physical_device')==4 and v.get('measurement_qualified')is True
        and v.get('source_head')==campaign['source_head']and v.get('verifier_sha256')==sha(raw['verification_source'])
        and all(v.get(k)is False for k in('human_quality_qualified','actual_cost_qualified','lossless_capture_verified','main_database_touched'))
        and all(type(v.get(k))is int and v[k]==0 for k in('model_posts','sql_mutations','docker_mutations')),'OBSERVATION_INDEPENDENT_VERIFICATION')
    need(case['admission']=='accepted'and case['outcome']=='completed'and case['mode']=='speech'and case['model_id']==MODEL and case['release_id']==RELEASE
        and v.get('job_sha256')==sha(case['job_id'].encode())and v.get('quote_sha256')==sha(q['id'].encode())and quote_pins(q)==case['pins_sha256']
        and all(q.get(k)==case[k]for k in('model_id','release_id','runtime_image_digest','checkpoint_digest'))
        and q.get('route')=='native-maya-tts'and q.get('capability_id')=='speech-maya-bn'
        and v.get('runtime_image')==q['runtime_image_digest']and checksum(v.get('source_digest')),'OBSERVATION_ORIGINAL_COHORT_JOB')
    need(type(v.get('original_native_attempts'))is int and type(v.get('closed_execution_leases'))is int and v['original_native_attempts']==v['closed_execution_leases']==1 and len(leases)==1 and leases[0]['claim_ordinal']==1
        and leases[0]['closed']is True and leases[0]['close_reason']=='completed'and leases[0]['placement_status']=='known'
        and leases[0]['physical_device']==4 and leases[0]['clock_anomaly']is False and leases[0]['pins_sha256']==case['pins_sha256'],'OBSERVATION_ORIGINAL_GPU4_LEASE')
    canonical=case['canonical'];need(canonical['state']=='completed'and canonical['charge_state']=='settled'
        and canonical['charged_credits']==v.get('charged_credits')==q['max_credits']and canonical['released_credits']==v.get('released_credits')==0,'OBSERVATION_SAVED_CANONICAL_JOIN')
    need(body.get('job_id')==body.get('request_id')==case['job_id']and body.get('workspace_id')==q.get('workspace_id')
        and body.get('prompt')==q['input']['prompt']and body.get('parameters')==q['parameters']
        and all(body.get(k)==q.get(k)for k in('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','capability_id'))
        and digest(body)==v.get('native_ascii_body_sha256'),'OBSERVATION_ORIGINAL_WIRE_BODY')
    need(policy.get('schema_version')=='maya-exclusive-kernel-profile-v1'and policy.get('approved')is True and type(policy.get('physical_device'))is int and policy['physical_device']==4,'OBSERVATION_ORIGINAL_ENGINEERING_POLICY')
    source=v['source_digest'];need(body['adapter_digest']==source and claim['wire_body_sha256']==policy['wire_body_sha256']==digest(body)
        and claim['profile_sha256']==sha(raw['policy'])and policy['adapter_digest']==source and policy['runtime_image_digest']==case['runtime_image_digest']
        and policy['job_sha256']==policy['request_sha256']==sha(case['job_id'].encode())and policy['workspace_sha256']==sha(body['workspace_id'].encode())
        and claim['claim_id']==digest({'campaign':policy['campaign_sha256'],'job':policy['job_sha256']}),'OBSERVATION_POLICY_CLAIM')
    need(type(intent)is dict and set(intent)==set(HASHES)|{'schema_version','physical_gpu_uuid','physical_device','logical_device','child_run_uuid','child_pid','child_start_ticks','host_clock_id','exclusive_one_shot','expected_child_launches'}
        and intent['schema_version']=='exclusive-request-recorded-kernels-v1'and all(checksum(intent[k])for k in HASHES)
        and type(intent['physical_device'])is int and intent['physical_device']==4 and type(intent['logical_device'])is int and intent['logical_device']==0
        and intent['exclusive_one_shot']is True and type(intent['expected_child_launches'])is int and intent['expected_child_launches']==1
        and type(intent['child_pid'])is int and intent['child_pid']>0 and type(intent['child_start_ticks'])is int and intent['child_start_ticks']>0
        and intent['host_clock_id']==campaign['clock_id'],'OBSERVATION_EXCLUSIVE_INTENT')
    try:
        need(str(uuid.UUID(intent['host_clock_id']))==intent['host_clock_id']and str(uuid.UUID(intent['child_run_uuid']))==intent['child_run_uuid']
            and 'GPU-'+str(uuid.UUID(intent['physical_gpu_uuid'][4:]))==intent['physical_gpu_uuid'],'OBSERVATION_INTENT_IDENTITIES')
    except(ValueError,TypeError,AttributeError):raise ObservationError('OBSERVATION_INTENT_IDENTITIES')from None
    expected={**{k:policy[k]for k in('campaign_sha256','job_sha256','request_sha256','workspace_sha256','wire_body_sha256','wheel_manifest_sha256','toolchain_manifest_sha256','assets_sha256')},
        'child_scope_sha256':claim['child_scope_sha256'],'runtime_image_sha256':case['runtime_image_digest'][7:],'adapter_sha256':source,
        'profile_sha256':sha(raw['policy']),'physical_gpu_uuid':policy['physical_gpu_uuid'],'child_run_uuid':claim['run_uuid']}
    need(all(intent[k]==value for k,value in expected.items()),'OBSERVATION_ORIGINAL_INTENT_BINDING')
    child=parent.get('child_identity');projection=parent.get('validated_child_result');proof=v.get('parent_result',{});measured=v.get('measurement',{})
    need(parent.get('schema_version')=='maya-profile-parent-outcome-v1'and parent.get('kind')=='validated_child_result'
        and parent.get('reaped')is True and parent.get('forced')is False and parent.get('cuda_drain_confirmed')is True
        and parent.get('claim_sha256')==sha(raw['claim'])and parent.get('profile_sha256')==sha(raw['policy'])and parent.get('claim_id')==claim['claim_id']
        and parent.get('run_uuid')==claim['run_uuid']and parent.get('child_scope_sha256')==claim['child_scope_sha256']
        and parent.get('projection_sha256')==digest(projection,False)and parent.get('original_child_result_sha256')==v.get('original_child_result_sha256')
        and checksum(parent.get('original_child_result_sha256'))and proof.get('parent_result_sha256')==sha(raw['parent_result'])
        and all(parent.get(k)is False for k in('raw_child_bytes_retained','independent_raw_reconstruction_verified','measurement_qualified','production_qualified'))
        and type(child)is dict and child=={'pid':intent['child_pid'],'start_ticks':str(intent['child_start_ticks'])}
        and type(projection)is dict and projection.get('state')=='completed'and projection.get('adapter_digest')==source
        and projection.get('scope_sha256')==claim['child_scope_sha256']and projection.get('cuda_synchronized_before_exit')is True,'OBSERVATION_VALIDATED_PARENT')
    metadata=projection.get('metadata',{})
    need(parent.get('adapter_digest')==source and parent.get('wire_body_sha256')==digest(body)
        and proof.get('projection_sha256')==parent['projection_sha256']and proof.get('child_scope_sha256')==claim['child_scope_sha256']
        and proof.get('original_child_result_sha256')==parent['original_child_result_sha256'],'OBSERVATION_PARENT_PROOF_BINDING')
    selection={k:v for k,v in claim.items()if k!='child_scope_sha256'};selection['wire_body']=body
    envelope={'body':{**body,**{k:q[k]for k in('checkpoint_digest','tokenizer_digest','template_digest')},
        'asset_approval_digest':metadata.get('asset_approval_digest'),'wheel_manifest_sha256':policy['wheel_manifest_sha256']},
        'gpu_uuid':intent['physical_gpu_uuid'],'profiling':selection}
    need(metadata.get('asset_approval_digest')==policy['assets_sha256']and digest(envelope,False)==claim['child_scope_sha256'],'OBSERVATION_EXACT_UTF8_CHILD_ENVELOPE')
    kernel=projection.get('kernel_profile',{})

    need(kernel.get('measurement_status')=='CAPTURED'and kernel.get('measurement_errors')==[]and kernel.get('measurement_sha256')==sha(raw['measurement'])
        and kernel.get('profiler_drained')is kernel.get('cuda_drained')is True and kernel.get('child_pid')==intent['child_pid']
        and kernel.get('child_start_ticks')==intent['child_start_ticks']and kernel.get('run_uuid')==claim['run_uuid']
        and metadata.get('sha256')==v.get('wav_sha256')and parent.get('artifact')=={'sha256':metadata.get('sha256'),'size_bytes':metadata.get('size_bytes')}
        and metadata.get('physical_device')==4 and metadata.get('physical_gpu_uuid')==intent['physical_gpu_uuid'],'OBSERVATION_CHILD_WAV_AND_MEASUREMENT')
    need(measured.get('measurement_status')=='CAPTURED'and measured.get('measurement_passed')is True
        and measured.get('independent_phase_union_recomputed')is True and measured.get('measurement_sha256')==sha(raw['measurement'])
        and measured.get('projected_sha256')==sha(raw['projected'])and measured.get('intent_sha256')==digest(intent)
        and measured.get('child_scope_sha256')==claim['child_scope_sha256'],'OBSERVATION_VERIFIED_PROJECTED_CAPTURE')
    need(measurement.get('schema_version')==intent['schema_version']and measurement.get('intent_sha256')==digest(intent)
        and measurement.get('projected_sha256')==sha(raw['projected'])and measurement.get('projected_size_bytes')==len(raw['projected'])
        and measurement.get('profiler_drained')is measurement.get('cuda_drained')is True and measurement.get('full_source_scanned')is True
        and measurement.get('projection_policy')==PROJECTION_POLICY and measurement.get('coverage')=='recorded_observations_only'
        and all(measurement.get(k)is False for k in('projected_is_raw_trace','raw_trace_persisted','lossless_capture_verified','cuda_graph_replay_coverage_independently_verified',
            'independent_web_and_child_custody_verified','batched_request_attribution','actual_operating_cost_verified','production_qualified')),'OBSERVATION_RECORDED_ONLY_LIMITS')
    need(type(measurement.get('raw_size_bytes'))is int and 0<measurement['raw_size_bytes']<=512*1024**2 and checksum(measurement.get('raw_sha256'))
        and type(measurement.get('source_event_count'))is int and type(measurement.get('selected_event_count'))is int
        and 0<measurement['selected_event_count']<=measurement['source_event_count']<=2000000
        and type(measurement.get('profiled_elapsed_seconds'))in(int,float)and math.isfinite(measurement['profiled_elapsed_seconds'])and 0<=measurement['profiled_elapsed_seconds']<=900,'OBSERVATION_SOURCE_BOUNDS')
    actual=intervals(raw['projected'],intent);need(all(measurement.get(k)==value and measured.get(k)==value for k,value in actual.items()),'OBSERVATION_INDEPENDENT_INTERVALS')
    return {'coverage':'recorded_observations_only','physical_device':4,'logical_cuda_device':0,**actual,
        'verification_report_sha256':sha(raw['verification']),'verification_source_sha256':sha(raw['verification_source']),
        'parent_result_sha256':sha(raw['parent_result']),'intent_sha256':digest(intent),'measurement_sha256':sha(raw['measurement']),'projected_sha256':sha(raw['projected']),
        'packet_integrity_checked':True,'independent_projected_intervals_recomputed':True,'cryptographic_origin_authenticated':False,
        'lossless_capture_verified':False,'full_request_kernel_time_established':False,'batched_request_attribution':False,
        'financial_authority':False,'human_quality_authority':False,'external_authority':False,'actual_operating_cost_verified':False,'production_qualified':False},(claim['claim_id'],claim['run_uuid'],sha(raw['projected']))


def collect(items,cases,campaign,leases,quote_pins,*,evidence_root=None):
    need(type(items)is list and len(items)<=128,'OBSERVATION_COUNT')
    if not items:return {}
    need(evidence_root is not None,'OBSERVATION_EXPLICIT_ROOT_REQUIRED');by_case={r['case_id']:r for r in cases};result={};seen=[set(),set(),set()]
    for item in items:
        need(type(item)is dict and item.get('case_id')in by_case and item['case_id']not in result,'OBSERVATION_CASE_BINDING')
        case=by_case[item['case_id']]
        try:raw=read_packet(evidence_root,item)
        except OSError:raise ObservationError('OBSERVATION_FILE_UNAVAILABLE')from None
        try:observation,identity=verify_packet(raw,case,campaign,[row for row in leases if row['job_id']==case['job_id']],quote_pins)
        except(KeyError,TypeError,AttributeError,OverflowError):raise ObservationError('OBSERVATION_MALFORMED_PACKET')from None
        need(all(value not in index for index,value in zip(seen,identity)),'OBSERVATION_DUPLICATE_PACKET')
        for index,value in zip(seen,identity):index.add(value)
        observation['packet_manifest_sha256']=item['manifest_sha256']
        result[item['case_id']]=observation
    return result
