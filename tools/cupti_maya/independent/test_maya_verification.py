"""Synthetic CPU-only Maya0 source/creator adversarial corpus. No GPU imports."""
import copy,hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent

def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
v=load(HERE/'maya_verification.py','maya0_independent_test')
prior=load(HERE/'_synthetic_mutations.py','prior_maya0_numeric_mutators_only')
synthetic=load(HERE/'_synthetic_maya.py','synthetic_maya_data')
def bundle():
 r=synthetic.fixture();e={'schema_version':'tulshe-cupti-control-expectations-v1',**{k:r[k]for k in('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest')},'binary_sha256':'e'*64,'gpu_uuid':r['hardware']['gpu_uuid'],'driver_version':13000}
 o={'schema_version':'tulshe-cupti-control-run-v1','mode':r['mode'],'binary_sha256':'e'*64,'receipt_sha256':v.sha(v.packed(r)),'exit_code':0,'timed_out':False,'signal':None,'output_fsync_confirmed':True,'exclusive_root_custody':True,'physical_device':0,'gpu_uuid_before':e['gpu_uuid'],'gpu_uuid_after':e['gpu_uuid']}
 x={'schema_version':'tulshe-indexed-maya-input-expectations-v1',**{k:r['request'][k]for k in('input_sha256','assets_sha256','poison_sha256','input_size_bytes','stock_source_adapter_sha256')}}
 return r,e,o,x
def verify(r,e=None,o=None,x=None):
 _,de,do,dx=bundle();e=e or de;o=o or do;x=x or dx;digest=v.sha(v.packed(r));o['receipt_sha256']=digest
 return v.verify_record(r,e,o,digest,x)
def reindex(r):
 n=v.numeric;union,_=n.interval_union((k['start_ns'],k['end_ns'])for k in r['kernels']);r['index'].update(kernel_union_ns=union,logical_launches=len(r['launches']))
 r['expected_kernel_executions']=r['observed_kernel_events']=len(r['kernels']);r['tail_flush']['kernel_events_after_normal']=len(r['kernels'])
 key=(r['model_attribution']['diagnostic_context_id'],r['model_attribution']['diagnostic_correlation_id'])
 diag=[k for k in r['kernels']if(k['context_id'],k['correlation_id'])==key];model=[k for k in r['kernels']if(k['context_id'],k['correlation_id'])!=key]
 mu,_=n.interval_union((k['start_ns'],k['end_ns'])for k in model);du,_=n.interval_union((k['start_ns'],k['end_ns'])for k in diag)
 r['model_attribution'].update(model_kernel_union_ns=mu,diagnostic_kernel_union_ns=du,overlap_ns=mu+du-union)
def scale_sequences(r):
 def walk(v):
  if type(v)is dict:
   for k,value in v.items():
    if k=='sequence'or k.endswith('_sequence'):v[k]=value*10
    else:walk(value)
  elif type(v)is list:
   for value in v:walk(value)
 walk(r)
class MayaSourceGPU0(unittest.TestCase):
 def test_synthetic_26_dynamic_kernels_has_no_model_or_cost_authority(self):
  r,e,o,x=bundle();before=copy.deepcopy(r);a=verify(r,e,o,x);self.assertEqual(r,before);self.assertEqual(a['numeric_ledger']['metrics']['kernel_events'],26);self.assertFalse(a['full_request_kernel_time_established']);self.assertFalse(a['model_request_qualified']);self.assertFalse(a['total_physical_gpu_work_established']);self.assertIsNone(a['actual_fiat_cost'])
 def test_raw_copy_type_zero_is_not_authority(self):
  r,*_=bundle();self.assertEqual(r['graph_nodes'][1]['raw_created_node_type'],0);self.assertEqual(r['graph_nodes'][1]['node_type'],1);self.assertTrue(verify(r)['passed'])
 def test_mixed_copy_roles_excluded_from_kernel_budget(self):
  a=verify(bundle()[0])['numeric_ledger'];self.assertEqual(a['source_creator_authority']['source_copy_nodes'],1);self.assertEqual(a['source_creator_authority']['source_kernel_nodes'],2);self.assertEqual(a['metrics']['graph_replay_calls'],4)
 def test_unassigned_extra_stays_null_without_becoming_missing_execution(self):
  r,*_=bundle();self.assertIsNone(r['graph_nodes'][-1]['node_type']);self.assertFalse(r['graph_nodes'][-1]['source_budget_admitted']);self.assertTrue(verify(r)['passed'])
 def test_no_magic_30_kernel_budget(self):self.assertEqual(verify(bundle()[0])['numeric_ledger']['metrics']['derived_kernel_executions'],26)
 def test_model_union_independently_handles_diagnostic_overlap(self):
  r,*_=bundle();w=r['kernels'][-1];r['kernels'][0].update(start_ns=w['start_ns']-1,end_ns=w['end_ns']+1);reindex(r);a=verify(r)['numeric_ledger'];self.assertGreater(a['model_attribution']['overlap_ns'],0);self.assertNotEqual(a['model_attribution']['model_kernel_union_ns'],a['metrics']['kernel_union_ns']-a['model_attribution']['diagnostic_kernel_union_ns'])
 def test_cross_thread_runtime_overlap_allowed(self):
  r,*_=bundle();a,b=r['launches'][:2];b.update(runtime_entry_sequence=6,driver_exit_sequence=9,runtime_exit_sequence=10,host_thread_id=a['host_thread_id']+1);self.assertTrue(verify(r)['passed'])
 def test_same_thread_runtime_overlap_refused(self):
  r,*_=bundle();r['launches'][1].update(runtime_entry_sequence=6,driver_exit_sequence=9,runtime_exit_sequence=10)
  with self.assertRaises(ValueError):verify(r)
 def test_graph_roles_can_share_grid_with_same_correlation(self):
  r,*_=bundle()
  for k in r['kernels']:
   if k['correlation_id']==2000:k['grid_id']=1
  self.assertTrue(verify(r)['passed'])
 def test_driver_only_captured_kernel_definition_supported_by_creator(self):
  r,*_=bundle();row=next(x for x in r['launches']if x['capture_active']);row.update(runtime_correlation_id=0,runtime_cbid=0,runtime_entry_sequence=0,runtime_exit_sequence=0);next(a for a in r['api_results']if a['operation']=='RUNTIME_STREAM_ID_ERROR')['calls']-=1;self.assertTrue(verify(r)['passed'])
 def test_600_second_model_bound_supported(self):
  r,*_=bundle();r['lifecycle']['monotonic_finish_ns']=r['lifecycle']['monotonic_start_ns']+600*10**9;self.assertTrue(verify(r)['passed'])
 def test_900_seconds_plus1_refused(self):
  r,*_=bundle();r['lifecycle']['monotonic_finish_ns']=r['lifecycle']['monotonic_start_ns']+900*10**9+1
  with self.assertRaises(ValueError):verify(r)
 def test_root_outcome_physical4_substitution_refused(self):
  r,e,o,x=bundle();o['physical_device']=4
  with self.assertRaises(ValueError):verify(r,e,o,x)
 def test_root_signal_refused(self):
  r,e,o,x=bundle();o['signal']=15
  with self.assertRaises(ValueError):verify(r,e,o,x)
 def test_external_input_cannot_be_self_selected(self):
  r,e,o,x=bundle();x['input_sha256']='f'*64
  with self.assertRaises(ValueError):verify(r,e,o,x)
 def test_reader_accepts_over_control4MiB_within_model1GiB(self):self.assertEqual(v.strict_json(b' '*(4*1024**2)+b'{}'),{})
 def test_private_reader_rejects_sparse_over1GiB_before_read(self):
  with tempfile.TemporaryDirectory()as root:
   p=Path(root)/'large.json';fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.ftruncate(fd,1024**3+1);os.close(fd)
   with self.assertRaises(ValueError):v.private_bytes(p)
 def test_duplicate_json_field_refused(self):
  with self.assertRaises(ValueError):v.strict_json(b'{"a":1,"a":2}')
 def test_unknown_executed_resource_refused_even_if_counts_match(self):
  r,*_=bundle();k=next(k for k in r['kernels']if k['graph_id']);k['graph_node_id']=203
  with self.assertRaises(ValueError):verify(r)
 def test_copy_resource_cannot_replace_kernel_activity(self):
  r,*_=bundle();k=next(k for k in r['kernels']if k['graph_id']);k['graph_node_id']=201
  with self.assertRaises(ValueError):verify(r)
 def test_extra_model_cleanup_kernel_dynamic_counted(self):
  r,*_=bundle();scale_sequences(r);row=copy.deepcopy(r['launches'][0]);row.update(correlation_id=3000,runtime_correlation_id=3000,driver_correlation_id=3000,runtime_entry_sequence=1231,driver_exit_sequence=1232,runtime_exit_sequence=1233);r['launches'].append(row);k=copy.deepcopy(r['kernels'][0]);k.update(correlation_id=3000,grid_id=301,start_ns=345,end_ns=347);r['kernels'].append(k);next(a for a in r['api_results']if a['operation']=='STREAM_ID_ERROR')['calls']+=1;next(a for a in r['api_results']if a['operation']=='RUNTIME_STREAM_ID_ERROR')['calls']+=1;r['runtime_api']['entry_callbacks']+=1;r['runtime_api']['exit_callbacks']+=1;reindex(r);self.assertEqual(verify(r)['numeric_ledger']['metrics']['kernel_events'],27)
 def no_graph(self,driver_only=False):
  r,*_=bundle();r['launches']=[x for x in r['launches']if x['kind']=='kernel'and not x['capture_active']];r['kernels']=[k for k in r['kernels']if k['graph_id']==0];r['graph_nodes']=[];r['graph_instantiations']=[];r['raw_resource_observations']=[];r['creator_provenance'].update(frame_count=0,binding_count=0,frames=[],probes=0);r['source_authority'].update(source_graphs=0,resource_nodes=0,probes=0)
  if driver_only:
   for row in r['launches']:row.update(runtime_correlation_id=0,runtime_cbid=0,runtime_entry_sequence=0,runtime_exit_sequence=0)
  nested=sum(bool(row['runtime_correlation_id'])for row in r['launches']);r['runtime_api'].update(entry_callbacks=nested,exit_callbacks=nested);r['api_results']=[a for a in r['api_results']if not a['operation'].startswith(('GRAPH_','CREATOR_'))and a['operation']!='RUNTIME_STREAM_ID_ERROR'];next(a for a in r['api_results']if a['operation']=='STREAM_ID_ERROR')['calls']=len(r['launches'])
  if nested:r['api_results'].append({'operation':'RUNTIME_STREAM_ID_ERROR','calls':nested,'failures':0,'last_status':0})
  reindex(r);return r
 def test_no_graph_supported_without_unused_graph_or_creator_APIs(self):self.assertEqual(verify(self.no_graph())['numeric_ledger']['graph_instantiations'],0)
 def test_all_driver_only_zero_runtime_supported(self):self.assertEqual(verify(self.no_graph(True))['numeric_ledger']['launch_aliases']['nested_runtime_enqueue_calls'],0)
 def test_historical_clone_identity_survives_unbound_destroying_callback(self):
  r,*_=bundle();r['raw_resource_observations'].append({'callback_id':14,'graph_id':0,'node_id':0,'original_node_id':0,'host_thread_id':r['launches'][0]['host_thread_id'],'sequence':109,'driver_origin_cbid':0,'driver_origin_correlation_id':0,'raw_node_type':None});self.assertTrue(verify(r)['passed'])
 def test_destroying_callback_never_supplies_type(self):
  r,*_=bundle();r['raw_resource_observations'].append({'callback_id':14,'graph_id':0,'node_id':0,'original_node_id':0,'host_thread_id':1,'sequence':109,'driver_origin_cbid':0,'driver_origin_correlation_id':0,'raw_node_type':0})
  with self.assertRaises(ValueError):verify(r)
 def test_supported_runtime_context_uid_metadata_fallback(self):
  r,*_=bundle();r['api_results'].append({'operation':'RUNTIME_CONTEXT_ID_ERROR','calls':1,'failures':0,'last_status':0});self.assertTrue(verify(r)['passed'])
 def test_excess_runtime_context_fallback_refused(self):
  r,*_=bundle();r['api_results'].append({'operation':'RUNTIME_CONTEXT_ID_ERROR','calls':999,'failures':0,'last_status':0})
  with self.assertRaises(ValueError):verify(r)
 def test_successful_enqueue_after_driver_shutdown_refused(self):
  r,*_=bundle();r['launches'][0].update(runtime_entry_sequence=143,driver_exit_sequence=144,runtime_exit_sequence=145)
  with self.assertRaises(ValueError):verify(r)
 def duplicated_copy_creator(self,correlation=501):
  r,*_=bundle();scale_sequences(r);f=copy.deepcopy(r['creator_provenance']['frames'][1]);f.update(correlation_id=correlation,node_id=103,enter_sequence=921,created_sequence=923,exit_sequence=924);r['creator_provenance']['frames'].append(f);r['creator_provenance']['frame_count']+=1;r['creator_provenance']['binding_count']+=1
  n=copy.deepcopy(r['graph_nodes'][1]);n.update(node_id=103,source_node_id=103,created_sequence=923);r['graph_nodes'].append(n);r['source_authority']['resource_nodes']+=1
  start={'callback_id':12,'graph_id':0,'node_id':0,'original_node_id':0,'host_thread_id':f['host_thread_id'],'sequence':922,'driver_origin_cbid':281,'driver_origin_correlation_id':correlation,'raw_node_type':0};created={**start,'callback_id':13,'graph_id':7,'node_id':103,'sequence':923};r['raw_resource_observations'].extend([start,created])
  for a in r['api_results']:
   if a['operation']in('GRAPH_ID_ERROR','GRAPH_NODE_ID_ERROR'):a['calls']+=1
   if a['operation']=='CREATOR_STREAM_ID_ERROR':a['calls']+=2
  return r
 def test_copy_copy_creator_correlation_reuse_refused_with_all_other_joins_valid(self):
  with self.assertRaisesRegex(ValueError,'UNIQUE_DRIVER_CORRELATION_ACROSS_ALL_CREATOR_FRAMES'):verify(self.duplicated_copy_creator())
 def test_copy_creator_collision_with_any_kernel_enqueue_refused(self):
  with self.assertRaises(ValueError):verify(self.duplicated_copy_creator(1000))
 def test_distinct_additional_captured_copy_creator_allowed(self):self.assertTrue(verify(self.duplicated_copy_creator(503))['passed'])
EXTRA={
 'device':lambda r:r['hardware'].__setitem__('physical_device',4),
 'index-launches':lambda r:r['index'].__setitem__('logical_launches',r['index']['logical_launches']+1),
 'runtime-unbalanced':lambda r:r['runtime_api'].__setitem__('entry_callbacks',r['runtime_api']['exit_callbacks']+1),
 'source-type-from-raw0':lambda r:r['graph_nodes'][1].__setitem__('node_type',0),
 'unassigned-type-granted':lambda r:r['graph_nodes'][-1].__setitem__('node_type',0),
 'unassigned-budget-granted':lambda r:r['graph_nodes'][-1].__setitem__('source_budget_admitted',True),
 'unassigned-source-granted':lambda r:r['graph_nodes'][-1].__setitem__('source_node_id',100),
 'source-authority-wrong':lambda r:r['graph_nodes'][0].__setitem__('type_authority','raw_callback'),
 'clone-authority-wrong':lambda r:r['graph_nodes'][3].__setitem__('type_authority','raw_callback'),
 'clone-copy-type-wrong':lambda r:r['graph_nodes'][4].__setitem__('node_type',0),
 'clone-source-root-wrong':lambda r:r['graph_nodes'][3].__setitem__('source_node_id',102),
 'clone-self-graph':lambda r:r['graph_nodes'][3].__setitem__('original_graph_id',8),
 'clone-created-after-replay':lambda r:r['graph_nodes'][3].update(created_sequence=300,cloned_sequence=301),
 'raw-starting-identity-used':lambda r:r['raw_resource_observations'][0].__setitem__('node_id',100),
 'raw-created-identity-wrong':lambda r:r['raw_resource_observations'][1].__setitem__('node_id',102),
 'raw-created-type-not-preserved':lambda r:r['raw_resource_observations'][1].__setitem__('raw_node_type',1),
 'raw-created-origin-cbid-wrong':lambda r:r['raw_resource_observations'][1].__setitem__('driver_origin_cbid',281),
 'raw-created-origin-corr-wrong':lambda r:r['raw_resource_observations'][1].__setitem__('driver_origin_correlation_id',999),
 'raw-sequence-duplicate':lambda r:r['raw_resource_observations'][0].__setitem__('sequence',3),
 'raw-observation-missing':lambda r:r['raw_resource_observations'].pop(1),
 'creator-missing':lambda r:r['creator_provenance']['frames'].pop(),
 'creator-open':lambda r:r['creator_provenance']['frames'][0].__setitem__('closed',0),
 'creator-failed':lambda r:r['creator_provenance']['frames'][0].__setitem__('status',1),
 'creator-not-captured':lambda r:r['creator_provenance']['frames'][0].__setitem__('capture_active',0),
 'creator-unknown306':lambda r:r['creator_provenance']['frames'][0].__setitem__('driver_cbid',306),
 'creator-copy-derived-kernel':lambda r:r['creator_provenance']['frames'][1].__setitem__('derived_node_type',0),
 'creator-wrong-context':lambda r:r['creator_provenance']['frames'][0].__setitem__('context_id',10),
 'creator-wrong-thread':lambda r:r['creator_provenance']['frames'][0].__setitem__('host_thread_id',99),
 'creator-wrong-stream':lambda r:r['creator_provenance']['frames'][0].__setitem__('stream_id',99),
 'creator-wrong-exit':lambda r:r['creator_provenance']['frames'][0].__setitem__('exit_sequence',95),
 'creator-created-before-enter':lambda r:r['creator_provenance']['frames'][0].__setitem__('enter_sequence',81),
 'creator-queries-fabricated':lambda r:r['creator_provenance']['frames'][0].__setitem__('query_checks',5),
 'creator-external-calibration-omitted':lambda r:r['creator_provenance'].__setitem__('requires_external_native_calibration',False),
 'creator-claims-driver-queries':lambda r:r['creator_provenance'].__setitem__('require_driver_queries',True),
 'source-index-incomplete':lambda r:r['source_authority'].__setitem__('complete',False),
 'source-index-budget-wrong':lambda r:r['source_authority'].__setitem__('resource_nodes',6),
 'source-graph-count-wrong':lambda r:r['source_authority'].__setitem__('source_graphs',2),
 'copy-scope-claimed-collected':lambda r:r.__setitem__('copy_activity_collected',True),
 'copy-union-inclusion-claimed':lambda r:r.__setitem__('copy_intervals_excluded_from_kernel_union',False),
 'whole-physical-authority-claimed':lambda r:r.__setitem__('total_physical_gpu_work_established',True),
 'node-policy-raw-authority':lambda r:r.__setitem__('node_type_policy','raw_callback_types'),
 'registration-before-python':lambda r:r['atexit_registration'].__setitem__('sequence',127),
 'registration-interposed':lambda r:r['atexit_registration'].__setitem__('ordinary_registration',False),
 'ref-release-wrong-order':lambda r:r['observer_references'][2].__setitem__('owner_id',1),
 'ref-owned-state-wrong':lambda r:r['closing'].__setitem__('observer_references_outstanding',1),
 'runtime-reference-state-modified':lambda r:r['closing'].__setitem__('runtime_owned_references_modified',True),
 'primary-reset-claimed':lambda r:r['closing'].__setitem__('primary_reset_attempted',True),
 'driver-shutdown-status-not4':lambda r:r['closing'].__setitem__('driver_probe_status',0),
 'old-finalsync-claim-added':lambda r:r['closing'].__setitem__('context_synchronized',True),
 'gpu4-hardware-substitution':lambda r:r['hardware'].__setitem__('physical_device',4),
 'creator-stream-count-wrong':lambda r:next(a for a in r['api_results']if a['operation']=='CREATOR_STREAM_ID_ERROR').__setitem__('calls',5),
 'resource-query-count-wrong':lambda r:next(a for a in r['api_results']if a['operation']=='GRAPH_NODE_ID_ERROR').__setitem__('calls',9),
 'graph-exec-helper-count-zero':lambda r:next(a for a in r['api_results']if a['operation']=='GRAPH_EXEC_ID_ERROR').__setitem__('calls',0),
 'copied-unknown-API':lambda r:r['api_results'].append({'operation':'DRIVER_TYPE_QUERY','calls':1,'failures':0,'last_status':0}),
}
def mutation(change):
 def test(self):
  r,*_=bundle();change(r)
  with self.assertRaises(ValueError):verify(r)
 return test
for name,change in {**prior.torch_tests.CASES,**prior.EXTRA,**EXTRA}.items():setattr(MayaSourceGPU0,'test_refuse_'+name.replace('-','_'),mutation(change))
if __name__=='__main__':unittest.main()
