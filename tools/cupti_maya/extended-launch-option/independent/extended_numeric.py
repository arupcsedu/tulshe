"""Independent numeric joins for a separate, bounded extended-launch option.

Only standard-library code and pinned CPU verifier helpers are loaded. The
original Driver-307 creator policy remains unchanged; captured Ex is refused.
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
    nested = driver_only = ex_nested = ex_driver_only = 0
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
            need(not row["capture_active"], "CAPTURED_EXTENDED_CREATOR_NOT_CALIBRATED")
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
    }


def kernel_joins(kernels, executing, all_launches, node_table, roots, originals, clock, context):
    bounded(kernels, MAX_EVENTS, "BOUNDED_NUMERIC_KERNEL_LEDGER")
    plain, extended_count = [], 0
    for row in kernels:
        exact(row, (*base.KERNEL_KEYS, "execution_config"), "CLOSED_EXTENDED_KERNEL_ACTIVITY_SCHEMA")
        geometry = configuration(row["execution_config"], launch=False)
        launch = executing.get((row["context_id"], row["correlation_id"]))
        if launch is not None and launch["driver_cbid"] == 652:
            need(geometry == configuration(launch["launch_config"], launch=True),
                 "EXTENDED_ACTIVITY_GEOMETRY_MATCHES_CALLBACK_CONFIGURATION")
            extended_count += 1
        plain.append({key: row[key] for key in base.KERNEL_KEYS})
    # Only the new geometry metadata is stripped for the unchanged core join;
    # callback IDs, correlations, graph/source identities and times are preserved.
    result = base.kernel_joins(plain, executing, all_launches, node_table, roots, originals, clock, context)
    result["extended_kernel_geometry_matches"] = extended_count
    return result


def verify_numeric(record):
    context = integer(record["closing"]["context_id"], "ONE_POSITIVE_PRIMARY_CONTEXT_ID", 1, UINT32)
    seq = base.Sequences()
    stages, slots = base.stage_values(record["stages"], record["values"], record["lifecycle"], seq)
    ledger = base.lifecycle_ledger(record, stages, slots, seq)
    nodes, roots, originals, instances = base.graph_resources(record["graph_nodes"], record["graph_instantiations"], seq)
    launches, executing, capture, aliases = launch_index(record["launches"], instances, originals, context, seq)
    need(all(row["driver_exit_sequence"] < stages[80]["sequence"] for row in launches.values())
         and all(row["sequence"] < stages[80]["sequence"] for row in instances.values()),
         "NO_SUCCESSFUL_CUDA_ENQUEUE_AFTER_OBSERVED_DRIVER_SHUTDOWN")
    need(all(frame["exit_sequence"] < stages[80]["sequence"] for frame in record["creator_provenance"]["frames"]),
         "NO_CAPTURED_CREATOR_AFTER_DRIVER_SHUTDOWN")
    authority = base.creator_source_provenance(record, nodes, roots, instances, launches, seq, context)
    metrics = kernel_joins(record["kernels"], executing, launches, nodes, roots, originals, record["lifecycle"], context)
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
