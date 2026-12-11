"""Independent CPU-only Maya GPU0 source/creator and atexit numeric joins; unqualified model candidate.

No CUDA, Torch, application imports, service calls or resource operations.
This module alone gives no hardware, model-request or financial authority.
"""
from __future__ import annotations
from collections import Counter,defaultdict

UINT64=(1<<64)-1;UINT32=(1<<32)-1
MAX_EVENTS=524288;MAX_NODES=65536;MAX_GRAPHS=8192
KERNEL_KEYS=('start_ns','end_ns','device_id','context_id','stream_id','correlation_id','graph_id','graph_node_id','grid_id')
LAUNCH_KEYS=('kind','correlation_id','context_id','stream_id','graph_id','graph_exec_id','expected_nodes','capture_active','result',
 'runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid','runtime_entry_sequence','runtime_exit_sequence','driver_exit_sequence','host_thread_id')
NODE_KEYS=('graph_id','node_id','original_graph_id','original_node_id','node_type','raw_created_node_type','created_sequence','cloned_sequence','source_graph_id','source_node_id','type_authority','source_budget_admitted')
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
 bounded(values,1,'ONE_EXACT_LATE_NATIVE_READBACK_REQUIRED');need(len(values)==1,'ONE_EXACT_LATE_NATIVE_READBACK_REQUIRED')
 slots={};row=values[0];exact(row,VALUE_KEYS,'CLOSED_NATIVE_READBACK_SCHEMA')
 need(type(row['slot'])is int and row['slot']==5,'ONLY_LATE_DIAGNOSTIC_VALUE_SLOT')
 for key in ('expected','observed'):integer(row[key],'EXACT_NATIVE_READBACK_INTEGER')
 need(row['expected']==row['observed']==1,'EXACT_LATE_COUNTER_READBACK_REQUIRED');sequences.add(row['sequence'],'value')
 integer(row['timestamp_ns'],'EXACT_CUPTI_READBACK_TIMESTAMP',1)
 low,high=indexed[40],indexed[50]
 need(low['sequence']<row['sequence']<high['sequence']and low['timestamp_ns']<=row['timestamp_ns']<=high['timestamp_ns'],
      'LATE_READBACK_WITHIN_AUTHENTIC_NATIVE_PHASE')
 slots[5]=row;timeline.append((row['sequence'],row['timestamp_ns']))
 timeline.sort();need(all(a[1]<=b[1]for a,b in zip(timeline,timeline[1:])),'ONE_ORDERED_CUPTI_MARKER_CLOCK')
 need(clock['collector_start_ns']<=clock['first_cuda_ns']<=indexed[10]['timestamp_ns']
      and indexed[80]['timestamp_ns']<=clock['driver_shutdown_ns']<=indexed[90]['timestamp_ns']<=clock['collector_finish_ns'],
      'STAGES_CLOSED_WITHIN_FULL_NATIVE_CAPTURE_CLOCK')
 return indexed,slots

def graph_resources(nodes,instances,sequences):
 bounded(nodes,MAX_NODES,'BOUNDED_CANONICAL_GRAPH_RESOURCES');bounded(instances,MAX_GRAPHS,'BOUNDED_GRAPH_INSTANTIATIONS')
 table={};originals=defaultdict(set);all_originals=defaultdict(set);global_ids=set();inst={};source_first={}
 for row in instances:
  exact(row,INSTANCE_KEYS,'CLOSED_GRAPH_INSTANTIATION_SCHEMA')
  for key in INSTANCE_KEYS:integer(row[key],'EXACT_GRAPH_INSTANTIATION_INTEGER',0,UINT32 if key in('graph_id','graph_exec_id')else UINT64)
  sequences.add(row['sequence'],'graph-instantiation');need(row['graph_id']>0 and row['graph_exec_id']>0 and row['flags']==1 and row['result']==0 and 0<row['expected_nodes']<=MAX_NODES,'SUPPORTED_SUCCESSFUL_GRAPH_INSTANTIATION')
  key=(row['graph_id'],row['graph_exec_id']);need(key not in inst,'DUPLICATE_GRAPH_EXECUTABLE_INSTANTIATION');inst[key]=row
  source_first[row['graph_id']]=min(source_first.get(row['graph_id'],row['sequence']),row['sequence'])
 for row in nodes:
  exact(row,NODE_KEYS,'CLOSED_SOURCE_TYPED_GRAPH_NODE_SCHEMA')
  for key in NODE_KEYS:
   if key not in('node_type','type_authority','source_budget_admitted'):integer(row[key],'EXACT_GRAPH_RESOURCE_INTEGER',0,UINT32 if key in('graph_id','original_graph_id','source_graph_id','raw_created_node_type')else UINT64)
  need(row['graph_id']>0 and row['node_id']>0 and row['created_sequence']>0 and type(row['source_budget_admitted'])is bool,'OBSERVED_CANONICAL_GRAPH_NODE')
  key=(row['graph_id'],row['node_id']);need(key not in table and row['node_id']not in global_ids,'GLOBAL_GRAPH_NODE_ID_REUSED');table[key]=row;global_ids.add(row['node_id'])
  sequences.add(row['created_sequence'],'node-created')
  if row['cloned_sequence']:sequences.add(row['cloned_sequence'],'node-cloned')
  parent=(row['original_graph_id'],row['original_node_id'])
  if parent==(0,0):need(row['cloned_sequence']==0,'ORIGINAL_RESOURCE_HAS_NO_CLONE_REFINEMENT');all_originals[row['graph_id']].add(key)
  else:need(parent[0]>0 and parent[1]>0 and parent[0]!=key[0]and row['cloned_sequence']>row['created_sequence'],'AUTHENTIC_ORDERED_DISTINCT_GRAPH_CLONE')
 need(len({key[0]for key in table})<=MAX_GRAPHS,'BOUNDED_GRAPH_IDENTITIES')
 roots={}
 for key,row in table.items():
  parent=(row['original_graph_id'],row['original_node_id']);is_source=row['graph_id']in source_first and parent==(0,0)
  need(not(row['graph_id']in source_first and parent!=(0,0)),'SOURCE_GRAPH_CANNOT_CONTAIN_CLONE_DEFINITION')
  if is_source:
   need(type(row['node_type'])is int and row['node_type']in(0,1)and row['source_budget_admitted']is True
    and(row['source_graph_id'],row['source_node_id'])==key and row['type_authority']=='closed_captured_creator'
    and row['created_sequence']<source_first[row['graph_id']],'SOURCE_NODE_TYPED_ONLY_BY_CLOSED_CAPTURED_CREATOR')
   roots[key]=key
  elif parent in table and table[parent]['source_budget_admitted']is True:
   root=table[parent];need(root['original_graph_id']==root['original_node_id']==0 and parent[0]in source_first
    and root['created_sequence']<row['created_sequence'],'ONLY_SINGLE_LEVEL_HISTORICAL_SOURCE_CLONE')
   need(row['source_budget_admitted']is True and type(row['node_type'])is int and row['node_type']==root['node_type']
    and(row['source_graph_id'],row['source_node_id'])==parent and row['type_authority']=='historical_creator_source_clone','CLONE_TYPE_ONLY_FROM_AUTHENTICATED_SOURCE_LINEAGE');roots[key]=parent
  else:
   need(row['node_type']is None and row['source_budget_admitted']is False and row['source_graph_id']==row['source_node_id']==0
    and row['type_authority']=='unassigned_resource_only','UNASSIGNED_RESOURCE_RETAINS_NO_TYPE_OR_BUDGET')
 for graph in source_first:
  members=all_originals[graph];need(members,'SOURCE_GRAPH_HAS_OBSERVED_ORIGINAL_MEMBERS')
  for key in members:
   need(key in roots and roots[key]==key,'ALL_SOURCE_MEMBERS_AUTHENTICATED')
   if table[key]['node_type']==0:originals[graph].add(key)
  need(originals[graph],'SOURCE_GRAPH_HAS_POSITIVE_KERNEL_BUDGET')
 for row in instances:
  need(len(originals[row['graph_id']])==row['expected_nodes'],'INSTANTIATION_BUDGET_COUNTS_ONLY_SOURCE_KERNELS')
 return table,roots,originals,inst

RAW_KEYS=('callback_id','graph_id','node_id','original_node_id','host_thread_id','sequence','driver_origin_cbid','driver_origin_correlation_id','raw_node_type')
FRAME_KEYS=('host_thread_id','context_id','stream_id','correlation_id','driver_cbid','capture_active','enter_sequence','created_sequence','exit_sequence','graph_id','node_id','raw_callback_node_type','derived_node_type','status','closed','query_checks','last_query_sequence')
def creator_source_provenance(record,nodes,roots,instances,launches,sequences,context):
 raw=record['raw_resource_observations'];bounded(raw,262144,'BOUNDED_RAW_RESOURCE_OBSERVATIONS');by_sequence={};created={};cloned={};destroyed=0
 for row in raw:
  exact(row,RAW_KEYS,'CLOSED_RAW_RESOURCE_OBSERVATION')
  for key in RAW_KEYS:
   if key!='raw_node_type':integer(row[key],'EXACT_RAW_RESOURCE_INTEGER',0,UINT64 if key in('node_id','original_node_id','sequence')else UINT32)
  need(row['host_thread_id']>0 and row['callback_id']in(10,12,13,14,20),'OBSERVED_KNOWN_RESOURCE_CALLBACK')
  need(row['sequence']not in by_sequence,'DUPLICATE_RAW_RESOURCE_SEQUENCE');by_sequence[row['sequence']]=row
  if row['callback_id']in(12,13,20):integer(row['raw_node_type'],'EXACT_RAW_CALLBACK_TYPE_DIAGNOSTIC',0,UINT32)
  else:need(row['raw_node_type']is None,'DESTROY_CALLBACK_HAS_NO_TYPE_AUTHORITY');destroyed+=1
  if row['callback_id']in(10,12,14):
   need(row['graph_id']==row['node_id']==row['original_node_id']==0,'STARTING_AND_DESTROYING_UNBOUND_DIAGNOSTICS_ONLY');sequences.add(row['sequence'],'raw-unbound-lifetime')
  else:
   key=(row['graph_id'],row['node_id']);need(key in nodes,'RAW_CREATED_OR_CLONED_HAS_CANONICAL_RESOURCE');node=nodes[key]
   if row['callback_id']==13:
    need(key not in created and row['sequence']==node['created_sequence']and row['original_node_id']==0 and row['raw_node_type']==node['raw_created_node_type'],'EXACT_RAW_CREATED_TO_CANONICAL_RESOURCE_JOIN');created[key]=row
   else:
    need(key not in cloned and row['sequence']==node['cloned_sequence']and row['original_node_id']==node['original_node_id']and node['cloned_sequence']>0,'EXACT_RAW_CLONED_TO_CANONICAL_REFINEMENT');cloned[key]=row
 need(set(created)==set(nodes)and set(cloned)=={key for key,node in nodes.items()if node['cloned_sequence']},'ALL_CANONICAL_RESOURCE_CREATION_AND_CLONE_OBSERVATIONS_RETAINED')
 c=record['creator_provenance'];exact(c,('policy','requires_external_native_calibration','require_driver_queries','frame_count','binding_count','complete','error','probes','memory_bytes','frames'),'CLOSED_CREATOR_PROVENANCE')
 need(c['policy']=='captured_driver_307_kernel_281_memcpy'and c['requires_external_native_calibration']is True and c['require_driver_queries']is False and c['complete']is True and c['error']is None,'CLOSED_CREATOR_POLICY_WITH_EXTERNAL_NATIVE_PREREQUISITE')
 frames=c['frames'];bounded(frames,MAX_NODES,'BOUNDED_CAPTURED_CREATOR_FRAMES')
 for key in('frame_count','binding_count','probes','memory_bytes'):integer(c[key],'BOUNDED_CREATOR_COUNTER',0,1<<32)
 need(c['frame_count']==c['binding_count']==len(frames)and 0<c['memory_bytes']<=1024**3,'COMPLETE_CREATOR_BINDING_COUNTS')
 bound={};creator_correlations=set();frame_windows=defaultdict(list);kernel_captures={key:row for key,row in launches.items()if row['capture_active']}
 for frame in frames:
  exact(frame,FRAME_KEYS,'CLOSED_CAPTURED_DRIVER_CREATOR_FRAME')
  for key in FRAME_KEYS:integer(frame[key],'EXACT_CREATOR_FRAME_INTEGER',0,UINT64 if key in('enter_sequence','created_sequence','exit_sequence','node_id','last_query_sequence')else UINT32)
  key=(frame['graph_id'],frame['node_id']);node=nodes.get(key)
  need(node is not None and key not in bound and frame['context_id']==context and frame['host_thread_id']>0 and frame['correlation_id']>0
   and frame['driver_cbid']in(307,281)and frame['derived_node_type']==(0 if frame['driver_cbid']==307 else 1)
   and frame['capture_active']==frame['closed']==1 and frame['status']==frame['query_checks']==frame['last_query_sequence']==0
   and frame['enter_sequence']<frame['created_sequence']<frame['exit_sequence']and frame['enter_sequence']>0
   and frame['created_sequence']==node['created_sequence']and frame['raw_callback_node_type']==node['raw_created_node_type'],'CLOSED_SUCCESSFUL_CALIBRATED_CAPTURE_CREATOR')
  correlation=(frame['context_id'],frame['correlation_id']);need(correlation not in creator_correlations,'UNIQUE_DRIVER_CORRELATION_ACROSS_ALL_CREATOR_FRAMES');creator_correlations.add(correlation)
  observation=created[key];need(observation['host_thread_id']==frame['host_thread_id']and observation['driver_origin_cbid']==frame['driver_cbid']
   and observation['driver_origin_correlation_id']==frame['correlation_id'],'CREATOR_BOUND_TO_ACTUAL_CREATED_CALLBACK_NOT_RAW_TYPE')
  sequences.add(frame['enter_sequence'],'creator-driver-enter');frame_windows[frame['host_thread_id']].append((frame['enter_sequence'],frame['exit_sequence']))
  launch=kernel_captures.get((context,frame['correlation_id']))
  if frame['driver_cbid']==307:
   need(launch is not None and launch['driver_exit_sequence']==frame['exit_sequence']and launch['stream_id']==frame['stream_id']
    and launch['host_thread_id']==frame['host_thread_id'],'CAPTURED_KERNEL_DEFINITION_JOINS_CLOSED_CREATOR_DRIVER_FRAME')
  else:
   need((context,frame['correlation_id'])not in launches,'COPY_CREATOR_NEVER_COUNTED_AS_KERNEL_ENQUEUE');sequences.add(frame['exit_sequence'],'creator-copy-driver-exit')
  bound[key]=frame
 need({(f['context_id'],f['correlation_id'])for f in frames if f['driver_cbid']==307}==set(kernel_captures),'EVERY_CAPTURED_KERNEL_DEFINITION_HAS_ONE_CREATOR')
 for windows in frame_windows.values():
  windows.sort();need(all(a[1]<b[0]for a,b in zip(windows,windows[1:])),'SERIAL_CAPTURED_DRIVER_FRAMES_PER_THREAD')
 first={}
 for instance in instances.values():first[instance['graph_id']]=min(first.get(instance['graph_id'],instance['sequence']),instance['sequence'])
 source_nodes=0
 for key,node in nodes.items():
  if node['source_budget_admitted']is True and node['original_node_id']==0:
   f=bound.get(key);need(f is not None and f['derived_node_type']==node['node_type']and f['exit_sequence']<first[node['graph_id']],'ALL_ORIGINAL_SOURCE_TYPES_PROVED_BY_CLOSED_PREINSTANTIATION_CREATOR');source_nodes+=1
 a=record['source_authority'];exact(a,('complete','source_graphs','resource_nodes','probes','memory_bytes','error'),'CLOSED_SOURCE_AUTHORITY_INDEX')
 for key in('source_graphs','resource_nodes','probes','memory_bytes'):integer(a[key],'BOUNDED_SOURCE_AUTHORITY_COUNTER',0,1<<32)
 need(a['complete']is True and a['error']is None and a['source_graphs']==len(first)and a['resource_nodes']==len(nodes)and 0<a['memory_bytes']<=1024**3,'SOURCE_INDEX_COUNTS_MATCH_INDEPENDENT_RESOURCES')
 return {'creator_frames':len(frames),'source_graphs':len(first),'source_original_nodes':source_nodes,'raw_resource_observations':len(raw),'destroying_callbacks_unbound':destroyed,
  'unassigned_resource_nodes':sum(n['source_budget_admitted']is False for n in nodes.values()),'source_kernel_nodes':sum(n['source_budget_admitted']is True and n['original_node_id']==0 and n['node_type']==0 for n in nodes.values()),
  'source_copy_nodes':sum(n['source_budget_admitted']is True and n['original_node_id']==0 and n['node_type']==1 for n in nodes.values()),
  'raw_callback_type_supplies_authority':False,'driver_queries_by_model_observer':0,'external_native_creator_calibration_required':True}

def launch_index(rows,instances,originals,context,sequences):
 bounded(rows,MAX_EVENTS,'BOUNDED_NUMERIC_LAUNCH_LEDGER');need(rows,'ORDINARY_ENQUEUE_LEDGER_REQUIRED')
 launches={};executing={};capture=[];windows=defaultdict(list);nested=0;driver_only=0
 for row in rows:
  exact(row,LAUNCH_KEYS,'CLOSED_REQUEST_LAUNCH_SCHEMA')
  need(row['kind']in('kernel','graph')and type(row['capture_active'])is bool,'SUPPORTED_TYPED_LAUNCH_ONLY')
  for key in LAUNCH_KEYS:
   if key not in('kind','capture_active'):integer(row[key],'EXACT_NUMERIC_REQUEST_LAUNCH',0,UINT32 if key in('correlation_id','context_id','stream_id','graph_id','graph_exec_id','runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid','host_thread_id')else UINT64)
  need(row['host_thread_id']>0,'POSITIVE_OBSERVED_HOST_THREAD_ID')
  need(row['context_id']==context and row['correlation_id']>0 and row['correlation_id']==row['driver_correlation_id']and row['result']==0,
       'ONE_SUCCESSFUL_CORRELATED_PRIMARY_CONTEXT_LAUNCH')
  need(row['driver_cbid']==(307 if row['kind']=='kernel'else 514),'CALIBRATED_DRIVER_KERNEL_OR_GRAPH_CBID')
  sequences.add(row['driver_exit_sequence'],'driver-exit');runtime=row['runtime_correlation_id']
  if runtime:
   nested+=1;need(runtime==row['driver_correlation_id']and row['runtime_cbid']==(211 if row['kind']=='kernel'else 311),
    'ONLY_NATIVE_QUALIFIED_SHARED_CORRELATION_RUNTIME_ALIAS')
   entry,exit_=row['runtime_entry_sequence'],row['runtime_exit_sequence'];need(0<entry<row['driver_exit_sequence']<exit_,'AUTHENTIC_NESTED_DRIVER_EXIT')
   sequences.add(entry,'runtime-enter');sequences.add(exit_,'runtime-exit');windows[row['host_thread_id']].append((entry,exit_))
  else:
   driver_only+=1;need(row['runtime_cbid']==row['runtime_entry_sequence']==row['runtime_exit_sequence']==0,'DRIVER_ONLY_HAS_NO_RUNTIME_ALIAS')
  key=(row['context_id'],row['correlation_id']);need(key not in launches,'CANONICAL_ENQUEUE_IDENTITY_REUSED');launches[key]=row
  if row['kind']=='kernel':need(row['graph_id']==row['graph_exec_id']==0 and row['expected_nodes']==1,'ONE_KERNEL_FOR_ORDINARY_KERNEL_ENQUEUE')
  else:
   need(not row['capture_active'],'GRAPH_REPLAY_NOT_CAPTURE_DEFINITION')
   instance=instances.get((row['graph_id'],row['graph_exec_id']))
   need(instance is not None and instance['sequence']<row['driver_exit_sequence']and row['expected_nodes']==instance['expected_nodes']
        and row['expected_nodes']==len(originals.get(row['graph_id'],set())),'REPLAY_JOINS_AUTHENTIC_EXECUTABLE_NODE_SET')
  if row['capture_active']:need(row['kind']=='kernel','SUPPORTED_CAPTURE_KERNEL_DEFINITION');capture.append(row)
  else:executing[key]=row
 for thread_windows in windows.values():
  thread_windows.sort();need(all(left[1]<right[0]for left,right in zip(thread_windows,thread_windows[1:])),'SERIAL_RUNTIME_PAIR_ORDER_WITHIN_OBSERVED_HOST_THREAD')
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
  grid=(row['context_id'],row['correlation_id'],row['graph_id'],row['graph_node_id'],row['grid_id']);need(grid not in grid_identities,'DUPLICATE_GRID_IN_CANONICAL_EXECUTION');grid_identities.add(grid)
  if launch['kind']=='kernel':
   need(row['stream_id']==launch['stream_id'],'ACTIVITY_STREAM_MATCHES_ENQUEUE')
   need(row['graph_id']==row['graph_node_id']==0,'ORDINARY_KERNEL_IS_NOT_GRAPH_ACTIVITY')
  else:
   resource=(row['graph_id'],row['graph_node_id']);need(resource in roots,'ACTIVITY_GRAPH_NODE_REGISTERED')
   root=roots[resource];need(node_table[resource]['node_type']==0 and root in originals[launch['graph_id']],'ACTIVITY_CLONE_ROOT_IN_REPLAY_KERNEL_SOURCE_SET')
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
  'canonical_resource_nodes_retained':len(node_table),'admitted_kernel_resources':sum(n['source_budget_admitted']is True and n['node_type']==0 for n in node_table.values()),'execution_grid_identities':len(grid_identities)}

def model_attribution(kernels,executing,stages,slots,declared):
 late=[(key,v)for key,v in executing.items()if stages[40]['sequence']<v['driver_exit_sequence']<stages[50]['sequence']]
 need(len(late)==1,'EXACT_ONE_LATE_WITNESS_ENQUEUE');key,row=late[0]
 need(row['kind']=='kernel'and row['runtime_correlation_id']==0 and row['driver_cbid']==307
      and row['driver_exit_sequence']<slots[5]['sequence'],'LATE_WITNESS_IS_DRIVER_ONLY_BEFORE_DEVICE_READBACK')
 matching=[];model=[]
 for kernel in kernels:
  if(kernel['context_id'],kernel['correlation_id'])==key:matching.append(kernel)
  else:model.append(kernel)
 need(len(matching)==1 and model,'ONE_DIAGNOSTIC_AND_POSITIVE_MODEL_ASSOCIATED_ACTIVITY_SET')
 witness=matching[0]
 need(stages[40]['timestamp_ns']<=witness['start_ns']<witness['end_ns']<=slots[5]['timestamp_ns']<=stages[50]['timestamp_ns'],
      'ACTUAL_LATE_GPU_ACTIVITY_WITHIN_DSO_AND_READBACK_BOUNDARY')
 model_union,_=interval_union((k['start_ns'],k['end_ns'])for k in model)
 diagnostic_union,_=interval_union((k['start_ns'],k['end_ns'])for k in matching)
 overall,_=interval_union((k['start_ns'],k['end_ns'])for k in kernels)
 overlap=model_union+diagnostic_union-overall
 need(0<=overlap<=min(model_union,diagnostic_union),'VALID_INDEPENDENT_MODEL_DIAGNOSTIC_OVERLAP')
 exact(declared,('model_kernel_union_ns','diagnostic_kernel_union_ns','overlap_ns','diagnostic_context_id','diagnostic_correlation_id',
  'diagnostic_kernel_events','known_model_additions_assumed','whole_process_gpu_child_scope_qualified'),'CLOSED_MODEL_ATTRIBUTION_SCHEMA')
 for field in ('model_kernel_union_ns','diagnostic_kernel_union_ns','overlap_ns','diagnostic_context_id','diagnostic_correlation_id','diagnostic_kernel_events'):
  integer(declared[field],'EXACT_MODEL_ATTRIBUTION_INTEGER')
 need(declared['model_kernel_union_ns']==model_union and declared['diagnostic_kernel_union_ns']==diagnostic_union and declared['overlap_ns']==overlap
      and declared['diagnostic_context_id']==key[0]and declared['diagnostic_correlation_id']==key[1]and declared['diagnostic_kernel_events']==1
      and declared['known_model_additions_assumed']is False and declared['whole_process_gpu_child_scope_qualified']is False,
      'INDEPENDENT_RECOMPUTED_UNIONS_AND_EXACT_LATE_DIAGNOSTIC_BINDING')
 return {'model_associated_kernel_records':len(model),'model_kernel_union_ns':model_union,'diagnostic_kernel_records':1,
  'diagnostic_kernel_union_ns':diagnostic_union,'overlap_ns':overlap,'whole_process_gpu_child_scope_qualified':False,
  'model_union_recomputed_without_subtracting_diagnostic_duration':True}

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
 seq=Sequences();stages,slots=stage_values(record['stages'],record['values'],record['lifecycle'],seq);ledger=lifecycle_ledger(record,stages,slots,seq)
 nodes,roots,originals,instances=graph_resources(record['graph_nodes'],record['graph_instantiations'],seq)
 launches,executing,capture,aliases=launch_index(record['launches'],instances,originals,context,seq)
 need(all(row['driver_exit_sequence']<stages[80]['sequence']for row in launches.values())and all(row['sequence']<stages[80]['sequence']for row in instances.values()),'NO_SUCCESSFUL_CUDA_ENQUEUE_AFTER_OBSERVED_DRIVER_SHUTDOWN')
 need(all(frame['exit_sequence']<stages[80]['sequence']for frame in record['creator_provenance']['frames']),'NO_CAPTURED_CREATOR_AFTER_DRIVER_SHUTDOWN')
 authority=creator_source_provenance(record,nodes,roots,instances,launches,seq,context)
 metrics=kernel_joins(record['kernels'],executing,launches,nodes,roots,originals,record['lifecycle'],context)
 attribution=model_attribution(record['kernels'],executing,stages,slots,record['model_attribution'])
 integer(record['expected_kernel_executions'],'EXACT_DECLARED_DERIVED_EXECUTION_TOTAL');integer(record['observed_kernel_events'],'EXACT_DECLARED_ACTIVITY_TOTAL')
 need(record['expected_kernel_executions']==record['observed_kernel_events']==metrics['kernel_events'],'DECLARED_COUNTS_MATCH_INDEPENDENT_DERIVATION')
 exact(record['index'],('qualified','kernel_union_ns','logical_launches','probes','memory_bytes','error'),'CLOSED_NATIVE_INDEX_METRICS')
 index=record['index'];need(index['qualified']is True and index['error']is None,'NATIVE_INDEX_COMPLETED_WITHOUT_ERROR')
 for key in ('kernel_union_ns','logical_launches','probes','memory_bytes'):integer(index[key],'EXACT_INDEX_METRIC_INTEGER')
 need(index['kernel_union_ns']==metrics['kernel_union_ns']and index['logical_launches']==len(launches)
      and 0<index['probes']<1<<63 and index['memory_bytes']==148242608,'INDEX_METRICS_MATCH_RECOMPUTED_NUMERIC_LEDGER')
 return {'metrics':metrics,'observer_reference_ledger':ledger,'source_creator_authority':authority,'model_attribution':attribution,'launch_aliases':aliases,'global_sequence_identities':len(seq.owners),
  'graph_instantiations':len(instances),'full_request_kernel_time_established':False,'model_request_qualified':False}
