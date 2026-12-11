"""V4 fake API corpus only; no target runtime, model or GPU import."""
import copy,hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
v=load(HERE/'torch_shutdown_verification.py','v4_independent_test')
old=load(HERE/'_synthetic_mutations.py','synthetic_negative_mutators')
synthetic=load(HERE/'_synthetic_torch_shutdown.py','synthetic_torch_record')
FIXTURE_SHA='0bac49686a41c773301cb5ffc8404bf7da26f9d14db75f3e80d3dcd57310ca1b'
def bundle():
 r=synthetic.record()
 e={'schema_version':'tulshe-cupti-control-expectations-v1',**{k:r[k]for k in ('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest')},'binary_sha256':'e'*64,'gpu_uuid':r['hardware']['gpu_uuid'],'driver_version':13000}
 o={'schema_version':'tulshe-cupti-control-run-v1','mode':'torch_atexit_probe','binary_sha256':'e'*64,'receipt_sha256':v.sha(v.packed(r)),'exit_code':0,'timed_out':False,'signal':None,'output_fsync_confirmed':True,'exclusive_root_custody':True,'physical_device':4,'gpu_uuid_before':e['gpu_uuid'],'gpu_uuid_after':e['gpu_uuid']}
 parser=load(HERE.parent/'fixtures/fixture_verification.py','synthetic_known_workload_contract')
 fixture={'schema_version':'tiny-torch-workload-v1','fixture_source_sha256':FIXTURE_SHA,'torch_version':'2.8.0+cu128','cuda_runtime_version_text':'12.8','observed_device_class':'A100',**parser.NUMERIC,'synchronized':True,'python_workload_completed':True,'wall_start_ns':r['lifecycle']['monotonic_start_ns']+1,'wall_finish_ns':r['lifecycle']['monotonic_finish_ns']-1,'errors':[],'full_request_kernel_time_established':False,'whole_process_qualified':False}
 return r,e,o,fixture
def verify(r,e=None,o=None,f=None):
 _,de,do,df=bundle();e=e or de;o=o or do;f=f or df;digest=v.sha(v.packed(r));o['receipt_sha256']=digest;return v.verify_record(r,e,o,digest,f,FIXTURE_SHA)
def shift_sequences(r,pivot,amount):
 for row in r['stages']+r['values']+r['observer_references']+[r['atexit_registration']]+r['graph_instantiations']:
  if row['sequence']>=pivot:row['sequence']+=amount
 for row in r['launches']:
  for key in ('runtime_entry_sequence','runtime_exit_sequence','driver_exit_sequence'):
   if row[key]>=pivot:row[key]+=amount
 for row in r['graph_nodes']:
  for key in ('created_sequence','cloned_sequence'):
   if row[key]>=pivot:row[key]+=amount
def extra_driver(r,sequence,start,end):
 launch=copy.deepcopy(r['launches'][-1]);launch.update(correlation_id=88888,driver_correlation_id=88888,driver_exit_sequence=sequence,stream_id=7)
 kernel=copy.deepcopy(r['kernels'][-1]);kernel.update(correlation_id=88888,stream_id=7,grid_id=22222,start_ns=start,end_ns=end)
 r['launches'].append(launch);r['kernels'].append(kernel);r['expected_kernel_executions']=r['observed_kernel_events']=len(r['kernels']);r['index'].update(logical_launches=len(r['launches']),kernel_union_ns=v.numeric.interval_union([(k['start_ns'],k['end_ns'])for k in r['kernels']])[0],probes=220);r['tail_flush']['kernel_events_after_normal']=len(r['kernels']);next(x for x in r['api_results']if x['operation']=='STREAM_ID_ERROR')['calls']=len(r['launches'])
class V4Verifier(unittest.TestCase):
 def test_positive_v4_keeps_all_model_and_cost_authority_false(self):
  r,e,o,f=bundle();before=copy.deepcopy(r);x=verify(r,e,o,f);self.assertEqual(r,before);self.assertTrue(x['passed']);self.assertFalse(x['full_request_kernel_time_established']);self.assertFalse(x['model_request_qualified']);self.assertIsNone(x['actual_fiat_cost'])
  self.assertEqual(x['numeric_ledger']['observer_reference_ledger']['observer_references_outstanding'],0)
 def test_extra_startup_kernel_is_fully_indexed_not_magic30(self):
  r,*_=bundle();shift_sequences(r,3,10);extra_driver(r,4,125,127);x=verify(r);self.assertEqual(x['numeric_ledger']['metrics']['kernel_events'],31)
 def test_earlier_async_cleanup_may_overlap_atexit_kernel_clock(self):
  r,*_=bundle();shift_sequences(r,100,3);extra_driver(r,100,370,382);x=verify(r);self.assertEqual(x['numeric_ledger']['metrics']['kernel_events'],31)
  self.assertEqual(x['numeric_ledger']['known_workload_witnesses']['post_readback_python_teardown_kernel_records'],1)
 def test_external_signal_exit_and_durability_override_valid_json(self):
  for key,value in [('exit_code',73),('signal',15),('timed_out',True),('output_fsync_confirmed',False),('exclusive_root_custody',False)]:
   r,e,o,f=bundle();o[key]=value
   with self.subTest(key=key),self.assertRaises(ValueError):verify(r,e,o,f)
 def test_stale_fixture_span_is_not_another_run(self):
  r,e,o,f=bundle();f['wall_finish_ns']=r['lifecycle']['monotonic_finish_ns']+1
  with self.assertRaises(ValueError):verify(r,e,o,f)
 def test_source_expectation_pin_cannot_be_self_selected(self):
  r,e,o,f=bundle();e['source_sha256']='f'*64
  with self.assertRaises(ValueError):verify(r,e,o,f)
 def test_private_cli_uses_new_schema_and_cannot_overwrite(self):
  with tempfile.TemporaryDirectory()as d:
   parent=Path(d);r,e,o,f=bundle();args=[]
   for name,value in (('receipt',r),('expected',e),('root-run',o),('fixture',f)):
    p=parent/(name+'.json');p.write_bytes(v.packed(value));p.chmod(0o600);args.extend(['--'+name,str(p),'--'+name+'-sha256',v.sha(p.read_bytes())])
   out=parent/'verified.json';args.extend(['--fixture-source-sha256',FIXTURE_SHA,'--output',str(out)]);v.main(args)
   self.assertEqual(json.loads(out.read_text())['schema_version'],'independent-indexed-torch-shutdown-verification-v1');self.assertEqual(out.stat().st_mode&0o777,0o600)
   with self.assertRaises((ValueError,FileExistsError)):v.main(args)
EXTRA={
 'wrong-v4-schema':lambda r:r.__setitem__('schema_version','tulshe-cupti-indexed-request-v1'),
 'old-final-sync-clock':lambda r:r['lifecycle'].__setitem__('final_sync_ns',r['lifecycle']['driver_shutdown_ns']),
 'no-driver-shutdown':lambda r:r['lifecycle'].__setitem__('driver_shutdown_observed',False),
 'old-inactive-claim':lambda r:r['closing'].__setitem__('primary_inactive_after_release',True),
 'reset-attempted':lambda r:r['closing'].__setitem__('primary_reset_attempted',True),
 'runtime-owned-refs-modified':lambda r:r['closing'].__setitem__('runtime_owned_references_modified',True),
 'driver-not-shutdown':lambda r:r['closing'].__setitem__('driver_probe_status',0),
 'wrong-driver-probe':lambda r:r['closing'].__setitem__('driver_probe_api','cuCtxSynchronize'),
 'false-expected-driver-status':lambda r:r['closing'].__setitem__('expected_driver_shutdown_status',0),
 'retains-count':lambda r:r['closing'].__setitem__('observer_primary_retains',3),
 'releases-count':lambda r:r['closing'].__setitem__('observer_primary_releases',1),
 'outstanding-bool':lambda r:r['closing'].__setitem__('observer_references_outstanding',False),
 'missing-registration':lambda r:r.pop('atexit_registration'),
 'nonordinary-registration':lambda r:r['atexit_registration'].__setitem__('ordinary_registration',False),
 'registration-before-python':lambda r:r['atexit_registration'].__setitem__('after_python_main',False),
 'registration-seq-early':lambda r:r['atexit_registration'].__setitem__('sequence',1),
 'registration-seq-late':lambda r:r['atexit_registration'].__setitem__('sequence',103),
 'registration-clock-early':lambda r:r['atexit_registration'].__setitem__('timestamp_ns',334),
 'registration-clock-late':lambda r:r['atexit_registration'].__setitem__('timestamp_ns',356),
 'missing-owner-row':lambda r:r['observer_references'].pop(),
 'extra-owner-row':lambda r:r['observer_references'].append(copy.deepcopy(r['observer_references'][0])),
 'owner-id-bool':lambda r:r['observer_references'][0].__setitem__('owner_id',True),
 'owner-wrong':lambda r:r['observer_references'][1].__setitem__('owner_id',1),
 'release-wrong-owner':lambda r:r['observer_references'][2].__setitem__('owner_id',1),
 'reference-wrong-operation':lambda r:r['observer_references'][2].__setitem__('operation','retain'),
 'reference-failed':lambda r:r['observer_references'][0].__setitem__('status',4),
 'reference-status-bool':lambda r:r['observer_references'][0].__setitem__('status',False),
 'reference-sequence-reused':lambda r:r['observer_references'][0].__setitem__('sequence',3),
 'early-retain-clock-before-cuda':lambda r:r['observer_references'][0].__setitem__('timestamp_ns',109),
 'late-retain-clock-outside':lambda r:r['observer_references'][1].__setitem__('timestamp_ns',336),
 'release-clock-after-phase60':lambda r:r['observer_references'][2].__setitem__('timestamp_ns',421),
 'release-seq-order':lambda r:r['observer_references'][2].__setitem__('sequence',109),
 'release-early-seq-before-late':lambda r:r['observer_references'][3].__setitem__('sequence',106),
 'reference-extra':lambda r:r['observer_references'][0].__setitem__('runtime_refs_inactive',True),
}
def mutation(change):
 def test(self):
  r,*_=bundle();change(r)
  with self.assertRaises(ValueError):verify(r)
 return test
for name,change in {**old.CASES,**EXTRA}.items():setattr(V4Verifier,'test_refuse_'+name.replace('-','_'),mutation(change))
if __name__=='__main__':unittest.main()
