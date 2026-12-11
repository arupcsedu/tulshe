"""Synthetic captured Runtime430/Driver652 composition controls; no GPU origin."""
import copy, importlib.util
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parent

def load(path,name):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
c=load(HERE/'calibration_verification_v4.py','calibration_v4_controls')
old=load(HERE/'test_calibration_verification.py','frozen_calibration_fixtures')
model=old.model

def fixture(route="captured_runtime"):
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
             *(("RUNTIME_LIBRARY_UNLOAD",) if route == "paired" else ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY", "RUNTIME_LIBRARY_UNLOAD") if route == "captured_runtime" else ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY")),
             *c.SHARED_CLOSE[1:])
    read = 0
    for operation in calls:
        if operation in ("DRIVER_EXTENDED_LAUNCH", "DRIVER_CAPTURED_EXTENDED_LAUNCH"):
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
        if route == 'captured_runtime' and operation == 'DRIVER_GRAPH_INSTANTIATE':
            r['resource_observations'].extend([
                {'cbid': 13, 'graph_id': 8, 'node_id': 200, 'original_node_id': 0,
                 'raw_node_type': 0, 'host_thread_id': 11, 'sequence': seq(), 'phase': 3},
                {'cbid': 20, 'graph_id': 8, 'node_id': 200, 'original_node_id': 100,
                 'raw_node_type': 0, 'host_thread_id': 11, 'sequence': seq(), 'phase': 3}])
        r["api_results"].append({"operation": operation, "result": 0, "sequence": seq()})
        if operation == "CUPTI_QUERY_NODE_ID":
            r["node_queries"].append({"graph_id": 7, "node_id": 100, "node_type": 0, "result": 0, "sequence": seq()})
        if operation == "DRIVER_READBACK":
            read += 1
            slot, value = (read, read * 11) if route == "paired" else (3, 33)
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
            "graph_id": 0 if route == "paired" else 8 if route == "captured_runtime" else 7, "graph_node_id": 0 if route == "paired" else 200 if route == "captured_runtime" else 100,
            "grid_id": i + 1, "execution_config": {key: copy.deepcopy(cfg[key]) for key in c.n.EXECUTION_KEYS}})
    digest = c.v.sha(c.v.packed(r))
    o = {"schema_version": "tulshe-cupti-control-run-v1", "mode": "extended_launch_calibration_gpu0", "route": route,
        "binary_sha256": e["binary_sha256"], "receipt_sha256": digest, "exit_code": 0,
        "timed_out": False, "signal": None, "output_fsync_confirmed": True, "exclusive_root_custody": True,
        "physical_device": 0, "gpu_uuid_before": e["gpu_uuid"], "gpu_uuid_after": e["gpu_uuid"]}
    return r, e, o


def verify(r,e,o):
    digest=c.v.sha(c.v.packed(r))
    return c.verify_record(r,e,{**o,'receipt_sha256':digest},digest,'4'*64,'5'*64)

class CapturedRuntimeControls(unittest.TestCase):
    def test_closed_nested_capture_source_query_clone_replay_and_readback(self):
        r,e,o=fixture();before=copy.deepcopy(r);proof=verify(r,e,o)
        self.assertEqual(r,before)
        self.assertEqual(proof['schema_version'],'tulshe-maya-captured-runtime-extended-native-observation-verification-v1')
        self.assertEqual(proof['numeric_policy'],c.CAPTURED_RUNTIME_POLICY)
        self.assertFalse(proof['cryptographic_origin_authenticated'])
        self.assertFalse(proof['numeric_policy']['model_captured_extended_runtime_creator_authority'])

    def test_observed_or_suppressed_inner_driver_activity_still_requires_outer_runtime(self):
        for suppressed in (False,True):
            r,e,o=fixture()
            if suppressed:r['api_activities']=[a for a in r['api_activities']if a['cbid']!=652]
            proof=verify(r,e,o)
            self.assertEqual(proof['api_activity_join_observations'],{
                'standalone_driver_api_activities':1,'outer_runtime_api_activities':1,'nested_driver_frames':1,
                'nested_driver_api_activities_observed':int(not suppressed),'nested_driver_api_activities_suppressed':int(suppressed)})
            r['api_activities']=[a for a in r['api_activities']if a['cbid']!=430]
            with self.assertRaises(ValueError):verify(r,e,o)

    def test_runtime_driver_context_stream_thread_correlation_and_configuration_match(self):
        for key,value in (('context_id',99),('stream_id',99),('host_thread_id',99),('correlation_id',99),
                          ('config',{'grid':[2,1,1],'block':[32,1,1],'shared_memory_bytes':0,'attribute_count':0})):
            r,e,o=fixture()
            for row in r['callbacks']:
                if row['domain']==2:row[key]=copy.deepcopy(value)
            with self.subTest(key=key),self.assertRaises(ValueError):verify(r,e,o)

    def test_entry_exit_nesting_is_not_an_assumed_runtime_alias(self):
        for site in (0,1):
            r,e,o=fixture();outer=next(row for row in r['callbacks']if row['domain']==2 and row['site']==site)
            inner=next(row for row in r['callbacks']if row['domain']==1 and row['cbid']==652 and row['site']==site)
            outer['sequence'],inner['sequence']=inner['sequence'],outer['sequence']
            with self.subTest(site=site),self.assertRaises(ValueError):verify(r,e,o)

    def test_source_created_must_be_inside_captured_driver_and_outer_runtime(self):
        r,e,o=fixture();source=r['resource_observations'][0]
        outer=next(row for row in r['callbacks']if row['domain']==2 and row['site']==0)
        source['sequence'],outer['sequence']=outer['sequence'],source['sequence']
        with self.assertRaises(ValueError):verify(r,e,o)

    def test_capture_callback_frame_is_bracketed_by_explicit_capture_apis(self):
        r,e,o=fixture();begin=next(row for row in r['api_results']if row['operation']=='DRIVER_CAPTURE_BEGIN')
        outer=next(row for row in r['callbacks']if row['domain']==2 and row['site']==0)
        begin['sequence'],outer['sequence']=outer['sequence'],begin['sequence']
        with self.assertRaises(ValueError):verify(r,e,o)

    def test_postcapture_query_supplies_type_without_borrowing_raw_type(self):
        r,e,o=fixture();r['resource_observations'][0]['raw_node_type']=99
        self.assertTrue(verify(r,e,o)['passed'])
        r['node_queries'][0]['node_type']=1
        with self.assertRaises(ValueError):verify(r,e,o)

    def test_clone_source_and_replay_geometry_cannot_borrow_another_identity(self):
        for change in ('clone','geometry','context'):
            r,e,o=fixture()
            if change=='clone':r['resource_observations'][-1]['original_node_id']=999
            elif change=='geometry':r['kernels'][0]['execution_config']['shared_memory_bytes']=1
            else:r['kernels'][0]['context_id']=999
            with self.subTest(change=change),self.assertRaises(ValueError):verify(r,e,o)

    def test_failed_missing_and_orphan_api_records_are_refused(self):
        for change in ('failed','orphan','wrongthread'):
            r,e,o=fixture()
            if change=='failed':next(a for a in r['api_activities']if a['cbid']==430)['result']=1
            elif change=='orphan':
                row=copy.deepcopy(r['api_activities'][0]);row['correlation_id']=999;r['api_activities'].append(row)
            else:next(a for a in r['api_activities']if a['cbid']==430)['host_thread_id']=999
            with self.subTest(change=change),self.assertRaises(ValueError):verify(r,e,o)

    def test_nonzero_callback_status_and_attributes_are_refused(self):
        for change in ('runtime','driver','attributes'):
            r,e,o=fixture()
            if change=='attributes':
                for row in r['callbacks']:
                    if row['config']is not None:row['config']['attribute_count']=1
            else:next(row for row in r['callbacks']if row['domain']==(2 if change=='runtime'else 1)and row['site']==1)['result']=1
            with self.subTest(change=change),self.assertRaises(ValueError):verify(r,e,o)

    def test_unknown_internal_and_copy_kinds_remain_refused_in_control(self):
        for kind in (1,48,999):
            r,e,o=fixture();r['unknown_activity_kinds']=[kind]
            with self.subTest(kind=kind),self.assertRaises(ValueError):verify(r,e,o)
        r,e,o=fixture();r['api_activities'][0]['kind']=48
        with self.assertRaises(ValueError):verify(r,e,o)

    def test_loss_open_callback_wrong_root_and_readback_refuse(self):
        for change in ('drop','open','root','readback'):
            r,e,o=fixture()
            if change=='drop':r['dropped_records']=1
            elif change=='open':r['callbacks'].pop()
            elif change=='root':o['physical_device']=4
            else:r['readbacks'][0]['observed']=22
            with self.subTest(change=change),self.assertRaises(ValueError):verify(r,e,o)

    def test_old_captured_driver_route_cannot_supply_runtime_composition(self):
        r,e,o=old.fixture('captured_driver');r['route']=e['route']=o['route']='captured_runtime'
        with self.assertRaises(ValueError):verify(r,e,o)

if __name__=='__main__':unittest.main()
