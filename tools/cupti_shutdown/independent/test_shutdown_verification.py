"""Fake API evidence only; no target CUDA/CUPTI library is loaded."""
import copy,hashlib,importlib.util,json,os,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;s=importlib.util.spec_from_file_location('shutdown_full_test',HERE/'shutdown_verification.py');v=importlib.util.module_from_spec(s);s.loader.exec_module(v)
def bundle():
 spec=importlib.util.spec_from_file_location('shutdown_synthetic_fixture',HERE/'_synthetic_fixture.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);r=module.fixture()
 e={'schema_version':'tulshe-cupti-control-expectations-v1',**{k:r[k]for k in ('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest')},
  'binary_sha256':'e'*64,'gpu_uuid':r['hardware']['gpu_uuid'],'driver_version':13000}
 o={'schema_version':'tulshe-cupti-control-run-v1','mode':'main_plus_atexit','binary_sha256':'e'*64,'receipt_sha256':v.sha(v.packed(r)),
  'exit_code':0,'timed_out':False,'signal':None,'output_fsync_confirmed':True,'exclusive_root_custody':True,'physical_device':4,'gpu_uuid_before':e['gpu_uuid'],'gpu_uuid_after':e['gpu_uuid']}
 return r,e,o
def verify(r,e=None,o=None):
 _,de,do=bundle();e=e or de;o=o or do;digest=v.sha(v.packed(r));o['receipt_sha256']=digest;return v.verify_record(r,e,o,digest)
class ShutdownVerifier(unittest.TestCase):
 def test_fake_contract_control_only_no_model_cost_or_dead_sync_claim(self):
  r,e,o=bundle();before=copy.deepcopy(r);x=verify(r,e,o);self.assertEqual(r,before);self.assertTrue(x['passed']);self.assertEqual(x['numeric_ledger']['kernel_union_ns'],4)
  self.assertEqual(x['observed_driver_shutdown_status'],4);self.assertFalse(x['post_shutdown_cuda_sync_reset_claimed']);self.assertFalse(x['full_request_kernel_time_established']);self.assertFalse(x['model_request_qualified']);self.assertIsNone(x['actual_fiat_cost'])
 def test_valid_receipt_cannot_override_failed_external_exit_or_signal(self):
  for key,value in [('exit_code',73),('timed_out',True),('signal',15),('exclusive_root_custody',False),('output_fsync_confirmed',False)]:
   r,e,o=bundle();o[key]=value
   with self.subTest(key=key),self.assertRaises(ValueError):verify(r,e,o)
 def test_external_source_and_binary_pins_remain_required(self):
  for name in ('source_sha256','binary_sha256','sdk_verified_sha256'):
   r,e,o=bundle();e[name]='f'*64
   with self.subTest(name=name),self.assertRaises(ValueError):verify(r,e,o)
 def test_legacy_receipt_is_not_reclassified_as_shutdown_control(self):
  r,*_=bundle();r['schema_version']='tulshe-cupti-indexed-request-v1';r['mode']='torch_probe'
  with self.assertRaises(ValueError):verify(r)
 def test_drop_counter_reset_cannot_erase_prior_positive(self):
  r,*_=bundle();r['drop_reads'][0]['value']=1
  with self.assertRaises(ValueError):verify(r)
 def test_strict_json_rejects_duplicate_and_nonfinite_values(self):
  for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b'not json'):
   with self.subTest(raw=raw),self.assertRaises(ValueError):v.strict_json(raw)
 def test_private_io_and_cli_no_overwrite(self):
  with tempfile.TemporaryDirectory()as d:
   parent=Path(d);r,e,o=bundle();paths=[]
   for name,data in [('receipt',r),('expected',e),('root-run',o)]:
    p=parent/(name+'.json');p.write_bytes(v.packed(data));p.chmod(0o600);paths.extend(['--'+name,str(p),'--'+name+'-sha256',v.sha(p.read_bytes())])
   target=parent/'verified.json';v.main([*paths,'--output',str(target)]);result=json.loads(target.read_text());self.assertTrue(result['passed']);self.assertEqual(target.stat().st_mode&0o777,0o600)
   with self.assertRaises((ValueError,FileExistsError)):v.main([*paths,'--output',str(target)])
   file=parent/'receipt.json';file.chmod(0o644)
   with self.assertRaises(ValueError):v.private_bytes(file)
def nested(parent,key,value):return lambda r:r[parent].__setitem__(key,value)
def row(parent,key,value,index=0):return lambda r:r[parent][index].__setitem__(key,value)
CASES={
 'runtime-used':lambda r:r.__setitem__('runtime_or_python_used',True),'unknown-top':lambda r:r.__setitem__('extra','unreviewed'),
 'sdk13':nested('sdk','runtime_package_headers','13.0'),'sdk-bool':nested('sdk','loaded_api_version',True),
 'device0':nested('hardware','physical_device',0),'device-bool':nested('hardware','logical_device',False),
 'unknown-gpu':nested('hardware','gpu_uuid','GPU-ffffffff-ffff-ffff-ffff-ffffffffffff'),'pid0':lambda r:r.__setitem__('process_id',0),
 'cancelled':nested('lifecycle','cancelled',True),'write-error':nested('lifecycle','write_error',True),
 'no-main-sync':nested('lifecycle','known_main_stream_sync_confirmed',False),'no-atexit-sync':nested('lifecycle','known_atexit_stream_sync_confirmed',False),
 'no-driver-shutdown':nested('lifecycle','driver_shutdown_observed',False),'no-final-flush':nested('lifecycle','final_flush_confirmed',False),
 'legacy-sync-field':nested('lifecycle','native_sync_confirmed',True),'mono-over180s':lambda r:r['lifecycle'].__setitem__('monotonic_finish_ns',r['lifecycle']['monotonic_start_ns']+180*10**9+1),
 'driver-still-alive':nested('closing','driver_probe_status',0),'probe-status-bool':nested('closing','driver_probe_status',True),
 'wrong-probe':nested('closing','driver_probe_api','cuCtxSynchronize'),'expected-alive':nested('closing','expected_driver_shutdown_status',0),
 'primary-not-released':nested('closing','owned_primary_released_before_shutdown',False),'main-not-returned':nested('closing','main_returned',False),
 'dead-driver-sync-attempt':nested('closing','dead_driver_sync_reset_attempted',True),'legacy-reset-claim':nested('closing','primary_reset_confirmed',True),
 'no-postclose-guard':nested('closing','post_close_launch_guard',False),'extra-context':nested('closing','contexts_created',2),
 'not-destroyed':nested('closing','contexts_destroyed',0),'parser-error':lambda r:r.__setitem__('parser_errors',1),
 'late-launch':lambda r:r.__setitem__('late_launches',1),'unsupported-mode':lambda r:r.__setitem__('unsupported_launch_modes',1),
 'unqualified-error':lambda r:r['errors'].append('FAILED'),'full-model-claim':lambda r:r.__setitem__('model_request_qualified',True),
 'whole-request-claim':lambda r:r.__setitem__('full_request_kernel_time_established',True),'control-incomplete':lambda r:r.__setitem__('supported_control_kernel_trace_complete',False),
 'pool-denied':nested('buffers','denied',1),'pool-outstanding':nested('buffers','outstanding',1),'pool-size':nested('buffers','buffer_bytes',1),
 'drop-read-failed':row('drop_reads','status',1),'drop-read-ordinal':row('drop_reads','ordinal',1),
 'no-buffer-completion':lambda r:r['buffer_completions'].clear(),'no-terminal-drop':lambda r:r['final_drop_read_ordinals'].pop(),
 'reused-drop-reset':lambda r:r['final_drop_read_ordinals'].__setitem__(1,1),'oversized-valid-buffer':row('buffer_completions','valid_bytes',4194305),
 'unknown-api':row('api_results','operation','DRIVER_CLOSE_SYNC_ERROR'),'api-failure':row('api_results','failures',1),
 'api-status':row('api_results','last_status',1),'api-calls-bool':row('api_results','calls',True),'api-extra':lambda r:r['api_results'].append(copy.deepcopy(r['api_results'][0])),
 'api-missing':lambda r:r['api_results'].pop(),'api-order':lambda r:r['api_results'].reverse(),
 'false-index':nested('index','qualified',False),'wrong-counter2':row('values','observed',1,1),
}
def mutation(change):
 def test(self):
  r,*_=bundle();change(r)
  with self.assertRaises(ValueError):verify(r)
 return test
for name,change in CASES.items():setattr(ShutdownVerifier,'test_refuse_'+name.replace('-','_'),mutation(change))
if __name__=='__main__':unittest.main()
