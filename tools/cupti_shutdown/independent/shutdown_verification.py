"""Independent CPU-only verifier of the distinct Driver shutdown control.
No CUDA/Runtime/Python application imports or resource actions. No model authority.
"""
import argparse,hashlib,json,os,re,stat,types
from pathlib import Path
HERE=Path(__file__).resolve().parent;TOOLS=HERE.parent.parent;BASE=TOOLS/'cupti_control/receipt.py';MAX_BYTES=4*1024**2
BASE_SHA='a8439230f76f754ee037ab7719fa8676bcee6c013fc97a0ec6d9439514578048'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def load(path,name,wanted=None):
 raw=base.source_bytes(path)if'base'in globals()else path.read_bytes()
 if wanted is not None and sha(raw)!=wanted:raise RuntimeError('PINNED_CONTROL_SOURCE_CHANGED')
 m=types.ModuleType(name);m.__file__=str(path);exec(compile(raw,str(path),'exec'),m.__dict__)
 if sha(base.source_bytes(path)if'base'in globals()else path.read_bytes())!=sha(raw):raise RuntimeError('CONTROL_SOURCE_CHANGED_DURING_IMPORT')
 m.__loaded_source_sha256__=sha(raw);return m
base=load(BASE,'frozen_shutdown_io_and_root_outcome',BASE_SHA)
if sha(base.source_bytes(BASE))!=BASE_SHA:raise RuntimeError('PINNED_PUBLIC_BASE_SOURCE_CHANGED')
numeric=load(HERE/'shutdown_numeric.py','independent_two_kernel_control')
if sha(base.source_bytes(HERE/'shutdown_numeric.py'))!=numeric.__loaded_source_sha256__:raise RuntimeError('NUMERIC_SOURCE_CUSTODY_CHANGED')
Refused=numeric.Refused;need=numeric.need;integer=numeric.integer;exact=numeric.exact;packed=base.packed
NUMERIC_SOURCE_SHA=numeric.__loaded_source_sha256__;VERIFIER_SOURCE_SHA=sha(Path(__file__).read_bytes())
TOP_KEYS=('schema_version', 'mode', 'build_id', 'source_sha256', 'sdk_verified_sha256', 'crt_supplement_sha256', 'runtime_image_digest', 'sdk', 'runtime_or_python_used', 'hardware', 'process_id', 'expected_kernel_executions', 'observed_kernel_events', 'lifecycle', 'closing', 'stages', 'values', 'buffers', 'dropped_total', 'drop_reads', 'buffer_completions', 'final_drop_read_ordinals', 'tail_flush', 'api_results', 'invalid_records', 'zero_timestamps', 'parser_errors', 'unknown_activity_kinds', 'late_launches', 'unsupported_launch_modes', 'errors', 'kernels', 'launches', 'graph_nodes', 'graph_instantiations', 'index', 'supported_control_kernel_trace_complete', 'full_request_kernel_time_established', 'model_request_qualified')
LIFECYCLE_KEYS=('clock', 'collector_start_ns', 'first_cuda_ns', 'driver_shutdown_ns', 'collector_finish_ns', 'monotonic_start_ns', 'monotonic_finish_ns', 'collector_started_before_cuda', 'known_main_stream_sync_confirmed', 'known_atexit_stream_sync_confirmed', 'driver_shutdown_observed', 'final_flush_confirmed', 'subscriber_exclusive', 'cancelled', 'write_error')
CLOSING_KEYS=('main_returned', 'owned_primary_released_before_shutdown', 'driver_probe_api', 'driver_probe_status', 'expected_driver_shutdown_status', 'post_close_launch_guard', 'context_id', 'contexts_created', 'contexts_destroyed', 'dead_driver_sync_reset_attempted')
API_KEYS=('SUBSCRIBE_FAILED', 'CUPTI_VERSION_ERROR', 'REGISTER_CALLBACKS_FAILED', 'ENABLE_DRIVER_CALLBACKS_FAILED', 'ENABLE_RESOURCE_CALLBACKS_FAILED', 'ENABLE_RUNTIME_CALLBACKS_FAILED', 'SET_DEVICE_BUFFER_FAILED', 'SET_DEVICE_POOL_LIMIT_FAILED', 'ENABLE_KERNEL_FAILED', 'ENABLE_DRIVER_ACTIVITY_FAILED', 'ENABLE_RUNTIME_ACTIVITY_FAILED', 'TIMESTAMP_ERROR', 'DRIVER_INIT_ERROR', 'DRIVER_VERSION_ERROR', 'DRIVER_DEVICE_COUNT_ERROR', 'DRIVER_DEVICE_ERROR', 'DRIVER_DEVICE_NAME_ERROR', 'DRIVER_COMPUTE_MAJOR_ERROR', 'DRIVER_COMPUTE_MINOR_ERROR', 'DRIVER_UUID_ERROR', 'DRIVER_PRIMARY_RETAIN_ERROR', 'RESOURCE_CONTEXT_ID_ERROR', 'STREAM_ID_ERROR', 'DRIVER_PRIMARY_RELEASE_ERROR', 'NORMAL_FLUSH_FAILED', 'FORCED_FLUSH_FAILED', 'DISABLE_KERNEL_FAILED', 'DISABLE_DRIVER_FAILED', 'DISABLE_RUNTIME_FAILED', 'TERMINAL_FLUSH_FAILED')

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
 numeric.bounded(reads,64,'BOUNDED_REQUEST_DROP_READS');numeric.bounded(completions,64,'BOUNDED_REQUEST_BUFFER_COMPLETIONS')
 need(1<=len(reads)and len(completions)==b['returned'],'EVERY_RETURNED_BUFFER_ACCOUNTED')
 total=0
 for ordinal,row in enumerate(reads):
  exact(row,base.DROP_KEYS,'CLOSED_REQUEST_DROP_READ_SCHEMA')
  for key in base.DROP_KEYS:integer(row[key],'EXACT_DROP_READ_INTEGER')
  need(row['ordinal']==ordinal and row['status']==0 and row['context_id']==row['stream_id']==0,'ORDERED_SUCCESSFUL_GLOBAL_DROP_READ')
  total+=row['value'];need(total<=numeric.U64,'DROP_RESET_ACCUMULATION_OVERFLOW')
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

def api_results(record):
 rows=record['api_results'];numeric.bounded(rows,64,'BOUNDED_CONTROL_API_LEDGER');counts={};positions={}
 for ordinal,row in enumerate(rows):
  exact(row,('operation','calls','failures','last_status'),'CLOSED_CONTROL_API_AGGREGATE')
  name=row['operation'];need(type(name)is str and name in API_KEYS and name not in counts,'KNOWN_UNIQUE_CONTROL_API_ONLY')
  for key in ('calls','failures','last_status'):integer(row[key],'EXACT_CONTROL_API_INTEGER')
  need(row['calls']>0 and row['failures']==row['last_status']==0,'CONTROL_CUPTI_AND_PRE_SHUTDOWN_APIS_SUCCEEDED')
  counts[name]=row['calls'];positions[name]=ordinal
 need(set(counts)==set(API_KEYS),'EVERY_REQUIRED_CONTROL_API_OBSERVATION_PRESENT')
 for name in API_KEYS:
  wanted=15 if name=='TIMESTAMP_ERROR'else 2 if name in ('RESOURCE_CONTEXT_ID_ERROR','STREAM_ID_ERROR')else 1
  need(counts[name]==wanted,'EXACT_STATIC_CONTROL_API_CALL_COUNTS')
 ordered=('SUBSCRIBE_FAILED','REGISTER_CALLBACKS_FAILED','ENABLE_DRIVER_CALLBACKS_FAILED','ENABLE_RESOURCE_CALLBACKS_FAILED',
  'ENABLE_RUNTIME_CALLBACKS_FAILED','ENABLE_KERNEL_FAILED','ENABLE_DRIVER_ACTIVITY_FAILED','ENABLE_RUNTIME_ACTIVITY_FAILED',
  'DRIVER_INIT_ERROR','DRIVER_PRIMARY_RETAIN_ERROR','DRIVER_PRIMARY_RELEASE_ERROR','NORMAL_FLUSH_FAILED','FORCED_FLUSH_FAILED',
  'DISABLE_KERNEL_FAILED','DISABLE_DRIVER_FAILED','DISABLE_RUNTIME_FAILED','TERMINAL_FLUSH_FAILED')
 need(all(positions[a]<positions[b]for a,b in zip(ordered,ordered[1:])),'ORDERED_PRE_SHUTDOWN_SETUP_AND_CUPTI_DRAIN')
 return {'api_operations':len(counts),'post_shutdown_cuda_sync_or_reset_api_present':False,'final_global_drop_reads':3}

def verify_record(record,expected,outcome,receipt_sha):
 exact(record,TOP_KEYS,'CLOSED_DRIVER_SHUTDOWN_CONTROL_SCHEMA')
 need(record['schema_version']=='tulshe-cupti-driver-shutdown-control-v1'and record['mode']=='main_plus_atexit','ONLY_DISTINCT_DRIVER_SHUTDOWN_CONTROL')
 base.expected_pins(expected);base.check_native_outcome(outcome,expected,'main_plus_atexit',receipt_sha)
 for key in ('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(record[key]==expected[key],'EXTERNAL_CONTROL_BUILD_SOURCE_SDK_AND_IMAGE_PINS')
 need(record['runtime_or_python_used']is False,'NO_RUNTIME_OR_PYTHON_IN_DRIVER_CONTROL')
 exact(record['sdk'],('cupti_package','runtime_package_headers','header_api_version','loaded_api_version'),'CLOSED_DRIVER_CONTROL_SDK')
 for name in ('header_api_version','loaded_api_version'):integer(record['sdk'][name],'EXACT_CONTROL_SDK_ABI')
 need(record['sdk']=={'cupti_package':'12.8.90','runtime_package_headers':'12.8.90','header_api_version':26,'loaded_api_version':26},'EXACT_AUTHENTICATED_CUPTI128_WITH_RUNTIME_HEADERS_ONLY')
 h=record['hardware'];exact(h,base.HARDWARE_KEYS,'CLOSED_SHUTDOWN_CONTROL_HARDWARE')
 need(h['gpu_uuid']==expected['gpu_uuid']and h['device_observed']is True,'PINNED_OBSERVED_CONTROL_GPU_UUID')
 for name,value in (('physical_device',4),('logical_device',0),('driver_version',expected['driver_version']),('compute_major',8),('compute_minor',0)):
  need(type(h[name])is int and h[name]==value,'EXACT_SINGLE_A1004_DEVICE_IDENTITY')
 integer(record['process_id'],'POSITIVE_CONTROL_PROCESS_ID',1,(1<<31)-1)
 clock=record['lifecycle'];exact(clock,LIFECYCLE_KEYS,'NO_LEGACY_FINAL_CUDA_SYNC_IN_CONTROL_LIFECYCLE')
 for name in ('collector_start_ns','first_cuda_ns','driver_shutdown_ns','collector_finish_ns','monotonic_start_ns','monotonic_finish_ns'):
  integer(clock[name],'EXACT_CONTROL_CLOCK_INTEGER',1)
 need(clock['clock']=='cupti-nanoseconds'and clock['collector_start_ns']<=clock['first_cuda_ns']<=clock['driver_shutdown_ns']<=clock['collector_finish_ns']
  and 0<=clock['monotonic_finish_ns']-clock['monotonic_start_ns']<=180*10**9,'BOUNDED_SEPARATE_CONTROL_CLOCK_DOMAINS')
 for name in ('collector_started_before_cuda','known_main_stream_sync_confirmed','known_atexit_stream_sync_confirmed','driver_shutdown_observed','final_flush_confirmed','subscriber_exclusive'):
  need(clock[name]is True,'AUTHENTIC_PRE_SHUTDOWN_SYNCS_AND_CUPTI_ONLY_FINAL_DRAIN')
 need(clock['cancelled']is False and clock['write_error']is False,'UNINTERRUPTED_COMPLETE_CONTROL_WRITE')
 close=record['closing'];exact(close,CLOSING_KEYS,'NO_FORGED_OLD_DRIVER_SYNC_RESET_CLOSING_FIELDS')
 for name in ('main_returned','owned_primary_released_before_shutdown','post_close_launch_guard'):
  need(close[name]is True,'NORMAL_MAIN_RETURN_OWNED_RELEASE_AND_POSTCLOSE_GUARD')
 need(close['driver_probe_api']=='cuCtxGetCurrent'and type(close['driver_probe_status'])is int and close['driver_probe_status']==4
  and type(close['expected_driver_shutdown_status'])is int and close['expected_driver_shutdown_status']==4
  and close['dead_driver_sync_reset_attempted']is False,'OBSERVED_DRIVER_DEINITIALIZED_WITHOUT_DEAD_DRIVER_SYNC_RESET')
 for name in ('contexts_created','contexts_destroyed'):integer(close[name],'ONE_CONTEXT_OBSERVED_CREATED_AND_DESTROYED',1,1)
 for name in ('invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes'):
  integer(record[name],'ZERO_UNQUALIFIED_CONTROL_CAPTURE_ERRORS',0,0)
 need(record['errors']==[]and type(record['errors'])is list and record['supported_control_kernel_trace_complete']is True
  and record['full_request_kernel_time_established']is False and record['model_request_qualified']is False,'CONTROL_SCOPE_ONLY_WITHOUT_MODEL_PROMOTION')
 joins=numeric.verify_numeric(record);buffers=loss_buffers(record);apis=api_results(record)
 return {'schema_version':'independent-cupti-driver-shutdown-control-verification-v1','passed':True,'mode':'main_plus_atexit',
  'receipt_sha256':receipt_sha,'source_sha256':expected['source_sha256'],'binary_sha256':expected['binary_sha256'],
  'sdk_verified_sha256':expected['sdk_verified_sha256'],'physical_device':4,'numeric_ledger':joins,'buffers':buffers,'api_results':apis,
  'driver_probe_api':'cuCtxGetCurrent','observed_driver_shutdown_status':4,'post_shutdown_cuda_sync_reset_claimed':False,
  'full_request_kernel_time_established':False,'model_request_qualified':False,'actual_fiat_cost':None,'cryptographic_origin_authenticated':False,
  'scope':'Only the fixed main-plus-atexit Driver control and CUPTI-only closure after observed Driver shutdown. No Torch, Maya, runtime, model, fleet or cost qualification.'}

def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__)
 for name in ('receipt','expected','root-run'):
  p.add_argument('--'+name,type=Path,required=True);p.add_argument('--'+name+'-sha256',required=True)
 p.add_argument('--output',type=Path,required=True);a=p.parse_args(argv)
 paths=[(a.receipt,a.receipt_sha256),(a.expected,a.expected_sha256),(a.root_run,a.root_run_sha256)]
 values=[document(path,digest)for path,digest in paths];result=verify_record(*values,a.receipt_sha256)
 for path,digest in paths:need(sha(private_bytes(path))==digest,'CONTROL_EVIDENCE_CHANGED_DURING_VERIFICATION')
 for path,digest in ((Path(__file__).resolve(),VERIFIER_SOURCE_SHA),(HERE/'shutdown_numeric.py',NUMERIC_SOURCE_SHA),(BASE,BASE_SHA)):
  need(sha(base.source_bytes(path))==digest,'CONTROL_VERIFIER_SOURCE_CHANGED')
 result.update(verifier_sha256=VERIFIER_SOURCE_SHA,numeric_verifier_sha256=NUMERIC_SOURCE_SHA,frozen_base_sha256=BASE_SHA,
  expectations_sha256=a.expected_sha256,root_run_sha256=a.root_run_sha256,cuda_library_loads=0,torch_imports=0,resource_calls=0)
 base.write_new(a.output,result);print(json.dumps({'passed':True,'output_sha256':sha(private_bytes(a.output)),'full_request_kernel_time_established':False},sort_keys=True))
if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'passed':False,'reason':str(error)if isinstance(error,(Refused,base.Refused))else type(error).__name__,'original_evidence_preserved':True,'resource_calls':0}),flush=True);raise SystemExit(2)
