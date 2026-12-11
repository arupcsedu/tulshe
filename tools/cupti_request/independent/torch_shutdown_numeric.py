"""Independent V4 Torch atexit/shutdown numeric joins; no model authority.

No CUDA, Torch, application imports, service calls or resource operations.
This module alone gives no hardware, model-request or financial authority.
"""
from __future__ import annotations
from collections import Counter,defaultdict

UINT64=(1<<64)-1;UINT32=(1<<32)-1
MAX_EVENTS=524288;MAX_NODES=65536;MAX_GRAPHS=8192
KERNEL_KEYS=('start_ns','end_ns','device_id','context_id','stream_id','correlation_id','graph_id','graph_node_id','grid_id')
LAUNCH_KEYS=('kind','correlation_id','context_id','stream_id','graph_id','graph_exec_id','expected_nodes','capture_active','result',
 'runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid','runtime_entry_sequence','runtime_exit_sequence','driver_exit_sequence')
NODE_KEYS=('graph_id','node_id','original_graph_id','original_node_id','node_type','created_sequence','cloned_sequence')
INSTANCE_KEYS=('graph_id','graph_exec_id','flags','result','sequence','expected_nodes')
STAGE_KEYS=('stage','sequence','timestamp_ns');VALUE_KEYS=('slot','sequence','timestamp_ns','expected','observed')

class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def integer(value,code,low=0,high=UINT64):
 need(type(value)is int and low<=value<=high,code);return value
def exact(value,keys,code):need(type(value)is dict and set(value)==set(keys),code)
def bounded(value,maximum,code):need(type(value)is list and len(value)<=maximum,code)
def interval_union(rows):
 intervals=[];duration=0
 for start,end in rows:
  integer(start,'EXACT_INTERVAL_START',1);integer(end,'EXACT_INTERVAL_END',1);need(start<end,'POSITIVE_INTERVAL_REQUIRED')
  intervals.append((start,end));duration+=end-start;need(duration<=UINT64,'DURATION_SUM_OVERFLOW')
 intervals.sort();total=0;left=right=None
 for start,end in intervals:
  if left is None:left,right=start,end
  elif start<=right:right=max(right,end)
  else:total+=right-left;left,right=start,end
 if left is not None:total+=right-left
 need(total<=UINT64,'UNION_OVERFLOW');return total,duration

class Sequences:
 def __init__(self):self.owners={}
 def add(self,value,label):
  integer(value,'POSITIVE_GLOBAL_CALLBACK_SEQUENCE',1)
  need(value not in self.owners,'GLOBAL_SEQUENCE_IDENTITY_REUSED');self.owners[value]=label

def stage_values(stages,values,clock,sequences):
 bounded(stages,9,'NINE_EXACT_NATIVE_STAGES_REQUIRED');need(len(stages)==9,'NINE_EXACT_NATIVE_STAGES_REQUIRED')
 indexed={};timeline=[]
 for wanted,row in zip(range(10,100,10),stages):
  exact(row,STAGE_KEYS,'CLOSED_NATIVE_STAGE_SCHEMA');need(type(row['stage'])is int and row['stage']==wanted,'ORDERED_EXACT_NATIVE_STAGES')
  sequences.add(row['sequence'],'stage');integer(row['timestamp_ns'],'EXACT_CUPTI_STAGE_TIMESTAMP',1)
  indexed[wanted]=row;timeline.append((row['sequence'],row['timestamp_ns']))
 need(all(a['sequence']<b['sequence']and a['timestamp_ns']<=b['timestamp_ns']for a,b in zip(stages,stages[1:])),
      'NATIVE_STAGE_SEQUENCE_AND_CLOCK_ORDER')
 bounded(values,5,'FIVE_EXACT_NATIVE_READBACKS_REQUIRED');need(len(values)==5,'FIVE_EXACT_NATIVE_READBACKS_REQUIRED')
 wanted_values=(16,17,0,12,1);slots={}
 for slot,(wanted,row)in enumerate(zip(wanted_values,values),1):
  exact(row,VALUE_KEYS,'CLOSED_NATIVE_READBACK_SCHEMA');need(type(row['slot'])is int and row['slot']==slot,'ORDERED_EXACT_NATIVE_VALUE_SLOTS')
  for key in ('expected','observed'):integer(row[key],'EXACT_NATIVE_READBACK_INTEGER')
  need(row['expected']==row['observed']==wanted,'EXACT_KNOWN_DEVICE_READBACK_REQUIRED');sequences.add(row['sequence'],'value')
  integer(row['timestamp_ns'],'EXACT_CUPTI_READBACK_TIMESTAMP',1)
  low,high=(indexed[10],indexed[20])if slot<=4 else(indexed[40],indexed[50])
  need(low['sequence']<row['sequence']<high['sequence']and low['timestamp_ns']<=row['timestamp_ns']<=high['timestamp_ns'],
       'READBACK_WITHIN_AUTHENTIC_NATIVE_PHASE')
  slots[slot]=row;timeline.append((row['sequence'],row['timestamp_ns']))
 need(all(values[i]['sequence']<values[i+1]['sequence']and values[i]['timestamp_ns']<=values[i+1]['timestamp_ns']for i in range(3)),
      'ORDERED_PYTHON_DEVICE_READBACKS')
 timeline.sort();need(all(a[1]<=b[1]for a,b in zip(timeline,timeline[1:])),'ONE_ORDERED_CUPTI_MARKER_CLOCK')
 need(clock['collector_start_ns']<=clock['first_cuda_ns']<=indexed[10]['timestamp_ns']
      and indexed[80]['timestamp_ns']<=clock['driver_shutdown_ns']<=indexed[90]['timestamp_ns']<=clock['collector_finish_ns'],
      'STAGES_CLOSED_WITHIN_FULL_NATIVE_CAPTURE_CLOCK')
 return indexed,slots

def graph_resources(nodes,instances,sequences):
 bounded(nodes,MAX_NODES,'BOUNDED_CANONICAL_GRAPH_RESOURCES');bounded(instances,MAX_GRAPHS,'BOUNDED_GRAPH_INSTANTIATIONS')
 table={};originals=defaultdict(set);original_created_max=defaultdict(int);global_node_ids=set()
 for row in nodes:
  exact(row,NODE_KEYS,'CLOSED_CANONICAL_GRAPH_NODE_SCHEMA')
  for key in NODE_KEYS:integer(row[key],'EXACT_GRAPH_RESOURCE_INTEGER',0,UINT32 if key in('graph_id','original_graph_id','node_type')else UINT64)
  need(row['graph_id']>0 and row['node_id']>0 and row['node_type']==0,'INITIAL_GATE_KERNEL_GRAPH_NODES_ONLY')
  key=(row['graph_id'],row['node_id']);need(key not in table,'DUPLICATE_CANONICAL_GRAPH_RESOURCE');table[key]=row
  need(row['node_id']not in global_node_ids,'GLOBAL_GRAPH_NODE_ID_REUSED');global_node_ids.add(row['node_id'])
  created,cloned=row['created_sequence'],row['cloned_sequence'];need(created>0,'OBSERVED_GRAPH_RESOURCE_CREATED_SEQUENCE_REQUIRED')
  if created:sequences.add(created,'node-created')
  if cloned:sequences.add(cloned,'node-cloned')
  parent=(row['original_graph_id'],row['original_node_id'])
  if parent==(0,0):
   need(created>0 and cloned==0,'ORIGINAL_GRAPH_NODE_CREATED_ONLY');originals[row['graph_id']].add(key)
   original_created_max[row['graph_id']]=max(original_created_max[row['graph_id']],created)
  else:need(parent[0]>0 and parent[1]>0 and parent[0]!=key[0]and cloned>created,'AUTHENTIC_ORDERED_CLONE_REFINEMENT')
 need(len({key[0]for key in table})<=MAX_GRAPHS,'BOUNDED_REGISTERED_GRAPH_IDENTITIES')
 cloned_graphs={row['graph_id']for row in nodes if row['original_node_id']}
 roots={}
 for start in table:
  if start in roots:continue
  chain=[];local=set();current=start
  while current not in roots:
   need(current in table,'CLONE_ORIGINAL_RESOURCE_MISSING');need(current not in local,'GRAPH_RESOURCE_CLONE_CYCLE');local.add(current);chain.append(current)
   row=table[current];parent=(row['original_graph_id'],row['original_node_id'])
   if parent==(0,0):roots[current]=current;break
   need(table.get(parent)is not None,'CLONE_ORIGINAL_RESOURCE_MISSING')
   need(table[parent]['original_node_id']==table[parent]['original_graph_id']==0,'INITIAL_GATE_SINGLE_LEVEL_CLONE_ONLY')
   need(table[parent]['created_sequence']<row['created_sequence'],'CLONE_CREATION_FOLLOWS_ORIGINAL_CREATION')
   need(max(table[parent]['created_sequence'],table[parent]['cloned_sequence'])<row['cloned_sequence'],'CLONE_FOLLOWS_ORIGINAL_DEFINITION')
   current=parent
  root=roots[current]
  for item in reversed(chain):roots[item]=root
 inst={}
 for row in instances:
  exact(row,INSTANCE_KEYS,'CLOSED_GRAPH_INSTANTIATION_SCHEMA')
  for key in INSTANCE_KEYS:integer(row[key],'EXACT_GRAPH_INSTANTIATION_INTEGER',0,UINT32 if key in('graph_id','graph_exec_id')else UINT64)
  sequences.add(row['sequence'],'graph-instantiation')
  need(row['graph_id']>0 and row['graph_exec_id']>0 and row['flags']==1 and row['result']==0 and 0<row['expected_nodes']<=MAX_NODES,
       'SUPPORTED_SUCCESSFUL_GRAPH_INSTANTIATION')
  need(row['graph_id']not in cloned_graphs,'INSTANTIATED_GRAPH_MUST_BE_ORIGINAL_NOT_CLONE_RESOURCE_SET')
  key=(row['graph_id'],row['graph_exec_id']);need(key not in inst,'DUPLICATE_GRAPH_EXECUTABLE_INSTANTIATION');inst[key]=row
  defined=originals.get(row['graph_id'],set());need(len(defined)==row['expected_nodes'],'INSTANTIATED_KERNEL_NODE_SET_EXACT')
  need(original_created_max[row['graph_id']]<row['sequence'],'GRAPH_NODES_DEFINED_BEFORE_INSTANTIATION')
 return table,roots,originals,inst

def launch_index(rows,instances,originals,context,sequences):
 bounded(rows,MAX_EVENTS,'BOUNDED_NUMERIC_LAUNCH_LEDGER');need(rows,'ORDINARY_ENQUEUE_LEDGER_REQUIRED')
 launches={};executing={};capture=[];windows=[];nested=0;driver_only=0
 for row in rows:
  exact(row,LAUNCH_KEYS,'CLOSED_REQUEST_LAUNCH_SCHEMA')
  need(row['kind']in('kernel','graph')and type(row['capture_active'])is bool,'SUPPORTED_TYPED_LAUNCH_ONLY')
  for key in LAUNCH_KEYS:
   if key not in('kind','capture_active'):integer(row[key],'EXACT_NUMERIC_REQUEST_LAUNCH',0,UINT32 if key in('correlation_id','context_id','stream_id','graph_id','graph_exec_id','runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid')else UINT64)
  need(row['context_id']==context and row['correlation_id']>0 and row['correlation_id']==row['driver_correlation_id']and row['result']==0,
       'ONE_SUCCESSFUL_CORRELATED_PRIMARY_CONTEXT_LAUNCH')
  need(row['driver_cbid']==(307 if row['kind']=='kernel'else 514),'CALIBRATED_DRIVER_KERNEL_OR_GRAPH_CBID')
  sequences.add(row['driver_exit_sequence'],'driver-exit');runtime=row['runtime_correlation_id']
  if runtime:
   nested+=1;need(runtime==row['driver_correlation_id']and row['runtime_cbid']==(211 if row['kind']=='kernel'else 311),
    'ONLY_NATIVE_QUALIFIED_SHARED_CORRELATION_RUNTIME_ALIAS')
   entry,exit_=row['runtime_entry_sequence'],row['runtime_exit_sequence'];need(0<entry<row['driver_exit_sequence']<exit_,'AUTHENTIC_NESTED_DRIVER_EXIT')
   sequences.add(entry,'runtime-enter');sequences.add(exit_,'runtime-exit');windows.append((entry,exit_))
  else:
   driver_only+=1;need(row['runtime_cbid']==row['runtime_entry_sequence']==row['runtime_exit_sequence']==0,'DRIVER_ONLY_HAS_NO_RUNTIME_ALIAS')
  key=(row['context_id'],row['correlation_id']);need(key not in launches,'CANONICAL_ENQUEUE_IDENTITY_REUSED');launches[key]=row
  if row['kind']=='kernel':need(row['graph_id']==row['graph_exec_id']==0 and row['expected_nodes']==1,'ONE_KERNEL_FOR_ORDINARY_KERNEL_ENQUEUE')
  else:
   need(not row['capture_active'],'GRAPH_REPLAY_NOT_CAPTURE_DEFINITION')
   instance=instances.get((row['graph_id'],row['graph_exec_id']))
   need(instance is not None and instance['sequence']<row['driver_exit_sequence']and row['expected_nodes']==instance['expected_nodes']
        and row['expected_nodes']==len(originals.get(row['graph_id'],set())),'REPLAY_JOINS_AUTHENTIC_EXECUTABLE_NODE_SET')
  if row['capture_active']:need(row['kind']=='kernel'and runtime>0,'SUPPORTED_RUNTIME_CAPTURE_KERNEL_DEFINITION');capture.append(row)
  else:executing[key]=row
 windows.sort();need(all(left[1]<right[0]for left,right in zip(windows,windows[1:])),'INITIAL_GATE_SERIAL_RUNTIME_PAIR_ORDER')
 return launches,executing,capture,{'nested_runtime_enqueue_calls':nested,'driver_only_enqueue_calls':driver_only,'capture_only_api_definitions':len(capture)}

def kernel_joins(kernels,executing,all_launches,node_table,roots,originals,clock,context):
 bounded(kernels,MAX_EVENTS,'BOUNDED_NUMERIC_KERNEL_LEDGER');need(kernels,'NATIVE_KERNEL_RECORDS_REQUIRED')
 groups=defaultdict(set);counts=Counter();intervals=[];identities=set();grid_identities=set()
 for row in kernels:
  exact(row,KERNEL_KEYS,'CLOSED_REQUEST_KERNEL_ACTIVITY_SCHEMA')
  for key in KERNEL_KEYS:integer(row[key],'EXACT_KERNEL_ACTIVITY_INTEGER',0,UINT32 if key in('device_id','context_id','stream_id','correlation_id','graph_id')else(1<<63)-1 if key=='grid_id'else UINT64)
  need(row['device_id']==0 and row['context_id']==context and 0<row['start_ns']<row['end_ns']
       and clock['first_cuda_ns']<=row['start_ns']<row['end_ns']<=clock['driver_shutdown_ns'],'ONE_DEVICE_KERNEL_INSIDE_COMPLETE_CAPTURE_WINDOW')
  identity=tuple(row[k]for k in KERNEL_KEYS);need(identity not in identities,'DUPLICATE_KERNEL_RECORD');identities.add(identity)
  key=(row['context_id'],row['correlation_id']);need(key in executing,'ACTIVITY_MATCHES_EXECUTING_ENQUEUE_NOT_CAPTURE_DEFINITION')
  launch=executing[key];need(row['grid_id']>0,'POSITIVE_NATIVE_GRID_ID_REQUIRED')
  grid=(row['context_id'],row['correlation_id'],row['grid_id']);need(grid not in grid_identities,'DUPLICATE_GRID_IN_CANONICAL_EXECUTION');grid_identities.add(grid)
  if launch['kind']=='kernel':
   need(row['stream_id']==launch['stream_id'],'ACTIVITY_STREAM_MATCHES_ENQUEUE')
   need(row['graph_id']==row['graph_node_id']==0,'ORDINARY_KERNEL_IS_NOT_GRAPH_ACTIVITY')
  else:
   resource=(row['graph_id'],row['graph_node_id']);need(resource in roots,'ACTIVITY_GRAPH_NODE_REGISTERED')
   root=roots[resource];need(root in originals[launch['graph_id']],'ACTIVITY_CLONE_ROOT_IN_REPLAY_NODE_SET')
   need(max(node_table[resource]['created_sequence'],node_table[resource]['cloned_sequence'])<launch['driver_exit_sequence'],
        'ACTIVITY_NODE_DEFINED_BEFORE_REPLAY')
   need(root not in groups[key],'ONE_NODE_ACTIVITY_PER_REPLAY');groups[key].add(root)
  counts[key]+=1;intervals.append((row['start_ns'],row['end_ns']))
 expected=0
 for key,launch in executing.items():
  need(counts[key]==launch['expected_nodes'],'EVERY_EXECUTING_ENQUEUE_HAS_EXACT_DERIVED_KERNEL_COUNT')
  if launch['kind']=='graph':need(groups[key]==originals[launch['graph_id']],'EVERY_REGISTERED_KERNEL_NODE_EXECUTED_ONCE_IN_REPLAY')
  expected+=launch['expected_nodes'];need(expected<=MAX_EVENTS,'DERIVED_EXECUTION_BUDGET_BOUNDED')
 need(expected==len(kernels),'ALL_AND_ONLY_DERIVED_KERNEL_EXECUTIONS')
 union,duration=interval_union(intervals)
 return {'kernel_events':len(kernels),'derived_kernel_executions':expected,'kernel_union_ns':union,'kernel_duration_sum_ns':duration,
  'all_ordinary_enqueue_calls':len(all_launches),'executing_enqueue_calls':len(executing),'graph_replay_calls':sum(v['kind']=='graph'for v in executing.values()),
  'kernel_graph_nodes_registered':len(node_table),'execution_grid_identities':len(grid_identities)}

def known_fixture_witnesses(kernels,launches,executing,stages,slots):
 def between(row,left,right):return left<row['driver_exit_sequence']<right
 first=[v for v in executing.values()if between(v,stages[10]['sequence'],slots[1]['sequence'])]
 warm=[v for v in executing.values()if between(v,slots[1]['sequence'],slots[2]['sequence'])]
 need(sum(v['kind']=='kernel'for v in first)>=16 and sum(v['kind']=='kernel'for v in warm)>=1,'KNOWN_EAGER_AND_WARMUP_ENQUEUES_WITNESSED')
 capture=[v for v in launches.values()if v['capture_active']and between(v,slots[3]['sequence'],slots[4]['sequence'])]
 replay=Counter((v['graph_id'],v['graph_exec_id'])for v in executing.values()if v['kind']=='graph'and v['expected_nodes']==3
   and between(v,slots[3]['sequence'],slots[4]['sequence']))
 need(len(capture)>=3 and replay and max(replay.values())>=4,'KNOWN_THREE_CAPTURE_DEFINITIONS_AND_FOUR_THREE_NODE_REPLAYS')
 late=[(key,v)for key,v in executing.items()if between(v,stages[40]['sequence'],stages[50]['sequence'])]
 need(len(late)==1,'EXACT_ONE_LATE_WITNESS_ENQUEUE');key,row=late[0]
 need(row['kind']=='kernel'and row['runtime_correlation_id']==0 and row['driver_cbid']==307
      and row['driver_exit_sequence']<slots[5]['sequence'],'LATE_WITNESS_IS_DRIVER_ONLY_BEFORE_DEVICE_READBACK')
 matching=[k for k in kernels if(k['context_id'],k['correlation_id'])==key]
 need(len(matching)==1 and stages[40]['timestamp_ns']<=matching[0]['start_ns']<matching[0]['end_ns']<=slots[5]['timestamp_ns']<=stages[50]['timestamp_ns'],
      'ACTUAL_LATE_GPU_ACTIVITY_WITHIN_ATEXIT_AND_READBACK_BOUNDARY')
 known_kernels=[k for k in kernels if between(executing[(k['context_id'],k['correlation_id'])],stages[10]['sequence'],slots[4]['sequence'])]
 teardown=[k for k in kernels if between(executing[(k['context_id'],k['correlation_id'])],slots[4]['sequence'],stages[20]['sequence'])]
 need(len(known_kernels)>=29 and all(stages[10]['timestamp_ns']<=k['start_ns']<k['end_ns']<=slots[4]['timestamp_ns']for k in known_kernels),
      'KNOWN_TORCH_WORK_SYNCHRONIZED_BEFORE_FINAL_VALUE_READBACK')
 return {'known_torch_additions':29,'known_late_counter_increments':1,'known_workload_kernel_records':len(known_kernels),
  'post_readback_python_teardown_kernel_records':len(teardown),
  'late_witness_kernel_records':1,'late_witness_union_ns':matching[0]['end_ns']-matching[0]['start_ns'],
  'total_kernel_events_not_assumed_to_be_30':True}

def lifecycle_ledger(record,stages,slots,sequences):
 reg=record['atexit_registration'];exact(reg,('ordinary_registration','after_python_main','sequence','timestamp_ns'),'CLOSED_ORDINARY_ATEXIT_REGISTRATION')
 need(reg['ordinary_registration']is True and reg['after_python_main']is True,'ORDINARY_POST_PYTHON_REGISTRATION_REQUIRED')
 sequences.add(reg['sequence'],'ordinary-atexit-registration');integer(reg['timestamp_ns'],'EXACT_ATEXIT_REGISTRATION_CLOCK',1)
 need(stages[20]['sequence']<reg['sequence']<stages[30]['sequence']and stages[20]['timestamp_ns']<=reg['timestamp_ns']<=stages[30]['timestamp_ns'],
      'REGISTRATION_STRICTLY_AFTER_PYTHON_BEFORE_MAIN_RETURN')
 refs=record['observer_references'];bounded(refs,4,'EXACT_FOUR_OBSERVER_REFERENCE_EVENTS');need(len(refs)==4,'EXACT_FOUR_OBSERVER_REFERENCE_EVENTS')
 states={1:0,2:0};retains=releases=0;timeline=[(r['sequence'],r['timestamp_ns'])for r in record['stages']+record['values']]+[(reg['sequence'],reg['timestamp_ns'])]
 for row,(owner,operation)in zip(refs,((1,'retain'),(2,'retain'),(2,'release'),(1,'release'))):
  exact(row,('owner_id','operation','status','sequence','timestamp_ns'),'CLOSED_OBSERVER_REFERENCE_EVENT')
  integer(row['owner_id'],'EXACT_OBSERVER_OWNER_ID',owner,owner);integer(row['status'],'SUCCESSFUL_OBSERVER_REFERENCE_STATUS',0,0)
  need(type(row['operation'])is str and row['operation']==operation,'EXACT_OWNED_REFERENCE_EVENT_ORDER')
  sequences.add(row['sequence'],'observer-reference');integer(row['timestamp_ns'],'EXACT_OBSERVER_REFERENCE_CLOCK',1)
  if operation=='retain':need(states[owner]==0,'OWNER_RETAINED_EXACTLY_ONCE');states[owner]=1;retains+=1
  else:need(states[owner]==1,'OWNER_RELEASES_ONLY_ITS_RETAIN');states[owner]=0;releases+=1
  timeline.append((row['sequence'],row['timestamp_ns']))
 a,b,c,d=refs
 need(a['sequence']<stages[10]['sequence']<b['sequence']<stages[20]['sequence']
      and record['lifecycle']['first_cuda_ns']<=a['timestamp_ns']<=stages[10]['timestamp_ns']<=b['timestamp_ns']<=stages[20]['timestamp_ns'],
      'OWNED_EARLY_AND_LATE_RETAINS_IN_AUTHENTIC_PHASES')
 need(stages[50]['sequence']<c['sequence']<d['sequence']<stages[60]['sequence']
      and stages[50]['timestamp_ns']<=c['timestamp_ns']<=d['timestamp_ns']<=stages[60]['timestamp_ns'],
      'LATE_THEN_EARLY_OWNED_RELEASE_BEFORE_DRIVER_SHUTDOWN')
 timeline.sort();need(all(a[1]<=b[1]for a,b in zip(timeline,timeline[1:])),'ONE_GLOBAL_CUPTI_MARKER_REFERENCE_REGISTRATION_CLOCK')
 close=record['closing']
 need(close['observer_primary_retains']==retains==2 and close['observer_primary_releases']==releases==2
      and close['observer_references_outstanding']==sum(states.values())==0,'DECLARED_OWNED_REFERENCE_TOTALS_MATCH_LEDGER')
 return {'observer_retains':retains,'observer_releases':releases,'observer_references_outstanding':0,
  'runtime_reference_state_inferred':False,'ordinary_registration_after_python_before_main_return':True}

def verify_numeric(record):
 """The caller separately checks closed top schema/source/custody/loss/fixture."""
 context=integer(record['closing']['context_id'],'ONE_POSITIVE_PRIMARY_CONTEXT_ID',1,UINT32)
 seq=Sequences();stages,slots=stage_values(record['stages'],record['values'],record['lifecycle'],seq)
 ledger=lifecycle_ledger(record,stages,slots,seq)
 nodes,roots,originals,instances=graph_resources(record['graph_nodes'],record['graph_instantiations'],seq)
 launches,executing,capture,aliases=launch_index(record['launches'],instances,originals,context,seq)
 metrics=kernel_joins(record['kernels'],executing,launches,nodes,roots,originals,record['lifecycle'],context)
 witnesses=known_fixture_witnesses(record['kernels'],launches,executing,stages,slots)
 integer(record['expected_kernel_executions'],'EXACT_DECLARED_DERIVED_EXECUTION_TOTAL');integer(record['observed_kernel_events'],'EXACT_DECLARED_ACTIVITY_TOTAL')
 need(record['expected_kernel_executions']==record['observed_kernel_events']==metrics['kernel_events'],'DECLARED_COUNTS_MATCH_INDEPENDENT_DERIVATION')
 exact(record['index'],('qualified','kernel_union_ns','logical_launches','probes','memory_bytes','error'),'CLOSED_NATIVE_INDEX_METRICS')
 index=record['index'];need(index['qualified']is True and index['error']is None,'NATIVE_INDEX_COMPLETED_WITHOUT_ERROR')
 for key in ('kernel_union_ns','logical_launches','probes','memory_bytes'):integer(index[key],'EXACT_INDEX_METRIC_INTEGER')
 need(index['kernel_union_ns']==metrics['kernel_union_ns']and index['logical_launches']==len(launches)
      and 0<index['probes']<1<<63 and index['memory_bytes']==148242608,'INDEX_METRICS_MATCH_RECOMPUTED_NUMERIC_LEDGER')
 return {'metrics':metrics,'known_workload_witnesses':witnesses,'observer_reference_ledger':ledger,'launch_aliases':aliases,'global_sequence_identities':len(seq.owners),
  'graph_instantiations':len(instances),'full_request_kernel_time_established':False,'model_request_qualified':False}
