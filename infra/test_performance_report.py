"""Pure saved-evidence tests; synthetic traces/power never claim native execution."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib,json
from pathlib import Path
import pytest
from infra import performance_report as p

CLOCK='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
GPU0='GPU-11111111-1111-1111-1111-111111111111'
GPU4='GPU-44444444-4444-4444-4444-444444444444'


def case(ident='one',*,begin=0,end=10):
    return {'case_id':'case-'+ident,'cohort':'text-standard','mode':'text','offered_at':begin,'submitted_at':begin+1,
        'first_output_at':begin+2,'finished_at':end,'first_output_kind':'text_delta','admission':'accepted','outcome':'completed',
        'quote_posts':1,'job_posts':1,'job_id':'job-'+ident,'pins_sha256':'a'*64,'model_id':'Qwen/Qwen3.5-9B','release_id':'release-test',
        'runtime_image_digest':'sha256:'+'b'*64,'checkpoint_digest':'c'*64,
        'canonical':{'state':'completed','charge_state':'settled','max_credits':20,'charged_credits':20,'released_credits':0},
        'usage':{'authoritative':True,'input_tokens':22,'output_tokens':12,'total_tokens':34},'mechanical_valid':True,
        'targets':{'ttft_seconds':2.5,'end_to_end_seconds':20}}


def utc(seconds):return(datetime(2026,12,3,tzinfo=timezone.utc)+timedelta(seconds=seconds)).isoformat()
def lease(job='one',*,device=0,begin=0,end=10,ordinal=1):
    return {'id':'lease-'+job+'-'+str(ordinal),'job_id':'job-'+job,'claim_ordinal':ordinal,'physical_device':device,
        'placement_status':'known','pins_sha256':'a'*64,'interval_start':utc(begin),'interval_end':utc(end),
        'closed':True,'clock_anomaly':False,'close_reason':'completed'}


def campaign():
    return {'schema_version':'1.0.0','campaign_id':'main-web-synthetic-test','source_head':'d'*40,'clock_id':CLOCK,
        'started_monotonic':0,'finished_monotonic':20,'cases':[case()],'execution_leases':[lease()],
        'hardware':[],'kernel_traces':[],'economic_evidence':None}


def hardware(*,device=0):
    uuid=GPU0 if device==0 else GPU4
    return {'physical_device':device,'gpu_uuid':uuid,'clock_id':CLOCK,'started_monotonic':0,'finished_monotonic':20,
        'source_sha256':'e'*64,'max_sample_gap_seconds':10,
        'power_samples':[{'at_monotonic':0,'power_watts':100},{'at_monotonic':10,'power_watts':200},{'at_monotonic':20,'power_watts':100}],
        'cumulative_energy':{'source':'nvmlDeviceGetTotalEnergyConsumption','gpu_uuid':uuid,'clock_id':CLOCK,
            'started_monotonic':0,'finished_monotonic':20,'start_millijoules':100000,'end_millijoules':3100000}}


def economics():
    return {'declared_rate':{'kind':'planning_tariff','currency':'USD','hourly_usd':'3.60','source_sha256':'f'*64},
        'electricity_rate':{'kind':'utility_rate','currency':'USD','usd_per_kwh':'0.12','source_sha256':'1'*64},
        'hardware_invoice':None,'allocation_evidence_sha256':None}


def test_concurrent_main_jobs_have_exact_denominators_and_nonadditive_lease_union():
    value=campaign();value['cases']=[case('one'),case('two',begin=2,end=12),case('three',begin=1,end=6)]
    value['execution_leases']=[lease('one'),lease('two',begin=2,end=12),lease('three',device=4,begin=1,end=6)]
    report=p.summarize(value);account=report['logical_execution']
    assert report['denominators']['planned']==report['denominators']['offered']==report['denominators']['admitted']==3
    assert sum(report['denominators']['outcomes'].values())==3 and report['maximum_observed_inflight']==3
    assert account['logical_gpu_allocation_seconds']==17 and account['summed_request_lease_seconds_nonadditive']==25
    assert account['overlap_deduplicated']and account['coverage_complete']
    assert account['per_physical_device_seconds']=={'0':12.,'4':5.}
    assert report['native_kernel_seconds']is None and report['economics']['actual_fiat_usd']is None


def test_timeout_unknown_admission_and_not_offered_remain_in_full_denominator_and_tail_censoring():
    value=campaign();timeout=case('timeout');timeout.update(outcome='timeout',first_output_at=None,first_output_kind='none')
    timeout['canonical'].update(state='processing',charge_state='reserved',charged_credits=0)
    unknown=case('unknown');unknown.update(admission='unknown',outcome='unknown',job_id=None,canonical=None,usage=None,first_output_at=None,mechanical_valid=None)
    not_offered=case('not-started');not_offered.update(admission='not_offered',outcome='not_started',job_id=None,canonical=None,usage=None,
        offered_at=None,submitted_at=None,first_output_at=None,finished_at=None,quote_posts=0,job_posts=0,mechanical_valid=None)
    value['cases'] +=[timeout,unknown,not_offered];value['execution_leases'].append(lease('timeout'))
    result=p.summarize(value)['denominators']
    assert result['planned']==4 and result['offered']==3 and result['admitted']==2 and result['admission_unknown']==1
    assert result['outcomes']=={'completed':1,'partial':0,'failed':0,'cancelled':0,'timeout':1,'unknown':1,'rejected':0,'not_started':1}
    assert result['successful_delivery_seconds']['censored']==1 and result['client_first_text_seconds']['censored']==1
    assert result['client_first_text_seconds']['p95_ci95']['upper']is None
    assert result['completion_of_offered']['total']==3 and result['completion_of_offered']['successes']==1
    assert result['held_or_active_jobs']==1


@pytest.mark.parametrize('field,change',[
    ('prompt','private corpus'),('output_text','private answer'),('cookies',{'session':'private'}),('authorization','private-key'),
    ('workspace_id','private-workspace'),('url','https://private.invalid')])
def test_case_projection_rejects_accidental_raw_browser_payload_fields(field,change):
    value=campaign();value['cases'][0][field]=change
    with pytest.raises(p.ReportError,match='CASE_FIELDS'):p.summarize(value)


@pytest.mark.parametrize('model_id',['https://private.invalid/path','http://private.invalid/path','file:/private/path','mailto:private@example.invalid','data:text/plain,private','Qwen//private.invalid/path'])
def test_model_pin_rejects_uri_and_url_shaped_private_payloads(model_id):
    value=campaign();value['cases'][0]['model_id']=model_id
    with pytest.raises(p.ReportError,match='CASE_PINS'):p.summarize(value)


def test_profile_cohorts_retain_separate_latency_and_slo_denominators():
    value=campaign();other=case('slow',begin=0,end=19);other['cohort']='text-cold-other-profile'
    other['first_output_at']=17;other['targets']={'ttft_seconds':2.5,'end_to_end_seconds':18}
    value['cases'].append(other);value['execution_leases'].append(lease('slow',begin=0,end=19))
    result=p.summarize(value)['cohorts']
    assert set(result)=={'text-standard','text-cold-other-profile'}
    assert result['text-standard']['successful_delivery_seconds']['p95']==10
    assert result['text-cold-other-profile']['successful_delivery_seconds']['p95']==19
    assert result['text-standard']['mechanical_goodput_of_offered']['successes']==1
    assert result['text-cold-other-profile']['mechanical_goodput_of_offered']['successes']==0


@pytest.mark.parametrize('corruption',['duplicate-case','duplicate-job','lease-pin','foreign-lease','claim-repeat','device','clock','credit','usage','unknown-kind','not-offered-post'])
def test_inconsistent_joins_or_measurements_fail_closed(corruption):
    value=campaign()
    if corruption=='duplicate-case':value['cases'].append(deepcopy(value['cases'][0]))
    elif corruption=='duplicate-job':other=case('other');other['job_id']='job-one';value['cases'].append(other)
    elif corruption=='lease-pin':value['execution_leases'][0]['pins_sha256']='0'*64
    elif corruption=='foreign-lease':value['execution_leases'].append(lease('foreign'))
    elif corruption=='claim-repeat':value['execution_leases'].append(deepcopy(value['execution_leases'][0]))
    elif corruption=='device':value['execution_leases'][0]['physical_device']=1
    elif corruption=='clock':value['cases'][0]['first_output_at']=float('nan')
    elif corruption=='credit':value['cases'][0]['canonical']['released_credits']=20
    elif corruption=='usage':value['cases'][0]['usage']['total_tokens']=100
    elif corruption=='unknown-kind':value['cases'][0]['first_output_kind']='model-internal-kernel'
    else:value['cases'][0].update(admission='not_offered',offered_at=None,job_id=None,canonical=None)
    with pytest.raises(p.ReportError):p.summarize(value)


@pytest.mark.parametrize('gap',['missing','ordinal','open','anomaly','unknown'])
def test_missing_or_open_lease_coverage_never_establishes_complete_cost(gap):
    value=campaign();value['economic_evidence']=economics()
    if gap=='missing':value['execution_leases']=[]
    elif gap=='ordinal':value['execution_leases'][0]['claim_ordinal']=2
    elif gap=='open':value['execution_leases'][0].update(closed=False,close_reason=None)
    elif gap=='anomaly':value['execution_leases'][0]['clock_anomaly']=True
    else:value['execution_leases'][0].update(placement_status='unknown',physical_device=None)
    report=p.summarize(value)
    assert not report['logical_execution']['coverage_complete']
    assert report['economics']['declared_allocation_estimate_usd']is None


def cpu_research_case():
    value=campaign();row=value['cases'][0]
    row.update(mode='research',outcome='partial',first_output_at=None,first_output_kind='unknown',usage=None,mechanical_valid=False,
        model_id=None,release_id='extractive-research-v1',runtime_image_digest=None,checkpoint_digest=None)
    row['targets']={'ttft_seconds':None,'end_to_end_seconds':120}
    row['canonical']={'state':'partial','charge_state':'settled','max_credits':80,'charged_credits':80,'released_credits':0}
    value['execution_leases'][0].update(placement_status='cpu',physical_device=None,close_reason='partial')
    return value


def test_cpu_partial_research_uses_actual_quote_and_cpu_receipts_without_fabricated_model_or_gpu_cost():
    value=cpu_research_case();report=p.summarize(value);row=report['records'][0]
    assert report['denominators']['outcomes']['partial']==1 and report['denominators']['outcomes']['completed']==0
    assert report['denominators']['cpu_jobs_with_incomplete_model_pins']==1
    assert report['model_pin_coverage']['cpu_with_incomplete_model_pins']==1
    assert report['model_pin_coverage']['accepted_with_complete_model_pins']==0
    assert row['model_pins_status']=='cpu_without_complete_model_pins'
    assert row['model_id']is row['runtime_image_digest']is row['checkpoint_digest']is None
    assert row['release_id']=='extractive-research-v1'
    assert report['logical_execution']['cpu_leases']==1 and report['logical_execution']['coverage_complete']
    assert report['logical_execution']['logical_gpu_allocation_seconds']==0 and report['logical_execution']['per_physical_device_seconds']=={}
    assert report['native_kernel_seconds']is row['request_kernel_seconds']is report['economics']['actual_fiat_usd']is None
    assert value['cases'][0]['canonical']['charged_credits']==80
    assert not report['quality_qualified']and not report['production_slo_qualified']and not report['economic_qualified']


@pytest.mark.parametrize('pin',p.MODEL_PINS)
def test_native_job_missing_any_model_pin_is_rejected_despite_valid_gpu_lease(pin):
    value=campaign();value['cases'][0][pin]=None
    with pytest.raises(p.ReportError,match='ACCEPTED_JOB_PINS'):p.summarize(value)


@pytest.mark.parametrize('change',['missing','unknown','mixed-gpu','open','anomaly','ordinal-gap','wrong-pin','cpu-device','no-quote-sha','no-job-id','self-asserted-cpu'])
def test_missing_model_pins_require_complete_matching_cpu_evidence_without_case_self_assertion(change):
    value=cpu_research_case();rows=value['execution_leases']
    if change=='missing':value['execution_leases']=[]
    elif change=='unknown':rows[0]['placement_status']='unknown'
    elif change=='mixed-gpu':rows.append(lease(ordinal=2,device=4))
    elif change=='open':rows[0].update(closed=False,close_reason=None)
    elif change=='anomaly':rows[0]['clock_anomaly']=True
    elif change=='ordinal-gap':rows[0]['claim_ordinal']=2
    elif change=='wrong-pin':rows[0]['pins_sha256']='f'*64
    elif change=='cpu-device':rows[0]['physical_device']=0
    elif change=='no-quote-sha':value['cases'][0]['pins_sha256']=None
    elif change=='no-job-id':value['cases'][0]['job_id']=None
    else:value['cases'][0]['placement_status']='cpu'
    with pytest.raises(p.ReportError):p.summarize(value)


def test_multiple_complete_closed_cpu_claims_preserve_missing_pins_but_do_not_hide_gpu_attempts():
    value=cpu_research_case();second=deepcopy(value['execution_leases'][0]);second.update(id='lease-one-2',claim_ordinal=2)
    value['execution_leases'].append(second)
    report=p.summarize(value)
    assert report['logical_execution']['cpu_leases']==2 and report['model_pin_coverage']['cpu_with_incomplete_model_pins']==1
    value['execution_leases'][0].update(placement_status='known',physical_device=0)
    with pytest.raises(p.ReportError,match='ACCEPTED_JOB_PINS'):p.summarize(value)


def test_lease_interval_union_preserves_microseconds_without_epoch_float_subtraction():
    value=campaign();value['execution_leases']=[lease(begin=.000001,end=1.000002)]
    assert p.summarize(value)['logical_execution']['logical_gpu_allocation_seconds']==1.000001


def test_power_and_nvml_counter_are_separate_device_only_energy_with_coverage():
    value=campaign();value['hardware']=[hardware()];value['economic_evidence']=economics()
    report=p.summarize(value);device=report['hardware'][0]
    assert device['sampled_power_full_window_joules']==3000 and device['nvml_cumulative_energy']['exact_campaign_window_joules']==3000
    assert device['node_energy_joules']is None
    assert report['economics']['declared_allocation_estimate_usd']=='0.01000000'
    assert report['economics']['sampled_gpu_electricity_estimate_usd']=='0.00010000'
    assert report['economics']['actual_fiat_usd']is report['economics']['landed_cost_usd_per_success']is None
    assert not report['economic_qualified']and GPU0 not in json.dumps(report)


@pytest.mark.parametrize('corruption',['gap','missing-reading','clock','counter-reset','partial-counter'])
def test_energy_missing_coverage_counter_reset_and_clock_domains_stay_explicit(corruption):
    value=campaign();row=hardware();value['hardware']=[row]
    if corruption=='gap':row['max_sample_gap_seconds']=1
    elif corruption=='missing-reading':row['power_samples'][1]['power_watts']=None
    elif corruption=='clock':
        row['clock_id']='bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee';row['cumulative_energy']['clock_id']=row['clock_id']
    elif corruption=='counter-reset':row['cumulative_energy']['end_millijoules']=1
    else:row['cumulative_energy']['started_monotonic']=1
    result=p.summarize(value)['hardware'][0]
    if corruption in{'gap','missing-reading','clock'}:assert result['sampled_power_full_window_joules']is None
    if corruption in{'clock','counter-reset','partial-counter'}:assert result['nvml_cumulative_energy']['exact_campaign_window_joules']is None
    if corruption=='counter-reset':assert result['nvml_cumulative_energy']['observation_joules']is None


@pytest.mark.parametrize('change',['uuid','counter-source','nan-power','device3','sample-order'])
def test_forged_energy_identity_and_invalid_power_readings_are_rejected(change):
    value=campaign();row=hardware();value['hardware']=[row]
    if change=='uuid':row['cumulative_energy']['gpu_uuid']=GPU4
    elif change=='counter-source':row['cumulative_energy']['source']='utilization-times-tdp'
    elif change=='nan-power':row['power_samples'][0]['power_watts']=float('nan')
    elif change=='device3':row['physical_device']=3
    else:row['power_samples'].reverse()
    with pytest.raises(p.ReportError):p.summarize(value)


def test_invoice_provenance_is_recorded_without_turning_planning_price_into_actual_fiat():
    value=campaign();value['economic_evidence']=economics();invoice={'kind':'hardware_invoice','currency':'USD','total_usd':'123.45',
        'period_start':utc(0),'period_end':utc(3600),'source_sha256':'2'*64,'review_receipt_sha256':'3'*64}
    value['economic_evidence']['hardware_invoice']=invoice;value['economic_evidence']['allocation_evidence_sha256']='4'*64
    economics_result=p.summarize(value)['economics']
    assert economics_result['recorded_hardware_invoice_total_usd']=='123.45000000'and economics_result['hardware_invoice_provided']
    assert economics_result['allocation_evidence_provided']and economics_result['actual_fiat_usd']is None and not economics_result['economic_qualified']
    invoice['source_sha256']='f'*64
    with pytest.raises(p.ReportError,match='PLANNING_PRICE_IS_NOT_INVOICE'):p.summarize(value)
    value['economic_evidence']['hardware_invoice']=deepcopy(value['economic_evidence']['declared_rate'])
    with pytest.raises(p.ReportError,match='INVOICE_FIELDS'):p.summarize(value)


def test_staff_snapshot_projection_requires_all_pages_and_strips_private_fields():
    row=lease();row.update(closed_at=utc(10),workspace_id='private-workspace',hourly_usd='private-field',lease_token_sha256='5'*64)
    row.pop('closed');snapshot={'row_count':1,'items':[row]}
    projected=p.execution_rows(snapshot,{'job-one'})
    assert projected==[lease()]and 'private'not in json.dumps(projected)
    snapshot['row_count']=2
    with pytest.raises(p.ReportError,match='LEASE_SNAPSHOT_INCOMPLETE'):p.execution_rows(snapshot)


def test_quote_pin_projection_matches_recorded_producer_fields_without_prompt_text():
    quote={key:'public-pin-'+key for key in p.PIN_FIELDS};quote.update(input={'prompt':'Secret original corpus'},workspace_id='private-workspace')
    assert p.quote_pins_sha256(quote)==p.digest({key:quote[key]for key in p.PIN_FIELDS})
    source=Path(__file__).resolve().parents[1]/'services/api/execution_accounting.py'
    import ast
    pin_node=next(node for node in ast.parse(source.read_text()).body if isinstance(node,ast.Assign)and any(isinstance(target,ast.Name)and target.id=='_PIN_FIELDS'for target in node.targets))
    assert ast.literal_eval(pin_node.value)==p.PIN_FIELDS


def synthetic_kernel(tmp_path):
    from infra.gpu.attribution import summarize_kernel_trace
    trace={'traceEvents':[{'cat':'user_annotation','name':'tulshe.attempt.synthetic-trace','ph':'X','ts':100,'dur':1000000},
        {'cat':'kernel','ph':'X','ts':100,'dur':1000000,'args':{'device':0}},
        {'cat':'kernel','ph':'X','ts':500100,'dur':500000,'args':{'device':0}}]}
    raw=json.dumps(trace).encode();file=tmp_path/'private-kernel-trace.json';file.write_bytes(raw);file.chmod(0o600)
    measured=summarize_kernel_trace(trace,{0:GPU0},'synthetic-trace')
    receipt={'schema_version':'1.0.0','attempt_id':'synthetic-trace','outcome':'success','gpu_uuids':[GPU0],'clock_id':CLOCK,
        'started_monotonic':1,'finished_monotonic':3,'window_seconds':2,'trace_sha256':hashlib.sha256(raw).hexdigest(),
        'declared_exclusive_process':True,'process_pid':12345,'production_qualified':False,**measured}
    return {'receipt':receipt,'trace_file':str(file),'physical_devices':{GPU0:0},'job_ids':['job-one']}


def test_validated_process_trace_still_does_not_become_remote_request_kernel_attribution(tmp_path):
    value=campaign();value['kernel_traces']=[synthetic_kernel(tmp_path)];report=p.summarize(value)
    measurement=report['kernel_measurements'][0]
    assert measurement['process_kernel_gpu_seconds']==1.0 and measurement['kernel_events']==2
    assert measurement['request_kernel_seconds']is None and report['native_kernel_seconds']is None
    assert not measurement['cryptographic_origin_authenticated']
    encoded=json.dumps(report)
    assert str(tmp_path)not in encoded and GPU0 not in encoded and 'job-one'not in encoded and 'process_pid'not in encoded


@pytest.mark.parametrize('mutation',['numeric-only','hash','measured-time','duplicate','exclusive','device'])
def test_fabricated_or_unbound_kernel_receipts_never_publish_measurements(tmp_path,mutation):
    value=campaign();item=synthetic_kernel(tmp_path);value['kernel_traces']=[item]
    if mutation=='numeric-only':value['kernel_traces']=[{'kernel_gpu_seconds':1}]
    elif mutation=='hash':item['receipt']['trace_sha256']='0'*64
    elif mutation=='measured-time':item['receipt']['kernel_gpu_seconds']=2
    elif mutation=='duplicate':value['kernel_traces'].append(deepcopy(item))
    elif mutation=='exclusive':item['receipt']['declared_exclusive_process']=False
    else:item['physical_devices']={GPU0:3}
    with pytest.raises(p.ReportError):p.summarize(value)


def test_small_and_censored_samples_never_publish_finite_tail_confidence_claim():
    assert p.quantiles([1,2,3])['p95_ci95']['upper']is None
    assert p.quantiles(list(range(100)),censored=1)['p95_ci95']['upper']is None
    assert p.quantiles(list(range(100)))['p95_ci95']['upper']is not None
    assert p.wilson(3,3)['lower']<.5 and p.wilson(0,0)['estimate']is None


def test_cli_invalid_raw_input_emits_only_static_error_and_does_not_write_report(tmp_path,monkeypatch,capsys):
    path=tmp_path/'input.json';value=campaign();value['raw_prompt']='secret private URL token';path.write_text(json.dumps(value));path.chmod(0o600)
    target=tmp_path/'public.json';monkeypatch.setattr('sys.argv',['performance_report','--input',str(path),'--output',str(target)])
    with pytest.raises(SystemExit)as caught:p.main()
    assert caught.value.code==2 and not target.exists()
    output=capsys.readouterr().out;assert json.loads(output)=={'status':'invalid','error_code':'REPORT_FIELDS'}
    assert'secret'not in output and str(tmp_path)not in output


def test_existing_process_observation_projects_only_device_power_with_original_clock():
    observation={'gpu_uuids':[GPU0],'clock_id':CLOCK,'started_monotonic':0,'finished_monotonic':20,
        'root_process':{'pid':12345,'start_ticks':999},'kernel_gpu_seconds':None,
        'samples':[{'elapsed_seconds':at,'devices':{GPU0:{'power_watts':power,'used_mib':9000}},'target_processes':[{'pid':12345}]}for at,power in((0,100),(10,200),(20,100))]}
    rows=p.hardware_rows(observation,{GPU0:0},source_sha256='e'*64,max_sample_gap_seconds=10)
    assert rows[0]['power_samples']==hardware()['power_samples']and rows[0]['cumulative_energy']is None
    assert 'pid'not in json.dumps(rows)and 'used_mib'not in json.dumps(rows)
    value=campaign();value['hardware']=rows;assert p.summarize(value)['hardware'][0]['sampled_power_full_window_joules']==3000


def test_v10_rejects_v11_observation_field_and_v11_requires_explicit_field():
    value=campaign();value['recorded_request_observations']=[]
    with pytest.raises(p.ReportError,match='REPORT_FIELDS'):p.summarize(value)
    value.pop('recorded_request_observations');value['schema_version']='1.1.0'
    with pytest.raises(p.ReportError,match='REPORT_FIELDS'):p.summarize(value)


def test_empty_v11_adds_only_explicit_observation_fields_to_legacy_report():
    value=campaign();before=p.summarize(value);value.update(schema_version='1.1.0',recorded_request_observations=[])
    after=p.summarize(value)
    assert after['schema_version']=='1.1.0'and after['recorded_request_observation_count']==0
    assert after['records'][0]['recorded_kernel_observation']is None
    for key in('denominators','cohorts','logical_execution','hardware','kernel_measurements','model_pin_coverage','native_kernel_seconds','economics','quality_qualified','production_slo_qualified','economic_qualified'):
        assert after[key]==before[key]
