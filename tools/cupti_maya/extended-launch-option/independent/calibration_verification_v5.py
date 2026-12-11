"""Independent captured memset/kernel source calibration, CPU only.

This module never loads CUDA, launches a process, or operates on a resource.
Original source/build/binary/SDK/image pins and a separately pinned root outcome
are mandatory. The paired proof confers no model, captured-creator or GPU-time
authority by itself. Internal-launch activities remain a separate unsupported
enqueue class here and cannot be mistaken for public API callback aliases.
"""
from __future__ import annotations
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import stat
import types

HERE = Path(__file__).resolve().parent
MODEL_VERIFIER_SHA = "4e8f8f7f856b0520a978cfcadde07f9109ab071ec51aa2f33a0455817a3ef8dc"


def bootstrap_source(path):
    if not path.is_absolute() or path.resolve() != path:
        raise RuntimeError("CANONICAL_CALIBRATION_HELPER_SOURCE")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not (stat.S_ISREG(before.st_mode) and before.st_uid in {0, os.getuid()}
                and before.st_nlink == 1 and not before.st_mode & 0o022 and 0 < before.st_size <= 16 * 1024 ** 2):
            raise RuntimeError("OWNED_NONWRITABLE_CALIBRATION_HELPER_SOURCE")
        raw = stream.read(16 * 1024 ** 2 + 1)
        after, linked = os.fstat(stream.fileno()), path.lstat()
        keys = ("st_dev", "st_ino", "st_uid", "st_nlink", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        if not (tuple(getattr(before, key) for key in keys) == tuple(getattr(after, key) for key in keys)
                == tuple(getattr(linked, key) for key in keys) and len(raw) == before.st_size):
            raise RuntimeError("CALIBRATION_HELPER_SOURCE_CHANGED")
        return raw


# The top verifier pin authenticates the complete executable Python dependency
# chain before any helper code executes, not merely stable import-time bytes.
import hashlib
_wrapper_path = HERE / "extended_verification.py"
_wrapper_raw = bootstrap_source(_wrapper_path)
if hashlib.sha256(_wrapper_raw).hexdigest() != MODEL_VERIFIER_SHA:
    raise RuntimeError("PINNED_EXTENDED_MODEL_VERIFIER_SOURCE_REQUIRED")
v = types.ModuleType("extended_calibration_receipt_helpers")
v.__file__ = str(_wrapper_path)
exec(compile(_wrapper_raw, str(_wrapper_path), "exec"), v.__dict__)
if bootstrap_source(_wrapper_path) != _wrapper_raw:
    raise RuntimeError("EXTENDED_MODEL_VERIFIER_SOURCE_CHANGED_DURING_IMPORT")
n, need, exact, integer = v.numeric, v.need, v.exact, v.integer
PAIRED_NUMERIC_POLICY = {**v.CALIBRATION_POLICY, 'outer_runtime_api_activity_required': True,
    'nested_driver_api_activity_optional_only_inside_verified_runtime_wrapper': True}
EXPECTED_KEYS = (*v.base.EXPECTED_KEYS, "route")
ROOT_RUN_KEYS = (*v.base.RUN_KEYS, "route")
CAPTURED_RUNTIME_POLICY = {"captured_driver_cbid": 652, "captured_runtime_cbid": 430, "queried_node_type": 0,
    "strict_nested_callback_frames": True, "same_correlation": True,
    "matching_context_stream_configuration": True, "all_api_returns_success": True,
    "outer_runtime_api_activity_required": True,
    "nested_driver_api_activity_optional_only_inside_verified_runtime_wrapper": True,
    "zero_activity_drops": True, "model_captured_extended_runtime_creator_authority": False}
TOP_KEYS = ("schema_version", "route", "hardware", "cupti_version", "runtime_version", "process_id",
    "monotonic_start_ns", "monotonic_finish_ns", "start_ns", "finish_ns", "errors", "callbacks", "kernels",
    "api_activities", "resource_observations", "node_queries", "readbacks", "api_results", "unknown_activity_kinds",
    "dropped_records", "parser_errors", "buffer_stats", "finalization")
HARDWARE_KEYS = ("physical_device", "logical_device", "uuid", "driver_version", "compute_major", "compute_minor",
                 "device_count", "total_memory_bytes")
CALLBACK_KEYS = ("domain", "cbid", "site", "sequence", "host_thread_id", "context_id", "stream_id",
                 "correlation_id", "phase", "result", "config")
API_KEYS = ("kind", "cbid", "process_id", "host_thread_id", "correlation_id", "result", "start_ns", "end_ns")
RESOURCE_KEYS = ("cbid", "graph_id", "node_id", "original_node_id", "raw_node_type", "host_thread_id", "sequence", "phase")
SHARED_SETUP = ("CUPTI_SUBSCRIBE", "CUPTI_VERSION", "CUPTI_CALLBACKS", "CUPTI_DRIVER_DOMAIN",
    "CUPTI_RUNTIME_DOMAIN", "CUPTI_RESOURCE_DOMAIN", "CUPTI_KERNEL_ENABLE", "CUPTI_DRIVER_ENABLE",
    "CUPTI_RUNTIME_ENABLE", "CUPTI_START_TIMESTAMP", "DRIVER_INIT", "DRIVER_VERSION", "DRIVER_DEVICE_COUNT",
    "DRIVER_DEVICE_ZERO", "DRIVER_NAME", "DRIVER_COMPUTE_MAJOR", "DRIVER_COMPUTE_MINOR", "DRIVER_UUID",
    "DRIVER_MEMORY", "DRIVER_PRIMARY_RETAIN", "DRIVER_CONTEXT_CURRENT", "RUNTIME_VERSION", "DRIVER_MODULE_LOAD",
    "DRIVER_FUNCTION", "DRIVER_STREAM_CREATE", "DRIVER_ALLOCATE")
SHARED_CLOSE = ("DRIVER_FINAL_SYNCHRONIZE", "DRIVER_FREE", "DRIVER_STREAM_DESTROY", "DRIVER_MODULE_UNLOAD",
    "DRIVER_PRIMARY_RELEASE_OWN", "CUPTI_NORMAL_FLUSH", "CUPTI_FORCED_FLUSH", "CUPTI_KERNEL_DISABLE",
    "CUPTI_DRIVER_DISABLE", "CUPTI_RUNTIME_DISABLE", "CUPTI_UNSUBSCRIBE", "CUPTI_FINAL_DROP_READ",
    "CUPTI_FINISH_TIMESTAMP")
MEMSET_KERNEL_POLICY = {'captured_memset_cbid':216,'queried_memset_node_type':2,
    'captured_kernel_cbid':652,'queried_kernel_node_type':0,'attribute_count':0,
    'memset_fill_value':33,'memset_fill_bytes':4,'kernel_readback':33,'memset_readback':0x21212121,
    'memset_kernel9_executions':0,'kernel652_kernel9_executions':1,
    'strict_closed_callback_frames':True,'matching_context_stream':True,'zero_activity_drops':True,
    'model_memset_source_authority_inherited':False}
ROUTE_CALLS = {
    'captured_memset_kernel': ('DRIVER_MEMSET_ALLOCATE','DRIVER_CAPTURE_BEGIN',
        'DRIVER_CAPTURED_MEMSET_D8_ASYNC','DRIVER_CAPTURED_EXTENDED_LAUNCH','DRIVER_CAPTURE_END','DRIVER_GRAPH_NODES',
        'DRIVER_GRAPH_NODE_TYPE','CUPTI_QUERY_GRAPH_ID','CUPTI_QUERY_NODE_ID',
        'DRIVER_GRAPH_NODE_TYPE','CUPTI_QUERY_GRAPH_ID','CUPTI_QUERY_NODE_ID',
        'DRIVER_GRAPH_INSTANTIATE','DRIVER_GRAPH_LAUNCH','DRIVER_SYNCHRONIZE_GRAPH','DRIVER_READBACK','DRIVER_READBACK'),
    "captured_runtime": ("RUNTIME_LIBRARY_LOAD", "RUNTIME_LIBRARY_KERNEL", "DRIVER_CAPTURE_BEGIN",
        "RUNTIME_CAPTURED_EXTENDED_LAUNCH", "DRIVER_CAPTURE_END", "DRIVER_GRAPH_NODES",
        "DRIVER_GRAPH_NODE_TYPE", "CUPTI_QUERY_GRAPH_ID", "CUPTI_QUERY_NODE_ID",
        "DRIVER_GRAPH_INSTANTIATE", "DRIVER_GRAPH_LAUNCH", "DRIVER_SYNCHRONIZE_GRAPH", "DRIVER_READBACK"),
    "paired": ("DRIVER_EXTENDED_LAUNCH", "DRIVER_SYNCHRONIZE_ONE", "DRIVER_READBACK", "RUNTIME_LIBRARY_LOAD",
        "RUNTIME_LIBRARY_KERNEL", "RUNTIME_EXTENDED_LAUNCH", "DRIVER_SYNCHRONIZE_TWO", "DRIVER_READBACK"),
    "captured_driver": ("DRIVER_CAPTURE_BEGIN", "DRIVER_CAPTURED_EXTENDED_LAUNCH", "DRIVER_CAPTURE_END",
        "DRIVER_GRAPH_NODES", "DRIVER_GRAPH_NODE_TYPE", "CUPTI_QUERY_GRAPH_ID", "CUPTI_QUERY_NODE_ID",
        "DRIVER_GRAPH_INSTANTIATE", "DRIVER_GRAPH_LAUNCH", "DRIVER_SYNCHRONIZE_GRAPH", "DRIVER_READBACK"),
}


def root_and_pins(record, expected, outcome, receipt_sha):
    exact(expected, EXPECTED_KEYS, "CLOSED_EXTERNAL_CALIBRATION_EXPECTATIONS")
    v.base.expected_pins({key: expected[key] for key in v.base.EXPECTED_KEYS})
    need(expected["route"] in ROUTE_CALLS and record["route"] == expected["route"], "EXACT_CALIBRATION_ROUTE")
    exact(outcome, ROOT_RUN_KEYS, "SEPARATE_EXCLUSIVE_GPU0_CALIBRATION_ROOT_RUN")
    need(outcome["schema_version"] == "tulshe-cupti-control-run-v1"
         and outcome["mode"] == "extended_launch_calibration_gpu0" and outcome["route"] == expected["route"]
         and outcome["binary_sha256"] == expected["binary_sha256"] and outcome["receipt_sha256"] == receipt_sha
         and type(outcome["exit_code"]) is int and outcome["exit_code"] == 0 and outcome["timed_out"] is False
         and outcome["signal"] is None and outcome["output_fsync_confirmed"] is True
         and outcome["exclusive_root_custody"] is True and type(outcome["physical_device"]) is int
         and outcome["physical_device"] == 0
         and outcome["gpu_uuid_before"] == outcome["gpu_uuid_after"] == expected["gpu_uuid"],
         "SUCCESSFUL_PINNED_ORIGINAL_GPU0_CALIBRATION_ROOT_RUN")
    hardware = record["hardware"]
    exact(hardware, HARDWARE_KEYS, "CLOSED_CALIBRATION_HARDWARE")
    for key in HARDWARE_KEYS:
        if key != "uuid":
            integer(hardware[key], "EXACT_CALIBRATION_HARDWARE_INTEGER")
    need(hardware["physical_device"] == hardware["logical_device"] == 0
         and hardware["device_count"] == 1 and hardware["uuid"] == expected["gpu_uuid"]
         and hardware["driver_version"] == expected["driver_version"]
         and hardware["compute_major"] == 8 and hardware["compute_minor"] == 0
         and hardware["total_memory_bytes"] >= 75 * 1024 ** 3, "SINGLE_PINNED_A100_GPU0")
    integer(record["process_id"], "CALIBRATION_IS_PRIVATE_PID1", 1, 1)
    integer(record["cupti_version"], "CALIBRATION_CUPTI_ABI26", 26, 26)
    integer(record["runtime_version"], "CALIBRATION_RUNTIME12080", 12080, 12080)


def callbacks(record, seq):
    rows = record["callbacks"]
    n.bounded(rows, 4096, "BOUNDED_RAW_CALIBRATION_CALLBACKS")
    frames, open_frames = [], {}
    for row in rows:
        exact(row, CALLBACK_KEYS, "CLOSED_CALIBRATION_CALLBACK")
        for key in CALLBACK_KEYS:
            if key not in ("result", "config"):
                integer(row[key], "EXACT_CALIBRATION_CALLBACK_INTEGER", 0, n.UINT64 if key == "sequence" else n.UINT32)
        need(row["domain"] in (1, 2) and row["site"] in (0, 1) and row["cbid"] > 0
             and row["host_thread_id"] > 0 and row["correlation_id"] > 0 and row["phase"] <= 5,
             "KNOWN_CALLBACK_DOMAIN_SITE_THREAD_AND_PHASE")
        seq.add(row["sequence"], "control-callback")
        if row["config"] is not None:
            n.configuration(row["config"], launch=True)
        if row["site"] == 0:
            need(row["result"] is None, "ENTRY_HAS_NO_API_RESULT")
        elif row["result"] is not None:
            integer(row["result"], "OBSERVED_CALLBACK_EXIT_RESULT", 0, n.UINT32)
        # The recorder keeps all callbacks, but its closed launch policy concerns
        # only these exact Driver/Runtime enqueue frames and ordinary graph replay.
        if (row["domain"],row["cbid"]) == (1,216):
            need(row["config"] is None,"MEMSET_CALLBACK_HAS_NO_KERNEL_CONFIGURATION")
        tracked = (row["domain"], row["cbid"]) in ((1, 652), (1, 307), (1, 216), (2, 430), (2, 211), (1, 514))
        if not tracked:
            need(row["config"] is None, "UNKNOWN_CONFIGURED_ENQUEUE_CALLBACK")
            continue
        key = row["domain"], row["cbid"], row["host_thread_id"], row["correlation_id"]
        if row["site"] == 0:
            need(key not in open_frames, "DUPLICATE_CALIBRATION_ENQUEUE_ENTRY")
            open_frames[key] = row
        else:
            entry = open_frames.pop(key, None)
            need(entry is not None and entry["sequence"] < row["sequence"], "CLOSED_CALIBRATION_ENQUEUE_FRAME")
            need(entry["context_id"] == row["context_id"] > 0 and entry["stream_id"] == row["stream_id"] > 0
                 and entry["phase"] == row["phase"] and entry["config"] == row["config"]
                 and type(row["result"]) is int and row["result"] == 0,
                 "SUCCESSFUL_MATCHED_CALIBRATION_ENQUEUE_ENTRY_EXIT")
            frames.append((entry, row))
    need(not open_frames, "NO_OPEN_CALIBRATION_ENQUEUE_FRAME")
    return frames


def api_activities(record, frames):
    rows = record["api_activities"]
    n.bounded(rows, 8192, "BOUNDED_CALIBRATION_API_ACTIVITIES")
    identities, process_ids = set(), set()
    for row in rows:
        exact(row, API_KEYS, "CLOSED_CALIBRATION_API_ACTIVITY")
        for key in API_KEYS:
            integer(row[key], "EXACT_CALIBRATION_API_ACTIVITY_INTEGER", 0,
                    n.UINT64 if key in ("start_ns", "end_ns") else n.UINT32)
        need(row["kind"] in (4, 5, 48), "ONLY_RECORDED_PUBLIC_OR_INTERNAL_API_ACTIVITY_KINDS")
        need(row["kind"] != 48, "INTERNAL_LAUNCH_ACTIVITY_IS_A_SEPARATE_UNCALIBRATED_ENQUEUE")
        need(record["start_ns"] <= row["start_ns"] <= row["end_ns"] <= record["finish_ns"]
             and row["start_ns"] > 0 and row["process_id"] > 0 and row["host_thread_id"] > 0
             and row["correlation_id"] > 0, "BOUNDED_POSITIVE_API_ACTIVITY_IDENTITY_AND_CLOCK")
        identity = row["kind"], row["cbid"], row["correlation_id"]
        need(identity not in identities, "UNIQUE_CALIBRATION_API_ACTIVITY_IDENTITY")
        identities.add(identity)
        process_ids.add(row["process_id"])
    need(len(process_ids) == 1, "ONE_CALIBRATION_ACTIVITY_PROCESS_IDENTITY")
    frame_identities = {(4 if entry['domain'] == 1 else 5, entry['cbid'], entry['correlation_id'])
                        for entry, _exit in frames}
    tracked_public_enqueues = {(4, 652), (4, 307), (4, 216), (4, 514), (5, 430), (5, 211)}
    need(all((row['kind'], row['cbid'], row['correlation_id']) in frame_identities
             for row in rows if (row['kind'], row['cbid']) in tracked_public_enqueues),
         'EVERY_TRACKED_ENQUEUE_API_ACTIVITY_HAS_ONE_CLOSED_CALLBACK_FRAME')
    observations = {'standalone_driver_api_activities': 0, 'outer_runtime_api_activities': 0,
        'nested_driver_frames': 0, 'nested_driver_api_activities_observed': 0,
        'nested_driver_api_activities_suppressed': 0}
    runtime_frames = [frame for frame in frames if frame[0]['domain'] == 2 and frame[0]['cbid'] == 430]
    for entry, exit_ in frames:
        matches = [row for row in rows if (row['kind'], row['cbid'], row['correlation_id'])
                   == (4 if entry['domain'] == 1 else 5, entry['cbid'], entry['correlation_id'])]
        wrappers = []
        if entry['domain'] == 1 and entry['cbid'] == 652:
            for outer_entry, outer_exit in runtime_frames:
                if (outer_entry['sequence'] < entry['sequence'] < exit_['sequence'] < outer_exit['sequence']
                    and all(outer_entry[key] == entry[key] for key in
                            ('host_thread_id','context_id','stream_id','correlation_id','config'))):
                    wrappers.append((outer_entry, outer_exit))
        need(len(wrappers) <= 1, 'UNAMBIGUOUS_EXACT_NESTED_RUNTIME_WRAPPER')
        if wrappers:
            outer_entry, outer_exit = wrappers[0]
            outer_activity = [row for row in rows if (row['kind'],row['cbid'],row['correlation_id'])
                == (5,430,outer_entry['correlation_id'])]
            need(len(outer_activity) == 1 and outer_activity[0]['result'] == outer_exit['result'] == exit_['result'] == 0,
                 'REQUIRED_SUCCESSFUL_OUTER_RUNTIME_ACTIVITY_FOR_NESTED_DRIVER')
            need(len(matches) <= 1 and (not matches or matches[0]['result'] == exit_['result'] == 0),
                 'NESTED_DRIVER_ACTIVITY_OPTIONAL_ONLY_INSIDE_PROVED_RUNTIME_WRAPPER')
            observations['nested_driver_frames'] += 1
            observations['nested_driver_api_activities_observed'] += len(matches)
            observations['nested_driver_api_activities_suppressed'] += int(not matches)
        else:
            need(len(matches) == 1 and matches[0]['result'] == exit_['result'] == 0,
                 'EXACT_SUCCESSFUL_ENQUEUE_CALLBACK_AND_API_ACTIVITY_JOIN')
            observations['standalone_driver_api_activities' if entry['domain']==1 else 'outer_runtime_api_activities'] += 1
    return observations



def verify_record(record, expected, outcome, receipt_sha, expected_sha, root_run_sha):
    exact(record, TOP_KEYS, "CLOSED_EXTENDED_CALIBRATION_RAW_RECORD")
    need(record["schema_version"] == "tulshe-cupti-extended-launch-control-raw-v1", "DISTINCT_EXTENDED_CALIBRATION_SCHEMA")
    root_and_pins(record, expected, outcome, receipt_sha)
    for key in ("monotonic_start_ns", "monotonic_finish_ns", "start_ns", "finish_ns"):
        integer(record[key], "POSITIVE_CALIBRATION_CLOCK", 1)
    need(record["start_ns"] < record["finish_ns"] and
         0 < record["monotonic_finish_ns"] - record["monotonic_start_ns"] <= 120 * 10 ** 9,
         "FINITE_ORDERED_CALIBRATION_CLOCK")
    for key in ("errors", "dropped_records", "parser_errors"):
        integer(record[key], "ZERO_CALIBRATION_CAPTURE_ERRORS", 0, 0)
    need(record["unknown_activity_kinds"] == [], "NO_UNKNOWN_CALIBRATION_ACTIVITY_KIND")
    buffers = record["buffer_stats"]
    exact(buffers, ("requested", "handed", "returned", "denied", "outstanding", "active_callbacks", "pool_count", "buffer_bytes"),
          "CLOSED_CALIBRATION_BUFFER_POOL")
    for value in buffers.values():
        integer(value, "EXACT_CALIBRATION_BUFFER_COUNTER", 0, 1 << 32)
    need(buffers["pool_count"] == 4 and buffers["buffer_bytes"] == 1024 ** 2
         and buffers["requested"] == buffers["handed"] == buffers["returned"] > 0
         and buffers["denied"] == buffers["outstanding"] == buffers["active_callbacks"] == 0,
         "FULLY_RETURNED_ZERO_DENIAL_CALIBRATION_BUFFERS")
    final = record["finalization"]
    exact(final, ("normal_flush_result", "forced_flush_result", "disable_kernel_result", "disable_driver_result",
                  "disable_runtime_result", "unsubscribe_result", "full_process_measurement"), "CLOSED_CALIBRATION_FINALIZATION")
    for key in final:
        if key != "full_process_measurement":
            integer(final[key], "ALL_CALIBRATION_DRAIN_APIS_SUCCEEDED", 0, 0)
    need(final["full_process_measurement"] is False, "CALIBRATION_DOES_NOT_SUPPLY_FULL_MODEL_MEASUREMENT")
    seq = n.base.Sequences()
    frames = callbacks(record, seq)
    activity_observations = api_activities(record, frames)
    calls = record["api_results"]
    n.bounded(calls, 128, "BOUNDED_CALIBRATION_EXPLICIT_APIS")
    observed, call_sequences, last_call_sequence = [], {}, 0
    for row in calls:
        exact(row, ("operation", "result", "sequence"), "CLOSED_EXPLICIT_CALIBRATION_API")
        need(type(row["operation"]) is str, "KNOWN_CALIBRATION_API_NAME")
        integer(row["result"], "SUCCESSFUL_EXPLICIT_CALIBRATION_API", 0, 0)
        seq.add(row["sequence"], "explicit-control-api")
        need(row["sequence"] > last_call_sequence, "ORDERED_EXPLICIT_CONTROL_API_COMPLETIONS")
        last_call_sequence = row["sequence"]
        observed.append(row["operation"])
        call_sequences.setdefault(row["operation"], []).append(row["sequence"])
    route = record["route"]
    cleanup = (("RUNTIME_LIBRARY_UNLOAD",) if route == "paired" else
               ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY", "DRIVER_MEMSET_FREE")
               if route == "captured_memset_kernel" else
               ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY", "RUNTIME_LIBRARY_UNLOAD")
               if route == "captured_runtime" else ("DRIVER_GRAPH_EXEC_DESTROY", "DRIVER_GRAPH_DESTROY"))
    expected_calls = (*SHARED_SETUP, *ROUTE_CALLS[route], SHARED_CLOSE[0], *cleanup, *SHARED_CLOSE[1:])
    need(observed == list(expected_calls), "ALL_AND_ONLY_ORDERED_SUCCESSFUL_CALIBRATION_APIS")
    need(all(call_sequences["DRIVER_ALLOCATE"][0] < entry["sequence"] < exit_["sequence"]
             < call_sequences["DRIVER_FINAL_SYNCHRONIZE"][0] for entry, exit_ in frames),
         "CALIBRATION_FRAMES_OCCUR_AFTER_SETUP_BEFORE_FINAL_DRAIN")
    n.bounded(record["readbacks"], 4, "BOUNDED_NATIVE_CONTROL_READBACKS")
    expected_reads = ((1, 11), (2, 22)) if route == "paired" else ((3,33),(4,0x21212121)) if route == "captured_memset_kernel" else ((3, 33),)
    need(len(record["readbacks"]) == len(expected_reads), "EXACT_CALIBRATION_READBACK_COUNT")
    readback_calls = [i for i, row in enumerate(calls) if row["operation"] == "DRIVER_READBACK"]
    for row, (slot, value), call_index in zip(record["readbacks"], expected_reads, readback_calls):
        exact(row, ("slot", "expected", "observed", "result", "sequence"), "CLOSED_NATIVE_CONTROL_READBACK")
        for key, wanted in (("slot", slot), ("expected", value), ("observed", value), ("result", 0)):
            integer(row[key], "EXACT_NATIVE_CALIBRATION_READBACK", wanted, wanted)
        seq.add(row["sequence"], "control-readback")
        need(calls[call_index]["sequence"] < row["sequence"] < calls[call_index + 1]["sequence"],
             "READBACK_VALUE_RECORDED_BEFORE_NEXT_EXPLICIT_OPERATION")
    if route == "paired":
        paired(record, frames)
        proof = {"schema_version": "tulshe-maya-extended-native-calibration-verification-v2",
                 "numeric_policy": dict(PAIRED_NUMERIC_POLICY),
                 "api_activity_join_observations": activity_observations}
    elif route == 'captured_memset_kernel':
        captured_memset_kernel(record,frames,seq)
        proof = {'schema_version':'tulshe-maya-captured-memset-kernel-native-observation-verification-v1',
                 'numeric_policy':dict(MEMSET_KERNEL_POLICY),'api_activity_join_observations':activity_observations}
    elif route == "captured_runtime":
        captured(record, frames, seq, runtime=True)
        proof = {"schema_version": "tulshe-maya-captured-runtime-extended-native-observation-verification-v1",
                 "numeric_policy": dict(CAPTURED_RUNTIME_POLICY),
                 "api_activity_join_observations": activity_observations}
    else:
        captured(record, frames, seq)
        proof = {"schema_version": "tulshe-maya-captured-extended-native-observation-verification-v1",
                 "numeric_policy": {"captured_driver_cbid": 652, "queried_node_type": 0,
                                    "model_captured_extended_creator_authority": False}}
    return {**proof, "passed": True, "mode": route, "physical_device": 0, "gpu_uuid": expected["gpu_uuid"],
        "driver_version": expected["driver_version"], "runtime_version": 12080,
        "sdk_verified_sha256": expected["sdk_verified_sha256"], "crt_supplement_sha256": expected["crt_supplement_sha256"],
        "runtime_image_digest": expected["runtime_image_digest"], "source_sha256": expected["source_sha256"],
        "binary_sha256": expected["binary_sha256"], "build_id": expected["build_id"],
        "receipt_sha256": receipt_sha, "root_run_sha256": root_run_sha,
        "verifier_sha256": v.sha(v.source_bytes(Path(__file__).resolve())), "cryptographic_origin_authenticated": False}


def kernel_rows(record):
    rows = record["kernels"]
    n.bounded(rows, 64, "BOUNDED_CALIBRATION_KERNEL_ACTIVITIES")
    identities = set()
    for row in rows:
        exact(row, (*n.base.KERNEL_KEYS, "execution_config"), "CLOSED_CALIBRATION_KERNEL_ACTIVITY")
        for key in n.base.KERNEL_KEYS:
            integer(row[key], "EXACT_CALIBRATION_KERNEL_INTEGER", 0,
                    n.UINT32 if key in ("device_id", "context_id", "stream_id", "correlation_id", "graph_id")
                    else (1 << 63) - 1 if key == "grid_id" else n.UINT64)
        need(row["device_id"] == 0 and row["context_id"] > 0 and row["stream_id"] > 0
             and row["correlation_id"] > 0 and row["grid_id"] > 0
             and record["start_ns"] <= row["start_ns"] < row["end_ns"] <= record["finish_ns"],
             "SINGLE_DEVICE_POSITIVE_CALIBRATION_KERNEL_IDENTITY_AND_INTERVAL")
        n.configuration(row["execution_config"], launch=False)
        key = row["context_id"], row["correlation_id"], row["grid_id"]
        need(key not in identities, "UNIQUE_CALIBRATION_KERNEL_EXECUTION")
        identities.add(key)
    return rows


def paired(record, frames):
    need(record["resource_observations"] == record["node_queries"] == [], "ORDINARY_PAIR_HAS_NO_GRAPH_AUTHORITY")
    driver = [frame for frame in frames if frame[0]["domain"] == 1 and frame[0]["cbid"] == 652]
    runtime = [frame for frame in frames if frame[0]["domain"] == 2 and frame[0]["cbid"] == 430]
    need(len(frames) == 3 and len(driver) == 2 and len(runtime) == 1, "EXACT_DRIVER652_AND_RUNTIME430_CALIBRATION_PATTERN")
    first = [frame for frame in driver if frame[0]["phase"] == 1]
    nested = [frame for frame in driver if frame[0]["phase"] == 2]
    need(len(first) == len(nested) == 1 and runtime[0][0]["phase"] == 2, "EXACT_ORDINARY_DRIVER_AND_RUNTIME_PHASES")
    a, b = first[0], nested[0]
    r = runtime[0]
    need(a[1]["sequence"] < r[0]["sequence"] < b[0]["sequence"] < b[1]["sequence"] < r[1]["sequence"],
         "ACTUAL_RUNTIME_ENTRY_DRIVER_ENTRY_EXIT_RUNTIME_EXIT_ORDER")
    need(a[1]["sequence"] < record["readbacks"][0]["sequence"] < r[0]["sequence"]
         and r[1]["sequence"] < record["readbacks"][1]["sequence"],
         "SEPARATE_READBACKS_CLOSE_THE_TWO_DISTINCT_NATIVE_ENQUEUES")
    for key in ("host_thread_id", "context_id", "stream_id", "correlation_id", "config"):
        need(r[0][key] == b[0][key], "ACTUAL_SHARED_CORRELATION_CONTEXT_STREAM_CONFIG_ALIAS")
    need(a[0]["context_id"] == b[0]["context_id"] and a[0]["correlation_id"] != b[0]["correlation_id"],
         "ONE_CONTEXT_DISTINCT_TWO_CALIBRATION_ENQUEUES")
    rows = kernel_rows(record)
    need(len(rows) == 2, "EXACT_TWO_CALIBRATION_KERNELS")
    for frame, readback in zip((a, b), record["readbacks"]):
        entry, exit_ = frame
        matches = [row for row in rows if (row["context_id"], row["correlation_id"])
                   == (entry["context_id"], entry["correlation_id"])]
        need(len(matches) == 1 and matches[0]["stream_id"] == entry["stream_id"]
             and matches[0]["graph_id"] == matches[0]["graph_node_id"] == 0
             and matches[0]["execution_config"] == n.configuration(entry["config"], launch=True)
             and exit_["sequence"] < readback["sequence"], "EVERY_EXTENDED_CALLBACK_JOINS_ONE_EXACT_KERNEL_AND_READBACK")


def captured(record, frames, seq, runtime=False):
    driver = [f for f in frames if f[0]["domain"] == 1 and f[0]["cbid"] == 652 and f[0]["phase"] == 3]
    graph = [f for f in frames if f[0]["domain"] == 1 and f[0]["cbid"] == 514 and f[0]["phase"] == 4]
    need(len(frames) == (3 if runtime else 2) and len(driver) == len(graph) == 1,
         "EXACT_CAPTURED652_AND_GRAPH514_CONTROL_FRAMES")
    if runtime:
        outer = [f for f in frames if f[0]["domain"] == 2 and f[0]["cbid"] == 430 and f[0]["phase"] == 3]
        need(len(outer) == 1, "EXACT_CAPTURED_RUNTIME430_FRAME")
        outer_entry, outer_exit = outer[0]
        inner_entry, inner_exit = driver[0]
        need(outer_entry['sequence'] < inner_entry['sequence'] < inner_exit['sequence'] < outer_exit['sequence'],
             "CAPTURED_RUNTIME_STRICTLY_ENCLOSES_DRIVER652")
        for key in ('host_thread_id', 'context_id', 'stream_id', 'correlation_id', 'config'):
            need(outer_entry[key] == inner_entry[key], "CAPTURED_RUNTIME_DRIVER_EXACT_IDENTITY_CONFIGURATION")
        calls = {row['operation']: row['sequence'] for row in record['api_results']}
        need(calls['RUNTIME_LIBRARY_LOAD'] < calls['RUNTIME_LIBRARY_KERNEL'] < calls['DRIVER_CAPTURE_BEGIN']
             < outer_entry['sequence'] < outer_exit['sequence'] < calls['RUNTIME_CAPTURED_EXTENDED_LAUNCH']
             < calls['DRIVER_CAPTURE_END'] < calls['DRIVER_GRAPH_NODES'] < calls['DRIVER_GRAPH_NODE_TYPE']
             < calls['CUPTI_QUERY_GRAPH_ID'] < calls['CUPTI_QUERY_NODE_ID'],
             "NATIVE_CAPTURED_RUNTIME_CALLBACKS_OCCUR_WITHIN_EXPLICIT_CAPTURE")
        # CUPTI's Linux DEFAULT Activity IDs use pthread_self(), whereas
        # this recorder's callback IDs use SYS_gettid. These are distinct
        # namespaces; no equality or mapping between them is inferred.
        need(graph[0][0]['host_thread_id'] == inner_entry['host_thread_id'],
             "CAPTURED_RUNTIME_AND_GRAPH_CALLBACKS_HAVE_ONE_OS_THREAD")
        activity_threads = set()
        for entry, _exit in frames:
            matching = [row for row in record['api_activities'] if
                        (row['kind'], row['cbid'], row['correlation_id']) ==
                        (4 if entry['domain'] == 1 else 5, entry['cbid'], entry['correlation_id'])]
            activity_threads.update(row['host_thread_id'] for row in matching)
        need(len(activity_threads) == 1,
             "CONTROLLED_CAPTURED_RUNTIME_AND_GRAPH_ACTIVITIES_HAVE_ONE_ACTIVITY_THREAD")
    resources, queries = record["resource_observations"], record["node_queries"]
    n.bounded(resources, 128, "BOUNDED_CALIBRATION_RESOURCES")
    n.bounded(queries, 4, "BOUNDED_CALIBRATION_QUERIES")
    need(len(queries) == 1, "ONE_POSTCAPTURE_EXPLICIT_TYPE_QUERY")
    query = queries[0]
    exact(query, ("graph_id", "node_id", "node_type", "result", "sequence"), "CLOSED_POSTCAPTURE_TYPE_QUERY")
    for key in query:
        integer(query[key], "EXACT_POSTCAPTURE_TYPE_QUERY_INTEGER", 0,
                n.UINT64 if key in ("node_id", "sequence") else n.UINT32)
    need(query["graph_id"] > 0 and query["node_id"] > 0 and query["node_type"] == query["result"] == 0,
         "SUCCESSFUL_EXPLICIT_KERNEL_NODE_QUERY")
    seq.add(query["sequence"], "control-node-query")
    source, lookup = None, {}
    for row in resources:
        exact(row, RESOURCE_KEYS, "CLOSED_CONTROL_RESOURCE_OBSERVATION")
        for key in RESOURCE_KEYS:
            integer(row[key], "EXACT_CONTROL_RESOURCE_INTEGER", 0,
                    n.UINT64 if key in ("node_id", "original_node_id", "sequence") else n.UINT32)
        seq.add(row["sequence"], "control-resource")
        need(row["cbid"] in (13, 20) and row["graph_id"] > 0 and row["node_id"] > 0
             and row["host_thread_id"] > 0 and row["phase"] <= 5,
             "OBSERVED_CREATED_OR_CLONED_CONTROL_RESOURCE")
        key = row["graph_id"], row["node_id"]
        if row["cbid"] == 13:
            need(key not in lookup and row["original_node_id"] == 0, "ONE_CREATED_CONTROL_NODE")
            lookup[key] = row
        else:
            need(key in lookup and row["original_node_id"] == query["node_id"], "ONE_LEVEL_CONTROL_SOURCE_CLONE")
            lookup[key] = row
        if key == (query["graph_id"], query["node_id"]) and row["cbid"] == 13:
            need(source is None and row["phase"] == 3
                 and driver[0][0]["sequence"] < row["sequence"] < driver[0][1]["sequence"]
                 and row["host_thread_id"] == driver[0][0]["host_thread_id"], "SOURCE_CREATED_INSIDE_CAPTURED652_FRAME")
            source = row
    need(source is not None and driver[0][1]["sequence"] < query["sequence"] < graph[0][0]["sequence"]
         and graph[0][1]["sequence"] < record["readbacks"][0]["sequence"], "POSTCAPTURE_QUERY_PRECEDES_REPLAY_AND_READBACK")
    rows = kernel_rows(record)
    need(len(rows) == 1, "ONE_GRAPH_REPLAY_CALIBRATION_KERNEL")
    kernel = rows[0]
    resource = lookup.get((kernel["graph_id"], kernel["graph_node_id"]))
    need(resource is not None and resource["sequence"] < graph[0][0]["sequence"]
         and (resource["node_id"] == query["node_id"] or resource["original_node_id"] == query["node_id"])
         and kernel["context_id"] == graph[0][0]["context_id"] == driver[0][0]["context_id"]
         and kernel["stream_id"] == graph[0][0]["stream_id"] == driver[0][0]["stream_id"]
         and kernel["correlation_id"] == graph[0][0]["correlation_id"]
         and kernel["execution_config"] == n.configuration(driver[0][0]["config"], launch=True),
         "REPLAY_KERNEL_JOINS_QUERIED_SOURCE_CAPTURED652_GEOMETRY")


def captured_memset_kernel(record,frames,seq):
    selected={}
    for entry,exit_ in frames:
        identity=(entry['domain'],entry['cbid'],entry['phase'])
        need(identity in((1,216,3),(1,652,3),(1,514,4))and identity not in selected,
             'EXACT_MEMSET216_KERNEL652_GRAPH514_CONTROL_FRAMES')
        selected[identity]=(entry,exit_)
    need(len(selected)==len(frames)==3,'THREE_CLOSED_MEMSET_KERNEL_GRAPH_FRAMES')
    memset,kernel,graph=(selected[key]for key in((1,216,3),(1,652,3),(1,514,4)))
    for key in('host_thread_id','context_id','stream_id'):
        need(memset[0][key]==kernel[0][key]==graph[0][key],'ONE_CALLBACK_THREAD_CONTEXT_STREAM_FOR_MEMSET_KERNEL_GRAPH')
    need(len({memset[0]['correlation_id'],kernel[0]['correlation_id'],graph[0]['correlation_id']})==3,
         'DISTINCT_MEMSET_KERNEL_GRAPH_CORRELATIONS')
    calls={name:[row['sequence']for row in record['api_results']if row['operation']==name]
           for name in ROUTE_CALLS['captured_memset_kernel']}
    need(calls['DRIVER_MEMSET_ALLOCATE'][0]<calls['DRIVER_CAPTURE_BEGIN'][0]<memset[0]['sequence']
         <memset[1]['sequence']<calls['DRIVER_CAPTURED_MEMSET_D8_ASYNC'][0]<kernel[0]['sequence']
         <kernel[1]['sequence']<calls['DRIVER_CAPTURED_EXTENDED_LAUNCH'][0]<calls['DRIVER_CAPTURE_END'][0],
         'SEPARATE_MEMSET_AND_KERNEL_CLOSED_WITHIN_EXPLICIT_CAPTURE')
    activities=[row for row in record['api_activities']if(row['kind'],row['cbid'])in((4,216),(4,652),(4,514))]
    need(len(activities)==3 and len({row['host_thread_id']for row in activities})==1,
         'CONSISTENT_POSITIVE_ACTIVITY_THREAD_NAMESPACE_WITHOUT_OS_THREAD_MAPPING')
    resources=record['resource_observations'];queries=record['node_queries']
    n.bounded(resources,128,'BOUNDED_MEMSET_KERNEL_RESOURCES');n.bounded(queries,4,'BOUNDED_MEMSET_KERNEL_QUERIES')
    need(len(queries)==2,'TWO_EXPLICIT_POSTCAPTURE_TYPE_QUERIES')
    queried={};query_sequences=[]
    for query in queries:
        exact(query,('graph_id','node_id','node_type','result','sequence'),'CLOSED_MEMSET_KERNEL_TYPE_QUERY')
        for key in query:integer(query[key],'EXACT_MEMSET_KERNEL_QUERY_INTEGER',0,n.UINT64 if key in('node_id','sequence')else n.UINT32)
        key=(query['graph_id'],query['node_id']);need(key not in queried and min(key)>0 and query['result']==0
            and query['node_type']in(0,2),'SUCCESSFUL_DISTINCT_QUERIED_MEMSET_OR_KERNEL_SOURCE')
        queried[key]=query;seq.add(query['sequence'],'control-node-query');query_sequences.append(query['sequence'])
    need({q['node_type']for q in queries}=={0,2}and len({q['graph_id']for q in queries})==1,
         'ONE_SOURCE_GRAPH_WITH_EXACT_QUERIED_KERNEL_AND_MEMSET_TYPES')
    query_calls=[i for i,row in enumerate(record['api_results'])if row['operation']=='CUPTI_QUERY_NODE_ID']
    for query,i in zip(queries,query_calls):
        need(record['api_results'][i]['sequence']<query['sequence']<record['api_results'][i+1]['sequence'],
             'EXPLICIT_TYPE_QUERY_RECORDED_BEFORE_NEXT_CONTROL_OPERATION')
    need(calls['DRIVER_CAPTURE_END'][0]<min(query_sequences)<max(query_sequences)<graph[0]['sequence'],
         'BOTH_POSTCAPTURE_QUERIES_PRECEDE_GRAPH_REPLAY')
    created={};clones={}
    for row in resources:
        exact(row,RESOURCE_KEYS,'CLOSED_MEMSET_KERNEL_RESOURCE')
        for key in RESOURCE_KEYS:integer(row[key],'EXACT_MEMSET_KERNEL_RESOURCE_INTEGER',0,n.UINT64 if key in('node_id','original_node_id','sequence')else n.UINT32)
        seq.add(row['sequence'],'control-resource');key=(row['graph_id'],row['node_id'])
        need(row['phase']==3 and row['host_thread_id']==memset[0]['host_thread_id']and min(key)>0
             and row['cbid']in(13,20),'ONLY_CAPTURE_OR_INSTANTIATION_CREATED_CLONED_RESOURCE')
        if row['cbid']==13:
            need(key not in created and row['original_node_id']==0,'ONE_CREATED_OBSERVATION_PER_CONTROL_NODE');created[key]=row
        else:
            need(key in created and key not in clones and created[key]['sequence']<row['sequence']<graph[0]['sequence'],
                 'ONE_CREATED_BEFORE_HISTORICAL_SOURCE_CLONE')
            clones[key]=row
    need(len(resources)==6 and len(created)==4 and len(clones)==2,'EXACT_TWO_SOURCES_AND_TWO_CREATED_CLONED_TARGETS')
    source_by_type={query['node_type']:key for key,query in queried.items()}
    for node_type,frame in((2,memset),(0,kernel)):
        source=created.get(source_by_type[node_type]);need(source is not None
            and frame[0]['sequence']<source['sequence']<frame[1]['sequence'],
            'QUERIED_SOURCE_CREATED_INSIDE_ITS_EXACT_CAPTURED_DRIVER_FRAME')
    target_sources={}
    for key,clone in clones.items():
        matches=[source for source in queried if source[1]==clone['original_node_id']]
        need(len(matches)==1 and key[0]!=matches[0][0]
             and max(query_sequences)<created[key]['sequence']<clone['sequence'],
             'EXACT_POSTQUERY_HISTORICAL_CLONE_OF_ONE_QUERIED_SOURCE')
        target_sources[key]=matches[0]
    need(set(target_sources.values())==set(queried)and len({key[0]for key in target_sources})==1,
         'BOTH_SOURCE_ROLES_CLONED_ONCE_INTO_ONE_EXECUTION_GRAPH')
    rows=kernel_rows(record);need(len(rows)==1,'ONE_KERNEL9_EXECUTION_AND_NO_MEMSET_KERNEL9_EXECUTION')
    activity=rows[0];key=(activity['graph_id'],activity['graph_node_id'])
    need(target_sources.get(key)==source_by_type[0]
         and activity['context_id']==graph[0]['context_id']and activity['stream_id']==graph[0]['stream_id']
         and activity['correlation_id']==graph[0]['correlation_id']
         and activity['execution_config']==n.configuration(kernel[0]['config'],launch=True),
         'ONLY_KERNEL652_SOURCE_CLONE_SUPPLIES_KERNEL9_GEOMETRY_AND_EXECUTION')
    need(graph[1]['sequence']<record['readbacks'][0]['sequence']<record['readbacks'][1]['sequence'],
         'GRAPH_REPLAY_PRECEDES_BOTH_SEPARATE_ALLOCATION_READBACKS')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("receipt", "expected", "root-run"):
        parser.add_argument("--" + name, type=Path, required=True)
        parser.add_argument("--" + name + "-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    paths = [(args.receipt, args.receipt_sha256), (args.expected, args.expected_sha256), (args.root_run, args.root_run_sha256)]
    values = [v.document(path, digest) for path, digest in paths]
    sources = (Path(__file__).resolve(), HERE / "extended_numeric.py", HERE / "extended_verification.py",
               n.BASE, v.BASE_PATH, v.parent.C / "cupti_control/receipt.py")
    hashes = {path: v.sha(v.source_bytes(path)) for path in sources}
    result = verify_record(*values, args.receipt_sha256, args.expected_sha256, args.root_run_sha256)
    for path, digest in paths:
        need(v.sha(v.private_bytes(path)) == digest, "CALIBRATION_INPUT_CHANGED_DURING_VERIFICATION")
    for path, digest in hashes.items():
        need(v.sha(v.source_bytes(path)) == digest, "CALIBRATION_VERIFIER_SOURCE_CHANGED")
    v.base.write_new(args.output, result)
    print(json.dumps({"passed": True, "output_sha256": v.sha(v.private_bytes(args.output)),
                      "model_or_resource_authority": False}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"passed": False, "reason": str(error) if isinstance(error, ValueError) else type(error).__name__,
                          "original_evidence_preserved": True, "resource_calls": 0}), flush=True)
        raise SystemExit(2)
