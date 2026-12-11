"""Synthetic model/input mutations only; no runtime fixtures."""
import importlib.util
from pathlib import Path
p=Path(__file__).resolve().parents[2]/'cupti_request/independent/_synthetic_mutations.py'
s=importlib.util.spec_from_file_location('public_request_numeric_mutations',p);torch_tests=importlib.util.module_from_spec(s);s.loader.exec_module(torch_tests)
EXTRA={
 'host-thread-zero':lambda r:r['launches'][0].__setitem__('host_thread_id',0),
 'host-thread-bool':lambda r:r['launches'][0].__setitem__('host_thread_id',True),
 'pid-not-private-init':lambda r:r.__setitem__('process_id',2),
 'missing-tsync':lambda r:r['process_scope'].__setitem__('tsync_applied',False),
 'fork-allowed':lambda r:r['process_scope'].__setitem__('separate_processes_forbidden',False),
 'exec-allowed':lambda r:r['process_scope'].__setitem__('exec_forbidden',False),
 'wrong-seccomp':lambda r:r['process_scope'].__setitem__('seccomp_mode',0),
 'scope-applied-after-capture':lambda r:r['process_scope'].__setitem__('applied_monotonic_ns',r['lifecycle']['monotonic_start_ns']+1),
 'namespace-inode-bool':lambda r:r['process_scope'].__setitem__('pid_namespace_inode',True),
 'unsealed-input':lambda r:r['request'].__setitem__('input_sealed_before_cuda',False),
 'envelope-added-field':lambda r:r['request']['envelope_fields'].append('user'),
 'input-sha-wrong':lambda r:r['request'].__setitem__('input_sha256','f'*64),
 'assets-sha-wrong':lambda r:r['request'].__setitem__('assets_sha256','f'*64),
 'poison-sha-wrong':lambda r:r['request'].__setitem__('poison_sha256','f'*64),
 'adapter-sha-wrong':lambda r:r['request'].__setitem__('stock_source_adapter_sha256','f'*64),
 'model-union-wrong':lambda r:r['model_attribution'].__setitem__('model_kernel_union_ns',59),
 'diagnostic-union-wrong':lambda r:r['model_attribution'].__setitem__('diagnostic_kernel_union_ns',3),
 'overlap-wrong':lambda r:r['model_attribution'].__setitem__('overlap_ns',1),
 'diagnostic-id-wrong':lambda r:r['model_attribution'].__setitem__('diagnostic_correlation_id',1000),
 'known-model-count-claimed':lambda r:r['model_attribution'].__setitem__('known_model_additions_assumed',True),
 'whole-child-scope-claimed':lambda r:r['model_attribution'].__setitem__('whole_process_gpu_child_scope_qualified',True),
}
