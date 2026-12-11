"""CPU-only Ex callback controls. Compiles owned libc-only fake-API executables."""
import hashlib,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
BASE=HERE.parent
SDK=Path(os.environ.get('TULSHE_CUPTI_TEST_SDK',str(BASE.parents[1]/'.data/remaining-20261210/cupti128-sdk'))).resolve()/'site-packages'
EX_HELPERS=r'''
static void extended_driver_launch(unsigned correlation,unsigned stream){
 CUlaunchConfig c={0};c.gridDimX=c.gridDimY=c.gridDimZ=1;c.blockDimX=32;c.blockDimY=c.blockDimZ=1;c.hStream=(CUstream)(uintptr_t)stream;
 cuLaunchKernelEx_params p={&c,(CUfunction)1,(void**)2,(void**)3};CUresult result=!strcmp(test,"ex_driver_failed")?CUDA_ERROR_INVALID_VALUE:CUDA_SUCCESS;
 if(!strcmp(test,"ex_zero_dimension"))c.gridDimY=0;
 if(!strcmp(test,"ex_large_block"))c.blockDimX=1025;
 if(!strcmp(test,"ex_attrs"))c.numAttrs=1;
 if(!strcmp(test,"ex_ignored_attrs"))c.attrs=(CUlaunchAttribute*)1;
 if(!strcmp(test,"ex_null_config"))p.config=NULL;
 CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_ENTER;d.functionParams=&p;d.functionReturnValue=&result;d.functionName="cuLaunchKernelEx";d.context=(CUcontext)1;d.contextUid=9;d.correlationId=correlation;
 unsigned cbid=!strcmp(test,"ex_ptsz")?CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx_ptsz:CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx;
 if(strcmp(test,"ex_exit_without_enter"))subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&d);
 if(!strcmp(test,"ex_config_changed"))c.blockDimX=64;
 if(!strcmp(test,"ex_function_changed"))p.f=(CUfunction)2;
 if(!strcmp(test,"ex_args_changed"))p.kernelParams=(void**)4;
 if(!strcmp(test,"ex_context_changed"))d.contextUid=10;
 if(!strcmp(test,"ex_stream_changed"))c.hStream=(CUstream)4;
 if(strcmp(test,"ex_missing_exit")){d.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&d);}
}
static void extended_runtime_launch(unsigned correlation){
 cudaLaunchConfig_t c={0};c.gridDim=(struct dim3){1,1,1};c.blockDim=(struct dim3){32,1,1};c.stream=(cudaStream_t)3;
 cudaLaunchKernelExC_v11060_params p={&c,(void*)11,(void**)12};cudaError_t result=cudaSuccess;
 CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_ENTER;d.functionParams=&p;d.functionReturnValue=&result;d.functionName="cudaLaunchKernelExC";d.context=(CUcontext)1;d.contextUid=9;d.correlationId=correlation;
 subscriber(NULL,CUPTI_CB_DOMAIN_RUNTIME_API,CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060,&d);
 if(strcmp(test,"ex_runtime_missing_driver"))extended_driver_launch(!strcmp(test,"ex_runtime_different_corr")?correlation+1:correlation,3);
 if(!strcmp(test,"ex_runtime_extra_driver"))extended_driver_launch(correlation+2,3);
 if(!strcmp(test,"ex_runtime_changed_exit"))c.blockDim.x=64;
 if(!strcmp(test,"ex_runtime_mismatched_config"))c.gridDim.x=2;
 if(!strcmp(test,"ex_runtime_failed"))result=cudaErrorInvalidValue;
 d.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_RUNTIME_API,CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060,&d);
}
'''
def fake_source():
 s=(BASE/'mock_model.c').read_text()
 marker='static void runtime_capture(int beginning){'
 assert s.count(marker)==1;s=s.replace(marker,EX_HELPERS+'\n'+marker)
 a='k->correlationId=correlation;k->graphId=graph;k->graphNodeId=node;'
 assert s.count(a)==1;s=s.replace(a,a+'k->gridX=k->gridY=k->gridZ=1;k->blockX=32;k->blockY=k->blockZ=1;k->dynamicSharedMemory=0;')
 a=' capture_mark(20);capture_atexit_registration();'
 assert s.count(a)==1
 b=''' if(!strncmp(test,"ex_",3)){if(!strcmp(test,"ex_captured"))capture_state(1);if(!strncmp(test,"ex_runtime",10))extended_runtime_launch(8080);else extended_driver_launch(8080,!strcmp(test,"ex_captured")?1:3);if(!strcmp(test,"ex_captured"))capture_state(0);event(8080,!strcmp(test,"ex_captured")?1:3,0,0,8080);if(!strcmp(test,"ex_activity_config"))records[record_count-1].blockX=64;}
 if(!strcmp(test,"unknown_activity_kind"))records[0].kind=(CUpti_ActivityKind)997;
 if(!strcmp(test,"negative_kernel_shared"))records[0].dynamicSharedMemory=-1;
'''+a
 s=s.replace(a,b);return s
class ExtendedCollector(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-extended-collector-cpu-');d=Path(cls.tmp.name);cls.binary=d/'fake';(d/'mock.c').write_text(fake_source())
  (d/'build_pins.h').write_text(''.join('#define '+k+' "'+'0'*64+'"\n'for k in('CAPTURE_BUILD_ID','CAPTURE_SOURCE_SHA256','CAPTURE_SDK_SHA256','CAPTURE_CRT_SHA256','CAPTURE_ADAPTER_SHA256')))
  command=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-I'+str(d),'-I'+str(BASE),'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),str(HERE/'collector.c'),*[str(BASE/n)for n in('resource_nodes.c','request_index.c','diagnostic.c','creator_provenance.c','source_authority.c')],str(d/'mock.c'),'-Wl,--wrap=posix_memalign','-Wl,--wrap=getpid','-o',str(cls.binary)]
  completed=subprocess.run(command,capture_output=True,timeout=45)
  if completed.returncode:raise AssertionError(completed.stderr.decode())
  needed=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],check=True,capture_output=True,text=True,timeout=10).stdout
  if re.findall(r'Shared library: \[(.*?)\]',needed)!=['libc.so.6']:raise AssertionError('CPU_ONLY_LIBC_REQUIRED')
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def run_case(self,case,expected):
  r=subprocess.run([str(self.binary),case],capture_output=True,timeout=15);self.assertEqual(r.returncode,expected,(case,r.stderr[:800]));return json.loads(r.stderr),[json.loads(line)for line in r.stdout.splitlines()]
 def test_legacy_still_qualifies_and_has_explicit_geometry(self):
  v,_=self.run_case('positive',0);self.assertTrue(v['index']['qualified']);self.assertTrue(all(k['execution_config']=={'grid':[1,1,1],'block':[32,1,1],'shared_memory_bytes':0}for k in v['kernels']));self.assertTrue(all(l['launch_config']is None and l['driver_entry_sequence']==0 for l in v['launches']))
 def test_driver_extended_numeric_identity_and_config(self):
  v,_=self.run_case('ex_driver',0);l=next(l for l in v['launches']if l['driver_cbid']==652);self.assertEqual(l['launch_config'],{'grid':[1,1,1],'block':[32,1,1],'shared_memory_bytes':0,'attribute_count':0});self.assertIsNone(l['runtime_result']);self.assertGreater(l['driver_entry_sequence'],0);self.assertLess(l['driver_entry_sequence'],l['driver_exit_sequence'])
 def test_runtime_extended_closed_nested_metadata(self):
  v,_=self.run_case('ex_runtime',0);l=next(l for l in v['launches']if l['driver_cbid']==652);self.assertEqual((l['runtime_cbid'],l['runtime_result']), (430,0));self.assertLess(l['runtime_entry_sequence'],l['driver_entry_sequence']);self.assertLess(l['driver_exit_sequence'],l['runtime_exit_sequence'])
 def test_zero_attribute_count_ignores_even_nonnull_attrs_pointer(self):self.run_case('ex_ignored_attrs',0)
 def test_config_and_entry_exit_failures_are_sticky(self):
  for mode in ['ex_zero_dimension','ex_large_block','ex_attrs','ex_null_config','ex_config_changed','ex_function_changed','ex_args_changed','ex_context_changed','ex_stream_changed','ex_missing_exit','ex_exit_without_enter','ex_driver_failed']:
   with self.subTest(mode=mode):v,_=self.run_case(mode,2);self.assertFalse(v['index']['qualified']);self.assertTrue(v['errors'])
 def test_runtime_alias_failures_are_not_normalized(self):
  for mode in ['ex_runtime_missing_driver','ex_runtime_extra_driver','ex_runtime_different_corr','ex_runtime_changed_exit','ex_runtime_mismatched_config','ex_runtime_failed']:
   with self.subTest(mode=mode):v,_=self.run_case(mode,2);self.assertFalse(v['index']['qualified']);self.assertTrue(v['errors'])
 def test_captured_ex_is_explicitly_unqualified(self):v,_=self.run_case('ex_captured',2);self.assertIn('UNQUALIFIED_CAPTURED_EXTENDED_LAUNCH',v['errors'])
 def test_other_ex_variants_remain_unqualified(self):v,_=self.run_case('ex_ptsz',2);self.assertIn('UNSUPPORTED_CUDA_LAUNCH_OR_GRAPH_MODE',v['errors'])
 def test_actual_activity_geometry_must_match_launch(self):v,_=self.run_case('ex_activity_config',2);self.assertIn('EXTENDED_KERNEL_ACTIVITY_CONFIG_MISMATCH',v['errors'])
 def test_unknown_kind_numeric_is_preserved_without_admission(self):
  v,rows=self.run_case('unknown_activity_kind',2);self.assertEqual(v['unknown_activity_kind_values'],[997]);self.assertIn('UNEXPECTED_ACTIVITY_KIND',v['errors']);self.assertTrue(any(x['technical_code']==4401 and x['detail']==997 for x in rows))
 def test_signed_negative_activity_shared_memory_is_preserved_and_refused(self):
  v,_=self.run_case("negative_kernel_shared",2);self.assertIn("NEGATIVE_KERNEL_SHARED_MEMORY",v["errors"]);self.assertEqual(v["kernels"][0]["execution_config"]["shared_memory_bytes"],-1)
 def test_source_option_has_distinct_schema(self):v,_=self.run_case('ex_driver',0);self.assertEqual(v['schema_version'],'tulshe-cupti-indexed-maya-source-gpu0-extended-v1')
if __name__=='__main__':unittest.main()
