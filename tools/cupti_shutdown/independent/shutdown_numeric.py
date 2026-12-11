"""Independent CPU-only joins for the two-kernel Driver shutdown control."""
U64=(1<<64)-1;U32=(1<<32)-1
KERNEL=('start_ns','end_ns','device_id','context_id','stream_id','correlation_id','graph_id','graph_node_id','grid_id')
LAUNCH=('kind','correlation_id','context_id','stream_id','graph_id','graph_exec_id','expected_nodes','capture_active','result',
 'runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid','runtime_entry_sequence','runtime_exit_sequence','driver_exit_sequence')
class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def integer(value,code,low=0,high=U64):
 need(type(value)is int and low<=value<=high,code);return value
def exact(value,keys,code):need(type(value)is dict and set(value)==set(keys),code)
def bounded(value,maximum,code):need(type(value)is list and len(value)<=maximum,code)
def union(rows):
 rows=sorted(rows);total=duration=0;left=right=None
 for start,end in rows:
  integer(start,'EXACT_INTERVAL_START',1);integer(end,'EXACT_INTERVAL_END',1);need(start<end,'POSITIVE_KERNEL_INTERVAL')
  duration+=end-start;need(duration<=U64,'KERNEL_DURATION_SUM_OVERFLOW')
  if left is None:left,right=start,end
  elif start<=right:right=max(right,end)
  else:total+=right-left;left,right=start,end
 if left is not None:total+=right-left
 need(total<=U64,'KERNEL_UNION_OVERFLOW');return total,duration
def verify_numeric(record):
 sequences=set()
 def sequence(value):
  integer(value,'POSITIVE_GLOBAL_SEQUENCE',1);need(value not in sequences,'REUSED_GLOBAL_SEQUENCE');sequences.add(value)
 stages=record['stages'];need(type(stages)is list and len(stages)==9,'NINE_CONTROL_STAGES_REQUIRED');stage={};timeline=[]
 for wanted,row in zip(range(10,100,10),stages):
  exact(row,('stage','sequence','timestamp_ns'),'CLOSED_CONTROL_STAGE_SCHEMA')
  need(type(row['stage'])is int and row['stage']==wanted,'ORDERED_CONTROL_STAGES');sequence(row['sequence']);integer(row['timestamp_ns'],'EXACT_CONTROL_STAGE_TIMESTAMP',1)
  stage[wanted]=row;timeline.append((row['sequence'],row['timestamp_ns']))
 need(all(a['sequence']<b['sequence']and a['timestamp_ns']<=b['timestamp_ns']for a,b in zip(stages,stages[1:])), 'ORDERED_CONTROL_STAGE_CLOCKS')
 values=record['values'];need(type(values)is list and len(values)==2,'TWO_AUTHENTIC_CONTROL_READBACKS');slots={}
 for wanted,row in enumerate(values,1):
  exact(row,('slot','sequence','timestamp_ns','expected','observed'),'CLOSED_CONTROL_VALUE_SCHEMA')
  integer(row['slot'],'EXACT_CONTROL_SLOT',wanted,wanted);integer(row['expected'],'EXACT_EXPECTED_COUNTER',wanted,wanted);integer(row['observed'],'EXACT_OBSERVED_COUNTER',wanted,wanted)
  sequence(row['sequence']);integer(row['timestamp_ns'],'EXACT_CONTROL_READBACK_TIMESTAMP',1)
  left,right=(stage[10],stage[20])if wanted==1 else(stage[40],stage[50])
  need(left['sequence']<row['sequence']<right['sequence']and left['timestamp_ns']<=row['timestamp_ns']<=right['timestamp_ns'],'READBACK_IN_MAIN_OR_ATEXIT_PHASE')
  slots[wanted]=row;timeline.append((row['sequence'],row['timestamp_ns']))
 timeline.sort();need(all(a[1]<=b[1]for a,b in zip(timeline,timeline[1:])),'ONE_CUPTI_CONTROL_MARKER_CLOCK')
 clock=record['lifecycle'];need(clock['collector_start_ns']<=clock['first_cuda_ns']<=stage[10]['timestamp_ns']
  and stage[80]['timestamp_ns']<=clock['driver_shutdown_ns']<=stage[90]['timestamp_ns']<=clock['collector_finish_ns'],'DRIVER_SHUTDOWN_AND_MARKERS_INSIDE_CAPTURE')
 context=integer(record['closing']['context_id'],'ONE_POSITIVE_CONTROL_CONTEXT',1,U32)
 need(type(record['graph_nodes'])is list and record['graph_nodes']==[]and type(record['graph_instantiations'])is list and record['graph_instantiations']==[],'CONTROL_HAS_NO_GRAPH_RESOURCES')
 launches=record['launches'];need(type(launches)is list and len(launches)==2,'EXACT_TWO_DRIVER_ENQUEUES');table={};phase={}
 for row in launches:
  exact(row,LAUNCH,'CLOSED_CONTROL_DRIVER_ENQUEUE_SCHEMA')
  need(row['kind']=='kernel'and row['capture_active']is False,'ORDINARY_DRIVER_KERNEL_ONLY')
  for name in LAUNCH:
   if name not in ('kind','capture_active'):integer(row[name],'EXACT_CONTROL_LAUNCH_INTEGER',0,U32 if name in ('correlation_id','context_id','stream_id','graph_id','graph_exec_id','runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid')else U64)
  need(row['context_id']==context and row['correlation_id']>0 and row['driver_correlation_id']==row['correlation_id']and row['driver_cbid']==307
   and row['result']==0 and row['expected_nodes']==1 and row['graph_id']==row['graph_exec_id']==0,'SUPPORTED_SUCCESSFUL_DRIVER307_ENQUEUE')
  need(all(row[name]==0 for name in ('runtime_correlation_id','runtime_cbid','runtime_entry_sequence','runtime_exit_sequence')),'NO_RUNTIME_ALIASES_IN_DRIVER_CONTROL')
  sequence(row['driver_exit_sequence']);key=(context,row['correlation_id']);need(key not in table,'UNIQUE_CONTROL_ENQUEUE_IDENTITY');table[key]=row
  which=1 if stage[10]['sequence']<row['driver_exit_sequence']<slots[1]['sequence']else 2 if stage[40]['sequence']<row['driver_exit_sequence']<slots[2]['sequence']else 0
  need(which and which not in phase,'ONE_ENQUEUE_IN_EACH_AUTHENTIC_GPU_PHASE');phase[which]=key
 need(set(phase)=={1,2},'MAIN_AND_ATEXIT_ENQUEUES_BOTH_OBSERVED')
 kernels=record['kernels'];need(type(kernels)is list and len(kernels)==2,'EXACT_TWO_KERNEL_ACTIVITY_RECORDS');seen=set();intervals=[]
 for row in kernels:
  exact(row,KERNEL,'CLOSED_CONTROL_KERNEL_ACTIVITY_SCHEMA')
  for name in KERNEL:integer(row[name],'EXACT_CONTROL_KERNEL_INTEGER',0,U32 if name in ('device_id','context_id','stream_id','correlation_id','graph_id')else(1<<63)-1 if name=='grid_id'else U64)
  key=(row['context_id'],row['correlation_id']);need(key in table and key not in seen,'ONE_KERNEL_PER_EXACT_DRIVER_ENQUEUE');seen.add(key)
  which=1 if key==phase[1]else 2;start,end=row['start_ns'],row['end_ns'];left=stage[10 if which==1 else 40]['timestamp_ns']
  need(row['device_id']==0 and row['context_id']==context and row['graph_id']==row['graph_node_id']==0 and row['grid_id']>0
   and row['stream_id']==table[key]['stream_id']and clock['first_cuda_ns']<=left<=start<end<=slots[which]['timestamp_ns']<=clock['driver_shutdown_ns'],
   'KNOWN_KERNEL_COMPLETED_BEFORE_AUTHENTIC_READBACK_AND_DRIVER_SHUTDOWN')
  intervals.append((start,end))
 total,duration=union(intervals)
 for name in ('expected_kernel_executions','observed_kernel_events'):integer(record[name],'EXACT_TWO_DECLARED_KERNELS',2,2)
 index=record['index'];exact(index,('qualified','kernel_union_ns','logical_launches','probes','memory_bytes','error'),'CLOSED_CONTROL_INDEX_SCHEMA')
 need(index['qualified']is True and index['error']is None,'CONTROL_INDEX_COMPLETED_WITHOUT_ERROR')
 for name in ('kernel_union_ns','logical_launches','probes','memory_bytes'):integer(index[name],'EXACT_CONTROL_INDEX_METRIC')
 need(index['kernel_union_ns']==total and index['logical_launches']==2 and 0<index['probes']<1<<63 and 0<index['memory_bytes']<=1024**3,'INDEPENDENT_CONTROL_INDEX_TOTALS_MATCH')
 return {'kernel_events':2,'driver_enqueue_calls':2,'main_readback':1,'atexit_readback':2,'kernel_union_ns':total,'kernel_duration_sum_ns':duration,
  'global_sequence_identities':len(sequences),'runtime_enqueues':0,'graph_resources':0,'dead_driver_cuda_sync_or_reset_inferred':False,'full_request_kernel_time_established':False}
