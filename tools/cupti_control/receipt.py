"""Independent, CPU-only CUPTI control receipt validation.

This module never loads a CUDA library, starts a process, imports an application,
contacts a service, or modifies existing evidence. Raw prompts, kernel names and
raw traces are outside its closed receipt schema. Root owns actual native runs.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,stat,sys
from collections import Counter,defaultdict
from pathlib import Path

MAX_BYTES=16*1024**2
MAX_EVENTS=65536
UINT64=(1<<64)-1
SCHEMA='tulshe-cupti-control-v1'
EXPECTED={'eager':16,'multistream':32,'explicit_graph':12,'captured_graph':12,'tail':1,'drop':32,'subscriber_conflict':0}
KERNEL_KEYS=('start_ns','end_ns','device_id','context_id','stream_id','correlation_id','graph_id','graph_node_id','grid_id')
LAUNCH_KEYS=('kind','correlation_id','context_id','stream_id','graph_id','graph_exec_id','expected_nodes','capture_active','result')
NODE_KEYS=('graph_id','node_id','original_node_id','node_type','cloned')
DROP_KEYS=('ordinal','context_id','stream_id','value','status')
COMPLETION_KEYS=('ordinal','context_id','stream_id','drop_read_ordinal','valid_bytes')
TOP_KEYS=('schema_version','mode','build_id','source_sha256','sdk_verified_sha256','runtime_image_digest','sdk','hardware','process_id',
 'crt_supplement_sha256','expected_kernel_executions','device_counter','observed_kernel_events','lifecycle','buffers','dropped_total','drop_reads','buffer_completions','final_drop_read_ordinals','api_results','tail_flush',
 'invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes','subscriber_conflict_status',
 'errors','kernels','launches','graph_nodes','control_passed','control_capture_complete','full_request_kernel_time_established','qualified_control_kernel_union_ns')
EXPECTED_KEYS=('schema_version','build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest','binary_sha256','gpu_uuid','driver_version')
SDK_KEYS=('cupti_package','runtime_package','header_api_version','loaded_api_version','cupti_record_text_sha256','runtime_record_text_sha256')
HARDWARE_KEYS=('gpu_uuid','physical_device','logical_device','device_observed','driver_version','compute_major','compute_minor')
LIFECYCLE_KEYS=('clock','collector_start_ns','first_cuda_ns','final_sync_ns','collector_finish_ns','monotonic_start_ns','monotonic_finish_ns',
 'collector_started_before_cuda','native_sync_confirmed','final_flush_confirmed','subscriber_exclusive','cancelled','write_error')
BUFFER_KEYS=('pool_count','buffer_bytes','requested','handed_out','returned','outstanding','denied','completion_callbacks')
RUN_KEYS=('schema_version','mode','binary_sha256','receipt_sha256','exit_code','timed_out','signal','output_fsync_confirmed',
 'exclusive_root_custody','physical_device','gpu_uuid_before','gpu_uuid_after')
REQUIRED_APIS=('SUBSCRIBE_FAILED','CUPTI_VERSION_ERROR','REGISTER_CALLBACKS_FAILED','ENABLE_DRIVER_CALLBACKS_FAILED','ENABLE_RESOURCE_CALLBACKS_FAILED',
 'SET_DEVICE_BUFFER_FAILED','SET_DEVICE_POOL_LIMIT_FAILED','ENABLE_KERNEL_FAILED','ENABLE_DRIVER_ACTIVITY_FAILED',
 'NORMAL_FLUSH_FAILED','FORCED_FLUSH_FAILED','DISABLE_KERNEL_FAILED','DISABLE_DRIVER_FAILED','TERMINAL_FLUSH_FAILED',
 'DISABLE_DRIVER_CALLBACKS_FAILED','DISABLE_RESOURCE_CALLBACKS_FAILED','UNSUBSCRIBE_FAILED')
EXTRA_APIS=('TIMESTAMP_ERROR','STREAM_ID_ERROR','GRAPH_ID_ERROR','GRAPH_NODE_ID_ERROR','GRAPH_ORIGINAL_NODE_ID_ERROR','GRAPH_EXEC_ID_ERROR')

class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def integer(value,code,low=0,high=UINT64):
 need(type(value)is int and low<=value<=high,code);return value
def exact_keys(value,keys,code):need(type(value)is dict and set(value)==set(keys),code)
def strict_json(raw):
 need(type(raw)is bytes and 0<len(raw)<=MAX_BYTES,'BOUNDED_JSON_REQUIRED')
 def pairs(rows):
  result={}
  for key,value in rows:need(key not in result,'DUPLICATE_JSON_KEY');result[key]=value
  return result
 try:return json.loads(raw.decode('utf-8','strict'),object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(Refused('NONFINITE_JSON')))
 except(UnicodeDecodeError,json.JSONDecodeError,RecursionError):raise Refused('INVALID_JSON')from None
def private_bytes(filename):
 path=Path(filename);need(path.is_absolute()and path.resolve()==path,'CANONICAL_PRIVATE_FILE')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as source:
  before=os.fstat(source.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
   and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=MAX_BYTES,'PRIVATE_BOUNDED_REGULAR_FILE')
  raw=source.read(MAX_BYTES+1);after=os.fstat(source.fileno());linked=path.lstat()
  names=('st_dev','st_ino','st_uid','st_nlink','st_mode','st_size','st_mtime_ns','st_ctime_ns')
  need(tuple(getattr(before,k)for k in names)==tuple(getattr(after,k)for k in names)==tuple(getattr(linked,k)for k in names)
   and len(raw)==before.st_size,'PRIVATE_FILE_CHANGED');return raw
def source_bytes(filename):
 """Read pinned repository code; Git0644 is valid, evidence still requires0600."""
 path=Path(filename);need(path.is_absolute()and path.resolve()==path,'CANONICAL_SOURCE_FILE')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as source:
  before=os.fstat(source.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid in{0,os.getuid()}
   and before.st_nlink==1 and not before.st_mode&0o022 and 0<before.st_size<=MAX_BYTES,'OWNED_NONWRITABLE_BY_OTHERS_SOURCE_FILE')
  raw=source.read(MAX_BYTES+1);after=os.fstat(source.fileno());linked=path.lstat()
  names=('st_dev','st_ino','st_uid','st_nlink','st_mode','st_size','st_mtime_ns','st_ctime_ns')
  need(tuple(getattr(before,k)for k in names)==tuple(getattr(after,k)for k in names)==tuple(getattr(linked,k)for k in names)
   and len(raw)==before.st_size,'SOURCE_FILE_CHANGED');return raw
def union_ns(intervals):
 need(type(intervals)is list and len(intervals)<=MAX_EVENTS,'BOUNDED_INTERVALS_REQUIRED');rows=[]
 for value in intervals:
  need(type(value)in(tuple,list)and len(value)==2,'INTERVAL_PAIR_REQUIRED')
  start=integer(value[0],'INVALID_INTERVAL_START',1);end=integer(value[1],'INVALID_INTERVAL_END',1)
  need(end>start,'INVALID_INTERVAL_ORDER');rows.append((start,end))
 if not rows:return 0
 rows.sort();left,right=rows[0];total=0
 for start,end in rows[1:]:
  if start<=right:right=max(right,end)
  else:total+=right-left;left,right=start,end
 total+=right-left;need(total<=UINT64,'UNION_OVERFLOW');return total

def kernel_numbers(kernel):
 for key in KERNEL_KEYS:
  high=(1<<32)-1 if key in {'device_id','context_id','stream_id','correlation_id','graph_id'}else(1<<63)-1 if key=='grid_id'else UINT64
  integer(kernel[key],'EXACT_CUPTI_NUMERIC_KERNEL_ABI',0,high)

def activity_metrics(mode,kernels,launches,graph_nodes,clock):
 """Join actual node activities to canonical DRIVER-EXIT execution launches.

 Capture-time kernel API calls do not represent executions. Every observed
 execution, graph node and launch must close through the same CUPTI clock,
 context and correlation ID. No producer aggregate is used for the union.
 """
 need(type(mode)is str and mode in EXPECTED and mode not in {'drop','subscriber_conflict'},'POSITIVE_CONTROL_MODE_REQUIRED')
 need(type(kernels)is list and len(kernels)==EXPECTED[mode]and len(kernels)<=MAX_EVENTS,'EXACT_CONTROL_KERNEL_EXECUTIONS')
 need(type(launches)is list and len(launches)<=MAX_EVENTS and type(graph_nodes)is list and len(graph_nodes)<=MAX_EVENTS,'BOUNDED_ACTIVITY_LEDGERS')
 for name in('collector_start_ns','first_cuda_ns','final_sync_ns','collector_finish_ns'):integer(clock.get(name),'CUPTI_CLOCK_REQUIRED',1)
 need(clock['collector_start_ns']<=clock['first_cuda_ns']<=clock['final_sync_ns']<=clock['collector_finish_ns'],'ORDERED_CUPTI_CLOCK_BOUNDARIES')
 nodes={};node_rows={};clones=[]
 for node in graph_nodes:
  exact_keys(node,NODE_KEYS,'EXACT_NUMERIC_GRAPH_NODE_SCHEMA')
  integer(node['graph_id'],'GRAPH_ID_REQUIRED',1);integer(node['node_id'],'GRAPH_NODE_ID_REQUIRED',1);integer(node['original_node_id'],'ORIGINAL_GRAPH_NODE_ID_REQUIRED');integer(node['node_type'],'GRAPH_NODE_TYPE_REQUIRED')
  need(type(node['cloned'])is bool and node['node_type']==0,'CONTROL_KERNEL_NODES_ONLY')
  key=(node['graph_id'],node['node_id']);need(key not in node_rows,'DUPLICATE_GRAPH_NODE_REGISTRATION');node_rows[key]=node;nodes.setdefault(node['graph_id'],set()).add(node['node_id'])
  if node['cloned']:need(node['original_node_id']>0 and node['original_node_id']!=node['node_id'],'AUTHENTIC_CLONED_NODE_MAPPING');clones.append(node)
  else:need(node['original_node_id']==0,'ORIGINAL_NODE_CANNOT_ALIAS_ANOTHER')
 for node in clones:
  parents=[row for row in node_rows.values()if row['node_id']==node['original_node_id']and not row['cloned']]
  need(len(parents)==1 and parents[0]['graph_id']!=node['graph_id'],'CLONED_NODE_HAS_ONE_ORIGINAL_SOURCE')
 executed={};capture=[]
 for launch in launches:
  exact_keys(launch,LAUNCH_KEYS,'EXACT_NUMERIC_LAUNCH_SCHEMA')
  need(launch['kind']in {'kernel','graph'}and type(launch['capture_active'])is bool,'CANONICAL_DRIVER_LAUNCH_KIND')
  for key in LAUNCH_KEYS:
   if key not in {'kind','capture_active'}:integer(launch[key],'NUMERIC_DRIVER_LAUNCH_REQUIRED')
  need(launch['correlation_id']>0 and launch['context_id']>0 and launch['result']==0,'SUCCESSFUL_CORRELATED_DRIVER_EXIT')
  if launch['capture_active']:
   need(mode=='captured_graph'and launch['kind']=='kernel','CAPTURE_CALLS_ONLY_IN_CAPTURED_CONTROL');capture.append(launch);continue
  key=(launch['context_id'],launch['correlation_id']);need(key not in executed,'DUPLICATE_CANONICAL_EXECUTION_LAUNCH');executed[key]=launch
 if mode=='captured_graph':need(len(capture)==3,'THREE_CAPTURED_KERNEL_API_CALLS')
 else:need(not capture,'NO_UNEXPECTED_CAPTURE_CALLS')
 graph_mode=mode in {'explicit_graph','captured_graph'}
 need(len(executed)==(4 if graph_mode else EXPECTED[mode]),'EXACT_DRIVER_EXECUTION_LAUNCH_COUNT')
 if not graph_mode:need(not graph_nodes,'NO_GRAPH_NODES_IN_EAGER_CONTROL')
 observed=defaultdict(list);intervals=[];identities=set();contexts=set();devices=set();streams=Counter();graph_ids=set();original_graphs=set();exec_ids=set();node_counts=Counter();origins={}
 for kernel in kernels:
  exact_keys(kernel,KERNEL_KEYS,'EXACT_NUMERIC_KERNEL_SCHEMA')
  kernel_numbers(kernel)
  start,end=kernel['start_ns'],kernel['end_ns'];need(0<start<end and clock['first_cuda_ns']<=start<end<=clock['final_sync_ns'],'KERNEL_WITHIN_COMPLETE_CUPTI_WINDOW')
  need(kernel['context_id']>0 and kernel['correlation_id']>0 and kernel['device_id']==0,'ONE_LOGICAL_DEVICE_CORRELATED_KERNEL')
  identity=tuple(kernel[key]for key in KERNEL_KEYS);need(identity not in identities,'DUPLICATE_KERNEL_ACTIVITY');identities.add(identity)
  key=(kernel['context_id'],kernel['correlation_id']);need(key in executed,'KERNEL_WITHOUT_CANONICAL_LAUNCH');launch=executed[key]
  if graph_mode:
   need(launch['kind']=='graph'and launch['expected_nodes']==3 and launch['graph_id']>0
        and len(nodes.get(launch['graph_id'],()))==3,'REGISTERED_THREE_NODE_GRAPH_LAUNCH')
   node=node_rows.get((kernel['graph_id'],kernel['graph_node_id']));need(node is not None,'KERNEL_GRAPH_NODE_HAS_AUTHENTIC_RESOURCE_RECORD')
   if node['cloned']:
    parents=[row for row in node_rows.values()if row['node_id']==node['original_node_id']and not row['cloned']]
    need(len(parents)==1 and parents[0]['graph_id']==launch['graph_id'],'KERNEL_CLONE_RESOLVES_TO_REGISTERED_ORIGINAL_GRAPH');origin=parents[0]['node_id']
   else:need(node['graph_id']==launch['graph_id'],'KERNEL_NODE_BELONGS_TO_REGISTERED_ORIGINAL_GRAPH');origin=node['node_id']
   origins[identity]=origin;graph_ids.add(kernel['graph_id']);original_graphs.add(launch['graph_id']);exec_ids.add(launch['graph_exec_id']);node_counts[(launch['graph_id'],origin)]+=1
  else:
   need(kernel['stream_id']==launch['stream_id'],'KERNEL_LAUNCH_STREAM_MISMATCH')
   need(launch['kind']=='kernel'and launch['expected_nodes']==1 and launch['graph_id']==launch['graph_exec_id']==0
        and kernel['graph_id']==kernel['graph_node_id']==0,'PLAIN_KERNEL_NO_GRAPH_AUTHORITY')
  observed[key].append(kernel);intervals.append((start,end));contexts.add(kernel['context_id']);devices.add(kernel['device_id']);streams[kernel['stream_id']]+=1
 need(len(contexts)==len(devices)==1 and set(observed)==set(executed),'ONE_CONTEXT_NO_UNMATCHED_LAUNCHES')
 need(all(launch['context_id']in contexts and launch['expected_nodes']==1 and launch['graph_id']==launch['graph_exec_id']==0 for launch in capture),'CAPTURE_DEFINITIONS_MATCH_EXECUTION_CONTEXT')
 for key,launch in executed.items():
  rows=observed[key];need(len(rows)==launch['expected_nodes'],'EXACT_KERNELS_PER_DRIVER_LAUNCH')
  if graph_mode:need({origins[tuple(r[field]for field in KERNEL_KEYS)]for r in rows}==nodes[launch['graph_id']],'EVERY_NODE_ON_EVERY_GRAPH_REPLAY')
 if graph_mode:need(len(original_graphs)==len(exec_ids)==1 and len(node_counts)==3 and set(node_counts.values())=={4},'EXACT_THREE_NODES_FOUR_GRAPH_REPLAYS')
 elif mode=='multistream':need(len(streams)==4 and set(streams.values())=={8},'EXACT_FOUR_STREAMS_EIGHT_KERNELS')
 else:need(len(streams)==1,'SINGLE_STREAM_EAGER_CONTROL')
 union=union_ns(intervals);duration=sum(end-start for start,end in intervals)
 need(0<union<=duration<=UINT64,'VALID_RECOMPUTED_INTEGER_KERNEL_METRICS')
 return {'kernel_events':len(kernels),'canonical_execution_launches':len(executed),'capture_only_api_calls':len(capture),
   'graph_nodes':len(node_counts),'graph_replays':4 if graph_mode else 0,'distinct_streams':len(streams),
   'kernel_union_ns':union,'kernel_duration_sum_ns':duration,'measured_control_span_ns':clock['final_sync_ns']-clock['first_cuda_ns']}

def accumulated_drops(reads,declared_total):
 """Each call resets its CUPTI queue counter: add every observation exactly once."""
 need(type(reads)is list and 1<=len(reads)<=MAX_EVENTS,'BOUNDED_DROP_COUNTER_OBSERVATIONS')
 total=0;queues=Counter()
 for ordinal,read in enumerate(reads):
  exact_keys(read,DROP_KEYS,'EXACT_NUMERIC_DROP_OBSERVATION_SCHEMA')
  for key in DROP_KEYS:integer(read[key],'NUMERIC_DROP_OBSERVATION_REQUIRED')
  need(read['ordinal']==ordinal and read['status']==0 and read['context_id']==read['stream_id']==0,'ORDERED_SUCCESSFUL_GLOBAL_DROP_COUNTER_READS')
  total+=read['value'];need(total<=UINT64,'DROP_COUNTER_SUM_OVERFLOW');queues[(read['context_id'],read['stream_id'])]+=1
 need(type(declared_total)is int and total==declared_total,'ACCUMULATED_DROP_TOTAL_MATCHES_ALL_RESETS')
 need((0,0)in queues,'FINAL_GLOBAL_DROP_QUEUE_OBSERVED')
 return {'dropped_total':total,'drop_counter_reads':len(reads),'observed_drop_queues':len(queues)}

def buffer_metrics(buffers,completions,reads,final_ordinals):
 exact_keys(buffers,BUFFER_KEYS,'EXACT_ACTIVITY_BUFFER_SCHEMA')
 for key in BUFFER_KEYS:integer(buffers[key],'NUMERIC_BUFFER_COUNT_REQUIRED',0,MAX_EVENTS*1024**2)
 need(buffers['pool_count']==8 and buffers['buffer_bytes']==1024**2,'PINNED_BOUNDED_ACTIVITY_BUFFER_POOL')
 need(buffers['requested']==buffers['handed_out']+buffers['denied']and buffers['handed_out']==buffers['returned']+buffers['outstanding']
      and buffers['outstanding']==0 and buffers['completion_callbacks']==buffers['returned'],'EXACT_CLOSED_BUFFER_ACCOUNTING')
 need(type(completions)is list and len(completions)==buffers['returned']and len(completions)<=MAX_EVENTS,'EVERY_BUFFER_COMPLETION_RECORDED')
 linked=set()
 for ordinal,row in enumerate(completions):
  exact_keys(row,COMPLETION_KEYS,'EXACT_BUFFER_COMPLETION_SCHEMA')
  for key in COMPLETION_KEYS:integer(row[key],'NUMERIC_BUFFER_COMPLETION_REQUIRED')
  index=row['drop_read_ordinal']
  need(row['ordinal']==ordinal and row['context_id']==row['stream_id']==0 and row['valid_bytes']<=buffers['buffer_bytes']
       and index<len(reads)and index not in linked,'GLOBAL_BUFFER_HAS_ONE_RESET_COUNTER_OBSERVATION');linked.add(index)
 need(type(final_ordinals)is list and len(final_ordinals)==3 and all(type(index)is int and 0<=index<len(reads)for index in final_ordinals)
      and final_ordinals==sorted(set(final_ordinals))and set(final_ordinals)==set(range(len(reads)))-linked
      and final_ordinals[-1]==len(reads)-1,'THREE_FINAL_FLUSH_RESET_OBSERVATIONS_AND_TERMINAL_GLOBAL_READ')
 return {'requested_buffers':buffers['requested'],'returned_buffers':buffers['returned'],'denied_buffers':buffers['denied'],
  'outstanding_buffers':buffers['outstanding'],'per_callback_drop_reads':len(linked),'final_flush_drop_reads':3}

def api_metrics(rows,mode):
 need(type(rows)is list and 1<=len(rows)<=2048,'BOUNDED_API_RESULT_LEDGER');counts=Counter();positions={}
 for ordinal,row in enumerate(rows):
  exact_keys(row,('ordinal','operation','status'),'EXACT_STATIC_API_RESULT_SCHEMA')
  need(type(row['ordinal'])is int and row['ordinal']==ordinal and type(row['operation'])is str
       and row['operation']in REQUIRED_APIS+EXTRA_APIS and type(row['status'])is int and row['status']==0,'ORDERED_SUCCESSFUL_KNOWN_CUPTI_APIS')
  counts[row['operation']]+=1;positions.setdefault(row['operation'],[]).append(ordinal)
 need(all(counts[name]==1 for name in REQUIRED_APIS),'ALL_SETUP_FLUSH_DISABLE_UNSUBSCRIBE_RESULTS_RECORDED')
 need(counts['TIMESTAMP_ERROR']==(2 if mode=='subscriber_conflict'else 4),'ALL_CUPTI_BOUNDARY_CLOCK_READS_SUCCEEDED')
 need(positions['NORMAL_FLUSH_FAILED'][0]<positions['FORCED_FLUSH_FAILED'][0]<positions['DISABLE_KERNEL_FAILED'][0]
      <positions['DISABLE_DRIVER_FAILED'][0]<positions['TERMINAL_FLUSH_FAILED'][0]<positions['DISABLE_DRIVER_CALLBACKS_FAILED'][0]
      <positions['DISABLE_RESOURCE_CALLBACKS_FAILED'][0]<positions['UNSUBSCRIBE_FAILED'][0],'ORDERED_FINALIZATION_AND_UNSUBSCRIPTION')
 need(positions['ENABLE_KERNEL_FAILED'][0]<positions['NORMAL_FLUSH_FAILED'][0]
      and positions['ENABLE_DRIVER_ACTIVITY_FAILED'][0]<positions['NORMAL_FLUSH_FAILED'][0],'ACTIVITY_ENABLED_BEFORE_FINAL_FLUSH')
 return {'successful_cupti_api_results':len(rows),'required_setup_and_finalization_operations':len(REQUIRED_APIS)}

def expected_pins(expected):
 exact_keys(expected,EXPECTED_KEYS,'CLOSED_EXTERNAL_EXPECTATION_SCHEMA')
 need(expected['schema_version']=='tulshe-cupti-control-expectations-v1'and type(expected['build_id'])is str
      and re.fullmatch('[A-Za-z0-9_.:-]{1,128}',expected['build_id']),'EXTERNAL_BUILD_ID_REQUIRED')
 for key in('source_sha256','sdk_verified_sha256','crt_supplement_sha256','binary_sha256'):need(type(expected[key])is str and re.fullmatch('[a-f0-9]{64}',expected[key]),'EXTERNAL_SOURCE_SDK_BINARY_HASH_REQUIRED')
 need(expected['runtime_image_digest']=='sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6','EXACT_AUTHENTICATED_CUDA128_IMAGE')
 need(type(expected['gpu_uuid'])is str and re.fullmatch('GPU-[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}',expected['gpu_uuid']),'EXTERNAL_PHYSICAL_GPU4_UUID_REQUIRED')
 integer(expected['driver_version'],'EXTERNAL_DRIVER_API_VERSION_REQUIRED',12080,99999)

def check_native_outcome(outcome,expected,mode,receipt_sha):
 exact_keys(outcome,RUN_KEYS,'SEPARATE_ROOT_PROCESS_OUTCOME_REQUIRED')
 need(outcome['schema_version']=='tulshe-cupti-control-run-v1'and outcome['mode']==mode and outcome['binary_sha256']==expected['binary_sha256']
      and outcome['receipt_sha256']==receipt_sha and type(outcome['exit_code'])is int and outcome['exit_code']==0
      and outcome['timed_out']is False and outcome['signal']is None and outcome['output_fsync_confirmed']is True
      and outcome['exclusive_root_custody']is True and type(outcome['physical_device'])is int and outcome['physical_device']==4
      and outcome['gpu_uuid_before']==outcome['gpu_uuid_after']==expected['gpu_uuid'],'SUCCESSFUL_EXCLUSIVE_ROOT_RUN_AND_DURABLE_OUTPUT')

def verify_record(record,expected,outcome,receipt_sha):
 expected_pins(expected);exact_keys(record,TOP_KEYS,'CLOSED_NUMERIC_CONTROL_RECEIPT_SCHEMA')
 need(record['schema_version']==SCHEMA and type(record['mode'])is str and record['mode']in EXPECTED,'KNOWN_CONTROL_SCHEMA_AND_MODE')
 mode=record['mode'];negative=mode in {'drop','subscriber_conflict'}
 check_native_outcome(outcome,expected,mode,receipt_sha)
 for key in('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):need(record[key]==expected[key],'FROZEN_EXTERNAL_SOURCE_BUILD_SDK_IMAGE_PINS')
 exact_keys(record['sdk'],SDK_KEYS,'EXACT_CUDA128_SDK_SCHEMA');sdk=record['sdk']
 need(sdk=={'cupti_package':'12.8.90','runtime_package':'12.8.90','header_api_version':26,'loaded_api_version':26,
  'cupti_record_text_sha256':'09e77d128dda359554c8763781f7bc28ceb8b171c988518a10735141b1006f2e',
  'runtime_record_text_sha256':'39ce4c2e0abd753a3ad9a4b74532107341f968fb0bb7d52637a2223e29250e64'}and type(sdk['header_api_version'])is int and type(sdk['loaded_api_version'])is int,'EXACT_VERIFIED_CUPTI128_ABI')
 integer(record['process_id'],'NATIVE_CHILD_ID_REQUIRED',1,(1<<31)-1)
 for key in('expected_kernel_executions','device_counter','observed_kernel_events','invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes'):integer(record[key],'NUMERIC_CONTROL_COUNTER_REQUIRED',0,MAX_EVENTS)
 need(record['expected_kernel_executions']==record['device_counter']==EXPECTED[mode],'INDEPENDENT_DEVICE_COMPLETION_COUNTER')
 need(all(type(record[key])is list and len(record[key])<=MAX_EVENTS for key in ('kernels','launches','graph_nodes'))
      and record['observed_kernel_events']==len(record['kernels']),'OBSERVED_KERNEL_COUNT_MATCHES_NUMERIC_LEDGER')
 need(all(record[key]==0 for key in('invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes')),'NO_INVALID_UNKNOWN_INCOMPLETE_OR_LATE_ACTIVITY')
 need(type(record['errors'])is list and len(record['errors'])<=64 and all(type(code)is str and re.fullmatch('[A-Z][A-Z0-9_]{0,79}',code)for code in record['errors'])
      and len(record['errors'])==len(set(record['errors'])),'BOUNDED_STATIC_ERROR_CODES_ONLY')
 exact_keys(record['lifecycle'],LIFECYCLE_KEYS,'EXACT_CUPTI_LIFECYCLE_SCHEMA');clock=record['lifecycle']
 need(clock['clock']=='cupti-nanoseconds','EXACT_ACTIVITY_CLOCK_DOMAIN')
 for key in('collector_start_ns','first_cuda_ns','final_sync_ns','collector_finish_ns','monotonic_start_ns','monotonic_finish_ns'):integer(clock[key],'EXACT_INTEGER_LIFECYCLE_CLOCK')
 need(0<clock['monotonic_start_ns']<=clock['monotonic_finish_ns']and clock['monotonic_finish_ns']-clock['monotonic_start_ns']<=180000000000
      and 0<clock['collector_start_ns']<=clock['collector_finish_ns'],'BOUNDED_MONOTONIC_WATCHDOG_SPAN')
 need(clock['collector_started_before_cuda']is True and clock['final_flush_confirmed']is True and clock['subscriber_exclusive']is True
      and clock['cancelled']is False and clock['write_error']is False,'SINGLE_SUBSCRIBER_COMPLETE_DRAIN_NO_INTERRUPTION_OR_WRITE_ERROR')
 exact_keys(record['hardware'],HARDWARE_KEYS,'EXACT_NATIVE_HARDWARE_SCHEMA');hardware=record['hardware']
 need(type(hardware['physical_device'])is int and hardware['physical_device']==4 and type(hardware['logical_device'])is int and hardware['logical_device']==0,'PHYSICAL4_LOGICAL0_ONLY')
 drops=accumulated_drops(record['drop_reads'],record['dropped_total']);buffers=buffer_metrics(record['buffers'],record['buffer_completions'],record['drop_reads'],record['final_drop_read_ordinals']);apis=api_metrics(record['api_results'],mode)
 exact_keys(record['tail_flush'],('kernel_events_before','returned_before','kernel_events_after_normal','returned_after_normal'),'EXACT_FINAL_TAIL_OBSERVATION_SCHEMA')
 tail=record['tail_flush']
 for key in tail:integer(tail[key],'NUMERIC_FINAL_TAIL_OBSERVATIONS',0,MAX_EVENTS)
 need(tail['kernel_events_before']<=tail['kernel_events_after_normal']<=record['observed_kernel_events']
      and tail['returned_before']<=tail['returned_after_normal']<=record['buffers']['returned'],'MONOTONIC_NORMAL_FLUSH_OBSERVATIONS')
 if mode=='tail':need(tail['kernel_events_before']==tail['returned_before']==0 and tail['kernel_events_after_normal']==1
                      and tail['returned_after_normal']>0,'ACTUAL_TAIL_KERNEL_DELIVERED_BY_NORMAL_FINAL_FLUSH')
 need(record['control_passed']is True and record['full_request_kernel_time_established']is False,'CONTROL_ONLY_NO_FULL_REQUEST_QUALIFICATION')
 if mode=='subscriber_conflict':
  need(record['subscriber_conflict_status']==39 and type(record['subscriber_conflict_status'])is int and not record['kernels']and not record['launches']and not record['graph_nodes']
       and record['errors']==[]and drops['dropped_total']==0 and buffers['denied_buffers']==0
       and clock['first_cuda_ns']==clock['final_sync_ns']==0 and clock['native_sync_confirmed']is False
       and hardware['gpu_uuid']==expected['gpu_uuid']and hardware['device_observed']is False and type(hardware['driver_version'])is int and hardware['driver_version']==0
       and type(hardware['compute_major'])is int and type(hardware['compute_minor'])is int and hardware['compute_major']==hardware['compute_minor']==0,'ACTUAL_SECOND_SUBSCRIBER_CONFLICT_WITH_NO_KERNEL_OR_CUDA_CONTROL_WORK')
  metrics=None
 else:
  need(hardware['gpu_uuid']==expected['gpu_uuid']and hardware['device_observed']is True and type(hardware['driver_version'])is int and hardware['driver_version']==expected['driver_version']
       and type(hardware['compute_major'])is int and hardware['compute_major']==8 and type(hardware['compute_minor'])is int and hardware['compute_minor']==0,'OBSERVED_PINNED_A1004_HARDWARE')
  need(clock['native_sync_confirmed']is True and type(record['subscriber_conflict_status'])is int and record['subscriber_conflict_status']==-1,'SYNCHRONIZED_SINGLE_SUBSCRIBER_CONTROL')
  need(0<clock['collector_start_ns']<=clock['first_cuda_ns']<=clock['final_sync_ns']<=clock['collector_finish_ns'],'FULL_ORDERED_CONTROL_CAPTURE_BOUNDARY')
  if mode=='drop':
   need(record['errors']==['INTENTIONAL_BUFFER_DENIAL']and buffers['denied_buffers']>0 and drops['dropped_total']>0,'ACTUAL_BUFFER_DENIAL_WITH_POSITIVE_ACCUMULATED_RECORD_LOSS')
   need(len(record['kernels'])<=EXPECTED[mode]and type(record['launches'])is list and len(record['launches'])==EXPECTED[mode]and not record['graph_nodes'],'BOUNDED_PARTIAL_DROP_CONTROL_LEDGER')
   for launch in record['launches']:
    exact_keys(launch,LAUNCH_KEYS,'EXACT_DROP_LAUNCH_SCHEMA')
    need(launch['kind']=='kernel'and launch['capture_active']is False and launch['result']==0 and launch['expected_nodes']==1
         and launch['graph_id']==launch['graph_exec_id']==0,'DROP_CONTROL_ONLY_PLAIN_SUCCESSFUL_LAUNCHES')
    for key in LAUNCH_KEYS:
     if key not in {'kind','capture_active'}:integer(launch[key],'EXACT_NUMERIC_DROP_LAUNCH')
   keys={(row['context_id'],row['correlation_id'])for row in record['launches']};need(len(keys)==EXPECTED[mode]and all(context>0 and correlation>0 for context,correlation in keys)
      and len({row['context_id']for row in record['launches']})==len({row['stream_id']for row in record['launches']})==1,'EVERY_DROP_CONTROL_DRIVER_LAUNCH_RECORDED')
   bykey={(row['context_id'],row['correlation_id']):row for row in record['launches']};seen=set()
   for kernel in record['kernels']:
    exact_keys(kernel,KERNEL_KEYS,'EXACT_PARTIAL_DROP_KERNEL_SCHEMA')
    kernel_numbers(kernel)
    identity=tuple(kernel[key]for key in KERNEL_KEYS);need(identity not in seen,'NO_DUPLICATE_PARTIAL_DROP_KERNELS');seen.add(identity)
    need(clock['first_cuda_ns']<=kernel['start_ns']<kernel['end_ns']<=clock['final_sync_ns']and kernel['device_id']==0
         and kernel['graph_id']==kernel['graph_node_id']==0 and(kernel['context_id'],kernel['correlation_id'])in keys
         and kernel['stream_id']==bykey[(kernel['context_id'],kernel['correlation_id'])]['stream_id'],'VALID_PARTIAL_DROP_KERNEL_NO_COMPLETE_TIME_CLAIM')
   metrics=None
  else:
   need(record['errors']==[]and drops['dropped_total']==0 and buffers['denied_buffers']==0 and buffers['returned_buffers']>0,'ZERO_LOSS_COMPLETE_POSITIVE_CAPTURE')
   metrics=activity_metrics(mode,record['kernels'],record['launches'],record['graph_nodes'],clock)
   if mode in {'explicit_graph','captured_graph'}:need(sum(row['operation']=='GRAPH_EXEC_ID_ERROR'for row in record['api_results'])==1,'ONE_SUCCESSFUL_EXECUTABLE_GRAPH_ID_QUERY')
 need(record['control_capture_complete']is (not negative),'EXPECTED_COMPLETE_OR_FAIL_CLOSED_CONTROL_STATUS')
 if negative:need(record['qualified_control_kernel_union_ns']is None,'NEGATIVE_CONTROL_NEVER_ESTABLISHES_KERNEL_TIME')
 else:need(type(record['qualified_control_kernel_union_ns'])is int and record['qualified_control_kernel_union_ns']==metrics['kernel_union_ns'],'INDEPENDENT_RECOMPUTED_CONTROL_UNION_MATCHES_PRODUCER')
 return {'schema_version':'independent-cupti-control-verification-v1','passed':True,'mode':mode,'receipt_sha256':receipt_sha,
  'source_sha256':expected['source_sha256'],'binary_sha256':expected['binary_sha256'],'sdk_verified_sha256':expected['sdk_verified_sha256'],'crt_supplement_sha256':expected['crt_supplement_sha256'],
  'physical_device':4,'root_hardware_custody_checked':True,'negative_control_expected_and_verified':negative,
  'control_capture_complete':not negative,'metrics':metrics,'drops':drops,'buffers':buffers,'apis':apis,'full_request_kernel_time_established':False,
  'batched_request_attribution':False,'actual_fiat_cost':None,'cryptographic_origin_authenticated':False,'root_process_outcome_required':True,
  'scope':'Bounded source-pinned CUDA controls only. Root custody is unsigned; no Maya request, production latency, power, billing or human quality is qualified.'}

def write_new(filename,value):
 path=Path(filename);need(path.is_absolute()and path.parent.resolve()==path.parent,'CANONICAL_NEW_OUTPUT')
 info=path.parent.stat();need(info.st_uid==os.getuid()and stat.S_IMODE(info.st_mode)==0o700,'OWNED_PRIVATE_OUTPUT_DIRECTORY')
 flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW
 fd=os.open(path,flags,0o600)
 with os.fdopen(fd,'wb')as out:out.write(packed(value)+b'\n');out.flush();os.fsync(out.fileno())
 parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(parent)
 finally:os.close(parent)

def pinned_document(filename,expected):
 raw=private_bytes(filename);need(type(expected)is str and re.fullmatch('[a-f0-9]{64}',expected)and sha(raw)==expected,'EXACT_PRIVATE_DOCUMENT_SHA256')
 return strict_json(raw),expected

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--receipt',type=Path,required=True);parser.add_argument('--receipt-sha256',required=True)
 parser.add_argument('--expected',type=Path,required=True);parser.add_argument('--expected-sha256',required=True)
 parser.add_argument('--root-run',type=Path,required=True);parser.add_argument('--root-run-sha256',required=True)
 parser.add_argument('--output',type=Path,required=True)
 args=parser.parse_args(argv);os.umask(0o077)
 record,record_sha=pinned_document(args.receipt,args.receipt_sha256)
 expected,expected_sha=pinned_document(args.expected,args.expected_sha256)
 outcome,outcome_sha=pinned_document(args.root_run,args.root_run_sha256)
 result=verify_record(record,expected,outcome,record_sha)
 result.update(verifier_sha256=sha(source_bytes(Path(__file__).resolve())),expectations_sha256=expected_sha,root_run_sha256=outcome_sha,
   filesystem_reads_only_for_inputs=True,cuda_library_loads=0,subprocess_service_http_or_sql_calls=0)
 # Re-read all root-owned inputs before publishing a new independent result.
 for filename,checksum in((args.receipt,record_sha),(args.expected,expected_sha),(args.root_run,outcome_sha)):
  need(sha(private_bytes(filename))==checksum,'INPUT_CHANGED_DURING_VERIFICATION')
 write_new(args.output,result)
 print(json.dumps({'passed':True,'mode':result['mode'],'control_capture_complete':result['control_capture_complete'],
   'negative_control_expected_and_verified':result['negative_control_expected_and_verified'],'full_request_kernel_time_established':False,
   'output_sha256':sha(private_bytes(args.output))},sort_keys=True))

if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'passed':False,'reason':str(error)if isinstance(error,Refused)else type(error).__name__,
   'existing_evidence_preserved':True,'cuda_library_loads':0,'subprocess_service_http_or_sql_calls':0}),file=sys.stderr);sys.exit(1)
