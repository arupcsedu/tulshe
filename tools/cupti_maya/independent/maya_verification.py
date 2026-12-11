"""Independent CPU-only Maya request candidate. No complete model authority.

Inputs are private numeric records, external pins and independent root custody.
No Torch/CUDA/library/application import or resource lifecycle exists here.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,re,stat,types
from pathlib import Path

HERE=Path(__file__).resolve().parent;C=HERE.parent.parent
BASE_SHA='a8439230f76f754ee037ab7719fa8676bcee6c013fc97a0ec6d9439514578048'
MAX_BYTES=1024**3
def sha(raw):return hashlib.sha256(raw).hexdigest()
def load(path,name,wanted=None):
 raw=base.source_bytes(path)if'base'in globals()else path.read_bytes()
 if wanted is not None and sha(raw)!=wanted:raise RuntimeError('PINNED_INDEPENDENT_SOURCE_CHANGED')
 module=types.ModuleType(name);module.__file__=str(path);exec(compile(raw,str(path),'exec'),module.__dict__)
 if sha(base.source_bytes(path)if'base'in globals()else path.read_bytes())!=sha(raw):raise RuntimeError('SOURCE_CHANGED_DURING_INDEPENDENT_IMPORT')
 module.__loaded_source_sha256__=sha(raw);return module
base=load(C/'cupti_control/receipt.py','frozen_request_io_and_outcome',BASE_SHA)
if sha(base.source_bytes(C/'cupti_control/receipt.py'))!=BASE_SHA:raise RuntimeError('PUBLIC_BASE_SOURCE_CUSTODY_CHANGED')
numeric=load(HERE/'maya_numeric.py','independent_request_hash_joins')
NUMERIC_SOURCE_SHA=numeric.__loaded_source_sha256__;VERIFIER_SOURCE_SHA=sha(Path(__file__).read_bytes())
Refused=numeric.Refused;need=numeric.need;integer=numeric.integer;exact=numeric.exact;packed=base.packed
TOP_KEYS=('schema_version','mode','build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest','process_scope','request','sdk','runtime_api','hardware','process_id',
 'expected_kernel_executions','observed_kernel_events','lifecycle','closing','atexit_registration','observer_references','stages','values','buffers','dropped_total','drop_reads','buffer_completions','final_drop_read_ordinals',
 'tail_flush','api_results','invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes','errors',
 'node_type_policy','copy_activity_collected','copy_intervals_excluded_from_kernel_union','raw_resource_observations','creator_provenance','source_authority','kernels','launches','graph_nodes','graph_instantiations','index','model_attribution','supported_host_kernel_trace_complete','full_request_kernel_time_established','model_request_qualified','total_physical_gpu_work_established','scope')
CLOSING_KEYS=('python_status', 'main_returned', 'observer_primary_retains', 'observer_primary_releases', 'observer_references_outstanding', 'runtime_owned_references_modified', 'primary_reset_attempted', 'driver_probe_api', 'driver_probe_status', 'expected_driver_shutdown_status', 'post_close_launch_guard', 'context_id', 'contexts_created', 'contexts_destroyed')
LIFECYCLE_KEYS=('clock', 'collector_start_ns', 'first_cuda_ns', 'driver_shutdown_ns', 'collector_finish_ns', 'monotonic_start_ns', 'monotonic_finish_ns', 'collector_started_before_cuda', 'driver_shutdown_observed', 'final_flush_confirmed', 'subscriber_exclusive', 'cancelled', 'write_error')
SDK_KEYS=('cupti_package','runtime_package','header_api_version','loaded_api_version')
API_SINGLE=('SUBSCRIBE_FAILED', 'CUPTI_VERSION_ERROR', 'REGISTER_CALLBACKS_FAILED', 'ENABLE_DRIVER_CALLBACKS_FAILED', 'ENABLE_RESOURCE_CALLBACKS_FAILED', 'ENABLE_RUNTIME_CALLBACKS_FAILED', 'SET_DEVICE_BUFFER_FAILED', 'SET_DEVICE_POOL_LIMIT_FAILED', 'ENABLE_KERNEL_FAILED', 'ENABLE_DRIVER_ACTIVITY_FAILED', 'ENABLE_RUNTIME_ACTIVITY_FAILED', 'DRIVER_INIT_ERROR', 'DRIVER_VERSION_ERROR', 'DRIVER_DEVICE_COUNT_ERROR', 'DRIVER_DEVICE_ERROR', 'DRIVER_DEVICE_NAME_ERROR', 'DRIVER_COMPUTE_MAJOR_ERROR', 'DRIVER_COMPUTE_MINOR_ERROR', 'DRIVER_UUID_ERROR', 'DRIVER_PRIMARY_RETAIN_ERROR', 'DRIVER_PRIMARY_RELEASE_ERROR', 'NORMAL_FLUSH_FAILED', 'FORCED_FLUSH_FAILED', 'DISABLE_KERNEL_FAILED', 'DISABLE_DRIVER_FAILED', 'DISABLE_RUNTIME_FAILED', 'TERMINAL_FLUSH_FAILED')
API_DYNAMIC=('TIMESTAMP_ERROR', 'RESOURCE_CONTEXT_ID_ERROR', 'STREAM_ID_ERROR', 'RUNTIME_STREAM_ID_ERROR', 'GRAPH_ID_ERROR', 'GRAPH_NODE_ID_ERROR', 'GRAPH_ORIGINAL_NODE_ID_ERROR', 'GRAPH_EXEC_ID_ERROR','CREATOR_STREAM_ID_ERROR','CREATOR_CONTEXT_ID_ERROR','RUNTIME_CONTEXT_ID_ERROR')

def strict_json(raw):
 need(type(raw)is bytes and 0<len(raw)<=MAX_BYTES,'BOUNDED_REQUEST_JSON_REQUIRED')
 def pairs(rows):
  value={}
  for key,item in rows:need(key not in value,'DUPLICATE_REQUEST_JSON_KEY');value[key]=item
  return value
 try:return json.loads(raw.decode('utf8','strict'),object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(Refused('NONFINITE_REQUEST_JSON')))
 except(UnicodeDecodeError,json.JSONDecodeError,RecursionError):raise Refused('INVALID_REQUEST_JSON')from None
def private_bytes(path):
 path=Path(path);need(path.is_absolute()and path.resolve()==path,'CANONICAL_PRIVATE_REQUEST_EVIDENCE')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as handle:
  before=os.fstat(handle.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
   and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=MAX_BYTES,'OWNED_BOUNDED0600_REQUEST_EVIDENCE')
  raw=handle.read(MAX_BYTES+1);after=os.fstat(handle.fileno());linked=path.lstat();fields=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
  need(tuple(getattr(before,k)for k in fields)==tuple(getattr(after,k)for k in fields)==tuple(getattr(linked,k)for k in fields)
       and len(raw)==before.st_size,'REQUEST_EVIDENCE_CHANGED');return raw
def document(path,digest):
 raw=private_bytes(path);need(type(digest)is str and re.fullmatch('[a-f0-9]{64}',digest)and sha(raw)==digest,'EXACT_REQUEST_INPUT_SHA256')
 return strict_json(raw)

def loss_buffers(record):
 b=record['buffers'];exact(b,base.BUFFER_KEYS,'CLOSED_REQUEST_ACTIVITY_BUFFER_SCHEMA')
 for key in base.BUFFER_KEYS:integer(b[key],'EXACT_BUFFER_COUNT',0,1<<40)
 need(b['pool_count']==8 and b['buffer_bytes']==4*1024**2 and b['requested']==b['handed_out']+b['denied']
      and b['handed_out']==b['returned']+b['outstanding']and b['denied']==b['outstanding']==0
      and b['completion_callbacks']==b['returned']and b['returned']>0,'CLOSED_ZERO_LOSS_PINNED_REQUEST_BUFFER_POOL')
 reads=record['drop_reads'];completions=record['buffer_completions'];finals=record['final_drop_read_ordinals']
 numeric.bounded(reads,4096,'BOUNDED_REQUEST_DROP_READS');numeric.bounded(completions,4096,'BOUNDED_REQUEST_BUFFER_COMPLETIONS')
 need(1<=len(reads)and len(completions)==b['returned'],'EVERY_RETURNED_BUFFER_ACCOUNTED')
 total=0
 for ordinal,row in enumerate(reads):
  exact(row,base.DROP_KEYS,'CLOSED_REQUEST_DROP_READ_SCHEMA')
  for key in base.DROP_KEYS:integer(row[key],'EXACT_DROP_READ_INTEGER')
  need(row['ordinal']==ordinal and row['status']==0 and row['context_id']==row['stream_id']==0,'ORDERED_SUCCESSFUL_GLOBAL_DROP_READ')
  total+=row['value'];need(total<=numeric.UINT64,'DROP_RESET_ACCUMULATION_OVERFLOW')
 integer(record['dropped_total'],'EXACT_DROPPED_TOTAL');need(total==record['dropped_total']==0,'ALL_RESET_DROP_COUNTS_ACCUMULATED_ZERO')
 linked=set()
 for ordinal,row in enumerate(completions):
  exact(row,base.COMPLETION_KEYS,'CLOSED_REQUEST_BUFFER_COMPLETION_SCHEMA')
  for key in base.COMPLETION_KEYS:integer(row[key],'EXACT_BUFFER_COMPLETION_INTEGER')
  index=row['drop_read_ordinal'];need(row['ordinal']==ordinal and row['context_id']==row['stream_id']==0 and row['valid_bytes']<=b['buffer_bytes']
   and index<len(reads)and index not in linked,'EACH_BUFFER_JOINS_ONE_DISTINCT_RESET_DROP_READ');linked.add(index)
 need(type(finals)is list and len(finals)==3 and all(type(i)is int and 0<=i<len(reads)for i in finals)
      and finals==sorted(set(finals))and set(finals)==set(range(len(reads)))-linked and finals[-1]==len(reads)-1,
      'THREE_FINAL_NORMAL_FORCED_TERMINAL_DROP_READS')
 tail=record['tail_flush'];exact(tail,('kernel_events_before','returned_before','kernel_events_after_normal','returned_after_normal'),'CLOSED_FINAL_BUFFER_OBSERVATIONS')
 for value in tail.values():integer(value,'EXACT_FINAL_BUFFER_OBSERVATION')
 need(tail['kernel_events_before']<=tail['kernel_events_after_normal']<=record['observed_kernel_events']
      and tail['returned_before']<=tail['returned_after_normal']<=b['returned'],'MONOTONIC_FINAL_FLUSH_OBSERVATIONS')
 return {'dropped_total':0,'reset_drop_reads':len(reads),'returned_buffers':b['returned'],'buffer_completions':len(completions),'final_drop_reads':3}

def api_results(record,joins):
 rows=record['api_results'];numeric.bounded(rows,128,'BOUNDED_STATIC_REQUEST_API_AGGREGATES');counts={};positions={}
 for ordinal,row in enumerate(rows):
  exact(row,('operation','calls','failures','last_status'),'CLOSED_REQUEST_API_AGGREGATE')
  op=row['operation'];need(type(op)is str and op in API_SINGLE+API_DYNAMIC and op not in counts,'UNIQUE_KNOWN_STATIC_API_OPERATION')
  for key in ('calls','failures','last_status'):integer(row[key],'EXACT_API_AGGREGATE_INTEGER')
  need(row['calls']>0 and row['failures']==row['last_status']==0,'ALL_RECORDED_CUDA_CUPTI_APIS_SUCCEEDED')
  counts[op]=row['calls'];positions[op]=ordinal
 need(all(counts.get(name)==1 for name in API_SINGLE),'ALL_REQUIRED_SETUP_CLOSE_AND_DRAIN_APIS_SUCCEEDED_ONCE')
 need(counts.get('TIMESTAMP_ERROR')==5+len(record['stages'])+len(record['values'])+len(record['observer_references']),'EVERY_NATIVE_CAPTURE_CLOCK_OBSERVATION_SUCCEEDED')
 need(counts.get('CREATOR_STREAM_ID_ERROR',0)==2*len(record['creator_provenance']['frames']),'TWO_CREATOR_CAPTURE_STREAM_QUERIES_PER_FRAME')
 need(counts.get('STREAM_ID_ERROR')==len(record['launches'])
      and counts.get('RUNTIME_STREAM_ID_ERROR',0)==joins['launch_aliases']['nested_runtime_enqueue_calls']
      and counts.get('RESOURCE_CONTEXT_ID_ERROR')==record['closing']['contexts_created']+record['closing']['contexts_destroyed'],
      'ALL_ENQUEUE_STREAM_AND_CONTEXT_RESOURCE_QUERIES_SUCCEEDED')
 resources=len(record['graph_nodes'])+sum(n['cloned_sequence']>0 for n in record['graph_nodes']);clones=sum(n['cloned_sequence']>0 for n in record['graph_nodes'])
 need(counts.get('GRAPH_NODE_ID_ERROR',0)==resources and counts.get('GRAPH_ORIGINAL_NODE_ID_ERROR',0)==clones,'EVERY_CREATED_AND_CLONED_RESOURCE_IDENTITY_QUERY')
 helper_calls=counts.get('GRAPH_EXEC_ID_ERROR',0)
 need(len(record['graph_instantiations'])<=helper_calls<=len(record['graph_instantiations'])+record['runtime_api']['entry_callbacks']
  and counts.get('GRAPH_ID_ERROR',0)==resources+helper_calls,'EXACT_RESOURCE_AND_BOUNDED_INSTANTIATION_WRAPPER_GRAPH_QUERIES')
 need(0<=counts.get('RUNTIME_CONTEXT_ID_ERROR',0)<=joins['launch_aliases']['nested_runtime_enqueue_calls'],'BOUNDED_RUNTIME_CONTEXT_UID_FALLBACK_QUERIES')
 need(0<=counts.get('CREATOR_CONTEXT_ID_ERROR',0)<=2*len(record['creator_provenance']['frames']),'BOUNDED_CREATOR_CONTEXT_UID_FALLBACK_QUERIES')
 ordered=('SUBSCRIBE_FAILED','REGISTER_CALLBACKS_FAILED','ENABLE_DRIVER_CALLBACKS_FAILED','ENABLE_RESOURCE_CALLBACKS_FAILED','ENABLE_RUNTIME_CALLBACKS_FAILED',
  'ENABLE_KERNEL_FAILED','ENABLE_DRIVER_ACTIVITY_FAILED','ENABLE_RUNTIME_ACTIVITY_FAILED','NORMAL_FLUSH_FAILED','FORCED_FLUSH_FAILED','DISABLE_KERNEL_FAILED','DISABLE_DRIVER_FAILED','DISABLE_RUNTIME_FAILED','TERMINAL_FLUSH_FAILED')
 need(all(positions[a]<positions[b]for a,b in zip(ordered,ordered[1:])),'ORDERED_SETUP_AND_ACTIVITY_DRAIN_AGGREGATE_FIRST_OCCURRENCES')
 return {'unique_successful_api_operations':len(rows),'all_required_single_operations':len(API_SINGLE),'callback_domains_retained_for_post_close_guard':True}

def request_and_process_pins(record,expected,clock):
 keys=('input_sha256','assets_sha256','poison_sha256','input_size_bytes','stock_source_adapter_sha256')
 exact(expected,('schema_version',*keys),'CLOSED_MAYA_INPUT_EXPECTATIONS_SCHEMA')
 need(expected['schema_version']=='tulshe-indexed-maya-input-expectations-v1','MAYA_INPUT_EXPECTATIONS_VERSION')
 actual=record['request'];exact(actual,(*keys,'envelope_fields','input_sealed_before_cuda'),'CLOSED_SEALED_MAYA_REQUEST_SCHEMA')
 for name in keys:
  if name=='input_size_bytes':integer(expected[name],'BOUNDED_EXTERNALLY_PINNED_INPUT_SIZE',1,16000);integer(actual[name],'BOUNDED_SEALED_INPUT_SIZE',1,16000)
  else:
   need(type(expected[name])is str and re.fullmatch('[a-f0-9]{64}',expected[name])and type(actual[name])is str,'EXACT_MAYA_INPUT_SOURCE_SHA256')
  need(actual[name]==expected[name],'EXTERNAL_INPUT_ASSETS_POISON_AND_ADAPTER_PINS_MATCH')
 need(actual['envelope_fields']==['body','gpu_uuid']and actual['input_sealed_before_cuda']is True,'EXACT_MAYA_ENVELOPE_SEALED_BEFORE_CUDA')
 scope=record['process_scope'];flags=('tsync_applied','private_pid1_single_tgid_before_cuda','separate_processes_forbidden','exec_forbidden','clone3_fallback_enosys','no_new_privs')
 exact(scope,(*flags,'seccomp_mode','applied_monotonic_ns','pid_namespace_inode'),'CLOSED_PRIVATE_PROCESS_SCOPE_SCHEMA')
 need(all(scope[name]is True for name in flags),'PRIVATE_SINGLE_TGID_NO_FORK_EXEC_TSYNC_SCOPE_REQUIRED')
 integer(scope['seccomp_mode'],'SECCOMP_FILTER_MODE_REQUIRED',2,2)
 integer(scope['applied_monotonic_ns'],'POSITIVE_SCOPE_MONOTONIC_APPLICATION',1)
 integer(scope['pid_namespace_inode'],'OBSERVED_PRIVATE_PID_NAMESPACE_INODE',1)
 need(scope['applied_monotonic_ns']<=clock['monotonic_start_ns'],'PROCESS_RESTRICTIONS_INSTALLED_BEFORE_CAPTURE')
 return {'externally_pinned_request':True,'input_size_bytes':actual['input_size_bytes'],'input_sealed_before_cuda':True,
  'single_tgid_filter_installed_before_capture':True,'whole_process_gpu_child_scope_qualified':False}

def check_native_outcome_gpu0(outcome,expected,mode,receipt_sha):
 # A382 remains byte-exact and hardcodes physical4; this local closed check
 # accepts only the distinct physical0 profile, never a re-labelled4 outcome.
 exact(outcome,base.RUN_KEYS,'SEPARATE_ROOT_GPU0_PROCESS_OUTCOME_REQUIRED')
 need(outcome['schema_version']=='tulshe-cupti-control-run-v1'and mode=='maya_creator_gpu0_probe'
  and outcome['mode']==mode and outcome['binary_sha256']==expected['binary_sha256']and outcome['receipt_sha256']==receipt_sha
  and type(outcome['exit_code'])is int and outcome['exit_code']==0 and outcome['timed_out']is False
  and outcome['signal']is None and outcome['output_fsync_confirmed']is True and outcome['exclusive_root_custody']is True
  and type(outcome['physical_device'])is int and outcome['physical_device']==0
  and outcome['gpu_uuid_before']==outcome['gpu_uuid_after']==expected['gpu_uuid'],'SUCCESSFUL_EXCLUSIVE_PHYSICAL0_ROOT_RUN_AND_DURABLE_OUTPUT')

def verify_record(record,expected,outcome,receipt_sha,input_expected):
 exact(record,TOP_KEYS,'CLOSED_INDEXED_REQUEST_RECEIPT_SCHEMA')
 need(record['schema_version']=='tulshe-cupti-indexed-maya-source-gpu0-v1'and record['mode']=='maya_creator_gpu0_probe','ONLY_PINNED_MAYA_PROBE_SCHEMA')
 base.expected_pins(expected);check_native_outcome_gpu0(outcome,expected,'maya_creator_gpu0_probe',receipt_sha)
 for key in ('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(record[key]==expected[key],'EXTERNAL_REQUEST_BUILD_SOURCE_SDK_IMAGE_BINDINGS')
 exact(record['sdk'],SDK_KEYS,'CLOSED_REQUEST_SDK_SCHEMA')
 for key in ('header_api_version','loaded_api_version'):integer(record['sdk'][key],'EXACT_REQUEST_SDK_ABI_INTEGER')
 need(record['sdk']=={'cupti_package':'12.8.90','runtime_package':'12.8.90','header_api_version':26,'loaded_api_version':26},'EXACT_AUTHENTICATED_REQUEST_SDK128')
 exact(record['hardware'],base.HARDWARE_KEYS,'CLOSED_REQUEST_HARDWARE_SCHEMA');h=record['hardware']
 need(h['gpu_uuid']==expected['gpu_uuid']and h['device_observed']is True and type(h['physical_device'])is int and h['physical_device']==0
      and type(h['logical_device'])is int and h['logical_device']==0 and type(h['driver_version'])is int and h['driver_version']==expected['driver_version']
      and type(h['compute_major'])is int and h['compute_major']==8 and type(h['compute_minor'])is int and h['compute_minor']==0,'OBSERVED_SINGLE_PINNED_A1000')
 integer(record['process_id'],'PRIVATE_PROCESS_IS_PID1',1,1)
 clock=record['lifecycle'];exact(clock,LIFECYCLE_KEYS,'CLOSED_NATIVE_CAPTURE_LIFECYCLE')
 for name in ('collector_start_ns','first_cuda_ns','driver_shutdown_ns','collector_finish_ns','monotonic_start_ns','monotonic_finish_ns'):integer(clock[name],'EXACT_NATIVE_CAPTURE_CLOCK',1)
 need(clock['clock']=='cupti-nanoseconds'and clock['collector_start_ns']<=clock['first_cuda_ns']<=clock['driver_shutdown_ns']<=clock['collector_finish_ns']
      and 0<=clock['monotonic_finish_ns']-clock['monotonic_start_ns']<=900*10**9,'BOUNDED_ORDERED_NATIVE_CLOCK_DOMAINS')
 need(all(clock[key]is True for key in ('collector_started_before_cuda','driver_shutdown_observed','final_flush_confirmed','subscriber_exclusive'))
      and clock['cancelled']is False and clock['write_error']is False,'COMPLETE_UNINTERRUPTED_SINGLE_SUBSCRIBER_CAPTURE')
 close=record['closing'];exact(close,CLOSING_KEYS,'NO_OLD_INACTIVE_RESET_OR_FINAL_SYNC_CLOSING_CLAIMS')
 need(type(close['python_status'])is int and close['python_status']==0 and close['main_returned']is True and close['post_close_launch_guard']is True,
      'NORMAL_PYTHON_MAIN_RETURN_AND_RETAINED_POSTCLOSE_GUARD')
 for key,wanted in (('observer_primary_retains',2),('observer_primary_releases',2),('observer_references_outstanding',0),('contexts_created',1),('contexts_destroyed',1)):
  integer(close[key],'EXACT_OWNED_OBSERVER_AND_CONTEXT_LIFETIME_COUNTS',wanted,wanted)
 need(close['runtime_owned_references_modified']is False and close['primary_reset_attempted']is False
      and close['driver_probe_api']=='cuCtxGetCurrent'and type(close['driver_probe_status'])is int and close['driver_probe_status']==4
      and type(close['expected_driver_shutdown_status'])is int and close['expected_driver_shutdown_status']==4,
      'OWNED_REFERENCES_ONLY_AND_OBSERVED_DRIVER_SHUTDOWN_WITHOUT_RESET')
 for key in ('invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes'):
  need(type(record[key])is int and record[key]==0,'NO_UNQUALIFIED_CAPTURE_OR_LAUNCH_ERRORS')
 need(type(record['errors'])is list and record['errors']==[]and record['supported_host_kernel_trace_complete']is True
      and record['full_request_kernel_time_established']is False and record['model_request_qualified']is False,'SUPPORTED_PROBE_ONLY_WITHOUT_MODEL_OR_COST_AUTHORITY')
 need(record['node_type_policy']=='closed_captured_driver_creators_plus_historical_source_clones'and record['copy_activity_collected']is False and record['copy_intervals_excluded_from_kernel_union']is True
  and record['total_physical_gpu_work_established']is False and record['scope']=='maya_application_host_kernel_union','KERNEL_ONLY_APPLICATION_SCOPE_WITHOUT_COPY_OR_PHYSICAL_AUTHORITY')
 joins=numeric.verify_numeric(record);buffers=loss_buffers(record);apis=api_results(record,joins)
 runtime=record['runtime_api'];exact(runtime,('version','entry_callbacks','exit_callbacks'),'CLOSED_RUNTIME_CALLBACK_COUNTS')
 for key in runtime:integer(runtime[key],'EXACT_RUNTIME_COUNTER_INTEGER',0,numeric.UINT32)
 need(runtime['version']==12080 and runtime['entry_callbacks']==runtime['exit_callbacks']
      and runtime['entry_callbacks']>=joins['launch_aliases']['nested_runtime_enqueue_calls'],'BALANCED_SUPPORTED_RUNTIME_ENQUEUE_CALLBACKS')
 request_result=request_and_process_pins(record,input_expected,clock)
 return {'schema_version':'independent-indexed-maya-source-gpu0-verification-v1','passed':True,'mode':'maya_creator_gpu0_probe','receipt_sha256':receipt_sha,
  'source_sha256':expected['source_sha256'],'binary_sha256':expected['binary_sha256'],'sdk_verified_sha256':expected['sdk_verified_sha256'],
  'physical_device':0,'numeric_ledger':joins,'buffers':buffers,'api_results':apis,'input_and_process_scope':request_result,
  'full_request_kernel_time_established':False,'model_request_qualified':False,'total_physical_gpu_work_established':False,'actual_fiat_cost':None,'cryptographic_origin_authenticated':False,
  'scope':'Maya GPU0 candidate with externally pinned input/assets/fence/adapter, closed captured Driver creator source types, historical clones, dynamic indexed supported single-process kernel enqueues and a separately identified ordinary-atexit diagnostic. Model-associated union includes initialization/cleanup; whole-process child scope, model result acceptance, cost and production qualification remain unestablished.'}

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 for name in ('receipt','expected','root-run','input-expected'):
  parser.add_argument('--'+name,type=Path,required=True);parser.add_argument('--'+name+'-sha256',required=True)
 parser.add_argument('--output',type=Path,required=True);args=parser.parse_args(argv)
 paths=[(args.receipt,args.receipt_sha256),(args.expected,args.expected_sha256),(args.root_run,args.root_run_sha256),(args.input_expected,args.input_expected_sha256)]
 values=[document(path,digest)for path,digest in paths]
 result=verify_record(*values[:3],args.receipt_sha256,values[3])
 for path,digest in paths:need(sha(private_bytes(path))==digest,'REQUEST_INPUT_CHANGED_DURING_INDEPENDENT_VERIFICATION')
 for path,digest in ((Path(__file__).resolve(),VERIFIER_SOURCE_SHA),(HERE/'maya_numeric.py',NUMERIC_SOURCE_SHA),(C/'cupti_control/receipt.py',BASE_SHA)):
  need(sha(base.source_bytes(path))==digest,'INDEPENDENT_SOURCE_CHANGED_DURING_VERIFICATION')
 result.update(verifier_sha256=VERIFIER_SOURCE_SHA,numeric_verifier_sha256=NUMERIC_SOURCE_SHA,
  frozen_base_sha256=BASE_SHA,input_expectations_sha256=args.input_expected_sha256,
  expectations_sha256=args.expected_sha256,root_run_sha256=args.root_run_sha256,cuda_library_loads=0,torch_imports=0,resource_calls=0)
 base.write_new(args.output,result)
 print(json.dumps({'passed':True,'output_sha256':sha(private_bytes(args.output)),'full_request_kernel_time_established':False,'model_request_qualified':False},sort_keys=True))
if __name__=='__main__':
 try:main()
 except Exception as error:
  code=str(error)if isinstance(error,(Refused,base.Refused))else type(error).__name__
  print(json.dumps({'passed':False,'reason':code,'original_evidence_preserved':True,'resource_calls':0}),flush=True);raise SystemExit(2)
