"""Independent typed joins for fixed Driver-only mixed captured graph."""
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
NODE=('graph_id','node_id','original_graph_id','original_node_id','node_type','raw_created_node_type','created_sequence','cloned_sequence','destroyed_sequence','type_source_node_id','type_query_sequence','type_authority','source_budget_admitted')
COPY=('start_ns','end_ns','bytes','graph_node_id','copy_count','copy_kind','src_kind','dst_kind','flags','device_id','context_id','stream_id','correlation_id','runtime_correlation_id','graph_id')
CALL=('cbid','correlation_id','context_id','stream_id','copy_kind','bytes','sequence','capture_active','result')
def verify_numeric(r):
 seqs=set()
 def seq(n):integer(n,'POSITIVE_GLOBAL_SEQUENCE',1);need(n not in seqs,'REUSED_GLOBAL_SEQUENCE');seqs.add(n)
 context=integer(r['context_lifecycle']['context_id'],'ONE_POSITIVE_CONTEXT',1,U32)
 clock=r['lifecycle'];g=r['control_graph'];back=r['readbacks']
 exact(g,('graph_id','graph_exec_id','kernel_a_node_id','memcpy_node_id','kernel_b_node_id','source_node_count','kernel_nodes','memcpy_nodes','replays','sequence','timestamp_ns','flags'),'CLOSED_MIXED_GRAPH_ROLES')
 for k in g:integer(g[k],'EXACT_GRAPH_ROLE_INTEGER',1,U32 if k in('graph_id','graph_exec_id','source_node_count','kernel_nodes','memcpy_nodes','replays')else U64)
 need(g['source_node_count']==3 and g['kernel_nodes']==2 and g['memcpy_nodes']==1 and g['replays']==4 and g['flags']==1,'FIXED_TWO_KERNEL_ONE_COPY_FOUR_REPLAY_GRAPH')
 roles=(g['kernel_a_node_id'],g['memcpy_node_id'],g['kernel_b_node_id']);need(len(set(roles))==3,'THREE_DISTINCT_GRAPH_ROLES');seq(g['sequence'])
 exact(back,('a','b','sequence','timestamp_ns'),'CLOSED_MIXED_READBACKS')
 for k in back:integer(back[k],'EXACT_CONTROL_READBACK_INTEGER',1)
 need(back['a']==4 and back['b']==5 and g['sequence']<back['sequence'],'AUTHENTIC_A4_B5_READBACKS');seq(back['sequence'])
 need(clock['first_cuda_ns']<=g['timestamp_ns']<=back['timestamp_ns']<=clock['final_sync_ns'],'GRAPH_AND_READBACK_IN_LIVE_CAPTURE')
 nodes=r['graph_nodes'];bounded(nodes,32,'BOUNDED_GRAPH_NODES');table={};ids=set();clones=0
 for n in nodes:
  exact(n,NODE,'CLOSED_GRAPH_RESOURCE')
  for k in NODE:
   if k not in('type_authority','node_type','source_budget_admitted'):integer(n[k],'EXACT_GRAPH_RESOURCE_INTEGER',0,U32 if k in('graph_id','original_graph_id','raw_created_node_type')else U64)
  need(type(n['source_budget_admitted'])is bool,'EXACT_SOURCE_BUDGET_ADMISSION_FLAG')
  if n['source_budget_admitted']:integer(n['node_type'],'EXACT_AUTHENTICATED_SOURCE_NODE_TYPE',0,1)
  else:need(n['node_type']is None,'UNASSIGNED_RESOURCES_REMAIN_UNTYPED')
  need(n['graph_id']>0 and n['node_id']>0 and n['node_id']not in ids,'UNIQUE_GRAPH_RESOURCE_IDENTITY');ids.add(n['node_id']);seq(n['created_sequence'])
  if n['original_node_id']:
   need(n['original_graph_id']>0 and n['cloned_sequence']>n['created_sequence'],'CREATED_BEFORE_CLONE_REFINEMENT');seq(n['cloned_sequence']);clones+=1
  else:need(n['original_graph_id']==n['cloned_sequence']==0,'UNCLONED_NODE_HAS_NO_ORIGINAL')
  table[(n['graph_id'],n['node_id'])]=n
 roots={}
 for key,n in table.items():
  if n['original_node_id']:
   p=table.get((n['original_graph_id'],n['original_node_id']));need(p is not None and p['original_node_id']==0 and p['graph_id']!=n['graph_id']and p['node_type']==n['node_type']and p['created_sequence']<n['created_sequence'],'TYPED_SINGLE_LEVEL_CLONE_FROM_EARLIER_ORIGINAL');roots[key]=(p['graph_id'],p['node_id'])
  else:roots[key]=key
 source={key:n for key,n in table.items()if n['graph_id']==g['graph_id']and not n['original_node_id']}
 need(set(source)=={(g['graph_id'],x)for x in roles}and [source[(g['graph_id'],x)]['node_type']for x in roles]==[0,1,0],'EXACT_SOURCE_KERNEL_COPY_KERNEL_RESOURCE_SET')
 for key,n in table.items():
  need(roots[key]in source or n['graph_id']!=g['graph_id']and not n['original_node_id'],'NO_UNJOINED_SOURCE_OR_CLONE')
  need(n['source_budget_admitted']is(roots[key]in source),'ONLY_EXACT_SOURCE_ROOTS_AND_AUTHENTICATED_CLONES_ADMITTED')
 inst=r['graph_instantiations'];need(type(inst)is list and len(inst)==1,'ONE_GRAPH_INSTANTIATION');i=inst[0]
 exact(i,('graph_id','graph_exec_id','flags','result','sequence','expected_nodes'),'CLOSED_GRAPH_INSTANTIATION')
 for k in i:integer(i[k],'EXACT_GRAPH_INSTANTIATION_INTEGER')
 need(i['graph_id']==g['graph_id']and i['graph_exec_id']==g['graph_exec_id']and i['flags']==1 and i['result']==0 and i['expected_nodes']==2,'ONE_SUCCESSFUL_AUTOFREE_KERNEL_BUDGET_TWO');seq(i['sequence'])
 need(max(n['created_sequence']for n in source.values())<i['sequence']<g['sequence'],'GRAPH_RESOURCES_BEFORE_INSTANTIATION_AND_ROLE_MARKER')
 launches=r['launches'];need(type(launches)is list and len(launches)==6,'TWO_CAPTURE_DEFINITIONS_AND_FOUR_REPLAYS');definitions=[];replays={}
 for l in launches:
  exact(l,LAUNCH,'CLOSED_MIXED_DRIVER_ENQUEUE');need(type(l['capture_active'])is bool,'EXACT_CAPTURE_BOOLEAN')
  for k in LAUNCH:
   if k not in('kind','capture_active'):integer(l[k],'EXACT_DRIVER_ENQUEUE_INTEGER',0,U32 if k in('correlation_id','context_id','stream_id','graph_id','graph_exec_id','runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid')else U64)
  need(l['context_id']==context and l['correlation_id']>0 and l['driver_correlation_id']==l['correlation_id']and l['result']==0,'SUCCESSFUL_SAME_CORRELATION_DRIVER_ENQUEUE')
  need(all(l[k]==0 for k in('runtime_correlation_id','runtime_cbid','runtime_entry_sequence','runtime_exit_sequence')),'NO_RUNTIME_ALIASES_IN_DRIVER_CONTROL');seq(l['driver_exit_sequence'])
  if l['capture_active']:
   need(l['kind']=='kernel'and l['driver_cbid']==307 and l['graph_id']==l['graph_exec_id']==0 and l['expected_nodes']==1,'CAPTURED_DRIVER307_DEFINITION_ONLY');definitions.append(l)
  else:
   need(l['kind']=='graph'and l['driver_cbid']==514 and l['graph_id']==g['graph_id']and l['graph_exec_id']==g['graph_exec_id']and l['expected_nodes']==2 and g['sequence']<l['driver_exit_sequence']<back['sequence'],'FOUR_SUPPORTED_GRAPH_REPLAY_ENQUEUES')
   key=(context,l['correlation_id']);need(key not in replays,'UNIQUE_GRAPH_REPLAY_CORRELATION');replays[key]=l
 need(len(definitions)==2 and len(replays)==4 and definitions[0]['correlation_id']!=definitions[1]['correlation_id'],'EXACT_CAPTURE_AND_REPLAY_COUNTS')
 def resource_before_replay(node_key,replay):
  n=table[node_key];original=table[roots[node_key]]
  need(max(n['created_sequence'],n['cloned_sequence'],original['created_sequence'])<replay['driver_exit_sequence'],'USED_GRAPH_RESOURCE_DEFINED_BEFORE_ITS_REPLAY')
 calls=r['copy_calls'];need(type(calls)is list and len(calls)==5,'FOUR_ORDINARY_COPIES_AND_ONE_CAPTURE_DEFINITION');plain={}
 for ordinal,c in enumerate(calls):
  exact(c,CALL,'CLOSED_MEMCPY_API_RECORD');need(type(c['capture_active'])is bool,'EXACT_COPY_CAPTURE_BOOLEAN')
  for k in CALL:
   if k!='capture_active':integer(c[k],'EXACT_MEMCPY_CALL_INTEGER',0,U32 if k not in('bytes','sequence')else U64)
  kind=(1,1,8,2,2)[ordinal];cbid={1:276,8:281,2:278}[kind]
  need(c['cbid']==cbid and c['copy_kind']==kind and c['context_id']==context and c['correlation_id']>0 and c['bytes']==4 and c['result']==0 and c['capture_active']is(ordinal==2),'SUPPORTED_FOUR_BYTE_DRIVER_MEMCPY_CALL');seq(c['sequence'])
  if ordinal:need(calls[ordinal-1]['sequence']<c['sequence'],'ORDERED_INIT_CAPTURE_READBACK_MEMCPY_CALLS')
  if not c['capture_active']:plain[(context,c['correlation_id'])]=c
 need(len(plain)==4,'DISTINCT_ORDINARY_COPY_IDENTITIES')
 need(definitions[0]['stream_id']>0 and all(l['stream_id']==definitions[0]['stream_id']for l in launches)
  and calls[2]['stream_id']==definitions[0]['stream_id'],'ONE_EXPLICIT_CAPTURE_AND_REPLAY_HOST_STREAM')
 need(calls[1]['sequence']<definitions[0]['driver_exit_sequence']<calls[2]['sequence']<definitions[1]['driver_exit_sequence']<i['sequence']<g['sequence']
  <min(l['driver_exit_sequence']for l in replays.values())<=max(l['driver_exit_sequence']for l in replays.values())<calls[3]['sequence']<calls[4]['sequence']<back['sequence'],'STRICT_INIT_CAPTURE_INSTANTIATE_REPLAY_READBACK_HOST_SEQUENCE')
 need(len({x['correlation_id']for x in launches+calls})==11,'DISTINCT_CONTROL_HOST_CORRELATIONS')
 kernels=r['kernels'];need(type(kernels)is list and len(kernels)==8,'EXACT_EIGHT_KERNEL_ACTIVITY_RECORDS');by_replay={key:{}for key in replays};execution=set();intervals=[]
 for k in kernels:
  exact(k,KERNEL,'CLOSED_KERNEL9_RECORD')
  for name in KERNEL:integer(k[name],'EXACT_KERNEL9_INTEGER',0,(1<<63)-1 if name=='grid_id'else U32 if name in('device_id','context_id','stream_id','correlation_id','graph_id')else U64)
  key=(k['context_id'],k['correlation_id']);root=roots.get((k['graph_id'],k['graph_node_id']))
  need(key in replays and root in((g['graph_id'],roles[0]),(g['graph_id'],roles[2]))and k['device_id']==0 and k['grid_id']>0,'KERNEL_JOINS_REPLAY_AND_AUTHENTIC_KERNEL_ROLE')
  resource_before_replay((k['graph_id'],k['graph_node_id']),replays[key])
  identity=(key,k['graph_id'],k['graph_node_id'],k['grid_id']);need(identity not in execution and root not in by_replay[key],'ONE_KERNEL_PER_REPLAY_ROLE_AND_EXECUTION_GRID');execution.add(identity);by_replay[key][root]=k
  need(g['timestamp_ns']<=k['start_ns']<k['end_ns']<=back['timestamp_ns'],'KERNEL_EXECUTES_BETWEEN_ROLE_MARKER_AND_COMPLETED_READBACK');intervals.append((k['start_ns'],k['end_ns']))
 need(all(len(value)==2 for value in by_replay.values()),'TWO_KERNEL_ACTIVITIES_PER_GRAPH_REPLAY')
 copies=r['copy_activities'];need(type(copies)is list and len(copies)==8,'EXACT_EIGHT_MEMCPY6_ACTIVITY_RECORDS');graph_copies={};plain_copies={};copy_intervals=[]
 for c in copies:
  exact(c,COPY,'CLOSED_MEMCPY6_RECORD')
  for name in COPY:integer(c[name],'EXACT_MEMCPY6_INTEGER',0,255 if name in('copy_kind','src_kind','dst_kind','flags')else U32 if name in('device_id','context_id','stream_id','correlation_id','runtime_correlation_id','graph_id')else U64)
  need(c['bytes']==4 and c['copy_count']==1 and c['device_id']==0 and c['context_id']==context and c['runtime_correlation_id']==0 and c['flags']in(0,1)
   and clock['first_cuda_ns']<=c['start_ns']<c['end_ns']<=back['timestamp_ns'],'SUPPORTED_COMPLETED_FOUR_BYTE_SINGLE_COPY')
  key=(context,c['correlation_id'])
  if c['graph_id']or c['graph_node_id']:
   need(key in replays and key not in graph_copies and roots.get((c['graph_id'],c['graph_node_id']))==(g['graph_id'],roles[1])
    and (c['copy_kind'],c['src_kind'],c['dst_kind'])==(8,3,3),'ONE_DTO_D_GRAPH_COPY_PER_REPLAY_WITH_TYPED_RESOURCE');resource_before_replay((c['graph_id'],c['graph_node_id']),replays[key]);graph_copies[key]=c
  else:
   need(key in plain and key not in plain_copies,'ONE_ORDINARY_ACTIVITY_PER_NONCAPTURED_MEMCPY_API');api=plain[key]
   need(c['copy_kind']==api['copy_kind']and c['stream_id']==api['stream_id']and (c['src_kind'],c['dst_kind'])==((1,3)if api['copy_kind']==1 else(3,1)),'MATCHED_PAGEABLE_HOST_DEVICE_COPY_DIRECTION');plain_copies[key]=c
  copy_intervals.append((c['start_ns'],c['end_ns']))
 need(set(graph_copies)==set(replays)and set(plain_copies)==set(plain),'ALL_COPY_EXECUTIONS_JOIN_EXACTLY_ONCE')
 ordered=sorted(replays,key=lambda key:replays[key]['driver_exit_sequence']);last=None
 for key in ordered:
  a=by_replay[key][(g['graph_id'],roles[0])];b=by_replay[key][(g['graph_id'],roles[2])];c=graph_copies[key]
  need(a['end_ns']<=c['start_ns']<c['end_ns']<=b['start_ns'],'ACTUAL_KERNEL_A_TO_COPY_TO_KERNEL_B_DEPENDENCY_ORDER')
  if last is not None:need(last<=a['start_ns'],'SERIAL_SAME_STREAM_GRAPH_REPLAY_EXECUTION_ORDER')
  last=b['end_ns']
 first=min(k['start_ns']for k in kernels);last=max(k['end_ns']for k in kernels)
 need(all(plain_copies[(context,c['correlation_id'])]['end_ns']<=first for c in calls[:2])and all(plain_copies[(context,c['correlation_id'])]['start_ns']>=last for c in calls[3:]),'INITIALIZATION_BEFORE_EXECUTION_AND_READBACK_AFTER_EXECUTION')
 provenance=verify_type_provenance(r,table,roots,replays,seqs,definitions,calls)
 total,duration=union(intervals);copy_total,copy_duration=union(copy_intervals)
 for name,count in(('expected_kernel_executions',8),('observed_kernel_events',8),('expected_graph_copy_executions',4),('observed_copy_events',8),('memory_record_version',6)):integer(r[name],'EXACT_CONTROL_RECORD_COUNTS',count,count)
 need(r['copy_intervals_excluded_from_kernel_union']is True,'COPY_TIME_NEVER_CHARGED_AS_KERNEL_TIME')
 index=r['index'];exact(index,('qualified','kernel_union_ns','logical_launches','probes','memory_bytes','error'),'CLOSED_MIXED_INDEX')
 for k in('kernel_union_ns','logical_launches','probes','memory_bytes'):integer(index[k],'EXACT_INDEX_METRIC')
 need(index['qualified']is True and index['error']is None and index['kernel_union_ns']==total and index['logical_launches']==6 and 0<index['probes']<1<<63 and 0<index['memory_bytes']<=1024**3,'RECOMPUTED_KERNEL_ONLY_INDEX_MATCHES')
 return {'kernel_events':8,'kernel_union_ns':total,'kernel_duration_sum_ns':duration,'memcpy_events':8,'graph_dto_d_copies':4,'ordinary_memcpy_calls':4,'captured_memcpy_definitions':1,'memcpy_union_ns_separate':copy_total,'memcpy_duration_sum_ns_separate':copy_duration,'copy_intervals_excluded_from_kernel_union':True,'captured_kernel_definitions':2,'graph_replays':4,'graph_resources':len(nodes),'graph_clone_refinements':clones,'resource_callback_events':len(nodes)+clones,'global_sequence_identities':len(seqs),'readbacks':{'a':4,'b':5},'runtime_enqueues':0,'type_provenance':provenance,'full_request_kernel_time_established':False,'model_request_qualified':False}

def verify_type_provenance(r,nodes,roots,replays,seqs,definitions,calls):
 need(r['node_type_policy']=='enumerated_source_driver_query_plus_historical_clone_activity','ONLY_OWNED_SOURCE_QUERY_AND_HISTORICAL_ALIAS_AUTHORITY')
 source={(r['control_graph']['graph_id'],x)for x in(r['control_graph']['kernel_a_node_id'],r['control_graph']['memcpy_node_id'],r['control_graph']['kernel_b_node_id'])}
 main=integer(r['type_query_main_thread_id'],'POSITIVE_TYPE_QUERY_MAIN_THREAD',1,U32);timeline=[]
 def claim(n):integer(n,'POSITIVE_TYPE_PROVENANCE_SEQUENCE',1);need(n not in seqs,'REUSED_TYPE_PROVENANCE_SEQUENCE');seqs.add(n)
 observations=r['raw_resource_observations'];bounded(observations,160,'BOUNDED_RAW_NODE_LIFECYCLE');created={};cloned={};destroy={};raw_sequences=set();previous=0
 for o in observations:
  exact(o,('callback_id','graph_id','node_id','original_node_id','raw_node_type','host_thread_id','sequence','identity_bound'),'CLOSED_RAW_RESOURCE_OBSERVATION')
  for k in('callback_id','graph_id','node_id','original_node_id','host_thread_id','sequence'):integer(o[k],'EXACT_RAW_NODE_INTEGER',0,U32 if k in('callback_id','graph_id','host_thread_id')else U64)
  need(o['callback_id']in(10,12,13,14,20)and type(o['identity_bound'])is bool and o['host_thread_id']>0 and previous<o['sequence'],'ORDERED_KNOWN_RAW_RESOURCE_CALLBACKS');previous=o['sequence'];raw_sequences.add(o['sequence']);key=(o['graph_id'],o['node_id'])
  if o['callback_id']in(10,14):need(o['raw_node_type']is None,'DESTRUCTION_HAS_NO_TYPE_AUTHORITY')
  else:integer(o['raw_node_type'],'PRESERVED_UNTRUSTED_CALLBACK_TYPE',0,U32)
  if o['callback_id']==12:need(o['identity_bound']is False and o['graph_id']==o['node_id']==o['original_node_id']==0,'STARTING_ROWS_ARE_UNBOUND_DIAGNOSTICS_ONLY')
  if o['identity_bound']:need(key in nodes,'RAW_BOUND_NODE_IDENTITY_EXISTS')
  else:need(o['node_id']==0 and o['callback_id']in(10,12,14),'ONLY_UNBOUND_LIFETIME_DIAGNOSTICS')
  if o['callback_id']==13:
   need(o['identity_bound']and key not in created and o['sequence']==nodes[key]['created_sequence']and o['original_node_id']==0
    and o['raw_node_type']==nodes[key]['raw_created_node_type'],'EXACT_CREATED_CALLBACK_AND_RAW_TYPE_JOIN');created[key]=o
  elif o['callback_id']==20:
   need(o['identity_bound']and key not in cloned and o['sequence']==nodes[key]['cloned_sequence']and o['original_node_id']==nodes[key]['original_node_id']and o['original_node_id']>0,'EXACT_CLONED_CALLBACK_LINEAGE_JOIN');cloned[key]=o
  else:
   claim(o['sequence'])
   if o['callback_id']in(10,14):destroy[o['sequence']]=o
   elif o['identity_bound']:need(o['sequence']<nodes[key]['created_sequence'],'STARTING_OBSERVATION_BEFORE_CREATED')
 need(set(created)==set(nodes)and set(cloned)=={k for k,n in nodes.items()if n['original_node_id']},'EVERY_CANONICAL_RESOURCE_HAS_ORIGINAL_RAW_OBSERVATION')
 expiry={}
 for key,n in nodes.items():
  events=[o for o in destroy.values()if o['callback_id']==10 and o['graph_id']==n['graph_id']or o['callback_id']==14 and o['identity_bound']and(o['graph_id'],o['node_id'])==key]
  expiry[key]=min((o['sequence']for o in events),default=0)
  if events:
   need(n['destroyed_sequence']in{o['sequence']for o in events},'EVERY_RAW_HANDLE_DESTRUCTION_BINDS_METADATA')
   if key in source:need(all(o['sequence']>r['readbacks']['sequence']for o in events),'OWNED_SOURCE_HANDLES_LIVE_THROUGH_READBACK')
  else:need(n['destroyed_sequence']==0,'NO_UNOBSERVED_NODE_DESTRUCTION_CLAIM')
 queries=r['driver_node_type_queries'];bounded(queries,256,'BOUNDED_DRIVER_TYPE_QUERIES');by_slot={};by_sequence={};previous=0
 for q in queries:
  exact(q,('graph_id','node_id','driver_cbid','snapshot_ordinal','host_thread_id','sequence','timestamp_ns','status','queried_type','handle_matched'),'CLOSED_DRIVER_TYPE_QUERY')
  for k in('graph_id','node_id','driver_cbid','snapshot_ordinal','host_thread_id','sequence','timestamp_ns','queried_type'):integer(q[k],'EXACT_DRIVER_TYPE_QUERY_INTEGER',0,U32 if k in('graph_id','driver_cbid','snapshot_ordinal','host_thread_id','queried_type')else U64)
  integer(q['status'],'SUCCESSFUL_DRIVER_TYPE_QUERY',0,0);key=(q['graph_id'],q['node_id']);slot=(key,q['snapshot_ordinal'])
  need(key in source and slot not in by_slot and q['driver_cbid']==509 and q['host_thread_id']==main and q['handle_matched']is True
   and q['queried_type']in(0,1)and q['queried_type']==nodes[key]['node_type']and previous<q['sequence'],'UNIQUE_ORDERED_MATCHED_MAIN_THREAD_TYPE_QUERY');previous=q['sequence'];claim(q['sequence'])
  need(nodes[key]['created_sequence']<q['sequence']and(not expiry[key]or q['sequence']<expiry[key]),'QUERY_ONLY_A_LIVE_CREATED_NODE')
  need(r['lifecycle']['first_cuda_ns']<=q['timestamp_ns']<=r['readbacks']['timestamp_ns'],'TYPE_QUERY_IN_LIVE_CONTROL_WINDOW')
  by_slot[slot]=q;by_sequence[q['sequence']]=q;timeline.append((q['sequence'],q['timestamp_ns']))
 zero={key for key,ordinal in by_slot if ordinal==0};need(zero==source,'THREE_EXISTING_SOURCE_NODE_QUERIES')
 inst=r['graph_instantiations'][0]
 need(all(by_slot[(key,0)]['sequence']<inst['sequence']for key in source),'EXISTING_SOURCE_QUERIES_BEFORE_INSTANTIATION')
 for key,n in nodes.items():
  if not n['source_budget_admitted']:
   need(n['type_source_node_id']==n['type_query_sequence']==0 and n['node_type']is None and n['type_authority']=='unassigned_resource_only','UNASSIGNED_ROWS_HAVE_NO_TYPE_AUTHORITY_OR_KERNEL_BUDGET');continue
  root=nodes[roots[key]];query=by_sequence.get(n['type_query_sequence'])
  need(n['type_source_node_id']==root['node_id']and n['type_query_sequence']==root['type_query_sequence']and query is not None
   and(query['graph_id'],query['node_id'])==roots[key]and n['node_type']==query['queried_type'],'CANONICAL_TYPE_COMES_FROM_EXACT_ORIGINAL_DRIVER_QUERY')
  need(n['type_authority']==('historical_source_clone'if n['original_node_id']else'enumerated_source_driver_api_exit'),'NO_CALLBACK_TYPE_OR_UNPROVEN_TYPE_AUTHORITY')
  need(n['type_query_sequence']==max(q['sequence']for (qkey,_),q in by_slot.items()if qkey==roots[key]),'LATEST_SUCCESSFUL_QUERY_REFERENCED_BY_CANONICAL_TYPE')
 snapshots=r['pre_replay_type_snapshots'];need(type(snapshots)is list and len(snapshots)==4,'FOUR_PRE_REPLAY_TYPE_SNAPSHOTS');ordered=sorted(replays,key=lambda k:replays[k]['driver_exit_sequence']);snap_queries=set()
 for ordinal,s in enumerate(snapshots,1):
  exact(s,('ordinal','node_count','queried_nodes','clone_derived_nodes','unassigned_nodes','begin_sequence','end_sequence','begin_timestamp_ns','end_timestamp_ns','complete'),'CLOSED_MAIN_TYPE_SNAPSHOT')
  for k in s:
   if k!='complete':integer(s[k],'EXACT_TYPE_SNAPSHOT_INTEGER',1 if k not in('clone_derived_nodes','unassigned_nodes')else 0)
  need(s['ordinal']==ordinal and s['complete']is True,'ORDERED_COMPLETE_SNAPSHOT');claim(s['begin_sequence']);claim(s['end_sequence']);replay=replays[ordered[ordinal-1]]
  lower=r['control_graph']['sequence']if ordinal==1 else replays[ordered[ordinal-2]]['driver_exit_sequence']
  need(lower<s['begin_sequence']<s['end_sequence']<replay['driver_exit_sequence'],'SNAPSHOT_AFTER_PRIOR_HOST_WORK_BEFORE_ITS_EXACT_REPLAY')
  registry={key:n for key,n in nodes.items()if n['created_sequence']<s['begin_sequence']};live_roots=source
  need(source.issubset(registry)and all(not expiry[key]or expiry[key]>s['end_sequence']for key in source),'ONLY_OWNED_SOURCE_HANDLES_REQUIRE_LIVE_QUERY_CUSTODY')
  derived=sum(bool(n['original_node_id'])for n in registry.values());unassigned=sum(not n['source_budget_admitted']for n in registry.values())
  need(s['node_count']==len(registry)and s['queried_nodes']==3 and s['clone_derived_nodes']==derived and s['unassigned_nodes']==unassigned
   and len(registry)==3+derived+unassigned,'EXACT_SOURCE_QUERY_HISTORICAL_CLONE_AND_UNASSIGNED_COUNTS')
  subset={key:q for(key,o),q in by_slot.items()if o==ordinal};need(set(subset)==live_roots,'ONE_OWN_MAIN_QUERY_FOR_EVERY_LIVE_ORIGINAL')
  for key,q in subset.items():
   need(s['begin_sequence']<q['sequence']<s['end_sequence']and s['begin_timestamp_ns']<=q['timestamp_ns']<=s['end_timestamp_ns'],'QUERY_JOINS_EXACT_MAIN_THREAD_SNAPSHOT');snap_queries.add(q['sequence'])
  need(s['begin_timestamp_ns']<=s['end_timestamp_ns']<=min(k['start_ns']for k in r['kernels']if(k['context_id'],k['correlation_id'])==ordered[ordinal-1]),'TYPE_AUTHORITY_COMPLETED_BEFORE_MATCHED_GPU_REPLAY')
  for key,n in registry.items():
   if n['source_budget_admitted']:
    need(not n['original_node_id']or n['cloned_sequence']<s['begin_sequence'],'SNAPSHOT_CLONE_LINEAGE_ALREADY_REGISTERED')
    root=roots[key];need(root in subset and subset[root]['queried_type']==n['node_type'],'HISTORICAL_TYPE_DERIVES_FROM_QUERIED_SOURCE_IN_EACH_SNAPSHOT')
  timeline.extend(((s['begin_sequence'],s['begin_timestamp_ns']),(s['end_sequence'],s['end_timestamp_ns'])))
 need(snap_queries=={q['sequence']for q in queries if q['snapshot_ordinal']!=0},'NO_UNBOUND_QUERY_ORDINAL_OR_EXTRA_QUERY')
 timeline.extend((r[name]['sequence'],r[name]['timestamp_ns'])for name in('control_graph','readbacks'));timeline.sort();need(all(a[1]<=b[1]for a,b in zip(timeline,timeline[1:])),'ONE_ORDERED_CUPTI_PROVENANCE_CLOCK')
 c=r['creator_provenance'];exact(c,('policy','require_driver_queries','frame_count','binding_count','probes','memory_bytes','complete','error','frames'),'CLOSED_CREATOR_PROVENANCE')
 need(c['policy']=='captured_driver_307_kernel_281_memcpy_crosschecked_by_driver_query'and c['require_driver_queries']is True and c['complete']is True and c['error']is None,'COMPLETE_CREATOR_PROOF_CALIBRATED_BY_DRIVER_QUERIES')
 for k in('frame_count','binding_count','probes','memory_bytes'):integer(c[k],'EXACT_CREATOR_PROOF_METRIC',1)
 need(c['frame_count']==c['binding_count']==3 and c['memory_bytes']<=1024**3,'THREE_CAPTURED_CREATOR_BINDINGS')
 frames=c['frames'];need(type(frames)is list and len(frames)==3,'THREE_EXACT_CREATOR_FRAMES');bindings={}
 captures={(x['context_id'],x['correlation_id']):(x,307,0,x['driver_exit_sequence'])for x in definitions}
 captures.update({(x['context_id'],x['correlation_id']):(x,281,1,x['sequence'])for x in calls if x['capture_active']})
 previous=0
 for f in frames:
  exact(f,('host_thread_id','context_id','stream_id','correlation_id','driver_cbid','capture_active','enter_sequence','created_sequence','exit_sequence','graph_id','node_id','raw_callback_node_type','derived_node_type','closed','query_checks','last_query_sequence','status'),'CLOSED_CAPTURED_CREATOR_FRAME')
  for k in f:integer(f[k],'EXACT_CREATOR_FRAME_INTEGER',0,U32 if k in('host_thread_id','context_id','stream_id','correlation_id','driver_cbid','capture_active','graph_id','raw_callback_node_type','derived_node_type','closed','status')else U64)
  key=(f['graph_id'],f['node_id']);call=captures.get((f['context_id'],f['correlation_id']))
  need(key in source and key not in bindings and call is not None and f['host_thread_id']==main and f['capture_active']==f['closed']==1 and f['status']==0,'ONE_SUCCESSFUL_MAIN_THREAD_CAPTURED_CREATOR_PER_SOURCE_ROLE')
  api,cbid,kind,exit_sequence=call;need(f['driver_cbid']==cbid and f['derived_node_type']==kind==nodes[key]['node_type']and f['stream_id']==api['stream_id']and f['exit_sequence']==exit_sequence,'CREATOR_JOINS_EXACT_CAPTURED_DRIVER_API_AND_QUERIED_TYPE')
  need(previous<f['enter_sequence']<f['created_sequence']<f['exit_sequence']and f['created_sequence']==nodes[key]['created_sequence'],'STRICT_ENTER_CREATED_EXIT_CAPTURE_INTERVAL');previous=f['exit_sequence'];claim(f['enter_sequence'])
  observed=created[key];need(observed['host_thread_id']==main and observed['raw_node_type']==f['raw_callback_node_type']==nodes[key]['raw_created_node_type'],'CREATOR_RAW_DESCRIPTOR_MATCHES_PRESERVED_CREATED_OBSERVATION')
  checks=[q for(qkey,_),q in by_slot.items()if qkey==key]
  need(checks and f['query_checks']==len(checks)and f['last_query_sequence']==max(q['sequence']for q in checks)and all(q['queried_type']==kind and q['sequence']>f['exit_sequence']for q in checks),'ALL_CREATOR_QUERY_CROSSCHECKS_AGREE_WITH_SUCCESSFUL_CAPTURE')
  bindings[key]=f
 need(set(bindings)==source and len(captures)==3,'ALL_CAPTURED_OPERATIONS_BIND_EXACT_SOURCE_NODES')
 return {'authority':'enumerated_source_queries_and_immutable_historical_clone_lineage','raw_callback_type_supplies_authority':False,'raw_resource_observations':len(observations),'driver_type_queries':len(queries),'pre_replay_snapshots':4,'main_thread_id':main,'creator_frames':3,'creator_query_crosschecks':sum(x['query_checks']for x in frames),'all_captured_creator_types_crosschecked':True,'destruction_observations':len(destroy),'unassigned_untyped_resources':sum(not n['source_budget_admitted']for n in nodes.values()),'historical_clones_with_destroyed_host_handles':sum(bool(n['original_node_id']and expiry[key])for key,n in nodes.items()),'host_liveness_applies_only_to_owned_source_queries':True,'total_physical_gpu_work_established':False,'full_request_kernel_time_established':False}
