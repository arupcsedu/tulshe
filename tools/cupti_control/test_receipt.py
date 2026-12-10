"""Synthetic CPU-only controls; no CUDA library is imported or loaded."""
import copy,importlib.util,json,os,random
from pathlib import Path
import pytest

PATH=Path(__file__).with_name('receipt.py')
spec=importlib.util.spec_from_file_location('independent_cupti_receipt',PATH)
receipt=importlib.util.module_from_spec(spec);spec.loader.exec_module(receipt)

@pytest.mark.parametrize('raw',[b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":Infinity}',b'\xff',b'{',b''])
def test_unbounded_or_noncanonical_json_is_rejected(raw):
 with pytest.raises(receipt.Refused):receipt.strict_json(raw)

@pytest.mark.parametrize('bad',[True,False,1.0,-1,1<<64,None,'1'])
def test_timing_counts_and_ids_require_exact_unsigned_integers(bad):
 with pytest.raises(receipt.Refused):receipt.integer(bad,'INVALID_TEST_INTEGER')

def test_interval_union_is_independent_of_duration_sum_and_event_order():
 rows=[(10,30),(20,40),(40,50),(80,90),(11,12)]
 assert receipt.union_ns(rows)==50
 assert receipt.union_ns(list(reversed(rows)))==50
 assert sum(end-start for start,end in rows)==61

def test_union_matches_independent_discrete_occupancy_oracle():
 randomizer=random.Random(804)
 for _ in range(300):
  intervals=[];occupied=set()
  for _ in range(randomizer.randrange(50)):
   left=randomizer.randrange(1,200);right=randomizer.randrange(left+1,230)
   intervals.append((left,right));occupied.update(range(left,right))
  assert receipt.union_ns(intervals)==len(occupied)

@pytest.mark.parametrize('rows',[[[0,10]],[[10,10]],[[20,10]],[[True,10]],[[1,10.0]],[[1]],[[1,2,3]],'1,2'])
def test_invalid_or_zero_timestamps_cannot_enter_union(rows):
 with pytest.raises(receipt.Refused):receipt.union_ns(rows)

def test_private_input_preserves_bytes_and_refuses_symlinks_and_loose_modes(tmp_path):
 path=tmp_path/'receipt.json';raw=b'{"technical_only":true}';path.write_bytes(raw);path.chmod(0o600)
 assert receipt.private_bytes(path)==raw
 link=tmp_path/'link.json';link.symlink_to(path)
 with pytest.raises(receipt.Refused):receipt.private_bytes(link)
 path.chmod(0o644)
 with pytest.raises(receipt.Refused):receipt.private_bytes(path)

def control_activity(mode='eager'):
 graph=mode in {'explicit_graph','captured_graph'};count=receipt.EXPECTED[mode]
 clock={'collector_start_ns':1,'first_cuda_ns':5,'final_sync_ns':3000,'collector_finish_ns':3100}
 nodes=[{'graph_id':10,'node_id':100+i,'original_node_id':0,'node_type':0,'cloned':False}for i in range(3)]if graph else[]
 launches=[];kernels=[]
 for replay in range(4 if graph else count):
  stream=20+replay%4 if mode=='multistream'else 20;correlation=replay+1
  launches.append({'kind':'graph'if graph else'kernel','correlation_id':correlation,'context_id':1,'stream_id':stream,
                   'graph_id':10 if graph else 0,'graph_exec_id':99 if graph else 0,'expected_nodes':3 if graph else 1,'capture_active':False,'result':0})
  for node in range(3 if graph else 1):
   index=len(kernels);start=10+index*4 if mode!='multistream'else 10+(replay//4)*4
   kernels.append({'start_ns':start,'end_ns':start+3,'device_id':0,'context_id':1,'stream_id':stream,'correlation_id':correlation,
                   'graph_id':10 if graph else 0,'graph_node_id':100+node if graph else 0,'grid_id':index+1})
 if mode=='captured_graph':
  launches.extend({'kind':'kernel','correlation_id':1001+i,'context_id':1,'stream_id':20,'graph_id':0,'graph_exec_id':0,
                   'expected_nodes':1,'capture_active':True,'result':0}for i in range(3))
 return {'mode':mode,'kernels':kernels,'launches':launches,'graph_nodes':nodes,'clock':clock}

@pytest.mark.parametrize('mode',['eager','multistream','explicit_graph','captured_graph','tail'])
def test_known_control_execution_and_graph_node_counts_are_independently_recomputed(mode):
 data=control_activity(mode);metrics=receipt.activity_metrics(**data)
 assert metrics['kernel_events']==receipt.EXPECTED[mode]
 assert metrics['canonical_execution_launches']==(4 if'graph'in mode else receipt.EXPECTED[mode])
 if mode=='multistream':assert metrics['kernel_union_ns']==24 and metrics['kernel_duration_sum_ns']==96
 if'graph'in mode:assert metrics['graph_nodes']==3 and metrics['graph_replays']==4
 if mode=='captured_graph':assert metrics['capture_only_api_calls']==3

@pytest.mark.parametrize('change',['missing-kernel','extra-kernel','duplicate','unmatched-correlation','wrong-context','wrong-stream','second-device','zero-start','negative-time','inverted-time','float-time','bool-id','before-first-cuda','late-kernel','unmatched-launch','failed-launch','duplicate-launch','unknown-field','raw-kernel-name','capture-in-eager','wrong-graph-mode','clock-order'])
def test_invalid_launch_timing_coverage_and_data_disclosure_fail_closed(change):
 data=control_activity();kernel=data['kernels'][0];launch=data['launches'][0]
 if change=='missing-kernel':data['kernels'].pop()
 elif change=='extra-kernel':data['kernels'].append(copy.deepcopy(kernel))
 elif change=='duplicate':data['kernels'][1]=copy.deepcopy(kernel)
 elif change=='unmatched-correlation':kernel['correlation_id']=999
 elif change=='wrong-context':kernel['context_id']=2
 elif change=='wrong-stream':kernel['stream_id']=99
 elif change=='second-device':kernel['device_id']=1
 elif change=='zero-start':kernel['start_ns']=0
 elif change=='negative-time':kernel['start_ns']=-1
 elif change=='inverted-time':kernel['end_ns']=kernel['start_ns']
 elif change=='float-time':kernel['start_ns']=10.0
 elif change=='bool-id':kernel['correlation_id']=True
 elif change=='before-first-cuda':kernel['start_ns']=2
 elif change=='late-kernel':kernel['end_ns']=3001
 elif change=='unmatched-launch':data['launches'].append({**launch,'correlation_id':999})
 elif change=='failed-launch':launch['result']=1
 elif change=='duplicate-launch':data['launches'][1]=copy.deepcopy(launch)
 elif change=='unknown-field':kernel['unexpected']=1
 elif change=='raw-kernel-name':kernel['name']='Private upstream kernel name must never be accepted.'
 elif change=='capture-in-eager':launch['capture_active']=True
 elif change=='wrong-graph-mode':data['mode']='unrecognized'
 else:data['clock']['final_sync_ns']=4
 with pytest.raises(receipt.Refused):receipt.activity_metrics(**data)

@pytest.mark.parametrize('change',['missing-node','duplicate-node','unknown-node','unknown-graph','duplicate-node-in-replay','node-appears-only-three-times','fifth-replay','capture-as-execution','missing-capture-call','wrong-node-type','missing-exec','wrong-node-budget'])
def test_graph_replay_requires_all_three_registered_nodes_on_all_four_launches(change):
 data=control_activity('captured_graph')
 if change=='missing-node':data['graph_nodes'].pop()
 elif change=='duplicate-node':data['graph_nodes'].append(copy.deepcopy(data['graph_nodes'][0]))
 elif change=='unknown-node':data['kernels'][0]['graph_node_id']=999
 elif change=='unknown-graph':data['kernels'][0]['graph_id']=999
 elif change=='duplicate-node-in-replay':data['kernels'][1]['graph_node_id']=100
 elif change=='node-appears-only-three-times':data['kernels'][-1]['graph_node_id']=100
 elif change=='fifth-replay':data['kernels'][-1]['correlation_id']=5
 elif change=='capture-as-execution':data['launches'][-1]['capture_active']=False
 elif change=='missing-capture-call':data['launches'].pop()
 elif change=='wrong-node-type':data['graph_nodes'][0]['node_type']=1
 elif change=='missing-exec':data['launches'][0]['graph_exec_id']=0
 else:data['launches'][0]['expected_nodes']=4
 with pytest.raises(receipt.Refused):receipt.activity_metrics(**data)

def test_multistream_requires_actual_four_by_eight_instead_of_only_total_count():
 data=control_activity('multistream')
 for launch in data['launches']:launch['stream_id']=20
 for kernel in data['kernels']:kernel['stream_id']=20
 with pytest.raises(receipt.Refused,match='EXACT_FOUR_STREAMS_EIGHT_KERNELS'):receipt.activity_metrics(**data)

def drop_reads():
 return [{'ordinal':0,'context_id':0,'stream_id':0,'value':7,'status':0},
         {'ordinal':1,'context_id':0,'stream_id':0,'value':0,'status':0},
         {'ordinal':2,'context_id':0,'stream_id':0,'value':2,'status':0},
         {'ordinal':3,'context_id':0,'stream_id':0,'value':0,'status':0}]

def test_drop_counter_reset_observations_are_accumulated_not_replaced_by_final_zero():
 metrics=receipt.accumulated_drops(drop_reads(),9)
 assert metrics=={'dropped_total':9,'drop_counter_reads':4,'observed_drop_queues':1}
 with pytest.raises(receipt.Refused):receipt.accumulated_drops(drop_reads(),0)

@pytest.mark.parametrize('change',['missing','duplicate-ordinal','reordered','failed-api','float-value','bool-value','negative-value','overflow','no-global','wrong-total','unknown-field'])
def test_bad_or_incomplete_drop_observations_fail_closed(change):
 rows=drop_reads();total=9
 if change=='missing':rows=[]
 elif change=='duplicate-ordinal':rows[1]['ordinal']=0
 elif change=='reordered':rows.reverse()
 elif change=='failed-api':rows[0]['status']=1
 elif change=='float-value':rows[0]['value']=7.0
 elif change=='bool-value':rows[0]['value']=True
 elif change=='negative-value':rows[0]['value']=-1
 elif change=='overflow':rows[0]['value']=receipt.UINT64;total=receipt.UINT64+2
 elif change=='no-global':rows[2]['context_id']=rows[3]['context_id']=1
 elif change=='wrong-total':total=7
 else:rows[0]['raw_error_text']='Unknown strings may contain private content.'
 with pytest.raises(receipt.Refused):receipt.accumulated_drops(rows,total)

def full_control(mode='eager'):
 expected={'schema_version':'tulshe-cupti-control-expectations-v1','build_id':'synthetic-cpu-control',
   'source_sha256':'a'*64,'sdk_verified_sha256':'b'*64,'crt_supplement_sha256':'d'*64,'binary_sha256':'c'*64,
   'runtime_image_digest':'sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6',
   'gpu_uuid':'GPU-11111111-2222-3333-4444-555555555555','driver_version':13000}
 activity=control_activity(mode if mode not in {'drop','subscriber_conflict'}else'eager');clock=activity['clock']
 clock.update(clock='cupti-nanoseconds',monotonic_start_ns=1000000000,monotonic_finish_ns=2000000000,
   collector_started_before_cuda=True,native_sync_confirmed=True,final_flush_confirmed=True,subscriber_exclusive=True,cancelled=False,write_error=False)
 record={key:expected[key]for key in ('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest')}
 record.update(schema_version=receipt.SCHEMA,mode=mode,process_id=1234,expected_kernel_executions=receipt.EXPECTED[mode],
   device_counter=receipt.EXPECTED[mode],observed_kernel_events=len(activity['kernels']),kernels=activity['kernels'],launches=activity['launches'],graph_nodes=activity['graph_nodes'],
   sdk={'cupti_package':'12.8.90','runtime_package':'12.8.90','header_api_version':26,'loaded_api_version':26,
        'cupti_record_text_sha256':'09e77d128dda359554c8763781f7bc28ceb8b171c988518a10735141b1006f2e',
        'runtime_record_text_sha256':'39ce4c2e0abd753a3ad9a4b74532107341f968fb0bb7d52637a2223e29250e64'},
   hardware={'gpu_uuid':expected['gpu_uuid'],'physical_device':4,'logical_device':0,'device_observed':True,'driver_version':13000,'compute_major':8,'compute_minor':0},
   lifecycle=clock,buffers={'pool_count':8,'buffer_bytes':1024**2,'requested':1,'handed_out':1,'returned':1,'outstanding':0,'denied':0,'completion_callbacks':1},
   dropped_total=0,drop_reads=[{'ordinal':i,'context_id':0,'stream_id':0,'value':0,'status':0}for i in range(4)],
   buffer_completions=[{'ordinal':0,'context_id':0,'stream_id':0,'drop_read_ordinal':0,'valid_bytes':1234}],final_drop_read_ordinals=[1,2,3],
   api_results=[{'ordinal':i,'operation':name,'status':0}for i,name in enumerate(receipt.REQUIRED_APIS+('TIMESTAMP_ERROR',)*(2 if mode=='subscriber_conflict'else 4)+(('GRAPH_EXEC_ID_ERROR',)if'graph'in mode else()))],
   tail_flush={'kernel_events_before':0,'returned_before':0,'kernel_events_after_normal':len(activity['kernels']),'returned_after_normal':1},
   invalid_records=0,zero_timestamps=0,parser_errors=0,unknown_activity_kinds=0,late_launches=0,unsupported_launch_modes=0,subscriber_conflict_status=-1,
   errors=[],control_passed=True,control_capture_complete=True,full_request_kernel_time_established=False,
   qualified_control_kernel_union_ns=receipt.union_ns([(k['start_ns'],k['end_ns'])for k in activity['kernels']]))
 if mode=='drop':
  record.update(kernels=[],observed_kernel_events=0,launches=[{**row,'stream_id':20}for row in control_activity('multistream')['launches']],errors=['INTENTIONAL_BUFFER_DENIAL'],
    control_capture_complete=False,qualified_control_kernel_union_ns=None,dropped_total=9,
    buffers={'pool_count':8,'buffer_bytes':1024**2,'requested':2,'handed_out':0,'returned':0,'outstanding':0,'denied':2,'completion_callbacks':0},
    buffer_completions=[],drop_reads=[{'ordinal':i,'context_id':0,'stream_id':0,'value':9 if i==0 else 0,'status':0}for i in range(3)],
    final_drop_read_ordinals=[0,1,2],tail_flush={'kernel_events_before':0,'returned_before':0,'kernel_events_after_normal':0,'returned_after_normal':0})
 if mode=='subscriber_conflict':
  record.update(kernels=[],launches=[],observed_kernel_events=0,subscriber_conflict_status=39,control_capture_complete=False,qualified_control_kernel_union_ns=None,
    hardware={**record['hardware'],'device_observed':False,'driver_version':0,'compute_major':0,'compute_minor':0},
    lifecycle={**clock,'first_cuda_ns':0,'final_sync_ns':0,'native_sync_confirmed':False},
    buffers={'pool_count':8,'buffer_bytes':1024**2,'requested':0,'handed_out':0,'returned':0,'outstanding':0,'denied':0,'completion_callbacks':0},
    buffer_completions=[],drop_reads=[{'ordinal':i,'context_id':0,'stream_id':0,'value':0,'status':0}for i in range(3)],final_drop_read_ordinals=[0,1,2],
    tail_flush={'kernel_events_before':0,'returned_before':0,'kernel_events_after_normal':0,'returned_after_normal':0})
 outcome={'schema_version':'tulshe-cupti-control-run-v1','mode':mode,'binary_sha256':expected['binary_sha256'],'receipt_sha256':receipt.sha(receipt.packed(record)),
          'exit_code':0,'timed_out':False,'signal':None,'output_fsync_confirmed':True,'exclusive_root_custody':True,'physical_device':4,
          'gpu_uuid_before':expected['gpu_uuid'],'gpu_uuid_after':expected['gpu_uuid']}
 return record,expected,outcome

def verify_bundle(bundle,reseal=True):
 record,expected,outcome=bundle;rawsha=receipt.sha(receipt.packed(record))
 if reseal:outcome['receipt_sha256']=rawsha
 return receipt.verify_record(record,expected,outcome,rawsha)

@pytest.mark.parametrize('mode',list(receipt.EXPECTED))
def test_complete_positive_and_actually_failing_negative_controls_have_distinct_results(mode):
 proof=verify_bundle(full_control(mode));negative=mode in {'drop','subscriber_conflict'}
 assert proof['passed']is True and proof['negative_control_expected_and_verified']is negative
 assert proof['control_capture_complete']is (not negative)
 assert proof['full_request_kernel_time_established']is proof['batched_request_attribution']is False
 assert proof['actual_fiat_cost']is None and proof['cryptographic_origin_authenticated']is False
 assert (proof['metrics']is None)is negative

@pytest.mark.parametrize('change',['source','build','sdk-pin','image','sdk-abi13','sdk-float','uuid','physical0','logical1','device-unobserved','driver','not-a100','device-counter','float-counter','observed-count','invalid','zero-timestamp','parser','unknown-kind','late-launch','unsupported','errors','unknown-top','raw-prompt','cancelled','write-error','not-synchronized','not-drained','not-exclusive','late-start','clock-mismatch','watchdog','qualified-union','full-request','producer-not-passed','complete-false','tail-accounting'])
def test_unqualified_producer_claims_never_override_independent_control_acceptance(change):
 bundle=full_control();record,expected,outcome=bundle
 if change in {'source','build','sdk-pin','image'}:record[{'source':'source_sha256','build':'build_id','sdk-pin':'sdk_verified_sha256','image':'runtime_image_digest'}[change]]='changed'
 elif change=='sdk-abi13':record['sdk']['header_api_version']=130001
 elif change=='sdk-float':record['sdk']['loaded_api_version']=26.0
 elif change=='uuid':record['hardware']['gpu_uuid']='GPU-99999999-2222-3333-4444-555555555555'
 elif change=='physical0':record['hardware']['physical_device']=0
 elif change=='logical1':record['hardware']['logical_device']=1
 elif change=='device-unobserved':record['hardware']['device_observed']=False
 elif change=='driver':record['hardware']['driver_version']=12080
 elif change=='not-a100':record['hardware']['compute_major']=9
 elif change=='device-counter':record['device_counter']=15
 elif change=='float-counter':record['expected_kernel_executions']=16.0
 elif change=='observed-count':record['observed_kernel_events']=15
 elif change in {'invalid','zero-timestamp','parser','unknown-kind','late-launch','unsupported'}:record[{'invalid':'invalid_records','zero-timestamp':'zero_timestamps','parser':'parser_errors','unknown-kind':'unknown_activity_kinds','late-launch':'late_launches','unsupported':'unsupported_launch_modes'}[change]]=1
 elif change=='errors':record['errors']=['CUDA_API_ERROR']
 elif change=='unknown-top':record['unexpected']=1
 elif change=='raw-prompt':record['prompt']='Private content must not enter the technical schema.'
 elif change in {'cancelled','write-error','not-synchronized','not-drained','not-exclusive','late-start'}:record['lifecycle'][{'cancelled':'cancelled','write-error':'write_error','not-synchronized':'native_sync_confirmed','not-drained':'final_flush_confirmed','not-exclusive':'subscriber_exclusive','late-start':'collector_started_before_cuda'}[change]]=change in {'cancelled','write-error'}
 elif change=='clock-mismatch':record['lifecycle']['clock']='monotonic-host'
 elif change=='watchdog':record['lifecycle']['monotonic_finish_ns']=record['lifecycle']['monotonic_start_ns']+180000000001
 elif change=='qualified-union':record['qualified_control_kernel_union_ns']+=1
 elif change=='full-request':record['full_request_kernel_time_established']=True
 elif change=='producer-not-passed':record['control_passed']=False
 elif change=='complete-false':record['control_capture_complete']=False
 else:record['tail_flush']['kernel_events_after_normal']=17
 with pytest.raises(receipt.Refused):verify_bundle(bundle)

@pytest.mark.parametrize('change',['exit-error','interrupted','timeout','unfsynced','no-custody','wrong-binary','wrong-mode','wrong-output-sha','hardware-changed','wrong-device'])
def test_external_root_outcome_is_mandatory_for_write_error_and_interruption_fail_closed(change):
 bundle=full_control();outcome=bundle[2]
 if change=='exit-error':outcome['exit_code']=74
 elif change=='interrupted':outcome['signal']=15
 elif change=='timeout':outcome['timed_out']=True
 elif change=='unfsynced':outcome['output_fsync_confirmed']=False
 elif change=='no-custody':outcome['exclusive_root_custody']=False
 elif change=='wrong-binary':outcome['binary_sha256']='d'*64
 elif change=='wrong-mode':outcome['mode']='tail'
 elif change=='wrong-output-sha':outcome['receipt_sha256']='e'*64
 elif change=='hardware-changed':outcome['gpu_uuid_after']='GPU-99999999-2222-3333-4444-555555555555'
 else:outcome['physical_device']=0
 with pytest.raises(receipt.Refused):verify_bundle(bundle,reseal=False)

@pytest.mark.parametrize('change',['final-zero-hides-drop','denied-with-zero-drops','dropped-with-no-denial','complete-true','qualified-time','wrong-error','negative-as-positive'])
def test_drop_control_requires_real_loss_and_never_grants_complete_capture(change):
 bundle=full_control('drop');record=bundle[0]
 if change=='final-zero-hides-drop':record['dropped_total']=0
 elif change=='denied-with-zero-drops':
  record['dropped_total']=0
  for read in record['drop_reads']:read['value']=0
 elif change=='dropped-with-no-denial':record['buffers']['denied']=record['buffers']['requested']=0
 elif change=='complete-true':record['control_capture_complete']=True
 elif change=='qualified-time':record['qualified_control_kernel_union_ns']=1
 elif change=='wrong-error':record['errors']=['HOST_POOL_EXHAUSTED']
 else:record['mode']='multistream';bundle[2]['mode']='multistream'
 with pytest.raises(receipt.Refused):verify_bundle(bundle)

@pytest.mark.parametrize('change',['unlinked-return','duplicate-drop-read','non-global-completion','missing-final-read','wrong-final-order','outstanding','unaccounted-request','lost-completion','failed-api','missing-api','reordered-final-api','untrusted-api-text'])
def test_buffer_drop_finalization_and_api_ledgers_must_close(change):
 bundle=full_control();record=bundle[0]
 if change=='unlinked-return':record['buffer_completions'][0]['drop_read_ordinal']=99
 elif change=='duplicate-drop-read':record['final_drop_read_ordinals'][0]=0
 elif change=='non-global-completion':record['buffer_completions'][0]['context_id']=1
 elif change=='missing-final-read':record['drop_reads'].pop()
 elif change=='wrong-final-order':record['final_drop_read_ordinals'].reverse()
 elif change=='outstanding':record['buffers']['outstanding']=1
 elif change=='unaccounted-request':record['buffers']['requested']=2
 elif change=='lost-completion':record['buffer_completions']=[]
 elif change=='failed-api':record['api_results'][0]['status']=1
 elif change=='missing-api':record['api_results'].pop()
 elif change=='reordered-final-api':record['api_results'][16]['operation'],record['api_results'][15]['operation']=record['api_results'][15]['operation'],record['api_results'][16]['operation']
 else:record['api_results'][0]['operation']='Private arbitrary diagnostic text'
 with pytest.raises(receipt.Refused):verify_bundle(bundle)

def test_tail_control_must_prove_a_previously_unreturned_kernel_arrives_during_normal_flush():
 bundle=full_control('tail');record=bundle[0]
 record['tail_flush'].update(kernel_events_before=1,returned_before=1)
 with pytest.raises(receipt.Refused,match='ACTUAL_TAIL_KERNEL_DELIVERED_BY_NORMAL_FINAL_FLUSH'):verify_bundle(bundle)

def test_cloned_graph_activity_requires_authentic_resource_original_node_links():
 data=control_activity('explicit_graph')
 data['graph_nodes'].extend({'graph_id':20,'node_id':200+i,'original_node_id':100+i,'node_type':0,'cloned':True}for i in range(3))
 for kernel in data['kernels']:kernel['graph_id']=20;kernel['graph_node_id']+=100
 assert receipt.activity_metrics(**data)['kernel_events']==12
 data['graph_nodes'][-1]['original_node_id']=999
 with pytest.raises(receipt.Refused,match='CLONED_NODE_HAS_ONE_ORIGINAL_SOURCE'):receipt.activity_metrics(**data)

def test_graph_executable_identifier_zero_is_not_assumed_invalid_by_unsigned_id_api():
 # CUPTI documents graphExecId as uint32; unlike kernel.graphId, it does not
 # reserve zero as a non-graph sentinel. One successful query and one stable
 # executable still have to join all four graph launches.
 bundle=full_control('explicit_graph')
 for launch in bundle[0]['launches']:launch['graph_exec_id']=0
 assert verify_bundle(bundle)['metrics']['graph_replays']==4
 bundle[0]['launches'][0]['graph_exec_id']=99
 with pytest.raises(receipt.Refused):verify_bundle(bundle)


def test_cli_accepts_only_pinned_private_inputs_and_never_overwrites_existing_output(tmp_path,capsys):
 tmp_path.chmod(0o700);record,expected,outcome=full_control('tail')
 values={'record':record,'expected':expected,'outcome':outcome};paths={}
 for key,value in values.items():
  path=tmp_path/(key+'.json');path.write_bytes(receipt.packed(value));path.chmod(0o600);paths[key]=path
 output=tmp_path/'independent.json'
 args=['--receipt',str(paths['record']),'--receipt-sha256',receipt.sha(paths['record'].read_bytes()),
       '--expected',str(paths['expected']),'--expected-sha256',receipt.sha(paths['expected'].read_bytes()),
       '--root-run',str(paths['outcome']),'--root-run-sha256',receipt.sha(paths['outcome'].read_bytes()),'--output',str(output)]
 receipt.main(args);proof=receipt.strict_json(output.read_bytes())
 assert proof['passed']is True and proof['cuda_library_loads']==proof['subprocess_service_http_or_sql_calls']==0
 original=output.read_bytes()
 with pytest.raises(FileExistsError):receipt.main(args)
 assert output.read_bytes()==original

def test_cli_hash_mismatch_refuses_before_any_result_publication(tmp_path):
 tmp_path.chmod(0o700);path=tmp_path/'tampered.json';path.write_bytes(b'{"numeric_only":1}');path.chmod(0o600)
 with pytest.raises(receipt.Refused,match='EXACT_PRIVATE_DOCUMENT_SHA256'):receipt.pinned_document(path,'0'*64)

def test_graph_nodes_can_execute_on_internal_streams_without_changing_launch_ordering_stream():
 bundle=full_control('explicit_graph')
 for kernel in bundle[0]['kernels']:kernel['stream_id']=40+(kernel['graph_node_id']-100)
 assert verify_bundle(bundle)['metrics']['distinct_streams']==3
 # Context/correlation and authenticated node membership still must match.
 bundle[0]['kernels'][0]['correlation_id']=999
 with pytest.raises(receipt.Refused):verify_bundle(bundle)

def test_graph_executable_number_is_never_an_implicit_graph_resource_alias():
 bundle=full_control('explicit_graph')
 for kernel in bundle[0]['kernels']:kernel['graph_id']=99
 assert all(launch['graph_exec_id']==99 for launch in bundle[0]['launches'])
 with pytest.raises(receipt.Refused,match='KERNEL_GRAPH_NODE_HAS_AUTHENTIC_RESOURCE_RECORD'):verify_bundle(bundle)

@pytest.mark.parametrize('field,value',[('context_id',1<<32),('stream_id',1<<32),('correlation_id',1<<32),('graph_id',1<<32),('grid_id',1<<63)])
def test_kernel_numeric_fields_fit_the_authenticated_kernel9_abi(field,value):
 data=control_activity();data['kernels'][0][field]=value
 with pytest.raises(receipt.Refused,match='EXACT_CUPTI_NUMERIC_KERNEL_ABI'):receipt.activity_metrics(**data)
