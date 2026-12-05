"""Offline join of main-web timing, logical leases and hardware evidence.

This module never dispatches requests, reads a database, probes hardware or starts
processes. Public output is a scalar whitelist. Logical reservations, sampled
GPU electricity, process-local kernel traces and externally sourced prices are
separate measurements. Customer credits never become currency or GPU seconds.
"""
from __future__ import annotations
import argparse,hashlib,json,math,os,re,secrets,stat,uuid
from collections import Counter,defaultdict
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from pathlib import Path

VERSION='1.0.0'
OBSERVATION_VERSION='1.1.0'
MAX_CASES=512
MAX_BYTES=32*1024*1024
MODES={'text','image','song','speech','effects','video','research','export'}
OUTCOMES=('completed','partial','failed','cancelled','timeout','unknown','rejected','not_started')
JOB_STATES={'queued','processing','validating','completed','partial','failed','cancelled'}
IDENT=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z')
SHA=re.compile(r'[a-f0-9]{64}\Z')
TOP={'schema_version','campaign_id','source_head','clock_id','started_monotonic','finished_monotonic','cases','execution_leases','hardware','kernel_traces','economic_evidence'}
CASE={'case_id','cohort','mode','offered_at','submitted_at','first_output_at','finished_at','admission','outcome','quote_posts','job_posts','job_id','pins_sha256','model_id','release_id','runtime_image_digest','checkpoint_digest','canonical','usage','mechanical_valid','targets'}
LEASE={'id','job_id','claim_ordinal','physical_device','placement_status','pins_sha256','interval_start','interval_end','closed','clock_anomaly','close_reason'}
PIN_FIELDS=('model_id','release_id','checkpoint_digest','runtime_image_digest','tokenizer_digest','template_digest','upstream_revision','cache_profile_digest','deployment_cell_id','text_profile_sha256','output_profile')
MODEL_PINS=('model_id','release_id','runtime_image_digest','checkpoint_digest')

class ReportError(ValueError):
    def __init__(self,code):self.code=code;super().__init__('Performance evidence rejected: '+code)
def require(value,code):
    if not value:raise ReportError(code)
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def ident(value):return isinstance(value,str)and IDENT.fullmatch(value)is not None
def model_ident(value):
    return isinstance(value,str)and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:@+\-]{0,255}',value)is not None and'//'not in value and re.match(r'[A-Za-z][A-Za-z0-9+.\-]*:',value)is None
def sha(value):return isinstance(value,str)and SHA.fullmatch(value)is not None
def finite(value,low=0,high=1e15):return type(value)in(int,float)and math.isfinite(value)and low<=value<=high
def integer(value,low=0,high=10**12):return type(value)is int and low<=value<=high
def exact(value,fields,code):require(type(value)is dict and set(value)==set(fields),code)
def clock(value):
    require(isinstance(value,str),'CLOCK_ID')
    try:require(str(uuid.UUID(value))==value,'CLOCK_ID')
    except (ValueError,AttributeError):raise ReportError('CLOCK_ID')from None
    return value
def gpu_uuid(value):
    require(isinstance(value,str)and value.startswith('GPU-'),'GPU_UUID')
    try:require('GPU-'+str(uuid.UUID(value[4:]))==value,'GPU_UUID')
    except (ValueError,AttributeError):raise ReportError('GPU_UUID')from None
    return value
def instant(value):
    require(isinstance(value,str)and len(value)<=64,'UTC_TIMESTAMP')
    try:result=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:raise ReportError('UTC_TIMESTAMP')from None
    require(result.utcoffset()is not None,'UTC_TIMESTAMP');return result.astimezone(timezone.utc)
def amount(value):
    require(isinstance(value,str)and re.fullmatch(r'(0|[1-9][0-9]{0,9})(\.[0-9]{1,8})?',value),'DECIMAL_AMOUNT')
    try:result=Decimal(value)
    except InvalidOperation:raise ReportError('DECIMAL_AMOUNT')from None
    require(result.is_finite()and result>=0,'DECIMAL_AMOUNT');return result
def money(value):return format(value.quantize(Decimal('0.00000001'),rounding=ROUND_HALF_UP),'f')
def hashed(value):return hashlib.sha256(value.encode()).hexdigest()if value is not None else None

def union(intervals):
    edge=None;total=0.0
    for begin,end in sorted(intervals):
        require(finite(begin)and finite(end)and end>=begin,'INTERVAL')
        if edge is None or begin>edge:total+=end-begin
        elif end>edge:total+=end-edge
        edge=max(edge,end)if edge is not None else end
    return total

def wilson(successes,total):
    require(integer(successes)and integer(total)and successes<=total,'DENOMINATOR')
    if not total:return {'successes':0,'total':0,'estimate':None,'lower':None,'upper':None,'confidence':0.95}
    z=1.959963984540054;p=successes/total;den=1+z*z/total;center=(p+z*z/(2*total))/den;half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/den
    return {'successes':successes,'total':total,'estimate':p,'lower':max(0,center-half),'upper':min(1,center+half),'confidence':0.95}

def quantiles(values,censored=0):
    values=sorted(values);n=len(values)
    require(all(finite(value)for value in values)and integer(censored),'TIMING_VALUES')
    result={'samples':n,'censored':censored,'method':'nearest_rank','p50':values[math.ceil(n*.5)-1]if n else None,'p95':values[math.ceil(n*.95)-1]if n else None,
        'p95_ci95':{'lower':None,'upper':None,'method':'exact_binomial_order_statistic','confidence':.95,'reason':None}}
    ci=result['p95_ci95']
    if not n or censored or n>512:
        ci['reason']='no_observations'if not n else'censored_outcomes'if censored else'method_sample_bound';return result
    probabilities=[math.comb(n,k)*.95**k*.05**(n-k)for k in range(n+1)];lower=0;upper=n+1
    for index in range(1,n+1):
        if math.fsum(probabilities[:index])<=.025:lower=index
        if upper==n+1 and math.fsum(probabilities[index:])<=.025:upper=index
    ci.update(lower=values[lower-1]if lower else None,upper=values[upper-1]if upper<=n else None)
    if not lower or upper>n:ci['reason']='sample_too_small_for_finite_two_sided_bound'
    return result

def quote_pins_sha256(quote):
    require(type(quote)is dict,'QUOTE_PINS');return digest({key:quote[key]for key in PIN_FIELDS if key in quote})

def execution_rows(snapshot,job_ids=None):
    """Project existing authenticated Staff snapshot items, omitting namespace/rates.

    The caller must collect every page of one immutable snapshot. This helper
    accepts the full snapshot or an export with items, never live SQL rows.
    """
    require(type(snapshot)is dict and type(snapshot.get('items'))is list,'LEASE_SNAPSHOT')
    require(snapshot.get('row_count')==len(snapshot['items'])and integer(snapshot['row_count'],0,10000),'LEASE_SNAPSHOT_INCOMPLETE')
    require(job_ids is None or isinstance(job_ids,(set,list,tuple))and all(ident(job)for job in job_ids),'LEASE_FILTER')
    selected=None if job_ids is None else set(job_ids);result=[]
    for row in snapshot['items']:
        require(type(row)is dict,'LEASE_SNAPSHOT')
        if selected is not None and row.get('job_id')not in selected:continue
        try:result.append({key:row[key]for key in LEASE-{'closed'}}|{'closed':row['closed_at']is not None})
        except KeyError:raise ReportError('LEASE_SNAPSHOT_FIELDS')from None
    return result

def hardware_rows(observation,physical_devices,*,source_sha256,max_sample_gap_seconds=2):
    """Project existing Observation device power, discarding PID/tree/VRAM logs.

    This projection preserves the observer's host monotonic origin; it never
    converts device utilization or process sampling into kernel activity.
    """
    require(type(observation)is dict and type(observation.get('samples'))is list and sha(source_sha256),'OBSERVATION_FIELDS')
    require(type(physical_devices)is dict and set(physical_devices)==set(observation.get('gpu_uuids',[]))and
        all(type(device)is int and device in(0,4)for device in physical_devices.values())and len(set(physical_devices.values()))==len(physical_devices),'OBSERVATION_DEVICES')
    start,end=observation.get('started_monotonic'),observation.get('finished_monotonic');require(finite(start)and finite(end)and end>start,'OBSERVATION_CLOCK');clock(observation.get('clock_id'))
    result=[]
    for device,physical in physical_devices.items():
        gpu_uuid(device);samples=[]
        for sample in observation['samples']:
            require(type(sample)is dict and finite(sample.get('elapsed_seconds'),0,end-start),'OBSERVATION_SAMPLE')
            try:watts=sample['devices'][device]['power_watts']
            except (TypeError,KeyError):raise ReportError('OBSERVATION_SAMPLE')from None
            samples.append({'at_monotonic':start+sample['elapsed_seconds'],'power_watts':watts})
        result.append({'physical_device':physical,'gpu_uuid':device,'clock_id':observation['clock_id'],'started_monotonic':start,'finished_monotonic':end,
            'source_sha256':source_sha256,'max_sample_gap_seconds':max_sample_gap_seconds,'power_samples':samples,'cumulative_energy':None})
    return result

def _case(row,start,end):
    require(type(row)is dict and CASE<=set(row)<=CASE|{'first_output_kind'},'CASE_FIELDS')
    require(ident(row['case_id'])and ident(row['cohort'])and isinstance(row['mode'],str)and row['mode']in MODES,'CASE_ID')
    require(isinstance(row['outcome'],str)and row['outcome']in OUTCOMES and isinstance(row['admission'],str)and row['admission']in{'accepted','rejected','unknown','not_offered'},'CASE_OUTCOME')
    for key in('quote_posts','job_posts'):require(integer(row[key],0,16),'POST_COUNT')
    times=[row[key]for key in('offered_at','submitted_at','first_output_at','finished_at')if row[key]is not None]
    require(all(finite(value,start,end)for value in times)and times==sorted(times),'CASE_CLOCK')
    require((row['offered_at']is None)==(row['admission']=='not_offered'),'CASE_OFFERED')
    if row['admission']=='not_offered':require(not times and row['quote_posts']==row['job_posts']==0 and row['outcome']=='not_started','NOT_OFFERED_WORK')
    require(row['first_output_at']is None or row['submitted_at']is not None,'FIRST_OUTPUT_WITHOUT_SUBMISSION')
    require(row.get('first_output_kind','unknown')in{'text_delta','visible_text','asset_ready','unknown','none'},'FIRST_OUTPUT_KIND')
    require(row['mechanical_valid']is None or type(row['mechanical_valid'])is bool,'MECHANICAL_VALID')
    exact(row['targets'],{'ttft_seconds','end_to_end_seconds'},'TARGET_FIELDS')
    require(all(value is None or finite(value,.000001,86400)for value in row['targets'].values()),'TARGET_LIMIT')
    if row['job_id']is not None:require(ident(row['job_id']),'JOB_ID')
    for key in('pins_sha256','checkpoint_digest'):require(row[key]is None or sha(row[key]),'CASE_PINS')
    require(row['runtime_image_digest']is None or isinstance(row['runtime_image_digest'],str)and re.fullmatch(r'sha256:[a-f0-9]{64}',row['runtime_image_digest']),'CASE_PINS')
    require(row['release_id']is None or ident(row['release_id']),'CASE_PINS')
    require(row['model_id']is None or model_ident(row['model_id']),'CASE_PINS')
    if row['admission']=='accepted':
        require(row['job_id']is not None and row['pins_sha256']is not None,'ACCEPTED_JOB_PINS')
        require(row['job_posts']>=1 and row['quote_posts']>=1,'ACCEPTED_WITHOUT_POST')
    else:require(row['job_id']is None and row['canonical']is None,'UNACCEPTED_JOB')
    if row['canonical']is not None:
        canonical=row['canonical'];exact(canonical,{'state','charge_state','max_credits','charged_credits','released_credits'},'CANONICAL_FIELDS')
        require(isinstance(canonical['state'],str)and canonical['state']in JOB_STATES and isinstance(canonical['charge_state'],str)and canonical['charge_state']in{'reserved','settled','released'},'CANONICAL_STATE')
        require(all(integer(canonical[key])for key in('max_credits','charged_credits','released_credits'))and
            canonical['charged_credits']+canonical['released_credits']<=canonical['max_credits'],'CANONICAL_CREDITS')
        if row['outcome']in{'completed','partial','failed','cancelled'}:require(canonical['state']==row['outcome'],'CANONICAL_OUTCOME')
        if canonical['state']in{'completed','partial','failed','cancelled'}:require(canonical['charge_state']!='reserved'and canonical['charged_credits']+canonical['released_credits']==canonical['max_credits'],'UNSETTLED_TERMINAL')
    else:require(row['outcome']not in{'completed','partial'},'COMPLETION_WITHOUT_CANONICAL')
    if row['usage']is not None:
        u=row['usage'];exact(u,{'authoritative','input_tokens','output_tokens','total_tokens'},'USAGE_FIELDS')
        require(type(u['authoritative'])is bool and all(integer(u[key])for key in('input_tokens','output_tokens','total_tokens'))and u['total_tokens']==u['input_tokens']+u['output_tokens'],'USAGE')
    return row

def _accepted_pin_coverage(cases,validated_leases):
    """Missing model pins require complete matching CPU custody, never a label.

    The caller has already validated every normalized lease. Requiring ordinals
    from1 prevents a later CPU claim from hiding a missing earlier GPU attempt.
    """
    by_job=defaultdict(list)
    for row in validated_leases:by_job[row['job_id']].append(row)
    cpu_without_complete_pins=set()
    for job,case in cases.items():
        if all(case[key]is not None for key in MODEL_PINS):continue
        rows=by_job[job]
        require(rows and all(row['placement_status']=='cpu'and row['physical_device']is None and row['closed']is True and
            row['clock_anomaly']is False and row['pins_sha256']==case['pins_sha256']for row in rows)and
            sorted(row['claim_ordinal']for row in rows)==list(range(1,len(rows)+1)),'ACCEPTED_JOB_PINS')
        cpu_without_complete_pins.add(job)
    return cpu_without_complete_pins

def _cohort(rows):
    outcomes={key:sum(row['outcome']==key for row in rows)for key in OUTCOMES};offered=[r for r in rows if r['offered_at']is not None];accepted=[r for r in rows if r['admission']=='accepted']
    completed=[r for r in accepted if r['outcome']=='completed'];observed=[r for r in offered if r['finished_at']is not None]
    text=[r for r in accepted if r['mode']=='text'];first=[r for r in text if r['first_output_at']is not None and r.get('first_output_kind')in{'text_delta','visible_text'}]
    elapsed=[r['finished_at']-r['offered_at']for r in observed];delivered=[r['finished_at']-r['offered_at']for r in completed if r['finished_at']is not None]
    good=[]
    for r in completed:
        end=r['targets']['end_to_end_seconds'];ttft=r['targets']['ttft_seconds']
        if r['mechanical_valid']is not True or end is None or r['finished_at']is None or r['finished_at']-r['offered_at']>end:continue
        if ttft is not None and(r not in first or r['first_output_at']-r['offered_at']>ttft):continue
        good.append(r)
    usage=[r['usage']for r in accepted if r['usage']is not None and r['usage']['authoritative']]
    return {'planned':len(rows),'offered':len(offered),'admitted':len(accepted),'admission_unknown':sum(r['admission']=='unknown'for r in rows),'outcomes':outcomes,
        'cpu_jobs_with_incomplete_model_pins':sum(any(r[key]is None for key in MODEL_PINS)for r in accepted),
        'quote_posts':sum(r['quote_posts']for r in rows),'job_posts':sum(r['job_posts']for r in rows),
        'completion_of_offered':wilson(len(completed),len(offered)),'completion_of_admitted':wilson(len(completed),len(accepted)),
        'mechanical_goodput_of_offered':wilson(len(good),len(offered)),
        'end_to_end_observed_seconds':quantiles(elapsed,len(offered)-len(observed)),
        'successful_delivery_seconds':quantiles(delivered,len(accepted)-len(delivered)),
        'client_first_text_seconds':quantiles([r['first_output_at']-r['offered_at']for r in first],len(text)-len(first)),
        'first_text_scope':'Client-visible text delta/DOM observation, not a token timestamp inside the model; unknown first-output kinds are excluded.',
        'authoritative_token_usage':{'requests':len(usage),'input_tokens':sum(u['input_tokens']for u in usage),'output_tokens':sum(u['output_tokens']for u in usage),'total_tokens':sum(u['total_tokens']for u in usage)},
        'held_or_active_jobs':sum(r['canonical']is not None and(r['canonical']['charge_state']=='reserved'or r['canonical']['state']in{'queued','processing','validating'})for r in rows)}

def _leases(rows,cases):
    require(type(rows)is list and len(rows)<=10000,'LEASE_ROWS');ids=set();claims=set();by_job=defaultdict(list);windows=defaultdict(list);count=Counter();summed=0.
    for row in rows:
        exact(row,LEASE,'LEASE_FIELDS');require(ident(row['id'])and row['id']not in ids,'LEASE_ID');ids.add(row['id'])
        require(row['job_id']in cases,'LEASE_OUTSIDE_COHORT');case=cases[row['job_id']]
        require(integer(row['claim_ordinal'],1,10000)and(row['job_id'],row['claim_ordinal'])not in claims,'LEASE_CLAIM');claims.add((row['job_id'],row['claim_ordinal']))
        require(row['pins_sha256']==case['pins_sha256']and sha(row['pins_sha256']),'LEASE_PIN_MISMATCH')
        require(row['placement_status']in{'known','cpu','unknown'}and(row['physical_device']in(0,4)and type(row['physical_device'])is int if row['placement_status']=='known'else row['physical_device']is None),'LEASE_PLACEMENT')
        require(type(row['closed'])is bool and type(row['clock_anomaly'])is bool,'LEASE_FLAGS')
        require(row['close_reason']in{None,'completed','partial','failed','cancelled','safety_hold','provider_deferred','expired','superseded'}and(row['close_reason']is None)==(not row['closed']),'LEASE_CLOSURE')
        start=instant(row['interval_start']);end=instant(row['interval_end']);require(end>=start,'LEASE_INTERVAL')
        by_job[row['job_id']].append(row);count['open']+=not row['closed'];count['anomalous']+=row['clock_anomaly'];count['unknown_placement']+=row['placement_status']=='unknown';count['cpu']+=row['placement_status']=='cpu'
        if row['placement_status']=='known'and not row['clock_anomaly']:
            windows[row['physical_device']].append((start,end));summed+=(end-start).total_seconds()
    missing=[job for job in cases if not by_job[job]]
    gaps=sum(sorted(r['claim_ordinal']for r in values)!=list(range(1,len(values)+1))for values in by_job.values())
    def utc_union(intervals):
        total=0;edge=None
        for begin,end in sorted(intervals):
            span=end-begin if edge is None or begin>edge else end-edge if end>edge else None
            if span is not None:total+=(span.days*86400+span.seconds)*1000000+span.microseconds
            edge=max(edge,end)if edge is not None else end
        return total/1000000
    devices={str(device):utc_union(intervals)for device,intervals in windows.items()};allocation=math.fsum(devices.values())
    return {'lease_count':len(rows),'jobs_missing_history':len(missing),'jobs_with_claim_gaps':gaps,'open_leases':count['open'],'anomalous_leases':count['anomalous'],'unknown_placement_leases':count['unknown_placement'],'cpu_leases':count['cpu'],
        'coverage_complete':not missing and not gaps and not count['open']and not count['anomalous']and not count['unknown_placement'],
        'logical_gpu_allocation_seconds':allocation,'summed_request_lease_seconds_nonadditive':summed,'overlap_deduplicated':summed>allocation+1e-8,
        'per_physical_device_seconds':devices,'native_kernel_seconds':None,
        'scope':'Union of recorded logical dispatcher lease intervals per physical device. Logical closure does not confirm CUDA release; request lease seconds overlap and cannot be added as hardware use.'}

def _hardware(row,campaign):
    exact(row,{'physical_device','gpu_uuid','clock_id','started_monotonic','finished_monotonic','source_sha256','max_sample_gap_seconds','power_samples','cumulative_energy'},'HARDWARE_FIELDS')
    require(type(row['physical_device'])is int and row['physical_device']in(0,4),'PHYSICAL_DEVICE');device=gpu_uuid(row['gpu_uuid']);clock(row['clock_id'])
    start,end=row['started_monotonic'],row['finished_monotonic'];require(finite(start)and finite(end)and end>start and sha(row['source_sha256']),'HARDWARE_WINDOW')
    gap=row['max_sample_gap_seconds'];require(finite(gap,.01,60),'SAMPLE_GAP_POLICY')
    samples=row['power_samples'];require(type(samples)is list and len(samples)<=20000,'POWER_SAMPLES');previous=None
    for sample in samples:
        exact(sample,{'at_monotonic','power_watts'},'POWER_SAMPLE');at=sample['at_monotonic'];watts=sample['power_watts']
        require(finite(at,start,end)and(previous is None or at>previous)and(watts is None or finite(watts,0,5000)),'POWER_SAMPLE');previous=at
    begin,finish=campaign['started_monotonic'],campaign['finished_monotonic'];same_clock=row['clock_id']==campaign['clock_id'];covered=0.;joules=0.;pairs=0
    if same_clock:
        for left,right in zip(samples,samples[1:]):
            a=max(begin,left['at_monotonic']);b=min(finish,right['at_monotonic']);span=right['at_monotonic']-left['at_monotonic']
            if b<=a or span>gap or left['power_watts']is None or right['power_watts']is None:continue
            slope=(right['power_watts']-left['power_watts'])/span
            watts_a=left['power_watts']+slope*(a-left['at_monotonic']);watts_b=left['power_watts']+slope*(b-left['at_monotonic'])
            joules+=(watts_a+watts_b)*.5*(b-a);covered+=b-a;pairs+=1
    full=same_clock and math.isclose(covered,finish-begin,abs_tol=1e-6,rel_tol=1e-9)
    cumulative={'status':'not_provided','observation_joules':None,'exact_campaign_window_joules':None}
    counter=row['cumulative_energy']
    if counter is not None:
        exact(counter,{'source','gpu_uuid','clock_id','started_monotonic','finished_monotonic','start_millijoules','end_millijoules'},'ENERGY_COUNTER_FIELDS')
        require(counter['source']=='nvmlDeviceGetTotalEnergyConsumption'and gpu_uuid(counter['gpu_uuid'])==device and clock(counter['clock_id'])==row['clock_id'],'ENERGY_COUNTER_IDENTITY')
        a,b=counter['started_monotonic'],counter['finished_monotonic'];require(finite(a,start,end)and finite(b,a,end)and b>a,'ENERGY_COUNTER_WINDOW')
        require(integer(counter['start_millijoules'],0,2**63-1)and integer(counter['end_millijoules'],0,2**63-1),'ENERGY_COUNTER_VALUE')
        if counter['end_millijoules']<counter['start_millijoules']:cumulative['status']='reset_or_wrap_unknown'
        else:
            value=float(Decimal(counter['end_millijoules']-counter['start_millijoules'])/1000)
            cumulative.update(status='observed_device_counter',observation_joules=value)
            if same_clock and math.isclose(a,begin,abs_tol=1e-6,rel_tol=0)and math.isclose(b,finish,abs_tol=1e-6,rel_tol=0):
                cumulative.update(status='exact_campaign_window',exact_campaign_window_joules=value)
            else:cumulative['status']='different_clock_or_partial_window'
    return {'physical_device':row['physical_device'],'device_uuid_sha256':hashed(device),'source_sha256':row['source_sha256'],'clock_matches_campaign':same_clock,
        'power_sample_count':len(samples),'covered_campaign_seconds':covered,'sampled_power_covered_joules':joules if pairs else None,'sampled_power_full_window_joules':joules if full else None,
        'sampled_power_coverage_complete':full,'nvml_cumulative_energy':cumulative,'node_energy_joules':None,
        'scope':'Device-only electrical energy. Power integration is a sampled trapezoidal estimate; NVML is a cumulative GPU counter. Neither measures node/PUE/network/storage energy or per-request electricity.'}

def _private_file(path,maximum):
    path=Path(path);info=path.lstat();require(stat.S_ISREG(info.st_mode)and not path.is_symlink()and info.st_uid==os.getuid()and not info.st_mode&0o077 and 0<info.st_size<=maximum,'PRIVATE_EVIDENCE_FILE');return path

def _kernel(item,campaign,job_ids):
    exact(item,{'receipt','trace_file','physical_devices','job_ids'},'KERNEL_FIELDS');receipt=item['receipt']
    required={'schema_version','attempt_id','outcome','gpu_uuids','clock_id','started_monotonic','finished_monotonic','window_seconds','trace_sha256','declared_exclusive_process','process_pid','kernel_gpu_seconds','kernel_duration_sum_seconds','per_device_kernel_active_seconds','kernel_events','method','scope','production_qualified'}
    require(type(receipt)is dict and required<=set(receipt)<=required|{'private_trace_file'},'KERNEL_RECEIPT_FIELDS')
    require(receipt['schema_version']==VERSION and ident(receipt['attempt_id'])and receipt['declared_exclusive_process']is True and receipt['production_qualified']is False,'KERNEL_RECEIPT')
    require(receipt['outcome']in{'success','partial','failed','cancelled'}and integer(receipt['process_pid'],1),'KERNEL_RECEIPT')
    require(finite(receipt['kernel_gpu_seconds'])and finite(receipt['kernel_duration_sum_seconds'])and integer(receipt['kernel_events'],1,500000),'KERNEL_RECEIPT_VALUES')
    clock(receipt['clock_id']);require(finite(receipt['started_monotonic'])and finite(receipt['finished_monotonic'])and receipt['finished_monotonic']>=receipt['started_monotonic'],'KERNEL_WINDOW')
    require(math.isclose(receipt['finished_monotonic']-receipt['started_monotonic'],receipt['window_seconds'],rel_tol=1e-8,abs_tol=1e-8),'KERNEL_WINDOW')
    require(type(item['job_ids'])is list and len(item['job_ids'])==len(set(item['job_ids']))and set(item['job_ids'])<=job_ids,'KERNEL_JOBS')
    devices=item['physical_devices'];require(type(devices)is dict and set(devices)==set(receipt['gpu_uuids'])and all(type(v)is int and v in(0,4)for v in devices.values())and len(set(devices.values()))==len(devices),'KERNEL_DEVICE_MAP')
    for value in devices:gpu_uuid(value)
    path=_private_file(item['trace_file'],64*1024*1024);raw=path.read_bytes();require(sha(receipt['trace_sha256'])and hashlib.sha256(raw).hexdigest()==receipt['trace_sha256'],'KERNEL_TRACE_SHA')
    from infra.gpu.attribution import summarize_kernel_trace,AttributionError
    trace=loads(raw);require(type(trace)is dict,'KERNEL_TRACE');device_map={}
    events=trace.get('traceEvents');require(type(events)is list,'KERNEL_TRACE')
    # Raw kernel device indices are mapped only when the receipt contains one
    # physical GPU, or explicit GPU UUID metadata maps every CUDA index.
    if len(devices)==1:device_map={0:next(iter(devices))}
    else:raise ReportError('MULTI_DEVICE_TRACE_MAPPING_REQUIRED')
    try:actual=summarize_kernel_trace(trace,device_map,receipt['attempt_id'])
    except AttributionError:raise ReportError('KERNEL_TRACE_INVALID')from None
    for key in('kernel_gpu_seconds','kernel_duration_sum_seconds','kernel_events','per_device_kernel_active_seconds'):
        require(actual[key]==receipt[key],'KERNEL_RECEIPT_MISMATCH')
    return {'attempt_sha256':hashed(receipt['attempt_id']),'trace_sha256':receipt['trace_sha256'],'job_binding_count':len(item['job_ids']),
        'clock_matches_campaign':receipt['clock_id']==campaign['clock_id'],'process_kernel_gpu_seconds':actual['kernel_gpu_seconds'],'kernel_events':actual['kernel_events'],
        'per_physical_device_kernel_seconds':{str(devices[k]):v for k,v in actual['per_device_kernel_active_seconds'].items()},
        'request_kernel_seconds':None,'cryptographic_origin_authenticated':False,
        'scope':'Validated raw Kineto process-local span and checksum, under the producer declared exclusive-process contract. Job labels do not establish request-level kernel correlation in a batching engine. Origin/custody must be independently reviewed.'}

def _economics(value,leases,hardware):
    out={'declared_allocation_estimate_usd':None,'sampled_gpu_electricity_estimate_usd':None,'recorded_hardware_invoice_total_usd':None,
        'actual_fiat_usd':None,'landed_cost_usd_per_success':None,'economic_qualified':False,'hardware_invoice_provided':False,'allocation_evidence_provided':False,
        'scope':'Declared rates produce models only. GPU-only electricity is not node/PUE or actual billed cost. Actual economics additionally require reviewed invoices, allocation/utilization and full infrastructure evidence.'}
    if value is None:return out
    exact(value,{'declared_rate','electricity_rate','hardware_invoice','allocation_evidence_sha256'},'ECONOMIC_FIELDS')
    allocation=value['allocation_evidence_sha256'];require(allocation is None or sha(allocation),'ALLOCATION_PROVENANCE');out['allocation_evidence_provided']=allocation is not None
    rate=value['declared_rate']
    if rate is not None:
        exact(rate,{'kind','currency','hourly_usd','source_sha256'},'RATE_FIELDS')
        require(rate['kind']in{'planning_tariff','declared_allocation_rate'}and rate['currency']=='USD'and sha(rate['source_sha256']),'RATE_PROVENANCE');price=amount(rate['hourly_usd'])
        out['declared_rate_source_sha256']=rate['source_sha256'];out['declared_rate_kind']=rate['kind']
        if leases['coverage_complete']:out['declared_allocation_estimate_usd']=money(Decimal(str(leases['logical_gpu_allocation_seconds']))*price/3600)
    utility=value['electricity_rate']
    if utility is not None:
        exact(utility,{'kind','currency','usd_per_kwh','source_sha256'},'UTILITY_FIELDS')
        require(utility['kind']=='utility_rate'and utility['currency']=='USD'and sha(utility['source_sha256']),'UTILITY_PROVENANCE');price=amount(utility['usd_per_kwh'])
        out['utility_rate_source_sha256']=utility['source_sha256']
        devices=set(leases['per_physical_device_seconds']);covered={str(row['physical_device'])for row in hardware if row['sampled_power_coverage_complete']}
        if devices and devices<=covered:
            joules=sum(row['sampled_power_full_window_joules']for row in hardware if str(row['physical_device'])in devices)
            out['sampled_gpu_electricity_estimate_usd']=money(Decimal(str(joules))*price/Decimal(3600000))
    invoice=value['hardware_invoice']
    if invoice is not None:
        exact(invoice,{'kind','currency','total_usd','period_start','period_end','source_sha256','review_receipt_sha256'},'INVOICE_FIELDS')
        require(invoice['kind']=='hardware_invoice'and invoice['currency']=='USD'and sha(invoice['source_sha256'])and sha(invoice['review_receipt_sha256']),'INVOICE_PROVENANCE')
        require(instant(invoice['period_end'])>instant(invoice['period_start']),'INVOICE_PERIOD')
        out.update(hardware_invoice_provided=True,recorded_hardware_invoice_total_usd=money(amount(invoice['total_usd'])),hardware_invoice_source_sha256=invoice['source_sha256'])
        require(rate is None or invoice['source_sha256']!=rate['source_sha256'],'PLANNING_PRICE_IS_NOT_INVOICE')
    return out

def summarize(value,*,observation_root=None):
    extended=type(value)is dict and value.get('schema_version')==OBSERVATION_VERSION
    exact(value,TOP|{'recorded_request_observations'}if extended else TOP,'REPORT_FIELDS');require(value['schema_version']in{VERSION,OBSERVATION_VERSION} and ident(value['campaign_id'])and isinstance(value['source_head'],str)and re.fullmatch(r'[a-f0-9]{40}',value['source_head']),'REPORT_ID')
    clock(value['clock_id']);start,end=value['started_monotonic'],value['finished_monotonic'];require(finite(start)and finite(end)and 0<end-start<=86400,'CAMPAIGN_WINDOW')
    rows=value['cases'];require(type(rows)is list and 1<=len(rows)<=MAX_CASES,'CASE_COUNT')
    for row in rows:_case(row,start,end)
    require(len({row['case_id']for row in rows})==len(rows),'DUPLICATE_CASE');accepted={row['job_id']:row for row in rows if row['admission']=='accepted'}
    require(len(accepted)==sum(row['admission']=='accepted'for row in rows),'DUPLICATE_JOB')
    leases=_leases(value['execution_leases'],accepted)
    cpu_without_complete_pins=_accepted_pin_coverage(accepted,value['execution_leases'])
    require(type(value['hardware'])is list and len(value['hardware'])<=2,'HARDWARE_COUNT');hardware=[_hardware(row,value)for row in value['hardware']]
    require(len({row['physical_device']for row in hardware})==len(hardware),'DUPLICATE_DEVICE')
    require(type(value['kernel_traces'])is list and len(value['kernel_traces'])<=128,'KERNEL_COUNT');kernels=[_kernel(row,value,set(accepted))for row in value['kernel_traces']]
    require(len({row['trace_sha256']for row in kernels})==len(kernels),'DUPLICATE_TRACE')
    observations={}
    if extended:
        from .recorded_request_observation import collect,ObservationError
        try:observations=collect(value['recorded_request_observations'],rows,value,value['execution_leases'],quote_pins_sha256,evidence_root=observation_root)
        except ObservationError as error:raise ReportError(str(error))from None
    overall=_cohort(rows);by_cohort={name:_cohort([row for row in rows if row['cohort']==name])for name in sorted({row['cohort']for row in rows})}
    records=[]
    for row in rows:
        records.append({'case_id':row['case_id'],'cohort':row['cohort'],'mode':row['mode'],'outcome':row['outcome'],'admission':row['admission'],'job_sha256':hashed(row['job_id']),
            'pins_sha256':row['pins_sha256'],'model_id':row['model_id'],'release_id':row['release_id'],'runtime_image_digest':row['runtime_image_digest'],'checkpoint_digest':row['checkpoint_digest'],
            'model_pins_status':'cpu_without_complete_model_pins'if row['job_id']in cpu_without_complete_pins else'complete'if row['admission']=='accepted'else'not_admitted_or_unknown',
            'end_to_end_seconds':row['finished_at']-row['offered_at']if row['finished_at']is not None and row['offered_at']is not None else None,
            'submit_to_end_seconds':row['finished_at']-row['submitted_at']if row['finished_at']is not None and row['submitted_at']is not None else None,
            'first_output_seconds':row['first_output_at']-row['offered_at']if row['first_output_at']is not None and row['offered_at']is not None else None,
            'first_output_kind':row.get('first_output_kind','unknown'),'request_kernel_seconds':None,'mechanical_valid':row['mechanical_valid']})
    active_intervals=[(row['submitted_at'],row['finished_at']if row['finished_at']is not None else end)for row in rows if row['submitted_at']is not None]
    events=[(time,delta)for begin,finish in active_intervals for time,delta in((begin,1),(finish,-1))if finish>begin];active=maximum=0
    for _,delta in sorted(events,key=lambda item:(item[0],item[1])):active+=delta;maximum=max(maximum,active)
    result={'schema_version':VERSION,'campaign_id':value['campaign_id'],'source_head':value['source_head'],'input_sha256':digest(value),
        'campaign_seconds':end-start,'maximum_observed_inflight':maximum,'denominators':overall,'cohorts':by_cohort,'logical_execution':leases,'hardware':hardware,'kernel_measurements':kernels,
        'model_pin_coverage':{'accepted_with_complete_model_pins':len(accepted)-len(cpu_without_complete_pins),
            'cpu_with_incomplete_model_pins':len(cpu_without_complete_pins),
            'scope':'Unavailable model/release/runtime/checkpoint pins remain null only with matching complete closed CPU-only lease evidence. This does not invent an engine, model execution, GPU time or actual cost.'},
        'native_kernel_seconds':None,'request_kernel_attribution':'not_established_for_remote_or_batched_engines','economics':_economics(value['economic_evidence'],leases,hardware),'records':records,
        'quality_qualified':False,'production_slo_qualified':False,'economic_qualified':False,
        'limitations':['Saved root-collected receipts only; no independent live API/hardware/origin audit is performed by this reporter.','Client timing, logical leases, process kernels and device electricity are separate clock/attribution scopes.','Small or censored samples do not establish production tails or reliability; mechanical goodput is not semantic/human quality.']}

    if extended:
        result['schema_version']=OBSERVATION_VERSION
        result['recorded_request_observation_count']=len(observations)
        for row,record in zip(rows,result['records']):record['recorded_kernel_observation']=observations.get(row['case_id'])
        result['limitations'].append('Exclusive-request packets establish only recorded observations for their original cohort; integrity/source bookkeeping is not financial, human or external authority. Full GPU time, batch attribution and actual cost remain unknown.')
    return result


def _pairs(items):
    result={}
    for key,value in items:require(key not in result,'DUPLICATE_JSON_KEY');result[key]=value
    return result

def loads(raw):
    try:return json.loads(raw,object_pairs_hook=_pairs,parse_constant=lambda _:(_ for _ in()).throw(ReportError('NONFINITE_JSON')))
    except (ValueError,TypeError,UnicodeError):raise ReportError('INVALID_JSON')from None

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--input',required=True,type=Path);parser.add_argument('--output',type=Path);parser.add_argument('--observation-root',type=Path,help='Explicit private root of original independently verified exclusive-request packets; offline only');args=parser.parse_args()
    try:value=summarize(loads(_private_file(args.input,MAX_BYTES).read_bytes()),observation_root=args.observation_root)
    except Exception as error:
        print(json.dumps({'status':'invalid','error_code':getattr(error,'code','EVIDENCE_UNAVAILABLE')}));raise SystemExit(2)
    raw=json.dumps(value,sort_keys=True,indent=2,allow_nan=False).encode()+b'\n'
    if args.output:
        require(not args.output.is_symlink(),'OUTPUT_LINK');args.output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        temporary=args.output.with_name(args.output.name+'.'+secrets.token_hex(8));fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,args.output)
        finally:temporary.unlink(missing_ok=True)
    print(raw.decode(),end='')
if __name__=='__main__':main()
