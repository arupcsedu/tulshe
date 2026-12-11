"""Synthetic captured216/652/query2/0/replay control; no native origin."""
import copy,importlib.util
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parent

def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
c=load(HERE/'calibration_verification_v5.py','memset_kernel_calibration_cpu')
old=load(HERE/'test_calibration_verification.py','original_memset_fixture_helpers')
model=old.model

def fixture(route="captured_memset_kernel"):
    e = {**model.bundle()[1], "route": route, "build_id": "1" * 64,
         "source_sha256": "2" * 64, "binary_sha256": "3" * 64}
    cfg = {"grid": [1, 1, 1], "block": [32, 1, 1], "shared_memory_bytes": 0, "attribute_count": 0}
    r = {"schema_version": "tulshe-cupti-extended-launch-control-raw-v1", "route": route,
        "hardware": {"physical_device": 0, "logical_device": 0, "uuid": e["gpu_uuid"],
            "driver_version": e["driver_version"], "compute_major": 8, "compute_minor": 0,
            "device_count": 1, "total_memory_bytes": 80 * 1024 ** 3},
        "cupti_version": 26, "runtime_version": 12080, "process_id": 1,
        "monotonic_start_ns": 1, "monotonic_finish_ns": 1000, "start_ns": 10, "finish_ns": 500,
        "errors": 0, "callbacks": [], "kernels": [], "api_activities": [],
        "resource_observations": [], "node_queries": [], "readbacks": [], "api_results": [],
        "unknown_activity_kinds": [], "dropped_records": 0, "parser_errors": 0,
        "buffer_stats": {"requested": 1, "handed": 1, "returned": 1, "denied": 0,
            "outstanding": 0, "active_callbacks": 0, "pool_count": 4, "buffer_bytes": 1024 ** 2},
        "finalization": {"normal_flush_result": 0, "forced_flush_result": 0, "disable_kernel_result": 0,
            "disable_driver_result": 0, "disable_runtime_result": 0, "unsubscribe_result": 0,
            "full_process_measurement": False}}
    counter = 0

    def seq():
        nonlocal counter
        counter += 1
        return counter

    def event(domain, cbid, site, correlation, phase, config=cfg):
        row = {"domain": domain, "cbid": cbid, "site": site, "sequence": seq(), "host_thread_id": 11,
            "context_id": 9, "stream_id": 7, "correlation_id": correlation, "phase": phase,
            "result": None if site == 0 else 0, "config": copy.deepcopy(config)}
        r["callbacks"].append(row)
        return row

    calls = (*c.SHARED_SETUP, *c.ROUTE_CALLS[route], c.SHARED_CLOSE[0],
             *( ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY", "DRIVER_MEMSET_FREE") if route == "captured_memset_kernel" else ("RUNTIME_LIBRARY_UNLOAD",) if route == "paired" else ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY", "RUNTIME_LIBRARY_UNLOAD") if route == "captured_runtime" else ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY")),
             *c.SHARED_CLOSE[1:])
    read = 0
    query_count = 0
    for operation in calls:
        if operation == 'DRIVER_CAPTURED_MEMSET_D8_ASYNC':
            event(1,216,0,102,3,None)
            r['resource_observations'].append({'cbid':13,'graph_id':7,'node_id':101,'original_node_id':0,
                'raw_node_type':0,'host_thread_id':11,'sequence':seq(),'phase':3})
            event(1,216,1,102,3,None)
        elif operation in ("DRIVER_EXTENDED_LAUNCH", "DRIVER_CAPTURED_EXTENDED_LAUNCH"):
            event(1, 652, 0, 100, 1 if route == "paired" else 3)
            if route != "paired":
                r["resource_observations"].append({"cbid": 13, "graph_id": 7, "node_id": 100,
                    "original_node_id": 0, "raw_node_type": 0, "host_thread_id": 11, "sequence": seq(), "phase": 3})
            event(1, 652, 1, 100, 1 if route == "paired" else 3)
        elif operation == "RUNTIME_CAPTURED_EXTENDED_LAUNCH":
            event(2, 430, 0, 100, 3)
            event(1, 652, 0, 100, 3)
            r["resource_observations"].append({"cbid": 13, "graph_id": 7, "node_id": 100,
                "original_node_id": 0, "raw_node_type": 0, "host_thread_id": 11, "sequence": seq(), "phase": 3})
            event(1, 652, 1, 100, 3)
            event(2, 430, 1, 100, 3)
        elif operation == "RUNTIME_EXTENDED_LAUNCH":
            event(2, 430, 0, 101, 2)
            event(1, 652, 0, 101, 2)
            event(1, 652, 1, 101, 2)
            event(2, 430, 1, 101, 2)
        elif operation == "DRIVER_GRAPH_LAUNCH":
            event(1, 514, 0, 2000, 4, None)
            event(1, 514, 1, 2000, 4, None)
        if route in ('captured_runtime','captured_memset_kernel') and operation == 'DRIVER_GRAPH_INSTANTIATE':
            r['resource_observations'].extend([
                {'cbid': 13, 'graph_id': 8, 'node_id': 200, 'original_node_id': 0,
                 'raw_node_type': 0, 'host_thread_id': 11, 'sequence': seq(), 'phase': 3},
                {'cbid': 20, 'graph_id': 8, 'node_id': 200, 'original_node_id': 100,
                 'raw_node_type': 0, 'host_thread_id': 11, 'sequence': seq(), 'phase': 3}])
        if route == 'captured_memset_kernel' and operation == 'DRIVER_GRAPH_INSTANTIATE':
            r['resource_observations'].extend([
                {'cbid':13,'graph_id':8,'node_id':201,'original_node_id':0,'raw_node_type':0,'host_thread_id':11,'sequence':seq(),'phase':3},
                {'cbid':20,'graph_id':8,'node_id':201,'original_node_id':101,'raw_node_type':0,'host_thread_id':11,'sequence':seq(),'phase':3}])
        r["api_results"].append({"operation": operation, "result": 0, "sequence": seq()})
        if operation == "CUPTI_QUERY_NODE_ID":
            node,node_type=(100,0)if query_count==0 else(101,2)
            query_count+=1
            r["node_queries"].append({"graph_id": 7, "node_id": node, "node_type": node_type, "result": 0, "sequence": seq()})
        if operation == "DRIVER_READBACK":
            read += 1
            slot, value = (read,read*11)if route=='paired' else (3,33)if read==1 else(4,0x21212121)
            r["readbacks"].append({"slot": slot, "expected": value, "observed": value, "result": 0, "sequence": seq()})
    for row in r["callbacks"]:
        if row["site"] == 0:
            r["api_activities"].append({"kind": 4 if row["domain"] == 1 else 5,
                "cbid": row["cbid"], "process_id": 1, "host_thread_id": 11,
                "correlation_id": row["correlation_id"], "result": 0,
                "start_ns": 20 + row["sequence"], "end_ns": 23 + row["sequence"]})
    for i, correlation in enumerate((100, 101) if route == "paired" else (2000,)):
        r["kernels"].append({"start_ns": 200 + i * 20, "end_ns": 210 + i * 20,
            "device_id": 0, "context_id": 9, "stream_id": 7, "correlation_id": correlation,
            "graph_id": 0 if route == "paired" else 8 if route in ("captured_runtime","captured_memset_kernel") else 7, "graph_node_id": 0 if route == "paired" else 200 if route in ("captured_runtime","captured_memset_kernel") else 100,
            "grid_id": i + 1, "execution_config": {key: copy.deepcopy(cfg[key]) for key in c.n.EXECUTION_KEYS}})
    digest = c.v.sha(c.v.packed(r))
    o = {"schema_version": "tulshe-cupti-control-run-v1", "mode": "extended_launch_calibration_gpu0", "route": route,
        "binary_sha256": e["binary_sha256"], "receipt_sha256": digest, "exit_code": 0,
        "timed_out": False, "signal": None, "output_fsync_confirmed": True, "exclusive_root_custody": True,
        "physical_device": 0, "gpu_uuid_before": e["gpu_uuid"], "gpu_uuid_after": e["gpu_uuid"]}
    return r, e, o


def verify(r,e,o):
 digest=c.v.sha(c.v.packed(r));return c.verify_record(r,e,{**o,'receipt_sha256':digest},digest,'4'*64,'5'*64)

class MemsetKernelControls(unittest.TestCase):
 def test_exact_closed_memset_and_kernel_sources_two_queries_one_kernel_two_readbacks(self):
  r,e,o=fixture();before=copy.deepcopy(r);proof=verify(r,e,o);self.assertEqual(r,before)
  self.assertEqual(proof['schema_version'],'tulshe-maya-captured-memset-kernel-native-observation-verification-v1')
  self.assertEqual(proof['numeric_policy'],c.MEMSET_KERNEL_POLICY);self.assertFalse(proof['numeric_policy']['model_memset_source_authority_inherited'])

 def test_source_enumeration_query_order_is_not_assumed(self):
  r,e,o=fixture();a,b=r['node_queries'];a['node_id'],b['node_id']=b['node_id'],a['node_id'];a['node_type'],b['node_type']=b['node_type'],a['node_type']
  self.assertTrue(verify(r,e,o)['passed'])

 def test_both_exact_source_node_types_require_successful_distinct_queries(self):
  for change in ('wrongtype','failure','duplicate','missing'):
   r,e,o=fixture()
   if change=='wrongtype':r['node_queries'][1]['node_type']=0
   elif change=='failure':r['node_queries'][1]['result']=1
   elif change=='duplicate':r['node_queries'][1]['node_id']=100
   else:r['node_queries'].pop()
   with self.subTest(change=change),self.assertRaises(ValueError):verify(r,e,o)

 def test_memset_callback_never_borrows_kernel_configuration(self):
  r,e,o=fixture()
  for row in r['callbacks']:
   if row['cbid']==216:row['config']={'grid':[1,1,1],'block':[32,1,1],'shared_memory_bytes':0,'attribute_count':0}
  with self.assertRaisesRegex(ValueError,'MEMSET_CALLBACK_HAS_NO_KERNEL_CONFIGURATION'):verify(r,e,o)

 def test_raw_callback_node_type_is_diagnostic_only(self):
  r,e,o=fixture()
  for row in r['resource_observations']:row['raw_node_type']=99
  self.assertTrue(verify(r,e,o)['passed'])
  r['node_queries'][1]['node_type']=1
  with self.assertRaises(ValueError):verify(r,e,o)

 def test_no_memset_source_can_supply_a_kernel9_execution(self):
  for extra in (False,True):
   r,e,o=fixture();memset=copy.deepcopy(r['kernels'][0]);memset['graph_node_id']=201;memset['grid_id']=2
   if extra:r['kernels'].append(memset)
   else:r['kernels'][0]=memset
   with self.subTest(extra=extra),self.assertRaises(ValueError):verify(r,e,o)

 def test_kernel9_geometry_remains_exact_captured652_configuration(self):
  r,e,o=fixture();r['kernels'][0]['execution_config']['grid']=[2,1,1]
  with self.assertRaises(ValueError):verify(r,e,o)

 def test_memset_frame_metadata_status_and_stream_are_closed(self):
  for key,value in(('stream_id',99),('context_id',99),('host_thread_id',99),('result',1)):
   r,e,o=fixture()
   for row in r['callbacks']:
    if row['cbid']==216 and(key!='result'or row['site']==1):row[key]=value
   with self.subTest(key=key),self.assertRaises(ValueError):verify(r,e,o)

 def test_created_source_is_inside_its_exact_driver_frame(self):
  r,e,o=fixture();source=next(row for row in r['resource_observations']if row['node_id']==101)
  entry=next(row for row in r['callbacks']if row['cbid']==216 and row['site']==0)
  source['sequence'],entry['sequence']=entry['sequence'],source['sequence']
  with self.assertRaises(ValueError):verify(r,e,o)

 def test_clone_must_bind_each_exact_queried_source_once(self):
  r,e,o=fixture();next(row for row in r['resource_observations']if row['cbid']==20 and row['node_id']==201)['original_node_id']=100
  with self.assertRaises(ValueError):verify(r,e,o)

 def test_separate_allocation_readbacks_are_exact(self):
  for i in (0,1):
   r,e,o=fixture();r['readbacks'][i]['observed']=0
   with self.subTest(i=i),self.assertRaises(ValueError):verify(r,e,o)

 def test_activity_and_os_callback_namespaces_are_separate_and_individually_consistent(self):
  r,e,o=fixture()
  for row in r['api_activities']:row['host_thread_id']=2061717504
  self.assertTrue(verify(r,e,o)['passed'])
  r['api_activities'][0]['host_thread_id']=11
  with self.assertRaises(ValueError):verify(r,e,o)

 def test_memset_api_activity_is_required_not_suppressed_without_runtime_wrapper(self):
  r,e,o=fixture();r['api_activities']=[row for row in r['api_activities']if row['cbid']!=216]
  with self.assertRaises(ValueError):verify(r,e,o)

 def test_unknown_kind2_or_other_kinds_loss_and_wrong_root_remain_refused(self):
  for change in ('kind2','kind48','drop','root'):
   r,e,o=fixture()
   if change=='kind2':r['unknown_activity_kinds']=[2]
   elif change=='kind48':r['unknown_activity_kinds']=[48]
   elif change=='drop':r['dropped_records']=1
   else:o['exit_code']=75
   with self.subTest(change=change),self.assertRaises(ValueError):verify(r,e,o)

if __name__=='__main__':unittest.main()
