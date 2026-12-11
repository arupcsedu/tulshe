"""Independent numeric joins for a separate, bounded extended-launch option.

Only standard-library code and pinned CPU verifier helpers are loaded. A distinct
closed Driver-652 creator policy requires separate native calibration.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import os
from pathlib import Path
import stat
import types

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1] / "independent/maya_numeric.py"
BASE_SHA = "37093700e6c0aa627d6f77efdbd3698559bd25af989aaa6cb21af3c15e679eb8"

def source_bytes(path):
    if not path.is_absolute() or path.resolve() != path:
        raise RuntimeError("CANONICAL_SOURCE_FILE")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not (stat.S_ISREG(before.st_mode) and before.st_uid in {0, os.getuid()}
                and before.st_nlink == 1 and not before.st_mode & 0o022
                and 0 < before.st_size <= 16 * 1024 ** 2):
            raise RuntimeError("OWNED_NONWRITABLE_BY_OTHERS_SOURCE_FILE")
        raw = stream.read(16 * 1024 ** 2 + 1)
        after, linked = os.fstat(stream.fileno()), path.lstat()
        names = ("st_dev", "st_ino", "st_uid", "st_nlink", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        if not (tuple(getattr(before, key) for key in names) == tuple(getattr(after, key) for key in names)
                == tuple(getattr(linked, key) for key in names) and len(raw) == before.st_size):
            raise RuntimeError("SOURCE_FILE_CHANGED")
        return raw


_raw = source_bytes(BASE)
if hashlib.sha256(_raw).hexdigest() != BASE_SHA:
    raise RuntimeError("PINNED_BASE_NUMERIC_SOURCE_REQUIRED")
base = types.ModuleType("extended_frozen_numeric_helpers")
base.__file__ = str(BASE)
exec(compile(_raw, str(BASE), "exec"), base.__dict__)
if source_bytes(BASE) != _raw:
    raise RuntimeError("BASE_NUMERIC_SOURCE_CHANGED_DURING_IMPORT")

Refused = base.Refused
need, integer, exact, bounded = base.need, base.integer, base.exact, base.bounded
UINT32, UINT64, MAX_EVENTS = base.UINT32, base.UINT64, base.MAX_EVENTS
MAX_NODES, RAW_KEYS, FRAME_KEYS = base.MAX_NODES, base.RAW_KEYS, base.FRAME_KEYS
MAX_GRAPHS, NODE_KEYS, INSTANCE_KEYS = base.MAX_GRAPHS, base.NODE_KEYS, base.INSTANCE_KEYS
LAUNCH_KEYS = (*base.LAUNCH_KEYS, "launch_config", "runtime_result", "driver_entry_sequence")
CONFIG_KEYS = ("grid", "block", "shared_memory_bytes", "attribute_count")
EXECUTION_KEYS = ("grid", "block", "shared_memory_bytes")


def configuration(value, *, launch):
    """Admit only one non-cooperative, non-cluster, attribute-free geometry."""
    exact(value, CONFIG_KEYS if launch else EXECUTION_KEYS,
          "CLOSED_EXTENDED_CONFIGURATION")
    for key in ("grid", "block"):
        dims = value[key]
        need(type(dims) is list and len(dims) == 3, "THREE_EXACT_LAUNCH_DIMENSIONS")
        for dimension in dims:
            integer(dimension, "POSITIVE_LAUNCH_OR_ACTIVITY_DIMENSION", 1,
                    UINT32 if launch else (1 << 31) - 1)
    need(value["block"][0] * value["block"][1] * value["block"][2] <= 1024,
         "SINGLE_A100_BLOCK_THREAD_BOUND")
    integer(value["shared_memory_bytes"], "BOUNDED_DYNAMIC_SHARED_MEMORY", 0,
            UINT32 if launch else (1 << 31) - 1)
    if launch:
        integer(value["attribute_count"], "NO_EXTENDED_ATTRIBUTES_ADMITTED", 0, 0)
    return {key: value[key] for key in EXECUTION_KEYS}


def launch_index(rows, instances, originals, context, sequences):
    bounded(rows, MAX_EVENTS, "BOUNDED_NUMERIC_LAUNCH_LEDGER")
    need(rows, "ORDINARY_ENQUEUE_LEDGER_REQUIRED")
    launches, executing, capture = {}, {}, []
    windows, driver_windows = defaultdict(list), defaultdict(list)
    nested = driver_only = ex_nested = ex_driver_only = ex_capture = ex_capture_runtime = 0
    for row in rows:
        exact(row, LAUNCH_KEYS, "CLOSED_EXTENDED_REQUEST_LAUNCH_SCHEMA")
        need(row["kind"] in ("kernel", "graph") and type(row["capture_active"]) is bool,
             "SUPPORTED_TYPED_LAUNCH_ONLY")
        for key in base.LAUNCH_KEYS:
            if key not in ("kind", "capture_active"):
                integer(row[key], "EXACT_NUMERIC_REQUEST_LAUNCH", 0,
                        UINT32 if key in ("correlation_id", "context_id", "stream_id", "graph_id",
                            "graph_exec_id", "runtime_correlation_id", "driver_correlation_id",
                            "runtime_cbid", "driver_cbid", "host_thread_id") else UINT64)
        need(row["host_thread_id"] > 0, "POSITIVE_OBSERVED_HOST_THREAD_ID")
        need(row["context_id"] == context and row["correlation_id"] > 0
             and row["correlation_id"] == row["driver_correlation_id"] and row["result"] == 0,
             "ONE_SUCCESSFUL_CORRELATED_PRIMARY_CONTEXT_LAUNCH")
        extended = row["driver_cbid"] == 652
        need(row["driver_cbid"] in ((307, 652) if row["kind"] == "kernel" else (514,)),
             "ONLY_SUPPORTED_EXACT_DRIVER_ENQUEUE_CBIDS")
        if extended:
            ex_capture += int(row["capture_active"])
            ex_capture_runtime += int(row["capture_active"] and row["runtime_cbid"] == 430)
            configuration(row["launch_config"], launch=True)
            integer(row["driver_entry_sequence"], "POSITIVE_EXTENDED_DRIVER_ENTRY", 1, UINT64)
            need(row["driver_entry_sequence"] < row["driver_exit_sequence"],
                 "CLOSED_EXTENDED_DRIVER_ENTRY_EXIT")
            sequences.add(row["driver_entry_sequence"], "extended-driver-enter")
            driver_windows[row["host_thread_id"]].append(
                (row["driver_entry_sequence"], row["driver_exit_sequence"]))
        else:
            need(row["launch_config"] is None and type(row["driver_entry_sequence"]) is int
                 and row["driver_entry_sequence"] == 0,
                 "LEGACY_ENQUEUE_HAS_NO_EXTENDED_CONFIGURATION")
        sequences.add(row["driver_exit_sequence"], "driver-exit")
        runtime = row["runtime_correlation_id"]
        if runtime:
            nested += 1
            ex_nested += int(extended)
            wanted_runtime = 430 if extended else 211 if row["kind"] == "kernel" else 311
            need(runtime == row["driver_correlation_id"] and row["runtime_cbid"] == wanted_runtime,
                 "ONLY_CLOSED_SHARED_CORRELATION_RUNTIME_ALIAS")
            integer(row["runtime_result"], "SUCCESSFUL_OBSERVED_RUNTIME_RESULT", 0, 0)
            entry, exit_ = row["runtime_entry_sequence"], row["runtime_exit_sequence"]
            need(0 < entry < row["driver_exit_sequence"] < exit_, "AUTHENTIC_NESTED_DRIVER_EXIT")
            if extended:
                need(entry < row["driver_entry_sequence"], "RUNTIME_STRICTLY_ENCLOSES_EXTENDED_DRIVER_FRAME")
            sequences.add(entry, "runtime-enter")
            sequences.add(exit_, "runtime-exit")
            windows[row["host_thread_id"]].append((entry, exit_))
        else:
            driver_only += 1
            ex_driver_only += int(extended)
            need(row["runtime_cbid"] == row["runtime_entry_sequence"] == row["runtime_exit_sequence"] == 0
                 and row["runtime_result"] is None, "DRIVER_ONLY_HAS_NO_RUNTIME_ALIAS")
        key = row["context_id"], row["correlation_id"]
        need(key not in launches, "CANONICAL_ENQUEUE_IDENTITY_REUSED")
        launches[key] = row
        if row["kind"] == "kernel":
            need(row["graph_id"] == row["graph_exec_id"] == 0 and row["expected_nodes"] == 1,
                 "ONE_KERNEL_FOR_ORDINARY_KERNEL_ENQUEUE")
        else:
            need(not row["capture_active"], "GRAPH_REPLAY_NOT_CAPTURE_DEFINITION")
            instance = instances.get((row["graph_id"], row["graph_exec_id"]))
            need(instance is not None and instance["sequence"] < row["driver_exit_sequence"]
                 and row["expected_nodes"] == instance["expected_nodes"]
                 and row["expected_nodes"] == len(originals.get(row["graph_id"], set())),
                 "REPLAY_JOINS_AUTHENTIC_EXECUTABLE_NODE_SET")
        if row["capture_active"]:
            capture.append(row)
        else:
            executing[key] = row
    for thread_windows in windows.values():
        thread_windows.sort()
        need(all(a[1] < b[0] for a, b in zip(thread_windows, thread_windows[1:])),
             "SERIAL_RUNTIME_PAIR_ORDER_WITHIN_OBSERVED_HOST_THREAD")
    for thread_windows in driver_windows.values():
        thread_windows.sort()
        need(all(a[1] < b[0] for a, b in zip(thread_windows, thread_windows[1:])),
             "SERIAL_EXTENDED_DRIVER_FRAMES_WITHIN_OBSERVED_HOST_THREAD")
    return launches, executing, capture, {
        "nested_runtime_enqueue_calls": nested, "driver_only_enqueue_calls": driver_only,
        "capture_only_api_definitions": len(capture),
        "extended_nested_runtime_enqueue_calls": ex_nested,
        "extended_driver_only_enqueue_calls": ex_driver_only,
        "external_extended_native_calibration_required": bool(ex_nested or ex_driver_only),
        "captured_extended_creator_definitions": ex_capture,
        "external_captured_extended_native_calibration_required": bool(ex_capture),
        "captured_extended_runtime_creator_definitions": ex_capture_runtime,
        "external_captured_runtime_extended_native_calibration_required": bool(ex_capture_runtime),
    }


def kernel_joins(kernels, executing, all_launches, node_table, roots, originals, clock, context, creator_frames):
    bounded(kernels, MAX_EVENTS, "BOUNDED_NUMERIC_KERNEL_LEDGER")
    plain, extended_count, graph_extended_count = [], 0, 0
    source_configs = {}
    for frame in creator_frames:
        if frame['driver_cbid'] != 652:
            continue
        source = (frame['graph_id'], frame['node_id'])
        launch = all_launches.get((frame['context_id'], frame['correlation_id']))
        need(source not in source_configs and launch is not None and launch['driver_cbid'] == 652
             and launch['capture_active'] is True and launch['driver_entry_sequence'] == frame['enter_sequence']
             and launch['driver_exit_sequence'] == frame['exit_sequence'], 'ONE_EXACT_CAPTURED_EXTENDED_SOURCE_CONFIGURATION')
        source_configs[source] = configuration(launch['launch_config'], launch=True)
    for row in kernels:
        exact(row, (*base.KERNEL_KEYS, "execution_config"), "CLOSED_EXTENDED_KERNEL_ACTIVITY_SCHEMA")
        geometry = configuration(row["execution_config"], launch=False)
        launch = executing.get((row["context_id"], row["correlation_id"]))
        if launch is not None and launch["driver_cbid"] == 652:
            need(geometry == configuration(launch["launch_config"], launch=True),
                 "EXTENDED_ACTIVITY_GEOMETRY_MATCHES_CALLBACK_CONFIGURATION")
            extended_count += 1
        elif launch is not None and launch['kind'] == 'graph':
            source = roots.get((row['graph_id'], row['graph_node_id']))
            if source in source_configs:
                need(geometry == source_configs[source], 'GRAPH_ACTIVITY_GEOMETRY_MATCHES_CAPTURED_EXTENDED_SOURCE')
                graph_extended_count += 1
        plain.append({key: row[key] for key in base.KERNEL_KEYS})
    # Only the new geometry metadata is stripped for the unchanged core join;
    # callback IDs, correlations, graph/source identities and times are preserved.
    result = base.kernel_joins(plain, executing, all_launches, node_table, roots, originals, clock, context)
    result["extended_kernel_geometry_matches"] = extended_count
    result["extended_graph_activity_geometry_matches"] = graph_extended_count
    return result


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
   need(type(row['node_type'])is int and row['node_type']in(0,1,2)and row['source_budget_admitted']is True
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
 need(c['policy']=='captured_driver_307_652_kernel_281_memcpy_216_memset'and c['requires_external_native_calibration']is True and c['require_driver_queries']is False and c['complete']is True and c['error']is None,'CLOSED_CREATOR_POLICY_WITH_EXTERNAL_NATIVE_PREREQUISITE')
 frames=c['frames'];bounded(frames,MAX_NODES,'BOUNDED_CAPTURED_CREATOR_FRAMES')
 for key in('frame_count','binding_count','probes','memory_bytes'):integer(c[key],'BOUNDED_CREATOR_COUNTER',0,1<<32)
 need(c['frame_count']==c['binding_count']==len(frames)and 0<c['memory_bytes']<=1024**3,'COMPLETE_CREATOR_BINDING_COUNTS')
 bound={};creator_correlations=set();frame_windows=defaultdict(list);kernel_captures={key:row for key,row in launches.items()if row['capture_active']}
 for frame in frames:
  exact(frame,FRAME_KEYS,'CLOSED_CAPTURED_DRIVER_CREATOR_FRAME')
  for key in FRAME_KEYS:integer(frame[key],'EXACT_CREATOR_FRAME_INTEGER',0,UINT64 if key in('enter_sequence','created_sequence','exit_sequence','node_id','last_query_sequence')else UINT32)
  key=(frame['graph_id'],frame['node_id']);node=nodes.get(key)
  need(node is not None and key not in bound and frame['context_id']==context and frame['host_thread_id']>0 and frame['correlation_id']>0
   and frame['driver_cbid']in(307,652,281,216)and frame['derived_node_type']==(0 if frame['driver_cbid']in(307,652)else 1 if frame['driver_cbid']==281 else 2)
   and frame['capture_active']==frame['closed']==1 and frame['status']==frame['query_checks']==frame['last_query_sequence']==0
   and frame['enter_sequence']<frame['created_sequence']<frame['exit_sequence']and frame['enter_sequence']>0
   and frame['created_sequence']==node['created_sequence']and frame['raw_callback_node_type']==node['raw_created_node_type'],'CLOSED_SUCCESSFUL_CALIBRATED_CAPTURE_CREATOR')
  correlation=(frame['context_id'],frame['correlation_id']);need(correlation not in creator_correlations,'UNIQUE_DRIVER_CORRELATION_ACROSS_ALL_CREATOR_FRAMES');creator_correlations.add(correlation)
  observation=created[key];need(observation['host_thread_id']==frame['host_thread_id']and observation['driver_origin_cbid']==frame['driver_cbid']
   and observation['driver_origin_correlation_id']==frame['correlation_id'],'CREATOR_BOUND_TO_ACTUAL_CREATED_CALLBACK_NOT_RAW_TYPE')
  launch=kernel_captures.get((context,frame['correlation_id']))
  if frame['driver_cbid']==652:
   need(launch is not None and launch['driver_cbid']==652 and launch['driver_entry_sequence']==frame['enter_sequence']
    and sequences.owners.get(frame['enter_sequence'])=='extended-driver-enter',
    'CAPTURED_EXTENDED_CREATOR_REUSES_ONLY_ITS_ALREADY_INDEXED_ENTRY')
   configuration(launch['launch_config'],launch=True)
  else:sequences.add(frame['enter_sequence'],'creator-driver-enter')
  frame_windows[frame['host_thread_id']].append((frame['enter_sequence'],frame['exit_sequence']))
  if frame['driver_cbid']in(307,652):
   need(launch is not None and launch['driver_cbid']==frame['driver_cbid']and launch['driver_exit_sequence']==frame['exit_sequence']and launch['stream_id']==frame['stream_id']
    and launch['host_thread_id']==frame['host_thread_id'],'CAPTURED_KERNEL_DEFINITION_JOINS_CLOSED_CREATOR_DRIVER_FRAME')
  else:
   need((context,frame['correlation_id'])not in launches,'NONKERNEL_CREATOR_NEVER_COUNTED_AS_KERNEL_ENQUEUE');sequences.add(frame['exit_sequence'],'creator-copy-driver-exit')
  bound[key]=frame
 need({(f['context_id'],f['correlation_id'])for f in frames if f['driver_cbid']in(307,652)}==set(kernel_captures),'EVERY_CAPTURED_KERNEL_DEFINITION_HAS_ONE_CREATOR')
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
  'source_memset_nodes':sum(n['source_budget_admitted']is True and n['original_node_id']==0 and n['node_type']==2 for n in nodes.values()),
  'memset_creator_frames':sum(f['driver_cbid']==216 for f in frames),
  'external_native_memset_source_calibration_required':any(f['driver_cbid']==216 for f in frames),
  'raw_callback_type_supplies_authority':False,'driver_queries_by_model_observer':0,'external_native_creator_calibration_required':True,'captured_extended_creator_frames':sum(f['driver_cbid']==652 for f in frames),
  'captured_extended_runtime_creator_frames':sum(f['driver_cbid']==652 and launches[(f['context_id'],f['correlation_id'])]['runtime_cbid']==430 for f in frames)}

def verify_numeric(record):
    context = integer(record["closing"]["context_id"], "ONE_POSITIVE_PRIMARY_CONTEXT_ID", 1, UINT32)
    seq = base.Sequences()
    stages, slots = base.stage_values(record["stages"], record["values"], record["lifecycle"], seq)
    ledger = base.lifecycle_ledger(record, stages, slots, seq)
    nodes, roots, originals, instances = graph_resources(record["graph_nodes"], record["graph_instantiations"], seq)
    launches, executing, capture, aliases = launch_index(record["launches"], instances, originals, context, seq)
    need(all(row["driver_exit_sequence"] < stages[80]["sequence"] for row in launches.values())
         and all(row["sequence"] < stages[80]["sequence"] for row in instances.values()),
         "NO_SUCCESSFUL_CUDA_ENQUEUE_AFTER_OBSERVED_DRIVER_SHUTDOWN")
    need(all(frame["exit_sequence"] < stages[80]["sequence"] for frame in record["creator_provenance"]["frames"]),
         "NO_CAPTURED_CREATOR_AFTER_DRIVER_SHUTDOWN")
    authority = creator_source_provenance(record, nodes, roots, instances, launches, seq, context)
    metrics = kernel_joins(record["kernels"], executing, launches, nodes, roots, originals, record["lifecycle"], context, record["creator_provenance"]["frames"])
    attribution = base.model_attribution(record["kernels"], executing, stages, slots, record["model_attribution"])
    integer(record["expected_kernel_executions"], "EXACT_DECLARED_DERIVED_EXECUTION_TOTAL")
    integer(record["observed_kernel_events"], "EXACT_DECLARED_ACTIVITY_TOTAL")
    need(record["expected_kernel_executions"] == record["observed_kernel_events"] == metrics["kernel_events"],
         "DECLARED_COUNTS_MATCH_INDEPENDENT_DERIVATION")
    exact(record["index"], ("qualified", "kernel_union_ns", "logical_launches", "probes", "memory_bytes", "error"),
          "CLOSED_NATIVE_INDEX_METRICS")
    index = record["index"]
    need(index["qualified"] is True and index["error"] is None, "NATIVE_INDEX_COMPLETED_WITHOUT_ERROR")
    for key in ("kernel_union_ns", "logical_launches", "probes", "memory_bytes"):
        integer(index[key], "EXACT_INDEX_METRIC_INTEGER")
    need(index["kernel_union_ns"] == metrics["kernel_union_ns"] and index["logical_launches"] == len(launches)
         and 0 < index["probes"] < 1 << 63 and index["memory_bytes"] == 148242608,
         "INDEX_METRICS_MATCH_RECOMPUTED_NUMERIC_LEDGER")
    return {"metrics": metrics, "observer_reference_ledger": ledger, "source_creator_authority": authority,
        "model_attribution": attribution, "launch_aliases": aliases, "global_sequence_identities": len(seq.owners),
        "graph_instantiations": len(instances), "full_request_kernel_time_established": False,
        "model_request_qualified": False}
