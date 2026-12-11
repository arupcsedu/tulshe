"""Synthetic API receipts only: no target libraries, GPU or Docker calls."""
import copy,hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('mixed_full_tests',HERE/'mixed_verification.py');v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
def bundle():
 fixture_spec=importlib.util.spec_from_file_location('synthetic_mixed',HERE/'_synthetic_mixed.py');fixture=importlib.util.module_from_spec(fixture_spec);fixture_spec.loader.exec_module(fixture);r=fixture.receipt()
 e={'schema_version':'tulshe-cupti-control-expectations-v1',**{k:r[k]for k in('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest')},'binary_sha256':'e'*64,'gpu_uuid':r['hardware']['gpu_uuid'],'driver_version':13000}
 o={'schema_version':'tulshe-cupti-control-run-v1','mode':'mixed_source_graph_gpu0','binary_sha256':'e'*64,'receipt_sha256':v.sha(v.packed(r)),'exit_code':0,'timed_out':False,'signal':None,'output_fsync_confirmed':True,'exclusive_root_custody':True,'physical_device':0,'gpu_uuid_before':e['gpu_uuid'],'gpu_uuid_after':e['gpu_uuid']}
 return r,e,o
def verify(r,e=None,o=None):
 _,de,do=bundle();e=e or de;o=o or do;digest=v.sha(v.packed(r));o['receipt_sha256']=digest;return v.verify_record(r,e,o,digest)
def field(parent,key,value):return lambda r:r[parent].__setitem__(key,value)
def row(parent,key,value,index=0):return lambda r:r[parent][index].__setitem__(key,value)
class MixedVerifier(unittest.TestCase):
 def test_fake_receipt_exact_kernel_only_union_and_separate_copy_union(self):
  r,e,o=bundle();before=copy.deepcopy(r);x=verify(r,e,o);self.assertEqual(r,before);self.assertTrue(x['passed']);self.assertEqual(x['numeric_ledger']['kernel_union_ns'],16)
  self.assertEqual(x['numeric_ledger']['memcpy_union_ns_separate'],16);self.assertFalse(x['full_request_kernel_time_established']);self.assertFalse(x['model_request_qualified']);self.assertIsNone(x['actual_fiat_cost'])
 def test_failed_root_outcome_always_refuses_even_valid_numeric_receipt(self):
  for key,value in [('exit_code',73),('timed_out',True),('signal',15),('output_fsync_confirmed',False),('exclusive_root_custody',False)]:
   r,e,o=bundle();o[key]=value
   with self.subTest(key=key),self.assertRaises(ValueError):verify(r,e,o)
 def test_device4_receipts_and_root_outcomes_never_qualify_device0(self):
  for fieldname,value in(('physical_device',4),('physical_device',False),('mode','mixed_source_graph')):
   r,e,o=bundle();o[fieldname]=value
   with self.subTest(kind='root',field=fieldname,value=value),self.assertRaises(ValueError):verify(r,e,o)
  for fieldname,value in(('mode','mixed_source_graph'),('schema_version','tulshe-cupti-source-typed-graph-control-v3')):
   r,e,o=bundle();r[fieldname]=value
   with self.subTest(kind='receipt',field=fieldname),self.assertRaises(ValueError):verify(r,e,o)
  r,e,o=bundle();r['hardware']['physical_device']=4
  with self.assertRaises(ValueError):verify(r,e,o)
 def test_closed_physical0_root_outcome_requires_exact_fields(self):
  r,e,o=bundle();o['extra']=True
  with self.assertRaises(ValueError):verify(r,e,o)
  r,e,o=bundle();del o['exclusive_root_custody']
  with self.assertRaises(ValueError):verify(r,e,o)
 def test_external_source_binary_sdk_pins_required(self):
  for key in('source_sha256','binary_sha256','sdk_verified_sha256'):
   r,e,o=bundle();e[key]='f'*64
   with self.subTest(key=key),self.assertRaises(ValueError):verify(r,e,o)
 def test_json_duplicate_and_nonfinite_rejected(self):
  for raw in(b'{"x":1,"x":2}',b'{"x":NaN}',b'not json'):
   with self.subTest(raw=raw),self.assertRaises(ValueError):v.strict_json(raw)
 def test_private_cli_exact_output_and_no_overwrite(self):
  with tempfile.TemporaryDirectory()as d:
   parent=Path(d);r,e,o=bundle();args=[]
   for name,data in [('receipt',r),('expected',e),('root-run',o)]:
    p=parent/(name+'.json');p.write_bytes(v.packed(data));p.chmod(0o600);args.extend(['--'+name,str(p),'--'+name+'-sha256',v.sha(p.read_bytes())])
   out=parent/'verified.json';v.main([*args,'--output',str(out)]);self.assertEqual(out.stat().st_mode&0o777,0o600);self.assertTrue(json.loads(out.read_bytes())['passed'])
   with self.assertRaises((ValueError,FileExistsError)):v.main([*args,'--output',str(out)])
   (parent/'receipt.json').chmod(0o644)
   with self.assertRaises(ValueError):v.private_bytes(parent/'receipt.json')
 def test_copy_duration_does_not_change_kernel_union(self):
  r,*_=bundle();r['copy_activities'][2]['end_ns']=r['copy_activities'][2]['start_ns']+4;x=verify(r);self.assertEqual(x['numeric_ledger']['kernel_union_ns'],16);self.assertEqual(x['numeric_ledger']['memcpy_union_ns_separate'],18)
 def test_original_resources_without_sdk_clone_callbacks(self):
  r,*_=bundle();r['graph_nodes']=r['graph_nodes'][:3]
  for k in r['kernels']:k['graph_id']=7;k['graph_node_id']={200:100,202:102}[k['graph_node_id']]
  for c in r['copy_activities']:
   if c['graph_id']:c['graph_id']=7;c['graph_node_id']=101
  r['raw_resource_observations']=[x for x in r['raw_resource_observations']if x['graph_id']==7]
  r['driver_node_type_queries']=[x for x in r['driver_node_type_queries']if x['graph_id']==7]
  for snap in r['pre_replay_type_snapshots']:snap.update(node_count=3,queried_nodes=3,clone_derived_nodes=0,unassigned_nodes=0)
  r['api_results']=[x for x in r['api_results']if x['operation']!='GRAPH_ORIGINAL_NODE_ID_ERROR']
  for x in r['api_results']:
   if x['operation']=='GRAPH_ID_ERROR':x['calls']=4
   if x['operation']=='GRAPH_NODE_ID_ERROR':x['calls']=3
   if x['operation']=='DRIVER_TYPE_NODE_ID_ERROR':x['calls']=15
   if x['operation']=='TIMESTAMP_ERROR':x['calls']=29
  self.assertTrue(verify(r)['passed'])
 def test_used_kernel_a_clone_must_precede_replay(self):
  r,*_=bundle();r['graph_nodes'][3].update(created_sequence=1000,cloned_sequence=1001)
  with self.assertRaises(ValueError):verify(r)
 def test_used_copy_clone_must_precede_replay(self):
  r,*_=bundle();r['graph_nodes'][4].update(created_sequence=1000,cloned_sequence=1001)
  with self.assertRaises(ValueError):verify(r)
 def test_used_kernel_b_clone_must_precede_replay(self):
  r,*_=bundle();r['graph_nodes'][5].update(created_sequence=1000,cloned_sequence=1001)
  with self.assertRaises(ValueError):verify(r)
 def test_clone_refinement_cannot_claim_same_original_graph(self):
  r,*_=bundle()
  for n in r['graph_nodes'][3:6]:n['graph_id']=7
  for k in r['kernels']:k['graph_id']=7
  for c in r['copy_activities']:
   if c['graph_id']:c['graph_id']=7
  with self.assertRaises(ValueError):verify(r)
 def test_historical_clone_copy_remains_typed_after_host_handle_destroy(self):
  r,*_=bundle();self.assertLess(r['graph_nodes'][4]['destroyed_sequence'],r['graph_instantiations'][0]['sequence']);x=verify(r)
  self.assertEqual(x['numeric_ledger']['graph_dto_d_copies'],4);self.assertGreaterEqual(x['numeric_ledger']['type_provenance']['historical_clones_with_destroyed_host_handles'],1);self.assertFalse(x['total_physical_gpu_work_established'])
 def test_unassigned_raw_types_never_supply_execution_budget(self):
  r,*_=bundle();r['graph_nodes'][6]['raw_created_node_type']=9
  for o in r['raw_resource_observations']:
   if o['callback_id']==13 and o['node_id']==203:o['raw_node_type']=9
  x=verify(r);self.assertEqual(x['numeric_ledger']['kernel_events'],8);self.assertEqual(x['numeric_ledger']['type_provenance']['unassigned_untyped_resources'],2)
CASES={
 'unknown-top':lambda r:r.__setitem__('unknown',1),'runtime-used':lambda r:r.__setitem__('runtime_or_python_used',True),
 'sdk13':field('sdk','cupti_package','13.0'),'sdk-bool':field('sdk','loaded_api_version',True),
 'wrong-gpu':field('hardware','physical_device',4),'uuid-drift':field('hardware','gpu_uuid','GPU-ffffffff-ffff-ffff-ffff-ffffffffffff'),
 'logical-bool':field('hardware','logical_device',False),'missing-device':field('hardware','device_observed',False),
 'pid-zero':lambda r:r.__setitem__('process_id',0),'no-live-sync':field('lifecycle','live_sync_confirmed',False),
 'cancelled':field('lifecycle','cancelled',True),'write-error':field('lifecycle','write_error',True),'no-final-flush':field('lifecycle','final_flush_confirmed',False),
 'no-exclusive-subscriber':field('lifecycle','subscriber_exclusive',False),'late-start':field('lifecycle','collector_start_ns',120),
 'mono-over180':lambda r:r['lifecycle'].__setitem__('monotonic_finish_ns',r['lifecycle']['monotonic_start_ns']+180*10**9+1),
 'legacy-shutdown-field':field('lifecycle','driver_shutdown_observed',True),'unknown-context':field('context_lifecycle','context_id',0),
 'second-context':field('context_lifecycle','contexts_created',2),'not-destroyed':field('context_lifecycle','contexts_destroyed',0),'no-postguard':field('context_lifecycle','post_close_launch_guard',False),
 'parser-error':lambda r:r.__setitem__('parser_errors',1),'unknown-activity':lambda r:r.__setitem__('unknown_activity_kinds',1),
 'late-enqueue':lambda r:r.__setitem__('late_launches',1),'invalid-record':lambda r:r.__setitem__('invalid_records',1),
 'errors':lambda r:r['errors'].append('FAILED'),'model-promotion':lambda r:r.__setitem__('model_request_qualified',True),
 'request-promotion':lambda r:r.__setitem__('full_request_kernel_time_established',True),'incomplete':lambda r:r.__setitem__('supported_control_kernel_trace_complete',False),
 'no-capture-start':field('lifecycle','collector_started_before_cuda',False),'bad-clock':field('lifecycle','clock','host'),
 'pool-denied':field('buffers','denied',1),'pool-outstanding':field('buffers','outstanding',1),'pool-size':field('buffers','buffer_bytes',1),
 'positive-drop-erased':row('drop_reads','value',1),'failed-drop-read':row('drop_reads','status',1),'drop-read-ordinal':row('drop_reads','ordinal',1),
 'missing-buffer':lambda r:r['buffer_completions'].clear(),'no-terminal-drop':lambda r:r['final_drop_read_ordinals'].pop(),
 'reused-drop-read':lambda r:r['final_drop_read_ordinals'].__setitem__(1,1),'oversize-buffer':row('buffer_completions','valid_bytes',4194305),
 'unknown-api':row('api_results','operation','UNREVIEWED'),'api-failure':row('api_results','failures',1),'api-status':row('api_results','last_status',1),
 'api-bool':row('api_results','calls',True),'api-duplicate':lambda r:r['api_results'].append(copy.deepcopy(r['api_results'][0])),
 'api-missing':lambda r:r['api_results'].pop(),'api-order':lambda r:r['api_results'].reverse(),
 'role-overlap':field('control_graph','memcpy_node_id',100),'wrong-kernel-budget':field('control_graph','kernel_nodes',3),
 'wrong-copy-budget':field('control_graph','memcpy_nodes',2),'wrong-node-count':field('control_graph','source_node_count',4),
 'wrong-replays':field('control_graph','replays',5),'no-autofree':field('control_graph','flags',0),'wrong-a':field('readbacks','a',3),
 'wrong-b':field('readbacks','b',4),'stale-readback-time':field('readbacks','timestamp_ns',140),
 'readback-before-enqueue':field('readbacks','sequence',15),'reused-marker-sequence':field('readbacks','sequence',20),
 'missing-source-copy':lambda r:r['graph_nodes'].pop(1),'wrong-copy-type':row('graph_nodes','node_type',0,1),
 'unsupported-node-type':row('graph_nodes','node_type',2),'zero-created':row('graph_nodes','created_sequence',0),
 'zero-node-id':row('graph_nodes','node_id',0),'duplicate-node-id':row('graph_nodes','node_id',100,1),
 'clone-type-mismatch':row('graph_nodes','node_type',1,3),'clone-missing-created':row('graph_nodes','created_sequence',0,3),
 'clone-before-created':row('graph_nodes','cloned_sequence',11,3),'missing-clone-origin':row('graph_nodes','original_node_id',999,3),
 'clone-chain':row('graph_nodes','original_node_id',200,4),'clone-original-too-late':row('graph_nodes','created_sequence',18),
 'unregistered-executable':row('graph_instantiations','graph_exec_id',21),'zero-executable':field('control_graph','graph_exec_id',0),
 'instantiation-flags0':row('graph_instantiations','flags',0),'instantiation-failed':row('graph_instantiations','result',1),
 'instantiation-budget3':row('graph_instantiations','expected_nodes',3),'reused-instantiation':lambda r:r['graph_instantiations'].append(copy.deepcopy(r['graph_instantiations'][0])),
 'wrong-launch-count':lambda r:r['launches'].pop(),'definition-executing':row('launches','capture_active',False),
 'graph-captured':row('launches','capture_active',True,2),'launch-failed':row('launches','result',1),
 'runtime-alias':row('launches','runtime_correlation_id',100),'driver-corr-drift':row('launches','driver_correlation_id',999),
 'launch-unknown-cbid':row('launches','driver_cbid',999),'graph-unknown-cbid':row('launches','driver_cbid',307,2),
 'graph-exec-drift':row('launches','graph_exec_id',21,2),'graph-budget3':row('launches','expected_nodes',3,2),
 'cross-host-stream':row('launches','stream_id',2,2),'correlation-alias':row('launches','correlation_id',100,2),
 'copy-api-kind':row('copy_calls','copy_kind',8),'copy-api-cbid':row('copy_calls','cbid',278),
 'copy-api-size':row('copy_calls','bytes',8),'copy-api-failed':row('copy_calls','result',1),
 'copy-api-missing-capture':row('copy_calls','capture_active',False,2),'copy-api-duplicate-corr':row('copy_calls','correlation_id',11,1),
 'copy-api-order':row('copy_calls','sequence',4,2),'copy-api-context':row('copy_calls','context_id',10),
 'missing-kernel':lambda r:r['kernels'].pop(),'extra-kernel':lambda r:r['kernels'].append(copy.deepcopy(r['kernels'][0])),
 'kernel-unjoined-corr':row('kernels','correlation_id',999),'kernel-device1':row('kernels','device_id',1),
 'kernel-copy-role':row('kernels','graph_node_id',201),'kernel-unjoined-node':row('kernels','graph_node_id',999),
 'kernel-zero-grid':row('kernels','grid_id',0),'kernel-zero-start':row('kernels','start_ns',0),
 'kernel-after-readback':row('kernels','end_ns',525),'duplicate-replay-role':lambda r:r['kernels'].__setitem__(1,copy.deepcopy(r['kernels'][0])),
 'copy-before-a':row('copy_activities','start_ns',142,2),'copy-overlaps-b':row('copy_activities','end_ns',252,2),
 'missing-copy':lambda r:r['copy_activities'].pop(),'extra-copy':lambda r:r['copy_activities'].append(copy.deepcopy(r['copy_activities'][0])),
 'copy-batched':row('copy_activities','copy_count',2),'copy-byte-drift':row('copy_activities','bytes',8),
 'copy-wrong-device':row('copy_activities','device_id',1),'copy-runtime-alias':row('copy_activities','runtime_correlation_id',11),
 'copy-host-direction':row('copy_activities','src_kind',3),'copy-graph-direction':row('copy_activities','copy_kind',1,2),
 'copy-role-kernel':row('copy_activities','graph_node_id',200,2),'copy-unjoined-corr':row('copy_activities','correlation_id',999,2),
 'copy-unjoined-stream':row('copy_activities','stream_id',2),'copy-context-drift':row('copy_activities','context_id',10),
 'copy-flags-unsupported':row('copy_activities','flags',128),'copy-readback-too-early':row('copy_activities','start_ns',190,6),
 'init-after-kernel':row('copy_activities','end_ns',245),'copy-time-as-kernel':field('index','kernel_union_ns',32),
 'index-incomplete':field('index','qualified',False),'index-probes0':field('index','probes',0),
 'index-logical-budget':field('index','logical_launches',4),'kernel-budget-bool':lambda r:r.__setitem__('expected_kernel_executions',True),
 'copy-record-old':lambda r:r.__setitem__('memory_record_version',5),'copy-budget-bool':lambda r:r.__setitem__('observed_copy_events',True),
 'copy-included-flag':lambda r:r.__setitem__('copy_intervals_excluded_from_kernel_union',False),
}
def frame(key,value,index=0):return lambda r:r['creator_provenance']['frames'][index].__setitem__(key,value)
CASES.update({
 'raw-callback-authority':lambda r:r.__setitem__('node_type_policy','resource_callback'),
 'main-thread-bool':lambda r:r.__setitem__('type_query_main_thread_id',True),
 'untrusted-node-authority':row('graph_nodes','type_authority','raw_callback'),
 'clone-wrong-authority':row('graph_nodes','type_authority','driver_api_exit',3),
 'wrong-type-source':row('graph_nodes','type_source_node_id',101),
 'wrong-query-reference':row('graph_nodes','type_query_sequence',999),
 'stale-query-reference':row('graph_nodes','type_query_sequence',34),
 'raw-created-bool':row('graph_nodes','raw_created_node_type',False),
 'missing-raw-event':lambda r:r['raw_resource_observations'].pop(1),
 'raw-unknown-cbid':row('raw_resource_observations','callback_id',999),
 'raw-created-unbound':row('raw_resource_observations','identity_bound',False,1),
 'raw-created-node-drift':row('raw_resource_observations','node_id',999,1),
 'raw-created-type-mismatch':row('raw_resource_observations','raw_node_type',1,1),
 'raw-clone-origin-drift':row('raw_resource_observations','original_node_id',101,8),
 'raw-start-after-create':row('raw_resource_observations','sequence',10),
 'raw-destruction-type-authority':row('raw_resource_observations','raw_node_type',0,-1),
 'raw-destruction-graph-drift':row('raw_resource_observations','graph_id',999,-1),
 'raw-destruction-metadata-omitted':row('graph_nodes','destroyed_sequence',0),
 'missing-query':lambda r:r['driver_node_type_queries'].pop(),
 'query-failed':row('driver_node_type_queries','status',1),
 'query-type-disagrees':row('driver_node_type_queries','queried_type',1),
 'query-unsupported-type':row('driver_node_type_queries','queried_type',9),
 'query-handle-unmatched':row('driver_node_type_queries','handle_matched',False),
 'query-wrong-cbid':row('driver_node_type_queries','driver_cbid',307),
 'query-wrong-thread':row('driver_node_type_queries','host_thread_id',999),
 'query-clone-direct-authority':row('driver_node_type_queries','node_id',200),
 'query-wrong-node':row('driver_node_type_queries','node_id',999),
 'query-false-ordinal':row('driver_node_type_queries','snapshot_ordinal',True),
 'query-unbound-ordinal':row('driver_node_type_queries','snapshot_ordinal',5),
 'query-duplicate-slot':row('driver_node_type_queries','snapshot_ordinal',0,3),
 'query-before-created':row('driver_node_type_queries','sequence',8),
 'query-after-snapshot':row('driver_node_type_queries','sequence',53,3),
 'query-clock-after-snapshot':row('driver_node_type_queries','timestamp_ns',240,3),
 'query-zero-timestamp':row('driver_node_type_queries','timestamp_ns',0),
 'snapshot-missing':lambda r:r['pre_replay_type_snapshots'].pop(),
 'snapshot-incomplete':row('pre_replay_type_snapshots','complete',False),
 'snapshot-wrong-ordinal':row('pre_replay_type_snapshots','ordinal',2),
 'snapshot-missing-node':row('pre_replay_type_snapshots','node_count',7),
 'snapshot-wrong-query-budget':row('pre_replay_type_snapshots','queried_nodes',4),
 'snapshot-wrong-clone-budget':row('pre_replay_type_snapshots','clone_derived_nodes',2),
 'snapshot-after-enqueue':row('pre_replay_type_snapshots','end_sequence',54),
 'snapshot-after-gpu-start':row('pre_replay_type_snapshots','end_timestamp_ns',242),
 'snapshot-query-window-excludes-query':row('pre_replay_type_snapshots','begin_timestamp_ns',181),
 'creator-missing':lambda r:r['creator_provenance']['frames'].pop(),
 'creator-incomplete':field('creator_provenance','complete',False),
 'creator-error':field('creator_provenance','error','FAILED'),
 'creator-policy':field('creator_provenance','policy','raw_callback'),
 'creator-query-optional':field('creator_provenance','require_driver_queries',False),
 'creator-frame-count':field('creator_provenance','frame_count',2),
 'creator-binding-count':field('creator_provenance','binding_count',2),
 'creator-failed':frame('status',1),'creator-open-frame':frame('closed',0),
 'creator-not-captured':frame('capture_active',0),'creator-capture-bool':frame('capture_active',True),
 'creator-wrong-thread':frame('host_thread_id',999),'creator-wrong-context':frame('context_id',10),
 'creator-wrong-stream':frame('stream_id',2),'creator-wrong-correlation':frame('correlation_id',999),
 'creator-unsupported-cbid':frame('driver_cbid',509),'creator-copy-as-kernel':frame('derived_node_type',0,1),
 'creator-enter-after-created':frame('enter_sequence',10),'creator-exit-not-host-exit':frame('exit_sequence',11),
 'creator-created-not-resource':frame('created_sequence',8),'creator-wrong-node':frame('node_id',999),
 'creator-raw-type-drift':frame('raw_callback_node_type',1),'creator-query-count-drift':frame('query_checks',4),
 'creator-query-not-last':frame('last_query_sequence',34),'creator-missing-query-check':frame('query_checks',0),
})
CASES.update({
 'physical-work-promotion':lambda r:r.__setitem__('total_physical_gpu_work_established',True),
 'broader-scope-promotion':lambda r:r.__setitem__('scope','all_physical_gpu_work'),
 'unassigned-kernel-activity':row('kernels','graph_node_id',203),
 'unassigned-copy-activity':row('copy_activities','graph_node_id',203,2),
 'unassigned-budget-true':row('graph_nodes','source_budget_admitted',True,6),
 'unassigned-raw-as-effective-type':row('graph_nodes','node_type',0,6),
 'unassigned-forged-type-authority':row('graph_nodes','type_authority','enumerated_source_driver_api_exit',6),
 'unassigned-type-source':row('graph_nodes','type_source_node_id',203,6),
 'unassigned-query-reference':row('graph_nodes','type_query_sequence',71,6),
 'source-budget-omitted':row('graph_nodes','source_budget_admitted',False),
 'clone-budget-omitted':row('graph_nodes','source_budget_admitted',False,3),
 'source-budget-int':row('graph_nodes','source_budget_admitted',1),
 'starting-identity-bound':row('raw_resource_observations','identity_bound',True),
 'starting-node-bound':row('raw_resource_observations','node_id',100),
 'starting-graph-bound':row('raw_resource_observations','graph_id',7),
 'snapshot-unassigned-count':row('pre_replay_type_snapshots','unassigned_nodes',0),
 'snapshot-queries-extras':row('pre_replay_type_snapshots','queried_nodes',5),
})
def mutation(change):
 def test(self):
  r,*_=bundle();change(r)
  with self.assertRaises(ValueError):verify(r)
 return test
for name,change in CASES.items():setattr(MixedVerifier,'test_refuse_'+name.replace('-','_'),mutation(change))
if __name__=='__main__':unittest.main()
